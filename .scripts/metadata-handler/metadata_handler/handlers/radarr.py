"""Handler for Radarr-managed Movie libraries."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import final

from loguru import logger

from metadata_handler.clients import RadarrMovie
from metadata_handler.handlers.base import (
    LibraryHandler,
    ScanContext,
    build_bundle_rename_actions,
    check_root_artwork,
    collect_bundle_sidecars,
    compute_scan_counts,
    find_primary_video,
    make_unit_id,
    read_nfo_safely,
    stable_id,
    trickplay_has_tiles,
)
from metadata_handler.models import (
    CollectionItem,
    Issue,
    LibraryRoot,
    LibraryScan,
    MediaUnit,
    PlanAction,
    ProgressCallback,
    ProgressEvent,
)
from metadata_handler.naming import NamingFormatter, TitleSanitizer
from metadata_handler.nfo import NfoStore


@final
class RadarrHandler(LibraryHandler):
    """Audit and autofix Radarr movie folders, editions, subtitles, and NFOs."""

    media_type = "radarr"

    @staticmethod
    def _match_movie(
        folder_name: str,
        imdb_from_nfo: str,
        year_from_nfo: int | None,
        movies: list[RadarrMovie],
    ) -> RadarrMovie | None:
        _, dir_year, dir_imdb = TitleSanitizer.strip_series_decorators(folder_name)
        imdb = dir_imdb or imdb_from_nfo
        if imdb:
            for m in movies:
                if m.imdb_id.lower() == imdb.lower():
                    return m
        key = TitleSanitizer.normalize_match_key(folder_name)
        year = dir_year or year_from_nfo
        for m in movies:
            if TitleSanitizer.normalize_match_key(m.title) == key and (
                year is None or m.year is None or m.year == year
            ):
                return m
        return None

    def scan(
        self,
        root: LibraryRoot,
        context: ScanContext,
        on_progress: ProgressCallback | None = None,
    ) -> LibraryScan:
        items: list[CollectionItem] = []
        if not root.path.is_dir():
            return LibraryScan(
                root=root,
                items=items,
                scanned_at=datetime.now(UTC).isoformat(),
            )

        dirs = sorted(p for p in root.path.iterdir() if p.is_dir())
        total = len(dirs)
        if on_progress is not None:
            on_progress(
                ProgressEvent(
                    phase="scan",
                    message=f"Scanning {root.name}...",
                    current=0,
                    total=total,
                    library_name=root.name,
                )
            )
        for idx, movie_dir in enumerate(dirs, start=1):
            logger.debug("Scanning Radarr movie folder: {}", movie_dir.name)
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="scan",
                        message=f"Scanning {root.name}: {movie_dir.name}",
                        current=idx - 1,
                        total=total,
                        library_name=root.name,
                    )
                )
            items.append(self._scan_movie(root, movie_dir, context))
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="scan",
                        message=f"Scanned {root.name}: {movie_dir.name}",
                        current=idx,
                        total=total,
                        library_name=root.name,
                    )
                )

        result = LibraryScan(
            root=root,
            items=items,
            scanned_at=datetime.now(UTC).isoformat(),
        )
        compute_scan_counts(result)
        return result

    def scan_item(
        self,
        root: LibraryRoot,
        item_dir: Path,
        context: ScanContext,
    ) -> CollectionItem:
        return self._scan_movie(root, item_dir, context)

    def _scan_movie(
        self,
        root: LibraryRoot,
        movie_dir: Path,
        context: ScanContext,
    ) -> CollectionItem:
        item_id = stable_id(root.id, movie_dir.name)
        issues: list[Issue] = []
        artwork: dict[str, str] = {}
        rel_dir = movie_dir.name

        movie_nfo_path = movie_dir / "movie.nfo"
        nfo_path: Path | None = movie_nfo_path if movie_nfo_path.is_file() else None
        nfo_meta = None
        if nfo_path is not None:
            nfo_meta = read_nfo_safely(nfo_path, issues, f"{rel_dir}/movie.nfo")

        video = find_primary_video(movie_dir)
        base_title, dir_year, dir_imdb = TitleSanitizer.strip_series_decorators(movie_dir.name)
        nfo_year = int(nfo_meta.year) if nfo_meta and nfo_meta.year.isdigit() else None
        imdb_from_nfo = nfo_meta.imdb_id if nfo_meta is not None else ""
        matched = self._match_movie(
            movie_dir.name, imdb_from_nfo, nfo_year, context.radarr_movies
        )

        title = (
            matched.title
            if matched is not None
            else (nfo_meta.title if nfo_meta and nfo_meta.title else base_title)
        )
        year = (
            matched.year
            if matched is not None and matched.year is not None
            else (nfo_year or dir_year)
        )
        imdb_id = (
            matched.imdb_id
            if matched is not None and matched.imdb_id
            else (imdb_from_nfo or dir_imdb)
        )
        edition = matched.edition if matched is not None else ""

        if nfo_path is None:
            issues.append(
                Issue(
                    code="missing_nfo",
                    severity="warning",
                    message="Missing movie.nfo"
                    + (" (can generate from Radarr)." if matched is not None else "."),
                    path=f"{rel_dir}/movie.nfo",
                    fixable=matched is not None,
                    fix_kind="generate_movie_nfo" if matched is not None else "",
                )
            )

        expected_folder_name = NamingFormatter.render_radarr_movie_folder(
            context.radarr_naming,
            title=title,
            year=year,
            imdb_id=imdb_id,
        )
        if not imdb_id:
            issues.append(
                Issue(
                    code="missing_imdbid",
                    severity="warning",
                    message="No IMDb ID found in folder name, movie.nfo, or Radarr.",
                    path=rel_dir,
                    fixable=False,
                )
            )
        if movie_dir.name != expected_folder_name:
            issues.append(
                Issue(
                    code="misnamed_folder",
                    severity="error",
                    message=f"Movie folder '{movie_dir.name}' should be '{expected_folder_name}'.",
                    path=rel_dir,
                    fixable=True,
                    fix_kind="rename_movie_folder",
                )
            )

        check_root_artwork(
            movie_dir,
            root.path,
            ("folder.jpg", "backdrop.jpg", "landscape.jpg"),
            artwork,
            issues,
            enforce_logo_png=True,
            check_trailer=True,
        )

        unit_list: list[MediaUnit] = []
        if video is None:
            issues.append(
                Issue(
                    code="missing_video",
                    severity="error",
                    message="Movie folder contains no video file.",
                    path=rel_dir,
                    fixable=False,
                )
            )
        else:
            unit_issues: list[Issue] = []
            sidecars, _ = collect_bundle_sidecars(movie_dir, root.path, video.stem)

            stem_nfo = movie_dir / f"{video.stem}.nfo"
            if stem_nfo.is_file():
                if nfo_path is not None:
                    unit_issues.append(
                        Issue(
                            code="duplicate_movie_nfo",
                            severity="warning",
                            message=f"Redundant {stem_nfo.name} found alongside standard movie.nfo.",
                            path=stem_nfo.relative_to(root.path).as_posix(),
                            fixable=True,
                            fix_kind="delete_duplicate_nfo",
                        )
                    )
                else:
                    unit_issues.append(
                        Issue(
                            code="nonstandard_movie_nfo",
                            severity="warning",
                            message=f"Found {stem_nfo.name}; standard movie NFO is movie.nfo.",
                            path=stem_nfo.relative_to(root.path).as_posix(),
                            fixable=True,
                            fix_kind="rename_to_movie_nfo",
                        )
                    )

            for sc in sidecars:
                if sc.kind == "metathumb":
                    unit_issues.append(
                        Issue(
                            code="legacy_metathumb",
                            severity="warning",
                            message=f"Legacy .metathumb binary present: {sc.path.name}",
                            path=sc.rel_path,
                            fixable=False,
                        )
                    )

            tp_dir = movie_dir / f"{video.stem}.trickplay"
            if not trickplay_has_tiles(tp_dir):
                unit_issues.append(
                    Issue(
                        code="missing_trickplay",
                        severity="warning",
                        message=f"Missing or empty trickplay tiles: {video.stem}.trickplay",
                        path=f"{rel_dir}/{video.stem}.trickplay",
                        fixable=False,
                    )
                )

            media = context.prober.probe(video)
            video_rel = video.relative_to(movie_dir).as_posix()
            expected_stem: str | None = None
            if matched is not None and matched.id in context.radarr_renames:
                renames = context.radarr_renames[matched.id]
                matched_rename = next(
                    (
                        rp
                        for rp in renames
                        if rp.existing_path.replace("\\", "/").lstrip("/") == video_rel
                        or (
                            "/" not in video_rel
                            and Path(rp.existing_path.replace("\\", "/")).name == video.name
                        )
                    ),
                    None,
                )
                if matched_rename is not None:
                    expected_stem = Path(
                        matched_rename.new_path.replace("\\", "/")
                    ).stem
                elif (
                    matched.movie_file_rel_path
                    and matched.movie_file_rel_path.replace("\\", "/").lstrip("/")
                    == video_rel
                ):
                    expected_stem = video.stem

            if expected_stem is None:
                expected_stem = NamingFormatter.render_radarr_movie_stem(
                    context.radarr_naming,
                    title=title,
                    year=year,
                    imdb_id=imdb_id,
                    edition=edition,
                    media=media,
                )
            if video.stem != expected_stem:
                unit_issues.append(
                    Issue(
                        code="misnamed_video",
                        severity="error",
                        message=f"Movie file '{video.name}' should be '{expected_stem}{video.suffix}'.",
                        path=video.relative_to(root.path).as_posix(),
                        fixable=True,
                        fix_kind="rename_movie_bundle",
                    )
                )

            unit_list.append(
                MediaUnit(
                    id=make_unit_id(root.id, item_id, video.name),
                    title=title,
                    rel_dir=rel_dir,
                    dir_path=movie_dir,
                    video_path=video,
                    nfo_path=nfo_path or (stem_nfo if stem_nfo.is_file() else None),
                    expected_rel_dir=rel_dir,
                    expected_stem=expected_stem,
                    sidecars=sidecars,
                    issues=unit_issues,
                    media_summary=media.to_summary(),
                )
            )

        return CollectionItem(
            id=item_id,
            library_id=root.id,
            media_type="radarr",
            sub_type="movie",
            title=title,
            year=year,
            imdb_id=imdb_id,
            remote_id=matched.id if matched is not None else None,
            remote_path=matched.path if matched is not None else "",
            dir_path=movie_dir,
            expected_folder_name=expected_folder_name,
            nfo_path=nfo_path,
            artwork=artwork,
            issues=issues,
            units=unit_list,
        )

    def build_autofix_actions(
        self,
        scan: LibraryScan,
        context: ScanContext,
        *,
        item_id: str | None = None,
        unit_id: str | None = None,
        fix_kind: str | None = None,
        season_name: str | None = None,
    ) -> tuple[list[PlanAction], list[str]]:
        del season_name
        actions: list[PlanAction] = []
        warnings: list[str] = []

        target_items = [
            it for it in scan.items if item_id is None or it.id == item_id
        ]
        for item in target_items:
            matched_movie = next(
                (m for m in context.radarr_movies if item.remote_id == m.id),
                None,
            )

            for unit in item.units:
                if unit_id is not None and unit.id != unit_id:
                    continue
                if unit.video_path is None:
                    continue

                stem_nfo = item.dir_path / f"{unit.video_path.stem}.nfo"
                skip_nfo_move = False
                if stem_nfo.is_file():
                    if item.nfo_path is not None:
                        actions.append(
                            PlanAction(
                                action_type="delete_file",
                                src=str(stem_nfo),
                                dst="",
                                description=f"Delete redundant {stem_nfo.name} (movie.nfo already exists)",
                                fix_kind="delete_duplicate_nfo",
                            )
                        )
                        skip_nfo_move = True
                    else:
                        actions.append(
                            PlanAction(
                                action_type="move_file",
                                src=str(stem_nfo),
                                dst=str(item.dir_path / "movie.nfo"),
                                description=f"Rename {stem_nfo.name} -> movie.nfo",
                                fix_kind="rename_to_movie_nfo",
                            )
                        )
                        skip_nfo_move = True

                target_stem = unit.expected_stem or unit.video_path.stem
                bundle_actions = build_bundle_rename_actions(
                    unit,
                    target_dir=item.dir_path,
                    target_stem=target_stem,
                    thumb_rename_to_dash_thumb=False,
                    fix_kind="rename_movie_bundle",
                )
                for act in bundle_actions:
                    if skip_nfo_move and act.src == str(stem_nfo):
                        continue
                    actions.append(act)

            if (
                unit_id is None
                and item.nfo_path is None
                and matched_movie is not None
                and not any(a.dst == str(item.dir_path / "movie.nfo") for a in actions)
            ):
                nfo_dst = item.dir_path / "movie.nfo"
                xml = NfoStore.from_radarr_movie(nfo_dst, matched_movie)
                actions.append(
                    PlanAction(
                        action_type="write_nfo",
                        src="",
                        dst=str(nfo_dst),
                        description=f"Generate movie.nfo from Radarr for '{item.title}'",
                        xml_preview=NfoStore.diff_preview(nfo_dst, xml),
                        nfo_content=xml,
                        fix_kind="generate_movie_nfo",
                    )
                )

            if (
                unit_id is None
                and item.expected_folder_name is not None
                and item.dir_path.name != item.expected_folder_name
            ):
                new_dir = scan.root.path / item.expected_folder_name
                actions.append(
                    PlanAction(
                        action_type="rename_dir",
                        src=str(item.dir_path),
                        dst=str(new_dir),
                        description=f"Rename movie folder '{item.dir_path.name}' -> '{item.expected_folder_name}'",
                        fix_kind="rename_movie_folder",
                    )
                )
                if item.remote_id is not None:
                    actions.append(
                        PlanAction(
                            action_type="sync_radarr_path",
                            src=item.remote_path,
                            dst=item.expected_folder_name,
                            description=f"Update Radarr movie #{item.remote_id} path & trigger RescanMovie",
                            remote_id=item.remote_id,
                            remote_new_path=item.expected_folder_name,
                            fix_kind="rename_movie_folder",
                        )
                    )
                else:
                    warnings.append(
                        f"'{item.dir_path.name}' is not matched in Radarr; path will not be synced remotely."
                    )

        if fix_kind is not None:
            actions = [a for a in actions if a.fix_kind == fix_kind]
        return actions, warnings

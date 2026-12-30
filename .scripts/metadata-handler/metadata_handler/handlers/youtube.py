"""Handler for yt-dlp YouTube_Series libraries."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import final

from loguru import logger

from metadata_handler.handlers.base import (
    EPISODE_TAG_RE,
    SEASON_FOLDER_RE,
    LibraryHandler,
    ScanContext,
    build_bundle_rename_actions,
    build_single_thumb_fix_action,
    check_episode_thumb_and_trickplay,
    check_orphan_sidecars,
    check_root_artwork,
    collect_bundle_sidecars,
    compute_scan_counts,
    find_primary_video,
    is_trailer_entry,
    load_ytdlp_info,
    make_unit_id,
    read_nfo_safely,
    stable_id,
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
    SeasonGroup,
)
from metadata_handler.naming import NamingFormatter, TitleSanitizer
from metadata_handler.nfo import NfoStore

SEASON_IGNORED_FILES = frozenset({"season.nfo", "poster.jpg"})


@final
class YouTubeSeriesHandler(LibraryHandler):
    """Audit and autofix YouTube_Series folders preserving existing SxxExx numbering."""

    media_type = "youtube"

    @staticmethod
    def _parse_season_number(name: str) -> int | None:
        if name.lower() == "specials":
            return 0
        match = SEASON_FOLDER_RE.match(name.strip())
        return int(match.group(1)) if match else None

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
        for idx, show_dir in enumerate(dirs, start=1):
            logger.debug("Scanning YouTube series folder: {}", show_dir.name)
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="scan",
                        message=f"Scanning {root.name}: {show_dir.name}",
                        current=idx - 1,
                        total=total,
                        library_name=root.name,
                    )
                )
            items.append(self._scan_show(root, show_dir, context))
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="scan",
                        message=f"Scanned {root.name}: {show_dir.name}",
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
        return self._scan_show(root, item_dir, context)

    def _scan_show(
        self,
        root: LibraryRoot,
        show_dir: Path,
        context: ScanContext,
    ) -> CollectionItem:
        item_id = stable_id(root.id, show_dir.name)
        issues: list[Issue] = []
        artwork: dict[str, str] = {}

        tvshow_nfo = show_dir / "tvshow.nfo"
        nfo_path = tvshow_nfo if tvshow_nfo.is_file() else None
        nfo_meta = None
        if nfo_path is not None:
            nfo_meta = read_nfo_safely(nfo_path, issues, f"{show_dir.name}/tvshow.nfo")
        else:
            issues.append(
                Issue(
                    code="missing_nfo",
                    severity="warning",
                    message="Missing tvshow.nfo.",
                    path=f"{show_dir.name}/tvshow.nfo",
                    fixable=False,
                )
            )

        base_title, dir_year, _ = TitleSanitizer.strip_series_decorators(show_dir.name)
        year = dir_year or (
            int(nfo_meta.year) if nfo_meta and nfo_meta.year.isdigit() else None
        )
        title = base_title
        expected_folder_name = NamingFormatter.render_youtube_series_folder(title, year)
        if show_dir.name != expected_folder_name:
            issues.append(
                Issue(
                    code="misnamed_folder",
                    severity="error",
                    message=f"YouTube series folder '{show_dir.name}' should be '{expected_folder_name}'.",
                    path=show_dir.name,
                    fixable=True,
                    fix_kind="rename_show_folder",
                )
            )

        check_root_artwork(
            show_dir,
            root.path,
            ("folder.jpg", "backdrop.jpg"),
            artwork,
            issues,
            enforce_logo_png=False,
            check_trailer=True,
        )

        seasons: list[SeasonGroup] = []
        for sdir in sorted(p for p in show_dir.iterdir() if p.is_dir() and not is_trailer_entry(p)):
            snum = self._parse_season_number(sdir.name)
            if snum is None:
                issues.append(
                    Issue(
                        code="unexpected_dir",
                        severity="warning",
                        message=f"Unexpected folder inside series: {sdir.name}",
                        path=sdir.relative_to(root.path).as_posix(),
                        fixable=False,
                    )
                )
                continue
            seasons.append(
                self._scan_season(
                    root=root,
                    show_dir=show_dir,
                    season_dir=sdir,
                    season_number=snum,
                    item_id=item_id,
                    title=title,
                    year=year,
                    context=context,
                )
            )

        return CollectionItem(
            id=item_id,
            library_id=root.id,
            media_type="youtube",
            sub_type="youtube",
            title=title,
            year=year,
            imdb_id="",
            remote_id=None,
            remote_path="",
            dir_path=show_dir,
            expected_folder_name=expected_folder_name,
            nfo_path=nfo_path,
            artwork=artwork,
            issues=issues,
            seasons=seasons,
        )

    def _scan_season(
        self,
        *,
        root: LibraryRoot,
        show_dir: Path,
        season_dir: Path,
        season_number: int,
        item_id: str,
        title: str,
        year: int | None,
        context: ScanContext,
    ) -> SeasonGroup:
        s_issues: list[Issue] = []
        rel_season = season_dir.relative_to(root.path).as_posix()
        expected_name = "Specials" if season_number == 0 else f"Season {season_number:02d}"
        if season_dir.name != expected_name:
            s_issues.append(
                Issue(
                    code="misnamed_season",
                    severity="error",
                    message=f"Season folder '{season_dir.name}' should be '{expected_name}'.",
                    path=rel_season,
                    fixable=True,
                    fix_kind="rename_season_folder",
                )
            )

        s_nfo = season_dir / "season.nfo"
        s_nfo_path = s_nfo if s_nfo.is_file() else None
        if s_nfo_path is not None:
            _ = read_nfo_safely(s_nfo_path, s_issues, f"{rel_season}/season.nfo")
        else:
            s_issues.append(
                Issue(
                    code="missing_nfo",
                    severity="warning",
                    message="Missing season.nfo.",
                    path=f"{rel_season}/season.nfo",
                    fixable=False,
                )
            )

        poster = season_dir / "poster.jpg"
        s_poster = poster if poster.is_file() else None
        if s_poster is None:
            s_issues.append(
                Issue(
                    code="missing_artwork",
                    severity="warning",
                    message="Missing season poster.jpg.",
                    path=f"{rel_season}/poster.jpg",
                    fixable=False,
                )
            )

        units: list[MediaUnit] = []
        for entry in sorted(season_dir.iterdir()):
            if entry.is_dir() and not is_trailer_entry(entry):
                video = find_primary_video(entry)
                if video is not None:
                    units.append(
                        self._scan_episode(
                            root=root,
                            show_dir=show_dir,
                            season_dir=season_dir,
                            ep_dir=entry,
                            video=video,
                            season_number=season_number,
                            item_id=item_id,
                            series_title=title,
                            series_year=year,
                            context=context,
                        )
                    )
            elif entry.is_file() and entry.name.lower() not in SEASON_IGNORED_FILES:
                s_issues.append(
                    Issue(
                        code="unexpected_file",
                        severity="warning",
                        message=f"Unexpected file in season folder: {entry.name}",
                        path=entry.relative_to(root.path).as_posix(),
                        fixable=False,
                    )
                )

        return SeasonGroup(
            season_number=season_number,
            name=season_dir.name,
            dir_path=season_dir,
            nfo_path=s_nfo_path,
            poster_path=s_poster,
            expected_name=expected_name,
            issues=s_issues,
            units=units,
        )

    def _scan_episode(
        self,
        *,
        root: LibraryRoot,
        show_dir: Path,
        season_dir: Path,
        ep_dir: Path,
        video: Path,
        season_number: int,
        item_id: str,
        series_title: str,
        series_year: int | None,
        context: ScanContext,
    ) -> MediaUnit:
        issues: list[Issue] = []
        rel_ep_dir = ep_dir.relative_to(root.path).as_posix()
        unit_id = make_unit_id(root.id, item_id, video.relative_to(root.path).as_posix())

        sidecars, unmatched = collect_bundle_sidecars(ep_dir, root.path, video.stem)
        check_orphan_sidecars(unmatched, root.path, frozenset(), issues)

        info_path, info_meta = load_ytdlp_info(ep_dir, video.stem)
        if info_path is None:
            issues.append(
                Issue(
                    code="missing_info_json",
                    severity="warning",
                    message="Missing yt-dlp .info.json metadata file.",
                    path=f"{rel_ep_dir}/{video.stem}.info.json",
                    fixable=False,
                )
            )

        ep_nfo_candidate = ep_dir / f"{video.stem}.nfo"
        ep_nfo_path = ep_nfo_candidate if ep_nfo_candidate.is_file() else None
        ep_nfo = (
            read_nfo_safely(ep_nfo_path, issues, ep_nfo_path.relative_to(root.path).as_posix())
            if ep_nfo_path is not None
            else None
        )

        tag_match = EPISODE_TAG_RE.search(video.stem)
        parsed_season = int(tag_match.group(1)) if tag_match else season_number
        parsed_episode = int(tag_match.group(2)) if tag_match else None

        if ep_nfo is not None:
            if ep_nfo.season.isdigit() and int(ep_nfo.season) != parsed_season:
                issues.append(
                    Issue(
                        code="nfo_season_mismatch",
                        severity="error",
                        message=f"NFO <season>{ep_nfo.season}</season> disagrees with S{parsed_season:02d}.",
                        path=ep_nfo_path.relative_to(root.path).as_posix() if ep_nfo_path else rel_ep_dir,
                        fixable=True,
                        fix_kind="sync_nfo_season_episode",
                    )
                )
            if (
                parsed_episode is not None
                and ep_nfo.episode.isdigit()
                and int(ep_nfo.episode) != parsed_episode
            ):
                issues.append(
                    Issue(
                        code="nfo_episode_mismatch",
                        severity="error",
                        message=f"NFO <episode>{ep_nfo.episode}</episode> disagrees with E{parsed_episode:02d}.",
                        path=ep_nfo_path.relative_to(root.path).as_posix() if ep_nfo_path else rel_ep_dir,
                        fixable=True,
                        fix_kind="sync_nfo_season_episode",
                    )
                )

        if ep_nfo_path is None:
            issues.append(
                Issue(
                    code="missing_nfo",
                    severity="warning",
                    message=f"Missing {video.stem}.nfo"
                    + (" (can generate from info.json)." if info_meta is not None else "."),
                    path=f"{rel_ep_dir}/{video.stem}.nfo",
                    fixable=info_meta is not None,
                    fix_kind="generate_episode_nfo" if info_meta is not None else "",
                )
            )

        thumb_path = check_episode_thumb_and_trickplay(
            ep_dir, video.stem, sidecars, root.path, issues
        )

        media = context.prober.probe(video, info_meta)
        expected_rel_dir: str | None = None
        expected_stem: str | None = None
        if parsed_episode is not None:
            exp_folder, exp_stem = NamingFormatter.render_youtube_episode_rel_path(
                series_title=series_title,
                series_year=series_year,
                season=parsed_season,
                episode=parsed_episode,
                media=media,
            )
            expected_stem = exp_stem
            expected_dir_abs = season_dir / exp_folder
            expected_rel_dir = expected_dir_abs.relative_to(root.path).as_posix()

            if ep_dir != expected_dir_abs:
                issues.append(
                    Issue(
                        code="misnamed_episode_dir",
                        severity="error",
                        message=f"Episode folder '{ep_dir.relative_to(show_dir).as_posix()}' "
                        + f"should be '{expected_dir_abs.relative_to(show_dir).as_posix()}'.",
                        path=rel_ep_dir,
                        fixable=True,
                        fix_kind="rename_episode_bundle",
                    )
                )
            if video.stem != exp_stem:
                issues.append(
                    Issue(
                        code="misnamed_video",
                        severity="error",
                        message=f"Video '{video.name}' should be '{exp_stem}{video.suffix}'.",
                        path=video.relative_to(root.path).as_posix(),
                        fixable=True,
                        fix_kind="rename_episode_bundle",
                    )
                )

        ep_title = (
            ep_nfo.title
            if ep_nfo is not None and ep_nfo.title
            else (info_meta.effective_title() if info_meta is not None else video.stem)
        )
        air_date = (
            info_meta.effective_date()
            if info_meta is not None
            else (ep_nfo.aired if ep_nfo is not None else "")
        )

        return MediaUnit(
            id=unit_id,
            title=ep_title,
            rel_dir=rel_ep_dir,
            dir_path=ep_dir,
            video_path=video,
            nfo_path=ep_nfo_path,
            info_json_path=info_path,
            thumb_path=thumb_path,
            season=parsed_season,
            episode=parsed_episode,
            air_date=air_date,
            expected_rel_dir=expected_rel_dir,
            expected_stem=expected_stem,
            sidecars=sidecars,
            issues=issues,
            media_summary=media.to_summary(),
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
        del context
        actions: list[PlanAction] = []
        warnings: list[str] = []
        nfo_only = fix_kind == "generate_episode_nfo"
        nfo_sync_only = fix_kind == "sync_nfo_season_episode"

        target_items = [
            it for it in scan.items if item_id is None or it.id == item_id
        ]
        for item in target_items:
            for season in item.seasons:
                if season_name is not None and season.name != season_name:
                    continue
                for unit in season.units:
                    if unit_id is not None and unit.id != unit_id:
                        continue
                    if unit.video_path is None:
                        continue
                    if fix_kind == "rename_thumb" and unit_id is not None:
                        actions.extend(build_single_thumb_fix_action(unit))
                        continue
                    target_dir = (
                        scan.root.path / unit.expected_rel_dir
                        if unit.expected_rel_dir
                        else unit.dir_path
                    )
                    target_stem = unit.expected_stem or unit.video_path.stem
                    if not nfo_sync_only:
                        actions.extend(
                            build_bundle_rename_actions(
                                unit,
                                target_dir=target_dir,
                                target_stem=target_stem,
                                thumb_rename_to_dash_thumb=True,
                                fix_kind="rename_episode_bundle",
                            )
                        )
                    has_season_mismatch = any(
                        i.code == "nfo_season_mismatch" for i in unit.issues
                    )
                    has_episode_mismatch = any(
                        i.code == "nfo_episode_mismatch" for i in unit.issues
                    )
                    if unit.nfo_path is not None and (
                        has_season_mismatch or has_episode_mismatch
                    ):
                        nfo_dst = (
                            unit.nfo_path
                            if nfo_sync_only
                            else (target_dir / f"{target_stem}.nfo")
                        )
                        xml = NfoStore.update_episode_numbers(
                            unit.nfo_path,
                            season=unit.season if has_season_mismatch else None,
                            episode=unit.episode if has_episode_mismatch else None,
                        )
                        actions.append(
                            PlanAction(
                                action_type="write_nfo",
                                src="",
                                dst=str(nfo_dst),
                                description=f"Update <season>/<episode> in {nfo_dst.name}",
                                xml_preview=NfoStore.diff_preview(unit.nfo_path, xml),
                                nfo_content=xml,
                                fix_kind="sync_nfo_season_episode",
                            )
                        )
                    if unit.nfo_path is None and unit.info_json_path is not None:
                        _, info_meta = load_ytdlp_info(unit.dir_path, unit.video_path.stem)
                        if info_meta is not None:
                            nfo_dir = unit.dir_path if nfo_only else target_dir
                            nfo_stem = unit.video_path.stem if nfo_only else target_stem
                            nfo_dst = nfo_dir / f"{nfo_stem}.nfo"
                            xml = NfoStore.from_ytdlp_episode(
                                nfo_dst, info_meta, unit.season, unit.episode
                            )
                            actions.append(
                                PlanAction(
                                    action_type="write_nfo",
                                    src="",
                                    dst=str(nfo_dst),
                                    description=f"Generate {nfo_dst.name} from info.json",
                                    xml_preview=NfoStore.diff_preview(nfo_dst, xml),
                                    nfo_content=xml,
                                    fix_kind="generate_episode_nfo",
                                )
                            )

                if (
                    unit_id is None
                    and season.expected_name is not None
                    and season.name != season.expected_name
                ):
                    actions.append(
                        PlanAction(
                            action_type="rename_dir",
                            src=str(season.dir_path),
                            dst=str(item.dir_path / season.expected_name),
                            description=f"Rename season folder '{season.name}' -> '{season.expected_name}'",
                            fix_kind="rename_season_folder",
                        )
                    )

            if (
                unit_id is None
                and season_name is None
                and item.expected_folder_name is not None
                and item.dir_path.name != item.expected_folder_name
            ):
                actions.append(
                    PlanAction(
                        action_type="rename_dir",
                        src=str(item.dir_path),
                        dst=str(scan.root.path / item.expected_folder_name),
                        description=f"Rename series folder '{item.dir_path.name}' -> '{item.expected_folder_name}'",
                        fix_kind="rename_show_folder",
                    )
                )

        if fix_kind is not None:
            actions = [a for a in actions if a.fix_kind == fix_kind]
        return actions, warnings

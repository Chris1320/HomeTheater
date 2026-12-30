"""Handler for Sonarr-managed Anime and TV Series libraries."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import final

from loguru import logger

from metadata_handler.clients import SonarrEpisode, SonarrSeries
from metadata_handler.handlers.base import (
    AIR_DATE_RE,
    EPISODE_TAG_RE,
    SEASON_FOLDER_RE,
    VIDEO_EXTENSIONS,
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

SERIES_IGNORED_FILES = frozenset(
    {"tvshow.nfo", "folder.jpg", "backdrop.jpg", "landscape.jpg", "logo.png", "logo.svg", "logo.jpg"}
)
SEASON_IGNORED_FILES = frozenset({"season.nfo", "poster.jpg"})


@final
class SonarrHandler(LibraryHandler):
    """Audit and autofix Sonarr Anime, Standard, and Daily series folders."""

    media_type = "sonarr"

    @staticmethod
    def _match_series(
        folder_name: str,
        imdb_from_nfo: str,
        series_list: list[SonarrSeries],
    ) -> SonarrSeries | None:
        _, _, imdb_from_dir = TitleSanitizer.strip_series_decorators(folder_name)
        imdb = imdb_from_dir or imdb_from_nfo
        if imdb:
            for s in series_list:
                if s.imdb_id.lower() == imdb.lower():
                    return s
        key = TitleSanitizer.normalize_match_key(folder_name)
        for s in series_list:
            if TitleSanitizer.normalize_match_key(s.title) == key:
                return s
            if s.clean_title and TitleSanitizer.normalize_match_key(s.clean_title) == key:
                return s
        return None

    @staticmethod
    def _find_episode(
        episodes: list[SonarrEpisode],
        season: int | None,
        episode: int | None,
        air_date: str,
    ) -> SonarrEpisode | None:
        if season is not None and episode is not None:
            for ep in episodes:
                if ep.season_number == season and ep.episode_number == episode:
                    return ep
        if air_date:
            for ep in episodes:
                if ep.air_date == air_date:
                    return ep
        return None

    @staticmethod
    def _parse_season_number(name: str) -> int | None:
        if name.lower() == "specials":
            return 0
        match = SEASON_FOLDER_RE.match(name.strip())
        return int(match.group(1)) if match else None

    @staticmethod
    def _detect_sub_type(
        matched: SonarrSeries | None,
        library_name: str,
        sample_names: list[str],
    ) -> str:
        if matched is not None:
            return matched.series_type.lower() or "standard"
        if "anime" in library_name.lower():
            return "anime"
        if any(AIR_DATE_RE.search(n) and not EPISODE_TAG_RE.search(n) for n in sample_names):
            return "daily"
        if any(re.search(r"S\d+E\d+\s*-\s*\d{3}", n, re.IGNORECASE) for n in sample_names):
            return "anime"
        return "standard"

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
            logger.debug("Scanning Sonarr show folder: {}", show_dir.name)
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
            item = self._scan_show(root, show_dir, context)
            items.append(item)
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
        nfo_path: Path | None = tvshow_nfo if tvshow_nfo.is_file() else None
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

        base_title, dir_year, dir_imdb = TitleSanitizer.strip_series_decorators(show_dir.name)
        imdb_from_nfo = nfo_meta.imdb_id if nfo_meta is not None else ""
        matched = self._match_series(show_dir.name, imdb_from_nfo, context.sonarr_series)

        season_dirs = [p for p in sorted(show_dir.iterdir()) if p.is_dir() and not is_trailer_entry(p)]
        sample_names: list[str] = []
        for sdir in season_dirs[:2]:
            for child in list(sdir.iterdir())[:5]:
                sample_names.append(child.name)

        sub_type = self._detect_sub_type(matched, root.name, sample_names)
        title = matched.title if matched is not None else (nfo_meta.title if nfo_meta and nfo_meta.title else base_title)
        year = (
            matched.year
            if matched is not None and matched.year is not None
            else (int(nfo_meta.year) if nfo_meta and nfo_meta.year.isdigit() else dir_year)
        )
        imdb_id = (
            matched.imdb_id
            if matched is not None and matched.imdb_id
            else (imdb_from_nfo or dir_imdb)
        )

        # Mark missing_nfo as fixable if Sonarr matched
        if nfo_path is None and matched is not None:
            issues[-1] = Issue(
                code="missing_nfo",
                severity="warning",
                message="Missing tvshow.nfo (can generate from Sonarr).",
                path=f"{show_dir.name}/tvshow.nfo",
                fixable=True,
                fix_kind="generate_tvshow_nfo",
            )

        expected_folder_name = NamingFormatter.render_sonarr_series_folder(
            context.sonarr_naming,
            title=title,
            year=year,
            imdb_id=imdb_id,
        )
        if not imdb_id:
            issues.append(
                Issue(
                    code="missing_imdbid",
                    severity="warning",
                    message="No IMDb ID found in folder name, tvshow.nfo, or Sonarr.",
                    path=show_dir.name,
                    fixable=False,
                )
            )
        if show_dir.name != expected_folder_name:
            issues.append(
                Issue(
                    code="misnamed_folder",
                    severity="error",
                    message=f"Show folder '{show_dir.name}' should be '{expected_folder_name}'.",
                    path=show_dir.name,
                    fixable=True,
                    fix_kind="rename_show_folder",
                )
            )

        check_root_artwork(
            show_dir,
            root.path,
            ("folder.jpg", "backdrop.jpg", "landscape.jpg"),
            artwork,
            issues,
            enforce_logo_png=True,
            check_trailer=True,
        )

        episodes = (
            context.sonarr_episodes.get(matched.id, []) if matched is not None else []
        )
        seasons: list[SeasonGroup] = []
        for sdir in season_dirs:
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
                    sub_type=sub_type,
                    title=title,
                    year=year,
                    imdb_id=imdb_id,
                    remote_id=matched.id if matched is not None else None,
                    sonarr_episodes=episodes,
                    context=context,
                )
            )

        return CollectionItem(
            id=item_id,
            library_id=root.id,
            media_type="sonarr",
            sub_type=sub_type,
            title=title,
            year=year,
            imdb_id=imdb_id,
            remote_id=matched.id if matched is not None else None,
            remote_path=matched.path if matched is not None else "",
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
        sub_type: str,
        title: str,
        year: int | None,
        imdb_id: str,
        remote_id: int | None,
        sonarr_episodes: list[SonarrEpisode],
        context: ScanContext,
    ) -> SeasonGroup:
        s_issues: list[Issue] = []
        rel_season = season_dir.relative_to(root.path).as_posix()
        expected_name = NamingFormatter.render_sonarr_season_folder(
            context.sonarr_naming, season_number
        )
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

        season_nfo = season_dir / "season.nfo"
        s_nfo_path = season_nfo if season_nfo.is_file() else None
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
                            sub_type=sub_type,
                            series_title=title,
                            series_year=year,
                            imdb_id=imdb_id,
                            remote_id=remote_id,
                            sonarr_episodes=sonarr_episodes,
                            context=context,
                        )
                    )
                else:
                    s_issues.append(
                        Issue(
                            code="empty_episode_dir",
                            severity="warning",
                            message=f"Episode folder contains no video file: {entry.name}",
                            path=entry.relative_to(root.path).as_posix(),
                            fixable=False,
                        )
                    )
            elif entry.is_file() and entry.suffix.lower() in VIDEO_EXTENSIONS and not is_trailer_entry(entry):
                units.append(
                    self._scan_episode(
                        root=root,
                        show_dir=show_dir,
                        season_dir=season_dir,
                        ep_dir=season_dir,
                        video=entry,
                        season_number=season_number,
                        item_id=item_id,
                        sub_type=sub_type,
                        series_title=title,
                        series_year=year,
                        imdb_id=imdb_id,
                        remote_id=remote_id,
                        sonarr_episodes=sonarr_episodes,
                        context=context,
                        is_flat=True,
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
        sub_type: str,
        series_title: str,
        series_year: int | None,
        imdb_id: str,
        remote_id: int | None,
        sonarr_episodes: list[SonarrEpisode],
        context: ScanContext,
        is_flat: bool = False,
    ) -> MediaUnit:
        issues: list[Issue] = []
        rel_ep_dir = ep_dir.relative_to(root.path).as_posix()
        unit_id = make_unit_id(root.id, item_id, video.relative_to(root.path).as_posix())

        sidecars, unmatched = collect_bundle_sidecars(ep_dir, root.path, video.stem)
        if not is_flat:
            check_orphan_sidecars(unmatched, root.path, frozenset(), issues)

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
        parsed_abs = int(tag_match.group(3)) if (tag_match and tag_match.group(3)) else None
        air_match = AIR_DATE_RE.search(video.stem)
        parsed_air = air_match.group(1) if air_match else (ep_nfo.aired if ep_nfo else "")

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

        matched_ep = self._find_episode(
            sonarr_episodes, parsed_season, parsed_episode, parsed_air
        )
        if ep_nfo_path is None:
            issues.append(
                Issue(
                    code="missing_nfo",
                    severity="warning",
                    message=f"Missing {video.stem}.nfo"
                    + (" (can generate from Sonarr)." if matched_ep is not None else "."),
                    path=f"{rel_ep_dir}/{video.stem}.nfo",
                    fixable=matched_ep is not None,
                    fix_kind="generate_episode_nfo" if matched_ep is not None else "",
                )
            )

        thumb_path = check_episode_thumb_and_trickplay(
            ep_dir, video.stem, sidecars, root.path, issues
        )

        media = context.prober.probe(video)
        expected_rel_dir: str | None = None
        expected_stem: str | None = None
        ep_title = (
            matched_ep.title
            if matched_ep is not None and matched_ep.title
            else (ep_nfo.title if ep_nfo is not None and ep_nfo.title else video.stem)
        )
        ep_num = (
            matched_ep.episode_number
            if matched_ep is not None
            else (parsed_episode if parsed_episode is not None else 0)
        )
        abs_num = (
            matched_ep.absolute_episode_number
            if matched_ep is not None and matched_ep.absolute_episode_number is not None
            else parsed_abs
        )
        air_date = (
            matched_ep.air_date
            if matched_ep is not None and matched_ep.air_date
            else parsed_air
        )

        rel_from_show = video.relative_to(show_dir).as_posix()
        resolved_by_sonarr = False
        if remote_id is not None and remote_id in context.sonarr_renames:
            matched_rename = next(
                (
                    rp
                    for rp in context.sonarr_renames[remote_id]
                    if rp.existing_path.replace("\\", "/").lstrip("/") == rel_from_show
                ),
                None,
            )
            if matched_rename is not None:
                resolved_by_sonarr = True
                new_rel = Path(matched_rename.new_path.replace("\\", "/").lstrip("/"))
                expected_stem = new_rel.stem
                expected_dir_abs = show_dir / new_rel.parent
                expected_rel_dir = expected_dir_abs.relative_to(root.path).as_posix()

                if is_flat or ep_dir != expected_dir_abs:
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
                if video.stem != expected_stem:
                    issues.append(
                        Issue(
                            code="misnamed_video",
                            severity="error",
                            message=f"Video '{video.name}' should be '{expected_stem}{video.suffix}'.",
                            path=video.relative_to(root.path).as_posix(),
                            fixable=True,
                            fix_kind="rename_episode_bundle",
                        )
                    )
            elif rel_from_show in context.sonarr_episode_files.get(remote_id, set()):
                resolved_by_sonarr = True
                expected_rel_dir = rel_ep_dir
                expected_stem = video.stem

        if not resolved_by_sonarr and (ep_num > 0 or (sub_type == "daily" and air_date)):
            exp_sub_dir, exp_stem = NamingFormatter.render_sonarr_episode_rel_path(
                context.sonarr_naming,
                series_type=sub_type,
                series_title=series_title,
                series_year=series_year,
                imdb_id=imdb_id,
                season=parsed_season,
                episode=ep_num,
                absolute=abs_num,
                air_date=air_date,
                episode_title=ep_title,
                media=media,
            )
            expected_stem = exp_stem
            expected_dir_abs = season_dir / exp_sub_dir if exp_sub_dir else season_dir
            expected_rel_dir = expected_dir_abs.relative_to(root.path).as_posix()

            if is_flat or ep_dir != expected_dir_abs:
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

        return MediaUnit(
            id=unit_id,
            title=ep_title,
            rel_dir=rel_ep_dir,
            dir_path=ep_dir,
            video_path=video,
            nfo_path=ep_nfo_path,
            thumb_path=thumb_path,
            season=parsed_season,
            episode=parsed_episode,
            absolute=abs_num,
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
        actions: list[PlanAction] = []
        warnings: list[str] = []
        nfo_only = fix_kind == "generate_episode_nfo"
        nfo_sync_only = fix_kind == "sync_nfo_season_episode"

        target_items = [
            it for it in scan.items if item_id is None or it.id == item_id
        ]
        for item in target_items:
            matched_series = next(
                (s for s in context.sonarr_series if item.remote_id == s.id),
                None,
            )
            episodes = (
                context.sonarr_episodes.get(matched_series.id, [])
                if matched_series is not None
                else []
            )

            # Generate missing tvshow.nfo when scoping at item/library level
            if (
                unit_id is None
                and season_name is None
                and item.nfo_path is None
                and matched_series is not None
            ):
                nfo_dst = item.dir_path / "tvshow.nfo"
                xml = NfoStore.from_sonarr_series(nfo_dst, matched_series)
                actions.append(
                    PlanAction(
                        action_type="write_nfo",
                        src="",
                        dst=str(nfo_dst),
                        description=f"Generate tvshow.nfo from Sonarr for '{item.title}'",
                        xml_preview=NfoStore.diff_preview(nfo_dst, xml),
                        nfo_content=xml,
                        fix_kind="generate_tvshow_nfo",
                    )
                )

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
                    if unit.nfo_path is None:
                        ep_match = self._find_episode(
                            episodes, unit.season, unit.episode, unit.air_date
                        )
                        if ep_match is not None:
                            nfo_dir = unit.dir_path if nfo_only else target_dir
                            nfo_stem = unit.video_path.stem if nfo_only else target_stem
                            nfo_dst = nfo_dir / f"{nfo_stem}.nfo"
                            xml = NfoStore.from_sonarr_episode(nfo_dst, ep_match)
                            actions.append(
                                PlanAction(
                                    action_type="write_nfo",
                                    src="",
                                    dst=str(nfo_dst),
                                    description=f"Generate {nfo_dst.name} from Sonarr",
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
                    new_s_dir = item.dir_path / season.expected_name
                    actions.append(
                        PlanAction(
                            action_type="rename_dir",
                            src=str(season.dir_path),
                            dst=str(new_s_dir),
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
                new_show_dir = scan.root.path / item.expected_folder_name
                actions.append(
                    PlanAction(
                        action_type="rename_dir",
                        src=str(item.dir_path),
                        dst=str(new_show_dir),
                        description=f"Rename show folder '{item.dir_path.name}' -> '{item.expected_folder_name}'",
                        fix_kind="rename_show_folder",
                    )
                )
                if item.remote_id is not None:
                    actions.append(
                        PlanAction(
                            action_type="sync_sonarr_path",
                            src=item.remote_path,
                            dst=item.expected_folder_name,
                            description=f"Update Sonarr series #{item.remote_id} path & trigger RescanSeries",
                            remote_id=item.remote_id,
                            remote_new_path=item.expected_folder_name,
                            fix_kind="rename_show_folder",
                        )
                    )
                else:
                    warnings.append(
                        f"'{item.dir_path.name}' is not matched in Sonarr; path will not be synced remotely."
                    )

        if fix_kind is not None:
            actions = [a for a in actions if a.fix_kind == fix_kind]
        return actions, warnings

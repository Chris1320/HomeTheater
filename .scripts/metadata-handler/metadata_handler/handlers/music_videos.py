"""Handler for yt-dlp Music_Videos libraries grouped by artist."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import final

from loguru import logger

from metadata_handler.handlers.base import (
    LibraryHandler,
    ScanContext,
    build_bundle_rename_actions,
    build_single_thumb_fix_action,
    check_episode_thumb_and_trickplay,
    check_orphan_sidecars,
    collect_bundle_sidecars,
    compute_scan_counts,
    find_primary_video,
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
)
from metadata_handler.naming import NamingFormatter
from metadata_handler.nfo import NfoStore


@final
class MusicVideosHandler(LibraryHandler):
    """Audit and autofix artist/[upload_date] title [id]/ music video libraries."""

    media_type = "music-videos"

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
        for idx, artist_dir in enumerate(dirs, start=1):
            logger.debug("Scanning Music Videos artist folder: {}", artist_dir.name)
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="scan",
                        message=f"Scanning {root.name}: {artist_dir.name}",
                        current=idx - 1,
                        total=total,
                        library_name=root.name,
                    )
                )
            items.append(self._scan_artist(root, artist_dir, context))
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="scan",
                        message=f"Scanned {root.name}: {artist_dir.name}",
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
        return self._scan_artist(root, item_dir, context)

    def _scan_artist(
        self,
        root: LibraryRoot,
        artist_dir: Path,
        context: ScanContext,
    ) -> CollectionItem:
        item_id = stable_id(root.id, artist_dir.name)
        issues: list[Issue] = []
        artwork: dict[str, str] = {}

        folder_jpg = artist_dir / "folder.jpg"
        if folder_jpg.is_file():
            artwork["folder"] = str(folder_jpg)
        else:
            issues.append(
                Issue(
                    code="missing_artwork",
                    severity="warning",
                    message="Missing artist folder.jpg.",
                    path=f"{artist_dir.name}/folder.jpg",
                    fixable=False,
                )
            )

        units: list[MediaUnit] = []
        for mv_dir in sorted(p for p in artist_dir.iterdir() if p.is_dir()):
            video = find_primary_video(mv_dir)
            if video is None:
                issues.append(
                    Issue(
                        code="missing_video",
                        severity="warning",
                        message=f"Music video folder contains no video file: {mv_dir.name}",
                        path=mv_dir.relative_to(root.path).as_posix(),
                        fixable=False,
                    )
                )
                continue
            units.append(
                self._scan_video(root, artist_dir, mv_dir, video, item_id, context)
            )

        return CollectionItem(
            id=item_id,
            library_id=root.id,
            media_type="music-videos",
            sub_type="music-video",
            title=artist_dir.name,
            year=None,
            imdb_id="",
            remote_id=None,
            remote_path="",
            dir_path=artist_dir,
            expected_folder_name=artist_dir.name,
            artwork=artwork,
            issues=issues,
            units=units,
        )

    def _scan_video(
        self,
        root: LibraryRoot,
        artist_dir: Path,
        mv_dir: Path,
        video: Path,
        item_id: str,
        context: ScanContext,
    ) -> MediaUnit:
        issues: list[Issue] = []
        rel_dir = mv_dir.relative_to(root.path).as_posix()
        unit_id = make_unit_id(root.id, item_id, mv_dir.name)

        sidecars, unmatched = collect_bundle_sidecars(
            mv_dir,
            root.path,
            video.stem,
            include_folder_thumb=True,
        )
        check_orphan_sidecars(unmatched, root.path, frozenset(), issues)

        info_path, info_meta = load_ytdlp_info(mv_dir, video.stem)
        if info_path is None:
            issues.append(
                Issue(
                    code="missing_info_json",
                    severity="warning",
                    message="Missing yt-dlp .info.json metadata file.",
                    path=f"{rel_dir}/{video.stem}.info.json",
                    fixable=False,
                )
            )

        nfo_candidate = mv_dir / f"{video.stem}.nfo"
        nfo_path = nfo_candidate if nfo_candidate.is_file() else None
        nfo_meta = (
            read_nfo_safely(nfo_path, issues, nfo_path.relative_to(root.path).as_posix())
            if nfo_path is not None
            else None
        )
        if nfo_path is None:
            issues.append(
                Issue(
                    code="missing_nfo",
                    severity="warning",
                    message=f"Missing {video.stem}.nfo"
                    + (" (can generate from info.json)." if info_meta is not None else "."),
                    path=f"{rel_dir}/{video.stem}.nfo",
                    fixable=info_meta is not None,
                    fix_kind="generate_mv_nfo" if info_meta is not None else "",
                )
            )

        thumb_path = check_episode_thumb_and_trickplay(
            mv_dir, video.stem, sidecars, root.path, issues
        )

        media = context.prober.probe(video, info_meta)
        expected_rel_dir: str | None = None
        expected_stem: str | None = None
        if info_meta is not None:
            rendered = NamingFormatter.render_music_video_paths(info_meta)
            if rendered is not None:
                exp_folder, exp_stem = rendered
                expected_dir_abs = artist_dir / exp_folder
                expected_rel_dir = expected_dir_abs.relative_to(root.path).as_posix()
                expected_stem = exp_stem

                if mv_dir != expected_dir_abs:
                    issues.append(
                        Issue(
                            code="misnamed_mv_dir",
                            severity="error",
                            message=f"MV folder '{mv_dir.name}' should be '{exp_folder}'.",
                            path=rel_dir,
                            fixable=True,
                            fix_kind="rename_mv_bundle",
                        )
                    )
                if video.stem != exp_stem:
                    issues.append(
                        Issue(
                            code="misnamed_video",
                            severity="error",
                            message=f"MV file '{video.name}' should be '{exp_stem}{video.suffix}'.",
                            path=video.relative_to(root.path).as_posix(),
                            fixable=True,
                            fix_kind="rename_mv_bundle",
                        )
                    )

        title = (
            nfo_meta.title
            if nfo_meta is not None and nfo_meta.title
            else (info_meta.effective_title() if info_meta is not None else video.stem)
        )
        air_date = (
            info_meta.effective_date()
            if info_meta is not None
            else (nfo_meta.aired if nfo_meta is not None else "")
        )

        return MediaUnit(
            id=unit_id,
            title=title,
            rel_dir=rel_dir,
            dir_path=mv_dir,
            video_path=video,
            nfo_path=nfo_path,
            info_json_path=info_path,
            thumb_path=thumb_path,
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
        del context, season_name
        actions: list[PlanAction] = []
        warnings: list[str] = []
        nfo_only = fix_kind == "generate_mv_nfo"

        target_items = [
            it for it in scan.items if item_id is None or it.id == item_id
        ]
        for item in target_items:
            for unit in item.units:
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
                actions.extend(
                    build_bundle_rename_actions(
                        unit,
                        target_dir=target_dir,
                        target_stem=target_stem,
                        thumb_rename_to_dash_thumb=True,
                        fix_kind="rename_mv_bundle",
                    )
                )
                if unit.nfo_path is None and unit.info_json_path is not None:
                    _, info_meta = load_ytdlp_info(unit.dir_path, unit.video_path.stem)
                    if info_meta is not None:
                        nfo_dir = unit.dir_path if nfo_only else target_dir
                        nfo_stem = unit.video_path.stem if nfo_only else target_stem
                        nfo_dst = nfo_dir / f"{nfo_stem}.nfo"
                        xml = NfoStore.from_ytdlp_music_video(
                            nfo_dst, info_meta, item.title
                        )
                        actions.append(
                            PlanAction(
                                action_type="write_nfo",
                                src="",
                                dst=str(nfo_dst),
                                description=f"Generate {nfo_dst.name} from info.json",
                                xml_preview=NfoStore.diff_preview(nfo_dst, xml),
                                nfo_content=xml,
                                fix_kind="generate_mv_nfo",
                            )
                        )

        if fix_kind is not None:
            actions = [a for a in actions if a.fix_kind == fix_kind]
        return actions, warnings

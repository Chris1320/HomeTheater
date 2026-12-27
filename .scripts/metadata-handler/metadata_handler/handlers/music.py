"""Handler for MusicBrainz Picard-organized Music libraries."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import final

from loguru import logger

from metadata_handler.audio_tags import AUDIO_EXTENSIONS, AudioTagStore
from metadata_handler.handlers.base import (
    LibraryHandler,
    ScanContext,
    compute_scan_counts,
    make_unit_id,
    read_nfo_safely,
    stable_id,
)
from metadata_handler.models import (
    CollectionItem,
    HandlerError,
    Issue,
    LibraryRoot,
    LibraryScan,
    MediaUnit,
    PlanAction,
    SeasonGroup,
    SidecarFile,
)
from metadata_handler.nfo import NfoStore


@final
class MusicHandler(LibraryHandler):
    """Audit and autofix Music folders using embedded tags and Picard naming rules."""

    media_type = "music"

    def scan(self, root: LibraryRoot, context: ScanContext) -> LibraryScan:
        del context
        items: list[CollectionItem] = []
        if not root.path.is_dir():
            return LibraryScan(
                root=root,
                items=items,
                scanned_at=datetime.now(UTC).isoformat(),
            )

        for artist_dir in sorted(p for p in root.path.iterdir() if p.is_dir()):
            logger.debug("Scanning Music artist folder: {}", artist_dir.name)
            items.append(self._scan_artist(root, artist_dir))

        result = LibraryScan(
            root=root,
            items=items,
            scanned_at=datetime.now(UTC).isoformat(),
        )
        compute_scan_counts(result)
        return result

    def _scan_artist(self, root: LibraryRoot, artist_dir: Path) -> CollectionItem:
        item_id = stable_id(root.id, artist_dir.name)
        artwork: dict[str, str] = {}
        folder_jpg = artist_dir / "folder.jpg"
        if folder_jpg.is_file():
            artwork["folder"] = str(folder_jpg)

        seasons: list[SeasonGroup] = []
        stray_tracks = sorted(
            p
            for p in artist_dir.iterdir()
            if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS
        )
        if stray_tracks:
            units = [
                self._scan_track(root, item_id, track)
                for track in stray_tracks
            ]
            seasons.append(
                SeasonGroup(
                    season_number=0,
                    name="(root)",
                    dir_path=artist_dir,
                    units=units,
                )
            )

        for idx, album_dir in enumerate(
            sorted(p for p in artist_dir.iterdir() if p.is_dir()), start=1
        ):
            seasons.append(self._scan_album(root, item_id, album_dir, idx))

        return CollectionItem(
            id=item_id,
            library_id=root.id,
            media_type="music",
            sub_type="music",
            title=artist_dir.name,
            year=None,
            imdb_id="",
            remote_id=None,
            remote_path="",
            dir_path=artist_dir,
            expected_folder_name=artist_dir.name,
            artwork=artwork,
            seasons=seasons,
        )

    def _scan_album(
        self,
        root: LibraryRoot,
        item_id: str,
        album_dir: Path,
        index: int,
    ) -> SeasonGroup:
        cover: Path | None = None
        for name in ("cover.jpg", "folder.jpg"):
            candidate = album_dir / name
            if candidate.is_file():
                cover = candidate
                break

        tracks = sorted(
            p
            for p in album_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS
        )
        units = [self._scan_track(root, item_id, track) for track in tracks]
        rel_album = album_dir.relative_to(root.path).as_posix()
        album_issues: list[Issue] = []
        album_nfo = album_dir / "album.nfo"
        nfo_path: Path | None = album_nfo if album_nfo.is_file() else None
        if nfo_path is not None:
            _ = read_nfo_safely(nfo_path, album_issues, f"{rel_album}/album.nfo")
        elif album_dir.name != "[standalone recordings]":
            album_issues.append(
                Issue(
                    code="missing_nfo",
                    severity="warning",
                    message="Missing album.nfo.",
                    path=f"{rel_album}/album.nfo",
                    fixable=bool(units),
                    fix_kind="generate_album_nfo" if units else "",
                )
            )
        return SeasonGroup(
            season_number=index,
            name=album_dir.name,
            dir_path=album_dir,
            nfo_path=nfo_path,
            poster_path=cover,
            issues=album_issues,
            units=units,
        )

    @staticmethod
    def _scan_track(root: LibraryRoot, item_id: str, audio_path: Path) -> MediaUnit:
        rel_path = audio_path.relative_to(root.path).as_posix()
        rel_dir = audio_path.parent.relative_to(root.path).as_posix()
        unit_id = make_unit_id(root.id, item_id, rel_path)
        issues: list[Issue] = []

        sidecars: list[SidecarFile] = [
            SidecarFile(path=audio_path, rel_path=rel_path, kind="video")
        ]
        lrc_candidate = audio_path.with_suffix(".lrc")
        if lrc_candidate.is_file():
            sidecars.append(
                SidecarFile(
                    path=lrc_candidate,
                    rel_path=lrc_candidate.relative_to(root.path).as_posix(),
                    kind="subtitle",
                )
            )

        try:
            meta = AudioTagStore.read(audio_path)
        except HandlerError as exc:
            issues.append(
                Issue(
                    code="unreadable_audio_tags",
                    severity="error",
                    message=str(exc),
                    path=rel_path,
                    fixable=False,
                )
            )
            return MediaUnit(
                id=unit_id,
                title=audio_path.stem,
                rel_dir=rel_dir,
                dir_path=audio_path.parent,
                video_path=audio_path,
                sidecars=sidecars,
                issues=issues,
            )

        if not meta.title:
            issues.append(
                Issue(
                    code="missing_audio_tag",
                    severity="error",
                    message="Missing embedded 'title' tag.",
                    path=rel_path,
                    fixable=False,
                )
            )
        if not meta.artists:
            issues.append(
                Issue(
                    code="missing_audio_tag",
                    severity="error",
                    message="Missing embedded 'artist' tag.",
                    path=rel_path,
                    fixable=False,
                )
            )
        if not meta.albumartists:
            issues.append(
                Issue(
                    code="missing_albumartist",
                    severity="warning",
                    message="Missing embedded 'albumartist' tag (Picard falls back to artist).",
                    path=rel_path,
                    fixable=False,
                )
            )
        if meta.album and meta.track_number is None:
            issues.append(
                Issue(
                    code="missing_tracknumber",
                    severity="warning",
                    message="Track has an album tag but is missing 'tracknumber'.",
                    path=rel_path,
                    fixable=False,
                )
            )

        expected_rel_dir: str | None = None
        expected_stem: str | None = None
        rendered = AudioTagStore.render_picard_rel_path(meta)
        if rendered is not None:
            exp_artist, exp_album, exp_stem = rendered
            expected_rel_dir = f"{exp_artist}/{exp_album}"
            expected_stem = exp_stem
            expected_rel_file = f"{expected_rel_dir}/{exp_stem}{audio_path.suffix}"
            if rel_path != expected_rel_file:
                issues.append(
                    Issue(
                        code="misnamed_track_path",
                        severity="error",
                        message=f"Track path '{rel_path}' should be '{expected_rel_file}'.",
                        path=rel_path,
                        fixable=True,
                        fix_kind="move_music_track",
                    )
                )

        return MediaUnit(
            id=unit_id,
            title=meta.title or audio_path.stem,
            rel_dir=rel_dir,
            dir_path=audio_path.parent,
            video_path=audio_path,
            air_date=meta.date,
            expected_rel_dir=expected_rel_dir,
            expected_stem=expected_stem,
            sidecars=sidecars,
            issues=issues,
            media_summary=meta.to_media_summary(),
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
        nfo_only = fix_kind == "generate_album_nfo"

        target_items = [it for it in scan.items if item_id is None or it.id == item_id]
        for item in target_items:
            for season in item.seasons:
                if season_name is not None and season.name != season_name:
                    continue
                season_target_dirs: set[Path] = set()
                for unit in season.units:
                    if unit_id is not None and unit.id != unit_id:
                        continue
                    if (
                        unit.video_path is None
                        or not unit.expected_rel_dir
                        or not unit.expected_stem
                    ):
                        continue
                    target_dir = scan.root.path / unit.expected_rel_dir
                    season_target_dirs.add(target_dir)
                    target_stem = unit.expected_stem
                    if not nfo_only:
                        for sc in unit.sidecars:
                            dst = target_dir / f"{target_stem}{sc.path.suffix}"
                            if sc.path != dst:
                                actions.append(
                                    PlanAction(
                                        action_type="move_file",
                                        src=str(sc.path),
                                        dst=str(dst),
                                        description=f"Move track {sc.path.name} -> {unit.expected_rel_dir}/{dst.name}",
                                        fix_kind="move_music_track",
                                    )
                                )

                if unit_id is not None:
                    continue

                single_target = (
                    next(iter(season_target_dirs))
                    if len(season_target_dirs) == 1
                    else None
                )

                if (
                    not nfo_only
                    and single_target is not None
                    and single_target != season.dir_path
                    and season.nfo_path is not None
                ):
                    dst_nfo = single_target / "album.nfo"
                    if not dst_nfo.exists():
                        actions.append(
                            PlanAction(
                                action_type="move_file",
                                src=str(season.nfo_path),
                                dst=str(dst_nfo),
                                description=f"Move album.nfo -> {dst_nfo.relative_to(scan.root.path).as_posix()}",
                                fix_kind="move_music_track",
                            )
                        )
                elif (
                    season.nfo_path is None
                    and season.name not in {"[standalone recordings]", "(root)"}
                    and season.units
                ):
                    nfo_target_dir = (
                        season.dir_path
                        if nfo_only
                        else (single_target if single_target is not None else season.dir_path)
                    )
                    nfo_dst = nfo_target_dir / "album.nfo"
                    if nfo_dst.exists():
                        continue
                    first_meta = None
                    for unit in season.units:
                        if unit.video_path is not None:
                            try:
                                first_meta = AudioTagStore.read(unit.video_path)
                                break
                            except HandlerError:
                                continue
                    if first_meta is not None:
                        album_title = first_meta.album.strip() or season.name
                        album_year = first_meta.date[:4] if len(first_meta.date) >= 4 else ""
                        artists = first_meta.albumartists or first_meta.artists
                        xml = NfoStore.from_music_album(
                            nfo_dst,
                            title=album_title,
                            year=album_year,
                            albumartists=artists,
                            genres=first_meta.genres,
                        )
                        actions.append(
                            PlanAction(
                                action_type="write_nfo",
                                src="",
                                dst=str(nfo_dst),
                                description=f"Generate album.nfo for '{album_title}'",
                                xml_preview=NfoStore.diff_preview(nfo_dst, xml),
                                nfo_content=xml,
                                fix_kind="generate_album_nfo",
                            )
                        )

        if fix_kind is not None:
            actions = [a for a in actions if a.fix_kind == fix_kind]
        return actions, warnings

"""Shared library handler interface, sidecar discovery, and audit helpers."""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from metadata_handler.clients import (
    RadarrMovie,
    RadarrNamingConfig,
    RenamePreview,
    SonarrEpisode,
    SonarrNamingConfig,
    SonarrSeries,
)
from metadata_handler.models import (
    CollectionItem,
    HandlerError,
    Issue,
    LibraryRoot,
    LibraryScan,
    MediaType,
    MediaUnit,
    NfoMetadata,
    PlanAction,
    ProgressCallback,
    SidecarFile,
    SidecarKind,
)
from metadata_handler.naming import MediaProber, YtDlpMetadata
from metadata_handler.nfo import NfoStore

VIDEO_EXTENSIONS = frozenset({".mkv", ".mp4", ".webm", ".mov", ".avi", ".m4v"})
IMAGE_EXTENSIONS = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".jpe",
        ".jfif",
        ".png",
        ".webp",
        ".gif",
        ".bmp",
        ".tif",
        ".tiff",
        ".avif",
        ".heic",
        ".heif",
        ".jxl",
        ".svg",
        ".ico",
        ".tbn",
    }
)
SUBTITLE_EXTENSIONS = frozenset({".srt", ".vtt", ".ass", ".ssa", ".sub"})
LOGO_VARIANTS = ("logo.png", "logo.svg", "logo.jpg", "logo.jpeg", "logo.webp")
SEASON_FOLDER_RE = re.compile(r"^Season\s+(\d+)$", re.IGNORECASE)
EPISODE_TAG_RE = re.compile(r"S(\d+)E(\d+)(?:\s*-\s*(\d+))?", re.IGNORECASE)
AIR_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
TRAILER_NAMES = frozenset(
    {
        "trailer.mkv",
        "trailer.mp4",
        "trailer.webm",
        "trailer.mov",
        "trailer.avi",
        "trailer.m4v",
        "trailer.trickplay",
    }
)


def stable_id(*parts: str) -> str:
    joined = "|".join(parts)
    return hashlib.blake2b(joined.encode("utf-8"), digest_size=8).hexdigest()


@dataclass
class ScanContext:
    """Shared caches and prober passed to handlers during scanning and planning."""

    prober: MediaProber
    sonarr_naming: SonarrNamingConfig = field(default_factory=SonarrNamingConfig)
    sonarr_series: list[SonarrSeries] = field(default_factory=list)
    sonarr_episodes: dict[int, list[SonarrEpisode]] = field(default_factory=dict)
    sonarr_episode_files: dict[int, set[str]] = field(default_factory=dict)
    sonarr_renames: dict[int, list[RenamePreview]] = field(default_factory=dict)
    radarr_naming: RadarrNamingConfig = field(default_factory=RadarrNamingConfig)
    radarr_movies: list[RadarrMovie] = field(default_factory=list)
    radarr_renames: dict[int, list[RenamePreview]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def find_artwork_by_stem(directory: Path, stem: str) -> Path | None:
    """Return the first image file in `directory` matching `stem` case-insensitively."""
    stem_l = stem.lower()
    for entry in sorted(directory.iterdir()):
        if (
            entry.is_file()
            and entry.stem.lower() == stem_l
            and entry.suffix.lower() in IMAGE_EXTENSIONS
        ):
            return entry
    return None


def is_trailer_entry(entry: Path) -> bool:
    name_l = entry.name.lower()
    if name_l in TRAILER_NAMES:
        return True
    return name_l.startswith("trailer.") and entry.suffix.lower() in VIDEO_EXTENSIONS


def trickplay_has_tiles(tp_dir: Path) -> bool:
    if not tp_dir.is_dir():
        return False
    for child in tp_dir.rglob("*"):
        if child.is_file() and child.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
            return True
    return False


def classify_sidecar(path: Path, video_stem: str) -> SidecarKind:
    name = path.name
    name_l = name.lower()
    if is_trailer_entry(path):
        return "trailer"
    if path.is_dir() and name_l.endswith(".trickplay"):
        return "trickplay"
    if name_l == f"{video_stem.lower()}-thumb.jpg":
        return "thumb"
    if name_l.endswith((".info.json", ".json")):
        return "info_json"
    if name_l.endswith(".nfo"):
        return "nfo"
    if name_l.endswith(".metathumb"):
        return "metathumb"
    ext_l = path.suffix.lower()
    if ext_l in VIDEO_EXTENSIONS:
        return "video"
    if ext_l in SUBTITLE_EXTENSIONS:
        return "subtitle"
    if ext_l in IMAGE_EXTENSIONS:
        if name_l == f"{video_stem.lower()}.{ext_l.lstrip('.')}":
            return "thumb"
        return "artwork"
    return "other"


def sidecar_suffix(path: Path, video_stem: str) -> str:
    """Return the exact suffix after `video_stem` for lockstep bundle renaming."""
    name = path.name
    if len(name) >= len(video_stem) and name[: len(video_stem)].lower() == video_stem.lower():
        return name[len(video_stem) :]
    return path.suffix


def find_primary_video(directory: Path) -> Path | None:
    videos = sorted(
        p
        for p in directory.iterdir()
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS and not is_trailer_entry(p)
    )
    if not videos:
        return None
    return videos[0]


def collect_bundle_sidecars(
    directory: Path,
    base_dir: Path,
    video_stem: str,
    *,
    include_folder_thumb: bool = False,
) -> tuple[list[SidecarFile], list[Path]]:
    """Return (matched sidecars, unmatched non-root files in directory)."""
    matched: list[SidecarFile] = []
    unmatched: list[Path] = []
    stem_l = video_stem.lower()

    for entry in sorted(directory.iterdir()):
        if is_trailer_entry(entry):
            continue
        name_l = entry.name.lower()
        rel = entry.relative_to(base_dir).as_posix()

        if name_l == f"{stem_l}.trickplay" and entry.is_dir():
            matched.append(SidecarFile(path=entry, rel_path=rel, kind="trickplay"))
            continue

        if entry.is_dir():
            unmatched.append(entry)
            continue

        starts_match = name_l == stem_l or name_l.startswith((f"{stem_l}.", f"{stem_l}-"))
        if starts_match:
            matched.append(
                SidecarFile(
                    path=entry,
                    rel_path=rel,
                    kind=classify_sidecar(entry, video_stem),
                )
            )
        elif include_folder_thumb and name_l == "folder.jpg":
            matched.append(SidecarFile(path=entry, rel_path=rel, kind="thumb"))
        else:
            unmatched.append(entry)

    return matched, unmatched


def read_nfo_safely(nfo_path: Path, issues: list[Issue], rel_path: str) -> NfoMetadata | None:
    try:
        meta = NfoStore.read(nfo_path)
    except HandlerError as exc:
        issues.append(
            Issue(
                code="malformed_nfo",
                severity="error",
                message=str(exc),
                path=rel_path,
                fixable=False,
            )
        )
        return None
    if not meta.title.strip():
        issues.append(
            Issue(
                code="empty_nfo_title",
                severity="warning",
                message=f"{nfo_path.name} is missing a <title> element.",
                path=rel_path,
                fixable=False,
            )
        )
    return meta


def check_root_artwork(
    collection_dir: Path,
    library_root: Path,
    required_files: tuple[str, ...],
    artwork: dict[str, str],
    issues: list[Issue],
    *,
    enforce_logo_png: bool = False,
    check_trailer: bool = True,
) -> None:
    rel_dir = collection_dir.relative_to(library_root).as_posix()

    for filename in required_files:
        candidate = collection_dir / filename
        key = Path(filename).stem.lower()
        if candidate.is_file():
            artwork[key] = str(candidate)
        else:
            issues.append(
                Issue(
                    code="missing_artwork",
                    severity="warning",
                    message=f"Missing {filename}.",
                    path=f"{rel_dir}/{filename}",
                    fixable=False,
                )
            )

    if enforce_logo_png:
        logo_png = collection_dir / "logo.png"
        if logo_png.is_file():
            artwork["logo"] = str(logo_png)
        else:
            found_variant: str | None = None
            for variant in LOGO_VARIANTS[1:]:
                if (collection_dir / variant).is_file():
                    found_variant = variant
                    artwork["logo"] = str(collection_dir / variant)
                    break
            if found_variant is not None:
                issues.append(
                    Issue(
                        code="wrong_logo_format",
                        severity="warning",
                        message=f"Found {found_variant} instead of required logo.png.",
                        path=f"{rel_dir}/{found_variant}",
                        fixable=False,
                    )
                )
            else:
                issues.append(
                    Issue(
                        code="missing_artwork",
                        severity="warning",
                        message="Missing logo.png.",
                        path=f"{rel_dir}/logo.png",
                        fixable=False,
                    )
                )

    if check_trailer:
        has_trailer = any(
            entry.is_file()
            and entry.stem.lower() == "trailer"
            and entry.suffix.lower() in VIDEO_EXTENSIONS
            for entry in collection_dir.iterdir()
        )
        if not has_trailer:
            issues.append(
                Issue(
                    code="missing_trailer",
                    severity="warning",
                    message="Missing trailer video.",
                    path=f"{rel_dir}/trailer.mkv",
                    fixable=False,
                )
            )


def load_ytdlp_info(directory: Path, video_stem: str) -> tuple[Path | None, YtDlpMetadata | None]:
    for suffix in (".info.json", ".json"):
        candidate = directory / f"{video_stem}{suffix}"
        if candidate.is_file():
            try:
                return candidate, YtDlpMetadata.from_file(candidate)
            except HandlerError:
                return candidate, None
    for entry in sorted(directory.iterdir()):
        if entry.is_file() and entry.name.lower().endswith(".info.json"):
            try:
                return entry, YtDlpMetadata.from_file(entry)
            except HandlerError:
                return entry, None
    return None, None


def compute_scan_counts(scan: LibraryScan) -> None:
    errors = 0
    warnings = 0
    infos = 0
    healthy = 0
    for item in scan.items:
        item_e, item_w, item_i, _ = item.issue_counts()
        errors += item_e
        warnings += item_w
        infos += item_i
        if item_e == 0 and item_w == 0:
            healthy += 1
    scan.error_count = errors
    scan.warning_count = warnings
    scan.info_count = infos
    scan.healthy_count = healthy


def build_single_thumb_fix_action(unit: MediaUnit) -> list[PlanAction]:
    """Rename a non-`-thumb.jpg` thumbnail sidecar in place without moving the video."""
    if unit.video_path is None:
        return []
    stem = unit.video_path.stem
    dst = unit.dir_path / f"{stem}-thumb.jpg"
    for sc in unit.sidecars:
        if sc.kind == "thumb" and sc.path != dst:
            return [
                PlanAction(
                    action_type="move_file",
                    src=str(sc.path),
                    dst=str(dst),
                    description=f"Rename thumbnail {sc.path.name} -> {dst.name}",
                    fix_kind="rename_thumb",
                )
            ]
    return []


def build_bundle_rename_actions(
    unit: MediaUnit,
    target_dir: Path,
    target_stem: str,
    *,
    thumb_rename_to_dash_thumb: bool = True,
    source_video_stem: str | None = None,
    fix_kind: str = "",
) -> list[PlanAction]:
    """Build lockstep move/rename actions for a video and all matching sidecars."""
    actions: list[PlanAction] = []
    if unit.video_path is None:
        return actions
    old_stem = source_video_stem if source_video_stem is not None else unit.video_path.stem
    need_move = unit.dir_path != target_dir or old_stem != target_stem

    for sc in unit.sidecars:
        name_l = sc.path.name.lower()
        if sc.kind == "trickplay":
            dst = target_dir / f"{target_stem}.trickplay"
            if sc.path != dst:
                actions.append(
                    PlanAction(
                        action_type="rename_dir",
                        src=str(sc.path),
                        dst=str(dst),
                        description=f"Move trickplay folder -> {dst.name}",
                        fix_kind=fix_kind,
                    )
                )
            continue

        if thumb_rename_to_dash_thumb and sc.kind == "thumb":
            dst = target_dir / f"{target_stem}-thumb.jpg"
            if sc.path != dst:
                actions.append(
                    PlanAction(
                        action_type="move_file",
                        src=str(sc.path),
                        dst=str(dst),
                        description=f"Rename thumbnail -> {dst.name}",
                        fix_kind="rename_thumb" if not need_move else fix_kind,
                    )
                )
            continue

        if need_move:
            suffix = sidecar_suffix(sc.path, old_stem)
            dst = target_dir / f"{target_stem}{suffix}"
            if sc.path != dst:
                actions.append(
                    PlanAction(
                        action_type="move_file",
                        src=str(sc.path),
                        dst=str(dst),
                        description=f"Move/rename {sc.path.name} -> {dst.name}",
                        fix_kind=fix_kind,
                    )
                )
        elif name_l == "folder.jpg" and thumb_rename_to_dash_thumb:
            dst = target_dir / f"{target_stem}-thumb.jpg"
            if sc.path != dst:
                actions.append(
                    PlanAction(
                        action_type="move_file",
                        src=str(sc.path),
                        dst=str(dst),
                        description=f"Rename thumbnail -> {dst.name}",
                        fix_kind="rename_thumb",
                    )
                )

    return actions


def check_orphan_sidecars(
    unmatched: list[Path],
    base_dir: Path,
    ignored_names: frozenset[str],
    issues: list[Issue],
) -> None:
    for entry in unmatched:
        if entry.name.lower() in ignored_names or is_trailer_entry(entry):
            continue
        rel = entry.relative_to(base_dir).as_posix()
        issues.append(
            Issue(
                code="orphaned_sidecar",
                severity="error",
                message=f"Unexpected or orphaned file: {entry.name}",
                path=rel,
                fixable=False,
            )
        )


def check_episode_thumb_and_trickplay(
    unit_dir: Path,
    video_stem: str,
    sidecars: list[SidecarFile],
    base_dir: Path,
    issues: list[Issue],
) -> Path | None:
    rel_dir = unit_dir.relative_to(base_dir).as_posix()
    dash_thumb = next(
        (sc.path for sc in sidecars if sc.path.name.lower() == f"{video_stem.lower()}-thumb.jpg"),
        None,
    )
    plain_thumb = next(
        (
            sc.path
            for sc in sidecars
            if sc.kind == "thumb" and sc.path.name.lower() != f"{video_stem.lower()}-thumb.jpg"
        ),
        None,
    )
    if dash_thumb is None:
        if plain_thumb is not None:
            issues.append(
                Issue(
                    code="misnamed_thumb",
                    severity="error",
                    message=f"Thumbnail {plain_thumb.name} should be named {video_stem}-thumb.jpg.",
                    path=plain_thumb.relative_to(base_dir).as_posix(),
                    fixable=True,
                    fix_kind="rename_thumb",
                )
            )
        else:
            issues.append(
                Issue(
                    code="missing_thumb",
                    severity="warning",
                    message=f"Missing {video_stem}-thumb.jpg.",
                    path=f"{rel_dir}/{video_stem}-thumb.jpg",
                    fixable=False,
                )
            )

    tp_dir = unit_dir / f"{video_stem}.trickplay"
    if not trickplay_has_tiles(tp_dir):
        issues.append(
            Issue(
                code="missing_trickplay",
                severity="warning",
                message=f"Missing or empty trickplay tiles: {video_stem}.trickplay",
                path=f"{rel_dir}/{video_stem}.trickplay",
                fixable=False,
            )
        )
    return dash_thumb or plain_thumb


def make_unit_id(library_id: str, item_id: str, rel_path: str) -> str:
    return stable_id(library_id, item_id, rel_path)


def check_item_has_file(item: CollectionItem, name: str) -> bool:
    return (item.dir_path / name).is_file()


class LibraryHandler(ABC):
    """Contract implemented by each media-type handler."""

    media_type: MediaType

    @abstractmethod
    def scan(
        self,
        root: LibraryRoot,
        context: ScanContext,
        on_progress: ProgressCallback | None = None,
    ) -> LibraryScan:
        """Audit all collections in `root`."""

    @abstractmethod
    def scan_item(
        self,
        root: LibraryRoot,
        item_dir: Path,
        context: ScanContext,
    ) -> CollectionItem:
        """Audit a single top-level collection folder inside `root`."""

    @abstractmethod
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
        """Return (actions, warnings) for the selected scope."""

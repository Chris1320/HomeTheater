"""Domain models for HomeTheater metadata inspection and autofix planning."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, final

MediaType = Literal["sonarr", "radarr", "music-videos", "youtube", "music"]
Severity = Literal["error", "warning", "info"]
SidecarKind = Literal[
    "video",
    "nfo",
    "thumb",
    "info_json",
    "subtitle",
    "trickplay",
    "metathumb",
    "artwork",
    "trailer",
    "other",
]
ActionType = Literal[
    "rename_dir",
    "move_file",
    "rename_bundle",
    "write_nfo",
    "write_audio_tags",
    "delete_file",
    "sync_sonarr_path",
    "sync_radarr_path",
    "refresh_jellyfin",
]


class HandlerError(Exception):
    """Domain error with a clear user-facing message."""


class PayloadError(HandlerError):
    """Raised when an API or metadata JSON payload is malformed."""


@final
@dataclass(frozen=True)
class LibraryRoot:
    """A configured library directory scanned with a specific media handler."""

    id: str
    media_type: MediaType
    name: str
    path: Path


@final
@dataclass(frozen=True)
class Issue:
    """A single audit finding for a collection, season, or media unit."""

    code: str
    severity: Severity
    message: str
    path: str
    fixable: bool = False
    fix_kind: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "path": self.path,
            "fixable": self.fixable,
            "fix_kind": self.fix_kind,
        }


@final
@dataclass(frozen=True)
class SidecarFile:
    """A file or trickplay directory associated with a media unit or collection."""

    path: Path
    rel_path: str
    kind: SidecarKind

    def to_dict(self) -> dict[str, str]:
        return {
            "path": str(self.path),
            "rel_path": self.rel_path,
            "kind": self.kind,
        }


@final
@dataclass
class NfoMetadata:
    """Structured view of a Kodi/Jellyfin `.nfo` XML file."""

    path: Path
    root_tag: str
    title: str = ""
    sort_title: str = ""
    year: str = ""
    plot: str = ""
    aired: str = ""
    season: str = ""
    episode: str = ""
    imdb_id: str = ""
    tmdb_id: str = ""
    tvdb_id: str = ""
    youtube_id: str = ""
    studio: str = ""
    tags: list[str] = field(default_factory=list)
    genres: list[str] = field(default_factory=list)
    lockdata: bool = False
    raw_xml: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "root_tag": self.root_tag,
            "title": self.title,
            "sort_title": self.sort_title,
            "year": self.year,
            "plot": self.plot,
            "aired": self.aired,
            "season": self.season,
            "episode": self.episode,
            "imdb_id": self.imdb_id,
            "tmdb_id": self.tmdb_id,
            "tvdb_id": self.tvdb_id,
            "youtube_id": self.youtube_id,
            "studio": self.studio,
            "tags": list(self.tags),
            "genres": list(self.genres),
            "lockdata": self.lockdata,
            "raw_xml": self.raw_xml,
        }


@final
@dataclass
class AudioTagMetadata:
    """Embedded audio tags and stream properties read via mutagen."""

    path: Path
    title: str = ""
    artists: list[str] = field(default_factory=list)
    albumartists: list[str] = field(default_factory=list)
    album: str = ""
    date: str = ""
    track_number: int | None = None
    track_total: int | None = None
    disc_number: int | None = None
    disc_total: int | None = None
    genres: list[str] = field(default_factory=list)
    codec: str = ""
    bitrate_kbps: int | None = None
    sample_rate: int | None = None
    bits_per_sample: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "title": self.title,
            "artists": list(self.artists),
            "albumartists": list(self.albumartists),
            "album": self.album,
            "date": self.date,
            "track_number": self.track_number,
            "track_total": self.track_total,
            "disc_number": self.disc_number,
            "disc_total": self.disc_total,
            "genres": list(self.genres),
            "codec": self.codec,
            "bitrate_kbps": self.bitrate_kbps,
            "sample_rate": self.sample_rate,
            "bits_per_sample": self.bits_per_sample,
        }

    def to_media_summary(self) -> dict[str, str]:
        bitrate = f"{self.bitrate_kbps} kbps" if self.bitrate_kbps else ""
        rate = f"{self.sample_rate / 1000:g} kHz" if self.sample_rate else ""
        depth = f"{self.bits_per_sample}bit" if self.bits_per_sample else ""
        return {
            "quality": rate,
            "video_codec": self.codec,
            "bit_depth": depth,
            "hdr": "",
            "audio_codec": bitrate,
            "audio_channels": "",
            "audio_languages": "",
        }


@final
@dataclass
class MediaUnit:
    """A leaf media unit: episode, movie, or music video."""

    id: str
    title: str
    rel_dir: str
    dir_path: Path
    video_path: Path | None = None
    nfo_path: Path | None = None
    info_json_path: Path | None = None
    thumb_path: Path | None = None
    season: int | None = None
    episode: int | None = None
    absolute: int | None = None
    air_date: str = ""
    expected_rel_dir: str | None = None
    expected_stem: str | None = None
    sidecars: list[SidecarFile] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    media_summary: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "title": self.title,
            "rel_dir": self.rel_dir,
            "dir_path": str(self.dir_path),
            "video_path": str(self.video_path) if self.video_path is not None else None,
            "nfo_path": str(self.nfo_path) if self.nfo_path is not None else None,
            "info_json_path": (
                str(self.info_json_path) if self.info_json_path is not None else None
            ),
            "thumb_path": str(self.thumb_path) if self.thumb_path is not None else None,
            "season": self.season,
            "episode": self.episode,
            "absolute": self.absolute,
            "air_date": self.air_date,
            "expected_rel_dir": self.expected_rel_dir,
            "expected_stem": self.expected_stem,
            "sidecars": [sc.to_dict() for sc in self.sidecars],
            "issues": [issue.to_dict() for issue in self.issues],
            "media_summary": dict(self.media_summary),
        }


@final
@dataclass
class SeasonGroup:
    """A season folder inside a series collection."""

    season_number: int
    name: str
    dir_path: Path
    nfo_path: Path | None = None
    poster_path: Path | None = None
    expected_name: str | None = None
    issues: list[Issue] = field(default_factory=list)
    units: list[MediaUnit] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "season_number": self.season_number,
            "name": self.name,
            "dir_path": str(self.dir_path),
            "nfo_path": str(self.nfo_path) if self.nfo_path is not None else None,
            "poster_path": (
                str(self.poster_path) if self.poster_path is not None else None
            ),
            "expected_name": self.expected_name,
            "issues": [issue.to_dict() for issue in self.issues],
            "units": [unit.to_dict() for unit in self.units],
        }


@final
@dataclass
class CollectionItem:
    """A top-level show, movie, or artist folder inside a library root."""

    id: str
    library_id: str
    media_type: MediaType
    sub_type: str
    title: str
    year: int | None
    imdb_id: str
    remote_id: int | None
    remote_path: str
    dir_path: Path
    expected_folder_name: str | None = None
    nfo_path: Path | None = None
    artwork: dict[str, str] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    seasons: list[SeasonGroup] = field(default_factory=list)
    units: list[MediaUnit] = field(default_factory=list)

    def all_issues(self) -> list[Issue]:
        collected: list[Issue] = list(self.issues)
        for season in self.seasons:
            collected.extend(season.issues)
            for unit in season.units:
                collected.extend(unit.issues)
        for unit in self.units:
            collected.extend(unit.issues)
        return collected

    def issue_counts(self) -> tuple[int, int, int, int]:
        errors = 0
        warnings = 0
        infos = 0
        fixable = 0
        for issue in self.all_issues():
            if issue.severity == "error":
                errors += 1
            elif issue.severity == "warning":
                warnings += 1
            else:
                infos += 1
            if issue.fixable:
                fixable += 1
        return errors, warnings, infos, fixable

    def unit_count(self) -> int:
        if self.seasons:
            return sum(len(s.units) for s in self.seasons)
        return len(self.units)

    def to_summary_dict(self) -> dict[str, object]:
        errors, warnings, infos, fixable = self.issue_counts()
        return {
            "id": self.id,
            "library_id": self.library_id,
            "media_type": self.media_type,
            "sub_type": self.sub_type,
            "title": self.title,
            "year": self.year,
            "imdb_id": self.imdb_id,
            "remote_id": self.remote_id,
            "folder_name": self.dir_path.name,
            "expected_folder_name": self.expected_folder_name,
            "poster": self.artwork.get("folder") or self.artwork.get("poster") or "",
            "unit_count": self.unit_count(),
            "error_count": errors,
            "warning_count": warnings,
            "info_count": infos,
            "fixable_count": fixable,
            "healthy": errors == 0 and warnings == 0,
        }

    def to_detail_dict(self) -> dict[str, object]:
        errors, warnings, infos, fixable = self.issue_counts()
        return {
            "id": self.id,
            "library_id": self.library_id,
            "media_type": self.media_type,
            "sub_type": self.sub_type,
            "title": self.title,
            "year": self.year,
            "imdb_id": self.imdb_id,
            "remote_id": self.remote_id,
            "remote_path": self.remote_path,
            "dir_path": str(self.dir_path),
            "folder_name": self.dir_path.name,
            "expected_folder_name": self.expected_folder_name,
            "nfo_path": str(self.nfo_path) if self.nfo_path is not None else None,
            "artwork": dict(self.artwork),
            "issues": [issue.to_dict() for issue in self.issues],
            "seasons": [season.to_dict() for season in self.seasons],
            "units": [unit.to_dict() for unit in self.units],
            "error_count": errors,
            "warning_count": warnings,
            "info_count": infos,
            "fixable_count": fixable,
            "healthy": errors == 0 and warnings == 0,
        }


@final
@dataclass
class LibraryScan:
    """Result of auditing a single library root."""

    root: LibraryRoot
    items: list[CollectionItem]
    scanned_at: str
    error_count: int = 0
    warning_count: int = 0
    info_count: int = 0
    healthy_count: int = 0

    def to_summary_dict(self) -> dict[str, object]:
        return {
            "id": self.root.id,
            "media_type": self.root.media_type,
            "name": self.root.name,
            "path": str(self.root.path),
            "scanned_at": self.scanned_at,
            "item_count": len(self.items),
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "info_count": self.info_count,
            "healthy_count": self.healthy_count,
        }

    def to_detail_dict(self) -> dict[str, object]:
        payload = self.to_summary_dict()
        payload["items"] = [item.to_summary_dict() for item in self.items]
        return payload


@final
@dataclass(frozen=True)
class PlanAction:
    """A single previewable operation in a FixPlan."""

    action_type: ActionType
    src: str
    dst: str
    description: str
    xml_preview: str = ""
    nfo_content: str = ""
    audio_tags: AudioTagMetadata | None = None
    remote_id: int | None = None
    remote_new_path: str = ""
    fix_kind: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "action_type": self.action_type,
            "src": self.src,
            "dst": self.dst,
            "description": self.description,
            "xml_preview": self.xml_preview,
            "remote_id": self.remote_id,
            "remote_new_path": self.remote_new_path,
            "fix_kind": self.fix_kind,
        }


@final
@dataclass(frozen=True)
class FixPlan:
    """A collision-checked plan waiting for explicit user confirmation."""

    plan_id: str
    library_id: str
    scope: str
    actions: list[PlanAction]
    warnings: list[str]

    def to_dict(self) -> dict[str, object]:
        return {
            "plan_id": self.plan_id,
            "library_id": self.library_id,
            "scope": self.scope,
            "actions": [action.to_dict() for action in self.actions],
            "warnings": list(self.warnings),
        }


@final
@dataclass(frozen=True)
class ExecutionResult:
    """Summary of applying a confirmed FixPlan."""

    applied: int
    errors: list[str]
    jellyfin_refreshed: bool
    arr_synced: list[str]
    library_id: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "applied": self.applied,
            "errors": list(self.errors),
            "jellyfin_refreshed": self.jellyfin_refreshed,
            "arr_synced": list(self.arr_synced),
            "library_id": self.library_id,
        }


@final
@dataclass(frozen=True)
class ProgressEvent:
    """Real-time progress update emitted during scans and plan execution."""

    phase: str
    message: str
    current: int = 0
    total: int = 0
    library_name: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "phase": self.phase,
            "message": self.message,
            "current": self.current,
            "total": self.total,
            "library_name": self.library_name,
        }


ProgressCallback = Callable[[ProgressEvent], None]

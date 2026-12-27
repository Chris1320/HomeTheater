#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "colorama>=0.4.6",
#     "httpx>=0.29.0",
#     "prettytable>=3.19.0",
#     "python-dotenv>=1.2.4",
#     "tqdm>=4.70.2",
#     "truststore>=0.10.5",
# ]
# ///

"""
Reorganize a yt-dlp TV series directory in-place using Sonarr's live naming config.

Connects to Sonarr strictly via a `.env` file (`SONARR_URL` and `SONARR_API_KEY`).
By default, `info.json` is the source of truth for episode ordering and titles while
Sonarr supplies `/api/v3/config/naming`. Pass `--sonarr <SERIES_SLUG>` to match episodes
against Sonarr's series and episode metadata instead.
"""

from __future__ import annotations

import argparse
import fnmatch
import io
import json
import re
import shutil
import ssl
import subprocess
import sys
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal, Self, final
from urllib.parse import urlparse

import httpx
import truststore
from colorama import Fore, Style, just_fix_windows_console
from dotenv import dotenv_values
from prettytable import PrettyTable
from tqdm import tqdm

LEFTOVERS_DIRNAME = "_leftovers"
VIDEO_EXTENSIONS = frozenset({".mkv", ".mp4", ".webm", ".mov", ".avi"})
IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
SUBTITLE_EXTENSIONS = frozenset({".srt", ".vtt", ".ass", ".ssa", ".sub"})
EP_NUM_RE = re.compile(r"\b(?:EP\.?|Episode)\s*(\d+)\b", re.IGNORECASE)
TRAILING_YEAR_RE = re.compile(r"\s*\((\d{4})\)\s*$")
ILLEGAL_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
CLEAN_TITLE_DELETE_RE = re.compile(r"['’`?？\"“”]")
CLEAN_TITLE_SEPARATORS_RE = re.compile(r"[|｜/⧸\\*<>:：,;()\[\]{}]")

ISO_LANG_SHORT: dict[str, str] = {
    "eng": "EN",
    "en": "EN",
    "kor": "KO",
    "ko": "KO",
    "jpn": "JA",
    "ja": "JA",
    "zho": "ZH",
    "chi": "ZH",
    "zh": "ZH",
    "spa": "ES",
    "es": "ES",
    "fra": "FR",
    "fre": "FR",
    "fr": "FR",
    "deu": "DE",
    "ger": "DE",
    "de": "DE",
    "por": "PT",
    "pt": "PT",
    "rus": "RU",
    "ru": "RU",
    "ita": "IT",
    "it": "IT",
    "tha": "TH",
    "th": "TH",
    "vie": "VI",
    "vi": "VI",
    "ind": "ID",
    "id": "ID",
    "und": "",
}

TOP_LEVEL_JELLYFIN_FILES = frozenset(
    {
        "tvshow.nfo",
        "folder.jpg",
        "folder.png",
        "backdrop.jpg",
        "backdrop.png",
        "poster.jpg",
        "poster.png",
        "fanart.jpg",
        "fanart.png",
        "banner.jpg",
        "banner.png",
        "clearlogo.png",
        "logo.png",
        "landscape.jpg",
    }
)
SEASON_ART_RE = re.compile(
    r"^season(?:\d+|all|-specials)-(?:poster|banner|fanart)\.(?:jpg|jpeg|png|webp)$",
    re.IGNORECASE,
)

# Known Sonarr token names, sorted longest-first during matching.
_KNOWN_TOKENS: tuple[str, ...] = tuple(
    sorted(
        [
            "Series CleanTitleWithoutYear",
            "Series CleanTitleYear",
            "Series TitleWithoutYear",
            "Series TitleYear",
            "Series CleanTitle",
            "Series Title",
            "Series Year",
            "Episode CleanTitle",
            "Episode Title",
            "Custom Formats",
            "Quality Full",
            "Quality Title",
            "MediaInfo VideoDynamicRangeType",
            "MediaInfo VideoDynamicRange",
            "MediaInfo VideoBitDepth",
            "MediaInfo VideoCodec",
            "MediaInfo AudioLanguages",
            "MediaInfo AudioChannels",
            "MediaInfo AudioCodec",
            "Release Group",
            "Air-Date",
            "absolute",
            "season",
            "episode",
        ],
        key=len,
        reverse=True,
    )
)


class ImporterError(Exception):
    """Domain error with a clear user-facing message."""


class PayloadError(ImporterError):
    """Raised when a JSON payload is malformed or missing required fields."""


@final
class JsonDecoder:
    """Single typed boundary converting raw JSON text into validated stdlib types."""

    @staticmethod
    def parse(raw: str) -> object:
        try:
            value: object = json.loads(raw)  # pyright: ignore[reportAny]
        except json.JSONDecodeError as exc:
            raise PayloadError(f"Invalid JSON: {exc}") from exc
        return value

    @classmethod
    def parse_object(cls, raw: str) -> dict[str, object]:
        data = cls.parse(raw)
        if not isinstance(data, dict):
            raise PayloadError("Expected a JSON object.")
        return {str(k): v for k, v in data.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]

    @classmethod
    def parse_object_list(cls, raw: str) -> list[dict[str, object]]:
        data = cls.parse(raw)
        if not isinstance(data, list):
            raise PayloadError("Expected a JSON array.")
        items: list[dict[str, object]] = []
        for entry in data:  # pyright: ignore[reportUnknownVariableType]
            if not isinstance(entry, dict):
                raise PayloadError("Expected each array item to be a JSON object.")
            items.append({str(k): v for k, v in entry.items()})  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        return items

    @staticmethod
    def get_str(obj: dict[str, object], key: str, default: str = "") -> str:
        val = obj.get(key)
        return val if isinstance(val, str) else default

    @staticmethod
    def get_opt_str(obj: dict[str, object], key: str) -> str | None:
        val = obj.get(key)
        return val if isinstance(val, str) else None

    @staticmethod
    def get_bool(obj: dict[str, object], key: str, default: bool = False) -> bool:
        val = obj.get(key)
        return val if isinstance(val, bool) else default

    @staticmethod
    def get_int(obj: dict[str, object], key: str, default: int = 0) -> int:
        val = obj.get(key)
        if isinstance(val, bool):
            return default
        if isinstance(val, int):
            return val
        if isinstance(val, str) and val.strip().lstrip("-").isdigit():
            return int(val.strip())
        return default

    @staticmethod
    def get_req_int(obj: dict[str, object], key: str) -> int:
        val = obj.get(key)
        if isinstance(val, bool) or not isinstance(val, int):
            raise PayloadError(f"Expected integer field '{key}'.")
        return val

    @staticmethod
    def get_req_str(obj: dict[str, object], key: str) -> str:
        val = obj.get(key)
        if not isinstance(val, str):
            raise PayloadError(f"Expected string field '{key}'.")
        return val

    @staticmethod
    def get_opt_int(obj: dict[str, object], key: str) -> int | None:
        val = obj.get(key)
        if isinstance(val, bool):
            return None
        if isinstance(val, int):
            return val
        return None

    @staticmethod
    def get_opt_float(obj: dict[str, object], key: str) -> float | None:
        val = obj.get(key)
        if isinstance(val, bool):
            return None
        if isinstance(val, (int, float)):
            return float(val)
        return None

    @staticmethod
    def get_object(obj: dict[str, object], key: str) -> dict[str, object]:
        val = obj.get(key)
        if not isinstance(val, dict):
            return {}
        return {str(k): v for k, v in val.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]

    @staticmethod
    def get_object_list(obj: dict[str, object], key: str) -> list[dict[str, object]]:
        val = obj.get(key)
        if not isinstance(val, list):
            return []
        items: list[dict[str, object]] = []
        for entry in val:  # pyright: ignore[reportUnknownVariableType]
            if isinstance(entry, dict):
                items.append({str(k): v for k, v in entry.items()})  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        return items


@final
@dataclass(frozen=True)
class SonarrCredentials:
    """Sonarr connection credentials loaded strictly from a `.env` file."""

    url: str
    api_key: str

    @classmethod
    def from_env_file(cls, env_path: Path) -> Self:
        if not env_path.is_file():
            raise ImporterError(f".env file not found: {env_path}")

        values = dotenv_values(env_path)
        url = (values.get("SONARR_URL") or "").strip().rstrip("/")
        api_key = (values.get("SONARR_API_KEY") or "").strip()

        missing: list[str] = []
        if not url:
            missing.append("SONARR_URL")
        if not api_key:
            missing.append("SONARR_API_KEY")
        if missing:
            raise ImporterError(
                f"Missing required key(s) in {env_path}: {', '.join(missing)}"
            )

        return cls(url=url, api_key=api_key)


@final
@dataclass(frozen=True)
class SonarrNamingConfig:
    """Subset of Sonarr `/api/v3/config/naming` response used for rendering."""

    rename_episodes: bool = True
    replace_illegal_characters: bool = True
    colon_replacement_format: int = 4
    custom_colon_replacement_format: str = ""
    multi_episode_style: int = 5
    standard_episode_format: str = (
        "{Series Title} - S{season:00}E{episode:00} - {Episode Title}"
    )
    daily_episode_format: str = "{Series Title} - {Air-Date} - {Episode Title}"
    anime_episode_format: str = (
        "{Series Title} - S{season:00}E{episode:00} - {Episode Title}"
    )
    series_folder_format: str = "{Series Title}"
    season_folder_format: str = "Season {season:00}"
    specials_folder_format: str = "Specials"

    def with_overrides(
        self,
        *,
        episode_format: str | None = None,
        season_format: str | None = None,
    ) -> Self:
        updated = self
        if episode_format is not None:
            updated = replace(
                updated,
                standard_episode_format=episode_format,
                daily_episode_format=episode_format,
                anime_episode_format=episode_format,
            )
        if season_format is not None:
            updated = replace(updated, season_folder_format=season_format)
        return updated

    @classmethod
    def from_json(cls, raw: str) -> Self:
        obj = JsonDecoder.parse_object(raw)
        return cls(
            rename_episodes=JsonDecoder.get_bool(obj, "renameEpisodes", True),
            replace_illegal_characters=JsonDecoder.get_bool(
                obj, "replaceIllegalCharacters", True
            ),
            colon_replacement_format=JsonDecoder.get_int(
                obj, "colonReplacementFormat", 4
            ),
            custom_colon_replacement_format=JsonDecoder.get_str(
                obj, "customColonReplacementFormat", ""
            ),
            multi_episode_style=JsonDecoder.get_int(obj, "multiEpisodeStyle", 5),
            standard_episode_format=JsonDecoder.get_str(
                obj,
                "standardEpisodeFormat",
                "{Series Title} - S{season:00}E{episode:00} - {Episode Title}",
            ),
            daily_episode_format=JsonDecoder.get_str(
                obj,
                "dailyEpisodeFormat",
                "{Series Title} - {Air-Date} - {Episode Title}",
            ),
            anime_episode_format=JsonDecoder.get_str(
                obj,
                "animeEpisodeFormat",
                "{Series Title} - S{season:00}E{episode:00} - {Episode Title}",
            ),
            series_folder_format=JsonDecoder.get_str(
                obj, "seriesFolderFormat", "{Series Title}"
            ),
            season_folder_format=JsonDecoder.get_str(
                obj, "seasonFolderFormat", "Season {season:00}"
            ),
            specials_folder_format=JsonDecoder.get_str(
                obj, "specialsFolderFormat", "Specials"
            ),
        )


@final
@dataclass(frozen=True)
class SonarrSeries:
    """Subset of Sonarr `/api/v3/series` response."""

    id: int
    title: str
    title_slug: str = ""
    year: int | None = None
    series_type: str = "standard"

    @classmethod
    def from_object(cls, obj: dict[str, object]) -> Self:
        return cls(
            id=JsonDecoder.get_req_int(obj, "id"),
            title=JsonDecoder.get_req_str(obj, "title"),
            title_slug=JsonDecoder.get_str(obj, "titleSlug", ""),
            year=JsonDecoder.get_opt_int(obj, "year"),
            series_type=JsonDecoder.get_str(obj, "seriesType", "standard"),
        )

    @classmethod
    def from_json(cls, raw: str) -> Self:
        return cls.from_object(JsonDecoder.parse_object(raw))

    @classmethod
    def list_from_json(cls, raw: str) -> list[Self]:
        return [cls.from_object(item) for item in JsonDecoder.parse_object_list(raw)]


@final
@dataclass(frozen=True)
class SonarrEpisode:
    """Subset of Sonarr `/api/v3/episode?seriesId={id}` item."""

    id: int
    season_number: int
    episode_number: int
    absolute_episode_number: int | None = None
    air_date: str | None = None
    title: str | None = None

    @classmethod
    def from_object(cls, obj: dict[str, object]) -> Self:
        return cls(
            id=JsonDecoder.get_req_int(obj, "id"),
            season_number=JsonDecoder.get_req_int(obj, "seasonNumber"),
            episode_number=JsonDecoder.get_req_int(obj, "episodeNumber"),
            absolute_episode_number=JsonDecoder.get_opt_int(
                obj, "absoluteEpisodeNumber"
            ),
            air_date=JsonDecoder.get_opt_str(obj, "airDate"),
            title=JsonDecoder.get_opt_str(obj, "title"),
        )

    @classmethod
    def list_from_json(cls, raw: str) -> list[Self]:
        return [cls.from_object(item) for item in JsonDecoder.parse_object_list(raw)]

    def usable_title(self) -> str | None:
        if self.title is None:
            return None
        stripped = self.title.strip()
        if not stripped or stripped.upper() == "TBA":
            return None
        return stripped


@final
@dataclass(frozen=True)
class YtDlpInfo:
    """Subset of fields from a yt-dlp `.info.json` metadata file."""

    id: str = ""
    title: str = ""
    fulltitle: str = ""
    upload_date: str | None = None
    release_date: str | None = None
    timestamp: int | None = None
    ext: str | None = None
    width: int | None = None
    height: int | None = None
    vcodec: str | None = None
    acodec: str | None = None
    audio_channels: float | None = None
    dynamic_range: str | None = None
    language: str | None = None

    @classmethod
    def from_json(cls, raw: str) -> Self:
        obj = JsonDecoder.parse_object(raw)
        return cls(
            id=JsonDecoder.get_str(obj, "id", ""),
            title=JsonDecoder.get_str(obj, "title", ""),
            fulltitle=JsonDecoder.get_str(obj, "fulltitle", ""),
            upload_date=JsonDecoder.get_opt_str(obj, "upload_date"),
            release_date=JsonDecoder.get_opt_str(obj, "release_date"),
            timestamp=JsonDecoder.get_opt_int(obj, "timestamp"),
            ext=JsonDecoder.get_opt_str(obj, "ext"),
            width=JsonDecoder.get_opt_int(obj, "width"),
            height=JsonDecoder.get_opt_int(obj, "height"),
            vcodec=JsonDecoder.get_opt_str(obj, "vcodec"),
            acodec=JsonDecoder.get_opt_str(obj, "acodec"),
            audio_channels=JsonDecoder.get_opt_float(obj, "audio_channels"),
            dynamic_range=JsonDecoder.get_opt_str(obj, "dynamic_range"),
            language=JsonDecoder.get_opt_str(obj, "language"),
        )

    def effective_upload_date(self) -> str:
        for candidate in (self.upload_date, self.release_date):
            val = (candidate or "").strip()
            if re.fullmatch(r"\d{8}", val):
                return val
        return ""

    def formatted_air_date(self) -> str:
        raw = self.effective_upload_date()
        if re.fullmatch(r"\d{8}", raw):
            return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
        return ""

    def effective_title(self) -> str:
        return (self.title or self.fulltitle or "").strip()


@final
@dataclass(frozen=True)
class FfprobeDisposition:
    attached_pic: int = 0


@final
@dataclass(frozen=True)
class FfprobeSideData:
    side_data_type: str = ""


@final
@dataclass(frozen=True)
class FfprobeTags:
    language: str = ""


@final
@dataclass(frozen=True)
class FfprobeStream:
    codec_type: str = ""
    codec_name: str = ""
    height: int | None = None
    channels: int | None = None
    bits_per_raw_sample: str | int | None = None
    pix_fmt: str = ""
    color_transfer: str = ""
    disposition: FfprobeDisposition = field(default_factory=FfprobeDisposition)
    side_data_list: tuple[FfprobeSideData, ...] = ()
    tags: FfprobeTags = field(default_factory=FfprobeTags)

    @classmethod
    def from_object(cls, obj: dict[str, object]) -> Self:
        disp_obj = JsonDecoder.get_object(obj, "disposition")
        tags_obj = JsonDecoder.get_object(obj, "tags")
        raw_sd = JsonDecoder.get_object_list(obj, "side_data_list")
        raw_bits = obj.get("bits_per_raw_sample")
        bits: str | int | None = None
        if isinstance(raw_bits, str) or (
            isinstance(raw_bits, int) and not isinstance(raw_bits, bool)
        ):
            bits = raw_bits
        return cls(
            codec_type=JsonDecoder.get_str(obj, "codec_type"),
            codec_name=JsonDecoder.get_str(obj, "codec_name"),
            height=JsonDecoder.get_opt_int(obj, "height"),
            channels=JsonDecoder.get_opt_int(obj, "channels"),
            bits_per_raw_sample=bits,
            pix_fmt=JsonDecoder.get_str(obj, "pix_fmt"),
            color_transfer=JsonDecoder.get_str(obj, "color_transfer"),
            disposition=FfprobeDisposition(
                attached_pic=JsonDecoder.get_int(disp_obj, "attached_pic", 0)
            ),
            side_data_list=tuple(
                FfprobeSideData(
                    side_data_type=JsonDecoder.get_str(sd, "side_data_type")
                )
                for sd in raw_sd
            ),
            tags=FfprobeTags(language=JsonDecoder.get_str(tags_obj, "language")),
        )


@final
@dataclass(frozen=True)
class FfprobeOutput:
    streams: tuple[FfprobeStream, ...] = ()

    @classmethod
    def from_json(cls, raw: str) -> Self:
        obj = JsonDecoder.parse_object(raw)
        raw_streams = JsonDecoder.get_object_list(obj, "streams")
        return cls(
            streams=tuple(FfprobeStream.from_object(s) for s in raw_streams)
        )


@final
@dataclass
class MediaInfo:
    """Normalized media stream properties used by Sonarr naming tokens."""

    quality_full: str = ""
    video_codec: str = ""
    video_bit_depth: str = ""
    video_dynamic_range: str = ""
    audio_codec: str = ""
    audio_channels: str = ""
    audio_languages: list[str] = field(default_factory=list)


@final
@dataclass(frozen=True)
class BundleFile:
    """A single discovered file belonging to an episode bundle."""

    path: Path
    is_recognized_media: bool


@final
@dataclass
class EpisodeBundle:
    """A yt-dlp `.info.json` entry and its sibling files in the same folder."""

    info_path: Path
    parent_dir: Path
    base_stem: str
    info: YtDlpInfo
    primary_video: Path | None
    files: list[BundleFile]
    season: int = 1
    episode: int = 1
    absolute: int | None = None
    episode_title: str = ""
    air_date: str = ""
    media_info: MediaInfo = field(default_factory=MediaInfo)


@final
@dataclass(frozen=True)
class MoveOperation:
    src: Path
    dst: Path
    kind: Literal["organized", "leftover"]
    reason: str = ""


@final
@dataclass(frozen=True)
class ImportPlan:
    operations: list[MoveOperation]
    warnings: list[str]


@final
@dataclass(frozen=True)
class LiteralSegment:
    text: str


@final
@dataclass(frozen=True)
class TokenSegment:
    prefix: str
    value: str
    suffix: str


TemplateSegment = LiteralSegment | TokenSegment


@final
class CliNamespace(argparse.Namespace):
    """Explicitly typed argparse namespace for CLI flags."""

    target_dir: Path | None = None
    env_path: Path = Path(".env")
    sonarr_slug: str | None = None
    series_title: str | None = None
    series_year: int | None = None
    season_mode: Literal["single", "year"] = "single"
    season_start: int = 1
    episode_start: int = 1
    episode_format: str | None = None
    season_format: str | None = None
    include: list[str] | None = None
    exclude: list[str] | None = None
    dry_run: bool = False
    interactive: bool = False
    no_ffprobe: bool = False


@final
@dataclass(frozen=True)
class CliOptions:
    """Immutable validated CLI options."""

    target_dir: Path
    env_path: Path
    sonarr_slug: str | None
    series_title: str | None
    series_year: int | None
    season_mode: Literal["single", "year"]
    season_start: int
    episode_start: int
    episode_format: str | None
    season_format: str | None
    include_patterns: tuple[str, ...]
    exclude_patterns: tuple[str, ...]
    dry_run: bool
    interactive: bool
    use_ffprobe: bool


@final
class SonarrClient:
    """Minimal Sonarr API v3 client using the OS certificate trust store."""

    _config: SonarrCredentials
    _client: httpx.Client

    def __init__(self, config: SonarrCredentials, timeout: float = 30.0) -> None:
        self._config = config
        ssl_ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self._client = httpx.Client(
            base_url=config.url,
            headers={"X-Api-Key": config.api_key},
            verify=ssl_ctx,
            timeout=timeout,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _get_text(self, path: str, params: dict[str, int | str] | None = None) -> str:
        try:
            resp = self._client.get(path, params=params)
            _ = resp.raise_for_status()
            return resp.text
        except httpx.HTTPStatusError as exc:
            raise ImporterError(
                f"Sonarr API request failed: GET {path} returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            raise ImporterError(
                f"Sonarr API request failed: GET {path} ({exc})"
            ) from exc

    def get_naming_config(self) -> SonarrNamingConfig:
        raw = self._get_text("/api/v3/config/naming")
        try:
            return SonarrNamingConfig.from_json(raw)
        except PayloadError as exc:
            raise ImporterError(f"Invalid Sonarr naming config payload: {exc}") from exc

    @staticmethod
    def normalize_slug(value: str) -> str:
        raw = value.strip().rstrip("/")
        if "://" in raw:
            raw = urlparse(raw).path.rstrip("/")
        match = re.search(r"(?:^|/)series/([^/]+)$", raw, re.IGNORECASE)
        slug = match.group(1) if match else raw.strip("/")
        if not slug or "/" in slug:
            raise ImporterError(f"Invalid Sonarr series slug: {value!r}")
        return slug

    def get_series_by_slug(self, slug: str) -> SonarrSeries:
        target = self.normalize_slug(slug)
        raw = self._get_text("/api/v3/series")
        try:
            series_list = SonarrSeries.list_from_json(raw)
        except PayloadError as exc:
            raise ImporterError(
                f"Invalid Sonarr series list payload: {exc}"
            ) from exc
        for series in series_list:
            if series.title_slug.lower() == target.lower():
                return series
        raise ImporterError(f"No Sonarr series found with slug '{target}'.")

    def get_episodes(self, series_id: int) -> list[SonarrEpisode]:
        raw = self._get_text("/api/v3/episode", params={"seriesId": series_id})
        try:
            return SonarrEpisode.list_from_json(raw)
        except PayloadError as exc:
            raise ImporterError(
                f"Invalid Sonarr episodes payload for series ID {series_id}: {exc}"
            ) from exc


@final
class MediaProber:
    """Extract and normalize media stream info from ffprobe and/or YtDlpInfo."""

    use_ffprobe: bool

    def __init__(self, use_ffprobe: bool = True) -> None:
        self.use_ffprobe = use_ffprobe

    @staticmethod
    def normalize_video_codec(codec: str | None) -> str:
        if not codec:
            return ""
        c = codec.strip().lower()
        if c == "none":
            return ""
        if c.startswith("vp9"):
            return "VP9"
        if c.startswith("vp8"):
            return "VP8"
        if c.startswith(("av1", "av01")):
            return "AV1"
        if c.startswith(("h264", "avc", "x264")):
            return "x264"
        if c.startswith(("hevc", "h265", "hev1", "hvc1", "x265")):
            return "x265"
        return codec.strip().upper()

    @staticmethod
    def normalize_audio_codec(codec: str | None) -> str:
        if not codec:
            return ""
        c = codec.strip().lower()
        if c == "none":
            return ""
        if c.startswith("opus"):
            return "Opus"
        if c.startswith(("aac", "mp4a")):
            return "AAC"
        if c.startswith(("eac3", "ec-3", "e-ac-3")):
            return "EAC3"
        if c.startswith(("ac3", "ac-3")):
            return "AC3"
        if c.startswith("flac"):
            return "FLAC"
        if c.startswith("mp3"):
            return "MP3"
        if c.startswith("vorbis"):
            return "Vorbis"
        if c.startswith("dts"):
            return "DTS"
        return codec.strip().upper()

    @staticmethod
    def normalize_audio_channels(channels: float | str | None) -> str:
        if channels is None or channels == "":
            return ""
        try:
            n = int(float(channels))
        except (TypeError, ValueError):
            return ""
        if n <= 0:
            return ""
        return {1: "1.0", 2: "2.0", 6: "5.1", 8: "7.1"}.get(n, f"{n}.0")

    @staticmethod
    def normalize_quality(height: float | str | None) -> str:
        if height is None or height == "":
            return ""
        try:
            h = int(float(height))
        except (TypeError, ValueError):
            return ""
        if h <= 0:
            return ""
        if h >= 2160:
            return "WEBDL-2160p"
        if h >= 1080:
            return "WEBDL-1080p"
        if h >= 720:
            return "WEBDL-720p"
        if h >= 480:
            return "WEBDL-480p"
        return f"WEBDL-{h}p"

    @staticmethod
    def normalize_language_code(lang: str | None) -> str:
        if not lang:
            return ""
        key = lang.strip().lower()
        if key in ISO_LANG_SHORT:
            return ISO_LANG_SHORT[key]
        return key[:2].upper() if len(key) >= 2 else ""

    @staticmethod
    def _infer_bit_depth(stream: FfprobeStream) -> str:
        raw = stream.bits_per_raw_sample
        if raw is not None:
            raw_str = str(raw)
            if raw_str.isdigit() and int(raw_str) > 0:
                return str(int(raw_str))
        pix_fmt = stream.pix_fmt.lower()
        if "12" in pix_fmt:
            return "12"
        if "10" in pix_fmt:
            return "10"
        if pix_fmt:
            return "8"
        return ""

    @staticmethod
    def _infer_hdr(stream: FfprobeStream, info: YtDlpInfo) -> str:
        for entry in stream.side_data_list:
            sd_type = entry.side_data_type.lower()
            if "dovi" in sd_type or "dolby vision" in sd_type:
                return "DV"

        transfer = stream.color_transfer.lower()
        if transfer == "smpte2084":
            return "HDR10"
        if transfer == "arib-std-b67":
            return "HLG"

        dr = (info.dynamic_range or "").strip().upper()
        if dr and dr != "SDR":
            return dr
        return ""

    def probe(self, video_path: Path | None, info: YtDlpInfo) -> MediaInfo:
        dr_from_info = (info.dynamic_range or "").strip().upper()
        result = MediaInfo(
            quality_full=self.normalize_quality(info.height),
            video_codec=self.normalize_video_codec(info.vcodec),
            video_dynamic_range=(
                dr_from_info if dr_from_info and dr_from_info != "SDR" else ""
            ),
            audio_codec=self.normalize_audio_codec(info.acodec),
            audio_channels=self.normalize_audio_channels(info.audio_channels),
        )
        json_lang = self.normalize_language_code(info.language)
        if json_lang:
            result.audio_languages = [json_lang]

        if not self.use_ffprobe or video_path is None or not video_path.is_file():
            return result

        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            return result

        try:
            proc = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-print_format",
                    "json",
                    "-show_streams",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return result
            parsed = FfprobeOutput.from_json(proc.stdout)
        except (OSError, PayloadError):
            return result

        video_stream = next(
            (
                s
                for s in parsed.streams
                if s.codec_type == "video" and not s.disposition.attached_pic
            ),
            None,
        )
        audio_streams = [s for s in parsed.streams if s.codec_type == "audio"]

        if video_stream is not None:
            vcodec = self.normalize_video_codec(video_stream.codec_name)
            if vcodec:
                result.video_codec = vcodec
            quality = self.normalize_quality(video_stream.height)
            if quality:
                result.quality_full = quality
            result.video_bit_depth = self._infer_bit_depth(video_stream)
            result.video_dynamic_range = self._infer_hdr(video_stream, info)

        if audio_streams:
            first_audio = audio_streams[0]
            acodec = self.normalize_audio_codec(first_audio.codec_name)
            if acodec:
                result.audio_codec = acodec
            achannels = self.normalize_audio_channels(first_audio.channels)
            if achannels:
                result.audio_channels = achannels
            langs: list[str] = []
            for stream in audio_streams:
                lang = self.normalize_language_code(stream.tags.language)
                if lang and lang not in langs:
                    langs.append(lang)
            if langs:
                result.audio_languages = langs

        return result


@final
class TitleSanitizer:
    """Clean, truncate, and sanitize series/episode titles for filenames."""

    @staticmethod
    def apply_colon_replacement(
        text: str, fmt_mode: int, custom_replacement: str = ""
    ) -> str:
        if ":" not in text:
            return text
        if fmt_mode == 0:
            return text.replace(":", "")
        if fmt_mode == 1:
            return text.replace(":", "-")
        if fmt_mode == 2:
            return text.replace(":", " -")
        if fmt_mode == 3:
            return text.replace(":", " - ")
        if fmt_mode == 4:
            replaced = re.sub(r"\s*:\s+", " - ", text)
            return replaced.replace(":", "-")
        if fmt_mode == 5:
            return text.replace(":", custom_replacement)
        return text.replace(":", "-")

    @staticmethod
    def _strip_emojis_and_controls(text: str) -> str:
        out: list[str] = []
        for ch in text:
            cat = unicodedata.category(ch)
            if cat in {"So", "Sk", "Cf", "Cs", "Co", "Cc"}:
                out.append(" ")
            elif ord(ch) in {0xFE0F, 0xFE0E, 0x200D}:
                continue
            else:
                out.append(ch)
        return "".join(out)

    @classmethod
    def clean_title(cls, text: str) -> str:
        """Clean a title similarly to Sonarr CleanTitle tokens while retaining Unicode letters."""
        if not text:
            return ""
        s = text.replace("&", "and")
        s = CLEAN_TITLE_DELETE_RE.sub("", s)
        s = cls._strip_emojis_and_controls(s)
        s = CLEAN_TITLE_SEPARATORS_RE.sub(" ", s)
        s = re.sub(r"\s+", " ", s).strip()
        return s

    @staticmethod
    def truncate_title(text: str, limit: int | None) -> str:
        """Truncate text to at most `limit` characters, preferring word boundaries."""
        if limit is None or limit <= 0 or len(text) <= limit:
            return text
        if limit <= 3:
            return text[:limit]
        budget = limit - 3
        cut = text[:budget]
        space_idx = cut.rfind(" ")
        if space_idx > budget // 2:
            cut = cut[:space_idx]
        cut = cut.rstrip(" .,-_")
        return f"{cut}..."

    @classmethod
    def sanitize_filename_component(
        cls,
        text: str,
        replace_illegal: bool = True,
        colon_mode: int = 4,
        custom_colon: str = "",
    ) -> str:
        s = cls.apply_colon_replacement(text, colon_mode, custom_colon)
        if replace_illegal:
            s = ILLEGAL_CHARS_RE.sub("", s)
        s = re.sub(r"\s+", " ", s).strip()
        return s.rstrip(" .")

    @staticmethod
    def strip_series_year(title: str) -> str:
        return TRAILING_YEAR_RE.sub("", title).strip()


@final
class FileFilter:
    """Evaluate --include and --exclude glob rules."""

    include_patterns: tuple[str, ...]
    exclude_patterns: tuple[str, ...]

    def __init__(
        self,
        include_patterns: tuple[str, ...] = (),
        exclude_patterns: tuple[str, ...] = (),
    ) -> None:
        self.include_patterns = include_patterns
        self.exclude_patterns = exclude_patterns

    @staticmethod
    def _matches_any(
        patterns: tuple[str, ...], filename: str, rel_posix: str
    ) -> bool:
        fn_l = filename.lower()
        rel_l = rel_posix.lower()
        for pat in patterns:
            pat_l = pat.lower()
            if fnmatch.fnmatch(fn_l, pat_l) or fnmatch.fnmatch(rel_l, pat_l):
                return True
        return False

    def classify(
        self,
        path: Path,
        target_dir: Path,
        *,
        is_recognized_media: bool,
    ) -> tuple[bool, str]:
        """Return (should_organize, leftover_reason)."""
        rel_posix = path.relative_to(target_dir).as_posix()

        if self.exclude_patterns and self._matches_any(
            self.exclude_patterns, path.name, rel_posix
        ):
            return False, "matched --exclude"

        if self.include_patterns:
            if self._matches_any(self.include_patterns, path.name, rel_posix):
                return True, ""
            return False, "did not match --include"

        if not is_recognized_media:
            return False, "unclaimed file in episode folder"

        return True, ""


@final
class MediaScanner:
    """Discover yt-dlp `.info.json` episode bundles and unclaimed files."""

    target_dir: Path

    def __init__(self, target_dir: Path) -> None:
        self.target_dir = target_dir

    def _is_top_level_jellyfin_asset(self, path: Path) -> bool:
        if path.parent != self.target_dir:
            return False
        name_l = path.name.lower()
        return name_l in TOP_LEVEL_JELLYFIN_FILES or bool(SEASON_ART_RE.match(name_l))

    def scan(self) -> tuple[list[EpisodeBundle], list[Path]]:
        """Return (chronologically sorted bundles, standalone unclaimed files)."""
        info_files: list[Path] = []
        for path in sorted(self.target_dir.rglob("*.info.json")):
            rel = path.relative_to(self.target_dir)
            if LEFTOVERS_DIRNAME in rel.parts:
                continue
            info_files.append(path)

        bundles: list[EpisodeBundle] = []
        claimed_files: set[Path] = set()

        for info_path in info_files:
            try:
                raw = info_path.read_text(encoding="utf-8")
                info = YtDlpInfo.from_json(raw)
            except (OSError, PayloadError) as exc:
                raise ImporterError(f"Failed to read {info_path}: {exc}") from exc

            base_stem = info_path.name[: -len(".info.json")]
            parent = info_path.parent
            info_ext = (info.ext or "").strip().lstrip(".").lower()

            siblings = sorted(p for p in parent.iterdir() if p.is_file())
            primary_video: Path | None = None
            if info_ext:
                candidate = parent / f"{base_stem}.{info_ext}"
                if candidate.is_file():
                    primary_video = candidate

            if primary_video is None:
                fallback_video: Path | None = None
                for sib in siblings:
                    if (
                        sib.name.startswith(f"{base_stem}.")
                        and sib.suffix.lower() in VIDEO_EXTENSIONS
                    ):
                        suffix_part = sib.name[len(base_stem) :]
                        if suffix_part.count(".") == 1:
                            primary_video = sib
                            break
                        if fallback_video is None:
                            fallback_video = sib
                if primary_video is None:
                    primary_video = fallback_video

            bundle_files: list[BundleFile] = []
            prefix = f"{base_stem}."
            for sib in siblings:
                if not sib.name.startswith(prefix) or sib in claimed_files:
                    continue

                suffix_part = sib.name[len(base_stem) :]
                ext_lower = sib.suffix.lower()
                is_info = suffix_part.lower() == ".info.json"
                is_video = ext_lower in VIDEO_EXTENSIONS
                is_thumb = (
                    ext_lower in IMAGE_EXTENSIONS and suffix_part.count(".") == 1
                )
                is_sub = ext_lower in SUBTITLE_EXTENSIONS

                if is_info or is_video or is_thumb or is_sub:
                    bundle_files.append(
                        BundleFile(
                            path=sib,
                            is_recognized_media=True,
                        )
                    )
                    claimed_files.add(sib)

            bundles.append(
                EpisodeBundle(
                    info_path=info_path,
                    parent_dir=parent,
                    base_stem=base_stem,
                    info=info,
                    primary_video=primary_video,
                    files=bundle_files,
                )
            )

        # Sort chronologically without hardcoded timezone adjustments.
        bundles.sort(
            key=lambda b: (
                b.info.effective_upload_date() or "99999999",
                b.info.timestamp or 0,
                str(b.info_path),
            )
        )

        standalone_files: list[Path] = []
        episode_dirs = {b.parent_dir for b in bundles if b.parent_dir != self.target_dir}
        for ep_dir in sorted(episode_dirs):
            for sib in sorted(ep_dir.iterdir()):
                if not sib.is_file() or sib in claimed_files:
                    continue
                if self._is_top_level_jellyfin_asset(sib):
                    continue
                standalone_files.append(sib)
                claimed_files.add(sib)

        return bundles, standalone_files


@final
class EpisodeAssigner:
    """Resolve series metadata and assign season/episode numbers and titles."""

    @staticmethod
    def extract_episode_number_from_title(title: str) -> int | None:
        match = EP_NUM_RE.search(title)
        return int(match.group(1)) if match else None

    @staticmethod
    def resolve_series_metadata(
        target_dir: Path,
        bundles: list[EpisodeBundle],
        title_override: str | None = None,
        year_override: int | None = None,
    ) -> tuple[str, int | None]:
        raw_name = target_dir.name
        match = TRAILING_YEAR_RE.search(raw_name)
        parsed_year = int(match.group(1)) if match else None
        parsed_title = (
            TitleSanitizer.strip_series_year(raw_name) if match else raw_name
        )

        title = title_override if title_override is not None else parsed_title
        year = year_override if year_override is not None else parsed_year
        if year is None:
            years = [
                int(raw_date[:4])
                for bundle in bundles
                if (raw_date := bundle.info.effective_upload_date())
                and len(raw_date) >= 4
                and raw_date[:4].isdigit()
            ]
            year = min(years) if years else None
        return title, year

    @staticmethod
    def assign_from_info(
        bundles: list[EpisodeBundle],
        season_mode: Literal["single", "year"] = "single",
        season_start: int = 1,
        episode_start: int = 1,
    ) -> None:
        year_counters: dict[int, int] = {}
        for idx, bundle in enumerate(bundles):
            upload_date = bundle.info.effective_upload_date()
            bundle.air_date = bundle.info.formatted_air_date()
            bundle.episode_title = bundle.info.effective_title()
            bundle.absolute = episode_start + idx

            if season_mode == "year":
                year = (
                    int(upload_date[:4])
                    if len(upload_date) >= 4 and upload_date[:4].isdigit()
                    else season_start
                )
                count = year_counters.get(year, episode_start)
                bundle.season = year
                bundle.episode = count
                year_counters[year] = count + 1
            else:
                bundle.season = season_start
                bundle.episode = episode_start + idx

    @classmethod
    def assign_from_sonarr(
        cls,
        bundles: list[EpisodeBundle],
        sonarr_episodes: list[SonarrEpisode],
        season_start: int = 1,
    ) -> list[str]:
        """Match local bundles against Sonarr episodes, extrapolating unmatched items."""
        warnings: list[str] = []
        claimed_ids: set[int] = set()
        matched: dict[int, SonarrEpisode] = {}

        # Pass 1: exact airDate match (no timezone adjustment).
        for idx, bundle in enumerate(bundles):
            air_date = bundle.info.formatted_air_date()
            bundle.air_date = air_date
            if not air_date:
                continue
            candidates = [
                se
                for se in sonarr_episodes
                if se.id not in claimed_ids and se.air_date == air_date
            ]
            if candidates:
                candidates.sort(
                    key=lambda se: (
                        0 if se.season_number > 0 else 1,
                        se.season_number,
                        se.episode_number,
                    )
                )
                chosen = candidates[0]
                matched[idx] = chosen
                claimed_ids.add(chosen.id)

        # Pass 2: EP. N / Episode N fallback for unmatched items.
        for idx, bundle in enumerate(bundles):
            if idx in matched:
                continue
            local_title = bundle.info.effective_title()
            ep_num = cls.extract_episode_number_from_title(local_title)
            if ep_num is None:
                continue

            title_candidates = [
                se
                for se in sonarr_episodes
                if se.id not in claimed_ids
                and cls.extract_episode_number_from_title(se.title or "") == ep_num
            ]
            chosen_fallback: SonarrEpisode | None = None
            if title_candidates:
                title_candidates.sort(
                    key=lambda se: (
                        0 if se.season_number > 0 else 1,
                        se.season_number,
                    )
                )
                chosen_fallback = title_candidates[0]
            else:
                num_candidates = [
                    se
                    for se in sonarr_episodes
                    if se.id not in claimed_ids
                    and se.season_number > 0
                    and se.episode_number == ep_num
                ]
                if len(num_candidates) == 1:
                    chosen_fallback = num_candidates[0]

            if chosen_fallback is not None:
                matched[idx] = chosen_fallback
                claimed_ids.add(chosen_fallback.id)

        non_special_seasons = [
            se.season_number for se in sonarr_episodes if se.season_number > 0
        ]
        uses_year_seasons = any(s >= 1900 for s in non_special_seasons)
        max_existing_season = (
            max(non_special_seasons) if non_special_seasons else season_start
        )

        season_max_ep: dict[int, int] = {}
        for se in sonarr_episodes:
            season_max_ep[se.season_number] = max(
                season_max_ep.get(se.season_number, 0),
                se.episode_number,
            )

        for idx, bundle in enumerate(bundles):
            local_title = bundle.info.effective_title()
            if idx in matched:
                se = matched[idx]
                bundle.season = se.season_number
                bundle.episode = se.episode_number
                bundle.absolute = (
                    se.absolute_episode_number
                    if se.absolute_episode_number is not None
                    else idx + 1
                )
                sonarr_title = se.usable_title()
                bundle.episode_title = (
                    sonarr_title if sonarr_title is not None else local_title
                )
                if not bundle.air_date and se.air_date:
                    bundle.air_date = se.air_date
            else:
                upload_date = bundle.info.effective_upload_date()
                if (
                    uses_year_seasons
                    and len(upload_date) >= 4
                    and upload_date[:4].isdigit()
                ):
                    season = int(upload_date[:4])
                else:
                    season = max_existing_season
                next_ep = season_max_ep.get(season, 0) + 1
                season_max_ep[season] = next_ep
                bundle.season = season
                bundle.episode = next_ep
                bundle.absolute = idx + 1
                bundle.episode_title = local_title
                warnings.append(
                    f"Unmatched in Sonarr ({bundle.air_date or 'no date'}): "
                    + f"'{bundle.base_stem}' -> extrapolated to S{season:02d}E{next_ep:02d}"
                )

        return warnings


@final
class SonarrNamingFormatter:
    """Render Sonarr v3 episode and folder naming format strings."""

    config: SonarrNamingConfig
    replace_illegal: bool
    colon_mode: int
    custom_colon: str

    def __init__(self, config: SonarrNamingConfig) -> None:
        self.config = config
        self.replace_illegal = config.replace_illegal_characters
        self.colon_mode = config.colon_replacement_format
        self.custom_colon = config.custom_colon_replacement_format

    def episode_template(self, series_type: str = "standard") -> str:
        st = (series_type or "standard").strip().lower()
        if st == "daily":
            return self.config.daily_episode_format
        if st == "anime":
            return self.config.anime_episode_format
        return self.config.standard_episode_format

    def _render_path_segments(
        self,
        template: str,
        tokens: dict[str, str],
        nums: dict[str, int | None],
        *,
        allow_empty: bool = False,
    ) -> Path:
        raw_parts = [p for p in re.split(r"[/\\]+", template.strip()) if p]
        if not raw_parts:
            if allow_empty:
                return Path(".")
            raise ImporterError(f"Format template produced an empty path: {template!r}")

        sanitized_parts: list[str] = []
        for part in raw_parts:
            rendered = self._render_template(part, tokens, nums)
            rendered = re.sub(r"\[\s*(?:bit)?\s*\]", "", rendered)
            cleaned = TitleSanitizer.sanitize_filename_component(
                rendered,
                self.replace_illegal,
                self.colon_mode,
                self.custom_colon,
            )
            if cleaned in {"", ".", ".."}:
                continue
            sanitized_parts.append(cleaned)

        if not sanitized_parts:
            if allow_empty:
                return Path(".")
            raise ImporterError(f"Format template produced an empty path: {template!r}")
        return Path(*sanitized_parts)

    def render_season_folder(self, season: int) -> Path:
        if season == 0:
            return self._render_path_segments(
                self.config.specials_folder_format,
                {},
                {},
                allow_empty=True,
            )
        return self._render_path_segments(
            self.config.season_folder_format,
            {"season": str(season)},
            {"season": season},
            allow_empty=True,
        )

    def render_episode_path(
        self,
        series_title: str,
        series_year: int | None,
        episode: EpisodeBundle,
        series_type: str = "standard",
    ) -> Path:
        template = self.episode_template(series_type)
        base_series_title = TitleSanitizer.strip_series_year(series_title)
        year_str = str(series_year) if series_year else ""
        title_year = (
            f"{base_series_title} ({year_str})" if year_str else base_series_title
        )
        clean_series_no_year = TitleSanitizer.clean_title(base_series_title)
        clean_series_year = (
            f"{clean_series_no_year} ({year_str})" if year_str else clean_series_no_year
        )

        raw_ep_title = episode.episode_title
        mi = episode.media_info
        langs = "+".join(mi.audio_languages)

        tokens: dict[str, str] = {
            "series title": base_series_title,
            "series titlewithoutyear": base_series_title,
            "series titleyear": title_year,
            "series cleantitle": clean_series_no_year,
            "series cleantitlewithoutyear": clean_series_no_year,
            "series cleantitleyear": clean_series_year,
            "series year": year_str,
            "season": str(episode.season),
            "episode": str(episode.episode),
            "absolute": str(episode.absolute) if episode.absolute is not None else "",
            "air-date": episode.air_date,
            "episode title": raw_ep_title,
            "episode cleantitle": TitleSanitizer.clean_title(raw_ep_title),
            "custom formats": "",
            "quality full": mi.quality_full,
            "quality title": mi.quality_full,
            "mediainfo audiocodec": mi.audio_codec,
            "mediainfo audiochannels": mi.audio_channels,
            "mediainfo audiolanguages": langs,
            "mediainfo videodynamicrange": mi.video_dynamic_range,
            "mediainfo videodynamicrangetype": mi.video_dynamic_range,
            "mediainfo videocodec": mi.video_codec,
            "mediainfo videobitdepth": mi.video_bit_depth,
            # Option A: always omit Release Group for yt-dlp imports.
            "release group": "",
        }
        nums: dict[str, int | None] = {
            "season": episode.season,
            "episode": episode.episode,
            "absolute": episode.absolute,
        }
        return self._render_path_segments(template, tokens, nums, allow_empty=False)

    @staticmethod
    def _parse_token_expr(expr: str) -> tuple[str, str, str, str]:
        expr_lower = expr.lower()
        for name in _KNOWN_TOKENS:
            name_lower = name.lower()
            idx = expr_lower.find(name_lower)
            if idx != -1:
                prefix = expr[:idx]
                rest = expr[idx + len(name) :]
                fmt = ""
                suffix = rest
                if rest.startswith(":"):
                    match = re.match(r":([+-]?\d+)(.*)$", rest)
                    if match:
                        fmt = match.group(1)
                        suffix = match.group(2)
                return prefix, name_lower, fmt, suffix
        return "", expr_lower.strip(), "", ""

    @staticmethod
    def _format_token_value(
        token_name: str,
        fmt: str,
        tokens: dict[str, str],
        nums: dict[str, int | None],
    ) -> str:
        if token_name in nums:
            num = nums[token_name]
            if num is None:
                return ""
            if fmt and re.fullmatch(r"0+", fmt):
                return f"{num:0{len(fmt)}d}"
            return str(num)

        value = tokens.get(token_name, "")
        if not value:
            return ""
        if fmt and re.fullmatch(r"-?\d+", fmt):
            return TitleSanitizer.truncate_title(value, abs(int(fmt)))
        return value

    def _render_template(
        self,
        template: str,
        tokens: dict[str, str],
        nums: dict[str, int | None],
    ) -> str:
        segments: list[TemplateSegment] = []
        pos = 0
        for match in re.finditer(r"\{([^{}]+)\}", template):
            if match.start() > pos:
                segments.append(LiteralSegment(template[pos : match.start()]))
            prefix, name, fmt, suffix = self._parse_token_expr(match.group(1))
            value = self._format_token_value(name, fmt, tokens, nums)
            segments.append(TokenSegment(prefix=prefix, value=value, suffix=suffix))
            pos = match.end()
        if pos < len(template):
            segments.append(LiteralSegment(template[pos:]))

        out: list[str] = []
        idx = 0
        while idx < len(segments):
            seg = segments[idx]
            if isinstance(seg, LiteralSegment):
                out.append(seg.text)
                idx += 1
                continue

            if seg.prefix == "[" and "]" not in seg.suffix:
                group_items: list[tuple[str, str, str]] = [("", seg.value, seg.suffix)]
                lookahead = idx + 1
                closed = False
                trailing = ""
                while lookahead < len(segments):
                    next_seg = segments[lookahead]
                    if not isinstance(next_seg, TokenSegment):
                        break
                    if "]" in next_seg.suffix:
                        end_idx = next_seg.suffix.index("]")
                        group_items.append(
                            (next_seg.prefix, next_seg.value, next_seg.suffix[:end_idx])
                        )
                        trailing = next_seg.suffix[end_idx + 1 :]
                        closed = True
                        lookahead += 1
                        break
                    group_items.append(
                        (next_seg.prefix, next_seg.value, next_seg.suffix)
                    )
                    lookahead += 1

                if closed:
                    non_empty = [
                        (gp, gv, gs) for (gp, gv, gs) in group_items if gv != ""
                    ]
                    if non_empty:
                        buf: list[str] = ["["]
                        for item_idx, (gp, gv, gs) in enumerate(non_empty):
                            prefix_part = gp.lstrip(" ") if item_idx == 0 else gp
                            buf.append(f"{prefix_part}{gv}{gs}")
                        buf.append("]")
                        buf.append(trailing)
                        out.append("".join(buf))
                    idx = lookahead
                    continue

            if seg.value:
                out.append(f"{seg.prefix}{seg.value}{seg.suffix}")
            idx += 1

        return "".join(out)


@final
class LibraryOrganizer:
    """Build, validate, execute, and report an in-place library reorganization plan."""

    target_dir: Path
    formatter: SonarrNamingFormatter
    file_filter: FileFilter
    prober: MediaProber

    def __init__(
        self,
        target_dir: Path,
        formatter: SonarrNamingFormatter,
        file_filter: FileFilter,
        prober: MediaProber,
    ) -> None:
        self.target_dir = target_dir
        self.formatter = formatter
        self.file_filter = file_filter
        self.prober = prober

    def plan(
        self,
        series_title: str,
        series_year: int | None,
        series_type: str,
        bundles: list[EpisodeBundle],
        standalone_files: list[Path],
        warnings: list[str],
    ) -> ImportPlan:
        ops: list[MoveOperation] = []
        leftovers_root = self.target_dir / LEFTOVERS_DIRNAME

        for bundle in tqdm(
            bundles,
            desc="Probing media",
            unit="ep",
            dynamic_ncols=True,
        ):
            bundle.media_info = self.prober.probe(bundle.primary_video, bundle.info)
            season_folder = self.formatter.render_season_folder(bundle.season)
            rel_ep_path = self.formatter.render_episode_path(
                series_title=series_title,
                series_year=series_year,
                episode=bundle,
                series_type=series_type,
            )
            dest_dir = self.target_dir / season_folder / rel_ep_path.parent
            new_stem = rel_ep_path.name

            for bf in bundle.files:
                should_organize, reason = self.file_filter.classify(
                    bf.path,
                    self.target_dir,
                    is_recognized_media=bf.is_recognized_media,
                )
                if should_organize:
                    suffix_part = bf.path.name[len(bundle.base_stem) :]
                    dst = dest_dir / f"{new_stem}{suffix_part}"
                    ops.append(
                        MoveOperation(src=bf.path, dst=dst, kind="organized")
                    )
                else:
                    dst = leftovers_root / bf.path.relative_to(self.target_dir)
                    ops.append(
                        MoveOperation(
                            src=bf.path,
                            dst=dst,
                            kind="leftover",
                            reason=reason,
                        )
                    )

        for path in standalone_files:
            _, reason = self.file_filter.classify(
                path,
                self.target_dir,
                is_recognized_media=False,
            )
            dst = leftovers_root / path.relative_to(self.target_dir)
            ops.append(
                MoveOperation(
                    src=path,
                    dst=dst,
                    kind="leftover",
                    reason=reason or "unclaimed file in episode folder",
                )
            )

        self._validate_no_collisions(ops)
        return ImportPlan(operations=ops, warnings=warnings)

    @staticmethod
    def _validate_no_collisions(ops: list[MoveOperation]) -> None:
        seen: dict[str, MoveOperation] = {}
        collisions: list[str] = []
        for op in ops:
            key = str(op.dst).lower()
            if key in seen:
                collisions.append(
                    f"Collision for '{op.dst}':\n  - {seen[key].src}\n  - {op.src}"
                )
            else:
                seen[key] = op
        if collisions:
            raise ImporterError(
                "Destination path collisions detected; aborting:\n"
                + "\n".join(collisions)
            )

    def _planned_empty_dirs(self, ops: list[MoveOperation]) -> list[Path]:
        moving_out = {
            op.src.resolve() for op in ops if op.src.resolve() != op.dst.resolve()
        }
        moving_in = {
            op.dst.resolve() for op in ops if op.src.resolve() != op.dst.resolve()
        }

        dirs = sorted(
            (d for d in self.target_dir.rglob("*") if d.is_dir()),
            key=lambda p: len(p.parts),
            reverse=True,
        )
        will_be_removed: set[Path] = set()
        for directory in dirs:
            if directory.name == LEFTOVERS_DIRNAME and directory.parent == self.target_dir:
                continue
            has_content = False
            for child in directory.iterdir():
                if child.is_dir():
                    if child not in will_be_removed:
                        has_content = True
                        break
                elif child.resolve() not in moving_out:
                    has_content = True
                    break
            if not has_content:
                resolved = directory.resolve()
                if not any(resolved in dest.parents for dest in moving_in):
                    will_be_removed.add(directory)
        return sorted(will_be_removed, key=lambda p: len(p.parts), reverse=True)

    def execute(self, plan: ImportPlan, dry_run: bool = False) -> list[Path]:
        actionable = [
            op for op in plan.operations if op.src.resolve() != op.dst.resolve()
        ]
        if dry_run:
            return self._planned_empty_dirs(plan.operations)

        for op in tqdm(
            actionable,
            desc="Moving files",
            unit="file",
            dynamic_ncols=True,
        ):
            op.dst.parent.mkdir(parents=True, exist_ok=True)
            _ = shutil.move(str(op.src), str(op.dst))

        removed_dirs: list[Path] = []
        for directory in sorted(
            (p for p in self.target_dir.rglob("*") if p.is_dir()),
            key=lambda p: len(p.parts),
            reverse=True,
        ):
            if directory == self.target_dir:
                continue
            try:
                if not any(directory.iterdir()):
                    directory.rmdir()
                    removed_dirs.append(directory)
            except OSError:
                pass
        return removed_dirs

    @staticmethod
    def _styled_header(text: str, color: str = Fore.CYAN) -> str:
        return f"{color}{Style.BRIGHT}{text}{Style.RESET_ALL}"

    @staticmethod
    def _make_table(
        headers: list[str],
        *,
        max_widths: dict[str, int] | None = None,
        right_align: tuple[str, ...] = ("#", "Count"),
    ) -> PrettyTable:
        table = PrettyTable(headers)
        for col in headers:
            table.align[col] = "r" if col in right_align else "l"
        if max_widths:
            for col, width in max_widths.items():
                table.max_width[col] = width
        return table

    def print_report(
        self, plan: ImportPlan, dirs_to_remove: list[Path], dry_run: bool
    ) -> None:
        organized = [op for op in plan.operations if op.kind == "organized"]
        leftovers = [op for op in plan.operations if op.kind == "leftover"]
        prefix = (
            f"{Fore.MAGENTA}{Style.BRIGHT}[DRY RUN]{Style.RESET_ALL} "
            if dry_run
            else ""
        )

        if plan.warnings:
            print(
                f"{prefix}{self._styled_header(f'Warnings ({len(plan.warnings)})', Fore.YELLOW)}"
            )
            warn_table = self._make_table(["#", "Warning"], max_widths={"Warning": 100})
            for idx, warning in enumerate(plan.warnings, start=1):
                warn_table.add_row([idx, f"{Fore.YELLOW}{warning}{Style.RESET_ALL}"])
            print(warn_table)
            print()

        if organized:
            print(
                f"{prefix}{self._styled_header(f'Organized files ({len(organized)})', Fore.GREEN)}"
            )
            org_table = self._make_table(
                ["#", "Source", "Destination"],
                max_widths={"Source": 55, "Destination": 65},
            )
            for idx, op in enumerate(organized, start=1):
                src_rel = str(op.src.relative_to(self.target_dir))
                dst_rel = str(op.dst.relative_to(self.target_dir))
                org_table.add_row(
                    [
                        idx,
                        f"{Style.DIM}{src_rel}{Style.RESET_ALL}",
                        f"{Fore.CYAN}{dst_rel}{Style.RESET_ALL}",
                    ]
                )
            print(org_table)
            print()

        if leftovers:
            print(
                f"{prefix}{self._styled_header(f'Leftover files ({len(leftovers)})', Fore.YELLOW)}"
            )
            left_table = self._make_table(
                ["#", "Source", "Reason", "Destination"],
                max_widths={"Source": 45, "Reason": 28, "Destination": 45},
            )
            for idx, op in enumerate(leftovers, start=1):
                src_rel = str(op.src.relative_to(self.target_dir))
                dst_rel = str(op.dst.relative_to(self.target_dir))
                left_table.add_row(
                    [
                        idx,
                        f"{Style.DIM}{src_rel}{Style.RESET_ALL}",
                        f"{Fore.YELLOW}{op.reason or '-'}{Style.RESET_ALL}",
                        dst_rel,
                    ]
                )
            print(left_table)
            print()

        summary_table = self._make_table(["Metric", "Count"])
        summary_table.add_row(
            ["Organized files", f"{Fore.GREEN}{len(organized)}{Style.RESET_ALL}"]
        )
        summary_table.add_row(
            [
                f"Moved to {LEFTOVERS_DIRNAME}/",
                f"{Fore.YELLOW}{len(leftovers)}{Style.RESET_ALL}",
            ]
        )
        summary_table.add_row(
            [
                "Empty dirs to remove" if dry_run else "Empty dirs removed",
                f"{Fore.CYAN}{len(dirs_to_remove)}{Style.RESET_ALL}",
            ]
        )
        print(f"{prefix}{self._styled_header('Summary', Fore.CYAN)}")
        print(summary_table)


@final
class CliApplication:
    """CLI entry point orchestrating config loading, Sonarr API calls, and organization."""

    def build_parser(self) -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(
            description=(
                "Reorganize a yt-dlp series folder in-place using Sonarr's live naming format."
            )
        )
        _ = parser.add_argument(
            "target_dir",
            type=Path,
            help="Path to the series directory to reorganize in-place.",
        )
        _ = parser.add_argument(
            "--env",
            type=Path,
            default=Path(".env"),
            dest="env_path",
            help="Path to .env file containing SONARR_URL and SONARR_API_KEY (default: .env).",
        )
        _ = parser.add_argument(
            "--sonarr",
            type=str,
            default=None,
            dest="sonarr_slug",
            metavar="SLUG",
            help=(
                "Optional Sonarr series title slug (e.g. 'dynamo-dream' or /series/<slug> URL) "
                + "for series/episode metadata matching."
            ),
        )
        _ = parser.add_argument(
            "--series-title",
            type=str,
            default=None,
            help="Override series title in info.json mode.",
        )
        _ = parser.add_argument(
            "--series-year",
            type=int,
            default=None,
            help="Override series year in info.json mode.",
        )
        _ = parser.add_argument(
            "--season-mode",
            choices=("single", "year"),
            default="single",
            help="Season grouping mode in info.json mode (default: single).",
        )
        _ = parser.add_argument(
            "--season-start",
            type=int,
            default=1,
            help="Starting season number in single season mode (default: 1).",
        )
        _ = parser.add_argument(
            "--episode-start",
            type=int,
            default=1,
            help="Starting episode number (default: 1).",
        )
        _ = parser.add_argument(
            "--episode-format",
            type=str,
            default=None,
            metavar="FORMAT",
            help=(
                "Override Sonarr's episode naming format "
                + "(e.g. '{Series TitleYear} S{season:00}E{episode:00}')."
            ),
        )
        _ = parser.add_argument(
            "--season-format",
            type=str,
            default=None,
            metavar="FORMAT",
            help="Override Sonarr's season folder format (e.g. 'Season {season:00}').",
        )
        _ = parser.add_argument(
            "--include",
            action="append",
            default=None,
            metavar="PATTERN",
            help="Only organize files matching this glob pattern (repeatable).",
        )
        _ = parser.add_argument(
            "--exclude",
            action="append",
            default=None,
            metavar="PATTERN",
            help="Exclude files matching this glob pattern into _leftovers/ (repeatable).",
        )
        _ = parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview all file moves without modifying disk.",
        )
        _ = parser.add_argument(
            "--interactive",
            action="store_true",
            help="Show resolved settings and sample renames, and ask for confirmation before moving files.",
        )
        _ = parser.add_argument(
            "--no-ffprobe",
            action="store_true",
            help="Skip ffprobe and derive media metadata solely from .info.json.",
        )
        return parser

    def parse_options(self, argv: list[str] | None = None) -> CliOptions:
        parser = self.build_parser()
        ns = parser.parse_args(argv, namespace=CliNamespace())
        if ns.target_dir is None:
            raise ImporterError("target_dir is required.")
        sonarr_slug = (
            SonarrClient.normalize_slug(ns.sonarr_slug)
            if ns.sonarr_slug is not None
            else None
        )
        return CliOptions(
            target_dir=ns.target_dir.resolve(),
            env_path=ns.env_path,
            sonarr_slug=sonarr_slug,
            series_title=ns.series_title,
            series_year=ns.series_year,
            season_mode=ns.season_mode,
            season_start=ns.season_start,
            episode_start=ns.episode_start,
            episode_format=ns.episode_format,
            season_format=ns.season_format,
            include_patterns=tuple(ns.include or ()),
            exclude_patterns=tuple(ns.exclude or ()),
            dry_run=ns.dry_run,
            interactive=ns.interactive,
            use_ffprobe=not ns.no_ffprobe,
        )

    @staticmethod
    def _configure_stdio() -> None:
        just_fix_windows_console()
        if isinstance(sys.stdout, io.TextIOWrapper):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if isinstance(sys.stderr, io.TextIOWrapper):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    @staticmethod
    def _prompt_confirmation(
        options: CliOptions,
        series_title: str,
        series_year: int | None,
        series_type: str,
        formatter: SonarrNamingFormatter,
        organizer: LibraryOrganizer,
        plan: ImportPlan,
    ) -> bool:
        organized = [op for op in plan.operations if op.kind == "organized"]
        leftovers = [op for op in plan.operations if op.kind == "leftover"]
        planned_dirs = organizer.execute(plan, dry_run=True)

        series_display = (
            f"{series_title} ({series_year})" if series_year else series_title
        )
        mode_display = (
            f"Sonarr series '{options.sonarr_slug}'"
            if options.sonarr_slug is not None
            else f"info.json (season_mode={options.season_mode}, "
            + f"season_start={options.season_start}, episode_start={options.episode_start})"
        )

        cfg_table = PrettyTable(["Setting", "Value"])
        cfg_table.align["Setting"] = "l"
        cfg_table.align["Value"] = "l"
        cfg_table.max_width["Value"] = 85
        cfg_table.add_row(["Target dir", str(options.target_dir)])
        cfg_table.add_row(["Source mode", mode_display])
        cfg_table.add_row(["Series", f"{series_display} [{series_type}]"])
        cfg_table.add_row(["Season format", formatter.config.season_folder_format])
        cfg_table.add_row(["Episode format", formatter.episode_template(series_type)])
        cfg_table.add_row(
            [
                "Include",
                ", ".join(options.include_patterns) if options.include_patterns else "(none)",
            ]
        )
        cfg_table.add_row(
            [
                "Exclude",
                ", ".join(options.exclude_patterns) if options.exclude_patterns else "(none)",
            ]
        )
        cfg_table.add_row(
            [
                "Plan",
                f"{Fore.GREEN}{len(organized)} organized{Style.RESET_ALL}, "
                + f"{Fore.YELLOW}{len(leftovers)} -> {LEFTOVERS_DIRNAME}/{Style.RESET_ALL}, "
                + f"{Fore.CYAN}{len(planned_dirs)} empty dir(s){Style.RESET_ALL}",
            ]
        )
        if plan.warnings:
            cfg_table.add_row(
                ["Warnings", f"{Fore.YELLOW}{len(plan.warnings)}{Style.RESET_ALL}"]
            )

        print(f"{Fore.CYAN}{Style.BRIGHT}Configuration{Style.RESET_ALL}")
        print(cfg_table)

        sample_organized = organized[:5]
        if sample_organized:
            print(
                f"\n{Fore.GREEN}{Style.BRIGHT}Sample organized renames{Style.RESET_ALL}"
            )
            sample_table = PrettyTable(["#", "Source", "Destination"])
            sample_table.align["#"] = "r"
            sample_table.align["Source"] = "l"
            sample_table.align["Destination"] = "l"
            sample_table.max_width["Source"] = 55
            sample_table.max_width["Destination"] = 65
            for idx, op in enumerate(sample_organized, start=1):
                sample_table.add_row(
                    [
                        idx,
                        f"{Style.DIM}{op.src.relative_to(options.target_dir)}{Style.RESET_ALL}",
                        f"{Fore.CYAN}{op.dst.relative_to(options.target_dir)}{Style.RESET_ALL}",
                    ]
                )
            print(sample_table)
            if len(organized) > len(sample_organized):
                print(
                    f"{Style.DIM}... and {len(organized) - len(sample_organized)} more.{Style.RESET_ALL}"
                )

        sample_leftovers = leftovers[:3]
        if sample_leftovers:
            print(
                f"\n{Fore.YELLOW}{Style.BRIGHT}Sample leftover moves{Style.RESET_ALL}"
            )
            left_table = PrettyTable(["#", "Source", "Reason", "Destination"])
            left_table.align["#"] = "r"
            left_table.align["Source"] = "l"
            left_table.align["Reason"] = "l"
            left_table.align["Destination"] = "l"
            left_table.max_width["Source"] = 45
            left_table.max_width["Reason"] = 28
            left_table.max_width["Destination"] = 45
            for idx, op in enumerate(sample_leftovers, start=1):
                left_table.add_row(
                    [
                        idx,
                        f"{Style.DIM}{op.src.relative_to(options.target_dir)}{Style.RESET_ALL}",
                        f"{Fore.YELLOW}{op.reason or '-'}{Style.RESET_ALL}",
                        str(op.dst.relative_to(options.target_dir)),
                    ]
                )
            print(left_table)
            if len(leftovers) > len(sample_leftovers):
                print(
                    f"{Style.DIM}... and {len(leftovers) - len(sample_leftovers)} more.{Style.RESET_ALL}"
                )

        if options.dry_run:
            print(
                f"\n{Fore.MAGENTA}Dry run enabled; skipping confirmation prompt.{Style.RESET_ALL}"
            )
            return True

        print()
        try:
            answer = (
                input(f"{Fore.YELLOW}{Style.BRIGHT}Proceed with moving files? [y/N]: {Style.RESET_ALL}")
                .strip()
                .lower()
            )
        except (EOFError, KeyboardInterrupt):
            print()
            return False
        return answer in {"y", "yes"}

    def run(self, argv: list[str] | None = None) -> int:
        self._configure_stdio()
        try:
            options = self.parse_options(argv)
            if not options.target_dir.is_dir():
                print(
                    f"Error: target directory does not exist: {options.target_dir}",
                    file=sys.stderr,
                )
                return 2

            credentials = SonarrCredentials.from_env_file(options.env_path)
            with SonarrClient(credentials) as client:
                naming_config = client.get_naming_config()
                series_data: SonarrSeries | None = None
                sonarr_episodes: list[SonarrEpisode] | None = None
                if options.sonarr_slug is not None:
                    series_data = client.get_series_by_slug(options.sonarr_slug)
                    sonarr_episodes = client.get_episodes(series_data.id)

            scanner = MediaScanner(options.target_dir)
            bundles, standalone_files = scanner.scan()
            if not bundles:
                print(
                    f"No .info.json files found in {options.target_dir}.",
                    file=sys.stderr,
                )
                return 1

            warnings: list[str] = []
            if series_data is not None and sonarr_episodes is not None:
                series_title = series_data.title or options.target_dir.name
                series_year = series_data.year
                series_type = series_data.series_type or "standard"
                warnings = EpisodeAssigner.assign_from_sonarr(
                    bundles=bundles,
                    sonarr_episodes=sonarr_episodes,
                    season_start=options.season_start,
                )
            else:
                series_title, series_year = EpisodeAssigner.resolve_series_metadata(
                    target_dir=options.target_dir,
                    bundles=bundles,
                    title_override=options.series_title,
                    year_override=options.series_year,
                )
                series_type = "standard"
                EpisodeAssigner.assign_from_info(
                    bundles=bundles,
                    season_mode=options.season_mode,
                    season_start=options.season_start,
                    episode_start=options.episode_start,
                )

            naming_config = naming_config.with_overrides(
                episode_format=options.episode_format,
                season_format=options.season_format,
            )

            formatter = SonarrNamingFormatter(naming_config)
            organizer = LibraryOrganizer(
                target_dir=options.target_dir,
                formatter=formatter,
                file_filter=FileFilter(
                    include_patterns=options.include_patterns,
                    exclude_patterns=options.exclude_patterns,
                ),
                prober=MediaProber(use_ffprobe=options.use_ffprobe),
            )
            plan = organizer.plan(
                series_title=series_title,
                series_year=series_year,
                series_type=series_type,
                bundles=bundles,
                standalone_files=standalone_files,
                warnings=warnings,
            )
            if options.interactive and not self._prompt_confirmation(
                options=options,
                series_title=series_title,
                series_year=series_year,
                series_type=series_type,
                formatter=formatter,
                organizer=organizer,
                plan=plan,
            ):
                print("Aborted; no files were moved.")
                return 0
            dirs_to_remove = organizer.execute(plan, dry_run=options.dry_run)
            organizer.print_report(plan, dirs_to_remove, dry_run=options.dry_run)
            return 0
        except ImporterError as exc:
            print(f"{Fore.RED}Error: {exc}{Style.RESET_ALL}", file=sys.stderr)
            return 1


def main(argv: list[str] | None = None) -> int:
    return CliApplication().run(argv)


if __name__ == "__main__":
    sys.exit(main())

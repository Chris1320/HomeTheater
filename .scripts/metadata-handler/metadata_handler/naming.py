"""Media probing, title sanitization, and Sonarr/Radarr/yt-dlp template rendering."""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import final

from loguru import logger

from metadata_handler.clients import (
    JsonDecoder,
    RadarrNamingConfig,
    SonarrNamingConfig,
)
from metadata_handler.models import HandlerError, PayloadError

ILLEGAL_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
ARR_ILLEGAL_CHAR_MAP = str.maketrans(
    {
        "\\": "+",
        "/": "+",
        "?": "!",
        "*": "-",
        "<": "",
        ">": "",
        "|": "",
        '"': "",
    }
)
CLEAN_TITLE_DELETE_RE = re.compile(r"['’`?？\"“”]")
CLEAN_TITLE_SEPARATORS_RE = re.compile(r"[|｜/⧸\\*<>:：,;()\[\]{}+]")
TRAILING_YEAR_RE = re.compile(r"\s*\((\d{4})\)\s*$")
IMDB_TAG_RE = re.compile(r"\s*\[imdb(?:id)?-(tt\d+)\]\s*", re.IGNORECASE)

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
            "Movie CleanTitle",
            "Movie Title",
            "Release Year",
            "Edition Tags",
            "ImdbId",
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


@final
@dataclass(frozen=True)
class YtDlpMetadata:
    """Subset of fields loaded from a yt-dlp `.info.json` or `.json` file."""

    id: str = ""
    title: str = ""
    fulltitle: str = ""
    description: str = ""
    upload_date: str = ""
    release_date: str = ""
    uploader: str = ""
    channel: str = ""
    height: int | None = None
    vcodec: str = ""
    acodec: str = ""
    audio_channels: float | None = None
    dynamic_range: str = ""
    language: str = ""

    @classmethod
    def from_file(cls, path: Path) -> YtDlpMetadata:
        try:
            raw = path.read_text(encoding="utf-8")
            obj = JsonDecoder.parse_object(raw)
        except (OSError, PayloadError) as exc:
            raise HandlerError(f"Failed to read metadata JSON {path}: {exc}") from exc
        return cls(
            id=JsonDecoder.get_str(obj, "id", ""),
            title=JsonDecoder.get_str(obj, "title", ""),
            fulltitle=JsonDecoder.get_str(obj, "fulltitle", ""),
            description=JsonDecoder.get_str(obj, "description", ""),
            upload_date=JsonDecoder.get_str(obj, "upload_date", ""),
            release_date=JsonDecoder.get_str(obj, "release_date", ""),
            uploader=JsonDecoder.get_str(obj, "uploader", ""),
            channel=JsonDecoder.get_str(obj, "channel", ""),
            height=JsonDecoder.get_opt_int(obj, "height"),
            vcodec=JsonDecoder.get_str(obj, "vcodec", ""),
            acodec=JsonDecoder.get_str(obj, "acodec", ""),
            audio_channels=JsonDecoder.get_opt_float(obj, "audio_channels"),
            dynamic_range=JsonDecoder.get_str(obj, "dynamic_range", ""),
            language=JsonDecoder.get_str(obj, "language", ""),
        )

    def effective_date(self) -> str:
        for candidate in (self.upload_date, self.release_date):
            val = candidate.strip()
            if re.fullmatch(r"\d{8}", val):
                return f"{val[:4]}-{val[4:6]}-{val[6:8]}"
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", val):
                return val
        return ""

    def effective_title(self) -> str:
        return (self.title or self.fulltitle).strip()

    def effective_year(self) -> str:
        date = self.effective_date()
        return date[:4] if len(date) >= 4 else ""


@final
@dataclass
class MediaInfo:
    """Normalized media stream properties used in naming tokens and UI badges."""

    quality_full: str = ""
    video_codec: str = ""
    video_bit_depth: str = ""
    video_dynamic_range: str = ""
    audio_codec: str = ""
    audio_channels: str = ""
    audio_languages: list[str] = field(default_factory=list)

    def to_summary(self) -> dict[str, str]:
        return {
            "quality": self.quality_full,
            "video_codec": self.video_codec,
            "bit_depth": self.video_bit_depth,
            "hdr": self.video_dynamic_range,
            "audio_codec": self.audio_codec,
            "audio_channels": self.audio_channels,
            "audio_languages": "+".join(self.audio_languages),
        }


@final
class MediaProber:
    """Extract normalized media properties from ffprobe and/or `.info.json`."""

    use_ffprobe: bool
    _warned_missing_ffprobe: bool
    _cache_lock: threading.Lock
    _ffprobe_cache: dict[tuple[str, int, int], list[dict[str, object]]]

    def __init__(self, use_ffprobe: bool = True) -> None:
        self.use_ffprobe = use_ffprobe
        self._warned_missing_ffprobe = False
        self._cache_lock = threading.Lock()
        self._ffprobe_cache = {}

    @staticmethod
    def normalize_video_codec(codec: str | None) -> str:
        if not codec:
            return ""
        c = codec.strip().lower()
        if c == "none":
            return ""
        if c.startswith(("vp9", "vp09")):
            return "VP9"
        if c.startswith(("vp8", "vp08")):
            return "VP8"
        if c.startswith(("av1", "av01")):
            return "AV1"
        if c.startswith(("h264", "avc", "x264")):
            return "h264"
        if c.startswith(("hevc", "h265", "hev1", "hvc1", "x265")):
            return "x265"
        return codec.strip().upper()

    @staticmethod
    def normalize_audio_codec(codec: str | None, profile: str = "") -> str:
        if not codec:
            return ""
        c = codec.strip().lower()
        p = profile.strip().lower()
        if c == "none":
            return ""
        if c.startswith("opus"):
            return "Opus"
        if c.startswith(("aac", "mp4a")):
            return "AAC"
        if c.startswith(("eac3", "ec-3", "e-ac-3")):
            if "atmos" in p:
                return "EAC3 Atmos"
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
            if "ma" in p:
                return "DTS-HD MA"
            if "hra" in p:
                return "DTS-HD HRA"
            if "dts-x" in p or "dts:x" in p:
                return "DTS-X"
            if "es" in p:
                return "DTS-ES"
            return "DTS"
        if c.startswith("truehd"):
            if "atmos" in p:
                return "TrueHD Atmos"
            return "TrueHD"
        if c.startswith(("pcm", "lpcm")):
            return "PCM"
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
    def normalize_quality(height: float | str | None, source: str = "WEBDL") -> str:
        if height is None or height == "":
            return ""
        try:
            h = int(float(height))
        except (TypeError, ValueError):
            return ""
        if h <= 0:
            return ""
        if h >= 2160:
            return f"{source}-2160p"
        if h >= 1080:
            return f"{source}-1080p"
        if h >= 720:
            return f"{source}-720p"
        if h >= 480:
            return f"{source}-480p"
        return f"{source}-{h}p"

    @staticmethod
    def normalize_language(lang: str | None) -> str:
        if not lang:
            return ""
        key = lang.strip().lower()
        if key in ISO_LANG_SHORT:
            return ISO_LANG_SHORT[key]
        return key[:2].upper() if len(key) >= 2 else ""

    @staticmethod
    def infer_quality_from_stem(stem: str) -> str:
        match = re.search(
            r"\[((?:Bluray|WEB-?DL|WEBRip|HDTV|Remux|DVDRip|BRRip)-\d+p(?:\s+(?:Proper|Repack))?)\]",
            stem,
            re.IGNORECASE,
        )
        return match.group(1) if match else ""

    @classmethod
    def infer_media_from_stem(cls, stem: str) -> MediaInfo:
        """Recover quality, HDR, audio, language, and video tags from bracketed filename tokens."""
        info = MediaInfo()
        known_langs = {v for v in ISO_LANG_SHORT.values() if v}
        quality_re = re.compile(
            r"^(?:Bluray|WEB-?DL|WEBRip|HDTV|Remux|DVDRip|BRRip)-\d+p(?:\s+(?:Proper|Repack))?$",
            re.IGNORECASE,
        )
        hdr_re = re.compile(
            r"^(?:DV|HDR10\+|HDR10|HDR|HLG)(?:\s+(?:HDR10\+|HDR10|HLG))?$",
            re.IGNORECASE,
        )
        audio_re = re.compile(
            r"^(DTS-HD\s+MA|DTS-HD\s+HRA|DTS-ES|DTS-X|DTS|TrueHD\s+Atmos|TrueHD|EAC3\s+Atmos|EAC3|AC3|AAC|Opus|FLAC|MP3|Vorbis|L?PCM)(?:\s+(\d+\.\d+))?$",
            re.IGNORECASE,
        )
        video_re = re.compile(
            r"^(x265|x264|HEVC|h265|h264|AV1|VP9|VP8|MPEG2|XviD)(?:\s+(\d+)bit)?$",
            re.IGNORECASE,
        )
        lang_re = re.compile(r"^[A-Z]{2}(?:\+[A-Z]{2})*$")

        for raw_token in re.findall(r"\[([^\[\]]+)\]", stem):
            token = raw_token.strip()
            if not token:
                continue
            if not info.quality_full and quality_re.match(token):
                info.quality_full = token
                continue
            if not info.video_dynamic_range and hdr_re.match(token):
                info.video_dynamic_range = token
                continue
            audio_match = audio_re.match(token)
            if audio_match is not None and not info.audio_codec:
                codec_token = re.sub(r"\s+", " ", audio_match.group(1))
                info.audio_codec = codec_token
                if audio_match.group(2) and not info.audio_channels:
                    info.audio_channels = audio_match.group(2)
                continue
            video_match = video_re.match(token)
            if video_match is not None and not info.video_codec:
                info.video_codec = video_match.group(1)
                if video_match.group(2) and not info.video_bit_depth:
                    info.video_bit_depth = video_match.group(2)
                continue
            if not info.audio_languages and lang_re.match(token):
                parts = token.split("+")
                if all(part in known_langs for part in parts):
                    info.audio_languages = parts
        return info

    def probe(
        self,
        video_path: Path | None,
        info: YtDlpMetadata | None = None,
    ) -> MediaInfo:
        info_dr = (info.dynamic_range if info is not None else "").strip().upper()
        result = MediaInfo(
            quality_full=(
                self.normalize_quality(info.height) if info is not None else ""
            ),
            video_codec=(
                self.normalize_video_codec(info.vcodec) if info is not None else ""
            ),
            video_dynamic_range=(
                info_dr if info_dr and info_dr != "SDR" else ""
            ),
            audio_codec=(
                self.normalize_audio_codec(info.acodec) if info is not None else ""
            ),
            audio_channels=(
                self.normalize_audio_channels(info.audio_channels)
                if info is not None
                else ""
            ),
        )
        if info is not None:
            lang = self.normalize_language(info.language)
            if lang:
                result.audio_languages = [lang]
        if video_path is not None:
            inferred = self.infer_media_from_stem(video_path.stem)
            if not result.quality_full:
                result.quality_full = inferred.quality_full
            if not result.audio_codec:
                result.audio_codec = inferred.audio_codec
            if not result.audio_channels:
                result.audio_channels = inferred.audio_channels
            if not result.video_dynamic_range:
                result.video_dynamic_range = inferred.video_dynamic_range
            if not result.video_codec:
                result.video_codec = inferred.video_codec
            if not result.video_bit_depth:
                result.video_bit_depth = inferred.video_bit_depth
            if not result.audio_languages:
                result.audio_languages = inferred.audio_languages

        if not self.use_ffprobe or video_path is None or not video_path.is_file():
            return result

        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            if not self._warned_missing_ffprobe:
                logger.warning("ffprobe not found on PATH; skipping media stream probing")
                self._warned_missing_ffprobe = True
            return result

        cache_key: tuple[str, int, int] | None = None
        try:
            st = video_path.stat()
            cache_key = (str(video_path), st.st_mtime_ns, st.st_size)
        except OSError:
            cache_key = None

        streams: list[dict[str, object]] | None = None
        if cache_key is not None:
            with self._cache_lock:
                streams = self._ffprobe_cache.get(cache_key)

        if streams is None:
            logger.debug("Probing media file with ffprobe: {}", video_path)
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
                    logger.debug(
                        "ffprobe returned exit code {} for {}",
                        proc.returncode,
                        video_path,
                    )
                    return result
                parsed = JsonDecoder.parse_object(proc.stdout)
                streams = JsonDecoder.get_object_list(parsed, "streams")
            except (OSError, PayloadError) as exc:
                logger.debug("ffprobe failed for {}: {}", video_path, exc)
                return result
            if cache_key is not None:
                with self._cache_lock:
                    self._ffprobe_cache[cache_key] = streams

        video_stream: dict[str, object] | None = None
        audio_streams: list[dict[str, object]] = []
        for stream in streams:
            ctype = JsonDecoder.get_str(stream, "codec_type")
            disp = JsonDecoder.get_object(stream, "disposition")
            if ctype == "video" and JsonDecoder.get_int(disp, "attached_pic", 0) == 0:
                if video_stream is None:
                    video_stream = stream
            elif ctype == "audio":
                audio_streams.append(stream)

        if video_stream is not None:
            vcodec = self.normalize_video_codec(
                JsonDecoder.get_str(video_stream, "codec_name")
            )
            if vcodec:
                result.video_codec = vcodec
            if not result.quality_full:
                q = self.normalize_quality(JsonDecoder.get_opt_int(video_stream, "height"))
                if q:
                    result.quality_full = q
            raw_bits = JsonDecoder.get_str(video_stream, "bits_per_raw_sample")
            pix_fmt = JsonDecoder.get_str(video_stream, "pix_fmt").lower()
            if raw_bits.isdigit() and int(raw_bits) > 0:
                result.video_bit_depth = str(int(raw_bits))
            elif "12" in pix_fmt:
                result.video_bit_depth = "12"
            elif "10" in pix_fmt:
                result.video_bit_depth = "10"
            elif pix_fmt:
                result.video_bit_depth = "8"

            transfer = JsonDecoder.get_str(video_stream, "color_transfer").lower()
            side_data = JsonDecoder.get_object_list(video_stream, "side_data_list")
            if any(
                "dovi" in JsonDecoder.get_str(sd, "side_data_type").lower()
                or "dolby vision" in JsonDecoder.get_str(sd, "side_data_type").lower()
                for sd in side_data
            ):
                result.video_dynamic_range = "DV"
            elif transfer == "smpte2084":
                result.video_dynamic_range = "HDR10"
            elif transfer == "arib-std-b67":
                result.video_dynamic_range = "HLG"

        if audio_streams:
            first_audio = audio_streams[0]
            acodec = self.normalize_audio_codec(
                JsonDecoder.get_str(first_audio, "codec_name"),
                JsonDecoder.get_str(first_audio, "profile"),
            )
            if acodec:
                result.audio_codec = acodec
            ach = self.normalize_audio_channels(
                JsonDecoder.get_opt_int(first_audio, "channels")
            )
            if ach:
                result.audio_channels = ach
            langs: list[str] = []
            for stream in audio_streams:
                tags = JsonDecoder.get_object(stream, "tags")
                norm_lang = self.normalize_language(JsonDecoder.get_str(tags, "language"))
                if norm_lang and norm_lang not in langs:
                    langs.append(norm_lang)
            if langs:
                result.audio_languages = langs

        return result


@final
class TitleSanitizer:
    """Sanitize and normalize titles for Sonarr, Radarr, and yt-dlp paths."""

    @staticmethod
    def apply_colon_replacement(
        text: str,
        fmt_mode: int | str,
        custom_replacement: str = "",
    ) -> str:
        if ":" not in text:
            return text
        if isinstance(fmt_mode, str):
            mode_map: dict[str, int] = {
                "delete": 0,
                "dash": 1,
                "spacedash": 2,
                "spacedashspace": 3,
                "smart": 4,
                "custom": 5,
            }
            mode = mode_map.get(fmt_mode.strip().lower(), 4)
        else:
            mode = fmt_mode

        if mode == 0:
            return text.replace(":", "")
        if mode == 1:
            return text.replace(":", "-")
        if mode == 2:
            return text.replace(":", " -")
        if mode == 3:
            return text.replace(":", " - ")
        if mode == 4:
            replaced = re.sub(r"\s*:\s+", " - ", text)
            return replaced.replace(":", "-")
        if mode == 5:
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
    def sanitize_component(
        cls,
        text: str,
        replace_illegal: bool = True,
        colon_mode: int | str = 4,
        custom_colon: str = "",
        *,
        use_arr_char_map: bool = False,
    ) -> str:
        if replace_illegal:
            s = cls.apply_colon_replacement(text, colon_mode, custom_colon)
            if use_arr_char_map:
                s = s.translate(ARR_ILLEGAL_CHAR_MAP)
            s = ILLEGAL_CHARS_RE.sub("", s)
        else:
            s = ILLEGAL_CHARS_RE.sub("", text)
        s = re.sub(r"\s+", " ", s).strip()
        s = re.sub(r"-\s*$", "", s).strip()
        return s.rstrip(" .")

    @staticmethod
    def strip_series_decorators(title: str) -> tuple[str, int | None, str]:
        imdb_match = IMDB_TAG_RE.search(title)
        imdb_id = imdb_match.group(1) if imdb_match else ""
        cleaned = IMDB_TAG_RE.sub("", title).strip()
        year_match = TRAILING_YEAR_RE.search(cleaned)
        year = int(year_match.group(1)) if year_match else None
        base = TRAILING_YEAR_RE.sub("", cleaned).strip()
        return base, year, imdb_id

    @staticmethod
    def normalize_match_key(text: str) -> str:
        base, _, _ = TitleSanitizer.strip_series_decorators(text)
        return re.sub(r"[^a-z0-9]+", "", base.lower())


@final
@dataclass(frozen=True)
class _LiteralSeg:
    text: str


@final
@dataclass(frozen=True)
class _TokenSeg:
    prefix: str
    value: str
    suffix: str


_Segment = _LiteralSeg | _TokenSeg


@final
class NamingFormatter:
    """Render Sonarr, Radarr, YouTube, and Music Video naming templates."""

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
    def _format_value(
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

    @classmethod
    def _render_template(
        cls,
        template: str,
        tokens: dict[str, str],
        nums: dict[str, int | None],
    ) -> str:
        # Handle Radarr double-brace edition tag block: {{Edition Tags}}
        edition_val = tokens.get("edition tags", "").strip()
        edition_sentinel = (
            f"\x00OB\x00edition-{edition_val}\x00CB\x00" if edition_val else ""
        )
        working = re.sub(
            r"\{\{\s*Edition Tags\s*\}\}",
            edition_sentinel,
            template,
            flags=re.IGNORECASE,
        )

        segments: list[_Segment] = []
        pos = 0
        for match in re.finditer(r"\{([^{}]+)\}", working):
            if match.start() > pos:
                segments.append(_LiteralSeg(working[pos : match.start()]))
            prefix, name, fmt, suffix = cls._parse_token_expr(match.group(1))
            value = cls._format_value(name, fmt, tokens, nums)
            segments.append(_TokenSeg(prefix=prefix, value=value, suffix=suffix))
            pos = match.end()
        if pos < len(working):
            segments.append(_LiteralSeg(working[pos:]))

        out: list[str] = []
        idx = 0
        while idx < len(segments):
            seg = segments[idx]
            if isinstance(seg, _LiteralSeg):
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
                    if not isinstance(next_seg, _TokenSeg):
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

        rendered = "".join(out)
        rendered = rendered.replace("\x00OB\x00", "{").replace("\x00CB\x00", "}")
        rendered = re.sub(r"\[\s*(?:bit)?\s*\]", "", rendered)
        rendered = re.sub(r"\s*-\s*$", "", rendered)
        rendered = re.sub(r"\s+", " ", rendered).strip()
        return rendered

    @classmethod
    def render_sonarr_series_folder(
        cls,
        config: SonarrNamingConfig,
        title: str,
        year: int | None,
        imdb_id: str,
    ) -> str:
        base_title, _, _ = TitleSanitizer.strip_series_decorators(title)
        year_str = str(year) if year else ""
        tokens: dict[str, str] = {
            "series title": base_title,
            "series titlewithoutyear": base_title,
            "series titleyear": f"{base_title} ({year_str})" if year_str else base_title,
            "series cleantitle": TitleSanitizer.clean_title(base_title),
            "series cleantitlewithoutyear": TitleSanitizer.clean_title(base_title),
            "series year": year_str,
            "imdbid": imdb_id.strip(),
        }
        rendered = cls._render_template(config.series_folder_format, tokens, {})
        rendered = re.sub(r"\[\s*imdb(?:id)?-\s*\]", "", rendered, flags=re.IGNORECASE)
        return TitleSanitizer.sanitize_component(
            rendered,
            config.replace_illegal_characters,
            config.colon_replacement_format,
            config.custom_colon_replacement_format,
            use_arr_char_map=True,
        )

    @classmethod
    def render_sonarr_season_folder(
        cls, config: SonarrNamingConfig, season: int
    ) -> str:
        if season == 0:
            return TitleSanitizer.sanitize_component(
                config.specials_folder_format,
                config.replace_illegal_characters,
                config.colon_replacement_format,
                config.custom_colon_replacement_format,
                use_arr_char_map=True,
            )
        rendered = cls._render_template(
            config.season_folder_format,
            {"season": str(season)},
            {"season": season},
        )
        return TitleSanitizer.sanitize_component(
            rendered,
            config.replace_illegal_characters,
            config.colon_replacement_format,
            config.custom_colon_replacement_format,
            use_arr_char_map=True,
        )

    @classmethod
    def render_sonarr_episode_rel_path(
        cls,
        config: SonarrNamingConfig,
        series_type: str,
        series_title: str,
        series_year: int | None,
        imdb_id: str,
        season: int,
        episode: int,
        absolute: int | None,
        air_date: str,
        episode_title: str,
        media: MediaInfo,
    ) -> tuple[str, str]:
        st = series_type.strip().lower()
        if st == "anime":
            template = config.anime_episode_format
        elif st == "daily":
            template = config.daily_episode_format
        else:
            template = config.standard_episode_format

        base_title, _, _ = TitleSanitizer.strip_series_decorators(series_title)
        year_str = str(series_year) if series_year else ""
        clean_no_year = TitleSanitizer.clean_title(base_title)

        tokens: dict[str, str] = {
            "series title": base_title,
            "series titlewithoutyear": base_title,
            "series titleyear": f"{base_title} ({year_str})" if year_str else base_title,
            "series cleantitle": clean_no_year,
            "series cleantitlewithoutyear": clean_no_year,
            "series cleantitleyear": (
                f"{clean_no_year} ({year_str})" if year_str else clean_no_year
            ),
            "series year": year_str,
            "imdbid": imdb_id.strip(),
            "air-date": air_date,
            "episode title": episode_title,
            "episode cleantitle": TitleSanitizer.clean_title(episode_title),
            "custom formats": "",
            "quality full": media.quality_full,
            "quality title": media.quality_full,
            "mediainfo audiocodec": media.audio_codec,
            "mediainfo audiochannels": media.audio_channels,
            "mediainfo audiolanguages": "+".join(media.audio_languages),
            "mediainfo videodynamicrange": media.video_dynamic_range,
            "mediainfo videodynamicrangetype": media.video_dynamic_range,
            "mediainfo videocodec": media.video_codec,
            "mediainfo videobitdepth": media.video_bit_depth,
            "release group": "",
        }
        nums: dict[str, int | None] = {
            "season": season,
            "episode": episode,
            "absolute": absolute,
        }

        raw_parts = [p for p in re.split(r"[/\\]+", template.strip()) if p]
        rendered_parts: list[str] = []
        for part in raw_parts:
            rendered = cls._render_template(part, tokens, nums)
            cleaned = TitleSanitizer.sanitize_component(
                rendered,
                config.replace_illegal_characters,
                config.colon_replacement_format,
                config.custom_colon_replacement_format,
                use_arr_char_map=True,
            )
            if cleaned:
                rendered_parts.append(cleaned)
        if not rendered_parts:
            raise HandlerError(f"Sonarr template rendered empty path: {template!r}")
        if len(rendered_parts) == 1:
            return "", rendered_parts[0]
        return "/".join(rendered_parts[:-1]), rendered_parts[-1]

    @classmethod
    def render_radarr_movie_folder(
        cls,
        config: RadarrNamingConfig,
        title: str,
        year: int | None,
        imdb_id: str,
    ) -> str:
        base_title, _, _ = TitleSanitizer.strip_series_decorators(title)
        year_str = str(year) if year else ""
        tokens: dict[str, str] = {
            "movie title": base_title,
            "movie cleantitle": TitleSanitizer.clean_title(base_title),
            "release year": year_str,
            "imdbid": imdb_id.strip(),
        }
        rendered = cls._render_template(config.movie_folder_format, tokens, {})
        rendered = re.sub(r"\[\s*imdb(?:id)?-\s*\]", "", rendered, flags=re.IGNORECASE)
        return TitleSanitizer.sanitize_component(
            rendered,
            config.replace_illegal_characters,
            config.colon_replacement_format,
            use_arr_char_map=True,
        )

    @classmethod
    def render_radarr_movie_stem(
        cls,
        config: RadarrNamingConfig,
        title: str,
        year: int | None,
        imdb_id: str,
        edition: str,
        media: MediaInfo,
    ) -> str:
        base_title, _, _ = TitleSanitizer.strip_series_decorators(title)
        year_str = str(year) if year else ""
        tokens: dict[str, str] = {
            "movie title": base_title,
            "movie cleantitle": TitleSanitizer.clean_title(base_title),
            "release year": year_str,
            "imdbid": imdb_id.strip(),
            "edition tags": edition.strip(),
            "quality full": media.quality_full,
            "quality title": media.quality_full,
            "mediainfo audiocodec": media.audio_codec,
            "mediainfo audiochannels": media.audio_channels,
            "mediainfo audiolanguages": "+".join(media.audio_languages),
            "mediainfo videodynamicrange": media.video_dynamic_range,
            "mediainfo videodynamicrangetype": media.video_dynamic_range,
            "mediainfo videocodec": media.video_codec,
            "mediainfo videobitdepth": media.video_bit_depth,
            "release group": "",
        }
        rendered = cls._render_template(config.standard_movie_format, tokens, {})
        return TitleSanitizer.sanitize_component(
            rendered,
            config.replace_illegal_characters,
            config.colon_replacement_format,
            use_arr_char_map=True,
        )

    @staticmethod
    def render_youtube_series_folder(title: str, year: int | None) -> str:
        base_title, _, _ = TitleSanitizer.strip_series_decorators(title)
        name = f"{base_title} ({year})" if year else base_title
        return TitleSanitizer.sanitize_component(name, True, 4)

    @staticmethod
    def render_youtube_episode_rel_path(
        series_title: str,
        series_year: int | None,
        season: int,
        episode: int,
        media: MediaInfo,
    ) -> tuple[str, str]:
        base_title, _, _ = TitleSanitizer.strip_series_decorators(series_title)
        clean_title = TitleSanitizer.clean_title(base_title)
        year_part = f" ({series_year})" if series_year else ""
        folder = f"{clean_title} S{season:02d}E{episode:02d}"
        badges: list[str] = []
        if media.quality_full:
            badges.append(f"[{media.quality_full}]")
        audio_parts = [p for p in (media.audio_codec, media.audio_channels) if p]
        if audio_parts:
            badges.append(f"[{' '.join(audio_parts)}]")
        if media.video_dynamic_range:
            badges.append(f"[{media.video_dynamic_range}]")
        if media.video_codec:
            badges.append(f"[{media.video_codec}]")
        badge_str = "".join(badges)
        stem = f"{clean_title}{year_part} - S{season:02d}E{episode:02d}"
        if badge_str:
            stem = f"{stem} {badge_str}"
        return (
            TitleSanitizer.sanitize_component(folder, True, 4),
            TitleSanitizer.sanitize_component(stem, True, 4),
        )

    @staticmethod
    def render_music_video_paths(info: YtDlpMetadata) -> tuple[str, str] | None:
        title = info.effective_title()
        vid_id = info.id.strip()
        date = info.effective_date()
        if not title or not vid_id:
            return None
        stem = TitleSanitizer.sanitize_component(f"{title} [{vid_id}]", True, 4)
        folder = f"[{date}] {stem}" if date else stem
        return folder, stem

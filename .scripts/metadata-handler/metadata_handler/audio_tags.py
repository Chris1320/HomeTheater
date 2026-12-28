"""Embedded audio tag reader/writer and MusicBrainz Picard path renderer."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol, cast, final

import mutagen  # pyright: ignore[reportMissingTypeStubs]
from mutagen.easyid3 import EasyID3  # pyright: ignore[reportMissingTypeStubs]
from mutagen.easymp4 import EasyMP4  # pyright: ignore[reportMissingTypeStubs]

from metadata_handler.models import AudioTagMetadata, HandlerError

_PICARD_ILLEGAL_RE = re.compile(r'[<>:"/\\|?*]')
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f]")


def _sanitize_picard_component(text: str) -> str:
    """Replace Windows-illegal characters with '_' to match MusicBrainz Picard defaults."""
    s = _PICARD_ILLEGAL_RE.sub("_", text)
    s = _CONTROL_CHARS_RE.sub("", s)
    return s.strip().rstrip(".")

AUDIO_EXTENSIONS = frozenset(
    {
        ".flac",
        ".mp3",
        ".m4a",
        ".ogg",
        ".opus",
        ".wav",
        ".aac",
        ".alac",
        ".wma",
        ".aiff",
        ".wv",
    }
)


class _MutagenTags(Protocol):
    def get(self, key: str, default: object = None) -> object: ...
    def __setitem__(self, key: str, value: list[str]) -> None: ...
    def __delitem__(self, key: str) -> None: ...
    def __contains__(self, key: str) -> bool: ...


def _parse_int_pair(raw_values: list[str]) -> tuple[int | None, int | None]:
    if not raw_values:
        return None, None
    first = raw_values[0].strip()
    if "/" in first:
        left, right = first.split("/", 1)
        num = int(left.strip()) if left.strip().isdigit() else None
        total = int(right.strip()) if right.strip().isdigit() else None
        return num, total
    return (int(first) if first.isdigit() else None), None


def _read_list(tags: object, key: str) -> list[str]:
    if tags is None or not hasattr(tags, "get"):
        return []
    raw: object = cast(_MutagenTags, tags).get(key)
    if isinstance(raw, list):
        out: list[str] = []
        for entry in raw:  # pyright: ignore[reportUnknownVariableType]
            text = str(entry).strip()  # pyright: ignore[reportUnknownArgumentType]
            if text:
                out.append(text)
        return out
    if isinstance(raw, str):
        stripped = raw.strip()
        return [stripped] if stripped else []
    return []


def _read_first(tags: object, key: str) -> str:
    items = _read_list(tags, key)
    return items[0] if items else ""


def _set_or_delete(tags: _MutagenTags, key: str, values: list[str]) -> None:
    cleaned = [v.strip() for v in values if v.strip()]
    if cleaned:
        tags[key] = cleaned
    elif key in tags:
        del tags[key]


def _extract_audio_info(audio: object, path: Path) -> tuple[str, int | None, int | None, int | None]:
    codec = path.suffix.lstrip(".").upper()
    info: object = getattr(audio, "info", None)
    if info is None:
        return codec, None, None, None
    raw_bitrate: object = getattr(info, "bitrate", None)
    bitrate_kbps = (
        int(raw_bitrate // 1000)
        if isinstance(raw_bitrate, (int, float)) and raw_bitrate > 0
        else None
    )
    raw_rate: object = getattr(info, "sample_rate", None)
    sample_rate = (
        int(raw_rate)
        if isinstance(raw_rate, (int, float)) and raw_rate > 0
        else None
    )
    raw_bits: object = getattr(info, "bits_per_sample", None)
    bits = (
        int(raw_bits)
        if isinstance(raw_bits, int) and not isinstance(raw_bits, bool) and raw_bits > 0
        else None
    )
    return codec, bitrate_kbps, sample_rate, bits


@final
class AudioTagStore:
    """Single typing boundary around mutagen for reading, writing, and Picard naming."""

    @staticmethod
    def read(path: Path) -> AudioTagMetadata:
        try:
            audio: object = mutagen.File(path, easy=True)  # pyright: ignore[reportPrivateImportUsage, reportUnknownMemberType, reportUnknownVariableType]
        except Exception as exc:
            raise HandlerError(f"Failed to read audio tags from {path}: {exc}") from exc
        if audio is None:
            raise HandlerError(f"Unsupported or unreadable audio file: {path}")

        tags: object = getattr(audio, "tags", None)
        artists = _read_list(tags, "artist")
        albumartists = _read_list(tags, "albumartist")
        genres = _read_list(tags, "genre")
        title = _read_first(tags, "title")
        album = _read_first(tags, "album")
        date = _read_first(tags, "date")

        track_num, track_total = _parse_int_pair(_read_list(tags, "tracknumber"))
        if track_total is None:
            for total_key in ("tracktotal", "totaltracks"):
                raw_total = _read_first(tags, total_key)
                if raw_total.isdigit():
                    track_total = int(raw_total)
                    break

        disc_num, disc_total = _parse_int_pair(_read_list(tags, "discnumber"))
        if disc_total is None:
            for total_key in ("disctotal", "totaldiscs"):
                raw_total = _read_first(tags, total_key)
                if raw_total.isdigit():
                    disc_total = int(raw_total)
                    break

        codec, bitrate_kbps, sample_rate, bits = _extract_audio_info(audio, path)
        return AudioTagMetadata(
            path=path,
            title=title,
            artists=artists,
            albumartists=albumartists,
            album=album,
            date=date,
            track_number=track_num,
            track_total=track_total,
            disc_number=disc_num,
            disc_total=disc_total,
            genres=genres,
            codec=codec,
            bitrate_kbps=bitrate_kbps,
            sample_rate=sample_rate,
            bits_per_sample=bits,
        )

    @staticmethod
    def write(path: Path, meta: AudioTagMetadata) -> None:
        try:
            audio: object = mutagen.File(path, easy=True)  # pyright: ignore[reportPrivateImportUsage, reportUnknownMemberType, reportUnknownVariableType]
        except Exception as exc:
            raise HandlerError(f"Failed to open audio file {path}: {exc}") from exc
        if audio is None:
            raise HandlerError(f"Unsupported or unreadable audio file: {path}")

        tags: object = getattr(audio, "tags", None)
        if tags is None:
            add_tags: object = getattr(audio, "add_tags", None)
            if callable(add_tags):
                _ = add_tags()
                tags = getattr(audio, "tags", None)
        if tags is None:
            raise HandlerError(f"Audio container does not support easy tags: {path}")

        typed_tags = tags  # type: ignore[assignment]
        _set_or_delete(typed_tags, "title", [meta.title] if meta.title.strip() else [])
        _set_or_delete(typed_tags, "artist", meta.artists)
        _set_or_delete(typed_tags, "albumartist", meta.albumartists)
        _set_or_delete(typed_tags, "album", [meta.album] if meta.album.strip() else [])
        _set_or_delete(typed_tags, "date", [meta.date] if meta.date.strip() else [])
        _set_or_delete(typed_tags, "genre", meta.genres)

        is_id3_or_mp4 = isinstance(tags, (EasyID3, EasyMP4))
        if is_id3_or_mp4:
            if meta.track_number is not None:
                track_val = (
                    f"{meta.track_number}/{meta.track_total}"
                    if meta.track_total is not None
                    else str(meta.track_number)
                )
                _set_or_delete(typed_tags, "tracknumber", [track_val])
            else:
                _set_or_delete(typed_tags, "tracknumber", [])

            if meta.disc_number is not None:
                disc_val = (
                    f"{meta.disc_number}/{meta.disc_total}"
                    if meta.disc_total is not None
                    else str(meta.disc_number)
                )
                _set_or_delete(typed_tags, "discnumber", [disc_val])
            else:
                _set_or_delete(typed_tags, "discnumber", [])
        else:
            _set_or_delete(
                typed_tags,
                "tracknumber",
                [str(meta.track_number)] if meta.track_number is not None else [],
            )
            _set_or_delete(
                typed_tags,
                "totaltracks",
                [str(meta.track_total)] if meta.track_total is not None else [],
            )
            _set_or_delete(
                typed_tags,
                "discnumber",
                [str(meta.disc_number)] if meta.disc_number is not None else [],
            )
            _set_or_delete(
                typed_tags,
                "totaldiscs",
                [str(meta.disc_total)] if meta.disc_total is not None else [],
            )

        save: object = getattr(audio, "save", None)
        if not callable(save):
            raise HandlerError(f"Cannot save tags for {path}")
        try:
            _ = save()
        except Exception as exc:
            raise HandlerError(f"Failed to save audio tags to {path}: {exc}") from exc

    @staticmethod
    def render_picard_rel_path(meta: AudioTagMetadata) -> tuple[str, str, str] | None:
        """
        Render the user's MusicBrainz Picard naming script:
          $if2($getmulti(%albumartist%,0),$getmulti(%artist%,0))/
          $if2(%album%,[standalone recordings])/
          $if($gt(%totaldiscs%,1),%discnumber%-,)
          $if($and(%album%,%tracknumber%),$num(%tracknumber%,2) - ,)
          %artist% - %title%
        """
        artists_clean = [a.strip() for a in meta.artists if a.strip()]
        albumartists_clean = [a.strip() for a in meta.albumartists if a.strip()]
        artist_joined = "; ".join(artists_clean)
        title = meta.title.strip()
        if not artist_joined or not title:
            return None

        primary_artist = albumartists_clean[0] if albumartists_clean else artists_clean[0]
        artist_folder = _sanitize_picard_component(primary_artist)

        album_raw = meta.album.strip()
        if album_raw:
            album_folder = _sanitize_picard_component(album_raw)
        else:
            album_folder = "[standalone recordings]"

        disc_prefix = ""
        if meta.disc_total is not None and meta.disc_total > 1 and meta.disc_number is not None:
            disc_prefix = f"{meta.disc_number}-"

        track_prefix = ""
        if album_raw and meta.track_number is not None:
            track_prefix = f"{meta.track_number:02d} - "

        raw_stem = f"{disc_prefix}{track_prefix}{artist_joined} - {title}"
        track_stem = _sanitize_picard_component(raw_stem)
        if not artist_folder or not album_folder or not track_stem:
            return None
        return artist_folder, album_folder, track_stem

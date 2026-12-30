"""Embedded audio tag reader/writer and MusicBrainz Picard path renderer."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol, cast, final

import mutagen  # pyright: ignore[reportMissingTypeStubs]
from mutagen.apev2 import APEv2  # pyright: ignore[reportMissingTypeStubs]
from mutagen.asf import ASFTags  # pyright: ignore[reportMissingTypeStubs]
from mutagen.easyid3 import EasyID3  # pyright: ignore[reportMissingTypeStubs]
from mutagen.easymp4 import EasyMP4  # pyright: ignore[reportMissingTypeStubs]
from mutagen.id3 import (  # pyright: ignore[reportMissingTypeStubs]
    ID3,
    TALB,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
)

from metadata_handler.models import AudioTagMetadata, HandlerError

_PICARD_ILLEGAL_RE = re.compile(r'[<>:"/\\|?*]')
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f]")


def split_semicolon_values(values: list[str]) -> list[str]:
    """Split `;`-delimited entries, trim whitespace, drop empties, and dedupe case-insensitively."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        for part in raw.split(";"):
            cleaned = part.strip()
            if not cleaned:
                continue
            key = cleaned.lower()
            if key not in seen:
                seen.add(key)
                out.append(cleaned)
    return out


def has_unsplit_semicolon(values: list[str]) -> bool:
    """Return True if any raw tag value contains an unsplit `;` separator."""
    return any(";" in entry for entry in values)


def _sanitize_picard_component(text: str) -> str:
    """Replace Windows-illegal characters with '_' to match MusicBrainz Picard defaults."""
    s = _PICARD_ILLEGAL_RE.sub("_", text)
    s = _CONTROL_CHARS_RE.sub("", s)
    return s.strip().rstrip(".")

AUDIO_EXTENSIONS = frozenset(
    {
        ".flac",
        ".mp3",
        ".mp2",
        ".m4a",
        ".m4b",
        ".m4p",
        ".aac",
        ".alac",
        ".ogg",
        ".oga",
        ".opus",
        ".spx",
        ".wav",
        ".wave",
        ".aiff",
        ".aif",
        ".aifc",
        ".wma",
        ".asf",
        ".wv",
        ".ape",
        ".mpc",
        ".mp+",
        ".mpp",
        ".ofr",
        ".ofs",
        ".tak",
        ".tta",
        ".dsf",
        ".dff",
        ".ac3",
        ".eac3",
        ".dts",
        ".mka",
        ".weba",
        ".caf",
        ".amr",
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


def _read_id3_list(tags: object, frame_id: str) -> list[str]:
    getall: object = getattr(tags, "getall", None)
    if not callable(getall):
        return []
    frames: object = getall(frame_id)
    if not isinstance(frames, list):
        return []
    out: list[str] = []
    for frame in frames:  # pyright: ignore[reportUnknownVariableType]
        text_attr: object = getattr(frame, "text", None)  # pyright: ignore[reportUnknownArgumentType]
        if isinstance(text_attr, list):
            for entry in text_attr:  # pyright: ignore[reportUnknownVariableType]
                text = str(entry).strip()  # pyright: ignore[reportUnknownArgumentType]
                if text:
                    out.append(text)
    return out


def _read_id3_first(tags: object, frame_id: str) -> str:
    items = _read_id3_list(tags, frame_id)
    return items[0] if items else ""


def _set_id3_frame(
    tags: object,
    frame_id: str,
    frame_cls: object,
    values: list[str],
) -> None:
    delall: object = getattr(tags, "delall", None)
    if callable(delall):
        _ = delall(frame_id)
    cleaned = [v.strip() for v in values if v.strip()]
    if not cleaned:
        return
    add: object = getattr(tags, "add", None)
    if callable(add) and callable(frame_cls):
        frame = frame_cls(encoding=3, text=cleaned)
        _ = add(frame)


def _read_ape_list(tags: object, key: str) -> list[str]:
    if tags is None or not hasattr(tags, "get"):
        return []
    raw: object = cast(_MutagenTags, tags).get(key)
    if raw is None:
        return []
    if isinstance(raw, str):
        stripped = raw.strip()
        return [stripped] if stripped else []
    if isinstance(raw, (bytes, bytearray)):
        decoded = raw.decode("utf-8", errors="replace").strip()
        return [decoded] if decoded else []
    if isinstance(raw, list):
        out: list[str] = []
        for entry in raw:  # pyright: ignore[reportUnknownVariableType]
            text = str(entry).strip()  # pyright: ignore[reportUnknownArgumentType]
            if text:
                out.append(text)
        return out
    iter_attr: object = getattr(raw, "__iter__", None)
    if callable(iter_attr):
        out_iter: list[str] = []
        for entry in cast(list[object], list(raw)):  # type: ignore[call-overload]
            text = str(entry).strip()
            if text:
                out_iter.append(text)
        return out_iter
    text_single = str(raw).strip()
    return [text_single] if text_single else []


def _read_ape_first(tags: object, key: str) -> str:
    items = _read_ape_list(tags, key)
    return items[0] if items else ""


def _read_asf_list(tags: object, key: str) -> list[str]:
    if tags is None or not hasattr(tags, "get"):
        return []
    raw: object = cast(_MutagenTags, tags).get(key)
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for attr in raw:  # pyright: ignore[reportUnknownVariableType]
        val: object = getattr(attr, "value", attr)  # pyright: ignore[reportUnknownArgumentType]
        text = str(val).strip()
        if text:
            out.append(text)
    return out


def _read_asf_first(tags: object, key: str) -> str:
    items = _read_asf_list(tags, key)
    return items[0] if items else ""


def _format_int_pair(num: int | None, total: int | None) -> list[str]:
    if num is None:
        return []
    return [f"{num}/{total}" if total is not None else str(num)]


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
        if isinstance(tags, ID3):
            artists = _read_id3_list(tags, "TPE1")
            albumartists = _read_id3_list(tags, "TPE2")
            genres = _read_id3_list(tags, "TCON")
            title = _read_id3_first(tags, "TIT2")
            album = _read_id3_first(tags, "TALB")
            date = _read_id3_first(tags, "TDRC") or _read_id3_first(tags, "TYER")
            track_num, track_total = _parse_int_pair(_read_id3_list(tags, "TRCK"))
            disc_num, disc_total = _parse_int_pair(_read_id3_list(tags, "TPOS"))
        elif isinstance(tags, APEv2):
            artists = _read_ape_list(tags, "Artist")
            albumartists = _read_ape_list(tags, "Album Artist") or _read_ape_list(
                tags, "AlbumArtist"
            )
            genres = _read_ape_list(tags, "Genre")
            title = _read_ape_first(tags, "Title")
            album = _read_ape_first(tags, "Album")
            date = _read_ape_first(tags, "Date") or _read_ape_first(tags, "Year")
            track_num, track_total = _parse_int_pair(_read_ape_list(tags, "Track"))
            disc_num, disc_total = _parse_int_pair(_read_ape_list(tags, "Disc"))
        elif isinstance(tags, ASFTags):
            artists = _read_asf_list(tags, "Author")
            albumartists = _read_asf_list(tags, "WM/AlbumArtist")
            genres = _read_asf_list(tags, "WM/Genre")
            title = _read_asf_first(tags, "Title")
            album = _read_asf_first(tags, "WM/AlbumTitle")
            date = _read_asf_first(tags, "WM/Year")
            track_num, track_total = _parse_int_pair(
                _read_asf_list(tags, "WM/TrackNumber")
            )
            disc_num, disc_total = _parse_int_pair(
                _read_asf_list(tags, "WM/PartOfSet")
            )
        else:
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
        norm_artists = split_semicolon_values(meta.artists)
        norm_albumartists = split_semicolon_values(meta.albumartists)
        title_vals = [meta.title] if meta.title.strip() else []
        album_vals = [meta.album] if meta.album.strip() else []
        date_vals = [meta.date] if meta.date.strip() else []
        track_pair = _format_int_pair(meta.track_number, meta.track_total)
        disc_pair = _format_int_pair(meta.disc_number, meta.disc_total)

        if isinstance(tags, ID3):
            _set_id3_frame(typed_tags, "TIT2", TIT2, title_vals)
            _set_id3_frame(typed_tags, "TPE1", TPE1, norm_artists)
            _set_id3_frame(typed_tags, "TPE2", TPE2, norm_albumartists)
            _set_id3_frame(typed_tags, "TALB", TALB, album_vals)
            _set_id3_frame(typed_tags, "TDRC", TDRC, date_vals)
            _set_id3_frame(typed_tags, "TYER", TDRC, [])
            _set_id3_frame(typed_tags, "TRCK", TRCK, track_pair)
            _set_id3_frame(typed_tags, "TPOS", TPOS, disc_pair)
            _set_id3_frame(typed_tags, "TCON", TCON, meta.genres)
        elif isinstance(tags, APEv2):
            _set_or_delete(typed_tags, "Title", title_vals)
            _set_or_delete(typed_tags, "Artist", norm_artists)
            _set_or_delete(typed_tags, "Album Artist", norm_albumartists)
            _set_or_delete(typed_tags, "Album", album_vals)
            _set_or_delete(typed_tags, "Date", date_vals)
            _set_or_delete(typed_tags, "Track", track_pair)
            _set_or_delete(typed_tags, "Disc", disc_pair)
            _set_or_delete(typed_tags, "Genre", meta.genres)
        elif isinstance(tags, ASFTags):
            _set_or_delete(typed_tags, "Title", title_vals)
            _set_or_delete(typed_tags, "Author", norm_artists)
            _set_or_delete(typed_tags, "WM/AlbumArtist", norm_albumartists)
            _set_or_delete(typed_tags, "WM/AlbumTitle", album_vals)
            _set_or_delete(typed_tags, "WM/Year", date_vals)
            _set_or_delete(typed_tags, "WM/TrackNumber", track_pair)
            _set_or_delete(typed_tags, "WM/PartOfSet", disc_pair)
            _set_or_delete(typed_tags, "WM/Genre", meta.genres)
        else:
            _set_or_delete(typed_tags, "title", title_vals)
            _set_or_delete(typed_tags, "artist", norm_artists)
            _set_or_delete(typed_tags, "albumartist", norm_albumartists)
            _set_or_delete(typed_tags, "album", album_vals)
            _set_or_delete(typed_tags, "date", date_vals)
            _set_or_delete(typed_tags, "genre", meta.genres)

            is_id3_or_mp4 = isinstance(tags, (EasyID3, EasyMP4))
            if is_id3_or_mp4:
                _set_or_delete(typed_tags, "tracknumber", track_pair)
                _set_or_delete(typed_tags, "discnumber", disc_pair)
            else:
                if "artists" in typed_tags:
                    _set_or_delete(typed_tags, "artists", norm_artists)
                if "albumartists" in typed_tags:
                    _set_or_delete(typed_tags, "albumartists", norm_albumartists)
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
            if isinstance(tags, (ID3, EasyID3)):
                _ = save(v2_version=4)
            else:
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
        artists_clean = split_semicolon_values(meta.artists)
        albumartists_clean = split_semicolon_values(meta.albumartists)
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

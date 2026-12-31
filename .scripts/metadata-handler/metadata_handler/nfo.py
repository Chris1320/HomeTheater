"""Safe `.nfo` XML reading, writing, generation, and unified diff previews."""

from __future__ import annotations

import difflib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import final

from metadata_handler.audio_tags import split_semicolon_values
from metadata_handler.clients import RadarrMovie, SonarrEpisode, SonarrSeries
from metadata_handler.models import HandlerError, NfoMetadata
from metadata_handler.naming import YtDlpMetadata


def _dedupe_values(values: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        cleaned = raw.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            out.append(cleaned)
    return out


def _child_text(root: ET.Element, tag: str) -> str:
    node = root.find(tag)
    if node is None or node.text is None:
        return ""
    return node.text.strip()


def _replace_tag_values(
    root: ET.Element,
    tag: str,
    values: list[str],
    *,
    after_tag: str | None = None,
) -> None:
    """Replace repeated child elements in place without reordering when unchanged."""
    existing = list(root.findall(tag))
    existing_values = [el.text.strip() if el.text else "" for el in existing]
    if existing_values == values:
        return

    children = list(root)
    if existing:
        insert_at = children.index(existing[0])
    elif after_tag is not None:
        after_indices = [idx for idx, el in enumerate(children) if el.tag == after_tag]
        insert_at = (after_indices[-1] + 1) if after_indices else len(children)
    else:
        insert_at = len(children)

    for el in existing:
        root.remove(el)
    for offset, value in enumerate(values):
        node = ET.Element(tag)
        node.text = value
        root.insert(insert_at + offset, node)


def _merge_tag_values(root: ET.Element, tag: str, values: list[str]) -> None:
    """Append missing `tag` values case-insensitively without removing existing ones."""
    existing = list(root.findall(tag))
    existing_keys = {
        el.text.strip().lower() for el in existing if el.text and el.text.strip()
    }
    to_add = [v for v in _dedupe_values(values) if v.lower() not in existing_keys]
    if not to_add:
        return

    children = list(root)
    insert_at = (children.index(existing[-1]) + 1) if existing else len(children)
    for offset, value in enumerate(to_add):
        node = ET.Element(tag)
        node.text = value
        root.insert(insert_at + offset, node)


def _set_or_create(root: ET.Element, tag: str, value: str) -> None:
    node = root.find(tag)
    if value == "":
        if node is not None:
            root.remove(node)
        return
    if node is None:
        node = ET.SubElement(root, tag)
    node.text = value


def _set_unique_id(
    root: ET.Element, id_type: str, value: str, *, default: bool = False
) -> None:
    existing: ET.Element | None = None
    for elem in root.findall("uniqueid"):
        if elem.get("type", "").lower() == id_type.lower():
            existing = elem
            break
    if value == "":
        if existing is not None:
            root.remove(existing)
        return
    if existing is None:
        existing = ET.SubElement(root, "uniqueid", {"type": id_type})
    existing.text = value
    if default:
        existing.set("default", "true")


def _extract_unique_id(root: ET.Element, id_type: str) -> str:
    for elem in root.findall("uniqueid"):
        if elem.get("type", "").lower() == id_type.lower() and elem.text:
            return elem.text.strip()
    return ""


def _serialize_tree(root: ET.Element) -> str:
    ET.indent(root, space="  ")
    raw = ET.tostring(root, encoding="unicode", xml_declaration=False)
    return '<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n' + raw + "\n"


@final
class NfoStore:
    """Read, validate, generate, diff, and persist Kodi/Jellyfin NFO XML files."""

    @staticmethod
    def read(path: Path) -> NfoMetadata:
        try:
            raw_xml = path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise HandlerError(f"Failed to read NFO {path}: {exc}") from exc
        try:
            root = ET.fromstring(raw_xml)
        except ET.ParseError as exc:
            raise HandlerError(f"Malformed NFO XML in {path}: {exc}") from exc

        imdb_id = _child_text(root, "imdbid") or _child_text(root, "imdb_id")
        if not imdb_id:
            imdb_id = _extract_unique_id(root, "imdb")
        tmdb_id = _child_text(root, "tmdbid") or _extract_unique_id(root, "tmdb")
        tvdb_id = _child_text(root, "tvdbid") or _extract_unique_id(root, "tvdb")
        youtube_id = _extract_unique_id(root, "youtube")

        tags = [el.text.strip() for el in root.findall("tag") if el.text and el.text.strip()]
        genres = [
            el.text.strip() for el in root.findall("genre") if el.text and el.text.strip()
        ]
        lock_raw = _child_text(root, "lockdata").lower()

        return NfoMetadata(
            path=path,
            root_tag=root.tag,
            title=_child_text(root, "title") or _child_text(root, "name"),
            sort_title=_child_text(root, "sorttitle") or _child_text(root, "sortname"),
            year=_child_text(root, "year"),
            plot=_child_text(root, "plot") or _child_text(root, "biography"),
            aired=_child_text(root, "aired") or _child_text(root, "premiered"),
            season=_child_text(root, "season"),
            episode=_child_text(root, "episode"),
            imdb_id=imdb_id,
            tmdb_id=tmdb_id,
            tvdb_id=tvdb_id,
            youtube_id=youtube_id,
            studio=_child_text(root, "studio"),
            tags=tags,
            genres=genres,
            lockdata=lock_raw in {"true", "1", "yes"},
            raw_xml=raw_xml,
        )

    @staticmethod
    def build_xml(
        meta: NfoMetadata,
        existing_path: Path | None = None,
        *,
        preserve_existing: bool = False,
    ) -> str:
        root: ET.Element
        if existing_path is not None and existing_path.is_file():
            try:
                existing_raw = existing_path.read_text(encoding="utf-8-sig")
                root = ET.fromstring(existing_raw)
            except (OSError, ET.ParseError):
                root = ET.Element(meta.root_tag or "movie")
        else:
            root = ET.Element(meta.root_tag or "movie")

        def _write_field(tag: str, raw_val: str) -> None:
            cleaned = raw_val.strip()
            if preserve_existing and not cleaned:
                return
            _set_or_create(root, tag, cleaned)

        if root.tag == "artist":
            _write_field("name", meta.title)
            _write_field("title", meta.title)
            _write_field("sortname", meta.sort_title)
            _write_field("biography", meta.plot)
        else:
            _write_field("title", meta.title)
            _write_field("sorttitle", meta.sort_title)
            _write_field("year", meta.year)
            _write_field("plot", meta.plot)
            if root.tag in {"episodedetails", "musicvideo"}:
                _write_field("aired", meta.aired)
            else:
                _write_field("premiered", meta.aired)

            if root.tag in {"episodedetails", "season"}:
                _write_field("season", meta.season)
            if root.tag == "episodedetails":
                _write_field("episode", meta.episode)

        if meta.studio.strip() or (not preserve_existing and root.find("studio") is not None):
            _set_or_create(root, "studio", meta.studio.strip())

        for id_type, raw_id in (
            ("imdb", meta.imdb_id),
            ("tmdb", meta.tmdb_id),
            ("tvdb", meta.tvdb_id),
            ("youtube", meta.youtube_id),
        ):
            cleaned_id = raw_id.strip()
            if cleaned_id or not preserve_existing:
                _set_unique_id(root, id_type, cleaned_id)
        for legacy_tag, raw_id in (
            ("imdbid", meta.imdb_id),
            ("tmdbid", meta.tmdb_id),
            ("tvdbid", meta.tvdb_id),
        ):
            cleaned_id = raw_id.strip()
            if cleaned_id or (not preserve_existing and root.find(legacy_tag) is not None):
                _set_or_create(root, legacy_tag, cleaned_id)

        if preserve_existing:
            _merge_tag_values(root, "tag", meta.tags)
            _merge_tag_values(root, "genre", meta.genres)
            if root.find("lockdata") is None:
                _set_or_create(root, "lockdata", "true" if meta.lockdata else "false")
        else:
            for tag_name in ("tag", "genre"):
                for existing in list(root.findall(tag_name)):
                    root.remove(existing)
            for value in meta.tags:
                cleaned = value.strip()
                if cleaned:
                    el = ET.SubElement(root, "tag")
                    el.text = cleaned
            for value in meta.genres:
                cleaned = value.strip()
                if cleaned:
                    el = ET.SubElement(root, "genre")
                    el.text = cleaned
            _set_or_create(root, "lockdata", "true" if meta.lockdata else "false")
        return _serialize_tree(root)

    @staticmethod
    def validate_raw_xml(raw_xml: str) -> None:
        try:
            _ = ET.fromstring(raw_xml)
        except ET.ParseError as exc:
            raise HandlerError(f"Invalid XML: {exc}") from exc

    @staticmethod
    def write_raw(path: Path, raw_xml: str) -> None:
        NfoStore.validate_raw_xml(raw_xml)
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(raw_xml, encoding="utf-8")

    @staticmethod
    def diff_preview(path: Path, new_xml: str) -> str:
        old_lines: list[str] = []
        if path.is_file():
            try:
                old_lines = path.read_text(encoding="utf-8-sig").splitlines()
            except OSError:
                old_lines = []
        new_lines = new_xml.splitlines()
        diff = difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{path.name}",
            tofile=f"b/{path.name}",
            lineterm="",
        )
        return "\n".join(diff)

    @staticmethod
    def update_episode_numbers(
        nfo_path: Path,
        *,
        season: int | None = None,
        episode: int | None = None,
    ) -> str:
        try:
            raw_xml = nfo_path.read_text(encoding="utf-8-sig")
            root = ET.fromstring(raw_xml)
        except (OSError, ET.ParseError) as exc:
            raise HandlerError(f"Failed to read NFO {nfo_path}: {exc}") from exc
        if season is not None:
            _set_or_create(root, "season", str(season))
        if episode is not None:
            _set_or_create(root, "episode", str(episode))
        return _serialize_tree(root)

    @staticmethod
    def from_ytdlp_episode(
        nfo_path: Path,
        info: YtDlpMetadata,
        season: int | None,
        episode: int | None,
    ) -> str:
        meta = NfoMetadata(
            path=nfo_path,
            root_tag="episodedetails",
            title=info.effective_title(),
            year=info.effective_year(),
            plot=info.description.strip(),
            aired=info.effective_date(),
            season=str(season) if season is not None else "",
            episode=str(episode) if episode is not None else "",
            youtube_id=info.id.strip(),
            studio=(info.channel or info.uploader).strip(),
            lockdata=False,
        )
        return NfoStore.build_xml(meta, existing_path=nfo_path, preserve_existing=True)

    @staticmethod
    def from_ytdlp_music_video(nfo_path: Path, info: YtDlpMetadata, artist: str) -> str:
        meta = NfoMetadata(
            path=nfo_path,
            root_tag="musicvideo",
            title=info.effective_title(),
            year=info.effective_year(),
            plot=info.description.strip(),
            aired=info.effective_date(),
            youtube_id=info.id.strip(),
            studio=(info.channel or info.uploader or artist).strip(),
            genres=["Music Video"],
            lockdata=False,
        )
        return NfoStore.build_xml(meta, existing_path=nfo_path, preserve_existing=True)

    @staticmethod
    def from_sonarr_series(nfo_path: Path, series: SonarrSeries) -> str:
        meta = NfoMetadata(
            path=nfo_path,
            root_tag="tvshow",
            title=series.title,
            year=str(series.year) if series.year else "",
            plot=series.overview,
            imdb_id=series.imdb_id,
            tvdb_id=str(series.tvdb_id) if series.tvdb_id else "",
            lockdata=False,
        )
        return NfoStore.build_xml(meta, existing_path=nfo_path, preserve_existing=True)

    @staticmethod
    def from_sonarr_episode(nfo_path: Path, episode: SonarrEpisode) -> str:
        meta = NfoMetadata(
            path=nfo_path,
            root_tag="episodedetails",
            title=(episode.title or "").strip(),
            year=episode.air_date[:4] if episode.air_date else "",
            plot=episode.overview,
            aired=episode.air_date or "",
            season=str(episode.season_number),
            episode=str(episode.episode_number),
            lockdata=False,
        )
        return NfoStore.build_xml(meta, existing_path=nfo_path, preserve_existing=True)

    @staticmethod
    def from_radarr_movie(nfo_path: Path, movie: RadarrMovie) -> str:
        meta = NfoMetadata(
            path=nfo_path,
            root_tag="movie",
            title=movie.title,
            year=str(movie.year) if movie.year else "",
            plot=movie.overview,
            imdb_id=movie.imdb_id,
            tmdb_id=str(movie.tmdb_id) if movie.tmdb_id else "",
            lockdata=False,
        )
        return NfoStore.build_xml(meta, existing_path=nfo_path, preserve_existing=True)

    @staticmethod
    def read_music_album_fields(
        nfo_path: Path,
    ) -> tuple[str, str, list[str], list[str], list[str]]:
        """Read raw (unsplit) music fields from `album.nfo`."""
        try:
            raw_xml = nfo_path.read_text(encoding="utf-8-sig")
            root = ET.fromstring(raw_xml)
        except (OSError, ET.ParseError) as exc:
            raise HandlerError(f"Failed to read NFO {nfo_path}: {exc}") from exc
        title = _child_text(root, "title")
        year = _child_text(root, "year")
        albumartists = [
            el.text.strip()
            for el in root.findall("albumartist")
            if el.text and el.text.strip()
        ]
        artists = [
            el.text.strip()
            for el in root.findall("artist")
            if el.text and el.text.strip()
        ]
        genres = [
            el.text.strip()
            for el in root.findall("genre")
            if el.text and el.text.strip()
        ]
        return title, year, albumartists, artists, genres

    @staticmethod
    def sync_music_album(
        nfo_path: Path,
        *,
        title: str,
        year: str,
        albumartists: list[str],
        artists: list[str],
        genres: list[str],
    ) -> str:
        """Update overlapping album fields from audio tags while preserving Jellyfin XML."""
        root: ET.Element
        if nfo_path.is_file():
            try:
                existing_raw = nfo_path.read_text(encoding="utf-8-sig")
                root = ET.fromstring(existing_raw)
            except (OSError, ET.ParseError):
                root = ET.Element("album")
                _set_or_create(root, "lockdata", "false")
        else:
            root = ET.Element("album")
            _set_or_create(root, "lockdata", "false")

        if title.strip():
            _set_or_create(root, "title", title.strip())
        if year.strip():
            _set_or_create(root, "year", year.strip())

        norm_albumartists = split_semicolon_values(albumartists)
        if norm_albumartists:
            _replace_tag_values(root, "albumartist", norm_albumartists)

        norm_artists = split_semicolon_values(artists)
        artists_same_as_albumartists = sorted(v.lower() for v in norm_artists) == sorted(
            v.lower() for v in norm_albumartists
        )
        if norm_artists and (
            root.findall("artist") or not artists_same_as_albumartists
        ):
            _replace_tag_values(
                root, "artist", norm_artists, after_tag="albumartist"
            )

        norm_genres = _dedupe_values(genres)
        if norm_genres:
            _merge_tag_values(root, "genre", norm_genres)

        return _serialize_tree(root)

    @staticmethod
    def from_music_album(
        nfo_path: Path,
        title: str,
        year: str,
        albumartists: list[str],
        genres: list[str],
        *,
        artists: list[str] | None = None,
    ) -> str:
        return NfoStore.sync_music_album(
            nfo_path,
            title=title,
            year=year,
            albumartists=albumartists,
            artists=artists if artists is not None else albumartists,
            genres=genres,
        )

    @staticmethod
    def read_music_artist_fields(nfo_path: Path) -> tuple[str, list[str]]:
        """Read raw music fields from `artist.nfo`."""
        try:
            raw_xml = nfo_path.read_text(encoding="utf-8-sig")
            root = ET.fromstring(raw_xml)
        except (OSError, ET.ParseError) as exc:
            raise HandlerError(f"Failed to read NFO {nfo_path}: {exc}") from exc
        name = _child_text(root, "name") or _child_text(root, "title")
        genres = [
            el.text.strip()
            for el in root.findall("genre")
            if el.text and el.text.strip()
        ]
        return name, genres

    @staticmethod
    def sync_music_artist(
        nfo_path: Path,
        *,
        name: str,
        genres: list[str],
    ) -> str:
        """Update overlapping artist fields from audio tags while preserving Jellyfin XML."""
        root: ET.Element
        is_new = False
        if nfo_path.is_file():
            try:
                existing_raw = nfo_path.read_text(encoding="utf-8-sig")
                root = ET.fromstring(existing_raw)
            except (OSError, ET.ParseError):
                root = ET.Element("artist")
                _set_or_create(root, "lockdata", "false")
                is_new = True
        else:
            root = ET.Element("artist")
            _set_or_create(root, "lockdata", "false")
            is_new = True

        if name.strip():
            _set_or_create(root, "name", name.strip())
            if is_new or root.find("title") is not None:
                _set_or_create(root, "title", name.strip())

        norm_genres = _dedupe_values(genres)
        if norm_genres:
            _merge_tag_values(root, "genre", norm_genres)

        return _serialize_tree(root)

    @staticmethod
    def from_music_artist(
        nfo_path: Path,
        name: str,
        genres: list[str] | None = None,
    ) -> str:
        return NfoStore.sync_music_artist(
            nfo_path,
            name=name,
            genres=list(genres or ()),
        )

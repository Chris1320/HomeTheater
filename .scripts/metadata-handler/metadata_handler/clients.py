"""HTTP API clients for Sonarr, Radarr, and Jellyfin."""

from __future__ import annotations

import json
import posixpath
import ssl
from dataclasses import dataclass
from typing import Self, final

import httpx
import truststore
from loguru import logger

from metadata_handler.config import ServiceCredentials
from metadata_handler.models import HandlerError, PayloadError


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
class RenamePreview:
    """Single pending rename returned by Sonarr/Radarr `/api/v3/rename`."""

    existing_path: str
    new_path: str

    @classmethod
    def from_object(cls, obj: dict[str, object]) -> Self:
        return cls(
            existing_path=JsonDecoder.get_str(obj, "existingPath", ""),
            new_path=JsonDecoder.get_str(obj, "newPath", ""),
        )

    @classmethod
    def list_from_json(cls, raw: str) -> list[Self]:
        return [
            cls.from_object(item)
            for item in JsonDecoder.parse_object_list(raw)
            if JsonDecoder.get_str(item, "existingPath", "")
            and JsonDecoder.get_str(item, "newPath", "")
        ]


@final
@dataclass(frozen=True)
class SonarrNamingConfig:
    """Subset of Sonarr `/api/v3/config/naming` response."""

    rename_episodes: bool = True
    replace_illegal_characters: bool = True
    colon_replacement_format: int | str = 4
    custom_colon_replacement_format: str = ""
    standard_episode_format: str = (
        "{Series CleanTitleWithoutYear} S{season:00}E{episode:00}/"
        + "{Series CleanTitleWithoutYear} {(Series Year)} - S{season:00}E{episode:00} "
        + "{[Quality Full]}{[Mediainfo AudioCodec}{ Mediainfo AudioChannels]}"
        + "{[MediaInfo VideoDynamicRangeType]}{[Mediainfo VideoCodec]}"
    )
    daily_episode_format: str = (
        "{Series CleanTitleWithoutYear} - {Air-Date}/"
        + "{Series CleanTitleWithoutYear} {(Series Year)} - {Air-Date} - {Episode CleanTitle:90} "
        + "{[Quality Full]}{[Mediainfo AudioCodec}{ Mediainfo AudioChannels]}"
        + "{[MediaInfo VideoDynamicRangeType]}{[Mediainfo VideoCodec]}"
    )
    anime_episode_format: str = (
        "{Series CleanTitleWithoutYear} S{season:00}E{episode:00} - {absolute:000}/"
        + "{Series CleanTitleWithoutYear} {(Series Year)} - S{season:00}E{episode:00} - {absolute:000} - "
        + "{[Quality Full]}{[Mediainfo AudioCodec}{ Mediainfo AudioChannels]}"
        + "{MediaInfo AudioLanguages}{[MediaInfo VideoDynamicRangeType]}"
        + "[{Mediainfo VideoCodec }{MediaInfo VideoBitDepth}bit]"
    )
    series_folder_format: str = "{Series Title} ({Series Year}) [imdbid-{ImdbId}]"
    season_folder_format: str = "Season {season:00}"
    specials_folder_format: str = "Specials"

    @classmethod
    def from_json(cls, raw: str) -> Self:
        obj = JsonDecoder.parse_object(raw)
        raw_colon = obj.get("colonReplacementFormat", 4)
        colon_fmt: int | str = 4
        if isinstance(raw_colon, str) or (
            isinstance(raw_colon, int) and not isinstance(raw_colon, bool)
        ):
            colon_fmt = raw_colon
        return cls(
            rename_episodes=JsonDecoder.get_bool(obj, "renameEpisodes", True),
            replace_illegal_characters=JsonDecoder.get_bool(
                obj, "replaceIllegalCharacters", True
            ),
            colon_replacement_format=colon_fmt,
            custom_colon_replacement_format=JsonDecoder.get_str(
                obj, "customColonReplacementFormat", ""
            ),
            standard_episode_format=JsonDecoder.get_str(
                obj, "standardEpisodeFormat", cls.standard_episode_format
            ),
            daily_episode_format=JsonDecoder.get_str(
                obj, "dailyEpisodeFormat", cls.daily_episode_format
            ),
            anime_episode_format=JsonDecoder.get_str(
                obj, "animeEpisodeFormat", cls.anime_episode_format
            ),
            series_folder_format=JsonDecoder.get_str(
                obj, "seriesFolderFormat", cls.series_folder_format
            ),
            season_folder_format=JsonDecoder.get_str(
                obj, "seasonFolderFormat", cls.season_folder_format
            ),
            specials_folder_format=JsonDecoder.get_str(
                obj, "specialsFolderFormat", cls.specials_folder_format
            ),
        )


@final
@dataclass(frozen=True)
class SonarrSeries:
    """Subset of Sonarr `/api/v3/series` item."""

    id: int
    title: str
    clean_title: str = ""
    title_slug: str = ""
    year: int | None = None
    imdb_id: str = ""
    tvdb_id: int | None = None
    series_type: str = "standard"
    path: str = ""
    overview: str = ""

    @classmethod
    def from_object(cls, obj: dict[str, object]) -> Self:
        return cls(
            id=JsonDecoder.get_req_int(obj, "id"),
            title=JsonDecoder.get_req_str(obj, "title"),
            clean_title=JsonDecoder.get_str(obj, "cleanTitle", ""),
            title_slug=JsonDecoder.get_str(obj, "titleSlug", ""),
            year=JsonDecoder.get_opt_int(obj, "year"),
            imdb_id=JsonDecoder.get_str(obj, "imdbId", ""),
            tvdb_id=JsonDecoder.get_opt_int(obj, "tvdbId"),
            series_type=JsonDecoder.get_str(obj, "seriesType", "standard"),
            path=JsonDecoder.get_str(obj, "path", ""),
            overview=JsonDecoder.get_str(obj, "overview", ""),
        )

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
    overview: str = ""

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
            overview=JsonDecoder.get_str(obj, "overview", ""),
        )

    @classmethod
    def list_from_json(cls, raw: str) -> list[Self]:
        return [cls.from_object(item) for item in JsonDecoder.parse_object_list(raw)]


@final
@dataclass(frozen=True)
class RadarrNamingConfig:
    """Subset of Radarr `/api/v3/config/naming` response."""

    rename_movies: bool = True
    replace_illegal_characters: bool = True
    colon_replacement_format: int | str = "smart"
    standard_movie_format: str = (
        "{Movie CleanTitle} {(Release Year)} - {{Edition Tags}} "
        + "{[Quality Full]}{[Mediainfo AudioCodec}{ Mediainfo AudioChannels]}"
        + "{[MediaInfo VideoDynamicRangeType]}{[Mediainfo VideoCodec]}"
    )
    movie_folder_format: str = "{Movie Title} ({Release Year}) [imdbid-{ImdbId}]"

    @classmethod
    def from_json(cls, raw: str) -> Self:
        obj = JsonDecoder.parse_object(raw)
        raw_colon = obj.get("colonReplacementFormat", "smart")
        colon_fmt: int | str = "smart"
        if isinstance(raw_colon, str) or (
            isinstance(raw_colon, int) and not isinstance(raw_colon, bool)
        ):
            colon_fmt = raw_colon
        return cls(
            rename_movies=JsonDecoder.get_bool(obj, "renameMovies", True),
            replace_illegal_characters=JsonDecoder.get_bool(
                obj, "replaceIllegalCharacters", True
            ),
            colon_replacement_format=colon_fmt,
            standard_movie_format=JsonDecoder.get_str(
                obj, "standardMovieFormat", cls.standard_movie_format
            ),
            movie_folder_format=JsonDecoder.get_str(
                obj, "movieFolderFormat", cls.movie_folder_format
            ),
        )


@final
@dataclass(frozen=True)
class RadarrMovie:
    """Subset of Radarr `/api/v3/movie` item."""

    id: int
    title: str
    clean_title: str = ""
    year: int | None = None
    imdb_id: str = ""
    tmdb_id: int | None = None
    path: str = ""
    overview: str = ""
    edition: str = ""
    movie_file_rel_path: str = ""

    @classmethod
    def from_object(cls, obj: dict[str, object]) -> Self:
        movie_file = JsonDecoder.get_object(obj, "movieFile")
        return cls(
            id=JsonDecoder.get_req_int(obj, "id"),
            title=JsonDecoder.get_req_str(obj, "title"),
            clean_title=JsonDecoder.get_str(obj, "cleanTitle", ""),
            year=JsonDecoder.get_opt_int(obj, "year"),
            imdb_id=JsonDecoder.get_str(obj, "imdbId", ""),
            tmdb_id=JsonDecoder.get_opt_int(obj, "tmdbId"),
            path=JsonDecoder.get_str(obj, "path", ""),
            overview=JsonDecoder.get_str(obj, "overview", ""),
            edition=JsonDecoder.get_str(movie_file, "edition", ""),
            movie_file_rel_path=JsonDecoder.get_str(movie_file, "relativePath", ""),
        )

    @classmethod
    def list_from_json(cls, raw: str) -> list[Self]:
        return [cls.from_object(item) for item in JsonDecoder.parse_object_list(raw)]


def _build_ssl_context() -> ssl.SSLContext:
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


@final
class SonarrClient:
    """Minimal Sonarr API v3 client using the OS certificate store."""

    url: str
    _client: httpx.Client

    def __init__(self, creds: ServiceCredentials, timeout: float = 30.0) -> None:
        self.url = creds.url
        self._client = httpx.Client(
            base_url=creds.url,
            headers={"X-Api-Key": creds.api_key},
            verify=_build_ssl_context(),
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
            logger.error("Sonarr GET {} returned HTTP {}", path, exc.response.status_code)
            raise HandlerError(
                f"Sonarr GET {path} returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Sonarr GET {} failed: {}", path, exc)
            raise HandlerError(f"Sonarr GET {path} failed: {exc}") from exc

    def _put_json(
        self,
        path: str,
        payload: dict[str, object],
        params: dict[str, str] | None = None,
    ) -> str:
        try:
            resp = self._client.put(path, params=params, json=payload)
            _ = resp.raise_for_status()
            return resp.text
        except httpx.HTTPStatusError as exc:
            logger.error("Sonarr PUT {} returned HTTP {}", path, exc.response.status_code)
            raise HandlerError(
                f"Sonarr PUT {path} returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Sonarr PUT {} failed: {}", path, exc)
            raise HandlerError(f"Sonarr PUT {path} failed: {exc}") from exc

    def _post_json(self, path: str, payload: dict[str, object]) -> str:
        try:
            resp = self._client.post(path, json=payload)
            _ = resp.raise_for_status()
            return resp.text
        except httpx.HTTPStatusError as exc:
            logger.error("Sonarr POST {} returned HTTP {}", path, exc.response.status_code)
            raise HandlerError(
                f"Sonarr POST {path} returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Sonarr POST {} failed: {}", path, exc)
            raise HandlerError(f"Sonarr POST {path} failed: {exc}") from exc

    def get_naming_config(self) -> SonarrNamingConfig:
        raw = self._get_text("/api/v3/config/naming")
        cfg = SonarrNamingConfig.from_json(raw)
        logger.info("Sonarr naming config fetched (seriesFolderFormat='{}')", cfg.series_folder_format)
        return cfg

    def get_all_series(self) -> list[SonarrSeries]:
        raw = self._get_text("/api/v3/series")
        series = SonarrSeries.list_from_json(raw)
        logger.info("Sonarr series fetched: {} item(s)", len(series))
        return series

    def get_series(self, series_id: int) -> SonarrSeries:
        raw = self._get_text(f"/api/v3/series/{series_id}")
        series = SonarrSeries.from_object(JsonDecoder.parse_object(raw))
        logger.debug("Sonarr series #{} fetched: '{}'", series_id, series.title)
        return series

    def get_episodes(self, series_id: int) -> list[SonarrEpisode]:
        raw = self._get_text("/api/v3/episode", params={"seriesId": series_id})
        episodes = SonarrEpisode.list_from_json(raw)
        logger.debug("Sonarr episodes fetched for series #{}: {} episode(s)", series_id, len(episodes))
        return episodes

    def get_episode_file_paths(self, series_id: int) -> set[str]:
        raw = self._get_text("/api/v3/episodefile", params={"seriesId": series_id})
        paths: set[str] = set()
        for entry in JsonDecoder.parse_object_list(raw):
            rel = JsonDecoder.get_str(entry, "relativePath", "").replace("\\", "/").lstrip("/")
            if rel:
                paths.add(rel)
        logger.debug("Sonarr episode files fetched for series #{}: {} file(s)", series_id, len(paths))
        return paths

    def get_rename_previews(self, series_id: int) -> list[RenamePreview]:
        raw = self._get_text("/api/v3/rename", params={"seriesId": series_id})
        previews = RenamePreview.list_from_json(raw)
        logger.debug("Sonarr rename previews fetched for series #{}: {} item(s)", series_id, len(previews))
        return previews

    def update_series_path_and_rescan(
        self, series_id: int, new_folder_name: str
    ) -> str:
        raw = self._get_text(f"/api/v3/series/{series_id}")
        obj = JsonDecoder.parse_object(raw)
        current_path = JsonDecoder.get_req_str(obj, "path")
        parent = posixpath.dirname(current_path.rstrip("/"))
        new_path = posixpath.join(parent, new_folder_name)
        obj["path"] = new_path
        _ = self._put_json(
            f"/api/v3/series/{series_id}",
            obj,
            params={"moveFiles": "false"},
        )
        _ = self._post_json(
            "/api/v3/command",
            {"name": "RescanSeries", "seriesId": series_id},
        )
        logger.info("Sonarr series #{} path updated to '{}' and RescanSeries queued", series_id, new_path)
        return new_path


@final
class RadarrClient:
    """Minimal Radarr API v3 client using the OS certificate store."""

    url: str
    _client: httpx.Client

    def __init__(self, creds: ServiceCredentials, timeout: float = 30.0) -> None:
        self.url = creds.url
        self._client = httpx.Client(
            base_url=creds.url,
            headers={"X-Api-Key": creds.api_key},
            verify=_build_ssl_context(),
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
            logger.error("Radarr GET {} returned HTTP {}", path, exc.response.status_code)
            raise HandlerError(
                f"Radarr GET {path} returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Radarr GET {} failed: {}", path, exc)
            raise HandlerError(f"Radarr GET {path} failed: {exc}") from exc

    def _put_json(
        self,
        path: str,
        payload: dict[str, object],
        params: dict[str, str] | None = None,
    ) -> str:
        try:
            resp = self._client.put(path, params=params, json=payload)
            _ = resp.raise_for_status()
            return resp.text
        except httpx.HTTPStatusError as exc:
            logger.error("Radarr PUT {} returned HTTP {}", path, exc.response.status_code)
            raise HandlerError(
                f"Radarr PUT {path} returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Radarr PUT {} failed: {}", path, exc)
            raise HandlerError(f"Radarr PUT {path} failed: {exc}") from exc

    def _post_json(self, path: str, payload: dict[str, object]) -> str:
        try:
            resp = self._client.post(path, json=payload)
            _ = resp.raise_for_status()
            return resp.text
        except httpx.HTTPStatusError as exc:
            logger.error("Radarr POST {} returned HTTP {}", path, exc.response.status_code)
            raise HandlerError(
                f"Radarr POST {path} returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Radarr POST {} failed: {}", path, exc)
            raise HandlerError(f"Radarr POST {path} failed: {exc}") from exc

    def get_naming_config(self) -> RadarrNamingConfig:
        raw = self._get_text("/api/v3/config/naming")
        cfg = RadarrNamingConfig.from_json(raw)
        logger.info("Radarr naming config fetched (movieFolderFormat='{}')", cfg.movie_folder_format)
        return cfg

    def get_all_movies(self) -> list[RadarrMovie]:
        raw = self._get_text("/api/v3/movie")
        movies = RadarrMovie.list_from_json(raw)
        logger.info("Radarr movies fetched: {} item(s)", len(movies))
        return movies

    def get_movie(self, movie_id: int) -> RadarrMovie:
        raw = self._get_text(f"/api/v3/movie/{movie_id}")
        movie = RadarrMovie.from_object(JsonDecoder.parse_object(raw))
        logger.debug("Radarr movie #{} fetched: '{}'", movie_id, movie.title)
        return movie

    def get_rename_previews(self, movie_id: int) -> list[RenamePreview]:
        raw = self._get_text("/api/v3/rename", params={"movieId": movie_id})
        previews = RenamePreview.list_from_json(raw)
        logger.debug("Radarr rename previews fetched for movie #{}: {} item(s)", movie_id, len(previews))
        return previews

    def update_movie_path_and_rescan(
        self, movie_id: int, new_folder_name: str
    ) -> str:
        raw = self._get_text(f"/api/v3/movie/{movie_id}")
        obj = JsonDecoder.parse_object(raw)
        current_path = JsonDecoder.get_req_str(obj, "path")
        parent = posixpath.dirname(current_path.rstrip("/"))
        new_path = posixpath.join(parent, new_folder_name)
        obj["path"] = new_path
        _ = self._put_json(
            f"/api/v3/movie/{movie_id}",
            obj,
            params={"moveFiles": "false"},
        )
        _ = self._post_json(
            "/api/v3/command",
            {"name": "RescanMovie", "movieId": movie_id},
        )
        logger.info("Radarr movie #{} path updated to '{}' and RescanMovie queued", movie_id, new_path)
        return new_path


@final
class JellyfinClient:
    """Minimal Jellyfin client authenticating with MediaBrowser Token header."""

    url: str
    _client: httpx.Client

    def __init__(self, creds: ServiceCredentials, timeout: float = 30.0) -> None:
        self.url = creds.url
        self._client = httpx.Client(
            base_url=creds.url,
            headers={"Authorization": f'MediaBrowser Token="{creds.api_key}"'},
            verify=_build_ssl_context(),
            timeout=timeout,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def get_server_info(self) -> dict[str, str]:
        try:
            resp = self._client.get("/System/Info")
            _ = resp.raise_for_status()
            obj = JsonDecoder.parse_object(resp.text)
            info = {
                "server_name": JsonDecoder.get_str(obj, "ServerName", ""),
                "version": JsonDecoder.get_str(obj, "Version", ""),
            }
            logger.info(
                "Jellyfin server info fetched: {} ({})",
                info["server_name"],
                info["version"],
            )
            return info
        except httpx.HTTPStatusError as exc:
            logger.error("Jellyfin GET /System/Info returned HTTP {}", exc.response.status_code)
            raise HandlerError(
                f"Jellyfin GET /System/Info returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Jellyfin GET /System/Info failed: {}", exc)
            raise HandlerError(f"Jellyfin GET /System/Info failed: {exc}") from exc

    def refresh_library(self) -> None:
        try:
            resp = self._client.post("/Library/Refresh")
            _ = resp.raise_for_status()
            logger.info("Jellyfin library refresh triggered")
        except httpx.HTTPStatusError as exc:
            logger.error("Jellyfin POST /Library/Refresh returned HTTP {}", exc.response.status_code)
            raise HandlerError(
                f"Jellyfin POST /Library/Refresh returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Jellyfin POST /Library/Refresh failed: {}", exc)
            raise HandlerError(f"Jellyfin POST /Library/Refresh failed: {exc}") from exc

"""Application service coordinating scans, metadata edits, plans, and *arr/Jellyfin clients."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import final

from loguru import logger

from metadata_handler.audio_tags import AUDIO_EXTENSIONS, AudioTagStore
from metadata_handler.clients import (
    JellyfinClient,
    RadarrClient,
    RadarrNamingConfig,
    SonarrClient,
    SonarrNamingConfig,
)
from metadata_handler.config import AppConfig
from metadata_handler.handlers import HandlerRegistry, ScanContext
from metadata_handler.handlers.base import compute_scan_counts, load_ytdlp_info
from metadata_handler.handlers.music import (
    aggregate_album_tags,
    aggregate_artist_genres,
)
from metadata_handler.models import (
    AudioTagMetadata,
    CollectionItem,
    ExecutionResult,
    FixPlan,
    HandlerError,
    LibraryRoot,
    LibraryScan,
    MediaUnit,
    NfoMetadata,
    ProgressCallback,
    ProgressEvent,
)
from metadata_handler.naming import MediaProber
from metadata_handler.nfo import NfoStore
from metadata_handler.planner import FixExecutor, FixPlanner


@final
class LibraryService:
    """Stateful facade used by Flask routes and tests."""

    config: AppConfig
    registry: HandlerRegistry
    sonarr: SonarrClient | None
    radarr: RadarrClient | None
    jellyfin: JellyfinClient | None
    _scans: dict[str, LibraryScan]
    _plans: dict[str, FixPlan]
    _context: ScanContext
    _sonarr_warnings: list[str]
    _radarr_warnings: list[str]
    _lock: threading.RLock
    _remote_lock: threading.RLock
    _lib_locks: dict[str, threading.RLock]

    def __init__(
        self,
        config: AppConfig,
        *,
        sonarr: SonarrClient | None = None,
        radarr: RadarrClient | None = None,
        jellyfin: JellyfinClient | None = None,
    ) -> None:
        self.config = config
        self.registry = HandlerRegistry()
        self.sonarr = (
            sonarr
            if sonarr is not None
            else (SonarrClient(config.env.sonarr) if config.env.sonarr is not None else None)
        )
        self.radarr = (
            radarr
            if radarr is not None
            else (RadarrClient(config.env.radarr) if config.env.radarr is not None else None)
        )
        self.jellyfin = (
            jellyfin
            if jellyfin is not None
            else (
                JellyfinClient(config.env.jellyfin)
                if config.env.jellyfin is not None
                else None
            )
        )
        self._scans = {}
        self._plans = {}
        self._context = ScanContext(prober=MediaProber(use_ffprobe=config.use_ffprobe))
        self._sonarr_warnings = []
        self._radarr_warnings = []
        self._lock = threading.RLock()
        self._remote_lock = threading.RLock()
        self._lib_locks = {}

    def _lib_lock(self, lib_id: str) -> threading.RLock:
        with self._lock:
            lock = self._lib_locks.get(lib_id)
            if lock is None:
                lock = threading.RLock()
                self._lib_locks[lib_id] = lock
            return lock

    def close(self) -> None:
        if self.sonarr is not None:
            self.sonarr.close()
        if self.radarr is not None:
            self.radarr.close()
        if self.jellyfin is not None:
            self.jellyfin.close()

    def has_all_scans(self) -> bool:
        with self._lock:
            return all(lib.id in self._scans for lib in self.config.libraries)

    def get_cached_summaries(self) -> list[dict[str, object]]:
        summaries: list[dict[str, object]] = []
        with self._lock:
            for lib in self.config.libraries:
                scan = self._scans.get(lib.id)
                if scan is not None:
                    summaries.append(scan.to_summary_dict())
                else:
                    summaries.append(
                        {
                            "id": lib.id,
                            "media_type": lib.media_type,
                            "name": lib.name,
                            "path": str(lib.path),
                            "scanned_at": "",
                            "item_count": 0,
                            "error_count": 0,
                            "warning_count": 0,
                            "info_count": 0,
                            "healthy_count": 0,
                        }
                    )
        return summaries

    def _refresh_remote_context(
        self,
        media_types: set[str] | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> None:
        with self._remote_lock:
            self._refresh_remote_context_locked(
                media_types=media_types,
                on_progress=on_progress,
            )

    def _refresh_remote_context_locked(
        self,
        media_types: set[str] | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> None:
        refresh_sonarr = self.sonarr is not None and (
            media_types is None or "sonarr" in media_types
        )
        refresh_radarr = self.radarr is not None and (
            media_types is None or "radarr" in media_types
        )
        if not refresh_sonarr and not refresh_radarr:
            return

        started = time.perf_counter()
        if refresh_sonarr and self.sonarr is not None:
            sonarr_warnings: list[str] = []
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="sonarr",
                        message="Fetching Sonarr naming config and series...",
                        current=0,
                        total=0,
                    )
                )
            try:
                self._context.sonarr_naming = self.sonarr.get_naming_config()
                series = self.sonarr.get_all_series()
                self._context.sonarr_series = series
                ep_map = {}
                ep_files_map: dict[int, set[str]] = {}
                sonarr_renames = {}
                total_series = len(series)
                for idx, s in enumerate(series, start=1):
                    if on_progress is not None:
                        on_progress(
                            ProgressEvent(
                                phase="sonarr",
                                message=f"Fetching Sonarr metadata: {s.title}",
                                current=idx - 1,
                                total=total_series,
                            )
                        )
                    try:
                        ep_map[s.id] = self.sonarr.get_episodes(s.id)
                    except HandlerError as exc:
                        logger.warning("Failed to fetch episodes for Sonarr series #{}: {}", s.id, exc)
                        sonarr_warnings.append(str(exc))
                    try:
                        ep_files_map[s.id] = self.sonarr.get_episode_file_paths(s.id)
                    except HandlerError as exc:
                        logger.warning("Failed to fetch episode files for Sonarr series #{}: {}", s.id, exc)
                        sonarr_warnings.append(str(exc))
                    try:
                        sonarr_renames[s.id] = self.sonarr.get_rename_previews(s.id)
                    except HandlerError as exc:
                        logger.warning("Failed to fetch rename previews for Sonarr series #{}: {}", s.id, exc)
                        sonarr_warnings.append(str(exc))
                if on_progress is not None and total_series > 0:
                    on_progress(
                        ProgressEvent(
                            phase="sonarr",
                            message=f"Fetched Sonarr metadata for {total_series} series.",
                            current=total_series,
                            total=total_series,
                        )
                    )
                self._context.sonarr_episodes = ep_map
                self._context.sonarr_episode_files = ep_files_map
                self._context.sonarr_renames = sonarr_renames
            except HandlerError as exc:
                self._context.sonarr_naming = SonarrNamingConfig()
                msg = f"Sonarr unavailable: {exc}"
                logger.warning("{}", msg)
                sonarr_warnings.append(msg)
            self._sonarr_warnings = sonarr_warnings

        if refresh_radarr and self.radarr is not None:
            radarr_warnings: list[str] = []
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        phase="radarr",
                        message="Fetching Radarr naming config and movies...",
                        current=0,
                        total=0,
                    )
                )
            try:
                self._context.radarr_naming = self.radarr.get_naming_config()
                movies = self.radarr.get_all_movies()
                self._context.radarr_movies = movies
                radarr_renames = {}
                total_movies = len(movies)
                for idx, m in enumerate(movies, start=1):
                    if on_progress is not None:
                        on_progress(
                            ProgressEvent(
                                phase="radarr",
                                message=f"Checking Radarr renames: {m.title}",
                                current=idx - 1,
                                total=total_movies,
                            )
                        )
                    if not m.movie_file_rel_path:
                        radarr_renames[m.id] = []
                        continue
                    try:
                        radarr_renames[m.id] = self.radarr.get_rename_previews(m.id)
                    except HandlerError as exc:
                        logger.warning("Failed to fetch rename previews for Radarr movie #{}: {}", m.id, exc)
                        radarr_warnings.append(str(exc))
                if on_progress is not None and total_movies > 0:
                    on_progress(
                        ProgressEvent(
                            phase="radarr",
                            message=f"Checked Radarr renames for {total_movies} movies.",
                            current=total_movies,
                            total=total_movies,
                        )
                    )
                self._context.radarr_renames = radarr_renames
            except HandlerError as exc:
                self._context.radarr_naming = RadarrNamingConfig()
                msg = f"Radarr unavailable: {exc}"
                logger.warning("{}", msg)
                radarr_warnings.append(msg)
            self._radarr_warnings = radarr_warnings

        self._context.warnings = [*self._sonarr_warnings, *self._radarr_warnings]
        elapsed = time.perf_counter() - started
        logger.info(
            "Remote context refreshed in {:.2f}s (series={}, movies={}, warnings={})",
            elapsed,
            len(self._context.sonarr_series),
            len(self._context.radarr_movies),
            len(self._context.warnings),
        )

    def service_status(self) -> dict[str, object]:
        return {
            "sonarr": {
                "configured": self.sonarr is not None,
                "url": self.sonarr.url if self.sonarr is not None else "",
            },
            "radarr": {
                "configured": self.radarr is not None,
                "url": self.radarr.url if self.radarr is not None else "",
            },
            "jellyfin": {
                "configured": self.jellyfin is not None,
                "url": self.jellyfin.url if self.jellyfin is not None else "",
            },
            "warnings": list(self._context.warnings),
        }

    def validate_path_in_libraries(self, raw_path: str) -> Path:
        if not raw_path:
            raise HandlerError("Missing path.")
        candidate = Path(raw_path).resolve()
        for lib in self.config.libraries:
            root_resolved = lib.path.resolve()
            if candidate == root_resolved or root_resolved in candidate.parents:
                return candidate
        raise HandlerError("Path is outside all configured library roots.")

    def _refresh_remote_items(self, media_type: str, remote_ids: set[int]) -> None:
        if not remote_ids:
            return
        with self._remote_lock:
            if media_type == "sonarr" and self.sonarr is not None:
                for sid in sorted(remote_ids):
                    try:
                        updated_series = self.sonarr.get_series(sid)
                        replaced = False
                        for idx, existing in enumerate(self._context.sonarr_series):
                            if existing.id == sid:
                                self._context.sonarr_series[idx] = updated_series
                                replaced = True
                                break
                        if not replaced:
                            self._context.sonarr_series.append(updated_series)
                    except HandlerError as exc:
                        logger.warning("Failed to refresh Sonarr series #{}: {}", sid, exc)
                    try:
                        self._context.sonarr_episodes[sid] = self.sonarr.get_episodes(sid)
                    except HandlerError as exc:
                        logger.warning("Failed to refresh episodes for Sonarr series #{}: {}", sid, exc)
                    try:
                        self._context.sonarr_episode_files[sid] = (
                            self.sonarr.get_episode_file_paths(sid)
                        )
                    except HandlerError as exc:
                        logger.warning("Failed to refresh episode files for Sonarr series #{}: {}", sid, exc)
                    try:
                        self._context.sonarr_renames[sid] = (
                            self.sonarr.get_rename_previews(sid)
                        )
                    except HandlerError as exc:
                        logger.warning("Failed to refresh rename previews for Sonarr series #{}: {}", sid, exc)
            elif media_type == "radarr" and self.radarr is not None:
                for mid in sorted(remote_ids):
                    movie_file_rel_path = ""
                    try:
                        updated_movie = self.radarr.get_movie(mid)
                        movie_file_rel_path = updated_movie.movie_file_rel_path
                        replaced = False
                        for idx, existing in enumerate(self._context.radarr_movies):
                            if existing.id == mid:
                                self._context.radarr_movies[idx] = updated_movie
                                replaced = True
                                break
                        if not replaced:
                            self._context.radarr_movies.append(updated_movie)
                    except HandlerError as exc:
                        logger.warning("Failed to refresh Radarr movie #{}: {}", mid, exc)
                        continue
                    if not movie_file_rel_path:
                        self._context.radarr_renames[mid] = []
                        continue
                    try:
                        self._context.radarr_renames[mid] = (
                            self.radarr.get_rename_previews(mid)
                        )
                    except HandlerError as exc:
                        logger.warning("Failed to refresh rename previews for Radarr movie #{}: {}", mid, exc)

    def rescan_all(
        self,
        *,
        only_unscanned: bool = False,
        on_progress: ProgressCallback | None = None,
        on_library_done: Callable[[LibraryScan], None] | None = None,
    ) -> list[LibraryScan]:
        started = time.perf_counter()
        logger.info(
            "Rescanning all libraries ({}, only_unscanned={})",
            len(self.config.libraries),
            only_unscanned,
        )
        refreshed_remote: set[str] = set()
        results: list[LibraryScan] = []
        for lib in self.config.libraries:
            if only_unscanned:
                with self._lock:
                    cached = self._scans.get(lib.id)
                if cached is not None:
                    results.append(cached)
                    continue
            if lib.media_type in {"sonarr", "radarr"} and lib.media_type not in refreshed_remote:
                self._refresh_remote_context(
                    media_types={lib.media_type},
                    on_progress=on_progress,
                )
                refreshed_remote.add(lib.media_type)
            with self._lib_lock(lib.id):
                lib_started = time.perf_counter()
                logger.info("Scanning [{}] {} ({})", lib.media_type, lib.name, lib.path)
                scan = self.registry.get(lib.media_type).scan(
                    lib, self._context, on_progress=on_progress
                )
                with self._lock:
                    self._scans[lib.id] = scan
                results.append(scan)
                logger.info(
                    "Scanned [{}] {} in {:.2f}s (items={}, errors={}, warnings={})",
                    lib.media_type,
                    lib.name,
                    time.perf_counter() - lib_started,
                    len(scan.items),
                    scan.error_count,
                    scan.warning_count,
                )
            if on_library_done is not None:
                on_library_done(scan)
        logger.info("Rescan all completed in {:.2f}s", time.perf_counter() - started)
        return results

    def rescan_library(
        self,
        lib_id: str,
        *,
        on_progress: ProgressCallback | None = None,
    ) -> LibraryScan:
        lib = self._get_library(lib_id)
        if lib.media_type in {"sonarr", "radarr"}:
            self._refresh_remote_context(
                media_types={lib.media_type},
                on_progress=on_progress,
            )
        with self._lib_lock(lib_id):
            started = time.perf_counter()
            logger.info("Rescanning [{}] {} ({})", lib.media_type, lib.name, lib.path)
            scan = self.registry.get(lib.media_type).scan(
                lib, self._context, on_progress=on_progress
            )
            with self._lock:
                self._scans[lib.id] = scan
            logger.info(
                "Scanned [{}] {} in {:.2f}s (items={}, errors={}, warnings={})",
                lib.media_type,
                lib.name,
                time.perf_counter() - started,
                len(scan.items),
                scan.error_count,
                scan.warning_count,
            )
            return scan

    def rescan_item(
        self,
        lib_id: str,
        *,
        item_id: str | None = None,
        path: Path | str | None = None,
        paths: Iterable[Path | str] | None = None,
        remote_ids: Iterable[int] | None = None,
        refresh_remote: bool = False,
        on_progress: ProgressCallback | None = None,
    ) -> tuple[LibraryScan, CollectionItem | None]:
        lib = self._get_library(lib_id)
        with self._lib_lock(lib_id):
            with self._lock:
                existing_scan = self._scans.get(lib_id)
            if existing_scan is None:
                scan = self.rescan_library(lib_id, on_progress=on_progress)
                matched = (
                    next((it for it in scan.items if it.id == item_id), None)
                    if item_id is not None
                    else None
                )
                return scan, matched

            root_resolved = lib.path.resolve()
            raw_paths: list[Path | str] = []
            if path is not None:
                raw_paths.append(path)
            if paths is not None:
                raw_paths.extend(paths)

            target_dirs: list[Path] = []
            seen_dirs: set[Path] = set()

            def _add_dir(candidate: Path) -> None:
                resolved = candidate.resolve()
                if resolved != root_resolved and resolved not in seen_dirs:
                    seen_dirs.add(resolved)
                    target_dirs.append(candidate)

            for raw in raw_paths:
                if not str(raw):
                    continue
                resolved = Path(raw).resolve()
                try:
                    rel = resolved.relative_to(root_resolved)
                except ValueError:
                    continue
                if rel.parts:
                    _add_dir(lib.path / rel.parts[0])

            ids_to_refresh: set[int] = set(remote_ids or ())
            if item_id is not None:
                existing_item = next(
                    (it for it in existing_scan.items if it.id == item_id), None
                )
                if existing_item is not None:
                    _add_dir(existing_item.dir_path)
                    if refresh_remote and existing_item.remote_id is not None:
                        ids_to_refresh.add(existing_item.remote_id)

            if not target_dirs:
                return existing_scan, None

            if refresh_remote:
                for it in existing_scan.items:
                    if it.remote_id is not None and it.dir_path.resolve() in seen_dirs:
                        ids_to_refresh.add(it.remote_id)

            if ids_to_refresh and lib.media_type in {"sonarr", "radarr"}:
                self._refresh_remote_items(lib.media_type, ids_to_refresh)

            handler = self.registry.get(lib.media_type)
            updated_items = [
                it for it in existing_scan.items if it.dir_path.resolve() not in seen_dirs
            ]
            primary_item: CollectionItem | None = None
            total_dirs = len(target_dirs)
            for idx, folder_dir in enumerate(target_dirs, start=1):
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            phase="scan",
                            message=f"Reloading {lib.name}: {folder_dir.name}",
                            current=idx - 1,
                            total=total_dirs,
                            library_name=lib.name,
                        )
                    )
                if folder_dir.is_dir():
                    logger.debug(
                        "Reloading [{}] item folder: {}", lib.media_type, folder_dir.name
                    )
                    fresh = handler.scan_item(lib, folder_dir, self._context)
                    updated_items.append(fresh)
                    if primary_item is None or (item_id is not None and fresh.id == item_id):
                        primary_item = fresh
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            phase="scan",
                            message=f"Reloaded {lib.name}: {folder_dir.name}",
                            current=idx,
                            total=total_dirs,
                            library_name=lib.name,
                        )
                    )

            updated_items.sort(key=lambda it: it.dir_path.name)
            updated_scan = LibraryScan(
                root=existing_scan.root,
                items=updated_items,
                scanned_at=datetime.now(UTC).isoformat(),
            )
            compute_scan_counts(updated_scan)
            with self._lock:
                self._scans[lib_id] = updated_scan
            logger.info(
                "Reloaded {} item(s) in [{}] {} (errors={}, warnings={})",
                total_dirs,
                lib.media_type,
                lib.name,
                updated_scan.error_count,
                updated_scan.warning_count,
            )
            return updated_scan, primary_item

    def _get_library(self, lib_id: str) -> LibraryRoot:
        for lib in self.config.libraries:
            if lib.id == lib_id:
                return lib
        raise HandlerError(f"Unknown library ID: {lib_id}")

    def get_scan(self, lib_id: str) -> LibraryScan:
        with self._lock:
            existing = self._scans.get(lib_id)
        if existing is not None:
            return existing
        return self.rescan_library(lib_id)

    def get_all_summaries(self) -> list[dict[str, object]]:
        summaries: list[dict[str, object]] = []
        for lib in self.config.libraries:
            scan = self.get_scan(lib.id)
            summaries.append(scan.to_summary_dict())
        return summaries

    def get_item(self, lib_id: str, item_id: str) -> CollectionItem:
        scan = self.get_scan(lib_id)
        for item in scan.items:
            if item.id == item_id:
                return item
        raise HandlerError(f"Item not found: {item_id}")

    def find_unit(self, lib_id: str, item_id: str, unit_id: str) -> tuple[CollectionItem, MediaUnit]:
        item = self.get_item(lib_id, item_id)
        for unit in item.units:
            if unit.id == unit_id:
                return item, unit
        for season in item.seasons:
            for unit in season.units:
                if unit.id == unit_id:
                    return item, unit
        raise HandlerError(f"Unit not found: {unit_id}")

    def read_nfo(self, raw_path: str) -> NfoMetadata:
        path = self.validate_path_in_libraries(raw_path)
        if not path.is_file():
            raise HandlerError(f"NFO file not found: {path}")
        return NfoStore.read(path)

    def preview_nfo_save(
        self,
        raw_path: str,
        *,
        raw_xml: str | None = None,
        fields: dict[str, object] | None = None,
    ) -> tuple[str, str]:
        path = self.validate_path_in_libraries(raw_path)
        if raw_xml is not None:
            NfoStore.validate_raw_xml(raw_xml)
            return raw_xml, NfoStore.diff_preview(path, raw_xml)
        if fields is None:
            raise HandlerError("Either raw_xml or fields must be provided.")
        meta = self._meta_from_fields(path, fields)
        xml = NfoStore.build_xml(meta, existing_path=path)
        return xml, NfoStore.diff_preview(path, xml)

    def save_nfo(
        self,
        raw_path: str,
        *,
        raw_xml: str | None = None,
        fields: dict[str, object] | None = None,
        refresh_jellyfin: bool = False,
    ) -> bool:
        path = self.validate_path_in_libraries(raw_path)
        xml, _ = self.preview_nfo_save(str(path), raw_xml=raw_xml, fields=fields)
        NfoStore.write_raw(path, xml)
        logger.info("Saved NFO: {}", path)
        if refresh_jellyfin and self.jellyfin is not None:
            self.jellyfin.refresh_library()
            return True
        return False

    def populate_nfo_from_source(
        self,
        lib_id: str,
        item_id: str,
        unit_id: str | None = None,
    ) -> tuple[str, str, str]:
        item = self.get_item(lib_id, item_id)
        if unit_id is None:
            if item.media_type == "sonarr" and item.remote_id is not None:
                series = next(
                    (s for s in self._context.sonarr_series if s.id == item.remote_id),
                    None,
                )
                if series is not None:
                    dst = item.nfo_path or (item.dir_path / "tvshow.nfo")
                    xml = NfoStore.from_sonarr_series(dst, series)
                    return str(dst), xml, NfoStore.diff_preview(dst, xml)
            if item.media_type == "radarr" and item.remote_id is not None:
                movie = next(
                    (m for m in self._context.radarr_movies if m.id == item.remote_id),
                    None,
                )
                if movie is not None:
                    dst = item.nfo_path or (item.dir_path / "movie.nfo")
                    xml = NfoStore.from_radarr_movie(dst, movie)
                    return str(dst), xml, NfoStore.diff_preview(dst, xml)
            raise HandlerError("No remote metadata source available for this item.")

        _, unit = self.find_unit(lib_id, item_id, unit_id)
        if unit.video_path is None:
            raise HandlerError("Selected unit has no video file.")
        dst = unit.nfo_path or (unit.dir_path / f"{unit.video_path.stem}.nfo")

        if item.media_type == "sonarr" and item.remote_id is not None:
            eps = self._context.sonarr_episodes.get(item.remote_id, [])
            matched_ep = next(
                (
                    e
                    for e in eps
                    if (
                        unit.season is not None
                        and unit.episode is not None
                        and e.season_number == unit.season
                        and e.episode_number == unit.episode
                    )
                    or (unit.air_date and e.air_date == unit.air_date)
                ),
                None,
            )
            if matched_ep is not None:
                xml = NfoStore.from_sonarr_episode(dst, matched_ep)
                return str(dst), xml, NfoStore.diff_preview(dst, xml)

        if item.media_type == "radarr" and item.remote_id is not None:
            movie = next(
                (m for m in self._context.radarr_movies if m.id == item.remote_id),
                None,
            )
            if movie is not None:
                dst = item.nfo_path or (item.dir_path / "movie.nfo")
                xml = NfoStore.from_radarr_movie(dst, movie)
                return str(dst), xml, NfoStore.diff_preview(dst, xml)

        if item.media_type in {"youtube", "music-videos"}:
            _, info = load_ytdlp_info(unit.dir_path, unit.video_path.stem)
            if info is not None:
                xml = (
                    NfoStore.from_ytdlp_music_video(dst, info, item.title)
                    if item.media_type == "music-videos"
                    else NfoStore.from_ytdlp_episode(
                        dst, info, unit.season, unit.episode
                    )
                )
                return str(dst), xml, NfoStore.diff_preview(dst, xml)

        raise HandlerError("No source metadata available to populate this NFO.")

    @staticmethod
    def _meta_from_fields(path: Path, fields: dict[str, object]) -> NfoMetadata:
        def _s(key: str) -> str:
            val = fields.get(key, "")
            return val if isinstance(val, str) else str(val)

        def _list(key: str) -> list[str]:
            val = fields.get(key, [])
            if isinstance(val, list):
                return [str(v).strip() for v in val if str(v).strip()]
            if isinstance(val, str):
                return [p.strip() for p in val.split(",") if p.strip()]
            return []

        lock_raw = fields.get("lockdata", False)
        return NfoMetadata(
            path=path,
            root_tag=_s("root_tag") or "movie",
            title=_s("title"),
            sort_title=_s("sort_title"),
            year=_s("year"),
            plot=_s("plot"),
            aired=_s("aired"),
            season=_s("season"),
            episode=_s("episode"),
            imdb_id=_s("imdb_id"),
            tmdb_id=_s("tmdb_id"),
            tvdb_id=_s("tvdb_id"),
            youtube_id=_s("youtube_id"),
            studio=_s("studio"),
            tags=_list("tags"),
            genres=_list("genres"),
            lockdata=bool(lock_raw),
        )

    def create_autofix_plan(
        self,
        lib_id: str,
        *,
        item_id: str | None = None,
        unit_id: str | None = None,
        fix_kind: str | None = None,
        season_name: str | None = None,
    ) -> FixPlan:
        scan = self.get_scan(lib_id)
        handler = self.registry.get(scan.root.media_type)
        actions, warnings = handler.build_autofix_actions(
            scan,
            self._context,
            item_id=item_id,
            unit_id=unit_id,
            fix_kind=fix_kind,
            season_name=season_name,
        )
        base_scope = (
            f"Unit {unit_id}"
            if unit_id is not None
            else (
                f"Season {season_name}"
                if season_name is not None
                else (f"Item {item_id}" if item_id is not None else scan.root.name)
            )
        )
        scope = f"{base_scope} ({fix_kind})" if fix_kind else base_scope
        plan = FixPlanner.build_plan(
            library_id=lib_id,
            scope=scope,
            actions=actions,
            warnings=warnings,
        )
        self._plans[plan.plan_id] = plan
        logger.info(
            "Created autofix plan {} for '{}' ({} action(s), {} warning(s))",
            plan.plan_id[:8],
            plan.scope,
            len(plan.actions),
            len(plan.warnings),
        )
        return plan

    def create_rename_plan(
        self,
        lib_id: str,
        item_id: str,
        unit_id: str,
        *,
        new_dir_name: str | None,
        new_stem: str | None,
    ) -> FixPlan:
        _, unit = self.find_unit(lib_id, item_id, unit_id)
        plan = FixPlanner.build_manual_rename_plan(
            library_id=lib_id,
            unit=unit,
            new_dir_name=new_dir_name,
            new_stem=new_stem,
        )
        self._plans[plan.plan_id] = plan
        logger.info(
            "Created rename plan {} for '{}' ({} action(s))",
            plan.plan_id[:8],
            plan.scope,
            len(plan.actions),
        )
        return plan

    def apply_plan(
        self,
        plan_id: str,
        *,
        refresh_jellyfin: bool = False,
        action_indices: list[int] | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> ExecutionResult:
        with self._lock:
            plan = self._plans.pop(plan_id, None)
        if plan is None:
            raise HandlerError("Plan expired or not found. Preview it again.")
        if action_indices is not None:
            if not action_indices:
                raise HandlerError("Select at least one action to apply.")
            unique_indices = sorted(set(action_indices))
            if any(idx < 0 or idx >= len(plan.actions) for idx in unique_indices):
                raise HandlerError("One or more action indices are out of range.")
            selected_actions = [plan.actions[idx] for idx in unique_indices]
            plan = FixPlan(
                plan_id=plan.plan_id,
                library_id=plan.library_id,
                scope=plan.scope,
                actions=selected_actions,
                warnings=plan.warnings,
            )
        logger.info(
            "Applying plan {} for '{}' ({} action(s), refresh_jellyfin={})",
            plan.plan_id[:8],
            plan.scope,
            len(plan.actions),
            refresh_jellyfin,
        )
        lib = self._get_library(plan.library_id)
        with self._lib_lock(plan.library_id):
            touched_paths: list[Path] = []
            synced_remote_ids: set[int] = set()
            with self._lock:
                cached_scan = self._scans.get(plan.library_id)
            for action in plan.actions:
                if action.src:
                    touched_paths.append(Path(action.src))
                if action.dst:
                    touched_paths.append(Path(action.dst))
                if (
                    action.action_type in {"sync_sonarr_path", "sync_radarr_path"}
                    and action.remote_id is not None
                ):
                    synced_remote_ids.add(action.remote_id)
                    if cached_scan is not None:
                        for it in cached_scan.items:
                            if it.remote_id == action.remote_id:
                                touched_paths.append(it.dir_path)

            executor = FixExecutor(
                sonarr=self.sonarr,
                radarr=self.radarr,
                jellyfin=self.jellyfin,
                library_root=lib.path.resolve(),
            )
            result = executor.execute(
                plan,
                refresh_jellyfin=refresh_jellyfin,
                on_progress=on_progress,
            )
            logger.info(
                "Plan {} completed (applied={}, errors={}, arr_synced={}, jellyfin_refreshed={})",
                plan.plan_id[:8],
                result.applied,
                len(result.errors),
                len(result.arr_synced),
                result.jellyfin_refreshed,
            )
            if touched_paths or synced_remote_ids:
                _ = self.rescan_item(
                    plan.library_id,
                    paths=touched_paths,
                    remote_ids=synced_remote_ids,
                    refresh_remote=bool(synced_remote_ids),
                    on_progress=on_progress,
                )
            return result

    def read_audio_tags(self, raw_path: str) -> AudioTagMetadata:
        path = self.validate_path_in_libraries(raw_path)
        if not path.is_file() or path.suffix.lower() not in AUDIO_EXTENSIONS:
            raise HandlerError(f"Audio file not found or unsupported: {path}")
        return AudioTagStore.read(path)

    def save_audio_tags(
        self,
        raw_path: str,
        fields: dict[str, object],
        *,
        sync_nfo: bool = True,
        refresh_jellyfin: bool = False,
    ) -> bool:
        path = self.validate_path_in_libraries(raw_path)
        if not path.is_file() or path.suffix.lower() not in AUDIO_EXTENSIONS:
            raise HandlerError(f"Audio file not found or unsupported: {path}")

        def _s(key: str) -> str:
            val = fields.get(key, "")
            return val.strip() if isinstance(val, str) else str(val).strip()

        def _split_list(key: str, sep: str) -> list[str]:
            val = fields.get(key, [])
            if isinstance(val, list):
                return [str(v).strip() for v in val if str(v).strip()]
            if isinstance(val, str):
                return [part.strip() for part in val.split(sep) if part.strip()]
            return []

        def _opt_int(key: str) -> int | None:
            val = fields.get(key)
            if val is None or isinstance(val, bool):
                return None
            if isinstance(val, int):
                return val
            if isinstance(val, str) and val.strip().isdigit():
                return int(val.strip())
            return None

        meta = AudioTagMetadata(
            path=path,
            title=_s("title"),
            artists=_split_list("artists", ";"),
            albumartists=_split_list("albumartists", ";"),
            album=_s("album"),
            date=_s("date"),
            track_number=_opt_int("track_number"),
            track_total=_opt_int("track_total"),
            disc_number=_opt_int("disc_number"),
            disc_total=_opt_int("disc_total"),
            genres=_split_list("genres", ","),
        )
        AudioTagStore.write(path, meta)
        logger.info("Saved audio tags: {}", path)
        if sync_nfo:
            self._sync_music_nfos_for_track(path)
        if refresh_jellyfin and self.jellyfin is not None:
            self.jellyfin.refresh_library()
            return True
        return False

    def _sync_music_nfos_for_track(self, track_path: Path) -> None:
        album_dir = track_path.parent
        album_nfo = album_dir / "album.nfo"
        if album_nfo.is_file() and album_dir.name != "[standalone recordings]":
            album_metas: list[AudioTagMetadata] = []
            for entry in sorted(album_dir.rglob("*")):
                if entry.is_file() and entry.suffix.lower() in AUDIO_EXTENSIONS:
                    try:
                        album_metas.append(AudioTagStore.read(entry))
                    except HandlerError:
                        continue
            if album_metas:
                title, year, albumartists, artists, genres = aggregate_album_tags(
                    album_metas, album_dir.name
                )
                xml = NfoStore.sync_music_album(
                    album_nfo,
                    title=title,
                    year=year,
                    albumartists=albumartists,
                    artists=artists,
                    genres=genres,
                )
                NfoStore.write_raw(album_nfo, xml)
                logger.info("Auto-synced album.nfo from audio tags: {}", album_nfo)

        artist_dir = album_dir.parent
        artist_nfo = artist_dir / "artist.nfo"
        if not artist_nfo.is_file():
            return
        artist_resolved = artist_dir.resolve()
        in_music_root = any(
            lib.media_type == "music" and lib.path.resolve() in artist_resolved.parents
            for lib in self.config.libraries
        )
        if not in_music_root:
            return
        staying_metas: list[AudioTagMetadata] = []
        for entry in sorted(artist_dir.rglob("*")):
            if entry.is_file() and entry.suffix.lower() in AUDIO_EXTENSIONS:
                try:
                    t_meta = AudioTagStore.read(entry)
                except HandlerError:
                    continue
                rendered = AudioTagStore.render_picard_rel_path(t_meta)
                if rendered is None or rendered[0] == artist_dir.name:
                    staying_metas.append(t_meta)
        if staying_metas:
            xml = NfoStore.sync_music_artist(
                artist_nfo,
                name=artist_dir.name,
                genres=aggregate_artist_genres(staying_metas),
            )
            NfoStore.write_raw(artist_nfo, xml)
            logger.info("Auto-synced artist.nfo from audio tags: {}", artist_nfo)

    def refresh_jellyfin(self) -> None:
        if self.jellyfin is None:
            raise HandlerError("Jellyfin is not configured in .env.")
        logger.info("Manual Jellyfin library refresh requested")
        self.jellyfin.refresh_library()

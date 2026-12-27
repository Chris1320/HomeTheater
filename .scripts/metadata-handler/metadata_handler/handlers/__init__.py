"""Handler registry mapping media types to their audit and fix handlers."""

from __future__ import annotations

from typing import final

from metadata_handler.handlers.base import LibraryHandler, ScanContext
from metadata_handler.handlers.music import MusicHandler
from metadata_handler.handlers.music_videos import MusicVideosHandler
from metadata_handler.handlers.radarr import RadarrHandler
from metadata_handler.handlers.sonarr import SonarrHandler
from metadata_handler.handlers.youtube import YouTubeSeriesHandler
from metadata_handler.models import MediaType


@final
class HandlerRegistry:
    """Lookup table of library handlers keyed by MediaType."""

    _handlers: dict[MediaType, LibraryHandler]

    def __init__(self) -> None:
        self._handlers = {
            "sonarr": SonarrHandler(),
            "radarr": RadarrHandler(),
            "youtube": YouTubeSeriesHandler(),
            "music-videos": MusicVideosHandler(),
            "music": MusicHandler(),
        }

    def get(self, media_type: MediaType) -> LibraryHandler:
        return self._handlers[media_type]


__all__ = ["HandlerRegistry", "LibraryHandler", "ScanContext"]

"""CLI parser and server launcher for metadatahandler.py."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import final

from loguru import logger

from metadata_handler.config import AppConfig, EnvConfig
from metadata_handler.handlers.base import stable_id
from metadata_handler.logging_config import configure_logging
from metadata_handler.models import HandlerError, LibraryRoot, MediaType
from metadata_handler.service import LibraryService
from metadata_handler.web.app import create_app


@final
class CliNamespace(argparse.Namespace):
    """Typed argparse namespace."""

    sonarr: list[Path] | None = None
    radarr: list[Path] | None = None
    music_videos: list[Path] | None = None
    music: list[Path] | None = None
    youtube: list[Path] | None = None
    env_path: Path | None = None
    host: str = "127.0.0.1"
    port: int = 8000
    no_ffprobe: bool = False
    log_level: str = "INFO"
    log_file: Path | None = None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Audit, edit metadata, and safely rename HomeTheater media libraries "
            + "through a local web dashboard."
        )
    )
    _ = parser.add_argument(
        "--sonarr",
        type=Path,
        action="append",
        default=None,
        metavar="PATH",
        help="Path to a Sonarr-managed series or anime library (repeatable).",
    )
    _ = parser.add_argument(
        "--radarr",
        type=Path,
        action="append",
        default=None,
        metavar="PATH",
        help="Path to a Radarr-managed movies library (repeatable).",
    )
    _ = parser.add_argument(
        "--music-videos",
        type=Path,
        action="append",
        default=None,
        dest="music_videos",
        metavar="PATH",
        help="Path to a yt-dlp music videos library (repeatable).",
    )
    _ = parser.add_argument(
        "--music",
        type=Path,
        action="append",
        default=None,
        metavar="PATH",
        help="Path to a MusicBrainz Picard-organized music library (repeatable).",
    )
    _ = parser.add_argument(
        "--youtube",
        type=Path,
        action="append",
        default=None,
        metavar="PATH",
        help="Path to a yt-dlp YouTube series library (repeatable).",
    )
    _ = parser.add_argument(
        "--env",
        type=Path,
        default=None,
        dest="env_path",
        metavar="ENV_PATH",
        help="Optional path to .env file with SONARR_*, RADARR_*, and JELLYFIN_* keys.",
    )
    _ = parser.add_argument(
        "--host",
        type=str,
        default="127.0.0.1",
        help="Bind host address (default: 127.0.0.1).",
    )
    _ = parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Bind port (default: 8000).",
    )
    _ = parser.add_argument(
        "--no-ffprobe",
        action="store_true",
        help="Skip ffprobe inspection and rely only on filename tokens and .info.json.",
    )
    _ = parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
        dest="log_level",
        help="Logging verbosity (default: INFO).",
    )
    _ = parser.add_argument(
        "--log-file",
        type=Path,
        default=None,
        dest="log_file",
        metavar="PATH",
        help="Optional rotating log file path (10 MB, 5 retained files).",
    )
    return parser


def _collect_roots(ns: CliNamespace) -> tuple[LibraryRoot, ...]:
    groups: list[tuple[MediaType, list[Path]]] = [
        ("sonarr", ns.sonarr or []),
        ("radarr", ns.radarr or []),
        ("music-videos", ns.music_videos or []),
        ("music", ns.music or []),
        ("youtube", ns.youtube or []),
    ]
    roots: list[LibraryRoot] = []
    for media_type, paths in groups:
        for raw_path in paths:
            resolved = raw_path.expanduser().resolve()
            if not resolved.is_dir():
                raise HandlerError(f"Library directory does not exist: {resolved}")
            roots.append(
                LibraryRoot(
                    id=stable_id(media_type, str(resolved)),
                    media_type=media_type,
                    name=resolved.name or str(resolved),
                    path=resolved,
                )
            )
    if not roots:
        raise HandlerError(
            "Provide at least one library path via --sonarr, --radarr, --music, --music-videos, or --youtube."
        )
    return tuple(roots)


def parse_config(argv: list[str] | None = None) -> AppConfig:
    parser = build_parser()
    ns = parser.parse_args(argv, namespace=CliNamespace())
    return _config_from_namespace(ns)


def _config_from_namespace(ns: CliNamespace) -> AppConfig:
    roots = _collect_roots(ns)
    env = EnvConfig.from_env_file(ns.env_path)
    return AppConfig(
        libraries=roots,
        env=env,
        host=ns.host,
        port=ns.port,
        use_ffprobe=not ns.no_ffprobe,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    ns = parser.parse_args(argv, namespace=CliNamespace())
    configure_logging(level=ns.log_level, log_file=ns.log_file)
    try:
        config = _config_from_namespace(ns)
    except HandlerError as exc:
        logger.error("{}", exc)
        return 2

    service = LibraryService(config)
    logger.info("Starting HomeTheater Metadata Handler on http://{}:{}", config.host, config.port)
    for lib in config.libraries:
        logger.info("  [{}] {} -> {}", lib.media_type, lib.name, lib.path)
    logger.info(
        "  Services: Sonarr={}, Radarr={}, Jellyfin={}",
        "yes" if service.sonarr else "no",
        "yes" if service.radarr else "no",
        "yes" if service.jellyfin else "no",
    )
    app = create_app(service)
    try:
        app.run(
            host=config.host,
            port=config.port,
            debug=False,
            use_reloader=False,
            threaded=True,
        )
    finally:
        service.close()
    return 0

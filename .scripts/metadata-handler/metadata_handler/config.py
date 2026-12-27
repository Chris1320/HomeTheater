"""Configuration and `.env` credential loading."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Self, final

from dotenv import dotenv_values

from metadata_handler.models import HandlerError, LibraryRoot


@final
@dataclass(frozen=True)
class ServiceCredentials:
    """Base URL and API key for an external HomeTheater service."""

    url: str
    api_key: str


@final
@dataclass(frozen=True)
class EnvConfig:
    """Optional credentials loaded strictly from a `.env` file."""

    sonarr: ServiceCredentials | None = None
    radarr: ServiceCredentials | None = None
    jellyfin: ServiceCredentials | None = None
    env_path: Path | None = None

    @staticmethod
    def _load_pair(
        values: dict[str, str | None], url_key: str, api_key_name: str
    ) -> ServiceCredentials | None:
        url = (values.get(url_key) or "").strip().rstrip("/")
        api_key = (values.get(api_key_name) or "").strip()
        if url and api_key:
            return ServiceCredentials(url=url, api_key=api_key)
        return None

    @classmethod
    def from_env_file(cls, env_path: Path | None = None) -> Self:
        resolved: Path | None = None
        if env_path is not None:
            if not env_path.is_file():
                raise HandlerError(f".env file not found: {env_path}")
            resolved = env_path
        else:
            cwd_env = Path(".env")
            repo_env = Path(__file__).resolve().parents[3] / ".env"
            if cwd_env.is_file():
                resolved = cwd_env
            elif repo_env.is_file():
                resolved = repo_env

        if resolved is None:
            return cls()

        values = dotenv_values(resolved)
        return cls(
            sonarr=cls._load_pair(values, "SONARR_URL", "SONARR_API_KEY"),
            radarr=cls._load_pair(values, "RADARR_URL", "RADARR_API_KEY"),
            jellyfin=cls._load_pair(values, "JELLYFIN_URL", "JELLYFIN_API_KEY"),
            env_path=resolved,
        )


@final
@dataclass(frozen=True)
class AppConfig:
    """Immutable runtime configuration for the metadata handler server."""

    libraries: tuple[LibraryRoot, ...]
    env: EnvConfig
    host: str = "127.0.0.1"
    port: int = 8000
    use_ffprobe: bool = True

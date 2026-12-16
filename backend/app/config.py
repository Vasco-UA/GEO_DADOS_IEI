"""
Application configuration.

Every runtime setting is read from an environment variable, so the same Docker
image can be configured by Docker Compose without code changes. The defaults
let the backend run locally with no configuration at all.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

# Folder that contains main.py ("backend/" locally, "/app" inside Docker).
BASE_DIR: Path = Path(__file__).resolve().parent.parent

# Categories accepted in the CSV "category" column and in the ?category= filter.
ALLOWED_CATEGORIES: tuple[str, ...] = ("urban", "coastal", "inland", "mountain", "island")


@dataclass(frozen=True)
class GeoBounds:
    """Rectangular latitude/longitude bounding box."""

    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float


# Coarse box that contains mainland Portugal, Madeira and the Azores.
# It is deliberately generous: its job is to reject clearly wrong coordinates
# (swapped lat/lon, a missing minus sign, places in other countries).
PORTUGAL_BOUNDS = GeoBounds(lat_min=32.0, lat_max=42.5, lon_min=-31.5, lon_max=-6.0)


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer, got {raw!r}") from exc
    if value < minimum:
        raise ValueError(f"Environment variable {name} must be >= {minimum}, got {value}")
    return value


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be a number, got {raw!r}") from exc
    if value < minimum:
        raise ValueError(f"Environment variable {name} must be >= {minimum}, got {value}")
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(name: str, default: str) -> tuple[str, ...]:
    # Unset -> default. Set but empty -> empty tuple (lets CORS be disabled explicitly).
    raw = os.getenv(name)
    if raw is None:
        raw = default
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    """Immutable application settings."""

    app_name: str
    app_version: str
    csv_path: Path
    cache_dir: Path
    cache_ttl_seconds: int
    cache_max_stale_seconds: int
    refresh_min_interval_seconds: int
    upstream_failure_backoff_seconds: int
    http_timeout_seconds: float
    http_max_retries: int
    batch_size: int
    enable_air_quality: bool
    forecast_url: str
    air_quality_url: str
    cors_origins: tuple[str, ...]
    log_level: str

    @property
    def cache_file(self) -> Path:
        """Location of the JSON cache file inside the cache directory."""
        return self.cache_dir / "weather_cache.json"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Build the settings once and reuse them for the lifetime of the process."""
    return Settings(
        app_name=_env_str("APP_NAME", "Weather & Environment Dashboard – Portugal"),
        app_version=_env_str("APP_VERSION", "1.0.0"),
        csv_path=Path(_env_str("LOCATIONS_CSV", str(BASE_DIR / "data" / "locations.csv"))),
        cache_dir=Path(_env_str("CACHE_DIR", str(BASE_DIR / "cache"))),
        # How long fetched data is considered fresh (default: 30 minutes).
        cache_ttl_seconds=_env_int("CACHE_TTL_SECONDS", 1800, minimum=60),
        # Oldest cached data we still serve (marked as stale) if Open-Meteo is down.
        cache_max_stale_seconds=_env_int("CACHE_MAX_STALE_SECONDS", 86400, minimum=0),
        # Minimum time between two forced refreshes (?refresh=true), to protect the API.
        refresh_min_interval_seconds=_env_int("REFRESH_MIN_INTERVAL_SECONDS", 60, minimum=0),
        # After a failed upstream call, wait this long before trying again.
        upstream_failure_backoff_seconds=_env_int("UPSTREAM_FAILURE_BACKOFF_SECONDS", 60, minimum=0),
        # Worst case per refresh ≈ 8 s + 0.5 s backoff + 8 s ≈ 17 s, which stays below
        # the frontend timeout (25 s) and the Nginx proxy_read_timeout (30 s).
        http_timeout_seconds=_env_float("HTTP_TIMEOUT_SECONDS", 8.0, minimum=1.0),
        http_max_retries=_env_int("HTTP_MAX_RETRIES", 1, minimum=0),
        batch_size=_env_int("OPEN_METEO_BATCH_SIZE", 50, minimum=1),
        enable_air_quality=_env_bool("ENABLE_AIR_QUALITY", True),
        forecast_url=_env_str("OPEN_METEO_FORECAST_URL", "https://api.open-meteo.com/v1/forecast"),
        air_quality_url=_env_str(
            "OPEN_METEO_AIR_QUALITY_URL", "https://air-quality-api.open-meteo.com/v1/air-quality"
        ),
        cors_origins=_env_list("CORS_ORIGINS", "http://localhost:8080,http://127.0.0.1:8080"),
        log_level=_env_str("LOG_LEVEL", "INFO").upper(),
    )

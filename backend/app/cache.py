"""
JSON file cache for Open-Meteo results.

* One file: <CACHE_DIR>/weather_cache.json, stored on a Docker volume.
* Writes are atomic (temporary file + os.replace), so a crash in the middle of
  a write can never leave a half-written file.
* A corrupted or invalid file is renamed to *.corrupt-<timestamp> and ignored;
  the next request fetches fresh data and writes a new file.
* File I/O runs in a worker thread (asyncio.to_thread), so it never blocks the
  event loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.models import AirQualityData, WeatherData

logger = logging.getLogger(__name__)

CACHE_SCHEMA_VERSION = 1
# Tolerance for small clock differences when validating "fetched_at".
_MAX_CLOCK_SKEW = timedelta(minutes=5)


class CacheFormatError(ValueError):
    """The cache file exists but its content is not valid."""


@dataclass(frozen=True)
class CacheSnapshot:
    """All weather data fetched in one refresh, for every location."""

    fetched_at: datetime
    locations_hash: str
    weather: dict[str, WeatherData | None]
    air_quality: dict[str, AirQualityData | None]
    air_quality_available: bool
    warnings: tuple[str, ...] = ()

    def age_seconds(self, now: datetime) -> float:
        return max(0.0, (now - self.fetched_at).total_seconds())

    def to_json_dict(self) -> dict[str, Any]:
        """Serialisable representation written to disk."""
        location_ids = sorted(set(self.weather) | set(self.air_quality))
        return {
            "schema_version": CACHE_SCHEMA_VERSION,
            "fetched_at": self.fetched_at.isoformat(),
            "locations_hash": self.locations_hash,
            "air_quality_available": self.air_quality_available,
            "warnings": list(self.warnings),
            "entries": {
                loc_id: {
                    "weather": w.model_dump(mode="json") if (w := self.weather.get(loc_id)) else None,
                    "air_quality": a.model_dump(mode="json") if (a := self.air_quality.get(loc_id)) else None,
                }
                for loc_id in location_ids
            },
        }

    @classmethod
    def from_json_dict(cls, raw: Any) -> CacheSnapshot:
        """Validate a decoded JSON document and build a snapshot from it."""
        if not isinstance(raw, dict):
            raise CacheFormatError("root element must be a JSON object")
        if raw.get("schema_version") != CACHE_SCHEMA_VERSION:
            raise CacheFormatError(f"unsupported schema_version {raw.get('schema_version')!r}")

        try:
            fetched_at = datetime.fromisoformat(raw["fetched_at"])
        except (KeyError, TypeError, ValueError) as exc:
            raise CacheFormatError("missing or invalid 'fetched_at'") from exc
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        if fetched_at > datetime.now(timezone.utc) + _MAX_CLOCK_SKEW:
            # A timestamp in the future would make the cache look fresh forever.
            raise CacheFormatError("'fetched_at' is in the future")

        locations_hash = raw.get("locations_hash")
        entries = raw.get("entries")
        if not isinstance(locations_hash, str) or not isinstance(entries, dict):
            raise CacheFormatError("missing 'locations_hash' or 'entries'")

        weather: dict[str, WeatherData | None] = {}
        air_quality: dict[str, AirQualityData | None] = {}
        try:
            for loc_id, entry in entries.items():
                if not isinstance(entry, dict):
                    raise CacheFormatError(f"entry {loc_id!r} is not an object")
                w = entry.get("weather")
                a = entry.get("air_quality")
                weather[loc_id] = WeatherData.model_validate(w) if w is not None else None
                air_quality[loc_id] = AirQualityData.model_validate(a) if a is not None else None
        except ValidationError as exc:
            raise CacheFormatError(f"invalid entry data ({exc.error_count()} validation error(s))") from exc

        warnings = raw.get("warnings", [])
        if not isinstance(warnings, list):
            warnings = []

        return cls(
            fetched_at=fetched_at,
            locations_hash=locations_hash,
            weather=weather,
            air_quality=air_quality,
            air_quality_available=bool(raw.get("air_quality_available", False)),
            warnings=tuple(str(w) for w in warnings),
        )


class JsonCache:
    """Reads and writes CacheSnapshot objects to a single JSON file."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    async def load(self) -> CacheSnapshot | None:
        return await asyncio.to_thread(self._load_sync)

    async def save(self, snapshot: CacheSnapshot) -> None:
        await asyncio.to_thread(self._save_sync, snapshot)

    # -- blocking implementations (run in a worker thread) ------------------ #

    def _load_sync(self) -> CacheSnapshot | None:
        try:
            text = self._path.read_text(encoding="utf-8")
            snapshot = CacheSnapshot.from_json_dict(json.loads(text))
        except FileNotFoundError:
            logger.info("No cache file at %s yet", self._path)
            return None
        except (json.JSONDecodeError, UnicodeDecodeError, CacheFormatError) as exc:
            logger.warning("Cache file %s is invalid (%s); it will be ignored", self._path, exc)
            self._quarantine()
            return None
        except OSError as exc:
            logger.error("Cannot read cache file %s: %s", self._path, exc)
            return None
        logger.info("Loaded cache from %s (fetched at %s)", self._path, snapshot.fetched_at.isoformat())
        return snapshot

    def _save_sync(self, snapshot: CacheSnapshot) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(snapshot.to_json_dict(), ensure_ascii=False, indent=2)

        # Write to a temporary file in the same directory, then atomically
        # replace the real file. Readers always see either the old or the new file.
        fd, tmp_name = tempfile.mkstemp(prefix=".weather_cache.", suffix=".tmp", dir=self._path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_name, 0o644)  # mkstemp creates 0600 files; make the cache readable
            os.replace(tmp_name, self._path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise
        logger.info("Cache written to %s", self._path)

    def _quarantine(self) -> None:
        """Keep the broken file for inspection, but move it out of the way."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = self._path.with_name(f"{self._path.name}.corrupt-{stamp}")
        try:
            os.replace(self._path, target)
            logger.warning("Invalid cache file moved to %s", target)
        except OSError as exc:
            logger.error("Could not move invalid cache file: %s", exc)

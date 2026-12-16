"""
Business logic of the backend.

WeatherService decides when to use the cache and when to call Open-Meteo,
merges locations with weather data, applies filters and computes statistics.
One instance is created at startup and stored in ``app.state`` (no module-level
global state).
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd

from app.cache import CacheSnapshot, JsonCache
from app.config import Settings
from app.models import (
    AirQualityData,
    AppliedFilters,
    CacheInfo,
    CategoryStats,
    CleaningReport,
    DataQuality,
    HealthCacheInfo,
    Location,
    LocationWeather,
    OverallStats,
    RefreshInfo,
    SourceInfo,
    WeatherData,
)
from app.open_meteo import OpenMeteoClient, OpenMeteoError

logger = logging.getLogger(__name__)

# Measurements the project requires; if any is missing the record is "incomplete".
CORE_WEATHER_FIELDS: tuple[str, ...] = (
    "observed_at",
    "temperature_c",
    "apparent_temperature_c",
    "relative_humidity_pct",
    "precipitation_mm",
    "wind_speed_kmh",
    "weather_code",
)


class WeatherDataUnavailableError(Exception):
    """Open-Meteo failed and there is no usable cached data (-> HTTP 503)."""


@dataclass(frozen=True)
class DataFilters:
    """Validated query filters."""

    categories: frozenset[str] | None = None
    district: str | None = None
    min_temp: float | None = None
    max_temp: float | None = None

    def to_model(self) -> AppliedFilters:
        return AppliedFilters(
            category=sorted(self.categories) if self.categories else None,
            district=self.district,
            min_temp=self.min_temp,
            max_temp=self.max_temp,
        )


@dataclass(frozen=True)
class SnapshotResult:
    """A snapshot plus information about how it was obtained."""

    snapshot: CacheSnapshot
    hit: bool
    stale: bool
    refresh: RefreshInfo
    warnings: tuple[str, ...]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _round(value: object, digits: int = 1) -> float | None:
    """Round numbers for the stats output; NaN/None become None (JSON null)."""
    if value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else round(number, digits)


class WeatherService:
    """Coordinates the CSV locations, the JSON cache and the Open-Meteo client."""

    def __init__(
        self,
        *,
        settings: Settings,
        locations: Sequence[Location],
        locations_hash: str,
        cleaning_report: CleaningReport,
        cache: JsonCache,
        client: OpenMeteoClient,
    ) -> None:
        self._settings = settings
        self._locations = tuple(locations)
        self._locations_hash = locations_hash
        self._cleaning_report = cleaning_report
        self._cache = cache
        self._client = client

        self._snapshot: CacheSnapshot | None = None  # in-memory copy of the cache file
        self._refresh_lock = asyncio.Lock()  # only one Open-Meteo refresh at a time
        self._last_failure_at: datetime | None = None
        self._last_failure_reason: str | None = None

    # -- read-only properties ------------------------------------------------ #

    @property
    def locations(self) -> tuple[Location, ...]:
        return self._locations

    @property
    def cleaning_report(self) -> CleaningReport:
        return self._cleaning_report

    @property
    def districts(self) -> list[str]:
        return sorted({loc.district for loc in self._locations})

    # -- lifecycle ------------------------------------------------------------- #

    async def initialize(self) -> None:
        """Load the cache file (if any) into memory. Does not call Open-Meteo."""
        snapshot = await self._cache.load()
        if snapshot is not None and snapshot.locations_hash != self._locations_hash:
            logger.info("Cached data was built for a different locations CSV; it will be refreshed")
        self._snapshot = snapshot

    # -- cache logic ------------------------------------------------------------ #

    def _is_fresh(self, snapshot: CacheSnapshot, now: datetime) -> bool:
        return (
            snapshot.locations_hash == self._locations_hash
            and snapshot.age_seconds(now) < self._settings.cache_ttl_seconds
        )

    def _in_failure_backoff(self, now: datetime) -> bool:
        if self._last_failure_at is None:
            return False
        elapsed = (now - self._last_failure_at).total_seconds()
        return elapsed < self._settings.upstream_failure_backoff_seconds

    async def get_snapshot(self, *, force_refresh: bool = False) -> SnapshotResult:
        """Return weather data, from the cache when possible.

        1. Fresh cache and no refresh requested  -> cache hit (no network call).
        2. Refresh requested too soon            -> cache hit, refresh skipped.
        3. Open-Meteo failed very recently       -> stale cache or 503, no new call.
        4. Otherwise                             -> call Open-Meteo (one caller at a time).
        5. Open-Meteo fails                      -> stale cache, or 503 if none.
        """
        requested_at = _utcnow()
        current = self._snapshot

        if not force_refresh and current is not None and self._is_fresh(current, requested_at):
            return SnapshotResult(current, hit=True, stale=False, refresh=RefreshInfo(), warnings=current.warnings)

        if force_refresh and current is not None and current.locations_hash == self._locations_hash:
            age = current.age_seconds(requested_at)
            minimum = self._settings.refresh_min_interval_seconds
            if age < minimum:
                note = f"Refresh skipped: data was fetched {int(age)} s ago (minimum interval is {minimum} s)."
                return SnapshotResult(
                    current, hit=True, stale=not self._is_fresh(current, requested_at),
                    refresh=RefreshInfo(requested=True, performed=False, note=note),
                    warnings=current.warnings,
                )

        if self._in_failure_backoff(requested_at):
            return self._stale_fallback(current, self._last_failure_reason or "unknown error",
                                        force_refresh=force_refresh, now=requested_at)

        async with self._refresh_lock:
            # Another request may have refreshed the data while we were waiting.
            current = self._snapshot
            now = _utcnow()
            if (
                current is not None
                and self._is_fresh(current, now)
                and (not force_refresh or current.fetched_at >= requested_at)
            ):
                note = "Data was refreshed by a concurrent request." if force_refresh else None
                return SnapshotResult(
                    current, hit=True, stale=False,
                    refresh=RefreshInfo(requested=force_refresh, performed=force_refresh, note=note),
                    warnings=current.warnings,
                )
            if self._in_failure_backoff(now):
                return self._stale_fallback(current, self._last_failure_reason or "unknown error",
                                            force_refresh=force_refresh, now=now)

            try:
                fresh = await self._fetch_from_open_meteo()
            except OpenMeteoError as exc:
                logger.warning("Open-Meteo refresh failed: %s", exc)
                self._last_failure_at = _utcnow()
                self._last_failure_reason = str(exc)
                return self._stale_fallback(current, str(exc), force_refresh=force_refresh, now=now)

            self._last_failure_at = None
            self._last_failure_reason = None
            self._snapshot = fresh
            await self._persist(fresh)
            return SnapshotResult(
                fresh, hit=False, stale=False,
                refresh=RefreshInfo(requested=force_refresh, performed=force_refresh),
                warnings=fresh.warnings,
            )

    def _stale_fallback(
        self, snapshot: CacheSnapshot | None, reason: str, *, force_refresh: bool, now: datetime
    ) -> SnapshotResult:
        """Serve the last known data (clearly marked) or raise if there is none."""
        if snapshot is None or snapshot.age_seconds(now) > self._settings.cache_max_stale_seconds:
            raise WeatherDataUnavailableError(
                f"Weather provider unavailable ({reason}) and no usable cached data exists."
            )
        warning = (
            f"Open-Meteo is currently unavailable ({reason}). "
            f"Showing cached data fetched at {snapshot.fetched_at.isoformat()}."
        )
        note = "Refresh failed; serving cached data." if force_refresh else None
        return SnapshotResult(
            snapshot, hit=True, stale=not self._is_fresh(snapshot, now),
            refresh=RefreshInfo(requested=force_refresh, performed=False, note=note),
            warnings=(*snapshot.warnings, warning),
        )

    async def _fetch_from_open_meteo(self) -> CacheSnapshot:
        """Fetch weather (required) and air quality (optional) concurrently."""
        warnings: list[str] = []
        air_quality: dict[str, AirQualityData | None] = {}
        air_quality_available = False

        if self._settings.enable_air_quality:
            weather_result, aq_result = await asyncio.gather(
                self._client.fetch_weather(self._locations),
                self._client.fetch_air_quality(self._locations),
                return_exceptions=True,
            )
            if isinstance(weather_result, BaseException):
                raise weather_result
            if isinstance(aq_result, OpenMeteoError):
                # Air quality is complementary: its failure must not hide the weather data.
                logger.warning("Air-quality request failed: %s", aq_result)
                warnings.append(f"Air-quality data unavailable: {aq_result}.")
            elif isinstance(aq_result, BaseException):
                raise aq_result
            else:
                air_quality = aq_result
                air_quality_available = True
            weather = weather_result
        else:
            weather = await self._client.fetch_weather(self._locations)

        usable = [w for w in weather.values() if w is not None and w.temperature_c is not None]
        if not usable:
            # Do not cache an empty result: treat it as an upstream failure.
            raise OpenMeteoError("invalid response: no usable weather data returned")
        missing = len(self._locations) - len(usable)
        if missing:
            warnings.append(f"{missing} location(s) have no current temperature from Open-Meteo.")

        return CacheSnapshot(
            fetched_at=_utcnow(),
            locations_hash=self._locations_hash,
            weather=weather,
            air_quality=air_quality,
            air_quality_available=air_quality_available,
            warnings=tuple(warnings),
        )

    async def _persist(self, snapshot: CacheSnapshot) -> None:
        """Write the snapshot to disk; a write failure is logged but not fatal."""
        try:
            await self._cache.save(snapshot)
        except OSError as exc:
            logger.error("Could not write cache file %s: %s", self._cache.path, exc)

    # -- response helpers -------------------------------------------------------- #

    def cache_info(self, result: SnapshotResult) -> CacheInfo:
        snapshot = result.snapshot
        ttl = self._settings.cache_ttl_seconds
        return CacheInfo(
            hit=result.hit,
            stale=result.stale,
            fetched_at=snapshot.fetched_at,
            expires_at=snapshot.fetched_at + timedelta(seconds=ttl),
            age_seconds=int(snapshot.age_seconds(_utcnow())),
            ttl_seconds=ttl,
            refresh=result.refresh,
        )

    def source_info(self, snapshot: CacheSnapshot) -> SourceInfo:
        return SourceInfo(
            weather="Open-Meteo Forecast API (current conditions)",
            air_quality="Open-Meteo Air Quality API" if snapshot.air_quality_available else None,
            provider_url="https://open-meteo.com/",
            attribution="Weather data by Open-Meteo.com (CC BY 4.0)",
        )

    def health_cache_status(self) -> HealthCacheInfo:
        snapshot = self._snapshot
        if snapshot is None:
            return HealthCacheInfo(available=False, fresh=False, fetched_at=None, age_seconds=None)
        now = _utcnow()
        return HealthCacheInfo(
            available=True,
            fresh=self._is_fresh(snapshot, now),
            fetched_at=snapshot.fetched_at,
            age_seconds=int(snapshot.age_seconds(now)),
        )

    # -- filtering --------------------------------------------------------------- #

    def _assess_quality(self, weather: WeatherData | None, aq: AirQualityData | None) -> DataQuality:
        if weather is None:
            missing = list(CORE_WEATHER_FIELDS)
        else:
            missing = [name for name in CORE_WEATHER_FIELDS if getattr(weather, name) is None]
        if self._settings.enable_air_quality and (aq is None or aq.european_aqi is None):
            missing.append("air_quality")
        return DataQuality(complete=not missing, missing_fields=missing)

    def build_records(self, snapshot: CacheSnapshot, filters: DataFilters) -> list[LocationWeather]:
        """Merge every location with its weather and apply the filters."""
        district = filters.district.casefold() if filters.district else None
        records: list[LocationWeather] = []

        for location in self._locations:
            if filters.categories and location.category not in filters.categories:
                continue
            if district and location.district.casefold() != district:
                continue

            weather = snapshot.weather.get(location.id)
            temperature = weather.temperature_c if weather else None
            # Records without a temperature cannot be compared, so they are
            # excluded only when a temperature filter is active.
            if filters.min_temp is not None and (temperature is None or temperature < filters.min_temp):
                continue
            if filters.max_temp is not None and (temperature is None or temperature > filters.max_temp):
                continue

            air_quality = snapshot.air_quality.get(location.id)
            records.append(
                LocationWeather(
                    **location.model_dump(),
                    weather=weather,
                    air_quality=air_quality,
                    data_quality=self._assess_quality(weather, air_quality),
                )
            )
        return records

    # -- statistics (Pandas) ------------------------------------------------------ #

    @staticmethod
    def compute_stats(records: Sequence[LocationWeather]) -> tuple[list[CategoryStats], OverallStats]:
        """Aggregate the records per category and overall."""
        if not records:
            empty = OverallStats(count=0, with_weather=0, avg_temp_c=None, min_temp_c=None, max_temp_c=None,
                                 warmest_location=None, coldest_location=None, avg_aqi=None)
            return [], empty

        df = pd.DataFrame(
            [
                {
                    "name": r.name,
                    "category": r.category,
                    "temperature_c": r.weather.temperature_c if r.weather else None,
                    "relative_humidity_pct": r.weather.relative_humidity_pct if r.weather else None,
                    "wind_speed_kmh": r.weather.wind_speed_kmh if r.weather else None,
                    "precipitation_mm": r.weather.precipitation_mm if r.weather else None,
                    "european_aqi": r.air_quality.european_aqi if r.air_quality else None,
                }
                for r in records
            ]
        )
        numeric_cols = ["temperature_c", "relative_humidity_pct", "wind_speed_kmh", "precipitation_mm", "european_aqi"]
        # Force float dtype so None becomes NaN and mean/min/max work even on empty columns.
        df[numeric_cols] = df[numeric_cols].apply(pd.to_numeric, errors="coerce").astype("float64")

        grouped = (
            df.groupby("category", sort=True)
            .agg(
                count=("name", "size"),
                with_weather=("temperature_c", "count"),
                avg_temp_c=("temperature_c", "mean"),
                min_temp_c=("temperature_c", "min"),
                max_temp_c=("temperature_c", "max"),
                avg_humidity_pct=("relative_humidity_pct", "mean"),
                avg_wind_speed_kmh=("wind_speed_kmh", "mean"),
                avg_precipitation_mm=("precipitation_mm", "mean"),
                avg_aqi=("european_aqi", "mean"),
            )
            .reset_index()
        )

        by_category = [
            CategoryStats(
                category=str(row["category"]),
                count=int(row["count"]),
                with_weather=int(row["with_weather"]),
                avg_temp_c=_round(row["avg_temp_c"]),
                min_temp_c=_round(row["min_temp_c"]),
                max_temp_c=_round(row["max_temp_c"]),
                avg_humidity_pct=_round(row["avg_humidity_pct"]),
                avg_wind_speed_kmh=_round(row["avg_wind_speed_kmh"]),
                avg_precipitation_mm=_round(row["avg_precipitation_mm"], 2),
                avg_aqi=_round(row["avg_aqi"]),
            )
            for row in grouped.to_dict("records")
        ]

        temps = df.dropna(subset=["temperature_c"])
        overall = OverallStats(
            count=len(df),
            with_weather=len(temps),
            avg_temp_c=_round(df["temperature_c"].mean()),
            min_temp_c=_round(df["temperature_c"].min()),
            max_temp_c=_round(df["temperature_c"].max()),
            warmest_location=str(temps.loc[temps["temperature_c"].idxmax(), "name"]) if not temps.empty else None,
            coldest_location=str(temps.loc[temps["temperature_c"].idxmin(), "name"]) if not temps.empty else None,
            avg_aqi=_round(df["european_aqi"].mean()),
        )
        return by_category, overall

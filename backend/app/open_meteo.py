"""
Asynchronous client for the Open-Meteo Forecast and Air Quality APIs.

* No API key is needed.
* All locations are sent in ONE request per batch: Open-Meteo accepts
  comma-separated latitude/longitude lists and returns one result per
  coordinate, in the same order.
* Timeouts, connection errors, HTTP 429 (rate limit) and HTTP 5xx are retried
  with exponential backoff. Every other problem raises OpenMeteoError.
* Values are never invented: anything missing, non-numeric or physically
  implausible becomes None.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.config import Settings
from app.models import AirQualityData, Location, WeatherData
from app.weather_codes import aqi_level, describe_weather_code

logger = logging.getLogger(__name__)

# Variables requested from the "current" block of each API.
FORECAST_VARIABLES: tuple[str, ...] = (
    "temperature_2m",
    "relative_humidity_2m",
    "apparent_temperature",
    "precipitation",
    "weather_code",
    "cloud_cover",
    "pressure_msl",
    "wind_speed_10m",
    "wind_direction_10m",
    "is_day",
)
AIR_QUALITY_VARIABLES: tuple[str, ...] = ("european_aqi", "pm2_5", "pm10")

# Plausibility ranges (min, max). Values outside them are treated as invalid.
_FORECAST_RANGES: dict[str, tuple[float, float]] = {
    "temperature_2m": (-60.0, 60.0),
    "relative_humidity_2m": (0.0, 100.0),
    "apparent_temperature": (-80.0, 70.0),
    "precipitation": (0.0, 500.0),
    "weather_code": (0.0, 99.0),
    "cloud_cover": (0.0, 100.0),
    "pressure_msl": (850.0, 1100.0),
    "wind_speed_10m": (0.0, 400.0),
    "wind_direction_10m": (0.0, 360.0),
    "is_day": (0.0, 1.0),
}
_AIR_QUALITY_RANGES: dict[str, tuple[float, float]] = {
    "european_aqi": (0.0, 500.0),
    "pm2_5": (0.0, 2000.0),
    "pm10": (0.0, 5000.0),
}

# Open-Meteo returns the centre of the model grid cell, so small differences
# are normal. Large ones would mean the results came back in the wrong order.
COORDINATE_TOLERANCE_DEG = 0.5
MAX_RETRY_AFTER_SECONDS = 10.0
BACKOFF_BASE_SECONDS = 0.5


class OpenMeteoError(Exception):
    """Open-Meteo could not provide a usable response."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


# --------------------------------------------------------------------------- #
# Value cleaning helpers
# --------------------------------------------------------------------------- #


def _clean_number(value: Any, bounds: tuple[float, float]) -> float | None:
    """Return a finite float inside ``bounds``, or None if the value is unusable."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    low, high = bounds
    return number if low <= number <= high else None


def _parse_observation_time(raw_time: Any, utc_offset_seconds: Any) -> datetime | None:
    """Open-Meteo returns local ISO times without an offset ("2026-12-10T14:15").
    Combine them with ``utc_offset_seconds`` and convert to an aware UTC datetime."""
    if not isinstance(raw_time, str):
        return None
    try:
        parsed = datetime.fromisoformat(raw_time)
    except ValueError:
        return None
    try:
        offset = int(utc_offset_seconds or 0)
    except (TypeError, ValueError):
        offset = 0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone(timedelta(seconds=offset)))
    return parsed.astimezone(timezone.utc)


def normalize_forecast(item: dict[str, Any]) -> WeatherData | None:
    """Convert one Open-Meteo forecast result into WeatherData (None if no 'current' block)."""
    current = item.get("current")
    if not isinstance(current, dict):
        return None

    values = {name: _clean_number(current.get(name), bounds) for name, bounds in _FORECAST_RANGES.items()}
    code = int(values["weather_code"]) if values["weather_code"] is not None else None
    description, icon = describe_weather_code(code)

    return WeatherData(
        observed_at=_parse_observation_time(current.get("time"), item.get("utc_offset_seconds")),
        temperature_c=values["temperature_2m"],
        apparent_temperature_c=values["apparent_temperature"],
        relative_humidity_pct=values["relative_humidity_2m"],
        precipitation_mm=values["precipitation"],
        wind_speed_kmh=values["wind_speed_10m"],
        wind_direction_deg=values["wind_direction_10m"],
        cloud_cover_pct=values["cloud_cover"],
        pressure_hpa=values["pressure_msl"],
        weather_code=code,
        weather_description=description,
        weather_icon=icon,
        is_day=None if values["is_day"] is None else values["is_day"] >= 0.5,
        model_elevation_m=_clean_number(item.get("elevation"), (-500.0, 9000.0)),
    )


def normalize_air_quality(item: dict[str, Any]) -> AirQualityData | None:
    """Convert one Open-Meteo air-quality result into AirQualityData."""
    current = item.get("current")
    if not isinstance(current, dict):
        return None

    values = {name: _clean_number(current.get(name), bounds) for name, bounds in _AIR_QUALITY_RANGES.items()}
    if all(value is None for value in values.values()):
        return None

    return AirQualityData(
        observed_at=_parse_observation_time(current.get("time"), item.get("utc_offset_seconds")),
        european_aqi=values["european_aqi"],
        aqi_level=aqi_level(values["european_aqi"]),
        pm2_5_ugm3=values["pm2_5"],
        pm10_ugm3=values["pm10"],
    )


def _error_reason(response: httpx.Response) -> str:
    """Extract Open-Meteo's error message ({"error": true, "reason": "..."}) if present."""
    try:
        payload = response.json()
    except ValueError:
        return response.text[:200] or response.reason_phrase
    if isinstance(payload, dict) and payload.get("reason"):
        return str(payload["reason"])
    return response.reason_phrase


def _retry_after_seconds(response: httpx.Response, fallback: float) -> float:
    raw = response.headers.get("Retry-After")
    try:
        return min(float(raw), MAX_RETRY_AFTER_SECONDS) if raw else fallback
    except ValueError:
        return fallback


# --------------------------------------------------------------------------- #
# HTTP client
# --------------------------------------------------------------------------- #


class OpenMeteoClient:
    """Thin async wrapper around the two Open-Meteo endpoints we use."""

    def __init__(self, http_client: httpx.AsyncClient, settings: Settings) -> None:
        # The httpx.AsyncClient is created and closed by the application lifespan,
        # so its connection pool is shared by every request.
        self._http = http_client
        self._forecast_url = settings.forecast_url
        self._air_quality_url = settings.air_quality_url
        self._max_retries = settings.http_max_retries
        self._batch_size = settings.batch_size

    async def fetch_weather(self, locations: Sequence[Location]) -> dict[str, WeatherData | None]:
        """Current weather for every location, keyed by location id."""
        params = {
            "current": ",".join(FORECAST_VARIABLES),
            "temperature_unit": "celsius",
            "wind_speed_unit": "kmh",
            "precipitation_unit": "mm",
            "timezone": "GMT",  # times in UTC; the frontend converts to local time
        }
        pairs = await self._fetch_batched(self._forecast_url, locations, params)
        return {location.id: normalize_forecast(item) for location, item in pairs}

    async def fetch_air_quality(self, locations: Sequence[Location]) -> dict[str, AirQualityData | None]:
        """Current air quality for every location, keyed by location id."""
        params = {"current": ",".join(AIR_QUALITY_VARIABLES), "timezone": "GMT"}
        pairs = await self._fetch_batched(self._air_quality_url, locations, params)
        return {location.id: normalize_air_quality(item) for location, item in pairs}

    async def _fetch_batched(
        self,
        url: str,
        locations: Sequence[Location],
        extra_params: dict[str, str],
    ) -> list[tuple[Location, dict[str, Any]]]:
        """Request the locations in batches and pair each result with its location."""
        results: list[tuple[Location, dict[str, Any]]] = []
        items_list = list(locations)

        for start in range(0, len(items_list), self._batch_size):
            batch = items_list[start : start + self._batch_size]
            params = {
                "latitude": ",".join(f"{loc.latitude:.4f}" for loc in batch),
                "longitude": ",".join(f"{loc.longitude:.4f}" for loc in batch),
                **extra_params,
            }
            payload = await self._get_json(url, params)

            # One coordinate -> JSON object; several coordinates -> JSON array.
            items = payload if isinstance(payload, list) else [payload]
            if len(items) != len(batch):
                raise OpenMeteoError(
                    f"Invalid response: expected {len(batch)} results, received {len(items)}"
                )

            for location, item in zip(batch, items, strict=True):
                if not isinstance(item, dict):
                    logger.warning("Open-Meteo returned a non-object result for %s", location.id)
                    results.append((location, {}))
                    continue
                self._check_coordinates(location, item)
                results.append((location, item))
        return results

    @staticmethod
    def _check_coordinates(location: Location, item: dict[str, Any]) -> None:
        """Warn if a result seems to belong to a different coordinate."""
        try:
            d_lat = abs(float(item["latitude"]) - location.latitude)
            d_lon = abs(float(item["longitude"]) - location.longitude)
        except (KeyError, TypeError, ValueError):
            return
        if d_lat > COORDINATE_TOLERANCE_DEG or d_lon > COORDINATE_TOLERANCE_DEG:
            logger.warning(
                "Open-Meteo grid point for %s is far from the requested coordinates (Δlat=%.2f, Δlon=%.2f)",
                location.id, d_lat, d_lon,
            )

    async def _get_json(self, url: str, params: dict[str, str]) -> Any:
        """GET ``url`` and return the parsed JSON, retrying transient failures."""
        last_error: OpenMeteoError | None = None

        for attempt in range(self._max_retries + 1):
            delay = BACKOFF_BASE_SECONDS * (2**attempt)
            try:
                response = await self._http.get(url, params=params)
            except httpx.TimeoutException:
                last_error = OpenMeteoError("request to Open-Meteo timed out", retryable=True)
            except httpx.TransportError as exc:  # DNS failure, connection refused, reset...
                last_error = OpenMeteoError(f"connection error ({exc.__class__.__name__})", retryable=True)
            except httpx.RequestError as exc:
                # Remaining request errors: corrupted/undecodable body (DecodingError),
                # redirect loops (TooManyRedirects). Retrying may help with a transient
                # corrupted transfer, so they are treated like connection errors.
                last_error = OpenMeteoError(f"invalid response ({exc.__class__.__name__})", retryable=True)
            else:
                status = response.status_code
                if status == 429:
                    last_error = OpenMeteoError("rate limit exceeded (HTTP 429)", retryable=True)
                    delay = _retry_after_seconds(response, delay)
                elif status >= 500:
                    last_error = OpenMeteoError(f"service unavailable (HTTP {status})", retryable=True)
                elif status >= 400:
                    # 4xx (except 429) means our request is wrong: retrying will not help.
                    raise OpenMeteoError(f"request rejected (HTTP {status}): {_error_reason(response)}")
                else:
                    try:
                        payload = response.json()
                    except ValueError as exc:
                        raise OpenMeteoError("invalid response: body is not valid JSON") from exc
                    if isinstance(payload, dict) and payload.get("error"):
                        raise OpenMeteoError(f"API error: {payload.get('reason', 'unknown reason')}")
                    if not isinstance(payload, (dict, list)):
                        raise OpenMeteoError("invalid response: unexpected JSON structure")
                    return payload

            if attempt < self._max_retries:
                logger.info(
                    "Open-Meteo attempt %d/%d failed (%s); retrying in %.1f s",
                    attempt + 1, self._max_retries + 1, last_error, delay,
                )
                await asyncio.sleep(delay)

        assert last_error is not None  # the loop always sets it before getting here
        raise last_error

"""
Pydantic models.

They describe the shape of every API response (and generate the OpenAPI
documentation at /api/docs). They are also used to validate the contents of
the JSON cache file when it is loaded from disk.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# --------------------------------------------------------------------------- #
# Locations (from the CSV)
# --------------------------------------------------------------------------- #


class Location(BaseModel):
    """A validated location from locations.csv."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(description="Stable identifier, e.g. PT-LIS")
    name: str
    district: str = Field(description="District or autonomous region")
    category: str = Field(description="urban | coastal | inland | mountain | island")
    latitude: float
    longitude: float


class RejectedRow(BaseModel):
    """A CSV row that was removed during cleaning, and the reason why."""

    row_number: int = Field(description="1-based data row number (header excluded)")
    id: str | None = None
    name: str | None = None
    reason: str


class CleaningReport(BaseModel):
    """Summary of the CSV cleaning process."""

    source: str
    rows_read: int
    rows_valid: int
    rows_rejected: int
    rejected: list[RejectedRow]


# --------------------------------------------------------------------------- #
# Weather and air quality (from Open-Meteo)
# --------------------------------------------------------------------------- #


class WeatherData(BaseModel):
    """Current weather conditions for one location. None = not available."""

    observed_at: datetime | None = Field(None, description="Observation time (UTC, ISO 8601)")
    temperature_c: float | None = None
    apparent_temperature_c: float | None = None
    relative_humidity_pct: float | None = None
    precipitation_mm: float | None = None
    wind_speed_kmh: float | None = None
    wind_direction_deg: float | None = None
    cloud_cover_pct: float | None = None
    pressure_hpa: float | None = None
    weather_code: int | None = Field(None, description="WMO weather interpretation code")
    weather_description: str | None = None
    weather_icon: str | None = Field(None, description="Icon key for the frontend")
    is_day: bool | None = None
    model_elevation_m: float | None = Field(None, description="Elevation used by the weather model")


class AirQualityData(BaseModel):
    """Current air-quality indicators for one location."""

    observed_at: datetime | None = None
    european_aqi: float | None = Field(None, description="European Air Quality Index")
    aqi_level: str | None = Field(None, description="Good | Fair | Moderate | Poor | Very poor | Extremely poor")
    pm2_5_ugm3: float | None = None
    pm10_ugm3: float | None = None


class DataQuality(BaseModel):
    """Tells the client whether any expected measurement is missing."""

    complete: bool
    missing_fields: list[str]


class LocationWeather(Location):
    """A location combined with its weather and air-quality data."""

    weather: WeatherData | None
    air_quality: AirQualityData | None
    data_quality: DataQuality


# --------------------------------------------------------------------------- #
# Response metadata
# --------------------------------------------------------------------------- #


class RefreshInfo(BaseModel):
    requested: bool = False
    performed: bool = False
    note: str | None = None


class CacheInfo(BaseModel):
    hit: bool = Field(description="True if the data came from the cache, not a new Open-Meteo call")
    stale: bool = Field(description="True if the data is older than the TTL (Open-Meteo unavailable)")
    fetched_at: datetime
    expires_at: datetime
    age_seconds: int
    ttl_seconds: int
    refresh: RefreshInfo


class SourceInfo(BaseModel):
    weather: str
    air_quality: str | None
    provider_url: str
    attribution: str


class AppliedFilters(BaseModel):
    category: list[str] | None = None
    district: str | None = None
    min_temp: float | None = None
    max_temp: float | None = None


class DataMeta(BaseModel):
    generated_at: datetime
    count: int = Field(description="Number of records returned after filtering")
    total_locations: int = Field(description="Number of valid locations in the dataset")
    filters: AppliedFilters
    source: SourceInfo
    cache: CacheInfo
    warnings: list[str]


class DataResponse(BaseModel):
    meta: DataMeta
    data: list[LocationWeather]


# --------------------------------------------------------------------------- #
# Other endpoints
# --------------------------------------------------------------------------- #


class HealthCacheInfo(BaseModel):
    available: bool
    fresh: bool
    fetched_at: datetime | None
    age_seconds: int | None


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    time: datetime
    locations_loaded: int
    cache: HealthCacheInfo


class CategoryInfo(BaseModel):
    name: str
    count: int


class CategoriesResponse(BaseModel):
    categories: list[CategoryInfo]
    districts: list[str]


class LocationsResponse(BaseModel):
    count: int
    data: list[Location]
    cleaning_report: CleaningReport


class CategoryStats(BaseModel):
    category: str
    count: int
    with_weather: int
    avg_temp_c: float | None
    min_temp_c: float | None
    max_temp_c: float | None
    avg_humidity_pct: float | None
    avg_wind_speed_kmh: float | None
    avg_precipitation_mm: float | None
    avg_aqi: float | None


class OverallStats(BaseModel):
    count: int
    with_weather: int
    avg_temp_c: float | None
    min_temp_c: float | None
    max_temp_c: float | None
    warmest_location: str | None
    coldest_location: str | None
    avg_aqi: float | None


class StatsMeta(BaseModel):
    generated_at: datetime
    filters: AppliedFilters
    source: SourceInfo
    cache: CacheInfo
    warnings: list[str]


class StatsResponse(BaseModel):
    meta: StatsMeta
    by_category: list[CategoryStats]
    overall: OverallStats


class ErrorResponse(BaseModel):
    detail: str | list[Any]

"""
REST endpoints. Every route lives under /api so Nginx can forward a single prefix.

GET /api/health       backend status (never calls Open-Meteo)
GET /api/categories   categories (with counts) and districts
GET /api/data         locations + current weather, with filters and ?refresh=true
GET /api/locations    cleaned CSV data + cleaning report (no weather)
GET /api/stats        per-category statistics (same filters as /api/data)
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.config import ALLOWED_CATEGORIES
from app.data_service import DataFilters, SnapshotResult, WeatherDataUnavailableError, WeatherService
from app.models import (
    CategoriesResponse,
    CategoryInfo,
    DataMeta,
    DataResponse,
    ErrorResponse,
    HealthResponse,
    LocationsResponse,
    StatsMeta,
    StatsResponse,
)

router = APIRouter(prefix="/api")

ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse, "description": "Invalid query parameters"},
    status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ErrorResponse, "description": "Open-Meteo unavailable and no cache"},
}


# --------------------------------------------------------------------------- #
# Dependencies
# --------------------------------------------------------------------------- #


def get_weather_service(request: Request) -> WeatherService:
    """Return the WeatherService created during application startup."""
    service: WeatherService | None = getattr(request.app.state, "weather_service", None)
    if service is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Service is starting up")
    return service


ServiceDep = Annotated[WeatherService, Depends(get_weather_service)]


def parse_filters(
    service: ServiceDep,
    category: Annotated[
        list[str] | None,
        Query(description="Category filter. Repeat it (?category=coastal&category=urban) or use commas."),
    ] = None,
    district: Annotated[str | None, Query(min_length=1, max_length=60, description="District name")] = None,
    min_temp: Annotated[float | None, Query(ge=-60, le=60, description="Minimum temperature (°C)")] = None,
    max_temp: Annotated[float | None, Query(ge=-60, le=60, description="Maximum temperature (°C)")] = None,
) -> DataFilters:
    """Validate and normalise the query-string filters."""
    categories: frozenset[str] | None = None
    if category:
        requested = {part.strip().lower() for value in category for part in value.split(",") if part.strip()}
        invalid = sorted(requested - set(ALLOWED_CATEGORIES))
        if invalid:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid category: {', '.join(invalid)}. Allowed values: {', '.join(ALLOWED_CATEGORIES)}.",
            )
        categories = frozenset(requested) or None

    clean_district: str | None = None
    if district is not None:
        clean_district = district.strip()
        known = {d.casefold(): d for d in service.districts}
        if clean_district.casefold() not in known:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown district '{clean_district}'. See /api/categories for valid values.",
            )
        clean_district = known[clean_district.casefold()]

    if min_temp is not None and max_temp is not None and min_temp > max_temp:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="min_temp must be less than or equal to max_temp.",
        )

    return DataFilters(categories=categories, district=clean_district, min_temp=min_temp, max_temp=max_temp)


FiltersDep = Annotated[DataFilters, Depends(parse_filters)]


async def _load_snapshot(service: WeatherService, response: Response, *, refresh: bool) -> SnapshotResult:
    """Get weather data, translate unavailability into HTTP 503, set cache headers."""
    try:
        result = await service.get_snapshot(force_refresh=refresh)
    except WeatherDataUnavailableError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc), headers={"Retry-After": "60"}
        ) from exc
    # Freshness is managed by the backend cache, so clients/proxies must not cache.
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Cache"] = "STALE" if result.stale else ("HIT" if result.hit else "MISS")
    return result


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #


@router.get("/health", response_model=HealthResponse, tags=["system"], summary="Backend health status")
async def health(request: Request, service: ServiceDep) -> HealthResponse:
    return HealthResponse(
        status="ok",
        app=request.app.title,
        version=request.app.version,
        time=_now(),
        locations_loaded=len(service.locations),
        cache=service.health_cache_status(),
    )


@router.get("/categories", response_model=CategoriesResponse, tags=["data"], summary="Available categories")
async def categories(service: ServiceDep) -> CategoriesResponse:
    counts = Counter(loc.category for loc in service.locations)
    return CategoriesResponse(
        categories=[CategoryInfo(name=name, count=counts.get(name, 0)) for name in ALLOWED_CATEGORIES],
        districts=service.districts,
    )


@router.get(
    "/data",
    response_model=DataResponse,
    responses=ERROR_RESPONSES,
    tags=["data"],
    summary="Locations with current weather",
)
async def get_data(
    response: Response,
    service: ServiceDep,
    filters: FiltersDep,
    refresh: Annotated[bool, Query(description="Force a new Open-Meteo request, bypassing the cache")] = False,
) -> DataResponse:
    result = await _load_snapshot(service, response, refresh=refresh)
    records = service.build_records(result.snapshot, filters)
    return DataResponse(
        meta=DataMeta(
            generated_at=_now(),
            count=len(records),
            total_locations=len(service.locations),
            filters=filters.to_model(),
            source=service.source_info(result.snapshot),
            cache=service.cache_info(result),
            warnings=list(result.warnings),
        ),
        data=records,
    )


@router.get("/locations", response_model=LocationsResponse, tags=["data"], summary="Cleaned CSV locations")
async def get_locations(service: ServiceDep) -> LocationsResponse:
    return LocationsResponse(
        count=len(service.locations),
        data=list(service.locations),
        cleaning_report=service.cleaning_report,
    )


@router.get(
    "/stats",
    response_model=StatsResponse,
    responses=ERROR_RESPONSES,
    tags=["data"],
    summary="Statistics per category",
)
async def get_stats(response: Response, service: ServiceDep, filters: FiltersDep) -> StatsResponse:
    result = await _load_snapshot(service, response, refresh=False)
    records = service.build_records(result.snapshot, filters)
    by_category, overall = service.compute_stats(records)
    return StatsResponse(
        meta=StatsMeta(
            generated_at=_now(),
            filters=filters.to_model(),
            source=service.source_info(result.snapshot),
            cache=service.cache_info(result),
            warnings=list(result.warnings),
        ),
        by_category=by_category,
        overall=overall,
    )

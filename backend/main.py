"""
Entry point of the Weather & Environment Dashboard – Portugal backend.

Run with:  uvicorn main:app --host 0.0.0.0 --port 8000

Startup (lifespan):
  1. Load and clean locations.csv with Pandas (fails fast if it is unusable).
  2. Create one shared httpx.AsyncClient for Open-Meteo.
  3. Load the JSON cache from the volume into memory.
  4. Store the WeatherService in app.state for the endpoints to use.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import router
from app.cache import JsonCache
from app.config import Settings, get_settings
from app.csv_loader import compute_locations_hash, dataframe_to_locations, load_locations
from app.data_service import WeatherService
from app.open_meteo import OpenMeteoClient

logger = logging.getLogger("weather_dashboard")


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings

    # Pandas work is synchronous: run it in a thread so the event loop stays free.
    df, report = await asyncio.to_thread(load_locations, settings.csv_path)
    locations = dataframe_to_locations(df)

    timeout = httpx.Timeout(settings.http_timeout_seconds, connect=5.0)
    headers = {"User-Agent": f"weather-dashboard-portugal/{settings.app_version} (university project)"}
    async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as http_client:
        service = WeatherService(
            settings=settings,
            locations=locations,
            locations_hash=compute_locations_hash(locations),
            cleaning_report=report,
            cache=JsonCache(settings.cache_file),
            client=OpenMeteoClient(http_client, settings),
        )
        await service.initialize()
        app.state.weather_service = service
        logger.info(
            "Backend ready: %d locations, cache file %s, TTL %d s",
            len(locations), settings.cache_file, settings.cache_ttl_seconds,
        )
        yield
    # Leaving the "async with" block closes the HTTP connection pool cleanly.
    logger.info("Backend shut down")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="REST API that combines Portuguese locations (CSV) with real-time Open-Meteo data.",
        lifespan=lifespan,
        # Documentation under /api so it is also reachable through the Nginx proxy.
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.settings = settings

    # The browser loads the page and calls /api on the same origin (through Nginx),
    # so CORS is not needed for the dashboard itself. The middleware only allows the
    # explicitly listed origins (never "*"), read-only methods and no credentials.
    # Setting CORS_ORIGINS to an empty value disables CORS completely.
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_credentials=False,
            allow_methods=["GET"],
            allow_headers=["Accept", "Content-Type"],
            expose_headers=["X-Cache"],
            max_age=600,
        )
    else:
        logger.info("CORS disabled (CORS_ORIGINS is empty)")

    app.include_router(router)

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # Log the full traceback, but never leak internal details to the client.
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    return app


app = create_app()

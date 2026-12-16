# Weather & Environment Dashboard – Portugal

An interactive web dashboard that shows **current weather and air-quality conditions** for 30 locations across Portugal (mainland, Madeira and the Azores) on a Leaflet map.

The backend reads a CSV of Portuguese locations, cleans it with Pandas, retrieves real data from the **Open-Meteo** API (no API key needed), caches the results in a JSON file on a Docker volume and exposes everything through a **FastAPI** REST API. The frontend is a static HTML/CSS/JavaScript application served by **Nginx**, which also works as a **reverse proxy** for the API. The whole system runs with **Docker Compose** in exactly two containers.

> University project – *Interactive Geo-Data Dashboard (Weather, Mobility, or Environment)*.

---

## Contents

1. [Project overview](#1-project-overview)
2. [Features](#2-features)
3. [Technologies](#3-technologies)
4. [Project structure](#4-project-structure)
5. [Requirements](#5-requirements)
6. [Installation](#6-installation)
7. [Execution](#7-execution)
8. [Access](#8-access)
9. [API documentation](#9-api-documentation)
10. [Cache system](#10-cache-system)
11. [Docker architecture](#11-docker-architecture)
12. [Troubleshooting](#12-troubleshooting)
13. [Data sources and attribution](#13-data-sources-and-attribution)
14. [Limitations](#14-limitations)
15. [Requirements checklist](#15-requirements-checklist)
16. [Testing checklist](#16-testing-checklist)
17. [Verification status](#17-verification-status)

---

## 1. Project overview

The dashboard answers a simple question: **what are the weather conditions right now in different parts of Portugal, and how do coastal, inland, urban, mountain and island locations compare?**

The data flow is:

1. A CSV file lists 30 real Portuguese locations with their coordinates and a category.
2. The backend validates and cleans this CSV with Pandas (invalid rows are rejected and reported).
3. For the valid coordinates, the backend requests current conditions from Open-Meteo (weather and air quality), in one batched request per API.
4. The results are cached in a JSON file for 30 minutes, so the external API is not called on every page load.
5. The frontend requests `/api/data` through Nginx and shows the data on a map, in a list, in summary cards and in charts, and lets the user filter it.

The application never invents values: if a measurement is missing or physically implausible it is shown as "n/a", and if Open-Meteo is unavailable the last cached data is shown with a clear warning (or an error is shown if there is no cache).

---

## 2. Features

### Interactive Leaflet map
- Map of Portugal with OpenStreetMap tiles (darkened to match the theme; a button switches to the normal light map).
- One marker per location, showing the **rounded temperature** and coloured by temperature (blue = cold, grey = mild, red = warm).
- Alternative colouring **by category**, where each marker also shows a two-letter code (UR, CO, IN, MT, IS).
- Popups with name, district, category, temperature, weather description, humidity, wind speed, precipitation, feels-like temperature and data time.
- Quick-view buttons: **Mainland**, **Madeira**, **Azores**, **All**.
- **Marker clustering** (Leaflet.markercluster) for markers that would overlap when zoomed out.
- Legend that changes with the colouring mode.

### Portuguese weather locations
- 30 locations: 6 urban, 9 coastal, 8 inland, 3 mountain and 4 island locations, covering every mainland district plus Madeira and the Azores.
- The CSV also contains 5 deliberately invalid rows (ids `TEST-01`…`TEST-05`) to demonstrate the cleaning process. They are always rejected and never shown.

### Open-Meteo integration
- Current conditions from the **Forecast API**: temperature, feels-like temperature, relative humidity, precipitation, wind speed and direction, cloud cover, pressure, WMO weather code, day/night flag.
- Current air quality from the **Air Quality API**: European AQI, PM2.5 and PM10.
- All locations in **one request per API** (comma-separated coordinates).
- Asynchronous requests with HTTPX, timeouts, one retry with backoff, handling of HTTP 429 (rate limit), HTTP 5xx, invalid JSON and connection errors.
- If only the air-quality request fails, the weather data is still shown.

### FastAPI REST API
- `GET /api/data` with filters (`category`, `district`, `min_temp`, `max_temp`) and `refresh=true`.
- `GET /api/categories`, `GET /api/health`, `GET /api/locations`, `GET /api/stats`.
- Input validation with clear error messages (HTTP 422), HTTP 503 when no weather data can be provided.
- Interactive OpenAPI documentation at `/api/docs`.

### CSV processing with Pandas
- Required columns are checked; whitespace is trimmed; empty cells become missing values.
- Rows with missing values, non-numeric coordinates, impossible coordinates, coordinates outside Portugal or an invalid category are rejected.
- Duplicates (same id, same name and district, or same coordinates) are removed.
- A **cleaning report** lists every rejected row and the reason (`GET /api/locations` and the backend log).
- Per-category statistics in `/api/stats` are calculated with Pandas `groupby`.

### JSON file caching
- Results stored in `/app/cache/weather_cache.json` on a persistent Docker volume.
- 30-minute expiry (configurable), atomic writes, automatic recovery from a corrupted file.
- Manual refresh with `?refresh=true` (the dashboard's **Refresh** button).
- Details in [Cache system](#10-cache-system).

### Dynamic filtering
- **Category filter** (All, Coastal, Inland, Urban, Mountain, Island): sends a new request to `/api/data?category=…` and updates the map markers, the list, the summary cards and both charts without reloading the page.
- **Search** by name or district (accents are ignored, so "evora" finds "Évora").
- **Sorting** of the list (name, warmest, coldest, most humid, windiest).
- Selecting a location (marker, list item or chart bar) opens its popup and shows a **details panel** with all values, wind direction and air quality.

### Statistical charts
- Chart.js horizontal bar charts: **temperature by location** and **relative humidity by location**, built only from the API response and updated whenever the filter or search changes.
- Summary cards calculated in the browser from the API response: number of locations, average temperature (with min/max), average humidity, maximum wind speed (and where).

### Nginx reverse proxy
- Serves the static frontend.
- Forwards every `/api/...` request to the FastAPI container, keeping the path and query string.
- Returns a JSON error (HTTP 502) if the backend is down or too slow.
- Adds security headers (including a Content-Security-Policy for the dashboard page) and gzip compression.

### Docker Compose deployment
- Exactly two application containers: `frontend` (Nginx) and `backend` (FastAPI).
- One private network, one named volume for the cache, health checks and restart policies.
- Only the frontend is published to the host (port 8080).

---

## 3. Technologies

| Technology | Version | Role in the project |
|---|---|---|
| **Python** | 3.12 (`python:3.12-slim` image) | Backend language |
| **FastAPI** | 0.166.0 | REST API framework: routing, query validation, JSON responses, OpenAPI docs |
| **Uvicorn** | 0.54.0 | ASGI server that runs the FastAPI application |
| **Pydantic** | installed with FastAPI | Response models, and validation of the cache file contents |
| **Pandas** | 3.0.5 | Reading, validating and cleaning the CSV; per-category statistics |
| **HTTPX** | 0.29.0 | Asynchronous HTTP client for Open-Meteo |
| **Open-Meteo API** | – | Source of current weather and air-quality data (free, no key) |
| **HTML5 / CSS3** | – | Semantic page structure, responsive dark theme (CSS Grid/Flexbox) |
| **JavaScript (ES6+)** | – | Vanilla JS module: `fetch()`, DOM updates, state, filtering |
| **Leaflet** | 1.9.4 | Interactive map, markers, popups |
| **Leaflet.markercluster** | 1.5.3 | Marker clustering |
| **Chart.js** | 4.6.3 | Statistical bar charts |
| **OpenStreetMap** | – | Map tiles |
| **Nginx** | 1.28 (`nginx:1.28-alpine` image) | Static file server and reverse proxy |
| **Docker / Docker Compose** | Compose v2 | Containerisation and orchestration of the two services |

The frontend libraries are loaded from the jsDelivr CDN with fixed versions and Subresource Integrity hashes (the browser refuses a file whose content does not match).

---

## 4. Project structure

```
weather-dashboard/
├── README.md
├── docker-compose.yml          # the two services, network and volume
├── .env.example                # optional settings (copy to .env)
├── .gitignore
├── backend/
│   ├── Dockerfile              # Python 3.12 image, non-root user, health check
│   ├── .dockerignore
│   ├── requirements.txt        # fastapi, uvicorn, pandas, httpx (pinned)
│   ├── main.py                 # application entry point (startup, CORS, routers)
│   ├── app/
│   │   ├── __init__.py
│   │   ├── config.py           # settings from environment variables
│   │   ├── models.py           # Pydantic response models
│   │   ├── csv_loader.py       # Pandas CSV reading and cleaning
│   │   ├── open_meteo.py       # async Open-Meteo client
│   │   ├── weather_codes.py    # WMO weather codes and AQI levels
│   │   ├── cache.py            # JSON file cache
│   │   ├── data_service.py     # cache logic, filtering, statistics
│   │   └── api.py              # REST endpoints
│   ├── data/
│   │   └── locations.csv       # 30 valid locations + 5 invalid test rows
│   └── cache/
│       └── .gitkeep            # used only when running the backend without Docker
└── frontend/
    ├── Dockerfile              # Nginx image with the static files
    ├── .dockerignore
    ├── nginx.conf              # static files + /api/ reverse proxy
    ├── index.html
    ├── css/
    │   └── style.css
    └── js/
        └── script.js
```

---

## 5. Requirements

| Requirement | Notes |
|---|---|
| **Docker** with **Docker Compose v2** | Docker Desktop (Windows/macOS) or Docker Engine (Linux). The command is `docker compose` (with a space). Compose 2.17 or newer is needed (it uses `depends_on.restart`). Check with `docker compose version`. |
| **Internet access** | Docker Hub (to download the base images during the first build); `api.open-meteo.com` and `air-quality-api.open-meteo.com` (from the backend container); `cdn.jsdelivr.net` and `tile.openstreetmap.org` (from the browser). |
| **Free port 8080** | Can be changed, see [Troubleshooting](#12-troubleshooting). |
| **Modern web browser** | Recent Chrome, Edge, Firefox or Safari. |
| **Disk space** | About 0.5 GB for the two images. |

Nothing else needs to be installed on the computer: Python, Nginx and all libraries run inside the containers.

---

## 6. Installation

1. **Get the project**, either by extracting the submitted ZIP file or by cloning the repository:
   ```bash
   git clone <repository-url> weather-dashboard
   ```
2. **Open a terminal in the project folder** (the folder that contains `docker-compose.yml`):
   ```bash
   cd weather-dashboard
   ```
3. **Optional configuration.** The defaults work without any change. To change them, copy the example file and edit `.env`:
   ```bash
   cp .env.example .env          # macOS / Linux
   copy .env.example .env        # Windows (Command Prompt / PowerShell)
   ```

   | Variable | Default | Meaning |
   |---|---|---|
   | `FRONTEND_PORT` | `8080` | Port on your computer where the dashboard is published |
   | `CACHE_TTL_SECONDS` | `1800` | How long cached data is considered fresh (minimum 60) |
   | `CACHE_MAX_STALE_SECONDS` | `86400` | Oldest cached data that may still be shown when Open-Meteo is unavailable |
   | `REFRESH_MIN_INTERVAL_SECONDS` | `60` | Minimum time between two forced refreshes (`0` disables the limit) |
   | `ENABLE_AIR_QUALITY` | `true` | Also request the Open-Meteo Air Quality API |
   | `LOG_LEVEL` | `INFO` | Backend log level |
   | `CORS_ORIGINS` | `http://localhost:8080,http://127.0.0.1:8080` | Allowed cross-origin callers; empty value disables CORS |

   Fixed settings in `docker-compose.yml`: `HTTP_TIMEOUT_SECONDS=8`, `HTTP_MAX_RETRIES=1`, `UPSTREAM_FAILURE_BACKOFF_SECONDS=60`, `CACHE_DIR=/app/cache`, `LOCATIONS_CSV=/app/data/locations.csv`.

4. **Optional: edit the locations.** `backend/data/locations.csv` uses the columns `id,name,district,category,latitude,longitude`, UTF-8 encoding and a dot as the decimal separator. Allowed categories: `urban`, `coastal`, `inland`, `mountain`, `island`.

---

## 7. Execution

From the project folder:

```bash
docker compose up --build
```

What happens:

1. Docker builds the two images (the first build downloads the base images and Python packages, so it takes a few minutes).
2. The **backend** starts, cleans the CSV and loads the cache. Its log shows (timestamps omitted):
   ```
   INFO     app.csv_loader: Loaded locations.csv: 35 rows read, 30 valid, 5 rejected
   WARNING  app.csv_loader: CSV row 31 rejected (TEST-01): duplicate location 'Lisboa' in district 'Lisboa'
   ...
   INFO     weather_dashboard: Backend ready: 30 locations, cache file /app/cache/weather_cache.json, TTL 1800 s
   ```
   The five `WARNING` lines are expected: they are the deliberately invalid test rows.
3. When the backend health check passes, the **frontend** (Nginx) starts.

Useful variations:

```bash
docker compose up --build -d     # run in the background
docker compose ps                # both services should become "healthy"
docker compose logs -f backend   # follow the backend log
docker compose down              # stop and remove the containers (the cache is kept)
docker compose down -v           # also delete the cache volume
```

---

## 8. Access

| URL | What it is |
|---|---|
| **http://localhost:8080** | The dashboard |
| http://localhost:8080/api/docs | Interactive API documentation (Swagger UI) |
| http://localhost:8080/api/health | Backend health status |
| http://localhost:8080/api/data | Raw JSON data |

The first time the dashboard is opened, the backend calls Open-Meteo; later loads within 30 minutes use the cache. The header shows the time of the last data update and the backend connection status (Backend online / Online · cached data / Weather service unavailable / Backend offline).

The backend port (8000) is **not** published: `http://localhost:8000` does not work by design. All access goes through Nginx.

---

## 9. API documentation

All endpoints are read-only (`GET`) and are served under `/api`. Through the reverse proxy the base URL is `http://localhost:8080`. Times are in UTC (ISO 8601); the frontend displays them in Lisbon time.

The example values below are illustrative; the structure and field names are exactly those returned by the API.

### Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Backend status and cache state. Never calls Open-Meteo. |
| GET | `/api/categories` | Categories with location counts, and the list of districts |
| GET | `/api/data` | Locations combined with current weather and air quality (main endpoint) |
| GET | `/api/locations` | Cleaned CSV locations (no weather) plus the cleaning report |
| GET | `/api/stats` | Statistics per category and overall (Pandas) |
| GET | `/api/docs` | Swagger UI |
| GET | `/api/openapi.json` | OpenAPI specification |

### Query parameters (`/api/data` and `/api/stats`)

| Parameter | Type | Rules | Example |
|---|---|---|---|
| `category` | text, repeatable | `urban`, `coastal`, `inland`, `mountain`, `island` (case-insensitive). Repeat it or separate values with commas. | `?category=coastal`, `?category=inland,mountain` |
| `district` | text | Must be one of the districts from `/api/categories` (case-insensitive) | `?district=Faro` |
| `min_temp` | number | −60 to 60 °C; must be ≤ `max_temp` | `?min_temp=10` |
| `max_temp` | number | −60 to 60 °C | `?max_temp=20` |
| `refresh` | boolean | `/api/data` only. Forces a new Open-Meteo request (see [Cache system](#10-cache-system)). | `?refresh=true` |

When `min_temp` or `max_temp` is used, locations without a temperature value are excluded.

### `GET /api/health`

```json
{
  "status": "ok",
  "app": "Weather & Environment Dashboard – Portugal",
  "version": "1.0.0",
  "time": "2026-12-10T15:10:31.763390Z",
  "locations_loaded": 30,
  "cache": {
    "available": true,
    "fresh": true,
    "fetched_at": "2026-12-10T15:02:11.804638Z",
    "age_seconds": 500
  }
}
```

### `GET /api/categories`

```json
{
  "categories": [
    { "name": "urban", "count": 6 },
    { "name": "coastal", "count": 9 },
    { "name": "inland", "count": 8 },
    { "name": "mountain", "count": 3 },
    { "name": "island", "count": 4 }
  ],
  "districts": ["Aveiro", "Açores", "Beja", "Braga", "Bragança", "Castelo Branco", "Coimbra", "Faro", "Guarda", "Leiria", "Lisboa", "Madeira", "Portalegre", "Porto", "Santarém", "Setúbal", "Viana do Castelo", "Vila Real", "Viseu", "Évora"]
}
```

### `GET /api/data?category=island`

Response headers include `Cache-Control: no-store` and `X-Cache: HIT | MISS | STALE`.

```json
{
  "meta": {
    "generated_at": "2026-12-10T15:10:31.806473Z",
    "count": 4,
    "total_locations": 30,
    "filters": { "category": ["island"], "district": null, "min_temp": null, "max_temp": null },
    "source": {
      "weather": "Open-Meteo Forecast API (current conditions)",
      "air_quality": "Open-Meteo Air Quality API",
      "provider_url": "https://open-meteo.com/",
      "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)"
    },
    "cache": {
      "hit": false,
      "stale": false,
      "fetched_at": "2026-12-10T15:10:31.804638Z",
      "expires_at": "2026-12-10T15:40:31.804638Z",
      "age_seconds": 0,
      "ttl_seconds": 1800,
      "refresh": { "requested": false, "performed": false, "note": null }
    },
    "warnings": []
  },
  "data": [
    {
      "id": "PT-FNC",
      "name": "Funchal",
      "district": "Madeira",
      "category": "island",
      "latitude": 32.6669,
      "longitude": -16.9241,
      "weather": {
        "observed_at": "2026-12-10T15:00:00Z",
        "temperature_c": 19.8,
        "apparent_temperature_c": 18.9,
        "relative_humidity_pct": 72.0,
        "precipitation_mm": 0.0,
        "wind_speed_kmh": 11.2,
        "wind_direction_deg": 300.0,
        "cloud_cover_pct": 40.0,
        "pressure_hpa": 1020.1,
        "weather_code": 3,
        "weather_description": "Overcast",
        "weather_icon": "cloudy",
        "is_day": true,
        "model_elevation_m": 50.0
      },
      "air_quality": {
        "observed_at": "2026-12-10T15:00:00Z",
        "european_aqi": 26.0,
        "aqi_level": "Fair",
        "pm2_5_ugm3": 6.5,
        "pm10_ugm3": 12.1
      },
      "data_quality": { "complete": true, "missing_fields": [] }
    }
  ]
}
```

Field notes:
- `weather` or `air_quality` can be `null`; individual values can be `null` if Open-Meteo did not provide them or they were implausible. `data_quality.missing_fields` lists the missing core fields (`observed_at`, `temperature_c`, `apparent_temperature_c`, `relative_humidity_pct`, `precipitation_mm`, `wind_speed_kmh`, `weather_code`, and `air_quality`).
- `observed_at` is the time of the Open-Meteo "current" value (model data for the current 15-minute interval).
- `aqi_level` follows the European AQI bands: Good (< 20), Fair (< 40), Moderate (< 60), Poor (< 80), Very poor (< 100), Extremely poor (≥ 100).
- An empty result (for example `?min_temp=59`) is a normal `200` response with `"count": 0` and `"data": []`.

### `GET /api/stats?category=coastal`

`meta` contains `generated_at`, `filters`, `source`, `cache` and `warnings` (same meaning as in `/api/data`).

```json
{
  "meta": { "...": "..." },
  "by_category": [
    {
      "category": "coastal",
      "count": 9,
      "with_weather": 9,
      "avg_temp_c": 14.8,
      "min_temp_c": 12.9,
      "max_temp_c": 16.7,
      "avg_humidity_pct": 71.7,
      "avg_wind_speed_kmh": 22.0,
      "avg_precipitation_mm": 0.13,
      "avg_aqi": 30.0
    }
  ],
  "overall": {
    "count": 9,
    "with_weather": 9,
    "avg_temp_c": 14.8,
    "min_temp_c": 12.9,
    "max_temp_c": 16.7,
    "warmest_location": "Faro",
    "coldest_location": "Viana do Castelo",
    "avg_aqi": 30.0
  }
}
```

### `GET /api/locations`

```json
{
  "count": 30,
  "data": [
    { "id": "PT-LIS", "name": "Lisboa", "district": "Lisboa", "category": "urban", "latitude": 38.7223, "longitude": -9.1393 }
  ],
  "cleaning_report": {
    "source": "locations.csv",
    "rows_read": 35,
    "rows_valid": 30,
    "rows_rejected": 5,
    "rejected": [
      { "row_number": 31, "id": "TEST-01", "name": "Lisboa", "reason": "duplicate location 'Lisboa' in district 'Lisboa'" },
      { "row_number": 32, "id": "TEST-02", "name": "Registo sem latitude", "reason": "missing value(s): latitude" }
    ]
  }
}
```
(`data` and `rejected` are shortened here.)

### Errors

All errors use the format `{"detail": ...}`.

| Status | When | Example body |
|---|---|---|
| **422** | Invalid parameter | `{"detail": "Invalid category: desert. Allowed values: urban, coastal, inland, mountain, island."}` |
| **422** | Wrong type or range (FastAPI validation) | `{"detail": [{"type": "float_parsing", "loc": ["query", "min_temp"], "msg": "Input should be a valid number, unable to parse string as a number", "input": "abc"}]}` |
| **503** + `Retry-After: 60` | Open-Meteo unavailable and no usable cache | `{"detail": "Weather provider unavailable (request to Open-Meteo timed out) and no usable cached data exists."}` |
| **502** (from Nginx) | Backend container down or not answering within 30 s | `{"detail": "The backend service is unavailable or did not respond in time. Please try again shortly."}` |
| **403** (from Nginx) | Any method other than GET/HEAD on `/api/` | Nginx HTML page |
| **405** (from FastAPI) | `HEAD` request (for example `curl -I`) | `{"detail": "Method Not Allowed"}` |
| **500** | Unexpected server error (details only in the log) | `{"detail": "Internal server error"}` |

---

## 10. Cache system

### How it works

| Aspect | Behaviour |
|---|---|
| Location | `/app/cache/weather_cache.json` inside the backend container, stored on the named volume `weather_cache` |
| Content | Weather and air-quality data for **all** locations, the fetch time and a fingerprint of the location list |
| Fresh for | 30 minutes (`CACHE_TTL_SECONDS`) |
| Filters | Applied to the cached data in memory; changing the filter never calls Open-Meteo |
| CSV changed | The fingerprint no longer matches, so the cache is treated as expired |
| Writing | Atomic: written to a temporary file and then renamed, so a crash cannot leave a half-written file |
| Corrupted file | Renamed to `weather_cache.json.corrupt-<timestamp>` and ignored; fresh data is fetched |
| Concurrency | Only one request at a time refreshes the data; simultaneous requests wait and reuse the result |
| In memory | The file is read at startup and written after each refresh; requests are served from memory |

### Request decision

```
request /api/data
 ├─ cache fresh and no refresh requested ............ serve cache            (X-Cache: HIT)
 ├─ refresh requested < 60 s after last fetch ........ serve cache, note why   (X-Cache: HIT)
 ├─ otherwise: call Open-Meteo
 │    ├─ success ..................................... save + serve           (X-Cache: MISS)
 │    └─ failure
 │         ├─ cache not older than 24 h .............. serve old data + warning (X-Cache: STALE)
 │         └─ no usable cache ........................ HTTP 503
 └─ after a failure, Open-Meteo is not called again for 60 s (old data or 503 meanwhile)
```

### Refreshing the weather data

- **In the dashboard:** click **Refresh**. A message confirms "Weather data refreshed from Open-Meteo.", or explains why the refresh was skipped (for example, the data was fetched less than 60 seconds ago).
- **Through the API:** `GET /api/data?refresh=true`. The response field `meta.cache.refresh` shows `requested`, `performed` and a `note`.
- **Automatically:** the dashboard reloads `/api/data` every 10 minutes in the background; the backend calls Open-Meteo only if the cache has expired.
- **Full reset:** `docker compose down -v` deletes the volume; the next request fetches new data.

### Inspecting the cache

```bash
docker compose exec backend ls -l /app/cache
docker compose exec backend python -c "import json; d=json.load(open('/app/cache/weather_cache.json')); print(d['fetched_at'], len(d['entries']), 'locations')"
```

---

## 11. Docker architecture

```
                      Browser
                         │  http://localhost:8080
                         ▼
┌──────────────────────────────────────────────────────────┐
│ frontend   nginx:1.28-alpine           host 8080 → 80    │
│   /          → static files (HTML, CSS, JS)              │
│   /api/...   → proxy to http://backend:8000              │
└────────────────────────────┬─────────────────────────────┘
                             │  network: app_net (bridge)
                             ▼
┌──────────────────────────────────────────────────────────┐
│ backend    python:3.12-slim         port 8000 (internal) │
│   FastAPI + Uvicorn, Pandas, HTTPX                       │
│   /app/data/locations.csv  ← bind mount (read-only)      │
│   /app/cache               ← named volume weather_cache  │
└────────────────────────────┬─────────────────────────────┘
                             │  HTTPS
                             ▼
       api.open-meteo.com · air-quality-api.open-meteo.com
```

### The two containers

| | `frontend` | `backend` |
|---|---|---|
| Image | `nginx:1.28-alpine` + `nginx.conf` + static files | `python:3.12-slim` + application code |
| Job | Serves the dashboard and forwards `/api/` | CSV cleaning, Open-Meteo requests, cache, REST API |
| Published port | `8080` on the host → `80` in the container | none (`expose: 8000` on the internal network only) |
| Health check | `wget` on `/nginx-health` | Python request to `/api/health` |
| Start order | After the backend is healthy (`depends_on: condition: service_healthy`) | First |
| Restart policy | `unless-stopped` | `unless-stopped` |
| User | Nginx default | Non-root user `app` |

### Network

Both containers are on the user-defined bridge network `app_net`. Docker provides a DNS server on it (`127.0.0.11`), so Nginx reaches the backend by its **service name**, `backend`. Nginx resolves this name for each request (`resolver 127.0.0.11 valid=10s`), so the proxy keeps working if the backend container is recreated with a new IP address.

### How a request reaches the backend

The JavaScript only uses relative URLs such as `fetch('/api/data?category=coastal')`. The browser therefore sends the request to `localhost:8080` (Nginx), and Nginx forwards it to `backend:8000` with the same path and query string, adding the `Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto`, `X-Forwarded-Host` and `X-Forwarded-Port` headers. Because the page and the API share one origin, no CORS is involved. The backend's CORS middleware only allows the dashboard's own address, the GET method and no credentials.

Timeouts are chained so that the backend always answers first: Open-Meteo requests give up after about 17 s (8 s timeout, one retry); the browser waits up to 25 s; Nginx waits up to 30 s.

### Persistent volume and CSV mount

- **`weather_cache`** (named volume) → `/app/cache`. It survives `docker compose down`, restarts and image rebuilds; only `docker compose down -v` deletes it. Docker names it `weather-dashboard_weather_cache` (project name + volume name).
- **`./backend/data/locations.csv`** → `/app/data/locations.csv` (read-only bind mount). The CSV can be edited on the host and applied with `docker compose restart backend`, without rebuilding.

---

## 12. Troubleshooting

| Problem | Cause | Solution |
|---|---|---|
| `port is already allocated` / `bind: address already in use` | Port 8080 is used by another program | Set `FRONTEND_PORT=8081` in `.env` and open `http://localhost:8081` |
| `Cannot connect to the Docker daemon` | Docker is not running | Start Docker Desktop (or `sudo systemctl start docker` on Linux) |
| `docker-compose: command not found`, or errors about `depends_on` | Old Compose v1 or Compose older than 2.17 | Use `docker compose` (with a space) and update Docker Desktop / the Compose plugin |
| Frontend never starts; `docker compose ps` shows backend `unhealthy` | The backend failed at startup (for example, an invalid CSV) | `docker compose logs backend`. A `CsvValidationError` names the missing column or problem. |
| Dashboard shows "Weather service unavailable" / API returns 503 | The backend container cannot reach Open-Meteo (no internet, firewall, proxy) and there is no cache | Check `docker compose exec backend python -c "import urllib.request; print(urllib.request.urlopen('https://api.open-meteo.com/v1/forecast?latitude=38.7&longitude=-9.1&current=temperature_2m', timeout=10).status)"`. On networks that require an HTTP proxy, add `HTTPS_PROXY` to the backend `environment` in `docker-compose.yml` (HTTPX reads it). |
| Yellow banner "Open-Meteo is currently unavailable … Showing cached data" | Open-Meteo failed; old data is being shown | Wait and click **Refresh**. After a failure the backend waits 60 s before trying again. |
| "Refresh skipped: data was fetched N s ago" | Protection against repeated refreshes | Wait 60 s, or set `REFRESH_MIN_INTERVAL_SECONDS=0` in `.env` |
| Map area is empty or grey, or banner "The map library could not be loaded" | The browser cannot reach `cdn.jsdelivr.net` or `tile.openstreetmap.org` | Check the browser's internet access; some networks block CDNs |
| API returns 502 with "The backend service is unavailable…" | Backend stopped, restarting or too slow | `docker compose ps`, `docker compose logs backend`, `docker compose restart backend` |
| `http://localhost:8000` does not respond | Intended: the backend is not published | Use `http://localhost:8080/api/...` |
| CSV changes are not visible | The backend reads the CSV at startup | `docker compose restart backend` |
| Changes to HTML/CSS/JS are not visible | The static files are copied into the image | `docker compose up --build` |
| `curl -I` returns 405 | `curl -I` sends HEAD; the API routes accept GET | Use `curl -s -D - -o /dev/null <url>` to see headers |
| `curl` behaves strangely in Windows PowerShell | In Windows PowerShell 5.1 `curl` is an alias of `Invoke-WebRequest` | Use `curl.exe` and `-o NUL` instead of `-o /dev/null` |
| Want to start from a clean cache | – | `docker compose down -v` then `docker compose up --build` |

---

## 13. Data sources and attribution

- **Weather and air-quality data:** [Open-Meteo](https://open-meteo.com/) – Forecast API and Air Quality API. Data licensed under **CC BY 4.0**. The free API is for non-commercial use and is limited to fewer than 10,000 calls per day, 5,000 per hour and 600 per minute. The dashboard footer credits Open-Meteo.com (CC BY 4.0), and the API returns the attribution in `meta.source.attribution`.
- **Map tiles and map data:** © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors (ODbL). The attribution appears in the map corner and the footer. Tiles are used according to the OpenStreetMap tile usage policy (light, interactive use).
- **Location coordinates:** approximate town or city-centre coordinates (WGS84, four decimal places), compiled for this project. They are not taken from an official gazetteer.
- **Libraries:** Leaflet (BSD-2-Clause), Leaflet.markercluster (MIT), Chart.js (MIT), FastAPI (MIT), Pandas (BSD-3-Clause), HTTPX (BSD-3-Clause), Uvicorn (BSD-3-Clause).

---

## 14. Limitations

- **Model data, not station measurements.** Open-Meteo's "current" values are weather-model data for the current 15-minute interval at the nearest model grid point. They can differ from a local weather station, especially in mountains and on islands; `model_elevation_m` shows the elevation the model used.
- **Current conditions only.** There is no forecast and no history; each refresh replaces the previous data.
- **Depends on external services.** Open-Meteo (data), jsDelivr (JavaScript libraries) and OpenStreetMap (tiles) must be reachable. There is no offline mode, and the free Open-Meteo API has no availability guarantee.
- **Free API limits.** Each location in a batched request counts towards the daily limit. With 30 locations, two APIs and a 30-minute cache, the maximum is about 2,880 calls per day (below the 10,000 limit), but forced refreshes and very frequent restarts add to this.
- **One backend process.** The in-memory cache and refresh lock assume a single Uvicorn worker; running several workers would duplicate Open-Meteo calls.
- **Local deployment only.** No HTTPS, no authentication and no user accounts. The API is read-only.
- **Simple location validation.** The "inside Portugal" check is a rectangular bounding box. It rejects clearly wrong coordinates (for example Madrid) but would accept a point in the sea or near the Spanish border.
- **Times.** All times are displayed in Lisbon time, including for the Azores (one hour behind).
- **Test rows in the CSV.** Five rows are deliberately invalid for demonstration; they are rejected and reported, never shown.
- **Browser support.** Requires a recent browser (ES modules, `fetch`, CSS Grid and `:has()`). Older browsers are not supported.

---

## 15. Requirements checklist

| Requirement from the assignment | Status | Implementation |
|---|---|---|
| Docker Compose with two containers | ✅ | `docker-compose.yml`: `frontend`, `backend` |
| Python backend with FastAPI | ✅ | `backend/main.py`, `backend/app/api.py` |
| Pandas (or Polars) for data processing | ✅ | `csv_loader.py` (cleaning), `data_service.py` (statistics) |
| Real CSV dataset with latitude/longitude | ✅ | `backend/data/locations.csv` (30 valid locations) |
| Free public API without complex registration | ✅ | Open-Meteo Forecast and Air Quality (no key) |
| Simple JSON file caching in a volume | ✅ | `weather_cache.json` on the `weather_cache` volume |
| Cleaning of invalid records and missing values | ✅ | CSV pipeline, value plausibility checks, `data_quality` |
| JSON exposed on a REST endpoint (`GET /api/data`) | ✅ | `backend/app/api.py` |
| At least one filter parameter | ✅ | `category` (also `district`, `min_temp`, `max_temp`, `refresh`) |
| CORS configured in FastAPI | ✅ | Explicit origin list, GET only, can be disabled |
| HTML5/CSS3/JS frontend | ✅ | `index.html`, `css/style.css`, `js/script.js` |
| API consumed with `fetch()` | ✅ | Relative `/api/...` URLs |
| Leaflet map with markers and informative popups | ✅ | `script.js` (map section) |
| Dynamic filtering of the visible markers | ✅ | Category filter (new request) and search (in the browser) |
| Frontend served by Nginx | ✅ | `frontend/Dockerfile`, `frontend/nginx.conf` |
| Optional: statistical chart | ✅ | Chart.js temperature and humidity charts |
| Optional: marker clustering | ✅ | Leaflet.markercluster |
| Optional: Nginx reverse proxy | ✅ | `location /api/` in `nginx.conf` |

---

## 16. Testing checklist

Run these after `docker compose up --build -d`. The commands are written for macOS/Linux; on Windows use `curl.exe` and replace `/dev/null` with `NUL`.

Commands that start with `docker compose exec backend python ...` run Python **inside** the backend container, so they work on any computer. When they use `http://frontend/...`, the request goes from the backend container through Nginx, which also tests the reverse proxy.

| # | What to check | Command | Expected result | ☐ |
|---|---|---|---|---|
| 1 | Two containers running and healthy | `docker compose ps` | `backend` and `frontend` both `Up … (healthy)`; only frontend shows `0.0.0.0:8080->80/tcp` | ☐ |
| 2 | Volume and network exist | `docker volume ls` and `docker network ls` | `weather-dashboard_weather_cache` and `weather-dashboard_app_net` | ☐ |
| 3 | CSV cleaning | `docker compose logs backend` | `35 rows read, 30 valid, 5 rejected` and five `rejected` warnings | ☐ |
| 4 | Backend health (through Nginx) | `curl -s http://localhost:8080/api/health` | JSON with `"status":"ok"` and `"locations_loaded":30` | ☐ |
| 5 | Backend not published | `curl -s -m 5 http://localhost:8000/api/health` | Connection refused / no response | ☐ |
| 6 | Real data returned | `curl -s http://localhost:8080/api/data` | JSON with `"count":30` and plausible temperatures for today | ☐ |
| 7 | Category filter | `docker compose exec backend python -c "import json,urllib.request as u; [print(c, json.load(u.urlopen('http://frontend/api/data?category='+c))['meta']['count']) for c in ['coastal','inland','urban','mountain','island']]"` | `coastal 9`, `inland 8`, `urban 6`, `mountain 3`, `island 4` | ☐ |
| 8 | Invalid filter rejected | `curl -s -w " %{http_code}\n" "http://localhost:8080/api/data?category=desert"` | Error message, then `422` | ☐ |
| 9 | Categories endpoint | `curl -s http://localhost:8080/api/categories` | Five categories with counts 6/9/8/3/4 | ☐ |
| 10 | Cache hit | `curl -s -D - -o /dev/null http://localhost:8080/api/data` (run twice) | Second run shows `x-cache: HIT` | ☐ |
| 11 | Cache file written | `docker compose exec backend ls -l /app/cache` | `weather_cache.json` present | ☐ |
| 12 | Forced refresh | `curl -s "http://localhost:8080/api/data?refresh=true" \| grep -o '"refresh":{[^}]*}'` (wait > 60 s after the last fetch) | `"performed":true` | ☐ |
| 13 | Cache survives restart | `docker compose down` → `docker compose up -d` → wait until healthy → `curl -s http://localhost:8080/api/health` | `"available":true` and the same `fetched_at` as before | ☐ |
| 14 | Frontend served | `curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8080/` | `200` | ☐ |
| 15 | Nginx health and headers | `curl -s http://localhost:8080/nginx-health` and `curl -s -D - -o /dev/null http://localhost:8080/` | `ok`; headers include `Content-Security-Policy` and `X-Content-Type-Options: nosniff` | ☐ |
| 16 | Proxy keeps query strings | `curl -s "http://localhost:8080/api/data?category=inland&category=mountain&min_temp=-50" \| grep -o '"filters":{[^}]*}'` | `"category":["inland","mountain"]` and `"min_temp":-50.0` | ☐ |
| 17 | Proxy error handling | `docker compose stop backend` → `curl -s -w " %{http_code}\n" http://localhost:8080/api/health` → `docker compose start backend` | JSON `detail` message and `502` | ☐ |
| 18 | Only GET allowed | `curl -s -o /dev/null -w "%{http_code}\n" -X POST http://localhost:8080/api/data` | `403` | ☐ |
| 19 | Dashboard in the browser | Open `http://localhost:8080` | Markers on the map, 30 locations in the list, summary cards and two charts filled, "Backend online" | ☐ |
| 20 | Filtering in the browser | Click **Coastal**, then a location in the list | Map, list (9), cards and charts update; the map centres on the location and opens its popup | ☐ |
| 21 | Refresh button | Click **Refresh** | Message "Weather data refreshed from Open-Meteo." or a note explaining why it was skipped | ☐ |
| 22 | Error state in the browser | `docker compose stop backend`, click **Refresh**, then `docker compose start backend` | "Backend offline" and a red banner; within about a minute after restarting, the status returns to "Backend online" and the banner disappears | ☐ |
| 23 | Mobile layout | Browser developer tools → device toolbar (for example 390 px wide) | Single column, map first, no horizontal scrolling | ☐ |

---

## 17. Verification status

**Checked during development** (in a Linux development environment where Open-Meteo and Docker Hub could not be reached, so a local mock server that returns Open-Meteo's response format was used):

- Backend on Python 3.12 with the pinned requirements: an automated suite of 36 checks covering CSV cleaning, all endpoints, every category filter, empty results, validation errors (422), cache reuse, expiry, reload after restart, forced refresh and its 60-second limit, Open-Meteo failures (HTTP 500, HTTP 429, invalid JSON, corrupted response, air quality only) with and without cache, and recovery from a corrupted cache file. All 36 passed.
- The real `nginx.conf` run in Nginx 1.24 against the backend (only the upstream address, the DNS resolver line and the static-files path were changed for that environment): static files, gzip, security headers, query-string forwarding, FastAPI errors passed through, JSON 502 when the backend is down, POST refused, `/api/docs` reachable.
- The dashboard in headless Chromium through that Nginx, at desktop, tablet and mobile sizes: summary values match the API, no duplicate markers after refreshes, filter updates all components, popups show the API values, error and recovery states, no JavaScript errors and no Content-Security-Policy violations. The JavaScript libraries were loaded from local copies and checked against the same integrity hashes.
- `docker compose config` validates the Compose file; Python 3.12 packages exist for both x86-64 and ARM64 (Apple Silicon).

**Not yet verified** (to be done with the [testing checklist](#16-testing-checklist)):

- Building and running the images with `docker compose up --build`.
- Requests to the real Open-Meteo APIs (response format, coordinate order, plausible values).
- Loading the libraries from the jsDelivr CDN and the tiles from OpenStreetMap in a real browser.
- Behaviour on real mobile devices.

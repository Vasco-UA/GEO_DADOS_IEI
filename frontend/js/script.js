/* ==========================================================================
   Weather & Environment Dashboard – Portugal · frontend logic
   --------------------------------------------------------------------------
   Talks to the FastAPI backend through relative URLs (/api/...), so it works
   unchanged behind the Nginx reverse proxy. Leaflet (L), Leaflet.markercluster
   and Chart.js are loaded as globals by index.html before this module.

   Sections
     1. Configuration & constants      7. Location list
     2. Application state              8. Summary cards
     3. DOM references                 9. Details panel
     4. Utilities & formatting        10. Charts
     5. API layer                     11. Header, status, alerts, toast
     6. Map (markers, popups, legend) 12. Data loading & events · init
   ========================================================================== */

// --------------------------------------------------------------------------
// 1. Configuration & constants
// --------------------------------------------------------------------------
const CONFIG = Object.freeze({
  API_BASE: "/api",
  REQUEST_TIMEOUT_MS: 25_000, // the backend may retry Open-Meteo before answering
  HEALTH_TIMEOUT_MS: 8_000,
  HEALTH_INTERVAL_MS: 60_000,
  AUTO_RELOAD_MS: 10 * 60_000, // silent reload; the backend cache decides if Open-Meteo is called
  CLOCK_TICK_MS: 30_000,
  TOAST_MS: 4_500,
  SEARCH_DEBOUNCE_MS: 180,
  LOCALE: "en-GB",
  TIME_ZONE: "Europe/Lisbon",
  SELECT_ZOOM: 10,
});

const MAP_REGIONS = Object.freeze({
  mainland: [[36.9, -9.6], [42.2, -6.1]],
  madeira: [[32.55, -17.35], [33.15, -16.2]],
  azores: [[36.85, -31.4], [39.8, -24.9]],
  all: [[32.4, -31.4], [42.2, -6.1]],
});

// Categorical colours in a fixed order (urban, coastal, inland, mountain, island).
// Same values as the --cat-* CSS variables. The two-letter code is a second
// encoding, so a category is never identified by colour alone.
const CATEGORY_META = Object.freeze({
  urban: { label: "Urban", code: "UR", color: "#338ced" },
  coastal: { label: "Coastal", code: "CO", color: "#e76624" },
  inland: { label: "Inland", code: "IN", color: "#00a888" },
  mountain: { label: "Mountain", code: "MT", color: "#d28e05" },
  island: { label: "Island", code: "IS", color: "#e24d8b" },
});
const UNKNOWN_CATEGORY = Object.freeze({ label: "Other", code: "–", color: "#64748b" });

// Diverging temperature scale: blue (cold) → neutral grey → red (warm).
const TEMPERATURE_SCALE = Object.freeze([
  { max: 0, color: "#1757ac", label: "< 0°" },
  { max: 8, color: "#2370cd", label: "0–8°" },
  { max: 14, color: "#6aabf1", label: "8–14°" },
  { max: 18, color: "#9aa3af", label: "14–18°" },
  { max: 24, color: "#f08a8b", label: "18–24°" },
  { max: 30, color: "#eb6263", label: "24–30°" },
  { max: Infinity, color: "#c42f30", label: "> 30°" },
]);
const NO_DATA_COLOR = "#4b5567";
const HUMIDITY_COLOR = "#338ced";

const AQI_STATUS = Object.freeze({
  Good: "good",
  Fair: "good",
  Moderate: "warning",
  Poor: "serious",
  "Very poor": "critical",
  "Extremely poor": "critical",
});

const FIELD_LABELS = Object.freeze({
  observed_at: "observation time",
  temperature_c: "temperature",
  apparent_temperature_c: "feels-like temperature",
  relative_humidity_pct: "humidity",
  precipitation_mm: "precipitation",
  wind_speed_kmh: "wind speed",
  weather_code: "weather condition",
  air_quality: "air quality",
});

const PREFERS_REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// --------------------------------------------------------------------------
// 2. Application state (single source of truth for the UI)
// --------------------------------------------------------------------------
const state = {
  category: "all", // server-side filter (?category=)
  colorMode: "temperature", // marker colouring
  search: "", // client-side text filter
  sort: "name",
  records: [], // `data` array of the last successful /api/data response
  meta: null, // `meta` object of the last successful response
  selectedId: null,
  isLoading: false,
  requestController: null, // AbortController of the in-flight /api/data request
  connection: "connecting",
};

// Leaflet & Chart.js objects live here, not in global variables.
const view = {
  map: null,
  tileLayer: null,
  cluster: null,
  markers: new Map(), // location id -> L.Marker (lets us update instead of duplicating)
  charts: { temperature: null, humidity: null },
  toastTimer: null,
};

// --------------------------------------------------------------------------
// 3. DOM references
// --------------------------------------------------------------------------
const dom = {};

/** Find an element by id and fail loudly if the HTML and JS ever drift apart. */
function byId(id) {
  const element = document.getElementById(id);
  if (!element) throw new Error(`Missing element #${id} in index.html`);
  return element;
}

function cacheDom() {
  Object.assign(dom, {
    lastUpdate: byId("last-update"),
    lastUpdateRelative: byId("last-update-relative"),
    connection: byId("connection-status"),
    connectionText: byId("connection-text"),
    refreshButton: byId("refresh-button"),
    errorBanner: byId("error-banner"),
    errorMessage: byId("error-message"),
    errorRetry: byId("error-retry"),
    noticeRegion: byId("notice-region"),
    summary: byId("summary"),
    statLocations: byId("stat-locations"),
    statLocationsHint: byId("stat-locations-hint"),
    statTemp: byId("stat-temp"),
    statTempHint: byId("stat-temp-hint"),
    statHumidity: byId("stat-humidity"),
    statHumidityHint: byId("stat-humidity-hint"),
    statWind: byId("stat-wind"),
    statWindHint: byId("stat-wind-hint"),
    categoryFilters: byId("category-filters"),
    searchInput: byId("search-input"),
    sortSelect: byId("sort-select"),
    listCount: byId("list-count"),
    locationList: byId("location-list"),
    listEmpty: byId("list-empty"),
    map: byId("map"),
    mapLegend: byId("map-legend"),
    mapLoading: byId("map-loading"),
    mapEmpty: byId("map-empty"),
    mapStyleToggle: byId("map-style-toggle"),
    detailsContent: byId("details-content"),
    detailsClear: byId("details-clear"),
    temperatureCanvas: byId("temperature-chart"),
    temperatureWrap: byId("temperature-chart-wrap"),
    temperatureEmpty: byId("temperature-chart-empty"),
    humidityCanvas: byId("humidity-chart"),
    humidityWrap: byId("humidity-chart-wrap"),
    humidityEmpty: byId("humidity-chart-empty"),
    footerCache: byId("footer-cache"),
    toast: byId("toast"),
  });
  dom.regionButtons = document.querySelectorAll(".map-toolbar__btn[data-region]");
  dom.colorModeInputs = document.querySelectorAll('input[name="color-mode"]');
}

// --------------------------------------------------------------------------
// 4. Utilities & formatting
// --------------------------------------------------------------------------
const HTML_ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

/** Escape text before inserting it into HTML (protects popups/lists from XSS). */
function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => HTML_ESCAPES[ch]);
}

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);

function formatNumber(value, digits = 1) {
  if (!isNumber(value)) return "n/a";
  return value.toLocaleString(CONFIG.LOCALE, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** Number + unit, or "n/a" when the value is missing. */
function withUnit(value, digits, unit) {
  return isNumber(value) ? `${formatNumber(value, digits)}${unit}` : "n/a";
}

const timeFormatter = new Intl.DateTimeFormat(CONFIG.LOCALE, {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: CONFIG.TIME_ZONE,
});
const dateTimeFormatter = new Intl.DateTimeFormat(CONFIG.LOCALE, {
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: CONFIG.TIME_ZONE,
});

function parseDate(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatClock(iso) {
  const date = parseDate(iso);
  return date ? timeFormatter.format(date) : "—";
}

function formatDateTime(iso) {
  const date = parseDate(iso);
  return date ? `${dateTimeFormatter.format(date)} (Lisbon time)` : "n/a";
}

function formatRelative(iso) {
  const date = parseDate(iso);
  if (!date) return "";
  const seconds = Math.round((Date.now() - date.getTime()) / 1000);
  if (seconds < 45) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.round(hours / 24)} d ago`;
}

function cardinalDirection(degrees) {
  if (!isNumber(degrees)) return "";
  const points = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
  return points[Math.round(degrees / 22.5) % 16];
}

const mean = (values) => (values.length ? values.reduce((sum, v) => sum + v, 0) / values.length : null);

/** Lower-case and strip accents so "evora" finds "Évora". */
function normalizeText(text) {
  return String(text ?? "").normalize("NFD").replace(/\p{Diacritic}/gu, "").toLocaleLowerCase(CONFIG.LOCALE);
}

function debounce(fn, waitMs) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), waitMs);
  };
}

function categoryMeta(category) {
  return CATEGORY_META[category] ?? UNKNOWN_CATEGORY;
}

function temperatureColor(temperature) {
  if (!isNumber(temperature)) return NO_DATA_COLOR;
  return TEMPERATURE_SCALE.find((step) => temperature < step.max).color;
}

/** Choose dark or white text, whichever contrasts more with the background. */
function readableTextColor(hex) {
  const channel = (i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const luminance = 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
  const contrastWithWhite = 1.05 / (luminance + 0.05);
  const contrastWithDark = (luminance + 0.05) / 0.0105; // #0a1020 ≈ 0.0055 luminance
  return contrastWithDark > contrastWithWhite ? "#0a1020" : "#ffffff";
}

function getTemperature(record) {
  return record.weather?.temperature_c ?? null;
}

// Weather icons (inline SVG, 24×24, stroke-based).
const CLOUD_TOP = '<path d="M4 14.9A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 2.5 8.2"/>';
const ICON_SHAPES = {
  clear: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  "clear-night": '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
  "partly-cloudy": '<path d="M12 2v2M4.9 4.9l1.4 1.4M20 12h2M19.1 4.9l-1.4 1.4M15.9 12.7A4 4 0 0 0 8.1 9.4"/><path d="M13 22H7a5 5 0 1 1 4.9-6H13a3 3 0 0 1 0 6z"/>',
  "partly-cloudy-night": '<path d="M13 16a3 3 0 1 1 0 6H7a5 5 0 1 1 4.9-6z"/><path d="M10.1 9A6 6 0 0 1 16 4a4.2 4.2 0 0 0 6 6 6 6 0 0 1-3 5.2"/>',
  cloudy: '<path d="M17.5 19H8a6 6 0 1 1 5.7-8h3.8a4 4 0 0 1 0 8z"/>',
  fog: `${CLOUD_TOP}<path d="M16 17H7M17 21H9"/>`,
  drizzle: `${CLOUD_TOP}<path d="M8 19v1M8 14v1M16 19v1M16 14v1M12 21v1M12 16v1"/>`,
  rain: `${CLOUD_TOP}<path d="M16 14v6M8 14v6M12 16v6"/>`,
  showers: `${CLOUD_TOP}<path d="M16 14l-1 5M8 14l-1 5M12 16l-1 5"/>`,
  snow: `${CLOUD_TOP}<path d="M8 15h.01M8 19h.01M12 17h.01M12 21h.01M16 15h.01M16 19h.01"/>`,
  thunderstorm: '<path d="M6 16.3A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 .5 9"/><path d="M13 12l-3 5h4l-3 5"/>',
  unknown: '<path d="M17.5 19H8a6 6 0 1 1 5.7-8h3.8a4 4 0 0 1 0 8z"/><path d="M11 13.5a1.5 1.5 0 1 1 2 1.4c-.6.2-1 .6-1 1.1M12 17.5h.01"/>',
};

function weatherIconKey(weather) {
  const key = weather?.weather_icon ?? "unknown";
  const night = weather?.is_day === false;
  if (key === "clear") return night ? "clear-night" : "clear";
  if (key === "mostly-clear" || key === "partly-cloudy") return night ? "partly-cloudy-night" : "partly-cloudy";
  return ICON_SHAPES[key] ? key : "unknown";
}

function weatherIconSvg(weather, extraClass = "") {
  const key = weatherIconKey(weather);
  return `<svg class="wx-icon wx-icon--${key} ${extraClass}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">${ICON_SHAPES[key]}</svg>`;
}

// --------------------------------------------------------------------------
// 5. API layer
// --------------------------------------------------------------------------
class ApiError extends Error {
  /** @param {string} message  @param {number} status 0 = network/timeout */
  constructor(message, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** Extract a readable message from FastAPI's {"detail": ...} error bodies. */
function extractDetail(body) {
  if (!body) return null;
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) {
    return body.detail.map((item) => item?.msg ?? JSON.stringify(item)).join("; ");
  }
  return null;
}

/** Combine the caller's abort signal with a timeout signal. */
function combineSignals(signals) {
  if (typeof AbortSignal.any === "function") return AbortSignal.any(signals);
  const controller = new AbortController();
  for (const signal of signals) {
    if (signal.aborted) {
      controller.abort(signal.reason);
      break;
    }
    signal.addEventListener("abort", () => controller.abort(signal.reason), { once: true });
  }
  return controller.signal;
}

/**
 * GET a JSON resource from the backend.
 * Throws ApiError for HTTP errors, timeouts, network failures and invalid JSON.
 * Re-throws the original AbortError when the caller cancelled the request.
 */
async function fetchJson(url, { signal, timeoutMs = CONFIG.REQUEST_TIMEOUT_MS } = {}) {
  const timeoutController = new AbortController();
  const timer = setTimeout(() => timeoutController.abort(), timeoutMs);
  const signals = signal ? [signal, timeoutController.signal] : [timeoutController.signal];

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: combineSignals(signals),
    });

    const text = await response.text();
    let body = null;
    if (text) {
      try {
        body = JSON.parse(text);
      } catch {
        body = null;
      }
    }

    if (!response.ok) {
      const detail = extractDetail(body);
      const fallback = response.status === 502 || response.status === 504
        ? "The backend is not reachable through the proxy."
        : `Request failed (HTTP ${response.status}).`;
      throw new ApiError(detail ?? fallback, response.status);
    }
    if (body === null) throw new ApiError("The server returned an invalid response.", response.status);
    return body;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (timeoutController.signal.aborted) throw new ApiError("The server took too long to respond.", 0);
    if (signal?.aborted) throw error; // cancelled by a newer request: handled by the caller
    throw new ApiError("Cannot reach the backend. Check that the API is running.", 0);
  } finally {
    clearTimeout(timer);
  }
}

function buildDataUrl({ category, refresh }) {
  const params = new URLSearchParams();
  if (category && category !== "all") params.set("category", category);
  if (refresh) params.set("refresh", "true");
  const query = params.toString();
  return `${CONFIG.API_BASE}/data${query ? `?${query}` : ""}`;
}

/** Make sure the response has the shape produced by the backend's DataResponse model. */
function assertDataResponse(payload) {
  const ok = payload
    && Array.isArray(payload.data)
    && payload.meta
    && typeof payload.meta === "object"
    && payload.meta.cache
    && payload.data.every((r) => r && typeof r.id === "string" && isNumber(r.latitude) && isNumber(r.longitude));
  if (!ok) throw new ApiError("Unexpected response format from /api/data.", 200);
  return payload;
}

// --------------------------------------------------------------------------
// 6. Map: initialisation, markers, popups, legend
// --------------------------------------------------------------------------
function initMap() {
  if (!window.L) {
    showPersistentNotice("The map library could not be loaded. Check your internet connection and reload the page.");
    return;
  }

  view.map = L.map(dom.map, {
    zoomControl: true,
    minZoom: 4,
    maxZoom: 15,
    worldCopyJump: false,
    zoomAnimation: !PREFERS_REDUCED_MOTION,
    fadeAnimation: !PREFERS_REDUCED_MOTION,
    markerZoomAnimation: !PREFERS_REDUCED_MOTION,
  });
  view.map.fitBounds(MAP_REGIONS.mainland, { padding: [20, 20] });

  // Standard OpenStreetMap tiles (attribution required by the tile usage policy).
  view.tileLayer = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(view.map);

  // Clustering (optional extension). Falls back to a plain layer group.
  if (typeof L.markerClusterGroup === "function") {
    view.cluster = L.markerClusterGroup({
      showCoverageOnHover: false,
      maxClusterRadius: 30, // only group markers that would really overlap
      disableClusteringAtZoom: 9,
      spiderfyOnMaxZoom: true,
      animate: !PREFERS_REDUCED_MOTION,
      iconCreateFunction: (cluster) => L.divIcon({
        html: `<span class="cluster-icon__inner" aria-label="${cluster.getChildCount()} locations">${cluster.getChildCount()}</span>`,
        className: "cluster-icon",
        iconSize: L.point(40, 40),
      }),
    });
  } else {
    view.cluster = L.featureGroup();
  }
  view.cluster.addTo(view.map);

  // Keep Leaflet's size in sync with its container (responsive layouts, rotation).
  if ("ResizeObserver" in window) {
    new ResizeObserver(() => view.map.invalidateSize({ pan: false })).observe(dom.map);
  } else {
    window.addEventListener("resize", debounce(() => view.map.invalidateSize(), 150));
  }

  renderLegend();
}

function buildMarkerIcon(record) {
  let background;
  let text;
  if (state.colorMode === "category") {
    const meta = categoryMeta(record.category);
    background = meta.color;
    text = meta.code;
  } else {
    const temperature = getTemperature(record);
    background = temperatureColor(temperature);
    text = isNumber(temperature) ? `${Math.round(temperature)}°` : "–";
  }
  const selected = record.id === state.selectedId ? " is-selected" : "";
  return L.divIcon({
    className: "wx-marker-wrap",
    html: `<span class="wx-marker${selected}" style="--marker-bg:${background};--marker-fg:${readableTextColor(background)}">${escapeHtml(text)}</span>`,
    iconSize: [44, 33],
    iconAnchor: [22, 33],
    popupAnchor: [0, -30],
  });
}

function buildPopupHtml(record) {
  const w = record.weather;
  const meta = categoryMeta(record.category);
  const temperature = isNumber(w?.temperature_c)
    ? `${formatNumber(w.temperature_c, 1)}<span class="popup__unit">°C</span>`
    : '<span class="popup__unit">No data</span>';

  return `
    <article class="popup">
      <header class="popup__header">
        <h3 class="popup__title">${escapeHtml(record.name)}</h3>
        <span class="tag"><span class="tag__dot" style="background:${meta.color}"></span>${escapeHtml(meta.label)}</span>
      </header>
      <p class="popup__district">${escapeHtml(record.district)}</p>
      <div class="popup__main">
        ${weatherIconSvg(w)}
        <div>
          <div class="popup__temp">${temperature}</div>
          <div class="popup__desc">${escapeHtml(w?.weather_description ?? "Weather unavailable")}</div>
        </div>
      </div>
      <dl class="popup__grid">
        <div><dt>Humidity</dt><dd>${withUnit(w?.relative_humidity_pct, 0, "%")}</dd></div>
        <div><dt>Wind</dt><dd>${withUnit(w?.wind_speed_kmh, 1, " km/h")}</dd></div>
        <div><dt>Precipitation</dt><dd>${withUnit(w?.precipitation_mm, 1, " mm")}</dd></div>
        <div><dt>Feels like</dt><dd>${withUnit(w?.apparent_temperature_c, 1, "°C")}</dd></div>
      </dl>
      <p class="popup__time">Data time: ${escapeHtml(formatDateTime(w?.observed_at))}</p>
    </article>`;
}

function createMarker(record) {
  const marker = L.marker([record.latitude, record.longitude], {
    icon: buildMarkerIcon(record),
    title: record.name,
    alt: `${record.name}: ${isNumber(getTemperature(record)) ? `${formatNumber(getTemperature(record), 1)} °C` : "no data"}`,
    keyboard: true,
    riseOnHover: true,
  });
  marker.bindPopup(buildPopupHtml(record), {
    className: "weather-popup",
    minWidth: 230,
    maxWidth: 280,
    autoPanPaddingTopLeft: [50, 70], // keep the popup clear of the map toolbar
    autoPanPaddingBottomRight: [40, 40],
  });
  // Only the id is captured, so the handler never uses stale data.
  marker.on("click", () => selectLocation(record.id, { fromMap: true }));
  return marker;
}

/**
 * Synchronise markers with `records`:
 *   - remove markers whose location is no longer visible,
 *   - update existing markers in place (icon + popup),
 *   - create markers only for new locations (never duplicates).
 */
function renderMarkers(records) {
  if (!view.map) return;
  const visibleIds = new Set(records.map((r) => r.id));

  const toRemove = [];
  for (const [id, marker] of view.markers) {
    if (!visibleIds.has(id)) {
      toRemove.push(marker);
      view.markers.delete(id);
    }
  }
  if (toRemove.length) view.cluster.removeLayers ? view.cluster.removeLayers(toRemove) : toRemove.forEach((m) => view.cluster.removeLayer(m));

  const toAdd = [];
  for (const record of records) {
    const existing = view.markers.get(record.id);
    if (existing) {
      const position = existing.getLatLng();
      if (position.lat !== record.latitude || position.lng !== record.longitude) {
        view.cluster.removeLayer(existing);
        const replacement = createMarker(record);
        view.markers.set(record.id, replacement);
        toAdd.push(replacement);
      } else {
        existing.setIcon(buildMarkerIcon(record));
        existing.setPopupContent(buildPopupHtml(record));
      }
    } else {
      const marker = createMarker(record);
      view.markers.set(record.id, marker);
      toAdd.push(marker);
    }
  }
  if (toAdd.length) view.cluster.addLayers ? view.cluster.addLayers(toAdd) : toAdd.forEach((m) => view.cluster.addLayer(m));
}

function refreshMarkerIcon(id) {
  if (!id) return;
  const marker = view.markers.get(id);
  const record = findRecord(id);
  if (marker && record) marker.setIcon(buildMarkerIcon(record));
}

/** Fit the map to the visible records; prefer the mainland when it is present. */
function fitToRecords(records) {
  if (!view.map || records.length === 0) return;
  const mainland = records.filter((r) => r.longitude > -10.5);
  const target = mainland.length ? mainland : records;
  const bounds = L.latLngBounds(target.map((r) => [r.latitude, r.longitude]));
  view.map.fitBounds(bounds.pad(0.12), { maxZoom: 9, animate: !PREFERS_REDUCED_MOTION });
}

function showRegion(region) {
  if (!view.map || !MAP_REGIONS[region]) return;
  view.map.fitBounds(MAP_REGIONS[region], { padding: [24, 24], animate: !PREFERS_REDUCED_MOTION });
}

/** Zoom/pan so the marker is visible (outside any cluster) and open its popup. */
function focusMarker(id) {
  const marker = view.markers.get(id);
  if (!view.map || !marker) return;
  const open = () => {
    // Centre the map ~110 px above the marker, so the popup (which opens upwards) has room.
    const zoom = Math.max(view.map.getZoom(), CONFIG.SELECT_ZOOM);
    const markerPoint = view.map.project(marker.getLatLng(), zoom);
    const center = view.map.unproject(markerPoint.subtract([0, 110]), zoom);
    view.map.setView(center, zoom, { animate: !PREFERS_REDUCED_MOTION });
    marker.openPopup();
  };
  if (typeof view.cluster.zoomToShowLayer === "function") {
    view.cluster.zoomToShowLayer(marker, open);
  } else {
    open();
  }
}

function renderLegend() {
  if (state.colorMode === "category") {
    const items = Object.values(CATEGORY_META).map((meta) => `
      <li class="map-legend__item">
        <span class="map-legend__code" style="background:${meta.color};color:${readableTextColor(meta.color)}">${meta.code}</span>${meta.label}
      </li>`).join("");
    dom.mapLegend.innerHTML = `<p class="map-legend__title">Category</p><ul class="map-legend__items">${items}</ul>`;
  } else {
    const items = TEMPERATURE_SCALE.map((step) => `
      <li class="map-legend__item"><span class="map-legend__swatch" style="background:${step.color}"></span>${step.label}</li>`).join("");
    dom.mapLegend.innerHTML = `<p class="map-legend__title">Temperature (°C)</p><ul class="map-legend__items">${items}</ul>`;
  }
}

// --------------------------------------------------------------------------
// 7. Location list
// --------------------------------------------------------------------------
const SORTERS = {
  name: (a, b) => a.name.localeCompare(b.name, "pt"),
  "temp-desc": byNumber((r) => r.weather?.temperature_c, -1),
  "temp-asc": byNumber((r) => r.weather?.temperature_c, 1),
  "humidity-desc": byNumber((r) => r.weather?.relative_humidity_pct, -1),
  "wind-desc": byNumber((r) => r.weather?.wind_speed_kmh, -1),
};

/** Numeric comparator; records without a value always go last. */
function byNumber(getter, direction) {
  return (a, b) => {
    const va = getter(a);
    const vb = getter(b);
    if (!isNumber(va) && !isNumber(vb)) return a.name.localeCompare(b.name, "pt");
    if (!isNumber(va)) return 1;
    if (!isNumber(vb)) return -1;
    return (va - vb) * direction || a.name.localeCompare(b.name, "pt");
  };
}

function renderList(records) {
  dom.listCount.textContent = String(records.length);
  dom.listEmpty.hidden = records.length > 0 || state.isLoading;
  // The message depends on the current state, so it never stays stale after a recovery.
  dom.listEmpty.textContent = state.meta === null
    ? "Weather data could not be loaded."
    : "No locations match the current filters.";
  dom.locationList.setAttribute("aria-busy", String(state.isLoading));

  dom.locationList.innerHTML = records.map((record) => {
    const w = record.weather;
    const meta = categoryMeta(record.category);
    const temperature = getTemperature(record);
    const accent = state.colorMode === "category" ? meta.color : temperatureColor(temperature);
    const selected = record.id === state.selectedId;
    const tempHtml = isNumber(temperature)
      ? `<span class="location-item__temp">${formatNumber(temperature, 1)}°</span>`
      : '<span class="location-item__temp location-item__temp--missing">n/a</span>';

    return `
      <li>
        <button type="button" class="location-item" data-id="${escapeHtml(record.id)}"
                aria-pressed="${selected}" style="--item-accent:${accent}">
          <span class="location-item__icon">${weatherIconSvg(w)}</span>
          <span class="location-item__body">
            <span class="location-item__name">${escapeHtml(record.name)}</span>
            <span class="location-item__meta">
              <span class="tag"><span class="tag__dot" style="background:${meta.color}"></span>${escapeHtml(meta.label)}</span>
              <span aria-hidden="true">·</span>
              <span class="location-item__condition">${escapeHtml(w?.weather_description ?? "No weather data")}</span>
            </span>
          </span>
          ${tempHtml}
        </button>
      </li>`;
  }).join("");
}

function highlightListItem(id) {
  for (const button of dom.locationList.querySelectorAll(".location-item")) {
    const active = button.dataset.id === id;
    button.setAttribute("aria-pressed", String(active));
    if (active) button.scrollIntoView({ block: "nearest", behavior: PREFERS_REDUCED_MOTION ? "auto" : "smooth" });
  }
}

// --------------------------------------------------------------------------
// 8. Summary cards (computed from the API response)
// --------------------------------------------------------------------------
function renderSummary(records) {
  dom.summary.classList.toggle("is-loading", state.meta === null && state.isLoading);

  const temperatures = records.map(getTemperature).filter(isNumber);
  const humidities = records.map((r) => r.weather?.relative_humidity_pct).filter(isNumber);
  const windy = records.filter((r) => isNumber(r.weather?.wind_speed_kmh));

  // Monitored locations
  dom.statLocations.textContent = state.meta ? String(records.length) : "—";
  if (state.meta) {
    const scope = state.search ? "match your search" : state.category === "all" ? "in the dataset" : `${categoryMeta(state.category).label.toLowerCase()} locations`;
    dom.statLocationsHint.textContent = state.category === "all" && !state.search
      ? `${state.meta.total_locations} ${scope}`
      : `${scope} · ${state.meta.total_locations} in total`;
  } else {
    dom.statLocationsHint.textContent = " ";
  }

  // Average temperature
  if (temperatures.length) {
    dom.statTemp.innerHTML = `${formatNumber(mean(temperatures), 1)}<span class="stat-card__unit">°C</span>`;
    dom.statTempHint.textContent = `Min ${formatNumber(Math.min(...temperatures), 1)}° · Max ${formatNumber(Math.max(...temperatures), 1)}°`;
  } else {
    dom.statTemp.textContent = "—";
    dom.statTempHint.textContent = state.meta ? "No temperature data" : " ";
  }

  // Average humidity
  if (humidities.length) {
    dom.statHumidity.innerHTML = `${formatNumber(mean(humidities), 0)}<span class="stat-card__unit">%</span>`;
    dom.statHumidityHint.textContent = `${humidities.length} of ${records.length} locations with data`;
  } else {
    dom.statHumidity.textContent = "—";
    dom.statHumidityHint.textContent = state.meta ? "No humidity data" : " ";
  }

  // Maximum wind speed (+ where it was measured)
  if (windy.length) {
    const windiest = windy.reduce((best, r) => (r.weather.wind_speed_kmh > best.weather.wind_speed_kmh ? r : best));
    dom.statWind.innerHTML = `${formatNumber(windiest.weather.wind_speed_kmh, 1)}<span class="stat-card__unit">km/h</span>`;
    dom.statWindHint.textContent = `at ${windiest.name}`;
  } else {
    dom.statWind.textContent = "—";
    dom.statWindHint.textContent = state.meta ? "No wind data" : " ";
  }
}

// --------------------------------------------------------------------------
// 9. Details panel
// --------------------------------------------------------------------------
function metric(label, valueHtml) {
  return `<div class="metric"><dt>${label}</dt><dd>${valueHtml}</dd></div>`;
}

function valueWithUnit(value, digits, unit) {
  return isNumber(value) ? `${formatNumber(value, digits)}<span class="metric__unit">${unit}</span>` : "n/a";
}

function renderDetails(record) {
  dom.detailsClear.hidden = !record;

  if (!record) {
    dom.detailsContent.innerHTML = `
      <div class="details__placeholder">
        <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>
        <p>Select a marker on the map or a location in the list to see its detailed conditions.</p>
      </div>`;
    return;
  }

  const w = record.weather;
  const aq = record.air_quality;
  const meta = categoryMeta(record.category);
  const windDirection = isNumber(w?.wind_direction_deg)
    ? `<svg class="wind-arrow" viewBox="0 0 24 24" style="transform:rotate(${w.wind_direction_deg + 180}deg)" aria-hidden="true" focusable="false"><path d="M12 19V5M6 11l6-6 6 6"/></svg>${cardinalDirection(w.wind_direction_deg)} <span class="metric__unit">${Math.round(w.wind_direction_deg)}°</span>`
    : "n/a";

  const aqiStatus = AQI_STATUS[aq?.aqi_level];
  const aqiHtml = isNumber(aq?.european_aqi)
    ? `${formatNumber(aq.european_aqi, 0)} ${aqiStatus ? `<span class="aqi-badge aqi-badge--${aqiStatus}">${escapeHtml(aq.aqi_level)}</span>` : ""}`
    : "n/a";

  const missing = record.data_quality?.missing_fields ?? [];
  const qualityHtml = missing.length
    ? `<p class="detail__quality">Not provided by Open-Meteo: ${missing.map((f) => escapeHtml(FIELD_LABELS[f] ?? f)).join(", ")}.</p>`
    : "";

  dom.detailsContent.innerHTML = `
    <article class="detail">
      <h3 class="detail__name">${escapeHtml(record.name)}</h3>
      <p class="detail__subline">
        <span class="tag"><span class="tag__dot" style="background:${meta.color}"></span>${escapeHtml(meta.label)}</span>
        <span>${escapeHtml(record.district)}</span>
      </p>

      <div class="detail__hero">
        ${weatherIconSvg(w)}
        <div>
          <p class="detail__temp">${isNumber(w?.temperature_c) ? `${formatNumber(w.temperature_c, 1)}<span class="detail__temp-unit">°C</span>` : "n/a"}</p>
          <p class="detail__condition">${escapeHtml(w?.weather_description ?? "Weather unavailable")}</p>
          <p class="detail__feels">Feels like ${withUnit(w?.apparent_temperature_c, 1, "°C")}</p>
        </div>
      </div>

      <dl class="metric-grid">
        ${metric("Humidity", valueWithUnit(w?.relative_humidity_pct, 0, "%"))}
        ${metric("Precipitation", valueWithUnit(w?.precipitation_mm, 1, "mm"))}
        ${metric("Wind speed", valueWithUnit(w?.wind_speed_kmh, 1, "km/h"))}
        ${metric("Wind from", windDirection)}
        ${metric("Cloud cover", valueWithUnit(w?.cloud_cover_pct, 0, "%"))}
        ${metric("Pressure", valueWithUnit(w?.pressure_hpa, 0, "hPa"))}
      </dl>

      <h4 class="detail__section-title">Air quality</h4>
      <dl class="metric-grid">
        ${metric("European AQI", aqiHtml)}
        ${metric("PM2.5", valueWithUnit(aq?.pm2_5_ugm3, 1, "µg/m³"))}
        ${metric("PM10", valueWithUnit(aq?.pm10_ugm3, 1, "µg/m³"))}
        ${metric("Model elevation", valueWithUnit(w?.model_elevation_m, 0, "m"))}
      </dl>

      ${qualityHtml}

      <div class="detail__meta">
        <span><strong>Data time:</strong> ${escapeHtml(formatDateTime(w?.observed_at))}</span>
        <span><strong>Coordinates:</strong> ${record.latitude.toFixed(4)}, ${record.longitude.toFixed(4)}</span>
        <span><strong>Source:</strong> Open-Meteo</span>
      </div>

      <div class="detail__actions">
        <button type="button" class="btn btn--ghost btn--small" data-action="zoom" data-id="${escapeHtml(record.id)}">Show on map</button>
      </div>
    </article>`;
}

// --------------------------------------------------------------------------
// 10. Charts (Chart.js)
// --------------------------------------------------------------------------
function initCharts() {
  if (!window.Chart) {
    dom.temperatureWrap.hidden = true;
    dom.humidityWrap.hidden = true;
    dom.temperatureEmpty.hidden = false;
    dom.humidityEmpty.hidden = false;
    dom.temperatureEmpty.textContent = "Chart library could not be loaded.";
    dom.humidityEmpty.textContent = "Chart library could not be loaded.";
    return;
  }

  Chart.defaults.color = "#a3b2c8";
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 12;
  Chart.defaults.borderColor = "rgba(148, 163, 184, 0.12)";

  view.charts.temperature = new Chart(dom.temperatureCanvas, {
    type: "bar",
    data: { labels: [], datasets: [barDataset("Temperature")] },
    options: barOptions({ unit: "°C", digits: 1 }),
  });
  view.charts.humidity = new Chart(dom.humidityCanvas, {
    type: "bar",
    data: { labels: [], datasets: [barDataset("Relative humidity")] },
    options: barOptions({ unit: "%", digits: 0, max: 100 }),
  });
}

function barDataset(label) {
  return {
    label,
    data: [],
    backgroundColor: [],
    borderRadius: 4,
    borderSkipped: "start",
    maxBarThickness: 14,
    categoryPercentage: 0.82,
    barPercentage: 0.9,
  };
}

function barOptions({ unit, digits, max }) {
  return {
    indexAxis: "y",
    responsive: true,
    maintainAspectRatio: false,
    animation: PREFERS_REDUCED_MOTION ? false : { duration: 350 },
    layout: { padding: { right: 8 } },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: "#16223b",
        borderColor: "rgba(148, 163, 184, 0.28)",
        borderWidth: 1,
        titleColor: "#e6edf7",
        bodyColor: "#e6edf7",
        padding: 10,
        displayColors: false,
        callbacks: {
          label: (ctx) => `${formatNumber(ctx.parsed.x, digits)} ${unit}`,
          afterLabel: (ctx) => {
            const id = ctx.chart.$locationIds?.[ctx.dataIndex];
            const record = findRecord(id);
            return record ? `${categoryMeta(record.category).label} · ${record.district}` : "";
          },
        },
      },
    },
    scales: {
      x: {
        beginAtZero: true,
        max,
        grid: { color: "rgba(148, 163, 184, 0.1)" },
        border: { display: false },
        ticks: { callback: (value) => `${value}${unit === "%" ? "%" : "°"}` },
      },
      y: {
        grid: { display: false },
        border: { color: "rgba(148, 163, 184, 0.25)" },
        ticks: { autoSkip: false, color: "#c4d0e0" },
      },
    },
    onClick: (_event, elements, chart) => {
      if (!elements.length) return;
      const id = chart.$locationIds?.[elements[0].index];
      if (id) selectLocation(id);
    },
    onHover: (event, elements) => {
      const target = event.native?.target;
      if (target) target.style.cursor = elements.length ? "pointer" : "default";
    },
  };
}

/** Update one chart in place (no re-creation, so no canvas leaks). */
function updateBarChart(chart, wrap, emptyMessage, rows, colorFor) {
  const hasData = rows.length > 0;
  wrap.hidden = !hasData;
  emptyMessage.hidden = hasData;
  if (!chart) return;

  // Height grows with the number of bars so labels never overlap.
  wrap.style.height = `${Math.max(180, rows.length * 24 + 50)}px`;
  chart.$locationIds = rows.map((r) => r.id);
  chart.data.labels = rows.map((r) => r.name);
  chart.data.datasets[0].data = rows.map((r) => r.value);
  chart.data.datasets[0].backgroundColor = rows.map((r) => colorFor(r));
  chart.data.datasets[0].borderColor = rows.map((r) => (r.id === state.selectedId ? "#ffffff" : "transparent"));
  chart.data.datasets[0].borderWidth = rows.map((r) => (r.id === state.selectedId ? 2 : 0));
  chart.update();
}

function renderCharts(records) {
  const temperatureRows = records
    .filter((r) => isNumber(r.weather?.temperature_c))
    .map((r) => ({ id: r.id, name: r.name, value: r.weather.temperature_c }))
    .sort((a, b) => b.value - a.value);
  const humidityRows = records
    .filter((r) => isNumber(r.weather?.relative_humidity_pct))
    .map((r) => ({ id: r.id, name: r.name, value: r.weather.relative_humidity_pct }))
    .sort((a, b) => b.value - a.value);

  updateBarChart(view.charts.temperature, dom.temperatureWrap, dom.temperatureEmpty, temperatureRows,
    (row) => temperatureColor(row.value));
  updateBarChart(view.charts.humidity, dom.humidityWrap, dom.humidityEmpty, humidityRows,
    () => HUMIDITY_COLOR);
}

// --------------------------------------------------------------------------
// 11. Header, connection status, alerts, toast
// --------------------------------------------------------------------------
const CONNECTION_TEXT = {
  connecting: "Connecting…",
  online: "Backend online",
  stale: "Online · cached data",
  degraded: "Weather service unavailable",
  offline: "Backend offline",
};

function setConnection(status) {
  state.connection = status;
  dom.connection.dataset.state = status;
  dom.connectionText.textContent = CONNECTION_TEXT[status] ?? status;
}

function renderMeta(meta) {
  const cache = meta.cache;
  dom.lastUpdate.textContent = formatClock(cache.fetched_at);
  dom.lastUpdate.dateTime = cache.fetched_at;
  dom.lastUpdate.title = formatDateTime(cache.fetched_at);
  dom.lastUpdate.parentElement.classList.toggle("is-stale", Boolean(cache.stale));
  updateRelativeTime();

  const origin = cache.hit ? "served from cache" : "fetched from Open-Meteo";
  dom.footerCache.textContent =
    `Data ${origin} at ${formatDateTime(cache.fetched_at)} · cache valid until ${formatClock(cache.expires_at)}`
    + (cache.stale ? " · STALE (Open-Meteo unavailable)" : "");

  renderNotices(meta.warnings ?? []);
}

function updateRelativeTime() {
  const iso = state.meta?.cache?.fetched_at;
  dom.lastUpdateRelative.textContent = iso ? `· ${formatRelative(iso)}` : "";
}

function renderNotices(warnings) {
  dom.noticeRegion.innerHTML = warnings.map((text) => `
    <div class="banner banner--warning">
      <svg class="banner__icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 3l9.5 17h-19z"/><path d="M12 10v4M12 17h.01"/></svg>
      <p class="banner__text">${escapeHtml(text)}</p>
    </div>`).join("");
}

function showPersistentNotice(text) {
  dom.noticeRegion.insertAdjacentHTML("beforeend", `
    <div class="banner banner--warning">
      <svg class="banner__icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 3l9.5 17h-19z"/><path d="M12 10v4M12 17h.01"/></svg>
      <p class="banner__text">${escapeHtml(text)}</p>
    </div>`);
}

function showError(message) {
  dom.errorMessage.textContent = message;
  dom.errorBanner.hidden = false;
}

function clearError() {
  dom.errorBanner.hidden = true;
  dom.errorMessage.textContent = "";
}

function showToast(message, type = "info") {
  clearTimeout(view.toastTimer);
  dom.toast.textContent = message;
  dom.toast.dataset.type = type;
  dom.toast.hidden = false;
  view.toastTimer = setTimeout(() => {
    dom.toast.hidden = true;
  }, CONFIG.TOAST_MS);
}

function setLoading(isLoading, { overlay = true, refresh = false } = {}) {
  state.isLoading = isLoading;
  dom.refreshButton.disabled = isLoading;
  dom.refreshButton.classList.toggle("is-busy", isLoading && refresh);
  dom.refreshButton.setAttribute("aria-busy", String(isLoading));
  dom.mapLoading.hidden = !(isLoading && overlay);
  dom.locationList.setAttribute("aria-busy", String(isLoading));
  dom.summary.classList.toggle("is-loading", isLoading && state.meta === null);
}

// --------------------------------------------------------------------------
// 12. Data loading, rendering pipeline, events, init
// --------------------------------------------------------------------------
function findRecord(id) {
  return id ? state.records.find((r) => r.id === id) ?? null : null;
}

/** Records after the client-side search, sorted for display. */
function getVisibleRecords() {
  const query = normalizeText(state.search.trim());
  const filtered = query
    ? state.records.filter((r) => normalizeText(r.name).includes(query) || normalizeText(r.district).includes(query))
    : state.records.slice();
  return filtered.sort(SORTERS[state.sort] ?? SORTERS.name);
}

/** Single rendering pipeline: map, list, summary, charts and details stay in sync. */
function renderAll({ fit = false } = {}) {
  const visible = getVisibleRecords();
  if (state.selectedId && !visible.some((r) => r.id === state.selectedId)) {
    state.selectedId = null;
    view.map?.closePopup();
  }

  renderMarkers(visible);
  renderList(visible);
  renderSummary(visible);
  renderCharts(visible);
  renderDetails(findRecord(state.selectedId));
  dom.mapEmpty.hidden = visible.length > 0 || state.isLoading || state.meta === null;
  if (fit) fitToRecords(visible);
}

/**
 * Load /api/data for the current category.
 *   refresh: add ?refresh=true (bypass the backend cache)
 *   silent:  no loading overlay (background reloads)
 *   fit:     fit the map to the new markers
 */
async function loadData({ refresh = false, silent = false, fit = false } = {}) {
  state.requestController?.abort(); // a newer request always wins
  const controller = new AbortController();
  state.requestController = controller;
  setLoading(true, { overlay: !silent, refresh });

  try {
    const payload = assertDataResponse(
      await fetchJson(buildDataUrl({ category: state.category, refresh }), { signal: controller.signal }),
    );
    if (state.requestController !== controller) return;

    state.records = payload.data;
    state.meta = payload.meta;
    clearError();
    setConnection(payload.meta.cache.stale ? "stale" : "online");
    setLoading(false);
    renderMeta(payload.meta);
    renderAll({ fit });

    if (refresh) announceRefresh(payload.meta.cache);
  } catch (error) {
    if (state.requestController !== controller) return; // superseded by a newer request
    setLoading(false);
    handleLoadError(error);
  } finally {
    if (state.requestController === controller) state.requestController = null;
  }
}

function announceRefresh(cache) {
  const refresh = cache.refresh ?? {};
  if (refresh.performed) {
    showToast("Weather data refreshed from Open-Meteo.");
  } else if (cache.stale) {
    showToast(refresh.note ?? "Open-Meteo is unavailable; showing cached data.", "warning");
  } else {
    showToast(refresh.note ?? "Data is already up to date.", "info");
  }
}

function handleLoadError(error) {
  const message = error instanceof ApiError ? error.message : "Unexpected error while loading data.";
  console.error("[dashboard] data request failed:", error);

  if (!(error instanceof ApiError) || error.status === 0 || error.status >= 502) {
    setConnection(error.status === 503 ? "degraded" : "offline");
  }

  if (state.records.length) {
    // Keep showing the last good data and explain what happened.
    showError(`${message} The data shown may be out of date.`);
  } else {
    showError(message);
    renderAll(); // renderList shows the "could not be loaded" message
  }
}

async function loadCategoryCounts() {
  try {
    const payload = await fetchJson(`${CONFIG.API_BASE}/categories`, { timeoutMs: CONFIG.HEALTH_TIMEOUT_MS });
    let total = 0;
    for (const item of payload.categories ?? []) {
      total += item.count;
      const span = dom.categoryFilters.querySelector(`[data-count-for="${CSS.escape(item.name)}"]`);
      if (span) span.textContent = String(item.count);
    }
    const allSpan = dom.categoryFilters.querySelector('[data-count-for="all"]');
    if (allSpan) allSpan.textContent = String(total);
  } catch (error) {
    console.warn("[dashboard] could not load category counts:", error);
  }
}

async function checkHealth() {
  try {
    const health = await fetchJson(`${CONFIG.API_BASE}/health`, { timeoutMs: CONFIG.HEALTH_TIMEOUT_MS });
    if (health.status !== "ok") throw new ApiError("Backend reported an unhealthy status.", 200);
    if (state.connection === "offline" || state.connection === "connecting") {
      setConnection("online");
      // The backend is reachable again: reload, so the error banner and any
      // out-of-date data are replaced (silently if data is already on screen).
      if (!state.isLoading) {
        const hasData = state.records.length > 0;
        loadData({ silent: hasData, fit: !hasData });
      }
    }
  } catch {
    setConnection("offline");
  }
}

/** Select a location from the map, the list or a chart. */
function selectLocation(id, { fromMap = false } = {}) {
  const record = findRecord(id);
  if (!record) return;
  const previous = state.selectedId;
  state.selectedId = id;

  refreshMarkerIcon(previous);
  refreshMarkerIcon(id);
  highlightListItem(id);
  renderDetails(record);
  renderCharts(getVisibleRecords()); // highlight the selected bar
  if (!fromMap) focusMarker(id);
}

function clearSelection() {
  const previous = state.selectedId;
  state.selectedId = null;
  refreshMarkerIcon(previous);
  highlightListItem(null);
  renderDetails(null);
  renderCharts(getVisibleRecords());
  view.map?.closePopup();
}

function bindEvents() {
  // Category filter → new request to /api/data?category=...
  dom.categoryFilters.addEventListener("change", (event) => {
    if (event.target.name !== "category") return;
    state.category = event.target.value;
    loadData({ fit: true });
  });

  // Marker colouring → re-render only (no request)
  for (const input of dom.colorModeInputs) {
    input.addEventListener("change", () => {
      state.colorMode = input.value;
      renderLegend();
      renderAll();
    });
  }

  dom.searchInput.addEventListener("input", debounce(() => {
    state.search = dom.searchInput.value;
    renderAll();
  }, CONFIG.SEARCH_DEBOUNCE_MS));

  dom.sortSelect.addEventListener("change", () => {
    state.sort = dom.sortSelect.value;
    renderList(getVisibleRecords());
  });

  // One listener for the whole list (event delegation)
  dom.locationList.addEventListener("click", (event) => {
    const button = event.target.closest(".location-item");
    if (button) selectLocation(button.dataset.id);
  });

  dom.detailsContent.addEventListener("click", (event) => {
    const button = event.target.closest('[data-action="zoom"]');
    if (button) focusMarker(button.dataset.id);
  });

  dom.detailsClear.addEventListener("click", clearSelection);
  dom.refreshButton.addEventListener("click", () => loadData({ refresh: true }));
  dom.errorRetry.addEventListener("click", () => loadData({ fit: !state.records.length }));

  for (const button of dom.regionButtons) {
    button.addEventListener("click", () => showRegion(button.dataset.region));
  }

  dom.mapStyleToggle.addEventListener("click", () => {
    const dark = dom.map.classList.toggle("map--dark");
    dom.mapStyleToggle.setAttribute("aria-pressed", String(dark));
    dom.mapStyleToggle.title = dark ? "Switch to light map" : "Switch to dark map";
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && state.selectedId) clearSelection();
  });

  window.addEventListener("offline", () => setConnection("offline"));
  window.addEventListener("online", checkHealth);
}

function startTimers() {
  setInterval(updateRelativeTime, CONFIG.CLOCK_TICK_MS);
  setInterval(checkHealth, CONFIG.HEALTH_INTERVAL_MS);
  setInterval(() => {
    if (document.visibilityState === "visible" && !state.isLoading) loadData({ silent: true });
  }, CONFIG.AUTO_RELOAD_MS);
}

function init() {
  cacheDom();
  bindEvents();
  initMap();
  initCharts();
  renderLegend();
  renderDetails(null);
  renderSummary([]);
  loadCategoryCounts();
  loadData({ fit: true });
  startTimers();
}

init();

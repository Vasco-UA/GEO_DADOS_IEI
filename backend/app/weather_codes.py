"""
Static lookup tables that turn numeric codes into readable labels.

* WMO weather interpretation codes, as used by Open-Meteo.
* European Air Quality Index levels.
"""

from __future__ import annotations

# code -> (description, icon key used by the frontend)
WMO_WEATHER_CODES: dict[int, tuple[str, str]] = {
    0: ("Clear sky", "clear"),
    1: ("Mainly clear", "mostly-clear"),
    2: ("Partly cloudy", "partly-cloudy"),
    3: ("Overcast", "cloudy"),
    45: ("Fog", "fog"),
    48: ("Depositing rime fog", "fog"),
    51: ("Light drizzle", "drizzle"),
    53: ("Moderate drizzle", "drizzle"),
    55: ("Dense drizzle", "drizzle"),
    56: ("Light freezing drizzle", "drizzle"),
    57: ("Dense freezing drizzle", "drizzle"),
    61: ("Slight rain", "rain"),
    63: ("Moderate rain", "rain"),
    65: ("Heavy rain", "rain"),
    66: ("Light freezing rain", "rain"),
    67: ("Heavy freezing rain", "rain"),
    71: ("Slight snowfall", "snow"),
    73: ("Moderate snowfall", "snow"),
    75: ("Heavy snowfall", "snow"),
    77: ("Snow grains", "snow"),
    80: ("Slight rain showers", "showers"),
    81: ("Moderate rain showers", "showers"),
    82: ("Violent rain showers", "showers"),
    85: ("Slight snow showers", "snow"),
    86: ("Heavy snow showers", "snow"),
    95: ("Thunderstorm", "thunderstorm"),
    96: ("Thunderstorm with slight hail", "thunderstorm"),
    99: ("Thunderstorm with heavy hail", "thunderstorm"),
}

# Upper bound (exclusive) of each European AQI band, in ascending order.
_EUROPEAN_AQI_LEVELS: tuple[tuple[float, str], ...] = (
    (20, "Good"),
    (40, "Fair"),
    (60, "Moderate"),
    (80, "Poor"),
    (100, "Very poor"),
)


def describe_weather_code(code: int | None) -> tuple[str | None, str | None]:
    """Return (description, icon_key) for a WMO code; (None, None) if code is None."""
    if code is None:
        return None, None
    return WMO_WEATHER_CODES.get(code, (f"Unknown weather code {code}", "unknown"))


def aqi_level(european_aqi: float | None) -> str | None:
    """Map a European AQI value to its qualitative level."""
    if european_aqi is None:
        return None
    for upper_bound, label in _EUROPEAN_AQI_LEVELS:
        if european_aqi < upper_bound:
            return label
    return "Extremely poor"

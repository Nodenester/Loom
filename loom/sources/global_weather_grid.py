"""Global weather grid — daily weather at 5° resolution covering the entire planet.

Uses Open-Meteo Archive API (FREE, no key needed).
5° x 5° grid = ~2,600 points (land + ocean), daily data.
Includes: temperature, precipitation, wind speed + direction.

Free API limits: 600/min, 5K/hour, 10K/day, 300K/month.
With batch_size=100 points per request and 90-day chunks:
  2,664/100 = 27 calls per chunk × 46 chunks = ~1,242 total calls.
  ~12% of daily limit. Runtime: ~20 min fetch + ~2 hr embed.

Expected: ~10M events for 2015-2026.
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


def _build_grid(step=5):
    """Build lat/lon grid points at given degree resolution."""
    points = []
    lat = -90.0
    while lat <= 90.0:
        lon = -180.0
        while lon < 180.0:
            points.append((round(lat, 1), round(lon, 1)))
            lon += step
        lat += step
    return points


def _wind_direction_text(degrees):
    """Convert wind direction degrees to cardinal direction."""
    if degrees is None:
        return ""
    dirs = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    idx = round(degrees / 22.5) % 16
    return dirs[idx]


def _grid_region(lat, lon):
    """Get broad region name for a grid point."""
    if lat > 66.5:
        region = "Arctic"
    elif lat > 23.5:
        if lon < -30:
            region = "North America" if lon > -170 else "North Pacific"
        elif lon < 60:
            region = "Europe/North Africa" if lat < 45 else "Northern Europe"
        elif lon < 150:
            region = "Central/East Asia"
        else:
            region = "North Pacific"
    elif lat > -23.5:
        if lon < -30:
            region = "Central America/Caribbean" if lon > -120 else "Eastern Pacific"
        elif lon < 60:
            region = "Africa/Middle East"
        elif lon < 150:
            region = "South/Southeast Asia"
        else:
            region = "Western Pacific"
    elif lat > -66.5:
        if lon < -30:
            region = "South America" if lon > -90 else "South Pacific"
        elif lon < 60:
            region = "Southern Africa"
        elif lon < 150:
            region = "Indian Ocean/Oceania"
        else:
            region = "South Pacific"
    else:
        region = "Antarctic"
    return region


def _pressure_context(pressure_hpa):
    """Describe pressure conditions."""
    if pressure_hpa is None:
        return ""
    if pressure_hpa < 980:
        return "Very low pressure (possible storm system)"
    elif pressure_hpa < 1000:
        return "Low pressure"
    elif pressure_hpa < 1020:
        return "Normal pressure"
    elif pressure_hpa < 1040:
        return "High pressure"
    else:
        return "Very high pressure (strong anticyclone)"


@register("weather_grid")
class GlobalWeatherGridSource(BaseSource):
    """Global 5° weather grid — daily data for the entire planet."""

    API_URL = "https://archive-api.open-meteo.com/v1/archive"
    DAILY_VARS = "temperature_2m_max,temperature_2m_min,precipitation_sum,windspeed_10m_max,winddirection_10m_dominant"

    def __init__(self, step=5):
        self.grid = _build_grid(step)
        self.step = step

    @property
    def name(self) -> str:
        return "weather_grid"

    class DailyLimitExceeded(Exception):
        """Raised when Open-Meteo daily API limit is hit — stop immediately."""
        pass

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        batch_size = 100  # Points per API call (API supports multi-location)

        total_batches = (len(self.grid) + batch_size - 1) // batch_size

        for i in range(0, len(self.grid), batch_size):
            batch = self.grid[i:i + batch_size]
            batch_num = i // batch_size

            # Retry the ENTIRE batch until success — never skip data
            for retry in range(5):
                try:
                    batch_events = self._fetch_batch(batch, start, end)
                    events.extend(batch_events)
                    break
                except self.DailyLimitExceeded:
                    print(f"    DAILY LIMIT HIT — returning {len(events)} events collected so far")
                    print(f"    Re-run tomorrow to continue from where we left off")
                    return events
                except Exception as e:
                    wait = min(60 * (retry + 1), 300)
                    lats = [p[0] for p in batch]
                    print(f"    Grid batch {batch_num}/{total_batches} error (lats ~{lats[0]}): {e}")
                    print(f"    Retry {retry+1}/5, waiting {wait}s...")
                    time.sleep(wait)
            else:
                print(f"    WARNING: Grid batch {batch_num} FAILED after 5 retries — will need re-run")

            if batch_num % 3 == 0:
                print(f"    Grid progress: batch {batch_num}/{total_batches}, {len(events)} events so far")

            time.sleep(7.0)  # 7s between batches (~8.5/min, well under 600/min limit)

        return events

    def _fetch_batch(self, points, start, end):
        """Fetch weather for a batch of grid points with retry on 429."""
        lats = ",".join(str(p[0]) for p in points)
        lons = ",".join(str(p[1]) for p in points)

        params = {
            "latitude": lats,
            "longitude": lons,
            "start_date": start.strftime("%Y-%m-%d"),
            "end_date": (end - timedelta(days=1)).strftime("%Y-%m-%d"),
            "daily": self.DAILY_VARS,
            "timezone": "UTC",
        }

        for attempt in range(5):
            resp = requests.get(self.API_URL, params=params, timeout=120)
            if resp.status_code == 429:
                body = resp.text.lower()
                if "daily" in body:
                    raise self.DailyLimitExceeded("Daily API request limit exceeded")
                wait = min(60 * (attempt + 1), 300)
                print(f"    Open-Meteo 429 (hourly/minute limit), waiting {wait}s (attempt {attempt+1}/5)...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            break
        else:
            raise Exception("Open-Meteo rate limit exceeded after 5 retries")

        data = resp.json()

        events = []

        # Handle single vs multi-location response
        if isinstance(data, list):
            locations = data
        elif "daily" in data:
            locations = [data]
        else:
            return events

        for loc_idx, loc_data in enumerate(locations):
            if loc_idx >= len(points):
                break
            lat, lon = points[loc_idx]
            region = _grid_region(lat, lon)

            daily = loc_data.get("daily", {})
            times = daily.get("time", [])
            t_max = daily.get("temperature_2m_max", [])
            t_min = daily.get("temperature_2m_min", [])
            precip = daily.get("precipitation_sum", [])
            wind = daily.get("windspeed_10m_max", [])
            wind_dir = daily.get("winddirection_10m_dominant", [])

            for j in range(len(times)):
                try:
                    ts = datetime.strptime(times[j], "%Y-%m-%d")
                except (ValueError, IndexError):
                    continue

                tmax = t_max[j] if j < len(t_max) else None
                tmin = t_min[j] if j < len(t_min) else None
                prec = precip[j] if j < len(precip) else None
                ws = wind[j] if j < len(wind) else None
                wd = wind_dir[j] if j < len(wind_dir) else None

                if tmax is None and tmin is None:
                    continue

                # Build text narrative
                parts = [f"[Weather grid] {lat}°{'N' if lat >= 0 else 'S'}, {abs(lon)}°{'E' if lon >= 0 else 'W'} ({region}):"]

                if tmax is not None and tmin is not None:
                    parts.append(f"High {tmax}°C, Low {tmin}°C")
                elif tmax is not None:
                    parts.append(f"High {tmax}°C")

                if prec is not None and prec > 0:
                    parts.append(f"precipitation {prec}mm")

                if ws is not None:
                    wind_text = f"wind {ws}km/h"
                    if wd is not None:
                        wind_text += f" from {_wind_direction_text(wd)}"
                    parts.append(wind_text)

                text = ", ".join(parts[:1]) + " " + ", ".join(parts[1:])

                # Add context for extreme conditions
                if tmax is not None and tmax > 45:
                    text += ". Extreme heat warning"
                elif tmax is not None and tmax > 40:
                    text += ". Severe heat"
                elif tmin is not None and tmin < -40:
                    text += ". Extreme cold warning"
                elif tmin is not None and tmin < -25:
                    text += ". Severe cold"

                if prec is not None and prec > 50:
                    text += ". Heavy precipitation event"
                elif prec is not None and prec > 100:
                    text += ". Extreme precipitation"

                if ws is not None and ws > 100:
                    text += ". Storm-force winds"
                elif ws is not None and ws > 75:
                    text += ". Gale-force winds"

                events.append(RawEvent(
                    timestamp=ts,
                    source=f"weather_grid:{lat:.0f},{lon:.0f}",
                    text=text,
                ))

        return events

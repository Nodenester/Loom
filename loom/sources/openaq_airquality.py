"""OpenAQ air quality data — global PM2.5, PM10, O3, NO2, SO2, CO measurements.

OpenAQ API v3 (v2 was deprecated Jan 2025, returns HTTP 410).
Requires a free API key from https://explore.openaq.org/register
Set env var OPENAQ_API_KEY or pass api_key to constructor.

API v3 is sensor-based: we discover locations measuring target parameters,
then fetch daily averages per sensor. This is batched by city clusters
to stay within rate limits.

Rate limit: respect 0.3s sleep between requests.
"""

import os
import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# OpenAQ v3 parameter IDs (from their parameter list)
PARAMETER_IDS = {
    "pm25": 2,
    "pm10": 1,
    "o3": 3,
    "no2": 5,
    "so2": 9,
    "co": 4,
}

# Units per parameter
PARAMETER_UNITS = {
    "pm25": "ug/m3",
    "pm10": "ug/m3",
    "o3": "ug/m3",
    "no2": "ug/m3",
    "so2": "ug/m3",
    "co": "mg/m3",
}

# AQI category thresholds
PM25_CATEGORIES = [
    (12.0, "good"),
    (35.4, "moderate"),
    (55.4, "unhealthy for sensitive groups"),
    (150.4, "unhealthy"),
    (250.4, "very unhealthy"),
    (float("inf"), "hazardous"),
]

PM10_CATEGORIES = [
    (54, "good"),
    (154, "moderate"),
    (254, "unhealthy for sensitive groups"),
    (354, "unhealthy"),
    (424, "very unhealthy"),
    (float("inf"), "hazardous"),
]

O3_CATEGORIES = [
    (54, "good"),
    (70, "moderate"),
    (85, "unhealthy for sensitive groups"),
    (105, "unhealthy"),
    (200, "very unhealthy"),
    (float("inf"), "hazardous"),
]

NO2_CATEGORIES = [
    (53, "good"),
    (100, "moderate"),
    (360, "unhealthy for sensitive groups"),
    (649, "unhealthy"),
    (1249, "very unhealthy"),
    (float("inf"), "hazardous"),
]

SO2_CATEGORIES = [
    (35, "good"),
    (75, "moderate"),
    (185, "unhealthy for sensitive groups"),
    (304, "unhealthy"),
    (604, "very unhealthy"),
    (float("inf"), "hazardous"),
]

CO_CATEGORIES = [
    (4.4, "good"),
    (9.4, "moderate"),
    (12.4, "unhealthy for sensitive groups"),
    (15.4, "unhealthy"),
    (30.4, "very unhealthy"),
    (float("inf"), "hazardous"),
]

CATEGORY_THRESHOLDS = {
    "pm25": PM25_CATEGORIES,
    "pm10": PM10_CATEGORIES,
    "o3": O3_CATEGORIES,
    "no2": NO2_CATEGORIES,
    "so2": SO2_CATEGORIES,
    "co": CO_CATEGORIES,
}

# Continent/region mapping for narrative enrichment
REGION_MAP = {
    "CN": "East Asia", "JP": "East Asia", "KR": "East Asia", "TW": "East Asia",
    "IN": "South Asia", "PK": "South Asia", "BD": "South Asia", "NP": "South Asia",
    "US": "North America", "CA": "North America", "MX": "North America",
    "BR": "South America", "AR": "South America", "CL": "South America",
    "GB": "Northern Europe", "SE": "Northern Europe", "NO": "Northern Europe",
    "DK": "Northern Europe", "FI": "Northern Europe",
    "DE": "Central Europe", "FR": "Western Europe", "ES": "Southern Europe",
    "IT": "Southern Europe", "PL": "Central Europe", "NL": "Western Europe",
    "AU": "Oceania", "NZ": "Oceania",
    "NG": "West Africa", "ZA": "Southern Africa", "EG": "North Africa",
    "KE": "East Africa", "ET": "East Africa",
    "SA": "Middle East", "AE": "Middle East", "IL": "Middle East",
    "TR": "Middle East", "IQ": "Middle East",
    "TH": "Southeast Asia", "VN": "Southeast Asia", "ID": "Southeast Asia",
    "PH": "Southeast Asia", "MY": "Southeast Asia", "SG": "Southeast Asia",
    "RU": "Eastern Europe",
}


def _classify_aqi(value: float, parameter: str) -> str:
    """Return AQI category string for a given value and parameter."""
    thresholds = CATEGORY_THRESHOLDS.get(parameter, PM25_CATEGORIES)
    for limit, category in thresholds:
        if value <= limit:
            return category
    return "hazardous"


def _air_quality_description(category: str) -> str:
    """Return a brief narrative description based on AQI category."""
    descriptions = {
        "good": "Clean air conditions",
        "moderate": "Acceptable air quality",
        "unhealthy for sensitive groups": "Air pollution affecting sensitive populations",
        "unhealthy": "Significant air pollution",
        "very unhealthy": "Severe air pollution",
        "hazardous": "Dangerous air pollution levels",
    }
    return descriptions.get(category, "Air quality data recorded")


@register("openaq")
class OpenAQSource(BaseSource):
    """Global air quality measurements from OpenAQ.

    Uses API v3 which requires a free API key.
    Set OPENAQ_API_KEY environment variable or pass api_key to constructor.
    """

    BASE_URL = "https://api.openaq.org/v3"
    # Fallback: try v2 first in case it comes back, then v3
    V2_BASE_URL = "https://api.openaq.org/v2"

    PARAMETERS = ["pm25", "pm10", "o3", "no2", "so2", "co"]

    def __init__(self, api_key: str | None = None, parameters: list[str] | None = None):
        self._api_key = api_key or os.environ.get("OPENAQ_API_KEY", "")
        self._parameters = parameters or self.PARAMETERS
        self._session = requests.Session()
        if self._api_key:
            self._session.headers["X-API-Key"] = self._api_key
        self._session.headers["User-Agent"] = "LoomProject/1.0 (research)"
        # Cache: parameter -> list of (location_id, sensor_id, city, country, lat, lon)
        self._sensor_cache: dict[str, list[dict]] = {}

    @property
    def name(self) -> str:
        return "openaq"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch air quality events across all tracked parameters."""
        all_events: list[RawEvent] = []

        for parameter in self._parameters:
            try:
                param_events = self._fetch_parameter(parameter, start, end)
                all_events.extend(param_events)
                print(f"  OpenAQ {parameter}: {len(param_events)} measurements")
            except Exception as e:
                print(f"  OpenAQ {parameter} error: {e}")

        # Sort by timestamp
        all_events.sort(key=lambda e: e.timestamp)
        return all_events

    def _fetch_parameter(self, parameter: str, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch measurements for a single parameter across discovered sensors."""
        param_id = PARAMETER_IDS.get(parameter)
        if param_id is None:
            print(f"    Unknown parameter: {parameter}")
            return []

        # Step 1: Discover locations/sensors for this parameter
        sensors = self._discover_sensors(parameter, param_id)
        if not sensors:
            print(f"    No sensors found for {parameter}")
            return []

        # Step 2: Fetch daily averages from each sensor, chunked by week
        events: list[RawEvent] = []
        for sensor_info in sensors:
            sensor_events = self._fetch_sensor_data(
                sensor_info, parameter, param_id, start, end
            )
            events.extend(sensor_events)

        return events

    def _discover_sensors(self, parameter: str, param_id: int) -> list[dict]:
        """Discover monitoring locations/sensors for a parameter.

        Returns a list of dicts with keys:
            location_id, sensor_id, city, country, country_code, lat, lon
        """
        if parameter in self._sensor_cache:
            return self._sensor_cache[parameter]

        sensors = []

        # Try v3 locations endpoint
        try:
            sensors = self._discover_sensors_v3(param_id)
        except Exception as e:
            print(f"    v3 sensor discovery failed: {e}")

        if not sensors:
            print(f"    No sensors discovered for param_id={param_id}")

        self._sensor_cache[parameter] = sensors
        return sensors

    def _discover_sensors_v3(self, param_id: int) -> list[dict]:
        """Discover sensors via OpenAQ v3 /locations endpoint."""
        sensors = []
        page = 1
        max_pages = 5  # Limit discovery to avoid excessive API calls

        while page <= max_pages:
            url = f"{self.BASE_URL}/locations"
            params = {
                "parameters_id": param_id,
                "limit": 1000,
                "page": page,
                "order_by": "lastUpdated",
                "sort_order": "desc",
            }

            resp = self._request_with_retry(url, params)
            if resp is None:
                break

            data = resp.json()
            results = data.get("results", [])
            if not results:
                break

            for loc in results:
                loc_id = loc.get("id")
                loc_name = loc.get("name", "")
                locality = loc.get("locality") or ""
                country_obj = loc.get("country") or {}
                country_name = ""
                country_code = ""
                if isinstance(country_obj, dict):
                    country_name = country_obj.get("name", "")
                    country_code = country_obj.get("code", "")
                elif isinstance(country_obj, str):
                    country_name = country_obj
                    country_code = country_obj

                coords = loc.get("coordinates") or {}
                lat = coords.get("latitude", 0)
                lon = coords.get("longitude", 0)

                # Extract sensor IDs for this parameter
                loc_sensors = loc.get("sensors") or []
                for sensor in loc_sensors:
                    sensor_id = sensor.get("id")
                    sensor_param = sensor.get("parameter") or {}
                    if isinstance(sensor_param, dict):
                        sp_id = sensor_param.get("id")
                    else:
                        sp_id = None

                    if sensor_id and (sp_id == param_id or sp_id is None):
                        city = locality or loc_name or "Unknown"
                        sensors.append({
                            "location_id": loc_id,
                            "sensor_id": sensor_id,
                            "city": city,
                            "country": country_name,
                            "country_code": country_code,
                            "lat": lat,
                            "lon": lon,
                        })

            page += 1
            time.sleep(0.3)

        # Deduplicate and limit to avoid too many API calls
        # Keep up to ~200 sensors spread geographically
        seen_sensors = set()
        unique_sensors = []
        for s in sensors:
            if s["sensor_id"] not in seen_sensors:
                seen_sensors.add(s["sensor_id"])
                unique_sensors.append(s)

        # Limit total sensors to keep API usage manageable
        max_sensors = 200
        if len(unique_sensors) > max_sensors:
            # Sample evenly across the list (which is sorted by lastUpdated)
            step = len(unique_sensors) / max_sensors
            unique_sensors = [unique_sensors[int(i * step)] for i in range(max_sensors)]

        print(f"    Discovered {len(unique_sensors)} sensors for param_id={param_id}")
        return unique_sensors

    def _fetch_sensor_data(
        self,
        sensor_info: dict,
        parameter: str,
        param_id: int,
        start: datetime,
        end: datetime,
    ) -> list[RawEvent]:
        """Fetch daily averages from a single sensor, chunked by week."""
        events: list[RawEvent] = []
        sensor_id = sensor_info["sensor_id"]

        current = start
        while current < end:
            chunk_end = min(current + timedelta(days=7), end)
            try:
                chunk_events = self._fetch_sensor_chunk(
                    sensor_info, parameter, current, chunk_end
                )
                events.extend(chunk_events)
            except Exception as e:
                # Silently skip individual sensor failures
                pass
            current = chunk_end
            time.sleep(0.3)

        return events

    def _fetch_sensor_chunk(
        self,
        sensor_info: dict,
        parameter: str,
        start: datetime,
        end: datetime,
    ) -> list[RawEvent]:
        """Fetch daily averages for one sensor in a time chunk."""
        sensor_id = sensor_info["sensor_id"]
        events: list[RawEvent] = []

        # Use daily averages endpoint to reduce data volume
        url = f"{self.BASE_URL}/sensors/{sensor_id}/days"
        params = {
            "date_from": start.strftime("%Y-%m-%dT%H:%M:%S+00:00"),
            "date_to": end.strftime("%Y-%m-%dT%H:%M:%S+00:00"),
            "limit": 1000,
        }

        resp = self._request_with_retry(url, params)
        if resp is None:
            return events

        data = resp.json()
        results = data.get("results", [])

        city = sensor_info.get("city", "Unknown")
        country = sensor_info.get("country", "Unknown")
        country_code = sensor_info.get("country_code", "")
        lat = sensor_info.get("lat", 0)
        lon = sensor_info.get("lon", 0)
        unit = PARAMETER_UNITS.get(parameter, "ug/m3")
        region = REGION_MAP.get(country_code, "")

        for result in results:
            try:
                value = result.get("value")
                if value is None:
                    # Try summary.avg or summary.mean
                    summary = result.get("summary") or {}
                    value = summary.get("avg") or summary.get("mean")
                if value is None:
                    continue

                value = float(value)

                # Parse timestamp from period or datetime fields
                period = result.get("period") or {}
                date_from = period.get("datetimeFrom") or {}
                ts_str = ""
                if isinstance(date_from, dict):
                    ts_str = date_from.get("utc", "") or date_from.get("local", "")
                elif isinstance(date_from, str):
                    ts_str = date_from

                if not ts_str:
                    ts_str = result.get("datetime", "")
                    if isinstance(ts_str, dict):
                        ts_str = ts_str.get("utc", "")

                if not ts_str:
                    continue

                # Parse the timestamp
                ts = self._parse_timestamp(ts_str)
                if ts is None:
                    continue

                # Build narrative
                category = _classify_aqi(value, parameter)
                air_desc = _air_quality_description(category)
                param_upper = parameter.upper().replace("PM25", "PM2.5").replace("PM10", "PM10")

                region_text = f" in {region}" if region else ""
                text = (
                    f"[Air quality] {city}, {country}: "
                    f"{param_upper} at {value:.1f} {unit} ({category}). "
                    f"{air_desc}{region_text}"
                )

                events.append(RawEvent(
                    timestamp=ts,
                    source=f"airquality:{parameter}",
                    text=text,
                ))
            except (ValueError, TypeError, KeyError):
                continue

        return events

    def _request_with_retry(
        self, url: str, params: dict, max_retries: int = 3
    ) -> requests.Response | None:
        """Make a GET request with retry logic and rate limiting."""
        for attempt in range(max_retries):
            try:
                resp = self._session.get(url, params=params, timeout=30)

                if resp.status_code == 401:
                    if not self._api_key:
                        print(
                            "    OpenAQ v3 requires an API key. "
                            "Register free at https://explore.openaq.org/register "
                            "and set OPENAQ_API_KEY env var."
                        )
                    else:
                        print("    OpenAQ API key invalid or expired.")
                    return None

                if resp.status_code == 404:
                    return None

                if resp.status_code == 429:
                    # Rate limited — back off
                    wait = 2 ** (attempt + 1)
                    print(f"    Rate limited, waiting {wait}s...")
                    time.sleep(wait)
                    continue

                if resp.status_code == 410:
                    # Endpoint deprecated
                    print(f"    Endpoint deprecated (410 Gone): {url}")
                    return None

                resp.raise_for_status()
                return resp

            except requests.exceptions.Timeout:
                if attempt < max_retries - 1:
                    time.sleep(1)
                    continue
                return None
            except requests.exceptions.ConnectionError:
                if attempt < max_retries - 1:
                    time.sleep(2)
                    continue
                return None
            except requests.exceptions.RequestException as e:
                print(f"    Request error: {e}")
                return None

        return None

    @staticmethod
    def _parse_timestamp(ts_str: str) -> datetime | None:
        """Parse various timestamp formats from OpenAQ responses."""
        if not ts_str:
            return None

        # Strip timezone info for naive datetime storage
        ts_clean = ts_str.replace("Z", "").replace("+00:00", "")
        # Remove any trailing timezone offset like +05:30
        if "+" in ts_clean and ts_clean.index("+") > 10:
            ts_clean = ts_clean[:ts_clean.rindex("+")]
        elif ts_clean.count("-") > 2:
            # Might have negative offset like -05:00 at the end
            parts = ts_clean.rsplit("-", 1)
            if len(parts) == 2 and ":" in parts[1] and len(parts[1]) <= 6:
                ts_clean = parts[0]

        formats = [
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M:%S.%f",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d",
        ]
        for fmt in formats:
            try:
                return datetime.strptime(ts_clean[:len(ts_clean)], fmt)
            except ValueError:
                continue

        # Last resort: try just the date portion
        try:
            return datetime.strptime(ts_clean[:10], "%Y-%m-%d")
        except ValueError:
            return None

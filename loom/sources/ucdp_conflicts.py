"""UCDP (Uppsala Conflict Data Programme) — armed conflict events worldwide.

Free API, no key required. Data from 1989 to present.
API: https://ucdpapi.pcr.uu.se/api/gedevents/{version}

Returns georeferenced armed conflict events with fatality estimates,
conflict parties, type of violence, and source articles.

Rate limit: 5,000 requests/day. Sleep 0.5s between pages.
Max 1,000 events per page.
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# UCDP GED dataset versions — try latest first, fall back
UCDP_VERSIONS = ["25.1", "24.1", "23.1"]

VIOLENCE_TYPES = {
    1: "State-based armed conflict",
    2: "Non-state conflict",
    3: "One-sided violence",
}

# Region mapping based on UCDP region field values
UCDP_REGIONS = {
    1: "Europe",
    2: "Middle East",
    3: "Asia",
    4: "Africa",
    5: "Americas",
}


def _format_coordinates(lat: float, lon: float) -> str:
    """Format coordinates as human-readable string."""
    lat_dir = "N" if lat >= 0 else "S"
    lon_dir = "E" if lon >= 0 else "W"
    return f"{abs(lat):.1f}\u00b0{lat_dir}, {abs(lon):.1f}\u00b0{lon_dir}"


@register("ucdp")
class UCDPSource(BaseSource):
    """Armed conflict events from UCDP Georeferenced Event Dataset."""

    BASE_URL = "https://ucdpapi.pcr.uu.se/api/gedevents"

    def __init__(self, version: str | None = None):
        self._version = version
        self._resolved_version: str | None = None
        self._session = requests.Session()
        self._session.headers["User-Agent"] = "LoomProject/1.0 (research)"
        self._session.headers["Accept"] = "application/json"

    @property
    def name(self) -> str:
        return "ucdp"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch armed conflict events in the given date range.

        The UCDP dataset primarily covers historical data; the most recent
        year may have incomplete coverage depending on the dataset version.
        """
        # Resolve the API version on first call
        if self._resolved_version is None:
            self._resolved_version = self._resolve_version()
            if self._resolved_version is None:
                print("  UCDP: Could not connect to any API version")
                return []
            print(f"  UCDP: Using API version {self._resolved_version}")

        all_events: list[RawEvent] = []

        # Process in 1-year chunks to keep response sizes manageable
        current = start
        while current < end:
            chunk_end = min(current + timedelta(days=365), end)
            label = f"{current.strftime('%Y-%m-%d')} to {chunk_end.strftime('%Y-%m-%d')}"

            try:
                chunk_events = self._fetch_chunk(current, chunk_end)
                all_events.extend(chunk_events)
                if chunk_events:
                    print(f"  UCDP [{label}]: {len(chunk_events)} conflict events")
                else:
                    print(f"  UCDP [{label}]: 0 events")
            except Exception as e:
                print(f"  UCDP [{label}] error: {e}")

            current = chunk_end
            time.sleep(0.5)

        return all_events

    def _resolve_version(self) -> str | None:
        """Try each known API version and return the first that responds."""
        if self._version:
            # User specified a version, just verify it
            url = f"{self.BASE_URL}/{self._version}"
            try:
                resp = self._session.get(
                    url, params={"pagesize": 1, "page": 0}, timeout=15
                )
                if resp.status_code == 200:
                    return self._version
            except Exception:
                pass
            print(f"  UCDP: Specified version {self._version} not available")

        for version in UCDP_VERSIONS:
            url = f"{self.BASE_URL}/{version}"
            try:
                resp = self._session.get(
                    url, params={"pagesize": 1, "page": 0}, timeout=15
                )
                if resp.status_code == 200:
                    return version
            except Exception:
                continue
            time.sleep(0.5)

        return None

    def _fetch_chunk(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch all pages of conflict events in a date range."""
        events: list[RawEvent] = []
        page = 0
        total_pages = None

        while True:
            url = f"{self.BASE_URL}/{self._resolved_version}"
            params = {
                "pagesize": 1000,
                "page": page,
                "StartDate": start.strftime("%Y-%m-%d"),
                "EndDate": end.strftime("%Y-%m-%d"),
            }

            resp = self._request_with_retry(url, params)
            if resp is None:
                break

            data = resp.json()

            # Extract total pages from response
            if total_pages is None:
                total_pages = data.get("TotalPages", 1)

            results = data.get("Result", [])
            if not results:
                break

            for item in results:
                event = self._parse_event(item)
                if event is not None:
                    events.append(event)

            page += 1
            if page >= total_pages:
                break

            time.sleep(0.5)

        return events

    def _parse_event(self, item: dict) -> RawEvent | None:
        """Parse a single UCDP GED event into a RawEvent."""
        try:
            # Parse date — use date_start as primary timestamp
            date_str = item.get("date_start") or item.get("date_end")
            if not date_str:
                return None

            ts = self._parse_date(date_str)
            if ts is None:
                return None

            # Extract fields
            side_a = (item.get("side_a") or "Unknown party").strip()
            side_b = (item.get("side_b") or "unknown opposition").strip()
            country = (item.get("country") or "Unknown country").strip()
            region = (item.get("region") or "").strip()

            lat = item.get("latitude")
            lon = item.get("longitude")

            # Fatality estimates
            best_deaths = item.get("best") or 0
            deaths_a = item.get("deaths_a") or 0
            deaths_b = item.get("deaths_b") or 0
            deaths_civilians = item.get("deaths_civilians") or 0
            deaths_unknown = item.get("deaths_unknown") or 0

            # Type of violence
            violence_type = item.get("type_of_violence")
            violence_label = VIOLENCE_TYPES.get(violence_type, "Armed conflict")

            # Source article
            source_article = (item.get("source_article") or "").strip()

            # Where info — try to get a more specific location name
            where_desc = (item.get("where_description") or "").strip()
            adm_1 = (item.get("adm_1") or "").strip()
            adm_2 = (item.get("adm_2") or "").strip()

            # Build location string
            location_parts = []
            if where_desc:
                location_parts.append(where_desc)
            elif adm_2:
                location_parts.append(adm_2)
            elif adm_1:
                location_parts.append(adm_1)
            location_parts.append(country)
            if region:
                location_parts.append(f"({region})")
            location_str = ", ".join(location_parts) if location_parts else country

            # Build narrative text
            text_parts = [
                f"[Armed conflict] {side_a} vs {side_b} in {location_str}."
            ]

            # Fatalities
            if best_deaths and int(best_deaths) > 0:
                fatality_parts = []
                fatality_parts.append(f"{int(best_deaths)} fatalities")
                detail_parts = []
                if deaths_a and int(deaths_a) > 0:
                    detail_parts.append(f"{int(deaths_a)} side A")
                if deaths_b and int(deaths_b) > 0:
                    detail_parts.append(f"{int(deaths_b)} side B")
                if deaths_civilians and int(deaths_civilians) > 0:
                    detail_parts.append(f"{int(deaths_civilians)} civilians")
                if deaths_unknown and int(deaths_unknown) > 0:
                    detail_parts.append(f"{int(deaths_unknown)} unknown")
                fatality_str = f"{int(best_deaths)} fatalities"
                if detail_parts:
                    fatality_str += f" ({', '.join(detail_parts)})"
                text_parts.append(fatality_str + ".")

            # Violence type
            text_parts.append(f"{violence_label}.")

            # Coordinates
            if lat is not None and lon is not None:
                try:
                    lat_f = float(lat)
                    lon_f = float(lon)
                    text_parts.append(f"Location: {_format_coordinates(lat_f, lon_f)}.")
                except (ValueError, TypeError):
                    pass

            # Source reference
            if source_article:
                # Truncate long source strings
                src = source_article[:200]
                text_parts.append(f"Source: {src}")

            text = " ".join(text_parts)

            return RawEvent(
                timestamp=ts,
                source="conflict:ucdp",
                text=text,
            )

        except Exception:
            return None

    def _request_with_retry(
        self, url: str, params: dict, max_retries: int = 3
    ) -> requests.Response | None:
        """Make a GET request with retry and backoff."""
        for attempt in range(max_retries):
            try:
                resp = self._session.get(url, params=params, timeout=30)

                if resp.status_code == 404:
                    return None

                if resp.status_code == 429:
                    wait = 2 ** (attempt + 1)
                    print(f"    UCDP rate limited, waiting {wait}s...")
                    time.sleep(wait)
                    continue

                if resp.status_code >= 500:
                    # Server error — retry
                    if attempt < max_retries - 1:
                        time.sleep(2)
                        continue
                    return None

                resp.raise_for_status()
                return resp

            except requests.exceptions.Timeout:
                if attempt < max_retries - 1:
                    time.sleep(2)
                    continue
                print(f"    UCDP timeout after {max_retries} attempts")
                return None
            except requests.exceptions.ConnectionError:
                if attempt < max_retries - 1:
                    time.sleep(3)
                    continue
                print(f"    UCDP connection error after {max_retries} attempts")
                return None
            except requests.exceptions.RequestException as e:
                print(f"    UCDP request error: {e}")
                return None

        return None

    @staticmethod
    def _parse_date(date_str: str) -> datetime | None:
        """Parse UCDP date strings into datetime objects."""
        if not date_str:
            return None

        # Clean up the string
        date_str = date_str.strip()

        formats = [
            "%Y-%m-%d",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%d %H:%M:%S",
            "%d/%m/%Y",
        ]
        for fmt in formats:
            try:
                return datetime.strptime(date_str, fmt)
            except ValueError:
                continue

        # Last resort: try to extract just the year
        try:
            year = int(date_str[:4])
            return datetime(year, 1, 1)
        except (ValueError, IndexError):
            return None

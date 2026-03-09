"""NASA FIRMS (Fire Information for Resource Management System) — global wildfires.

API: https://firms.modaps.eosdis.nasa.gov/api/
Free with NASA Earthdata account. FIRMS provides near-real-time active fire data.
Uses the VIIRS/MODIS satellite fire detection.

For historical data, uses the CSV archive endpoint.
"""

import time
import os
import requests
from datetime import datetime, timedelta
from collections import defaultdict

from .base import RawEvent, BaseSource
from . import register


# Major regions to aggregate fires into (lat/lon bounding boxes)
REGIONS = {
    "Western USA": (30, -130, 50, -100),
    "Eastern USA": (25, -100, 50, -65),
    "Amazon Basin": (-20, -80, 5, -40),
    "Central Africa": (-15, 10, 15, 40),
    "Southern Africa": (-35, 10, -15, 45),
    "Southeast Asia": (-10, 95, 25, 140),
    "Australia": (-45, 110, -10, 155),
    "Siberia": (50, 60, 75, 180),
    "Mediterranean": (30, -10, 45, 40),
    "Northern Europe": (55, 5, 72, 35),
    "India": (5, 65, 38, 98),
    "Canada": (45, -140, 70, -55),
    "Central America": (5, -120, 25, -60),
    "Middle East": (12, 25, 42, 65),
    "Scandinavia": (55, 5, 72, 32),
}


def _region_for_point(lat: float, lon: float) -> str | None:
    """Find which region a lat/lon belongs to."""
    for name, (lat_min, lon_min, lat_max, lon_max) in REGIONS.items():
        if lat_min <= lat <= lat_max and lon_min <= lon <= lon_max:
            return name
    return None


@register("nasa_firms")
class NASAFIRMSSource(BaseSource):
    """Global wildfire data from NASA FIRMS satellite detection."""

    # Open archive endpoint (no key needed for country-level CSVs)
    ARCHIVE_URL = "https://firms.modaps.eosdis.nasa.gov/api/country/csv"
    # API key for the active fire data (free, get from https://firms.modaps.eosdis.nasa.gov/api/map_key/)
    MAP_KEY_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"

    @property
    def name(self) -> str:
        return "nasa_firms"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch fire data and aggregate into daily regional summaries."""
        api_key = os.environ.get("NASA_FIRMS_KEY", "")

        if not api_key:
            print("  NASA FIRMS: No API key (set NASA_FIRMS_KEY). Using open summary endpoint.")
            return self._fetch_open_summary(start, end)

        return self._fetch_with_key(api_key, start, end)

    def _fetch_with_key(self, api_key: str, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch using the FIRMS MAP_KEY API — up to 10 days at a time."""
        events = []
        current = start

        while current < end:
            chunk_end = min(current + timedelta(days=10), end)
            days = (chunk_end - current).days

            # World bounding box
            url = (
                f"{self.MAP_KEY_URL}/{api_key}/VIIRS_SNPP_NRT/"
                f"-180,-90,180,90/{days}/{current.strftime('%Y-%m-%d')}"
            )
            try:
                resp = requests.get(url, timeout=120)
                if resp.status_code == 429:
                    print("  NASA FIRMS rate limited, waiting 60s...")
                    time.sleep(60)
                    resp = requests.get(url, timeout=120)
                resp.raise_for_status()
                chunk_events = self._parse_csv_to_daily(resp.text, current, chunk_end)
                events.extend(chunk_events)
                print(f"  FIRMS {current.strftime('%Y-%m-%d')}: {len(chunk_events)} regional summaries")
            except Exception as e:
                print(f"  FIRMS error {current.strftime('%Y-%m-%d')}: {e}")

            time.sleep(2)
            current = chunk_end

        return events

    def _fetch_open_summary(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fallback: use the open MODIS/VIIRS global summary data (no key needed).

        Uses the archive download endpoint for country-level fire counts.
        """
        events = []

        # FIRMS open data provides last 24h/48h/7d snapshots
        # For historical, we'd need the bulk archive which requires registration
        # So we'll use the open CSV for recent data and skip historical gracefully
        url = "https://firms.modaps.eosdis.nasa.gov/api/country/csv/VIIRS_SNPP_NRT/0/7"
        try:
            resp = requests.get(url, timeout=60, headers={
                "User-Agent": "LoomProject/1.0 (research)"
            })
            resp.raise_for_status()
            events = self._parse_country_csv(resp.text, start, end)
        except Exception as e:
            print(f"  FIRMS open endpoint error: {e}")

        return events

    def _parse_csv_to_daily(self, csv_text: str, start: datetime, end: datetime) -> list[RawEvent]:
        """Parse FIRMS CSV into daily regional fire summaries."""
        lines = csv_text.strip().split("\n")
        if len(lines) < 2:
            return []

        header = lines[0].split(",")
        lat_idx = next((i for i, h in enumerate(header) if h.strip().lower() == "latitude"), None)
        lon_idx = next((i for i, h in enumerate(header) if h.strip().lower() == "longitude"), None)
        date_idx = next((i for i, h in enumerate(header) if h.strip().lower() == "acq_date"), None)
        frp_idx = next((i for i, h in enumerate(header) if h.strip().lower() == "frp"), None)
        conf_idx = next((i for i, h in enumerate(header) if h.strip().lower() in ("confidence", "conf")), None)

        if lat_idx is None or lon_idx is None or date_idx is None:
            return []

        # Aggregate: {(date, region) -> {count, total_frp, high_conf_count}}
        daily_region = defaultdict(lambda: {"count": 0, "total_frp": 0.0, "high_conf": 0})

        for line in lines[1:]:
            parts = line.split(",")
            try:
                lat = float(parts[lat_idx])
                lon = float(parts[lon_idx])
                date_str = parts[date_idx].strip()
                frp = float(parts[frp_idx]) if frp_idx and parts[frp_idx].strip() else 0
                conf = parts[conf_idx].strip() if conf_idx else ""
            except (ValueError, IndexError):
                continue

            region = _region_for_point(lat, lon)
            if not region:
                region = "Other"

            key = (date_str, region)
            daily_region[key]["count"] += 1
            daily_region[key]["total_frp"] += frp
            if conf in ("high", "h") or (conf.isdigit() and int(conf) >= 80):
                daily_region[key]["high_conf"] += 1

        # Convert to events
        events = []
        for (date_str, region), stats in sorted(daily_region.items()):
            try:
                ts = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                continue
            if ts < start or ts >= end:
                continue

            count = stats["count"]
            avg_frp = stats["total_frp"] / count if count > 0 else 0
            high_conf = stats["high_conf"]

            # Severity
            if count > 5000:
                severity = "Extreme fire activity"
            elif count > 1000:
                severity = "Major fire activity"
            elif count > 200:
                severity = "Significant fire activity"
            elif count > 50:
                severity = "Moderate fire activity"
            else:
                severity = "Minor fire activity"

            text = (
                f"[Wildfire] {severity} in {region}: {count:,} fire detections "
                f"(avg intensity {avg_frp:.1f} MW, {high_conf} high-confidence). "
                f"NASA VIIRS satellite data"
            )
            events.append(RawEvent(
                timestamp=ts,
                source="nasa_firms:fire",
                text=text,
            ))

        return events

    def _parse_country_csv(self, csv_text: str, start: datetime, end: datetime) -> list[RawEvent]:
        """Parse country-level fire summary CSV."""
        lines = csv_text.strip().split("\n")
        if len(lines) < 2:
            return []

        events = []
        for line in lines[1:]:
            parts = line.split(",")
            if len(parts) < 3:
                continue
            try:
                country = parts[0].strip().strip('"')
                count = int(parts[1].strip())
                date_str = parts[2].strip() if len(parts) > 2 else ""
                ts = datetime.strptime(date_str, "%Y-%m-%d") if date_str else datetime.utcnow()
            except (ValueError, IndexError):
                continue

            if ts < start or ts >= end:
                continue
            if count < 10:
                continue

            text = (
                f"[Wildfire] {country}: {count:,} active fire detections. "
                f"NASA VIIRS satellite data"
            )
            events.append(RawEvent(
                timestamp=ts,
                source="nasa_firms:fire",
                text=text,
            ))

        return events

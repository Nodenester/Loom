"""EMSC (European-Mediterranean Seismological Centre) earthquake data.

Complements USGS with European focus. M3+ seismic events.
API: Seismic Portal FDSN — free, no key needed.

EMSC provides faster reporting for European events and includes
the flynn_region field (e.g. "CENTRAL ITALY") which gives richer
geographic context than USGS for the Euro-Mediterranean region.
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


def _magnitude_class(mag: float) -> str:
    """Classify earthquake magnitude into human-readable severity."""
    if mag >= 8.0:
        return "Great"
    elif mag >= 7.0:
        return "Major"
    elif mag >= 6.0:
        return "Strong"
    elif mag >= 5.0:
        return "Moderate"
    elif mag >= 4.0:
        return "Light"
    else:
        return "Minor"


def _region_context(flynn_region: str) -> str:
    """Map flynn_region to a broader geographic context."""
    region_upper = flynn_region.upper()

    # Europe
    if any(x in region_upper for x in [
        "ITALY", "GREECE", "TURKEY", "ALBANIA", "CROATIA", "ROMANIA",
        "SPAIN", "PORTUGAL", "FRANCE", "GERMANY", "SWITZERLAND",
        "AUSTRIA", "BOSNIA", "SERBIA", "MONTENEGRO", "NORTH MACEDONIA",
        "BULGARIA", "CYPRUS", "MALTA", "SLOVENIA",
    ]):
        return "Southern Europe"
    if any(x in region_upper for x in [
        "ICELAND", "NORWAY", "SWEDEN", "FINLAND", "JAN MAYEN",
    ]):
        return "Northern Europe"
    if any(x in region_upper for x in [
        "MEDITERRANEAN", "ADRIATIC", "AEGEAN", "IONIAN", "TYRRHENIAN",
    ]):
        return "Mediterranean region"

    # Middle East / Central Asia
    if any(x in region_upper for x in [
        "IRAN", "IRAQ", "AFGHANISTAN", "PAKISTAN", "HINDU KUSH",
        "TAJIKISTAN", "UZBEKISTAN", "TURKMENISTAN", "KYRGYZSTAN",
    ]):
        return "Middle East and Central Asia"

    # North Africa
    if any(x in region_upper for x in [
        "MOROCCO", "ALGERIA", "TUNISIA", "LIBYA", "EGYPT",
    ]):
        return "North Africa"

    # Atlantic
    if any(x in region_upper for x in [
        "AZORES", "CANARY", "MID-ATLANTIC", "ATLANTIC",
    ]):
        return "Atlantic Ocean"

    return "Euro-Mediterranean region"


def _tsunami_context(mag: float, depth: float, flynn_region: str) -> str:
    """Add tsunami risk note for large shallow offshore quakes."""
    if mag < 7.0:
        return ""

    region_upper = flynn_region.upper()
    coastal_keywords = [
        "SEA", "OCEAN", "COAST", "GULF", "STRAIT", "MEDITERRANEAN",
        "ADRIATIC", "AEGEAN", "ATLANTIC", "IONIAN", "TYRRHENIAN",
        "OFFSHORE", "NEAR COAST",
    ]
    is_coastal = any(kw in region_upper for kw in coastal_keywords)

    if is_coastal and depth < 70:
        if mag >= 8.0:
            return "Major tsunami risk for surrounding coastlines"
        else:
            return "Potential tsunami risk for nearby coastlines"
    elif is_coastal:
        return "Low tsunami risk due to depth"
    return ""


@register("emsc")
class EMSCSource(BaseSource):
    """EMSC earthquakes M3+ from the Seismic Portal FDSN API."""

    BASE_URL = "https://www.seismicportal.eu/fdsnws/event/1/query"

    @property
    def name(self) -> str:
        return "emsc"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        current = start

        # Chunk by month to stay within API limits
        while current < end:
            chunk_end = min(current + timedelta(days=30), end)
            try:
                chunk_events = self._fetch_chunk(current, chunk_end)
                events.extend(chunk_events)
            except Exception as e:
                print(f"  EMSC error {current.date()}-{chunk_end.date()}: {e}")
            current = chunk_end
            time.sleep(0.3)

        return events

    def _fetch_chunk(self, start: datetime, end: datetime) -> list[RawEvent]:
        params = {
            "format": "json",
            "start": start.strftime("%Y-%m-%dT%H:%M:%S"),
            "end": end.strftime("%Y-%m-%dT%H:%M:%S"),
            "minmag": 3.0,
            "limit": 500,
            "orderby": "time",
        }

        resp = requests.get(
            self.BASE_URL, params=params, timeout=60,
            headers={"User-Agent": "LoomProject/1.0 (research)"},
        )
        resp.raise_for_status()
        data = resp.json()

        events = []
        features = data.get("features", [])

        for feature in features:
            props = feature.get("properties", {})
            geo = feature.get("geometry", {}).get("coordinates", [])

            time_str = props.get("time", "")
            if not time_str:
                continue

            # Parse ISO timestamp — EMSC returns e.g. "2024-01-15T10:23:45.0Z"
            try:
                ts = datetime.strptime(time_str[:19], "%Y-%m-%dT%H:%M:%S")
            except (ValueError, IndexError):
                continue

            mag = float(props.get("mag", 0))
            flynn_region = props.get("flynn_region", "Unknown region")
            lat = float(geo[1]) if len(geo) > 1 else 0
            lon = float(geo[0]) if len(geo) > 0 else 0
            depth = float(geo[2]) if len(geo) > 2 else 0

            # Clean up flynn_region (comes in ALLCAPS)
            region_display = flynn_region.title()
            mag_class = _magnitude_class(mag)
            broad_region = _region_context(flynn_region)

            # Build latitude/longitude display
            lat_dir = "N" if lat >= 0 else "S"
            lon_dir = "E" if lon >= 0 else "W"
            coord_str = f"{abs(lat):.1f}\u00b0{lat_dir}, {abs(lon):.1f}\u00b0{lon_dir}"

            text = (
                f"[Earthquake] Magnitude {mag:.1f} earthquake in {region_display} "
                f"({coord_str}) at depth {depth:.0f}km. "
                f"{mag_class} seismic activity in {broad_region}"
            )

            # Add tsunami context for large events
            tsunami_note = _tsunami_context(mag, depth, flynn_region)
            if tsunami_note:
                text += f". {tsunami_note}"

            events.append(RawEvent(
                timestamp=ts,
                source="earthquake:emsc",
                text=text,
            ))

        return events

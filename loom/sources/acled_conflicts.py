"""ACLED (Armed Conflict Location & Event Data Project) — global conflict events.

API: https://api.acleddata.com/acled/read
Free for research — requires email registration at https://developer.acleddata.com/

Covers: Battles, Explosions/Remote violence, Violence against civilians,
Protests, Riots, Strategic developments. Global coverage since 1997.

Environment variables needed:
    ACLED_API_KEY — your ACLED access key
    ACLED_EMAIL  — the email you registered with
"""

import os
import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# Region mapping based on latitude/longitude for narrative enrichment
def _get_region(country: str, lat: float, lon: float) -> str:
    """Rough region assignment for narrative context."""
    regions = {
        # Africa
        "Ethiopia": "East Africa", "Somalia": "East Africa", "Kenya": "East Africa",
        "Uganda": "East Africa", "Sudan": "East Africa", "South Sudan": "East Africa",
        "Eritrea": "East Africa", "Djibouti": "East Africa", "Tanzania": "East Africa",
        "Rwanda": "East Africa", "Burundi": "East Africa",
        "Nigeria": "West Africa", "Mali": "West Africa", "Niger": "West Africa",
        "Burkina Faso": "West Africa", "Cameroon": "West Africa",
        "Ghana": "West Africa", "Senegal": "West Africa", "Guinea": "West Africa",
        "Chad": "Central Africa",
        "Democratic Republic of Congo": "Central Africa", "Congo": "Central Africa",
        "Central African Republic": "Central Africa",
        "Mozambique": "Southern Africa", "South Africa": "Southern Africa",
        "Zimbabwe": "Southern Africa",
        "Libya": "North Africa", "Egypt": "North Africa", "Tunisia": "North Africa",
        "Algeria": "North Africa", "Morocco": "North Africa",
        # Middle East
        "Syria": "Middle East", "Iraq": "Middle East", "Yemen": "Middle East",
        "Lebanon": "Middle East", "Israel": "Middle East",
        "Palestine": "Middle East", "Iran": "Middle East", "Jordan": "Middle East",
        "Saudi Arabia": "Middle East", "Turkey": "Middle East",
        # Asia
        "Afghanistan": "South Asia", "Pakistan": "South Asia", "India": "South Asia",
        "Bangladesh": "South Asia", "Sri Lanka": "South Asia", "Nepal": "South Asia",
        "Myanmar": "Southeast Asia", "Thailand": "Southeast Asia",
        "Philippines": "Southeast Asia", "Indonesia": "Southeast Asia",
        "China": "East Asia", "Japan": "East Asia", "South Korea": "East Asia",
        "North Korea": "East Asia",
        # Europe
        "Ukraine": "Eastern Europe", "Russia": "Eastern Europe",
        "Belarus": "Eastern Europe", "Moldova": "Eastern Europe",
        "France": "Western Europe", "Germany": "Western Europe",
        "United Kingdom": "Western Europe", "Spain": "Western Europe",
        # Americas
        "Mexico": "Central America", "Colombia": "South America",
        "Venezuela": "South America", "Brazil": "South America",
        "Haiti": "Caribbean", "United States": "North America",
    }
    if country in regions:
        return regions[country]
    # Fallback by rough lat/lon
    if lat > 0 and 25 < lon < 65:
        return "Middle East"
    if lat > -35 and -20 < lon < 55:
        return "Africa"
    if lat > 0 and lon > 65:
        return "Asia"
    if lat > 35 and -30 < lon < 40:
        return "Europe"
    if -60 < lon < -30:
        return "South America"
    return "Global"


# Mapping event_type to human-readable lowered label
EVENT_TYPE_LABELS = {
    "Battles": "Battle",
    "Explosions/Remote violence": "Explosion/Remote violence",
    "Violence against civilians": "Violence against civilians",
    "Protests": "Protest",
    "Riots": "Riot",
    "Strategic developments": "Strategic development",
}


@register("acled")
class ACLEDSource(BaseSource):
    """Armed conflict and political violence events from ACLED.

    Provides structured data on battles, explosions, violence against civilians,
    protests, riots, and strategic developments worldwide.
    """

    API_URL = "https://api.acleddata.com/acled/read"

    @property
    def name(self) -> str:
        return "acled"

    def __init__(self):
        self.api_key = os.environ.get("ACLED_API_KEY", "")
        self.email = os.environ.get("ACLED_EMAIL", "")
        if not self.api_key or not self.email:
            print(
                "\n"
                "  WARNING: ACLED_API_KEY and ACLED_EMAIL not set.\n"
                "  ACLED requires free registration to access the API.\n"
                "  Register at: https://developer.acleddata.com/\n"
                "  Then set environment variables:\n"
                "    ACLED_API_KEY=<your_key>\n"
                "    ACLED_EMAIL=<your_email>\n"
            )

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch conflict events from ACLED API for the given date range."""
        if not self.api_key or not self.email:
            print("  ACLED: Skipping — no API key configured.")
            return []

        events = []

        # Process in 90-day chunks to keep response sizes manageable
        current = start
        while current < end:
            chunk_end = min(current + timedelta(days=90), end)
            label = current.strftime("%Y-%m")

            try:
                chunk_events = self._fetch_chunk(current, chunk_end)
                events.extend(chunk_events)
                print(f"  ACLED {label}: {len(chunk_events)} events")
            except Exception as e:
                print(f"  ACLED {label}: ERROR — {e}")

            time.sleep(2)  # Rate limit courtesy
            current = chunk_end

        return events

    def _fetch_chunk(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch one chunk of ACLED events, handling pagination."""
        events = []
        page = 1

        start_str = start.strftime("%Y-%m-%d")
        end_str = end.strftime("%Y-%m-%d")

        while True:
            params = {
                "key": self.api_key,
                "email": self.email,
                "terms": "accept",
                "event_date": f"{start_str}|{end_str}",
                "event_date_where": "BETWEEN",
                "limit": 5000,
                "page": page,
            }

            resp = requests.get(
                self.API_URL,
                params=params,
                timeout=120,
                headers={"User-Agent": "Loom/1.0 (world-state research project)"},
            )
            resp.raise_for_status()
            data = resp.json()

            if not data.get("success", False):
                error_msg = data.get("error", {}).get("message", "Unknown error")
                raise ValueError(f"ACLED API error: {error_msg}")

            rows = data.get("data", [])
            if not rows:
                break

            for row in rows:
                event = self._parse_event(row)
                if event:
                    events.append(event)

            # Check if there are more pages
            count = data.get("count", 0)
            if len(rows) < 5000:
                break

            page += 1
            time.sleep(1)

        return events

    def _parse_event(self, row: dict) -> RawEvent | None:
        """Parse a single ACLED data row into a RawEvent."""
        try:
            # Parse event date
            date_str = row.get("event_date", "")
            if not date_str:
                return None
            # ACLED dates are typically "YYYY-MM-DD" or "DD Month YYYY"
            for fmt in ("%Y-%m-%d", "%d %B %Y"):
                try:
                    ts = datetime.strptime(date_str, fmt)
                    break
                except ValueError:
                    continue
            else:
                return None

            event_type = row.get("event_type", "Unknown")
            sub_event_type = row.get("sub_event_type", "")
            actor1 = row.get("actor1", "")
            actor2 = row.get("actor2", "")
            country = row.get("country", "")
            admin1 = row.get("admin1", "")
            location = row.get("location", "")
            fatalities = int(row.get("fatalities", 0) or 0)
            notes = row.get("notes", "")
            source_info = row.get("source", "")

            # Parse coordinates
            try:
                lat = float(row.get("latitude", 0))
                lon = float(row.get("longitude", 0))
            except (ValueError, TypeError):
                lat, lon = 0.0, 0.0

            # Get region for context
            region = _get_region(country, lat, lon)

            # Build location string
            loc_parts = [p for p in [location, admin1, country] if p]
            loc_str = ", ".join(loc_parts) if loc_parts else "Unknown location"

            # Build coordinates string
            coord_str = ""
            if lat != 0 or lon != 0:
                lat_dir = "N" if lat >= 0 else "S"
                lon_dir = "E" if lon >= 0 else "W"
                coord_str = f" ({abs(lat):.1f}{lat_dir}, {abs(lon):.1f}{lon_dir})"

            # Build actors string
            type_label = EVENT_TYPE_LABELS.get(event_type, event_type)

            if actor1 and actor2:
                actor_str = f" between {actor1} and {actor2}"
            elif actor1:
                actor_str = f" by {actor1}"
            else:
                actor_str = ""

            # Fatalities
            fat_str = f" {fatalities} fatalities reported." if fatalities > 0 else " 0 fatalities."

            # Sub-event detail
            sub_str = f" ({sub_event_type})" if sub_event_type else ""

            # Notes — truncate
            note_str = ""
            if notes:
                clean_notes = notes.strip()
                if len(clean_notes) > 300:
                    clean_notes = clean_notes[:297] + "..."
                note_str = f" {clean_notes}"

            # Source attribution
            source_attr = f" Source: {source_info}" if source_info else ""

            # Build full narrative
            text = (
                f"[Armed conflict] {type_label}{sub_str}{actor_str} "
                f"in {loc_str}{coord_str}.{fat_str} "
                f"{event_type} in {region}.{note_str}{source_attr}"
            )

            # Clean up whitespace
            text = re.sub(r'\s+', ' ', text).strip()

            return RawEvent(
                timestamp=ts,
                source=f"acled:{event_type.lower().replace('/', '_').replace(' ', '_')}",
                text=text,
            )

        except Exception:
            return None


# Need re for whitespace cleanup
import re

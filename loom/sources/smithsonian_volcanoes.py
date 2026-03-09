"""Volcanic eruption tracking — NOAA Significant Eruptions + Smithsonian GVP.

Primary: NOAA NCEI Significant Volcanic Eruptions API (historical, 2000+).
Secondary: Smithsonian GVP Weekly Report RSS (current week).

Free, no API key. NOAA provides ~150 significant eruptions since 2000
with VEI, casualties, damage, and location data.
"""

import re
import time
import requests
import xml.etree.ElementTree as ET
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# Agent codes from NOAA
AGENT_CODES = {
    "T": "tephra/ash",
    "P": "pyroclastic flow",
    "L": "lava flow",
    "M": "mudflow/lahar",
    "A": "avalanche",
    "W": "tsunami",
    "S": "seismic",
    "G": "gas",
    "I": "indirect/famine",
    "E": "electrical",
    "F": "flooding",
}


def _vei_description(vei):
    """Describe Volcanic Explosivity Index."""
    if vei is None:
        return ""
    descriptions = {
        0: "non-explosive (VEI 0)",
        1: "small eruption (VEI 1)",
        2: "moderate eruption (VEI 2)",
        3: "moderate-large eruption (VEI 3)",
        4: "large eruption (VEI 4)",
        5: "very large eruption (VEI 5)",
        6: "colossal eruption (VEI 6)",
        7: "super-colossal eruption (VEI 7)",
    }
    return descriptions.get(vei, f"VEI {vei}")


def _parse_agents(agent_str):
    """Parse NOAA agent codes into readable hazard list."""
    if not agent_str:
        return []
    return [AGENT_CODES.get(c, c) for c in agent_str if c in AGENT_CODES]


@register("volcanoes")
class SmithsonianVolcanoSource(BaseSource):
    """Volcanic eruptions from NOAA NCEI + Smithsonian GVP RSS."""

    NOAA_API = "https://www.ngdc.noaa.gov/hazel/hazard-service/api/v1/volcanoes"
    GVP_RSS_URL = "https://volcano.si.edu/news/WeeklyVolcanoRSS.xml"

    @property
    def name(self) -> str:
        return "volcanoes"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []

        # Primary: NOAA Significant Volcanic Eruptions database
        try:
            noaa_events = self._fetch_noaa(start, end)
            events.extend(noaa_events)
            print(f"  NOAA volcanoes: {len(noaa_events)} significant eruptions")
        except Exception as e:
            print(f"  NOAA volcanoes error: {e}")

        time.sleep(1)

        # Secondary: Smithsonian GVP Weekly Report (current activity)
        try:
            gvp_events = self._fetch_gvp_rss(start, end)
            events.extend(gvp_events)
            print(f"  GVP RSS: {len(gvp_events)} current volcano reports")
        except Exception as e:
            print(f"  GVP RSS error: {e}")

        return events

    def _fetch_noaa(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch from NOAA Significant Volcanic Eruptions API."""
        params = {
            "minYear": start.year,
            "maxYear": end.year,
        }

        resp = requests.get(self.NOAA_API, params=params, timeout=30, headers={
            "Accept": "application/json",
            "User-Agent": "LoomProject/1.0 (world-state research)",
        })
        resp.raise_for_status()
        data = resp.json()

        events = []
        for item in data.get("items", []):
            try:
                event = self._parse_noaa_item(item, start, end)
                if event:
                    events.append(event)
            except Exception:
                continue

        return events

    def _parse_noaa_item(self, item, start, end):
        """Parse a single NOAA eruption record."""
        year = item.get("year")
        if not year:
            return None

        month = item.get("month") or 6
        day = item.get("day") or 15
        try:
            ts = datetime(int(year), int(month), int(day))
        except (ValueError, TypeError):
            return None

        if ts < start or ts >= end:
            return None

        name = item.get("name", "Unknown")
        country = item.get("country", "")
        location = item.get("location", "")
        lat = item.get("latitude")
        lon = item.get("longitude")
        elevation = item.get("elevation")
        vei = item.get("vei")
        morphology = item.get("morphology", "")
        agent = item.get("agent", "")

        # Casualty/damage data
        deaths = item.get("deathsTotal") or item.get("deaths") or 0
        injuries = item.get("injuries") or 0
        missing = item.get("missing") or 0
        houses = item.get("housesDestroyed") or 0
        damage = item.get("damageMillionsDollars") or 0

        # Build text
        parts = [f"[Volcanic eruption] {name}"]
        if country:
            parts[0] += f" ({country})"

        if vei is not None:
            parts.append(_vei_description(vei))

        if morphology:
            parts.append(f"{morphology} volcano")

        if elevation:
            parts.append(f"elevation {elevation}m")

        # Location
        if lat is not None and lon is not None:
            lat_dir = "N" if lat >= 0 else "S"
            lon_dir = "E" if lon >= 0 else "W"
            parts.append(f"{abs(lat):.2f}deg{lat_dir}, {abs(lon):.2f}deg{lon_dir}")

        # Hazards
        hazards = _parse_agents(agent)
        if hazards:
            parts.append(f"hazards: {', '.join(hazards)}")

        # Impact
        impact_parts = []
        if deaths:
            impact_parts.append(f"{int(deaths)} deaths")
        if injuries:
            impact_parts.append(f"{int(injuries)} injuries")
        if missing:
            impact_parts.append(f"{int(missing)} missing")
        if houses:
            impact_parts.append(f"{int(houses)} houses destroyed")
        if damage:
            impact_parts.append(f"${damage}M damage")
        if impact_parts:
            parts.append(f"Impact: {', '.join(impact_parts)}")

        if location and location != country:
            parts.append(f"Region: {location}")

        text = ". ".join(parts)

        return RawEvent(
            timestamp=ts,
            source="volcano:smithsonian",
            text=text,
        )

    def _fetch_gvp_rss(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Parse GVP Weekly Volcanic Activity Report RSS feed."""
        resp = requests.get(self.GVP_RSS_URL, timeout=30, headers={
            "User-Agent": "LoomProject/1.0 (world-state research)",
        })
        resp.raise_for_status()

        root = ET.fromstring(resp.content)
        events = []

        for item in root.findall(".//item"):
            try:
                event = self._parse_gvp_item(item, start, end)
                if event:
                    events.append(event)
            except Exception:
                continue

        return events

    def _parse_gvp_item(self, item, start, end):
        """Parse a single GVP RSS item."""
        title = (item.findtext("title") or "").strip()
        description = (item.findtext("description") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()

        if not title:
            return None

        ts = None
        if pub_date:
            try:
                from email.utils import parsedate_to_datetime
                ts = parsedate_to_datetime(pub_date).replace(tzinfo=None)
            except Exception:
                pass

        if ts is None:
            date_match = re.search(r'(\d{1,2}\s+\w+)\s*[-\u2013]\s*(\d{1,2}\s+\w+\s+\d{4})', title)
            if date_match:
                try:
                    ts = datetime.strptime(date_match.group(2), "%d %B %Y")
                except ValueError:
                    pass

        if ts is None or ts < start or ts >= end:
            return None

        # Extract volcano name
        match = re.match(r'^([^(]+)\s*\(([^)]+)\)', title)
        if match:
            volcano_name = match.group(1).strip()
            location = match.group(2).strip()
        else:
            volcano_name = title.split(" - ", 1)[0].strip()
            location = ""

        # Clean description
        clean_desc = re.sub(r'<[^>]+>', '', description).strip()
        if len(clean_desc) > 300:
            clean_desc = clean_desc[:297] + "..."

        location_part = f" ({location})" if location else ""
        text = (
            f"[Volcanic activity] {volcano_name}{location_part}. "
            f"{clean_desc}"
        )

        return RawEvent(
            timestamp=ts,
            source="volcano:smithsonian",
            text=text,
        )

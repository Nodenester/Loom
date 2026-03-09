"""Aviation safety incidents — NTSB investigations and ICAO safety data.

Primary: NTSB RSS feeds for recent US aviation investigations.
Secondary: NTSB downloadable data (CSV export from CAROL query tool).
Tertiary: ICAO safety event data via GADM/public feeds.

Free, no API key needed for RSS. NTSB bulk data requires a one-time download
from https://data.ntsb.gov/avdata (avall.zip -> convert to CSV) or use
the CAROL query export at https://data.ntsb.gov/carol-main-public/query-builder

The NTSB RSS feeds cover recent investigations (when populated).
For historical bulk ingestion, place NTSB CSV files in data/ntsb/ directory.
"""

import os
import re
import csv
import time
import requests
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

from .base import RawEvent, BaseSource
from . import register


# Aircraft type classifications for narrative enrichment
AIRCRAFT_CATEGORIES = {
    "737": "narrow-body airliner",
    "747": "wide-body airliner",
    "757": "narrow-body airliner",
    "767": "wide-body airliner",
    "777": "wide-body airliner",
    "787": "wide-body airliner",
    "A220": "narrow-body airliner",
    "A300": "wide-body airliner",
    "A310": "wide-body airliner",
    "A319": "narrow-body airliner",
    "A320": "narrow-body airliner",
    "A321": "narrow-body airliner",
    "A330": "wide-body airliner",
    "A340": "wide-body airliner",
    "A350": "wide-body airliner",
    "A380": "wide-body airliner",
    "CRJ": "regional jet",
    "ERJ": "regional jet",
    "E170": "regional jet",
    "E175": "regional jet",
    "E190": "regional jet",
    "E195": "regional jet",
    "ATR": "turboprop airliner",
    "DHC": "turboprop",
    "Dash 8": "turboprop airliner",
    "Cessna": "general aviation",
    "Piper": "general aviation",
    "Beechcraft": "general aviation",
    "Cirrus": "general aviation",
    "Robinson": "helicopter",
    "Bell": "helicopter",
    "Sikorsky": "helicopter",
    "MD 500": "helicopter",
}

# US state abbreviations to full names for narrative context
US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut",
    "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii",
    "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine",
    "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri",
    "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
    "NY": "New York", "NC": "North Carolina", "ND": "North Dakota",
    "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "Washington DC",
    "PR": "Puerto Rico", "GU": "Guam", "VI": "US Virgin Islands",
}


def _classify_aircraft(text: str) -> str:
    """Try to classify aircraft type from text."""
    for pattern, category in AIRCRAFT_CATEGORIES.items():
        if pattern.lower() in text.lower():
            return category
    return "aircraft"


def _classify_severity(text: str) -> str:
    """Classify incident severity from description text."""
    text_lower = text.lower()
    if any(w in text_lower for w in ["fatal", "killed", "death", "deceased",
                                      "crash", "destroyed"]):
        return "Fatal"
    if any(w in text_lower for w in ["serious injury", "hospitalized",
                                      "substantial damage"]):
        return "Serious"
    if any(w in text_lower for w in ["minor injury", "minor damage"]):
        return "Minor"
    if any(w in text_lower for w in ["incident", "near miss", "deviation",
                                      "runway incursion"]):
        return "Incident"
    return "Unknown"


def _clean_html(text: str) -> str:
    """Strip HTML tags from text."""
    return re.sub(r'<[^>]+>', '', text).strip()


@register("aviation")
class AviationIncidentSource(BaseSource):
    """Aviation safety incidents from NTSB and related sources.

    Data sources in priority order:
    1. NTSB RSS feeds (recent investigations, reports, press releases)
    2. Local NTSB CSV data (bulk download from CAROL query tool)
    3. NTSB press releases (significant incidents)

    For historical data, download CSV from the NTSB CAROL query tool:
    https://data.ntsb.gov/carol-main-public/query-builder
    Export as CSV and place in data/ntsb/ directory.
    """

    # NTSB RSS feeds
    NTSB_INVESTIGATIONS_RSS = (
        "https://www.ntsb.gov/_layouts/feed.aspx?xsl=1&web=%2F&"
        "page=674e62a9-4f3b-4058-846b-150bc1c21aa0&"
        "wp=a19255e2-c8e3-41fd-8c99-f8bc0453cb58&"
        "pageurl=%2FPages%2FRSS%2DFeed%2DPage%2Easpx"
    )
    NTSB_REPORTS_RSS = (
        "https://www.ntsb.gov/_layouts/feed.aspx?xsl=1&web=%2F&"
        "page=674e62a9-4f3b-4058-846b-150bc1c21aa0&"
        "wp=4d4ae30f-92c9-4e6c-9c58-6bac99822531&"
        "pageurl=%2FPages%2FRSS%2DFeed%2DPage%2Easpx"
    )
    NTSB_PRESS_RSS = (
        "https://www.ntsb.gov/_layouts/feed.aspx?xsl=1&web=%2F&"
        "page=674e62a9-4f3b-4058-846b-150bc1c21aa0&"
        "wp=5c78a16b-edcb-475c-8a9c-93c00783cd61&"
        "pageurl=%2FPages%2FRSS%2DFeed%2DPage%2Easpx"
    )

    def __init__(self, ntsb_csv_dir: str | None = None):
        """Initialize aviation incident source.

        Args:
            ntsb_csv_dir: Path to directory with NTSB CSV exports.
                          Defaults to 'data/ntsb/' relative to project root.
        """
        self._ntsb_csv_dir = ntsb_csv_dir

    @property
    def name(self) -> str:
        return "aviation"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch aviation incidents from multiple sources."""
        events = []

        # Source 1: NTSB RSS feeds (recent investigations and reports)
        try:
            ntsb_rss_events = self._fetch_ntsb_rss(start, end)
            events.extend(ntsb_rss_events)
            print(f"  NTSB RSS: {len(ntsb_rss_events)} items")
        except Exception as e:
            print(f"  NTSB RSS error: {e}")
        time.sleep(1)

        # Source 2: Local NTSB CSV data (bulk historical)
        try:
            csv_events = self._fetch_ntsb_csv(start, end)
            events.extend(csv_events)
            if csv_events:
                print(f"  NTSB CSV: {len(csv_events)} incidents")
        except Exception as e:
            print(f"  NTSB CSV error: {e}")

        # Source 3: FAA safety briefings / ASRS-style data
        # (placeholder for future enrichment)

        if not events:
            print("  Note: No aviation data found. For historical data,")
            print("  download CSV from https://data.ntsb.gov/carol-main-public/query-builder")
            print("  and place in data/ntsb/ directory.")

        return events

    # ── NTSB RSS ───────────────────────────────────────────────────────

    def _fetch_ntsb_rss(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch from NTSB RSS feeds (investigations + reports + press).

        RSS feeds only contain recent items, so this works best for
        ongoing ingestion. The NTSB feeds are sometimes empty but will
        contain items when new investigations or reports are published.
        """
        events = []
        seen_titles = set()

        feeds = [
            ("investigations", self.NTSB_INVESTIGATIONS_RSS),
            ("reports", self.NTSB_REPORTS_RSS),
            ("press", self.NTSB_PRESS_RSS),
        ]

        for feed_type, feed_url in feeds:
            try:
                feed_events = self._parse_ntsb_feed(
                    feed_url, feed_type, start, end, seen_titles
                )
                events.extend(feed_events)
            except Exception as e:
                print(f"    NTSB {feed_type} RSS: {e}")
            time.sleep(0.5)

        return events

    def _parse_ntsb_feed(
        self, url: str, feed_type: str,
        start: datetime, end: datetime,
        seen_titles: set,
    ) -> list[RawEvent]:
        """Parse an NTSB RSS feed."""
        resp = requests.get(url, timeout=30, headers={
            "User-Agent": "LoomProject/1.0 (world-state research)",
        })
        if resp.status_code != 200:
            return []

        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError:
            return []

        events = []
        for item in root.findall(".//item"):
            try:
                title = (item.findtext("title") or "").strip()
                description = (item.findtext("description") or "").strip()
                pub_date = (item.findtext("pubDate") or "").strip()

                if not title or title in seen_titles:
                    continue
                seen_titles.add(title)

                # Parse date
                ts = None
                if pub_date:
                    try:
                        from email.utils import parsedate_to_datetime
                        ts = parsedate_to_datetime(pub_date).replace(tzinfo=None)
                    except Exception:
                        pass
                if ts is None:
                    continue
                if ts < start or ts >= end:
                    continue

                # Filter: only aviation-related items
                # (NTSB also covers rail, marine, pipeline)
                combined = f"{title} {description}".lower()
                aviation_keywords = [
                    "aviation", "aircraft", "airplane", "plane", "flight",
                    "helicopter", "airport", "runway", "pilot", "crash",
                    "boeing", "airbus", "cessna", "piper", "faa",
                    "ntsb", "air safety", "midair", "takeoff", "landing",
                ]
                if not any(w in combined for w in aviation_keywords):
                    continue

                # Clean description
                clean_desc = _clean_html(description)
                if len(clean_desc) > 400:
                    clean_desc = clean_desc[:397] + "..."

                severity = _classify_severity(combined)

                text = (
                    f"[Aviation] NTSB {feed_type}: {title}. "
                    f"{clean_desc} "
                    f"Severity: {severity}. "
                    f"US aviation safety investigation"
                )

                events.append(RawEvent(
                    timestamp=ts,
                    source="aviation:incidents",
                    text=text,
                ))
            except Exception:
                continue

        return events

    # ── NTSB CSV (bulk data) ──────────────────────────────────────────

    def _fetch_ntsb_csv(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Load NTSB data from locally downloaded CSV files.

        The NTSB CAROL query tool allows exporting search results as CSV.
        Steps to get data:
        1. Go to https://data.ntsb.gov/carol-main-public/query-builder
        2. Set date range and aviation mode
        3. Export as CSV
        4. Place CSV file(s) in data/ntsb/ directory

        Expected CSV columns (from CAROL export):
        NtsbNo, EventDate, City, State, Country, EventType,
        HighestInjury, FatalInjuryCount, SeriousInjuryCount,
        AircraftCategory, Make, Model, AmateurBuilt, NumberOfEngines,
        EngineType, WeatherCondition, BroadPhaseOfFlight, ReportStatus,
        Latitude, Longitude
        """
        csv_dir = self._resolve_csv_dir()
        if csv_dir is None:
            return []

        events = []
        csv_files = sorted(csv_dir.glob("*.csv"))

        if not csv_files:
            return []

        print(f"    Found {len(csv_files)} NTSB CSV file(s) in {csv_dir}")

        for csv_file in csv_files:
            try:
                file_events = self._parse_ntsb_csv_file(csv_file, start, end)
                events.extend(file_events)
            except Exception as e:
                print(f"    Error parsing {csv_file.name}: {e}")

        return events

    def _resolve_csv_dir(self) -> Path | None:
        """Find the NTSB CSV data directory."""
        if self._ntsb_csv_dir:
            p = Path(self._ntsb_csv_dir)
            return p if p.is_dir() else None

        # Default: look in data/ntsb/ relative to project root
        # Try to find project root by walking up from this file
        source_dir = Path(__file__).parent
        for ancestor in [source_dir.parent.parent, Path.cwd()]:
            candidate = ancestor / "data" / "ntsb"
            if candidate.is_dir():
                return candidate

        return None

    def _parse_ntsb_csv_file(
        self, csv_path: Path, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Parse a single NTSB CAROL CSV export file."""
        events = []

        with open(csv_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)

            for row in reader:
                try:
                    event = self._parse_ntsb_csv_row(row, start, end)
                    if event:
                        events.append(event)
                except Exception:
                    continue

        return events

    def _parse_ntsb_csv_row(
        self, row: dict, start: datetime, end: datetime
    ) -> RawEvent | None:
        """Parse a single NTSB CSV row into a RawEvent."""
        # Parse event date
        date_str = (row.get("EventDate") or row.get("ev_date")
                     or row.get("Event Date") or "").strip()
        if not date_str:
            return None

        ts = None
        for fmt in ["%m/%d/%Y", "%Y-%m-%d", "%m/%d/%Y %H:%M:%S",
                     "%Y-%m-%dT%H:%M:%S", "%d-%b-%y"]:
            try:
                ts = datetime.strptime(date_str[:19], fmt)
                break
            except ValueError:
                continue
        if ts is None:
            return None
        if ts < start or ts >= end:
            return None

        # Extract fields (handle both CAROL export and legacy column names)
        ntsb_no = (row.get("NtsbNo") or row.get("ntsb_no") or "").strip()
        city = (row.get("City") or row.get("ev_city") or "").strip()
        state = (row.get("State") or row.get("ev_state") or "").strip()
        country = (row.get("Country") or row.get("ev_country") or "US").strip()
        event_type = (row.get("EventType") or row.get("ev_type") or "").strip()
        highest_injury = (row.get("HighestInjury") or
                          row.get("inj_tot_f") or "").strip()
        fatal_count = (row.get("FatalInjuryCount") or
                       row.get("inj_f_grnd") or "0").strip()
        serious_count = (row.get("SeriousInjuryCount") or "0").strip()
        ac_category = (row.get("AircraftCategory") or
                       row.get("acft_category") or "").strip()
        make = (row.get("Make") or row.get("acft_make") or "").strip()
        model = (row.get("Model") or row.get("acft_model") or "").strip()
        phase = (row.get("BroadPhaseOfFlight") or
                 row.get("phase_flt_spec") or "").strip()
        weather = (row.get("WeatherCondition") or
                   row.get("wx_cond_basic") or "").strip()
        lat = (row.get("Latitude") or row.get("latitude") or "").strip()
        lon = (row.get("Longitude") or row.get("longitude") or "").strip()

        # Build aircraft description
        aircraft = f"{make} {model}".strip() if make else model
        if not aircraft:
            aircraft = ac_category or "Unknown aircraft"
        ac_type = _classify_aircraft(aircraft)

        # Location
        state_full = US_STATES.get(state, state) if state else ""
        if city and state_full:
            location = f"{city}, {state_full}"
        elif city:
            location = city
        elif state_full:
            location = state_full
        else:
            location = country or "Unknown location"

        if country and country != "US" and country != "USA":
            location = f"{location}, {country}"

        # Fatalities / severity
        try:
            fatal_n = int(fatal_count) if fatal_count else 0
        except ValueError:
            fatal_n = 0
        try:
            serious_n = int(serious_count) if serious_count else 0
        except ValueError:
            serious_n = 0

        if fatal_n > 0:
            severity = "Fatal"
            injury_text = f"{fatal_n} fatalities"
            if serious_n > 0:
                injury_text += f", {serious_n} serious injuries"
        elif serious_n > 0:
            severity = "Serious"
            injury_text = f"{serious_n} serious injuries"
        elif highest_injury and "fatal" in highest_injury.lower():
            severity = "Fatal"
            injury_text = "fatalities reported"
        else:
            severity = event_type if event_type else "Incident"
            injury_text = "no fatalities"

        # Phase of flight
        phase_text = f" during {phase.lower()}" if phase else ""

        # Weather
        weather_text = ""
        if weather:
            if weather.upper() in ("IMC", "IFR"):
                weather_text = " in instrument meteorological conditions (IMC)"
            elif weather.upper() in ("VMC", "VFR"):
                weather_text = " in visual meteorological conditions (VMC)"

        # Coordinates
        coord_text = ""
        if lat and lon:
            try:
                lat_f, lon_f = float(lat), float(lon)
                lat_dir = "N" if lat_f >= 0 else "S"
                lon_dir = "E" if lon_f >= 0 else "W"
                coord_text = (
                    f" Location: {abs(lat_f):.2f}deg{lat_dir}, "
                    f"{abs(lon_f):.2f}deg{lon_dir}."
                )
            except ValueError:
                pass

        # Build narrative
        text = (
            f"[Aviation] {aircraft} ({ac_type}) {severity.lower()} "
            f"incident at {location}{phase_text}{weather_text}. "
            f"{injury_text.capitalize()}.{coord_text} "
            f"NTSB investigation {ntsb_no}. "
            f"US aviation safety event"
        )

        return RawEvent(
            timestamp=ts,
            source="aviation:incidents",
            text=text,
        )

"""SMHI (Swedish Meteorological and Hydrological Institute) — Swedish weather & climate.

API: https://opendata-download-metobs.smhi.se/api/
Free, no API key needed. Data in CSV format.
"""

import time
import requests
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# Active stations with daily mean temperature (parameter 2)
# Good geographic coverage of Sweden from south to north
STATIONS = {
    98230: "Stockholm",
    71420: "Gothenburg",
    52350: "Malmö",
    97510: "Uppsala",
    66420: "Kalmar",               # User's city!
    78400: "Visby",
    74460: "Jönköping",
    85240: "Linköping",
    86340: "Norrköping",
    95130: "Örebro",
    127310: "Sundsvall",
    140480: "Umeå",
    134110: "Östersund",
    162860: "Luleå",
    180940: "Kiruna",
}


@register("smhi")
class SMHISource(BaseSource):
    """Swedish weather data from SMHI — daily mean temperatures for major cities."""

    BASE_URL = "https://opendata-download-metobs.smhi.se/api/version/1.0"

    @property
    def name(self) -> str:
        return "smhi"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []

        for station_id, city in STATIONS.items():
            try:
                city_events = self._fetch_station(station_id, city, start, end)
                events.extend(city_events)
                print(f"  SMHI {city}: {len(city_events)} days")
            except Exception as e:
                print(f"  SMHI error for {city}: {e}")
            time.sleep(0.5)

        return events

    def _fetch_station(
        self, station_id: int, city: str, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Fetch daily mean temperature from corrected-archive CSV + latest-months."""
        events = []

        # Fetch corrected-archive (historical) data
        for period in ["corrected-archive", "latest-months"]:
            url = (
                f"{self.BASE_URL}/parameter/2/station/{station_id}"
                f"/period/{period}/data.csv"
            )
            try:
                resp = requests.get(url, timeout=60)
                if resp.status_code == 404:
                    continue
                resp.raise_for_status()
                events.extend(self._parse_csv(resp.text, city, start, end))
            except Exception as e:
                if period == "corrected-archive":
                    print(f"    {city} {period}: {e}")

        return events

    def _parse_csv(
        self, csv_text: str, city: str, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Parse SMHI CSV format.

        Format (semicolon-separated, header block then data):
        Från Datum Tid (UTC);Till Datum Tid (UTC);Representativt dygn;Lufttemperatur;Kvalitet;...
        1996-10-01 00:00:01;1996-10-02 00:00:00;1996-10-01;11.1;Y;...
        """
        events = []
        lines = csv_text.split("\n")

        # Find the data header line
        data_start = None
        for i, line in enumerate(lines):
            if line.startswith("Från Datum") or line.startswith("\ufeffFrån Datum"):
                data_start = i + 1
                break

        if data_start is None:
            return []

        prev_temp = None
        for line in lines[data_start:]:
            line = line.strip()
            if not line:
                continue

            parts = line.split(";")
            if len(parts) < 4:
                continue

            date_str = parts[2].strip()  # "Representativt dygn" = the date
            temp_str = parts[3].strip()

            if not date_str or not temp_str:
                continue

            try:
                ts = datetime.strptime(date_str, "%Y-%m-%d")
                temp = float(temp_str)
            except ValueError:
                continue

            if ts < start or ts >= end:
                prev_temp = temp
                continue

            # Build narrative
            if prev_temp is not None:
                diff = temp - prev_temp
                direction = "warmer" if diff > 0 else "cooler" if diff < 0 else "unchanged"
                change = f", {abs(diff):.1f}C {direction} than yesterday"
            else:
                change = ""

            # Weather description
            if temp < -20:
                desc = "Extreme cold"
            elif temp < -10:
                desc = "Very cold"
            elif temp < 0:
                desc = "Below freezing"
            elif temp < 10:
                desc = "Cool"
            elif temp < 20:
                desc = "Mild"
            elif temp < 25:
                desc = "Warm"
            elif temp < 30:
                desc = "Hot"
            else:
                desc = "Extreme heat"

            month = ts.month
            if month in (12, 1, 2):
                season = "winter"
            elif month in (3, 4, 5):
                season = "spring"
            elif month in (6, 7, 8):
                season = "summer"
            else:
                season = "autumn"

            text = (
                f"[Sweden weather] {city}: daily mean temperature {temp:.1f}C{change}. "
                f"{desc} for {season} in {city}"
            )

            events.append(RawEvent(
                timestamp=ts,
                source="smhi:temperature",
                text=text,
            ))
            prev_temp = temp

        return events

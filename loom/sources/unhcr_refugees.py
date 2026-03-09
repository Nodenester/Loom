"""UNHCR Refugee Population Data — global displacement statistics.

API: https://api.unhcr.org/population/v1/population/
Free, no key needed.

Tracks: refugees, asylum seekers, internally displaced persons (IDPs),
stateless persons, returned refugees — by country of origin and asylum.

Annual data (one record per country pair per year).
Correlates with conflicts, geopolitical instability, humanitarian crises,
border policies, and economic migration patterns.
"""

import time
import requests
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# Map ISO3 country codes to regions for geographic context
REGION_MAP = {
    # Middle East & North Africa
    "SYR": "Middle East", "IRQ": "Middle East", "YEM": "Middle East",
    "AFG": "Central Asia", "IRN": "Middle East", "LBN": "Middle East",
    "JOR": "Middle East", "PSE": "Middle East", "LBY": "North Africa",
    "TUR": "Middle East",
    # Sub-Saharan Africa
    "SSD": "East Africa", "SOM": "East Africa", "COD": "Central Africa",
    "CAF": "Central Africa", "NGA": "West Africa", "MLI": "West Africa",
    "BDI": "East Africa", "ETH": "East Africa", "ERI": "East Africa",
    "SDN": "East Africa", "CMR": "Central Africa", "TCD": "Central Africa",
    "MOZ": "Southern Africa", "UGA": "East Africa", "KEN": "East Africa",
    "RWA": "East Africa", "BFA": "West Africa", "NER": "West Africa",
    # Asia
    "MMR": "Southeast Asia", "BGD": "South Asia", "PAK": "South Asia",
    "CHN": "East Asia", "VNM": "Southeast Asia", "THA": "Southeast Asia",
    "MYS": "Southeast Asia", "IDN": "Southeast Asia",
    # Americas
    "VEN": "South America", "COL": "South America", "HND": "Central America",
    "GTM": "Central America", "SLV": "Central America", "HTI": "Caribbean",
    "CUB": "Caribbean", "NIC": "Central America",
    # Europe
    "UKR": "Eastern Europe", "SRB": "Balkans", "BIH": "Balkans",
    "KOS": "Balkans", "GEO": "Caucasus",
}

# Countries with the largest displacement populations — prioritize these
PRIORITY_ORIGINS = [
    "SYR", "UKR", "AFG", "SSD", "MMR", "COD", "SOM", "SDN", "VEN",
    "CAF", "NGA", "YEM", "BDI", "ETH", "ERI", "IRQ", "MLI", "COL",
    "HTI", "BFA",
]


@register("unhcr")
class UNHCRRefugeeSource(BaseSource):
    """UNHCR refugee and displacement population data."""

    API_URL = "https://api.unhcr.org/population/v1/population/"

    @property
    def name(self) -> str:
        return "unhcr"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch annual refugee data for the date range.

        UNHCR data is annual, so we fetch each year that overlaps the range.
        """
        events = []
        start_year = start.year
        end_year = end.year

        for year in range(start_year, end_year + 1):
            try:
                year_events = self._fetch_year(year)
                events.extend(year_events)
                print(f"  UNHCR {year}: {len(year_events)} events")
            except Exception as e:
                print(f"  UNHCR error {year}: {e}")
            time.sleep(1)

        # Filter to actual date range
        events = [e for e in events if start <= e.timestamp < end]
        return events

    def _fetch_year(self, year: int) -> list[RawEvent]:
        """Fetch all refugee data for a given year.

        Queries per country-of-origin for priority countries to get
        disaggregated data (the API returns aggregated totals without filters).
        """
        events = []

        # Aggregate by country of origin
        origin_totals = {}
        asylum_totals = {}

        # Query each priority origin country individually
        all_origins = list(PRIORITY_ORIGINS) + [
            # Add major non-priority origins for broader coverage
            "PAK", "BGD", "CHN", "VNM", "THA", "MYS", "IDN",
            "GTM", "SLV", "HND", "NIC", "CUB",
            "GEO", "SRB", "BIH", "KOS",
        ]

        for origin_code in all_origins:
            try:
                self._fetch_country_data(
                    year, origin_code, origin_totals, asylum_totals
                )
            except Exception as e:
                print(f"    UNHCR error for {origin_code}/{year}: {e}")
            time.sleep(0.3)

        # Create events from aggregated origin data
        ts = datetime(year, 7, 1)  # Mid-year for annual data

        # Origin country events (displacement crises)
        for code in PRIORITY_ORIGINS:
            if code not in origin_totals:
                continue
            info = origin_totals[code]
            total_displaced = info["refugees"] + info["asylum_seekers"] + info["idps"]
            if total_displaced < 1000:
                continue

            events.append(self._make_origin_event(
                ts, code, info, year
            ))

        # Also include non-priority origins with large populations
        for code, info in sorted(
            origin_totals.items(),
            key=lambda x: x[1]["refugees"] + x[1]["idps"],
            reverse=True,
        ):
            if code in PRIORITY_ORIGINS:
                continue
            total = info["refugees"] + info["idps"]
            if total < 50000:
                continue
            events.append(self._make_origin_event(ts, code, info, year))

        # Top asylum countries (hosting events)
        top_hosts = sorted(
            asylum_totals.items(),
            key=lambda x: x[1]["refugees_hosted"],
            reverse=True,
        )[:20]

        for code, info in top_hosts:
            if info["refugees_hosted"] < 10000:
                continue
            events.append(self._make_asylum_event(ts, code, info, year))

        return events

    def _fetch_country_data(self, year, origin_code, origin_totals, asylum_totals):
        """Fetch refugee data for a specific origin country in a year."""
        params = {
            "limit": 100,
            "year": year,
            "coo_iso": origin_code,
            "page": 1,
        }

        resp = requests.get(
            self.API_URL, params=params, timeout=30,
            headers={"Accept": "application/json"}
        )
        if resp.status_code != 200:
            return

        data = resp.json()
        items = data.get("items", [])

        for item in items:
            origin = item.get("coo_iso", "") or item.get("coo", "")
            asylum = item.get("coa_iso", "") or item.get("coa", "")
            origin_name = item.get("coo_name", origin)
            asylum_name = item.get("coa_name", asylum)

            refugees = self._safe_int(item.get("refugees"))
            asylum_seekers = self._safe_int(item.get("asylum_seekers"))
            idps = self._safe_int(item.get("idps"))
            stateless = self._safe_int(item.get("stateless"))
            returned_refugees = self._safe_int(item.get("returned_refugees"))

            if origin and origin != "-" and (refugees or asylum_seekers or idps):
                if origin not in origin_totals:
                    origin_totals[origin] = {
                        "name": origin_name,
                        "refugees": 0,
                        "asylum_seekers": 0,
                        "idps": 0,
                        "stateless": 0,
                        "returned": 0,
                    }
                origin_totals[origin]["refugees"] += refugees
                origin_totals[origin]["asylum_seekers"] += asylum_seekers
                origin_totals[origin]["idps"] += idps
                origin_totals[origin]["stateless"] += stateless
                origin_totals[origin]["returned"] += returned_refugees

            if asylum and asylum != "-" and refugees:
                if asylum not in asylum_totals:
                    asylum_totals[asylum] = {
                        "name": asylum_name,
                        "refugees_hosted": 0,
                        "asylum_seekers_hosted": 0,
                    }
                asylum_totals[asylum]["refugees_hosted"] += refugees
                asylum_totals[asylum]["asylum_seekers_hosted"] += asylum_seekers

    def _make_origin_event(
        self, ts: datetime, code: str, info: dict, year: int
    ) -> RawEvent:
        """Create a displacement crisis event for a country of origin."""
        name = info["name"]
        region = REGION_MAP.get(code, "")
        region_str = f" in {region}" if region else ""

        parts = []
        if info["refugees"] > 0:
            parts.append(f"{info['refugees']:,} refugees abroad")
        if info["idps"] > 0:
            parts.append(f"{info['idps']:,} internally displaced")
        if info["asylum_seekers"] > 0:
            parts.append(f"{info['asylum_seekers']:,} asylum seekers")
        if info["returned"] > 0:
            parts.append(f"{info['returned']:,} returned refugees")

        total = info["refugees"] + info["asylum_seekers"] + info["idps"]
        severity = ""
        if total > 5_000_000:
            severity = "Major displacement crisis"
        elif total > 1_000_000:
            severity = "Large-scale displacement"
        elif total > 100_000:
            severity = "Significant displacement"
        else:
            severity = "Ongoing displacement"

        text = (
            f"[Refugees] {severity} from {name}{region_str} ({year}): "
            f"{', '.join(parts)}. Total displaced: {total:,}"
        )
        return RawEvent(
            timestamp=ts,
            source="unhcr:refugees",
            text=text,
        )

    def _make_asylum_event(
        self, ts: datetime, code: str, info: dict, year: int
    ) -> RawEvent:
        """Create a refugee hosting event for an asylum country."""
        name = info["name"]
        region = REGION_MAP.get(code, "")
        region_str = f" ({region})" if region else ""

        hosted = info["refugees_hosted"]
        asylum = info["asylum_seekers_hosted"]

        asylum_str = f" Plus {asylum:,} asylum seekers pending." if asylum > 0 else ""

        text = (
            f"[Refugees] {name}{region_str} hosting {hosted:,} refugees ({year}).{asylum_str} "
            f"Major refugee host country"
        )
        return RawEvent(
            timestamp=ts,
            source="unhcr:refugees",
            text=text,
        )

    @staticmethod
    def _safe_int(val) -> int:
        """Safely convert to int, defaulting to 0."""
        if val is None:
            return 0
        try:
            return int(val)
        except (ValueError, TypeError):
            return 0

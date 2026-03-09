"""Global disease surveillance — COVID-19 (OWID) + WHO GHO indicators.

Two complementary data sources:
1. OWID COVID-19 data (CSV) — daily, by country, 2020-2023+
   Comprehensive: cases, deaths, vaccinations, testing, hospitalizations.
   This is CRITICAL data for a world predictor — COVID reshaped everything.

2. WHO GHO API — annual, by country, endemic diseases
   Malaria, TB, HIV, cholera — the persistent global disease burden.
   Free API, no key needed.
"""

import io
import csv
import time
import requests
from datetime import datetime, timedelta
from typing import Optional

from .base import RawEvent, BaseSource
from . import register


# ── OWID COVID-19 ──────────────────────────────────────────────────────────

OWID_COVID_URL = (
    "https://raw.githubusercontent.com/owid/covid-19-data/"
    "master/public/data/owid-covid-data.csv"
)

# Countries to track for COVID (major countries + representative per region)
COVID_COUNTRIES = {
    "United States", "China", "India", "Brazil", "Russia",
    "United Kingdom", "France", "Germany", "Japan", "South Korea",
    "Italy", "Spain", "Canada", "Australia", "Mexico",
    "South Africa", "Nigeria", "Indonesia", "Turkey", "Argentina",
    "Sweden", "Norway", "Israel", "Saudi Arabia", "Egypt",
    "Thailand", "Vietnam", "Poland", "Ukraine", "Colombia",
    "World",  # Global aggregate
}

# Map OWID locations to regions for narrative context
COUNTRY_REGIONS = {
    "United States": "North America",
    "Canada": "North America",
    "Mexico": "Central America",
    "Brazil": "South America",
    "Argentina": "South America",
    "Colombia": "South America",
    "United Kingdom": "Western Europe",
    "France": "Western Europe",
    "Germany": "Western Europe",
    "Italy": "Southern Europe",
    "Spain": "Southern Europe",
    "Sweden": "Northern Europe",
    "Norway": "Northern Europe",
    "Poland": "Eastern Europe",
    "Ukraine": "Eastern Europe",
    "Russia": "Eastern Europe",
    "Turkey": "Middle East",
    "Israel": "Middle East",
    "Saudi Arabia": "Middle East",
    "Egypt": "North Africa",
    "Nigeria": "West Africa",
    "South Africa": "Sub-Saharan Africa",
    "China": "East Asia",
    "Japan": "East Asia",
    "South Korea": "East Asia",
    "India": "South Asia",
    "Indonesia": "Southeast Asia",
    "Thailand": "Southeast Asia",
    "Vietnam": "Southeast Asia",
    "Australia": "Oceania",
    "World": "Global",
}


def _covid_wave_context(date: datetime) -> str:
    """Add COVID wave context based on date."""
    if date < datetime(2020, 6, 1):
        return "Initial pandemic wave"
    elif date < datetime(2020, 11, 1):
        return "Post-first-wave period"
    elif date < datetime(2021, 3, 1):
        return "Alpha wave"
    elif date < datetime(2021, 7, 1):
        return "Delta emergence"
    elif date < datetime(2021, 12, 1):
        return "Delta wave"
    elif date < datetime(2022, 4, 1):
        return "Omicron wave"
    elif date < datetime(2022, 10, 1):
        return "Omicron sub-variant period"
    elif date < datetime(2023, 3, 1):
        return "Late pandemic period"
    else:
        return "Post-emergency phase"


# ── WHO GHO ────────────────────────────────────────────────────────────────

WHO_GHO_URL = "https://ghoapi.azureedge.net/api/{indicator}"

# (indicator_code, disease_name, unit, narrative_template)
WHO_INDICATORS = [
    (
        "MALARIA_EST_INCIDENCE",
        "Malaria",
        "per 1,000 population",
        "Endemic disease burden in {region}",
    ),
    (
        "TB_e_inc_num",
        "Tuberculosis",
        "estimated incident cases",
        "TB burden in {region}",
    ),
    (
        "HIV_0000000001",
        "HIV",
        "prevalence (% of population aged 15-49)",
        "HIV/AIDS impact in {region}",
    ),
    (
        "CHOLERA_0000000001",
        "Cholera",
        "reported cases",
        "Waterborne disease in {region}",
    ),
]

# WHO GHO country codes -> names and regions (ISO3)
WHO_COUNTRIES = {
    "USA": ("United States", "North America"),
    "GBR": ("United Kingdom", "Western Europe"),
    "FRA": ("France", "Western Europe"),
    "DEU": ("Germany", "Western Europe"),
    "ITA": ("Italy", "Southern Europe"),
    "ESP": ("Spain", "Southern Europe"),
    "SWE": ("Sweden", "Northern Europe"),
    "BRA": ("Brazil", "South America"),
    "IND": ("India", "South Asia"),
    "CHN": ("China", "East Asia"),
    "JPN": ("Japan", "East Asia"),
    "RUS": ("Russia", "Eastern Europe"),
    "ZAF": ("South Africa", "Sub-Saharan Africa"),
    "NGA": ("Nigeria", "West Africa"),
    "KEN": ("Kenya", "East Africa"),
    "ETH": ("Ethiopia", "East Africa"),
    "COD": ("Democratic Republic of the Congo", "Central Africa"),
    "TZA": ("Tanzania", "East Africa"),
    "UGA": ("Uganda", "East Africa"),
    "MOZ": ("Mozambique", "Southern Africa"),
    "IDN": ("Indonesia", "Southeast Asia"),
    "THA": ("Thailand", "Southeast Asia"),
    "VNM": ("Vietnam", "Southeast Asia"),
    "MMR": ("Myanmar", "Southeast Asia"),
    "PAK": ("Pakistan", "South Asia"),
    "BGD": ("Bangladesh", "South Asia"),
    "AFG": ("Afghanistan", "Central Asia"),
    "MEX": ("Mexico", "Central America"),
    "COL": ("Colombia", "South America"),
    "PER": ("Peru", "South America"),
    "EGY": ("Egypt", "North Africa"),
    "SDN": ("Sudan", "North Africa"),
}


def _format_who_value(value: float, unit: str) -> str:
    """Format WHO indicator values for readability."""
    if "prevalence" in unit or "per 1,000" in unit:
        return f"{value:.1f} {unit}"
    elif value >= 1_000_000:
        return f"{value / 1_000_000:.1f} million {unit}"
    elif value >= 1_000:
        return f"{value / 1_000:.0f}K {unit}"
    else:
        return f"{value:,.0f} {unit}"


def _malaria_severity(value: float) -> str:
    """Describe malaria incidence severity."""
    if value > 200:
        return "Very high malaria burden"
    elif value > 100:
        return "High malaria burden"
    elif value > 50:
        return "Moderate malaria burden"
    elif value > 10:
        return "Low malaria burden"
    else:
        return "Minimal malaria transmission"


@register("disease_outbreaks")
class DiseaseOutbreakSource(BaseSource):
    """Global disease surveillance — OWID COVID + WHO GHO endemic diseases."""

    def __init__(self, include_covid: bool = True, include_who: bool = True):
        self.include_covid = include_covid
        self.include_who = include_who

    @property
    def name(self) -> str:
        return "disease_outbreaks"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []

        # 1) OWID COVID-19 data (daily, 2020+)
        if self.include_covid and end >= datetime(2020, 1, 1):
            try:
                covid_start = max(start, datetime(2020, 1, 1))
                covid_events = self._fetch_covid(covid_start, end)
                events.extend(covid_events)
                print(f"  COVID-19 (OWID): {len(covid_events)} events")
            except Exception as e:
                print(f"  COVID-19 error: {e}")

        # 2) WHO GHO endemic diseases (annual)
        if self.include_who:
            try:
                who_events = self._fetch_who_gho(start, end)
                events.extend(who_events)
                print(f"  WHO GHO diseases: {len(who_events)} events")
            except Exception as e:
                print(f"  WHO GHO error: {e}")

        return events

    # ── COVID-19 via OWID ──────────────────────────────────────────────

    def _fetch_covid(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch OWID COVID CSV and produce weekly summaries per country.

        The full OWID CSV is ~300MB. We stream it and filter as we parse,
        emitting one event per country per week to keep volume manageable.
        """
        print("  Downloading OWID COVID CSV (may take a moment)...")

        resp = requests.get(OWID_COVID_URL, timeout=300, stream=True, headers={
            "User-Agent": "LoomProject/1.0 (research)",
        })
        resp.raise_for_status()

        # Accumulate weekly data per country
        # Key: (country, week_start_str) -> aggregated dict
        weekly: dict[tuple[str, str], dict] = {}

        reader = csv.DictReader(io.StringIO(resp.text))

        for row in reader:
            location = row.get("location", "")
            if location not in COVID_COUNTRIES:
                continue

            date_str = row.get("date", "")
            if not date_str:
                continue

            try:
                dt = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                continue

            if dt < start or dt >= end:
                continue

            # Compute ISO week start (Monday) for weekly aggregation
            week_start = dt - timedelta(days=dt.weekday())
            week_key = (location, week_start.strftime("%Y-%m-%d"))

            if week_key not in weekly:
                weekly[week_key] = {
                    "location": location,
                    "week_start": week_start,
                    "new_cases": 0,
                    "new_deaths": 0,
                    "days": 0,
                    # Keep last-seen for cumulative fields
                    "total_cases": 0,
                    "total_deaths": 0,
                    "people_vaccinated_per_hundred": 0,
                    "people_fully_vaccinated_per_hundred": 0,
                    "hosp_patients_per_million": 0,
                    "positive_rate": 0,
                    "population": 0,
                }

            entry = weekly[week_key]
            entry["days"] += 1

            # Sum daily fields
            try:
                nc = float(row.get("new_cases", 0) or 0)
                entry["new_cases"] += nc
            except (ValueError, TypeError):
                pass

            try:
                nd = float(row.get("new_deaths", 0) or 0)
                entry["new_deaths"] += nd
            except (ValueError, TypeError):
                pass

            # Use latest value for cumulative fields
            for field in [
                "total_cases", "total_deaths",
                "people_vaccinated_per_hundred",
                "people_fully_vaccinated_per_hundred",
                "hosp_patients_per_million",
                "positive_rate", "population",
            ]:
                try:
                    val = float(row.get(field, 0) or 0)
                    if val > 0:
                        entry[field] = val
                except (ValueError, TypeError):
                    pass

        # Convert weekly aggregates to events
        events = []
        for key in sorted(weekly.keys()):
            entry = weekly[key]
            location = entry["location"]
            week_start = entry["week_start"]

            new_cases = int(entry["new_cases"])
            new_deaths = int(entry["new_deaths"])

            # Skip weeks with no activity
            if new_cases == 0 and new_deaths == 0:
                continue

            region = COUNTRY_REGIONS.get(location, "")
            wave = _covid_wave_context(week_start)
            vacc_pct = entry["people_fully_vaccinated_per_hundred"]

            # Format numbers
            if new_cases >= 1_000_000:
                cases_str = f"{new_cases / 1_000_000:.1f}M"
            elif new_cases >= 1_000:
                cases_str = f"{new_cases / 1_000:.0f}K"
            else:
                cases_str = f"{new_cases:,}"

            deaths_str = f"{new_deaths:,}"

            text = (
                f"[Disease] COVID-19 in {location}: {cases_str} new cases, "
                f"{deaths_str} deaths (week of {week_start.strftime('%Y-%m-%d')})"
            )

            if vacc_pct > 0:
                text += f". {vacc_pct:.1f}% fully vaccinated"

            text += f". {wave} in {region}" if region else f". {wave}"

            events.append(RawEvent(
                timestamp=week_start,
                source="disease:covid19",
                text=text,
            ))

        return events

    # ── WHO GHO API ────────────────────────────────────────────────────

    def _fetch_who_gho(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch WHO Global Health Observatory indicators."""
        events = []
        start_year = start.year
        end_year = end.year

        for indicator_code, disease_name, unit, narrative_template in WHO_INDICATORS:
            try:
                ind_events = self._fetch_gho_indicator(
                    indicator_code, disease_name, unit,
                    narrative_template, start_year, end_year,
                )
                events.extend(ind_events)
                print(f"    WHO {disease_name}: {len(ind_events)} data points")
            except Exception as e:
                print(f"    WHO {disease_name} error: {e}")
            time.sleep(0.5)

        return events

    def _fetch_gho_indicator(
        self,
        indicator_code: str,
        disease_name: str,
        unit: str,
        narrative_template: str,
        start_year: int,
        end_year: int,
    ) -> list[RawEvent]:
        """Fetch a single WHO GHO indicator for all tracked countries."""
        url = WHO_GHO_URL.format(indicator=indicator_code)

        params = {
            "$filter": (
                f"TimeDim ge {start_year} and TimeDim le {end_year}"
            ),
        }

        resp = requests.get(
            url, params=params, timeout=60,
            headers={"User-Agent": "LoomProject/1.0 (research)"},
        )

        if resp.status_code != 200:
            print(f"    WHO GHO {indicator_code}: status {resp.status_code}")
            return []

        data = resp.json()
        records = data.get("value", [])

        events = []
        for record in records:
            spatial_dim = record.get("SpatialDim", "")

            # Filter to our tracked countries
            country_info = WHO_COUNTRIES.get(spatial_dim)
            if not country_info:
                continue

            country_name, region = country_info
            time_dim = record.get("TimeDim")
            numeric_value = record.get("NumericValue")

            if time_dim is None or numeric_value is None:
                continue

            try:
                year = int(time_dim)
                value = float(numeric_value)
            except (ValueError, TypeError):
                continue

            ts = datetime(year, 7, 1)  # Mid-year for annual data
            value_str = _format_who_value(value, unit)
            context = narrative_template.format(region=region)

            # Add severity context for malaria
            severity = ""
            if disease_name == "Malaria" and "per 1,000" in unit:
                severity = f". {_malaria_severity(value)}"

            text = (
                f"[Disease] {disease_name} in {country_name}: "
                f"{value_str} ({year}). {context}{severity}"
            )

            events.append(RawEvent(
                timestamp=ts,
                source=f"disease:{disease_name.lower()}",
                text=text,
            ))

        return events

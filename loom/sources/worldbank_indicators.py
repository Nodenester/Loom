"""World Bank Development Indicators — global macroeconomic data.

API: https://api.worldbank.org/v2/
Free, no key needed. Annual data for 40+ countries.

Covers: GDP growth, inflation, unemployment, current account balance,
trade as % of GDP, population, GDP per capita.
"""

import time
import requests
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# (indicator_code, short_name, human_name, description_template)
# description_template uses {country} and {region} placeholders
INDICATORS = [
    (
        "NY.GDP.MKTP.KD.ZG",
        "gdp_growth",
        "GDP growth rate",
        "Economic expansion in {region}",
    ),
    (
        "FP.CPI.TOTL.ZG",
        "inflation",
        "Inflation rate",
        "Consumer price changes in {region}",
    ),
    (
        "SL.UEM.TOTL.ZS",
        "unemployment",
        "Unemployment rate",
        "Labor market conditions in {region}",
    ),
    (
        "BN.CAB.XOKA.GD.ZS",
        "current_account",
        "Current account balance (% of GDP)",
        "External balance in {region}",
    ),
    (
        "NE.TRD.GNFS.ZS",
        "trade_gdp",
        "Trade (% of GDP)",
        "Trade openness in {region}",
    ),
    (
        "SP.POP.TOTL",
        "population",
        "Population",
        "Demographic trends in {region}",
    ),
    (
        "NY.GDP.PCAP.CD",
        "gdp_per_capita",
        "GDP per capita (current USD)",
        "Living standards in {region}",
    ),
]

# ISO2 code -> (full name, region)
COUNTRIES = {
    "US": ("United States", "North America"),
    "CN": ("China", "East Asia"),
    "JP": ("Japan", "East Asia"),
    "DE": ("Germany", "Western Europe"),
    "GB": ("United Kingdom", "Western Europe"),
    "FR": ("France", "Western Europe"),
    "IN": ("India", "South Asia"),
    "BR": ("Brazil", "South America"),
    "RU": ("Russia", "Eastern Europe"),
    "CA": ("Canada", "North America"),
    "KR": ("South Korea", "East Asia"),
    "AU": ("Australia", "Oceania"),
    "MX": ("Mexico", "Central America"),
    "ID": ("Indonesia", "Southeast Asia"),
    "TR": ("Turkey", "Middle East"),
    "SA": ("Saudi Arabia", "Middle East"),
    "NL": ("Netherlands", "Western Europe"),
    "CH": ("Switzerland", "Western Europe"),
    "SE": ("Sweden", "Northern Europe"),
    "NO": ("Norway", "Northern Europe"),
    "PL": ("Poland", "Eastern Europe"),
    "TH": ("Thailand", "Southeast Asia"),
    "ZA": ("South Africa", "Sub-Saharan Africa"),
    "EG": ("Egypt", "North Africa"),
    "NG": ("Nigeria", "West Africa"),
    "AR": ("Argentina", "South America"),
    "CO": ("Colombia", "South America"),
    "PH": ("Philippines", "Southeast Asia"),
    "MY": ("Malaysia", "Southeast Asia"),
    "VN": ("Vietnam", "Southeast Asia"),
    "BD": ("Bangladesh", "South Asia"),
    "PK": ("Pakistan", "South Asia"),
    "CL": ("Chile", "South America"),
    "IL": ("Israel", "Middle East"),
    "AE": ("United Arab Emirates", "Middle East"),
    "UA": ("Ukraine", "Eastern Europe"),
    "SG": ("Singapore", "Southeast Asia"),
    "DK": ("Denmark", "Northern Europe"),
    "FI": ("Finland", "Northern Europe"),
    "IE": ("Ireland", "Western Europe"),
}


def _format_value(value: float, short_name: str) -> str:
    """Format a value based on indicator type."""
    if short_name == "population":
        if value >= 1_000_000_000:
            return f"{value / 1_000_000_000:.2f} billion"
        elif value >= 1_000_000:
            return f"{value / 1_000_000:.1f} million"
        else:
            return f"{value:,.0f}"
    elif short_name == "gdp_per_capita":
        return f"${value:,.0f}"
    elif short_name in ("gdp_growth", "inflation", "unemployment", "current_account", "trade_gdp"):
        return f"{value:.1f}%"
    else:
        return f"{value:,.2f}"


def _describe_level(value: float, short_name: str) -> str:
    """Add a qualitative descriptor based on the value and indicator."""
    if short_name == "inflation":
        if value > 20:
            return "Very high inflation"
        elif value > 10:
            return "High inflation"
        elif value > 5:
            return "Elevated inflation"
        elif value < 0:
            return "Deflation"
        else:
            return "Moderate inflation"
    elif short_name == "gdp_growth":
        if value > 5:
            return "Strong economic growth"
        elif value > 2:
            return "Moderate economic growth"
        elif value > 0:
            return "Sluggish growth"
        else:
            return "Economic contraction"
    elif short_name == "unemployment":
        if value > 15:
            return "Very high unemployment"
        elif value > 8:
            return "High unemployment"
        elif value < 4:
            return "Tight labor market"
        else:
            return "Moderate unemployment"
    return ""


@register("worldbank")
class WorldBankSource(BaseSource):
    """World Bank development indicators — global macroeconomic data."""

    BASE_URL = "https://api.worldbank.org/v2/country/{country}/indicator/{indicator}"

    @property
    def name(self) -> str:
        return "worldbank"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        start_year = start.year
        end_year = end.year

        # Batch countries into semicolon-separated groups for fewer API calls
        country_codes = list(COUNTRIES.keys())
        # World Bank API accepts semicolon-separated country codes
        country_batch = ";".join(country_codes)

        for indicator_code, short_name, human_name, desc_template in INDICATORS:
            try:
                ind_events = self._fetch_indicator(
                    country_batch, indicator_code, short_name,
                    human_name, desc_template, start_year, end_year,
                    start, end,
                )
                events.extend(ind_events)
                print(f"  World Bank {short_name}: {len(ind_events)} data points")
            except Exception as e:
                print(f"  World Bank error for {short_name}: {e}")
            time.sleep(0.3)

        return events

    def _fetch_indicator(
        self,
        country_batch: str,
        indicator_code: str,
        short_name: str,
        human_name: str,
        desc_template: str,
        start_year: int,
        end_year: int,
        start: datetime,
        end: datetime,
    ) -> list[RawEvent]:
        """Fetch a single indicator for all countries at once."""
        url = self.BASE_URL.format(country=country_batch, indicator=indicator_code)
        params = {
            "date": f"{start_year}:{end_year}",
            "format": "json",
            "per_page": 1000,
        }

        events = []
        page = 1

        while True:
            params["page"] = page
            try:
                resp = requests.get(url, params=params, timeout=60, headers={
                    "User-Agent": "LoomProject/1.0 (research)",
                })
                if resp.status_code != 200:
                    print(f"    World Bank API status {resp.status_code} for {short_name}")
                    break
                data = resp.json()
            except requests.exceptions.RequestException as e:
                print(f"    World Bank request error for {short_name}: {e}")
                break
            except ValueError:
                print(f"    World Bank JSON decode error for {short_name}")
                break

            # World Bank API returns [metadata, data_array]
            if not isinstance(data, list) or len(data) < 2:
                break

            metadata = data[0]
            records = data[1]

            if not records:
                break

            for record in records:
                value = record.get("value")
                if value is None:
                    continue

                country_code = record.get("countryiso3code", "")
                country_id = record.get("country", {}).get("id", "")
                date_str = record.get("date", "")

                if not date_str:
                    continue

                # Map the 2-letter country ID to our lookup
                country_info = COUNTRIES.get(country_id)
                if not country_info:
                    # Try to find by iterating (some API responses use 3-letter codes)
                    continue

                country_name, region = country_info

                # Parse year — World Bank returns annual data as "2024"
                try:
                    year = int(date_str)
                    ts = datetime(year, 7, 1)  # Mid-year for annual data
                except ValueError:
                    continue

                if ts < start or ts >= end:
                    continue

                value_str = _format_value(value, short_name)
                level_desc = _describe_level(value, short_name)
                region_desc = desc_template.format(country=country_name, region=region)

                if level_desc:
                    text = (
                        f"[World Bank] {country_name}: {human_name} at "
                        f"{value_str} ({year}). {level_desc}. {region_desc}"
                    )
                else:
                    text = (
                        f"[World Bank] {country_name}: {human_name} at "
                        f"{value_str} ({year}). {region_desc}"
                    )

                events.append(RawEvent(
                    timestamp=ts,
                    source=f"worldbank:{short_name}",
                    text=text,
                ))

            # Check if there are more pages
            total_pages = metadata.get("pages", 1)
            if page >= total_pages:
                break
            page += 1
            time.sleep(0.3)

        return events

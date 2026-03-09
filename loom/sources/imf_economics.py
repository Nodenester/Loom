"""IMF Data API -- global macroeconomic indicators from the IMF DataMapper.

API: https://www.imf.org/external/datamapper/api/v1/
Free, no key needed. Annual data for ~60 major and emerging economies.

Covers: Real GDP growth, inflation, unemployment, current account balance,
government debt, GDP (current USD), GDP per capita, government revenue
and expenditure as % of GDP.

Complements World Bank data with IMF-specific forecasts and fiscal indicators.
"""

import time
import requests
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# (indicator_code, short_name, human_name, unit, is_percent)
INDICATORS = [
    ("NGDP_RPCH", "real_gdp_growth", "Real GDP growth rate", "%", True),
    ("PCPIPCH", "inflation", "Inflation rate (CPI)", "%", True),
    ("LUR", "unemployment", "Unemployment rate", "%", True),
    ("BCA_NGDPD", "current_account", "Current account balance", "% of GDP", True),
    ("GGXWDG_NGDP", "govt_debt", "Government gross debt", "% of GDP", True),
    ("NGDPD", "gdp_usd", "GDP current prices", "USD billions", False),
    ("NGDPDPC", "gdp_per_capita", "GDP per capita", "USD", False),
    ("GGR_NGDP", "govt_revenue", "Government revenue", "% of GDP", True),
    ("GGX_NGDP", "govt_expenditure", "Government expenditure", "% of GDP", True),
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
    "TR": ("Turkey", "Western Asia"),
    "SA": ("Saudi Arabia", "Western Asia"),
    "NL": ("Netherlands", "Western Europe"),
    "CH": ("Switzerland", "Western Europe"),
    "SE": ("Sweden", "Northern Europe"),
    "NO": ("Norway", "Northern Europe"),
    "DK": ("Denmark", "Northern Europe"),
    "FI": ("Finland", "Northern Europe"),
    "PL": ("Poland", "Eastern Europe"),
    "TH": ("Thailand", "Southeast Asia"),
    "ZA": ("South Africa", "Southern Africa"),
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
    "IL": ("Israel", "Western Asia"),
    "AE": ("United Arab Emirates", "Western Asia"),
    "UA": ("Ukraine", "Eastern Europe"),
    "SG": ("Singapore", "Southeast Asia"),
    "IE": ("Ireland", "Western Europe"),
    "AT": ("Austria", "Western Europe"),
    "BE": ("Belgium", "Western Europe"),
    "PT": ("Portugal", "Western Europe"),
    "GR": ("Greece", "Southern Europe"),
    "CZ": ("Czechia", "Eastern Europe"),
    "HU": ("Hungary", "Eastern Europe"),
    "RO": ("Romania", "Eastern Europe"),
    "NZ": ("New Zealand", "Oceania"),
    "QA": ("Qatar", "Western Asia"),
    "KW": ("Kuwait", "Western Asia"),
    "KZ": ("Kazakhstan", "Central Asia"),
    "ET": ("Ethiopia", "East Africa"),
    "KE": ("Kenya", "East Africa"),
    "TZ": ("Tanzania", "East Africa"),
    "GH": ("Ghana", "West Africa"),
    "MA": ("Morocco", "North Africa"),
    "TN": ("Tunisia", "North Africa"),
    "DZ": ("Algeria", "North Africa"),
    "IQ": ("Iraq", "Western Asia"),
    "IR": ("Iran", "Western Asia"),
}

# IMF DataMapper uses ISO3-like codes internally but the API keys
# on country names can vary. We build a reverse lookup from the API response.
# The IMF API returns data keyed by country name or ISO code depending on endpoint.


def _format_value(value: float, short_name: str, unit: str) -> str:
    """Format a numeric value based on indicator type."""
    if short_name == "gdp_usd":
        if value >= 1000:
            return f"${value / 1000:.2f}T"
        return f"${value:.1f}B"
    elif short_name == "gdp_per_capita":
        return f"${value:,.0f}"
    elif "%" in unit:
        return f"{value:.1f}%"
    else:
        return f"{value:,.1f}"


def _describe_level(value: float, short_name: str) -> str:
    """Add a qualitative descriptor based on the value and indicator."""
    if short_name == "inflation":
        if value > 50:
            return "Severe inflation"
        elif value > 20:
            return "Very high inflation"
        elif value > 10:
            return "High inflation"
        elif value > 5:
            return "Elevated inflation"
        elif value < 0:
            return "Deflation"
        else:
            return "Moderate inflation"
    elif short_name == "real_gdp_growth":
        if value > 6:
            return "Rapid economic growth"
        elif value > 3:
            return "Strong economic growth"
        elif value > 1:
            return "Moderate growth"
        elif value > 0:
            return "Sluggish growth"
        else:
            return "Economic contraction"
    elif short_name == "unemployment":
        if value > 20:
            return "Very high unemployment"
        elif value > 10:
            return "High unemployment"
        elif value < 4:
            return "Tight labor market"
        else:
            return "Moderate unemployment"
    elif short_name == "govt_debt":
        if value > 100:
            return "Very high debt burden"
        elif value > 60:
            return "Elevated debt levels"
        elif value < 30:
            return "Low debt levels"
        else:
            return "Moderate debt levels"
    elif short_name == "current_account":
        if value > 5:
            return "Large surplus"
        elif value > 0:
            return "Surplus"
        elif value > -5:
            return "Moderate deficit"
        else:
            return "Large deficit"
    return ""


@register("imf")
class IMFEconomicsSource(BaseSource):
    """IMF DataMapper economic indicators for ~60 countries."""

    BASE_URL = "https://www.imf.org/external/datamapper/api/v1"

    @property
    def name(self) -> str:
        return "imf"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        start_year = start.year
        end_year = end.year

        for indicator_code, short_name, human_name, unit, is_pct in INDICATORS:
            try:
                ind_events = self._fetch_indicator(
                    indicator_code, short_name, human_name, unit,
                    start_year, end_year, start, end,
                )
                events.extend(ind_events)
                print(f"  IMF {short_name}: {len(ind_events)} data points")
            except Exception as e:
                print(f"  IMF error for {short_name}: {e}")
            time.sleep(0.5)

        return events

    def _fetch_indicator(
        self,
        indicator_code: str,
        short_name: str,
        human_name: str,
        unit: str,
        start_year: int,
        end_year: int,
        start: datetime,
        end: datetime,
    ) -> list[RawEvent]:
        """Fetch a single indicator for all years from the IMF DataMapper API."""
        # The IMF DataMapper API returns all countries for a given indicator
        # Format: /api/v1/{indicator}?periods={year1},{year2},...
        periods = ",".join(str(y) for y in range(start_year, end_year + 1))
        url = f"{self.BASE_URL}/{indicator_code}?periods={periods}"

        try:
            resp = requests.get(url, timeout=60, headers={
                "User-Agent": "LoomProject/1.0 (research)",
            })
            if resp.status_code != 200:
                print(f"    IMF API status {resp.status_code} for {indicator_code}")
                return []
            data = resp.json()
        except requests.exceptions.RequestException as e:
            print(f"    IMF request error for {indicator_code}: {e}")
            return []
        except ValueError:
            print(f"    IMF JSON decode error for {indicator_code}")
            return []

        events = []

        # The response structure: {"values": {indicator_code: {country: {year: value}}}}
        indicator_data = data.get("values", {}).get(indicator_code, {})
        if not indicator_data:
            return []

        for country_code, (country_name, region) in COUNTRIES.items():
            # IMF API may use different country key formats -- try several
            country_values = (
                indicator_data.get(country_code)
                or indicator_data.get(country_name)
                or {}
            )
            if not country_values:
                continue

            for year_str, value in country_values.items():
                try:
                    year = int(year_str)
                except (ValueError, TypeError):
                    continue

                if value is None:
                    continue

                try:
                    value = float(value)
                except (ValueError, TypeError):
                    continue

                ts = datetime(year, 7, 1)  # Mid-year for annual data
                if ts < start or ts >= end:
                    continue

                value_str = _format_value(value, short_name, unit)
                level_desc = _describe_level(value, short_name)

                if level_desc:
                    text = (
                        f"[IMF] {country_name}: {human_name} {value_str} ({year}). "
                        f"{human_name.split('(')[0].strip()} {value_str} of GDP. "
                        f"{level_desc} in {region}"
                    )
                else:
                    text = (
                        f"[IMF] {country_name}: {human_name} {value_str} ({year}). "
                        f"{region}"
                    )

                # Deduplicate the text -- avoid "Government gross debt 63.7% of GDP.
                # Government gross debt 63.7% of GDP." for non-GDP-ratio indicators
                if "% of GDP" in unit:
                    if level_desc:
                        text = (
                            f"[IMF] {country_name}: {human_name} {value_str} ({year}). "
                            f"{level_desc} in {region}"
                        )
                    else:
                        text = (
                            f"[IMF] {country_name}: {human_name} {value_str} ({year}). "
                            f"{region}"
                        )
                else:
                    if level_desc:
                        text = (
                            f"[IMF] {country_name}: {human_name} {value_str} ({year}). "
                            f"{level_desc} in {region}"
                        )
                    else:
                        text = (
                            f"[IMF] {country_name}: {human_name} at {value_str} ({year}). "
                            f"{region}"
                        )

                events.append(RawEvent(
                    timestamp=ts,
                    source=f"imf:{indicator_code}",
                    text=text,
                ))

        return events

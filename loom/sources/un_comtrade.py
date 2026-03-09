"""International trade flow data -- exports, imports, and trade balance.

Primary: UN Comtrade preview API for bilateral trade totals.
Fallback: World Bank trade indicators (more reliable, simpler API).

Both are free, no key needed. Annual data for ~40 major trading nations.

Covers: Total exports and imports of goods and services (current USD),
merchandise trade as % of GDP, trade balance calculations.
"""

import time
import requests
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# World Bank trade indicators (reliable fallback)
TRADE_INDICATORS = [
    ("NE.EXP.GNFS.CD", "exports", "Total exports of goods and services", "USD"),
    ("NE.IMP.GNFS.CD", "imports", "Total imports of goods and services", "USD"),
    ("TG.VAL.TOTL.GD.ZS", "trade_pct_gdp", "Merchandise trade", "% of GDP"),
]

# ISO2 code -> (full name, region, top_partners description)
COUNTRIES = {
    "US": ("United States", "North America", "China, Canada, Mexico"),
    "CN": ("China", "East Asia", "United States, Japan, South Korea"),
    "JP": ("Japan", "East Asia", "China, United States, South Korea"),
    "DE": ("Germany", "Western Europe", "China, Netherlands, United States"),
    "GB": ("United Kingdom", "Western Europe", "United States, Germany, China"),
    "FR": ("France", "Western Europe", "Germany, Belgium, Italy"),
    "IN": ("India", "South Asia", "China, United States, UAE"),
    "BR": ("Brazil", "South America", "China, United States, Argentina"),
    "RU": ("Russia", "Eastern Europe", "China, India, Turkey"),
    "CA": ("Canada", "North America", "United States, China, Mexico"),
    "KR": ("South Korea", "East Asia", "China, United States, Japan"),
    "AU": ("Australia", "Oceania", "China, Japan, South Korea"),
    "MX": ("Mexico", "Central America", "United States, China, Canada"),
    "ID": ("Indonesia", "Southeast Asia", "China, United States, Japan"),
    "TR": ("Turkey", "Western Asia", "Germany, Russia, China"),
    "SA": ("Saudi Arabia", "Western Asia", "China, India, Japan"),
    "NL": ("Netherlands", "Western Europe", "Germany, Belgium, United States"),
    "CH": ("Switzerland", "Western Europe", "Germany, United States, Italy"),
    "SE": ("Sweden", "Northern Europe", "Germany, Norway, Netherlands"),
    "NO": ("Norway", "Northern Europe", "United Kingdom, Germany, Sweden"),
    "DK": ("Denmark", "Northern Europe", "Germany, Sweden, Norway"),
    "FI": ("Finland", "Northern Europe", "Germany, Sweden, Netherlands"),
    "PL": ("Poland", "Eastern Europe", "Germany, Czechia, France"),
    "TH": ("Thailand", "Southeast Asia", "China, United States, Japan"),
    "ZA": ("South Africa", "Southern Africa", "China, Germany, United States"),
    "EG": ("Egypt", "North Africa", "China, Saudi Arabia, United States"),
    "NG": ("Nigeria", "West Africa", "India, Spain, Netherlands"),
    "AR": ("Argentina", "South America", "Brazil, China, United States"),
    "CO": ("Colombia", "South America", "United States, China, Mexico"),
    "PH": ("Philippines", "Southeast Asia", "China, Japan, United States"),
    "MY": ("Malaysia", "Southeast Asia", "Singapore, China, United States"),
    "VN": ("Vietnam", "Southeast Asia", "United States, China, South Korea"),
    "SG": ("Singapore", "Southeast Asia", "China, Malaysia, United States"),
    "AE": ("United Arab Emirates", "Western Asia", "India, China, Saudi Arabia"),
    "IE": ("Ireland", "Western Europe", "United States, United Kingdom, Belgium"),
    "IL": ("Israel", "Western Asia", "United States, China, United Kingdom"),
    "CL": ("Chile", "South America", "China, United States, Japan"),
    "BD": ("Bangladesh", "South Asia", "United States, Germany, United Kingdom"),
    "PK": ("Pakistan", "South Asia", "China, UAE, Saudi Arabia"),
    "UA": ("Ukraine", "Eastern Europe", "Poland, Romania, Turkey"),
}


def _format_usd(value: float) -> str:
    """Format a USD value to human-readable form."""
    if value >= 1e12:
        return f"${value / 1e12:.1f}T"
    elif value >= 1e9:
        return f"${value / 1e9:.1f}B"
    elif value >= 1e6:
        return f"${value / 1e6:.0f}M"
    else:
        return f"${value:,.0f}"


def _describe_trade_profile(exports: float, imports: float) -> str:
    """Describe the trade balance profile."""
    if exports <= 0 or imports <= 0:
        return ""
    balance = exports - imports
    ratio = abs(balance) / max(exports, imports)
    if balance > 0:
        if ratio > 0.3:
            return "Major trade surplus economy"
        elif ratio > 0.1:
            return "Trade surplus economy"
        else:
            return "Roughly balanced trade with slight surplus"
    else:
        if ratio > 0.3:
            return "Large trade deficit"
        elif ratio > 0.1:
            return "Trade deficit economy"
        else:
            return "Roughly balanced trade with slight deficit"


@register("trade_flows")
class TradeFlowsSource(BaseSource):
    """International trade flows via World Bank API with UN Comtrade fallback."""

    WB_URL = "https://api.worldbank.org/v2/country/{countries}/indicator/{indicator}"

    @property
    def name(self) -> str:
        return "trade_flows"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        start_year = start.year
        end_year = end.year

        # Fetch exports and imports from World Bank, then combine
        country_data = {}  # {(country_code, year): {"exports": ..., "imports": ..., ...}}

        country_batch = ";".join(COUNTRIES.keys())

        for indicator_code, short_name, human_name, unit in TRADE_INDICATORS:
            try:
                records = self._fetch_worldbank(
                    country_batch, indicator_code, start_year, end_year
                )
                for code, year, value in records:
                    key = (code, year)
                    if key not in country_data:
                        country_data[key] = {}
                    country_data[key][short_name] = value
                print(f"  Trade {short_name}: {len(records)} data points")
            except Exception as e:
                print(f"  Trade error for {short_name}: {e}")
            time.sleep(0.5)

        # Generate combined narrative events
        for (country_code, year), data in sorted(country_data.items()):
            ts = datetime(year, 7, 1)  # Mid-year for annual data
            if ts < start or ts >= end:
                continue

            country_info = COUNTRIES.get(country_code)
            if not country_info:
                continue
            country_name, region, top_partners = country_info

            exports = data.get("exports")
            imports = data.get("imports")
            trade_pct = data.get("trade_pct_gdp")

            # Build text narrative
            parts = []
            if exports is not None:
                parts.append(f"Total exports {_format_usd(exports)}")
            if imports is not None:
                parts.append(f"imports {_format_usd(imports)}")

            if exports is not None and imports is not None:
                balance = exports - imports
                balance_word = "surplus" if balance >= 0 else "deficit"
                parts.append(
                    f"Trade {balance_word} {_format_usd(abs(balance))}"
                )
                profile = _describe_trade_profile(exports, imports)
            else:
                profile = ""

            if trade_pct is not None:
                parts.append(f"Merchandise trade {trade_pct:.1f}% of GDP")

            if not parts:
                continue

            detail = ", ".join(parts)
            partners_str = f" Largest trading partners: {top_partners}." if top_partners else ""

            if profile:
                text = (
                    f"[Trade] {country_name}: {detail} ({year}).{partners_str} "
                    f"{profile} in {region}"
                )
            else:
                text = (
                    f"[Trade] {country_name}: {detail} ({year}).{partners_str} "
                    f"{region}"
                )

            events.append(RawEvent(
                timestamp=ts,
                source=f"trade:{country_code}",
                text=text,
            ))

        return events

    def _fetch_worldbank(
        self,
        country_batch: str,
        indicator_code: str,
        start_year: int,
        end_year: int,
    ) -> list[tuple[str, int, float]]:
        """Fetch a single World Bank indicator. Returns list of (country_code, year, value)."""
        url = self.WB_URL.format(countries=country_batch, indicator=indicator_code)
        params = {
            "date": f"{start_year}:{end_year}",
            "format": "json",
            "per_page": 1000,
        }

        results = []
        page = 1

        while True:
            params["page"] = page
            try:
                resp = requests.get(url, params=params, timeout=60, headers={
                    "User-Agent": "LoomProject/1.0 (research)",
                })
                if resp.status_code != 200:
                    print(f"    WB Trade API status {resp.status_code}")
                    break
                data = resp.json()
            except requests.exceptions.RequestException as e:
                print(f"    WB Trade request error: {e}")
                break
            except ValueError:
                print(f"    WB Trade JSON decode error")
                break

            # World Bank returns [metadata, records]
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

                country_id = record.get("country", {}).get("id", "")
                date_str = record.get("date", "")

                if not date_str or country_id not in COUNTRIES:
                    continue

                try:
                    year = int(date_str)
                    value = float(value)
                except (ValueError, TypeError):
                    continue

                results.append((country_id, year, value))

            total_pages = metadata.get("pages", 1)
            if page >= total_pages:
                break
            page += 1
            time.sleep(0.3)

        return results

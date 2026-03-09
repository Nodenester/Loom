"""International migration and remittance data.

Primary: World Bank migration and remittance indicators.
Supplementary: UN DESA migration stock data (if available).

Free, no key needed. Annual data for ~50 countries.

Covers: Net migration, personal remittances received and paid,
refugee populations (hosted and origin), stateless persons.

Complements UNHCR refugee data with broader migration patterns
including economic migration, remittance flows, and diaspora effects.
"""

import time
import requests
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# World Bank migration indicators
MIGRATION_INDICATORS = [
    (
        "SM.POP.NETM",
        "net_migration",
        "Net migration",
        "people",
        "Net population movement over 5-year period",
    ),
    (
        "BX.TRF.PWKR.CD.DT",
        "remittances_received",
        "Personal remittances received",
        "USD",
        "Inflows from diaspora workers abroad",
    ),
    (
        "BM.TRF.PWKR.CD.DT",
        "remittances_paid",
        "Personal remittances paid",
        "USD",
        "Outflows to workers' home countries",
    ),
    (
        "SM.POP.REFG",
        "refugees_hosted",
        "Refugee population hosted",
        "people",
        "Refugees by country of asylum",
    ),
    (
        "SM.POP.REFG.OR",
        "refugees_origin",
        "Refugee population by origin",
        "people",
        "Refugees by country of origin",
    ),
]

# ISO2 code -> (full name, region, migration_context)
COUNTRIES = {
    "US": ("United States", "North America", "Major immigration destination"),
    "CN": ("China", "East Asia", "Large emigrant diaspora"),
    "JP": ("Japan", "East Asia", "Low immigration, aging population"),
    "DE": ("Germany", "Western Europe", "Major European immigration hub"),
    "GB": ("United Kingdom", "Western Europe", "Immigration destination"),
    "FR": ("France", "Western Europe", "Immigration from North Africa"),
    "IN": ("India", "South Asia", "Largest remittance recipient globally"),
    "BR": ("Brazil", "South America", "Mixed migration patterns"),
    "RU": ("Russia", "Eastern Europe", "Immigration from Central Asia"),
    "CA": ("Canada", "North America", "Immigration-driven growth"),
    "KR": ("South Korea", "East Asia", "Growing immigration destination"),
    "AU": ("Australia", "Oceania", "Immigration-driven population growth"),
    "MX": ("Mexico", "Central America", "Transit and origin country"),
    "ID": ("Indonesia", "Southeast Asia", "Major labor emigration"),
    "TR": ("Turkey", "Western Asia", "Major refugee destination"),
    "SA": ("Saudi Arabia", "Western Asia", "Large migrant worker population"),
    "NL": ("Netherlands", "Western Europe", "Immigration destination"),
    "CH": ("Switzerland", "Western Europe", "High foreign-born share"),
    "SE": ("Sweden", "Northern Europe", "Refugee resettlement country"),
    "NO": ("Norway", "Northern Europe", "Immigration destination"),
    "DK": ("Denmark", "Northern Europe", "Immigration destination"),
    "PL": ("Poland", "Eastern Europe", "Ukrainian refugee host since 2022"),
    "TH": ("Thailand", "Southeast Asia", "Migrant worker destination"),
    "ZA": ("South Africa", "Southern Africa", "Regional migration hub"),
    "EG": ("Egypt", "North Africa", "Labor emigration to Gulf states"),
    "NG": ("Nigeria", "West Africa", "Large diaspora, major remittance flows"),
    "AR": ("Argentina", "South America", "Regional immigration destination"),
    "CO": ("Colombia", "South America", "Venezuelan refugee host"),
    "PH": ("Philippines", "Southeast Asia", "Major labor emigration, OFW remittances"),
    "MY": ("Malaysia", "Southeast Asia", "Migrant worker destination"),
    "VN": ("Vietnam", "Southeast Asia", "Growing labor emigration"),
    "BD": ("Bangladesh", "South Asia", "Major labor emigration to Gulf"),
    "PK": ("Pakistan", "South Asia", "Large diaspora, remittance dependent"),
    "CL": ("Chile", "South America", "Growing immigration destination"),
    "IL": ("Israel", "Western Asia", "Immigration-driven growth"),
    "AE": ("United Arab Emirates", "Western Asia", "Majority migrant worker population"),
    "UA": ("Ukraine", "Eastern Europe", "Major displacement since 2022"),
    "SG": ("Singapore", "Southeast Asia", "High foreign-born population"),
    "IE": ("Ireland", "Western Europe", "Immigration destination"),
    "AT": ("Austria", "Western Europe", "Immigration and refugee host"),
    "GR": ("Greece", "Southern Europe", "Migration transit route"),
    "HU": ("Hungary", "Eastern Europe", "Transit country"),
    "RO": ("Romania", "Eastern Europe", "Emigration to Western Europe"),
    "NZ": ("New Zealand", "Oceania", "Immigration-driven growth"),
    "QA": ("Qatar", "Western Asia", "Very high migrant worker share"),
    "KW": ("Kuwait", "Western Asia", "Large migrant worker population"),
    "KZ": ("Kazakhstan", "Central Asia", "Regional migration hub"),
    "ET": ("Ethiopia", "East Africa", "Refugee host and origin"),
    "KE": ("Kenya", "East Africa", "Refugee host, growing diaspora"),
    "GH": ("Ghana", "West Africa", "Emigration and transit country"),
    "MA": ("Morocco", "North Africa", "Emigration to Europe, remittances"),
    "TN": ("Tunisia", "North Africa", "Emigration to Europe"),
    "DZ": ("Algeria", "North Africa", "Diaspora in France"),
    "JO": ("Jordan", "Western Asia", "Major refugee host"),
    "LB": ("Lebanon", "Western Asia", "High refugee-to-population ratio"),
}


def _format_population(value: float) -> str:
    """Format a population number to human-readable form."""
    if abs(value) >= 1e6:
        return f"{value / 1e6:.1f} million"
    elif abs(value) >= 1e3:
        return f"{value / 1e3:.0f} thousand"
    else:
        return f"{value:,.0f}"


def _format_usd(value: float) -> str:
    """Format a USD amount to human-readable form."""
    if abs(value) >= 1e9:
        return f"${abs(value) / 1e9:.1f}B"
    elif abs(value) >= 1e6:
        return f"${abs(value) / 1e6:.0f}M"
    else:
        return f"${abs(value):,.0f}"


@register("migration")
class MigrationSource(BaseSource):
    """International migration and remittance data via World Bank API."""

    WB_URL = "https://api.worldbank.org/v2/country/{countries}/indicator/{indicator}"

    @property
    def name(self) -> str:
        return "migration"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        start_year = start.year
        end_year = end.year

        # Collect all indicator data per country per year
        country_data = {}  # {(country_code, year): {indicator: value}}

        country_batch = ";".join(COUNTRIES.keys())

        for indicator_code, short_name, human_name, unit, description in MIGRATION_INDICATORS:
            try:
                records = self._fetch_worldbank(
                    country_batch, indicator_code, start_year, end_year
                )
                for code, year, value in records:
                    key = (code, year)
                    if key not in country_data:
                        country_data[key] = {}
                    country_data[key][short_name] = value
                print(f"  Migration {short_name}: {len(records)} data points")
            except Exception as e:
                print(f"  Migration error for {short_name}: {e}")
            time.sleep(0.5)

        # Generate combined narrative events per country per year
        for (country_code, year), data in sorted(country_data.items()):
            ts = datetime(year, 7, 1)  # Mid-year for annual data
            if ts < start or ts >= end:
                continue

            country_info = COUNTRIES.get(country_code)
            if not country_info:
                continue
            country_name, region, context = country_info

            new_events = self._build_events(
                ts, country_code, country_name, region, context, year, data
            )
            events.extend(new_events)

        return events

    def _build_events(
        self,
        ts: datetime,
        country_code: str,
        country_name: str,
        region: str,
        context: str,
        year: int,
        data: dict,
    ) -> list[RawEvent]:
        """Build narrative events from collected indicator data for one country-year."""
        events = []
        parts = []

        net_mig = data.get("net_migration")
        remit_recv = data.get("remittances_received")
        remit_paid = data.get("remittances_paid")
        refugees = data.get("refugees_hosted")
        refugees_or = data.get("refugees_origin")

        # Net migration narrative
        if net_mig is not None:
            direction = "positive" if net_mig >= 0 else "negative"
            parts.append(f"Net migration {_format_population(net_mig)} ({direction})")

        # Remittances narrative
        if remit_recv is not None and remit_recv > 0:
            parts.append(f"Received {_format_usd(remit_recv)} in remittances")
        if remit_paid is not None and remit_paid > 0:
            parts.append(f"Sent {_format_usd(remit_paid)} in remittances to origin countries")

        # Refugee data
        if refugees is not None and refugees > 0:
            parts.append(f"{_format_population(refugees)} refugees hosted")
        if refugees_or is not None and refugees_or > 0:
            parts.append(f"{_format_population(refugees_or)} refugees originated")

        if not parts:
            return events

        detail = ". ".join(parts)
        text = (
            f"[Migration] {country_name}: {detail} ({year}). "
            f"{context} in {region}"
        )

        events.append(RawEvent(
            timestamp=ts,
            source=f"migration:{country_code}",
            text=text,
        ))

        # Also produce indicator-specific events for high-signal data
        if remit_recv is not None and remit_recv > 1e9:
            remit_text = (
                f"[Migration] {country_name}: Received {_format_usd(remit_recv)} "
                f"in personal remittances ({year}). "
                f"{self._describe_remittance_level(remit_recv)} in {region}"
            )
            events.append(RawEvent(
                timestamp=ts,
                source="migration:remittances",
                text=remit_text,
            ))

        if refugees is not None and refugees > 100_000:
            refugee_text = (
                f"[Migration] {country_name}: Hosting {_format_population(refugees)} "
                f"refugees ({year}). "
                f"{self._describe_refugee_level(refugees)} in {region}"
            )
            events.append(RawEvent(
                timestamp=ts,
                source="migration:refugees",
                text=refugee_text,
            ))

        return events

    def _describe_remittance_level(self, value: float) -> str:
        """Qualitative descriptor for remittance flows."""
        if value >= 50e9:
            return "Among the world's largest remittance recipients"
        elif value >= 20e9:
            return "Major remittance destination"
        elif value >= 5e9:
            return "Significant remittance inflows"
        elif value >= 1e9:
            return "Notable remittance recipient"
        return "Moderate remittance inflows"

    def _describe_refugee_level(self, value: float) -> str:
        """Qualitative descriptor for refugee populations."""
        if value >= 1e6:
            return "Major refugee host country"
        elif value >= 500_000:
            return "Large refugee population hosted"
        elif value >= 100_000:
            return "Significant refugee presence"
        return "Moderate refugee population"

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
                    print(f"    WB Migration API status {resp.status_code}")
                    break
                data = resp.json()
            except requests.exceptions.RequestException as e:
                print(f"    WB Migration request error: {e}")
                break
            except ValueError:
                print(f"    WB Migration JSON decode error")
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

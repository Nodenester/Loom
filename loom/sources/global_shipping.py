"""UN Comtrade — global merchandise trade flows between countries.

API: https://comtradeapi.un.org/public/v1/preview/ (free preview, no key)
The preview API has rate limits and returns limited rows, but works for
capturing major bilateral trade flows.

Also includes Baltic Dry Index via yfinance as a shipping cost proxy
(commented out — can enable if yfinance is available).

Tracks: bilateral trade volumes, trade balances, major trade routes.
Correlates with tariffs, trade wars, supply chain disruptions,
geopolitical tensions, and economic growth.
"""

import time
import requests
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# UN Comtrade reporter/partner codes for major trading nations
# See: https://comtradeapi.un.org/files/v1/app/reference/reporterAreas.json
COUNTRY_CODES = {
    "842": ("United States", "North America"),
    "156": ("China", "East Asia"),
    "276": ("Germany", "Europe"),
    "392": ("Japan", "East Asia"),
    "826": ("United Kingdom", "Europe"),
    "250": ("France", "Europe"),
    "380": ("Italy", "Europe"),
    "124": ("Canada", "North America"),
    "410": ("South Korea", "East Asia"),
    "356": ("India", "South Asia"),
    "076": ("Brazil", "South America"),
    "484": ("Mexico", "North America"),
    "036": ("Australia", "Oceania"),
    "528": ("Netherlands", "Europe"),
    "682": ("Saudi Arabia", "Middle East"),
    "643": ("Russia", "Eastern Europe"),
    "704": ("Vietnam", "Southeast Asia"),
    "764": ("Thailand", "Southeast Asia"),
    "360": ("Indonesia", "Southeast Asia"),
    "158": ("Taiwan", "East Asia"),
}

# Major bilateral trade pairs to track (reporter_code, partner_code)
# These represent the most important global trade relationships
TRADE_PAIRS = [
    ("842", "156"),  # US - China
    ("842", "484"),  # US - Mexico
    ("842", "124"),  # US - Canada
    ("842", "392"),  # US - Japan
    ("842", "276"),  # US - Germany
    ("842", "410"),  # US - South Korea
    ("842", "158"),  # US - Taiwan
    ("842", "356"),  # US - India
    ("156", "392"),  # China - Japan
    ("156", "410"),  # China - South Korea
    ("156", "036"),  # China - Australia
    ("156", "076"),  # China - Brazil
    ("156", "682"),  # China - Saudi Arabia
    ("156", "643"),  # China - Russia
    ("276", "156"),  # Germany - China
    ("276", "842"),  # Germany - US
    ("276", "250"),  # Germany - France
    ("392", "156"),  # Japan - China
    ("826", "842"),  # UK - US
    ("356", "156"),  # India - China
]


@register("comtrade")
class ComtradeSource(BaseSource):
    """Global merchandise trade flows from UN Comtrade."""

    PREVIEW_API = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"

    @property
    def name(self) -> str:
        return "comtrade"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch bilateral trade data for years in range."""
        events = []
        start_year = start.year
        end_year = end.year

        for year in range(start_year, end_year + 1):
            try:
                year_events = self._fetch_year(year)
                events.extend(year_events)
                print(f"  Comtrade {year}: {len(year_events)} events")
            except Exception as e:
                print(f"  Comtrade error {year}: {e}")
            # Generous delay — the preview API is rate-limited
            time.sleep(2)

        # Filter to the actual date range
        events = [e for e in events if start <= e.timestamp < end]
        return events

    def _fetch_year(self, year: int) -> list[RawEvent]:
        """Fetch trade data for all tracked bilateral pairs in a given year."""
        events = []
        ts = datetime(year, 7, 1)  # Mid-year for annual data

        for reporter_code, partner_code in TRADE_PAIRS:
            try:
                pair_events = self._fetch_pair(
                    reporter_code, partner_code, year, ts
                )
                events.extend(pair_events)
            except Exception as e:
                reporter_name = COUNTRY_CODES.get(reporter_code, (reporter_code,))[0]
                partner_name = COUNTRY_CODES.get(partner_code, (partner_code,))[0]
                print(f"    Comtrade {reporter_name}-{partner_name}: {e}")
            time.sleep(1.5)  # Rate limit: ~1 req/sec for preview

        return events

    def _fetch_pair(
        self, reporter_code: str, partner_code: str,
        year: int, ts: datetime
    ) -> list[RawEvent]:
        """Fetch import/export totals for a single country pair."""
        events = []
        reporter_name, reporter_region = COUNTRY_CODES.get(
            reporter_code, (reporter_code, "")
        )
        partner_name, partner_region = COUNTRY_CODES.get(
            partner_code, (partner_code, "")
        )

        # Fetch imports (M) and exports (X) separately
        for flow_code, flow_name in [("M", "imports"), ("X", "exports")]:
            params = {
                "reporterCode": reporter_code,
                "period": str(year),
                "partnerCode": partner_code,
                "flowCode": flow_code,
                "cmdCode": "TOTAL",  # Total merchandise
            }

            try:
                resp = requests.get(
                    self.PREVIEW_API, params=params, timeout=30,
                    headers={
                        "User-Agent": "LoomProject/1.0 (research)",
                        "Accept": "application/json",
                    }
                )
                if resp.status_code == 429:
                    print(f"    Comtrade rate limited, waiting...")
                    time.sleep(10)
                    continue
                if resp.status_code != 200:
                    continue
                data = resp.json()
            except Exception:
                continue

            records = data.get("data", [])
            if not records:
                continue

            for record in records:
                trade_value = record.get("primaryValue")
                if trade_value is None or trade_value == 0:
                    continue

                # Build the event text
                event = self._make_trade_event(
                    ts, reporter_name, reporter_region,
                    partner_name, partner_region,
                    flow_name, trade_value, year
                )
                events.append(event)

        # If we got both import and export, also generate a trade balance event
        if len(events) == 2:
            events.append(self._make_balance_event(
                ts, reporter_name, reporter_region,
                partner_name, partner_region,
                events, year
            ))

        return events

    def _make_trade_event(
        self, ts: datetime, reporter: str, reporter_region: str,
        partner: str, partner_region: str,
        flow: str, value: float, year: int
    ) -> RawEvent:
        """Create a trade flow event."""
        value_b = value / 1e9  # Convert to billions
        value_str = f"${value_b:,.1f}B" if value_b >= 1 else f"${value / 1e6:,.0f}M"

        if flow == "imports":
            route = f"{reporter} <- {partner}"
            direction = f"{reporter} imported {value_str} from {partner}"
        else:
            route = f"{reporter} -> {partner}"
            direction = f"{reporter} exported {value_str} to {partner}"

        # Trade route description
        route_desc = ""
        if reporter_region and partner_region and reporter_region != partner_region:
            route_desc = f" Trade route: {reporter_region} - {partner_region}."

        text = (
            f"[Trade flow] {direction} in {year}.{route_desc} "
            f"Global merchandise trade"
        )
        return RawEvent(
            timestamp=ts,
            source="trade:comtrade",
            text=text,
        )

    def _make_balance_event(
        self, ts: datetime, reporter: str, reporter_region: str,
        partner: str, partner_region: str,
        flow_events: list[RawEvent], year: int
    ) -> RawEvent:
        """Create a trade balance event from import/export pair."""
        # Parse values from previously created events text
        # We need the raw values — extract from the flow_events text
        # Simpler: just note the balance from the text hints
        import_text = flow_events[0].text
        export_text = flow_events[1].text

        # Extract dollar amounts from text
        import_val = self._extract_value(import_text)
        export_val = self._extract_value(export_text)

        if import_val is not None and export_val is not None:
            balance = export_val - import_val
            balance_b = abs(balance) / 1e9
            balance_str = f"${balance_b:,.1f}B"

            if balance < 0:
                text = (
                    f"[Trade flow] {reporter} trade deficit of {balance_str} "
                    f"with {partner} ({year}). Imports exceed exports"
                )
            else:
                text = (
                    f"[Trade flow] {reporter} trade surplus of {balance_str} "
                    f"with {partner} ({year}). Exports exceed imports"
                )
        else:
            text = (
                f"[Trade flow] {reporter}-{partner} bilateral trade ({year}). "
                f"Major global trade relationship"
            )

        return RawEvent(
            timestamp=ts,
            source="trade:comtrade",
            text=text,
        )

    @staticmethod
    def _extract_value(text: str) -> float | None:
        """Extract dollar value from event text like '$425.6B' or '$350M'."""
        import re
        match = re.search(r'\$([0-9,.]+)(B|M)', text)
        if match:
            num = float(match.group(1).replace(",", ""))
            multiplier = 1e9 if match.group(2) == "B" else 1e6
            return num * multiplier
        return None

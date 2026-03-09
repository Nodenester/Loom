"""FRED (Federal Reserve Economic Data) — key macroeconomic indicators."""

import os
import time
import requests
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# (series_id, human_name, description)
FRED_SERIES = [
    ("CPIAUCSL", "Consumer Price Index (CPI)", "Inflation measure"),
    ("UNRATE", "Unemployment Rate", "Labor market indicator"),
    ("FEDFUNDS", "Federal Funds Rate", "Central bank interest rate"),
    ("M2SL", "M2 Money Supply", "Broad money supply measure"),
    ("GDP", "Gross Domestic Product (GDP)", "Economic output"),
    ("GS10", "10-Year Treasury Yield", "Long-term interest rate benchmark"),
    ("GS2", "2-Year Treasury Yield", "Short-term interest rate benchmark"),
    ("T10Y2Y", "10Y-2Y Treasury Spread", "Yield curve indicator (negative = inversion)"),
    ("DTWEXBGS", "Trade-Weighted US Dollar Index", "USD strength measure"),
    ("DCOILWTICO", "WTI Crude Oil Price", "Energy price benchmark"),
    ("PCU2122212122210", "Gold Ore Producer Price Index", "Safe haven asset price proxy"),
    ("VIXCLS", "CBOE Volatility Index (VIX)", "Market fear gauge"),
    ("HOUST", "Housing Starts", "Residential construction indicator"),
    ("PAYEMS", "Nonfarm Payrolls", "Employment growth measure"),
    ("UMCSENT", "Consumer Sentiment Index", "Consumer confidence"),
    ("INDPRO", "Industrial Production Index", "Manufacturing activity"),
    ("RSAFS", "Advance Retail Sales", "Consumer spending"),
    ("PCE", "Personal Consumption Expenditures", "Consumer spending measure"),
    ("BOGMBASE", "Monetary Base", "Federal Reserve money creation"),
    ("JTSJOL", "Job Openings (JOLTS)", "Labor demand indicator"),
]


@register("fred")
class FREDSource(BaseSource):
    """FRED economic data series."""

    BASE_URL = "https://api.stlouisfed.org/fred/series/observations"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.environ.get("FRED_API_KEY")
        if not self.api_key or self.api_key == "your_fred_api_key_here":
            raise ValueError(
                "FRED API key required. Get free key at "
                "https://fred.stlouisfed.org/docs/api/api_key.html "
                "and set FRED_API_KEY in .env"
            )

    @property
    def name(self) -> str:
        return "fred"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        for series_id, human_name, description in FRED_SERIES:
            try:
                series_events = self._fetch_series(
                    series_id, human_name, description, start, end
                )
                events.extend(series_events)
            except Exception as e:
                print(f"  FRED error for {series_id}: {e}")
            time.sleep(0.2)
        return events

    def _fetch_series(
        self, series_id: str, human_name: str, description: str,
        start: datetime, end: datetime
    ) -> list[RawEvent]:
        params = {
            "series_id": series_id,
            "api_key": self.api_key,
            "file_type": "json",
            "observation_start": start.strftime("%Y-%m-%d"),
            "observation_end": end.strftime("%Y-%m-%d"),
            "sort_order": "asc",
        }

        resp = requests.get(self.BASE_URL, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        observations = data.get("observations", [])
        events = []
        prev_value = None

        for obs in observations:
            value_str = obs.get("value", ".")
            if value_str == ".":
                continue

            try:
                value = float(value_str)
            except ValueError:
                continue

            date_str = obs["date"]
            ts = datetime.strptime(date_str, "%Y-%m-%d")

            if prev_value and prev_value != 0:
                pct = (value - prev_value) / abs(prev_value) * 100
                direction = "up" if pct >= 0 else "down"
                change_str = f", {direction} {abs(pct):.1f}% from previous reading"
            else:
                change_str = ""

            text = f"US {human_name} at {value:,.1f}{change_str}. {description}"

            events.append(RawEvent(
                timestamp=ts,
                source="fred",
                text=text,
            ))
            prev_value = value

        return events

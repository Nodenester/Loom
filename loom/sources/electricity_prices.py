"""European electricity spot prices from energy-charts.info (Fraunhofer ISE).

Free API, no key needed. Provides day-ahead spot prices in EUR/MWh
for European bidding zones.

Primary source: energy-charts.info API (Fraunhofer ISE, comprehensive German/EU data)
Coverage: DE-LU, FR, SE1-SE4, NO1-NO5, DK1-DK2, AT, CH, NL, BE, PL, CZ, etc.

Electricity prices are a key economic signal — they correlate with industrial
activity, weather extremes, gas prices, renewable output, and geopolitical events.
"""

import time
import requests
import statistics
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# Bidding zones with human-readable names and regions
ZONES = {
    "DE-LU": ("Germany/Luxembourg", "Central Europe"),
    "FR": ("France", "Western Europe"),
    "AT": ("Austria", "Central Europe"),
    "CH": ("Switzerland", "Central Europe"),
    "NL": ("Netherlands", "Western Europe"),
    "BE": ("Belgium", "Western Europe"),
    "PL": ("Poland", "Eastern Europe"),
    "CZ": ("Czech Republic", "Central Europe"),
    "DK1": ("Denmark West", "Northern Europe"),
    "DK2": ("Denmark East", "Northern Europe"),
    "NO1": ("Norway South-East (Oslo)", "Northern Europe"),
    "NO2": ("Norway South-West", "Northern Europe"),
    "SE1": ("Sweden North (Luleå)", "Northern Europe"),
    "SE2": ("Sweden North-Central (Sundsvall)", "Northern Europe"),
    "SE3": ("Sweden Central (Stockholm)", "Northern Europe"),
    "SE4": ("Sweden South (Malmö)", "Northern Europe"),
    "IT-North": ("Italy North", "Southern Europe"),
    "ES": ("Spain", "Southern Europe"),
    "HU": ("Hungary", "Eastern Europe"),
}

# Default zones to fetch — major markets for broad coverage
DEFAULT_ZONES = ["DE-LU", "FR", "SE3", "NO1", "DK1", "PL", "ES"]


def _price_level(price_eur: float) -> str:
    """Classify day-ahead price level."""
    if price_eur < 0:
        return "Negative prices (surplus renewable generation)"
    elif price_eur < 20:
        return "Very low"
    elif price_eur < 50:
        return "Low"
    elif price_eur < 80:
        return "Moderate"
    elif price_eur < 150:
        return "High"
    elif price_eur < 300:
        return "Very high"
    else:
        return "Extreme (energy crisis levels)"


@register("electricity_prices")
class ElectricityPriceSource(BaseSource):
    """European electricity day-ahead spot prices from energy-charts.info."""

    BASE_URL = "https://api.energy-charts.info/price"

    def __init__(self, zones: list[str] | None = None):
        self.zones = zones or DEFAULT_ZONES

    @property
    def name(self) -> str:
        return "electricity_prices"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []

        for zone in self.zones:
            try:
                zone_events = self._fetch_zone(zone, start, end)
                events.extend(zone_events)
            except Exception as e:
                print(f"  Electricity error for {zone}: {e}")
            time.sleep(0.3)

        return events

    def _fetch_zone(self, zone: str, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch prices for a single zone, chunked into 90-day segments."""
        events = []
        current = start

        while current < end:
            chunk_end = min(current + timedelta(days=90), end)
            try:
                chunk_events = self._fetch_zone_chunk(zone, current, chunk_end)
                events.extend(chunk_events)
            except Exception as e:
                print(f"    {zone} chunk error {current.date()}: {e}")
            current = chunk_end
            time.sleep(0.3)

        return events

    def _fetch_zone_chunk(
        self, zone: str, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Fetch a single chunk of price data for one zone."""
        params = {
            "bzn": zone,
            "start": start.strftime("%Y-%m-%d"),
            "end": end.strftime("%Y-%m-%d"),
        }

        resp = requests.get(
            self.BASE_URL, params=params, timeout=60,
            headers={"User-Agent": "LoomProject/1.0 (research)"},
        )

        if resp.status_code == 404:
            return []  # No data for this zone/period
        resp.raise_for_status()
        data = resp.json()

        # energy-charts returns {"unix_seconds": [...], "price": [...]}
        timestamps = data.get("unix_seconds", [])
        prices = data.get("price", [])

        if not timestamps or not prices or len(timestamps) != len(prices):
            return []

        zone_name, region = ZONES.get(zone, (zone, "Europe"))

        # Aggregate hourly data into daily summaries
        daily_prices: dict[str, list[float]] = {}
        daily_ts: dict[str, datetime] = {}

        for i, unix_ts in enumerate(timestamps):
            price = prices[i]
            if price is None:
                continue

            dt = datetime.utcfromtimestamp(unix_ts)
            day_key = dt.strftime("%Y-%m-%d")

            if day_key not in daily_prices:
                daily_prices[day_key] = []
                daily_ts[day_key] = datetime(dt.year, dt.month, dt.day)

            daily_prices[day_key].append(float(price))

        # Compute monthly average for context (rolling window from available data)
        all_daily_avgs = []
        day_keys_sorted = sorted(daily_prices.keys())

        for day_key in day_keys_sorted:
            day_p = daily_prices[day_key]
            all_daily_avgs.append(sum(day_p) / len(day_p))

        events = []
        for idx, day_key in enumerate(day_keys_sorted):
            day_p = daily_prices[day_key]
            ts = daily_ts[day_key]

            avg_price = sum(day_p) / len(day_p)
            min_price = min(day_p)
            max_price = max(day_p)

            # Compute monthly average for comparison (30-day trailing window)
            window_start = max(0, idx - 30)
            monthly_window = all_daily_avgs[window_start:idx + 1]
            monthly_avg = (
                statistics.mean(monthly_window) if monthly_window else avg_price
            )

            # Deviation from monthly average
            if monthly_avg != 0 and len(monthly_window) > 7:
                pct_diff = ((avg_price - monthly_avg) / abs(monthly_avg)) * 100
                if pct_diff > 0:
                    deviation = f"{pct_diff:.0f}% above monthly average"
                else:
                    deviation = f"{abs(pct_diff):.0f}% below monthly average"
            else:
                deviation = ""

            level = _price_level(avg_price)

            text = (
                f"[Electricity] {zone_name} ({zone}) day-ahead price: "
                f"{avg_price:.1f} EUR/MWh ({ts.strftime('%Y-%m-%d')}). "
                f"Range: {min_price:.1f}-{max_price:.1f} EUR/MWh. "
                f"{level} electricity prices in {region}"
            )
            if deviation:
                text += f". {deviation}"

            events.append(RawEvent(
                timestamp=ts,
                source=f"electricity:{zone}",
                text=text,
            ))

        return events

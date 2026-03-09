"""Nord Pool — Swedish electricity spot prices by bidding zone (SE1-SE4).

Sweden has 4 electricity bidding zones:
  SE1: Luleå (northern)
  SE2: Sundsvall (north-central)
  SE3: Stockholm (south-central, largest)
  SE4: Malmö (southern)

Electricity prices are a MAJOR economic driver in Sweden.
Uses the ENTSO-E Transparency Platform API (free, needs registration).
Fallback to scraping Elprisetjustnu.se for historical data.
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# Swedish bidding zones
SE_ZONES = {
    "SE1": "Luleå (northern Sweden)",
    "SE2": "Sundsvall (north-central Sweden)",
    "SE3": "Stockholm (south-central Sweden)",
    "SE4": "Malmö (southern Sweden)",
}


@register("nordpool")
class NordPoolSource(BaseSource):
    """Swedish electricity spot prices from Nord Pool.

    Uses elprisetjustnu.se API (free, no key) which provides
    hourly spot prices for all Swedish zones.
    """

    @property
    def name(self) -> str:
        return "nordpool"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        current = start

        while current < end:
            day_events = self._fetch_day(current)
            events.extend(day_events)
            current += timedelta(days=1)
            time.sleep(0.3)  # Rate limit

        return events

    def _fetch_day(self, date: datetime) -> list[RawEvent]:
        """Fetch daily electricity prices for all Swedish zones."""
        events = []
        date_str = date.strftime("%Y/%m-%d")

        for zone in ["SE1", "SE2", "SE3", "SE4"]:
            url = f"https://www.elprisetjustnu.se/api/v1/prices/{date_str}_{zone}.json"

            try:
                resp = requests.get(url, timeout=15)
                if resp.status_code == 404:
                    continue  # No data for this day
                resp.raise_for_status()
                data = resp.json()
            except Exception:
                continue

            if not data:
                continue

            # Calculate daily statistics from hourly prices
            prices_sek = []
            prices_eur = []
            for hour_data in data:
                sek_price = hour_data.get("SEK_per_kWh")
                eur_price = hour_data.get("EUR_per_kWh")
                if sek_price is not None:
                    prices_sek.append(float(sek_price))
                if eur_price is not None:
                    prices_eur.append(float(eur_price))

            if not prices_sek:
                continue

            avg_sek = sum(prices_sek) / len(prices_sek)
            min_sek = min(prices_sek)
            max_sek = max(prices_sek)
            avg_eur = sum(prices_eur) / len(prices_eur) if prices_eur else 0

            # Convert to öre/kWh for more readable Swedish format
            avg_ore = avg_sek * 100
            min_ore = min_sek * 100
            max_ore = max_sek * 100

            zone_name = SE_ZONES.get(zone, zone)

            # Price level description
            if avg_ore < 20:
                level = "Very low"
            elif avg_ore < 50:
                level = "Low"
            elif avg_ore < 100:
                level = "Moderate"
            elif avg_ore < 200:
                level = "High"
            elif avg_ore < 400:
                level = "Very high"
            else:
                level = "Extreme"

            text = (
                f"[Sweden electricity] {zone} {zone_name}: average spot price "
                f"{avg_ore:.1f} öre/kWh ({avg_eur:.4f} EUR/kWh). "
                f"Range: {min_ore:.1f}-{max_ore:.1f} öre/kWh. {level} price level"
            )

            events.append(RawEvent(
                timestamp=date,
                source=f"nordpool:{zone}",
                text=text,
            ))

        return events

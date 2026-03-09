"""Global exchange rates — major currency pairs daily.

API: https://api.exchangerate.host/ (free, no key for basic tier)
Fallback: https://open.er-api.com/ (free, no key)

Tracks 20+ major currency pairs with daily rates and % changes.
Complements Riksbanken (SEK-focused) with global FX perspective.
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# Major currencies to track (relative to USD)
CURRENCIES = [
    ("EUR", "Euro"),
    ("GBP", "British Pound"),
    ("JPY", "Japanese Yen"),
    ("CHF", "Swiss Franc"),
    ("CAD", "Canadian Dollar"),
    ("AUD", "Australian Dollar"),
    ("NZD", "New Zealand Dollar"),
    ("SEK", "Swedish Krona"),
    ("NOK", "Norwegian Krone"),
    ("DKK", "Danish Krone"),
    ("CNY", "Chinese Yuan"),
    ("INR", "Indian Rupee"),
    ("BRL", "Brazilian Real"),
    ("MXN", "Mexican Peso"),
    ("ZAR", "South African Rand"),
    ("TRY", "Turkish Lira"),
    ("RUB", "Russian Ruble"),
    ("KRW", "South Korean Won"),
    ("SGD", "Singapore Dollar"),
    ("THB", "Thai Baht"),
]


@register("exchange_rates")
class ExchangeRateSource(BaseSource):
    """Global currency exchange rates — daily USD-based rates."""

    @property
    def name(self) -> str:
        return "exchange_rates"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch daily exchange rates. Weekly sampling to reduce noise."""
        events = []
        prev_rates = {}

        # Sample weekly (Mondays) to keep volume manageable
        current = start
        # Align to Monday
        while current.weekday() != 0:
            current += timedelta(days=1)

        while current < end:
            date_str = current.strftime("%Y-%m-%d")
            try:
                day_events = self._fetch_day(current, date_str, prev_rates)
                events.extend(day_events)
            except Exception as e:
                print(f"  ExchangeRate {date_str}: {e}")
            time.sleep(0.5)
            current += timedelta(days=7)  # Weekly

        return events

    def _fetch_day(
        self, date: datetime, date_str: str, prev_rates: dict
    ) -> list[RawEvent]:
        """Fetch rates for a single day."""
        events = []

        # Try multiple free API endpoints
        rates = self._fetch_from_api(date_str)
        if not rates:
            return []

        for code, name in CURRENCIES:
            rate = rates.get(code)
            if rate is None:
                continue

            prev = prev_rates.get(code)
            if prev and prev != 0:
                pct = (rate - prev) / abs(prev) * 100
                direction = "strengthened" if pct < 0 else "weakened"
                change = f", USD {direction} {abs(pct):.2f}% vs {code}"
            else:
                change = ""

            text = (
                f"[FX rate] USD/{code} at {rate:.4f} ({name}){change}. "
                f"Weekly exchange rate"
            )
            events.append(RawEvent(
                timestamp=date,
                source="exchange_rates:fx",
                text=text,
            ))
            prev_rates[code] = rate

        return events

    def _fetch_from_api(self, date_str: str) -> dict | None:
        """Fetch rates from free API endpoints."""
        symbols = ",".join(code for code, _ in CURRENCIES)

        # Try exchangerate.host first (free tier)
        try:
            resp = requests.get(
                f"https://api.exchangerate.host/{date_str}",
                params={"base": "USD", "symbols": symbols},
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("success") and data.get("rates"):
                    return data["rates"]
        except Exception:
            pass

        # Fallback: open.er-api.com
        try:
            resp = requests.get(
                f"https://open.er-api.com/v6/latest/USD",
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("result") == "success":
                    return data.get("rates", {})
        except Exception:
            pass

        # Fallback 2: frankfurter.app (ECB data, free)
        try:
            resp = requests.get(
                f"https://api.frankfurter.app/{date_str}",
                params={"from": "USD", "to": symbols},
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                return data.get("rates", {})
        except Exception:
            pass

        return None

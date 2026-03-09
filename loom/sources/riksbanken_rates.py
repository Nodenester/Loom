"""Riksbanken (Swedish Central Bank) — STIBOR, FX rates, government bond yields.

API: https://api.riksbank.se/swea/v1/ (free, no key, rate limited ~3-5 req/10s)
This source covers detailed financial rates NOT in the SCB source (which only has repo rate).
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# Series to fetch — (series_id, human_name, description, category)
RIKSBANK_SERIES = [
    # STIBOR rates (interbank lending rates)
    ("SEDPT_NSTIBORDELAYC", "STIBOR T/N", "Swedish overnight interbank rate", "stibor"),
    ("SEDP1WSTIBORDELAYC", "STIBOR 1 week", "Swedish 1-week interbank rate", "stibor"),
    ("SEDP1MSTIBORDELAYC", "STIBOR 1 month", "Swedish 1-month interbank rate", "stibor"),
    ("SEDP3MSTIBORDELAYC", "STIBOR 3 months", "Swedish 3-month interbank rate", "stibor"),
    ("SEDP6MSTIBORDELAYC", "STIBOR 6 months", "Swedish 6-month interbank rate", "stibor"),

    # Government bond yields
    ("SEGVB2YC", "Swedish 2-year government bond yield", "Short-term Swedish sovereign rate", "bond"),
    ("SEGVB5YC", "Swedish 5-year government bond yield", "Medium-term Swedish sovereign rate", "bond"),
    ("SEGVB10YC", "Swedish 10-year government bond yield", "Long-term Swedish sovereign rate", "bond"),

    # Exchange rates (SEK per 1 unit of foreign currency)
    ("SEKEURPMI", "SEK/EUR exchange rate", "Swedish krona vs euro", "fx"),
    ("SEKUSDPMI", "SEK/USD exchange rate", "Swedish krona vs US dollar", "fx"),
    ("SEKNOKPMI", "SEK/NOK exchange rate", "Swedish krona vs Norwegian krone", "fx"),
    ("SEKGBPPMI", "SEK/GBP exchange rate", "Swedish krona vs British pound", "fx"),
    ("SEKJPYPMI", "SEK/JPY exchange rate", "Swedish krona vs Japanese yen", "fx"),
    ("SEKCHFPMI", "SEK/CHF exchange rate", "Swedish krona vs Swiss franc", "fx"),
]


@register("riksbanken")
class RiksbankenSource(BaseSource):
    """Swedish financial rates from Riksbanken — STIBOR, FX, bonds."""

    BASE_URL = "https://api.riksbank.se/swea/v1/Observations"

    @property
    def name(self) -> str:
        return "riksbanken"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []

        for series_id, human_name, description, category in RIKSBANK_SERIES:
            try:
                series_events = self._fetch_series(
                    series_id, human_name, description, category, start, end
                )
                events.extend(series_events)
            except Exception as e:
                print(f"  Riksbanken error for {series_id}: {e}")
            time.sleep(10)  # Strict rate limit

        return events

    def _fetch_series(
        self, series_id: str, human_name: str, description: str,
        category: str, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Fetch a single Riksbanken series in yearly chunks."""
        events = []
        current = start
        prev_value = None

        while current < end:
            chunk_end = min(current + timedelta(days=365), end)
            url = (
                f"{self.BASE_URL}/{series_id}/"
                f"{current.strftime('%Y-%m-%d')}/{chunk_end.strftime('%Y-%m-%d')}"
            )

            try:
                resp = requests.get(url, timeout=30, headers={"Accept": "application/json"})
                if resp.status_code == 429:
                    print(f"  Riksbanken rate limited on {series_id}, waiting 20s...")
                    time.sleep(20)
                    resp = requests.get(url, timeout=30, headers={"Accept": "application/json"})
                if resp.status_code == 404:
                    current = chunk_end
                    time.sleep(10)
                    continue
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                print(f"  Riksbanken {series_id} fetch error: {e}")
                current = chunk_end
                time.sleep(10)
                continue

            if not isinstance(data, list):
                current = chunk_end
                time.sleep(10)
                continue

            for obs in data:
                date_str = obs.get("date", "")
                value = obs.get("value")
                if value is None:
                    continue
                try:
                    value = float(value)
                    ts = datetime.strptime(date_str, "%Y-%m-%d")
                except (ValueError, TypeError):
                    continue

                if prev_value is not None and prev_value != 0:
                    pct = (value - prev_value) / abs(prev_value) * 100
                    direction = "up" if pct >= 0 else "down"
                    change = f", {direction} {abs(pct):.2f}% from previous"
                else:
                    change = ""

                if category == "fx":
                    text = f"{human_name} at {value:.4f} SEK{change}. {description}"
                elif category == "stibor":
                    text = f"{human_name} at {value:.3f}%{change}. {description}"
                else:
                    text = f"{human_name} at {value:.3f}%{change}. {description}"

                events.append(RawEvent(
                    timestamp=ts,
                    source=f"riksbanken:{category}",
                    text=text,
                ))
                prev_value = value

            current = chunk_end
            time.sleep(10)

        # For daily rates, keep only weekly samples to reduce noise
        if category == "fx" and len(events) > 500:
            return self._sample_weekly(events)
        return events

    def _sample_weekly(self, events: list[RawEvent]) -> list[RawEvent]:
        """Keep only Monday values + any day with >1% change."""
        sampled = []
        prev_val = None
        for ev in events:
            is_monday = ev.timestamp.weekday() == 0
            # Check for significant change
            big_move = False
            if prev_val and "up" in ev.text or "down" in ev.text:
                # Extract percentage
                import re
                m = re.search(r'([\d.]+)% from previous', ev.text)
                if m and float(m.group(1)) > 1.0:
                    big_move = True

            if is_monday or big_move:
                sampled.append(ev)

            # Track previous value
            prev_val = ev
        return sampled

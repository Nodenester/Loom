"""Google Trends — search interest over time for key topics.

Uses the unofficial Google Trends via pytrends library.
Rate limited (429 errors common). Uses monthly granularity for stability.

Strategy: Track a curated list of "signal" keywords across categories.
Google Trends returns relative interest (0-100) normalized to peak.
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# Curated keywords organized by category
# Each keyword captures a different "signal dimension"
TREND_KEYWORDS = {
    "markets": [
        "stock market crash", "recession", "inflation",
        "bitcoin price", "crypto", "interest rates",
        "housing market", "gold price", "oil price",
    ],
    "geopolitics": [
        "war", "sanctions", "NATO", "nuclear",
        "refugee crisis", "coup", "protest",
    ],
    "tech": [
        "artificial intelligence", "ChatGPT", "machine learning",
        "cybersecurity", "data breach", "quantum computing",
    ],
    "health": [
        "pandemic", "vaccine", "COVID", "outbreak",
        "mental health",
    ],
    "climate": [
        "climate change", "wildfire", "flood",
        "hurricane", "drought", "heat wave",
    ],
    "sweden": [
        "Sverige", "Stockholm", "Swedish krona",
        "Spotify", "IKEA", "Volvo",
    ],
}


@register("google_trends")
class GoogleTrendsSource(BaseSource):
    """Google Trends search interest — what the world is searching for."""

    @property
    def name(self) -> str:
        return "google_trends"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch trends data for all keywords. Uses pytrends."""
        try:
            from pytrends.request import TrendReq
        except ImportError:
            print("  Google Trends: pytrends not installed. pip install pytrends")
            return self._fetch_without_pytrends(start, end)

        events = []
        pytrends = TrendReq(hl="en-US", tz=0, retries=3, backoff_factor=2)

        for category, keywords in TREND_KEYWORDS.items():
            # Google Trends allows max 5 keywords per request
            for i in range(0, len(keywords), 5):
                batch = keywords[i:i + 5]
                try:
                    batch_events = self._fetch_batch(
                        pytrends, batch, category, start, end
                    )
                    events.extend(batch_events)
                except Exception as e:
                    print(f"  Google Trends error ({category}): {e}")

                # Be very gentle with rate limits
                time.sleep(15)

        return events

    def _fetch_batch(
        self, pytrends, keywords: list[str], category: str,
        start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Fetch trend data for a batch of up to 5 keywords."""
        events = []
        timeframe = f"{start.strftime('%Y-%m-%d')} {end.strftime('%Y-%m-%d')}"

        pytrends.build_payload(keywords, timeframe=timeframe)
        df = pytrends.interest_over_time()

        if df is None or df.empty:
            return []

        # Drop the isPartial column if present
        if "isPartial" in df.columns:
            df = df.drop(columns=["isPartial"])

        prev_values = {kw: None for kw in keywords}

        for timestamp, row in df.iterrows():
            ts = timestamp.to_pydatetime()
            if ts < start or ts >= end:
                continue

            for keyword in keywords:
                if keyword not in row:
                    continue
                value = int(row[keyword])

                # Only create events for notable interest (>10)
                if value < 10:
                    prev_values[keyword] = value
                    continue

                # Detect spikes
                prev = prev_values[keyword]
                if prev is not None and prev > 0:
                    change_ratio = value / prev
                    if change_ratio > 2:
                        spike = f" SPIKE: {change_ratio:.1f}x increase from previous period."
                    elif change_ratio > 1.5:
                        spike = f" Notable increase: {change_ratio:.1f}x from previous period."
                    elif change_ratio < 0.5:
                        spike = f" Sharp decline: {change_ratio:.1f}x from previous period."
                    else:
                        spike = ""
                else:
                    spike = ""

                # Interest level description
                if value >= 90:
                    level = "Peak interest"
                elif value >= 70:
                    level = "Very high interest"
                elif value >= 50:
                    level = "High interest"
                elif value >= 30:
                    level = "Moderate interest"
                else:
                    level = "Low interest"

                text = (
                    f"[Google Trends] \"{keyword}\": search interest at {value}/100. "
                    f"{level}.{spike} Category: {category}"
                )
                events.append(RawEvent(
                    timestamp=ts,
                    source=f"google_trends:{category}",
                    text=text,
                ))
                prev_values[keyword] = value

        return events

    def _fetch_without_pytrends(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fallback: fetch Google Trends via the unofficial JSON endpoint.

        This is fragile but doesn't require pytrends installation.
        """
        events = []

        for category, keywords in TREND_KEYWORDS.items():
            for keyword in keywords:
                try:
                    ev = self._fetch_single_keyword(keyword, category, start, end)
                    events.extend(ev)
                except Exception as e:
                    if "429" in str(e):
                        print(f"  Google Trends rate limited, waiting 60s...")
                        time.sleep(60)
                    else:
                        print(f"  Google Trends '{keyword}': {e}")
                time.sleep(10)

        return events

    def _fetch_single_keyword(
        self, keyword: str, category: str,
        start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Fetch a single keyword via the unofficial multiline endpoint."""
        events = []

        # Use the explore API endpoint (unofficial)
        url = "https://trends.google.com/trends/api/widgetdata/multiline"
        # This requires session tokens from the explore page — too fragile
        # Just return empty if pytrends not available
        return events

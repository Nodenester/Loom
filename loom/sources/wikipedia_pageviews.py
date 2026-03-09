"""Wikipedia Pageviews — what the world is paying attention to.

API: https://wikimedia.org/api/rest_v1/metrics/pageviews/
Free, no key, rate limit ~100 req/s. Data from July 2015 onwards.

Strategy: Track top-1000 viewed articles per day. Spikes = world events.
Also track a curated list of "signal" articles (countries, markets, tech, conflicts).
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# Curated articles that correlate with world events
SIGNAL_ARTICLES = {
    # Geopolitics & conflicts
    "geopolitics": [
        "Russia", "Ukraine", "China", "Taiwan", "Iran", "Israel",
        "NATO", "European_Union", "United_Nations",
        "War_in_Ukraine", "Israeli–Palestinian_conflict",
    ],
    # Economics & markets
    "economics": [
        "Inflation", "Recession", "Federal_Reserve",
        "Stock_market_crash", "Bitcoin", "Cryptocurrency",
        "S%26P_500", "Gold", "Oil_price",
    ],
    # Tech
    "tech": [
        "Artificial_intelligence", "ChatGPT", "OpenAI",
        "Google", "Apple_Inc.", "Microsoft", "Tesla,_Inc.",
        "Meta_Platforms", "Nvidia", "Elon_Musk",
    ],
    # Science & health
    "science": [
        "COVID-19_pandemic", "Climate_change", "Earthquake",
        "Pandemic", "World_Health_Organization",
    ],
    # Sweden
    "sweden": [
        "Sweden", "Stockholm", "Gothenburg", "Malmö",
        "Swedish_krona", "Riksdag", "Volvo", "Spotify",
        "Ericsson", "IKEA", "H%26M",
    ],
}


@register("wikipedia")
class WikipediaPageviewsSource(BaseSource):
    """Wikipedia pageview data — tracks global attention signals."""

    BASE_URL = "https://wikimedia.org/api/rest_v1/metrics/pageviews"

    @property
    def name(self) -> str:
        return "wikipedia"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []

        # 1. Top articles per day (captures viral/breaking events)
        current = start
        while current < end:
            try:
                top_events = self._fetch_top_articles(current)
                events.extend(top_events)
            except Exception as e:
                print(f"  Wikipedia top articles {current.strftime('%Y-%m-%d')}: {e}")
            time.sleep(0.3)
            current += timedelta(days=1)

        # 2. Signal articles — monthly aggregates to reduce volume
        current_month = datetime(start.year, start.month, 1)
        while current_month < end:
            next_month = (current_month.replace(day=28) + timedelta(days=4)).replace(day=1)
            if next_month > end:
                next_month = end
            for category, articles in SIGNAL_ARTICLES.items():
                for article in articles:
                    try:
                        ev = self._fetch_article_views(
                            article, category, current_month, next_month
                        )
                        if ev:
                            events.append(ev)
                    except Exception:
                        pass
                    time.sleep(0.1)
            current_month = next_month

        return events

    def _fetch_top_articles(self, date: datetime) -> list[RawEvent]:
        """Fetch top-viewed articles for a single day."""
        url = (
            f"{self.BASE_URL}/top/en.wikipedia/all-access/"
            f"{date.strftime('%Y/%m/%d')}"
        )
        resp = requests.get(url, timeout=30, headers={
            "User-Agent": "LoomProject/1.0 (data research)"
        })
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        data = resp.json()

        events = []
        items = data.get("items", [{}])[0].get("articles", [])

        # Top 25 articles (skip Main_Page, Special:, etc.)
        rank = 0
        for item in items:
            title = item.get("article", "")
            views = item.get("views", 0)

            # Skip meta/utility pages
            if any(skip in title for skip in [
                "Main_Page", "Special:", "Wikipedia:", "Portal:",
                "-", "File:", "Help:", "Template:",
            ]):
                continue

            rank += 1
            if rank > 25:
                break

            clean_title = title.replace("_", " ")
            text = (
                f"[Wikipedia trending] #{rank}: \"{clean_title}\" "
                f"received {views:,} pageviews on English Wikipedia. "
                f"High public interest/attention"
            )
            events.append(RawEvent(
                timestamp=date,
                source="wikipedia:trending",
                text=text,
            ))

        return events

    def _fetch_article_views(
        self, article: str, category: str,
        start: datetime, end: datetime
    ) -> RawEvent | None:
        """Fetch total views for a specific article over a period."""
        start_str = start.strftime("%Y%m%d")
        # End date is exclusive in the API but uses "00" for hours
        end_date = end - timedelta(days=1)
        if end_date < start:
            return None
        end_str = end_date.strftime("%Y%m%d")

        url = (
            f"{self.BASE_URL}/per-article/en.wikipedia/all-access/all-agents/"
            f"{article}/monthly/{start_str}00/{end_str}00"
        )
        resp = requests.get(url, timeout=30, headers={
            "User-Agent": "LoomProject/1.0 (data research)"
        })
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        data = resp.json()

        items = data.get("items", [])
        if not items:
            return None

        total_views = sum(item.get("views", 0) for item in items)
        if total_views < 1000:
            return None

        clean_title = article.replace("_", " ").replace("%26", "&")
        month_label = start.strftime("%B %Y")

        text = (
            f"[Wikipedia attention] \"{clean_title}\" received {total_views:,} "
            f"pageviews in {month_label}. Category: {category}"
        )
        return RawEvent(
            timestamp=start,
            source=f"wikipedia:{category}",
            text=text,
        )

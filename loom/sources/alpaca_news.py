"""Alpaca News source — pulls historical and live news."""

import os
import time
from datetime import datetime, timedelta
from typing import Optional
from dataclasses import dataclass

from alpaca.data.requests import NewsRequest
from alpaca.data.historical.news import NewsClient


@dataclass
class RawNewsItem:
    """Raw news item before embedding."""
    timestamp: datetime
    headline: str
    summary: str
    source: str
    symbols: list[str]
    url: str

    @property
    def text_for_embedding(self) -> str:
        """Combine headline + summary for richer embedding."""
        symbols_str = ", ".join(self.symbols) if self.symbols else ""
        parts = [self.headline]
        if self.summary:
            parts.append(self.summary)
        if symbols_str:
            parts.append(f"Related: {symbols_str}")
        return " | ".join(parts)


class AlpacaNewsSource:
    """Pull news from Alpaca's free API."""

    def __init__(self, api_key: Optional[str] = None, secret_key: Optional[str] = None):
        self.api_key = api_key or os.environ.get("ALPACA_API_KEY")
        self.secret_key = secret_key or os.environ.get("ALPACA_SECRET_KEY") or os.environ.get("ALPACA_API_SECRET")

        if not self.api_key or not self.secret_key:
            raise ValueError(
                "Alpaca API keys required. Set ALPACA_API_KEY and ALPACA_SECRET_KEY "
                "env vars or pass them directly. Get free keys at https://app.alpaca.markets/signup"
            )

        self.client = NewsClient(api_key=self.api_key, secret_key=self.secret_key)

    def _fetch_page(self, start, end, limit, page_token=None):
        """Fetch a single page of news."""
        request = NewsRequest(
            start=start,
            end=end,
            limit=limit,
            page_token=page_token,
            sort="ASC",
        )
        return self.client.get_news(request)

    def fetch_range(
        self,
        start: datetime,
        end: datetime,
        limit_per_request: int = 50,
        max_total: Optional[int] = None,
    ) -> list[RawNewsItem]:
        """Fetch news articles in a date range.

        Paginates through all results. Uses page tokens when available,
        otherwise advances the start time past the last seen article.
        """
        all_items = []
        seen_ids = set()
        current_start = start

        while current_start < end:
            page_token = None

            while True:
                try:
                    response = self._fetch_page(current_start, end, limit_per_request, page_token)
                except Exception as e:
                    print(f"  API error: {e}, sleeping 5s...")
                    time.sleep(5)
                    continue

                articles = response.data.get("news", [])
                if not articles:
                    # No more articles in this range, we're done
                    current_start = end  # break outer loop too
                    break

                new_count = 0
                last_timestamp = None
                for article in articles:
                    aid = getattr(article, 'id', None) or article.headline
                    if aid in seen_ids:
                        continue
                    seen_ids.add(aid)

                    ts = article.created_at
                    if ts.tzinfo:
                        ts = ts.replace(tzinfo=None)
                    last_timestamp = ts

                    item = RawNewsItem(
                        timestamp=ts,
                        headline=article.headline or "",
                        summary=article.summary or "",
                        source=f"alpaca:{article.source}" if article.source else "alpaca",
                        symbols=[s for s in (article.symbols or [])],
                        url=article.url or "",
                    )
                    all_items.append(item)
                    new_count += 1

                    if max_total and len(all_items) >= max_total:
                        return all_items

                # Try pagination token first
                page_token = response.next_page_token
                if page_token:
                    continue

                # No page token — advance start past last article
                if last_timestamp:
                    current_start = last_timestamp + timedelta(seconds=1)
                else:
                    current_start = end

                if new_count == 0:
                    # No new articles found, avoid infinite loop
                    current_start = end

                break

            # Small delay to be nice to the API
            time.sleep(0.05)

        return all_items

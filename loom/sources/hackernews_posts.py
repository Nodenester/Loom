"""Hacker News stories — tech pulse via Algolia API."""

import time
import requests
from datetime import datetime
from urllib.parse import urlparse

from .base import RawEvent, BaseSource
from . import register


@register("hackernews")
class HackerNewsSource(BaseSource):
    """Hacker News stories with 50+ points."""

    BASE_URL = "https://hn.algolia.com/api/v1/search_by_date"

    @property
    def name(self) -> str:
        return "hackernews"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        page = 0
        max_pages = 5000

        start_ts = int(start.timestamp())
        end_ts = int(end.timestamp())

        while page < max_pages:
            params = {
                "tags": "story",
                "numericFilters": f"points>50,created_at_i>{start_ts},created_at_i<{end_ts}",
                "hitsPerPage": 100,
                "page": page,
            }

            try:
                resp = requests.get(self.BASE_URL, params=params, timeout=30)
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                print(f"    HN error page {page}: {e}")
                break

            hits = data.get("hits", [])
            if not hits:
                break

            for hit in hits:
                created_at_i = hit.get("created_at_i")
                if not created_at_i:
                    continue

                ts = datetime.utcfromtimestamp(created_at_i)
                title = hit.get("title", "").strip()
                if not title:
                    continue

                points = hit.get("points", 0)
                num_comments = hit.get("num_comments", 0)
                url = hit.get("url", "")

                text = f"[Hacker News] '{title}' ({points} points, {num_comments} comments)"
                if url:
                    try:
                        domain = urlparse(url).netloc
                        if domain:
                            text += f" [{domain}]"
                    except Exception:
                        pass

                events.append(RawEvent(
                    timestamp=ts,
                    source="hackernews",
                    text=text,
                ))

            total_pages = data.get("nbPages", 0)
            page += 1
            if page >= total_pages:
                break

            time.sleep(0.2)

        return events

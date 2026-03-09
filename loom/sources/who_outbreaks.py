"""WHO Disease Outbreak News — global health emergencies.

Source: WHO Disease Outbreak News RSS feed + DON API
Free, no key needed.

Tracks: disease outbreaks, epidemics, pandemics, public health emergencies.
This data correlates with market fear, travel restrictions, pharma stocks.
"""

import time
import requests
from datetime import datetime
from xml.etree import ElementTree

from .base import RawEvent, BaseSource
from . import register


@register("who")
class WHOOutbreakSource(BaseSource):
    """WHO Disease Outbreak News — global health events."""

    # WHO DON API endpoint (OData)
    DON_API = "https://www.who.int/api/news/diseaseoutbreaknews"
    # General WHO news RSS
    RSS_URL = "https://www.who.int/rss-feeds/news-english.xml"

    @property
    def name(self) -> str:
        return "who"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch WHO disease outbreak news."""
        events = []

        # Try the DON API first (better for historical)
        try:
            api_events = self._fetch_don_api(start, end)
            events.extend(api_events)
        except Exception as e:
            print(f"  WHO DON API error: {e}")

        # If API didn't work well, try RSS for recent data
        if not events:
            try:
                rss_events = self._fetch_rss(start, end)
                events.extend(rss_events)
            except Exception as e:
                print(f"  WHO RSS error: {e}")

        return events

    def _fetch_don_api(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch from WHO DON OData API."""
        events = []
        skip = 0
        per_page = 100

        while True:
            params = {
                "$orderby": "PublicationDate asc",
                "$skip": skip,
                "$top": per_page,
                "$filter": (
                    f"PublicationDate ge {start.strftime('%Y-%m-%dT00:00:00Z')} "
                    f"and PublicationDate lt {end.strftime('%Y-%m-%dT00:00:00Z')}"
                ),
            }

            try:
                resp = requests.get(self.DON_API, params=params, timeout=30, headers={
                    "User-Agent": "Mozilla/5.0 (compatible; LoomProject/1.0)"
                })
                if resp.status_code != 200:
                    print(f"  WHO API status {resp.status_code}")
                    break
                data = resp.json()
            except Exception as e:
                print(f"  WHO API error: {e}")
                break

            items = data.get("value", [])
            if not items:
                break

            for item in items:
                pub_date = item.get("PublicationDate", "")
                title = item.get("Title", "")
                summary = item.get("Summary", "")
                don_id = item.get("DonId", "")

                if not pub_date or not title:
                    continue

                try:
                    ts = datetime.strptime(pub_date[:19], "%Y-%m-%dT%H:%M:%S")
                except (ValueError, IndexError):
                    continue

                # Strip HTML from summary
                import re
                summary = re.sub(r'<[^>]+>', '', summary or "")
                summary = summary.strip()
                if len(summary) > 500:
                    summary = summary[:497] + "..."

                don_label = f" ({don_id})" if don_id else ""
                text = f"[WHO disease outbreak] {title}{don_label}. {summary}"

                events.append(RawEvent(
                    timestamp=ts,
                    source="who:outbreak",
                    text=text,
                ))

            if len(items) < per_page:
                break

            skip += per_page
            time.sleep(1)

        return events

    def _fetch_rss(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch from WHO RSS feed (recent items only)."""
        events = []

        resp = requests.get(self.RSS_URL, timeout=30, headers={
            "User-Agent": "LoomProject/1.0 (research)"
        })
        resp.raise_for_status()

        root = ElementTree.fromstring(resp.content)

        for item in root.findall(".//item"):
            title = item.findtext("title", "").strip()
            description = item.findtext("description", "").strip()
            pub_date = item.findtext("pubDate", "").strip()
            link = item.findtext("link", "").strip()

            if not title or not pub_date:
                continue

            # Parse RSS date format: "Tue, 15 Jan 2024 00:00:00 GMT"
            try:
                ts = datetime.strptime(pub_date, "%a, %d %b %Y %H:%M:%S %Z")
            except ValueError:
                try:
                    ts = datetime.strptime(pub_date[:25], "%a, %d %b %Y %H:%M:%S")
                except ValueError:
                    continue

            if ts < start or ts >= end:
                continue

            if len(description) > 600:
                description = description[:597] + "..."

            text = f"[WHO outbreak] {title}. {description}"
            events.append(RawEvent(
                timestamp=ts,
                source="who:outbreak",
                text=text,
            ))

        return events

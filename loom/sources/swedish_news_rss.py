"""Swedish news via RSS feeds — SVT, DN, Aftonbladet, SvD, Expressen, etc.

RSS feeds are free, no API key needed.
For historical data, we use Wayback Machine / Internet Archive CDX API.
"""

import time
import re
import requests
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

from .base import RawEvent, BaseSource
from . import register


# Swedish news RSS feeds
SWEDISH_FEEDS = {
    "svt": {
        "name": "SVT Nyheter",
        "feeds": [
            "https://www.svt.se/nyheter/rss.xml",
        ],
    },
    "dn": {
        "name": "Dagens Nyheter",
        "feeds": [
            "https://www.dn.se/rss/",
        ],
    },
    "svd": {
        "name": "Svenska Dagbladet",
        "feeds": [
            "https://www.svd.se/feed/articles.rss",
        ],
    },
    "aftonbladet": {
        "name": "Aftonbladet",
        "feeds": [
            "https://rss.aftonbladet.se/rss2/small/pages/sections/senastenytt/",
        ],
    },
    "expressen": {
        "name": "Expressen",
        "feeds": [
            "https://feeds.expressen.se/nyheter/",
        ],
    },
    "di": {
        "name": "Dagens Industri",
        "feeds": [
            "https://www.di.se/rss",
        ],
    },
    "sr": {
        "name": "Sveriges Radio Ekot",
        "feeds": [
            "https://api.sr.se/api/rss/program/4540",  # Ekot
        ],
    },
    "tt": {
        "name": "TT Nyhetsbyrån",
        "feeds": [
            # TT doesn't have public RSS, but SR/SVT carry TT news
        ],
    },
}

# For historical data: use Internet Archive Wayback Machine CDX API
WAYBACK_CDX_URL = "https://web.archive.org/cdx/search/cdx"


@register("swedish_news")
class SwedishNewsSource(BaseSource):
    """Swedish news from major outlets via RSS feeds.

    For current data: fetches live RSS feeds.
    For historical data: uses Internet Archive's Wayback Machine to find
    archived snapshots of RSS feeds.
    """

    @property
    def name(self) -> str:
        return "swedish_news"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        now = datetime.utcnow()

        # If asking for recent data (last 7 days), use live RSS
        if (now - end).days < 7:
            events.extend(self._fetch_live_rss(start, end))

        # For historical data, use Wayback Machine
        if (now - start).days > 7:
            events.extend(self._fetch_historical(start, min(end, now - timedelta(days=7))))

        return events

    def _fetch_live_rss(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch current RSS feeds."""
        events = []
        for source_key, source_info in SWEDISH_FEEDS.items():
            source_name = source_info["name"]
            for feed_url in source_info["feeds"]:
                try:
                    resp = requests.get(feed_url, timeout=15, headers={
                        "User-Agent": "Loom/1.0 (research project)"
                    })
                    resp.raise_for_status()
                    feed_events = self._parse_rss(resp.text, source_key, source_name, start, end)
                    events.extend(feed_events)
                except Exception as e:
                    print(f"  Swedish news RSS error for {source_name}: {e}")
                time.sleep(0.5)
        return events

    def _parse_rss(
        self, xml_text: str, source_key: str, source_name: str,
        start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Parse an RSS feed XML string into events."""
        events = []
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return []

        # Handle RSS 2.0 and Atom feeds
        items = root.findall(".//item")
        if not items:
            # Try Atom format
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            items = root.findall(".//atom:entry", ns)

        for item in items:
            try:
                # Get title
                title_el = item.find("title")
                if title_el is None:
                    title_el = item.find("{http://www.w3.org/2005/Atom}title")
                title = title_el.text.strip() if title_el is not None and title_el.text else ""

                if not title:
                    continue

                # Get description/summary
                desc_el = item.find("description")
                if desc_el is None:
                    desc_el = item.find("{http://www.w3.org/2005/Atom}summary")
                description = ""
                if desc_el is not None and desc_el.text:
                    description = re.sub(r'<[^>]+>', '', desc_el.text).strip()
                    if len(description) > 300:
                        description = description[:297] + "..."

                # Get publication date
                pub_el = item.find("pubDate")
                if pub_el is None:
                    pub_el = item.find("{http://www.w3.org/2005/Atom}published")
                    if pub_el is None:
                        pub_el = item.find("{http://www.w3.org/2005/Atom}updated")

                if pub_el is not None and pub_el.text:
                    try:
                        ts = parsedate_to_datetime(pub_el.text)
                        ts = ts.replace(tzinfo=None)
                    except Exception:
                        try:
                            ts = datetime.strptime(pub_el.text[:19], "%Y-%m-%dT%H:%M:%S")
                        except Exception:
                            continue
                else:
                    continue

                if ts < start or ts >= end:
                    continue

                # Get category if available
                category_el = item.find("category")
                category = ""
                if category_el is not None and category_el.text:
                    category = f" [{category_el.text}]"

                if description:
                    text = f"[{source_name}]{category} {title}. {description}"
                else:
                    text = f"[{source_name}]{category} {title}"

                events.append(RawEvent(
                    timestamp=ts,
                    source=f"swedish_news:{source_key}",
                    text=text,
                ))
            except Exception:
                continue

        return events

    def _fetch_historical(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch historical Swedish news via Wayback Machine.

        Uses the CDX API to find archived snapshots of Swedish news RSS feeds,
        then fetches and parses those archived feeds.
        """
        events = []
        feeds_to_check = [
            ("https://www.svt.se/nyheter/rss.xml", "svt", "SVT Nyheter"),
            ("https://www.dn.se/rss/", "dn", "Dagens Nyheter"),
            ("https://www.svd.se/feed/articles.rss", "svd", "Svenska Dagbladet"),
            ("https://rss.aftonbladet.se/rss2/small/pages/sections/senastenytt/", "aftonbladet", "Aftonbladet"),
            ("https://feeds.expressen.se/nyheter/", "expressen", "Expressen"),
            ("https://api.sr.se/api/rss/program/4540", "sr", "Sveriges Radio Ekot"),
        ]

        for feed_url, source_key, source_name in feeds_to_check:
            try:
                archived = self._get_wayback_snapshots(
                    feed_url, start, end, limit=100
                )
                for snapshot_url, snapshot_ts in archived:
                    try:
                        resp = requests.get(snapshot_url, timeout=30, headers={
                            "User-Agent": "Loom/1.0 (research project)"
                        })
                        if resp.status_code == 200:
                            feed_events = self._parse_rss(
                                resp.text, source_key, source_name, start, end
                            )
                            events.extend(feed_events)
                    except Exception:
                        continue
                    time.sleep(1)  # Be nice to Wayback Machine
            except Exception as e:
                print(f"  Wayback error for {source_name}: {e}")
            time.sleep(2)

        return events

    def _get_wayback_snapshots(
        self, url: str, start: datetime, end: datetime, limit: int = 100
    ) -> list[tuple[str, datetime]]:
        """Get archived snapshots from Wayback Machine CDX API."""
        params = {
            "url": url,
            "output": "json",
            "from": start.strftime("%Y%m%d"),
            "to": end.strftime("%Y%m%d"),
            "limit": limit,
            "fl": "timestamp,original",
            "collapse": "timestamp:8",  # One per day
        }

        try:
            resp = requests.get(WAYBACK_CDX_URL, params=params, timeout=30)
            resp.raise_for_status()
            rows = resp.json()
        except Exception:
            return []

        if not rows or len(rows) < 2:
            return []

        snapshots = []
        for row in rows[1:]:  # Skip header
            ts_str = row[0]
            snapshot_url = f"https://web.archive.org/web/{ts_str}if_/{row[1]}"
            try:
                ts = datetime.strptime(ts_str[:8], "%Y%m%d")
                snapshots.append((snapshot_url, ts))
            except ValueError:
                continue

        return snapshots

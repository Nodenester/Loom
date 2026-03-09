"""Global news from major wire services via RSS/Atom feeds.

Free, no API key needed. Covers: Reuters, AP, BBC, Al Jazeera, France24,
Deutsche Welle, Nikkei Asia, SCMP, Guardian, CNN, RT, Xinhua, The Hindu, JPost.

Note: Most RSS feeds only contain the last 24-48h of articles, so this source
works best for ONGOING ingestion rather than historical backfill.
For historical news, the Alpaca dataset covers US financial news.
"""

import re
import time
import feedparser
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

from .base import RawEvent, BaseSource
from . import register


# Global wire services and major international outlets — all free RSS
FEEDS = {
    "reuters": "https://www.reutersagency.com/feed/",
    "ap_news": "https://rsshub.app/apnews/topics/apf-topnews",
    "bbc_world": "http://feeds.bbci.co.uk/news/world/rss.xml",
    "bbc_business": "http://feeds.bbci.co.uk/news/business/rss.xml",
    "aljazeera": "https://www.aljazeera.com/xml/rss/all.xml",
    "france24": "https://www.france24.com/en/rss",
    "dw_world": "https://rss.dw.com/rdf/rss-en-world",
    "nikkei_asia": "https://asia.nikkei.com/rss",
    "scmp": "https://www.scmp.com/rss/91/feed",  # South China Morning Post
    "guardian_world": "https://www.theguardian.com/world/rss",
    "cnn_world": "http://rss.cnn.com/rss/edition_world.rss",
    "rt": "https://www.rt.com/rss/news/",  # Russia Today (perspective)
    "xinhua": "http://www.news.cn/english/rss/worldnews.xml",  # Chinese state media
    "hindu": "https://www.thehindu.com/news/international/feeder/default.rss",
    "jpost": "https://www.jpost.com/rss/rssfeedsheadlines",  # Jerusalem Post
}

# Human-readable names for text narratives
FEED_NAMES = {
    "reuters": "Reuters",
    "ap_news": "AP News",
    "bbc_world": "BBC World News",
    "bbc_business": "BBC Business",
    "aljazeera": "Al Jazeera",
    "france24": "France 24",
    "dw_world": "DW News",
    "nikkei_asia": "Nikkei Asia",
    "scmp": "South China Morning Post",
    "guardian_world": "The Guardian",
    "cnn_world": "CNN World",
    "rt": "RT News",
    "xinhua": "Xinhua",
    "hindu": "The Hindu",
    "jpost": "Jerusalem Post",
}


def _extract_domain(link: str) -> str:
    """Extract short domain from a URL for attribution."""
    try:
        from urllib.parse import urlparse
        parsed = urlparse(link)
        domain = parsed.netloc
        # Remove www. prefix
        if domain.startswith("www."):
            domain = domain[4:]
        return domain
    except Exception:
        return ""


def _clean_html(text: str) -> str:
    """Strip HTML tags from text."""
    return re.sub(r'<[^>]+>', '', text).strip()


@register("global_news")
class GlobalNewsRSSSource(BaseSource):
    """Global news from major international wire services and outlets via RSS.

    Best for ongoing ingestion (RSS feeds typically hold 24-48h of content).
    Covers multiple perspectives: Western (Reuters, AP, BBC, CNN, Guardian),
    Middle Eastern (Al Jazeera, JPost), Asian (Nikkei, SCMP, Xinhua, Hindu),
    European (France24, DW), and Russian (RT).
    """

    @property
    def name(self) -> str:
        return "global_news"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch news articles from all RSS feeds within the date range.

        Since RSS feeds only contain recent items, this will return results
        primarily for the last 24-48 hours regardless of the start parameter.
        """
        events = []
        total_errors = 0

        for feed_key, feed_url in FEEDS.items():
            feed_name = FEED_NAMES.get(feed_key, feed_key)
            try:
                feed_events = self._fetch_feed(feed_key, feed_name, feed_url, start, end)
                events.extend(feed_events)
                if feed_events:
                    print(f"  {feed_name}: {len(feed_events)} articles")
            except Exception as e:
                print(f"  {feed_name}: ERROR — {e}")
                total_errors += 1

            # Be polite — 1 second between feeds
            time.sleep(1.0)

        if total_errors:
            print(f"  ({total_errors} feeds had errors)")

        return events

    def _fetch_feed(
        self, feed_key: str, feed_name: str, feed_url: str,
        start: datetime, end: datetime,
    ) -> list[RawEvent]:
        """Parse a single RSS/Atom feed and extract articles in range."""
        events = []

        # feedparser handles RSS 2.0, Atom, RDF, etc. automatically
        feed = feedparser.parse(
            feed_url,
            agent="Loom/1.0 (world-state research project)",
        )

        if feed.bozo and not feed.entries:
            # Feed completely failed to parse
            raise ValueError(f"Feed parse error: {feed.bozo_exception}")

        for entry in feed.entries:
            try:
                event = self._parse_entry(entry, feed_key, feed_name, start, end)
                if event:
                    events.append(event)
            except Exception:
                continue

        return events

    def _parse_entry(
        self, entry, feed_key: str, feed_name: str,
        start: datetime, end: datetime,
    ) -> RawEvent | None:
        """Parse a single feed entry into a RawEvent."""
        # Extract title
        title = getattr(entry, 'title', '') or ''
        title = _clean_html(title).strip()
        if not title:
            return None

        # Extract published date
        ts = self._parse_date(entry)
        if ts is None:
            return None

        # Filter by date range
        if ts < start or ts >= end:
            return None

        # Extract summary/description
        summary = ''
        if hasattr(entry, 'summary') and entry.summary:
            summary = _clean_html(entry.summary).strip()
        elif hasattr(entry, 'description') and entry.description:
            summary = _clean_html(entry.description).strip()

        # Truncate long summaries
        if len(summary) > 400:
            summary = summary[:397] + "..."

        # Extract link for attribution
        link = getattr(entry, 'link', '') or ''
        domain = _extract_domain(link)
        attribution = f" ({domain})" if domain else ""

        # Build narrative text
        if summary:
            text = f"[{feed_name}] '{title}' — {summary}{attribution}"
        else:
            text = f"[{feed_name}] '{title}'{attribution}"

        return RawEvent(
            timestamp=ts,
            source=f"news:{feed_key}",
            text=text,
        )

    def _parse_date(self, entry) -> datetime | None:
        """Extract and parse publication date from a feed entry."""
        # feedparser provides parsed date tuples in several attributes
        for attr in ('published_parsed', 'updated_parsed', 'created_parsed'):
            parsed = getattr(entry, attr, None)
            if parsed:
                try:
                    from time import mktime
                    ts = datetime.fromtimestamp(mktime(parsed))
                    return ts
                except (ValueError, OverflowError, OSError):
                    continue

        # Fallback: try parsing raw date strings
        for attr in ('published', 'updated', 'created'):
            raw = getattr(entry, attr, None)
            if raw:
                try:
                    ts = parsedate_to_datetime(raw)
                    return ts.replace(tzinfo=None)
                except Exception:
                    pass
                # Try ISO format
                try:
                    return datetime.strptime(raw[:19], "%Y-%m-%dT%H:%M:%S")
                except Exception:
                    pass

        return None

"""ReliefWeb (UN OCHA) — humanitarian crisis reports.

API: https://api.reliefweb.int/v1/
Free, but requires a registered appname since Nov 2025.
Request one at: https://apidoc.reliefweb.int/register (approved within 1 business day).
Set RELIEFWEB_APPNAME in .env after approval.

Covers: disease outbreaks, floods, conflicts, displacement, food insecurity,
earthquakes, droughts — all geo-tagged with country and disaster type.
Provides the most comprehensive humanitarian situation awareness data globally.
"""

import os
import re
import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


def _strip_html(text: str) -> str:
    """Remove HTML tags and collapse whitespace."""
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def _truncate(text: str, max_len: int = 200) -> str:
    """Truncate text to max_len characters at a word boundary."""
    if len(text) <= max_len:
        return text
    truncated = text[:max_len].rsplit(' ', 1)[0]
    return truncated + "..."


@register("reliefweb")
class ReliefWebSource(BaseSource):
    """UN OCHA ReliefWeb — humanitarian crisis reports worldwide."""

    API_URL = "https://api.reliefweb.int/v1/reports"

    def __init__(self, appname: str | None = None):
        self.appname = appname or os.environ.get("RELIEFWEB_APPNAME", "")
        if not self.appname:
            raise ValueError(
                "ReliefWeb requires a registered appname since Nov 2025. "
                "Request one at https://apidoc.reliefweb.int/register "
                "and set RELIEFWEB_APPNAME in .env"
            )

    @property
    def name(self) -> str:
        return "reliefweb"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch humanitarian reports, chunked by month to stay within API limits."""
        events = []

        # Process in monthly chunks
        current = datetime(start.year, start.month, 1)
        while current < end:
            # Calculate chunk end (next month)
            if current.month == 12:
                chunk_end = datetime(current.year + 1, 1, 1)
            else:
                chunk_end = datetime(current.year, current.month + 1, 1)
            chunk_end = min(chunk_end, end)

            try:
                chunk_events = self._fetch_month(current, chunk_end)
                events.extend(chunk_events)
                print(
                    f"  ReliefWeb {current.strftime('%Y-%m')}: "
                    f"{len(chunk_events)} reports"
                )
            except Exception as e:
                print(f"  ReliefWeb error {current.strftime('%Y-%m')}: {e}")

            current = chunk_end
            time.sleep(0.5)

        return events

    def _fetch_month(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch all reports for a single month, paginating as needed."""
        events = []
        offset = 0
        limit = 50

        while True:
            try:
                page_events, total = self._fetch_page(start, end, offset, limit)
                events.extend(page_events)
            except Exception as e:
                print(f"    ReliefWeb page error (offset={offset}): {e}")
                break

            offset += limit
            if offset >= total or len(page_events) == 0:
                break

            time.sleep(0.5)

        return events

    def _fetch_page(
        self, start: datetime, end: datetime, offset: int, limit: int
    ) -> tuple[list[RawEvent], int]:
        """Fetch a single page of results from the ReliefWeb API using POST."""
        # ReliefWeb v1 API prefers POST with JSON body for complex queries
        url = f"{self.API_URL}?appname={self.appname}"

        payload = {
            "limit": limit,
            "offset": offset,
            "sort": ["date.created:desc"],
            "fields": {
                "include": [
                    "title", "body", "date.created",
                    "country", "disaster_type", "source",
                ],
            },
            "filter": {
                "field": "date.created",
                "value": {
                    "from": start.strftime("%Y-%m-%dT00:00:00+00:00"),
                    "to": end.strftime("%Y-%m-%dT23:59:59+00:00"),
                },
            },
        }

        resp = requests.post(
            url,
            json=payload,
            timeout=60,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "LoomProject/1.0 (research)",
            },
        )
        resp.raise_for_status()
        data = resp.json()

        total = data.get("totalCount", 0)
        items = data.get("data", [])

        events = []
        for item in items:
            event = self._parse_report(item)
            if event:
                events.append(event)

        return events, total

    def _parse_report(self, item: dict) -> RawEvent | None:
        """Parse a single ReliefWeb report into a RawEvent."""
        try:
            fields = item.get("fields", {})

            title = fields.get("title", "").strip()
            if not title:
                return None

            # Parse date
            date_str = fields.get("date", {}).get("created", "")
            if not date_str:
                return None

            # Handle ISO format: "2024-01-15T10:30:00+00:00"
            try:
                ts = datetime.strptime(date_str[:19], "%Y-%m-%dT%H:%M:%S")
            except ValueError:
                try:
                    ts = datetime.strptime(date_str[:10], "%Y-%m-%d")
                except ValueError:
                    return None

            # Extract countries
            countries_raw = fields.get("country", [])
            if isinstance(countries_raw, list):
                country_names = [
                    c.get("name", "") for c in countries_raw if isinstance(c, dict)
                ]
            elif isinstance(countries_raw, dict):
                country_names = [countries_raw.get("name", "")]
            else:
                country_names = []
            country_str = ", ".join(c for c in country_names if c) or "Unknown location"

            # Extract disaster types
            disaster_raw = fields.get("disaster_type", [])
            if isinstance(disaster_raw, list):
                disaster_types = [
                    d.get("name", "") for d in disaster_raw if isinstance(d, dict)
                ]
            elif isinstance(disaster_raw, dict):
                disaster_types = [disaster_raw.get("name", "")]
            else:
                disaster_types = []
            disaster_str = ", ".join(d for d in disaster_types if d)

            # Extract and clean body text
            body = fields.get("body", "") or ""
            body = _strip_html(body)
            body_excerpt = _truncate(body, 200)

            # Extract source organizations
            source_raw = fields.get("source", [])
            if isinstance(source_raw, list):
                source_names = [
                    s.get("name", "") for s in source_raw[:2] if isinstance(s, dict)
                ]
            elif isinstance(source_raw, dict):
                source_names = [source_raw.get("name", "")]
            else:
                source_names = []
            source_str = ", ".join(s for s in source_names if s)

            # Build narrative text
            parts = [f"[ReliefWeb] {title} in {country_str}."]

            if disaster_str:
                parts.append(f"Disaster type: {disaster_str}.")

            if body_excerpt:
                parts.append(body_excerpt)

            if source_str:
                parts.append(f"Source: {source_str}.")

            text = " ".join(parts)

            return RawEvent(
                timestamp=ts,
                source="reliefweb",
                text=text,
            )
        except Exception:
            return None

"""GDACS (Global Disaster Alert and Coordination System) — natural disaster alerts.

RSS feed: https://www.gdacs.org/xml/rss.xml (last 30 days)
Archive: https://www.gdacs.org/gdacsapi/api/events/geteventlist/
Free, no key. Covers earthquakes, floods, cyclones, droughts, volcanoes, wildfires.

Provides alert levels (Green/Orange/Red), affected population estimates,
severity scores, and geographic coordinates.
"""

import time
import requests
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


@register("gdacs")
class GDACSSource(BaseSource):
    """Global disaster alerts from GDACS — earthquakes, floods, cyclones, etc."""

    RSS_URL = "https://www.gdacs.org/xml/rss.xml"
    API_URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"

    @property
    def name(self) -> str:
        return "gdacs"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch disaster events from GDACS API."""
        events = []

        # Process in 90-day chunks
        current = start
        while current < end:
            chunk_end = min(current + timedelta(days=90), end)
            try:
                chunk_events = self._fetch_chunk(current, chunk_end)
                events.extend(chunk_events)
                print(f"  GDACS {current.strftime('%Y-%m')}: {len(chunk_events)} events")
            except Exception as e:
                print(f"  GDACS error {current.strftime('%Y-%m')}: {e}")
            time.sleep(2)
            current = chunk_end

        return events

    def _fetch_chunk(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch events for a time range from the GDACS API."""
        events = []

        type_names = {
            "EQ": "earthquake", "FL": "flood", "TC": "cyclone",
            "DR": "drought", "VO": "volcano", "WF": "wildfire",
        }

        # Fetch all event types at once (API returns all regardless of filter)
        url = (
            f"{self.API_URL}"
            f"?eventlist="
            f"&fromDate={start.strftime('%Y-%m-%d')}"
            f"&toDate={end.strftime('%Y-%m-%d')}"
            f"&alertlevel=Green;Orange;Red"
        )

        try:
            resp = requests.get(url, timeout=60, headers={
                "Accept": "application/json",
                "User-Agent": "LoomProject/1.0 (research)",
            })
            if resp.status_code == 404:
                return events
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"    GDACS API error: {e}")
            return events

        seen_ids = set()
        features = data.get("features", [])
        for feature in features:
            props = feature.get("properties", {})
            geom = feature.get("geometry", {})

            # Deduplicate by event ID
            event_id = props.get("eventid")
            if event_id in seen_ids:
                continue
            seen_ids.add(event_id)

            # Use actual event type from response
            actual_type = props.get("eventtype", "")
            type_name = type_names.get(actual_type, actual_type.lower())

            event = self._parse_feature(props, geom, type_name)
            if event and start <= event.timestamp < end:
                events.append(event)

        return events

    def _parse_feature(self, props: dict, geom: dict, type_name: str) -> RawEvent | None:
        """Parse a GDACS API feature into a RawEvent."""
        try:
            # Parse date
            date_str = props.get("fromdate", "") or props.get("todate", "")
            if not date_str:
                return None
            # Try multiple date formats
            for fmt in ["%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"]:
                try:
                    ts = datetime.strptime(date_str[:19], fmt)
                    break
                except ValueError:
                    continue
            else:
                return None

            alert_level = props.get("alertlevel", "").capitalize()
            name = props.get("name", "") or props.get("eventname", "")
            country = props.get("country", "")
            severity = props.get("severitydata", {})
            severity_text = ""
            if isinstance(severity, dict):
                severity_text = severity.get("severitytext", "") or ""
            description = props.get("description", "")
            pop_text = ""

            coords = geom.get("coordinates", [])
            loc_text = ""
            if coords and len(coords) >= 2:
                lon, lat = coords[0], coords[1]
                loc_text = f" Location: {lat:.1f}N, {lon:.1f}E."

            # Build narrative
            sev = f" {severity_text}." if severity_text else ""
            desc = f" {description}." if description and description != name else ""

            if type_name == "cyclone" and name:
                text = (
                    f"[Disaster alert] {alert_level} alert: Tropical cyclone "
                    f"\"{name}\" affecting {country}.{sev}{loc_text} "
                    f"GDACS global disaster monitoring"
                )
            elif type_name == "volcano":
                text = (
                    f"[Disaster alert] {alert_level} alert: Volcanic activity "
                    f"at {name or country}.{sev}{loc_text} "
                    f"GDACS global disaster monitoring"
                )
            else:
                text = (
                    f"[Disaster alert] {alert_level} alert: {type_name.capitalize()} "
                    f"in {country or name}.{sev}{desc}{loc_text} "
                    f"GDACS global disaster monitoring"
                )

            return RawEvent(
                timestamp=ts,
                source=f"gdacs:{type_name}",
                text=text,
            )
        except Exception:
            return None

    def _fetch_rss_type(
        self, event_type: str, type_name: str,
        start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Fallback: parse from RSS feed (only recent events)."""
        events = []
        url = f"https://www.gdacs.org/xml/rss_{event_type.lower()}.xml"

        try:
            resp = requests.get(url, timeout=30)
            if resp.status_code != 200:
                return []
            root = ET.fromstring(resp.content)
        except Exception:
            return []

        ns = {
            "gdacs": "http://www.gdacs.org",
            "dc": "http://purl.org/dc/elements/1.1/",
        }

        for item in root.findall(".//item"):
            try:
                title = item.findtext("title", "")
                description = item.findtext("description", "")
                pub_date = item.findtext("pubDate", "")

                if not pub_date:
                    continue

                # Parse RSS date format
                from email.utils import parsedate_to_datetime
                ts = parsedate_to_datetime(pub_date).replace(tzinfo=None)

                if ts < start or ts >= end:
                    continue

                alert_level = item.findtext("gdacs:alertlevel", "", ns) or "Unknown"
                country = item.findtext("gdacs:country", "", ns) or ""

                text = (
                    f"[Disaster alert] {alert_level} alert: {title}. "
                    f"{description[:300]}. GDACS global disaster monitoring"
                )
                events.append(RawEvent(
                    timestamp=ts,
                    source=f"gdacs:{type_name}",
                    text=text,
                ))
            except Exception:
                continue

        return events

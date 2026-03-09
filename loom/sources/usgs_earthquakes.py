"""USGS earthquake data — M4+ seismic events worldwide."""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


@register("usgs")
class USGSSource(BaseSource):
    """Earthquakes M4+ from USGS FDSN API."""

    BASE_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"

    @property
    def name(self) -> str:
        return "usgs"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        current = start
        while current < end:
            chunk_end = min(current + timedelta(days=30), end)
            try:
                chunk_events = self._fetch_chunk(current, chunk_end)
                events.extend(chunk_events)
            except Exception as e:
                print(f"  USGS error {current.date()}-{chunk_end.date()}: {e}")
            current = chunk_end
            time.sleep(0.5)
        return events

    def _fetch_chunk(self, start: datetime, end: datetime) -> list[RawEvent]:
        params = {
            "format": "geojson",
            "starttime": start.strftime("%Y-%m-%d"),
            "endtime": end.strftime("%Y-%m-%d"),
            "minmagnitude": 4,
            "orderby": "time-asc",
            "limit": 20000,
        }
        resp = requests.get(self.BASE_URL, params=params, timeout=60)
        resp.raise_for_status()
        data = resp.json()

        events = []
        for feature in data.get("features", []):
            props = feature["properties"]
            geo = feature["geometry"]["coordinates"]

            ts_ms = props.get("time")
            if not ts_ms:
                continue
            ts = datetime.utcfromtimestamp(ts_ms / 1000)

            mag = props.get("mag", 0)
            place = props.get("place", "Unknown location")
            depth = geo[2] if len(geo) > 2 else 0
            tsunami = props.get("tsunami", 0)
            felt = props.get("felt")
            alert = props.get("alert")

            text = f"Magnitude {mag:.1f} earthquake struck {place} at depth of {depth:.0f}km"

            extras = []
            if tsunami:
                extras.append("Tsunami warning issued")
            if alert:
                extras.append(f"Alert level: {alert}")
            if felt and felt > 0:
                extras.append(f"Felt by {felt:,} people")

            if extras:
                text += ". " + ". ".join(extras)

            events.append(RawEvent(
                timestamp=ts,
                source="usgs",
                text=text,
            ))

        return events

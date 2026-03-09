"""NOAA climate data — global temperature anomalies."""

import os
import time
import requests
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


@register("noaa")
class NOAASource(BaseSource):
    """Monthly global temperature anomalies from NOAA NCEI."""

    ANOMALY_URL = "https://www.ncei.noaa.gov/access/monitoring/climate-at-a-glance/global/time-series/globe/land_ocean/1/1/{start}-{end}.json"

    @property
    def name(self) -> str:
        return "noaa"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        start_str = str(start.year)
        end_str = str(end.year)

        url = self.ANOMALY_URL.format(start=start_str, end=end_str)

        try:
            resp = requests.get(url, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"  NOAA anomaly fetch error: {e}")
            return self._fetch_cdo(start, end)

        time_series = data.get("data", {})
        description = data.get("description", {})
        base_period = description.get("base_period", "20th century average")

        events = []
        for date_key, info in sorted(time_series.items()):
            try:
                year = int(date_key[:4])
                month = int(date_key[4:6])
                ts = datetime(year, month, 15)
            except (ValueError, IndexError):
                continue

            if ts < start or ts >= end:
                continue

            anomaly = float(info.get("value", info) if isinstance(info, dict) else info)

            direction = "above" if anomaly >= 0 else "below"
            text = (
                f"Global average temperature anomaly for {ts.strftime('%B %Y')}: "
                f"{anomaly:+.2f}C {direction} {base_period}"
            )

            events.append(RawEvent(
                timestamp=ts,
                source="noaa",
                text=text,
            ))

        return events

    def _fetch_cdo(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fallback: CDO API with token."""
        token = os.environ.get("NOAA_CDO_TOKEN")
        if not token or token == "your_noaa_token_here":
            print("  NOAA CDO token not set, skipping CDO fallback")
            return []

        events = []
        url = "https://www.ncei.noaa.gov/cdo-web/api/v2/data"
        headers = {"token": token}

        current_year = start.year
        while current_year <= end.year:
            params = {
                "datasetid": "GSOM",
                "datatypeid": "TAVG",
                "locationid": "FIPS:US",
                "startdate": f"{current_year}-01-01",
                "enddate": f"{current_year}-12-31",
                "units": "metric",
                "limit": 1000,
            }

            try:
                resp = requests.get(url, params=params, headers=headers, timeout=30)
                resp.raise_for_status()
                data = resp.json()

                for result in data.get("results", []):
                    date_str = result["date"][:10]
                    ts = datetime.strptime(date_str, "%Y-%m-%d")
                    value = result["value"]

                    text = f"US average temperature for {ts.strftime('%B %Y')}: {value:.1f}C"
                    events.append(RawEvent(timestamp=ts, source="noaa", text=text))
            except Exception as e:
                print(f"  NOAA CDO error for {current_year}: {e}")

            current_year += 1
            time.sleep(0.5)

        return events

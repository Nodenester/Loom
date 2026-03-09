"""GDELT global events — conflicts, cooperation, diplomacy, protests."""

import io
import time
import requests
import zipfile
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


EVENT_DESCRIPTIONS = {
    "01": "made a public statement about",
    "02": "appealed to",
    "03": "expressed intent to cooperate with",
    "04": "consulted with",
    "05": "engaged in diplomatic cooperation with",
    "06": "provided material cooperation to",
    "07": "provided aid to",
    "08": "made a concession to",
    "09": "investigated",
    "10": "demanded action from",
    "11": "disapproved of",
    "12": "rejected proposals from",
    "13": "threatened",
    "14": "protested against",
    "15": "exhibited military posture toward",
    "16": "reduced relations with",
    "17": "coerced",
    "18": "assaulted",
    "19": "fought with",
    "20": "used unconventional mass violence against",
}


def _event_description(event_code: str) -> str:
    if not event_code:
        return "interacted with"
    prefix = event_code[:2]
    return EVENT_DESCRIPTIONS.get(prefix, "interacted with")


@register("gdelt")
class GDELTSource(BaseSource):
    """GDELT global events via CSV export.

    Uses GDELT 1.0 daily files for pre-2015 data and
    GDELT 2.0 15-minute files for 2015-02-18+ data.
    """

    # GDELT 1.0: daily files, 2005 to ~2015-02-17
    V1_URL = "http://data.gdeltproject.org/events/{date}.export.CSV.zip"
    # GDELT 2.0: 15-minute files, 2015-02-18+ (fetch 4 snapshots per day)
    V2_URL_TEMPLATE = "http://data.gdeltproject.org/gdeltv2/{date}{hour}0000.export.CSV.zip"
    V2_HOURS = ["00", "06", "12", "18"]  # 4 snapshots per day for coverage
    # Date when GDELT 2.0 started
    V2_START = datetime(2015, 2, 18)

    @property
    def name(self) -> str:
        return "gdelt"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        current = datetime(start.year, start.month, start.day)

        while current < end:
            try:
                day_events = self._fetch_day(current)
                events.extend(day_events)
                if day_events:
                    print(f"    GDELT {current.date()}: {len(day_events)} events")
            except Exception as e:
                print(f"    GDELT error {current.date()}: {e}")

            current += timedelta(days=1)
            time.sleep(0.3)

        return events

    def _fetch_day(self, date: datetime) -> list[RawEvent]:
        date_str = date.strftime("%Y%m%d")
        is_v2 = date >= self.V2_START

        if is_v2:
            # GDELT 2.0: fetch 4 snapshots per day for broader coverage
            all_csv_data = []
            for hour in self.V2_HOURS:
                url = self.V2_URL_TEMPLATE.format(date=date_str, hour=hour)
                try:
                    resp = requests.get(url, timeout=60)
                    if resp.status_code == 404:
                        continue
                    resp.raise_for_status()
                    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                        csv_name = zf.namelist()[0]
                        all_csv_data.append(zf.read(csv_name).decode("utf-8", errors="replace"))
                except Exception:
                    continue
                time.sleep(0.1)
            csv_data = "\n".join(all_csv_data)
        else:
            # GDELT 1.0: single daily file
            url = self.V1_URL.format(date=date_str)
            resp = requests.get(url, timeout=60)
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                csv_name = zf.namelist()[0]
                csv_data = zf.read(csv_name).decode("utf-8", errors="replace")

        events = []
        for line in csv_data.strip().split("\n"):
            fields = line.split("\t")
            if len(fields) < 34:
                continue

            try:
                num_sources = int(fields[32]) if fields[32] else 0
                num_mentions = int(fields[31]) if len(fields) > 31 and fields[31] else 0

                # V1 (daily aggregates): filter by num_sources >= 5
                # V2 (15-min snapshots): filter by num_mentions >= 5
                if is_v2:
                    if num_mentions < 5:
                        continue
                else:
                    if num_sources < 5:
                        continue

                actor1 = fields[5].strip() if fields[5] else ""
                actor1_country = fields[6].strip() if len(fields) > 6 and fields[6] else ""
                actor2 = fields[15].strip() if len(fields) > 15 and fields[15] else ""
                actor2_country = fields[16].strip() if len(fields) > 16 and fields[16] else ""
                event_code = fields[26].strip() if len(fields) > 26 else ""
                goldstein = float(fields[30]) if len(fields) > 30 and fields[30] else 0.0
                num_mentions = int(fields[31]) if len(fields) > 31 and fields[31] else 0
                avg_tone = float(fields[33]) if len(fields) > 33 and fields[33] else 0.0

                # Action geography (where the event happened)
                # GDELT columns: 49=ActionGeo_Type, 50=ActionGeo_FullName,
                #   51=ActionGeo_CountryCode, 52=ActionGeo_ADM1Code,
                #   53=ActionGeo_Lat, 54=ActionGeo_Long
                action_geo = ""
                if len(fields) > 50 and fields[50].strip():
                    action_geo = fields[50].strip()
                elif len(fields) > 51 and fields[51].strip():
                    action_geo = fields[51].strip()

                # Coordinates
                action_lat = ""
                action_lon = ""
                if len(fields) > 54 and fields[53].strip() and fields[54].strip():
                    try:
                        action_lat = f"{float(fields[53]):.2f}"
                        action_lon = f"{float(fields[54]):.2f}"
                    except ValueError:
                        pass

                a1 = actor1 or actor1_country or "Unknown actor"
                a2 = actor2 or actor2_country or "another party"

                action = _event_description(event_code)

                if goldstein >= 5:
                    sentiment = "Highly cooperative"
                elif goldstein >= 1:
                    sentiment = "Cooperative"
                elif goldstein <= -5:
                    sentiment = "Highly conflictual"
                elif goldstein <= -1:
                    sentiment = "Conflictual"
                else:
                    sentiment = "Neutral"

                location_part = f" in {action_geo}" if action_geo else ""
                coord_part = ""
                if action_lat and action_lon:
                    coord_part = f" [{action_lat},{action_lon}]"
                text = (
                    f"{a1} {action} {a2}{location_part}{coord_part}. "
                    f"{sentiment} event (Goldstein: {goldstein:+.1f}). "
                    f"Tone: {avg_tone:.1f}. "
                    f"Mentioned in {num_sources} sources"
                )

                ts = datetime.strptime(fields[1][:8], "%Y%m%d") if len(fields[1]) >= 8 else date

                events.append(RawEvent(
                    timestamp=ts,
                    source="gdelt",
                    text=text,
                ))
            except (ValueError, IndexError):
                continue

        return events

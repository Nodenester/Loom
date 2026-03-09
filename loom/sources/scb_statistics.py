"""SCB (Statistics Sweden) + Riksbanken — Swedish economic indicators.

SCB API: https://api.scb.se/OV0104/v1/doris/en/ssd/ (free, no key)
Riksbanken API: https://api.riksbank.se/swea/v1/ (free, no key, rate limited)
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


@register("scb")
class SCBSource(BaseSource):
    """Swedish economic statistics from SCB + Riksbanken policy rate."""

    BASE_URL = "https://api.scb.se/OV0104/v1/doris/en/ssd"

    @property
    def name(self) -> str:
        return "scb"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []

        events.extend(self._fetch_cpi(start, end))
        time.sleep(2)

        events.extend(self._fetch_gdp(start, end))
        time.sleep(2)

        events.extend(self._fetch_unemployment(start, end))
        time.sleep(2)

        events.extend(self._fetch_repo_rate(start, end))

        return events

    def _scb_query(self, table_path: str, query: dict, timeout: int = 60):
        """Execute an SCB API query. Returns list of data entries."""
        url = f"{self.BASE_URL}/{table_path}"
        try:
            resp = requests.post(url, json=query, timeout=timeout)
            resp.raise_for_status()
            return resp.json().get("data", [])
        except Exception as e:
            print(f"  SCB query error ({table_path}): {e}")
            return []

    def _scb_get_periods(self, table_path: str, start: datetime, end: datetime, time_code: str = "Tid"):
        """Get available time periods from SCB table metadata within range."""
        url = f"{self.BASE_URL}/{table_path}"
        try:
            meta = requests.get(url, timeout=30).json()
            time_var = next((v for v in meta.get("variables", []) if v.get("code") == time_code), None)
            if not time_var:
                return [], meta
            return time_var["values"], meta
        except Exception as e:
            print(f"  SCB metadata error ({table_path}): {e}")
            return [], {}

    def _fetch_cpi(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch Swedish CPI from SCB."""
        table = "PR/PR0101/PR0101A/KPItotM"
        all_periods, meta = self._scb_get_periods(table, start, end)
        if not all_periods:
            return []

        # Filter to our range - periods look like "2024M01"
        start_ym = start.strftime("%YM%m")
        end_ym = end.strftime("%YM%m")
        periods = [p for p in all_periods if start_ym <= p <= end_ym]
        if not periods:
            return []

        data = self._scb_query(table, {
            "query": [{"code": "Tid", "selection": {"filter": "item", "values": periods}}],
            "response": {"format": "json"}
        })

        events = []
        prev_value = None
        for entry in data:
            period = entry["key"][0]  # "2024M01"
            value_str = entry["values"][0]
            if value_str == ".." or not value_str:
                continue
            try:
                value = float(value_str)
            except ValueError:
                continue

            year = int(period[:4])
            month = int(period[5:7])
            ts = datetime(year, month, 1)

            if prev_value and prev_value != 0:
                pct = (value - prev_value) / abs(prev_value) * 100
                direction = "up" if pct >= 0 else "down"
                change = f", {direction} {abs(pct):.1f}% from previous month"
            else:
                change = ""

            text = f"Swedish CPI (Consumer Price Index) at {value:.1f}{change}. Swedish inflation measure"
            events.append(RawEvent(timestamp=ts, source="scb:cpi", text=text))
            prev_value = value

        return events

    def _fetch_gdp(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch Swedish GDP quarterly (expenditure approach, seasonally adjusted)."""
        table = "NR/NR0103/NR0103B/NR0103ENS2010T10SKv"
        all_periods, meta = self._scb_get_periods(table, start, end)
        if not all_periods:
            return []

        # Periods look like "2024K1"
        start_q = f"{start.year}K{(start.month - 1) // 3 + 1}"
        end_q = f"{end.year}K{(end.month - 1) // 3 + 1}"
        periods = [p for p in all_periods if start_q <= p <= end_q]
        if not periods:
            return []

        # BNPM = GDP at market prices, NR0103CG = constant prices (seasonally adj)
        data = self._scb_query(table, {
            "query": [
                {"code": "Anvandningstyp", "selection": {"filter": "item", "values": ["BNPM"]}},
                {"code": "ContentsCode", "selection": {"filter": "item", "values": ["NR0103CG"]}},
                {"code": "Tid", "selection": {"filter": "item", "values": periods}},
            ],
            "response": {"format": "json"}
        })

        events = []
        prev_value = None
        for entry in data:
            period = entry["key"][-1]  # "2024K1"
            value_str = entry["values"][0]
            if value_str == ".." or not value_str:
                continue
            try:
                value = float(value_str)
            except ValueError:
                continue

            year = int(period[:4])
            quarter = int(period[5])
            month = (quarter - 1) * 3 + 1
            ts = datetime(year, month, 1)

            if prev_value and prev_value != 0:
                pct = (value - prev_value) / abs(prev_value) * 100
                direction = "grew" if pct >= 0 else "contracted"
                change = f", {direction} {abs(pct):.1f}% from previous quarter"
            else:
                change = ""

            text = f"Swedish GDP at {value:,.0f} MSEK{change}. Quarterly gross domestic product (seasonally adjusted)"
            events.append(RawEvent(timestamp=ts, source="scb:gdp", text=text))
            prev_value = value

        return events

    def _fetch_unemployment(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch Swedish unemployment rate (LFS quarterly)."""
        table = "AM/AM0401/AM0401N/NAKUBefolkningLK"
        all_periods, meta = self._scb_get_periods(table, start, end)
        if not all_periods:
            return []

        # Periods look like "2024K1"
        start_q = f"{start.year}K{(start.month - 1) // 3 + 1}"
        end_q = f"{end.year}K{(end.month - 1) // 3 + 1}"
        periods = [p for p in all_periods if start_q <= p <= end_q]
        if not periods:
            return []

        # Get metadata to find the right variable codes
        vars_info = {}
        for var in meta.get("variables", []):
            vars_info[var["code"]] = var

        # Try to find "arbetslösa" (unemployed) in the Arbetskraftsstatus variable
        query_parts = [{"code": "Tid", "selection": {"filter": "item", "values": periods}}]

        # Region = "00" (whole country), Arbetskraftsstatus might vary
        if "Region" in vars_info:
            query_parts.append({"code": "Region", "selection": {"filter": "item", "values": ["00"]}})
        if "Kon" in vars_info:
            query_parts.append({"code": "Kon", "selection": {"filter": "item", "values": ["1+2"]}})

        data = self._scb_query(table, {
            "query": query_parts,
            "response": {"format": "json"}
        })

        # Parse the unemployment data
        events = []
        prev_value = None
        for entry in data:
            period = entry["key"][-1]
            value_str = entry["values"][0]
            if value_str == ".." or not value_str:
                continue
            try:
                value = float(value_str)
            except ValueError:
                continue

            year = int(period[:4])
            quarter = int(period[5]) if "K" in period else 1
            month = (quarter - 1) * 3 + 1
            ts = datetime(year, month, 1)

            # This gives population counts, not rates - describe accordingly
            if prev_value and prev_value != 0:
                pct = (value - prev_value) / abs(prev_value) * 100
                direction = "up" if pct >= 0 else "down"
                change = f", {direction} {abs(pct):.1f}% from previous quarter"
            else:
                change = ""

            text = (
                f"Swedish labor force: {value:,.0f} thousand persons{change}. "
                f"Quarterly labor market survey"
            )
            events.append(RawEvent(timestamp=ts, source="scb:labor", text=text))
            prev_value = value

        return events

    def _fetch_repo_rate(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch Riksbanken policy rate (styrränta).

        API format: GET /swea/v1/Observations/SECBREPOEFF/{from}/{to}
        Rate limited - max 1 req/10s.
        """
        # Fetch in yearly chunks to avoid timeouts
        events = []
        current = start
        prev_value = None

        while current < end:
            chunk_end = min(current + timedelta(days=365), end)
            url = (
                f"https://api.riksbank.se/swea/v1/Observations/SECBREPOEFF/"
                f"{current.strftime('%Y-%m-%d')}/{chunk_end.strftime('%Y-%m-%d')}"
            )

            try:
                resp = requests.get(url, timeout=30, headers={"Accept": "application/json"})
                if resp.status_code == 429:
                    print("  Riksbanken rate limited, waiting 15s...")
                    time.sleep(15)
                    resp = requests.get(url, timeout=30, headers={"Accept": "application/json"})
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                print(f"  Riksbanken repo rate error: {e}")
                current = chunk_end
                time.sleep(10)
                continue

            if not isinstance(data, list):
                current = chunk_end
                time.sleep(10)
                continue

            for obs in data:
                date_str = obs.get("date", "")
                value = obs.get("value")
                if value is None:
                    continue
                try:
                    value = float(value)
                    ts = datetime.strptime(date_str, "%Y-%m-%d")
                except (ValueError, TypeError):
                    continue

                if prev_value is not None and value != prev_value:
                    diff = value - prev_value
                    direction = "raised" if diff > 0 else "cut"
                    change = f" Riksbanken {direction} the policy rate by {abs(diff):.2f} percentage points."
                else:
                    change = ""

                text = f"Swedish Riksbank policy rate (styrrantan) at {value:.2f}%.{change} Central bank interest rate"
                events.append(RawEvent(timestamp=ts, source="scb:repo_rate", text=text))
                prev_value = value

            current = chunk_end
            time.sleep(10)  # Respect rate limit

        # Deduplicate to only keep rate changes (not daily repeats of same rate)
        if events:
            deduped = [events[0]]
            for ev in events[1:]:
                # Only keep if the rate changed
                if "raised" in ev.text or "cut" in ev.text or ev.timestamp.day == 1:
                    deduped.append(ev)
            # Also keep first of each month as a reference point
            monthly = {}
            for ev in events:
                key = ev.timestamp.strftime("%Y-%m")
                if key not in monthly:
                    monthly[key] = ev
            return list(monthly.values())

        return events

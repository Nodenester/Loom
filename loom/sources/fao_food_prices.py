"""FAO Food Price Index — global food commodity prices.

Uses the World Bank Commodity Price Data API as the primary source,
which includes the FAO Food Price Index components (cereals, oils, meat, dairy, sugar).
Free, no key needed.

Fallback: FAO's published CSV data for the Food Price Index.

Monthly data since ~1960 (World Bank) or 1990 (FAO FPI).
Correlates with inflation, social unrest, agricultural markets, and geopolitics.
"""

import time
import requests
from datetime import datetime

from .base import RawEvent, BaseSource
from . import register


# World Bank commodity indicators related to food prices
# (indicator_code, human_name, category)
FOOD_INDICATORS = [
    # Aggregated price indices (2010 = 100)
    ("PFOOD", "Food Price Index", "food"),
    ("PGRAINS", "Grains Price Index", "cereals"),
    ("PFATS_OILS", "Fats & Oils Price Index", "oils"),
    # Individual key commodities (USD/mt unless noted)
    ("WHEAT_US_HRW", "Wheat (US Hard Red Winter)", "cereals"),
    ("MAIZE", "Maize (US No.2 Yellow)", "cereals"),
    ("RICE_05", "Rice (Thailand, 5%)", "cereals"),
    ("SOYBEAN", "Soybeans", "oils"),
    ("PALM_OIL", "Palm Oil", "oils"),
    ("SUGAR_WLD", "Sugar (World, ISA)", "sugar"),
    ("BEEF", "Beef (Australian/NZ)", "meat"),
    ("CHICKEN", "Chicken (US, broiler)", "meat"),
]

# FAO Food Price Index CSV fallback
FAO_CSV_URL = (
    "https://www.fao.org/fileadmin/templates/worldfood/"
    "Reports_and_docs/Food_price_indices_data_feb24.csv"
)


@register("fao_food")
class FAOFoodPriceSource(BaseSource):
    """Global food commodity prices — FAO indices and key crops."""

    # World Bank Commodity Price API
    WB_API = "https://api.worldbank.org/v2/country/all/indicator"

    @property
    def name(self) -> str:
        return "fao_food"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch food price data from World Bank API."""
        events = []

        # Try World Bank commodity price data (pink sheet)
        wb_events = self._fetch_world_bank(start, end)
        events.extend(wb_events)

        # If World Bank didn't return much, try FAO CSV fallback
        if len(events) < 10:
            print("  FAO: World Bank data sparse, trying FAO CSV fallback...")
            try:
                fao_events = self._fetch_fao_csv(start, end)
                events.extend(fao_events)
            except Exception as e:
                print(f"  FAO CSV fallback error: {e}")

        return events

    def _fetch_world_bank(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch from World Bank commodity price (Pink Sheet) API."""
        events = []
        date_range = f"{start.strftime('%Y')}:{end.strftime('%Y')}"

        for indicator, human_name, category in FOOD_INDICATORS:
            try:
                indicator_events = self._fetch_wb_indicator(
                    indicator, human_name, category, date_range, start, end
                )
                events.extend(indicator_events)
            except Exception as e:
                print(f"  FAO/WB error for {indicator}: {e}")
            time.sleep(0.3)

        return events

    def _fetch_wb_indicator(
        self, indicator: str, human_name: str, category: str,
        date_range: str, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Fetch a single World Bank commodity indicator."""
        # World Bank uses different endpoint for commodity prices
        # The commodity prices are available via the GEM Commodities dataset
        url = (
            f"https://api.worldbank.org/v2/country/WLD/indicator/"
            f"DPRICE.{indicator}"
        )
        params = {
            "date": date_range,
            "format": "json",
            "per_page": 500,
        }

        try:
            resp = requests.get(url, params=params, timeout=30)
            if resp.status_code != 200:
                # Try alternative: direct commodity price endpoint
                return self._fetch_wb_commodity_alt(
                    indicator, human_name, category, date_range, start, end
                )
            data = resp.json()
        except Exception:
            return self._fetch_wb_commodity_alt(
                indicator, human_name, category, date_range, start, end
            )

        if not isinstance(data, list) or len(data) < 2:
            return self._fetch_wb_commodity_alt(
                indicator, human_name, category, date_range, start, end
            )

        events = []
        observations = data[1] or []
        prev_value = None

        # Sort chronologically (WB returns newest first)
        observations.sort(key=lambda x: x.get("date", ""))

        for obs in observations:
            value = obs.get("value")
            if value is None:
                continue

            date_str = obs.get("date", "")
            ts = self._parse_wb_date(date_str)
            if ts is None or ts < start or ts >= end:
                prev_value = value
                continue

            text = self._make_text(
                human_name, category, value, prev_value, ts
            )
            events.append(RawEvent(
                timestamp=ts,
                source="fao:food_price_index",
                text=text,
            ))
            prev_value = value

        return events

    def _fetch_wb_commodity_alt(
        self, indicator: str, human_name: str, category: str,
        date_range: str, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Alternative: Use World Bank GEM (Global Economic Monitor) commodities."""
        # GEM commodity price monthly data
        url = f"https://api.worldbank.org/v2/country/WLD/indicator/CM.MKT.{indicator}"
        params = {
            "date": date_range,
            "format": "json",
            "per_page": 500,
            "frequency": "M",
        }

        try:
            resp = requests.get(url, params=params, timeout=30)
            if resp.status_code != 200:
                return []
            data = resp.json()
        except Exception:
            return []

        if not isinstance(data, list) or len(data) < 2:
            return []

        events = []
        observations = data[1] or []
        prev_value = None
        observations.sort(key=lambda x: x.get("date", ""))

        for obs in observations:
            value = obs.get("value")
            if value is None:
                continue

            date_str = obs.get("date", "")
            ts = self._parse_wb_date(date_str)
            if ts is None or ts < start or ts >= end:
                prev_value = value
                continue

            text = self._make_text(human_name, category, value, prev_value, ts)
            events.append(RawEvent(
                timestamp=ts,
                source="fao:food_price_index",
                text=text,
            ))
            prev_value = value

        return events

    def _fetch_fao_csv(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fallback: Fetch FAO Food Price Index from published CSV."""
        events = []

        resp = requests.get(FAO_CSV_URL, timeout=30, headers={
            "User-Agent": "LoomProject/1.0 (research)"
        })
        if resp.status_code != 200:
            print(f"  FAO CSV: HTTP {resp.status_code}")
            return []

        lines = resp.text.strip().split("\n")
        if len(lines) < 2:
            return []

        # Parse CSV header to find columns
        header = lines[0].strip().split(",")
        header = [h.strip().strip('"') for h in header]

        # Expected columns: Date, Food Price Index, Meat, Dairy, Cereals, Oils, Sugar
        date_col = 0
        index_cols = {}
        for i, h in enumerate(header):
            h_lower = h.lower()
            if "food" in h_lower and "price" in h_lower and "index" in h_lower:
                index_cols["Food Price Index"] = i
            elif "meat" in h_lower:
                index_cols["Meat"] = i
            elif "dairy" in h_lower:
                index_cols["Dairy"] = i
            elif "cereal" in h_lower:
                index_cols["Cereals"] = i
            elif "oil" in h_lower:
                index_cols["Oils"] = i
            elif "sugar" in h_lower:
                index_cols["Sugar"] = i

        prev_values = {}

        for line in lines[1:]:
            fields = line.strip().split(",")
            if len(fields) < 2:
                continue

            # Parse date
            date_str = fields[date_col].strip().strip('"')
            ts = self._parse_fao_date(date_str)
            if ts is None or ts < start or ts >= end:
                continue

            for col_name, col_idx in index_cols.items():
                if col_idx >= len(fields):
                    continue
                try:
                    value = float(fields[col_idx].strip().strip('"'))
                except (ValueError, IndexError):
                    continue

                prev = prev_values.get(col_name)
                if prev and prev != 0:
                    pct = (value - prev) / abs(prev) * 100
                    direction = "up" if pct >= 0 else "down"
                    change = f", {direction} {abs(pct):.1f}% from previous month"
                else:
                    change = ""

                month_str = ts.strftime("%B %Y")
                text = (
                    f"[Food prices] FAO {col_name} at {value:.1f} ({month_str}){change}. "
                    f"Global food commodity price tracking"
                )
                events.append(RawEvent(
                    timestamp=ts,
                    source="fao:food_price_index",
                    text=text,
                ))
                prev_values[col_name] = value

        return events

    def _make_text(
        self, human_name: str, category: str, value: float,
        prev_value: float | None, ts: datetime
    ) -> str:
        """Build narrative text for a food price data point."""
        if prev_value is not None and prev_value != 0:
            pct = (value - prev_value) / abs(prev_value) * 100
            direction = "up" if pct >= 0 else "down"
            change = f", {direction} {abs(pct):.1f}% from previous period"
        else:
            change = ""

        month_str = ts.strftime("%B %Y")

        # Add context based on category
        context = {
            "food": "Global food commodity prices aggregate",
            "cereals": "Staple grain prices affecting food security",
            "oils": "Vegetable oils and fats market",
            "sugar": "Global sugar market",
            "meat": "Livestock and meat market",
        }.get(category, "Global food commodity")

        return (
            f"[Food prices] {human_name} at {value:,.1f} ({month_str}){change}. "
            f"{context}"
        )

    def _parse_wb_date(self, date_str: str) -> datetime | None:
        """Parse World Bank date strings: '2023', '2023M01', '2023Q1'."""
        try:
            if "M" in date_str:
                parts = date_str.split("M")
                return datetime(int(parts[0]), int(parts[1]), 1)
            elif "Q" in date_str:
                parts = date_str.split("Q")
                month = (int(parts[1]) - 1) * 3 + 1
                return datetime(int(parts[0]), month, 1)
            elif len(date_str) == 4:
                return datetime(int(date_str), 1, 1)
        except (ValueError, IndexError):
            pass
        return None

    def _parse_fao_date(self, date_str: str) -> datetime | None:
        """Parse FAO CSV date formats: '2023-01', 'Jan-2023', '01/2023', etc."""
        for fmt in ["%Y-%m", "%b-%Y", "%m/%Y", "%Y/%m", "%B %Y"]:
            try:
                return datetime.strptime(date_str, fmt)
            except ValueError:
                continue
        return None

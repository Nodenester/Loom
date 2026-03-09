"""Eurostat — EU-wide economic statistics.

API: https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/
Free, no key. JSON format via the SDMX REST API.

Covers: GDP, unemployment, inflation (HICP), trade balance, industrial production,
government debt-to-GDP ratio across EU member states.
"""

import time
import requests
from datetime import datetime
from collections import defaultdict

from .base import RawEvent, BaseSource
from . import register


# Datasets to fetch — (dataset_id, indicator_name, description, unit, filter_params)
EUROSTAT_DATASETS = [
    # GDP growth rate (quarterly, seasonally adjusted, % change on previous quarter)
    (
        "namq_10_gdp",
        "GDP growth",
        "Gross domestic product, quarterly growth rate",
        "%",
        {"na_item": "B1GQ", "s_adj": "SCA", "unit": "CLV_PCH_PRE"},
    ),
    # Unemployment rate (monthly, seasonally adjusted)
    (
        "une_rt_m",
        "Unemployment rate",
        "Harmonised unemployment rate",
        "%",
        {"s_adj": "SA", "age": "TOTAL", "sex": "T", "unit": "PC_ACT"},
    ),
    # HICP inflation (monthly, annual rate of change)
    (
        "prc_hicp_manr",
        "HICP inflation",
        "Harmonised Index of Consumer Prices, annual rate of change",
        "%",
        {"coicop": "CP00", "unit": "RCH_A"},
    ),
    # Industrial production (monthly, seasonally adjusted)
    (
        "sts_inpr_m",
        "Industrial production",
        "Industrial production index",
        "index",
        {"s_adj": "SCA", "nace_r2": "B-D", "unit": "I15"},
    ),
    # Government debt-to-GDP (quarterly)
    (
        "gov_10q_ggdebt",
        "Government debt-to-GDP",
        "Government consolidated gross debt as % of GDP",
        "% of GDP",
        {"na_item": "GD", "unit": "PC_GDP", "sector": "S13"},
    ),
]

# Key EU countries to track (ISO 2-letter codes)
EU_COUNTRIES = {
    "DE": "Germany", "FR": "France", "IT": "Italy", "ES": "Spain",
    "NL": "Netherlands", "BE": "Belgium", "AT": "Austria",
    "SE": "Sweden", "DK": "Denmark", "FI": "Finland",
    "PL": "Poland", "PT": "Portugal", "GR": "Greece",
    "IE": "Ireland", "CZ": "Czechia",
    "EU27_2020": "EU-27", "EA20": "Euro area",
}


@register("eurostat")
class EurostatSource(BaseSource):
    """EU economic data from Eurostat — GDP, unemployment, inflation, etc."""

    BASE_URL = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data"

    @property
    def name(self) -> str:
        return "eurostat"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []

        for dataset_id, indicator, description, unit, filters in EUROSTAT_DATASETS:
            try:
                ds_events = self._fetch_dataset(
                    dataset_id, indicator, description, unit, filters, start, end
                )
                events.extend(ds_events)
                print(f"  Eurostat {indicator}: {len(ds_events)} events")
            except Exception as e:
                print(f"  Eurostat error for {dataset_id}: {e}")
            time.sleep(2)

        return events

    def _fetch_dataset(
        self, dataset_id: str, indicator: str, description: str,
        unit: str, filters: dict, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Fetch a single Eurostat dataset for key countries via JSON-stat API."""
        # Use the JSON-stat 2.0 endpoint directly (SDMX gives 406 errors)
        return self._fetch_jsonstat(
            dataset_id, indicator, description, unit, filters, start, end
        )

    def _fetch_jsonstat(
        self, dataset_id: str, indicator: str, description: str,
        unit: str, filters: dict, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Fetch via the JSON-stat 2.0 endpoint."""
        # Build filter string — geo needs separate params for each country
        filter_parts = []
        for key, val in filters.items():
            filter_parts.append(f"{key}={val}")
        for geo_code in EU_COUNTRIES.keys():
            filter_parts.append(f"geo={geo_code}")
        filter_parts.append(f"startPeriod={start.strftime('%Y')}")
        filter_parts.append(f"endPeriod={end.strftime('%Y')}")
        filter_str = "&".join(filter_parts)

        url = (
            f"https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
            f"{dataset_id}?{filter_str}"
        )

        try:
            resp = requests.get(url, timeout=60)
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"    Eurostat JSON-stat error: {e}")
            return []

        return self._parse_jsonstat(data, indicator, description, unit, start, end)

    def _parse_sdmx_json(
        self, data: dict, indicator: str, description: str,
        unit: str, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Parse SDMX JSON response."""
        events = []
        try:
            datasets = data.get("dataSets", [{}])
            if not datasets:
                return []
            series_data = datasets[0].get("series", {})
            dimensions = data.get("structure", {}).get("dimensions", {})

            # Map dimension indices to labels
            obs_dims = dimensions.get("observation", [{}])
            series_dims = dimensions.get("series", [])

            time_values = {}
            geo_values = {}
            for dim in obs_dims:
                if dim.get("id") == "TIME_PERIOD":
                    time_values = {str(i): v.get("id", "") for i, v in enumerate(dim.get("values", []))}
            for dim in series_dims:
                if dim.get("id") == "geo" or dim.get("id") == "GEO":
                    geo_values = {str(i): v.get("id", "") for i, v in enumerate(dim.get("values", []))}

            for series_key, series in series_data.items():
                # Extract geo from series key
                key_parts = series_key.split(":")
                geo_idx = None
                for i, dim in enumerate(series_dims):
                    if dim.get("id") in ("geo", "GEO"):
                        geo_idx = i
                        break
                if geo_idx is not None and geo_idx < len(key_parts):
                    geo_code = geo_values.get(key_parts[geo_idx], "")
                else:
                    geo_code = ""

                country = EU_COUNTRIES.get(geo_code, geo_code)

                observations = series.get("observations", {})
                prev_value = None
                for obs_key, obs_val in sorted(observations.items(), key=lambda x: x[0]):
                    period = time_values.get(obs_key, "")
                    value = obs_val[0] if obs_val else None
                    if value is None:
                        continue

                    ts = self._period_to_datetime(period)
                    if ts is None or ts < start or ts >= end:
                        prev_value = value
                        continue

                    events.append(self._make_event(
                        ts, country, geo_code, indicator, description,
                        value, unit, prev_value
                    ))
                    prev_value = value

        except Exception as e:
            print(f"    SDMX parse error: {e}")

        return events

    def _parse_jsonstat(
        self, data: dict, indicator: str, description: str,
        unit: str, start: datetime, end: datetime
    ) -> list[RawEvent]:
        """Parse JSON-stat 2.0 response."""
        events = []
        try:
            # JSON-stat format
            dims = data.get("dimension", {})
            values = data.get("value", {})
            sizes = data.get("size", [])
            dim_ids = data.get("id", [])

            if not values or not dims:
                return []

            # Get geo and time dimension mappings
            geo_dim = dims.get("geo", {}).get("category", {}).get("index", {})
            time_dim = dims.get("time", dims.get("TIME_PERIOD", {})).get("category", {}).get("index", {})
            geo_labels = dims.get("geo", {}).get("category", {}).get("label", {})

            if not geo_dim or not time_dim:
                return []

            # Calculate strides for dimension indexing
            geo_pos = dim_ids.index("geo") if "geo" in dim_ids else None
            time_pos = next((dim_ids.index(d) for d in dim_ids if d.lower() in ("time", "time_period")), None)

            if geo_pos is None or time_pos is None:
                return []

            # Compute stride multipliers
            strides = [1] * len(sizes)
            for i in range(len(sizes) - 2, -1, -1):
                strides[i] = strides[i + 1] * sizes[i + 1]

            for geo_code, geo_idx in geo_dim.items():
                country = EU_COUNTRIES.get(geo_code, geo_labels.get(geo_code, geo_code))
                prev_value = None

                for period, time_idx in sorted(time_dim.items(), key=lambda x: x[0]):
                    ts = self._period_to_datetime(period)
                    if ts is None or ts < start or ts >= end:
                        continue

                    # Calculate flat index
                    flat_idx = 0
                    for dim_i, dim_name in enumerate(dim_ids):
                        if dim_name == "geo":
                            flat_idx += geo_idx * strides[dim_i]
                        elif dim_name.lower() in ("time", "time_period"):
                            flat_idx += time_idx * strides[dim_i]
                        # Other dimensions: use index 0 (already filtered)

                    value = values.get(str(flat_idx))
                    if value is None:
                        continue

                    events.append(self._make_event(
                        ts, country, geo_code, indicator, description,
                        value, unit, prev_value
                    ))
                    prev_value = value

        except Exception as e:
            print(f"    JSON-stat parse error: {e}")

        return events

    def _make_event(
        self, ts: datetime, country: str, geo_code: str,
        indicator: str, description: str, value: float,
        unit: str, prev_value: float | None
    ) -> RawEvent:
        """Create a narrative RawEvent from a data point."""
        if prev_value is not None and prev_value != 0:
            pct = (value - prev_value) / abs(prev_value) * 100
            direction = "up" if pct >= 0 else "down"
            change = f", {direction} {abs(pct):.1f}% from previous period"
        else:
            change = ""

        text = (
            f"[EU economics] {country} {indicator}: {value:.2f}{unit}{change}. "
            f"{description}"
        )
        return RawEvent(
            timestamp=ts,
            source=f"eurostat:{indicator.lower().replace(' ', '_')}",
            text=text,
        )

    def _period_to_datetime(self, period: str) -> datetime | None:
        """Convert Eurostat period strings to datetime.
        Formats: '2023', '2023-Q1', '2023-01', '2023M01'
        """
        try:
            if "Q" in period:
                year, q = period.split("-Q")
                month = (int(q) - 1) * 3 + 1
                return datetime(int(year), month, 1)
            elif "M" in period:
                year, month = period.split("M")
                return datetime(int(year), int(month), 1)
            elif "-" in period and len(period) == 7:
                return datetime.strptime(period, "%Y-%m")
            elif len(period) == 4:
                return datetime(int(period), 1, 1)
        except (ValueError, IndexError):
            pass
        return None

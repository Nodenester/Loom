"""Ocean climate indices — ENSO, PDO, AMO, IOD, and Arctic sea ice extent.

Tracks major ocean-atmosphere oscillation patterns that drive global weather,
agriculture, and commodity prices. All data from NOAA public archives.

Free, no API key. Data updated monthly.

Indices:
- ENSO (ONI): El Nino/La Nina from CPC
- PDO: Pacific Decadal Oscillation from NCEI
- AMO: Atlantic Multidecadal Oscillation from PSL
- IOD (DMI): Indian Ocean Dipole from PSL
- Arctic sea ice extent: from NSIDC
"""

import re
import time
import requests
from datetime import datetime, timedelta
from io import StringIO

from .base import RawEvent, BaseSource
from . import register


# ENSO ONI thresholds and classifications
ENSO_CATEGORIES = [
    (2.0, "Very Strong El Nino"),
    (1.5, "Strong El Nino"),
    (1.0, "Moderate El Nino"),
    (0.5, "Weak El Nino"),
    (-0.5, "Neutral ENSO conditions"),
    (-1.0, "Weak La Nina"),
    (-1.5, "Moderate La Nina"),
    (-2.0, "Strong La Nina"),
    (float("-inf"), "Very Strong La Nina"),
]

# Seasonal code to month mapping (uses the MIDDLE month)
SEASON_TO_MONTH = {
    "DJF": 1, "JFM": 2, "FMA": 3, "MAM": 4,
    "AMJ": 5, "MJJ": 6, "JJA": 7, "JAS": 8,
    "ASO": 9, "SON": 10, "OND": 11, "NDJ": 12,
}

MONTH_NAMES = [
    "", "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def _classify_enso(oni_value: float) -> str:
    """Classify ENSO state from ONI value."""
    for threshold, label in ENSO_CATEGORIES:
        if oni_value >= threshold:
            return label
    return "Very Strong La Nina"


def _enso_impacts(oni_value: float) -> str:
    """Describe expected impacts based on ENSO state."""
    if oni_value >= 1.0:
        return (
            "Expected impacts: drought in Australia/SE Asia/India, "
            "heavy rains in western Americas, warmer global temperatures, "
            "disrupted monsoons, coral bleaching risk"
        )
    elif oni_value >= 0.5:
        return (
            "Expected impacts: slightly drier conditions in western Pacific, "
            "wetter eastern Pacific, mild global temperature increase"
        )
    elif oni_value <= -1.0:
        return (
            "Expected impacts: increased rainfall in Australia/SE Asia/India, "
            "drought in western Americas, cooler global temperatures, "
            "enhanced Atlantic hurricane activity"
        )
    elif oni_value <= -0.5:
        return (
            "Expected impacts: slightly wetter western Pacific, "
            "drier eastern Pacific, mild cooling effect"
        )
    else:
        return "Near-neutral conditions with no strong ENSO-driven impacts expected"


@register("ocean_data")
class OceanDataSource(BaseSource):
    """Ocean climate indices from NOAA — ENSO, PDO, AMO, IOD, Arctic ice.

    These indices are critical drivers of global weather patterns,
    agricultural yields, and commodity prices.
    """

    # Data URLs (all NOAA public, no key needed)
    ONI_URL = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"
    PDO_URL = "https://www.ncei.noaa.gov/pub/data/cmb/ersst/v5/index/ersst.v5.pdo.dat"
    AMO_URL = "https://psl.noaa.gov/data/correlation/amon.us.long.data"
    IOD_URL = "https://psl.noaa.gov/gcos_wgsp/Timeseries/Data/dmi.had.long.data"
    ARCTIC_ICE_URL = "https://noaadata.apps.nsidc.org/NOAA/G02135/north/daily/data/N_seaice_extent_daily_v4.0.csv"

    @property
    def name(self) -> str:
        return "ocean_data"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch all ocean climate indices within the date range."""
        events = []

        # ENSO ONI (highest priority)
        try:
            enso_events = self._fetch_enso(start, end)
            events.extend(enso_events)
            print(f"  ENSO ONI: {len(enso_events)} records")
        except Exception as e:
            print(f"  ENSO ONI error: {e}")
        time.sleep(0.5)

        # PDO
        try:
            pdo_events = self._fetch_pdo(start, end)
            events.extend(pdo_events)
            print(f"  PDO: {len(pdo_events)} records")
        except Exception as e:
            print(f"  PDO error: {e}")
        time.sleep(0.5)

        # AMO
        try:
            amo_events = self._fetch_amo(start, end)
            events.extend(amo_events)
            print(f"  AMO: {len(amo_events)} records")
        except Exception as e:
            print(f"  AMO error: {e}")
        time.sleep(0.5)

        # IOD
        try:
            iod_events = self._fetch_iod(start, end)
            events.extend(iod_events)
            print(f"  IOD: {len(iod_events)} records")
        except Exception as e:
            print(f"  IOD error: {e}")
        time.sleep(0.5)

        # Arctic sea ice extent
        try:
            ice_events = self._fetch_arctic_ice(start, end)
            events.extend(ice_events)
            print(f"  Arctic ice: {len(ice_events)} records")
        except Exception as e:
            print(f"  Arctic ice error: {e}")

        return events

    # ── ENSO ONI ───────────────────────────────────────────────────────

    def _fetch_enso(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch ENSO Oceanic Nino Index (ONI) from CPC.

        Format: columns SEAS, YR, TOTAL, ANOM separated by whitespace.
        SEAS is a 3-letter rolling seasonal code (DJF, JFM, ..., NDJ).
        """
        resp = requests.get(self.ONI_URL, timeout=30)
        resp.raise_for_status()

        events = []
        for line in resp.text.strip().split("\n"):
            line = line.strip()
            if not line or line.startswith("SEAS") or line.startswith("#"):
                continue

            parts = line.split()
            if len(parts) < 4:
                continue

            try:
                season = parts[0]
                year = int(parts[1])
                anom = float(parts[3])
            except (ValueError, IndexError):
                continue

            month = SEASON_TO_MONTH.get(season)
            if month is None:
                continue

            ts = datetime(year, month, 15)
            if ts < start or ts >= end:
                continue

            category = _classify_enso(anom)
            impacts = _enso_impacts(anom)

            text = (
                f"[Ocean] El Nino Southern Oscillation (ENSO): ONI index "
                f"{anom:+.2f} ({MONTH_NAMES[month]} {year}). "
                f"{category} in Pacific Ocean. {impacts}"
            )

            events.append(RawEvent(
                timestamp=ts,
                source="ocean:enso",
                text=text,
            ))

        return events

    # ── PDO ────────────────────────────────────────────────────────────

    def _fetch_pdo(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch Pacific Decadal Oscillation index from NCEI.

        Format: Year  Jan  Feb  Mar ... Dec  (space-separated).
        Missing values are 99.99.
        """
        resp = requests.get(self.PDO_URL, timeout=30)
        resp.raise_for_status()

        events = []
        lines = resp.text.strip().split("\n")

        for line in lines:
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 13:
                continue

            try:
                year = int(parts[0])
            except ValueError:
                continue

            for month_idx in range(1, 13):
                try:
                    value = float(parts[month_idx])
                except (ValueError, IndexError):
                    continue

                if abs(value) > 90:  # Missing data marker (99.99)
                    continue

                ts = datetime(year, month_idx, 15)
                if ts < start or ts >= end:
                    continue

                # Classify PDO phase
                if value > 1.0:
                    phase = "Strong positive (warm) phase"
                    impact = (
                        "Enhanced El Nino-like conditions. Warmer SST in "
                        "eastern Pacific, drier Pacific Northwest, wetter US Southwest"
                    )
                elif value > 0.5:
                    phase = "Moderate positive (warm) phase"
                    impact = (
                        "Mild El Nino amplification. Above-average SST in "
                        "eastern Pacific"
                    )
                elif value > -0.5:
                    phase = "Near-neutral phase"
                    impact = "No strong PDO-driven pattern"
                elif value > -1.0:
                    phase = "Moderate negative (cool) phase"
                    impact = (
                        "Mild La Nina amplification. Below-average SST in "
                        "eastern Pacific"
                    )
                else:
                    phase = "Strong negative (cool) phase"
                    impact = (
                        "Enhanced La Nina-like conditions. Cooler SST in "
                        "eastern Pacific, wetter Pacific Northwest"
                    )

                text = (
                    f"[Ocean] Pacific Decadal Oscillation (PDO): index "
                    f"{value:+.2f} ({MONTH_NAMES[month_idx]} {year}). "
                    f"{phase}. {impact}. "
                    f"Multi-decadal Pacific climate pattern"
                )

                events.append(RawEvent(
                    timestamp=ts,
                    source="ocean:pdo",
                    text=text,
                ))

        return events

    # ── AMO ────────────────────────────────────────────────────────────

    def _fetch_amo(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch Atlantic Multidecadal Oscillation index from NOAA PSL.

        Format: first line is 'startYear endYear', then rows of
        year + 12 monthly values. Missing = -99.990.
        Ends with a line of -99.990 values and metadata.
        """
        resp = requests.get(self.AMO_URL, timeout=30)
        resp.raise_for_status()

        events = []
        lines = resp.text.strip().split("\n")

        for line in lines:
            line = line.strip()
            if not line:
                continue

            parts = line.split()
            if len(parts) < 13:
                continue

            try:
                year = int(parts[0])
                if year < 1850 or year > 2100:
                    continue
            except ValueError:
                continue

            for month_idx in range(1, 13):
                try:
                    value = float(parts[month_idx])
                except (ValueError, IndexError):
                    continue

                if value < -90:  # Missing data marker (-99.990)
                    continue

                ts = datetime(year, month_idx, 15)
                if ts < start or ts >= end:
                    continue

                # Classify AMO phase
                if value > 0.2:
                    phase = "Warm phase"
                    impact = (
                        "Enhanced Atlantic hurricane activity, drier conditions "
                        "in central US, wetter in Europe and Sahel"
                    )
                elif value > 0.0:
                    phase = "Weakly warm phase"
                    impact = (
                        "Slightly elevated Atlantic hurricane risk, "
                        "minor precipitation shifts"
                    )
                elif value > -0.2:
                    phase = "Weakly cool phase"
                    impact = (
                        "Slightly reduced Atlantic hurricane activity, "
                        "minor precipitation shifts"
                    )
                else:
                    phase = "Cool phase"
                    impact = (
                        "Reduced Atlantic hurricane activity, wetter central US, "
                        "drier Sahel and Europe"
                    )

                text = (
                    f"[Ocean] Atlantic Multidecadal Oscillation (AMO): index "
                    f"{value:+.3f} ({MONTH_NAMES[month_idx]} {year}). "
                    f"{phase}. {impact}. "
                    f"Multi-decadal North Atlantic SST pattern"
                )

                events.append(RawEvent(
                    timestamp=ts,
                    source="ocean:amo",
                    text=text,
                ))

        return events

    # ── IOD ────────────────────────────────────────────────────────────

    def _fetch_iod(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch Indian Ocean Dipole Mode Index from NOAA PSL.

        Format: first line is 'startYear endYear', then rows of
        year + 12 monthly values. Missing = -9999.000.
        """
        resp = requests.get(self.IOD_URL, timeout=30)
        resp.raise_for_status()

        events = []
        lines = resp.text.strip().split("\n")

        for line in lines:
            line = line.strip()
            if not line:
                continue

            parts = line.split()
            if len(parts) < 13:
                continue

            try:
                year = int(parts[0])
                if year < 1850 or year > 2100:
                    continue
            except ValueError:
                continue

            for month_idx in range(1, 13):
                try:
                    value = float(parts[month_idx])
                except (ValueError, IndexError):
                    continue

                if value < -9000:  # Missing data marker (-9999.000)
                    continue

                ts = datetime(year, month_idx, 15)
                if ts < start or ts >= end:
                    continue

                # Classify IOD phase
                if value > 0.4:
                    phase = "Positive IOD"
                    impact = (
                        "Drier conditions in Indonesia/Australia, "
                        "increased rainfall in East Africa and India. "
                        "Enhanced wildfire risk in SE Asia/Australia"
                    )
                elif value > 0.0:
                    phase = "Weakly positive IOD"
                    impact = (
                        "Slight reduction in Indonesian rainfall, "
                        "minor East African rainfall increase"
                    )
                elif value > -0.4:
                    phase = "Weakly negative IOD"
                    impact = (
                        "Slight increase in Indonesian rainfall, "
                        "minor East African rainfall decrease"
                    )
                else:
                    phase = "Negative IOD"
                    impact = (
                        "Wetter conditions in Indonesia/Australia, "
                        "drier East Africa. Enhanced flooding risk in SE Asia"
                    )

                text = (
                    f"[Ocean] Indian Ocean Dipole (IOD): DMI index "
                    f"{value:+.3f} ({MONTH_NAMES[month_idx]} {year}). "
                    f"{phase}. {impact}. "
                    f"Indian Ocean SST dipole pattern"
                )

                events.append(RawEvent(
                    timestamp=ts,
                    source="ocean:iod",
                    text=text,
                ))

        return events

    # ── Arctic Sea Ice ─────────────────────────────────────────────────

    def _fetch_arctic_ice(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch Arctic sea ice extent from NSIDC.

        Uses the single comprehensive daily extent CSV (v4.0) that contains
        all data from 1978 to present. Aggregates daily values into monthly
        summaries.
        """
        daily_url = (
            "https://noaadata.apps.nsidc.org/NOAA/G02135/north/daily/data/"
            "N_seaice_extent_daily_v4.0.csv"
        )

        resp = requests.get(daily_url, timeout=60, headers={
            "User-Agent": "LoomProject/1.0 (world-state research)",
        })
        resp.raise_for_status()

        lines = resp.text.strip().split("\n")

        # Skip the two header lines:
        # Line 0: "Year, Month, Day,     Extent,    Missing, Source Data"
        # Line 1: "YYYY,    MM,  DD, 10^6 sq km, ..."
        # Data starts at line 2

        # Aggregate daily data into monthly averages
        # Key: (year, month) -> list of daily extent values
        monthly_extents: dict[tuple[int, int], list[float]] = {}

        for line in lines[2:]:
            line = line.strip()
            if not line:
                continue

            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 4:
                continue

            try:
                year = int(parts[0])
                month = int(parts[1])
                extent = float(parts[3])
            except (ValueError, IndexError):
                continue

            # Quick filter: skip years outside our range
            if year < start.year or year > end.year:
                continue

            key = (year, month)
            if key not in monthly_extents:
                monthly_extents[key] = []
            monthly_extents[key].append(extent)

        # 1981-2010 average Arctic sea ice extent by month (million km^2)
        # Source: NSIDC Sea Ice Index climatology
        avg_extent = {
            1: 13.06, 2: 14.36, 3: 15.04, 4: 13.87, 5: 12.70, 6: 11.26,
            7: 8.97, 8: 6.75, 9: 5.35, 10: 7.30, 11: 9.82, 12: 12.15,
        }

        events = []
        for (year, month), extents in sorted(monthly_extents.items()):
            ts = datetime(year, month, 15)
            if ts < start or ts >= end:
                continue

            avg_val = sum(extents) / len(extents)
            baseline = avg_extent.get(month, 10.0)
            anomaly_pct = ((avg_val - baseline) / baseline) * 100

            if anomaly_pct < -15:
                status = "Extremely low ice extent"
                impact = "Significant Arctic warming indicator. Accelerated feedback loop"
            elif anomaly_pct < -10:
                status = "Very low ice extent"
                impact = "Major climate change signal. Potential jet stream disruption"
            elif anomaly_pct < -5:
                status = "Below-average ice extent"
                impact = "Climate change indicator. Shipping route changes in Arctic"
            elif anomaly_pct < 5:
                status = "Near-average ice extent"
                impact = "Normal Arctic conditions for this time of year"
            else:
                status = "Above-average ice extent"
                impact = "Slightly above normal Arctic ice coverage"

            direction = "below" if anomaly_pct < 0 else "above"

            text = (
                f"[Ocean] Arctic sea ice extent: {avg_val:.2f} million km2 "
                f"({MONTH_NAMES[month]} {year}). "
                f"{abs(anomaly_pct):.1f}% {direction} 1981-2010 average. "
                f"{status}. {impact}"
            )

            events.append(RawEvent(
                timestamp=ts,
                source="ocean:arctic_ice",
                text=text,
            ))

        return events

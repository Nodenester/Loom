"""Open-Meteo historical weather — daily weather for 50 major global cities.

API: https://archive-api.open-meteo.com/v1/archive
Free, no API key needed. Supports multi-location queries.

Tracks temperature, precipitation, wind, and weather conditions across
all continents for comprehensive global weather context.
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


# 150+ cities — every major metro, strategic location, and climate zone
CITIES = {
    # === AMERICAS ===
    # USA
    "New York": (40.71, -74.01), "Los Angeles": (34.05, -118.24),
    "Chicago": (41.88, -87.63), "Houston": (29.76, -95.37),
    "San Francisco": (37.77, -122.42), "Washington DC": (38.91, -77.04),
    "Miami": (25.76, -80.19), "Seattle": (47.61, -122.33),
    "Boston": (42.36, -71.06), "Denver": (39.74, -104.98),
    "Atlanta": (33.75, -84.39), "Dallas": (32.78, -96.80),
    "Phoenix": (33.45, -112.07), "Minneapolis": (44.98, -93.27),
    "Detroit": (42.33, -83.05), "Anchorage": (61.22, -149.90),
    "Honolulu": (21.31, -157.86),
    # Canada
    "Toronto": (43.65, -79.38), "Vancouver": (49.28, -123.12),
    "Montreal": (45.50, -73.57), "Calgary": (51.05, -114.07),
    # Latin America
    "São Paulo": (-23.55, -46.63), "Rio de Janeiro": (-22.91, -43.17),
    "Mexico City": (19.43, -99.13), "Buenos Aires": (-34.60, -58.38),
    "Lima": (-12.05, -77.04), "Bogotá": (4.71, -74.07),
    "Santiago": (-33.45, -70.67), "Caracas": (10.48, -66.90),
    "Havana": (23.11, -82.37), "Quito": (-0.18, -78.47),
    "Panama City": (8.98, -79.52), "Montevideo": (-34.91, -56.16),
    "La Paz": (-16.50, -68.15), "Manaus": (-3.12, -60.02),
    # === EUROPE ===
    "London": (51.51, -0.13), "Paris": (48.86, 2.35),
    "Berlin": (52.52, 13.41), "Madrid": (40.42, -3.70),
    "Rome": (41.90, 12.50), "Stockholm": (59.33, 18.07),
    "Moscow": (55.76, 37.62), "Istanbul": (41.01, 28.98),
    "Amsterdam": (52.37, 4.90), "Warsaw": (52.23, 21.01),
    "Brussels": (50.85, 4.35), "Zurich": (47.38, 8.54),
    "Vienna": (48.21, 16.37), "Prague": (50.08, 14.44),
    "Budapest": (47.50, 19.04), "Copenhagen": (55.68, 12.57),
    "Oslo": (59.91, 10.75), "Helsinki": (60.17, 24.94),
    "Dublin": (53.35, -6.26), "Lisbon": (38.72, -9.14),
    "Barcelona": (41.39, 2.17), "Athens": (37.98, 23.73),
    "Bucharest": (44.43, 26.10), "Belgrade": (44.79, 20.47),
    "Gothenburg": (57.71, 11.97), "Munich": (48.14, 11.58),
    "Milan": (45.46, 9.19), "Marseille": (43.30, 5.37),
    "St Petersburg": (59.93, 30.32), "Reykjavik": (64.15, -21.94),
    "Kyiv": (50.45, 30.52), "Minsk": (53.90, 27.57),
    # === ASIA ===
    "Tokyo": (35.68, 139.69), "Beijing": (39.90, 116.40),
    "Shanghai": (31.23, 121.47), "Mumbai": (19.08, 72.88),
    "Delhi": (28.61, 77.21), "Singapore": (1.35, 103.82),
    "Seoul": (37.57, 126.98), "Bangkok": (13.76, 100.50),
    "Jakarta": (-6.21, 106.85), "Taipei": (25.03, 121.57),
    "Hong Kong": (22.32, 114.17), "Manila": (14.60, 120.98),
    "Kuala Lumpur": (3.14, 101.69), "Ho Chi Minh City": (10.82, 106.63),
    "Hanoi": (21.03, 105.85), "Osaka": (34.69, 135.50),
    "Shenzhen": (22.54, 114.06), "Guangzhou": (23.13, 113.26),
    "Kolkata": (22.57, 88.36), "Chennai": (13.08, 80.27),
    "Bangalore": (12.97, 77.59), "Karachi": (24.86, 67.01),
    "Dhaka": (23.81, 90.41), "Yangon": (16.87, 96.20),
    "Phnom Penh": (11.56, 104.93), "Ulaanbaatar": (47.91, 106.91),
    "Almaty": (43.24, 76.95), "Tashkent": (41.30, 69.28),
    "Kabul": (34.53, 69.17), "Islamabad": (33.69, 73.04),
    # === MIDDLE EAST ===
    "Dubai": (25.20, 55.27), "Tehran": (35.69, 51.39),
    "Riyadh": (24.71, 46.68), "Tel Aviv": (32.09, 34.78),
    "Ankara": (39.93, 32.86), "Baghdad": (33.31, 44.37),
    "Doha": (25.29, 51.53), "Kuwait City": (29.38, 47.99),
    "Beirut": (33.89, 35.50), "Amman": (31.95, 35.93),
    "Damascus": (33.51, 36.29), "Muscat": (23.59, 58.54),
    # === AFRICA ===
    "Cairo": (30.04, 31.24), "Lagos": (6.52, 3.38),
    "Johannesburg": (-26.20, 28.04), "Nairobi": (-1.29, 36.82),
    "Casablanca": (33.57, -7.59), "Addis Ababa": (9.02, 38.75),
    "Cape Town": (-33.93, 18.42), "Algiers": (36.75, 3.04),
    "Accra": (5.56, -0.19), "Dar es Salaam": (-6.79, 39.28),
    "Khartoum": (15.59, 32.53), "Kinshasa": (-4.44, 15.27),
    "Luanda": (-8.84, 13.23), "Dakar": (14.72, -17.47),
    "Abuja": (9.06, 7.49), "Tunis": (36.81, 10.18),
    "Mogadishu": (2.05, 45.32), "Kampala": (0.35, 32.58),
    "Bamako": (12.64, -8.00), "Tripoli": (32.90, 13.18),
    # === OCEANIA ===
    "Sydney": (-33.87, 151.21), "Melbourne": (-37.81, 144.96),
    "Auckland": (-36.85, 174.76), "Perth": (-31.95, 115.86),
    "Brisbane": (-27.47, 153.03), "Wellington": (-41.29, 174.78),
    # === ARCTIC / EXTREME ===
    "Norilsk": (69.35, 88.20), "Tromsø": (69.65, 18.96),
    "Yakutsk": (62.03, 129.73), "Nuuk": (64.17, -51.74),
    "Svalbard": (78.22, 15.63),
}

# City-to-country mapping for narrative text
CITY_COUNTRY = {
    # Americas
    "New York": "USA", "Los Angeles": "USA", "Chicago": "USA",
    "Houston": "USA", "San Francisco": "USA", "Washington DC": "USA",
    "Miami": "USA", "Seattle": "USA", "Boston": "USA", "Denver": "USA",
    "Atlanta": "USA", "Dallas": "USA", "Phoenix": "USA", "Minneapolis": "USA",
    "Detroit": "USA", "Anchorage": "USA", "Honolulu": "USA",
    "Toronto": "Canada", "Vancouver": "Canada", "Montreal": "Canada", "Calgary": "Canada",
    "São Paulo": "Brazil", "Rio de Janeiro": "Brazil", "Manaus": "Brazil",
    "Mexico City": "Mexico", "Buenos Aires": "Argentina",
    "Lima": "Peru", "Bogotá": "Colombia", "Santiago": "Chile",
    "Caracas": "Venezuela", "Havana": "Cuba", "Quito": "Ecuador",
    "Panama City": "Panama", "Montevideo": "Uruguay", "La Paz": "Bolivia",
    # Europe
    "London": "UK", "Paris": "France", "Berlin": "Germany", "Madrid": "Spain",
    "Rome": "Italy", "Stockholm": "Sweden", "Moscow": "Russia",
    "Istanbul": "Turkey", "Amsterdam": "Netherlands", "Warsaw": "Poland",
    "Brussels": "Belgium", "Zurich": "Switzerland", "Vienna": "Austria",
    "Prague": "Czech Republic", "Budapest": "Hungary", "Copenhagen": "Denmark",
    "Oslo": "Norway", "Helsinki": "Finland", "Dublin": "Ireland",
    "Lisbon": "Portugal", "Barcelona": "Spain", "Athens": "Greece",
    "Bucharest": "Romania", "Belgrade": "Serbia", "Gothenburg": "Sweden",
    "Munich": "Germany", "Milan": "Italy", "Marseille": "France",
    "St Petersburg": "Russia", "Reykjavik": "Iceland",
    "Kyiv": "Ukraine", "Minsk": "Belarus",
    # Asia
    "Tokyo": "Japan", "Beijing": "China", "Shanghai": "China",
    "Mumbai": "India", "Delhi": "India", "Singapore": "Singapore",
    "Seoul": "South Korea", "Bangkok": "Thailand", "Jakarta": "Indonesia",
    "Taipei": "Taiwan", "Hong Kong": "China", "Manila": "Philippines",
    "Kuala Lumpur": "Malaysia", "Ho Chi Minh City": "Vietnam",
    "Hanoi": "Vietnam", "Osaka": "Japan", "Shenzhen": "China",
    "Guangzhou": "China", "Kolkata": "India", "Chennai": "India",
    "Bangalore": "India", "Karachi": "Pakistan", "Dhaka": "Bangladesh",
    "Yangon": "Myanmar", "Phnom Penh": "Cambodia", "Ulaanbaatar": "Mongolia",
    "Almaty": "Kazakhstan", "Tashkent": "Uzbekistan",
    "Kabul": "Afghanistan", "Islamabad": "Pakistan",
    # Middle East
    "Dubai": "UAE", "Tehran": "Iran", "Riyadh": "Saudi Arabia",
    "Tel Aviv": "Israel", "Ankara": "Turkey", "Baghdad": "Iraq",
    "Doha": "Qatar", "Kuwait City": "Kuwait", "Beirut": "Lebanon",
    "Amman": "Jordan", "Damascus": "Syria", "Muscat": "Oman",
    # Africa
    "Cairo": "Egypt", "Lagos": "Nigeria", "Johannesburg": "South Africa",
    "Nairobi": "Kenya", "Casablanca": "Morocco", "Addis Ababa": "Ethiopia",
    "Cape Town": "South Africa", "Algiers": "Algeria", "Accra": "Ghana",
    "Dar es Salaam": "Tanzania", "Khartoum": "Sudan", "Kinshasa": "DR Congo",
    "Luanda": "Angola", "Dakar": "Senegal", "Abuja": "Nigeria",
    "Tunis": "Tunisia", "Mogadishu": "Somalia", "Kampala": "Uganda",
    "Bamako": "Mali", "Tripoli": "Libya",
    # Oceania
    "Sydney": "Australia", "Melbourne": "Australia", "Auckland": "New Zealand",
    "Perth": "Australia", "Brisbane": "Australia", "Wellington": "New Zealand",
    # Arctic / Extreme
    "Norilsk": "Russia", "Tromsø": "Norway", "Yakutsk": "Russia",
    "Nuuk": "Greenland", "Svalbard": "Norway",
}

# WMO weather code descriptions
WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    56: "Light freezing drizzle", 57: "Dense freezing drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    66: "Light freezing rain", 67: "Heavy freezing rain",
    71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow",
    77: "Snow grains",
    80: "Slight showers", 81: "Moderate showers", 82: "Violent showers",
    85: "Slight snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

# Simplified weather categories for narratives
_WMO_SIMPLE = {
    0: "Clear", 1: "Partly cloudy", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Fog",
    51: "Drizzle", 53: "Drizzle", 55: "Drizzle",
    56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Rain", 63: "Rain", 65: "Heavy rain",
    66: "Freezing rain", 67: "Freezing rain",
    71: "Snow", 73: "Snow", 75: "Heavy snow",
    77: "Snow",
    80: "Showers", 81: "Showers", 82: "Heavy showers",
    85: "Snow showers", 86: "Snow showers",
    95: "Thunderstorm", 96: "Thunderstorm", 99: "Thunderstorm",
}

# Batch size for multi-location API calls
BATCH_SIZE = 5


def _get_season(month: int, lat: float) -> str:
    """Determine season from month and hemisphere (latitude)."""
    southern = lat < 0
    if month in (12, 1, 2):
        return "summer" if southern else "winter"
    elif month in (3, 4, 5):
        return "autumn" if southern else "spring"
    elif month in (6, 7, 8):
        return "winter" if southern else "summer"
    else:  # 9, 10, 11
        return "spring" if southern else "autumn"


def _temp_context(temp_max: float, season: str, lat: float) -> str:
    """Generate temperature anomaly context based on season and latitude."""
    abs_lat = abs(lat)

    # Rough seasonal expectations by latitude band
    if abs_lat > 55:
        # High latitude (Stockholm, Moscow, etc.)
        expectations = {
            "winter": (-10, 5), "spring": (0, 15),
            "summer": (15, 30), "autumn": (0, 15),
        }
    elif abs_lat > 35:
        # Mid latitude (New York, London, Tokyo, etc.)
        expectations = {
            "winter": (0, 15), "spring": (10, 25),
            "summer": (25, 38), "autumn": (10, 25),
        }
    elif abs_lat > 20:
        # Subtropical (Houston, Dubai, Cairo, etc.)
        expectations = {
            "winter": (10, 25), "spring": (20, 35),
            "summer": (30, 45), "autumn": (20, 35),
        }
    else:
        # Tropical (Singapore, Lagos, Jakarta, etc.)
        expectations = {
            "winter": (25, 35), "spring": (25, 38),
            "summer": (25, 38), "autumn": (25, 35),
        }

    low, high = expectations.get(season, (10, 30))

    if temp_max > high + 8:
        return "Extremely hot"
    elif temp_max > high + 3:
        return "Unusually hot"
    elif temp_max < low - 8:
        return "Extremely cold"
    elif temp_max < low - 3:
        return "Unusually cold"
    elif temp_max >= high - 2:
        return f"Warm {season} day"
    elif temp_max <= low + 2:
        return f"Cool {season} day"
    else:
        return f"Typical {season} day"


@register("open_meteo")
class OpenMeteoWeatherSource(BaseSource):
    """Global historical weather from Open-Meteo for 50 major cities."""

    API_URL = "https://archive-api.open-meteo.com/v1/archive"
    DAILY_PARAMS = (
        "temperature_2m_max,temperature_2m_min,"
        "precipitation_sum,windspeed_10m_max,"
        "winddirection_10m_dominant,weathercode"
    )
    CHUNK_DAYS = 90  # Fetch 90 days at a time per batch

    @property
    def name(self) -> str:
        return "open_meteo"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch weather data for all cities in batches of 5, 90 days at a time."""
        all_events = []
        city_list = list(CITIES.items())

        # Process cities in batches of BATCH_SIZE
        for batch_start in range(0, len(city_list), BATCH_SIZE):
            batch = city_list[batch_start:batch_start + BATCH_SIZE]
            batch_names = [name for name, _ in batch]
            batch_coords = [(lat, lon) for _, (lat, lon) in batch]

            # Chunk the date range into 90-day windows
            current = start
            while current < end:
                chunk_end = min(current + timedelta(days=self.CHUNK_DAYS), end)

                try:
                    events = self._fetch_batch(
                        batch_names, batch_coords, current, chunk_end
                    )
                    all_events.extend(events)
                except Exception as e:
                    cities_str = ", ".join(batch_names)
                    print(
                        f"  OpenMeteo error [{cities_str}] "
                        f"{current.date()}-{chunk_end.date()}: {e}"
                    )

                current = chunk_end
                time.sleep(0.5)

        print(f"  OpenMeteo: {len(all_events):,} total weather events")
        return all_events

    def _fetch_batch(
        self,
        city_names: list[str],
        coords: list[tuple[float, float]],
        start: datetime,
        end: datetime,
    ) -> list[RawEvent]:
        """Fetch weather for a batch of cities in a single API call."""
        lats = ",".join(str(lat) for lat, _ in coords)
        lons = ",".join(str(lon) for _, lon in coords)

        # end_date in API is inclusive, but our range is [start, end)
        # Subtract one day from end to avoid overlap
        api_end = end - timedelta(days=1)
        if api_end < start:
            return []

        params = {
            "latitude": lats,
            "longitude": lons,
            "start_date": start.strftime("%Y-%m-%d"),
            "end_date": api_end.strftime("%Y-%m-%d"),
            "daily": self.DAILY_PARAMS,
            "timezone": "UTC",
        }

        resp = requests.get(self.API_URL, params=params, timeout=60)
        resp.raise_for_status()
        data = resp.json()

        # Single city returns a dict, multiple returns a list
        if isinstance(data, dict):
            data = [data]

        events = []
        for i, city_data in enumerate(data):
            if i >= len(city_names):
                break
            city_name = city_names[i]
            lat = coords[i][0]
            city_events = self._parse_city(city_name, lat, city_data)
            events.extend(city_events)

        return events

    def _parse_city(
        self, city_name: str, lat: float, data: dict
    ) -> list[RawEvent]:
        """Parse daily weather data for a single city."""
        daily = data.get("daily")
        if not daily:
            return []

        times = daily.get("time", [])
        temp_maxs = daily.get("temperature_2m_max", [])
        temp_mins = daily.get("temperature_2m_min", [])
        precips = daily.get("precipitation_sum", [])
        winds = daily.get("windspeed_10m_max", [])
        wind_dirs = daily.get("winddirection_10m_dominant", [])
        codes = daily.get("weathercode", [])

        country = CITY_COUNTRY.get(city_name, "")
        location = f"{city_name}, {country}" if country else city_name
        source_name = f"weather:{city_name.lower().replace(' ', '_')}"

        events = []
        for j in range(len(times)):
            try:
                date_str = times[j]
                ts = datetime.strptime(date_str, "%Y-%m-%d")

                temp_max = temp_maxs[j] if j < len(temp_maxs) else None
                temp_min = temp_mins[j] if j < len(temp_mins) else None
                precip = precips[j] if j < len(precips) else None
                wind = winds[j] if j < len(winds) else None
                wind_dir = wind_dirs[j] if j < len(wind_dirs) else None
                wcode = codes[j] if j < len(codes) else None

                # Skip days with missing core data
                if temp_max is None or temp_min is None:
                    continue

                # Weather condition text
                weather_desc = _WMO_SIMPLE.get(wcode, "Unknown") if wcode is not None else "Unknown"

                # Season and temperature context
                season = _get_season(ts.month, lat)
                temp_note = _temp_context(temp_max, season, lat)

                # Build narrative parts
                parts = [f"[Weather] {location}: High {temp_max:.1f}C, Low {temp_min:.1f}C"]

                if precip is not None:
                    parts[0] += f", precipitation {precip:.1f}mm"

                if wind is not None:
                    wind_text = f", max wind {wind:.0f}km/h"
                    if wind_dir is not None:
                        dirs = ["N","NNE","NE","ENE","E","ESE","SE","SSE",
                                "S","SSW","SW","WSW","W","WNW","NW","NNW"]
                        wind_text += f" from {dirs[round(wind_dir / 22.5) % 16]}"
                    parts[0] += wind_text

                parts[0] += f". {weather_desc}."

                # Contextual closing sentence
                parts.append(f"{temp_note} in {city_name}")

                text = " ".join(parts)

                events.append(RawEvent(
                    timestamp=ts,
                    source=source_name,
                    text=text,
                ))
            except (ValueError, TypeError, IndexError):
                continue

        return events

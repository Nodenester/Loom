"""CoinGecko crypto price data — top 10 coins daily.

IMPORTANT: CoinGecko free API limits historical data to the last 365 days.
For full crypto history (2014+), crypto tickers are also in yfinance_prices.py.
CoinGecko adds market cap data that yfinance doesn't have.

Chunks requests into 80-day windows to ensure daily granularity.
"""

import time
import requests
from datetime import datetime, timedelta

from .base import RawEvent, BaseSource
from . import register


COINS = {
    "bitcoin": "BTC", "ethereum": "ETH", "solana": "SOL",
    "ripple": "XRP", "cardano": "ADA", "dogecoin": "DOGE",
    "polkadot": "DOT", "avalanche-2": "AVAX",
    "chainlink": "LINK", "litecoin": "LTC",
}

COIN_NAMES = {
    "bitcoin": "Bitcoin", "ethereum": "Ethereum", "solana": "Solana",
    "ripple": "Ripple/XRP", "cardano": "Cardano", "dogecoin": "Dogecoin",
    "polkadot": "Polkadot", "avalanche-2": "Avalanche",
    "chainlink": "Chainlink", "litecoin": "Litecoin",
}


@register("coingecko")
class CoinGeckoSource(BaseSource):
    """Daily crypto prices from CoinGecko free API.

    Free API limits to last 365 days of data. Chunks into 80-day
    windows for daily granularity. Provides market cap data that
    yfinance doesn't have.
    """

    BASE_URL = "https://api.coingecko.com/api/v3"

    @property
    def name(self) -> str:
        return "coingecko"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        # CoinGecko free API only allows last 365 days
        earliest_allowed = datetime.utcnow() - timedelta(days=360)
        effective_start = max(start, earliest_allowed)
        if effective_start >= end:
            print(f"  CoinGecko: requested range is beyond 365-day free API limit, skipping")
            return []

        events = []
        for coin_id, symbol in COINS.items():
            try:
                coin_events = self._fetch_coin(coin_id, symbol, effective_start, end)
                events.extend(coin_events)
                print(f"  CoinGecko {symbol}: {len(coin_events)} daily prices")
            except Exception as e:
                print(f"  CoinGecko error for {coin_id}: {e}")
            time.sleep(3)
        return events

    def _fetch_coin(self, coin_id: str, symbol: str, start: datetime, end: datetime) -> list[RawEvent]:
        """Fetch coin data in 80-day chunks to ensure daily granularity."""
        all_daily = {}
        all_vol = {}
        all_cap = {}

        current = start
        chunk_days = 80

        while current < end:
            chunk_end = min(current + timedelta(days=chunk_days), end)
            from_ts = int(current.timestamp())
            to_ts = int(chunk_end.timestamp())

            url = f"{self.BASE_URL}/coins/{coin_id}/market_chart/range"
            params = {"vs_currency": "usd", "from": from_ts, "to": to_ts}

            for attempt in range(3):
                try:
                    resp = requests.get(url, params=params, timeout=30)
                    if resp.status_code == 429:
                        wait = 30 * (attempt + 1)
                        print(f"    CoinGecko rate limited, waiting {wait}s...")
                        time.sleep(wait)
                        continue
                    if resp.status_code == 401:
                        # Free API limit reached
                        print(f"    CoinGecko 401: beyond free API limit")
                        return self._build_events(coin_id, symbol, all_daily, all_vol, all_cap)
                    resp.raise_for_status()
                    data = resp.json()
                    break
                except requests.exceptions.RequestException as e:
                    if attempt < 2:
                        time.sleep(10)
                        continue
                    raise
            else:
                current = chunk_end
                continue

            for ts_ms, price in data.get("prices", []):
                dt = datetime.utcfromtimestamp(ts_ms / 1000)
                day_key = dt.strftime("%Y-%m-%d")
                all_daily[day_key] = (dt, price)

            for ts_ms, vol in data.get("total_volumes", []):
                day = datetime.utcfromtimestamp(ts_ms / 1000).strftime("%Y-%m-%d")
                all_vol[day] = vol

            for ts_ms, cap in data.get("market_caps", []):
                day = datetime.utcfromtimestamp(ts_ms / 1000).strftime("%Y-%m-%d")
                all_cap[day] = cap

            current = chunk_end
            time.sleep(6)

        return self._build_events(coin_id, symbol, all_daily, all_vol, all_cap)

    def _build_events(self, coin_id, symbol, all_daily, all_vol, all_cap):
        """Build RawEvent list from collected daily data."""
        events = []
        sorted_days = sorted(all_daily.keys())
        prev_price = None

        for day_key in sorted_days:
            dt, price = all_daily[day_key]
            ts = datetime(dt.year, dt.month, dt.day, 12, 0, 0)

            if prev_price and prev_price > 0:
                pct = (price - prev_price) / prev_price * 100
                direction = "rising" if pct >= 0 else "falling"
                change_str = f", {direction} {abs(pct):.1f}%"
            else:
                change_str = ""

            vol = all_vol.get(day_key, 0)
            if vol >= 1e9:
                vol_str = f"${vol / 1e9:.1f}B"
            elif vol >= 1e6:
                vol_str = f"${vol / 1e6:.1f}M"
            else:
                vol_str = f"${vol:,.0f}"

            cap = all_cap.get(day_key, 0)
            if cap >= 1e12:
                cap_str = f"${cap / 1e12:.1f}T"
            elif cap >= 1e9:
                cap_str = f"${cap / 1e9:.0f}B"
            else:
                cap_str = f"${cap / 1e6:.0f}M"

            full_name = COIN_NAMES.get(coin_id, coin_id)
            text = (
                f"{full_name} ({symbol}) traded at ${price:,.2f}{change_str} "
                f"with {vol_str} in 24h volume and {cap_str} market cap"
            )

            events.append(RawEvent(
                timestamp=ts,
                source="coingecko",
                text=text,
            ))
            prev_price = price

        return events

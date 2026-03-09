"""Yahoo Finance price data — stocks, ETFs, commodities, currencies."""

import time
from datetime import datetime, timedelta

import yfinance as yf
import pandas as pd

from .base import RawEvent, BaseSource
from . import register


# Human-readable names for tickers
TICKER_NAMES = {
    # US Markets
    "SPY": "S&P 500 ETF", "QQQ": "Nasdaq 100 ETF", "DIA": "Dow Jones ETF",
    "IWM": "Russell 2000 ETF", "^VIX": "CBOE Volatility Index",
    # US Sectors
    "XLF": "Financial Select Sector", "XLK": "Technology Select Sector",
    "XLE": "Energy Select Sector", "XLV": "Health Care Select Sector",
    "XLB": "Materials Select Sector", "XLI": "Industrial Select Sector",
    "XLP": "Consumer Staples Select Sector", "XLU": "Utilities Select Sector",
    "XLRE": "Real Estate Select Sector",
    # Commodity ETFs
    "GLD": "Gold ETF", "SLV": "Silver ETF", "USO": "Oil ETF",
    "UNG": "Natural Gas ETF", "CPER": "Copper ETF", "WEAT": "Wheat ETF",
    "CORN": "Corn ETF", "DBA": "Agriculture ETF",
    # US Bond ETFs
    "TLT": "20+ Year Treasury ETF", "SHY": "1-3 Year Treasury ETF",
    "HYG": "High Yield Corporate Bond ETF", "LQD": "Investment Grade Corporate Bond ETF",
    # Currencies (USD base)
    "UUP": "US Dollar Index ETF", "USDSEK=X": "USD/SEK",
    "USDEUR=X": "USD/EUR", "USDJPY=X": "USD/JPY",

    # ── Global Stock Market Indices ──────────────────────────────────────
    "^FTSE": "UK FTSE 100 Index",
    "^GDAXI": "Germany DAX Index",
    "^FCHI": "France CAC 40 Index",
    "^N225": "Japan Nikkei 225 Index",
    "^HSI": "Hong Kong Hang Seng Index",
    "000001.SS": "China Shanghai Composite Index",
    "^BSESN": "India BSE Sensex Index",
    "^NSEI": "India Nifty 50 Index",
    "^KOSPI": "South Korea KOSPI Index",
    "^TWII": "Taiwan Weighted Index",
    "^AXJO": "Australia ASX 200 Index",
    "^NZ50": "New Zealand NZX 50 Index",
    "^GSPTSE": "Canada TSX Composite Index",
    "^BVSP": "Brazil Bovespa Index",
    "^MXX": "Mexico IPC Index",
    "^MERV": "Argentina Merval Index",
    "^STI": "Singapore Straits Times Index",
    "^JKSE": "Indonesia Jakarta Composite Index",
    "^SET.BK": "Thailand SET Index",
    "^KLSE": "Malaysia KLCI Index",
    "^TA125.TA": "Israel TA-125 Index",
    "^CASE30": "Egypt EGX 30 Index",
    "^JN0U.JO": "South Africa JSE Top 40 Index",
    "MOEX.ME": "Russia MOEX Index",
    "^STOXX50E": "Euro Stoxx 50 Index",
    "^STOXX": "Stoxx Europe 600 Index",

    # ── Commodity Futures ────────────────────────────────────────────────
    "PL=F": "Platinum Futures",
    "PA=F": "Palladium Futures",
    "HG=F": "Copper Futures",
    "ZS=F": "Soybean Futures (CBOT)",
    "ZW=F": "Wheat Futures (CBOT)",
    "KC=F": "Coffee Futures",
    "CT=F": "Cotton Futures",
    "SB=F": "Sugar Futures",
    "CC=F": "Cocoa Futures",
    "LBS=F": "Lumber Futures",
    "LE=F": "Live Cattle Futures",
    "CL=F": "Crude Oil WTI Futures",
    "BZ=F": "Brent Crude Oil Futures",
    "NG=F": "Natural Gas Futures",
    "RB=F": "RBOB Gasoline Futures",
    "HO=F": "Heating Oil Futures",
    "SI=F": "Silver Futures",
    "GC=F": "Gold Futures",

    # ── Global Currencies (vs USD) ──────────────────────────────────────
    "USDCNY=X": "USD/Chinese Yuan",
    "USDINR=X": "USD/Indian Rupee",
    "USDBRL=X": "USD/Brazilian Real",
    "USDMXN=X": "USD/Mexican Peso",
    "USDRUB=X": "USD/Russian Ruble",
    "USDTRY=X": "USD/Turkish Lira",
    "USDKRW=X": "USD/Korean Won",
    "USDSGD=X": "USD/Singapore Dollar",
    "USDTHB=X": "USD/Thai Baht",
    "USDNOK=X": "USD/Norwegian Krone",
    "USDCHF=X": "USD/Swiss Franc",
    "USDAUD=X": "USD/Australian Dollar",
    "USDNZD=X": "USD/New Zealand Dollar",
    "USDZAR=X": "USD/South African Rand",
    "USDPLN=X": "USD/Polish Zloty",
    "GBPUSD=X": "GBP/USD",
    "EURUSD=X": "EUR/USD",

    # ── Bond ETFs / Interest Rate Proxies ───────────────────────────────
    "IEF": "7-10 Year US Treasury ETF",
    "TIPS": "US TIPS Inflation-Protected ETF",
    "EMB": "Emerging Market Bond ETF",
    "BNDX": "International Bond ETF",

    # ── Country ETFs (track whole economies) ────────────────────────────
    "EWJ": "Japan Country ETF",
    "EWG": "Germany Country ETF",
    "EWU": "United Kingdom Country ETF",
    "FXI": "China Large-Cap ETF",
    "EWZ": "Brazil Country ETF",
    "EWY": "South Korea Country ETF",
    "EWT": "Taiwan Country ETF",
    "INDA": "India Country ETF",
    "EWA": "Australia Country ETF",
    "EWC": "Canada Country ETF",
    "EWW": "Mexico Country ETF",
    "THD": "Thailand Country ETF",
    "EIDO": "Indonesia Country ETF",
    "VNM": "Vietnam Country ETF",
    "EZA": "South Africa Country ETF",
    "TUR": "Turkey Country ETF",
    "EPOL": "Poland Country ETF",
    "EWI": "Italy Country ETF",
    "EWP": "Spain Country ETF",
    "EWN": "Netherlands Country ETF",
    "EWD": "Sweden Country ETF",
    "ENOR": "Norway Country ETF",
    "EDEN": "Denmark Country ETF",
    "EFNL": "Finland Country ETF",
    "EIRL": "Ireland Country ETF",
    "EIS": "Israel Country ETF",

    # ── Sweden — Major Large Caps ───────────────────────────────────────
    "^OMXS30": "Sweden OMX Stockholm 30", "ERIC": "Ericsson (Sweden)",
    "SPOT": "Spotify (Sweden)", "VOLV-B.ST": "Volvo (Sweden)",
    "HM-B.ST": "H&M (Sweden)", "ATCO-A.ST": "Atlas Copco (Sweden)",
    "NDA-SE.ST": "Nordea (Sweden)", "INVE-B.ST": "Investor AB (Sweden)",
    "SEB-A.ST": "SEB (Sweden)", "SHB-A.ST": "Handelsbanken (Sweden)",
    # Sweden — Additional Large/Mid Caps
    "SAND.ST": "Sandvik (Sweden)", "ABB.ST": "ABB (Sweden)",
    "AZN.ST": "AstraZeneca (Sweden)", "ESSITY-B.ST": "Essity (Sweden)",
    "HEXA-B.ST": "Hexagon (Sweden)", "TELIA.ST": "Telia Company (Sweden)",
    "KINV-B.ST": "Kinnevik (Sweden)", "SWED-A.ST": "Swedbank (Sweden)",
    "EVO.ST": "Evolution Gaming (Sweden)", "SINCH.ST": "Sinch (Sweden)",
    "SAAB-B.ST": "Saab (Sweden)", "ALFA.ST": "Alfa Laval (Sweden)",
    "SKF-B.ST": "SKF (Sweden)", "BOL.ST": "Boliden (Sweden)",
    "SSAB-A.ST": "SSAB (Sweden)", "EQT.ST": "EQT (Sweden)",
    "ASSA-B.ST": "Assa Abloy (Sweden)", "NIBE-B.ST": "Nibe Industrier (Sweden)",
    "ELUX-B.ST": "Electrolux (Sweden)", "SCA-B.ST": "SCA (Sweden)",
    # Sweden — Currency pairs
    "EURSEK=X": "EUR/SEK", "GBPSEK=X": "GBP/SEK",
    "NOKSEK=X": "NOK/SEK", "DKKSEK=X": "DKK/SEK",

    # ── Crypto (via Yahoo Finance — full history since launch) ─────────
    "BTC-USD": "Bitcoin", "ETH-USD": "Ethereum",
    "SOL-USD": "Solana", "XRP-USD": "Ripple/XRP",
    "ADA-USD": "Cardano", "DOGE-USD": "Dogecoin",
    "DOT-USD": "Polkadot", "AVAX-USD": "Avalanche",
    "LINK-USD": "Chainlink", "LTC-USD": "Litecoin",

    # ── World Currencies — Comprehensive Coverage ─────────────────────
    # Africa
    "USDEGP=X": "USD/Egyptian Pound", "USDNGN=X": "USD/Nigerian Naira",
    "USDKES=X": "USD/Kenyan Shilling", "USDGHС=X": "USD/Ghanaian Cedi",
    "USDTZS=X": "USD/Tanzanian Shilling", "USDUGX=X": "USD/Ugandan Shilling",
    "USDDZD=X": "USD/Algerian Dinar", "USDMAD=X": "USD/Moroccan Dirham",
    "USDTND=X": "USD/Tunisian Dinar", "USDETB=X": "USD/Ethiopian Birr",
    "USDZMW=X": "USD/Zambian Kwacha", "USDMZN=X": "USD/Mozambican Metical",
    "USDAOA=X": "USD/Angolan Kwanza", "USDCDF=X": "USD/Congolese Franc",
    "USDMGA=X": "USD/Malagasy Ariary", "USDRWF=X": "USD/Rwandan Franc",
    "USDSDG=X": "USD/Sudanese Pound", "USDLYD=X": "USD/Libyan Dinar",
    "USDBWP=X": "USD/Botswana Pula", "USDMUR=X": "USD/Mauritian Rupee",
    # Middle East
    "USDAED=X": "USD/UAE Dirham", "USDSAR=X": "USD/Saudi Riyal",
    "USDQAR=X": "USD/Qatari Rial", "USDKWD=X": "USD/Kuwaiti Dinar",
    "USDBHD=X": "USD/Bahraini Dinar", "USDILS=X": "USD/Israeli Shekel",
    "USDJOD=X": "USD/Jordanian Dinar", "USDLBP=X": "USD/Lebanese Pound",
    "USDIQD=X": "USD/Iraqi Dinar", "USDYER=X": "USD/Yemeni Rial",
    "USDIRR=X": "USD/Iranian Rial", "USDOMR=X": "USD/Omani Rial",
    # South Asia
    "USDBDT=X": "USD/Bangladeshi Taka", "USDLKR=X": "USD/Sri Lankan Rupee",
    "USDNPR=X": "USD/Nepalese Rupee", "USDPKR=X": "USD/Pakistani Rupee",
    "USDAFN=X": "USD/Afghan Afghani",
    # Southeast Asia
    "USDIDR=X": "USD/Indonesian Rupiah", "USDPHP=X": "USD/Philippine Peso",
    "USDMYR=X": "USD/Malaysian Ringgit", "USDVND=X": "USD/Vietnamese Dong",
    "USDMMK=X": "USD/Myanmar Kyat", "USDKHR=X": "USD/Cambodian Riel",
    "USDKIP=X": "USD/Laotian Kip",
    # East Asia
    "USDHKD=X": "USD/Hong Kong Dollar", "USDTWD=X": "USD/Taiwan Dollar",
    "USDMNT=X": "USD/Mongolian Tugrik",
    # Central Asia
    "USDKZT=X": "USD/Kazakhstani Tenge", "USDUZS=X": "USD/Uzbekistani Som",
    "USDKGS=X": "USD/Kyrgyzstani Som", "USDTJS=X": "USD/Tajikistani Somoni",
    "USDAZN=X": "USD/Azerbaijani Manat", "USDGEL=X": "USD/Georgian Lari",
    "USDAMD=X": "USD/Armenian Dram",
    # Eastern Europe
    "USDUAH=X": "USD/Ukrainian Hryvnia", "USDHUF=X": "USD/Hungarian Forint",
    "USDCZK=X": "USD/Czech Koruna", "USDRON=X": "USD/Romanian Leu",
    "USDBGN=X": "USD/Bulgarian Lev", "USDRSD=X": "USD/Serbian Dinar",
    "USDISK=X": "USD/Icelandic Krona", "USDBYN=X": "USD/Belarusian Ruble",
    "USDALL=X": "USD/Albanian Lek", "USDMDL=X": "USD/Moldovan Leu",
    "USDMKD=X": "USD/Macedonian Denar", "USDBAM=X": "USD/Bosnia Mark",
    "USDHRK=X": "USD/Croatian Kuna",
    # Latin America & Caribbean
    "USDCOP=X": "USD/Colombian Peso", "USDCLP=X": "USD/Chilean Peso",
    "USDPEN=X": "USD/Peruvian Sol", "USDARS=X": "USD/Argentine Peso",
    "USDUYU=X": "USD/Uruguayan Peso", "USDPYG=X": "USD/Paraguayan Guarani",
    "USDBOB=X": "USD/Bolivian Boliviano", "USDGTQ=X": "USD/Guatemalan Quetzal",
    "USDHNL=X": "USD/Honduran Lempira", "USDJMD=X": "USD/Jamaican Dollar",
    "USDDOP=X": "USD/Dominican Peso", "USDCRC=X": "USD/Costa Rican Colon",
    "USDTTD=X": "USD/Trinidad Dollar", "USDHTG=X": "USD/Haitian Gourde",
    "USDCUP=X": "USD/Cuban Peso",
    # Pacific / Oceania
    "USDFJD=X": "USD/Fijian Dollar", "USDPGK=X": "USD/Papua New Guinean Kina",
    # Cross rates (EUR-based, GBP-based)
    "EURGBP=X": "EUR/GBP", "EURJPY=X": "EUR/JPY",
    "EURCHF=X": "EUR/CHF", "EURAUD=X": "EUR/AUD",
    "EURNZD=X": "EUR/NZD", "EURCAD=X": "EUR/CAD",
    "GBPJPY=X": "GBP/JPY", "GBPCHF=X": "GBP/CHF",
    "GBPAUD=X": "GBP/AUD", "AUDJPY=X": "AUD/JPY",
    "NZDJPY=X": "NZD/JPY", "CADJPY=X": "CAD/JPY",
    "CHFJPY=X": "CHF/JPY",
    # DXY (US Dollar Index)
    "DX-Y.NYB": "US Dollar Index (DXY)",
}

ALL_TICKERS = list(TICKER_NAMES.keys())


@register("yfinance")
class YFinanceSource(BaseSource):
    """Daily OHLCV data for ~160 tickers via Yahoo Finance (global indices, commodities, currencies, country ETFs)."""

    @property
    def name(self) -> str:
        return "yfinance"

    def fetch_range(self, start: datetime, end: datetime) -> list[RawEvent]:
        events = []
        chunk_size = 20
        for i in range(0, len(ALL_TICKERS), chunk_size):
            chunk = ALL_TICKERS[i:i + chunk_size]
            try:
                df = yf.download(
                    chunk,
                    start=start.strftime("%Y-%m-%d"),
                    end=end.strftime("%Y-%m-%d"),
                    group_by="ticker",
                    progress=False,
                    threads=True,
                )
            except Exception as e:
                print(f"  yfinance error for chunk {i}: {e}")
                continue

            if df.empty:
                continue

            for ticker in chunk:
                try:
                    if len(chunk) == 1:
                        ticker_df = df
                    else:
                        ticker_df = df[ticker] if ticker in df.columns.get_level_values(0) else None

                    if ticker_df is None or ticker_df.empty:
                        continue

                    ticker_df = ticker_df.dropna(subset=["Close"])

                    for date_idx, row in ticker_df.iterrows():
                        ts = pd.Timestamp(date_idx).to_pydatetime()
                        if ts.tzinfo:
                            ts = ts.replace(tzinfo=None)

                        close = float(row["Close"])
                        open_p = float(row.get("Open", close))
                        high = float(row.get("High", close))
                        low = float(row.get("Low", close))
                        volume = float(row.get("Volume", 0))

                        pct_change = ((close - open_p) / open_p * 100) if open_p else 0
                        direction = "up" if pct_change >= 0 else "down"

                        label = TICKER_NAMES.get(ticker, ticker)

                        if volume and volume > 0:
                            if volume >= 1e9:
                                vol_str = f"{volume / 1e9:.1f}B"
                            elif volume >= 1e6:
                                vol_str = f"{volume / 1e6:.1f}M"
                            else:
                                vol_str = f"{volume:,.0f}"
                            vol_part = f" on volume of {vol_str} shares"
                        else:
                            vol_part = ""

                        text = (
                            f"{label} ({ticker}) closed at ${close:,.2f}, "
                            f"{direction} {abs(pct_change):.1f}%{vol_part}. "
                            f"Day range: ${low:,.2f} - ${high:,.2f}"
                        )

                        events.append(RawEvent(
                            timestamp=ts,
                            source="yfinance",
                            text=text,
                        ))
                except Exception as e:
                    print(f"  yfinance error for {ticker}: {e}")
                    continue

            time.sleep(0.5)

        return events

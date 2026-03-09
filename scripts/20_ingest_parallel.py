"""Parallel ingestion — run multiple sources across 2 GPUs simultaneously.

Usage:
    python scripts/20_ingest_parallel.py --start 2015-01-01

Splits sources into 2 groups running on cuda:0 and cuda:1.
Group A (cuda:1, heavy): yfinance, GDELT, Reddit, arXiv, GitHub
Group B (cuda:0, light): USGS, FRED, NOAA, HN, CoinGecko
"""

import argparse
import sys
import time
import sqlite3
import multiprocessing
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()


def ingest_source(source_name, device, start_str, end_str, db_path, batch_size):
    """Run a single source ingestion. Called in a subprocess."""
    import os
    os.environ["PYTHONUTF8"] = "1"

    sys.path.insert(0, str(Path(__file__).parent.parent))
    from dotenv import load_dotenv
    load_dotenv()

    from loom.embedder import Embedder
    from loom.store import LoomStore, Event

    start = datetime.strptime(start_str, "%Y-%m-%d")
    end = datetime.strptime(end_str, "%Y-%m-%d") if end_str else datetime.utcnow()

    print(f"[{source_name}] Starting on {device}...")
    embedder = Embedder(device=device)
    store = LoomStore(db_path=db_path, dim=embedder.dim)

    # Import and instantiate source
    source = _get_source(source_name)
    if source is None:
        print(f"[{source_name}] ERROR: Could not instantiate source")
        return source_name, 0, "FAIL"

    total_new = 0
    current = start

    # Choose chunk size based on source (smaller = less RAM)
    if source_name == "gdelt":
        chunk_days = 7  # GDELT is huge, 1 week at a time
    elif source_name in ("github", "reddit"):
        chunk_days = 30
    elif source_name in ("coingecko", "nasa_firms"):
        chunk_days = 365
    elif source_name in ("noaa", "fred", "scb", "smhi", "riksbanken", "eurostat", "google_trends", "who", "exchange_rates"):
        chunk_days = 3650  # All at once
    elif source_name in ("riksdagen", "swedish_news", "cve", "gdacs"):
        chunk_days = 180  # 6 months
    elif source_name in ("nordpool", "wikipedia"):
        chunk_days = 90
    elif source_name == "open_meteo":
        chunk_days = 90  # 90 days per city batch, internal batching handles cities
    elif source_name == "weather_grid":
        chunk_days = 90  # 50 points/batch × 90 days = manageable API load
    elif source_name in ("worldbank", "imf", "trade_flows", "migration", "unhcr", "fao_food", "comtrade"):
        chunk_days = 3650  # Annual data, fetch all at once
    elif source_name in ("ucdp", "acled", "emsc"):
        chunk_days = 90
    elif source_name in ("reliefweb", "disease_outbreaks"):
        chunk_days = 180
    elif source_name in ("electricity_prices",):
        chunk_days = 90
    elif source_name == "global_news":
        chunk_days = 1  # RSS only has recent items
    elif source_name == "security_incidents":
        chunk_days = 3650  # CISA catalog, all at once
    elif source_name == "volcanoes":
        chunk_days = 3650  # RSS feed, all at once
    elif source_name == "ocean_data":
        chunk_days = 3650  # Monthly indices, all at once
    elif source_name == "aviation":
        chunk_days = 3650  # RSS + CSV, all at once
    else:
        chunk_days = 30

    while current < end:
        chunk_end = min(current + timedelta(days=chunk_days), end)
        label = current.strftime("%Y-%m")

        try:
            raw_events = source.fetch_range(current, chunk_end)
        except Exception as e:
            print(f"[{source_name}] [{label}] ERROR: {e}")
            current = chunk_end
            continue

        if raw_events:
            n_raw = len(raw_events)
            # Embed in sub-batches for memory
            for bs in range(0, n_raw, 2000):
                be = min(bs + 2000, n_raw)
                batch = raw_events[bs:be]

                texts = [e.text for e in batch]
                embeddings = embedder.embed(texts, batch_size=batch_size)

                events = [
                    Event(
                        timestamp=batch[i].timestamp,
                        source=batch[i].source,
                        text=texts[i],
                        embedding=embeddings[i],
                    )
                    for i in range(len(batch))
                ]
                store.add_batch(events)
                del texts, embeddings, events, batch  # Free memory

            total_new += n_raw
            del raw_events  # Free the big list
            print(f"[{source_name}] [{label}] +{n_raw:>6}  (total new: {total_new:,})")
        else:
            print(f"[{source_name}] [{label}]      0")

        current = chunk_end

    print(f"[{source_name}] DONE — {total_new:,} new events")
    return source_name, total_new, "OK"


def _get_source(name):
    """Instantiate a source by name."""
    try:
        if name == "yfinance":
            from loom.sources.yfinance_prices import YFinanceSource
            return YFinanceSource()
        elif name == "coingecko":
            from loom.sources.coingecko_prices import CoinGeckoSource
            return CoinGeckoSource()
        elif name == "fred":
            from loom.sources.fred_economic import FREDSource
            return FREDSource()
        elif name == "usgs":
            from loom.sources.usgs_earthquakes import USGSSource
            return USGSSource()
        elif name == "noaa":
            from loom.sources.noaa_climate import NOAASource
            return NOAASource()
        elif name == "hackernews":
            from loom.sources.hackernews_posts import HackerNewsSource
            return HackerNewsSource()
        elif name == "reddit":
            from loom.sources.reddit_posts import RedditSource
            return RedditSource()
        elif name == "arxiv":
            from loom.sources.arxiv_papers import ArXivSource
            return ArXivSource()
        elif name == "github":
            from loom.sources.github_activity import GitHubActivitySource
            return GitHubActivitySource()
        elif name == "gdelt":
            from loom.sources.gdelt_events import GDELTSource
            return GDELTSource()
        # Swedish sources
        elif name == "scb":
            from loom.sources.scb_statistics import SCBSource
            return SCBSource()
        elif name == "riksdagen":
            from loom.sources.riksdagen_politics import RiksdagenSource
            return RiksdagenSource()
        elif name == "smhi":
            from loom.sources.smhi_weather import SMHISource
            return SMHISource()
        elif name == "nordpool":
            from loom.sources.nordpool_electricity import NordPoolSource
            return NordPoolSource()
        elif name == "swedish_news":
            from loom.sources.swedish_news_rss import SwedishNewsSource
            return SwedishNewsSource()
        elif name == "riksbanken":
            from loom.sources.riksbanken_rates import RiksbankenSource
            return RiksbankenSource()
        # Global expansion sources
        elif name == "wikipedia":
            from loom.sources.wikipedia_pageviews import WikipediaPageviewsSource
            return WikipediaPageviewsSource()
        elif name == "nasa_firms":
            from loom.sources.nasa_firms import NASAFIRMSSource
            return NASAFIRMSSource()
        elif name == "eurostat":
            from loom.sources.eurostat_data import EurostatSource
            return EurostatSource()
        elif name == "cve":
            from loom.sources.cve_vulnerabilities import CVESource
            return CVESource()
        elif name == "google_trends":
            from loom.sources.google_trends import GoogleTrendsSource
            return GoogleTrendsSource()
        elif name == "gdacs":
            from loom.sources.gdacs_disasters import GDACSSource
            return GDACSSource()
        elif name == "who":
            from loom.sources.who_outbreaks import WHOOutbreakSource
            return WHOOutbreakSource()
        elif name == "exchange_rates":
            from loom.sources.exchange_rates import ExchangeRateSource
            return ExchangeRateSource()
        elif name == "open_meteo":
            from loom.sources.open_meteo_weather import OpenMeteoWeatherSource
            return OpenMeteoWeatherSource()
        elif name == "weather_grid":
            from loom.sources.global_weather_grid import GlobalWeatherGridSource
            return GlobalWeatherGridSource()
        # Economic sources
        elif name == "worldbank":
            from loom.sources.worldbank_indicators import WorldBankSource
            return WorldBankSource()
        elif name == "imf":
            from loom.sources.imf_economics import IMFEconomicsSource
            return IMFEconomicsSource()
        elif name == "trade_flows":
            from loom.sources.un_comtrade import TradeFlowsSource
            return TradeFlowsSource()
        elif name == "fao_food":
            from loom.sources.fao_food_prices import FAOFoodPriceSource
            return FAOFoodPriceSource()
        # Conflict sources
        elif name == "ucdp":
            from loom.sources.ucdp_conflicts import UCDPSource
            return UCDPSource()
        elif name == "acled":
            from loom.sources.acled_conflicts import ACLEDSource
            return ACLEDSource()
        # Human/social sources
        elif name == "unhcr":
            from loom.sources.unhcr_refugees import UNHCRRefugeeSource
            return UNHCRRefugeeSource()
        elif name == "migration":
            from loom.sources.iom_migration import MigrationSource
            return MigrationSource()
        elif name == "reliefweb":
            from loom.sources.reliefweb_crises import ReliefWebSource
            return ReliefWebSource()
        elif name == "disease_outbreaks":
            from loom.sources.disease_outbreaks import DiseaseOutbreakSource
            return DiseaseOutbreakSource()
        # Earth/environment sources
        elif name == "emsc":
            from loom.sources.emsc_earthquakes import EMSCSource
            return EMSCSource()
        elif name == "openaq":
            from loom.sources.openaq_airquality import OpenAQSource
            return OpenAQSource()
        elif name == "electricity_prices":
            from loom.sources.electricity_prices import ElectricityPriceSource
            return ElectricityPriceSource()
        # News/security sources
        elif name == "global_news":
            from loom.sources.global_news_rss import GlobalNewsRSSSource
            return GlobalNewsRSSSource()
        elif name == "security_incidents":
            from loom.sources.global_terrorism import SecurityIncidentsSource
            return SecurityIncidentsSource()
        elif name == "comtrade":
            from loom.sources.global_shipping import ComtradeSource as ComtradeShipSource
            return ComtradeShipSource()
        # Volcanoes/Ocean/Aviation sources
        elif name == "volcanoes":
            from loom.sources.smithsonian_volcanoes import SmithsonianVolcanoSource
            return SmithsonianVolcanoSource()
        elif name == "ocean_data":
            from loom.sources.ocean_data import OceanDataSource
            return OceanDataSource()
        elif name == "aviation":
            from loom.sources.aviation_incidents import AviationIncidentSource
            return AviationIncidentSource()
    except Exception as e:
        print(f"  Error creating {name}: {e}")
    return None


def print_db_summary(db_path):
    try:
        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT substr(source, 1, 20), COUNT(*) FROM events GROUP BY 1 ORDER BY 2 DESC"
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        conn.close()

        print(f"\n{'=' * 50}")
        print(f"  {'Source':<25} {'Count':>12}")
        print(f"  {'-' * 40}")
        for src, cnt in rows:
            print(f"  {src:<25} {cnt:>12,}")
        print(f"  {'-' * 40}")
        print(f"  {'TOTAL':<25} {total:>12,}")
        print(f"{'=' * 50}")
    except Exception as e:
        print(f"  DB summary error: {e}")


def run_group(sources, device, start_str, end_str, db_path, batch_size):
    """Run a group of sources sequentially on one GPU. Must be top-level for pickling."""
    results = []
    for src in sources:
        try:
            result = ingest_source(src, device, start_str, end_str, db_path, batch_size)
            results.append(result)
        except Exception as e:
            print(f"[{src}] FATAL: {e}")
            results.append((src, 0, f"FATAL: {e}"))
    return results


def main():
    parser = argparse.ArgumentParser(description="Parallel Loom ingestion across 2 GPUs")
    parser.add_argument("--start", type=str, default="2015-01-01")
    parser.add_argument("--end", type=str, default=None)
    parser.add_argument("--db", type=str, default="data/loom.db")
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--skip", type=str, default=None, help="Comma-separated sources to skip")
    parser.add_argument("--only", type=str, default=None, help="Comma-separated sources to run")
    args = parser.parse_args()

    end_str = args.end or datetime.utcnow().strftime("%Y-%m-%d")

    # Group A: cuda:1 (RTX 5060 Ti 16GB) — heavy/slow sources
    # Group B: cuda:0 (RTX 4060 8GB) — light/fast sources
    group_a = [
        # Priority: incomplete/new sources first
        "reddit", "yfinance", "gdelt", "arxiv", "github",
        # Swedish sources
        "riksdagen", "swedish_news",
        # Expansion wave 1
        "wikipedia", "cve", "who",
        # New sources (moderate)
        "ucdp", "acled", "disease_outbreaks", "reliefweb",
        "volcanoes", "ocean_data", "aviation",
        # LAST: weather_grid takes 25+ hours (2,664 grid points x daily)
        "weather_grid",
    ]
    group_b = [
        # Original light sources
        "usgs", "fred", "noaa", "hackernews", "coingecko",
        # Swedish sources
        "scb", "smhi", "nordpool", "riksbanken",
        # Expansion wave 1
        "eurostat", "nasa_firms", "gdacs", "exchange_rates",
        # New light/fast sources (mostly annual data)
        "open_meteo", "worldbank", "imf", "trade_flows", "fao_food",
        "unhcr", "migration", "emsc", "electricity_prices",
        "security_incidents", "comtrade", "global_news",
    ]

    skip = set(args.skip.split(",")) if args.skip else set()
    only = set(args.only.split(",")) if args.only else None

    if only:
        group_a = [s for s in group_a if s in only]
        group_b = [s for s in group_b if s in only]
    group_a = [s for s in group_a if s not in skip]
    group_b = [s for s in group_b if s not in skip]

    print("=" * 60)
    print("  LOOM: Parallel Ingestion (2 GPUs)")
    print("=" * 60)
    print(f"\n  cuda:1 (5060Ti): {', '.join(group_a)}")
    print(f"  cuda:0 (4060):   {', '.join(group_b)}")
    print(f"  Start: {args.start}  End: {end_str}")
    print(f"  DB: {args.db}\n")

    t0 = time.time()

    from concurrent.futures import ProcessPoolExecutor

    # Use processes — each gets its own GPU memory
    with ProcessPoolExecutor(max_workers=2) as executor:
        future_a = executor.submit(run_group, group_a, "cuda:1", args.start, end_str, args.db, args.batch_size)
        future_b = executor.submit(run_group, group_b, "cuda:0", args.start, end_str, args.db, args.batch_size)

        results_a = future_a.result()
        results_b = future_b.result()

    elapsed = time.time() - t0
    all_results = results_a + results_b

    print(f"\n{'=' * 60}")
    print(f"  COMPLETE — {elapsed / 60:.1f} minutes")
    print(f"{'=' * 60}\n")

    for name, count, status in all_results:
        print(f"  {name:<15} {status:<10} {count:>10,} events")

    print_db_summary(args.db)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()

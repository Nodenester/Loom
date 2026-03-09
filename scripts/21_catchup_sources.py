"""Catch-up ingestion — runs sources sequentially on a single GPU.

Unlike 20_ingest_parallel.py (which uses ProcessPoolExecutor for 2 GPUs),
this script runs in a single process to avoid CUDA contention when
other ingestion processes are already using the GPUs.

Usage:
    python scripts/21_catchup_sources.py --device cuda:0 --sources hackernews,wikipedia,cve
    python scripts/21_catchup_sources.py --device cuda:1 --sources github,reddit --start 2015-01-01
"""

import argparse
import sys
import time
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()


# Fallback start dates (auto_detect_start from DB is preferred)
CONTINUE_FROM = {
    "hackernews": "2026-02-19",
    "wikipedia": "2026-02-19",
    "cve": "2019-06-08",
    "disease_outbreaks": "2024-08-01",
    "electricity_prices": "2026-02-20",
    "swedish_news": "2026-02-20",
    "github": "2022-05-09",
    "reddit": "2017-12-16",
    "nordpool": "2026-02-20",
    "coingecko": "2015-01-01",
    "ucdp": "2025-01-01",
    "arxiv": "2016-03-25",
    "exchange_rates": "2026-02-17",
    "open_meteo": "2015-01-01",
    "global_news": "2026-02-20",
    "comtrade": "2015-01-01",
    "gdelt": "2015-04-11",
    "weather_grid": "2016-06-24",
}

# Chunk sizes per source
CHUNK_DAYS = {
    "hackernews": 30,
    "wikipedia": 90,
    "cve": 180,
    "disease_outbreaks": 180,
    "electricity_prices": 90,
    "swedish_news": 180,
    "github": 30,
    "reddit": 30,
    "weather_grid": 90,  # 3× fewer API calls per chunk
    "arxiv": 30,
    "gdelt": 7,
    "exchange_rates": 3650,  # All at once
    "open_meteo": 90,
    "global_news": 1,  # RSS only has recent items
    "comtrade": 3650,  # All at once
    "nordpool": 90,
    "coingecko": 365,
    "ucdp": 90,
}


def get_source(name):
    """Instantiate a source by name."""
    if name == "hackernews":
        from loom.sources.hackernews_posts import HackerNewsSource
        return HackerNewsSource()
    elif name == "wikipedia":
        from loom.sources.wikipedia_pageviews import WikipediaPageviewsSource
        return WikipediaPageviewsSource()
    elif name == "cve":
        from loom.sources.cve_vulnerabilities import CVESource
        return CVESource()
    elif name == "disease_outbreaks":
        from loom.sources.disease_outbreaks import DiseaseOutbreakSource
        return DiseaseOutbreakSource()
    elif name == "electricity_prices":
        from loom.sources.electricity_prices import ElectricityPriceSource
        return ElectricityPriceSource()
    elif name == "swedish_news":
        from loom.sources.swedish_news_rss import SwedishNewsSource
        return SwedishNewsSource()
    elif name == "github":
        from loom.sources.github_activity import GitHubActivitySource
        return GitHubActivitySource()
    elif name == "reddit":
        from loom.sources.reddit_posts import RedditSource
        return RedditSource()
    elif name == "weather_grid":
        from loom.sources.global_weather_grid import GlobalWeatherGridSource
        return GlobalWeatherGridSource()
    elif name == "arxiv":
        from loom.sources.arxiv_papers import ArXivSource
        return ArXivSource()
    elif name == "gdelt":
        from loom.sources.gdelt_events import GDELTSource
        return GDELTSource()
    elif name == "exchange_rates":
        from loom.sources.exchange_rates import ExchangeRateSource
        return ExchangeRateSource()
    elif name == "open_meteo":
        from loom.sources.open_meteo_weather import OpenMeteoWeatherSource
        return OpenMeteoWeatherSource()
    elif name == "global_news":
        from loom.sources.global_news_rss import GlobalNewsRSSSource
        return GlobalNewsRSSSource()
    elif name == "comtrade":
        from loom.sources.global_shipping import ComtradeSource
        return ComtradeSource()
    elif name == "nordpool":
        from loom.sources.nordpool_electricity import NordPoolSource
        return NordPoolSource()
    elif name == "coingecko":
        from loom.sources.coingecko_prices import CoinGeckoSource
        return CoinGeckoSource()
    elif name == "ucdp":
        from loom.sources.ucdp_conflicts import UCDPSource
        return UCDPSource()
    else:
        raise ValueError(f"Unknown source: {name}")


def auto_detect_start(source_name, db_path):
    """Query DB for the latest timestamp of a source, return as start date.
    Maps source_name to possible source column prefixes."""
    SOURCE_PREFIX_MAP = {
        "github": ["github"],
        "arxiv": ["arxiv:"],
        "gdelt": ["gdelt"],
        "reddit": ["reddit:"],
        "cve": ["cve:"],
        "weather_grid": ["weather_grid:"],
        "hackernews": ["hackernews"],
        "wikipedia": ["wikipedia:"],
        "swedish_news": ["swedish_news:"],
        "electricity_prices": ["electricity:"],
        "disease_outbreaks": ["disease:"],
        "nordpool": ["nordpool:"],
        "coingecko": ["coingecko"],
        "ucdp": ["conflict:ucdp"],
        "exchange_rates": ["exchange_rates:"],
        "fred": ["fred"],
        "yfinance": ["yfinance"],
        "usgs": ["usgs"],
    }
    prefixes = SOURCE_PREFIX_MAP.get(source_name, [source_name])
    try:
        conn = sqlite3.connect(db_path, timeout=30)
        latest = None
        for prefix in prefixes:
            if prefix.endswith(":"):
                row = conn.execute(
                    "SELECT MAX(timestamp) FROM events WHERE source LIKE ?",
                    (prefix + "%",)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT MAX(timestamp) FROM events WHERE source = ?",
                    (prefix,)
                ).fetchone()
            if row and row[0]:
                ts = row[0][:10]  # YYYY-MM-DD
                if latest is None or ts > latest:
                    latest = ts
        conn.close()
        if latest:
            # Start from the day after the latest event
            dt = datetime.strptime(latest, "%Y-%m-%d") + timedelta(days=1)
            return dt
    except Exception as e:
        print(f"  [{source_name}] auto-detect failed: {e}")
    return None


def ingest_source(source_name, device, start, end, db_path, batch_size):
    """Ingest a single source — runs in the current process."""
    from loom.embedder import Embedder
    from loom.store import LoomStore, Event

    print(f"\n{'='*60}")
    print(f"  [{source_name}] Starting on {device}")
    print(f"  Range: {start.date()} -> {end.date()}")
    print(f"{'='*60}")

    embedder = Embedder(device=device)
    store = LoomStore(db_path=db_path, dim=embedder.dim)
    source = get_source(source_name)

    chunk_days = CHUNK_DAYS.get(source_name, 30)
    total_new = 0
    current = start

    while current < end:
        chunk_end = min(current + timedelta(days=chunk_days), end)
        label = current.strftime("%Y-%m")

        try:
            raw_events = source.fetch_range(current, chunk_end)
        except Exception as e:
            print(f"  [{source_name}] [{label}] ERROR: {e}")
            current = chunk_end
            continue

        if raw_events:
            n_raw = len(raw_events)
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
                del texts, embeddings, events, batch

            total_new += n_raw
            del raw_events
            print(f"  [{source_name}] [{label}] +{n_raw:>6}  (total new: {total_new:,})")
        else:
            print(f"  [{source_name}] [{label}]      0")

        current = chunk_end

    print(f"  [{source_name}] DONE — {total_new:,} new events\n")
    return total_new


def main():
    parser = argparse.ArgumentParser(description="Single-process catch-up ingestion")
    parser.add_argument("--sources", type=str, required=True,
                        help="Comma-separated source names")
    parser.add_argument("--device", type=str, default="cuda:0")
    parser.add_argument("--start", type=str, default=None,
                        help="Override start date (default: use CONTINUE_FROM per source)")
    parser.add_argument("--end", type=str, default=None)
    parser.add_argument("--db", type=str, default="data/loom.db")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()

    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()
    source_names = [s.strip() for s in args.sources.split(",")]

    print(f"\nCatch-up ingestion on {args.device}")
    print(f"Sources: {', '.join(source_names)}")
    print(f"DB: {args.db}\n")

    t0 = time.time()
    results = {}

    for source_name in source_names:
        if args.start:
            start = datetime.strptime(args.start, "%Y-%m-%d")
        else:
            # Auto-detect from DB first, fall back to CONTINUE_FROM
            auto_start = auto_detect_start(source_name, args.db)
            if auto_start:
                start = auto_start
                print(f"  [{source_name}] Auto-detected start: {start.date()}")
            elif source_name in CONTINUE_FROM:
                start = datetime.strptime(CONTINUE_FROM[source_name], "%Y-%m-%d")
                print(f"  [{source_name}] Using CONTINUE_FROM: {start.date()}")
            else:
                start = datetime(2015, 1, 1)
                print(f"  [{source_name}] Using default start: {start.date()}")

        try:
            count = ingest_source(
                source_name, args.device, start, end, args.db, args.batch_size
            )
            results[source_name] = count
        except Exception as e:
            print(f"  [{source_name}] FATAL: {e}")
            results[source_name] = 0

    elapsed = time.time() - t0
    print(f"\n{'='*60}")
    print(f"  COMPLETE — {elapsed / 60:.1f} minutes")
    print(f"{'='*60}")
    for name, count in results.items():
        print(f"  {name:<20} {count:>10,} events")

    # DB summary
    try:
        conn = sqlite3.connect(args.db)
        total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        conn.close()
        print(f"\n  Total events in DB: {total:,}")
    except Exception:
        pass


if __name__ == "__main__":
    main()

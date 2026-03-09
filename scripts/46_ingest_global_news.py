"""Ingest global news from international wire services via RSS feeds.

Usage:
    python scripts/46_ingest_global_news.py
    python scripts/46_ingest_global_news.py --start 2026-02-18

Note: RSS feeds typically only hold the last 24-48 hours of articles.
This script is best run daily or on a cron schedule for ongoing ingestion.
For historical news, use the Alpaca dataset (scripts/01_ingest_alpaca.py).
"""

import argparse
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loom.embedder import Embedder
from loom.store import LoomStore, Event
from loom.sources.global_news_rss import GlobalNewsRSSSource


def main():
    parser = argparse.ArgumentParser(description="Ingest global news from RSS feeds")
    parser.add_argument("--start", type=str, default=None,
                        help="Start date (default: 2 days ago)")
    parser.add_argument("--end", type=str, default=None,
                        help="End date (default: now)")
    parser.add_argument("--db", type=str, default="data/loom.db")
    parser.add_argument("--device", type=str, default="cuda:1")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()

    # Default to last 2 days since RSS feeds are ephemeral
    if args.start:
        start = datetime.strptime(args.start, "%Y-%m-%d")
    else:
        start = datetime.utcnow() - timedelta(days=2)

    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"=== Loom: Global News RSS Ingestion ===")
    print(f"  Range: {start.strftime('%Y-%m-%d')} -> {end.strftime('%Y-%m-%d')}")
    print(f"  Device: {args.device}")
    print(f"  Note: RSS feeds only hold recent articles (24-48h)")
    print()

    embedder = Embedder(device=args.device)
    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = GlobalNewsRSSSource()

    print(f"  Store: {args.db} ({store.count():,} existing events)")
    print()

    t0 = time.time()
    raw_events = source.fetch_range(start, end)
    fetch_time = time.time() - t0
    print(f"\n  Fetched {len(raw_events):,} articles in {fetch_time:.1f}s")

    if raw_events:
        print(f"  Embedding {len(raw_events):,} events...")
        texts = [e.text for e in raw_events]
        embeddings = embedder.embed(texts, batch_size=args.batch_size)

        events = [
            Event(
                timestamp=raw_events[i].timestamp,
                source=raw_events[i].source,
                text=texts[i],
                embedding=embeddings[i],
            )
            for i in range(len(raw_events))
        ]
        store.add_batch(events)

    elapsed = time.time() - t0
    print(f"\n=== Done ===")
    print(f"  New events: {len(raw_events):,}")
    print(f"  Total events in store: {store.count():,}")
    print(f"  Elapsed: {elapsed:.1f}s")


if __name__ == "__main__":
    main()

"""Ingest Smithsonian Global Volcanism Program data into Loom.

Usage:
    python scripts/52_ingest_volcanoes.py --start 2015-01-01
    python scripts/52_ingest_volcanoes.py  # defaults to last 30 days
"""

import argparse
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

from loom.embedder import Embedder
from loom.store import LoomStore, Event
from loom.sources.smithsonian_volcanoes import SmithsonianVolcanoSource


def main():
    parser = argparse.ArgumentParser(description="Ingest volcano data into Loom")
    parser.add_argument("--start", type=str, default=None,
                        help="Start date (default: 30 days ago)")
    parser.add_argument("--end", type=str, default=None,
                        help="End date (default: today)")
    parser.add_argument("--batch-size", type=int, default=256,
                        help="Embedding batch size")
    parser.add_argument("--db", type=str, default="data/loom.db",
                        help="Database path")
    parser.add_argument("--device", type=str, default="cuda:1",
                        help="Embedding device")
    args = parser.parse_args()

    load_dotenv()

    print("=== Loom: Volcano Data Ingestion ===\n")

    print("Loading embedding model...")
    embedder = Embedder(device=args.device)
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = SmithsonianVolcanoSource()

    if args.start:
        start = datetime.strptime(args.start, "%Y-%m-%d")
    else:
        start = datetime.utcnow() - timedelta(days=30)
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"Store: {args.db} ({store.count():,} existing events)")
    print(f"Fetching volcanic activity: {start.date()} to {end.date()}")
    print(f"  Sources: GVP RSS + USGS VHP\n")

    t0 = time.time()
    raw_events = source.fetch_range(start, end)
    fetch_time = time.time() - t0
    print(f"\n  Fetched {len(raw_events):,} events in {fetch_time:.1f}s")

    if raw_events:
        print(f"  Embedding {len(raw_events)} volcano reports...")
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
        print(f"  Stored {len(events)} events")
    else:
        print("  No events to store")

    elapsed = time.time() - t0
    print(f"\n=== Done ===")
    print(f"  New events: {len(raw_events):,}")
    print(f"  Total events: {store.count():,}")
    print(f"  Elapsed: {elapsed:.1f}s")


if __name__ == "__main__":
    main()

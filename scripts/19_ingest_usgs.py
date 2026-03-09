"""Ingest USGS earthquake data into Loom.

Usage:
    python scripts/19_ingest_usgs.py --start 2015-01-01
"""

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

from loom.embedder import Embedder
from loom.store import LoomStore, Event
from loom.sources.usgs_earthquakes import USGSSource


def main():
    parser = argparse.ArgumentParser(description="Ingest USGS earthquake data into Loom")
    parser.add_argument("--start", type=str, default="2015-01-01", help="Start date")
    parser.add_argument("--end", type=str, default=None, help="End date (default: today)")
    parser.add_argument("--batch-size", type=int, default=256, help="Embedding batch size")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    args = parser.parse_args()

    load_dotenv()

    print("=== Loom: USGS Earthquake Ingestion ===\n")

    print("Loading embedding model...")
    embedder = Embedder(device="cuda:1")
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = USGSSource()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"Store: {args.db} ({store.count():,} existing events)")
    print(f"Fetching M4+ earthquakes: {start.date()} to {end.date()}\n")

    total_new = 0
    current = start

    while current < end:
        chunk_end = min(current + timedelta(days=180), end)
        label = f"{current.strftime('%Y-%m')} to {chunk_end.strftime('%Y-%m')}"

        try:
            raw_events = source.fetch_range(current, chunk_end)
        except Exception as e:
            print(f"  [{label}] ERROR: {e}")
            current = chunk_end
            continue

        if raw_events:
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
            total_new += len(raw_events)
            print(f"  [{label}] +{len(raw_events):>5} quakes  (total: {store.count():,})")
        else:
            print(f"  [{label}]     0 quakes")

        current = chunk_end

    print(f"\n=== Done ===")
    print(f"  New events: {total_new:,}")
    print(f"  Total events: {store.count():,}")


if __name__ == "__main__":
    main()

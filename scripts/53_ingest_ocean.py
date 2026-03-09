"""Ingest ocean climate indices into Loom.

Covers ENSO (ONI), PDO, AMO, IOD, and Arctic sea ice extent.
These are critical predictors for weather, agriculture, and commodities.

Usage:
    python scripts/53_ingest_ocean.py --start 2015-01-01
    python scripts/53_ingest_ocean.py --start 1950-01-01  # full historical
"""

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

from loom.embedder import Embedder
from loom.store import LoomStore, Event
from loom.sources.ocean_data import OceanDataSource


def main():
    parser = argparse.ArgumentParser(description="Ingest ocean climate indices into Loom")
    parser.add_argument("--start", type=str, default="2015-01-01",
                        help="Start date (default: 2015-01-01)")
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

    print("=== Loom: Ocean Climate Indices Ingestion ===\n")

    print("Loading embedding model...")
    embedder = Embedder(device=args.device)
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = OceanDataSource()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"Store: {args.db} ({store.count():,} existing events)")
    print(f"Fetching ocean indices: {start.date()} to {end.date()}")
    print(f"  Indices: ENSO (ONI), PDO, AMO, IOD, Arctic sea ice\n")

    t0 = time.time()
    raw_events = source.fetch_range(start, end)
    fetch_time = time.time() - t0
    print(f"\n  Fetched {len(raw_events):,} events in {fetch_time:.1f}s")

    if raw_events:
        print(f"  Embedding {len(raw_events)} ocean data records...")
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

        # Summary by source
        source_counts: dict[str, int] = {}
        for e in raw_events:
            source_counts[e.source] = source_counts.get(e.source, 0) + 1
        print("\n  Breakdown by index:")
        for src, count in sorted(source_counts.items()):
            print(f"    {src}: {count:,}")
    else:
        print("  No events to store")

    elapsed = time.time() - t0
    print(f"\n=== Done ===")
    print(f"  New events: {len(raw_events):,}")
    print(f"  Total events: {store.count():,}")
    print(f"  Elapsed: {elapsed:.1f}s")


if __name__ == "__main__":
    main()

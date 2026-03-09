"""Ingest GDELT global events into Loom.

Usage:
    python scripts/13_ingest_gdelt.py --start 2015-01-01

WARNING: GDELT is massive. Expect ~1.5M events from 2015-present.
This will take 4-8 hours to fully ingest.
"""

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

from loom.embedder import Embedder
from loom.store import LoomStore, Event
from loom.sources.gdelt_events import GDELTSource


def main():
    parser = argparse.ArgumentParser(description="Ingest GDELT global events into Loom")
    parser.add_argument("--start", type=str, default="2015-01-01", help="Start date")
    parser.add_argument("--end", type=str, default=None, help="End date (default: today)")
    parser.add_argument("--batch-size", type=int, default=512, help="Embedding batch size")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    args = parser.parse_args()

    load_dotenv()

    print("=== Loom: GDELT Global Events Ingestion ===\n")
    print("WARNING: Full backfill takes several hours.\n")

    print("Loading embedding model...")
    embedder = Embedder(device="cuda:1")
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = GDELTSource()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"Store: {args.db} ({store.count():,} existing events)")
    print(f"Fetching GDELT events: {start.date()} to {end.date()}\n")

    total_new = 0
    current = start

    while current < end:
        month_end = min(current + timedelta(days=30), end)
        label = current.strftime("%Y-%m")

        try:
            raw_events = source.fetch_range(current, month_end)
        except Exception as e:
            print(f"  [{label}] ERROR: {e}")
            current = month_end
            continue

        if raw_events:
            # Embed in sub-batches to manage memory
            for batch_start in range(0, len(raw_events), 2000):
                batch_end = min(batch_start + 2000, len(raw_events))
                batch = raw_events[batch_start:batch_end]

                texts = [e.text for e in batch]
                embeddings = embedder.embed(texts, batch_size=args.batch_size)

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

            total_new += len(raw_events)
            print(f"  [{label}] +{len(raw_events):>6} events  (total: {store.count():,})")
        else:
            print(f"  [{label}]      0 events")

        current = month_end

    print(f"\n=== Done ===")
    print(f"  New events: {total_new:,}")
    print(f"  Total events: {store.count():,}")


if __name__ == "__main__":
    main()

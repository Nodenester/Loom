"""Ingest EMSC earthquake data into Loom.

European-Mediterranean seismic events (M3+). Complements USGS
with stronger Euro-Mediterranean coverage.

Usage:
    python scripts/43_ingest_emsc.py --start 2015-01-01
    python scripts/43_ingest_emsc.py --start 2020-01-01 --end 2024-01-01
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
from loom.sources.emsc_earthquakes import EMSCSource


def main():
    parser = argparse.ArgumentParser(
        description="Ingest EMSC earthquake data into Loom"
    )
    parser.add_argument("--start", type=str, default="2015-01-01", help="Start date")
    parser.add_argument("--end", type=str, default=None, help="End date (default: today)")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    parser.add_argument("--device", type=str, default="cuda:1", help="Embedding device")
    parser.add_argument("--batch-size", type=int, default=256, help="Embedding batch size")
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print("=== Loom: EMSC Earthquake Ingestion ===\n")
    print(f"  Period: {args.start} -> {end.strftime('%Y-%m-%d')}")
    print(f"  Device: {args.device}")

    embedder = Embedder(device=args.device)
    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = EMSCSource()

    print(f"  Store: {args.db} ({store.count():,} existing events)\n")

    total_new = 0
    t0 = time.time()

    # Process in 180-day chunks
    current = start
    chunk_days = 180

    while current < end:
        chunk_end = min(current + timedelta(days=chunk_days), end)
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
            print(f"  [{label}] +{len(raw_events):>5} quakes  (total: {total_new:,})")
        else:
            print(f"  [{label}]     0 quakes")

        current = chunk_end

    elapsed = time.time() - t0
    print(f"\n=== Done ===")
    print(f"  New events: {total_new:,}")
    print(f"  Total store: {store.count():,}")
    print(f"  Elapsed: {elapsed / 60:.1f} min")


if __name__ == "__main__":
    main()

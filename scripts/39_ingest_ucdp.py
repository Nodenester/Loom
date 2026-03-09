"""Ingest UCDP armed conflict event data into Loom.

Free API, no key required. Data available from 1989 to present.
API: https://ucdpapi.pcr.uu.se/api/gedevents/

Usage:
    python scripts/39_ingest_ucdp.py --start 1989-01-01
    python scripts/39_ingest_ucdp.py --start 2020-01-01 --end 2024-01-01 --device cuda:0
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
from loom.sources.ucdp_conflicts import UCDPSource


def main():
    parser = argparse.ArgumentParser(description="Ingest UCDP conflict events into Loom")
    parser.add_argument("--start", type=str, default="2015-01-01", help="Start date (YYYY-MM-DD)")
    parser.add_argument("--end", type=str, default=None, help="End date (default: today)")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    parser.add_argument("--device", type=str, default="cuda:1", help="Embedding device")
    parser.add_argument("--batch-size", type=int, default=256, help="Embedding batch size")
    parser.add_argument(
        "--version", type=str, default=None,
        help="UCDP GED version (default: auto-detect, tries 25.1, 24.1, 23.1)"
    )
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print("=== Loom: UCDP Armed Conflict Ingestion ===\n")
    print(f"  Range: {start.date()} to {end.date()}")
    print(f"  Device: {args.device}")
    if args.version:
        print(f"  API version: {args.version}")
    print()

    print("Loading embedding model...")
    embedder = Embedder(device=args.device)
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = UCDPSource(version=args.version)

    print(f"Store: {args.db} ({store.count():,} existing events)")
    print(f"Fetching conflict events: {start.date()} to {end.date()}\n")

    t0 = time.time()
    total_new = 0

    # Process in 2-year chunks to manage memory for large historical ranges
    current = start
    while current < end:
        chunk_end = min(current + timedelta(days=730), end)
        label = f"{current.strftime('%Y-%m-%d')} to {chunk_end.strftime('%Y-%m-%d')}"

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
            print(f"  [{label}] +{len(raw_events):>6} conflict events  (total: {store.count():,})")
        else:
            print(f"  [{label}]      0 conflict events")

        current = chunk_end

    elapsed = time.time() - t0
    print(f"\n=== Done ===")
    print(f"  New events: {total_new:,}")
    print(f"  Total events: {store.count():,}")
    print(f"  Elapsed: {elapsed:.1f}s")


if __name__ == "__main__":
    main()

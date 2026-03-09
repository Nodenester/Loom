"""Ingest ReliefWeb humanitarian crisis reports into Loom.

Usage:
    python scripts/37_ingest_reliefweb.py --start 2015-01-01
    python scripts/37_ingest_reliefweb.py --start 2020-01-01 --end 2024-12-31

Requires RELIEFWEB_APPNAME in .env (free, request at https://apidoc.reliefweb.int/register).
"""

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loom.embedder import Embedder
from loom.store import LoomStore, Event
from loom.sources.reliefweb_crises import ReliefWebSource


def main():
    parser = argparse.ArgumentParser(description="Ingest ReliefWeb crisis reports")
    parser.add_argument("--start", type=str, default="2015-01-01")
    parser.add_argument("--end", type=str, default=None)
    parser.add_argument("--db", type=str, default="data/loom.db")
    parser.add_argument("--device", type=str, default="cuda:1")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"=== Loom: ReliefWeb Crisis Reports Ingestion ===")
    print(f"  Range: {args.start} -> {end.strftime('%Y-%m-%d')}")
    print(f"  Device: {args.device}")
    print()

    embedder = Embedder(device=args.device)
    store = LoomStore(db_path=args.db, dim=embedder.dim)

    try:
        source = ReliefWebSource()
    except ValueError as e:
        print(f"ERROR: {e}")
        return

    print(f"  Store: {args.db} ({store.count():,} existing events)")
    print()

    t0 = time.time()
    raw_events = source.fetch_range(start, end)
    fetch_time = time.time() - t0
    print(f"\n  Fetched {len(raw_events):,} reports in {fetch_time:.1f}s")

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

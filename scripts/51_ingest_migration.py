"""Ingest international migration and remittance data into Loom.

Usage:
    python scripts/51_ingest_migration.py --start 2010-01-01
    python scripts/51_ingest_migration.py --start 2000-01-01 --end 2025-12-31

Free API (World Bank), no key needed. Fetches net migration, remittances,
and refugee data for ~55 countries (annual data).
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
from loom.sources.iom_migration import MigrationSource, MIGRATION_INDICATORS, COUNTRIES


def main():
    parser = argparse.ArgumentParser(description="Ingest migration and remittance data")
    parser.add_argument("--start", type=str, default="2010-01-01")
    parser.add_argument("--end", type=str, default=None)
    parser.add_argument("--db", type=str, default="data/loom.db")
    parser.add_argument("--device", type=str, default="cuda:1")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"=== Loom: Migration & Remittance Data Ingestion ===")
    print(f"  Range: {args.start} -> {end.strftime('%Y-%m-%d')}")
    print(f"  Migration indicators: {len(MIGRATION_INDICATORS)}")
    print(f"  Countries: {len(COUNTRIES)}")
    print(f"  Device: {args.device}")
    print()

    embedder = Embedder(device=args.device)
    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = MigrationSource()

    print(f"  Store: {args.db} ({store.count():,} existing events)")
    print()

    t0 = time.time()
    raw_events = source.fetch_range(start, end)
    fetch_time = time.time() - t0
    print(f"\n  Fetched {len(raw_events):,} data points in {fetch_time:.1f}s")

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

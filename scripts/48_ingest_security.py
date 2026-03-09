"""Ingest security incidents from CISA advisories and KEV catalog.

Usage:
    python scripts/48_ingest_security.py
    python scripts/48_ingest_security.py --start 2020-01-01
    python scripts/48_ingest_security.py --start 2015-01-01 --end 2025-12-31

Free, no API key needed. CISA RSS feeds hold recent advisories;
KEV catalog contains all known exploited vulnerabilities with dates.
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
from loom.sources.global_terrorism import SecurityIncidentsSource


def main():
    parser = argparse.ArgumentParser(description="Ingest security incidents from CISA")
    parser.add_argument("--start", type=str, default="2015-01-01")
    parser.add_argument("--end", type=str, default=None)
    parser.add_argument("--db", type=str, default="data/loom.db")
    parser.add_argument("--device", type=str, default="cuda:1")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"=== Loom: Security Incidents Ingestion ===")
    print(f"  Range: {args.start} -> {end.strftime('%Y-%m-%d')}")
    print(f"  Device: {args.device}")
    print(f"  Sources: CISA advisories (RSS) + KEV catalog (JSON)")
    print()

    embedder = Embedder(device=args.device)
    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = SecurityIncidentsSource()

    print(f"  Store: {args.db} ({store.count():,} existing events)")
    print()

    t0 = time.time()
    raw_events = source.fetch_range(start, end)
    fetch_time = time.time() - t0
    print(f"\n  Fetched {len(raw_events):,} security incidents in {fetch_time:.1f}s")

    if raw_events:
        # Process in batches for memory management
        total_embedded = 0
        for bs in range(0, len(raw_events), 2000):
            be = min(bs + 2000, len(raw_events))
            batch = raw_events[bs:be]

            print(f"  Embedding batch {bs//2000 + 1} ({len(batch):,} events)...")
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
            total_embedded += len(batch)

        print(f"  Stored {total_embedded:,} events")

    elapsed = time.time() - t0
    print(f"\n=== Done ===")
    print(f"  New events: {len(raw_events):,}")
    print(f"  Total events in store: {store.count():,}")
    print(f"  Elapsed: {elapsed:.1f}s")


if __name__ == "__main__":
    main()

"""Ingest FRED economic data into Loom.

Usage:
    python scripts/12_ingest_fred.py --start 2015-01-01

Requires FRED_API_KEY in .env (free at https://fred.stlouisfed.org/docs/api/api_key.html)
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

from loom.embedder import Embedder
from loom.store import LoomStore, Event
from loom.sources.fred_economic import FREDSource


def main():
    parser = argparse.ArgumentParser(description="Ingest FRED economic data into Loom")
    parser.add_argument("--start", type=str, default="2015-01-01", help="Start date (YYYY-MM-DD)")
    parser.add_argument("--end", type=str, default=None, help="End date (default: today)")
    parser.add_argument("--batch-size", type=int, default=256, help="Embedding batch size")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    args = parser.parse_args()

    load_dotenv()

    print("=== Loom: FRED Economic Data Ingestion ===\n")

    print("Loading embedding model...")
    embedder = Embedder(device="cuda:1")
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)

    try:
        source = FREDSource()
    except ValueError as e:
        print(f"ERROR: {e}")
        return

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"Store: {args.db} ({store.count():,} existing events)")
    print(f"Fetching 20 FRED series: {start.date()} to {end.date()}\n")

    raw_events = source.fetch_range(start, end)

    if raw_events:
        print(f"\nEmbedding {len(raw_events)} observations...")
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

    print(f"\n=== Done ===")
    print(f"  New events: {len(raw_events):,}")
    print(f"  Total events: {store.count():,}")


if __name__ == "__main__":
    main()

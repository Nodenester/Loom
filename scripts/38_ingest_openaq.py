"""Ingest OpenAQ air quality data into Loom.

Requires a free API key from https://explore.openaq.org/register
Set OPENAQ_API_KEY environment variable before running.

Usage:
    python scripts/38_ingest_openaq.py --start 2020-01-01
    python scripts/38_ingest_openaq.py --start 2023-01-01 --end 2024-01-01 --device cuda:0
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
from loom.sources.openaq_airquality import OpenAQSource


def main():
    parser = argparse.ArgumentParser(description="Ingest OpenAQ air quality data into Loom")
    parser.add_argument("--start", type=str, default="2020-01-01", help="Start date (YYYY-MM-DD)")
    parser.add_argument("--end", type=str, default=None, help="End date (default: today)")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    parser.add_argument("--device", type=str, default="cuda:1", help="Embedding device")
    parser.add_argument("--batch-size", type=int, default=256, help="Embedding batch size")
    parser.add_argument(
        "--parameters", type=str, default=None,
        help="Comma-separated parameter list (default: pm25,pm10,o3,no2,so2,co)"
    )
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    parameters = args.parameters.split(",") if args.parameters else None

    print("=== Loom: OpenAQ Air Quality Ingestion ===\n")
    print(f"  Range: {start.date()} to {end.date()}")
    print(f"  Parameters: {parameters or 'all (pm25,pm10,o3,no2,so2,co)'}")
    print(f"  Device: {args.device}")
    print()

    print("Loading embedding model...")
    embedder = Embedder(device=args.device)
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = OpenAQSource(parameters=parameters)

    print(f"Store: {args.db} ({store.count():,} existing events)")
    print(f"Fetching air quality measurements: {start.date()} to {end.date()}\n")

    t0 = time.time()
    total_new = 0

    # Process in 30-day chunks to manage memory
    current = start
    while current < end:
        chunk_end = min(current + timedelta(days=30), end)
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
            print(f"  [{label}] +{len(raw_events):>6} measurements  (total: {store.count():,})")
        else:
            print(f"  [{label}]      0 measurements")

        current = chunk_end

    elapsed = time.time() - t0
    print(f"\n=== Done ===")
    print(f"  New events: {total_new:,}")
    print(f"  Total events: {store.count():,}")
    print(f"  Elapsed: {elapsed:.1f}s")


if __name__ == "__main__":
    main()

"""Ingest Open-Meteo global weather data into Loom.

Usage:
    python scripts/35_ingest_open_meteo.py --start 2015-01-01
    python scripts/35_ingest_open_meteo.py --start 2020-01-01 --end 2024-01-01 --device cuda:0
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
from loom.sources.open_meteo_weather import OpenMeteoWeatherSource


def main():
    parser = argparse.ArgumentParser(description="Ingest Open-Meteo global weather into Loom")
    parser.add_argument("--start", type=str, default="2015-01-01", help="Start date")
    parser.add_argument("--end", type=str, default=None, help="End date (default: today)")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    parser.add_argument("--device", type=str, default="cuda:1", help="Torch device")
    parser.add_argument("--batch-size", type=int, default=256, help="Embedding batch size")
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print("=== Loom: Open-Meteo Global Weather Ingestion ===\n")
    print(f"  Range: {args.start} -> {end.strftime('%Y-%m-%d')}")
    print(f"  Device: {args.device}")
    print(f"  DB: {args.db}\n")

    print("Loading embedding model...")
    embedder = Embedder(device=args.device)
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = OpenMeteoWeatherSource()

    print(f"Store: {args.db} ({store.count():,} existing events)")
    print(f"Fetching weather for 50 cities: {start.date()} to {end.date()}\n")

    t0 = time.time()
    raw_events = source.fetch_range(start, end)
    fetch_time = time.time() - t0
    print(f"\n  Fetched {len(raw_events):,} events in {fetch_time:.1f}s")

    if raw_events:
        print(f"  Embedding {len(raw_events):,} weather observations...")

        # Embed in sub-batches to manage memory (50 cities x 90 days = ~4500 per chunk)
        total_stored = 0
        for bs in range(0, len(raw_events), 2000):
            be = min(bs + 2000, len(raw_events))
            batch = raw_events[bs:be]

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
            total_stored += len(events)

            del texts, embeddings, events, batch
            print(f"    Stored {total_stored:,} / {len(raw_events):,}")

    elapsed = time.time() - t0
    print(f"\n=== Done ===")
    print(f"  New events: {len(raw_events):,}")
    print(f"  Total time: {elapsed:.1f}s")
    print(f"  Total events in DB: {store.count():,}")


if __name__ == "__main__":
    main()

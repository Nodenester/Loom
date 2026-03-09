"""Ingest global weather grid data into Loom.

5x5 degree spatial grid covering the planet (~1,944 points).
Weekly aggregated weather from Open-Meteo Archive API.

WARNING: This is a LARGE ingest. Full 11-year range produces ~1.1M events.
Consider ingesting in yearly chunks or using --start/--end to limit scope.

Usage:
    python scripts/55_ingest_weather_grid.py --start 2020-01-01
    python scripts/55_ingest_weather_grid.py --start 2015-01-01 --end 2026-01-01
    python scripts/55_ingest_weather_grid.py --start 2024-01-01 --device cuda:0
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
from loom.sources.weather_grid import WeatherGridSource, GRID_POINTS


def main():
    parser = argparse.ArgumentParser(
        description="Ingest global weather grid into Loom"
    )
    parser.add_argument(
        "--start", type=str, default="2015-01-01",
        help="Start date (default: 2015-01-01)"
    )
    parser.add_argument(
        "--end", type=str, default=None,
        help="End date (default: today)"
    )
    parser.add_argument(
        "--db", type=str, default="data/loom.db",
        help="Database path"
    )
    parser.add_argument(
        "--device", type=str, default="cuda:1",
        help="Torch device for embedding"
    )
    parser.add_argument(
        "--batch-size", type=int, default=256,
        help="Embedding batch size"
    )
    parser.add_argument(
        "--chunk-months", type=int, default=6,
        help="Process this many months at a time to manage memory (default: 6)"
    )
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print("=== Loom: Global Weather Grid Ingestion ===\n")
    print(f"  Grid: {len(GRID_POINTS):,} points (5 deg resolution)")
    print(f"  Range: {args.start} -> {end.strftime('%Y-%m-%d')}")
    print(f"  Device: {args.device}")
    print(f"  DB: {args.db}")
    print(f"  Chunk: {args.chunk_months} months at a time\n")

    print("Loading embedding model...")
    embedder = Embedder(device=args.device)
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = WeatherGridSource()

    print(f"Store: {args.db} ({store.count():,} existing events)")

    total_events = 0
    t0 = time.time()

    # Process in multi-month chunks to manage memory
    current = start
    chunk_num = 0
    while current < end:
        chunk_end = min(
            current + timedelta(days=args.chunk_months * 30),
            end,
        )
        chunk_num += 1
        print(f"\n--- Chunk {chunk_num}: {current.date()} to {chunk_end.date()} ---")

        chunk_t0 = time.time()
        raw_events = source.fetch_range(current, chunk_end)
        fetch_time = time.time() - chunk_t0
        print(f"  Fetched {len(raw_events):,} events in {fetch_time:.1f}s")

        if raw_events:
            print(f"  Embedding {len(raw_events):,} weather grid events...")
            stored_in_chunk = 0

            # Embed in sub-batches to manage GPU memory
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
                stored_in_chunk += len(events)
                total_events += len(events)

                del texts, embeddings, events, batch
                print(
                    f"    Stored {stored_in_chunk:,} / {len(raw_events):,} "
                    f"(total: {total_events:,})"
                )

            # Show sample events from this chunk
            print(f"\n  Sample events from chunk {chunk_num}:")
            for e in raw_events[:3]:
                preview = e.text[:130] + "..." if len(e.text) > 130 else e.text
                print(f"    [{e.timestamp.strftime('%Y-%m-%d')}] {preview}")

            del raw_events

        current = chunk_end

    elapsed = time.time() - t0
    print(f"\n=== Done ===")
    print(f"  New events: {total_events:,}")
    print(f"  Total events in DB: {store.count():,}")
    print(f"  Total time: {elapsed:.1f}s")
    print(f"  Rate: {total_events / max(elapsed, 1):.0f} events/sec")


if __name__ == "__main__":
    main()

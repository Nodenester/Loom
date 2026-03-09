"""Ingest Swedish parliamentary data from Riksdagen."""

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
from loom.sources.riksdagen_politics import RiksdagenSource


def main():
    parser = argparse.ArgumentParser(description="Ingest Riksdagen parliamentary data")
    parser.add_argument("--start", type=str, default="2015-01-01")
    parser.add_argument("--end", type=str, default=None)
    parser.add_argument("--db", type=str, default="data/loom.db")
    parser.add_argument("--device", type=str, default="cuda:1")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"Riksdagen: {args.start} → {end.strftime('%Y-%m-%d')}")
    print(f"  Device: {args.device}")

    embedder = Embedder(device=args.device)
    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = RiksdagenSource()

    total_new = 0
    t0 = time.time()

    # Process in 6-month chunks to avoid API timeouts
    current = start
    chunk_days = 180

    while current < end:
        chunk_end = min(current + timedelta(days=chunk_days), end)
        label = current.strftime("%Y-%m")

        try:
            raw_events = source.fetch_range(current, chunk_end)
        except Exception as e:
            print(f"  [{label}] ERROR: {e}")
            current = chunk_end
            continue

        if raw_events:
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

            total_new += len(raw_events)
            print(f"  [{label}] +{len(raw_events):>6}  (total: {total_new:,})")
        else:
            print(f"  [{label}]      0")

        current = chunk_end

    elapsed = time.time() - t0
    print(f"  Done — {total_new:,} events in {elapsed / 60:.1f} min")


if __name__ == "__main__":
    main()

"""Ingest Swedish weather data from SMHI."""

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
from loom.sources.smhi_weather import SMHISource


def main():
    parser = argparse.ArgumentParser(description="Ingest SMHI Swedish weather data")
    parser.add_argument("--start", type=str, default="2015-01-01")
    parser.add_argument("--end", type=str, default=None)
    parser.add_argument("--db", type=str, default="data/loom.db")
    parser.add_argument("--device", type=str, default="cuda:1")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"SMHI: {args.start} → {end.strftime('%Y-%m-%d')}")
    print(f"  Device: {args.device}")

    embedder = Embedder(device=args.device)
    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = SMHISource()

    t0 = time.time()
    raw_events = source.fetch_range(start, end)
    print(f"  Fetched {len(raw_events):,} events in {time.time() - t0:.1f}s")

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

    elapsed = time.time() - t0
    print(f"  Done — {len(raw_events):,} events in {elapsed:.1f}s")


if __name__ == "__main__":
    main()

"""Ingest CVE vulnerability data from NVD."""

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
from loom.sources.cve_vulnerabilities import CVESource


def main():
    parser = argparse.ArgumentParser(description="Ingest CVE vulnerabilities")
    parser.add_argument("--start", type=str, default="2015-01-01")
    parser.add_argument("--end", type=str, default=None)
    parser.add_argument("--db", type=str, default="data/loom.db")
    parser.add_argument("--device", type=str, default="cuda:1")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    print(f"CVE vulnerabilities: {args.start} -> {end.strftime('%Y-%m-%d')}")
    print(f"  Device: {args.device}")

    embedder = Embedder(device=args.device)
    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = CVESource()

    t0 = time.time()

    # Process in 3-month chunks to manage memory
    from datetime import timedelta
    current = start
    total = 0

    while current < end:
        chunk_end = min(current + timedelta(days=90), end)
        label = current.strftime("%Y-%m")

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
            total += len(raw_events)
            print(f"  [{label}] +{len(raw_events)} vulns (total: {total:,})")
        else:
            print(f"  [{label}] 0 vulns")

        current = chunk_end

    elapsed = time.time() - t0
    print(f"  Done — {total:,} vulnerabilities in {elapsed:.1f}s")


if __name__ == "__main__":
    main()

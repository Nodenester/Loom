"""Ingest global disease surveillance data into Loom.

Sources:
  - OWID COVID-19 data (daily->weekly, by country, 2020+)
  - WHO GHO API (annual: malaria, TB, HIV, cholera)

COVID data is ~300MB CSV download — first run takes a few minutes.
WHO GHO data is lightweight API calls.

Usage:
    python scripts/45_ingest_disease.py --start 2015-01-01
    python scripts/45_ingest_disease.py --start 2020-01-01 --covid-only
    python scripts/45_ingest_disease.py --start 2010-01-01 --who-only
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
from loom.sources.disease_outbreaks import DiseaseOutbreakSource


def main():
    parser = argparse.ArgumentParser(
        description="Ingest global disease data into Loom"
    )
    parser.add_argument("--start", type=str, default="2015-01-01", help="Start date")
    parser.add_argument("--end", type=str, default=None, help="End date (default: today)")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    parser.add_argument("--device", type=str, default="cuda:1", help="Embedding device")
    parser.add_argument("--batch-size", type=int, default=256, help="Embedding batch size")
    parser.add_argument(
        "--covid-only", action="store_true",
        help="Only fetch COVID-19 data (OWID)",
    )
    parser.add_argument(
        "--who-only", action="store_true",
        help="Only fetch WHO GHO endemic disease data",
    )
    args = parser.parse_args()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.utcnow()

    include_covid = not args.who_only
    include_who = not args.covid_only

    print("=== Loom: Global Disease Surveillance Ingestion ===\n")
    print(f"  Period: {args.start} -> {end.strftime('%Y-%m-%d')}")
    print(f"  Sources: {'COVID-19 (OWID)' if include_covid else ''}"
          f"{' + ' if include_covid and include_who else ''}"
          f"{'WHO GHO' if include_who else ''}")
    print(f"  Device: {args.device}")

    embedder = Embedder(device=args.device)
    store = LoomStore(db_path=args.db, dim=embedder.dim)
    source = DiseaseOutbreakSource(
        include_covid=include_covid,
        include_who=include_who,
    )

    print(f"  Store: {args.db} ({store.count():,} existing events)\n")

    t0 = time.time()

    # Fetch all disease data at once (COVID streams internally,
    # WHO GHO is lightweight)
    print("Fetching disease data...")
    raw_events = source.fetch_range(start, end)
    fetch_time = time.time() - t0
    print(f"  Fetched {len(raw_events):,} events in {fetch_time:.1f}s\n")

    if not raw_events:
        print("No events found. Done.")
        return

    # Embed and store in batches to manage memory
    total_new = 0
    batch_chunk = 2000  # Process 2000 events at a time

    for i in range(0, len(raw_events), batch_chunk):
        batch = raw_events[i:i + batch_chunk]
        label = f"batch {i // batch_chunk + 1}/{(len(raw_events) + batch_chunk - 1) // batch_chunk}"

        texts = [e.text for e in batch]
        embeddings = embedder.embed(texts, batch_size=args.batch_size)

        events = [
            Event(
                timestamp=batch[j].timestamp,
                source=batch[j].source,
                text=texts[j],
                embedding=embeddings[j],
            )
            for j in range(len(batch))
        ]
        store.add_batch(events)

        total_new += len(batch)
        print(f"  [{label}] +{len(batch):>5} events  (total: {total_new:,})")

    elapsed = time.time() - t0
    print(f"\n=== Done ===")
    print(f"  New events: {total_new:,}")
    print(f"  Total store: {store.count():,}")
    print(f"  Elapsed: {elapsed / 60:.1f} min")


if __name__ == "__main__":
    main()

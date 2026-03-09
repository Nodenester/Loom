"""Step 1: Pull historical news from Alpaca, embed, and store.

Usage:
    python scripts/01_ingest_alpaca.py --days 180

Fetches day-by-day to avoid pagination limits. Resumes from last stored event.
Requires ALPACA_API_KEY and ALPACA_SECRET_KEY in .env or environment.
"""

import argparse
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

from loom.embedder import Embedder
from loom.store import LoomStore, Event
from loom.sources.alpaca_news import AlpacaNewsSource


def main():
    parser = argparse.ArgumentParser(description="Ingest Alpaca news into Loom")
    parser.add_argument("--days", type=int, default=180, help="How many days back to fetch")
    parser.add_argument("--batch-size", type=int, default=256, help="Embedding batch size")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    args = parser.parse_args()

    load_dotenv()

    print("=== Loom: Alpaca News Ingestion ===\n")

    # Initialize components
    print("Loading embedding model...")
    embedder = Embedder(device="cuda:1")  # RTX 5060 Ti 16GB
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    print("Connecting to Alpaca...")
    source = AlpacaNewsSource()
    print("  Connected.\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    existing = store.count()
    print(f"Store: {args.db} ({existing} existing events)\n")

    # Determine date range
    t_min, t_max = store.time_range()
    end = datetime.utcnow()
    if t_max and existing > 0:
        start = datetime.strptime(t_max, "%Y-%m-%d %H:%M:%S") + timedelta(seconds=1)
        print(f"Resuming from {start} (already have {existing} events up to {t_max})\n")
    else:
        start = end - timedelta(days=args.days)

    # Fetch day-by-day to avoid pagination issues
    total_days = (end - start).days + 1
    print(f"Fetching {total_days} days of news: {start.date()} to {end.date()}\n")

    total_new = 0
    current_day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    if current_day < start:
        current_day = start  # don't go before resume point

    while current_day < end:
        day_end = min(current_day + timedelta(days=1), end)
        day_label = current_day.strftime("%Y-%m-%d")

        try:
            articles = source.fetch_range(start=current_day, end=day_end)
        except Exception as e:
            print(f"  [{day_label}] ERROR: {e}, skipping...")
            current_day = day_end
            time.sleep(1)
            continue

        if articles:
            texts = [a.text_for_embedding for a in articles]
            embeddings = embedder.embed(texts, batch_size=args.batch_size)

            events = [
                Event(
                    timestamp=articles[i].timestamp,
                    source=articles[i].source,
                    text=texts[i],
                    embedding=embeddings[i],
                )
                for i in range(len(articles))
            ]
            store.add_batch(events)
            total_new += len(articles)

            total = store.count()
            print(f"  [{day_label}] +{len(articles):>4} articles  (total: {total:,})")
        else:
            print(f"  [{day_label}]    0 articles  (weekend/holiday?)")

        current_day = day_end
        time.sleep(0.1)  # be nice to the API

    total = store.count()
    t_min, t_max = store.time_range()
    print(f"\n=== Done ===")
    print(f"  New articles ingested: {total_new:,}")
    print(f"  Total events in store: {total:,}")
    print(f"  Time range: {t_min} to {t_max}")


if __name__ == "__main__":
    main()

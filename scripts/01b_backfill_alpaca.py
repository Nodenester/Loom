"""Backfill: Fetch Alpaca news for dates BEFORE what's already in the DB.

Usage:
    python scripts/01b_backfill_alpaca.py --days 180
"""

import argparse
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

from loom.embedder import Embedder
from loom.store import LoomStore, Event
from loom.sources.alpaca_news import AlpacaNewsSource


def main():
    parser = argparse.ArgumentParser(description="Backfill Alpaca news before existing data")
    parser.add_argument("--days", type=int, default=3800, help="How many days back from earliest event (default ~10 years)")
    parser.add_argument("--batch-size", type=int, default=256, help="Embedding batch size")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    args = parser.parse_args()

    load_dotenv()

    print("=== Loom: Alpaca News Backfill ===\n")

    print("Loading embedding model...")
    embedder = Embedder(device="cuda:1")  # RTX 5060 Ti 16GB
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    print("Connecting to Alpaca...")
    source = AlpacaNewsSource()
    print("  Connected.\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    existing = store.count()
    t_min, t_max = store.time_range()
    print(f"Store: {args.db} ({existing} existing events)")
    print(f"  Current range: {t_min} to {t_max}\n")

    if not t_min:
        print("No data in store. Run 01_ingest_alpaca.py first.")
        return

    # Backfill from (earliest - days) to earliest
    earliest = datetime.strptime(t_min, "%Y-%m-%d %H:%M:%S")
    start = earliest - timedelta(days=args.days)
    end = earliest

    total_days = (end - start).days
    print(f"Backfilling {total_days} days: {start.date()} to {end.date()}\n")

    total_new = 0
    current_day = start.replace(hour=0, minute=0, second=0, microsecond=0)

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
            print(f"  [{day_label}]    0 articles")

        current_day = day_end
        time.sleep(0.1)

    total = store.count()
    t_min, t_max = store.time_range()
    print(f"\n=== Backfill Done ===")
    print(f"  New articles: {total_new:,}")
    print(f"  Total events: {total:,}")
    print(f"  Time range: {t_min} to {t_max}")


if __name__ == "__main__":
    main()

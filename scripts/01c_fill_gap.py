"""Fill a specific date range gap in the Loom database.

Usage:
    python scripts/01c_fill_gap.py --start 2022-10-01 --end 2025-01-01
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
    parser = argparse.ArgumentParser(description="Fill a date range gap in Loom")
    parser.add_argument("--start", type=str, required=True, help="Start date YYYY-MM-DD")
    parser.add_argument("--end", type=str, required=True, help="End date YYYY-MM-DD")
    parser.add_argument("--batch-size", type=int, default=128, help="Embedding batch size")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    args = parser.parse_args()

    load_dotenv()

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d")

    print(f"=== Loom: Gap Fill {args.start} to {args.end} ===\n")

    print("Loading embedding model...")
    embedder = Embedder(device="cuda:1")
    print(f"  Model loaded. Embedding dim: {embedder.dim}\n")

    print("Connecting to Alpaca...")
    source = AlpacaNewsSource()
    print("  Connected.\n")

    store = LoomStore(db_path=args.db, dim=embedder.dim)
    print(f"Store: {store.count():,} existing events\n")

    total_days = (end - start).days
    print(f"Filling {total_days} days: {start.date()} to {end.date()}\n")

    total_new = 0
    current_day = start

    while current_day < end:
        day_end = current_day + timedelta(days=1)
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
    print(f"\n=== Gap Fill Done ===")
    print(f"  New articles: {total_new:,}")
    print(f"  Total events: {total:,}")
    print(f"  Time range: {t_min} to {t_max}")


if __name__ == "__main__":
    main()

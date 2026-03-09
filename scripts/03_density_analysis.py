"""Step 3: Compute density fields over time and find what's moving.

Usage:
    python scripts/03_density_analysis.py
"""

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np

from loom.store import LoomStore
from loom.density import DensityTracker


def main():
    store = LoomStore(db_path="data/loom.db")
    total = store.count()
    t_min, t_max = store.time_range()

    print(f"Store: {total} events from {t_min} to {t_max}")

    if total < 500:
        print("Need more data. Run 01_ingest_alpaca.py first.")
        return

    # Fit regions
    n_regions = min(200, total // 10)  # scale regions to data size
    tracker = DensityTracker(store, n_regions=n_regions)
    tracker.fit_regions(sample_size=min(50000, total))

    # Compute day states
    start = datetime.strptime(t_min, "%Y-%m-%d %H:%M:%S")
    end = datetime.strptime(t_max, "%Y-%m-%d %H:%M:%S")

    print(f"\nComputing daily density states...")
    states = tracker.compute_timeline(start, end)
    active_states = [s for s in states if s.n_events > 0]
    print(f"  {len(active_states)} days with data out of {len(states)} total days")

    if len(active_states) < 14:
        print("Need at least 14 days of data for flow analysis.")
        return

    # Compute flow
    print(f"\nComputing density flow...")
    velocity = tracker.compute_flow(active_states, window=7)

    # Find hot regions (growing fastest)
    hot = tracker.get_hot_regions(velocity, top_k=10)
    cold = tracker.get_hot_regions(-velocity, top_k=5)  # shrinking fastest

    print(f"\n{'='*60}")
    print(f"TOP 10 GROWING REGIONS (gaining density)")
    print(f"{'='*60}")

    for i, region in enumerate(hot):
        texts = tracker.describe_region(region["region_id"], store, n_samples=5)
        print(f"\n#{i+1} Region {region['region_id']} (velocity: +{region['velocity']:.2f})")
        print(f"  Sample texts:")
        for t in texts[:3]:
            print(f"    - {t[:120]}")

    print(f"\n{'='*60}")
    print(f"TOP 5 SHRINKING REGIONS (losing density)")
    print(f"{'='*60}")

    for i, region in enumerate(cold):
        texts = tracker.describe_region(region["region_id"], store, n_samples=5)
        print(f"\n#{i+1} Region {region['region_id']} (velocity: {region['velocity']:.2f})")
        print(f"  Sample texts:")
        for t in texts[:3]:
            print(f"    - {t[:120]}")

    # Save states for later use
    print(f"\nSaving day states...")
    histograms = np.array([s.histogram for s in active_states])
    dates = [s.date.strftime("%Y-%m-%d") for s in active_states]

    np.savez(
        "data/day_states.npz",
        histograms=histograms,
        dates=dates,
        centroids=tracker.kmeans.cluster_centers_,
    )
    print(f"  Saved {len(active_states)} day states to data/day_states.npz")
    print(f"  Shape: {histograms.shape} (days × regions)")
    print(f"\nReady for prediction model training (script 04).")


if __name__ == "__main__":
    main()

"""Density field tracking — watch how information flows through embedding space over time.

No labels. No clusters. Just density and flow.
"""

import numpy as np
from sklearn.cluster import KMeans
from datetime import datetime, timedelta
from typing import Optional
from dataclasses import dataclass

from .store import LoomStore


@dataclass
class DayState:
    """Compressed state of the world for one day.

    A histogram over K regions of embedding space.
    Each bin = how much information appeared in that region that day.
    """
    date: datetime
    histogram: np.ndarray       # shape: (K,) — density per region
    centroids: np.ndarray       # shape: (K, dim) — where each region is
    n_events: int               # total events that day


class DensityTracker:
    """Track the density field over time.

    1. Quantize embedding space into K regions (KMeans on all data)
    2. For each day, count how many events fell in each region → histogram
    3. Sequence of histograms = how the density field evolves
    """

    def __init__(self, store: LoomStore, n_regions: int = 500):
        self.store = store
        self.n_regions = n_regions
        self.kmeans: Optional[KMeans] = None
        self.region_labels: Optional[list[str]] = None

    def fit_regions(self, sample_size: int = 50000):
        """Learn the regions of embedding space from all stored data.

        This defines the 'grid' we measure density over.
        Run once after initial data load, refit periodically as data grows.
        """
        # Sample embeddings from the full time range
        rows = self.store.conn.execute(
            "SELECT embedding FROM events ORDER BY RANDOM() LIMIT ?",
            (sample_size,),
        ).fetchall()

        if len(rows) < self.n_regions:
            raise ValueError(
                f"Need at least {self.n_regions} events to fit regions, "
                f"got {len(rows)}. Ingest more data first."
            )

        embeddings = np.array(
            [np.frombuffer(row[0], dtype=np.float32) for row in rows]
        )

        print(f"Fitting {self.n_regions} regions on {len(embeddings)} embeddings...")
        self.kmeans = KMeans(n_clusters=self.n_regions, random_state=42, n_init=3)
        self.kmeans.fit(embeddings)
        print("Done.")

    def compute_day_state(self, date: datetime) -> DayState:
        """Compress one day into a histogram over regions."""
        if self.kmeans is None:
            raise RuntimeError("Call fit_regions() first.")

        start = datetime(date.year, date.month, date.day)
        end = start + timedelta(days=1)

        embeddings, metadata = self.store.get_embeddings_in_range(start, end)

        histogram = np.zeros(self.n_regions)
        if len(embeddings) > 0:
            assignments = self.kmeans.predict(embeddings)
            for a in assignments:
                histogram[a] += 1

        return DayState(
            date=start,
            histogram=histogram,
            centroids=self.kmeans.cluster_centers_,
            n_events=len(embeddings),
        )

    def compute_timeline(
        self, start: datetime, end: datetime
    ) -> list[DayState]:
        """Compute day states for a range of dates."""
        states = []
        current = datetime(start.year, start.month, start.day)
        end_day = datetime(end.year, end.month, end.day)

        while current <= end_day:
            state = self.compute_day_state(current)
            states.append(state)
            current += timedelta(days=1)

        return states

    def compute_flow(
        self, states: list[DayState], window: int = 7
    ) -> np.ndarray:
        """Compute how density flows between time windows.

        Returns velocity: shape (n_regions,) — positive = growing, negative = shrinking.
        Uses smoothed differences over a rolling window.
        """
        if len(states) < window * 2:
            raise ValueError(f"Need at least {window * 2} day states for flow computation.")

        histograms = np.array([s.histogram for s in states])

        # Smooth with rolling average
        smoothed = np.array([
            histograms[max(0, i - window):i + 1].mean(axis=0)
            for i in range(len(histograms))
        ])

        # Velocity = recent average - previous average
        recent = smoothed[-window:].mean(axis=0)
        previous = smoothed[-window * 2:-window].mean(axis=0)
        velocity = recent - previous

        return velocity

    def get_hot_regions(self, velocity: np.ndarray, top_k: int = 10) -> list[dict]:
        """Find regions with the most momentum (growing fastest)."""
        if self.kmeans is None:
            raise RuntimeError("Call fit_regions() first.")

        top_indices = np.argsort(velocity)[::-1][:top_k]

        results = []
        for idx in top_indices:
            # Get sample texts from this region to understand what it is
            centroid = self.kmeans.cluster_centers_[idx]
            results.append({
                "region_id": int(idx),
                "velocity": float(velocity[idx]),
                "centroid": centroid,
            })
        return results

    def describe_region(self, region_id: int, store: LoomStore, n_samples: int = 10) -> list[str]:
        """Get sample texts from a region to understand what it represents."""
        if self.kmeans is None:
            raise RuntimeError("Call fit_regions() first.")

        centroid = self.kmeans.cluster_centers_[region_id]
        results = store.nearest(centroid, top_k=n_samples)
        return [r.event.text for r in results]

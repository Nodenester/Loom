"""Step 2b: Time-sliced 3D visualization with density blobs.

Memory-efficient approach:
  1. Fit UMAP on 30K random subsample (90 MB)
  2. Transform ALL points in 50K chunks (never holds full embeddings)
  3. Cache pre-computed 3D coords to disk
  4. Build interactive HTML with monthly slider + density isosurfaces

Won't crash your PC: each frame renders max 5K scatter points + lightweight density mesh.

Usage:
    python scripts/02b_timeslice_viz.py
    python scripts/02b_timeslice_viz.py --force   # recompute UMAP coords
"""

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np
import plotly.graph_objects as go
from scipy.ndimage import gaussian_filter
from tqdm import tqdm
from umap import UMAP

from loom.store import LoomStore

# --- Config ---
DB_PATH = "data/loom.db"
CACHE_FILE = "data/umap_coords.npz"
OUTPUT_FILE = "data/loom_timeslice.html"

UMAP_FIT_SAMPLES = 30_000      # points for UMAP fitting
TRANSFORM_CHUNK = 50_000       # batch size for UMAP transform
MAX_POINTS_PER_FRAME = 5_000   # scatter points per month
DENSITY_GRID = 20              # 20x20x20 density grid


def precompute_coords():
    """Fit UMAP on subsample, transform all points in chunks, cache to disk."""
    store = LoomStore(db_path=DB_PATH)
    total = store.count()
    print(f"Total events in DB: {total:,}")

    # Step 1: Get total count and random sample indices for UMAP fit
    n_fit = min(UMAP_FIT_SAMPLES, total)
    rng = np.random.RandomState(42)
    fit_row_ids = sorted(rng.choice(total, n_fit, replace=False))

    # Step 2: Load the subsample embeddings for UMAP fitting
    print(f"\nLoading {n_fit:,} random embeddings for UMAP fit...")
    fit_embeddings = np.empty((n_fit, 768), dtype=np.float32)

    # Use rowid-based random access
    for i, rid in enumerate(tqdm(fit_row_ids, desc="  Loading fit sample")):
        row = store.conn.execute(
            "SELECT embedding FROM events WHERE rowid = ?", (int(rid) + 1,)
        ).fetchone()
        if row:
            fit_embeddings[i] = np.frombuffer(row[0], dtype=np.float32)

    print(f"  Loaded {n_fit:,} embeddings ({fit_embeddings.nbytes / 1e6:.0f} MB)")

    # Step 3: Fit UMAP
    print(f"\nFitting UMAP (3D) on {n_fit:,} points...")
    reducer = UMAP(n_components=3, n_neighbors=30, min_dist=0.1, random_state=42)
    reducer.fit(fit_embeddings)
    del fit_embeddings
    print("  UMAP fit done.")

    # Step 4: Transform ALL embeddings in chunks
    print(f"\nTransforming all {total:,} embeddings in chunks of {TRANSFORM_CHUNK:,}...")
    all_coords = np.empty((total, 3), dtype=np.float32)
    all_timestamps = []

    offset = 0
    pbar = tqdm(total=total, desc="  Transforming")
    while offset < total:
        rows = store.conn.execute(
            "SELECT timestamp, embedding FROM events ORDER BY rowid LIMIT ? OFFSET ?",
            (TRANSFORM_CHUNK, offset),
        ).fetchall()

        if not rows:
            break

        chunk_ts = [r[0] for r in rows]
        chunk_emb = np.array(
            [np.frombuffer(r[1], dtype=np.float32) for r in rows],
            dtype=np.float32,
        )

        chunk_coords = reducer.transform(chunk_emb)
        n = len(rows)
        all_coords[offset : offset + n] = chunk_coords
        all_timestamps.extend(chunk_ts)

        del chunk_emb, chunk_coords
        offset += n
        pbar.update(n)

    pbar.close()
    actual = len(all_timestamps)
    all_coords = all_coords[:actual]

    # Step 5: Save cache
    print(f"\nSaving {actual:,} coords to {CACHE_FILE}...")
    np.savez_compressed(
        CACHE_FILE,
        coords=all_coords,
        timestamps=np.array(all_timestamps, dtype=object),
    )
    size_mb = os.path.getsize(CACHE_FILE) / 1e6
    print(f"  Saved ({size_mb:.1f} MB)")

    return all_coords, all_timestamps


def build_visualization(coords_3d, timestamps):
    """Build interactive monthly time-sliced HTML with density blobs."""
    print(f"\nBuilding visualization for {len(coords_3d):,} points...")

    # Parse timestamps to (year, month)
    dates = []
    for t in timestamps:
        try:
            d = datetime.strptime(t[:19], "%Y-%m-%d %H:%M:%S")
        except Exception:
            d = datetime(2020, 1, 1)
        dates.append(d)

    # Group indices by month
    months = {}
    for i, d in enumerate(dates):
        key = (d.year, d.month)
        months.setdefault(key, []).append(i)

    sorted_months = sorted(months.keys())
    print(f"  {len(sorted_months)} months of data")

    # Global coordinate bounds (fixed axes across all frames)
    pad = 0.5
    x_min, x_max = coords_3d[:, 0].min() - pad, coords_3d[:, 0].max() + pad
    y_min, y_max = coords_3d[:, 1].min() - pad, coords_3d[:, 1].max() + pad
    z_min, z_max = coords_3d[:, 2].min() - pad, coords_3d[:, 2].max() + pad

    rng = np.random.RandomState(42)
    frames = []
    slider_steps = []

    for ym in tqdm(sorted_months, desc="  Building frames"):
        indices = months[ym]
        label = f"{ym[0]}-{ym[1]:02d}"
        n_events = len(indices)

        # Subsample if too many
        if n_events > MAX_POINTS_PER_FRAME:
            indices = list(rng.choice(indices, MAX_POINTS_PER_FRAME, replace=False))

        pts = coords_3d[indices]

        # --- Scatter trace ---
        scatter = go.Scatter3d(
            x=pts[:, 0],
            y=pts[:, 1],
            z=pts[:, 2],
            mode="markers",
            marker=dict(size=1.5, color="rgba(80,180,255,0.4)"),
            name="Events",
            hoverinfo="skip",
        )

        # --- Density isosurface ---
        frame_data = [scatter]

        if len(pts) >= 50:
            gs = DENSITY_GRID
            density, edges = np.histogramdd(
                pts,
                bins=gs,
                range=[(x_min, x_max), (y_min, y_max), (z_min, z_max)],
            )
            density = gaussian_filter(density, sigma=1.2)

            if density.max() > 0:
                density = density / density.max()

                cx = (edges[0][:-1] + edges[0][1:]) / 2
                cy = (edges[1][:-1] + edges[1][1:]) / 2
                cz = (edges[2][:-1] + edges[2][1:]) / 2
                X, Y, Z = np.meshgrid(cx, cy, cz, indexing="ij")

                iso = go.Isosurface(
                    x=X.flatten(),
                    y=Y.flatten(),
                    z=Z.flatten(),
                    value=density.flatten(),
                    isomin=0.15,
                    isomax=0.9,
                    surface_count=3,
                    colorscale="Inferno",
                    opacity=0.25,
                    showscale=False,
                    name="Density",
                    caps=dict(x_show=False, y_show=False, z_show=False),
                )
                frame_data.append(iso)

        frame = go.Frame(data=frame_data, name=label)
        frames.append(frame)

        slider_steps.append(
            dict(
                args=[[label], dict(mode="immediate", frame=dict(redraw=True))],
                label=label,
                method="animate",
            )
        )

    if not frames:
        print("  No frames to build!")
        return

    # Annotation with event count per month
    fig = go.Figure(
        data=frames[0].data,
        frames=frames,
        layout=go.Layout(
            title=dict(
                text=f"Loom: {len(coords_3d):,} events | Monthly time slices with density blobs",
                font=dict(size=16),
            ),
            scene=dict(
                xaxis=dict(title="UMAP 1", range=[x_min, x_max]),
                yaxis=dict(title="UMAP 2", range=[y_min, y_max]),
                zaxis=dict(title="UMAP 3", range=[z_min, z_max]),
                bgcolor="rgb(10,10,25)",
            ),
            paper_bgcolor="rgb(15,15,30)",
            font=dict(color="white"),
            sliders=[
                dict(
                    active=0,
                    steps=slider_steps,
                    currentvalue=dict(prefix="Month: ", font=dict(size=14)),
                    len=0.9,
                    x=0.05,
                    font=dict(size=10),
                )
            ],
            updatemenus=[
                dict(
                    type="buttons",
                    showactive=False,
                    y=0,
                    x=0.05,
                    xanchor="right",
                    buttons=[
                        dict(
                            label="▶ Play",
                            method="animate",
                            args=[
                                None,
                                dict(
                                    frame=dict(duration=400, redraw=True),
                                    fromcurrent=True,
                                    transition=dict(duration=100),
                                ),
                            ],
                        ),
                        dict(
                            label="⏸ Pause",
                            method="animate",
                            args=[
                                [None],
                                dict(
                                    frame=dict(duration=0, redraw=False),
                                    mode="immediate",
                                ),
                            ],
                        ),
                    ],
                )
            ],
            width=1400,
            height=900,
        ),
    )

    fig.write_html(OUTPUT_FILE)
    size_mb = os.path.getsize(OUTPUT_FILE) / 1e6
    print(f"\nSaved time-sliced visualization to {OUTPUT_FILE} ({size_mb:.1f} MB)")
    print("Open it in your browser — use the slider to scrub through months!")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="Recompute UMAP coords")
    args = parser.parse_args()

    if not args.force and os.path.exists(CACHE_FILE):
        print(f"Loading cached coords from {CACHE_FILE}...")
        data = np.load(CACHE_FILE, allow_pickle=True)
        coords_3d = data["coords"]
        timestamps = list(data["timestamps"])
        print(f"  Loaded {len(coords_3d):,} cached points")
    else:
        coords_3d, timestamps = precompute_coords()

    build_visualization(coords_3d, timestamps)


if __name__ == "__main__":
    main()

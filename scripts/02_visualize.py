"""Step 2: Visualize the embedding space over time.

Reduces embeddings to 3D with UMAP, creates an interactive Plotly animation
where you can scrub through time and watch threads form.

Usage:
    python scripts/02_visualize.py
"""

import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np
import plotly.graph_objects as go
from umap import UMAP
from tqdm import tqdm

from loom.store import LoomStore


def main():
    store = LoomStore(db_path="data/loom.db")
    total = store.count()
    t_min, t_max = store.time_range()

    print(f"Store has {total} events from {t_min} to {t_max}")

    if total == 0:
        print("No data! Run 01_ingest_alpaca.py first.")
        return

    # Load all embeddings
    print("Loading all embeddings...")
    rows = store.conn.execute(
        "SELECT timestamp, source, text, embedding FROM events ORDER BY timestamp"
    ).fetchall()

    timestamps = [r[0] for r in rows]
    sources = [r[1] for r in rows]
    texts = [r[2][:100] for r in rows]  # truncate for hover
    embeddings = np.array([np.frombuffer(r[3], dtype=np.float32) for r in rows])

    print(f"Loaded {len(embeddings)} embeddings.")

    # Parse dates for coloring
    dates = [datetime.strptime(t, "%Y-%m-%d %H:%M:%S") for t in timestamps]
    days_from_start = [(d - dates[0]).total_seconds() / 86400 for d in dates]

    # Subsample if too many points (UMAP is slow on >50K)
    max_points = 50000
    if len(embeddings) > max_points:
        print(f"  Subsampling from {len(embeddings)} to {max_points} for UMAP...")
        indices = np.random.RandomState(42).choice(len(embeddings), max_points, replace=False)
        indices.sort()
        embeddings = embeddings[indices]
        timestamps = [timestamps[i] for i in indices]
        sources = [sources[i] for i in indices]
        texts = [texts[i] for i in indices]
        dates = [dates[i] for i in indices]
        days_from_start = [days_from_start[i] for i in indices]

    print(f"Running UMAP on {len(embeddings)} points...")
    # UMAP reduce to 3D
    reducer = UMAP(n_components=3, n_neighbors=30, min_dist=0.1, random_state=42)
    coords_3d = reducer.fit_transform(embeddings)

    print("UMAP done. Building visualization...")

    # Static 3D scatter — color by time
    fig = go.Figure(data=[
        go.Scatter3d(
            x=coords_3d[:, 0],
            y=coords_3d[:, 1],
            z=coords_3d[:, 2],
            mode="markers",
            marker=dict(
                size=2,
                color=days_from_start,
                colorscale="Turbo",
                colorbar=dict(title="Days"),
                opacity=0.6,
            ),
            text=[f"{t}<br>{txt}" for t, txt in zip(timestamps, texts)],
            hoverinfo="text",
        )
    ])

    fig.update_layout(
        title=f"Loom: {total} events in embedding space (color = time)",
        scene=dict(
            xaxis_title="UMAP 1",
            yaxis_title="UMAP 2",
            zaxis_title="UMAP 3",
        ),
        width=1200,
        height=800,
    )

    output_path = "data/loom_3d.html"
    fig.write_html(output_path)
    print(f"\nSaved interactive 3D visualization to {output_path}")
    print("Open it in your browser to explore!")

    # Also create a time-slider version
    print("\nBuilding time-slider animation...")
    create_time_animation(coords_3d, dates, texts, sources)


def create_time_animation(coords_3d, dates, texts, sources):
    """Create a version with a time slider showing weekly snapshots."""

    min_date = min(dates)
    max_date = max(dates)

    # Group by week
    week_size = timedelta(days=7)
    frames = []
    slider_steps = []
    current = min_date

    # Accumulate points over time (each frame shows all data UP TO that week)
    while current <= max_date:
        week_end = current + week_size
        mask = [d < week_end for d in dates]
        indices = [i for i, m in enumerate(mask) if m]

        if indices:
            # Color recent week differently — use RGBA for per-point opacity
            recent_mask = [current <= dates[i] < week_end for i in indices]
            colors = ["rgba(255,50,50,0.9)" if r else "rgba(100,100,200,0.2)" for r in recent_mask]

            frame = go.Frame(
                data=[go.Scatter3d(
                    x=coords_3d[indices, 0],
                    y=coords_3d[indices, 1],
                    z=coords_3d[indices, 2],
                    mode="markers",
                    marker=dict(
                        size=[4 if r else 2 for r in recent_mask],
                        color=colors,
                    ),
                    text=[f"{dates[i].date()}<br>{texts[i]}" for i in indices],
                    hoverinfo="text",
                )],
                name=str(current.date()),
            )
            frames.append(frame)
            slider_steps.append(dict(
                args=[[str(current.date())], dict(mode="immediate", frame=dict(redraw=True))],
                label=str(current.date()),
                method="animate",
            ))

        current = week_end

    if not frames:
        return

    fig = go.Figure(
        data=frames[0].data,
        frames=frames,
        layout=go.Layout(
            title="Loom: Embedding space over time (red = current week)",
            scene=dict(
                xaxis_title="UMAP 1",
                yaxis_title="UMAP 2",
                zaxis_title="UMAP 3",
            ),
            sliders=[dict(
                active=0,
                steps=slider_steps,
                currentvalue=dict(prefix="Week of: "),
            )],
            width=1200,
            height=800,
        ),
    )

    output_path = "data/loom_timeline.html"
    fig.write_html(output_path)
    print(f"Saved timeline animation to {output_path}")


if __name__ == "__main__":
    main()

"""Step 3b: Density flow analysis + interactive streamgraph visualization.

Memory-efficient pipeline for 2M+ events:
  1. Fit MiniBatchKMeans (200 regions) on 50K random embeddings
  2. Stream ALL events in 50K chunks -> monthly density histogram matrix
  3. Auto-label regions via TF-IDF keyword extraction
  4. Build interactive streamgraph HTML with labeled topic rivers

Usage:
    python scripts/03b_flow_viz.py
    python scripts/03b_flow_viz.py --force   # recompute from scratch
"""

import argparse
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from sklearn.cluster import MiniBatchKMeans
from tqdm import tqdm

from loom.store import LoomStore

# --- Config ---
DB_PATH = "data/loom.db"
CACHE_FILE = "data/density_flow.npz"
OUTPUT_FILE = "data/loom_flow.html"

N_REGIONS = 200           # KMeans clusters (embedding space regions)
FIT_SAMPLES = 50_000      # embeddings for KMeans fitting
CHUNK_SIZE = 50_000       # streaming batch size
TOP_STREAMS = 25          # rivers in the streamgraph
LABEL_SAMPLES = 50_000    # texts for auto-labeling

# Stopwords for region labeling
STOPWORDS = set("""
the a an is was were be been being have has had do does did will would shall
should may might can could of in to for on with at by from as into through
during before after above below between under and but or nor not no so yet
both either neither each every all any few more most other some such than too
very this that these those it its they them their theirs he she his her we our
you your who which what when where how why am are i my me us him said says
about also just over out up down one two three four five new per according
report its there here than more less much many well still even back now get got
make made like would could first last since been only other than these those
early late high low long short big small great good better best part way
""".split())

# Extra finance/news stopwords
STOPWORDS |= set("""
company companies stock stocks shares share year years quarter quarters
billion million trillion percent reuters bloomberg associated press inc corp
ltd group holdings financial analyst analysts investors investor firm firms
chief executive officer president chairman director manager ceo cfo coo
market markets trading trade traded trader price prices growth revenue
earnings profit profits loss losses business businesses industry sector
""".split())


def compute_density_flow(store):
    """Fit KMeans, stream all events, build monthly histograms, auto-label."""
    total = store.count()
    t_min, t_max = store.time_range()
    print(f"Store: {total:,} events  |  {t_min} -> {t_max}\n")

    # =========================================================
    # Phase 1: Fit MiniBatchKMeans on random sample
    # =========================================================
    print(f"[Phase 1/3] Fitting MiniBatchKMeans ({N_REGIONS} regions) on {FIT_SAMPLES:,} embeddings...")
    rows = store.conn.execute(
        "SELECT embedding FROM events ORDER BY RANDOM() LIMIT ?",
        (FIT_SAMPLES,),
    ).fetchall()

    fit_emb = np.array(
        [np.frombuffer(r[0], dtype=np.float32) for r in rows],
        dtype=np.float32,
    )
    del rows
    print(f"  Sample loaded: {fit_emb.nbytes / 1e6:.0f} MB")

    kmeans = MiniBatchKMeans(
        n_clusters=N_REGIONS, random_state=42, batch_size=2048, n_init=3
    )
    kmeans.fit(fit_emb)
    del fit_emb
    print(f"  Done. Inertia: {kmeans.inertia_:.0f}\n")

    # =========================================================
    # Phase 2: Stream all events -> monthly histograms
    # =========================================================
    print(f"[Phase 2/3] Streaming {total:,} events -> monthly histograms...")
    monthly_hist = defaultdict(lambda: np.zeros(N_REGIONS, dtype=np.int32))

    offset = 0
    pbar = tqdm(total=total, desc="  Assigning clusters", unit="evt", unit_scale=True)
    while offset < total:
        rows = store.conn.execute(
            "SELECT timestamp, embedding FROM events ORDER BY rowid LIMIT ? OFFSET ?",
            (CHUNK_SIZE, offset),
        ).fetchall()

        if not rows:
            break

        timestamps = [r[0] for r in rows]
        embeddings = np.array(
            [np.frombuffer(r[1], dtype=np.float32) for r in rows],
            dtype=np.float32,
        )

        labels = kmeans.predict(embeddings)

        # Vectorized monthly accumulation (fast: loops over unique months, not events)
        month_keys = np.array([ts[:7] for ts in timestamps])  # "YYYY-MM"
        for m in np.unique(month_keys):
            mask = month_keys == m
            chunk_labels = labels[mask]
            counts = np.bincount(chunk_labels, minlength=N_REGIONS).astype(np.int32)
            monthly_hist[m] += counts

        del embeddings, labels, timestamps
        offset += len(rows)
        pbar.update(len(rows))
    pbar.close()

    sorted_months = sorted(monthly_hist.keys())
    hist_matrix = np.array([monthly_hist[m] for m in sorted_months], dtype=np.int32)
    del monthly_hist
    print(f"  Result: {len(sorted_months)} months x {N_REGIONS} regions\n")

    # =========================================================
    # Phase 3: Auto-label regions via TF-IDF
    # =========================================================
    print(f"[Phase 3/3] Auto-labeling {N_REGIONS} regions from {LABEL_SAMPLES:,} sample texts...")
    rows = store.conn.execute(
        "SELECT substr(text, 1, 300), embedding FROM events ORDER BY RANDOM() LIMIT ?",
        (LABEL_SAMPLES,),
    ).fetchall()

    sample_texts = [r[0] for r in rows]
    sample_embs = np.array(
        [np.frombuffer(r[1], dtype=np.float32) for r in rows],
        dtype=np.float32,
    )
    del rows

    sample_labels = kmeans.predict(sample_embs)
    del sample_embs

    # Group texts by cluster
    cluster_texts = defaultdict(list)
    for text, label in zip(sample_texts, sample_labels):
        cluster_texts[int(label)].append(text)
    del sample_texts, sample_labels

    # Compute document frequency (how many clusters contain each word)
    doc_freq = Counter()
    cluster_word_freq = {}

    for cid, ctexts in cluster_texts.items():
        words_in_cluster = set()
        wf = Counter()
        for text in ctexts:
            words = set(re.findall(r'[a-z]{3,}', text.lower())) - STOPWORDS
            words_in_cluster |= words
            wf.update(words)
        cluster_word_freq[cid] = wf
        doc_freq.update(words_in_cluster)

    n_clusters_with_text = max(len(cluster_texts), 1)
    region_labels = {}

    for cid in range(N_REGIONS):
        wf = cluster_word_freq.get(cid, Counter())
        if not wf:
            region_labels[cid] = f"Region {cid}"
            continue

        total_w = sum(wf.values())
        scores = {}
        for word, count in wf.items():
            tf = count / total_w
            idf = np.log(n_clusters_with_text / (doc_freq.get(word, 0) + 1))
            scores[word] = tf * idf

        top = sorted(scores, key=scores.get, reverse=True)[:3]
        region_labels[cid] = " / ".join(top)

    del cluster_texts, cluster_word_freq, doc_freq

    # Show top 10 most active regions
    total_per_region = hist_matrix.sum(axis=0)
    top_ids = np.argsort(total_per_region)[::-1][:10]
    print(f"\n  Top 10 regions by total events:")
    for rid in top_ids:
        print(f"    Region {rid:>3} ({total_per_region[rid]:>7,} events): {region_labels[rid]}")

    return hist_matrix, sorted_months, kmeans.cluster_centers_, region_labels


def build_flow_html(hist_matrix, months, region_labels):
    """Build interactive dual-panel streamgraph: composition % + absolute volume."""
    print(f"\n{'='*60}")
    print(f"Building streamgraph visualization...")
    print(f"{'='*60}")

    n_months, n_regions = hist_matrix.shape
    month_labels = list(months)
    total_events = int(hist_matrix.sum())

    # Select top N regions by total activity
    total_per_region = hist_matrix.sum(axis=0)
    top_ids = list(np.argsort(total_per_region)[::-1][:TOP_STREAMS])

    # Order: biggest at bottom for stable base
    top_ids_ordered = sorted(top_ids, key=lambda r: total_per_region[r], reverse=True)

    # Smooth with 3-month rolling average for cleaner rivers
    def smooth(arr, window=3):
        result = np.copy(arr).astype(np.float64)
        for t in range(len(arr)):
            t_start = max(0, t - window // 2)
            t_end = min(len(arr), t + window // 2 + 1)
            result[t] = arr[t_start:t_end].mean()
        return result

    # Compute percentage data (each month normalised across top regions only)
    top_data = hist_matrix[:, top_ids_ordered].astype(np.float64)
    top_totals = top_data.sum(axis=1, keepdims=True)
    top_totals[top_totals == 0] = 1
    pct_data = (top_data / top_totals) * 100

    # Color palette - vivid on dark background
    palette = [
        '#FF6B6B', '#4ECDC4', '#45B7D1', '#FFA07A', '#98D8C8',
        '#F7DC6F', '#BB8FCE', '#85C1E9', '#F1948A', '#82E0AA',
        '#F8C471', '#AED6F1', '#D7BDE2', '#A3E4D7', '#FAD7A0',
        '#E74C3C', '#3498DB', '#2ECC71', '#F39C12', '#9B59B6',
        '#1ABC9C', '#E67E22', '#34495E', '#16A085', '#D35400',
    ]

    fig = make_subplots(
        rows=2, cols=1,
        row_heights=[0.55, 0.45],
        vertical_spacing=0.08,
        subplot_titles=[
            "Topic Composition (% share among top 25 regions — watch the colors shift!)",
            "Absolute Volume (events/month — total news flow over time)",
        ],
    )

    # --- Panel 1: Percentage stacked area (composition shifts) ---
    for i, rid in enumerate(top_ids_ordered):
        label = region_labels.get(rid, f"Region {rid}")
        color = palette[i % len(palette)]
        r_v, g_v, b_v = int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)

        y_pct = smooth(pct_data[:, i])

        fig.add_trace(go.Scatter(
            x=month_labels,
            y=y_pct,
            stackgroup='pct',
            name=label,
            line=dict(width=0.3, color=f"rgba({r_v},{g_v},{b_v},0.9)"),
            fillcolor=f"rgba({r_v},{g_v},{b_v},0.75)",
            hovertemplate=f"<b>{label}</b><br>Share: %{{y:.1f}}%<extra></extra>",
            legendgroup=label,
        ), row=1, col=1)

    # --- Panel 2: Absolute counts (just top 25, no "Other" blob) ---
    for i, rid in enumerate(top_ids_ordered):
        label = region_labels.get(rid, f"Region {rid}")
        color = palette[i % len(palette)]
        r_v, g_v, b_v = int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)

        y_abs = smooth(hist_matrix[:, rid])

        fig.add_trace(go.Scatter(
            x=month_labels,
            y=y_abs,
            stackgroup='abs',
            name=label,
            line=dict(width=0.3, color=f"rgba({r_v},{g_v},{b_v},0.9)"),
            fillcolor=f"rgba({r_v},{g_v},{b_v},0.75)",
            hovertemplate=f"<b>{label}</b><br>Events: %{{y:,.0f}}<extra></extra>",
            legendgroup=label,
            showlegend=False,
        ), row=2, col=1)

    # Velocity annotations (% shift in composition)
    velocity_text = ""
    if n_months >= 12:
        recent_pct = pct_data[-6:].mean(axis=0)
        earlier_pct = pct_data[-12:-6].mean(axis=0)
        vel = recent_pct - earlier_pct

        growing = np.argsort(vel)[::-1][:3]
        shrinking = np.argsort(vel)[:3]

        grow_items = [
            f"{region_labels.get(top_ids_ordered[i], '?')} (+{vel[i]:.1f}%)"
            for i in growing if vel[i] > 0.2
        ]
        shrink_items = [
            f"{region_labels.get(top_ids_ordered[i], '?')} ({vel[i]:.1f}%)"
            for i in shrinking if vel[i] < -0.2
        ]

        parts = []
        if grow_items:
            parts.append("Rising: " + " | ".join(grow_items))
        if shrink_items:
            parts.append("Falling: " + " | ".join(shrink_items))
        velocity_text = "      ".join(parts)

    fig.update_layout(
        title=dict(
            text=(
                f"<b>Loom: The Flow of Information</b><br>"
                f"<span style='font-size:13px;color:#888'>"
                f"{total_events:,} events | {n_regions} regions | "
                f"{month_labels[0]} to {month_labels[-1]} | "
                f"Top {TOP_STREAMS} topic regions shown</span>"
            ),
            font=dict(size=22, color="white"),
            x=0.5,
            xanchor="center",
        ),
        plot_bgcolor="rgb(12,12,28)",
        paper_bgcolor="rgb(8,8,20)",
        font=dict(color="white", family="Inter, system-ui, sans-serif"),
        legend=dict(
            bgcolor="rgba(0,0,0,0.6)",
            bordercolor="rgba(255,255,255,0.1)",
            borderwidth=1,
            font=dict(size=9),
            x=1.01,
            y=1,
            traceorder="reversed",
        ),
        margin=dict(l=70, r=260, t=100, b=80),
        width=1600,
        height=1000,
        hovermode="x unified",
    )

    # Style both subplots
    for row_n in [1, 2]:
        fig.update_xaxes(
            showgrid=True, gridcolor="rgba(255,255,255,0.04)",
            color="#666", dtick="M12", tickformat="%Y",
            row=row_n, col=1,
        )
    fig.update_yaxes(
        title_text="% Share", showgrid=True,
        gridcolor="rgba(255,255,255,0.04)", zeroline=False,
        color="#666", row=1, col=1,
    )
    fig.update_yaxes(
        title_text="Events / Month", showgrid=True,
        gridcolor="rgba(255,255,255,0.04)", zeroline=False,
        color="#666", row=2, col=1,
    )

    # Style subplot titles
    for ann in fig.layout.annotations:
        ann.font = dict(size=13, color="#aaa")

    if velocity_text:
        fig.add_annotation(
            text=velocity_text,
            xref="paper", yref="paper",
            x=0.5, y=-0.06,
            showarrow=False,
            font=dict(size=11, color="#999"),
            align="center",
        )

    fig.write_html(OUTPUT_FILE)
    size_mb = os.path.getsize(OUTPUT_FILE) / 1e6
    print(f"\n  Saved: {OUTPUT_FILE} ({size_mb:.1f} MB)")
    print(f"  Open in your browser to explore the flow!")


def main():
    parser = argparse.ArgumentParser(description="Loom density flow analysis + visualization")
    parser.add_argument("--force", action="store_true", help="Recompute from scratch")
    args = parser.parse_args()

    store = LoomStore(db_path=DB_PATH)

    if not args.force and os.path.exists(CACHE_FILE):
        print(f"Loading cached density analysis from {CACHE_FILE}...")
        data = np.load(CACHE_FILE, allow_pickle=True)
        hist_matrix = data["hist_matrix"]
        months = list(data["months"])
        region_labels = dict(zip(
            data["region_label_ids"].astype(int),
            [str(v) for v in data["region_label_texts"]],
        ))
        print(f"  {hist_matrix.shape[0]} months x {hist_matrix.shape[1]} regions")
        print(f"  {len(region_labels)} labeled regions\n")
    else:
        hist_matrix, months, centroids, region_labels = compute_density_flow(store)

        # Save cache
        print(f"\nSaving analysis to {CACHE_FILE}...")
        np.savez_compressed(
            CACHE_FILE,
            hist_matrix=hist_matrix,
            months=np.array(months),
            centroids=centroids,
            region_label_ids=np.array(list(region_labels.keys()), dtype=np.int32),
            region_label_texts=np.array(list(region_labels.values())),
        )
        cache_mb = os.path.getsize(CACHE_FILE) / 1e6
        print(f"  Saved ({cache_mb:.1f} MB)")

    build_flow_html(hist_matrix, months, region_labels)


if __name__ == "__main__":
    main()

# Loom

**A temporal embedding engine that tracks how information flows through time.**

> Built in February 2026 by NodeNestor. Archived.

---

## What is Loom?

Loom ingests real-world data from 46 sources, converts everything into natural-language text, and embeds it into a shared vector space indexed by time. No labels. No categories. Just vectors and time.

The core idea: every piece of information — a stock price, an earthquake, a Reddit post, an arXiv paper, a political vote — becomes a point in the same embedding space. By tracking how density moves through this space over time, you can watch the world's attention shift, detect emerging patterns, and find connections between domains that traditional categorization would never link.

## Architecture

```
Raw Data Sources (46)
        |
        v
  Natural Language Text     ← each source generates narrative descriptions
        |
        v
  Sentence Embeddings       ← all-mpnet-base-v2 (768-dim, normalized)
        |
        v
  Time-Indexed Vector Store  ← SQLite + numpy blobs, WAL mode
        |
        v
  Density Field Tracking     ← KMeans quantization → daily histograms → flow vectors
```

**Core modules:**
- `loom/store.py` — Time-indexed vector store (SQLite + numpy). Every event = (embedding, timestamp, source, text).
- `loom/embedder.py` — Sentence-transformer wrapper. Turns any text into a unit vector.
- `loom/density.py` — Density field tracker. Quantizes embedding space into regions, tracks how information flows between them over time.
- `loom/sources/` — 46 data source adapters, all producing `RawEvent(timestamp, source, text)`.

## Data Sources (46)

| Category | Sources |
|----------|---------|
| **Financial** | Alpaca News, YFinance, CoinGecko, FRED Economic, Exchange Rates, Nord Pool Electricity, Electricity Prices |
| **Geopolitical** | GDELT Events, ACLED Conflicts, UCDP Conflicts, Global Terrorism/CISA, Riksdagen Politics |
| **Earth Science** | USGS Earthquakes, EMSC Earthquakes, NOAA Climate, SMHI Weather, Open Meteo, Global Weather Grid, NASA FIRMS (fires), Ocean Data (ENSO/PDO/AMO), Smithsonian Volcanoes |
| **Health & Crises** | WHO Outbreaks, Disease Outbreaks, GDACS Disasters, ReliefWeb Crises |
| **Tech & Science** | arXiv Papers, GitHub Activity, Hacker News, CVE Vulnerabilities, Google Trends, Wikipedia Pageviews |
| **Social** | Reddit Posts, Global News RSS, Swedish News RSS |
| **Economics** | World Bank, IMF, FAO Food Prices, Eurostat, SCB Statistics, Riksbanken Rates |
| **Human Movement** | UNHCR Refugees, IOM Migration, UN Comtrade, Global Shipping |
| **Other** | OpenAQ Air Quality, Aviation Incidents |

## Tech Stack

- **Python 3.12**
- **sentence-transformers** — all-mpnet-base-v2 for embedding
- **SQLite** (WAL mode) — time-indexed vector store
- **numpy / scikit-learn / UMAP / HDBSCAN** — vector math, clustering, dimensionality reduction
- **plotly / matplotlib** — visualization
- **Dual-GPU parallel ingestion** — RTX 5060 Ti + RTX 4060

## Setup

```bash
python -m venv venv
source venv/bin/activate  # or venv\Scripts\activate on Windows
pip install -r requirements.txt
cp .env.example .env
# Fill in your API keys in .env
```

## Usage

```bash
# Ingest from a single source
python scripts/16_ingest_arxiv.py --start 2024-01-01

# Parallel ingestion across 2 GPUs (all 46 sources)
python scripts/20_ingest_parallel.py --start 2015-01-01

# Visualize the embedding space
python scripts/02_visualize.py

# Density analysis — watch information flow
python scripts/03_density_analysis.py
```

## License

MIT

---

*This project is archived and provided as-is. It was built as a personal exploration of temporal embeddings and is not actively maintained.*

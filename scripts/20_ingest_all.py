"""Master orchestrator — run all Loom ingest scripts in sequence.

Usage:
    python scripts/20_ingest_all.py --start 2015-01-01
    python scripts/20_ingest_all.py --start 2015-01-01 --only yfinance,usgs,fred
    python scripts/20_ingest_all.py --start 2015-01-01 --skip gdelt,github
"""

import argparse
import subprocess
import sys
import time
import sqlite3
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


# Sources in recommended execution order (fastest first)
SOURCES = [
    ("yfinance",    "10_ingest_yfinance.py",    "~5 min, ~90K events"),
    ("usgs",        "19_ingest_usgs.py",        "~2 min, ~30K events"),
    ("fred",        "12_ingest_fred.py",        "~1 min, ~8K events"),
    ("noaa",        "18_ingest_noaa.py",        "~1 min, ~4K events"),
    ("hackernews",  "15_ingest_hackernews.py",  "~30 min, ~200K events"),
    ("coingecko",   "11_ingest_coingecko.py",   "~1 hr, ~40K events"),
    ("arxiv",       "16_ingest_arxiv.py",       "~1-2 hrs, ~500K events"),
    ("github",      "17_ingest_github.py",      "~1-2 hrs, ~300K events"),
    ("reddit",      "14_ingest_reddit.py",      "~2-3 hrs, ~350K events"),
    ("gdelt",       "13_ingest_gdelt.py",       "~4-8 hrs, ~1.5M events"),
]


def print_db_summary(db_path: str):
    """Print event counts grouped by source."""
    try:
        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT substr(source, 1, 20) as src, COUNT(*) as cnt "
            "FROM events GROUP BY src ORDER BY cnt DESC"
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        conn.close()

        print("\n" + "=" * 50)
        print(f"{'Source':<25} {'Count':>12}")
        print("-" * 50)
        for src, cnt in rows:
            print(f"  {src:<23} {cnt:>12,}")
        print("-" * 50)
        print(f"  {'TOTAL':<23} {total:>12,}")
        print("=" * 50)
    except Exception as e:
        print(f"  Could not read DB summary: {e}")


def main():
    parser = argparse.ArgumentParser(description="Run all Loom ingest scripts")
    parser.add_argument("--start", type=str, default="2015-01-01", help="Start date")
    parser.add_argument("--end", type=str, default=None, help="End date (default: today)")
    parser.add_argument("--db", type=str, default="data/loom.db", help="Database path")
    parser.add_argument("--batch-size", type=int, default=256, help="Embedding batch size")
    parser.add_argument("--only", type=str, default=None, help="Comma-separated list of sources to run")
    parser.add_argument("--skip", type=str, default=None, help="Comma-separated list of sources to skip")
    args = parser.parse_args()

    scripts_dir = Path(__file__).parent

    # Filter sources
    sources = SOURCES
    if args.only:
        only_set = set(args.only.split(","))
        sources = [(n, s, d) for n, s, d in sources if n in only_set]
    if args.skip:
        skip_set = set(args.skip.split(","))
        sources = [(n, s, d) for n, s, d in sources if n not in skip_set]

    print("=" * 60)
    print("  LOOM: Master Ingestion Orchestrator")
    print("=" * 60)
    print(f"\n  Start date:  {args.start}")
    print(f"  End date:    {args.end or 'today'}")
    print(f"  Database:    {args.db}")
    print(f"  Sources:     {len(sources)}")
    print()

    for name, _, estimate in sources:
        print(f"    {name:<15} {estimate}")
    print()

    results = []
    total_start = time.time()

    for i, (name, script, estimate) in enumerate(sources, 1):
        print(f"\n{'=' * 60}")
        print(f"  [{i}/{len(sources)}] Running {name} ({estimate})")
        print(f"{'=' * 60}\n")

        script_path = scripts_dir / script
        if not script_path.exists():
            print(f"  SKIP: {script_path} not found")
            results.append((name, "SKIP", 0))
            continue

        cmd = [
            sys.executable, str(script_path),
            "--start", args.start,
            "--db", args.db,
            "--batch-size", str(args.batch_size),
        ]
        if args.end:
            cmd.extend(["--end", args.end])

        step_start = time.time()
        try:
            result = subprocess.run(cmd, check=False)
            elapsed = time.time() - step_start

            if result.returncode == 0:
                results.append((name, "OK", elapsed))
                print(f"\n  {name} completed in {elapsed:.0f}s")
            else:
                results.append((name, f"FAIL (exit {result.returncode})", elapsed))
                print(f"\n  {name} FAILED (exit code {result.returncode}) after {elapsed:.0f}s")
        except Exception as e:
            elapsed = time.time() - step_start
            results.append((name, f"ERROR: {e}", elapsed))
            print(f"\n  {name} ERROR: {e}")

    total_elapsed = time.time() - total_start

    # Final summary
    print(f"\n\n{'=' * 60}")
    print(f"  INGESTION COMPLETE — {total_elapsed / 60:.1f} minutes total")
    print(f"{'=' * 60}\n")

    print(f"  {'Source':<15} {'Status':<25} {'Time':>8}")
    print(f"  {'-' * 48}")
    for name, status, elapsed in results:
        print(f"  {name:<15} {status:<25} {elapsed:>7.0f}s")

    print_db_summary(args.db)


if __name__ == "__main__":
    main()

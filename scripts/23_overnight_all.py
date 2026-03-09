"""Overnight runner — waits for current processes to finish, then runs remaining sources.

Monitors both GPU processes and launches follow-up work when each finishes.
Designed to run unattended overnight.

Usage:
    nohup python -u scripts/23_overnight_all.py > logs/overnight.log 2>&1 &
"""

import os, sys, time, subprocess, psutil

os.environ['PYTHONUTF8'] = '1'
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PYTHON = sys.executable
CWD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # F:/Loom

# Current running processes
GPU1_PID = 586744  # cuda:1: github → arxiv → gdelt → reddit
GPU0_PID = 551536  # cuda:0: wikipedia → swedish_news → reddit → global_news
WATCHDOG_PID = 603384  # Existing watchdog: waits for GPU0_PID, then runs weather_grid

# After GPU1 finishes (github+arxiv+gdelt+reddit), run these on cuda:1:
GPU1_FOLLOWUP = [
    # Source name, start date override (None = use CONTINUE_FROM)
    ("coingecko", "2015-01-01"),   # Historical crypto prices
    ("cve", None),                  # CVE vulnerabilities 2019→2026
    ("disease_outbreaks", None),    # Extend to 2026
    ("open_meteo", None),           # City weather
    ("comtrade", None),             # UN trade data
]

# After weather_grid finishes on cuda:0 (launched by existing watchdog),
# run these on cuda:0:
GPU0_FOLLOWUP = [
    # These are quick sources that can run after weather_grid
    ("coingecko", "2015-01-01"),   # Backup if cuda:1 hasn't done it
]


def wait_for_pid(pid, label="process"):
    """Wait for a process to exit."""
    print(f"Waiting for {label} (PID {pid})...")
    while True:
        try:
            proc = psutil.Process(pid)
            if proc.status() == psutil.STATUS_ZOMBIE:
                break
            time.sleep(60)
            print(f"  {label} still running (CPU: {proc.cpu_times().user:.0f}s)", flush=True)
        except psutil.NoSuchProcess:
            break
    print(f"  {label} (PID {pid}) finished!")


def run_source(source_name, device, start_override=None):
    """Run a single source via 21_catchup_sources.py."""
    cmd = [
        PYTHON, '-u', 'scripts/21_catchup_sources.py',
        '--device', device,
        '--sources', source_name,
        '--batch-size', '256',
    ]
    if start_override:
        cmd.extend(['--start', start_override])

    print(f"\n{'='*60}")
    print(f"  Launching {source_name} on {device}")
    if start_override:
        print(f"  Start override: {start_override}")
    print(f"{'='*60}", flush=True)

    result = subprocess.run(cmd, cwd=CWD)
    print(f"  {source_name} finished with exit code {result.returncode}", flush=True)
    return result.returncode


def gpu1_workflow():
    """Wait for GPU1 process to finish, then run follow-up sources."""
    wait_for_pid(GPU1_PID, "GPU1 (github+arxiv+gdelt+reddit)")
    time.sleep(10)

    print(f"\n{'#'*60}")
    print(f"  GPU1 FREE — Starting follow-up sources on cuda:1")
    print(f"{'#'*60}", flush=True)

    for source_name, start in GPU1_FOLLOWUP:
        try:
            run_source(source_name, "cuda:1", start)
        except Exception as e:
            print(f"  ERROR running {source_name}: {e}", flush=True)

    print(f"\n{'#'*60}")
    print(f"  GPU1 ALL DONE!")
    print(f"{'#'*60}", flush=True)


def gpu0_workflow():
    """Wait for GPU0 watchdog+weather_grid, then run follow-up."""
    # First wait for the existing watchdog (which waits for PID 551536,
    # then runs weather_grid)
    wait_for_pid(WATCHDOG_PID, "GPU0 watchdog+weather_grid")
    time.sleep(10)

    print(f"\n{'#'*60}")
    print(f"  GPU0 FREE — Starting follow-up sources on cuda:0")
    print(f"{'#'*60}", flush=True)

    for source_name, start in GPU0_FOLLOWUP:
        try:
            run_source(source_name, "cuda:0", start)
        except Exception as e:
            print(f"  ERROR running {source_name}: {e}", flush=True)

    print(f"\n{'#'*60}")
    print(f"  GPU0 ALL DONE!")
    print(f"{'#'*60}", flush=True)


def print_db_summary():
    """Print DB stats."""
    import sqlite3
    try:
        conn = sqlite3.connect(os.path.join(CWD, 'data/loom.db'), timeout=30)
        total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        rows = conn.execute('''
            SELECT CASE WHEN source LIKE '%:%' THEN substr(source, 1, instr(source, ':')-1) ELSE source END as src,
                   COUNT(*) as cnt, MAX(timestamp) as latest
            FROM events GROUP BY src ORDER BY cnt DESC
        ''').fetchall()
        print(f"\n{'='*60}")
        print(f"  FINAL DB STATUS: {total:,} events")
        print(f"{'='*60}")
        for r in rows:
            print(f"  {r[0]:<25s} {r[1]:>10,}  latest: {r[2][:10] if r[2] else 'none'}")
        conn.close()
    except Exception as e:
        print(f"  DB check error: {e}")


if __name__ == "__main__":
    import threading

    print(f"Overnight runner started at {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"GPU0 PID: {GPU0_PID}, GPU1 PID: {GPU1_PID}, Watchdog PID: {WATCHDOG_PID}")
    print(f"Working dir: {CWD}\n", flush=True)

    # Run both GPU workflows in parallel threads
    t1 = threading.Thread(target=gpu1_workflow, name="gpu1")
    t0 = threading.Thread(target=gpu0_workflow, name="gpu0")

    t1.start()
    t0.start()

    t1.join()
    t0.join()

    print_db_summary()
    print(f"\nOvernight runner complete at {time.strftime('%Y-%m-%d %H:%M:%S')}")

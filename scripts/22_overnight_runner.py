"""Overnight runner — waits for current scripts to finish, then runs weather_grid.

This script monitors the current catchup processes and, once cuda:0 is free,
launches the weather_grid backfill.
"""
import os
import sys
import time
import subprocess
from pathlib import Path

os.environ["PYTHONUTF8"] = "1"

PYTHON = sys.executable
SCRIPT = str(Path(__file__).parent / "21_catchup_sources.py")

def check_gpu_free(gpu_id):
    """Check if any Python process is using the specified GPU."""
    try:
        import psutil
        for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
            if proc.info['name'] == 'python.exe':
                cmd = ' '.join(proc.info['cmdline'] or [])
                if f'cuda:{gpu_id}' in cmd and 'overnight' not in cmd:
                    return False
        return True
    except Exception:
        return True  # If psutil not available, assume free

def main():
    print("Overnight runner starting...")
    print("Waiting for cuda:0 to become free...")
    
    while True:
        if check_gpu_free(0):
            print("cuda:0 is free! Starting weather_grid...")
            break
        time.sleep(60)
        print(".", end="", flush=True)
    
    print("\n\nLaunching weather_grid on cuda:0...")
    result = subprocess.run([
        PYTHON, "-u", SCRIPT,
        "--device", "cuda:0",
        "--sources", "weather_grid",
        "--batch-size", "256",
    ], cwd=str(Path(__file__).parent.parent))
    
    print(f"\nWeather grid finished with exit code {result.returncode}")

if __name__ == "__main__":
    main()

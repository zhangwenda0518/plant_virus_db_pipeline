"""watchdog_fetch.py

Keep an eye on a long unattended fetch run.

Three things can go wrong overnight and none of them announce themselves: the disk fills up,
a worker dies quietly, or the whole thing stalls on one bad DOI. This loop checks for all
three every few minutes and writes a timestamped line to _watchdog.log.

If the free space on the target drive drops below --min-free-gb it stops the workers rather
than letting the disk fill and corrupt every file in flight. Nothing is deleted automatically.

Usage:
    python watchdog_fetch.py --drive D --min-free-gb 5 --workers 4
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG = HERE / "_watchdog.log"


def log(msg: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def rows(worker: int) -> int:
    p = HERE / f"fetch_results_part{worker}.jsonl"
    if not p.exists():
        return 0
    with p.open(encoding="utf-8", errors="replace") as fh:
        return sum(1 for line in fh if line.strip())


def running_workers() -> int:
    """Count live run_fetch_batch children by command line, not by image name."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
             "Select-Object -ExpandProperty CommandLine"],
            capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return -1
    return sum(1 for line in out.splitlines() if "run_fetch_batch.py" in line and "--worker" in line)


def stop_workers() -> None:
    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
         "Where-Object { $_.CommandLine -like '*run_fetch_batch.py*' } | "
         "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
        capture_output=True, text=True, timeout=60)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--drive", default="D")
    ap.add_argument("--min-free-gb", type=float, default=5.0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--interval", type=int, default=300)
    ap.add_argument("--stall-minutes", type=int, default=25,
                    help="warn when no shard has grown for this long")
    args = ap.parse_args()

    last = [rows(i) for i in range(args.workers)]
    last_change = time.time()
    t0 = time.time()
    log(f"watchdog start: drive={args.drive} min_free={args.min_free_gb}GB "
        f"workers={args.workers} baseline={last}")

    while True:
        time.sleep(args.interval)
        free_gb = shutil.disk_usage(f"{args.drive}:\\").free / 1024 ** 3
        now_rows = [rows(i) for i in range(args.workers)]
        grown = sum(now_rows) - sum(last)
        if grown:
            last_change = time.time()
        alive = running_workers()
        elapsed = (time.time() - t0) / 3600

        log(f"free={free_gb:.1f}GB rows={now_rows} total={sum(now_rows)} "
            f"(+{grown}) live_workers={alive} elapsed={elapsed:.1f}h")

        if free_gb < args.min_free_gb:
            log(f"ABORT: free space {free_gb:.1f}GB below {args.min_free_gb}GB, stopping workers")
            stop_workers()
            break

        if alive == 0 and grown == 0:
            log("workers gone: batch finished or died, watchdog exiting")
            break

        if (time.time() - last_change) / 60 > args.stall_minutes and alive > 0:
            log(f"WARN: no new rows for {args.stall_minutes} min while workers are alive")

        last = now_rows


if __name__ == "__main__":
    main()

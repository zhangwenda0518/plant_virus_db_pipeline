#!/usr/bin/env python3
"""Build SnpEff databases from PlantVirusDB Ref-virus annotation packages.

Requires Java and SnpEff (tested with SnpEff 5.4c).  Each annotation package
must contain:

    <db_id>/sequences.fa
    <db_id>/genes.gff

The script writes a private snpEff.config and runs `snpEff build -gff3` for
every database, optionally in parallel.

Example:
    python tools/build_snpeff_dbs.py \
        --annotation-dir ~/pvdb/ref_annotation \
        --snpeff-jar ~/biosoft/snpEff/snpEff.jar \
        --work-dir ~/pvdb/snpeff --jobs 48
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--annotation-dir", default=os.path.expanduser("~/pvdb/ref_annotation"))
    ap.add_argument("--snpeff-jar", default=os.path.expanduser("~/biosoft/snpEff/snpEff.jar"))
    ap.add_argument("--work-dir", default=os.path.expanduser("~/pvdb/snpeff"))
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    adir = Path(args.annotation_dir).expanduser()
    work = Path(args.work_dir).expanduser()
    data_dir = work / "data"
    log_dir = work / "logs"
    data_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    index = json.loads((adir / "index.json").read_text(encoding="utf-8"))
    dbs = index.get("databases") or []

    config = ["data.dir = %s" % data_dir]
    todo = []
    for d in dbs:
        db_id = d["db_id"]
        config.append("%s.genome : %s" % (db_id, (d.get("display_name") or d.get("species") or db_id).replace("\n", " ")))
        src = adir / db_id
        dst = data_dir / db_id
        if not src.exists():
            continue
        dst.mkdir(parents=True, exist_ok=True)
        for name in ("sequences.fa", "genes.gff", "genes.gff3", "meta.json"):
            s = src / name
            if s.exists() and (not (dst / name).exists() or args.force):
                shutil.copy2(s, dst / name)
        if args.force or not (dst / "snpEffectPredictor.bin").exists():
            todo.append(db_id)
    config_path = work / "snpEff.config"
    config_path.write_text("\n".join(config) + "\n", encoding="utf-8")
    print("[config] %s · %d databases · %d to build" % (config_path, len(dbs), len(todo)))

    def build(db_id: str):
        log = log_dir / (db_id + ".log")
        with log.open("w", encoding="utf-8") as fh:
            p = subprocess.run(
                ["java", "-jar", os.path.expanduser(args.snpeff_jar), "build", "-gff3", "-v",
                 "-c", str(config_path), "-noCheckCds", "-noCheckProtein", db_id],
                stdout=fh, stderr=subprocess.STDOUT)
        return db_id, p.returncode

    t0 = time.time()
    ok = fail = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        for db_id, code in pool.map(build, todo):
            if code == 0:
                ok += 1
            else:
                fail += 1
                print("[FAIL]", db_id, "see", log_dir / (db_id + ".log"), file=sys.stderr)
    print("[done] ok=%d fail=%d elapsed=%.1fs" % (ok, fail, time.time() - t0))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

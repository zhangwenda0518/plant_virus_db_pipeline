#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/run_homology_models.py

Modeller batch for the reference proteins that have a full-chain homolog.

Reads data/site/homology_plan.json (bucket=homology_model), takes the template
the scan picked, runs src/tools/homology_modeling/model_one.py in a scratch dir and
writes the result to src/tools/uniprot_structures/structures_homology_batch2/
using the `<genome>_prot_<acc>_1` naming the index expects.

    python3 scripts/run_homology_models.py --workers 6 --dry
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "src/tools/uniprot_structures"
PLAN = ROOT / "data" / "site" / "homology_plan.json"
QUEUE = ROOT / "data" / "site" / "pending_protein_models.faa"
REF_CDS = ROOT / "src/db_builder/orf_annotation" / "static_data" / "reference_cds.tsv"
MODEL_ONE = ROOT / "src/tools/homology_modeling" / "model_one.py"
OUT = MOD / "structures_homology_batch2"
MPY = "/opt/miniconda3/envs/modeller/bin/python"
LOG = OUT / "modeller.log.tsv"

TEMPLATE_DIRS = [("structures_homology", ".pdb"), ("structures_pdb", ".pdb"),
                 ("structures_af3", ".cif"), ("structures_esmfold2", ".pdb"),
                 ("structures_alphafold", ".pdb"), ("structures_selffold", ".cif")]


def load_sequences():
    seqs, cur, buf = {}, None, []
    with open(QUEUE, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith(">"):
                if cur:
                    seqs[cur] = "".join(buf)
                cur = line[1:].split()[0]
                buf = []
            elif cur:
                buf.append(line.strip())
    if cur:
        seqs[cur] = "".join(buf)
    return seqs


def load_meta():
    m = {}
    with open(REF_CDS, encoding="utf-8", errors="ignore", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            pid = (r.get("protein_id") or "").strip()
            if pid:
                m[pid] = (r.get("genome") or "").strip()
    return m


def find_template(stem: str):
    for d, ext in TEMPLATE_DIRS:
        p = MOD / d / f"{stem}{ext}"
        if p.exists():
            return p
    return None


def cif_to_pdb(cif: Path, dest: Path) -> bool:
    code = (
        "import gemmi,sys;"
        "st=gemmi.read_structure(sys.argv[1]);"
        "st.setup_entities();"
        "st.write_pdb(sys.argv[2])"
    )
    r = subprocess.run([MPY, "-c", code, str(cif), str(dest)],
                       capture_output=True, text=True, timeout=120)
    return r.returncode == 0 and dest.exists()


def run_one(pid: str, seq: str, tpl: Path, genome: str):
    name = f"{genome}_prot_{pid}_1"
    dest = OUT / f"{name}.pdb"
    if dest.exists():
        return {"id": name, "status": "skip", "seconds": 0}
    wd = Path(tempfile.mkdtemp(prefix=f"hom_{pid}_"))
    t0 = time.time()
    try:
        tpl_local = wd / "template.pdb"
        if tpl.suffix.lower() == ".cif":
            if not cif_to_pdb(tpl, tpl_local):
                raise RuntimeError("cif->pdb failed")
        else:
            shutil.copy2(tpl, tpl_local)
        (wd / "seq.fa").write_text(f">seq\n{seq}\n", encoding="utf-8")
        r = subprocess.run([MPY, str(MODEL_ONE)], cwd=wd, capture_output=True,
                           text=True, timeout=900)
        if r.returncode != 0 or not (wd / "model.pdb").exists():
            raise RuntimeError((r.stderr or r.stdout or "no model").strip()[-160:])
        shutil.copy2(wd / "model.pdb", dest)
        dope = ""
        if (wd / "dope.txt").exists():
            dope = (wd / "dope.txt").read_text().strip()
        (OUT / f"{name}.dope").write_text(dope + "\n", encoding="utf-8")
        return {"id": name, "status": "ok", "seconds": round(time.time() - t0, 1)}
    except Exception as exc:  # noqa: BLE001 - record and continue
        return {"id": name, "status": f"fail:{type(exc).__name__}:{str(exc)[:80]}",
                "seconds": round(time.time() - t0, 1)}
    finally:
        shutil.rmtree(wd, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    plan = json.loads(PLAN.read_text(encoding="utf-8"))["plan"]
    seqs = load_sequences()
    meta = load_meta()
    # do not model a protein that already has any structure record
    covered = set()
    try:
        idx = json.loads((MOD / "webapp" / "data" / "structures_index_merged.json")
                         .read_text(encoding="utf-8"))
        for sp in idx.get("species", []):
            for pr in sp.get("proteins") or []:
                acc = (pr.get("acc") or "").strip().upper()
                if acc:
                    covered.add(acc)
    except Exception:
        pass
    todo = []
    no_tpl = no_seq = skipped_cov = 0
    for row in plan:
        if row.get("bucket") != "homology_model":
            continue
        pid = row["query"]
        tpl = find_template(row.get("template") or "")
        if not tpl:
            no_tpl += 1
            continue
        if pid.upper() in covered:
            skipped_cov += 1
            continue
        if pid not in seqs or pid not in meta:
            no_seq += 1
            continue
        todo.append((pid, seqs[pid], tpl, meta[pid]))
    if args.limit:
        todo = todo[:args.limit]
    print(f"homology bucket {sum(1 for r in plan if r['bucket']=='homology_model')} "
          f"· runnable {len(todo)} · already covered {skipped_cov} · no template {no_tpl} "
          f"· no sequence/species {no_seq}",
          flush=True)
    if args.dry or not todo:
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    new = not LOG.exists()
    with open(LOG, "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "status", "seconds"], delimiter="\t")
        if new:
            w.writeheader()
        ok = fail = 0
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(run_one, pid, seq, tpl, g): pid for pid, seq, tpl, g in todo}
            for fut in as_completed(futs):
                row = fut.result()
                w.writerow(row)
                fh.flush()
                if row["status"] in ("ok", "skip"):
                    ok += 1
                else:
                    fail += 1
                if (ok + fail) % 10 == 0:
                    print(f"  {ok} ok · {fail} fail · {ok+fail}/{len(todo)}", flush=True)
    print(f"done: {ok} ok · {fail} fail", flush=True)
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Build genus-level protein panels for MPACT analysis of the 42 plant-virus families.

Panels
------
cp        : full-length coat protein, one representative per genus.
rdrp      : full-length RNA-directed/dependent RNA polymerase, one per genus.
replicase : full-length replicase (non-RdRP-annotated), one per genus.
rep       : full-length replication-associated protein, one per genus.

For every panel a structure sub-panel is emitted when a PDB model exists for the
chosen representative.  PDB files are renamed to the FASTA label so MPACT
heatmaps and tag ranges line up.  Representatives prefer a genus member that has
a PDB model, then the longest sequence.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import shutil
import sys
from collections import defaultdict
from dataclasses import dataclass


@dataclass
class Rec:
    pid: str
    family: str
    genus: str
    species: str
    function: str
    nt_len: int

    @property
    def aa_len(self) -> int:
        return self.nt_len // 3


def load_fasta(path: str) -> dict[str, str]:
    seqs: dict[str, str] = {}
    name = None
    chunks: list[str] = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith(">"):
                if name is not None:
                    seqs[name] = "".join(chunks)
                m = re.search(r"\[protein_id=([^\]]+)\]", line)
                name = m.group(1) if m else line[1:].split()[0]
                chunks = []
            elif name is not None:
                chunks.append(line.strip())
    if name is not None:
        seqs[name] = "".join(chunks)
    return seqs


def load_ref(path: str) -> dict[str, Rec]:
    out: dict[str, Rec] = {}
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if r.get("in_42fam") != "1" or not r.get("family"):
                continue
            pid = (r.get("protein_id") or "").strip()
            if not pid or pid in out:
                continue
            func = (r.get("family_consensus") or r.get("canonical_function")
                    or r.get("verbatim") or "").strip()
            out[pid] = Rec(
                pid=pid,
                family=r["family"].strip(),
                genus=(r.get("genus") or "").strip(),
                species=(r.get("species") or "").strip(),
                function=func,
                nt_len=int(r.get("length") or 0),
            )
    return out


def structure_index(roots: list[str]) -> dict[str, list[tuple[int, str]]]:
    """pid -> [(priority, path)] ; lower priority is preferred."""
    idx: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for prio, root in enumerate(roots):
        if not os.path.isdir(root):
            continue
        for fn in os.listdir(root):
            if not fn.endswith(".pdb"):
                continue
            path = os.path.join(root, fn)
            base = fn[:-4]
            idx[base.split("_")[0]].append((prio, path))
            m = re.search(r"prot_([A-Z0-9]+\.[0-9]+)_", fn)
            if m:
                idx[m.group(1)].append((prio, path))
    for k in idx:
        idx[k].sort()
    return idx


def label(family: str, genus: str, pid: str) -> str:
    return f"{family}__{genus or 'unassigned'}__{pid}"


def write_panel(outdir: str, panel: str, rows: list[dict],
                struct_idx: dict[str, list[tuple[int, str]]], struct_max_aa: int | None):
    pdir = os.path.join(outdir, panel)
    os.makedirs(pdir, exist_ok=True)
    faa = os.path.join(pdir, f"{panel}.faa")
    sel = os.path.join(pdir, "selection.tsv")
    pdbs = os.path.join(pdir, "pdb")
    if os.path.isdir(pdbs):
        shutil.rmtree(pdbs)
    os.makedirs(pdbs, exist_ok=True)

    families = []
    with open(faa, "w", encoding="utf-8") as fh, open(sel, "w", encoding="utf-8", newline="") as sh:
        w = csv.writer(sh, delimiter="\t")
        w.writerow(["label", "family", "genus", "species", "protein_id", "function",
                    "aa_len_panel", "aa_len_source", "pdb", "pdb_status"])
        for r in rows:
            lab = label(r["family"], r["genus"], r["pid"])
            fh.write(f">{lab}\n")
            seq = r["seq"]
            for i in range(0, len(seq), 60):
                fh.write(seq[i:i + 60] + "\n")
            if r["family"] not in families:
                families.append(r["family"])
            pdb_status = "none"
            pdb_path = ""
            if r["pid"] in struct_idx:
                _, src = struct_idx[r["pid"]][0]
                if struct_max_aa is not None and r["aa_source"] > struct_max_aa:
                    pdb_status = f"skip_len>{struct_max_aa}"
                else:
                    dst = os.path.join(pdbs, lab + ".pdb")
                    shutil.copyfile(src, dst)
                    pdb_path = src
                    pdb_status = "ok"
            w.writerow([lab, r["family"], r["genus"], r["species"], r["pid"],
                        r["function"], len(seq), r["aa_source"], pdb_path, pdb_status])
    with open(os.path.join(pdir, "tags.txt"), "w", encoding="utf-8") as fh:
        fh.write(",".join(families) + "\n")
    n_pdb = len([f for f in os.listdir(pdbs) if f.endswith(".pdb")])
    print(f"{panel}: {len(rows)} taxa, {len(families)} families, {n_pdb} PDBs")


def pick_by_genus(cands: list[dict], key) -> list[dict]:
    by = defaultdict(list)
    for c in cands:
        by[(c["family"], c["genus"])].append(c)
    return [sorted(lst, key=key)[0] for _, lst in sorted(by.items())]


def collect(ref: dict[str, Rec], seqs: dict[str, str], pred, lo: int, hi: int,
            struct_idx) -> list[dict]:
    rows = []
    for pid, r in ref.items():
        if pid not in seqs:
            continue
        if not pred(r.function.lower()):
            continue
        if not (lo <= r.aa_len <= hi):
            continue
        rows.append({
            "pid": pid, "family": r.family, "genus": r.genus, "species": r.species,
            "function": r.function, "seq": seqs[pid], "aa_source": r.aa_len,
            "has_pdb": pid in struct_idx,
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", default="24.orf_annotation/static_data/reference_cds.tsv")
    ap.add_argument("--faa", default="analysis/hyp_protein/pv_all_cds.faa")
    ap.add_argument("--out", default="analysis/mpact_plant42/panels")
    ap.add_argument("--struct-max-aa", type=int, default=1500)
    args = ap.parse_args()

    seqs = load_fasta(args.faa)
    ref = load_ref(args.ref)
    struct_idx = structure_index([
        "14.rvpsd_structures/webapp/structures",
        "14.rvpsd_structures/webapp/structures_fullatom",
        "15.uniprot_plant_virus_structures/structures_homology",
    ])
    print(f"sequences={len(seqs)} ref={len(ref)} pids_with_pdb={len(struct_idx)}")
    os.makedirs(args.out, exist_ok=True)

    specs = [
        ("cp", lambda s: s in ("coat protein", "coat-protein"), 80, 1500),
        ("rdrp", lambda s: ("rna-directed rna polymerase" in s
                            or "rna-dependent rna polymerase" in s), 150, 3200),
        ("replicase", lambda s: ("replicase" in s
                                 and "rna-directed" not in s
                                 and "rna-dependent" not in s), 150, 3200),
        ("rep", lambda s: "replication-associated protein" in s, 120, 1400),
    ]
    for panel, pred, lo, hi in specs:
        rows = collect(ref, seqs, pred, lo, hi, struct_idx)
        reps = pick_by_genus(
            rows,
            key=lambda c: (0 if c["has_pdb"] else 1, -len(c["seq"]), c["pid"]),
        )
        write_panel(args.out, panel, reps, struct_idx, args.struct_max_aa)

    return 0


if __name__ == "__main__":
    sys.exit(main())

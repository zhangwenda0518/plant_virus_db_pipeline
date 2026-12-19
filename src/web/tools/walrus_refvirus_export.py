#!/usr/bin/env python3
"""Supplement the WALRUS reference index with Ref-virus representative accessions.

The main refs/index.json was built only from accessions that already had a CDS
row in src/db_builder/orf_annotation/static_data/reference_cds.tsv and a genus/family in
Plant_Virus_Ref.Info.tsv.  Many Ref-virus representatives used by the Evolution
Step 00 table are therefore absent from the extract page.

This script:
  1. collects every representative accession from src/web/site/tools/evolution/overview/
  2. keeps those not in src/web/site/tools/walrus/refs/index.json
  3. uses local CDS rows when available, otherwise fetches GenBank in batches
  4. writes a supplemental index + grouped genome/CDS files under
     src/web/site/tools/walrus/refs/refvirus/
  5. writes a TSV report of added / no-CDS / failed accessions

Run on the server (NCBI access required):
    python3 tools/walrus_refvirus_export.py
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVO = ROOT / "src/web/site" / "tools" / "evolution"
OVERVIEW = EVO / "overview"
MAIN_INDEX = ROOT / "src/web/site" / "tools" / "walrus" / "refs" / "index.json"
LOCAL_CDS = ROOT / "src/db_builder/orf_annotation" / "static_data" / "reference_cds.tsv"
FULL_FASTA = ROOT / "data" / "site" / "Plant_Virus_Full.fasta"
OUT = ROOT / "src/web/site" / "tools" / "walrus" / "refs" / "refvirus"
NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


def slug(value: str, limit: int = 100) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "")).strip("_")
    return (value or "Unclassified")[:limit]


class FastaIndex:
    """Random access into the 400 MB full FASTA without loading it."""

    def __init__(self, path: Path):
        self.path = path
        self.offset: dict[str, tuple[int, int]] = {}

    def build(self):
        with self.path.open("rb") as fh:
            acc, start, length = None, 0, 0
            while True:
                line = fh.readline()
                if not line:
                    if acc:
                        self.offset[acc] = (start, length)
                    break
                if line.startswith(b">"):
                    if acc:
                        self.offset[acc] = (start, length)
                    acc = line[1:].split(None, 1)[0].decode("ascii", "replace")
                    start = fh.tell()
                    length = 0
                else:
                    length += len(line.strip())
        return self

    def get(self, acc: str) -> str:
        pos = self.offset.get(acc)
        if not pos:
            return ""
        start, length = pos
        chunks, got = [], 0
        with self.path.open("rb") as fh:
            fh.seek(start)
            while got < length:
                line = fh.readline()
                if not line:
                    break
                s = line.strip()
                chunks.append(s)
                got += len(s)
        return b"".join(chunks).decode("ascii", "replace").upper()


def parse_genbank(text: str, acc: str) -> dict:
    """Genome + CDS features from one GenBank flat file."""
    lines = text.splitlines()
    seq_parts, in_origin = [], False
    for line in lines:
        if line.startswith("ORIGIN"):
            in_origin = True
            continue
        if in_origin:
            if line.startswith("//"):
                break
            seq_parts.append(re.sub(r"[^A-Za-z]", "", line))
    genome = "".join(seq_parts).upper()

    cds, skipped = [], 0
    i = 0
    while i < len(lines):
        m = re.match(r"^ {5}CDS\s+(\S.*)$", lines[i])
        if not m:
            i += 1
            continue
        block = [m.group(1)]
        i += 1
        while i < len(lines):
            line = lines[i]
            if re.match(r"^ {5}\S", line) and not line.lstrip().startswith("/"):
                break
            if line.startswith("ORIGIN") or line.startswith("//"):
                break
            block.append(line.strip())
            i += 1
        body = " ".join(block)
        loc = body.split("/")[0].strip()
        intervals = [(int(a), int(b)) for a, b in re.findall(r"(\d+)\.\.(\d+)", loc)]
        if not intervals:
            skipped += 1
            continue
        if len(intervals) == 1:
            start, end = intervals[0]
        elif (len(intervals) == 2 and intervals[0][1] == len(genome)
              and intervals[1][0] == 1):
            start, end = intervals[0][0], intervals[1][1]
        else:
            skipped += 1
            continue

        def qual(name):
            qm = re.search(r"/%s=\"([^\"]*)\"" % name, body)
            if qm:
                return qm.group(1).strip()
            qm = re.search(r"/%s=([^/]+)" % name, body)
            return qm.group(1).strip() if qm else ""

        cds.append({
            "protein_id": qual("protein_id") or ("%s|%d-%d" % (acc, start, end)),
            "product": qual("product") or qual("gene") or qual("note") or "CDS",
            "start": start,
            "end": end,
            "strand": "-" if "complement" in loc else "+",
            "length": (end - start + 1) if end >= start else (len(genome) - start + end + 1),
        })
    version = ""
    vm = re.search(r"^VERSION\s+(\S+)", text, re.M)
    if vm:
        version = vm.group(1)
    return {"acc": acc, "version": version, "length": len(genome), "genome": genome,
            "cds": cds, "skipped_multiexon": skipped}


def fetch_batch(accs: list[str], timeout: int = 120) -> str:
    url = NCBI + "?" + urllib.parse.urlencode({
        "db": "nuccore", "id": ",".join(accs), "rettype": "gb", "retmode": "text",
        "tool": "plantvirusdb", "email": "pvdb@example.org"})
    req = urllib.request.Request(url, headers={"User-Agent": "PlantVirusDB/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def load_local_cds() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = collections.defaultdict(list)
    if not LOCAL_CDS.exists():
        return out
    for row in csv.DictReader(LOCAL_CDS.open(encoding="utf-8"), delimiter="\t"):
        acc = (row.get("genome") or "").strip()
        if not acc:
            continue
        try:
            start = int(row.get("start") or 0)
            end = int(row.get("end") or 0)
        except ValueError:
            continue
        if start < 1 or end < 1:
            continue
        out[acc].append({
            "protein_id": (row.get("protein_id") or row.get("orf_id") or "").strip(),
            "product": (row.get("canonical_function") or row.get("verbatim")
                        or row.get("family_consensus") or "CDS").strip(),
            "start": start,
            "end": end,
            "strand": row.get("strand") if row.get("strand") in ("+", "-") else "+",
            "length": (end - start + 1),
        })
    return out


def collect_reps() -> dict[str, dict]:
    reps: dict[str, dict] = {}
    for path in sorted(OVERVIEW.glob("*.json")):
        try:
            doc = json.load(path.open(encoding="utf-8"))
        except Exception:
            continue
        family = (doc.get("taxonomy") or {}).get("family") or ""
        genus = (doc.get("taxonomy") or {}).get("genus") or ""
        species = doc.get("display_name") or doc.get("virus_name") or ""
        for rep in doc.get("representatives") or []:
            acc = (rep.get("acc") or "").strip()
            if not acc or acc in reps:
                continue
            reps[acc] = {"species": species, "family": family, "genus": genus,
                         "segment": rep.get("segment") or ""}
    return reps


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-size", type=int, default=80)
    ap.add_argument("--no-fetch", action="store_true", help="local CDS only, no NCBI")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    reps = collect_reps()
    main_index = json.load(MAIN_INDEX.open(encoding="utf-8"))
    have = {r["acc"] for r in main_index.get("references") or []}
    targets = {acc: meta for acc, meta in reps.items() if acc not in have}
    if args.limit:
        targets = dict(list(targets.items())[: args.limit])
    print(f"[load] {len(reps):,} representative accessions · {len(have):,} already indexed "
          f"· {len(targets):,} to supplement")

    local_cds = load_local_cds()
    need_fetch = [acc for acc in targets if not local_cds.get(acc)]
    print(f"[cds] local CDS for {len(targets)-len(need_fetch):,} · need GenBank for {len(need_fetch):,}")

    fetched_cds: dict[str, list[dict]] = {}
    fetched_genome: dict[str, str] = {}
    failures: dict[str, str] = {}
    no_cds: set[str] = set()
    if need_fetch and not args.no_fetch:
        batches = [need_fetch[i:i + args.batch_size] for i in range(0, len(need_fetch), args.batch_size)]
        for bi, batch in enumerate(batches, 1):
            print(f"[fetch] batch {bi}/{len(batches)} · {len(batch)} accessions")
            try:
                text = fetch_batch(batch)
            except Exception as exc:  # noqa: BLE001
                for acc in batch:
                    failures[acc] = "fetch: %s" % exc
                continue
            records = [r for r in text.split("\n//\n") if r.strip()]
            by_base = {}
            for rec in records:
                vm = re.search(r"^VERSION\s+(\S+)", rec, re.M)
                if vm:
                    by_base[vm.group(1).split(".")[0]] = rec
            for acc in batch:
                rec = by_base.get(acc.split(".")[0])
                if not rec:
                    failures[acc] = "not returned by NCBI"
                    continue
                parsed = parse_genbank(rec, acc)
                if parsed["genome"]:
                    fetched_genome[acc] = parsed["genome"]
                if parsed["cds"]:
                    fetched_cds[acc] = parsed["cds"]
                else:
                    no_cds.add(acc)
            time.sleep(0.34)

    print(f"[cds] fetched with CDS {len(fetched_cds):,} · no CDS {len(no_cds):,} · failed {len(failures):,}")

    fasta = FastaIndex(FULL_FASTA).build()
    print(f"[fasta] indexed {len(fasta.offset):,} accessions")

    groups: dict[str, dict] = {}
    entries = []
    report = []
    for acc, meta in targets.items():
        cds = local_cds.get(acc) or fetched_cds.get(acc) or []
        genome = fetched_genome.get(acc) or fasta.get(acc)
        family, genus = meta.get("family") or "", meta.get("genus") or ""
        taxon = genus or family or "Unclassified"
        status = ""
        if not genome:
            status = "no-genome"
        elif not cds:
            status = "no-cds"
        elif local_cds.get(acc):
            status = "added-local-cds"
        else:
            status = "added-genbank"
        report.append([acc, meta.get("species") or "", meta.get("segment") or "",
                       family, genus, len(genome), len(cds), status,
                       failures.get(acc, "")])
        if status not in ("added-local-cds", "added-genbank"):
            continue
        base = slug(taxon)
        group = groups.setdefault(base, {"taxon": taxon, "accs": [], "cds": {}})
        group["accs"].append(acc)
        group["cds"][acc] = sorted(cds, key=lambda x: (x["start"], x["end"], x["protein_id"]))
        entries.append({
            "acc": acc,
            "species": meta.get("species") or "",
            "family": family,
            "genus": genus,
            "taxon": taxon,
            "taxon_level": "genus" if genus else ("family" if family else "unclassified"),
            "length": len(genome),
            "n_cds": len(cds),
            "genome_file": "/tools/walrus/refs/refvirus/genomes/%s.fa" % base,
            "cds_file": "/tools/walrus/refs/refvirus/cds/%s.json" % base,
            "source": "refvirus",
        })

    gdir = OUT / "genomes"
    cdir = OUT / "cds"
    gdir.mkdir(parents=True, exist_ok=True)
    cdir.mkdir(parents=True, exist_ok=True)
    for base, group in groups.items():
        with (gdir / (base + ".fa")).open("w", encoding="utf-8") as fh:
            for acc in sorted(group["accs"]):
                seq = fetched_genome.get(acc) or fasta.get(acc)
                fh.write(">" + acc + "\n")
                for i in range(0, len(seq), 70):
                    fh.write(seq[i:i + 70] + "\n")
        with (cdir / (base + ".json")).open("w", encoding="utf-8") as fh:
            json.dump(group["cds"], fh, ensure_ascii=False)

    entries.sort(key=lambda r: (r["family"].lower(), r["genus"].lower(), r["acc"]))
    index = {
        "schema": "pvdb-walrus-refs-supplement-v1",
        "generated": time.strftime("%Y-%m-%d"),
        "source": "Virus-Evolution Step 00 representatives + reference_cds.tsv + NCBI GenBank",
        "count": len(entries),
        "references": entries,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "index.json").open("w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=1)
    with (OUT / "report.tsv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["accession", "species", "segment", "family", "genus", "length", "cds",
                    "status", "note"])
        w.writerows(sorted(report, key=lambda r: r[0]))

    stats = collections.Counter(r[7] for r in report)
    print("[done] " + " · ".join("%s=%d" % (k, v) for k, v in sorted(stats.items())))
    print(f"[out] {OUT} · {len(entries):,} usable refs · {len(groups):,} taxa")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ESMFold backlog for plant-virus species that have no AlphaFold DB model.

Queue
-----
``src/tools/coverage_audit/out/external/structure/structure_supplement.tsv`` rows with
``status == no_afdb_model`` (one row per UniProt protein, deduplicated to species).

Species -> accession
--------------------
``data/site/Plant_Virus_Ref.Info.tsv`` is used to find every nucleotide accession
recorded for the species (matching Species_ICTV, Species_NCBI, Species_Canonical or
VMR_Species).  Only accessions that actually occur in
``data/site/Plant_Virus_proteins.faa`` are eligible, and the accession carrying the
longest protein in the 80-400 aa window wins (RefSeq ``NC_`` preferred on ties).

Folding
-------
POST the raw amino-acid sequence to ``https://api.esmatlas.com/foldSequence/v1/pdb/``
with ``Content-Type: application/x-www-form-urlencoded``.  Concurrency 3, global
start-rate throttled below 2 QPS, 120 s timeout, one retry per sequence.
PDB files land in ``out/external/structure/esmfold_models/<slug>.pdb``.

pLDDT
-----
ESM Atlas writes pLDDT into the PDB B-factor column on a 0-1 scale.  The reported
``plddt_mean`` is rescaled to 0-100 (raw mean * 100) and the raw value is preserved
in ``note``.

Idempotent: an existing, parseable model is reused and marked ``existing`` so a
rerun only fills failed / missing entries.

Only writes under ``src/tools/coverage_audit/out/external/structure/``.
"""

from __future__ import annotations

import argparse
import csv
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[2].parent.parent                      # <repo>/src/tools/coverage_audit/supplement/x.py
STRUCT_DIR = ROOT / "src/tools/coverage_audit" / "out" / "external" / "structure"
SUPPLEMENT = STRUCT_DIR / "structure_supplement.tsv"
MODEL_DIR = STRUCT_DIR / "esmfold_models"
OUT_TSV = STRUCT_DIR / "esmfold_supplement.tsv"
REPORT_MD = STRUCT_DIR / "esmfold_report.md"
REF_INFO = ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv"
FAA = ROOT / "data" / "site" / "Plant_Virus_proteins.faa"
INDEX_TSV = ROOT / "src/tools/uniprot_structures" / "structures_index.tsv"

ESM_URL = "https://api.esmatlas.com/foldSequence/v1/pdb/"

MIN_LEN = 80
MAX_LEN = 400

NAME_COLS = ("Species_ICTV", "Species_NCBI", "Species_Canonical", "VMR_Species")
STANDARD_AA = set("ACDEFGHIKLMNPQRSTVWYX")

TSV_COLS = [
    "species",
    "accession",
    "protein_id",
    "protein_name",
    "length",
    "model_path",
    "bytes",
    "plddt_mean",
    "status",
    "note",
]


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def parse_faa(path: Path):
    """Return {nuc_accession: [protein dict, ...]} and a global protein index."""
    by_acc = defaultdict(list)
    cur_header = None
    chunks: list[str] = []

    def flush() -> None:
        nonlocal cur_header, chunks
        if cur_header is None:
            return
        header = cur_header
        seq = "".join(chunks).strip().upper()
        # Header shape: >lcl|NC_116488.1_prot_YP_013024979.1_1 [protein=...] ...
        # Accession and protein id both contain underscores, so split on the
        # literal ``_prot_`` marker and take the trailing ``_<n>`` off the right.
        core = header.split(None, 1)[0]
        m = re.match(r"lcl\|(.+)_prot_(.+)_(\d+)$", core)
        if m:
            acc, pid = m.group(1), m.group(2)
            nm = re.search(r"\[protein=([^\]]*)\]", header)
            name = nm.group(1).strip() if nm else ""
            by_acc[acc].append(
                {
                    "accession": acc,
                    "protein_id": pid,
                    "protein_name": name,
                    "length": len(seq),
                    "seq": seq,
                    "header": header,
                }
            )
        cur_header, chunks = None, []

    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.rstrip("\n\r")
            if line.startswith(">"):
                flush()
                cur_header = line[1:]
            elif line:
                chunks.append(line)
    flush()
    return by_acc


def read_tsv(path: Path, encoding: str = "utf-8"):
    with open(path, "r", encoding=encoding, newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def read_queue(path: Path) -> list[str]:
    rows = read_tsv(path, encoding="utf-8")
    species = []
    seen = set()
    for row in rows:
        if row.get("status", "").strip() != "no_afdb_model":
            continue
        sp = (row.get("species") or "").strip()
        if sp and sp not in seen:
            seen.add(sp)
            species.append(sp)
    return species


def build_species_rows(ref_rows):
    """species name -> list of Ref.Info rows (any of the four name columns)."""
    out = defaultdict(list)
    for row in ref_rows:
        for col in NAME_COLS:
            value = (row.get(col) or "").strip()
            if value:
                out[value].append(row)
    return out


def is_clean_sequence(seq: str) -> bool:
    return bool(seq) and set(seq) <= STANDARD_AA


# --------------------------------------------------------------------------- #
# Selection
# --------------------------------------------------------------------------- #
def choose_target(species: str, ref_by_species, faa_by_acc):
    """Pick (accession, protein, status, note, alternates) for one species.

    ``status == ok`` carries a primary protein in [80, 400] aa plus a ranked list
    of alternate proteins from the same species (used once if the primary fold
    call returns 4xx/5xx).  Otherwise status is ``no_protein`` / ``too_long`` /
    ``too_short`` and ``protein`` is None.
    """
    ref_rows = ref_by_species.get(species, [])
    accessions = []
    seen = set()
    for row in ref_rows:
        acc = (row.get("Accession") or "").strip()
        if acc and acc not in seen:
            seen.add(acc)
            accessions.append(acc)

    with_protein = [a for a in accessions if faa_by_acc.get(a)]
    if not with_protein:
        note = (
            f"ref_rows={len(ref_rows)}; accessions={len(accessions)}; "
            "none present in Plant_Virus_proteins.faa"
        )
        return "", None, "no_protein", note, []

    # Rank every usable protein across every accession of the species:
    # longest first, RefSeq accession on ties, then accession/protein id.
    candidates = []
    for acc in with_protein:
        for prot in faa_by_acc[acc]:
            if MIN_LEN <= prot["length"] <= MAX_LEN and is_clean_sequence(prot["seq"]):
                candidates.append((acc, prot))
    candidates.sort(
        key=lambda ap: (
            -ap[1]["length"],
            0 if ap[0].startswith("NC_") else 1,
            ap[0],
            ap[1]["protein_id"],
        )
    )
    # De-duplicate by protein id (same protein can be annotated on several isolates).
    uniq = []
    seen_pid = set()
    for acc, prot in candidates:
        key = (prot["protein_id"], prot["seq"])
        if key in seen_pid:
            continue
        seen_pid.add(key)
        uniq.append((acc, prot))

    if uniq:
        acc0, prot0 = uniq[0]
        alternates = [{"accession": a, "protein": p} for a, p in uniq[1:4]]
        return acc0, prot0, "ok", f"selected_longest_in_{MIN_LEN}_{MAX_LEN}", alternates

    # No usable protein in the window: report honestly, never truncate.
    def acc_rank(acc: str):
        proteins = faa_by_acc[acc]
        clean = [p for p in proteins if is_clean_sequence(p["seq"])]
        longest = max((p["length"] for p in clean), default=0)
        return (longest, 1 if acc.startswith("NC_") else 0, -len(acc), acc)

    accession = max(with_protein, key=acc_rank)
    proteins = faa_by_acc[accession]
    clean = [p for p in proteins if is_clean_sequence(p["seq"])]

    if not clean:
        return accession, None, "no_protein", f"all {len(proteins)} protein(s) contain non-standard residues", []

    longest = max(clean, key=lambda p: p["length"])
    if longest["length"] > MAX_LEN:
        return (
            accession,
            None,
            "too_long",
            f"longest protein {longest['protein_id']} is {longest['length']} aa > {MAX_LEN}; no <= {MAX_LEN} aa protein on {len(with_protein)} accession(s)",
            [],
        )
    return (
        accession,
        None,
        "too_short",
        f"longest protein {longest['protein_id']} is {longest['length']} aa < {MIN_LEN}",
        [],
    )


# --------------------------------------------------------------------------- #
# ESM Atlas
# --------------------------------------------------------------------------- #
class RateLimiter:
    """Global start-rate limiter (min_interval seconds between request starts)."""

    def __init__(self, min_interval: float = 0.55):
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = max(0.0, self._next - now)
            self._next = max(now, self._next) + self.min_interval
        if delay:
            time.sleep(delay)


def fold_sequence(seq: str, limiter: RateLimiter, timeout: float = 120.0, retries: int = 1):
    """POST one sequence; return (pdb_text, attempts, elapsed). Raises on failure."""
    last_exc = None
    started = time.time()
    for attempt in range(retries + 1):
        limiter.wait()
        attempt_start = time.time()
        try:
            req = urllib.request.Request(
                ESM_URL,
                data=seq.encode("ascii"),
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "text/plain",
                    "User-Agent": "plant-virus-db/esmfold-backlog",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
            if "ATOM" not in body:
                raise ValueError(f"non-PDB payload ({len(body)} bytes): {body[:160]!r}")
            return body, attempt + 1, time.time() - started
        except Exception as exc:  # noqa: BLE001 - network errors of all kinds
            last_exc = exc
            detail = f"{type(exc).__name__}"
            if isinstance(exc, urllib.error.HTTPError):
                detail += f" {exc.code}"
            print(
                f"    attempt {attempt + 1}/{retries + 1} failed after "
                f"{time.time() - attempt_start:.1f}s: {detail} {exc}",
                flush=True,
            )
            if attempt < retries:
                time.sleep(5.0 * (attempt + 1))
    raise RuntimeError(f"fold failed: {type(last_exc).__name__}: {last_exc}")


# --------------------------------------------------------------------------- #
# PDB handling
# --------------------------------------------------------------------------- #
def parse_pdb(text: str):
    """Return stats dict from an ESM Atlas PDB (pLDDT in B-factor, 0-1 scale)."""
    bfac = []
    residues = set()
    for line in text.splitlines():
        if not line.startswith("ATOM"):
            continue
        if line[12:16].strip() != "CA":
            continue
        try:
            b = float(line[60:66])
        except ValueError:
            continue
        try:
            resseq = int(line[22:26])
        except ValueError:
            resseq = None
        chain = line[21] if len(line) > 21 else " "
        bfac.append(b)
        if resseq is not None:
            residues.add((chain, resseq))
    if not bfac:
        raise ValueError("PDB contains no CA atoms with a numeric B-factor")
    raw_mean = statistics.fmean(bfac)
    scale = 100.0 if max(bfac) <= 1.5 else 1.0
    return {
        "n_ca": len(bfac),
        "n_res": len(residues) or len(bfac),
        "bfac_min": min(bfac),
        "bfac_max": max(bfac),
        "bfac_raw_mean": raw_mean,
        "plddt_mean": raw_mean * scale,
        "scale": scale,
    }


def write_atomic(path: Path, text: str) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)
    return path.stat().st_size


def slugify(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "species"


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ESMFold backlog for plant-virus species without AFDB models")
    ap.add_argument("--smoke", type=int, default=0, help="only fold N shortest selected proteins (sanity check)")
    ap.add_argument("--limit", type=int, default=0, help="cap the number of species processed")
    ap.add_argument("--species", action="append", default=[], help="restrict to these species (repeatable)")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--retries", type=int, default=1, help="retries per sequence (default: 1)")
    ap.add_argument("--timeout", type=float, default=120.0, help="per-request timeout seconds")
    ap.add_argument("--force", action="store_true", help="refold even when a local PDB exists")
    ap.add_argument("--dry-run", action="store_true", help="select proteins but do not call the API")
    args = ap.parse_args(argv)

    for path in (SUPPLEMENT, REF_INFO, FAA):
        if not path.exists():
            print(f"ERROR: missing input {path}", file=sys.stderr)
            return 2
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    print(f"repo root: {ROOT}")
    queue = read_queue(SUPPLEMENT)
    if args.species:
        wanted = set(args.species)
        queue = [s for s in queue if s in wanted]
    print(f"species with status=no_afdb_model: {len(queue)}")

    print("indexing Plant_Virus_proteins.faa ...", flush=True)
    faa_by_acc = parse_faa(FAA)
    n_prot = sum(len(v) for v in faa_by_acc.values())
    print(f"  accessions={len(faa_by_acc)} proteins={n_prot}")

    ref_rows = read_tsv(REF_INFO, encoding="utf-8-sig")
    ref_by_species = build_species_rows(ref_rows)
    print(f"  Ref.Info rows={len(ref_rows)} name keys={len(ref_by_species)}")

    plan = []
    for sp in queue:
        acc, protein, status, note, alternates = choose_target(sp, ref_by_species, faa_by_acc)
        plan.append(
            {
                "species": sp,
                "accession": acc,
                "protein": protein,
                "status": status,
                "note": note,
                "alternates": alternates,
            }
        )

    if args.smoke:
        selected = [p for p in plan if p["status"] == "ok"]
        selected.sort(key=lambda p: p["protein"]["length"])
        keep = {p["species"] for p in selected[: args.smoke]}
        plan = [p for p in plan if p["species"] in keep or p["status"] != "ok"]
    if args.limit:
        plan = plan[: args.limit]

    ready = [p for p in plan if p["status"] == "ok"]
    print(f"foldable: {len(ready)}  no_protein: {sum(p['status'] == 'no_protein' for p in plan)} "
          f" too_long: {sum(p['status'] == 'too_long' for p in plan)} "
          f" too_short: {sum(p['status'] == 'too_short' for p in plan)}")

    results = []
    limiter = RateLimiter(0.55)

    def run_one(item):
        sp = item["species"]
        protein = item["protein"]
        slug = slugify(sp)
        path = MODEL_DIR / f"{slug}.pdb"
        out = {
            "species": sp,
            "accession": item["accession"],
            "protein_id": protein["protein_id"],
            "protein_name": protein["protein_name"],
            "length": protein["length"],
            "model_path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "bytes": "",
            "plddt_mean": "",
            "status": "",
            "note": "",
            "_stats": None,
            "_elapsed": "",
            "_attempts": "",
            "_error": "",
        }

        if path.exists() and not args.force:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
                stats = parse_pdb(text)
                out.update(
                    bytes=path.stat().st_size,
                    plddt_mean=f"{stats['plddt_mean']:.2f}",
                    status="existing",
                    note=f"reused local model; bfactor_raw_mean={stats['bfac_raw_mean']:.4f}; residues={stats['n_res']}",
                    _stats=stats,
                )
                return out
            except Exception as exc:  # corrupt local file -> refold
                print(f"  {sp}: local model unreadable ({exc}); refolding", flush=True)

        if args.dry_run:
            out.update(status="planned", note=item["note"])
            return out

        # Primary protein first; if the API returns 4xx/5xx, try one alternate
        # <=400 aa protein from the same species exactly once (coordinator rule).
        attempts_meta = [(item["accession"], protein, args.retries, "primary")]
        for i, alt in enumerate(item.get("alternates", [])[:1], start=1):
            attempts_meta.append((alt["accession"], alt["protein"], 0, f"alternate{i}"))

        errors = []
        for acc, prot, retries, role in attempts_meta:
            print(
                f"  folding {sp} [{role}] | {acc} {prot['protein_id']} {prot['length']} aa",
                flush=True,
            )
            try:
                text, n_attempts, elapsed = fold_sequence(
                    prot["seq"], limiter, timeout=args.timeout, retries=retries
                )
                stats = parse_pdb(text)
                if stats["n_ca"] != prot["length"]:
                    raise ValueError(
                        f"PDB has {stats['n_ca']} CA residues, sequence has {prot['length']}"
                    )
                written = write_atomic(path, text)
                note = (
                    f"{item['note']}; role={role}; bfactor_raw_mean={stats['bfac_raw_mean']:.4f}; "
                    f"residues={stats['n_res']}; plddt_scale={'x100' if stats['scale'] == 100 else 'native'}"
                )
                if errors:
                    note += "; switched_after=" + " || ".join(errors)
                out.update(
                    accession=acc,
                    protein_id=prot["protein_id"],
                    protein_name=prot["protein_name"],
                    length=prot["length"],
                    bytes=written,
                    plddt_mean=f"{stats['plddt_mean']:.2f}",
                    status="downloaded",
                    note=note,
                    _stats=stats,
                    _elapsed=f"{elapsed:.1f}",
                    _attempts=str(n_attempts),
                )
                print(
                    f"    ok {written} bytes  pLDDT {stats['plddt_mean']:.1f}  ({elapsed:.0f}s, {n_attempts} attempt(s))",
                    flush=True,
                )
                return out
            except Exception as exc:  # noqa: BLE001
                msg = f"{role} {acc}/{prot['protein_id']}({prot['length']}aa): {type(exc).__name__}: {exc}"
                errors.append(msg)
                print(f"    FAILED {msg}", flush=True)

        out.update(
            status="failed",
            note=f"{item['note']}; attempts={len(errors)}; " + " | ".join(errors),
            _error=" | ".join(errors),
        )
        return out

    def record_nonfoldable(item):
        return {
            "species": item["species"],
            "accession": item["accession"],
            "protein_id": "",
            "protein_name": "",
            "length": "",
            "model_path": "",
            "bytes": "",
            "plddt_mean": "",
            "status": item["status"],
            "note": item["note"],
        }

    if ready:
        with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
            futures = {pool.submit(run_one, item): item for item in ready}
            for fut in as_completed(futures):
                results.append(fut.result())
    results.extend(record_nonfoldable(p) for p in plan if p["status"] != "ok")

    order = {sp: i for i, sp in enumerate(queue)}
    results.sort(key=lambda r: (order.get(r["species"], 10 ** 6), r["species"]))

    # ---- TSV ------------------------------------------------------------- #
    with open(OUT_TSV, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=TSV_COLS, delimiter="\t", lineterminator="\n", extrasaction="ignore"
        )
        writer.writeheader()
        writer.writerows(results)
    print(f"\nwrote {OUT_TSV.relative_to(ROOT)} ({len(results)} rows)")

    # ---- Report ---------------------------------------------------------- #
    write_report(plan, results, queue)
    print(f"wrote {REPORT_MD.relative_to(ROOT)}")

    ok = [r for r in results if r["status"] in ("downloaded", "existing")]
    failed = [r for r in results if r["status"] == "failed"]
    too_long = [r for r in results if r["status"] == "too_long"]
    no_protein = [r for r in results if r["status"] == "no_protein"]
    too_short = [r for r in results if r["status"] == "too_short"]
    plddts = [float(r["plddt_mean"]) for r in ok if r["plddt_mean"] not in ("", None)]
    print(
        f"\nSUMMARY: species={len(queue)} foldable={len(ready)} success={len(ok)} "
        f"failed={len(failed)} too_long={len(too_long)} no_protein={len(no_protein)} "
        f"too_short={len(too_short)}"
    )
    if plddts:
        print(f"pLDDT(0-100): min={min(plddts):.1f} median={statistics.median(plddts):.1f} max={max(plddts):.1f}")
    return 0


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def write_report(plan, results, queue) -> None:
    now = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    by_status = Counter(r["status"] for r in results)
    ok = [r for r in results if r["status"] in ("downloaded", "existing")]
    failed = [r for r in results if r["status"] == "failed"]
    plddts = [float(r["plddt_mean"]) for r in ok if r["plddt_mean"] not in ("", None)]
    lengths = [int(r["length"]) for r in ok if r["length"] not in ("", None)]

    # Overlap against the main structure index
    index_nuc = set()
    index_prot = set()
    index_org = []
    if INDEX_TSV.exists():
        for row in read_tsv(INDEX_TSV, encoding="utf-8"):
            acc_field = (row.get("accession") or "").strip()
            if acc_field:
                index_prot.add(acc_field)
                head = acc_field.split("_prot_")[0]
                index_nuc.add(head)
            for pid in re.split(r"[;,]\s*", (row.get("protein_ids") or "")):
                if pid.strip():
                    index_prot.add(pid.strip())
            org = (row.get("organism") or "").strip()
            if org:
                index_org.append(org.lower())

    overlap_rows = []
    for r in results:
        hit = []
        if r["accession"] and r["accession"] in index_nuc:
            hit.append("accession")
        if r["protein_id"]:
            if f"{r['accession']}_prot_{r['protein_id']}" in index_prot or r["protein_id"] in index_prot:
                hit.append("protein_id")
        overlap_rows.append((r, ",".join(hit) if hit else "none"))

    # Existing local AFDB models are a separate check
    afdb_species = set()
    afdb_dir = STRUCT_DIR / "models"
    if afdb_dir.exists():
        afdb_species = {p.name for p in afdb_dir.iterdir() if p.is_dir()}
    queued_slugs = {slugify(s) for s in queue}
    afdb_overlap = sorted(afdb_species & queued_slugs)

    def bucket_len(n):
        for lo in range(80, 400, 25):
            if lo <= n < lo + 25:
                return f"{lo}-{lo + 24}"
        return ">400"

    def bucket_plddt(p):
        for lo in range(0, 100, 10):
            if lo <= p < lo + 10:
                return f"{lo}-{lo + 9}"
        return "100"

    len_dist = Counter(bucket_len(n) for n in lengths)
    pl_dist = Counter(bucket_plddt(p) for p in plddts)

    lines = []
    lines.append("# ESMFold supplement report (structure backlog)")
    lines.append("")
    lines.append(f"- generated: {now}")
    lines.append("- endpoint: `POST https://api.esmatlas.com/foldSequence/v1/pdb/`")
    lines.append("- scope: `src/tools/coverage_audit/out/external/structure/` only; the main structure index, `src/web/site/` and `data/` were not modified")
    lines.append("")
    lines.append("## Headline")
    lines.append("")
    lines.append(f"- species in the no-AFDB queue: **{len(queue)}**")
    lines.append(f"- species with a foldable protein (80-400 aa): **{len([p for p in plan if p['status'] == 'ok'])}**")
    lines.append(f"- models obtained: **{len(ok)}** (downloaded {by_status.get('downloaded', 0)}, reused {by_status.get('existing', 0)})")
    lines.append(f"- failed API calls: **{by_status.get('failed', 0)}**")
    lines.append(f"- too_long (no protein <= 400 aa, no model faked): **{by_status.get('too_long', 0)}**")
    lines.append(f"- no_protein (species absent from the protein FASTA): **{by_status.get('no_protein', 0)}**")
    lines.append(f"- too_short (all proteins < 80 aa): **{by_status.get('too_short', 0)}**")
    lines.append("")

    lines.append("## Per-species outcome")
    lines.append("")
    lines.append("| species | accession | protein | length | pLDDT | status | in main index | note |")
    lines.append("|---|---|---|---:|---:|---|---|---|")
    for r, ov in overlap_rows:
        lines.append(
            f"| {r['species']} | {r['accession'] or '-'} | {r['protein_id'] or '-'} | "
            f"{r['length'] or '-'} | {r['plddt_mean'] or '-'} | {r['status']} | {ov} | {r['note'] or '-'} |"
        )
    lines.append("")

    lines.append("## Length distribution (models obtained)")
    lines.append("")
    if lengths:
        lines.append("| window (aa) | n |")
        lines.append("|---|---:|")
        for k in sorted(len_dist, key=lambda x: int(x.split("-")[0].replace(">", ""))):
            lines.append(f"| {k} | {len_dist[k]} |")
        lines.append("")
        lines.append(
            f"min {min(lengths)} / median {statistics.median(lengths):.0f} / max {max(lengths)} aa"
        )
    else:
        lines.append("No models obtained.")
    lines.append("")

    lines.append("## pLDDT distribution (models obtained, 0-100 scale)")
    lines.append("")
    if plddts:
        lines.append("| pLDDT bin | n |")
        lines.append("|---|---:|")
        for k in sorted(pl_dist, key=lambda x: int(x.split("-")[0])):
            lines.append(f"| {k} | {pl_dist[k]} |")
        lines.append("")
        lines.append(
            f"min {min(plddts):.1f} / mean {statistics.fmean(plddts):.1f} / "
            f"median {statistics.median(plddts):.1f} / max {max(plddts):.1f}"
        )
        lines.append("")
        lines.append(
            "ESM Atlas stores pLDDT in the PDB B-factor column on a 0-1 scale; "
            "`plddt_mean` rescales it by 100. Values are not directly comparable to "
            "AlphaFold DB per-residue pLDDT summaries, but the usual >70 / 50-70 / <50 "
            "confidence bands still apply."
        )
    else:
        lines.append("No models obtained, no pLDDT to summarize.")
    lines.append("")

    lines.append("## Overlap with the existing structure index")
    lines.append("")
    n_ov = sum(1 for _, ov in overlap_rows if ov != "none")
    lines.append(f"- queue species already represented in `src/tools/uniprot_structures/structures_index.tsv`: **{n_ov}**")
    lines.append(f"- local AlphaFold DB models under `out/external/structure/models/` for queue species: **{len(afdb_overlap)}**"
                 + (f" ({', '.join(afdb_overlap)})" if afdb_overlap else ""))
    lines.append("- the ESMFold models are new predictions for proteins that had no experimental/AFDB model; "
                 "they are not copies of index entries.")
    lines.append("")

    lines.append("## Failures and caveats")
    lines.append("")
    if failed:
        errs = Counter()
        for r in failed:
            note = r.get("note", "")
            m = re.search(r"(\w+(?:Error|Timeout)?):", note)
            errs[m.group(1) if m else "unknown"] += 1
        lines.append("| error class | n |")
        lines.append("|---|---:|")
        for k, v in errs.most_common():
            lines.append(f"| {k} | {v} |")
        lines.append("")
        lines.append(
            "Failed entries keep the selected accession/protein so a rerun retries exactly "
            "the same sequence. The script is idempotent: existing PDBs are reused."
        )
    else:
        lines.append("- no API failures in this run.")
    lines.append("")
    lines.append(
        "- single-sequence ESMFold predictions are low-throughput and should be treated as "
        "hypotheses; they are not a substitute for experimental structures."
    )
    lines.append("- no truncation was performed: sequences longer than 400 aa were skipped "
                 "as `too_long` rather than folded as fragments.")
    lines.append("")

    lines.append("## Suggested next steps")
    lines.append("")
    if by_status.get("failed"):
        lines.append("1. Rerun `python -I src/tools/coverage_audit/supplement/esmfold_backlog.py` once the "
                     "ESM Atlas endpoint recovers; finished models are skipped and only failures are retried.")
    else:
        lines.append("1. Keep `esmfold_supplement.tsv` as the provenance table for these models and "
                     "join it into the structure coverage report.")
    if by_status.get("no_protein"):
        lines.append("2. For `no_protein` species, fetch the missing genomes/proteins into "
                     "`Plant_Virus_proteins.faa` (or fold from a RefSeq CDS translation) before retrying.")
    if by_status.get("too_long"):
        lines.append("3. For `too_long` species, split the polyprotein into domain-sized constructs "
                     "(<= 400 aa) and fold each domain separately, recording the construct coordinates.")
    lines.append("4. Optionally run a second model (e.g. ColabFold/AF3) for the low-pLDDT cases "
                 "and report agreement between the two predictions.")
    lines.append("")

    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(main())

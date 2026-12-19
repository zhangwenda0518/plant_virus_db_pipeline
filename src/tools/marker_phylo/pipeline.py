#!/usr/bin/env python3
"""Plant-virus marker-gene phylogenetic pipeline (server side).

Flow
----
1. Validate input FASTA (nucleotide or protein; nucleotide inputs are six-frame
   translated into ORFs).
2. DIAMOND blastp against the prebuilt plant-virus marker reference DB.
3. Filter hits with BOTH query and subject coverage >= mcov and identity >= mpident;
   keep the best ORF/ref hit per (query, marker).
4. For each marker: take the genus-balanced reference panel (cached pre-aligned),
   add the query marker sequences with `mafft --add`, optionally trimAl.
5. Concatenate markers in AND mode (intersection: sequences carrying every
   selected marker) and OR mode (union: missing marker blocks padded with gaps).
6. Infer protein trees with FastTree (-lg) and emit marker hits, coverage matrix,
   alignments, Newick trees, overlay JSON for Archaeopteryx and a manifest.

Everything is plain Python + external MAFFT / trimAl / FastTree / DIAMOND so the
same module runs locally for tests and on the production Flask job service.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("PVDB_ROOT", str(HERE.parent.parent.parent)))
DATA_DIR = Path(os.environ.get("MARKER_DATA_DIR", str(HERE / "data")))
JOBS_DIR = Path(os.environ.get(
    "MARKER_JOBS_DIR",
    "/opt/plant_virus_db/marker_phylo/jobs" if Path("/opt/plant_virus_db").is_dir()
    else str(HERE / "jobs"),
))
CACHE_DIR = Path(os.environ.get("MARKER_CACHE_DIR", str(JOBS_DIR.parent / "cache")))


def _bin(env: str, *names: str, fallbacks: tuple[str, ...] = ()) -> str:
    v = os.environ.get(env)
    if v:
        return v
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    for p in fallbacks:
        if Path(p).exists():
            return p
    return names[0]


DIAMOND = _bin("MARKER_DIAMOND", "diamond", fallbacks=("/usr/local/bin/diamond",))
MAFFT = _bin("MARKER_MAFFT", "mafft", fallbacks=("/opt/miniconda3/bin/mafft", "/usr/bin/mafft"))
TRIMAL = _bin("MARKER_TRIMAL", "trimal", fallbacks=("/opt/miniconda3/bin/trimal", "/usr/bin/trimal"))
FASTTREE = _bin("MARKER_FASTTREE", "FastTree", "fasttree",
                fallbacks=("/usr/local/bin/FastTree", "/usr/bin/fasttree"))
IQTREE = _bin("MARKER_IQTREE", "iqtree2", "iqtree")

ENGINE_VERSION = "1.0.0"

MARKER_LABELS = {
    "RdRp": "RdRp", "Rep": "Rep", "RT": "RT", "CP": "CP", "MP": "MP",
    "N": "N", "P": "P", "M": "M", "G": "G", "HSP70": "HSP70h",
    "Hel": "Hel", "Pro": "Pro", "TGB": "TGB", "Polyprotein": "Polyprotein",
}

# Standard genetic code
_BASES = "TCAG"
_AA = "FFLLSSSSYY**CC*WLLLLPPPPHHQQRRRRIIIMTTTTNNKKSSRRVVVVAAAADDEEGGGG"
CODON_TABLE = {}
_i = 0
for _b1 in _BASES:
    for _b2 in _BASES:
        for _b3 in _BASES:
            CODON_TABLE[_b1 + _b2 + _b3] = _AA[_i]
            _i += 1
_COMP = str.maketrans("ACGTUNRYKMSWBDHVacgtunrykmswbdhv", "TGCAANYRMKSWVHDBtgcaanyrmkswvhdb")


# ---------------------------------------------------------------------------
# small utilities
# ---------------------------------------------------------------------------
def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sanitize_id(text: str, max_len: int = 48) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text or "")).strip("_")
    if not value:
        value = "seq"
    return value[:max_len]


def read_fasta_text(text: str) -> list[dict]:
    records = []
    header = None
    chunks: list[str] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(">"):
            if header is not None:
                records.append({"id": header, "seq": "".join(chunks).upper()})
            header = line[1:].strip().split()[0] if line[1:].strip() else f"seq{len(records) + 1}"
            chunks = []
        elif header is not None:
            chunks.append(re.sub(r"\s+", "", line))
    if header is not None:
        records.append({"id": header, "seq": "".join(chunks).upper()})
    return records


def write_fasta(path: Path, records: list[tuple[str, str]], width: int = 80) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for name, seq in records:
            fh.write(">" + name + "\n")
            for i in range(0, len(seq), width):
                fh.write(seq[i:i + width] + "\n")


def parse_fasta_file(path: Path) -> list[tuple[str, str]]:
    out = []
    name = None
    chunks: list[str] = []
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if name is not None:
                    out.append((name, "".join(chunks).upper()))
                name = line[1:].strip().split()[0]
                chunks = []
            elif name is not None:
                chunks.append(line)
    if name is not None:
        out.append((name, "".join(chunks).upper()))
    return out


def is_nucleotide(seq: str) -> bool:
    letters = [c for c in seq.upper() if c.isalpha()]
    if not letters:
        return True
    nuc = sum(1 for c in letters if c in "ACGTUN")
    return nuc / len(letters) >= 0.90


def reverse_complement(seq: str) -> str:
    return seq.translate(_COMP)[::-1]


def translate(seq: str) -> str:
    aa = []
    for i in range(0, len(seq) - 2, 3):
        aa.append(CODON_TABLE.get(seq[i:i + 3], "X"))
    return "".join(aa)


def translate_orfs(seq: str, min_aa: int) -> list[dict]:
    """Six-frame ORFs trimmed to the first M when that leaves >= min_aa."""
    seq = re.sub(r"[^A-Za-z]", "", seq.upper())
    orfs = []
    n = len(seq)
    for strand, s in (("+", seq), ("-", reverse_complement(seq))):
        for frame in range(3):
            usable = n - frame
            if usable < 3:
                continue
            usable -= usable % 3
            peptide = translate(s[frame:frame + usable])
            cursor = 0
            for frag in peptide.split("*"):
                flen = len(frag)
                if flen >= min_aa:
                    mpos = frag.find("M")
                    if 0 <= mpos and flen - mpos >= min_aa:
                        start_aa, pep = mpos, frag[mpos:]
                    else:
                        start_aa, pep = 0, frag
                    nt0 = frame + start_aa * 3
                    nt1 = frame + (start_aa + len(pep)) * 3
                    if strand == "+":
                        start, end = nt0 + 1, nt1
                    else:
                        start, end = n - nt1 + 1, n - nt0
                    orfs.append({
                        "strand": strand, "frame": frame,
                        "start": start, "end": end,
                        "aa": pep, "aa_len": len(pep),
                    })
                cursor += flen + 1
    # longest first, then genomic position for deterministic ordering
    orfs.sort(key=lambda o: (-o["aa_len"], o["start"], o["strand"]))
    return orfs


def load_catalog() -> dict:
    with (DATA_DIR / "catalog.json").open(encoding="utf-8") as fh:
        return json.load(fh)


def load_ref_meta() -> list[dict]:
    path = DATA_DIR / "marker_ref.meta.tsv"
    rows = []
    with path.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            for key in ("start", "end", "genome_length", "aa_len", "is_refseq", "in_panel"):
                try:
                    r[key] = int(float(r.get(key) or 0))
                except ValueError:
                    r[key] = 0
            rows.append(r)
    return rows


def load_ref_sequences(ids: set[str]) -> dict[str, str]:
    """Stream marker_ref.faa and return only the requested ref ids."""
    out: dict[str, str] = {}
    name = None
    chunks: list[str] = []
    with (DATA_DIR / "marker_ref.faa").open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name in ids:
                    out[name] = "".join(chunks)
                name = line[1:].strip().split()[0]
                chunks = []
            elif name is not None:
                chunks.append(line.strip())
    if name in ids:
        out[name] = "".join(chunks)
    return out


def pick_ref_panel(rows: list[dict], max_refs: int) -> list[dict]:
    by_genus: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_genus[r.get("genus") or "Unclassified"].append(r)
    for g in by_genus:
        by_genus[g].sort(key=lambda r: (r.get("species", ""), r.get("accession", "")))
    order = sorted(by_genus, key=lambda g: (-len(by_genus[g]), g))
    idx = {g: 0 for g in order}
    picked: list[dict] = []
    while len(picked) < max_refs:
        progressed = False
        for g in order:
            if idx[g] < len(by_genus[g]):
                picked.append(by_genus[g][idx[g]])
                idx[g] += 1
                progressed = True
                if len(picked) >= max_refs:
                    break
        if not progressed:
            break
    return picked


def run(cmd: list[str], *, cwd: Optional[Path] = None, stdin_text: Optional[str] = None,
        timeout: int = 1800) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, cwd=str(cwd) if cwd else None, input=stdin_text,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout,
    )


def _version_line(cmd: list[str]) -> str:
    try:
        p = run(cmd, timeout=20)
        text = (p.stdout or p.stderr or "").strip().splitlines()
        return text[0].strip() if text else ""
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------
class PipelineError(Exception):
    pass


def run_job(job_dir: Path, params: dict,
            progress: Optional[Callable[[int, str, str], None]] = None) -> dict:
    """Run one marker-tree job inside job_dir and return the result dict."""
    def step(pct: int, stage: str, msg: str = "") -> None:
        if progress:
            try:
                progress(pct, stage, msg)
            except Exception:
                pass

    job_dir = Path(job_dir)
    work = job_dir / "work"
    out_dir = job_dir / "output"
    work.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()

    lang = "zh" if str(params.get("lang") or "").lower() == "zh" else "en"

    def M(en, zh):
        return zh if lang == "zh" else en

    fasta_text = str(params.get("fasta") or "")
    if not fasta_text.strip():
        raise PipelineError(M("Input FASTA is empty.", "输入 FASTA 为空。"))
    if len(fasta_text.encode("utf-8")) > 2_000_000:
        raise PipelineError(M("FASTA exceeds the 2 MB limit.", "FASTA 超过 2 MB 上限。"))
    records = read_fasta_text(fasta_text)
    if not records:
        raise PipelineError(M("No FASTA records were parsed.", "未解析到 FASTA 记录。"))
    max_seqs = int((load_catalog().get("limits") or {}).get("max_sequences") or 50)
    if len(records) > max_seqs:
        raise PipelineError(M(f"Sequence count {len(records)} exceeds the limit {max_seqs}.",
                              f"序列数 {len(records)} 超过上限 {max_seqs}。"))

    family = str(params.get("family") or "auto").strip()
    genus = str(params.get("genus") or "").strip()
    catalog = load_catalog()
    families = catalog.get("families") or {}
    if family != "auto" and family not in families:
        raise PipelineError(M(f"Unknown family: {family}", f"未知科名: {family}"))

    mcov = float(params.get("mcov") if params.get("mcov") not in (None, "") else 50)
    mpident = float(params.get("mpident") if params.get("mpident") not in (None, "") else 25)
    min_len = int(params.get("min_len") if params.get("min_len") not in (None, "") else 500)
    min_orf_aa = int(params.get("min_orf_aa") if params.get("min_orf_aa") not in (None, "") else 60)
    concat_mode = str(params.get("concat_mode") or "and").lower()
    if concat_mode not in ("and", "or", "both"):
        concat_mode = "and"
    trim_mode = str(params.get("trim") or "trimal_automated1").lower()
    if trim_mode not in ("trimal_automated1", "trimal_gt", "none"):
        trim_mode = "trimal_automated1"
    tree_method = str(params.get("tree_method") or "fasttree").lower()
    if tree_method not in ("fasttree", "iqtree"):
        tree_method = "fasttree"
    max_refs = int(params.get("max_refs") if params.get("max_refs") not in (None, "") else 60)
    max_refs = max(10, min(150, max_refs))
    input_type = str(params.get("input_type") or "auto").lower()
    threads = int(params.get("threads") or 2)
    threads = max(1, min(8, threads))
    selected_markers = [str(m).strip() for m in (params.get("markers") or []) if str(m).strip()]
    selected_markers = selected_markers[:8]

    # ---- 1. filter length + ORF translation ------------------------------
    step(5, "prepare", M(f"Checking {len(records)} input sequence(s)", f"校验 {len(records)} 条输入序列"))
    kept = []
    filtered = []
    for r in records:
        s = re.sub(r"[^A-Za-z*-]", "", r["seq"])
        if len(s) < min_len:
            filtered.append({"query_id": r["id"], "reason": f"序列长度 {len(s)} < 最小长度 {min_len}"})
            continue
        kept.append({"id": r["id"], "seq": s})
    if not kept:
        raise PipelineError(M(f"All sequences are shorter than the minimum length {min_len} bp/aa.",
                              f"所有序列均短于最小长度 {min_len} bp/aa。"))

    orfs: list[dict] = []
    genome_meta: dict[str, dict] = {}
    for gi, rec in enumerate(kept, 1):
        gid = f"Q{gi:03d}"
        seq = rec["seq"]
        nuc = (input_type == "nucleotide") or (input_type == "auto" and is_nucleotide(seq))
        genome_meta[gid] = {
            "gid": gid, "query_id": rec["id"], "length": len(seq),
            "molecule": "nucleotide" if nuc else "protein",
        }
        if nuc:
            found = translate_orfs(seq, min_orf_aa)
            if not found:
                found = translate_orfs(seq, max(20, min_orf_aa // 2))
                if found:
                    for o in found:
                        o["aa_len"] = len(o["aa"])
            for oi, o in enumerate(found, 1):
                oid = f"{gid}__orf{oi:04d}"
                orfs.append({"qseqid": oid, "gid": gid, "aa": o["aa"], **{k: o[k] for k in ("strand", "frame", "start", "end", "aa_len")}})
        else:
            aa = seq.replace("*", "")
            orfs.append({
                "qseqid": f"{gid}__orf0001", "gid": gid, "aa": aa,
                "strand": "+", "frame": 0, "start": 1, "end": len(aa) * 3, "aa_len": len(aa),
            })
    if not orfs:
        raise PipelineError(M("No ORF passed the minimum length during six-frame translation; lower the minimum ORF length or check the input sequence.",
                              "六框翻译未得到长度达标的 ORF，请降低最小 ORF 长度或检查输入序列。"))

    query_faa = work / "query_orfs.faa"
    write_fasta(query_faa, [(o["qseqid"], o["aa"]) for o in orfs])
    orf_by_id = {o["qseqid"]: o for o in orfs}

    # ---- 2. DIAMOND search ----------------------------------------------
    step(15, "marker_search", M(f"DIAMOND blastp search on {len(orfs)} ORFs", f"DIAMOND blastp 检索 {len(orfs)} 个 ORF"))
    faa_path = DATA_DIR / "marker_ref.faa"
    db_base = DATA_DIR / "marker_ref"
    dmnd = DATA_DIR / "marker_ref.dmnd"
    if not faa_path.exists():
        raise PipelineError(M("marker_ref.faa is missing; run build_ref_db.py first.",
                              "marker_ref.faa 不存在，请先运行 build_ref_db.py。"))
    if not dmnd.exists() or dmnd.stat().st_mtime < faa_path.stat().st_mtime:
        p = run([DIAMOND, "makedb", "--in", str(faa_path), "-d", str(db_base), "--quiet", "--threads", "2"], timeout=600)
        if p.returncode != 0 or not dmnd.exists():
            raise PipelineError(M("DIAMOND makedb failed: ", "DIAMOND makedb 失败: ") + (p.stderr or p.stdout)[-500:])

    hits_tsv = work / "diamond_hits.tsv"
    p = run([
        DIAMOND, "blastp", "--query", str(query_faa), "--db", str(db_base),
        "--out", str(hits_tsv), "--outfmt",
        "6", "qseqid", "sseqid", "pident", "length", "qlen", "slen", "evalue",
        "bitscore", "qstart", "qend", "sstart", "send",
        "--evalue", "1e-3", "--max-target-seqs", "500", "--threads", str(threads), "--quiet",
    ], timeout=1200)
    if p.returncode != 0:
        raise PipelineError(M("DIAMOND blastp failed: ", "DIAMOND blastp 失败: ") + (p.stderr or p.stdout)[-500:])

    meta_rows = load_ref_meta()
    meta_by_id = {r["ref_id"]: r for r in meta_rows}

    # parse raw passing hits, grouped by family for auto-detection
    raw_hits: list[dict] = []
    with hits_tsv.open(encoding="utf-8") as fh:
        for line in fh:
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 8:
                continue
            try:
                qseqid, sseqid = cols[0], cols[1]
                pident = float(cols[2]); aln_len = int(float(cols[3]))
                qlen = int(float(cols[4])); slen = int(float(cols[5]))
                evalue = float(cols[6]); bitscore = float(cols[7])
                qstart = int(float(cols[8])); qend = int(float(cols[9]))
            except (ValueError, IndexError):
                continue
            ref = meta_by_id.get(sseqid)
            orf = orf_by_id.get(qseqid)
            if ref is None or orf is None:
                continue
            qstart = max(1, min(qstart, qend)); qend = max(qstart, min(qend, qlen))
            qcov = min(100.0, 100.0 * aln_len / max(1, qlen))
            scov = min(100.0, 100.0 * aln_len / max(1, slen))
            # Strict rule: both query and reference coverage >= mcov.
            # Exception for polyprotein queries (e.g. Potyviridae/Secoviridae):
            # when the query ORF is much longer than the marker reference, a
            # locally covered reference (scov >= mcov) identifies the embedded
            # marker; only the aligned marker slice is used for the tree.
            strict = (qcov >= mcov and scov >= mcov)
            embedded = (scov >= mcov and qlen >= 1.5 * max(1, slen))
            if pident < mpident or not (strict or embedded):
                continue
            aa_seq = orf.get("aa", "")
            pep = aa_seq[qstart - 1:qend] if aa_seq else ""
            if len(pep) < 20:
                continue
            if orf.get("strand") == "-":
                ghigh = orf["end"] - (qstart - 1) * 3
                glow = orf["end"] - qend * 3 + 1
            else:
                glow = orf["start"] + (qstart - 1) * 3
                ghigh = orf["start"] + qend * 3 - 1
            raw_hits.append({
                "qseqid": qseqid, "gid": orf["gid"], "ref_id": sseqid,
                "family": ref["family"], "marker": ref["marker"],
                "pident": pident, "aln_len": aln_len, "qlen": qlen, "slen": slen,
                "qcov": qcov, "scov": scov, "evalue": evalue, "bitscore": bitscore,
                "qstart": qstart, "qend": qend, "pep": pep,
                "gene_start": glow, "gene_end": ghigh, "gene_strand": orf.get("strand", "+"),
                "embedded": embedded and not strict,
                "orf": orf, "ref": ref,
            })

    # ---- 3. choose family / markers and best hit per (query, marker) ----
    if family == "auto":
        fam_votes: dict[str, dict] = defaultdict(lambda: {"pairs": set(), "hits": 0, "score": 0.0})
        for h in raw_hits:
            v = fam_votes[h["family"]]
            v["pairs"].add((h["gid"], h["marker"]))
            v["hits"] += 1
            v["score"] += h["bitscore"]
        if not fam_votes:
            raise PipelineError(M("DIAMOND found no marker hits; check the sequence/family or lower mcov/mpident.",
                                  "DIAMOND 未找到任一 marker 命中；请检查序列、科选择或降低 mcov/mpident。"))
        family = sorted(fam_votes, key=lambda f: (-len(fam_votes[f]["pairs"]), -fam_votes[f]["score"], f))[0]
        auto_family = True
    else:
        auto_family = False

    fam_info = families.get(family, {})
    if genus and family != "auto":
        known_genera = {g.get("genus") for g in fam_info.get("genera", [])}
        if genus not in known_genera:
            warnings_pre = [f"属 {genus} 不在 {family} 的属列表中，已忽略属筛选。"]
            genus = ""
        else:
            warnings_pre = []
    else:
        warnings_pre = []
    avail_markers = [m["id"] for m in fam_info.get("markers", [])]
    default_markers = list(fam_info.get("default_markers") or [])
    if selected_markers:
        markers = [m for m in selected_markers if m in avail_markers]
        invalid = [m for m in selected_markers if m not in avail_markers]
    else:
        markers = [m for m in default_markers if m in avail_markers]
        invalid = []
    if not markers:
        # fall back to markers that actually have hits for this family
        hit_markers = [m for m in avail_markers if any(h["family"] == family and h["marker"] == m for h in raw_hits)]
        markers = hit_markers[:3]
    if not markers:
        raise PipelineError(M(f"Family {family} has no available marker protein hits (or no protein marker references for this family).",
                              f"科 {family} 没有可用的 marker 蛋白命中（或该科无蛋白 marker 参考）。"))

    best: dict[tuple[str, str], dict] = {}
    for h in raw_hits:
        if h["family"] != family or h["marker"] not in markers:
            continue
        key = (h["gid"], h["marker"])
        cur = best.get(key)
        if cur is None or (h["bitscore"], h["pident"], h["aln_len"]) > (cur["bitscore"], cur["pident"], cur["aln_len"]):
            best[key] = h

    # marker coverage stats
    coverage = {
        "queries": [genome_meta[f"Q{i:03d}"]["query_id"] for i in range(1, len(kept) + 1)],
        "gids": [f"Q{i:03d}" for i in range(1, len(kept) + 1)],
        "markers": markers,
        "matrix": {},
    }
    for gi, gid in enumerate(coverage["gids"]):
        qid = genome_meta[gid]["query_id"]
        row = {}
        for m in markers:
            h = best.get((gid, m))
            row[m] = None if h is None else {
                "pident": round(h["pident"], 1), "qcov": round(h["qcov"], 1),
                "scov": round(h["scov"], 1), "evalue": h["evalue"],
                "embedded_polyprotein": bool(h.get("embedded")),
                "ref_accession": h["ref"]["accession"],
                "ref_species": h["ref"]["species"], "ref_genus": h["ref"]["genus"],
                "product": h["ref"]["product"],
            }
        coverage["matrix"][qid] = row

    warnings: list[str] = list(warnings_pre)
    if invalid:
        warnings.append(M("Markers unavailable in this family were ignored: ", "以下 marker 在该科不可用，已忽略: ") + ", ".join(invalid))
    no_hit_markers = [m for m in markers if not any(best.get((g, m)) for g in coverage["gids"])]
    if no_hit_markers:
        warnings.append(M("Markers with no hit in this query set: ", "以下 marker 在本次查询中没有命中: ") + ", ".join(no_hit_markers))
    queries_with_any = [g for g in coverage["gids"] if any(best.get((g, m)) for m in markers)]
    queries_no_hit = [genome_meta[g]["query_id"] for g in coverage["gids"] if g not in queries_with_any]
    if queries_no_hit:
        warnings.append(M("Queries with no marker passing thresholds: ", "以下查询序列没有任何 marker 通过阈值: ") + ", ".join(queries_no_hit))

    # ---- 4. per-marker alignment (cached reference alignment + mafft --add)
    step(35, "align", M(f"Aligning {len(markers)} marker(s) with MAFFT", f"比对 {len(markers)} 个 marker（MAFFT）"))
    (out_dir / "alignments").mkdir(parents=True, exist_ok=True)
    cache_dir = CACHE_DIR / "ref_aln"
    cache_dir.mkdir(parents=True, exist_ok=True)

    # display names for queries and refs
    display: dict[str, str] = {}
    used_labels: set[str] = set()
    for gi, gid in enumerate(coverage["gids"], 1):
        base = "Q_" + sanitize_id(genome_meta[gid]["query_id"], 40)
        label = base
        k = 2
        while label in used_labels:
            label = f"{base}_{k}"; k += 1
        used_labels.add(label)
        display[gid] = label

    def ref_label(ref: dict) -> str:
        base = f"{sanitize_id(ref['accession'], 28)}_{sanitize_id(ref.get('genus') or 'Unclassified', 18)}"
        label = base
        k = 2
        while label in used_labels:
            label = f"{base}_{k}"; k += 1
        used_labels.add(label)
        return label

    marker_alignments: dict[str, dict] = {}
    ref_panel_used: dict[str, list[dict]] = {}
    for m in markers:
        step_msg = f"marker {m}: 构建参考面板"
        ref_candidates = [r for r in meta_rows if r["family"] == family and r["marker"] == m]
        if genus:
            genus_candidates = [r for r in ref_candidates if r.get("genus") == genus]
            if len(genus_candidates) >= 3:
                ref_candidates = genus_candidates
            else:
                warnings.append(M(f"Genus {genus} has fewer than 3 reference sequences for marker {m}; using the family-level panel.",
                                  f"属 {genus} 在 marker {m} 的参考序列不足 3 条，已回退到全科参考面板。"))
        panel = pick_ref_panel(ref_candidates, max_refs)
        # include reference hits not in the panel
        hit_refs = {}
        for gid in coverage["gids"]:
            h = best.get((gid, m))
            if h:
                hit_refs[h["ref_id"]] = h["ref"]
        panel_ids = {r["ref_id"] for r in panel}
        extra_refs = [hit_refs[rid] for rid in sorted(hit_refs) if rid not in panel_ids]
        all_refs = panel + extra_refs
        ref_panel_used[m] = panel
        ref_seqs = load_ref_sequences({r["ref_id"] for r in all_refs})
        panel_refs = [r for r in all_refs if r["ref_id"] in panel_ids]
        extra_refs_list = [r for r in all_refs if r["ref_id"] not in panel_ids]

        ref_panel_fa = work / f"{m}.panel.fa"
        write_fasta(ref_panel_fa, [(r["ref_id"], ref_seqs[r["ref_id"]]) for r in panel_refs])

        # cache key includes panel membership and reference DB version
        db_sig = f"{faa_path.stat().st_size}:{int(faa_path.stat().st_mtime)}"
        panel_sig = sha256_text(",".join(r["ref_id"] for r in panel_refs))[:10]
        cache_key = f"{sanitize_id(family)}__{m}__{max_refs}__{panel_sig}__{db_sig}__v2"
        cached_ref_aln = cache_dir / (cache_key + ".aln.fa")

        if len(panel_refs) >= 2:
            if not cached_ref_aln.exists():
                tmp = cache_dir / (cache_key + f".tmp{os.getpid()}.fa")
                if len(panel_refs) == 1:
                    shutil.copyfile(ref_panel_fa, tmp)
                else:
                    p = run([MAFFT, "--retree", "2", "--maxiterate", "0", "--quiet", "--thread", str(threads), str(ref_panel_fa)], timeout=600)
                    if p.returncode != 0 or ">" not in p.stdout:
                        raise PipelineError(M(f"MAFFT reference-panel alignment failed ({m}): ", f"MAFFT 参考面板比对失败 ({m}): ") + (p.stderr or '')[-400:])
                    tmp.write_text(p.stdout, encoding="utf-8")
                os.replace(tmp, cached_ref_aln)
            base_aln = parse_fasta_file(cached_ref_aln)
        else:
            base_aln = []

        # sequences to add: query ORF sequences + extra reference hits
        add_records = []
        for gid in coverage["gids"]:
            h = best.get((gid, m))
            if h:
                add_records.append((gid, h["pep"]))
        for r in extra_refs_list:
            add_records.append((r["ref_id"], ref_seqs[r["ref_id"]]))

        if base_aln and add_records:
            add_fa = work / f"{m}.add.fa"
            write_fasta(add_fa, add_records)
            aln_out = work / f"{m}.aligned.fa"
            p = run([MAFFT, "--retree", "2", "--maxiterate", "0", "--quiet", "--thread", str(threads), "--add", str(add_fa), str(cached_ref_aln)],
                    timeout=600)
            if p.returncode != 0 or ">" not in p.stdout:
                # fallback: align combined sequences from scratch
                comb = [tuple(x) for x in base_aln] + add_records
                comb_fa = work / f"{m}.combined.fa"
                write_fasta(comb_fa, comb)
                p = run([MAFFT, "--retree", "2", "--maxiterate", "0", "--quiet", "--thread", str(threads), str(comb_fa)], timeout=600)
                if p.returncode != 0 or ">" not in p.stdout:
                    raise PipelineError(M(f"MAFFT --add/auto failed ({m}): ", f"MAFFT --add/auto 失败 ({m}): ") + (p.stderr or '')[-400:])
            aln_out.write_text(p.stdout, encoding="utf-8")
            raw_aln = parse_fasta_file(aln_out)
        elif not base_aln:
            comb_fa = work / f"{m}.combined.fa"
            write_fasta(comb_fa, add_records)
            if len(add_records) >= 2:
                p = run([MAFFT, "--retree", "2", "--maxiterate", "0", "--quiet", "--thread", str(threads), str(comb_fa)], timeout=600)
                if p.returncode != 0 or ">" not in p.stdout:
                    raise PipelineError(M(f"MAFFT failed ({m}): ", f"MAFFT 失败 ({m}): ") + (p.stderr or '')[-400:])
                aln_out = work / f"{m}.aligned.fa"
                aln_out.write_text(p.stdout, encoding="utf-8")
            else:
                aln_out = comb_fa
            raw_aln = parse_fasta_file(aln_out)
        else:
            # no query/extra sequences: keep the cached reference alignment
            aln_out = work / f"{m}.aligned.fa"
            aln_out.write_text(cached_ref_aln.read_text(encoding="utf-8"), encoding="utf-8")
            raw_aln = base_aln

        if len(raw_aln) < 2:
            warnings.append(M(f"Marker {m} alignment has fewer than 2 sequences; skipped it in concatenation.",
                              f"marker {m} 比对序列不足 2 条，已跳过该 marker 的拼接。"))
            continue

        # trim
        trimmed = raw_aln
        trim_file = out_dir / "alignments" / f"{m}.trimmed.fa"
        if trim_mode != "none" and len(raw_aln) >= 2:
            trim_tmp = work / f"{m}.trimmed.fa"
            if trim_mode == "trimal_automated1":
                tcmd = [TRIMAL, "-in", str(aln_out), "-out", str(trim_tmp), "-automated1"]
            else:
                tcmd = [TRIMAL, "-in", str(aln_out), "-out", str(trim_tmp), "-gt", "0.8", "-st", "0.005"]
            p = run(tcmd, timeout=600)
            if p.returncode == 0 and trim_tmp.exists():
                parsed = parse_fasta_file(trim_tmp)
                raw_ids = {n for n, _ in raw_aln}
                parsed = [(n, sq) for n, sq in parsed if n in raw_ids]
                # trimAl drops sequences that become all-gap; that is normal.
                if len(parsed) >= 2 and parsed and len(parsed[0][1]) >= 10:
                    trimmed = parsed
                else:
                    warnings.append(M(f"trimAl result for marker {m} is too short (<10 columns or <2 sequences); fell back to the untrimmed alignment.",
                                      f"trimAl 对 marker {m} 的结果过短（<10 列或 <2 条），已回退到未修剪比对。"))
            else:
                warnings.append(M(f"trimAl failed for marker {m}; fell back to the untrimmed alignment.",
                                  f"trimAl 对 marker {m} 运行失败，已回退到未修剪比对。"))
        # ensure equal length
        if not trimmed or len({len(s) for _, s in trimmed}) != 1:
            if raw_aln and len({len(s) for _, s in raw_aln}) == 1:
                trimmed = raw_aln
            else:
                raise PipelineError(M(f"Marker {m} alignment lengths are inconsistent.", f"marker {m} 比对结果长度不一致。"))
        write_fasta(trim_file, trimmed)
        marker_alignments[m] = {
            "records": trimmed, "length": len(trimmed[0][1]),
            "n_ref_panel": len(panel_refs), "n_extra_ref": len(extra_refs_list),
        }

    if not marker_alignments:
        raise PipelineError(M("No marker alignment succeeded.", "没有成功比对的 marker。"))

    aln_markers = [m for m in markers if m in marker_alignments]

    # Reference units: concatenate markers by reference species so that a
    # reference genome/species present in several marker alignments is one
    # tip (not one tip per marker protein).
    unit_rows: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    unit_of_ref: dict[str, str] = {}
    unit_key: dict[tuple[str, str], str] = {}
    unit_alignments: dict[str, list[tuple[str, str]]] = {}
    for m in aln_markers:
        converted = []
        seen_units = set()
        for rid, seq in marker_alignments[m]["records"]:
            if rid in genome_meta:
                unit = rid
            elif rid in meta_by_id:
                row = meta_by_id[rid]
                key = (row["family"], row["species"])
                unit = unit_key.get(key)
                if unit is None:
                    unit = f"SP{len(unit_key) + 1:05d}"
                    unit_key[key] = unit
                unit_of_ref[rid] = unit
                if not any(rm == m and rr["ref_id"] == rid for rm, rr in unit_rows[unit]):
                    unit_rows[unit].append((m, row))
            else:
                unit = sanitize_id(rid)
            if unit in seen_units:
                continue
            seen_units.add(unit)
            converted.append((unit, seq))
        unit_alignments[m] = converted

    all_tree_ids = []
    seen_ids = set()
    for m in aln_markers:
        for n, _ in unit_alignments[m]:
            if n not in seen_ids:
                seen_ids.add(n); all_tree_ids.append(n)

    # Display labels for every unit: queries already have Q_* labels from
    # above; reference species units get <accession>_<genus> from their first
    # marker row (shared by AND tree, OR tree and the overlay).
    for unit in sorted(all_tree_ids):
        if unit in display:
            continue
        rows = unit_rows.get(unit) or []
        if not rows:
            display[unit] = sanitize_id(unit, 40)
            continue
        r = rows[0][1]
        base = f"{sanitize_id(r['accession'], 26)}_{sanitize_id(r.get('genus') or 'Unclassified', 16)}"
        lab = base; k = 2
        while lab in used_labels:
            lab = f"{base}_{k}"; k += 1
        used_labels.add(lab)
        display[unit] = lab

    # ---- 5. concatenation AND / OR --------------------------------------
    step(60, "concatenate", M("Concatenating AND / OR matrices", "拼接 AND / OR 矩阵"))

    def concat(mode: str) -> Optional[dict]:
        if mode == "and":
            id_sets = [set(n for n, _ in unit_alignments[m]) for m in aln_markers]
            common = set.intersection(*id_sets) if id_sets else set()
            ids = [n for n in all_tree_ids if n in common]
            if not ids:
                return None
        else:
            ids = list(all_tree_ids)
        recs_by_m = {m: dict(unit_alignments[m]) for m in aln_markers}
        lengths = {m: marker_alignments[m]["length"] for m in aln_markers}
        total_cols = sum(lengths[m] for m in aln_markers)
        seq_map = {}
        gap_cols = 0
        for i in ids:
            parts = []
            for m in aln_markers:
                if i in recs_by_m[m]:
                    parts.append(recs_by_m[m][i])
                else:
                    parts.append("-" * lengths[m])
                    gap_cols += lengths[m]
            seq_map[i] = "".join(parts)
        if not seq_map:
            return None
        return {
            "mode": mode, "ids": ids,
            "labels": {i: display[i] for i in ids}, "seqs": seq_map,
            "length": total_cols,
            "gap_fraction": gap_cols / max(1, total_cols * len(ids)),
        }

    concat_variants: dict[str, dict] = {}
    if concat_mode in ("and", "both"):
        c = concat("and")
        if c:
            concat_variants["and"] = c
        else:
            warnings.append(M("AND intersection is empty: no sequence carries every selected marker; AND tree skipped — use OR mode.",
                              "AND 模式交集为空：没有序列同时具备所选全部 marker；已跳过 AND 树，请改用 OR 模式。"))
    if concat_mode in ("or", "both"):
        c = concat("or")
        if c:
            concat_variants["or"] = c
            if c["gap_fraction"] > 0.35:
                warnings.append(M(f"OR-mode gap fraction is high ({c['gap_fraction']*100:.0f}%): padding missing markers with gaps inflates the alignment and reduces topological comparability; prefer AND mode or fewer markers.",
                                  f"OR 模式 gap 占比 {c['gap_fraction']*100:.0f}% 偏高：补齐缺失 marker 的 gap 会膨胀比对并降低拓扑可比性，建议优先采用 AND 模式或减少 marker 数。"))

    if not concat_variants:
        raise PipelineError(M("No sequences remain after AND/OR concatenation (check marker coverage of the queries or use OR mode).",
                              "AND/OR 拼接后没有可用序列（请检查输入序列的 marker 覆盖或改用 OR 模式）。"))

    # ---- 6. trees --------------------------------------------------------
    step(75, "tree", M("Building trees with FastTree / IQ-TREE", "FastTree / IQ-TREE 建树"))
    trees: dict[str, Optional[str]] = {}
    tree_files: dict[str, Optional[str]] = {}
    for mode, c in concat_variants.items():
        msa_path = out_dir / f"combined_{mode}.msa.fa"
        write_fasta(msa_path, [(c["labels"][i], c["seqs"][i]) for i in c["ids"]])
        if len(c["ids"]) < 3:
            warnings.append(M(f"{mode.upper()} mode has only {len(c['ids'])} sequences; cannot build a tree (need at least 3).",
                              f"{mode.upper()} 模式只有 {len(c['ids'])} 条序列，无法建树（至少 3 条）。"))
            trees[mode] = None; tree_files[mode] = None
            continue
        nwk_path = out_dir / f"tree_{mode}.nwk"
        if tree_method == "iqtree" and IQTREE and (shutil.which(IQTREE) or Path(IQTREE).exists()):
            prefix = work / f"iqtree_{mode}"
            part_path = out_dir / f"combined_{mode}.nex"
            if len(aln_markers) > 1:
                # one partition per marker so each gene gets its own ModelFinder
                # substitution model (-p partitions.nex -m MFP)
                lines = ["#nexus", "begin sets;"]
                start = 1
                for mk in aln_markers:
                    L = marker_alignments[mk]["length"]
                    if L <= 0:
                        continue
                    end = start + L - 1
                    lines.append(f"  charset {sanitize_id(mk, 24)} = {start}-{end};")
                    start = end + 1
                lines.append("end;")
                part_path.write_text(chr(10).join(lines) + chr(10), encoding="utf-8")
                cmd = [IQTREE, "-s", str(msa_path), "-p", str(part_path), "-m", "MFP",
                       "-B", "1000", "--quiet", "--prefix", str(prefix), "-T", str(max(2, min(4, os.cpu_count() or 2)))]
            else:
                cmd = [IQTREE, "-s", str(msa_path), "-m", "MFP", "-B", "1000",
                       "--quiet", "--prefix", str(prefix), "-T", str(threads)]
            p = run(cmd, timeout=1800)
            tf = Path(str(prefix) + ".treefile")
            if p.returncode == 0 and tf.exists():
                nwk_path.write_text(tf.read_text(encoding="utf-8").strip() + "\n", encoding="utf-8")
            else:
                warnings.append(M(f"IQ-TREE failed ({mode}); fell back to FastTree.",
                                  f"IQ-TREE 建树失败 ({mode})，已回退到 FastTree。"))
                p = run([FASTTREE, "-quiet", "-lg", str(msa_path)], timeout=900)
                if p.returncode != 0 or ";" not in p.stdout:
                    warnings.append(M(f"FastTree failed ({mode}): ", f"FastTree 建树失败 ({mode}): ") + (p.stderr or '')[-300:])
                    trees[mode] = None; tree_files[mode] = None
                    continue
                nwk_path.write_text(p.stdout.strip() + "\n", encoding="utf-8")
        else:
            p = run([FASTTREE, "-quiet", "-lg", str(msa_path)], timeout=900)
            if p.returncode != 0 or ";" not in p.stdout:
                warnings.append(M(f"FastTree failed ({mode}): ", f"FastTree 建树失败 ({mode}): ") + (p.stderr or '')[-300:])
                trees[mode] = None; tree_files[mode] = None
                continue
            nwk_path.write_text(p.stdout.strip() + "\n", encoding="utf-8")
        trees[mode] = nwk_path.read_text(encoding="utf-8").strip()
        tree_files[mode] = nwk_path.name

    # ---- 7. tables + overlay + manifest ---------------------------------
    step(88, "outputs", M("Writing result tables and overlay", "写出结果表与 overlay"))
    hit_rows = []
    for (gid, m), h in sorted(best.items(), key=lambda kv: (kv[0][0], markers.index(kv[0][1]) if kv[0][1] in markers else 99)):
        g = genome_meta[gid]
        o = h["orf"]; r = h["ref"]
        hit_rows.append({
            "query_id": g["query_id"], "marker": m,
            "ref_id": r["ref_id"], "ref_accession": r["accession"], "ref_protein_id": r.get("protein_id", ""),
            "ref_species": r.get("species", ""), "ref_genus": r.get("genus", ""),
            "ref_product": r.get("product", ""),
            "pident": round(h["pident"], 2), "aln_len": h["aln_len"], "qlen": h["qlen"], "slen": h["slen"],
            "qcov": round(h["qcov"], 2), "scov": round(h["scov"], 2),
            "evalue": h["evalue"], "bitscore": h["bitscore"],
            "qfrag_start": h["qstart"], "qfrag_end": h["qend"],
            "orf_id": o["qseqid"], "orf_start": o["start"], "orf_end": o["end"],
            "orf_strand": o["strand"], "orf_aa_len": o["aa_len"],
            "gene_start": h["gene_start"], "gene_end": h["gene_end"],
            "embedded_polyprotein": 1 if h.get("embedded") else 0,
        })
    hit_cols = ["query_id", "marker", "ref_id", "ref_accession", "ref_protein_id", "ref_species",
                "ref_genus", "ref_product", "pident", "aln_len", "qlen", "slen", "qcov", "scov",
                "evalue", "bitscore", "qfrag_start", "qfrag_end", "orf_id", "orf_start", "orf_end",
                "orf_strand", "orf_aa_len", "gene_start", "gene_end", "embedded_polyprotein"]
    with (out_dir / "marker_hits.tsv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=hit_cols, delimiter="\t", extrasaction="ignore")
        w.writeheader(); w.writerows(hit_rows)

    # coverage table
    with (out_dir / "marker_coverage.tsv").open("w", encoding="utf-8", newline="") as fh:
        cols = ["query_id"] + [f"{m}_hit" for m in markers] + [f"{m}_pident" for m in markers] + [f"{m}_qcov" for m in markers] + [f"{m}_scov" for m in markers]
        w = csv.writer(fh, delimiter="\t"); w.writerow(cols)
        for qid in coverage["queries"]:
            row = [qid]
            cells = coverage["matrix"][qid]
            for suffix in ("hit", "pident", "qcov", "scov"):
                for m in markers:
                    c = cells.get(m)
                    if suffix == "hit":
                        row.append(1 if c else 0)
                    else:
                        row.append("" if not c else c[suffix])
            w.writerow(row)

    # marker_stats.tsv
    stats_rows = []
    for m in markers:
        refs_all = [r for r in meta_rows if r["family"] == family and r["marker"] == m]
        panel = ref_panel_used.get(m, [])
        qhit = [h for h in hit_rows if h["marker"] == m]
        lengths = sorted(r["aa_len"] for r in refs_all)
        stats_rows.append({
            "family": family, "marker": m,
            "n_ref_db_rows": len(refs_all),
            "n_ref_species": len({r["species"] for r in refs_all}),
            "n_ref_genera": len({r["genus"] for r in refs_all}),
            "n_ref_panel": len(panel),
            "panel_genera": ";".join(sorted({r["genus"] for r in panel})),
            "median_ref_aa_len": int(sorted(lengths)[len(lengths)//2]) if lengths else 0,
            "min_ref_aa_len": lengths[0] if lengths else 0,
            "max_ref_aa_len": lengths[-1] if lengths else 0,
            "n_query_hits": len(qhit),
            "n_query_genomes_hit": len({h["query_id"] for h in qhit}),
            "in_combined": "yes" if m in aln_markers else "no",
            "alignment_length": marker_alignments.get(m, {}).get("length", 0),
            "label": MARKER_LABELS.get(m, m),
        })
    stats_cols = ["family", "marker", "label", "n_ref_db_rows", "n_ref_species", "n_ref_genera",
                  "n_ref_panel", "panel_genera", "median_ref_aa_len", "min_ref_aa_len", "max_ref_aa_len",
                  "n_query_hits", "n_query_genomes_hit", "in_combined", "alignment_length"]
    with (out_dir / "marker_stats.tsv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=stats_cols, delimiter="\t", extrasaction="ignore")
        w.writeheader(); w.writerows(stats_rows)

    # predicted ORFs FASTA
    write_fasta(out_dir / "queries.orf.faa", [(o["qseqid"], o["aa"]) for o in orfs])

    # overlay for Archaeopteryx: tracks for query sequences and reference tips
    # (gene coordinates for the marker protein + query ORFs; homology links from
    # each query hit ORF to its best reference gene).
    overlay = build_overlay(
        genome_meta, markers, best, orfs, meta_by_id, unit_alignments,
        unit_rows, unit_of_ref, display, trees,
    )
    (out_dir / "overlay.json").write_text(json.dumps(overlay, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # result summary
    step(96, "manifest", M("Writing manifest", "写入 manifest"))
    result = {
        "engine_version": ENGINE_VERSION,
        "generated_at": utc_now(),
        "family": family,
        "genus": genus,
        "family_auto": auto_family,
        "family_info": {
            "phylogeny_molecule": fam_info.get("phylogeny_molecule", ""),
            "core_replication_genes": fam_info.get("core_replication_genes", ""),
            "core_structure_movement_genes": fam_info.get("core_structure_movement_genes", ""),
            "book_tree_markers": fam_info.get("book_tree_markers", ""),
        },
        "params": {
            "mcov": mcov, "mpident": mpident, "min_len": min_len, "min_orf_aa": min_orf_aa,
            "concat_mode": concat_mode, "trim": trim_mode, "tree_method": tree_method,
            "max_refs": max_refs, "input_type": input_type, "threads": threads,
            "genus": genus,
            "lang": lang,
        },
        "markers": markers,
        "all_available_markers": avail_markers,
        "n_input": len(records),
        "n_kept": len(kept),
        "filtered": filtered,
        "n_queries_with_any_hit": len(queries_with_any),
        "n_orfs": len(orfs),
        "coverage": coverage,
        "hits": hit_rows,
        "marker_stats": stats_rows,
        "trees": trees,
        "tree_files": tree_files,
        "concat": {
            mode: {
                "n_sequences": len(c["ids"]), "alignment_length": c["length"],
                "gap_fraction": round(c["gap_fraction"], 4),
                "n_queries": sum(1 for i in c["ids"] if i in genome_meta),
                "n_refs": sum(1 for i in c["ids"] if i not in genome_meta),
            } for mode, c in concat_variants.items()
        },
        "warnings": warnings,
        "files": {
            "marker_hits": "marker_hits.tsv", "marker_stats": "marker_stats.tsv",
            "coverage": "marker_coverage.tsv", "orfs": "queries.orf.faa",
            "combined_and": "combined_and.msa.fa" if "and" in concat_variants else None,
            "combined_or": "combined_or.msa.fa" if "or" in concat_variants else None,
            "partition_and": "combined_and.nex" if (out_dir / "combined_and.nex").exists() else None,
            "partition_or": "combined_or.nex" if (out_dir / "combined_or.nex").exists() else None,
            "tree_and": tree_files.get("and"), "tree_or": tree_files.get("or"),
            "overlay": "overlay.json",
            "manifest": "manifest.json",
        },
        "elapsed_seconds": round(time.time() - started, 1),
    }
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    manifest = {
        "schema": "pvdb-marker-tree-manifest/1.0",
        "engine_version": ENGINE_VERSION,
        "generated_at": result["generated_at"],
        "params": result["params"],
        "family": family,
        "genus": genus,
        "markers": markers,
        "counts": {
            "input": len(records), "kept": len(kept), "orfs": len(orfs),
            "queries_with_hits": len(queries_with_any),
            "concat": result["concat"],
        },
        "reference_db": {
            "marker_ref_faa_sha256": sha256_file(faa_path),
            "n_marker_rows": len(meta_rows),
            "n_families": len(families),
        },
        "tool_versions": {
            "diamond": _version_line([DIAMOND, "version"]),
            "mafft": _version_line([MAFFT, "--version"]),
            "trimal": _version_line([TRIMAL, "--version"]),
            "fasttree": "FastTree 2.1.11 (protein, -lg)",
            "iqtree": _version_line([IQTREE, "--version"]) if (shutil.which(IQTREE) or Path(IQTREE).exists()) else "",
            "python": "3 (standard library)",
        },
        "files": sorted(p.name for p in out_dir.iterdir() if p.is_file()),
        "interpretation": "Marker-gene trees are inferential guides anchored on classified reference proteins; check branch support, marker coverage per query and reference panel composition before taxonomic conclusions.",
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    step(100, "done", M("Done", "完成"))
    return result


def build_overlay(genome_meta, markers, best, orfs, meta_by_id, unit_alignments,
                  unit_rows, unit_of_ref, display, trees) -> dict:
    """Overlay contract consumed by the Archaeopteryx genome-overlay viewer."""
    tracks = []
    links = []
    orfs_by_gid: dict[str, list[dict]] = defaultdict(list)
    for o in orfs:
        orfs_by_gid[o["gid"]].append(o)

    # Query tracks: predicted ORFs that produced the marker hits (or the
    # longest ORFs for context when a query has no marker hit).
    for gid, g in genome_meta.items():
        genes = []
        for m in markers:
            h = best.get((gid, m))
            if not h:
                continue
            o = h["orf"]
            g0 = max(1, h.get("gene_start", o["start"]))
            g1 = max(h.get("gene_end", o["end"]), g0 + 2)
            genes.append({
                "id": f"{gid}__{o['qseqid']}__{m}",
                "start": g0, "end": g1,
                "strand": h.get("gene_strand", o["strand"]),
                "product": MARKER_LABELS.get(m, m), "cid": m,
            })
        if not genes:
            for o in sorted(orfs_by_gid.get(gid, []), key=lambda x: -x["aa_len"])[:10]:
                genes.append({
                    "id": f"{gid}__{o['qseqid']}",
                    "start": max(1, o["start"]), "end": max(o["end"], o["start"] + 2),
                    "strand": o["strand"], "product": "ORF", "cid": None,
                })
        tracks.append({
            "name": display[gid], "acc": g["query_id"], "genus": "Query", "species": "",
            "length": g["length"], "genes": sorted(genes, key=lambda x: x["start"]),
        })

    # Reference species tracks: each unit carries the marker gene arrows from
    # every marker alignment it appears in.
    ref_units = []
    seen_units = set()
    for m in unit_alignments:
        for n, _ in unit_alignments[m]:
            if n not in genome_meta and n not in seen_units:
                seen_units.add(n); ref_units.append(n)
    ref_unit_set = set(ref_units)
    for unit in sorted(ref_units):
        rows = unit_rows.get(unit) or []
        if not rows or unit not in display:
            continue
        rep = rows[0][1]
        glen = max([rep.get("genome_length", 0)] + [r.get("genome_length", 0) for _, r in rows]
                   + [r.get("end", 0) for _, r in rows] + [1])
        genes = []
        for m, row in rows:
            if not row.get("start", 0) or row.get("end", 0) < row.get("start", 0):
                continue
            genes.append({
                "id": f"{unit}__{m}__{row['ref_id']}",
                "start": row["start"], "end": row["end"], "strand": "+",
                "product": MARKER_LABELS.get(m, m), "cid": m,
            })
        tracks.append({
            "name": display[unit], "acc": rep["accession"],
            "genus": rep.get("genus") or "Unclassified",
            "species": rep.get("species") or "",
            "length": glen, "genes": sorted(genes, key=lambda x: x["start"]),
        })

    # Homology links: query marker gene -> its best reference marker gene.
    for gid, g in genome_meta.items():
        for m in markers:
            h = best.get((gid, m))
            if not h:
                continue
            rid = h["ref_id"]
            row = meta_by_id.get(rid)
            unit = unit_of_ref.get(rid)
            if not row or not row.get("start", 0) or unit not in ref_unit_set:
                continue
            qgene = f"{gid}__{h['orf']['qseqid']}__{m}"
            rgene = f"{unit}__{m}__{rid}"
            links.append({"q": qgene, "t": rgene, "ident": round(h["pident"], 1)})

    tip_names = set()
    for nwk in (trees or {}).values():
        if nwk:
            tip_names.update(re.findall(r"[A-Za-z0-9_.-]+", nwk))
    return {"tracks": [t for t in tracks if t["name"] in tip_names], "links": links}

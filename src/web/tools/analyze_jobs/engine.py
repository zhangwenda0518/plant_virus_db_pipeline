#!/usr/bin/env python3
"""PlantVirusDB end_to_end analysis engine (pure Python, deterministic).

Library API:
    run_analysis(fasta_text, params, out_dir, *, title="", generated_at=None) -> dict

CLI:
    python tools/analyze_jobs/engine.py --fasta FILE --out DIR [--params JSON]
                                        [--title TEXT] [--date ISO]

The engine performs, for a FASTA input:
  * scaled-MinHash (FracMinHash) k-mer screening against the non-redundant
    PlantVirusDB reference panel (Plant_Virus_Ref.nr.fasta if present, else
    Plant_Virus_Ref.fasta),
  * six-frame ORF prediction (ATG start, standard genetic code),
  * host-range / vector / transmission lookups from virus_host_full.json and
    relation_evidence.json,
  * disease / symptom lookups from disease_layers_index.json,
  * regulatory-status lookups from virus_regulatory_status.json,
  * primer candidate lookups from primers/primer_reference.tsv,
  * an exploratory neighbour-joining tree on k-mer Jaccard distances,
  * evidence-record lookups from evidence.json.

All lookups are deterministic reads of local datasets under data/site (or
$PVDB_ROOT/data/site). No Flask / pandas / numpy imports are required;
Biopython is optional and used only for the best-hit pairwise identity field.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

ENGINE_VERSION = "1.0.0"
BLOCKS_SCHEMA = "pvdb-analyze/1"
MANIFEST_SCHEMA = "pvdb-analyze-manifest/1"
PANEL_INDEX_SCHEMA = "pvdb-panel-index/1"

MAX_INPUT_CHARS = 2 * 1024 * 1024          # hard cap on FASTA text characters
HARD_MAX_SEQUENCES = 100                   # hard cap on number of records
MAX_ORF_ROWS = 50                          # rows returned per sequence (block/orfs.tsv)
MIN_ORF_NT = 100                           # minimum ORF length in nucleotides
MAX_ALIGN_LEN = 20000                      # skip pairwise alignment above this length

# Scaled MinHash (FracMinHash) parameters.  A 32-bit mixed hash is kept when it
# falls below SKETCH_THRESHOLD (1/16 of k-mers => ~300 hashes per 5 kb and
# ~2.4M hashes for the 8567-sequence panel).  The absolute threshold is shared
# by every sequence, which makes containment = |Q ∩ R| / |Q| an unbiased
# estimator even when the query is a short fragment of a longer reference.
SKETCH_HASH_BITS = 32
SKETCH_THRESHOLD = 1 << 28
SKETCH_SAMPLING_DENOM = 16
_HASH_MULT = 0x9E3779B97F4A7C15
_HASH_VERSION = "pvdb-minmix-v1"

DEFAULT_PARAMS: Dict[str, Any] = {
    "min_len": 200,
    "min_containment": 0.30,
    "max_sequences": 20,
    "kmer_k": 21,
    "tree_top_n": 5,
}

IUPAC_DNA = set("ACGTURYSWKMBDHVN")
_COMPLEMENT_TABLE = str.maketrans(
    "ACGTURYSWKMBDHVN",
    "TGCAARYSWMKVHDBN",
)

# Standard genetic code (DNA codons).  '*' = stop.
_BASES = "TCAG"
_AAS = "FFLLSSSSYY**CC*WLLLLPPPPHHQQRRRRIIIMTTTTNNKKSSRRVVVVAAAADDEEGGGG"
_CODONS = [a + b + c for a in _BASES for b in _BASES for c in _BASES]
CODON_TABLE: Dict[str, str] = dict(zip(_CODONS, _AAS))
STOP_CODONS = {"TAA", "TAG", "TGA"}

_REF_COLUMNS = (
    "Accession", "Taxid", "Species_NCBI", "Species_ICTV", "Segment", "Length",
    "Nuc_Completeness", "VMR_Family", "VMR_Genus", "VMR_Species",
    "Species_Canonical", "Host", "Country", "Sequence_MD5",
    "Accession_Versioned",
)

# ---------------------------------------------------------------------------
# paths / data version
# ---------------------------------------------------------------------------

def _find_repo_root() -> Path:
    env = os.environ.get("PVDB_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parents[2].parent.parent


def repo_root() -> Path:
    return _find_repo_root()


def data_dir() -> Path:
    root = repo_root()
    cand = root / "data" / "site"
    if cand.is_dir():
        return cand
    if (root / "Plant_Virus_Ref.Info.tsv").is_file():
        return root
    return cand


def cache_dir() -> Path:
    env = os.environ.get("PVDB_ANALYZE_CACHE")
    p = Path(env).expanduser() if env else (Path(__file__).resolve().parent / ".cache")
    p.mkdir(parents=True, exist_ok=True)
    return p


def rel_to_root(path: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root()).as_posix()
    except Exception:
        return str(path).replace("\\", "/")


def read_data_version() -> str:
    p = data_dir() / "DATA_VERSION"
    try:
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("VERSION="):
                v = line.split("=", 1)[1].strip()
                if v:
                    return v
    except OSError:
        pass
    return "unknown"


def resolve_panel() -> Dict[str, Path]:
    d = data_dir()
    nr = d / "Plant_Virus_Ref.nr.fasta"
    ref = d / "Plant_Virus_Ref.fasta"
    if nr.is_file() and nr.stat().st_size > 0:
        panel = nr
        info = d / "Plant_Virus_Ref.nr.Info.tsv"
        if not info.is_file():
            info = d / "Plant_Virus_Ref.Info.tsv"
    else:
        panel = ref
        info = d / "Plant_Virus_Ref.Info.tsv"
    if not panel.is_file():
        raise FileNotFoundError(
            "reference panel FASTA not found under %s (expected Plant_Virus_Ref.nr.fasta "
            "or Plant_Virus_Ref.fasta)" % d
        )
    if not info.is_file():
        raise FileNotFoundError("reference info TSV not found under %s" % d)
    return {"panel": panel, "info": info}


def _rel_data(path: Path) -> str:
    return rel_to_root(path)


# ---------------------------------------------------------------------------
# timestamp / params / parsing helpers
# ---------------------------------------------------------------------------

def normalize_timestamp(value: Any) -> str:
    """Normalise an ISO date or datetime to UTC 'YYYY-MM-DDTHH:MM:SSZ'."""
    s = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s + "T00:00:00Z"
    s2 = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
    try:
        dt = datetime.fromisoformat(s2)
    except Exception as exc:
        raise ValueError("invalid ISO timestamp: %r" % (value,)) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sanitize_title(value: Any) -> str:
    if value is None:
        return ""
    s = str(value)
    s = "".join(ch if (ord(ch) >= 32 and ord(ch) != 127) else " " for ch in s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:200]


def _as_int_param(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ValueError("%s must be an integer" % name)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError("%s must be a finite integer" % name)
        return int(value)
    if isinstance(value, str):
        s = value.strip()
        try:
            return int(s)
        except ValueError:
            try:
                f = float(s)
            except ValueError as exc:
                raise ValueError("%s must be an integer" % name) from exc
            if math.isnan(f) or math.isinf(f):
                raise ValueError("%s must be a finite integer" % name)
            return int(f)
    raise ValueError("%s must be an integer" % name)


def _as_float_param(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError("%s must be a number" % name)
    try:
        f = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("%s must be a number" % name) from exc
    if math.isnan(f) or math.isinf(f):
        raise ValueError("%s must be a finite number" % name)
    return f


def normalize_params(params: Optional[Dict[str, Any]], title: Optional[str] = None) -> Dict[str, Any]:
    """Validate/clamp parameters, filling defaults.  Raises ValueError on bad types."""
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise ValueError("params must be a JSON object")

    min_len = _as_int_param(params.get("min_len", DEFAULT_PARAMS["min_len"]), "min_len")
    min_len = max(0, min(1_000_000, min_len))

    min_cont = _as_float_param(params.get("min_containment", DEFAULT_PARAMS["min_containment"]), "min_containment")
    min_cont = max(0.0, min(1.0, min_cont))

    max_seq = _as_int_param(params.get("max_sequences", DEFAULT_PARAMS["max_sequences"]), "max_sequences")
    max_seq = max(1, min(HARD_MAX_SEQUENCES, max_seq))

    kmer_k = _as_int_param(params.get("kmer_k", DEFAULT_PARAMS["kmer_k"]), "kmer_k")
    kmer_k = max(15, min(31, kmer_k))
    if kmer_k % 2 == 0:
        kmer_k = kmer_k + 1 if kmer_k < 31 else 31

    tree_top_n = _as_int_param(params.get("tree_top_n", DEFAULT_PARAMS["tree_top_n"]), "tree_top_n")
    tree_top_n = max(1, min(10, tree_top_n))

    if title is not None and str(title).strip() != "":
        t = sanitize_title(title)
    else:
        t = sanitize_title(params.get("title", ""))

    return {
        "min_len": int(min_len),
        "min_containment": float(round(min_cont, 6)),
        "max_sequences": int(max_seq),
        "kmer_k": int(kmer_k),
        "tree_top_n": int(tree_top_n),
        "title": t,
    }


def _unique_id(base: str, used: Dict[str, int]) -> str:
    base = base.strip()
    if not base:
        base = "query"
    if base not in used:
        used[base] = 1
        return base
    used[base] += 1
    cand = "%s_%d" % (base, used[base])
    while cand in used:
        used[base] += 1
        cand = "%s_%d" % (base, used[base])
    used[cand] = 1
    return cand


def parse_fasta_text(fasta_text: str, max_sequences: Optional[int] = None) -> List[Dict[str, Any]]:
    """Parse resilient FASTA text -> list of records {id, sequence, length}.

    * accepts CRLF/LF, blank lines, internal whitespace, U (normalised to T)
    * IUPAC nucleotide letters accepted; sequence rejected if <50% valid residues
    * raw sequence without a header is accepted as a single record 'query_1'
    * duplicate IDs get deterministic _2, _3 ... suffixes
    * enforces MAX_INPUT_CHARS, HARD_MAX_SEQUENCES and optional max_sequences
    """
    if not isinstance(fasta_text, str):
        raise ValueError("FASTA input must be a string")
    if len(fasta_text) > MAX_INPUT_CHARS:
        raise ValueError(
            "input is too large: %d characters (max %d = 2 MB)" % (len(fasta_text), MAX_INPUT_CHARS)
        )
    if not fasta_text.strip():
        raise ValueError("empty FASTA input")

    raw_records: List[Tuple[str, List[str]]] = []
    current_id: Optional[str] = None
    current_chunks: Optional[List[str]] = None
    implicit_seq: List[str] = []

    for line in fasta_text.splitlines():
        s = line.strip()
        if s.startswith("\ufeff"):
            s = s.lstrip("\ufeff").strip()
        if not s:
            continue
        if s.startswith(">"):
            if current_id is None and implicit_seq:
                raw_records.append(("query_1", implicit_seq))
                implicit_seq = []
            header = s[1:].strip()
            tok = header.split()[0] if header else ""
            raw_records.append((tok or ("query_%d" % (len(raw_records) + 1)), []))
            current_id = raw_records[-1][0]
            current_chunks = raw_records[-1][1]
        else:
            if current_chunks is None:
                implicit_seq.append(s)
            else:
                current_chunks.append(s)

    if current_id is None and implicit_seq:
        raw_records.append(("query_1", implicit_seq))

    if not raw_records:
        raise ValueError("no FASTA records found (expected '>' header or nucleotide sequence)")

    used: Dict[str, int] = {}
    records: List[Dict[str, Any]] = []
    for idx, (raw_id, chunks) in enumerate(raw_records, 1):
        rid = _unique_id(raw_id, used)
        cleaned = "".join("".join(chunks).split())
        if not cleaned:
            raise ValueError("sequence %r is empty" % (rid,))
        up = cleaned.upper()
        valid_count = sum(1 for ch in up if ch in IUPAC_DNA)
        if valid_count == 0 or (valid_count / float(len(up))) < 0.5:
            raise ValueError(
                "sequence %r has fewer than 50%% valid nucleotide residues "
                "(%d/%d)" % (rid, valid_count, len(up))
            )
        seq = "".join(ch for ch in up if ch in IUPAC_DNA).replace("U", "T")
        if not seq:
            raise ValueError("sequence %r has no valid nucleotide residues" % (rid,))
        records.append({"id": rid, "sequence": seq, "length": len(seq)})

    n = len(records)
    if n > HARD_MAX_SEQUENCES:
        raise ValueError(
            "too many sequences: %d (hard cap is %d)" % (n, HARD_MAX_SEQUENCES)
        )
    if max_sequences is not None and n > int(max_sequences):
        raise ValueError(
            "too many sequences: %d (max_sequences=%d; increase params.max_sequences up to %d)"
            % (n, int(max_sequences), HARD_MAX_SEQUENCES)
        )
    return records


# ---------------------------------------------------------------------------
# k-mer sketching / panel index
# ---------------------------------------------------------------------------

def _build_trans_table() -> bytes:
    tbl = bytearray([255] * 256)
    for b, v in zip(b"ACGT", range(4)):
        tbl[b] = v
        tbl[b + 32] = v
    tbl[ord("U")] = 3
    tbl[ord("u")] = 3
    return bytes(tbl)


_TRANS_TABLE = _build_trans_table()
_NON_ACGT_RE = re.compile(b"\xff+")


def sketch_sequence(seq: str, k: int) -> List[int]:
    """Scaled MinHash sketch of canonical k-mer hashes (sorted unique 32-bit ints).

    Canonical k-mer = min(2-bit forward k-mer, 2-bit reverse-complement k-mer).
    Hash = middle bits of canonical * 0x9E3779B97F4A7C15; keep hashes < SKETCH_THRESHOLD.
    K-mers containing non-ACGT characters (IUPAC ambiguity etc.) are skipped.
    """
    if len(seq) < k:
        return []
    shift = 2 * (k - 1)
    mask = (1 << (2 * k)) - 1
    codes = seq.encode("ascii", "ignore").translate(_TRANS_TABLE)
    out = set()
    mult = _HASH_MULT
    thresh = SKETCH_THRESHOLD
    for seg in _NON_ACGT_RE.split(codes):
        L = len(seg)
        if L < k:
            continue
        f = 0
        rc = 0
        for c in seg[:k]:
            f = (f << 2) | c
            rc = (rc >> 2) | ((3 - c) << shift)
        canon = f if f < rc else rc
        h = ((canon * mult) >> 32) & 0xFFFFFFFF
        if h < thresh:
            out.add(h)
        for c in seg[k:]:
            f = ((f << 2) | c) & mask
            rc = (rc >> 2) | ((3 - c) << shift)
            canon = f if f < rc else rc
            h = ((canon * mult) >> 32) & 0xFFFFFFFF
            if h < thresh:
                out.add(h)
    return sorted(out)


def _iter_fasta_records(path: Path) -> Iterable[Tuple[str, str]]:
    acc: Optional[str] = None
    chunks: List[str] = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if acc is not None:
                    yield acc, "".join(chunks)
                header = line[1:].strip()
                acc = header.split()[0] if header else ""
                chunks = []
            elif acc is not None:
                s = line.strip()
                if s:
                    chunks.append(s)
    if acc is not None:
        yield acc, "".join(chunks)


def build_panel_index(panel_path: Path, k: int) -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    for acc, seq in _iter_fasta_records(panel_path):
        s = "".join(seq.split()).upper().replace("U", "T")
        sketch = sketch_sequence(s, k)
        entries.append({"accession": acc, "length": len(s), "sketch": sketch})
    return {
        "schema": PANEL_INDEX_SCHEMA,
        "hash_version": _HASH_VERSION,
        "k": int(k),
        "sketch_mode": "scaled",
        "sketch_threshold": int(SKETCH_THRESHOLD),
        "hash_bits": int(SKETCH_HASH_BITS),
        "panel": panel_path.name,
        "n_seqs": len(entries),
        "sequences": entries,
    }


def get_panel_index(k: int) -> Dict[str, Any]:
    """Load (or build and cache) the panel k-mer sketch index."""
    panel = resolve_panel()
    panel_path = panel["panel"]
    mtime = int(panel_path.stat().st_mtime)
    cdir = cache_dir()
    cache_path = cdir / ("panel_index_%d_%d.json" % (int(k), mtime))
    memo_key = ("panel_index", str(cache_path.resolve()))
    if memo_key in _MEMO:
        return _MEMO[memo_key]

    index: Optional[Dict[str, Any]] = None
    if cache_path.is_file():
        try:
            with open(cache_path, "r", encoding="utf-8") as fh:
                idx = json.load(fh)
            if (
                isinstance(idx, dict)
                and idx.get("schema") == PANEL_INDEX_SCHEMA
                and idx.get("hash_version") == _HASH_VERSION
                and int(idx.get("k", 0)) == int(k)
                and int(idx.get("sketch_threshold", 0)) == int(SKETCH_THRESHOLD)
                and int(idx.get("hash_bits", 0)) == int(SKETCH_HASH_BITS)
                and isinstance(idx.get("sequences"), list)
                and len(idx["sequences"]) > 0
            ):
                index = idx
        except Exception:
            index = None

    if index is None:
        index = build_panel_index(panel_path, k)
        index["panel"] = rel_to_root(panel_path)
        index["panel_mtime"] = mtime
        cdir.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_name(cache_path.name + ".tmp%d" % os.getpid())
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(index, fh, separators=(",", ":"), sort_keys=True)
        os.replace(tmp, cache_path)

    _MEMO[memo_key] = index
    return index


def screen_sequence(seq: str, k: int, index: Dict[str, Any], limit: int) -> Dict[str, Any]:
    """Return scaled-MinHash screening result for one query sequence."""
    qlist = sketch_sequence(seq, k)
    qset = set(qlist)
    qn = len(qset)
    if qn == 0:
        return {"sketch": qlist, "sketch_size": 0, "top": [], "panel_size": index.get("n_seqs", 0)}
    scored: List[Tuple[float, float, str]] = []
    for entry in index["sequences"]:
        r = entry["sketch"]
        inter = 0
        for h in r:
            if h in qset:
                inter += 1
        cont = inter / qn
        union = qn + len(r) - inter
        jac = (inter / union) if union > 0 else 0.0
        scored.append((cont, jac, entry["accession"]))
    scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
    return {
        "sketch": qlist,
        "sketch_size": qn,
        "top": scored[: max(0, int(limit))],
        "panel_size": index.get("n_seqs", 0),
    }


def fetch_fasta_sequence(fasta_path: Path, accession: str) -> str:
    """Fetch a single reference sequence by accession (first whitespace token)."""
    found = False
    chunks: List[str] = []
    with open(fasta_path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if found:
                    break
                header = line[1:].strip()
                tok = header.split()[0] if header else ""
                found = tok == accession
            elif found:
                s = line.strip()
                if s:
                    chunks.append(s)
    if not found:
        return ""
    return "".join(chunks).upper().replace("U", "T")


# ---------------------------------------------------------------------------
# ORF prediction
# ---------------------------------------------------------------------------

def reverse_complement(seq: str) -> str:
    return seq.translate(_COMPLEMENT_TABLE)[::-1]


def _translate_preview(seq: str, start0: int, length_nt: int, terminated: bool, limit: int = 20) -> str:
    n_codons = length_nt // 3
    if terminated and n_codons > 0:
        n_codons -= 1
    n_codons = min(n_codons, limit)
    out = []
    for j in range(n_codons):
        codon = seq[start0 + 3 * j: start0 + 3 * j + 3]
        out.append(CODON_TABLE.get(codon, "X"))
    return "".join(out)


def find_orfs(seq: str, min_nt: int = MIN_ORF_NT, max_rows: int = MAX_ORF_ROWS) -> Dict[str, Any]:
    """Six-frame ORF prediction: ATG start -> TAA/TAG/TGA stop (standard code).

    For each frame, the first ATG in a coding segment opens the ORF; the next
    in-frame stop closes it.  An ORF that reaches the end of the sequence
    without a stop is reported as a partial ORF.  ORFs >= min_nt are sorted by
    length descending (then start, then strand) and capped to max_rows.
    """
    n = len(seq)
    found: List[Dict[str, Any]] = []

    strands = (("+", seq, False), ("-", reverse_complement(seq), True))
    for strand, s, is_rev in strands:
        L = len(s)
        for frame in range(3):
            start_idx: Optional[int] = None
            last_codon_end = frame
            for i in range(frame, L - 2, 3):
                codon = s[i:i + 3]
                last_codon_end = i + 3
                if start_idx is None:
                    if codon == "ATG":
                        start_idx = i
                else:
                    if codon in STOP_CODONS:
                        a, b = start_idx, i + 3
                        if is_rev:
                            start_orig = n - b + 1
                            end_orig = n - a
                        else:
                            start_orig = a + 1
                            end_orig = b
                        length_nt = b - a
                        if length_nt >= min_nt:
                            found.append({
                                "strand": strand,
                                "start": int(start_orig),
                                "end": int(end_orig),
                                "length_nt": int(length_nt),
                                "length_aa": int(length_nt // 3 - 1),
                                "protein_preview": _translate_preview(s, a, length_nt, True),
                            })
                        start_idx = None
            if start_idx is not None:
                a = start_idx
                b = last_codon_end
                length_nt = b - a
                if length_nt >= min_nt:
                    if is_rev:
                        start_orig = n - b + 1
                        end_orig = n - a
                    else:
                        start_orig = a + 1
                        end_orig = b
                    found.append({
                        "strand": strand,
                        "start": int(start_orig),
                        "end": int(end_orig),
                        "length_nt": int(length_nt),
                        "length_aa": int(length_nt // 3),
                        "protein_preview": _translate_preview(s, a, length_nt, False),
                    })

    found.sort(key=lambda o: (-o["length_nt"], o["start"], o["strand"]))
    total = len(found)
    top = found[:max(0, int(max_rows))]
    for i, o in enumerate(top, 1):
        o["orf_id"] = "q_ORF%d" % i
    return {"n_orfs": total, "n_returned": len(top), "orfs": top}


# ---------------------------------------------------------------------------
# dataset bundle / lookups
# ---------------------------------------------------------------------------

_MEMO: Dict[Any, Any] = {}


def _stat_memo_key(tag: str, path: Path) -> Tuple[Any, ...]:
    try:
        st = path.stat()
        return (tag, str(path.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        return (tag, str(path), None, None)


def load_json_memo(path: Path) -> Any:
    key = _stat_memo_key("json", path)
    if key in _MEMO:
        return _MEMO[key]
    with open(path, "r", encoding="utf-8") as fh:
        obj = json.load(fh)
    _MEMO[key] = obj
    return obj


def load_ref_info_memo(path: Path) -> Dict[str, Dict[str, Any]]:
    key = _stat_memo_key("refinfo", path)
    if key in _MEMO:
        return _MEMO[key]
    out: Dict[str, Dict[str, Any]] = {}
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t")
        try:
            header = next(reader)
        except StopIteration:
            header = []
        header = [h.lstrip("\ufeff").strip() for h in header]
        idx = {name: i for i, name in enumerate(header)}
        want = {name: idx.get(name) for name in _REF_COLUMNS}
        for row in reader:
            if not row:
                continue
            acc = row[want["Accession"]].strip() if want["Accession"] is not None and want["Accession"] < len(row) else ""
            if not acc:
                continue
            rec: Dict[str, Any] = {}
            for name in _REF_COLUMNS:
                ci = want[name]
                rec[name] = row[ci].strip() if ci is not None and ci < len(row) else ""
            length: Optional[int] = None
            try:
                length = int(rec.get("Length", ""))
            except (TypeError, ValueError):
                length = None
            out[acc] = {
                "accession": acc,
                "taxid": rec.get("Taxid", ""),
                "species_ncbi": rec.get("Species_NCBI", ""),
                "species_ictv": rec.get("Species_ICTV", ""),
                "segment": rec.get("Segment", ""),
                "length": length,
                "completeness": rec.get("Nuc_Completeness", ""),
                "family": rec.get("VMR_Family", ""),
                "genus": rec.get("VMR_Genus", ""),
                "vmr_species": rec.get("VMR_Species", ""),
                "species_canonical": rec.get("Species_Canonical", ""),
                "host": rec.get("Host", ""),
                "country": rec.get("Country", ""),
                "sequence_md5": rec.get("Sequence_MD5", ""),
                "accession_versioned": rec.get("Accession_Versioned", ""),
            }
    _MEMO[key] = out
    return out


class DatasetBundle:
    """Per-run lazy handle around local PVDB JSON/TSV datasets."""

    def __init__(self) -> None:
        self.d = data_dir()
        self.panel = resolve_panel()
        self.info = load_ref_info_memo(self.panel["info"])
        self.data_version = read_data_version()
        self.virus_host = load_json_memo(self.d / "virus_host_full.json")
        self.relation = load_json_memo(self.d / "relation_evidence.json")
        self.disease = load_json_memo(self.d / "disease_layers_index.json")
        self.regulatory = load_json_memo(self.d / "virus_regulatory_status.json")
        self.evidence = load_json_memo(self.d / "evidence.json")
        aliases_path = self.d / "virus_aliases.json"
        try:
            self.aliases = load_json_memo(aliases_path)
        except Exception:
            self.aliases = {}
        self._vtax_lower: Optional[Dict[str, List[str]]] = None
        self._relation_lower: Optional[Dict[str, Dict[str, Any]]] = None

    @property
    def vtax_lower(self) -> Dict[str, List[str]]:
        if self._vtax_lower is None:
            m: Dict[str, List[str]] = {}
            for k, v in (self.virus_host.get("vtax") or {}).items():
                m[str(k).strip().lower()] = v
            self._vtax_lower = m
        return self._vtax_lower

    @property
    def relation_lower(self) -> Dict[str, Dict[str, Any]]:
        if self._relation_lower is None:
            m: Dict[str, Dict[str, Any]] = {}
            for k, v in (self.relation.get("viruses") or {}).items():
                m[str(k).strip().lower()] = v
            self._relation_lower = m
        return self._relation_lower

    def order_for(self, species_ictv: str, species_ncbi: str = "") -> str:
        vtax = self.virus_host.get("vtax") or {}
        if species_ictv and species_ictv in vtax:
            v = vtax.get(species_ictv) or []
            if v:
                return str(v[0] or "")
        for name in (species_ictv, species_ncbi):
            if not name:
                continue
            v = self.vtax_lower.get(name.strip().lower())
            if v:
                return str(v[0] or "")
        return ""

    def taxon_from_vtax(self, species_ictv: str) -> Tuple[str, str, str]:
        v = self.vtax_lower.get((species_ictv or "").strip().lower()) or []
        if len(v) >= 3:
            return str(v[0] or ""), str(v[1] or ""), str(v[2] or "")
        if len(v) == 2:
            return "", str(v[0] or ""), str(v[1] or "")
        return "", "", ""

    def lookup_meta(self, accession: str, fallback_length: Optional[int] = None) -> Dict[str, Any]:
        m = self.info.get(accession)
        if m is not None:
            rec = dict(m)
            if rec.get("length") is None and fallback_length is not None:
                rec["length"] = int(fallback_length)
            order = self.order_for(rec.get("species_ictv", ""), rec.get("species_ncbi", ""))
            rec["order"] = order
            if not rec.get("family") or not rec.get("genus"):
                o, f, g = self.taxon_from_vtax(rec.get("species_ictv", ""))
                if not rec.get("family"):
                    rec["family"] = f
                if not rec.get("genus"):
                    rec["genus"] = g
                if not order:
                    rec["order"] = o
            return rec
        return {
            "accession": accession,
            "taxid": "",
            "species_ncbi": "",
            "species_ictv": "",
            "segment": "",
            "length": int(fallback_length) if fallback_length is not None else None,
            "completeness": "",
            "family": "",
            "genus": "",
            "vmr_species": "",
            "species_canonical": "",
            "host": "",
            "country": "",
            "sequence_md5": "",
            "accession_versioned": "",
            "order": "",
        }


# ---------------------------------------------------------------------------
# aligned identity (optional Biopython)
# ---------------------------------------------------------------------------

def aligned_identity_pct(query_seq: str, ref_seq: str) -> Optional[float]:
    """Local pairwise alignment identity (%), or None if unavailable/skipped."""
    if not query_seq or not ref_seq:
        return None
    if len(query_seq) > MAX_ALIGN_LEN or len(ref_seq) > MAX_ALIGN_LEN:
        return None
    try:
        from Bio import Align  # type: ignore
    except Exception:
        return None
    try:
        aligner = Align.PairwiseAligner()
        aligner.mode = "local"
        aligner.match_score = 2
        aligner.mismatch_score = -1
        aligner.open_gap_score = -5
        aligner.extend_gap_score = -1
        alignments = aligner.align(query_seq, ref_seq)
        aln = alignments[0]
        counts = aln.counts()
        ident = int(counts.identities)
        mism = int(counts.mismatches)
        gaps = int(counts.gaps)
        denom = ident + mism + gaps
        if denom <= 0:
            return None
        return round(100.0 * ident / float(denom), 2)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# lookup blocks
# ---------------------------------------------------------------------------

def _norm_alnum(s: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def _match_species_norm(s: Any) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def species_alias_candidates(bundle: DatasetBundle, species_ictv: str, species_ncbi: str,
                             canonical: str = "") -> List[str]:
    names: List[str] = []
    for s in (species_ictv, species_ncbi, canonical):
        if s and s not in names:
            names.append(s)
    aliases = bundle.aliases or {}
    alias = aliases.get("alias") or {}
    canon = aliases.get("canon") or []
    target_lower = {n.strip().lower() for n in names if n}
    targets = set()
    for idx, cname in enumerate(canon):
        if str(cname).strip().lower() in target_lower:
            targets.add(idx)
            if str(cname) not in names:
                names.append(str(cname))
    def _targets(raw: Any) -> List[int]:
        if isinstance(raw, int):
            return [raw]
        if isinstance(raw, (list, tuple)):
            return [x for x in raw if isinstance(x, int)]
        return []

    for n in list(names):
        for t in _targets(alias.get(n.lower())):
            if 0 <= t < len(canon):
                targets.add(t)
                cn = str(canon[t])
                if cn not in names:
                    names.append(cn)
    if targets:
        for a, raw_t in alias.items():
            if isinstance(a, str) and any(t in targets for t in _targets(raw_t)):
                if a not in names:
                    names.append(a)
    return names


def lookup_host_vectors(bundle: DatasetBundle, query_id: str, species_ictv: str, species_ncbi: str) -> Dict[str, Any]:
    vh = bundle.virus_host or {}
    pairs = vh.get("pairs") or []
    cand = {s.strip().lower() for s in (species_ictv, species_ncbi) if s and s.strip()}
    host_counts: Dict[str, int] = {}
    if cand:
        for p in pairs:
            if not isinstance(p, (list, tuple)) or len(p) < 3:
                continue
            vname = str(p[0]).strip().lower()
            if vname in cand:
                hname = str(p[1]).strip()
                try:
                    cnt = int(p[2])
                except (TypeError, ValueError):
                    cnt = 0
                host_counts[hname] = host_counts.get(hname, 0) + cnt
    hosts_all = sorted(host_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    hosts = [{"name": h, "count": int(c), "source": "virus_host_full"} for h, c in hosts_all[:20]]

    re_data = bundle.relation or {}
    entry = None
    if species_ictv:
        entry = (re_data.get("viruses") or {}).get(species_ictv)
    if entry is None and species_ictv:
        entry = bundle.relation_lower.get(species_ictv.strip().lower())
    if entry is None and species_ncbi:
        entry = bundle.relation_lower.get(species_ncbi.strip().lower())
    if entry is None:
        # relation_evidence keys use canonical/common names (e.g. "Cucumber mosaic
        # virus" while ICTV is "Cucumovirus CMV"); try resolved aliases as a fallback.
        for alias in species_alias_candidates(bundle, species_ictv, species_ncbi, ""):
            if not alias:
                continue
            entry = (re_data.get("viruses") or {}).get(alias)
            if entry is None:
                entry = bundle.relation_lower.get(alias.strip().lower())
            if isinstance(entry, dict):
                break
    vectors: List[str] = []
    relation_hosts: List[str] = []
    transmission: List[Dict[str, Any]] = []
    relation_counts: Dict[str, Any] = {}
    if isinstance(entry, dict):
        relation_hosts = [str(x) for x in (entry.get("hosts") or [])][:20]
        vectors = [str(x) for x in (entry.get("vectors") or [])][:20]
        for it in (entry.get("items") or [])[:20]:
            if not isinstance(it, dict):
                continue
            dois = it.get("dois") or []
            doi = str(dois[0]) if isinstance(dois, list) and dois else ""
            transmission.append({
                "host": str(it.get("h", "") or ""),
                "vector": str(it.get("vec", "") or ""),
                "mode": str(it.get("t", "") or ""),
                "evidence_doi": doi,
            })
        for key in ("n", "nh", "nvec", "nd"):
            if key in entry:
                relation_counts[key] = entry.get(key)

    if hosts_all:
        note = ("Host range comes from virus_host_full.json (GenBank host column plus curated "
                "host-range layer); transmission evidence comes from relation_evidence.json. "
                "Absence of a relation_evidence entry means no curated record, not absence of a vector.")
    else:
        note = ("No host-range rows matched this species in virus_host_full.json and no curated "
                "transmission entry was found in relation_evidence.json; this reflects missing "
                "curation/records, not absence of hosts or vectors.")

    return {
        "query_id": query_id,
        "species_ictv": species_ictv,
        "species_ncbi": species_ncbi,
        "hosts": hosts,
        "n_hosts": len(host_counts),
        "vectors": vectors,
        "n_vectors": len(vectors),
        "transmission": transmission,
        "n_transmission": len(transmission),
        "relation_hosts": relation_hosts,
        "relation_counts": relation_counts,
        "layers": ["virus_host_full.json", "relation_evidence.json"],
        "note": note,
    }


def lookup_symptoms(bundle: DatasetBundle, query_id: str, species_ictv: str, species_ncbi: str) -> Dict[str, Any]:
    dl = bundle.disease or {}
    virus_index = dl.get("virus_index") or {}
    diseases_index = dl.get("diseases") or {}
    name_map = dl.get("name_map") or {}

    candidates: List[str] = []
    for s in (species_ictv, species_ncbi):
        if s:
            k = _norm_alnum(s)
            if k and k not in candidates:
                candidates.append(k)
    matched_key = ""
    entry = None
    for k in candidates:
        if k in virus_index:
            matched_key = k
            entry = virus_index[k]
            break
    if entry is None:
        # name_map aliases (mapped key may point into virus_index)
        for k in candidates:
            mapped = name_map.get(k)
            if isinstance(mapped, str) and mapped in virus_index:
                matched_key = mapped
                entry = virus_index[mapped]
                break
    if entry is None:
        # scan virus_index values for exact name / ictv match (case-insensitive)
        ictv_l = (species_ictv or "").strip().lower()
        ncbi_l = (species_ncbi or "").strip().lower()
        for k, v in virus_index.items():
            if not isinstance(v, dict):
                continue
            v_ictv = str(v.get("ictv", "")).strip().lower()
            v_name = str(v.get("name", "")).strip().lower()
            if (ictv_l and v_ictv == ictv_l) or (ncbi_l and v_name == ncbi_l):
                matched_key = str(k)
                entry = v
                break

    diseases: List[Dict[str, Any]] = []
    if isinstance(entry, dict):
        our_ictv = str(entry.get("ictv") or species_ictv or "").strip().lower()
        our_name = str(entry.get("name") or species_ncbi or "").strip().lower()
        for did in (entry.get("diseases") or [])[:20]:
            d = diseases_index.get(did)
            if not isinstance(d, dict):
                continue
            labels = []
            for syn in (d.get("symptoms") or []):
                if isinstance(syn, dict):
                    lab = syn.get("label_en") or syn.get("key") or ""
                    if lab:
                        labels.append(str(lab))
                elif syn:
                    labels.append(str(syn))
            ev_status = ""
            for v in (d.get("viruses") or []):
                if not isinstance(v, dict):
                    continue
                v_ictv = str(v.get("ictv", "")).strip().lower()
                v_name = str(v.get("name", "")).strip().lower()
                if (our_ictv and v_ictv == our_ictv) or (our_name and v_name == our_name):
                    ev_status = str(v.get("evidence_status", "") or "")
                    break
            diseases.append({
                "id": str(did),
                "name": str(d.get("name", "") or ""),
                "symptoms": labels,
                "evidence_status": ev_status,
            })

    counts = entry.get("counts") if isinstance(entry, dict) and isinstance(entry.get("counts"), dict) else {}
    photo_count = int(counts.get("photos", 0) or 0)
    control_count = int(counts.get("control", 0) or 0)
    regulatory_count = int(counts.get("regulatory", 0) or 0)
    n_diseases = len(entry.get("diseases") or []) if isinstance(entry, dict) else 0
    if entry is not None:
        note = ("Disease and symptom rows are matched from disease_layers_index.json by normalized "
                "ICTV/NCBI name key; counts cover all diseases linked to the matched entry.")
    else:
        note = ("No virus entry in disease_layers_index.json matched this species (checked keys: %s); "
                "zero counts reflect missing index coverage, not absence of disease." %
                (", ".join(candidates) if candidates else "none"))

    return {
        "query_id": query_id,
        "species_ictv": species_ictv,
        "species_ncbi": species_ncbi,
        "matched_key": matched_key,
        "diseases": diseases,
        "n_diseases": int(n_diseases),
        "photo_count": photo_count,
        "control_count": control_count,
        "regulatory_count": regulatory_count,
        "source": "disease_layers_index.json",
        "note": note,
    }


def lookup_quarantine(bundle: DatasetBundle, query_id: str, species_ictv: str, species_ncbi: str) -> Dict[str, Any]:
    rows = bundle.regulatory or []
    ictv_l = (species_ictv or "").strip().lower()
    ncbi_l = (species_ncbi or "").strip().lower()
    target_norms = {_norm_alnum(x) for x in (ictv_l, ncbi_l) if x}

    matched: List[Dict[str, Any]] = []
    match_mode = "none"
    if ictv_l:
        strict = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            if str(r.get("virus_ictv_name", "")).strip().lower() == ictv_l:
                strict.append(r)
        if strict:
            matched = strict
            match_mode = "ictv_name"

    if not matched and target_norms:
        fallback = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            vals = [r.get("virus_name_raw", ""), r.get("virus_ictv_name", "")]
            hit = False
            for v in vals:
                vs = str(v or "").strip().lower()
                if not vs:
                    continue
                if vs == ictv_l or vs == ncbi_l:
                    hit = True
                    break
                if _norm_alnum(vs) in target_norms:
                    hit = True
                    break
            if hit:
                fallback.append(r)
        if fallback:
            matched = fallback
            match_mode = "fallback_raw_name"

    # deterministic order + dedupe on (iso3, status_group, status_raw)
    matched = sorted(
        matched,
        key=lambda r: (
            str(r.get("iso3") or r.get("jurisdiction_id") or ""),
            str(r.get("status_group") or ""),
            str(r.get("status_raw") or ""),
            str(r.get("status_id") or ""),
        ),
    )
    seen = set()
    deduped: List[Dict[str, Any]] = []
    for r in matched:
        iso3 = str(r.get("iso3") or r.get("jurisdiction_id") or "")
        key = (iso3, str(r.get("status_group") or ""), str(r.get("status_raw") or ""))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)

    out_rows = []
    for r in deduped[:25]:
        out_rows.append({
            "iso3": str(r.get("iso3") or r.get("jurisdiction_id") or ""),
            "name": str(r.get("jurisdiction_name") or ""),
            "status_group": str(r.get("status_group") or ""),
            "status_raw": str(r.get("status_raw") or ""),
            "coverage": str(r.get("coverage") or ""),
            "source_url": str(r.get("source_url") or ""),
        })
    jurisdictions = sorted({row["iso3"] for row in out_rows if row["iso3"]})
    note = ("Regulatory status varies by jurisdiction and edition; consult the official source; "
            "missing row = not curated, not 'not regulated'.")
    return {
        "query_id": query_id,
        "species_ictv": species_ictv,
        "species_ncbi": species_ncbi,
        "match_mode": match_mode,
        "n_rows": len(deduped),
        "n_jurisdictions": len(jurisdictions),
        "jurisdictions": jurisdictions,
        "rows": out_rows,
        "note": note,
    }


def primers_batch(bundle: DatasetBundle, query_candidates: Dict[str, List[str]]) -> Dict[str, Dict[str, Any]]:
    """Single streaming pass over primer_reference.tsv for all queries' species names."""
    fpath = bundle.d / "primers" / "primer_reference.tsv"
    # normalized species-label -> set(query_ids)
    name_to_queries: Dict[str, set] = {}
    for qid, names in query_candidates.items():
        for n in names:
            nk = _match_species_norm(n)
            if nk:
                name_to_queries.setdefault(nk, set()).add(qid)

    matches: Dict[str, List[Dict[str, str]]] = {qid: [] for qid in query_candidates}
    species_keys: Dict[str, str] = {qid: "" for qid in query_candidates}
    file_exists = fpath.is_file()
    if file_exists and name_to_queries:
        with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
            header_line = fh.readline()
            if header_line:
                header = [h.lstrip("\ufeff").strip() for h in header_line.rstrip("\r\n").split("\t")]
                idx = {name: i for i, name in enumerate(header)}
                si = idx.get("Species")
                ti = idx.get("Type")
                fi = idx.get("Fwd_Seq")
                ri = idx.get("Rev_Seq")
                pi = idx.get("Pair_ID")
                if None not in (si, ti, fi, ri):
                    for line in fh:
                        if not line.strip():
                            continue
                        parts = line.rstrip("\r\n").split("\t")
                        if len(parts) <= max(si, ti, fi, ri):
                            continue
                        raw_sp = parts[si].strip()
                        nk = _match_species_norm(raw_sp)
                        qids = name_to_queries.get(nk)
                        if not qids:
                            continue
                        pid = parts[pi].strip() if pi is not None and pi < len(parts) else ""
                        rec = {
                            "type": parts[ti].strip(),
                            "fwd": parts[fi].strip(),
                            "rev": parts[ri].strip(),
                            "pair_id": pid,
                        }
                        for qid in qids:
                            matches[qid].append(rec)
                            if not species_keys[qid]:
                                species_keys[qid] = raw_sp

    results: Dict[str, Dict[str, Any]] = {}
    for qid in query_candidates:
        rows = matches[qid]
        seen = set()
        uniq: List[Dict[str, str]] = []
        for r in rows:
            key = (r["type"], r["fwd"], r["rev"])
            if key in seen:
                continue
            seen.add(key)
            uniq.append(r)
        uniq.sort(key=lambda r: (r["type"], r["pair_id"], r["fwd"], r["rev"]))
        top = [
            {"type": r["type"], "fwd": r["fwd"], "rev": r["rev"], "pair_id": r["pair_id"]}
            for r in uniq[:10]
        ]
        if rows:
            note = ("Primer candidates are matched by species label in primer_reference.tsv "
                    "(case-insensitive, accent-normalised); source validation_status is not_in_release; "
                    "check /primers/ for curated context.")
        else:
            checked = sorted({n for n in query_candidates.get(qid, []) if n})[:8]
            if not file_exists:
                note = "primer_reference.tsv was not found on disk; 0 primer rows returned. Check /primers/."
            else:
                note = ("No primer rows in primer_reference.tsv matched species labels for this query "
                        "(checked: %s); 0 is an honest match result, not a claim that no primers exist. "
                        "Check /primers/ for curated context." % (", ".join(checked) if checked else "none"))
        results[qid] = {
            "species_key": species_keys[qid],
            "n_rows": len(rows),
            "n_pairs": len(uniq),
            "rows": top,
            "note": note,
        }
    return results


def make_primers_block(query_id: str, species_ictv: str, species_ncbi: str, match: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "query_id": query_id,
        "species_ictv": species_ictv,
        "species_ncbi": species_ncbi,
        "species_key": match.get("species_key", ""),
        "n_rows": int(match.get("n_rows", 0)),
        "n_pairs": int(match.get("n_pairs", 0)),
        "rows": match.get("rows", []),
        "source": "primers/primer_reference.tsv",
        "note": match.get("note", ""),
    }


def lookup_evidence(bundle: DatasetBundle, query_id: str, species_ictv: str, species_ncbi: str) -> Dict[str, Any]:
    rows = bundle.evidence or []
    targets = {s.strip().lower() for s in (species_ictv, species_ncbi) if s and s.strip()}
    matched: List[Dict[str, Any]] = []
    if targets:
        for r in rows:
            if not isinstance(r, dict):
                continue
            if str(r.get("species", "")).strip().lower() in targets:
                matched.append(r)
    matched.sort(key=lambda r: (str(r.get("id", "")), str(r.get("source_url", ""))))
    records = []
    for r in matched[:50]:
        records.append({
            "id": str(r.get("id", "") or ""),
            "species": str(r.get("species", "") or ""),
            "dimension": str(r.get("dimension", "") or ""),
            "fact_type": str(r.get("fact_type", "") or ""),
            "value": str(r.get("value", "") or ""),
            "quote": str(r.get("quote", "") or ""),
            "source_url": str(r.get("source_url", "") or ""),
            "source_title": str(r.get("source_title", "") or ""),
            "authority": str(r.get("authority", "") or ""),
            "confidence": str(r.get("confidence", "") or ""),
            "review_status": str(r.get("review_status", "") or ""),
            "status": str(r.get("status", "") or ""),
            "doi": str(r.get("doi", "") or ""),
            "pmid": str(r.get("pmid", "") or ""),
        })
    note = ("Evidence records are source-linked candidates; check review_status; empty does not mean absence.")
    return {
        "query_id": query_id,
        "species_ictv": species_ictv,
        "species_ncbi": species_ncbi,
        "count": len(matched),
        "n_records": len(matched),
        "records": records,
        "note": note,
    }


def withheld_lookup_blocks(query_id: str, reason: str) -> Dict[str, Any]:
    """Empty species-specific blocks used when a sequence is uncertain."""
    note = (
        "Species-specific lookups were withheld because this sequence is uncertain (%s). "
        "The best-hit suggestion in the Classification block is not a classification."
        % (reason or "uncertain")
    )
    return {
        "host_vector": {
            "query_id": query_id, "status": "uncertain", "withheld": True,
            "species_ictv": "", "species_ncbi": "",
            "hosts": [], "n_hosts": 0, "vectors": [], "n_vectors": 0,
            "transmission": [], "n_transmission": 0,
            "relation_hosts": [], "relation_counts": {},
            "layers": ["virus_host_full.json", "relation_evidence.json"],
            "note": note,
        },
        "symptoms": {
            "query_id": query_id, "status": "uncertain", "withheld": True,
            "species_ictv": "", "species_ncbi": "", "matched_key": "",
            "diseases": [], "n_diseases": 0, "photo_count": 0,
            "control_count": 0, "regulatory_count": 0,
            "source": "disease_layers_index.json", "note": note,
        },
        "quarantine": {
            "query_id": query_id, "status": "uncertain", "withheld": True,
            "species_ictv": "", "species_ncbi": "",
            "n_rows": 0, "rows": [], "n_jurisdictions": 0, "jurisdictions": [],
            "match_mode": "withheld", "note": note,
        },
        "primers": {
            "query_id": query_id, "status": "uncertain", "withheld": True,
            "species_ictv": "", "species_ncbi": "", "species_key": "",
            "n_rows": 0, "n_pairs": 0, "rows": [],
            "source": "primers/primer_reference.tsv", "note": note,
        },
        "evidence": {
            "query_id": query_id, "status": "uncertain", "withheld": True,
            "species_ictv": "", "species_ncbi": "",
            "count": 0, "n_records": 0, "records": [], "note": note,
        },
    }


# ---------------------------------------------------------------------------
# neighbour-joining phylogeny (pure Python)
# ---------------------------------------------------------------------------

def _sanitize_tip(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_.\-]+", "_", str(text or ""))
    s = s.strip("_") or "tip"
    return s[:80]


def _jaccard_distance(a: Sequence[int], b: Sequence[int]) -> float:
    sa = set(a)
    sb = set(b)
    if not sa and not sb:
        return 1.0
    inter = len(sa & sb)
    union = len(sa) + len(sb) - inter
    if union <= 0:
        return 1.0
    j = inter / float(union)
    d = 1.0 - j
    return max(0.0, min(1.0, d))


def _fmt_branch(x: float) -> str:
    if x < 0:
        x = 0.0
    return "%.5f" % x


def build_nj_tree(tip_names: List[str], dist: Dict[Tuple[int, int], float]) -> str:
    """Neighbour-joining Newick string for n >= 3 tips (deterministic tie-break)."""
    n = len(tip_names)
    if n == 0:
        return ";"
    if n == 1:
        return tip_names[0] + ";"
    if n == 2:
        return "(%s,%s);" % (tip_names[0], tip_names[1])

    nodes: Dict[int, Dict[str, Any]] = {}
    for i, name in enumerate(tip_names):
        nodes[i] = {"label": name, "children": []}
    active = list(range(n))
    d: Dict[Tuple[int, int], float] = {}
    for i in range(n):
        for j in range(n):
            if i != j:
                d[(i, j)] = float(dist.get((i, j), dist.get((j, i), 0.0)))
    next_id = n

    while len(active) > 3:
        m = len(active)
        r: Dict[int, float] = {}
        for i in active:
            r[i] = sum(d[(i, j)] for j in active if j != i)
        best_key = None
        best_pair = None
        for ai in range(m):
            i = active[ai]
            for bi in range(ai + 1, m):
                j = active[bi]
                q = (m - 2) * d[(i, j)] - r[i] - r[j]
                key = (q, i, j)
                if best_key is None or key < best_key:
                    best_key = key
                    best_pair = (i, j)
        i, j = best_pair  # type: ignore[misc]
        dij = d[(i, j)]
        li = 0.5 * dij + (r[i] - r[j]) / (2.0 * (m - 2))
        lj = dij - li
        u = next_id
        next_id += 1
        nodes[u] = {"label": None, "children": [(i, li), (j, lj)]}
        # distances from u to other active nodes
        new_du: Dict[int, float] = {}
        for k in active:
            if k == i or k == j:
                continue
            duk = 0.5 * (d[(i, k)] + d[(j, k)] - dij)
            new_du[k] = duk
        for k, v in new_du.items():
            d[(u, k)] = v
            d[(k, u)] = v
        active = [x for x in active if x != i and x != j]
        active.append(u)

    a, b, c = active
    dab = d[(a, b)]
    dac = d[(a, c)]
    dbc = d[(b, c)]
    xa = 0.5 * (dab + dac - dbc)
    xb = dab - xa
    xc = dac - xa

    def subtree(node_id: int) -> str:
        nd = nodes[node_id]
        lab = nd["label"]
        if lab is not None:
            return lab
        parts = []
        for ch, length in nd["children"]:
            parts.append(subtree(ch) + ":" + _fmt_branch(length))
        return "(" + ",".join(parts) + ")"

    return "(%s:%s,%s:%s,%s:%s);" % (
        subtree(a), _fmt_branch(xa),
        subtree(b), _fmt_branch(xb),
        subtree(c), _fmt_branch(xc),
    )


# ---------------------------------------------------------------------------
# rendering helpers
# ---------------------------------------------------------------------------

def _tsv_value(v: Any) -> str:
    if v is None:
        return ""
    s = str(v)
    s = s.replace("\t", " ").replace("\r", " ").replace("\n", " ")
    return s


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp%d" % os.getpid())
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _json_dumps_pretty(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _sha256_file(path: Path) -> Tuple[int, str]:
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            n += len(chunk)
            h.update(chunk)
    return n, h.hexdigest()


def _wrap_seq(seq: str, width: int = 70) -> str:
    return "\n".join(seq[i:i + width] for i in range(0, len(seq), width))


def _render_output_readme(params: Dict[str, Any], data_version: str, engine_version: str) -> str:
    lines = [
        "PlantVirusDB end_to_end analysis output - README",
        "================================================",
        "Engine version : %s" % engine_version,
        "Data version   : %s" % data_version,
        "Parameters     : min_len=%s, min_containment=%s, max_sequences=%s, kmer_k=%s, tree_top_n=%s" % (
            params.get("min_len"), params.get("min_containment"), params.get("max_sequences"),
            params.get("kmer_k"), params.get("tree_top_n")),
        "",
        "Files in this directory",
        "------------------------",
        "summary.tsv",
        "  One row per input sequence. Columns (tab-separated):",
        "  query_id, length, status, reason, confidence, best_accession, species_ictv,",
        "  species_ncbi, family, genus, kmer_containment, aligned_identity_pct, n_orfs,",
        "  n_hosts, n_vectors, n_diseases, n_regulatory_rows, n_primers, n_evidence_records, title.",
        "  status is 'classified' or 'uncertain'; reason is empty for classified rows and",
        "  'too_short' / 'below_containment_threshold' for uncertain rows. For uncertain rows the",
        "  species columns name the best-hit suggestion only and must not be read as a",
        "  classification; species-specific lookup blocks are withheld and their counts are 0.",
        "  aligned_identity_pct is computed for the primary sequence's best hit",
        "  (empty when unavailable/skipped).",
        "",
        "blocks.json",
        "  Full machine-readable result (UTF-8 JSON, keys sorted): schema, generated, data_version,",
        "  engine_version, title, params, primary_query_id, summary, sequences, blocks, sources.",
        "  blocks contains: classification, identity, annotation, host_vector, symptoms,",
        "  quarantine, primers, phylogeny, evidence. Blocks describe the primary (first) input",
        "  sequence; `sequences` carries a mini classification for every input sequence.",
        "",
        "closest_hits.tsv",
        "  Top k-mer screening hits for the primary sequence (up to 20). Columns:",
        "  query_id, rank, accession, species_ictv, species_ncbi, family, genus, containment,",
        "  jaccard, aligned_identity_pct, length.",
        "",
        "orfs.tsv",
        "  Six-frame ORF predictions (ATG start, standard genetic code, minimum 100 nt), top 50",
        "  longest ORFs per sequence. Columns:",
        "  query_id, orf_id, strand, start, end, length_nt, length_aa, protein_preview.",
        "  start/end are 1-based inclusive coordinates on the input sequence (both strands).",
        "",
        "tree.newick",
        "  Exploratory neighbour-joining tree built from k-mer Jaccard distances (1 - Jaccard,",
        "  clipped to [0,1]) among the primary query and its top `tree_top_n` reference hits.",
        "  Tips are named query_<id> and ref_<accession> (colon is reserved in Newick and is",
        "  replaced by underscore in the sanitised tip names). Branch lengths are substitutions",
        "  per k-mer position proxy from Jaccard distance; negative NJ limbs are clamped to 0.",
        "",
        "manifest.json",
        "  Input sha256/lengths, params, dataset versions, method notes, and size/sha256 for every",
        "  other output file.",
        "",
        "uncertain/reasons.json",
        "  JSON object mapping each uncertain query id to {reason, best_containment, best_accession}.",
        "  Always present ({} when every sequence is classified).",
        "uncertain/unclassified.fasta",
        "  FASTA of sequences that were uncertain (present only when at least one is uncertain).",
        "uncertain/README.txt",
        "  Notes on the uncertain output directory.",
        "",
        "Methods and boundaries",
        "----------------------",
        "- Screening: scaled MinHash (FracMinHash) canonical k-mer sketch against the reference",
        "  panel (preferring Plant_Virus_Ref.nr.fasta). A 32-bit mixed hash of each canonical",
        "  k-mer is retained if below a fixed 1/16 threshold (about 300 hashes per 5 kb);",
        "  containment = |query sketch INTERSECT ref sketch| / |query sketch|, jaccard =",
        "  |INTERSECT| / |UNION|. This is a fast similarity heuristic, not a diagnostic test.",
        "- Classification: sequence length < min_len -> uncertain/too_short; otherwise best",
        "  containment < min_containment -> uncertain/below_containment_threshold; else",
        "  classified. confidence: high if containment >= 0.8 or aligned identity >= 95%,",
        "  medium if containment >= 0.5, else low. A best hit is a similarity suggestion, not a",
        "  diagnosis.",
        "- aligned_identity_pct (optional): local pairwise alignment identity = identities /",
        "  (identities + mismatches + gap columns) * 100 over the best local alignment, computed",
        "  with Biopython (PairwiseAligner local mode) only for the primary sequence's best hit",
        "  and only when both sequences are <= 20 kb.",
        "- Annotation: six-frame ORF prediction (ATG start only; TAA/TAG/TGA stops; standard",
        "  genetic code; minimum 100 nt). No homology/domain annotation is performed; the protein",
        "  preview is the first 20 translated residues of the predicted frame.",
        "- Phylogeny: neighbour-joining on k-mer Jaccard distance (exploratory; no substitution",
        "  model, alignment or bootstrap).",
        "- Host/vector, disease/symptoms, quarantine, primer and evidence blocks are deterministic",
        "  lookups in the local datasets listed in manifest.json / blocks.sources and run only for",
        "  classified sequences. Uncertain sequences keep empty blocks with withheld=true and a",
        "  note. Missing rows mean 'not curated/matched in this local layer', not a negative.",
        "- Quarantine: status varies by jurisdiction and edition; consult the official source_url.",
        "- Evidence records: source-linked candidates; check review_status; empty does not mean",
        "  absence.",
        "",
    ]
    return "\n".join(lines)


def _render_uncertain_readme() -> str:
    return (
        "PlantVirusDB end_to_end analysis - uncertain output directory\n"
        "============================================================\n\n"
        "This directory always exists so downstream consumers can rely on it.\n\n"
        "Files:\n"
        "  reasons.json\n"
        "    JSON object mapping each uncertain query id to:\n"
        "      {\"reason\": \"too_short\" | \"below_containment_threshold\",\n"
        "       \"best_containment\": number,\n"
        "       \"best_accession\": string}\n"
        "    It is {} when every input sequence was classified.\n\n"
        "  unclassified.fasta\n"
        "    FASTA of the uncertain input sequences (normalised uppercase; U -> T), wrapped at\n"
        "    70 nt. Present only when at least one sequence is uncertain.\n\n"
        "Reason codes:\n"
        "  too_short                     sequence length < params.min_len\n"
        "  below_containment_threshold   best k-mer containment < params.min_containment\n\n"
        "Uncertain means the automated similarity/length criteria were not met; it is not a\n"
        "negative diagnosis. Species-specific lookup blocks are withheld for uncertain\n"
        "sequences; see ../README.txt and ../blocks.json for the best-hit suggestions.\n"
    )


# ---------------------------------------------------------------------------
# main orchestration
# ---------------------------------------------------------------------------

def run_analysis(
    fasta_text: str,
    params: Optional[Dict[str, Any]],
    out_dir: str,
    *,
    title: str = "",
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Run the end_to_end analysis, write output files to out_dir, return result dict."""
    norm = normalize_params(params, title if (title is not None and str(title).strip() != "") else None)
    run_title = norm["title"]

    if generated_at:
        ts = normalize_timestamp(generated_at)
    else:
        env_date = os.environ.get("PVDB_ANALYZE_DATE")
        ts = normalize_timestamp(env_date) if env_date else _utc_now()

    records = parse_fasta_text(fasta_text, max_sequences=norm["max_sequences"])

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    for name in ("summary.tsv", "blocks.json", "closest_hits.tsv", "orfs.tsv",
                 "tree.newick", "manifest.json", "README.txt"):
        p = out_path / name
        if p.is_file():
            try:
                p.unlink()
            except OSError:
                pass
    uncertain_dir = out_path / "uncertain"
    if uncertain_dir.exists():
        shutil.rmtree(uncertain_dir)
    uncertain_dir.mkdir(parents=True, exist_ok=True)

    bundle = DatasetBundle()
    data_version = bundle.data_version
    k = norm["kmer_k"]
    tree_top_n = norm["tree_top_n"]
    min_len = norm["min_len"]
    min_cont = norm["min_containment"]

    index = get_panel_index(k)
    panel_size = int(index.get("n_seqs", 0))
    panel_sketch_count = sum(len(e.get("sketch") or []) for e in index["sequences"])
    screen_limit = max(20, tree_top_n + 5)

    # ---- pass 1: screening + ORFs + per-sequence classification ----
    seq_states: List[Dict[str, Any]] = []
    for rec in records:
        qid = rec["id"]
        seq = rec["sequence"]
        scr = screen_sequence(seq, k, index, screen_limit)
        # Zero-containment entries are arbitrary tie-order accessions, not hits.
        positive_hits = [h for h in scr["top"] if float(h[0]) > 0.0]
        hits_min: List[Dict[str, Any]] = []
        for rank, (cont, jac, acc) in enumerate(positive_hits[: tree_top_n + 5], 1):
            meta = bundle.lookup_meta(acc)
            hits_min.append({
                "rank": rank,
                "accession": acc,
                "species_ictv": meta.get("species_ictv", ""),
                "species_ncbi": meta.get("species_ncbi", ""),
                "family": meta.get("family", ""),
                "genus": meta.get("genus", ""),
                "order": meta.get("order", ""),
                "length": int(meta["length"]) if meta.get("length") is not None else 0,
                "segment": meta.get("segment", ""),
                "containment": round(float(cont), 6),
                "jaccard": round(float(jac), 6),
            })
        # full top-20 hit list for closest_hits.tsv
        hits_20: List[Dict[str, Any]] = []
        for rank, (cont, jac, acc) in enumerate(positive_hits[:20], 1):
            meta = bundle.lookup_meta(acc)
            hits_20.append({
                "rank": rank,
                "accession": acc,
                "species_ictv": meta.get("species_ictv", ""),
                "species_ncbi": meta.get("species_ncbi", ""),
                "family": meta.get("family", ""),
                "genus": meta.get("genus", ""),
                "length": int(meta["length"]) if meta.get("length") is not None else 0,
                "containment": round(float(cont), 6),
                "jaccard": round(float(jac), 6),
            })

        orf_res = find_orfs(seq, MIN_ORF_NT, MAX_ORF_ROWS)

        best_hit_min = hits_min[0] if hits_min else None
        if best_hit_min is not None:
            best_meta = bundle.lookup_meta(best_hit_min["accession"])
            best_acc = best_hit_min["accession"]
            best_cont = float(best_hit_min["containment"])
        else:
            best_meta = {
                "accession": "", "species_ncbi": "", "species_ictv": "", "segment": "",
                "length": None, "family": "", "genus": "", "order": "",
                "species_canonical": "", "completeness": "",
            }
            best_acc = ""
            best_cont = 0.0

        if len(seq) < min_len:
            status = "uncertain"
            reason = "too_short"
        elif best_hit_min is None or best_cont < min_cont:
            status = "uncertain"
            reason = "below_containment_threshold"
        else:
            status = "classified"
            reason = ""

        seq_states.append({
            "id": qid,
            "sequence": seq,
            "length": len(seq),
            "screen": scr,
            "hits_min": hits_min,
            "hits_20": hits_20,
            "best_hit_min": best_hit_min,
            "best_meta": best_meta,
            "best_acc": best_acc,
            "best_cont": best_cont,
            "orf_res": orf_res,
            "status": status,
            "reason": reason,
            "confidence": "low",
        })

    # ---- batch primer lookup across all sequences ----
    candidates_by_qid: Dict[str, List[str]] = {}
    for st in seq_states:
        m = st["best_meta"]
        candidates_by_qid[st["id"]] = species_alias_candidates(
            bundle, m.get("species_ictv", ""), m.get("species_ncbi", ""),
            m.get("species_canonical", "") or "",
        )
    primer_matches = primers_batch(bundle, candidates_by_qid)

    # ---- pass 2: aligned identity (primary only), lookups, confidence ----
    primary = seq_states[0]
    primary_aligned_identity: Optional[float] = None
    primary_tip_accessions: List[str] = []

    for idx_state, st in enumerate(seq_states):
        m = st["best_meta"]
        hits_min = st["hits_min"]
        best_acc = st["best_acc"]
        best_cont = st["best_cont"]
        aligned_identity: Optional[float] = None
        if idx_state == 0 and best_acc:
            ref_seq = fetch_fasta_sequence(bundle.panel["panel"], best_acc)
            if ref_seq:
                aligned_identity = aligned_identity_pct(st["sequence"], ref_seq)
            primary_aligned_identity = aligned_identity
            if len(hits_min) > 0:
                hits_min[0]["aligned_identity_pct"] = aligned_identity
        for h in hits_min[1:]:
            if "aligned_identity_pct" not in h:
                h["aligned_identity_pct"] = None

        # classification decision + confidence
        if len(st["sequence"]) < min_len:
            status, reason = "uncertain", "too_short"
        elif st["best_hit_min"] is None or best_cont < min_cont:
            status, reason = "uncertain", "below_containment_threshold"
        else:
            status, reason = "classified", ""
        if status == "classified":
            if best_cont >= 0.8 or (aligned_identity is not None and aligned_identity >= 95.0):
                confidence = "high"
            elif best_cont >= 0.5:
                confidence = "medium"
            else:
                confidence = "low"
        else:
            confidence = "low"
        st["status"] = status
        st["reason"] = reason
        st["confidence"] = confidence
        st["aligned_identity"] = aligned_identity

        # Lookup blocks are species-specific: run them only for classified sequences.
        # Uncertain sequences keep empty blocks with a withheld note, so a spurious
        # best-hit suggestion never carries host/vector, primer or evidence rows.
        species_ictv = m.get("species_ictv", "") or ""
        species_ncbi = m.get("species_ncbi", "") or ""
        if status == "classified":
            pmatch = primer_matches.get(st["id"], {"species_key": "", "n_rows": 0, "n_pairs": 0, "rows": [], "note": ""})
            blocks = {
                "host_vector": lookup_host_vectors(bundle, st["id"], species_ictv, species_ncbi),
                "symptoms": lookup_symptoms(bundle, st["id"], species_ictv, species_ncbi),
                "quarantine": lookup_quarantine(bundle, st["id"], species_ictv, species_ncbi),
                "primers": make_primers_block(st["id"], species_ictv, species_ncbi, pmatch),
                "evidence": lookup_evidence(bundle, st["id"], species_ictv, species_ncbi),
            }
        else:
            blocks = withheld_lookup_blocks(st["id"], reason)
        st["lookup_blocks"] = blocks

        best_hit_obj = None
        if st["best_hit_min"] is not None:
            best_hit_obj = {
                "accession": best_acc,
                "species_ictv": species_ictv,
                "species_ncbi": species_ncbi,
                "family": m.get("family", "") or "",
                "genus": m.get("genus", "") or "",
                "order": m.get("order", "") or "",
                "length": int(m["length"]) if m.get("length") is not None else int(st["best_hit_min"].get("length", 0)),
                "segment": m.get("segment", "") or "",
                "kmer_containment": round(float(best_cont), 6),
                "aligned_identity_pct": aligned_identity,
                "confidence": confidence,
                "status": status,
            }
        st["best_hit_obj"] = best_hit_obj

        # summary row (numeric/None; formatted when writing TSV)
        st["summary_row"] = {
            "query_id": st["id"],
            "length": int(st["length"]),
            "status": status,
            "reason": reason,
            "confidence": confidence,
            "best_accession": best_acc,
            "species_ictv": species_ictv,
            "species_ncbi": species_ncbi,
            "family": m.get("family", "") or "",
            "genus": m.get("genus", "") or "",
            "kmer_containment": round(float(best_cont), 6) if st["best_hit_min"] is not None else None,
            "aligned_identity_pct": aligned_identity,
            "n_orfs": int(st["orf_res"]["n_orfs"]),
            "n_hosts": int(blocks["host_vector"]["n_hosts"]),
            "n_vectors": int(blocks["host_vector"]["n_vectors"]),
            "n_diseases": int(blocks["symptoms"]["n_diseases"]),
            "n_regulatory_rows": int(blocks["quarantine"]["n_rows"]),
            "n_primers": int(blocks["primers"]["n_pairs"]),
            "n_evidence_records": int(blocks["evidence"]["count"]),
            "title": run_title,
        }

    # ---- primary blocks ----
    pblocks_lookup = primary["lookup_blocks"]
    pmeta = primary["best_meta"]
    pbest_obj = primary["best_hit_obj"]

    classification_block = {
        "query_id": primary["id"],
        "length": int(primary["length"]),
        "status": primary["status"],
        "reason": primary["reason"],
        "confidence": primary["confidence"],
        "best_hit": pbest_obj,
        "hits": primary["hits_min"],
        "sketch_size": int(primary["screen"]["sketch_size"]),
        "note": ("Best similarity hit, not a diagnosis. k-mer containment is a scaled-MinHash "
                 "sketch estimate against the reference panel; uncertain status means the "
                 "length/containment thresholds were not met, best_hit is only a suggestion, "
                 "and species-specific lookups are withheld."),
    }

    identity_top = []
    for h in primary["hits_min"][:5]:
        identity_top.append({
            "accession": h["accession"],
            "species": h.get("species_ictv") or h.get("species_ncbi") or "",
            "containment": round(float(h["containment"]), 6),
            "jaccard": round(float(h["jaccard"]), 6),
            "aligned_identity_pct": h.get("aligned_identity_pct"),
        })
    identity_block = {
        "query_id": primary["id"],
        "method": (
            "Scaled MinHash k-mer containment (k=%d, 32-bit hashes, 1/%d sampling; approx. "
            "300-hash sketch per 5 kb) vs %s; aligned_identity_pct from local pairwise "
            "alignment (Biopython, if available) for the best hit only"
            % (k, SKETCH_SAMPLING_DENOM, rel_to_root(bundle.panel["panel"]))
        ),
        "top_hits": identity_top,
        "note": ("aligned_identity_pct is computed only for the best hit (null for other rows); "
                 "local alignment identity = identities / (identities + mismatches + gap columns) * 100."),
    }

    annotation_block = {
        "query_id": primary["id"],
        "n_orfs": int(primary["orf_res"]["n_orfs"]),
        "n_returned": int(primary["orf_res"]["n_returned"]),
        "min_length_nt": int(MIN_ORF_NT),
        "max_rows": int(MAX_ORF_ROWS),
        "orfs": primary["orf_res"]["orfs"],
        "top_orfs": primary["orf_res"]["orfs"],
        "note": "Six-frame ORF prediction (ATG start, standard code); no homology annotation.",
    }

    # ---- phylogeny block ----
    phylo_hits = primary["hits_min"][:tree_top_n]
    accents = [h["accession"] for h in phylo_hits if h.get("accession")]
    ref_sketch_by_acc: Dict[str, List[int]] = {}
    if accents:
        wanted = set(accents)
        for entry in index["sequences"]:
            if entry.get("accession") in wanted:
                ref_sketch_by_acc[entry["accession"]] = entry.get("sketch") or []
    query_tip = "query_" + _sanitize_tip(primary["id"])
    tip_names: List[str] = [query_tip]
    tip_sketches: List[List[int]] = [primary["screen"]["sketch"]]
    for acc in accents:
        if acc in ref_sketch_by_acc:
            tip_names.append("ref_" + _sanitize_tip(acc))
            tip_sketches.append(ref_sketch_by_acc[acc])
    n_tips = len(tip_names)
    dist_map: Dict[Tuple[int, int], float] = {}
    for i in range(n_tips):
        for j in range(i + 1, n_tips):
            dij = _jaccard_distance(tip_sketches[i], tip_sketches[j])
            dist_map[(i, j)] = dij
            dist_map[(j, i)] = dij
    newick = build_nj_tree(tip_names, dist_map)
    phylogeny_block = {
        "query_id": primary["id"],
        "n_tips": n_tips,
        "tips": tip_names,
        "newick": newick,
        "method": "Neighbor-joining on k-mer Jaccard distance (exploratory)",
        "note": ("Exploratory tree from k-mer Jaccard distances (1 - Jaccard, clipped to [0,1]) "
                 "among the query and top %d reference hits; not a substitution-model phylogeny."
                 % tree_top_n),
    }

    # ---- evidence block + sources ----
    evidence_block = dict(pblocks_lookup["evidence"])
    hv = pblocks_lookup["host_vector"]
    sym = pblocks_lookup["symptoms"]
    qua = pblocks_lookup["quarantine"]
    pri = pblocks_lookup["primers"]
    ev = pblocks_lookup["evidence"]

    sources = [
        {
            "layer": "screening_panel",
            "dataset": rel_to_root(bundle.panel["panel"]),
            "version": data_version,
            "url": "/analyze/",
            "n": int(panel_size),
        },
        {
            "layer": "reference_metadata",
            "dataset": rel_to_root(bundle.panel["info"]),
            "version": data_version,
            "url": "/reference/",
            "n": len(primary["hits_min"]),
        },
        {
            "layer": "host_range",
            "dataset": "data/site/virus_host_full.json",
            "version": data_version,
            "url": "/relations/",
            "n": int(hv["n_hosts"]),
        },
        {
            "layer": "transmission_evidence",
            "dataset": "data/site/relation_evidence.json",
            "version": data_version,
            "url": "/relations/",
            "n": int(hv["n_transmission"]),
        },
        {
            "layer": "diseases_symptoms",
            "dataset": "data/site/disease_layers_index.json",
            "version": data_version,
            "url": "/diseases/",
            "n": int(sym["n_diseases"]),
        },
        {
            "layer": "regulatory_status",
            "dataset": "data/site/virus_regulatory_status.json",
            "version": data_version,
            "url": "/regulatory/",
            "n": int(qua["n_rows"]),
        },
        {
            "layer": "primers",
            "dataset": "data/site/primers/primer_reference.tsv",
            "version": data_version,
            "url": "/primers/",
            "n": int(pri["n_rows"]),
        },
        {
            "layer": "evidence_records",
            "dataset": "data/site/evidence.json",
            "version": data_version,
            "url": "/evidence/",
            "n": int(ev["count"]),
        },
    ]
    evidence_block["sources"] = sources

    blocks = {
        "classification": classification_block,
        "identity": identity_block,
        "annotation": annotation_block,
        "host_vector": hv,
        "symptoms": sym,
        "quarantine": qua,
        "primers": pri,
        "phylogeny": phylogeny_block,
        "evidence": evidence_block,
    }

    summary_rows = [st["summary_row"] for st in seq_states]
    n_classified = sum(1 for st in seq_states if st["status"] == "classified")
    n_uncertain = sum(1 for st in seq_states if st["status"] == "uncertain")
    total_nt = sum(int(st["length"]) for st in seq_states)
    summary_obj = {
        "n_sequences": len(seq_states),
        "n_classified": n_classified,
        "n_uncertain": n_uncertain,
        "total_nt": total_nt,
        "primary_query_id": primary["id"],
        "rows": summary_rows,
    }
    sequences_mini = []
    for st in seq_states:
        sequences_mini.append({
            "query_id": st["id"],
            "length": int(st["length"]),
            "status": st["status"],
            "reason": st["reason"],
            "confidence": st["confidence"],
            "best_accession": st["best_acc"],
            "species_ictv": st["summary_row"]["species_ictv"],
            "species_ncbi": st["summary_row"]["species_ncbi"],
            "kmer_containment": st["summary_row"]["kmer_containment"],
            "aligned_identity_pct": st["aligned_identity"],
            "n_orfs": int(st["orf_res"]["n_orfs"]),
        })

    blocks_obj: Dict[str, Any] = {
        "schema": BLOCKS_SCHEMA,
        "engine_version": ENGINE_VERSION,
        "generated": ts,
        "data_version": data_version,
        "title": run_title,
        "primary_query_id": primary["id"],
        "params": norm,
        "summary": summary_obj,
        "sequences": sequences_mini,
        "blocks": blocks,
        "sources": sources,
    }

    # ---- write output files ----
    summary_cols = [
        "query_id", "length", "status", "reason", "confidence", "best_accession",
        "species_ictv", "species_ncbi", "family", "genus", "kmer_containment",
        "aligned_identity_pct", "n_orfs", "n_hosts", "n_vectors", "n_diseases",
        "n_regulatory_rows", "n_primers", "n_evidence_records", "title",
    ]
    summary_lines = ["\t".join(summary_cols)]
    for row in summary_rows:
        vals = []
        for col in summary_cols:
            v = row.get(col)
            if col in ("kmer_containment",):
                vals.append(_tsv_value(("%.4f" % v) if v is not None else ""))
            elif col in ("aligned_identity_pct",):
                vals.append(_tsv_value(("%.2f" % v) if v is not None else ""))
            elif v is None:
                vals.append("")
            else:
                vals.append(_tsv_value(v))
        summary_lines.append("\t".join(vals))
    summary_tsv = "\n".join(summary_lines) + "\n"
    _atomic_write_text(out_path / "summary.tsv", summary_tsv)

    closest_cols = [
        "query_id", "rank", "accession", "species_ictv", "species_ncbi", "family",
        "genus", "containment", "jaccard", "aligned_identity_pct", "length",
    ]
    closest_lines = ["\t".join(closest_cols)]
    best_aligned_map = {h["accession"]: h.get("aligned_identity_pct") for h in primary["hits_min"]}
    for h in primary["hits_20"]:
        ai = best_aligned_map.get(h["accession"])
        closest_lines.append("\t".join([
            _tsv_value(primary["id"]),
            _tsv_value(h["rank"]),
            _tsv_value(h["accession"]),
            _tsv_value(h.get("species_ictv", "")),
            _tsv_value(h.get("species_ncbi", "")),
            _tsv_value(h.get("family", "")),
            _tsv_value(h.get("genus", "")),
            _tsv_value("%.4f" % float(h["containment"])),
            _tsv_value("%.4f" % float(h["jaccard"])),
            ("" if ai is None else _tsv_value("%.2f" % ai)),
            _tsv_value(h.get("length", "")),
        ]))
    _atomic_write_text(out_path / "closest_hits.tsv", "\n".join(closest_lines) + "\n")

    orf_cols = ["query_id", "orf_id", "strand", "start", "end", "length_nt", "length_aa", "protein_preview"]
    orf_lines = ["\t".join(orf_cols)]
    for st in seq_states:
        for o in st["orf_res"]["orfs"]:
            orf_lines.append("\t".join([
                _tsv_value(st["id"]), _tsv_value(o.get("orf_id", "")),
                _tsv_value(o.get("strand", "")), _tsv_value(o.get("start", "")),
                _tsv_value(o.get("end", "")), _tsv_value(o.get("length_nt", "")),
                _tsv_value(o.get("length_aa", "")), _tsv_value(o.get("protein_preview", "")),
            ]))
    _atomic_write_text(out_path / "orfs.tsv", "\n".join(orf_lines) + "\n")

    _atomic_write_text(out_path / "tree.newick", newick + "\n")

    # uncertain outputs
    uncertain_reasons: Dict[str, Dict[str, Any]] = {}
    uncertain_records: List[Tuple[str, str]] = []
    for st in seq_states:
        if st["status"] == "uncertain":
            uncertain_reasons[st["id"]] = {
                "reason": st["reason"],
                "best_containment": round(float(st["best_cont"]), 6),
                "best_accession": st["best_acc"] or "",
            }
            uncertain_records.append((st["id"], st["sequence"]))
    _atomic_write_text(
        uncertain_dir / "reasons.json",
        json.dumps(uncertain_reasons, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
    )
    _atomic_write_text(uncertain_dir / "README.txt", _render_uncertain_readme())
    if uncertain_records:
        chunks = []
        for qid, seq in uncertain_records:
            chunks.append(">%s\n%s\n" % (qid, _wrap_seq(seq, 70)))
        _atomic_write_text(uncertain_dir / "unclassified.fasta", "".join(chunks))

    blocks_text = _json_dumps_pretty(blocks_obj)
    _atomic_write_text(out_path / "blocks.json", blocks_text)
    _atomic_write_text(out_path / "README.txt", _render_output_readme(norm, data_version, ENGINE_VERSION))

    # ---- manifest ----
    written_files = [
        "summary.tsv", "blocks.json", "closest_hits.tsv", "orfs.tsv", "tree.newick",
        "README.txt", "uncertain/reasons.json", "uncertain/README.txt",
    ]
    if uncertain_records:
        written_files.append("uncertain/unclassified.fasta")
    files_meta: Dict[str, Dict[str, Any]] = {}
    for rel in sorted(written_files):
        p = out_path / rel
        size, digest = _sha256_file(p)
        files_meta[rel] = {"bytes": size, "sha256": digest}

    input_sha = hashlib.sha256(fasta_text.encode("utf-8")).hexdigest()
    method_notes = {
        "screening": (
            "Scaled MinHash (FracMinHash) canonical k-mer sketch, k=%d, 32-bit mixed hashes, "
            "fixed threshold 1/%d (~300 hashes per 5 kb), against %s (%d sequences, %d sketch hashes); "
            "containment = |Q∩R|/|Q|, jaccard = |Q∩R|/|Q∪R|."
            % (k, SKETCH_SAMPLING_DENOM, rel_to_root(bundle.panel["panel"]), panel_size, panel_sketch_count)
        ),
        "classification": (
            "len < min_len -> uncertain/too_short; best containment < min_containment -> "
            "uncertain/below_containment_threshold; else classified. Confidence high if "
            "containment >= 0.8 or aligned identity >= 95, medium if containment >= 0.5, else low. "
            "Best similarity hit is not a diagnosis. Uncertain sequences withhold species-specific "
            "lookup blocks and report zero lookup counts; zero-containment screening ties are not "
            "reported as hits."
        ),
        "aligned_identity": (
            "Optional Biopython local pairwise alignment (match 2, mismatch -1, gap open -5, "
            "extend -1) for the primary best hit when both sequences <= 20 kb; identity = "
            "identities / (identities + mismatches + gap columns) * 100."
        ),
        "annotation": "Six-frame ORF prediction (ATG start, TAA/TAG/TGA stop, standard code, min 100 nt); no homology annotation.",
        "phylogeny": "Neighbor-joining on k-mer Jaccard distance (1 - Jaccard, clipped [0,1]); exploratory.",
        "lookups": (
            "Deterministic lookups by best-hit species in virus_host_full.json, relation_evidence.json, "
            "disease_layers_index.json, virus_regulatory_status.json, primers/primer_reference.tsv, and "
            "evidence.json are run only for classified sequences; uncertain sequences receive empty, "
            "withheld blocks. Missing rows are reported honestly as zero/empty."
        ),
        "primary_sequence": "Blocks describe the first input sequence; `sequences` holds mini classifications for all input sequences.",
    }

    dataset_entries = [
        {"path": rel_to_root(bundle.panel["panel"]), "role": "screening panel FASTA", "version": data_version},
        {"path": rel_to_root(bundle.panel["info"]), "role": "reference metadata TSV", "version": data_version},
        {"path": "data/site/virus_host_full.json", "role": "host range and virus taxonomy (order)", "version": data_version},
        {"path": "data/site/relation_evidence.json", "role": "curated host/vector/transmission evidence", "version": data_version},
        {"path": "data/site/disease_layers_index.json", "role": "disease and symptom layers index", "version": data_version},
        {"path": "data/site/virus_regulatory_status.json", "role": "regulatory status rows", "version": data_version},
        {"path": "data/site/primers/primer_reference.tsv", "role": "primer candidate reference table", "version": data_version},
        {"path": "data/site/evidence.json", "role": "source-linked evidence records", "version": data_version},
    ]
    if bundle.aliases:
        dataset_entries.append({"path": "data/site/virus_aliases.json", "role": "species alias lookup for primer matching", "version": data_version})

    manifest_obj = {
        "schema": MANIFEST_SCHEMA,
        "engine_version": ENGINE_VERSION,
        "generated_at": ts,
        "data_version": data_version,
        "input": {
            "title": run_title,
            "n_sequences": len(records),
            "total_nt": total_nt,
            "sha256": input_sha,
        },
        "params": norm,
        "files": files_meta,
        "datasets": dataset_entries,
        "method_notes": method_notes,
    }
    _atomic_write_text(out_path / "manifest.json", _json_dumps_pretty(manifest_obj))

    result = dict(blocks_obj)
    result["manifest"] = manifest_obj
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _load_params_arg(raw: Optional[str]) -> Dict[str, Any]:
    if raw is None or raw.strip() == "":
        return {}
    s = raw.strip()
    if s.startswith("{"):
        try:
            obj = json.loads(s)
        except Exception as exc:
            raise ValueError("--params is not valid JSON: %s" % exc) from exc
    else:
        p = Path(s)
        if not p.is_file():
            raise ValueError("--params must be a JSON object string or a path to a JSON file")
        obj = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("--params must decode to a JSON object")
    return obj


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="PVDB end_to_end plant-virus analysis engine")
    ap.add_argument("--fasta", required=True, help="input FASTA file")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--params", default=None, help="JSON object string or path to JSON file")
    ap.add_argument("--title", default="", help="optional analysis title")
    ap.add_argument("--date", default=None, help="optional fixed ISO timestamp for deterministic output")
    args = ap.parse_args(argv)

    try:
        fasta_text = Path(args.fasta).read_text(encoding="utf-8", errors="replace")
        params = _load_params_arg(args.params)
        result = run_analysis(fasta_text, params, args.out, title=args.title, generated_at=args.date)
    except Exception as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 2

    primary = result["blocks"]["classification"]
    best = primary.get("best_hit") or {}
    row = result["summary"]["rows"][0] if result["summary"].get("rows") else {}
    print("status: %s%s | best: %s (%s) | containment: %s | identity: %s" % (
        primary.get("status"),
        ("/" + primary.get("reason")) if primary.get("reason") else "",
        best.get("accession", ""),
        best.get("species_ncbi", ""),
        best.get("kmer_containment", ""),
        best.get("aligned_identity_pct", ""),
    ))
    print("sequences: %d | primary: %s | length: %s nt | n_orfs: %s" % (
        result["summary"].get("n_sequences", 0), result.get("primary_query_id", ""),
        row.get("length", ""), row.get("n_orfs", ""),
    ))
    print("hosts: %s | vectors: %s | diseases: %s | regulatory rows: %s | primers (pairs): %s | evidence: %s" % (
        row.get("n_hosts", 0), row.get("n_vectors", 0), row.get("n_diseases", 0),
        row.get("n_regulatory_rows", 0), row.get("n_primers", 0), row.get("n_evidence_records", 0),
    ))
    print("output: %s" % Path(args.out).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ingest.py -- AUTO-INGEST (自动收录) for newly discovered viral proteins.

What this module is for
-----------------------
A job that arrives through the web app (src/db_builder/orf_annotation) produces *predicted*
proteins.  Some of them are genuinely new: no close relative in our 29,038-CDS
canonical DB (analysis/protein_annotation/cds_annot.tsv) and no close relative
in the 712k representative reference set (refprot, searched on the compute box).
Those proteins should be collectable automatically -- but they must NEVER be
merged silently into the trusted canonical DB.  The three-stage design is:

    collect_job()   job dir -> submissions.tsv            (status=pending)
    auto_triage()   mechanical policy -> accepted / rejected / still pending
    promote()       accepted -> submissions_promoted.tsv   (status=promoted)

`cds_annot.tsv` is *not* touched here.  The monthly H4 rebuild owns it and reads
`submissions_promoted.tsv` as one more input; see INGEST.md.

Why quarantine (the policy rationale, one paragraph)
----------------------------------------------------
`validation/FUNC_PRECISION.md` measured the transfer cascade that names CDS in
`cds_annot.tsv`: 74.0 % strict accuracy on a 50-row panel, 20 % of calls only
"uncertain" because nothing but the cluster/sibling string supports them.  The
canonical DB is 97.5 % named and is what every downstream module (host
classification, primer design, RAG, structures) trusts.  An automatic merge that
inherits a weak, cluster-only label from an uploaded genome would poison that
DB at exactly the place the panel already shows is weakest -- and it would be
irreversible, because downstream caches and family assignments would be rebuilt
on top of it.  So: new proteins land in an append-only submissions table, are
triaged mechanically, and only cross into the trusted set through an explicit,
auditable promotion step.

Novelty vocabulary (as implemented)
-----------------------------------
    known      exact key in cds_annot.tsv, or exact protein sequence already in
               the canonical CDS proteins, or a lite-reference hit >= 90 % id
               over >= 80 % query coverage, or a refprot hit >= 40 % id.
    divergent  refprot best hit 30-40 % id (same fold family, new protein).
    novel      refprot searched and the best hit is < 30 % id.
    unknown    the job carries no refprot evidence (lite-only web job): novelty
               cannot be certified, so the row stays pending for a human.

The refprot half is deliberately *not* re-searched here: the compute box already
ran DIAMOND against refprot for pipeline jobs and wrote `diamond_ref` /
`diamond_pid`; a web job leaves them empty and is therefore `unknown` by
construction.  The lite half is a real BLASTP against the shipped lite database
(`static_data/lite_blast`, 15,000 proteins of our own 29,053 CDS).

Concurrency
-----------
Every mutation is read-modify-write of one small TSV, serialised by an
in-process ``threading.RLock`` and written atomically (``.tmp`` + ``os.replace``).
That is sufficient because the service runs a single gunicorn worker
(``-w 1 --threads 4``).  If the worker count is ever raised, add an
``fcntl.flock`` around ``_save_*``; the comment in the deploy notes says so.

Python 3.8 compatible, stdlib only (production: /usr/bin/python3.8).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

__all__ = [
    "SUB_COLS", "PROMOTED_COLS", "collect_job", "auto_triage", "promote",
    "reject", "list_submissions", "status_summary", "artifact_guard",
    "classify_novelty", "resolve_job_dir",
]

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(MODULE_DIR)))

# Same default as app.py; the systemd unit sets ORFANN_JOBS on production.
JOBS_DIR = os.environ.get("ORFANN_JOBS") or os.path.join(MODULE_DIR, "jobs")
if not os.environ.get("ORFANN_JOBS") and not os.path.isdir(JOBS_DIR):
    # CLI runs (promote_cli.py / cron) do not inherit the systemd environment:
    # fall back to the cache directory the unit uses, when it exists.
    _PROD_JOBS = "/opt/plant_virus_db/cache/orfann_jobs"
    if os.path.isdir(_PROD_JOBS):
        JOBS_DIR = _PROD_JOBS

ANNOT_DIR = os.path.join(ROOT, "analysis", "protein_annotation")
CDS_ANNOT = os.path.join(ANNOT_DIR, "cds_annot.tsv")
SUBMISSIONS = os.path.join(ANNOT_DIR, "submissions.tsv")
SUBMISSIONS_FAA = os.path.join(ANNOT_DIR, "submissions.faa")
PROMOTED = os.path.join(ANNOT_DIR, "submissions_promoted.tsv")
PROMOTED_FAA = os.path.join(ANNOT_DIR, "submissions_promoted.faa")

LITE_FAA = os.path.join(MODULE_DIR, "static_data", "orfann_lite_ref.faa")
LITE_TSV = os.path.join(MODULE_DIR, "static_data", "orfann_lite_ref.tsv")
LITE_DB = os.path.join(MODULE_DIR, "static_data", "lite_blast")
# Full canonical CDS proteins (29,053).  Optional: absent on a stripped deploy,
# in which case the exact-sequence check falls back to the lite FASTA only.
CDS_FAA = os.environ.get("INGEST_CDS_FAA") or os.path.join(
    ROOT, "analysis", "hyp_protein", "pv_all_cds.faa")

# -- policy constants -------------------------------------------------------
NEAR_DUP_PIDENT = 90.0     # % identity for "this protein is already ours"
NEAR_DUP_QCOV = 80.0       # % query coverage for the same
REF_KNOWN_PIDENT = 40.0    # refprot hit >= 40 % id  -> known
REF_DIVERGENT_PIDENT = 30.0  # 30-40 % id           -> divergent
MIN_ACCEPT_AA = 100        # auto_accept floor
ACCEPT_SOURCES = ("homology", "domain", "consensus_cluster")
ACCEPT_CONFIDENCE = "high"
ARTIFACT_MIN_TOP3 = 0.70   # top-3 residue fraction above this = low complexity
ARTIFACT_MAX_HOMOPOLYMER = 25

STATUS_PENDING = "pending"
STATUS_ACCEPTED = "accepted"
STATUS_REJECTED = "rejected"
STATUS_PROMOTED = "promoted"

# -- schema -----------------------------------------------------------------
# submissions.tsv -- the quarantine table.
SUB_COLS = [
    "submission_id", "status", "novelty", "job_id", "genome", "orf_id",
    "aa_len", "protein_seq_hash", "canonical_function", "function_source",
    "function_confidence", "domains", "diamond_ref", "diamond_pid",
    "evidence_note", "submitted_at", "reviewed_by", "reviewed_at",
    "promoted_family", "note",
]
# Hand-off file for the monthly rebuild: the same rows minus the review columns.
REVIEW_COLS = ("reviewed_by", "reviewed_at")
PROMOTED_COLS = [c for c in SUB_COLS if c not in REVIEW_COLS]

# -- artefact guards --------------------------------------------------------
# Mirrors analysis/protein_annotation/build_canonical.py:106 (ARTIFACT_RE) and
# its UNINFORMATIVE_RES list.  Copied rather than imported: build_canonical.py is
# a 90 KB build script and this module must stay a cheap import for the web app.
ARTIFACT_RE = re.compile(
    r"(tetrahydromethanopterin|g[- ]?protein[- ]?coupled|gpcr|\bcalpain\b|"
    r"\bdynein\b|enolase[- ]phosphatase|abasic site|proline[- ]rich)",
    re.I,
)
UNINFORMATIVE_RES = [
    re.compile(r"\bhypothetical\b", re.I),
    re.compile(r"\buncharacteri[sz]ed\b", re.I),
    re.compile(r"\bunknown\b", re.I),
    re.compile(r"^(?:unnamed(?: protein)?(?: product)?|unidentified(?: protein)?)$", re.I),
    re.compile(r"^(?:no product tag|no tag|no product|orfan|orfan protein|none|n/?a)$", re.I),
    re.compile(r"protein of unknown function", re.I),
    re.compile(r"^upf\d+", re.I),
    re.compile(r"^(?:putative|predicted|conserved|expressed|small|large) protein$", re.I),
]

_LOCK = threading.RLock()
_NOW_FMT = "%Y-%m-%d %H:%M:%S"

# caches keyed by path + mtime, so a monthly rebuild is picked up without restart
_CACHE = {}
_CACHE_LOCK = threading.Lock()


def _now():
    return time.strftime(_NOW_FMT)


def _cached(key, stamp, loader):
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
    value = loader()
    with _CACHE_LOCK:
        _CACHE[key] = (stamp, value)
    return value


def _stamp(*paths):
    return tuple(os.path.getmtime(p) if os.path.isfile(p) else 0 for p in paths)


# --------------------------------------------------------------------------
# generic I/O
# --------------------------------------------------------------------------
def read_tsv_dicts(path):
    """Rows of a TSV as dicts, tolerant of short rows and a UTF-8 BOM."""
    rows = []
    if not os.path.isfile(path):
        return rows
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        if header:
            header[0] = header[0].lstrip("\ufeff")
        for line in fh:
            line = line.rstrip("\r\n")
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) < len(header):
                parts += [""] * (len(header) - len(parts))
            rows.append(dict(zip(header, parts)))
    return rows


def read_fasta(path):
    """{name: sequence} from a protein/nucleotide FASTA (first word of header)."""
    out = {}
    name = None
    chunks = []
    if not os.path.isfile(path):
        return out
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.rstrip("\r\n")
            if line.startswith(">"):
                if name is not None:
                    out[name] = "".join(chunks)
                name = line[1:].split()[0] if len(line) > 1 else ""
                chunks = []
            elif name is not None:
                chunks.append(line.strip())
    if name is not None:
        out[name] = "".join(chunks)
    return out


def _atomic_write(path, text):
    """Write via a sibling .tmp then os.replace (same filesystem, atomic)."""
    d = os.path.dirname(path) or "."
    if not os.path.isdir(d):
        os.makedirs(d)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _rows_to_tsv(cols, rows):
    out = ["\t".join(cols)]
    for r in rows:
        out.append("\t".join(_clean_cell(r.get(c, "")) for c in cols))
    return "\n".join(out) + "\n"


def _clean_cell(value):
    s = "" if value is None else str(value)
    return s.replace("\t", " ").replace("\r", " ").replace("\n", " ")


def _read_table(path, cols):
    rows = read_tsv_dicts(path)
    return [{c: r.get(c, "") for c in cols} for r in rows]


def _write_table(path, cols, rows):
    _atomic_write(path, _rows_to_tsv(cols, rows))


def _read_faa(path):
    return read_fasta(path)


def _write_faa(path, seqs):
    parts = []
    for sid in seqs:
        seq = seqs[sid]
        if not seq:
            continue
        parts.append(">%s\n" % sid)
        for i in range(0, len(seq), 60):
            parts.append(seq[i:i + 60] + "\n")
    _atomic_write(path, "".join(parts))


# --------------------------------------------------------------------------
# protein helpers
# --------------------------------------------------------------------------
def clean_protein(seq):
    """Uppercase, drop whitespace and the terminal stop (kept internally)."""
    s = re.sub(r"\s+", "", seq or "").upper()
    return s.rstrip("*")


def protein_hash(seq):
    clean = clean_protein(seq)
    if not clean:
        return ""
    return hashlib.sha256(clean.encode("ascii", "replace")).hexdigest()[:16]


def _truthy(value):
    return str(value or "").strip().lower() in ("1", "true", "yes", "y", "t",
                                                "gene", "called")


TIER_GENE_RE = re.compile(r"^E[1-7](?:_|$)")
TIER_KNOWN_VALUES = {"", "none", "none_", "e0_unannotated", "unannotated", "na",
                     "n/a", "-"}


def is_gene_call(row):
    """Column wins when present; otherwise derive it from the tier (app.py rule)."""
    if _truthy(row.get("is_gene_call")):
        return True
    if str(row.get("is_gene_call") or "").strip() != "":
        return False
    tier = str(row.get("tier") or "").strip()
    if tier.lower() in TIER_KNOWN_VALUES:
        return False
    return bool(TIER_GENE_RE.match(tier))


def qualifies(row):
    """A row is collectable if it is a gene call OR carries an evidence tier E1-E7."""
    if is_gene_call(row):
        return True
    tier = str(row.get("tier") or "").strip()
    return bool(TIER_GENE_RE.match(tier))


def _aa_len(seq):
    return len(clean_protein(seq))


def _float_or_none(value):
    s = str(value or "").strip().replace("%", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _top3_fraction(seq):
    if not seq:
        return 0.0
    counts = {}
    for ch in seq:
        counts[ch] = counts.get(ch, 0) + 1
    top = sorted(counts.values(), reverse=True)[:3]
    return sum(top) / float(len(seq))


def _longest_homopolymer(seq):
    best = 1 if seq else 0
    run = 1
    for i in range(1, len(seq)):
        if seq[i] == seq[i - 1]:
            run += 1
            if run > best:
                best = run
        else:
            run = 1
    return best


def _is_uninformative(name):
    s = (name or "").strip()
    if not s:
        return True
    if ARTIFACT_RE.search(s):
        return True
    for rx in UNINFORMATIVE_RES:
        if rx.search(s):
            return True
    return False


def artifact_guard(seq, canonical_function=""):
    """Return a ';'-joined list of artefact signals ('' = clean).

    Four independent signals, each with the reason it exists:
      internal_stop   a stop codon inside the call = frame shift / join artefact
      low_complexity  top-3 residues > 70 % or a homopolymer >= 25 = junk ORF
      uninformative   the label carries no gene identity (hypothetical/unknown)
      cross_kingdom   the name matches the ARTIFACT_RE list build_canonical uses
      short_protein   under MIN_ACCEPT_AA residues can never auto-accept
    """
    issues = []
    clean = clean_protein(seq)
    if not clean:
        return "no_sequence"
    if "*" in clean:
        issues.append("internal_stop")
    if len(clean) < MIN_ACCEPT_AA:
        issues.append("short_protein")
    if _top3_fraction(clean) > ARTIFACT_MIN_TOP3:
        issues.append("low_complexity")
    if _longest_homopolymer(clean) >= ARTIFACT_MAX_HOMOPOLYMER:
        if "low_complexity" not in issues:
            issues.append("low_complexity")
    if _is_uninformative(canonical_function):
        issues.append("uninformative_label")
    return ";".join(issues)


# --------------------------------------------------------------------------
# canonical / lite reference indices
# --------------------------------------------------------------------------
def _load_cds_index():
    """keys, protein_ids and (optionally) seq-hash -> key from the canonical DB."""
    def build():
        keys = set()
        pids = set()
        for r in read_tsv_dicts(CDS_ANNOT):
            k = r.get("key") or ""
            if k:
                keys.add(k)
            pid = r.get("protein_id") or ""
            if pid:
                pids.add(pid)
        h2key = {}
        source = ""
        faa = CDS_FAA if os.path.isfile(CDS_FAA) else LITE_FAA
        if os.path.isfile(faa):
            source = os.path.basename(faa)
            h2key = _hash_index_from_faa(faa)
        return {"keys": keys, "pids": pids, "hash2key": h2key, "source": source}

    return _cached("cds_index", _stamp(CDS_ANNOT, CDS_FAA, LITE_FAA), build)


def _hash_index_from_faa(path):
    """{protein_seq_hash: cds key or lite ref id} for exact-string duplicates."""
    out = {}
    name = None
    chunks = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        def flush(n, seq):
            h = protein_hash(seq)
            if not h or h in out:
                return
            out[h] = _key_from_faa_header(n)

        for line in fh:
            line = line.rstrip("\r\n")
            if line.startswith(">"):
                if name is not None:
                    flush(name, "".join(chunks))
                name = line[1:].strip()
                chunks = []
            elif name is not None:
                chunks.append(line.strip())
    if name is not None:
        flush(name, "".join(chunks))
    return out


def _key_from_faa_header(header):
    """Best-effort cds_annot key out of a pv_all_cds.faa / lite_ref.faa header.

    pv_all_cds.faa: >lcl|NC_116488.1_prot_YP_013024979.1_1 [protein=...]
                                                   ^ accession  ^ protein id
                                                              ^ trailing index
    The trailing ``_1`` is the CDS ordinal, not part of the protein id.
    """
    h = header or ""
    m = re.search(r"lcl\|(.+?)_prot_([^\s\]]+)", h)
    if m:
        pid = re.sub(r"_\d+$", "", m.group(2))
        return "%s|%s" % (m.group(1), pid)
    m = re.search(r"protein_id=([^\s\]]+)", h)
    if m:
        return m.group(1)
    m = re.search(r"\|([A-Z]{2,3}_?\d+\.\d+)\|([^\s\]]+)", h)
    if m:
        return "%s|%s" % (m.group(1), m.group(2))
    return h.split()[0] if h else ""


def _lite_blast_program():
    return shutil.which("blastp")


def lite_best_hits(queries, threads=4, timeout=900, workdir=None):
    """Best lite-reference hit per query id.

    queries: {query_id: protein}.  Returns ({qid: hit}, meta) with
    hit = {ref_id, pident, alnlen, qcov, evalue, bitscore}.  No identity/coverage
    gate is applied here on purpose: the near-duplicate cut (>= 90 % id over
    >= 80 % cov) is applied by classify_novelty(), and a 45 % id hit is still
    useful evidence in the note.
    """
    meta = {"backend": "none", "n_queries": len(queries), "problem": ""}
    clean_q = {k: clean_protein(v) for k, v in queries.items() if clean_protein(v)}
    meta["n_queries"] = len(clean_q)
    if not clean_q:
        return {}, meta
    blastp = _lite_blast_program()
    if not blastp:
        meta["problem"] = "blastp not on PATH"
        return {}, meta
    tmpdir = workdir or tempfile.mkdtemp(prefix="ingest_blast_")
    owned = workdir is None
    try:
        qfa = os.path.join(tmpdir, "ingest_queries.faa")
        _write_faa(qfa, clean_q)
        if os.path.isfile(LITE_DB + ".pin"):
            cmd = [blastp, "-query", qfa, "-db", LITE_DB]
            meta["backend"] = "blastp-db"
        elif os.path.isfile(LITE_FAA):
            cmd = [blastp, "-query", qfa, "-subject", LITE_FAA]
            meta["backend"] = "blastp-subject"
        else:
            meta["problem"] = "lite reference missing"
            return {}, meta
        cmd += ["-outfmt", "6 qseqid sseqid pident length qcovhsp evalue bitscore",
                "-evalue", "1", "-max_target_seqs", "25",
                "-num_threads", str(max(1, int(threads or 1)))]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=timeout, errors="replace")
        except Exception as exc:                       # pragma: no cover (env)
            meta["problem"] = "blastp failed: %s" % exc
            return {}, meta
        if proc.returncode != 0:
            meta["problem"] = (proc.stderr or "").strip()[:300]
            return {}, meta
        best = {}
        for line in (proc.stdout or "").splitlines():
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) < 7:
                continue
            try:
                rec = {
                    "ref_id": parts[1],
                    "pident": float(parts[2]),
                    "alnlen": int(float(parts[3])),
                    "qcov": float(parts[4]),
                    "evalue": float(parts[5]),
                    "bitscore": float(parts[6]),
                }
            except ValueError:
                continue
            prev = best.get(parts[0])
            if prev is None or rec["bitscore"] > prev["bitscore"]:
                best[parts[0]] = rec
        meta["n_hits"] = len(best)
        return best, meta
    finally:
        if owned:
            shutil.rmtree(tmpdir, ignore_errors=True)


# --------------------------------------------------------------------------
# novelty
# --------------------------------------------------------------------------
def classify_novelty(row, seq, hit=None, index=None):
    """(novelty, evidence_note, extra) for one qualifying ORF row.

    Order matters: a positive identification of "this is already ours" beats any
    weaker statement, and the absence of refprot evidence yields `unknown`
    rather than a false `novel`.
    """
    index = index or _load_cds_index()
    hit = hit or {}
    notes = []

    key = ""
    genome = str(row.get("genome") or "").strip()
    naming_ref = str(row.get("naming_ref") or "").strip()
    orf_id = str(row.get("orf_id") or "").strip()
    for cand in (orf_id, ("%s|%s" % (genome, naming_ref)) if naming_ref else "",
                 ("%s|%s" % (genome, orf_id)) if orf_id else ""):
        if cand and cand in index["keys"]:
            key = cand
            break
    if not key and naming_ref and naming_ref in index["pids"]:
        # a GenBank protein_id is globally unique: same protein, different row
        key = naming_ref
    if key:
        return ("known",
                "exact key in cds_annot.tsv (%s)" % key,
                {"cds_key": key})

    phash = protein_hash(seq)
    dup = index["hash2key"].get(phash) if phash else None
    if dup:
        return ("known",
                "identical protein sequence already in the canonical set (%s)"
                % dup,
                {"cds_key": dup, "exact_seq_dup": True})

    lite_note = ""
    if hit:
        lite_note = ("lite-ref best %s %.1f%% id / %.0f%% cov"
                     % (hit.get("ref_id", "?"), hit.get("pident", 0.0),
                        hit.get("qcov", 0.0)))
        if (hit.get("pident", 0.0) >= NEAR_DUP_PIDENT
                and hit.get("qcov", 0.0) >= NEAR_DUP_QCOV):
            return ("known",
                    "near-duplicate of our CDS: " + lite_note
                    + " (>= %g%% id / >= %g%% cov)"
                    % (NEAR_DUP_PIDENT, NEAR_DUP_QCOV),
                    {"lite_ref": hit.get("ref_id"),
                     "lite_pid": hit.get("pident")})

    diamond_pid = _float_or_none(row.get("diamond_pid"))
    diamond_ref = str(row.get("diamond_ref") or "").strip()
    if diamond_pid is None:
        notes.append("no refprot evidence in this job (diamond_ref/diamond_pid "
                     "empty: lite-only run) -> novelty cannot be certified")
        if lite_note:
            notes.append(lite_note + " (below the %g/%g near-dup cut)"
                         % (NEAR_DUP_PIDENT, NEAR_DUP_QCOV))
        return ("unknown", "; ".join(notes),
                {"lite_ref": hit.get("ref_id") if hit else "",
                 "lite_pid": hit.get("pident") if hit else None})

    ref = diamond_ref or "?"
    if diamond_pid >= REF_KNOWN_PIDENT:
        return ("known",
                "refprot hit %s at %.1f%% id (>= %g%%)"
                % (ref, diamond_pid, REF_KNOWN_PIDENT),
                {"lite_ref": hit.get("ref_id") if hit else "",
                 "lite_pid": hit.get("pident") if hit else None})
    if diamond_pid >= REF_DIVERGENT_PIDENT:
        return ("divergent",
                "refprot best %s at %.1f%% id (30-40%% band: same fold family, "
                "new protein)" % (ref, diamond_pid),
                {"lite_ref": hit.get("ref_id") if hit else "",
                 "lite_pid": hit.get("pident") if hit else None})
    return ("novel",
            "refprot searched, best hit %s at %.1f%% id (< %g%%); %s"
            % (ref, diamond_pid, REF_DIVERGENT_PIDENT,
               lite_note or "no lite-ref hit"),
            {"lite_ref": hit.get("ref_id") if hit else "",
             "lite_pid": hit.get("pident") if hit else None})


# --------------------------------------------------------------------------
# collect
# --------------------------------------------------------------------------
def resolve_job_dir(job):
    """Job id or path -> absolute job directory, refused outside JOBS_DIR."""
    if not job:
        raise ValueError("empty job id")
    p = job if os.path.isabs(job) else os.path.join(JOBS_DIR, str(job))
    p = os.path.realpath(p)
    base = os.path.realpath(JOBS_DIR)
    if p != base and not p.startswith(base + os.sep):
        raise ValueError("job path outside the jobs directory: %s" % job)
    if not os.path.isdir(p):
        raise ValueError("no such job: %s" % job)
    if not os.path.isfile(os.path.join(p, "orfs_annotated.tsv")):
        raise ValueError("job has no orfs_annotated.tsv: %s" % job)
    return p


def _job_proteins(job_dir, meta, rows):
    """orf_id -> protein, from orfs.faa with a translation fallback."""
    proteins = _read_faa(os.path.join(job_dir, "orfs.faa"))
    missing = [r for r in rows if not proteins.get(r.get("orf_id"))]
    if not missing:
        return proteins
    genomes = {}
    genomes_path = os.path.join(job_dir, "genomes.fna")
    if os.path.isfile(genomes_path):
        try:
            from orf_finder import revcomp, translate, TABLES  # local module
        except Exception:                              # pragma: no cover
            return proteins
        table_id = int(meta.get("table") or 11)
        table = TABLES.get(table_id) or TABLES[11]
        for name, _desc, seq in _read_genome_fasta(genomes_path):
            genomes[name] = seq.upper()
        for r in missing:
            seq = genomes.get(r.get("genome"))
            if not seq:
                continue
            try:
                start, end = int(r.get("start")), int(r.get("end"))
            except (TypeError, ValueError):
                continue
            sub = seq[max(0, start - 1):end]
            if str(r.get("strand")) == "-":
                sub = revcomp(sub)
            proteins[r["orf_id"]] = translate(sub[:len(sub) - len(sub) % 3], table)
    return proteins


def _read_genome_fasta(path):
    """(name, desc, seq) triples; duplicated here to avoid an app.py import."""
    out = []
    name = None
    desc = ""
    chunks = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.rstrip("\r\n")
            if line.startswith(">"):
                if name is not None:
                    out.append((name, desc, "".join(chunks)))
                head = line[1:]
                name = head.split()[0] if head else ""
                desc = head[len(name):].strip() if name else ""
                chunks = []
            elif name is not None:
                chunks.append(line.strip())
    if name is not None:
        out.append((name, desc, "".join(chunks)))
    return out


def collect_job(job_dir, submitter_ip="", commit=True, run_blast=True,
                threads=4):
    """Parse one job's annotated ORFs, score novelty, append pending submissions.

    Returns a dict of real counts (see the keys below).  Rows are skipped when
    the protein sequence cannot be recovered, and de-duplicated by
    protein_seq_hash against everything already in submissions.tsv (any status:
    a previously rejected protein is not resurrected by a re-upload).
    """
    t0 = time.time()
    path = resolve_job_dir(job_dir)
    meta_path = os.path.join(path, "meta.json")
    meta = {}
    if os.path.isfile(meta_path):
        with open(meta_path, "r", encoding="utf-8", errors="replace") as fh:
            meta = json.load(fh)
    job_id = str(meta.get("job") or os.path.basename(path))
    submitted_at = str(meta.get("created") or _now())
    ip = (submitter_ip or meta.get("submitter_ip") or "").strip()

    rows = read_tsv_dicts(os.path.join(path, "orfs_annotated.tsv"))
    qual = [r for r in rows if qualifies(r)]
    proteins = _job_proteins(path, meta, qual)

    seq_by_orf = {}
    n_no_sequence = 0
    for r in qual:
        seq = clean_protein(proteins.get(r.get("orf_id"), ""))
        if seq:
            seq_by_orf[r["orf_id"]] = seq
        else:
            n_no_sequence += 1

    queries = {oid: seq for oid, seq in seq_by_orf.items()}
    hits, blast_meta = ({}, {"backend": "skipped", "problem": ""})
    if run_blast and queries:
        hits, blast_meta = lite_best_hits(queries, threads=threads)

    index = _load_cds_index()

    with _LOCK:
        existing = _read_table(SUBMISSIONS, SUB_COLS)
        known_hashes = set(r.get("protein_seq_hash") for r in existing
                           if r.get("protein_seq_hash"))
        new_rows = []
        dup = 0
        per_novelty = {}
        for r in qual:
            seq = seq_by_orf.get(r.get("orf_id"))
            if not seq:
                continue
            phash = protein_hash(seq)
            novelty, note, extra = classify_novelty(
                r, seq, hit=hits.get(r.get("orf_id")), index=index)
            per_novelty[novelty] = per_novelty.get(novelty, 0) + 1
            if phash in known_hashes:
                dup += 1
                continue
            known_hashes.add(phash)
            sid = "s" + phash
            evidence = [note]
            if ip:
                evidence.append("submitter %s" % ip)
            if blast_meta.get("problem"):
                evidence.append("lite-blast problem: %s"
                                % blast_meta["problem"])
            new_rows.append({
                "submission_id": sid,
                "status": STATUS_PENDING,
                "novelty": novelty,
                "job_id": job_id,
                "genome": r.get("genome", ""),
                "orf_id": r.get("orf_id", ""),
                "aa_len": str(len(seq)),
                "protein_seq_hash": phash,
                "canonical_function": r.get("canonical_function", ""),
                "function_source": r.get("function_source", ""),
                "function_confidence": r.get("function_confidence", ""),
                "domains": r.get("domains", ""),
                "diamond_ref": r.get("diamond_ref", ""),
                "diamond_pid": r.get("diamond_pid", ""),
                "evidence_note": "; ".join(x for x in evidence if x),
                "submitted_at": submitted_at,
                "reviewed_by": "",
                "reviewed_at": "",
                "promoted_family": "",
                "note": "",
            })
        if new_rows and commit:
            faa = _read_faa(SUBMISSIONS_FAA)
            for row in new_rows:
                faa[row["submission_id"]] = seq_by_orf[row["orf_id"]]
            _write_table(SUBMISSIONS, SUB_COLS, existing + new_rows)
            _write_faa(SUBMISSIONS_FAA, faa)

    return {
        "job_id": job_id,
        "job_dir": path,
        "n_rows": len(rows),
        "n_qualifying": len(qual),
        "n_with_sequence": len(seq_by_orf),
        "n_no_sequence": n_no_sequence,
        "n_new": len(new_rows),
        "n_duplicate": dup,
        "n_pending_total": sum(1 for r in existing if r.get("status") ==
                               STATUS_PENDING) + len(new_rows),
        "novelty": per_novelty,
        "lite_blast": blast_meta,
        "submission_ids": [r["submission_id"] for r in new_rows],
        "seconds": round(time.time() - t0, 1),
    }


# --------------------------------------------------------------------------
# triage
# --------------------------------------------------------------------------
def _triage_one(row, seq):
    """(new_status, reason) for one pending row; status unchanged on None."""
    novelty = row.get("novelty") or "unknown"
    source = (row.get("function_source") or "").strip()
    conf = (row.get("function_confidence") or "").strip().lower()
    try:
        aa_len = int(float(row.get("aa_len") or 0))
    except ValueError:
        aa_len = 0
    guard = artifact_guard(seq, row.get("canonical_function"))

    if novelty == "known":
        return (STATUS_REJECTED,
                "auto_reject: novelty=known -- already represented in the "
                "canonical CDS set (%s)" % (row.get("evidence_note") or ""))

    blockers = []
    if novelty != "novel":
        blockers.append("novelty=%s" % novelty)
    if source not in ACCEPT_SOURCES:
        blockers.append("function_source=%s not in %s"
                        % (source or "empty", "/".join(ACCEPT_SOURCES)))
    if conf != ACCEPT_CONFIDENCE:
        blockers.append("confidence=%s (needs %s)"
                        % (conf or "empty", ACCEPT_CONFIDENCE))
    if aa_len < MIN_ACCEPT_AA:
        blockers.append("aa_len=%d < %d" % (aa_len, MIN_ACCEPT_AA))
    if guard:
        blockers.append("artifact_guard=%s" % guard)
    if blockers:
        return (None, "pending: " + "; ".join(blockers))
    return (STATUS_ACCEPTED,
            "auto_accept: novel + %s/%s + %d aa + no artifact guard"
            % (source, conf, aa_len))


def auto_triage(commit=True, reviewer="auto_triage"):
    """Apply the mechanical policy to every pending submission."""
    counts = {"auto_accepted": 0, "auto_rejected": 0, "still_pending": 0,
              "skipped": 0, "by_reason": {}}
    with _LOCK:
        rows = _read_table(SUBMISSIONS, SUB_COLS)
        if not rows:
            return counts
        faa = _read_faa(SUBMISSIONS_FAA)
        now = _now()
        for row in rows:
            if row.get("status") != STATUS_PENDING:
                counts["skipped"] += 1
                continue
            seq = faa.get(row.get("submission_id")) or ""
            status, reason = _triage_one(row, seq)
            if status is None:
                counts["still_pending"] += 1
            elif status == STATUS_ACCEPTED:
                counts["auto_accepted"] += 1
            else:
                counts["auto_rejected"] += 1
            row["evidence_note"] = _append_note(row.get("evidence_note"), reason)
            counts["by_reason"][reason.split(":")[0]] = (
                counts["by_reason"].get(reason.split(":")[0], 0) + 1)
            if status is not None:
                row["status"] = status
                row["reviewed_by"] = reviewer
                row["reviewed_at"] = now
        if commit:
            _write_table(SUBMISSIONS, SUB_COLS, rows)
    return counts


def _append_note(old, addition):
    old = (old or "").strip()
    addition = (addition or "").strip()
    if not addition:
        return old
    if not old:
        return addition
    if addition in old:
        return old
    return old + " | " + addition


# --------------------------------------------------------------------------
# promotion / rejection
# --------------------------------------------------------------------------
def promote(submission_ids, reviewed_by="promote_cli", note="",
            allow_rejected=False, commit=True):
    """Append accepted/pending submissions to the monthly hand-off file.

    Only `submissions_promoted.tsv` (+ .faa) is written here; `cds_annot.tsv` is
    the monthly H4 rebuild's file and is never touched.
    """
    ids = [str(s).strip() for s in (submission_ids or []) if str(s).strip()]
    out = {"promoted": 0, "already_promoted": 0, "missing": [], "refused": []}
    if not ids:
        return out
    with _LOCK:
        rows = _read_table(SUBMISSIONS, SUB_COLS)
        by_id = {r.get("submission_id"): r for r in rows}
        promoted = _read_table(PROMOTED, PROMOTED_COLS)
        promoted_ids = set(r.get("submission_id") for r in promoted)
        faa = _read_faa(SUBMISSIONS_FAA)
        pfaa = _read_faa(PROMOTED_FAA)
        now = _now()
        new = []
        for sid in ids:
            row = by_id.get(sid)
            if row is None:
                out["missing"].append(sid)
                continue
            if row.get("status") == STATUS_PROMOTED or sid in promoted_ids:
                out["already_promoted"] += 1
                continue
            if row.get("status") == STATUS_REJECTED and not allow_rejected:
                out["refused"].append(sid)
                continue
            hand = {c: row.get(c, "") for c in PROMOTED_COLS}
            hand["status"] = STATUS_PROMOTED
            # The hand-off file has no reviewed_by/reviewed_at columns, so the
            # approval trail is carried in the free-text `note` instead.
            hand["note"] = _append_note(
                hand.get("note"), "promoted by %s at %s" % (reviewed_by, now))
            if note:
                hand["note"] = _append_note(hand.get("note"), note)
            new.append(hand)
            promoted.append(hand)
            promoted_ids.add(sid)
            seq = faa.get(sid)
            if seq:
                pfaa[sid] = seq
            row["status"] = STATUS_PROMOTED
            row["reviewed_by"] = reviewed_by
            row["reviewed_at"] = now
            row["evidence_note"] = _append_note(
                row.get("evidence_note"), "promoted by %s" % reviewed_by)
            out["promoted"] += 1
        if new and commit:
            _write_table(PROMOTED, PROMOTED_COLS, promoted)
            _write_faa(PROMOTED_FAA, pfaa)
            _write_table(SUBMISSIONS, SUB_COLS, rows)
    return out


def reject(submission_ids, reason="", reviewed_by="promote_cli", commit=True):
    """Mark submissions rejected (never promoted, never rewritten in place)."""
    ids = [str(s).strip() for s in (submission_ids or []) if str(s).strip()]
    out = {"rejected": 0, "already": 0, "missing": []}
    if not ids:
        return out
    with _LOCK:
        rows = _read_table(SUBMISSIONS, SUB_COLS)
        by_id = {r.get("submission_id"): r for r in rows}
        now = _now()
        for sid in ids:
            row = by_id.get(sid)
            if row is None:
                out["missing"].append(sid)
                continue
            if row.get("status") in (STATUS_REJECTED, STATUS_PROMOTED):
                out["already"] += 1
                continue
            row["status"] = STATUS_REJECTED
            row["reviewed_by"] = reviewed_by
            row["reviewed_at"] = now
            row["evidence_note"] = _append_note(
                row.get("evidence_note"),
                "manual_reject by %s%s" % (reviewed_by,
                                           (": " + reason) if reason else ""))
            out["rejected"] += 1
        if commit:
            _write_table(SUBMISSIONS, SUB_COLS, rows)
    return out


# --------------------------------------------------------------------------
# queries
# --------------------------------------------------------------------------
def list_submissions(status=None, novelty=None, job_id=None, limit=None,
                     offset=0):
    rows = _read_table(SUBMISSIONS, SUB_COLS)
    if status:
        want = set(s.strip() for s in str(status).split(",") if s.strip())
        rows = [r for r in rows if r.get("status") in want]
    if novelty:
        want = set(s.strip() for s in str(novelty).split(",") if s.strip())
        rows = [r for r in rows if r.get("novelty") in want]
    if job_id:
        rows = [r for r in rows if r.get("job_id") == job_id]
    total = len(rows)
    if offset:
        rows = rows[int(offset):]
    if limit:
        rows = rows[:int(limit)]
    return rows, total


def status_summary():
    rows = _read_table(SUBMISSIONS, SUB_COLS)
    summary = {"total": len(rows), "status": {}, "novelty": {}}
    for r in rows:
        st = r.get("status") or "?"
        nv = r.get("novelty") or "?"
        summary["status"][st] = summary["status"].get(st, 0) + 1
        summary["novelty"][nv] = summary["novelty"].get(nv, 0) + 1
    summary["schema"] = list(SUB_COLS)
    summary["path"] = SUBMISSIONS
    summary["promoted_path"] = PROMOTED
    return summary


# --------------------------------------------------------------------------
# CLI (thin; promote_cli.py is the operator entry point)
# --------------------------------------------------------------------------
def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="AUTO-INGEST: collect / triage / "
                                             "promote newly discovered proteins")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("collect", help="collect a job's proteins (quarantine)")
    p.add_argument("--job", required=True)
    p.add_argument("--ip", default="")
    p.add_argument("--no-triage", action="store_true")

    sub.add_parser("triage", help="apply the auto_triage policy")

    p = sub.add_parser("promote", help="promote submissions to the hand-off file")
    p.add_argument("--id", action="append", default=[])
    p.add_argument("--novelty", default="")
    p.add_argument("--status", default="accepted")
    p.add_argument("--reviewer", default="promote_cli")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("reject", help="reject submissions")
    p.add_argument("--id", action="append", default=[])
    p.add_argument("--reason", default="")
    p.add_argument("--reviewer", default="promote_cli")

    p = sub.add_parser("list", help="list submissions")
    p.add_argument("--status", default="")
    p.add_argument("--novelty", default="")
    p.add_argument("--limit", type=int, default=40)

    sub.add_parser("stats", help="status / novelty counts")

    args = ap.parse_args(argv)
    if args.cmd == "collect":
        res = collect_job(args.job, submitter_ip=args.ip)
        if not args.no_triage:
            res["triage"] = auto_triage()
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "triage":
        print(json.dumps(auto_triage(), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "promote":
        ids = list(args.id)
        if not ids:
            rows, _ = list_submissions(status=args.status, novelty=args.novelty)
            ids = [r["submission_id"] for r in rows]
        if args.dry_run:
            print(json.dumps({"would_promote": ids}, indent=2))
            return 0
        print(json.dumps(promote(ids, reviewed_by=args.reviewer), indent=2))
        return 0
    if args.cmd == "reject":
        print(json.dumps(reject(args.id, reason=args.reason,
                                reviewed_by=args.reviewer), indent=2))
        return 0
    if args.cmd == "list":
        rows, total = list_submissions(status=args.status or None,
                                       novelty=args.novelty or None,
                                       limit=args.limit)
        cols = ("submission_id", "status", "novelty", "aa_len", "genome",
                "orf_id", "canonical_function")
        print("\t".join(cols))
        for r in rows:
            print("\t".join(str(r.get(c, "")) for c in cols))
        print("# %d row(s) shown, %d matched" % (len(rows), total))
        return 0
    if args.cmd == "stats":
        print(json.dumps(status_summary(), indent=2, ensure_ascii=False))
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

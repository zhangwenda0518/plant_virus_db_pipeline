#!/usr/bin/env python3
"""VGV alignment job service (Flask).

Accepts a set of PlantVirusDB accessions (or a pasted FASTA), runs MAFFT and a
Biopython neighbor-joining tree, then writes a VGV job:

    src/web/site/tools/vgv/json/mul/jobID=<job_id>
    src/web/site/tools/vgv/json/mul/<job_id>.nwk
    src/web/site/tools/vgv/json/mul/jobs.json   (updated)

The VGV frontend at /tools/vgv/select_sequences/ posts here and redirects to
/tools/vgv/mul/?jobID=<job_id>.
"""

import csv
import datetime
import glob
import hmac
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

from flask import (Flask, Response, abort, g, jsonify, redirect,
                   render_template_string, request, send_file, session,
                   stream_with_context)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import store
import job_privacy
import pvdb_sso
import sequence_index

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
TRACK = os.path.join(ROOT, "src/web/site", "tools", "vgv", "track")
EVO_ROOT = os.environ.get("VGV_EVO_ROOT") or (
    "/opt/plant_virus_db/evolution" if os.path.isdir("/opt/plant_virus_db")
    else os.path.join(ROOT, "_evo_runtime"))
OUT = os.path.join(EVO_ROOT, "public", "mul")          # result files served through the access check
JOBS_ROOT = os.path.join(EVO_ROOT, "jobs")            # private per-owner work dirs
CACHE = os.path.join(EVO_ROOT, "cache")
LEGACY_WORK = os.path.join(ROOT, "vgv_jobs_work")     # pre-migration jobs
WORK = LEGACY_WORK
REF_CACHE = os.path.join(CACHE, "reference_cache")
ANNOTATION_ROOT = os.environ.get("PVDB_ANNOTATION_ROOT", "/opt/plant_virus_db/pvdb_annotation")
SNPEFF_DATA = os.path.join(ANNOTATION_ROOT, "snpeff", "data")
SNPEFF_CONFIG = os.path.join(ANNOTATION_ROOT, "snpeff", "snpEff.config.local")
SNPEFF_JAR = os.path.join(ANNOTATION_ROOT, "bin", "snpEff.jar")
SNPEFF_JAVA = os.path.join(ANNOTATION_ROOT, "jre21", "bin", "java")
ANNOT_CACHE = os.path.join(CACHE, "annotation_cache")
# VHIRPrimerLab is an external GPL-3.0 tool installed in its own venv; it is
# invoked as a subprocess (no code is vendored into this repository).
VHIR_PYTHON = os.environ.get(
    "VGV_VHIR_PYTHON", "/opt/plant_virus_db/vhirprimerlab-venv/bin/python")
VHIR_TIMEOUT = int(os.environ.get("VGV_VHIR_TIMEOUT", "180"))
# Demarcation: BLAST prefilter against the monthly Ref-virus panel, then
# MAFFT/SDT identity on the best hit for each species.
BLASTN = os.environ.get("VGV_BLASTN", "/opt/miniconda3/bin/blastn")
BLAST_DB = os.environ.get("VGV_BLAST_DB", "/opt/plant_virus_db/blast_db/plant_virus_ref")
REF_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")
DEMARCATION_TIMEOUT = int(os.environ.get("VGV_DEMARCATION_TIMEOUT", "180"))
DB_PATH = os.path.join(EVO_ROOT, "db", "evolution.sqlite")
store.configure(DB_PATH)
MAX_VCF = 2 * 1024 * 1024
EXPORTER = os.path.join(ROOT, "src/web/tools", "vgv_msa_export.py")
TREETIME_RUNNER = os.path.join(ROOT, "src/web/tools", "treetime_runner.py")
PHYLOGEO_RUNNER = os.path.join(ROOT, "src/web/tools", "phylogeo_runner.py")
TREE_PLOT_EXPORT = os.path.join(ROOT, "src/web/tools", "tree_plot_export.py")
INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
REF_FASTA = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.fasta")
MAFFT = os.environ.get("VGV_MAFFT", "mafft")
FASTTREE = os.environ.get("VGV_FASTTREE", "FastTree")
TREE_METHOD = os.environ.get("VGV_TREE", "fasttree").strip().lower()
PORT = int(os.environ.get("VGV_PORT", "8072"))

MAX_SEQS = 200
MAX_FASTA = 2 * 1024 * 1024
MAX_LEN = 60000
JOB_TTL_DAYS = float(os.environ.get("VGV_JOB_TTL_DAYS", "3"))

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 3 * 1024 * 1024
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = True
app.secret_key = os.environ.get("VGV_SECRET_KEY") or uuid.uuid4().hex
ADMIN_PASSWORD = os.environ.get("VGV_ADMIN_PASSWORD", "")
# Comma-separated emails promoted to the admin role on login (bootstrap grant).
ADMIN_EMAILS = os.environ.get("VGV_ADMIN_EMAILS", "")
# Cross-service admin token. Admin accounts receive it from
# /account/admin-token so administrative tools need no second credential.
PVDB_ADMIN_TOKEN = os.environ.get("PVDB_ADMIN_TOKEN", "")
GUEST_COOKIE = "pvdb_guest"
MAX_JOBS_PER_GUEST_DAY = int(os.environ.get("VGV_MAX_GUEST_JOBS", "10"))
MAX_JOBS_PER_IP_DAY = int(os.environ.get("VGV_MAX_IP_JOBS", "30"))
MAX_JOBS_PER_USER_DAY = int(os.environ.get("VGV_MAX_USER_JOBS", "50"))
DAILY_QUOTA_DISABLED = os.environ.get("PVDB_DAILY_QUOTA") == "0"
PER_OWNER_RUNNING = int(os.environ.get("VGV_PER_OWNER_RUNNING", "1"))
PER_USER_RUNNING = int(os.environ.get("VGV_PER_USER_RUNNING", "2"))
GLOBAL_RUNNING = int(os.environ.get("VGV_GLOBAL_RUNNING", "2"))
try:
    store.init_db()
except Exception as _exc:
    print("warning: cannot init job DB:", _exc, file=sys.stderr)
executor = ThreadPoolExecutor(max_workers=1)
jobs_lock = threading.Lock()
export_lock = threading.Lock()
demarcation_sem = threading.BoundedSemaphore(2)
demarcation_rate = {}
demarcation_rate_lock = threading.Lock()

# ---------------------------------------------------------------------------
# Reference data is loaded in a background warm-up thread.  The HTTP listener
# must bind immediately on service restart: parsing Plant_Virus_Full.Info.tsv
# and indexing Plant_Virus_Ref.fasta at import used to leave nginx without a
# backend for several seconds (502s).  Requests wait on _DATA_READY instead of
# being served half-loaded data.
# ---------------------------------------------------------------------------
INDEX = {}
META = {}
REF_META = {}
REF_INDEX = None
SEQ_INDEX = None
SEQ_ALIASES = {}
SEQ_ACC_SPECIES = os.path.join(ROOT, "src/web/site", "tools", "evolution", "acc_species.tsv")
_DATA_READY = threading.Event()
_DATA_LOCK = threading.Lock()


def _load_track_index():
    try:
        with open(os.path.join(TRACK, "index.json"), encoding="utf-8") as fh:
            return {row["acc"]: row for row in json.load(fh)}
    except Exception as exc:
        print("warning: cannot load track index:", exc, file=sys.stderr)
        return {}


def _load_meta():
    meta = {}
    try:
        with open(INFO, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                acc = (row.get("Accession") or "").strip()
                if not acc:
                    continue
                coll_date = (row.get("Collection_Date") or "").strip()
                rel_date = (row.get("Release_Date") or "").strip()
                meta[acc] = {
                    "date": coll_date or rel_date,
                    "date_source": "collection" if coll_date else ("release" if rel_date else ""),
                    "region": (row.get("Country") or (row.get("Geo_Location") or "").split(":")[0]).strip(),
                    "country_iso3": (row.get("Country_ISO3") or "").strip(),
                    "country_subdivision": (row.get("Country_Subdivision") or "").strip(),
                    "geo_location": (row.get("Geo_Location") or "").strip(),
                    "host": (row.get("Host") or "").strip(),
                    "species": (row.get("Species_ICTV") or row.get("Species_NCBI") or "").strip(),
                    "family": (row.get("Family") or "").strip(),
                    "genus": (row.get("VMR_Genus") or "").strip(),
                    "segment": (row.get("Segment") or row.get("Segment_std") or "").strip(),
                    "molecule": (row.get("Molecule_type") or row.get("Molecule_Type2") or "").strip(),
                    "complete": (row.get("Nuc_Completeness") or "").strip(),
                    "length": (row.get("Length") or "").strip(),
                }
    except Exception as exc:
        print("warning: cannot load Plant_Virus_Full.Info.tsv:", exc, file=sys.stderr)
    return meta


def _load_ref_meta():
    ref_meta = {}
    try:
        with open(REF_INFO, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                acc = (row.get("Accession") or "").strip()
                if not acc:
                    continue
                ref_meta[acc] = {
                    "species": (row.get("Species_ICTV") or row.get("Species_NCBI") or "").strip(),
                    "family": (row.get("VMR_Family") or "").strip(),
                    "genus": (row.get("VMR_Genus") or "").strip(),
                    "segment": (row.get("Segment_std") or row.get("Segment") or "").strip(),
                    "molecule": (row.get("Molecule_type") or "").strip(),
                    "complete": (row.get("Nuc_Completeness") or "").strip(),
                    "length": (row.get("Length") or "").strip(),
                }
    except Exception as exc:
        print("warning: cannot load Plant_Virus_Ref.Info.tsv:", exc, file=sys.stderr)
    return ref_meta


def _load_evolution_aliases():
    aliases = {}
    try:
        with open(os.path.join(ROOT, "src/web/site", "tools", "evolution", "data.json"),
                  encoding="utf-8") as fh:
            for sp in (json.load(fh).get("species") or []):
                name = sp.get("name")
                if name and sp.get("aliases"):
                    aliases[name] = sp["aliases"]
    except Exception as exc:
        print("warning: cannot load evolution aliases:", exc, file=sys.stderr)
    return aliases


def _build_sequence_index(meta, track_index, aliases):
    # Global sequence index for the Virus-Evolution database view (/sequences).
    # acc_species.tsv is the same plant-virus accession set the Evolution
    # landing page counts, so the table and the page agree on totals.
    try:
        idx = sequence_index.SequenceIndex(
            meta, SEQ_ACC_SPECIES, track_accessions=set(track_index), aliases=aliases)
        print("sequence index: %d accessions" % len(idx.rows), file=sys.stderr)
        return idx
    except Exception as exc:
        print("warning: cannot build sequence index:", exc, file=sys.stderr)
        return sequence_index.SequenceIndex({}, "", track_accessions=set())


class FastaIndex:
    """Random access into Plant_Virus_Full.fasta: accession -> (offset, length).

    The evolution page can select any accession in the full database, not just
    the 54 VGV tracks or the clustered reference set.
    """

    def __init__(self, path):
        self.path = path
        self.offset = {}

    def build(self):
        with open(self.path, "rb") as fh:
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

    def __contains__(self, acc):
        return acc in self.offset

    def get(self, acc):
        pos = self.offset.get(acc)
        if not pos:
            return ""
        start, length = pos
        chunks, got = [], 0
        with open(self.path, "rb") as fh:
            fh.seek(start)
            while got < length:
                line = fh.readline()
                if not line:
                    break
                s = line.strip()
                chunks.append(s)
                got += len(s)
        return b"".join(chunks).decode("ascii", "replace").upper()


def _load_ref_index():
    idx = FastaIndex(REF_FASTA)
    try:
        idx.build()
    except Exception as exc:
        print("warning: cannot index Plant_Virus_Ref.fasta:", exc, file=sys.stderr)
    return idx


def warmup_data():
    """Populate the heavy reference globals once (background thread)."""
    global INDEX, META, REF_META, REF_INDEX, SEQ_ALIASES, SEQ_INDEX
    with _DATA_LOCK:
        if _DATA_READY.is_set():
            return
        try:
            index = _load_track_index()
            meta = _load_meta()
            ref_meta = _load_ref_meta()
            ref_index = _load_ref_index()
            aliases = _load_evolution_aliases()
            seq_index = _build_sequence_index(meta, index, aliases)
            INDEX, META, REF_META, REF_INDEX = index, meta, ref_meta, ref_index
            SEQ_ALIASES, SEQ_INDEX = aliases, seq_index
        finally:
            _DATA_READY.set()


@app.before_request
def _wait_for_reference_data():
    """Requests wait for the warm-up instead of being served half-loaded data.

    /health only waits 10 s so a proxy can still see that the process is up;
    everything else waits up to 3 min (the loads are local files).
    """
    if _DATA_READY.is_set():
        return None
    _DATA_READY.wait(10 if request.path == "/health" else 180)
    return None


threading.Thread(target=warmup_data, name="pvdb-data-warmup", daemon=True).start()

_MONTHS = {m.lower(): i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
_DOY_CUM = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]


def date_to_decimal(text):
    """YYYY[-MM[-DD]] / Aug-2021 -> decimal year, matching the platform's
    date_to_decimal: missing month -> July, missing day -> 15, doy/365.25.
    """
    s = (text or "").strip()
    if not s:
        return None
    y = mo = d = None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.match(r"^(\d{4})-(\d{2})$", s)
        if m:
            y, mo = int(m.group(1)), int(m.group(2))
        else:
            m = re.match(r"^(\d{4})$", s)
            if m:
                y = int(m.group(1))
            else:
                m = re.match(r"^([A-Za-z]{3})-(\d{4})$", s)
                if m and m.group(1).lower() in _MONTHS:
                    mo, y = _MONTHS[m.group(1).lower()], int(m.group(2))
                else:
                    m = re.match(r"^(\d{1,2})-([A-Za-z]{3})-(\d{4})$", s)
                    if m and m.group(2).lower() in _MONTHS:
                        d, mo, y = int(m.group(1)), _MONTHS[m.group(2).lower()], int(m.group(3))
                    else:
                        m = re.search(r"(19|20)\d{2}", s)
                        if m:
                            y = int(m.group(0))
    if y is None:
        return None
    mo = mo or 7
    d = d or 15
    doy = _DOY_CUM[mo - 1] + d
    return y + doy / 365.25


OVERRIDE_FIELDS = ("date", "country", "host")


def _valid_date_text(v):
    if not v:
        return True
    if not re.match(r"^\d{4}(-\d{2}(-\d{2})?)?$", v):
        return False
    parts = [int(x) for x in v.split("-")]
    if parts[0] < 1800 or parts[0] > 2100:
        return False
    try:
        if len(parts) == 1:
            datetime.date(parts[0], 1, 1)
        elif len(parts) == 2:
            datetime.date(parts[0], parts[1], 1)
        else:
            datetime.date(parts[0], parts[1], parts[2])
    except ValueError:
        return False
    return True


def clean_overrides(payload):
    """Validate per-job metadata overrides from the evolution page.

    Keys are accessions; allowed fields are date / country / host. Values are
    kept as plain strings; an empty string is an explicit "clear" so TreeTime
    can drop that tip from dating or mugration.
    """
    raw = payload.get("overrides")
    if not isinstance(raw, dict) or not raw:
        return {}
    if len(raw) > MAX_SEQS:
        raise ValueError("too many metadata overrides (limit %d)" % MAX_SEQS)
    out = {}
    for acc, fields in raw.items():
        acc = str(acc).strip()
        if not acc or not isinstance(fields, dict):
            continue
        rec = {}
        for k in OVERRIDE_FIELDS:
            if k not in fields:
                continue
            v = fields.get(k)
            v = "" if v is None else str(v).strip()
            if len(v) > 120:
                raise ValueError("metadata override %s for %s is too long" % (k, acc))
            if k == "date" and not _valid_date_text(v):
                raise ValueError("invalid date override for %s: %s" % (acc, v))
            rec[k] = v
        if rec:
            out[acc] = rec
    return out


def build_tree_meta(accessions, overrides):
    dates, state_rows = {}, []
    release_tips = 0
    for acc in [str(a).strip() for a in (accessions or [])]:
        meta = META.get(acc) or {}
        ov = overrides.get(acc) or {}
        if "date" in ov:
            date_text = ov["date"]
            is_release = False
        else:
            date_text = meta.get("date")
            is_release = meta.get("date_source") == "release"
        dec = date_to_decimal(date_text)
        if dec is None:
            continue
        dates[acc] = dec
        if is_release:
            release_tips += 1
        region = ov["country"] if "country" in ov else (meta.get("region") or "")
        host = ov["host"] if "host" in ov else (meta.get("host") or "")
        state_rows.append((acc, region, meta.get("species") or "", host,
                           meta.get("genus") or "", meta.get("segment") or ""))
    return dates, state_rows, release_tips


def job_dir(job_id):
    owner = store.owner_of(job_id)
    if owner:
        return os.path.join(JOBS_ROOT, owner, job_id)
    legacy = os.path.join(LEGACY_WORK, job_id)
    if os.path.isdir(legacy):
        return legacy
    return os.path.join(JOBS_ROOT, "_unknown", job_id)


def guest_id():
    gid = (request.cookies.get(GUEST_COOKIE) or "").strip()
    if re.match(r"^g_[0-9a-f]{32}$", gid):
        return gid
    gid = "g_" + uuid.uuid4().hex
    g._new_guest = gid
    return gid


def dir_bytes(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def set_status(job_id, **kw):
    d = job_dir(job_id)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "status.json")
    try:
        cur = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    except Exception:
        cur = {}
    cur.update(kw)
    cur["updated"] = time.time()
    with jobs_lock:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cur, fh, ensure_ascii=False)


def read_status(job_id):
    path = os.path.join(job_dir(job_id), "status.json")
    if not os.path.exists(path):
        return None
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return None


def parse_fasta(text):
    recs, name, buf = [], None, []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(">"):
            if name:
                recs.append((name, "".join(buf).upper()))
            name = line[1:].split()[0]
            buf = []
        elif line:
            buf.append(line)
    if name:
        recs.append((name, "".join(buf).upper()))
    return recs


def build_input(payload, path):
    if payload.get("fasta"):
        text = payload["fasta"]
        if len(text) > MAX_FASTA:
            raise ValueError("FASTA is too large (limit 2 MB)")
        recs = parse_fasta(text)
        if len(recs) < 3:
            raise ValueError("need at least 3 sequences")
        if len(recs) > MAX_SEQS:
            raise ValueError("too many sequences (limit %d)" % MAX_SEQS)
        for name, seq in recs:
            if len(seq) > MAX_LEN:
                raise ValueError("sequence %s is longer than %d bp" % (name, MAX_LEN))
        with open(path, "w", encoding="utf-8") as fh:
            for name, seq in recs:
                fh.write(">%s\n" % name)
                for i in range(0, len(seq), 70):
                    fh.write(seq[i:i + 70] + "\n")
        return len(recs), payload.get("title") or "Pasted FASTA"

    accs = payload.get("accessions") or []
    if not isinstance(accs, list) or len(accs) < 3:
        raise ValueError("select at least 3 accessions (or paste a FASTA)")
    if len(accs) > MAX_SEQS:
        raise ValueError("too many accessions (limit %d)" % MAX_SEQS)
    seen = []
    for acc in accs:
        acc = str(acc).strip()
        if not acc or (acc not in INDEX and acc not in REF_INDEX):
            raise ValueError("unknown accession: %s" % acc)
        if acc not in seen:
            seen.append(acc)
    if len(seen) < 3:
        raise ValueError("need at least 3 distinct accessions")
    with open(path, "w", encoding="utf-8") as fh:
        for acc in seen:
            seq = ""
            if acc in INDEX:
                seq_path = os.path.join(TRACK, acc, "seq.json")
                try:
                    seq = json.load(open(seq_path, encoding="utf-8")).get("seq") or ""
                except Exception:
                    seq = ""
            if not seq:
                seq = REF_INDEX.get(acc)
            if not seq:
                raise ValueError("sequence not available for %s" % acc)
            if len(seq) > MAX_LEN:
                raise ValueError("sequence %s is longer than %d bp" % (acc, MAX_LEN))
            fh.write(">%s\n" % acc)
            for i in range(0, len(seq), 70):
                fh.write(seq[i:i + 70] + "\n")
    title = payload.get("title") or ("PlantVirusDB subset (%d genomes)" % len(seen))
    return len(seen), title


def run_mafft(inp, out):
    cmd = [MAFFT, "--auto", "--thread", "2", inp]
    if MAFFT.lower().endswith(".bat"):
        cmd = ["cmd", "/c"] + cmd
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError("MAFFT failed: " + (proc.stderr or proc.stdout)[-500:])
    out_text = proc.stdout
    if ">" not in out_text:
        raise RuntimeError("MAFFT returned no alignment")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(out_text)


def run_tree(aln_path, tree_path):
    """Build a tree, FastTree by default (platform A0 behaviour); NJ fallback."""
    fasttree = FASTTREE if os.path.exists(FASTTREE) else shutil.which(FASTTREE)
    if TREE_METHOD != "nj" and fasttree:
        proc = subprocess.run(
            [fasttree, "-nt", "-gtr", "-nosupport", "-quiet", aln_path],
            capture_output=True, text=True, timeout=300,
        )
        out = (proc.stdout or "").strip()
        if proc.returncode == 0 and out.startswith("(") and ";" in out:
            with open(tree_path, "w", encoding="utf-8") as fh:
                fh.write(out + "\n")
            return "FastTree"
        print("warning: FastTree failed, falling back to NJ:", (proc.stderr or out)[-500:], file=sys.stderr)
    from Bio import AlignIO, Phylo
    from Bio.Phylo.TreeConstruction import DistanceCalculator, DistanceTreeConstructor

    aln = AlignIO.read(aln_path, "fasta")
    if len(aln) < 3:
        raise ValueError("need at least 3 aligned sequences")
    dm = DistanceCalculator("identity").get_distance(aln)
    tree = DistanceTreeConstructor().nj(dm)
    Phylo.write(tree, tree_path, "newick")
    return "NJ"


def _ref_positions_from_alignment(recs, ref_acc, aln_path):
    """Map alignment columns to 1-based reference positions for ref_acc.

    If the reference accession is not among the selected sequences, MAFFT
    --add is used to project it onto the existing alignment without changing
    the selected sequences.
    """
    if not ref_acc:
        return None
    ref = None
    for name, seq in recs:
        if name.split("|")[0] == ref_acc:
            ref = seq
            break
    if ref is None:
        ref_seq = _accession_sequence(ref_acc)
        if not ref_seq:
            return None
        work = os.path.dirname(aln_path)
        ref_fa = os.path.join(work, "annotation_ref.fa")
        added = os.path.join(work, "aligned_with_ref.fa")
        with open(ref_fa, "w", encoding="utf-8") as fh:
            fh.write(">" + ref_acc + "\n")
            for i in range(0, len(ref_seq), 70):
                fh.write(ref_seq[i:i + 70] + "\n")
        try:
            with open(added, "w", encoding="utf-8") as out:
                subprocess.run([MAFFT, "--quiet", "--add", ref_fa, aln_path],
                               stdout=out, stderr=subprocess.DEVNULL, check=True, timeout=300)
            added_recs = parse_fasta(open(added, encoding="utf-8").read())
            ref = next((seq for name, seq in added_recs if name.split("|")[0] == ref_acc), None)
        except Exception as exc:  # noqa: BLE001
            print("warning: could not add reference to alignment: %s" % exc, file=sys.stderr)
            return None
    if not ref:
        return None
    pos, out = 0, []
    for ch in ref:
        if ch != "-":
            pos += 1
            out.append(pos)
        else:
            out.append(0)
    return out


def compute_variation(aln_path, out_path, job_id, ref_acc=None):
    """Per-position polymorphism summary from the job's MAFFT alignment.

    Same definition as Explorer -> Variation: rate = 1 - frequency of the major
    base at that column, counting only A/T/G/C. All-gap columns are rate 0.
    If ref_acc is supplied, ref_pos maps alignment columns to reference
    coordinates for downstream codon/amino-acid annotation.
    """
    with open(aln_path, encoding="utf-8") as fh:
        recs = parse_fasta(fh.read())
    seqs = [seq.upper() for _, seq in recs if seq]
    if len(seqs) < 2:
        return None
    L = max(len(s) for s in seqs)
    seqs = [s.ljust(L, "-") for s in seqs]
    bases = "ATGC"
    rates = []
    consensus = []
    freq_out = {"A": [], "T": [], "G": [], "C": []}
    hotspots = []
    total_rate = 0.0
    n_variable = 0
    for i in range(L):
        counts = {"A": 0, "T": 0, "G": 0, "C": 0}
        for s in seqs:
            ch = s[i]
            if ch in counts:
                counts[ch] += 1
        tot = sum(counts.values())
        if tot == 0:
            rates.append(0.0)
            consensus.append("-")
            for b in bases:
                freq_out[b].append(0.0)
            continue
        freqs = {b: counts[b] / tot for b in bases}
        for b in bases:
            freq_out[b].append(round(freqs[b], 3))
        major = max(bases, key=lambda b: counts[b])
        rate = 1.0 - freqs[major]
        rates.append(round(rate, 4))
        consensus.append(major)
        total_rate += rate
        if rate > 0:
            n_variable += 1
            minor = max((b for b in bases if b != major), key=lambda b: counts[b])
            hotspots.append({
                "pos": i + 1,
                "consensus": major,
                "major": major,
                "major_freq": round(freqs[major], 3),
                "minor": minor,
                "minor_freq": round(freqs[minor], 3),
                "rate": round(rate, 4),
            })
    hotspots.sort(key=lambda h: h["rate"], reverse=True)
    out = {
        "job_id": job_id,
        "n_seqs": len(seqs),
        "aln_len": L,
        "n_variable": n_variable,
        "mean_rate": round(total_rate / L, 4) if L else 0,
        "consensus": "".join(consensus),
        "freq": freq_out,
        "rates": rates,
        "hotspots": hotspots[:20],
    }
    if ref_acc:
        ref_pos = _ref_positions_from_alignment(recs, ref_acc, aln_path)
        if ref_pos is not None:
            out["ref_acc"] = ref_acc
            out["ref_pos"] = ref_pos
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, out_path)
    return out


# ---------------------------------------------------------------------------
# Alignment-adjacent analysis: mutation table, conserved windows, CDS slices
# ---------------------------------------------------------------------------

_COMPLEMENT = str.maketrans("ACGTNacgtn", "TGCANtgcan")

# Bump when the stored mutation table's meaning changes; older tables are recomputed
# on first access. 4: circular and multi-exon CDS are translated.
MUTATION_SCHEMA = 4


def _revcomp(seq):
    return str(seq or "").translate(_COMPLEMENT)[::-1]


def _translate_codon(codon):
    if codon == "---":
        return "-"
    if len(codon) != 3 or any(ch not in "ACGT" for ch in codon):
        return "X"
    try:
        from Bio.Seq import Seq
        return str(Seq(codon).translate(table=1))
    except Exception:
        return "X"


def _cds_parts(cds, genome_len=0):
    """Exons of a CDS as ascending genomic intervals: one interval for a simple CDS,
    the GenBank join() parts for a multi-exon CDS, and the two pieces a CDS that
    crosses the origin is split into."""
    start, end = int(cds.get("start") or 0), int(cds.get("end") or 0)
    if start <= 0 or end <= 0:
        return []
    parts = cds.get("parts")
    if parts:
        return [(int(a), int(b)) for a, b in parts if int(a) > 0 and int(b) >= int(a)]
    if end >= start:
        return [(start, end)]
    return [(start, genome_len), (1, end)] if genome_len > 0 else []


def _cds_exon_order(cds, genome_len):
    """Exons in translation order: the minus strand runs from high to low coordinates.
    A CDS that crosses the origin starts at `start` on the plus strand and ends
    there on the minus strand."""
    start, end = int(cds.get("start") or 0), int(cds.get("end") or 0)
    minus = (cds.get("strand") or "+") == "-"
    if end < start and start > 0 and end > 0 and not cds.get("parts") and genome_len > 0:
        return [(1, end), (start, genome_len)] if minus else [(start, genome_len), (1, end)]
    return sorted(_cds_parts(cds, genome_len), key=lambda ab: ab[0], reverse=minus)


def _cds_length(cds, genome_len=0):
    return sum(b - a + 1 for a, b in _cds_exon_order(cds, genome_len))


def _cds_offset(cds, genome_len, ref_pos):
    """0-based offset of a genomic position within a CDS, following its exons."""
    minus = (cds.get("strand") or "+") == "-"
    off = 0
    for a, b in _cds_exon_order(cds, genome_len):
        if a <= ref_pos <= b:
            return off + ((b - ref_pos) if minus else (ref_pos - a))
        off += b - a + 1
    return None


def _cds_codon_positions(cds, genome_len, k):
    """Genomic positions (translation order) of codon k (0-based), or None."""
    minus = (cds.get("strand") or "+") == "-"
    out = []
    for j in (3 * k, 3 * k + 1, 3 * k + 2):
        rem = j
        for a, b in _cds_exon_order(cds, genome_len):
            if rem < b - a + 1:
                out.append((b - rem) if minus else (a + rem))
                break
            rem -= b - a + 1
        else:
            return None
    return out


def _cds_contains(cds, pos):
    start, end = int(cds.get("start") or 0), int(cds.get("end") or 0)
    if start <= 0 or end <= 0:
        return False
    if cds.get("parts"):
        # multi-exon CDS: positions between its exons are intron, not coding
        return any(int(a) <= pos <= int(b) for a, b in cds["parts"])
    if end >= start:
        return start <= pos <= end
    return pos >= start or pos <= end


def _annotate_ref_site(genome, cds_list, ref_pos, alt_base):
    """Reference-based codon/AA consequence, including overlapping CDS."""
    hits = []
    alt_base = (alt_base or "").upper()
    for cds in cds_list or []:
        if not _cds_contains(cds, ref_pos):
            continue
        product = cds.get("product") or "CDS"
        protein_id = cds.get("protein_id") or ""
        start, end = int(cds.get("start") or 0), int(cds.get("end") or 0)
        minus = (cds.get("strand") or "+") == "-"
        # offsets run through the exons, so simple, spliced and origin-spanning CDS
        # (circular geminivirus Rep) are all translated
        off = _cds_offset(cds, len(genome), ref_pos)
        if off is None or off < 0:
            continue
        k = off // 3
        positions = _cds_codon_positions(cds, len(genome), k)
        if not positions or any(p < 1 or p > len(genome) for p in positions):
            hits.append({"product": product, "protein_id": protein_id,
                         "consequence": "partial CDS at contig edge"})
            continue
        ref_codon = "".join(_revcomp(genome[p - 1]) if minus else genome[p - 1]
                            for p in positions)
        idx = off % 3
        alt = _revcomp(alt_base) if (minus and alt_base not in ("-", "")) else alt_base
        alt_codon = list(ref_codon)
        if not (0 <= idx < len(alt_codon)):
            continue
        alt_codon[idx] = alt
        alt_codon = "".join(alt_codon)
        ref_aa = _translate_codon(ref_codon)
        alt_aa = _translate_codon(alt_codon)
        if alt_base == "-":
            consequence = "deletion"
        elif alt_aa == "X" and alt_base not in "ACGT":
            consequence = "unknown"
        elif ref_aa == alt_aa:
            consequence = "synonymous"
        elif alt_aa == "*":
            consequence = "stop_gained"
        elif ref_aa == "*":
            consequence = "stop_lost"
        elif k == 0 and ref_aa == "M" and alt_aa != "M":
            consequence = "start_lost"
        else:
            consequence = "missense"
        hits.append({
            "product": product,
            "protein_id": protein_id,
            "gene": product,
            "strand": "-" if minus else "+",
            "cds_start": start,
            "cds_end": end,
            "cds_length": _cds_length(cds, len(genome)),
            "ref_codon": ref_codon,
            "alt_codon": alt_codon,
            "codon": ref_codon + "→" + alt_codon,
            "ref_aa": ref_aa,
            "alt_aa": alt_aa,
            "aa": ref_aa + "→" + alt_aa,
            "consequence": consequence,
            "cds_pos": off + 1,
            "codon_index": k + 1,
        })
    return hits


def compute_mutation_table(aln_path, ref_acc, ref_doc, ref_pos, meta_rows, job_id):
    """Compare every aligned sequence to the reference and annotate variants.

    This is deliberately reference-based (not first-sequence/consensus based):
    alignment columns are mapped through ref_pos, so the same output can be
    joined to Ref-virus CDS/ORF annotations and to the Explorer.
    """
    recs = parse_fasta(open(aln_path, encoding="utf-8").read())
    if len(recs) < 2:
        return None
    names = [name for name, _ in recs]
    seqs = [seq.upper() for _, seq in recs]
    length = max(len(s) for s in seqs)
    seqs = [s.ljust(length, "-") for s in seqs]
    genome = (ref_doc or {}).get("genome") or ""
    cds_list = (ref_doc or {}).get("cds") or []
    ref_aligned = None
    for name, seq in zip(names, seqs):
        if ref_acc and name.split("|")[0] == ref_acc:
            ref_aligned = seq
            break
    ref_source = "ref_virus" if (ref_acc and ref_aligned) else ""
    if ref_pos is None:
        ref_seq = ref_aligned or seqs[0]
        pos, mapped = 0, []
        for ch in ref_seq:
            if ch != "-":
                pos += 1
                mapped.append(pos)
            else:
                mapped.append(0)
        ref_pos = mapped
        if not ref_aligned:
            ref_aligned = seqs[0]
            ref_source = "first_sequence"
    pos_to_col = {}
    for col, p in enumerate(ref_pos or []):
        if p and p not in pos_to_col:
            pos_to_col[p] = col

    # Partial genomes would otherwise look like hundreds of deletions against
    # a complete reference. Exclude sequences covering <50% of the reference
    # from mutation calling; they remain in the alignment and metadata bundle.
    # Coverage is measured against the reference's aligned span (not the full
    # genome): alignments may intentionally cover only one CDS/segment/fragment.
    ref_len = sum(1 for ch in (ref_aligned or "") if ch != "-") or length
    coverage = []
    for seq in seqs:
        non_gap = sum(1 for ch in seq if ch != "-")
        coverage.append(non_gap / ref_len if ref_len else 0.0)
    used = [i for i, cov in enumerate(coverage) if cov >= 0.5]
    used_set = set(used)
    excluded = [names[i] for i in range(len(seqs)) if i not in used_set]

    groups = {}
    n_seqs_total = len(seqs)
    n_seqs = len(used)
    for col in range(length):
        rp = ref_pos[col] if col < len(ref_pos or []) else 0
        if not rp:
            continue
        if genome and 1 <= rp <= len(genome):
            ref_base = genome[rp - 1].upper()
        elif ref_aligned:
            ref_base = ref_aligned[col].upper()
        else:
            ref_base = "?"
        called = sum(1 for i in used if seqs[i][col] != "-")
        for i in used:
            name, seq = names[i], seqs[i]
            alt = seq[col].upper()
            if alt == ref_base:
                continue
            if alt == "-" and ref_base == "-":
                continue
            if alt == "-":
                kind = "deletion"
            elif ref_base in "ACGT" and alt in "ACGT":
                kind = "SNV"
            else:
                kind = "ambiguous"
            key = (rp, ref_base, alt, kind)
            item = groups.get(key)
            if item is None:
                item = groups[key] = {
                    "ref_pos": rp,
                    "ref_base": ref_base,
                    "alt_base": alt,
                    "type": kind,
                    "n": 0,
                    "n_called": called,
                    "n_used": n_seqs,
                    "strains": [],
                    "consequences": [],
                }
            item["n"] += 1
            if len(item["strains"]) < 500:
                item["strains"].append(name)

    variants = []
    for item in groups.values():
        hits = []
        if genome and item["type"] in ("SNV", "deletion"):
            hits = _annotate_ref_site(genome, cds_list, item["ref_pos"], item["alt_base"])
        genes = sorted({h.get("gene") or h.get("product") for h in hits if h.get("product")})
        consequences = sorted({h.get("consequence") for h in hits if h.get("consequence")})
        codons = sorted({h.get("codon") for h in hits if h.get("codon")})
        aa_changes = sorted({h.get("aa") for h in hits if h.get("aa")})
        annotations = []
        for h in sorted(hits, key=lambda x: (x.get("product") or "", x.get("codon_index") or 0)):
            if not h.get("product"):
                continue
            annotations.append({
                "gene": h.get("product"),
                "protein_id": h.get("protein_id") or "",
                "strand": h.get("strand") or "",
                "cds_start": h.get("cds_start"),
                "cds_end": h.get("cds_end"),
                "cds_length": h.get("cds_length"),
                "codon": h.get("codon") or "",
                "ref_codon": h.get("ref_codon") or "",
                "alt_codon": h.get("alt_codon") or "",
                "codon_index": h.get("codon_index"),
                "cds_pos": h.get("cds_pos"),
                "aa_change": h.get("aa") or "",
                "ref_aa": h.get("ref_aa") or "",
                "alt_aa": h.get("alt_aa") or "",
                "consequence": h.get("consequence") or "",
            })
        item["frequency"] = round(item["n"] / n_seqs, 4) if n_seqs else 0.0
        item["callable_fraction"] = round(item["n_called"] / n_seqs, 4) if n_seqs else 0.0
        item["genes"] = genes
        item["consequences"] = consequences or (["intergenic"] if genome else ["unannotated"])
        item["codons"] = codons
        item["aa_changes"] = aa_changes
        item["annotations"] = annotations
        item["consequence"] = ";".join(consequences) if consequences else "intergenic"
        item["gene"] = ";".join(genes)
        item["coding"] = bool(genes)
        variants.append(item)
    variants.sort(key=lambda v: (v["ref_pos"], -v["n"], v["alt_base"]))
    summary = {
        "schema_version": MUTATION_SCHEMA,
        "job_id": job_id,
        "ref_acc": ref_acc or "",
        "ref_source": ref_source or "unmapped",
        "n_seqs": n_seqs_total,
        "n_seqs_total": n_seqs_total,
        "n_seqs_used": n_seqs,
        "excluded_partial": excluded[:200],
        "aln_len": length,
        "n_variants": len(variants),
        "n_snv": sum(1 for v in variants if v["type"] == "SNV"),
        "n_indel": sum(1 for v in variants if v["type"] == "deletion"),
        "n_coding": sum(1 for v in variants if v.get("coding")),
        "genes": sorted({g for v in variants for g in v.get("genes") or []}),
        "variants": variants[:20000],
    }
    if meta_rows:
        summary["metadata_columns"] = META_COLUMNS
    return summary


def mutation_table_csv(doc):
    """CSV export for the mutation table (one row per variant × gene annotation)."""
    import csv as _csv
    out = io.StringIO()
    writer = _csv.writer(out)
    writer.writerow(["ref_pos", "ref_base", "alt_base", "type", "n", "n_called",
                     "n_used", "callable_fraction", "frequency", "coding", "genes",
                     "gene", "protein_id", "strand", "consequence", "codon",
                     "codon_index", "aa_change", "strains"])
    for v in (doc or {}).get("variants") or []:
        base = [
            v.get("ref_pos"), v.get("ref_base"), v.get("alt_base"), v.get("type"),
            v.get("n"), v.get("n_called"), v.get("n_used"), v.get("callable_fraction"),
            v.get("frequency"), "yes" if v.get("coding") else "no", v.get("gene", ""),
        ]
        tail = [";".join(v.get("strains") or [])]
        annotations = v.get("annotations") or []
        if annotations:
            for a in annotations:
                writer.writerow(base + [
                    a.get("gene", ""), a.get("protein_id", ""), a.get("strand", ""),
                    a.get("consequence", ""), a.get("codon", ""), a.get("codon_index", ""),
                    a.get("aa_change", ""),
                ] + tail)
        else:
            writer.writerow(base + [
                "", "", "", v.get("consequence", ""), ";".join(v.get("codons") or []),
                "", ";".join(v.get("aa_changes") or []),
            ] + tail)
    return out.getvalue()


def mutation_table_vcf(doc):
    """Minimal VCF (SNVs only) for SnpEff/IGV; indels remain in the CSV."""
    doc = doc or {}
    ref_acc = doc.get("ref_acc") or "reference"
    length = 0
    try:
        length = int(doc.get("ref_len") or 0)
    except Exception:
        length = 0
    lines = ["##fileformat=VCFv4.2", "##source=PlantVirusDB-Evolution"]
    if length:
        lines.append("##contig=<ID=%s,length=%d>" % (ref_acc, length))
    lines.append("#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO")
    for v in doc.get("variants") or []:
        if v.get("type") != "SNV":
            continue
        ref, alt = v.get("ref_base"), v.get("alt_base")
        if ref not in "ACGT" or alt not in "ACGT":
            continue
        info = "AC=%d;AN=%d;AF=%.4f" % (v.get("n", 0), v.get("n_called", 0), v.get("frequency", 0))
        lines.append("%s\t%d\t.\t%s\t%s\t.\tPASS\t%s" % (ref_acc, v["ref_pos"], ref, alt, info))
    return "\n".join(lines) + "\n"


def compute_conserved_windows(aln_path, ref_pos=None, window=20, min_identity=0.95):
    """Find conserved windows suitable for primer/probe candidate screening."""
    recs = parse_fasta(open(aln_path, encoding="utf-8").read())
    if len(recs) < 2:
        return []
    seqs = [seq.upper() for _, seq in recs]
    length = max(len(s) for s in seqs)
    seqs = [s.ljust(length, "-") for s in seqs]
    if length < window:
        return []
    windows = []
    for start in range(0, length - window + 1):
        ok_cols = 0
        coverage = 0.0
        for col in range(start, start + window):
            chars = [s[col] for s in seqs if s[col] not in "-N?"]
            coverage += len(chars) / len(seqs)
            if len(chars) >= max(2, int(len(seqs) * 0.8)) and len(set(chars)) == 1:
                ok_cols += 1
        identity = ok_cols / window
        coverage /= window
        if identity >= min_identity and coverage >= 0.8:
            windows.append({
                "start": start + 1,
                "end": start + window,
                "identity": round(identity, 4),
                "coverage": round(coverage, 4),
                "score": round(identity * coverage, 4),
            })
    if not windows:
        return []
    # Greedy non-overlapping selection: the UI should show primer-sized
    # candidates, not hundreds of one-base-shifted duplicates.
    candidates = sorted(windows, key=lambda x: (-x["score"], x["start"]))
    selected = []
    for item in candidates:
        if len(selected) >= 200:
            break
        if all(item["end"] < other["start"] or item["start"] > other["end"]
               for other in selected):
            selected.append(item)
    selected.sort(key=lambda x: x["start"])
    out = []
    for item in selected:
        consensus = []
        for col in range(item["start"] - 1, item["end"]):
            chars = [s[col] for s in seqs if s[col] not in "-N?"]
            if chars:
                consensus.append(max(set(chars), key=chars.count))
            else:
                consensus.append("-")
        ref_start = ref_pos[item["start"] - 1] if ref_pos and item["start"] - 1 < len(ref_pos) else 0
        ref_end = ref_pos[item["end"] - 1] if ref_pos and item["end"] - 1 < len(ref_pos) else 0
        seq = "".join(consensus)
        gc = round(100.0 * (seq.count("G") + seq.count("C")) / max(1, len(seq.replace("-", ""))), 1)
        out.append({
            "start": item["start"], "end": item["end"], "length": item["end"] - item["start"] + 1,
            "identity": item["identity"], "coverage": item["coverage"], "gc": gc,
            "ref_start": ref_start or "", "ref_end": ref_end or "", "consensus": seq,
        })
    return out


def windows_csv(windows):
    import csv as _csv
    out = io.StringIO()
    writer = _csv.writer(out)
    writer.writerow(["alignment_start", "alignment_end", "length", "identity", "coverage",
                     "gc_percent", "ref_start", "ref_end", "consensus"])
    for w in windows or []:
        writer.writerow([w.get("start"), w.get("end"), w.get("length"), w.get("identity"),
                         w.get("coverage"), w.get("gc"), w.get("ref_start"), w.get("ref_end"),
                         w.get("consensus")])
    return out.getvalue()


def project_cds_fasta(aln_path, ref_doc, ref_pos, index=0):
    """Project one reference CDS into the job alignment as codon-aligned FASTA."""
    if not ref_doc or not ref_doc.get("cds"):
        raise ValueError("reference CDS annotation is unavailable")
    cds_list = ref_doc["cds"]
    if index < 0 or index >= len(cds_list):
        raise ValueError("CDS index out of range")
    cds = cds_list[index]
    genome = ref_doc.get("genome") or ""
    if not genome or not _cds_exon_order(cds, len(genome)):
        raise ValueError("reference genome is unavailable or the CDS has no usable coordinates")
    pos_to_col = {}
    for col, p in enumerate(ref_pos or []):
        if p and p not in pos_to_col:
            pos_to_col[p] = col
    recs = parse_fasta(open(aln_path, encoding="utf-8").read())
    if len(recs) < 2:
        raise ValueError("alignment has too few sequences")
    seqs = [seq.upper() for _, seq in recs]
    names = [name for name, _ in recs]
    length = max(len(s) for s in seqs)
    seqs = [s.ljust(length, "-") for s in seqs]
    minus = (cds.get("strand") or "+") == "-"
    codons = _cds_length(cds, len(genome)) // 3
    rows = []
    for name, seq in zip(names, seqs):
        parts = []
        for k in range(codons):
            positions = _cds_codon_positions(cds, len(genome), k)
            if not positions or any(p < 1 or p > len(genome) for p in positions):
                break
            bases = []
            for p in positions:
                col = pos_to_col.get(p)
                bases.append(seq[col] if col is not None else "-")
            # positions are already in translation order, so only complement each base
            codon = "".join(_revcomp(b) for b in bases) if minus else "".join(bases)
            parts.append(codon)
        rows.append((name, "".join(parts)))
    if not rows or not rows[0][1]:
        raise ValueError("could not project this CDS onto the alignment")
    out = io.StringIO()
    for name, seq in rows:
        out.write(">%s\n" % name)
        for i in range(0, len(seq), 60):
            out.write(seq[i:i + 60] + "\n")
    return out.getvalue(), cds


def phylogeo_csv(doc):
    """CSV export for inferred migration events (one row per event)."""
    import csv as _csv
    out = io.StringIO()
    writer = _csv.writer(out)
    writer.writerow(["year", "from", "to", "child", "branch_years", "in_sample_range"])
    for e in (doc or {}).get("events") or []:
        writer.writerow([e.get("year"), e.get("from"), e.get("to"), e.get("child"),
                         e.get("branch_years"),
                         "yes" if e.get("in_sample_range") else "no"])
    return out.getvalue()


def build_job_bundle_zip(job_id):
    paths = job_bundle_paths(job_id)
    ensure_job_bundle(job_id)
    if not os.path.exists(paths["mutation"]):
        compute_job_mutation(job_id)
    if not os.path.exists(paths["windows"]):
        compute_job_windows(job_id)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for key, name in (("alignment", "aligned.fa"), ("tree", "tree.nwk"),
                          ("metadata", "metadata.tsv"), ("reference", "reference.json"),
                          ("manifest", "job.json")):
            path = paths[key]
            if os.path.exists(path):
                zf.write(path, arcname=name)
        mutation_doc = _load_or_compute_mutation(job_id)
        if mutation_doc:
            zf.writestr("mutation.csv", mutation_table_csv(mutation_doc))
            zf.writestr("mutation.json", json.dumps(mutation_doc, ensure_ascii=False))
            zf.writestr("mutation.vcf", mutation_table_vcf(mutation_doc))
        windows_doc = {}
        if os.path.exists(paths["windows"]):
            try:
                windows_doc = json.load(open(paths["windows"], encoding="utf-8"))
            except Exception:
                windows_doc = {}
        zf.writestr("conserved_windows.csv", windows_csv(windows_doc.get("windows") or []))
        if windows_doc:
            zf.writestr("windows.json", json.dumps(windows_doc, ensure_ascii=False))
        for suffix, arcname in ((".variation.json", "variation.json"),
                                (".tree_plot.json", "tree_plot.json"),
                                (".treetime.json", "treetime.json"),
                                (".treetime_plot.json", "treetime_plot.json"),
                                (".phylogeo.json", "phylogeo.json"),
                                (".primers.tsv", "primers.tsv"),
                                (".amplicons.tsv", "amplicons.tsv"),
                                (".scheme.bed", "scheme.bed")):
            path = os.path.join(OUT, job_id + suffix)
            if os.path.exists(path):
                zf.write(path, arcname=arcname)
        phylogeo = os.path.join(OUT, job_id + ".phylogeo.json")
        if os.path.exists(phylogeo):
            try:
                pg_doc = json.load(open(phylogeo, encoding="utf-8"))
                zf.writestr("phylogeo_events.csv", phylogeo_csv(pg_doc))
            except Exception:
                pass
    return buffer.getvalue()


def _load_or_compute_mutation(job_id):
    paths = job_bundle_paths(job_id)
    if os.path.exists(paths["mutation"]):
        try:
            doc = json.load(open(paths["mutation"], encoding="utf-8"))
            if doc and doc.get("schema_version") == MUTATION_SCHEMA and "n_seqs_used" in doc:
                return doc
        except Exception:
            pass
    return compute_job_mutation(job_id)


def compute_job_mutation(job_id):
    paths = job_bundle_paths(job_id)
    os.makedirs(OUT, exist_ok=True)
    rows, ref_doc = ensure_job_bundle(job_id)
    if not os.path.exists(paths["alignment"]):
        return None
    st = read_status(job_id) or {}
    variation = {}
    vpath = os.path.join(OUT, job_id + ".variation.json")
    if os.path.exists(vpath):
        try:
            variation = json.load(open(vpath, encoding="utf-8"))
        except Exception:
            variation = {}
    ref_acc = (ref_doc or {}).get("acc") or st.get("ref") or ""
    ref_pos = variation.get("ref_pos")
    if not ref_pos and ref_acc:
        recs = parse_fasta(open(paths["alignment"], encoding="utf-8").read())
        ref_pos = _ref_positions_from_alignment(recs, ref_acc, paths["alignment"])
    doc = compute_mutation_table(paths["alignment"], ref_acc, ref_doc, ref_pos, rows, job_id)
    if doc:
        doc["ref_len"] = len((ref_doc or {}).get("genome") or "")
        tmp = paths["mutation"] + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        os.replace(tmp, paths["mutation"])
    return doc


def _annotation_summary(doc):
    """Counts for the 'annotate' stage card: variants, variants with a CDS hit, hits."""
    variants = (doc or {}).get("variants") or []
    annotated = sum(1 for v in variants if v.get("annotations"))
    hits = sum(len(v.get("annotations") or []) for v in variants)
    return {
        "schema": (doc or {}).get("schema_version"),
        "variants": len(variants),
        "annotated": annotated,
        "cds_hits": hits,
        "genes": (doc or {}).get("genes") or [],
        "ref_acc": (doc or {}).get("ref_acc") or "",
    }


def _mark_annotation(job_id, doc):
    """Stage card 'annotate': the mutation table (gene / codon / amino acid) is ready."""
    try:
        summary = _annotation_summary(doc)
    except Exception:
        return
    msg = "variant annotation: %d/%d variants, %d CDS hits" % (
        summary["annotated"], summary["variants"], summary["cds_hits"])
    if not summary["cds_hits"]:
        msg += " (no CDS reference, nucleotide changes only)"
    set_stage(job_id, "annotate", "done", message=msg, annotate=summary)


def compute_job_windows(job_id):
    paths = job_bundle_paths(job_id)
    os.makedirs(OUT, exist_ok=True)
    ensure_job_bundle(job_id)
    if not os.path.exists(paths["alignment"]):
        return []
    variation = {}
    vpath = os.path.join(OUT, job_id + ".variation.json")
    if os.path.exists(vpath):
        try:
            variation = json.load(open(vpath, encoding="utf-8"))
        except Exception:
            variation = {}
    windows = compute_conserved_windows(paths["alignment"], variation.get("ref_pos"))
    tmp = paths["windows"] + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"job_id": job_id, "windows": windows}, fh, ensure_ascii=False)
    os.replace(tmp, paths["windows"])
    return windows


def set_stage(job_id, stage, value, message=None, **extra):
    """Update one pipeline-stage flag without dropping the others."""
    st = read_status(job_id) or {}
    stages = dict(st.get("stages") or {})
    stages[stage] = value
    kw = {"stages": stages}
    if message is not None:
        kw["message"] = message
    kw.update(extra)
    set_status(job_id, **kw)


def artifact_flags(job_id):
    """Which downstream files exist for this job (used by the stepper UI)."""
    d = job_dir(job_id)
    base = os.path.join(OUT, job_id)
    return {
        "alignment": os.path.exists(os.path.join(d, "aligned.fa")) or
                     os.path.exists(os.path.join(OUT, "jobID=" + job_id)),
        "tree": os.path.exists(os.path.join(d, "tree.nwk")) or
                os.path.exists(os.path.join(OUT, job_id + ".nwk")),
        "variation": os.path.exists(base + ".variation.json"),
        "metadata": os.path.exists(os.path.join(d, "metadata.tsv")),
        "reference": os.path.exists(os.path.join(d, "reference.json")),
        "bundle": os.path.exists(os.path.join(d, "job.json")),
        "mutation": os.path.exists(base + ".mutation.json"),
        "windows": os.path.exists(base + ".windows.json"),
        "primers": os.path.exists(base + ".primers.json"),
        "timetree": os.path.exists(base + ".treetime.json"),
        "phylogeo": os.path.exists(base + ".phylogeo.json"),
        "temporal": os.path.exists(os.path.join(d, "temporal.json")),
    }


def _write_meta_files(d, dates, state_rows):
    dates_tsv = os.path.join(d, "dates.tsv")
    with open(dates_tsv, "w", encoding="utf-8") as fh:
        for acc, dec in dates.items():
            fh.write("%s\t%.6f\n" % (acc, dec))
    states_tsv = os.path.join(d, "states.tsv")
    with open(states_tsv, "w", encoding="utf-8") as fh:
        fh.write("name\tregion\tspecies\thost\tgenus\tsegment\n")
        for row in state_rows:
            fh.write("\t".join(str(x) for x in row) + "\n")
    return dates_tsv, states_tsv


def parse_metadata_tsv(text):
    """Parse a per-sequence metadata TSV.

    Header aliases are accepted (name/id/accession, date/collection_date,
    country/region, host, species, family, genus, segment, molecule,
    complete/nuc_completeness, length, geo_location).  A header is optional;
    the positional fallback is name, date, region, host.
    """
    lines = [ln for ln in (text or "").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        return {}
    aliases = {
        "name": "name", "id": "name", "accession": "name", "acc": "name", "taxon": "name",
        "date": "date", "collection_date": "date", "sample_date": "date",
        "country": "region", "region": "region", "geo_location": "geo_location",
        "location": "geo_location", "host": "host",
        "species": "species", "family": "family", "genus": "genus",
        "segment": "segment", "molecule": "molecule", "molecule_type": "molecule",
        "complete": "complete", "nuc_completeness": "complete",
        "length": "length", "date_source": "date_source",
    }
    header_raw = [h.strip().lower().replace(" ", "_").replace("-", "_") for h in lines[0].split("\t")]
    header = [aliases.get(h, h) for h in header_raw]
    has_header = "name" in header or "date" in header
    body = lines[1:] if has_header else lines
    out = {}
    for line in body:
        parts = line.split("\t")
        name = parts[0].strip()
        if not name:
            continue
        row = {}
        if has_header:
            for idx, key in enumerate(header):
                if idx >= len(parts) or key == "name":
                    continue
                row[key] = parts[idx].strip()
        else:
            row = {
                "date": parts[1].strip() if len(parts) > 1 else "",
                "region": parts[2].strip() if len(parts) > 2 else "",
                "host": parts[3].strip() if len(parts) > 3 else "",
            }
        row.setdefault("region", row.get("country", ""))
        row.setdefault("geo_location", row.get("region", ""))
        out[name] = row
    return out


def _year_from_date(text):
    m = re.search(r"(19|20)\d{2}", text or "")
    return int(m.group(0)) if m else ""


def _metadata_rows(names, payload, independent_meta=None):
    """Build the stable per-sequence metadata table for a job bundle.

    Database accessions are joined with Plant_Virus_Full.Info.tsv; independent
    runs use the submitted metadata TSV.  Per-job overrides win and are marked
    edited=True.
    """
    overrides = clean_overrides(payload)
    independent_meta = independent_meta or {}
    rows = []
    for name in names:
        meta = dict(META.get(name) or {})
        supplied = independent_meta.get(name) or {}
        for key in ("date", "date_source", "region", "geo_location", "host", "species",
                    "family", "genus", "segment", "molecule", "complete", "length"):
            if supplied.get(key):
                meta[key] = supplied[key]
        edited = False
        ov = overrides.get(name) or {}
        if "date" in ov:
            meta["date"] = ov["date"]
            meta["date_source"] = "override"
            edited = True
        if "country" in ov:
            meta["region"] = ov["country"]
            meta["geo_location"] = ov["country"]
            edited = True
        if "host" in ov:
            meta["host"] = ov["host"]
            edited = True
        rows.append({
            "name": name,
            "species": meta.get("species") or "",
            "family": meta.get("family") or "",
            "genus": meta.get("genus") or "",
            "segment": meta.get("segment") or "",
            "date": meta.get("date") or "",
            "year": _year_from_date(meta.get("date") or ""),
            "date_source": meta.get("date_source") or "",
            "country": meta.get("region") or "",
            "geo_location": meta.get("geo_location") or meta.get("region") or "",
            "host": meta.get("host") or "",
            "molecule": meta.get("molecule") or "",
            "complete": meta.get("complete") or "",
            "length": meta.get("length") or "",
            "edited": "yes" if edited else "",
            "source": "independent" if independent_meta else "database",
        })
    return rows


META_COLUMNS = ["name", "species", "family", "genus", "segment", "date", "year",
                "date_source", "country", "geo_location", "host", "molecule",
                "complete", "length", "edited", "source"]


def write_metadata_tsv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=META_COLUMNS, delimiter="\t",
                                extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _write_json_atomic(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    os.replace(tmp, path)


def _refresh_stale_reference(doc, cache_path):
    """Reference caches written before multi-exon CDS were kept are re-fetched once."""
    if doc.get("multi_exon_checked") or not doc.get("skipped_multiexon") or not doc.get("acc"):
        return doc
    try:
        fresh = _parse_genbank_reference(_fetch_genbank(doc["acc"]), doc["acc"])
        if fresh.get("genome"):
            fresh["source"] = "NCBI GenBank"
            _write_json_atomic(cache_path, fresh)
            return fresh
    except Exception:
        pass
    doc["multi_exon_checked"] = 1  # NCBI unreachable: do not retry on every request
    try:
        _write_json_atomic(cache_path, doc)
    except Exception:
        pass
    return doc


def load_reference_doc(ref_acc):
    """Load Ref-virus genome/CDS from cache, local FASTA, or GenBank."""
    if not ref_acc:
        return None
    os.makedirs(REF_CACHE, exist_ok=True)
    cache_path = os.path.join(REF_CACHE, ref_acc + ".json")
    if os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as fh:
                doc = json.load(fh)
            doc["source"] = doc.get("source") or "cache"
            return _refresh_stale_reference(doc, cache_path)
        except Exception:
            pass
    local_seq = _accession_sequence(ref_acc)
    doc = None
    try:
        doc = _parse_genbank_reference(_fetch_genbank(ref_acc), ref_acc)
    except Exception as exc:
        if local_seq:
            doc = {"acc": ref_acc, "length": len(local_seq), "genome": local_seq,
                   "cds": [], "source": "local FASTA",
                   "warning": "GenBank fetch failed: %s" % exc}
    if doc and not doc.get("genome") and local_seq:
        doc["genome"] = local_seq
        doc["length"] = len(local_seq)
    if doc and doc.get("genome"):
        doc.setdefault("acc", ref_acc)
        doc.setdefault("source", "GenBank")
        if doc.get("cds"):
            tmp = cache_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, ensure_ascii=False)
            os.replace(tmp, cache_path)
        return doc
    return None


def job_bundle_paths(job_id):
    d = job_dir(job_id)
    return {
        "dir": d,
        "alignment": os.path.join(d, "aligned.fa"),
        "tree": os.path.join(d, "tree.nwk"),
        "metadata": os.path.join(d, "metadata.tsv"),
        "reference": os.path.join(d, "reference.json"),
        "manifest": os.path.join(d, "job.json"),
        "mutation": os.path.join(OUT, job_id + ".mutation.json"),
        "windows": os.path.join(OUT, job_id + ".windows.json"),
    }


def write_job_bundle(job_id, payload, names, ref_acc, independent=False,
                     independent_meta=None, aln_len=None, title=None):
    """Persist alignment-adjacent assets so downstream tools never re-guess."""
    paths = job_bundle_paths(job_id)
    os.makedirs(paths["dir"], exist_ok=True)
    rows = _metadata_rows(names, payload, independent_meta)
    write_metadata_tsv(paths["metadata"], rows)
    # Only fetch a reference when the caller explicitly selected one; otherwise
    # mutation calling falls back to the first aligned sequence.
    ref_doc = load_reference_doc(ref_acc) if payload.get("ref") else None
    if ref_doc:
        tmp = paths["reference"] + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(ref_doc, fh, ensure_ascii=False)
        os.replace(tmp, paths["reference"])
    manifest = {
        "job_id": job_id,
        "title": title or payload.get("title") or job_id,
        "independent": bool(independent),
        "n_seqs": len(names),
        "names": names,
        "aln_len": aln_len,
        "ref_acc": ref_acc or "",
        "reference_available": bool(ref_doc and ref_doc.get("genome")),
        "cds_count": len(ref_doc.get("cds") or []) if ref_doc else 0,
        "files": {
            "alignment": "aligned.fa",
            "metadata": "metadata.tsv",
            "reference": "reference.json" if ref_doc else None,
            "variation": "../public/mul/%s.variation.json" % job_id,
            "mutation": "../public/mul/%s.mutation.json" % job_id,
            "windows": "../public/mul/%s.windows.json" % job_id,
            "tree": "tree.nwk",
        },
        "generated": time.time(),
    }
    tmp = paths["manifest"] + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, paths["manifest"])
    return rows, ref_doc


def ensure_job_bundle(job_id):
    """Lazily backfill metadata/reference for jobs created before this feature."""
    paths = job_bundle_paths(job_id)
    st = read_status(job_id) or {}
    if os.path.exists(paths["metadata"]) and os.path.exists(paths["manifest"]):
        rows = []
        try:
            with open(paths["metadata"], newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh, delimiter="\t"))
        except Exception:
            rows = []
        ref_doc = None
        if os.path.exists(paths["reference"]):
            try:
                ref_doc = json.load(open(paths["reference"], encoding="utf-8"))
            except Exception:
                ref_doc = None
        if ref_doc and ref_doc.get("skipped_multiexon") and not ref_doc.get("multi_exon_checked"):
            # written before multi-exon CDS were kept: pick up the refreshed reference
            fresh = load_reference_doc(ref_doc.get("acc") or "")
            if fresh and fresh.get("genome"):
                ref_doc = fresh
                try:
                    _write_json_atomic(paths["reference"], ref_doc)
                except Exception:
                    pass
        return rows, ref_doc
    job = store.get_job(job_id) or {}
    payload = {}
    try:
        payload = json.loads(job.get("payload") or "{}")
    except Exception:
        payload = {}
    names = []
    if os.path.exists(paths["alignment"]):
        try:
            names = [name for name, _ in parse_fasta(open(paths["alignment"], encoding="utf-8").read())]
        except Exception:
            names = []
    if not names:
        names = [str(x) for x in (st.get("accessions") or payload.get("accessions") or [])]
    if not names and os.path.exists(os.path.join(OUT, "jobID=" + job_id)):
        try:
            vgv = json.load(open(os.path.join(OUT, "jobID=" + job_id), encoding="utf-8"))
            names = [s.get("nc") for s in vgv.get("seqs", [])
                     if s.get("nc") not in ("Consensus", "Conservation", "Diversity")]
        except Exception:
            names = []
    ref_acc = payload.get("ref") or st.get("ref") or (names[0] if names and not payload.get("independent") else "")
    independent_meta = parse_metadata_tsv(payload.get("metadata_tsv") or "")
    return write_job_bundle(
        job_id, payload, names, ref_acc,
        independent=bool(payload.get("independent") or (payload.get("aligned_fasta") and not payload.get("accessions"))),
        independent_meta=independent_meta,
        aln_len=st.get("aln_len"),
        title=st.get("title") or job.get("title"),
    )


def _write_tree_meta(payload, d):
    overrides = clean_overrides(payload)
    dates, state_rows, release_tips = build_tree_meta(
        payload.get("accessions") or [], overrides)
    if len(dates) < 3:
        raise ValueError("TreeTime needs at least 3 accessions with a date "
                         "(Collection_Date or Release_Date fallback; got %d)" % len(dates))
    dates_tsv, states_tsv = _write_meta_files(d, dates, state_rows)
    return dates, state_rows, release_tips, dates_tsv, states_tsv


def _do_dating(job_id, d, aln, nwk, payload, tree_builder, meta=None):
    """Run TreeTime on an existing alignment/tree."""
    if payload.get("fasta") and not payload.get("independent"):
        raise ValueError("TreeTime needs accessions with a date (Collection_Date, "
                         "or Release_Date fallback); pasted FASTA is not supported")
    if meta is not None:
        dates, state_rows, release_tips = meta
        if len(dates) < 3:
            raise ValueError("TreeTime needs at least 3 dated alignment rows (got %d)" % len(dates))
        dates_tsv, states_tsv = _write_meta_files(d, dates, state_rows)
    else:
        dates, state_rows, release_tips, dates_tsv, states_tsv = _write_tree_meta(payload, d)

    set_stage(job_id, "date", "running", message="TreeTime molecular clock")
    tt_dir = os.path.join(d, "treetime")
    proc = subprocess.run(
        [sys.executable, TREETIME_RUNNER, "--aln", aln, "--tree", nwk,
         "--dates", dates_tsv, "--out", tt_dir],
        capture_output=True, text=True, timeout=900,
    )
    if proc.returncode != 0:
        raise RuntimeError("TreeTime failed: " + (proc.stderr or proc.stdout)[-800:])
    tt_nwk = os.path.join(tt_dir, "timetree.nwk")
    if not os.path.exists(tt_nwk):
        raise RuntimeError("TreeTime produced no timetree.nwk")
    shutil.copyfile(tt_nwk, nwk)
    shutil.copyfile(tt_nwk, os.path.join(d, "timetree.nwk"))
    br_src = os.path.join(tt_dir, "branch_rates.tsv")
    if os.path.exists(br_src):
        shutil.copyfile(br_src, os.path.join(d, "branch_rates.tsv"))
    plot_src = os.path.join(tt_dir, "timetree_plot.json")
    if os.path.exists(plot_src):
        shutil.copyfile(plot_src, os.path.join(OUT, job_id + ".treetime_plot.json"))
    try:
        summary = json.load(open(os.path.join(tt_dir, "treetime_summary.json"), encoding="utf-8"))
    except Exception:
        summary = {"n_dated": len(dates)}
    summary.pop("timetree", None)
    summary.pop("divergence_tree", None)
    summary.pop("timetree_plot", None)
    summary["tree_builder"] = tree_builder
    summary["release_date_tips"] = release_tips
    r2 = summary.get("r2")
    summary["temporal_signal_ok"] = bool(r2 is not None and r2 >= 0.2)
    sample_min, sample_max = min(dates.values()), max(dates.values())
    root_date = summary.get("root_date")
    clock_sane = bool(root_date is not None and (sample_min - 300) <= root_date <= (sample_max + 10))
    summary["sample_year_min"] = round(sample_min, 3)
    summary["sample_year_max"] = round(sample_max, 3)
    summary["sample_year_span"] = round(sample_max - sample_min, 3)
    summary["n_distinct_years"] = len({int(y) for y in dates.values()})
    summary["n_regions"] = len({str(r[1]).strip() for r in (state_rows or [])
                                if str(r[1]).strip()})
    summary["clock_sane"] = clock_sane
    summary["dating_reliable"] = bool(summary["temporal_signal_ok"] and clock_sane)
    with open(os.path.join(OUT, job_id + ".treetime.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    set_stage(job_id, "date", "done", message="TreeTime done", treetime=summary)
    return summary, dates_tsv, states_tsv


def _do_phylogeo(job_id, d, payload, treetime_summary):
    """TreeTime mugration on the dating outputs; returns (summary, error)."""
    tt_dir = os.path.join(d, "treetime")
    div_nwk = os.path.join(tt_dir, "divergence_tree.nwk")
    tt_nwk = os.path.join(tt_dir, "timetree.nwk")
    dates_tsv = os.path.join(d, "dates.tsv")
    states_tsv = os.path.join(d, "states.tsv")
    if not all(os.path.exists(p) for p in (div_nwk, tt_nwk, dates_tsv, states_tsv)):
        return None, "dating outputs missing; run date first"
    trait = str(payload.get("trait") or "region")
    pg_json = os.path.join(OUT, job_id + ".phylogeo.json")
    pg_dir = os.path.join(d, "phylogeo")
    set_stage(job_id, "phylogeo", "running", message="TreeTime mugration (%s)" % trait)
    pg = subprocess.run(
        [sys.executable, PHYLOGEO_RUNNER, "--tree", div_nwk,
         "--timetree", tt_nwk, "--dates", dates_tsv, "--states", states_tsv,
         "--attribute", trait, "--outdir", pg_dir, "--json", pg_json],
        capture_output=True, text=True, timeout=300,
    )
    if pg.returncode != 0 or not os.path.exists(pg_json):
        err = (pg.stderr or pg.stdout or "mugration failed")[-500:]
        set_stage(job_id, "phylogeo", "error", message=err, phylogeo_error=err)
        return None, err
    try:
        pgd = json.load(open(pg_json, encoding="utf-8"))
        pgd["clock"] = {
            "clock_rate": treetime_summary.get("clock_rate"),
            "r2": treetime_summary.get("r2"),
            "root_date": treetime_summary.get("root_date"),
            "temporal_signal_ok": treetime_summary.get("temporal_signal_ok"),
            "clock_sane": treetime_summary.get("clock_sane"),
            "dating_reliable": treetime_summary.get("dating_reliable"),
        }
        with open(pg_json, "w", encoding="utf-8") as fh:
            json.dump(pgd, fh, ensure_ascii=False, indent=2)
        summary = {
            "trait": pgd.get("trait"), "states": pgd.get("states"),
            "n_events": pgd.get("n_events"),
            "n_events_in_range": pgd.get("n_events_in_range"),
            "top_corridors": (pgd.get("corridors") or [])[:5],
            "clock_sane": treetime_summary.get("clock_sane"),
            "dating_reliable": treetime_summary.get("dating_reliable"),
        }
    except Exception as exc:
        err = "phylogeo JSON: %s" % exc
        set_stage(job_id, "phylogeo", "error", message=err, phylogeo_error=err)
        return None, err
    set_stage(job_id, "phylogeo", "done", message="phylogeo done", phylogeo=summary)
    return summary, None


def run_independent_job(job_id, payload, d):
    """One-shot analysis from user-supplied sequences + metadata TSV.

    Accepts an already-aligned FASTA (``aligned_fasta``) or raw FASTA
    (``fasta``); raw input is aligned with MAFFT first.  A tree can be
    supplied; otherwise FastTree builds one.  TreeTime/mugration run when the
    metadata carries >=3 dates (and >=2 regions for mugration).
    """
    aln = os.path.join(d, "aligned.fa")
    nwk = os.path.join(d, "tree.nwk")
    aligned_text = payload.get("aligned_fasta") or ""
    raw_text = payload.get("fasta") or ""
    raw = bool(raw_text) and not aligned_text
    recs = parse_fasta(aligned_text or raw_text)
    if len(recs) < 3:
        raise ValueError("need at least 3 sequences (got %d)" % len(recs))
    if len(recs) > MAX_SEQS:
        raise ValueError("too many sequences (limit %d)" % MAX_SEQS)
    names = [name for name, _ in recs]
    if len(set(names)) != len(names):
        raise ValueError("duplicate sequence names in FASTA")
    for name, seq in recs:
        if len(seq) > MAX_LEN:
            raise ValueError("sequence %s is longer than %d bp" % (name, MAX_LEN))
    if raw:
        inp = os.path.join(d, "input.fa")
        with open(inp, "w", encoding="utf-8") as fh:
            for name, seq in recs:
                fh.write(">%s\n" % name)
                for i in range(0, len(seq), 70):
                    fh.write(seq[i:i + 70] + "\n")
        set_stage(job_id, "align", "running",
                  message="MAFFT alignment (%d sequences)" % len(recs))
        run_mafft(inp, aln)
        aln_recs = parse_fasta(open(aln, encoding="utf-8").read())
        if len(aln_recs) < 3:
            raise ValueError("MAFFT produced fewer than 3 sequences")
    else:
        lengths = {len(seq) for _, seq in recs}
        if len(lengths) > 1:
            raise ValueError("aligned FASTA rows have different lengths; trim/pad first")
        aln_recs = recs
        with open(aln, "w", encoding="utf-8") as fh:
            for name, seq in recs:
                fh.write(">%s\n" % name)
                for i in range(0, len(seq), 70):
                    fh.write(seq[i:i + 70] + "\n")
    aln_lengths = {len(seq) for _, seq in aln_recs}
    if len(aln_lengths) > 1:
        raise ValueError("alignment rows have different lengths; trim/pad first")
    # Mark this payload independent so _do_dating accepts a raw ``fasta``
    # upload and uses the supplied metadata instead of database accessions.
    payload = dict(payload)
    payload["independent"] = True
    independent_meta = parse_metadata_tsv(payload.get("metadata_tsv") or "")
    try:
        write_job_bundle(job_id, payload, names, payload.get("ref") or "",
                         independent=True, independent_meta=independent_meta,
                         aln_len=len(aln_recs[0][1]), title=payload.get("title"))
    except Exception as exc:
        print("warning: independent job bundle failed: %s" % exc, file=sys.stderr)
    set_status(job_id, message="Variation analysis (independent alignment)")
    try:
        compute_variation(aln, os.path.join(OUT, job_id + ".variation.json"), job_id,
                          payload.get("ref"))
    except Exception as exc:
        print("warning: variation analysis failed: %s" % exc, file=sys.stderr)
    ann_doc = None
    try:
        ann_doc = compute_job_mutation(job_id)
    except Exception as exc:
        print("warning: compute_job_mutation failed: %s" % exc, file=sys.stderr)
        set_stage(job_id, "annotate", "error", message="annotation failed: %s" % exc)
    try:
        compute_job_windows(job_id)
    except Exception as exc:
        print("warning: compute_job_windows failed: %s" % exc, file=sys.stderr)
    if ann_doc:
        _mark_annotation(job_id, ann_doc)

    tree_text = (payload.get("tree_nwk") or "").strip()
    if tree_text:
        with open(nwk, "w", encoding="utf-8") as fh:
            fh.write(tree_text + "\n")
        tree_builder = "provided"
    else:
        set_stage(job_id, "align", "running", message="FastTree ML tree")
        tree_builder = run_tree(aln, nwk)
    set_stage(job_id, "align", "done", message="alignment + tree done")

    meta = parse_metadata_tsv(payload.get("metadata_tsv") or "")
    dates, state_rows = {}, []
    for name in names:
        row = meta.get(name)
        if not row:
            continue
        dec = date_to_decimal(row.get("date"))
        if dec is None:
            continue
        dates[name] = dec
        state_rows.append((name, row.get("region") or "", "", row.get("host") or "", "", ""))

    treetime_summary = None
    phylogeo_summary = None
    phylogeo_error = None
    if len(dates) >= 3:
        try:
            treetime_summary, _, _ = _do_dating(
                job_id, d, aln, nwk, payload, tree_builder,
                meta=(dates, state_rows, 0))
        except Exception as exc:
            # Low diversity or a numerically degenerate clock must not throw
            # away the variation/alignment results.
            print("warning: TreeTime failed: %s" % exc, file=sys.stderr)
            set_stage(job_id, "date", "error", message="TreeTime failed: %s" % exc)
            phylogeo_error = "dating failed; skipping migration"
            treetime_summary = None
        if treetime_summary:
            try:
                phylogeo_summary, phylogeo_error = _do_phylogeo(
                    job_id, d, payload, treetime_summary)
            except Exception as exc:
                phylogeo_error = str(exc)
                set_stage(job_id, "phylogeo", "error", message=phylogeo_error)
    else:
        set_stage(job_id, "date", "skipped",
                  message="not enough dated rows (%d < 3)" % len(dates))

    set_status(job_id, message="writing VGV job")
    with export_lock:
        proc = subprocess.run(
            [sys.executable, EXPORTER, "--aln", aln, "--tree", nwk,
             "--id", job_id, "--title", payload.get("title") or "Independent alignment",
             "--out", OUT],
            capture_output=True, text=True, timeout=120,
        )
    if proc.returncode != 0:
        raise RuntimeError("exporter failed: " + (proc.stderr or proc.stdout)[-500:])
    if not treetime_summary:
        try:
            subprocess.run(
                [sys.executable, TREE_PLOT_EXPORT,
                 "--tree", os.path.join(OUT, job_id + ".nwk"),
                 "--out", os.path.join(OUT, job_id + ".tree_plot.json")],
                capture_output=True, text=True, timeout=90,
            )
        except Exception as exc:
            print("warning: tree_plot_export failed:", exc, file=sys.stderr)
    extra = {"independent": True, "n_seqs": len(recs), "title": payload.get("title") or "Independent alignment",
             "accessions": [], "ref": payload.get("ref") or "",
             "trait": payload.get("trait") or "region", "tree_builder": tree_builder,
             "aligner": payload.get("aligner") or ("mafft" if raw else "provided"),
             "url": "/tools/vgv/mul/?jobID=" + job_id}
    if treetime_summary:
        extra["treetime"] = treetime_summary
    if phylogeo_summary:
        extra["phylogeo"] = phylogeo_summary
    elif phylogeo_error:
        extra["phylogeo_error"] = phylogeo_error
    set_status(job_id, state="done", message="done", finished=time.time(), **extra)


def run_job(job_id, payload):
    d = job_dir(job_id)
    set_status(job_id, state="running", message="preparing sequences", started=time.time(),
               stages={"align": "running"}, accessions=payload.get("accessions") or [],
               ref=payload.get("ref") or "", trait=payload.get("trait") or "region")
    try:
        prealigned_db = bool(payload.get("aligned_fasta")) and bool(payload.get("accessions"))
        if not prealigned_db and (payload.get("aligned_fasta") or (
                payload.get("fasta") and (payload.get("upload") or payload.get("metadata_tsv")))):
            # User-supplied sequences with per-sequence metadata: one-shot
            # independent run (MAFFT first when the FASTA is not aligned).
            run_independent_job(job_id, payload, d)
            return
        inp = os.path.join(d, "input.fa")
        aln = os.path.join(d, "aligned.fa")
        nwk = os.path.join(d, "tree.nwk")
        aligner = "mafft"
        if prealigned_db:
            # Browser-side aligner (SQUINT WASM) on selected database accessions:
            # keep the database metadata path, but accept the uploaded alignment.
            aligner = str(payload.get("aligner") or "squint").lower()
            text = payload.get("aligned_fasta") or ""
            if len(text) > 5 * 1024 * 1024:
                raise ValueError("aligned FASTA is too large (limit 5 MB)")
            aln_recs = parse_fasta(text)
            if len(aln_recs) < 3:
                raise ValueError("need at least 3 aligned sequences")
            if len(aln_recs) > MAX_SEQS:
                raise ValueError("too many sequences (limit %d)" % MAX_SEQS)
            lengths = {len(seq) for _, seq in aln_recs}
            if len(lengths) != 1:
                raise ValueError("aligned FASTA rows have different lengths")
            names = [name for name, _ in aln_recs]
            if len(set(names)) != len(names):
                raise ValueError("duplicate sequence names in alignment")
            accs = [str(a).strip() for a in (payload.get("accessions") or [])]
            if len(accs) < 3:
                raise ValueError("select at least 3 accessions")
            if set(names) != set(accs):
                raise ValueError("alignment sequence names do not match selected accessions")
            for name, seq in aln_recs:
                if len(seq) > MAX_LEN:
                    raise ValueError("sequence %s is longer than %d bp" % (name, MAX_LEN))
            with open(aln, "w", encoding="utf-8") as fh:
                for name, seq in aln_recs:
                    fh.write(">%s\n" % name)
                    for i in range(0, len(seq), 70):
                        fh.write(seq[i:i + 70] + "\n")
            n = len(aln_recs)
            title = payload.get("title") or ("PlantVirusDB subset (%d genomes)" % n)
            set_status(job_id, message="%s alignment (browser, %d sequences)" % (aligner.upper(), n),
                       n_seqs=n, aligner=aligner)
        else:
            n, title = build_input(payload, inp)
            set_status(job_id, message="MAFFT alignment (%d sequences)" % n, n_seqs=n)
            run_mafft(inp, aln)
            aln_recs = parse_fasta(open(aln, encoding="utf-8").read())
            names = [name for name, _ in aln_recs]
        ref_acc = payload.get("ref") or (names[0] if names else "")
        try:
            write_job_bundle(job_id, payload, names, ref_acc,
                             independent=False, aln_len=len(aln_recs[0][1]) if aln_recs else None,
                             title=title)
        except Exception as exc:
            print("warning: job bundle failed: %s" % exc, file=sys.stderr)
        set_status(job_id, message="Variation analysis (this alignment)")
        try:
            compute_variation(aln, os.path.join(OUT, job_id + ".variation.json"), job_id,
                              payload.get("ref"))
        except Exception as exc:
            print("warning: variation analysis failed: %s" % exc, file=sys.stderr)
        ann_doc = None
        try:
            ann_doc = compute_job_mutation(job_id)
        except Exception as exc:
            print("warning: compute_job_mutation failed: %s" % exc, file=sys.stderr)
            set_stage(job_id, "annotate", "error", message="annotation failed: %s" % exc)
        try:
            compute_job_windows(job_id)
        except Exception as exc:
            print("warning: compute_job_windows failed: %s" % exc, file=sys.stderr)
        if ann_doc:
            _mark_annotation(job_id, ann_doc)
        fasttree_avail = FASTTREE if os.path.exists(FASTTREE) else shutil.which(FASTTREE)
        set_status(job_id, message="FastTree ML tree" if (TREE_METHOD != "nj" and fasttree_avail) else "neighbor-joining tree")
        tree_builder = run_tree(aln, nwk)
        set_stage(job_id, "align", "done", message="alignment + tree done")
        treetime_summary = None
        phylogeo_summary = None
        phylogeo_error = None
        if payload.get("treetime"):
            treetime_summary, dates_tsv, states_tsv = _do_dating(
                job_id, d, aln, nwk, payload, tree_builder)
            phylogeo_summary, phylogeo_error = _do_phylogeo(
                job_id, d, payload, treetime_summary)
        set_status(job_id, message="writing VGV job")
        with export_lock:
            proc = subprocess.run(
                [sys.executable, EXPORTER, "--aln", aln, "--tree", nwk,
                 "--id", job_id, "--title", title, "--out", OUT],
                capture_output=True, text=True, timeout=120,
            )
        if proc.returncode != 0:
            raise RuntimeError("exporter failed: " + (proc.stderr or proc.stdout)[-500:])
        # Non-TreeTime jobs: export tree coordinates for the interactive tree viewer.
        if not treetime_summary:
            try:
                subprocess.run(
                    [sys.executable, TREE_PLOT_EXPORT,
                     "--tree", os.path.join(OUT, job_id + ".nwk"),
                     "--out", os.path.join(OUT, job_id + ".tree_plot.json")],
                    capture_output=True, text=True, timeout=90,
                )
            except Exception as exc:
                print("warning: tree_plot_export failed:", exc, file=sys.stderr)
        extra = {"aligner": aligner}
        if treetime_summary:
            extra["treetime"] = treetime_summary
        if phylogeo_summary:
            extra["phylogeo"] = phylogeo_summary
        elif phylogeo_error:
            extra["phylogeo_error"] = phylogeo_error
        set_status(job_id, state="done", message="done", n_seqs=n, title=title,
                   url="/tools/vgv/mul/?jobID=" + job_id, finished=time.time(),
                   tree_builder=tree_builder, **extra)
        # Keep aligned.fa / tree.nwk / dates.tsv / states.tsv / treetime/ so the
        # user can run "date" and "phylogeo" later as separate stages.  The job
        # TTL cleanup still removes the whole work dir after JOB_TTL_DAYS.
        try:
            os.remove(inp)
        except OSError:
            pass
        shutil.rmtree(os.path.join(d, "phylogeo"), ignore_errors=True)
    except Exception as exc:
        set_status(job_id, state="error", message=str(exc), finished=time.time())


@app.after_request
def cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    gid = getattr(g, "_new_guest", None)
    if gid:
        pvdb_sso.set_guest_cookie(resp, gid)
    if (request.path == "/jobs" or request.path.startswith(("/jobs/", "/evolution/json/mul/"))):
        resp.headers["Cache-Control"] = "private, no-store"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.vary.add("Cookie")
    return resp


@app.route("/health")
def health():
    fasttree = FASTTREE if os.path.exists(FASTTREE) else shutil.which(FASTTREE)
    ready = _DATA_READY.is_set()
    return jsonify({"ok": True, "ready": ready,
                    "tracks": len(INDEX),
                    "ref_accessions": len(REF_INDEX.offset) if REF_INDEX else None,
                    "sequences": len(SEQ_INDEX.rows) if SEQ_INDEX else None,
                    "mafft": MAFFT,
                    "fasttree": fasttree or None, "tree_method": TREE_METHOD,
                    "tree_builder": "FastTree" if (TREE_METHOD != "nj" and fasttree) else "NJ",
                    "vhir": os.path.exists(VHIR_PYTHON),
                    "vhir_python": VHIR_PYTHON})


@app.route("/lookup")
def lookup():
    """Resolve an accession to its species (used by /tools/evolution/?acc=)."""
    acc = (request.args.get("acc") or "").strip()
    meta = META.get(acc)
    if not meta:
        return jsonify({"error": "unknown accession: %s" % acc}), 404
    return jsonify({"acc": acc, "species": meta.get("species") or "",
                    "date": meta.get("date") or "",
                    "segment": meta.get("segment") or ""})


def _sequence_query_args():
    """Shared filter/sort arguments for /sequences (JSON + CSV)."""
    return {
        "q": (request.args.get("q") or "").strip(),
        "species": (request.args.get("species") or "").strip(),
        "family": (request.args.get("family") or "").strip(),
        "country": (request.args.get("country") or "").strip(),
        "host": (request.args.get("host") or "").strip(),
        "year_from": request.args.get("year_from"),
        "year_to": request.args.get("year_to"),
        "complete": (request.args.get("complete") or "").strip(),
        "segment": (request.args.get("segment") or "").strip(),
    }


@app.route("/sequences")
def sequences_api():
    """Filterable all-database sequence table for /tools/evolution/database.html.

    JSON (default) is paginated; ``format=csv`` streams every matching row.
    """
    args = _sequence_query_args()
    rows = SEQ_INDEX.sort(SEQ_INDEX.filter(**args),
                          request.args.get("sort") or "year",
                          request.args.get("dir") or "desc")
    if (request.args.get("format") or "").strip().lower() == "csv":
        filename = "plant_virus_sequences_%s.csv" % datetime.date.today().isoformat()
        response = Response(stream_with_context(SEQ_INDEX.iter_csv(rows)),
                            content_type="text/csv; charset=utf-8")
        response.headers["Content-Disposition"] = 'attachment; filename="%s"' % filename
        response.headers["Cache-Control"] = "no-store"
        return response
    payload = SEQ_INDEX.page(rows, request.args.get("page") or 1,
                             request.args.get("per_page") or 100)
    payload["rows"] = [SEQ_INDEX.public(row) for row in payload["rows"]]
    return jsonify(payload)


@app.route("/sequences/facets")
def sequences_facets():
    """Family / country / segment values for the database-page selectors."""
    return jsonify(SEQ_INDEX.facets())


def _accession_sequence(acc):
    seq = ""
    if acc in INDEX:
        try:
            seq = json.load(open(os.path.join(TRACK, acc, "seq.json"), encoding="utf-8")).get("seq") or ""
        except Exception:
            seq = ""
    if not seq:
        seq = REF_INDEX.get(acc)
    return seq or ""


@app.route("/fasta")
def fasta_export():
    """Return FASTA for selected accessions (used by Virus-Evolution -> WALRUS extract)."""
    accs = [a.strip() for a in (request.args.get("accs") or "").split(",") if a.strip()]
    if not accs:
        return jsonify({"error": "no accessions"}), 400
    if len(accs) > MAX_SEQS:
        return jsonify({"error": "too many accessions (limit %d)" % MAX_SEQS}), 400
    seen, out = set(), []
    for acc in accs:
        if acc in seen:
            continue
        seen.add(acc)
        seq = _accession_sequence(acc)
        if not seq:
            continue
        out.append(">" + acc + "\n" + "\n".join(seq[i:i + 70] for i in range(0, len(seq), 70)))
    if not out:
        return jsonify({"error": "no sequences found"}), 404
    return app.response_class("\n".join(out) + "\n", mimetype="text/plain")


def _fetch_genbank(acc):
    """Fetch one GenBank flat file from NCBI (server-side, cached by caller)."""
    url = ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?"
           + urllib.parse.urlencode({"db": "nuccore", "id": acc,
                                     "rettype": "gb", "retmode": "text",
                                     "tool": "plantvirusdb", "email": "pvdb@example.org"}))
    req = urllib.request.Request(url, headers={"User-Agent": "PlantVirusDB/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", "replace")


def _parse_genbank_reference(text, acc):
    """Parse genome sequence + CDS features from a GenBank flat file.

    Handles simple locations, complement(), circular CDS that wrap the origin
    (start > end) and multi-exon join() CDS (`parts` lists the exons). Only
    locations without usable coordinates are counted as skipped.
    """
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
        parts = None
        if len(intervals) == 1:
            start, end = intervals[0]
        elif (len(intervals) == 2 and intervals[0][1] == len(genome)
              and intervals[1][0] == 1):
            # Circular CDS wrapping the origin: 5000..8024 + 1..100.
            start, end = intervals[0][0], intervals[1][1]
        elif intervals and all(1 <= a <= b <= len(genome) for a, b in intervals):
            # Multi-exon CDS (closterovirus ORF1a/1b, mastrevirus Rep): keep the exons.
            start = min(a for a, _ in intervals)
            end = max(b for _, b in intervals)
            parts = sorted([a, b] for a, b in intervals)
        else:
            skipped += 1
            continue
        def qual(name):
            qm = re.search(r"/%s=\"([^\"]*)\"" % name, body)
            if qm:
                return qm.group(1).strip()
            qm = re.search(r"/%s=([^/]+)" % name, body)
            return qm.group(1).strip() if qm else ""
        protein_id = qual("protein_id")
        product = qual("product") or qual("gene") or qual("note") or "CDS"
        item = {
            "protein_id": protein_id or ("%s|%d-%d" % (acc, start, end)),
            "product": product,
            "start": start,
            "end": end,
            "strand": "-" if "complement" in loc else "+",
            "length": (end - start + 1) if end >= start else (len(genome) - start + end + 1),
        }
        if parts:
            item["parts"] = parts
            item["length"] = sum(b - a + 1 for a, b in parts)
        cds.append(item)
    return {"acc": acc, "length": len(genome), "genome": genome,
            "cds": cds, "skipped_multiexon": skipped, "multi_exon_checked": 1,
            "source": "NCBI GenBank"}


@app.route("/reference")
def reference_export():
    """Genome + CDS for a Ref-virus representative accession (cached).

    Used by /tools/walrus/extract/ when Step 00's Ref-virus accession is not in
    the prebuilt WALRUS reference index (e.g. CaMV NC_001497.2).
    """
    acc = (request.args.get("acc") or "").strip()
    if not re.match(r"^[A-Za-z0-9_.-]{1,40}$", acc):
        return jsonify({"error": "invalid accession"}), 400
    os.makedirs(REF_CACHE, exist_ok=True)
    cache_path = os.path.join(REF_CACHE, acc + ".json")
    if os.path.exists(cache_path):
        doc = load_reference_doc(acc)
        if doc and doc.get("cds"):
            doc["cached"] = True
            return jsonify(doc)

    local_seq = _accession_sequence(acc)
    doc = None
    try:
        doc = _parse_genbank_reference(_fetch_genbank(acc), acc)
    except Exception as exc:
        if local_seq:
            return jsonify({"acc": acc, "length": len(local_seq), "genome": local_seq,
                            "cds": [], "source": "local FASTA",
                            "warning": "NCBI GenBank fetch failed: %s" % exc})
        return jsonify({"error": "reference fetch failed: %s" % exc}), 502
    if not doc.get("genome") and local_seq:
        doc["genome"] = local_seq
        doc["length"] = len(local_seq)
    if not doc.get("genome"):
        return jsonify({"error": "empty reference sequence"}), 502
    if doc.get("length", 0) > MAX_LEN:
        return jsonify({"error": "reference is too long (%d nt; limit %d)" %
                        (doc["length"], MAX_LEN)}), 413
    if doc.get("cds"):
        tmp = cache_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        os.replace(tmp, cache_path)
    return jsonify(doc)


@app.route("/annotate_vcf", methods=["POST", "OPTIONS"])
def annotate_vcf():
    """Annotate a small VCF with the prebuilt SnpEff Ref-virus databases.

    Request JSON: {"db_id": "pvdb_caulimovirus-tessellobrassicae", "vcf": "..."}
    Results are cached by SHA-256(db_id + VCF) under vgv_jobs_work/annotation_cache.
    """
    if request.method == "OPTIONS":
        return ("", 204)
    payload = request.get_json(silent=True) or {}
    db_id = str(payload.get("db_id") or "").strip()
    vcf = payload.get("vcf") or ""
    if not db_id or not re.match(r"^[A-Za-z0-9_.-]{1,120}$", db_id):
        return jsonify({"error": "invalid db_id"}), 400
    if not vcf or len(vcf) > MAX_VCF:
        return jsonify({"error": "VCF missing or larger than 2 MB"}), 400
    if "#CHROM" not in vcf:
        return jsonify({"error": "VCF must contain a #CHROM header"}), 400
    db_dir = os.path.join(SNPEFF_DATA, db_id)
    if not os.path.isdir(db_dir):
        return jsonify({"error": "unknown SnpEff database: %s" % db_id}), 404
    if not (os.path.exists(SNPEFF_JAR) and os.path.exists(SNPEFF_CONFIG) and os.path.exists(SNPEFF_JAVA)):
        return jsonify({"error": "SnpEff runtime is not installed on this host"}), 503

    digest = hashlib.sha256((db_id + "\n" + vcf).encode("utf-8")).hexdigest()
    os.makedirs(ANNOT_CACHE, exist_ok=True)
    cached = os.path.join(ANNOT_CACHE, digest + ".vcf")
    if os.path.exists(cached):
        return app.response_class(open(cached, encoding="utf-8").read(),
                                  mimetype="text/plain",
                                  headers={"X-PVDB-Cache": "hit"})

    token = uuid.uuid4().hex
    tmp_vcf = os.path.join(WORK, "annot_%s.vcf" % token)
    try:
        with open(tmp_vcf, "w", encoding="utf-8") as fh:
            fh.write(vcf if vcf.endswith("\n") else vcf + "\n")
        cmd = [SNPEFF_JAVA, "-jar", SNPEFF_JAR, "-c", SNPEFF_CONFIG,
               "-noLog", "-noStats", db_id, tmp_vcf]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "")[-800:]
            return jsonify({"error": "SnpEff failed", "detail": tail}), 502
        text = proc.stdout
        if not text or "#CHROM" not in text:
            return jsonify({"error": "SnpEff returned no VCF"}), 502
        tmp_out = cached + ".tmp"
        with open(tmp_out, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_out, cached)
        return app.response_class(text, mimetype="text/plain",
                                  headers={"X-PVDB-Cache": "miss"})
    except subprocess.TimeoutExpired:
        return jsonify({"error": "SnpEff timed out"}), 504
    finally:
        try:
            os.remove(tmp_vcf)
        except OSError:
            pass


@app.route("/submit", methods=["POST", "OPTIONS"])
def submit():
    if request.method == "OPTIONS":
        return ("", 204)
    payload = request.get_json(silent=True) or {}
    job_id = "vgv_" + time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]
    # basic validation before queueing (worker re-validates)
    try:
        if payload.get("aligned_fasta"):
            if len(payload["aligned_fasta"]) > 5 * 1024 * 1024:
                raise ValueError("aligned FASTA is too large (limit 5 MB)")
        elif payload.get("fasta"):
            if len(payload["fasta"]) > MAX_FASTA:
                raise ValueError("FASTA is too large (limit 2 MB)")
        else:
            accs = payload.get("accessions") or []
            if not isinstance(accs, list) or len(accs) < 3:
                raise ValueError("select at least 3 accessions (or paste a FASTA)")
            if len(accs) > MAX_SEQS:
                raise ValueError("too many accessions (limit %d)" % MAX_SEQS)
            for acc in accs:
                acc = str(acc).strip()
                if acc not in INDEX and acc not in REF_INDEX:
                    raise ValueError("unknown accession: %s" % acc)
        if payload.get("metadata_tsv") and len(payload["metadata_tsv"]) > 1024 * 1024:
            raise ValueError("metadata TSV is too large (limit 1 MB)")
        clean_overrides(payload)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    owner = guest_id()
    ip = request.remote_addr or ""
    user = _job_account()
    uid = user["id"] if user else None
    if user:
        if not DAILY_QUOTA_DISABLED and store.count_user_jobs_since(user["id"], 86400) >= MAX_JOBS_PER_USER_DAY:
            return jsonify({"error": "daily job limit reached for this account"}), 429
        if not DAILY_QUOTA_DISABLED and ip and store.counts_since("ip", ip, 86400) >= MAX_JOBS_PER_IP_DAY:
            return jsonify({"error": "daily job limit reached for this IP"}), 429
        if store.running_for_user(user["id"]) >= PER_USER_RUNNING:
            return jsonify({"error": "another job is already running for this account"}), 429
    else:
        if not DAILY_QUOTA_DISABLED and store.counts_since("owner", owner, 86400) >= MAX_JOBS_PER_GUEST_DAY:
            return jsonify({"error": "daily job limit reached for this browser"}), 429
        if not DAILY_QUOTA_DISABLED and ip and store.counts_since("ip", ip, 86400) >= MAX_JOBS_PER_IP_DAY:
            return jsonify({"error": "daily job limit reached for this IP"}), 429
        if store.running_for(owner) >= PER_OWNER_RUNNING:
            return jsonify({"error": "another job is already running for this browser"}), 429
    title = payload.get("title") or ("PlantVirusDB job %s" % job_id)
    store.insert_job(job_id, owner, ip, title, payload, user_id=uid)
    os.makedirs(job_dir(job_id), exist_ok=True)
    set_status(job_id, state="queued", message="queued", created=time.time(), owner=owner)
    return jsonify({"job_id": job_id, "status_url": "/tools/vgv/api/jobs/" + job_id,
                    "result_url": "/tools/evolution/?jobID=" + job_id,
                    "visibility": "private", "access": "account" if uid else "this_browser_session"}), 202


def run_dating_job(job_id, payload):
    """Background 'date this alignment' stage."""
    d = job_dir(job_id)
    try:
        aln = os.path.join(d, "aligned.fa")
        nwk = os.path.join(d, "tree.nwk")
        if not (os.path.exists(aln) and os.path.exists(nwk)):
            raise ValueError("alignment/tree missing; run 'align' first")
        set_status(job_id, state="running", message="TreeTime molecular clock")
        store.set_state(job_id, "running", stage="date")
        with pvdb_sso.job_lease("evolution-date", (store.get_job(job_id) or {}).get("owner") or ""):
            summary, _, _ = _do_dating(job_id, d, aln, nwk, payload, "FastTree")
        set_status(job_id, state="done", message="date done",
                   treetime=summary, finished=time.time())
        store.set_state(job_id, "done", stage="date", finished=time.time())
    except Exception as exc:
        set_stage(job_id, "date", "error", message=str(exc))
        set_status(job_id, state="done", message="date failed: %s" % exc,
                   finished=time.time())
        store.set_state(job_id, "done", stage="date", message=str(exc), finished=time.time())


def run_phylogeo_job(job_id, payload):
    """Background 'phylogeography' stage on an existing dating run."""
    d = job_dir(job_id)
    try:
        st = read_status(job_id) or {}
        tt = st.get("treetime") or {}
        if not tt:
            raise ValueError("date outputs missing; run 'date' first")
        store.set_state(job_id, "running", stage="phylogeo")
        with pvdb_sso.job_lease("evolution-phylogeo", (store.get_job(job_id) or {}).get("owner") or ""):
            summary, err = _do_phylogeo(job_id, d, payload, tt)
        if err:
            raise RuntimeError(err)
        set_status(job_id, state="done", message="phylogeo done",
                   phylogeo=summary, finished=time.time())
        store.set_state(job_id, "done", stage="phylogeo", finished=time.time())
    except Exception as exc:
        set_stage(job_id, "phylogeo", "error", message=str(exc))
        set_status(job_id, state="done", message="phylogeo failed: %s" % exc,
                   finished=time.time())
        store.set_state(job_id, "done", stage="phylogeo", message=str(exc), finished=time.time())


def run_annotation_job(job_id):
    """Background 'variant annotation' stage: reference CDS -> gene / codon / amino acid.

    The alignment stage already annotates, so this is for jobs whose reference changed
    or whose table predates the current MUTATION_SCHEMA."""
    try:
        st = read_status(job_id) or {}
        if not st:
            raise ValueError("job not found")
        if not os.path.exists(job_bundle_paths(job_id)["alignment"]):
            raise ValueError("alignment missing; run Align first")
        set_stage(job_id, "annotate", "running", message="variant annotation")
        doc = compute_job_mutation(job_id)
        if not doc:
            raise RuntimeError("annotation produced no table")
        _mark_annotation(job_id, doc)
    except Exception as exc:
        set_stage(job_id, "annotate", "error", message="annotation failed: %s" % exc)


def _job_account():
    """Resolve a live account without requiring an account for guest use."""
    if not hasattr(g, "_job_account"):
        sso = {} if session.get("uid") else (pvdb_sso.current_user(request) or {})
        uid = session.get("uid") or sso.get("uid")
        user = store.get_user(uid) if uid else None
        issued = session.get("auth_ts") if session.get("uid") else sso.get("iat")
        if user and ((user.get("status") or "active") != "active"
                     or float(issued or 0) < float(user.get("revoked_before") or 0)):
            user = None
        g._job_account = user
    return g._job_account


def _can_access_job(job_id, result=None):
    if not job_privacy.JOB_ID.fullmatch(job_id or ""):
        return False
    job = store.get_job(job_id)
    read_only = request.method in ("GET", "HEAD")
    if not job:
        return read_only and job_privacy.archived_example(ROOT, job_id, job_dir(job_id), result)
    user = _job_account() or {}
    return job_privacy.authorized(
        job, uid=user.get("id"), guest=(request.cookies.get(GUEST_COOKIE) or "").strip(),
        administrator=bool(session.get("admin") or user.get("role") == "admin"),
        read_only=read_only)


@app.before_request
def _guard_private_jobs():
    if request.method == "OPTIONS" or not request.path.startswith("/jobs/"):
        return
    job_id = (request.view_args or {}).get("job_id")
    if job_id and not _can_access_job(job_id):
        abort(404)


@app.route("/jobs/<job_id>/date", methods=["POST", "OPTIONS"])
def date_job(job_id):
    if request.method == "OPTIONS":
        return ("", 204)
    if not re.match(r"^vgv_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}$", job_id):
        return jsonify({"error": "bad job id"}), 400
    st = read_status(job_id)
    if not st:
        return jsonify({"error": "job not found"}), 404
    if (st.get("stages") or {}).get("date") == "running":
        return jsonify({"error": "date already running"}), 409
    payload = request.get_json(silent=True) or {}
    payload.setdefault("accessions", st.get("accessions") or [])
    payload.setdefault("ref", st.get("ref") or "")
    payload.setdefault("trait", st.get("trait") or "region")
    if not payload.get("accessions"):
        return jsonify({"error": "accessions required"}), 400
    executor.submit(run_dating_job, job_id, payload)
    return jsonify({"job_id": job_id, "stage": "date"}), 202


@app.route("/jobs/<job_id>/phylogeo", methods=["POST", "OPTIONS"])
def phylogeo_job(job_id):
    if request.method == "OPTIONS":
        return ("", 204)
    if not re.match(r"^vgv_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}$", job_id):
        return jsonify({"error": "bad job id"}), 400
    st = read_status(job_id)
    if not st:
        return jsonify({"error": "job not found"}), 404
    if not st.get("treetime"):
        return jsonify({"error": "run date first"}), 409
    if (st.get("stages") or {}).get("phylogeo") == "running":
        return jsonify({"error": "phylogeo already running"}), 409
    payload = request.get_json(silent=True) or {}
    payload.setdefault("trait", st.get("trait") or "region")
    executor.submit(run_phylogeo_job, job_id, payload)
    return jsonify({"job_id": job_id, "stage": "phylogeo"}), 202


@app.route("/jobs/<job_id>/annotate", methods=["POST", "OPTIONS"])
def annotate_job(job_id):
    """Re-run the variant annotation (reference CDS -> codon / amino acid) of a job."""
    if request.method == "OPTIONS":
        return ("", 204)
    if not re.match(r"^vgv_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}$", job_id):
        return jsonify({"error": "bad job id"}), 400
    st = read_status(job_id)
    if not st:
        return jsonify({"error": "job not found"}), 404
    if (st.get("stages") or {}).get("annotate") == "running":
        return jsonify({"error": "annotation already running"}), 409
    if not os.path.exists(job_bundle_paths(job_id)["alignment"]):
        return jsonify({"error": "alignment missing; run Align first"}), 409
    executor.submit(run_annotation_job, job_id)
    return jsonify({"job_id": job_id, "stage": "annotate"}), 202


@app.route("/jobs/<job_id>")
def job_status(job_id):
    if not re.match(r"^vgv_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}$", job_id):
        return jsonify({"error": "bad job id"}), 400
    st = read_status(job_id)
    if not st:
        return jsonify({"error": "job not found"}), 404
    st["artifacts"] = artifact_flags(job_id)
    st["queue_position"] = store.queue_position(job_id)
    return jsonify(job_privacy.visible_status(st))


def _valid_job_id(job_id):
    return bool(re.match(r"^vgv_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}$", job_id))


def _ensure_alignment(job_id):
    paths = job_bundle_paths(job_id)
    os.makedirs(paths["dir"], exist_ok=True)
    if os.path.exists(paths["alignment"]):
        return paths["alignment"]
    # Legacy jobs: reconstruct from the VGV JSON (which carries aligned seqs).
    vgv_path = os.path.join(OUT, "jobID=" + job_id)
    if os.path.exists(vgv_path):
        try:
            doc = json.load(open(vgv_path, encoding="utf-8"))
            rows = [s for s in doc.get("seqs", [])
                    if s.get("nc") not in ("Consensus", "Conservation", "Diversity")
                    and s.get("seq")]
            if rows:
                with open(paths["alignment"], "w", encoding="utf-8") as fh:
                    for row in rows:
                        seq = str(row.get("seq") or "")
                        fh.write(">%s\n" % row.get("nc"))
                        for i in range(0, len(seq), 70):
                            fh.write(seq[i:i + 70] + "\n")
                return paths["alignment"]
        except Exception as exc:
            print("warning: alignment reconstruction failed:", exc, file=sys.stderr)
    return None


@app.route("/jobs/<job_id>/alignment")
def job_alignment(job_id):
    if not _valid_job_id(job_id):
        return jsonify({"error": "bad job id"}), 400
    path = _ensure_alignment(job_id)
    if not path:
        return jsonify({"error": "alignment not found"}), 404
    text = open(path, encoding="utf-8").read()
    return app.response_class(
        text, mimetype="text/plain",
        headers={"Content-Disposition": 'attachment; filename="%s.aln.fa"' % job_id,
                 "Cache-Control": "no-cache"})


@app.route("/jobs/<job_id>/metadata")
def job_metadata(job_id):
    if not _valid_job_id(job_id):
        return jsonify({"error": "bad job id"}), 400
    try:
        ensure_job_bundle(job_id)
    except Exception as exc:
        return jsonify({"error": "metadata unavailable", "detail": str(exc)}), 500
    path = job_bundle_paths(job_id)["metadata"]
    if not os.path.exists(path):
        return jsonify({"error": "metadata not found"}), 404
    text = open(path, encoding="utf-8").read()
    return app.response_class(
        text, mimetype="text/tab-separated-values",
        headers={"Content-Disposition": 'attachment; filename="%s.metadata.tsv"' % job_id,
                 "Cache-Control": "no-cache"})


@app.route("/jobs/<job_id>/reference")
def job_reference(job_id):
    if not _valid_job_id(job_id):
        return jsonify({"error": "bad job id"}), 400
    try:
        _, ref_doc = ensure_job_bundle(job_id)
    except Exception as exc:
        return jsonify({"error": "reference unavailable", "detail": str(exc)}), 500
    if not ref_doc:
        return jsonify({"error": "reference not found"}), 404
    return jsonify(ref_doc)


@app.route("/jobs/<job_id>/mutation")
def job_mutation(job_id):
    if not _valid_job_id(job_id):
        return jsonify({"error": "bad job id"}), 400
    try:
        doc = _load_or_compute_mutation(job_id)
    except Exception as exc:
        return jsonify({"error": "mutation table failed", "detail": str(exc)}), 500
    if not doc:
        return jsonify({"error": "mutation table unavailable"}), 404
    fmt = (request.args.get("format") or "json").lower()
    if fmt == "csv":
        return app.response_class(
            mutation_table_csv(doc), mimetype="text/csv",
            headers={"Content-Disposition": 'attachment; filename="%s.mutation.csv"' % job_id})
    if fmt == "vcf":
        return app.response_class(
            mutation_table_vcf(doc), mimetype="text/plain",
            headers={"Content-Disposition": 'attachment; filename="%s.mutation.vcf"' % job_id})
    return jsonify(doc)


@app.route("/jobs/<job_id>/windows")
def job_windows(job_id):
    if not _valid_job_id(job_id):
        return jsonify({"error": "bad job id"}), 400
    paths = job_bundle_paths(job_id)
    if not os.path.exists(paths["windows"]):
        try:
            compute_job_windows(job_id)
        except Exception as exc:
            return jsonify({"error": "conserved windows failed", "detail": str(exc)}), 500
    if not os.path.exists(paths["windows"]):
        return jsonify({"error": "conserved windows unavailable"}), 404
    doc = json.load(open(paths["windows"], encoding="utf-8"))
    fmt = (request.args.get("format") or "json").lower()
    if fmt == "csv":
        return app.response_class(
            windows_csv(doc.get("windows") or []), mimetype="text/csv",
            headers={"Content-Disposition": 'attachment; filename="%s.windows.csv"' % job_id})
    return jsonify(doc)


@app.route("/jobs/<job_id>/phylogeo.csv")
def job_phylogeo_csv(job_id):
    if not _valid_job_id(job_id):
        return jsonify({"error": "bad job id"}), 400
    path = os.path.join(OUT, job_id + ".phylogeo.json")
    if not os.path.exists(path):
        return jsonify({"error": "phylogeography not found"}), 404
    try:
        doc = json.load(open(path, encoding="utf-8"))
    except Exception as exc:
        return jsonify({"error": "phylogeography unreadable", "detail": str(exc)}), 500
    return app.response_class(
        phylogeo_csv(doc), mimetype="text/csv",
        headers={"Content-Disposition": 'attachment; filename="%s.phylogeo_events.csv"' % job_id})


@app.route("/jobs/<job_id>/bundle")
def job_bundle(job_id):
    if not _valid_job_id(job_id):
        return jsonify({"error": "bad job id"}), 400
    if not _ensure_alignment(job_id):
        return jsonify({"error": "alignment not found"}), 404
    try:
        data = build_job_bundle_zip(job_id)
    except Exception as exc:
        return jsonify({"error": "bundle failed", "detail": str(exc)}), 500
    return app.response_class(
        data, mimetype="application/zip",
        headers={"Content-Disposition": 'attachment; filename="%s.job.zip"' % job_id})


@app.route("/jobs/<job_id>/cds")
def job_cds(job_id):
    if not _valid_job_id(job_id):
        return jsonify({"error": "bad job id"}), 400
    try:
        _, ref_doc = ensure_job_bundle(job_id)
    except Exception as exc:
        return jsonify({"error": "reference unavailable", "detail": str(exc)}), 500
    if not ref_doc or not ref_doc.get("cds"):
        return jsonify({"error": "reference CDS annotation is unavailable"}), 404
    try:
        index = int(request.args.get("index") or 0)
    except ValueError:
        return jsonify({"error": "bad CDS index"}), 400
    path = _ensure_alignment(job_id)
    if not path:
        return jsonify({"error": "alignment not found"}), 404
    variation = {}
    vpath = os.path.join(OUT, job_id + ".variation.json")
    if os.path.exists(vpath):
        try:
            variation = json.load(open(vpath, encoding="utf-8"))
        except Exception:
            variation = {}
    ref_pos = variation.get("ref_pos")
    if not ref_pos:
        recs = parse_fasta(open(path, encoding="utf-8").read())
        ref_pos = _ref_positions_from_alignment(recs, ref_doc.get("acc"), path)
    try:
        fasta, cds = project_cds_fasta(path, ref_doc, ref_pos, index)
    except Exception as exc:
        return jsonify({"error": "CDS projection failed", "detail": str(exc)}), 400
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", cds.get("product") or "cds")[:60]
    return app.response_class(
        fasta, mimetype="text/plain",
        headers={"Content-Disposition": 'attachment; filename="%s.%s.cds.fa"' % (job_id, safe)})


def _read_tsv_rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def run_vhir_primer_design(job_id, payload):
    """Design consensus PCR primers from a job alignment via VHIRPrimerLab.

    VHIRPrimerLab is an external GPL-3.0 tool installed in its own venv and
    invoked as a subprocess; it checks every primer against every sequence and
    supports degenerate primers / amplicon tiling.
    """
    if not os.path.exists(VHIR_PYTHON):
        raise RuntimeError("VHIRPrimerLab runtime is not installed on this host")
    aln = _ensure_alignment(job_id)
    if not aln:
        raise ValueError("alignment not found")
    names = [name for name, _ in parse_fasta(open(aln, encoding="utf-8").read())]
    try:
        amplicons = int(payload.get("amplicons") or 0)
    except Exception:
        amplicons = 0
    try:
        amplicon_len = int(payload.get("amplicon_len") or 400)
    except Exception:
        amplicon_len = 400
    try:
        min_coverage = float(payload.get("min_coverage") or 95)
    except Exception:
        min_coverage = 95.0
    try:
        max_mismatches = int(payload.get("max_mismatches") if payload.get("max_mismatches") is not None else 2)
    except Exception:
        max_mismatches = 2
    try:
        overlap = int(payload.get("overlap") or 50)
    except Exception:
        overlap = 50
    region = str(payload.get("tile_region") or "").strip()
    if region and not re.match(r"^(?:[A-Za-z0-9_.-]{1,40}:)?\d+-\d+$", region):
        raise ValueError("tile_region must be START-END or NAME:START-END")
    if not region and not (1 <= amplicons <= 100):
        raise ValueError("amplicons must be between 1 and 100")
    if not (100 <= amplicon_len <= 5000):
        raise ValueError("amplicon_len must be between 100 and 5000")
    if not (0 <= min_coverage <= 100):
        raise ValueError("min_coverage must be between 0 and 100")
    if not (0 <= max_mismatches <= 8):
        raise ValueError("max_mismatches must be between 0 and 8")
    if not (0 <= overlap <= 2000):
        raise ValueError("overlap must be between 0 and 2000")

    outdir = tempfile.mkdtemp(prefix="vhir_", dir=job_dir(job_id))
    cmd = [VHIR_PYTHON, "-m", "vhirprimerlab", "--aligned", aln, "-o", outdir,
           "--min-coverage", str(min_coverage), "--amplicon-len", str(amplicon_len),
           "--overlap", str(overlap), "--max-mismatches", str(max_mismatches)]
    if region:
        cmd += ["--tile-region", region]
    else:
        cmd += ["-n", str(amplicons)]
    if not payload.get("allow_degenerate", True):
        cmd.append("--no-degenerate")
    st = read_status(job_id) or {}
    ref_acc = st.get("ref") or ""
    if ref_acc and ref_acc in names:
        cmd += ["--reference-id", ref_acc]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=VHIR_TIMEOUT, cwd=job_dir(job_id))
        primers_path = os.path.join(outdir, "primers.tsv")
        amplicons_path = os.path.join(outdir, "amplicons.tsv")
        bed_path = os.path.join(outdir, "scheme.bed")
        report_path = os.path.join(outdir, "report.txt")
        if proc.returncode not in (0, 2) or not os.path.exists(amplicons_path):
            detail = (proc.stderr or proc.stdout or "VHIRPrimerLab failed")[-1500:]
            raise RuntimeError(detail)
        primers = _read_tsv_rows(primers_path) if os.path.exists(primers_path) else []
        amps = _read_tsv_rows(amplicons_path)
        bed = open(bed_path, encoding="utf-8").read() if os.path.exists(bed_path) else ""
        report = open(report_path, encoding="utf-8").read() if os.path.exists(report_path) else ""
        coverages = []
        for row in amps:
            try:
                coverages.append(float(row.get("coverage_pct") or 0))
            except Exception:
                pass
        result = {
            "job_id": job_id,
            "ok": proc.returncode == 0,
            "below_threshold": proc.returncode == 2,
            "params": {
                "amplicons": amplicons if not region else None,
                "tile_region": region or None,
                "amplicon_len": amplicon_len,
                "overlap": overlap,
                "min_coverage": min_coverage,
                "max_mismatches": max_mismatches,
                "allow_degenerate": bool(payload.get("allow_degenerate", True)),
                "reference_id": ref_acc if ref_acc in names else None,
            },
            "n_primers": len(primers),
            "n_amplicons": len(amps),
            "min_coverage": min(coverages) if coverages else None,
            "amplicons": amps,
            "primers": primers,
            "scheme_bed": bed,
            "report_tail": report[-4000:],
            "generated": time.time(),
        }
        os.makedirs(OUT, exist_ok=True)
        for src, suffix in ((primers_path, ".primers.tsv"), (amplicons_path, ".amplicons.tsv"),
                            (bed_path, ".scheme.bed"), (report_path, ".primer_report.txt")):
            if os.path.exists(src):
                shutil.copyfile(src, os.path.join(OUT, job_id + suffix))
        tmp = os.path.join(OUT, job_id + ".primers.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False)
        os.replace(tmp, os.path.join(OUT, job_id + ".primers.json"))
        return result
    finally:
        shutil.rmtree(outdir, ignore_errors=True)


@app.route("/jobs/<job_id>/primers", methods=["GET", "POST", "OPTIONS"])
def job_primers(job_id):
    if request.method == "OPTIONS":
        return ("", 204)
    if not _valid_job_id(job_id):
        return jsonify({"error": "bad job id"}), 400
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        try:
            result = run_vhir_primer_design(job_id, payload)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except subprocess.TimeoutExpired:
            return jsonify({"error": "VHIRPrimerLab timed out"}), 504
        except Exception as exc:
            return jsonify({"error": "primer design failed", "detail": str(exc)}), 500
        return jsonify(result)
    path = os.path.join(OUT, job_id + ".primers.json")
    fmt = (request.args.get("format") or "json").lower()
    if fmt == "tsv":
        f = os.path.join(OUT, job_id + ".primers.tsv")
        if not os.path.exists(f):
            return jsonify({"error": "primers not found; run design first"}), 404
        return app.response_class(open(f, encoding="utf-8").read(), mimetype="text/tab-separated-values",
                                  headers={"Content-Disposition": 'attachment; filename="%s.primers.tsv"' % job_id})
    if fmt == "amplicons":
        f = os.path.join(OUT, job_id + ".amplicons.tsv")
        if not os.path.exists(f):
            return jsonify({"error": "amplicons not found; run design first"}), 404
        return app.response_class(open(f, encoding="utf-8").read(), mimetype="text/tab-separated-values",
                                  headers={"Content-Disposition": 'attachment; filename="%s.amplicons.tsv"' % job_id})
    if fmt == "bed":
        f = os.path.join(OUT, job_id + ".scheme.bed")
        if not os.path.exists(f):
            return jsonify({"error": "BED not found; run design first"}), 404
        return app.response_class(open(f, encoding="utf-8").read(), mimetype="text/plain",
                                  headers={"Content-Disposition": 'attachment; filename="%s.scheme.bed"' % job_id})
    if not os.path.exists(path):
        return jsonify({"error": "primer design not found; POST to run it"}), 404
    return jsonify(json.load(open(path, encoding="utf-8")))


@app.route("/evolution/json/mul/<path:name>")
def evolution_result_file(name):
    """Apply the same read policy to files as to status and result views."""
    if ".." in name.split("/") or name.startswith("/"):
        abort(404)
    ids = set(job_privacy.JOB_ID.findall(name))
    if len(ids) != 1:
        abort(404)
    job_id = ids.pop()
    path = os.path.join(OUT, name)
    if not _can_access_job(job_id, result=path):
        abort(404)
    if not os.path.exists(path) and job_id:
        path = os.path.join(job_dir(job_id), "unpublished", os.path.basename(name))
    if not os.path.exists(path) or not os.path.isfile(path):
        abort(404)
    return send_file(path, conditional=True, max_age=0)


def _ref_meta_for(acc):
    meta = REF_META.get(acc) or META.get(acc) or {}
    return {
        "species": (meta.get("species") or "").strip(),
        "family": (meta.get("family") or "").strip(),
        "genus": (meta.get("genus") or "").strip(),
        "segment": (meta.get("segment") or "").strip(),
        "molecule": (meta.get("molecule") or "").strip(),
        "complete": (meta.get("complete") or "").strip(),
        "length": (meta.get("length") or "").strip(),
    }


def _sdt_pair_identity(a, b):
    """SDT identity: ignore double-gap columns; one-sided gap is a mismatch."""
    n = min(len(a), len(b))
    match = mismatch = 0
    for i in range(n):
        x, y = a[i], b[i]
        if x == "-" and y == "-":
            continue
        if x == y:
            match += 1
        else:
            mismatch += 1
    return match / (match + mismatch) if (match + mismatch) else 0.0


def _align_pair_sdt(query, ref):
    """Pairwise MAFFT alignment followed by the SDT identity formula."""
    os.makedirs(CACHE, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="demarc_", dir=CACHE)
    try:
        fa = os.path.join(tmpdir, "pair.fa")
        with open(fa, "w", encoding="utf-8") as fh:
            fh.write(">query\n" + query + "\n>ref\n" + ref + "\n")
        proc = subprocess.run([MAFFT, "--quiet", "--auto", "--thread", "1", fa],
                              capture_output=True, text=True, timeout=90)
        if proc.returncode != 0 or ">" not in (proc.stdout or ""):
            return None
        recs = parse_fasta(proc.stdout)
        if len(recs) < 2:
            return None
        return _sdt_pair_identity(recs[0][1], recs[1][1])
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _blast_demarcation(query, max_targets=200):
    if not (os.path.exists(BLASTN) and os.path.exists(BLAST_DB + ".nin")):
        raise RuntimeError("BLAST reference database is not installed")
    os.makedirs(CACHE, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="demarc_q_", dir=CACHE)
    try:
        qfa = os.path.join(tmpdir, "query.fa")
        with open(qfa, "w", encoding="utf-8") as fh:
            fh.write(">query\n" + query + "\n")
        cmd = [BLASTN, "-task", "blastn", "-db", BLAST_DB, "-query", qfa,
               "-dust", "no", "-evalue", "1e-5", "-max_target_seqs", str(max_targets),
               "-num_threads", "2", "-outfmt",
               "6 qseqid sseqid pident length mismatch gapopen qstart qend sstart send evalue bitscore qcovs"]
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=DEMARCATION_TIMEOUT)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "BLAST failed")[-1000:])
        rows = []
        for line in (proc.stdout or "").splitlines():
            parts = line.split("\t")
            if len(parts) < 13:
                continue
            try:
                rows.append({
                    "qseqid": parts[0], "sseqid": parts[1], "pident": float(parts[2]),
                    "length": int(parts[3]), "mismatch": int(parts[4]),
                    "gapopen": int(parts[5]), "qstart": int(parts[6]), "qend": int(parts[7]),
                    "sstart": int(parts[8]), "send": int(parts[9]),
                    "evalue": float(parts[10]), "bitscore": float(parts[11]),
                    "qcovs": float(parts[12]),
                })
            except ValueError:
                continue
        return rows
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def compute_demarcation(fasta_text, threshold=80.0, min_coverage=70.0,
                        genus="", family="", segment="", max_species=12):
    """Candidate retrieval (BLAST) + SDT identity for new-virus triage.

    This is a triage report, not an ICTV decision: species thresholds are
    genus/region-specific and must be supplied by the user or a curated table.
    """
    queries = parse_fasta(fasta_text)
    if not queries:
        raise ValueError("no FASTA records found")
    if len(queries) > 5:
        raise ValueError("at most 5 query sequences per request")
    threshold = max(0.0, min(100.0, float(threshold)))
    min_coverage = max(0.0, min(100.0, float(min_coverage)))
    genus_f = (genus or "").strip().casefold()
    family_f = (family or "").strip().casefold()
    segment_f = (segment or "").strip().casefold()
    out = []
    for qname, qseq in queries:
        qseq = qseq.upper().replace("U", "T")
        if len(qseq) > MAX_LEN:
            raise ValueError("query %s is longer than %d bp" % (qname, MAX_LEN))
        if len(qseq) < 30:
            raise ValueError("query %s is shorter than 30 bp" % qname)
        hits = _blast_demarcation(qseq)
        candidates = {}
        for hit in hits:
            meta = _ref_meta_for(hit["sseqid"])
            if genus_f and genus_f not in meta["genus"].casefold():
                continue
            if family_f and family_f not in meta["family"].casefold():
                continue
            if segment_f and segment_f not in meta["segment"].casefold():
                continue
            species = meta["species"] or hit["sseqid"]
            key = (species, meta["segment"])
            old = candidates.get(key)
            complete_rank = 1 if "complete" in meta["complete"].casefold() else 0
            old_rank = old.get("complete_rank", 0) if old else -1
            if old is None or (complete_rank, hit["pident"], hit["bitscore"]) > (old_rank, old["blast_pident"], old["bitscore"]):
                candidates[key] = {
                    "species": species,
                    "genus": meta["genus"],
                    "family": meta["family"],
                    "segment": meta["segment"],
                    "ref_acc": hit["sseqid"],
                    "ref_complete": meta["complete"],
                    "complete_rank": complete_rank,
                    "ref_length": meta["length"],
                    "blast_pident": hit["pident"],
                    "bitscore": hit["bitscore"],
                    "evalue": hit["evalue"],
                    "aligned_len": hit["length"],
                    "qcovs": hit["qcovs"],
                    "qstart": hit["qstart"],
                    "qend": hit["qend"],
                    "sstart": hit["sstart"],
                    "send": hit["send"],
                }
        top = sorted(candidates.values(),
                     key=lambda x: (x["blast_pident"], x["bitscore"]), reverse=True)[:max_species]
        full_ref_cache = {}
        for row in top:
            ref_seq = full_ref_cache.get(row["ref_acc"])
            if ref_seq is None:
                ref_seq = REF_INDEX.get(row["ref_acc"]) or _accession_sequence(row["ref_acc"])
                full_ref_cache[row["ref_acc"]] = ref_seq
            sdt = None
            if ref_seq:
                start = max(0, min(row["sstart"], row["send"]) - 1)
                end = min(len(ref_seq), max(row["sstart"], row["send"]))
                region = ref_seq[start:end].upper().replace("U", "T")
                qstart = max(0, min(row.get("qstart", 1), row.get("qend", len(qseq))) - 1)
                qend = min(len(qseq), max(row.get("qstart", 1), row.get("qend", len(qseq))))
                qregion = qseq[qstart:qend]
                try:
                    sdt = _align_pair_sdt(qregion, region)
                except Exception:
                    sdt = None
            identity = sdt if sdt is not None else row["blast_pident"] / 100.0
            coverage = row["qcovs"] / 100.0
            row["identity_pct"] = round(identity * 100, 2)
            row["coverage_pct"] = round(coverage * 100, 2)
            row["sdt_identity_pct"] = round(sdt * 100, 2) if sdt is not None else None
            row["call"] = "same_species" if (coverage * 100 >= min_coverage and identity * 100 >= threshold) else (
                "inconclusive" if coverage * 100 < min_coverage else (
                    "borderline" if abs(identity * 100 - threshold) <= 2 else "candidate_new_species"))
        top.sort(key=lambda x: x["identity_pct"], reverse=True)
        best = top[0] if top else None
        call = best["call"] if best else "no_close_match"
        warnings = [
            "Exploratory triage, not an ICTV species decision. Species thresholds are genus/region-specific; supply the current criterion for your genus.",
            "Identity is SDT-style pairwise identity after MAFFT; BLAST pident/qcovs are used for candidate retrieval and coverage.",
            "Recombination, mixed infections, partial sequences and genome organization are not resolved by identity alone.",
        ]
        if best and best["coverage_pct"] < min_coverage:
            warnings.append("Best hit covers only %.1f%% of the query (minimum %.1f%%)." %
                            (best["coverage_pct"], min_coverage))
        if best and "complete" not in (best.get("ref_complete") or "").casefold():
            warnings.append("Best-hit reference is not marked complete (%s); identity may be over a partial reference." %
                            (best.get("ref_complete") or "unknown"))
        segs = {r.get("segment") for r in top if r.get("segment")}
        if not segment_f and len(segs) > 1:
            warnings.append("Top hits span multiple segments (%s); select the correct segment/gene before deciding." %
                            ", ".join(sorted(segs)))
        labels = {
            "same_species": "Likely same species as the best hit",
            "candidate_new_species": "Candidate new species within the best-hit genus",
            "borderline": "Borderline: identity is close to the supplied threshold",
            "inconclusive": "Inconclusive: query/coverage too low for a robust call",
            "no_close_match": "No close reference hit; possible new genus/family (verify phylogeny and genome organization)",
        }
        out.append({
            "query_id": qname,
            "query_len": len(qseq),
            "threshold_pct": threshold,
            "min_coverage_pct": min_coverage,
            "filters": {"genus": genus or "", "family": family or "", "segment": segment or ""},
            "call": call,
            "call_label": labels.get(call, call),
            "best": best,
            "top": top,
            "warnings": warnings,
            "reference_panel": {"n_refs": len(REF_META), "blast_db": BLAST_DB},
            "generated": time.time(),
        })
    return out


def _demarcation_allowed(ip):
    now = time.time()
    with demarcation_rate_lock:
        hits = [t for t in demarcation_rate.get(ip, []) if now - t < 60]
        if len(hits) >= 6:
            demarcation_rate[ip] = hits
            return False
        hits.append(now)
        demarcation_rate[ip] = hits
    return True


@app.route("/demarcation", methods=["POST", "OPTIONS"])
def demarcation():
    if request.method == "OPTIONS":
        return ("", 204)
    if not _demarcation_allowed(request.remote_addr or ""):
        return jsonify({"error": "too many demarcation requests; wait a minute"}), 429
    if not demarcation_sem.acquire(blocking=False):
        return jsonify({"error": "demarcation workers are busy; retry shortly"}), 429
    try:
        return _demarcation_impl()
    finally:
        demarcation_sem.release()


def _demarcation_impl():
    payload = request.get_json(silent=True) or {}
    fasta = str(payload.get("fasta") or "").strip()
    if not fasta:
        return jsonify({"error": "fasta is required"}), 400
    if len(fasta) > 2 * 1024 * 1024:
        return jsonify({"error": "FASTA is larger than 2 MB"}), 400
    try:
        threshold = float(payload.get("threshold") if payload.get("threshold") is not None else 80)
        min_coverage = float(payload.get("min_coverage") if payload.get("min_coverage") is not None else 70)
        max_species = int(payload.get("max_species") if payload.get("max_species") is not None else 12)
        if not (0 <= threshold <= 100 and 0 <= min_coverage <= 100):
            raise ValueError("threshold and min_coverage must be between 0 and 100")
        max_species = max(3, min(20, max_species))
        results = compute_demarcation(
            fasta, threshold=threshold, min_coverage=min_coverage,
            genus=str(payload.get("genus") or ""), family=str(payload.get("family") or ""),
            segment=str(payload.get("segment") or ""), max_species=max_species)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except subprocess.TimeoutExpired:
        return jsonify({"error": "demarcation timed out"}), 504
    except RuntimeError as exc:
        return jsonify({"error": "demarcation unavailable", "detail": str(exc)}), 503
    except Exception as exc:
        return jsonify({"error": "demarcation failed", "detail": str(exc)}), 500
    return jsonify({"ok": True, "queries": results})


@app.route("/jobs")
def job_list():
    out = []
    uid = (_job_account() or {}).get("id")
    owner = (request.cookies.get(GUEST_COOKIE) or "").strip()
    if uid:
        jobs = store.list_user_jobs(uid, limit=20)
    elif job_privacy.GUEST.fullmatch(owner):
        jobs = store.list_jobs(limit=200, owner=owner)
    else:
        jobs = []
    for j in jobs:
        # Do not expose account-owned rows after logout on a shared browser.
        if j.get("user_id") and j["user_id"] != uid:
            continue
        st = job_privacy.visible_status(read_status(j["id"]) or {})
        st.setdefault("title", j.get("title"))
        st["id"] = j["id"]
        st["state"] = j.get("state", st.get("state"))
        out.append(st)
        if len(out) == 20:
            break
    return jsonify(out[:20])


def cleanup():
    """Delete finished DB jobs older than TTL and legacy work dirs."""
    cutoff = time.time() - JOB_TTL_DAYS * 86400
    try:
        for job in store.list_jobs(limit=100000):
            if job.get("state") in ("running", "queued"):
                continue
            if (job.get("created") or 0) >= cutoff:
                continue
            job_id = job["id"]
            for path in glob.glob(os.path.join(OUT, job_id + "*")):
                try:
                    os.remove(path)
                except OSError:
                    pass
            p = os.path.join(OUT, "jobID=" + job_id)
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
            shutil.rmtree(job_dir(job_id), ignore_errors=True)
            store.delete_job(job_id)
    except Exception as exc:
        print("cleanup: DB jobs failed:", exc, file=sys.stderr)
    if os.path.isdir(LEGACY_WORK):
        for name in os.listdir(LEGACY_WORK):
            d = os.path.join(LEGACY_WORK, name)
            if not os.path.isdir(d) or name in ("reference_cache", "annotation_cache"):
                continue
            try:
                if os.path.getmtime(d) < cutoff:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass


try:
    import admin as admin_module
    app.register_blueprint(admin_module.make_admin_blueprint({
        "job_dir": job_dir, "dir_bytes": dir_bytes, "cleanup": cleanup,
        "store": store, "out_dir": OUT, "evo_root": EVO_ROOT,
        "admin_password": ADMIN_PASSWORD, "admin_emails": ADMIN_EMAILS,
    }))
except Exception as _exc:
    print("warning: admin blueprint not registered:", _exc, file=sys.stderr)

try:
    import account as account_module
    app.register_blueprint(account_module.make_account_blueprint({
        "store": store, "guest_owner": guest_id, "job_dir": job_dir,
        "out_dir": OUT, "max_jobs_per_user_day": MAX_JOBS_PER_USER_DAY,
        "admin_emails": ADMIN_EMAILS, "admin_token": PVDB_ADMIN_TOKEN,
        "admin_password": ADMIN_PASSWORD,
    }))
except Exception as _exc:
    print("warning: account blueprint not registered:", _exc, file=sys.stderr)

try:
    import submissions as submissions_module
    app.register_blueprint(submissions_module.make_submissions_blueprint({
        "store": store, "guest_owner": guest_id,
    }))
except Exception as _exc:
    print("warning: submissions blueprint not registered:", _exc, file=sys.stderr)

try:
    import task_center as task_center_module
    app.register_blueprint(task_center_module.make_task_center_blueprint({}))
except Exception as _exc:
    print("warning: task center blueprint not registered:", _exc, file=sys.stderr)

try:
    import phylo_api as phylo_api_module
    phylo_api_module.register_phylo_blueprint(app, {
        "job_dir": job_dir, "set_stage": set_stage, "read_status": read_status,
        "EVO_ROOT": EVO_ROOT, "ROOT": ROOT, "OUT": OUT,
    })
except Exception as _exc:
    print("warning: phylo api blueprint not registered:", _exc, file=sys.stderr)


def worker_loop():
    # Never claim a queued job before META / REF_INDEX / INDEX are loaded.
    _DATA_READY.wait(180)
    while True:
        try:
            job = store.claim_next(PER_OWNER_RUNNING, GLOBAL_RUNNING, PER_USER_RUNNING)
        except Exception as exc:
            print("worker: claim failed:", exc, file=sys.stderr)
            time.sleep(3)
            continue
        if not job:
            time.sleep(1)
            continue
        job_id = job["id"]
        try:
            if store.cancel_requested(job_id):
                store.set_state(job_id, "cancelled", finished=time.time())
                continue
            payload = json.loads(job.get("payload") or "{}")
            with pvdb_sso.job_lease("evolution", job.get("owner") or ""):
                run_job(job_id, payload)
            st = read_status(job_id) or {}
            state = st.get("state") or "done"
            store.set_state(job_id, state, stage=st.get("stage") or "done",
                            message=st.get("message"), finished=time.time(),
                            disk_bytes=dir_bytes(job_dir(job_id)))
        except Exception as exc:
            print("worker: job %s failed: %s" % (job_id, exc), file=sys.stderr)
            store.set_state(job_id, "error", stage="error", message=str(exc),
                            finished=time.time())


def start_workers(n=2):
    if os.environ.get("VGV_NO_WORKER") == "1":
        return
    for _ in range(n):
        threading.Thread(target=worker_loop, daemon=True).start()


def serve():
    """Serve on systemd's inherited socket when available.

    With vgv-jobs.socket, the listening socket survives service restarts, so
    nginx keeps its connection queued while the new process imports/warms up
    instead of getting "connection refused" (502).  Without socket
    activation this falls back to a normal bind.
    """
    listen_fds = int(os.environ.get("LISTEN_FDS") or 0)
    listen_pid = (os.environ.get("LISTEN_PID") or "").strip()
    if listen_fds >= 1 and (not listen_pid or listen_pid == str(os.getpid())):
        try:
            from werkzeug.serving import make_server
            server = make_server("127.0.0.1", PORT, app, threaded=True, fd=3)
            print("serving on systemd socket fd=3", file=sys.stderr)
            server.serve_forever()
            return
        except Exception as exc:
            print("warning: socket activation failed (%s); binding %s" % (exc, PORT),
                  file=sys.stderr)
    app.run(host="127.0.0.1", port=PORT, threaded=True, load_dotenv=False)


if __name__ == "__main__":
    for d in (JOBS_ROOT, OUT, CACHE, os.path.dirname(DB_PATH)):
        os.makedirs(d, exist_ok=True)
    store.stale_running()
    cleanup()
    start_workers(2)
    serve()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""src/db_builder/orf_annotation -- plant-virus ORF prediction & protein annotation browser.

Flask front end for the module's two engines:

    orf_finder.py      six-frame ORF prediction (pure stdlib, runs offline)
    annotate_engine.py DIAMOND + HMMER evidence merge (build server only)

What a browser submit can and cannot do is stated on every page:

    OFFLINE (this app)      ORF prediction for every input, plus "local
                            annotation" = BLASTP search of the predicted
                            proteins against `static_data/orfann_lite_ref.faa`,
                            a 15,000-protein subsample of our own 29,053 CDS
                            (built by build_lite_ref.py).  GenBank input is
                            parsed directly and its CDS are shown as
                            reference-annotated, with no re-prediction.
    SERVER (run_pipeline.sh) DIAMOND --very-sensitive against the 715k
                            representative viral reference set and hmmscan
                            against Pfam / VOG+VFAM / RVDB families.

Pages
-----
    /                    upload / submit + job list + demo entry point
    /genome/<key>        OGDRAW-style linear genome map + sortable ORF table
    /orf/<orf_id>        one ORF: sequence, coords, evidence, domain bars
    /demo3               preloaded real end-to-end run (tests/demo3/run2)
    /bench               validation/BENCHMARKS.md rendered with headline numbers
    /healthz             liveness probe
    /api/*               JSON for every view (see NOTES_C.md)

Run:
    python -I src/db_builder/orf_annotation/app.py          # http://127.0.0.1:8160/
Environment:
    ORFANN_PORT     (default 8160)
    ORFANN_HOST     (default 127.0.0.1)
    ORFANN_PREFIX   (optional mount prefix; nginx may send X-Forwarded-Prefix)
    ORFANN_DEMO_DIR (optional demo run directory; default tests/demo3/run2)
    ORFANN_BLASTDB_DIR (where the BLAST db may be built; see lite_annotate.py)
    PROTEIN_ANN_BASE (base URL of the src/db_builder/protein_annotation app, for cross-links)
"""
from __future__ import annotations

import csv  # noqa: F401  (kept for future tabular exports)
import glob
import hashlib
import secrets
import html
import importlib.util
import io
import json
import math
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
import zipfile
from collections import Counter, OrderedDict, defaultdict
from urllib.parse import quote, urlencode

from flask import (Flask, abort, jsonify, redirect, render_template, request,
                   send_file, url_for, g)
from markupsafe import Markup

sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso
try:
    import pvdb_jobs
except Exception:  # pragma: no cover
    pvdb_jobs = None

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(MODULE_DIR)))
if MODULE_DIR not in sys.path:
    # `python -I` does not prepend the script directory; the engines live here
    sys.path.insert(0, MODULE_DIR)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import lite_annotate  # noqa: E402  (needs MODULE_DIR on sys.path)
import full_annotate  # noqa: E402  (mode=full：全量参考 + pipeline 判定口径)
import orf_finder     # noqa: E402
import cds_to_tbl     # noqa: E402  (NCBI 5-column .tbl/.fsa writer, CLI + main(argv))
import ncbi_product_check  # noqa: E402  (product-name screen for the export zip)

# plant 模式：PVDB 植物病毒专属库（序列层 + 参考切点投影 + 酶切模型）。
# 缺文件/缺后端时不阻断 import，run_job 回落到 fast 并在 notes 里说明原因。
try:
    import pvdb_annotate  # noqa: E402
except Exception as _pvdb_exc:  # pragma: no cover - 部署缺库时降级
    pvdb_annotate = None
    _PVDB_IMPORT_ERROR = "%s: %s" % (type(_pvdb_exc).__name__, _pvdb_exc)
else:
    _PVDB_IMPORT_ERROR = ""

# segment_orfs: 融合蛋白成分分解 + 起点纠正。按显式路径加载（与
# annotate_engine 的 build_canonical 同款），这样 `python -I` 和 gunicorn
# 两种启动方式都能加载到。
try:
    _seg_spec = importlib.util.spec_from_file_location(
        "segment_orfs_mod", os.path.join(MODULE_DIR, "segment_orfs.py"))
    segment_orfs = importlib.util.module_from_spec(_seg_spec)
    _seg_spec.loader.exec_module(segment_orfs)
except Exception:  # pragma: no cover
    segment_orfs = None

# ── paths ───────────────────────────────────────────────────────────────────
DEMO_BASE = os.path.join(MODULE_DIR, "tests", "demo3")
JOBS_DIR = os.environ.get("ORFANN_JOBS") or os.path.join(MODULE_DIR, "jobs")
STATIC_DATA = os.path.join(MODULE_DIR, "static_data")
VALIDATION_DIR = os.path.join(MODULE_DIR, "validation")
BENCH_MD = os.path.join(VALIDATION_DIR, "BENCHMARKS.md")

# ── Platform SSO: ownership + daily submit quota (accounts only) ────────────
SSO_QUOTA_DB = os.path.join(JOBS_DIR, "_sso.sqlite")
SSO_DAILY_JOBS = int(os.environ.get("PVDB_ORFANN_DAILY_JOBS", "30"))
ORF_JOB_SEM = threading.Semaphore(1)


def _sso_owner():
    return getattr(g, "pvdb_owner", "") or ""


def _sso_uid():
    user = getattr(g, "pvdb_user", None)
    return user.get("uid") if user else ""


def _can_read_set(s):
    """Job datasets are private; demo/reference datasets stay public."""
    if s is None or getattr(s, "origin", "") != "job":
        return True
    meta = (getattr(s, "extra", None) or {}).get("meta") or {}
    return pvdb_sso.can_access_job(
        request, meta.get("owner") or "", meta.get("user_id") or "")


def _owner_component(owner):
    try:
        return pvdb_sso.owner_dir_name(owner)
    except Exception:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", (owner or "").strip())
        return safe or "_anonymous"


def _job_dir(job_id, owner=""):
    """Per-user layout: JOBS_DIR/<owner>/<job_id>."""
    if owner:
        return os.path.join(JOBS_DIR, _owner_component(owner), job_id)
    return os.path.join(JOBS_DIR, job_id)


def _resolve_job_dir(job_id):
    """Resolve new nested jobs first, then the legacy flat layout."""
    if not job_id:
        return os.path.join(JOBS_DIR, str(job_id or ""))
    legacy = os.path.join(JOBS_DIR, job_id)
    if os.path.isfile(os.path.join(legacy, "meta.json")):
        return legacy
    if os.path.isdir(JOBS_DIR):
        for name in os.listdir(JOBS_DIR):
            nested = os.path.join(JOBS_DIR, name, job_id)
            if os.path.isfile(os.path.join(nested, "meta.json")):
                return nested
    return legacy


def _quota_gate(json_mode=False):
    user = getattr(g, "pvdb_user", None)
    if not user:
        return None
    ok, used = pvdb_sso.quota_consume(SSO_QUOTA_DB, "orfann",
                                      user["uid"], SSO_DAILY_JOBS)
    if ok:
        return None
    msg = "Daily job limit reached for this account (%d/day)." % SSO_DAILY_JOBS
    if json_mode:
        return jsonify({"error": msg, "used": used, "limit": SSO_DAILY_JOBS}), 429
    return msg, 429

#: plant 模式的数据目录（精简 PVDB：seq/ + meta/ + pvdb_blast.*）。
#: 可用 ORFANN_PVDB_DIR 指到别处，默认放在本模块 static_data/pvdb。
PVDB_DIR = os.environ.get("ORFANN_PVDB_DIR") or os.path.join(STATIC_DATA, "pvdb")
PVDB_PROFILE_DEFAULT = "balanced"
#: MOTIF 酶切阈值按科：未列出的科用全局 2.0，Potyviridae 用 4.0。
FAMILY_CLEAVE_THR = {"Potyviridae": 4.0}
_PVDB_COUNT = {"key": None, "n": 0}

MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_GENOMES = 25
MAX_GENOME_LEN = 400_000
MAX_JOBS_KEPT = 60
#: 任务存活期：默认 3 天后删除 job 目录（统一保留策略；可用环境变量覆盖）。
#: job id 本身就是随机口令，知道它就能在任意 IP 打开；过期即失效。
JOB_TTL_SEC = int(os.environ.get("ORFANN_JOB_TTL_SEC", str(3 * 86400)))
_SWEEP = {"ts": 0.0}
#: 后台清理线程的间隔（秒）。惰性扫描只在有请求时触发，没人访问就永远不删；
#: 这台机器内存有限，必须由线程保证 TTL 到期即删。
SWEEP_INTERVAL_SEC = 60

# ── data contract (must match annotate_engine.py / Agent E additions) ───────
# Column order as produced by annotate_engine.merge(); E promised no renames and
# may add `is_gene_call`.  Everything here is optional at read time.
ORF_COLS = [
    "orf_id", "genome", "strand", "start", "end", "length", "verbatim",
    "canonical_function", "function_source", "function_confidence", "domains",
    "diamond_ref", "diamond_pid", "diamond_eval", "tier", "diamond_desc",
    "naming_ref",
]
# from orfs.tsv (orf_finder output), joined in when present
ORF_EXTRA_COLS = ["frame", "nt_len", "aa_len", "start_codon", "stop_codon",
                  "complete"]

TIER_NONE_VALUES = {"", "none", "none_", "e0_unannotated", "unannotated", "na",
                    "n/a", "-"}

# function class -> (label, colour).  Colours follow the OGDRAW/Sequin palette
# so the map is readable in print as well as on screen.
FUNCTION_CLASSES = [
    ("polyprotein", r"polyprotein", "#6a3d9a"),
    ("CP", r"coat protein|capsid|nucleocapsid|pre-?coat", "#1f78b4"),
    ("MP", r"movement protein|\bMP\b|triple gene block", "#33a02c"),
    ("Rep", r"replic|\bRep\b|polymerase|helicase|RdRp|RNA-directed", "#e31a1c"),
    ("NS", r"transmission|enhancer|silencing|protease|inclusion|^P1|^P3|"
           r"^P6|\bTGB\b|phosphoprotein|matrix|glycoprotein|nuclear shuttle|"
           r"transactivator|TrAP|betaC1|C4 protein|AC[45]|V1 protein|"
           r"DNA-binding", "#ff7f00"),
]
CLASS_COLOR_UNKNOWN = "#bdbdbd"
CLASS_ORDER = ["polyprotein", "CP", "MP", "Rep", "NS", "unknown"]


def function_class(text):
    """Coarse display class for an ORF (map colour + filter)."""
    t = (text or "").strip().lower()
    if not t:
        return "unknown"
    for name, pat, _color in FUNCTION_CLASSES:
        if re.search(pat, t, re.I):
            return name
    return "unknown"


# 每层证据的展示色与可读名（基因组图色块 + 图例 + 表格）
EV_ORDER = ("seq", "hmm", "cdd", "bfvd")
EV_COLORS = {"seq": "#2b6cb8", "hmm": "#7a3ff2", "cdd": "#0f9d58",
             "bfvd": "#e8710a", "verbatim": "#2c6e49"}
EV_LABELS = {"seq": "同源比对 seq", "hmm": "HMM 结构域", "cdd": "CDD 结构域",
             "bfvd": "蛋白结构 BFVD", "verbatim": "GenBank 参考注释",
             "none": "无证据"}
#: 参考库视图里 E0 的含义是“这条参考蛋白没有功能名”，不是“没有证据分层”。
REF_LABELS = dict(EV_LABELS, none="无功能注释")
ALLOWED_LAYERS = EV_ORDER


def _parse_layers(value):
    """Normalise evidence-layer selections from form/JSON input.

    Accepts a comma-separated string, a list/tuple/set of strings, or None.
    Names are stripped and lower-cased, unknown or non-string entries are
    ignored, and an empty result falls back to ["seq"].
    """
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        items = []
    layers = []
    for item in items:
        if not isinstance(item, str):
            continue
        for part in item.split(","):
            name = part.strip().lower()
            if name in ALLOWED_LAYERS and name not in layers:
                layers.append(name)
    return layers or ["seq"]


def evidence_key(row):
    """该 ORF 的主证据层：seq > hmm > cdd > bfvd > GenBank 注释 > 无。"""
    for k in EV_ORDER:
        if row.get(k + "_hit"):
            return k
    # 参考库 / GenBank 输入：tier=verbatim_named 表示名字来自 GenBank CDS，
    # 不是“无证据”；单列一色，避免全图灰色。
    if str(row.get("tier") or "").startswith("verbatim"):
        return "verbatim"
    return "none"


def reference_evidence_key(row):
    """参考库行没有 *_hit 字段，用 tier 反推主证据层。

    参考库由离线构建产出，证据层级记在 tier 字符串里；直接用 evidence_key()
    会全部落到 none，整张基因组图变成灰色“无证据”。
    """
    for k in EV_ORDER:
        if row.get(k + "_hit"):
            return k
    t = str(row.get("tier") or "")
    if t.startswith("E6_bfvd"):
        return "bfvd"
    if t.startswith("E6_domain_cdd"):
        return "cdd"
    if t.startswith("E6"):
        return "hmm"
    if t.startswith(("E4", "E3", "E5", "E1", "E2")):
        return "seq"
    if t.startswith("verbatim"):
        return "verbatim"
    return "none"


def ev_color(row):
    return EV_COLORS.get(evidence_key(row), "#bdbdbd")


def ref_ev_color(row):
    return EV_COLORS.get(reference_evidence_key(row), "#bdbdbd")


def class_color(cls):
    for name, _pat, color in FUNCTION_CLASSES:
        if name == cls:
            return color
    return CLASS_COLOR_UNKNOWN


# ── tolerant TSV reading ────────────────────────────────────────────────────
def read_tsv_rows(path, required=()):
    """Read a TSV into (header, list-of-dicts). Missing file -> ([], [])."""
    if not path or not os.path.isfile(path):
        return [], []
    rows = []
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        for line in fh:
            line = line.rstrip("\r\n")
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) < len(header):
                parts += [""] * (len(header) - len(parts))
            rows.append(dict(zip(header, parts)))
    return header, rows


def read_fasta(path):
    """(name, description, sequence) — same contract as orf_finder.read_fasta."""
    if not os.path.isfile(path):
        return []
    return list(orf_finder.read_fasta(path))


def truthy(value):
    return str(value).strip().lower() in {"1", "true", "yes", "y", "t", "gene",
                                          "gene_call", "called"}


def is_gene_call(row):
    """Gene-call flag, honouring Agent E's `is_gene_call` column when present.

    Fallback (documented in NOTES_C.md): an ORF counts as a gene call when its
    evidence tier is not the unannotated tier.
    """
    for key in ("is_gene_call", "gene_call", "is_call"):
        if key in row and str(row.get(key, "")).strip() != "":
            return truthy(row[key])
    tier = (row.get("tier") or "").strip().lower()
    return tier not in TIER_NONE_VALUES


def fmt_float(value, digits=1):
    try:
        return ("%." + str(digits) + "f") % float(value)
    except (TypeError, ValueError):
        return ""


# ── data sets (demo + uploaded jobs) ────────────────────────────────────────
class GenomeSet(object):
    """A group of genomes with ORF rows: the demo run, or one uploaded job."""

    def __init__(self, key, title, genomes, notes=None, origin="demo",
                 created=None, extra=None):
        self.key = key                  # URL key (job id or demo)
        self.title = title
        self.genomes = genomes          # OrderedDict gid -> dict(seq, rows, ...)
        self.notes = notes or []
        self.origin = origin            # 'demo' | 'job'
        self.created = created
        self.extra = extra or {}

    @property
    def n_rows(self):
        return sum(len(g["rows"]) for g in self.genomes.values())

    @property
    def n_calls(self):
        return sum(1 for g in self.genomes.values() for r in g["rows"]
                   if r.get("is_gene_call"))

    @property
    def n_annotated(self):
        return sum(1 for g in self.genomes.values() for r in g["rows"]
                   if (r.get("canonical_function") or "").strip())


def latest_demo_dir():
    """tests/demo3/run2 (canonical), overridable with ORFANN_DEMO_DIR.

    Falls back to the newest run*/orfs_annotated.tsv (or a flattened table)
    when the canonical run is absent.
    """
    override = (os.environ.get("ORFANN_DEMO_DIR") or "").strip()
    if override:
        cand = os.path.expanduser(override)
        if not os.path.isabs(cand):
            cand = os.path.join(ROOT, cand)
        if os.path.isfile(os.path.join(cand, "orfs_annotated.tsv")):
            return os.path.abspath(cand)
    run2 = os.path.join(DEMO_BASE, "run2")
    if os.path.isfile(os.path.join(run2, "orfs_annotated.tsv")):
        return run2
    candidates = []
    if os.path.isdir(DEMO_BASE):
        for d in glob.glob(os.path.join(DEMO_BASE, "run*")):
            if os.path.isfile(os.path.join(d, "orfs_annotated.tsv")):
                candidates.append(d)
        # a flattened run (annotated table directly in tests/demo3)
        if not candidates and os.path.isfile(
                os.path.join(DEMO_BASE, "orfs_annotated.tsv")):
            candidates.append(DEMO_BASE)

    def stamp(d):
        try:
            return (os.path.getmtime(os.path.join(d, "orfs_annotated.tsv")),
                    os.path.basename(d))
        except OSError:
            return (0, d)

    if not candidates:
        return ""
    return max(candidates, key=stamp)


def _annotated_paths(run_dir):
    return (os.path.join(run_dir, "orfs_annotated.tsv"),
            os.path.join(run_dir, "orfs.tsv"),
            os.path.join(run_dir, "orfs.faa"))


def _demo_seq_sources(run_dir):
    """Genome FASTA locations, newest run first, then the demo base."""
    out = []
    for d in (run_dir, DEMO_BASE):
        for name in ("genomes.fna", "genomes.fasta", "input.fna", "input.fasta"):
            p = os.path.join(d, name)
            if os.path.isfile(p) and p not in out:
                out.append(p)
    return out


def _merge_rows(annotated_rows, orfs_rows, protein_by_id):
    """Join the evidence table with orfs.tsv metadata and normalise the columns."""
    orfs_by_id = {(r.get("orf_id") or ""): r for r in orfs_rows}
    out = []
    for row in annotated_rows:
        rec = {c: (row.get(c) or "") for c in ORF_COLS}
        # keep any column Agent E adds (is_gene_call, selection, ...) so nothing
        # is silently dropped by the web layer
        rec["extra_cols"] = OrderedDict(
            (k, v) for k, v in row.items() if k not in ORF_COLS)
        # plant/segment 列提升为顶层：模板里 r.segments / r.seg_method 直接取，
        # 不再区分 pipeline 输出与网页 job。
        for k in ("corrected_start", "corrected_end", "segments",
                  "seg_method", "cs_support", "cs_conf", "evidence",
                  "seq_hit", "hmm_hit", "cdd_hit", "bfvd_hit"):
            rec[k] = row.get(k, "") or ""
        oid = rec["orf_id"]
        meta = orfs_by_id.get(oid, {})
        for c in ORF_EXTRA_COLS:
            if not rec.get(c) and meta.get(c):
                rec[c] = meta[c]
        rec["aa_len"] = rec.get("aa_len") or _aa_len(rec)
        rec["nt_len"] = rec.get("nt_len") or _nt_len(rec)
        rec["is_gene_call"] = is_gene_call(row)
        rec["function_class"] = function_class(rec.get("canonical_function"))
        rec["protein"] = protein_by_id.get(oid, "")
        rec["start"] = _to_int(rec.get("start"))
        rec["end"] = _to_int(rec.get("end"))
        rec["strand"] = (rec.get("strand") or "+").strip()
        if not rec["genome"]:
            rec["genome"] = _genome_from_orf_id(oid)
        out.append(rec)
    return out


def _to_int(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _aa_len(rec):
    try:
        return int((int(rec["end"]) - int(rec["start"]) + 1) // 3) - 1
    except (TypeError, ValueError, KeyError):
        return 0


def _nt_len(rec):
    try:
        return int(rec["end"]) - int(rec["start"]) + 1
    except (TypeError, ValueError, KeyError):
        return 0


def _genome_from_orf_id(orf_id):
    """ORF ids are '<genome>_<frame><strand>_<start>_<end>'."""
    m = re.match(r"^(.*)_(\d)([+-])_(\d+)_(\d+)$", orf_id or "")
    return m.group(1) if m else (orf_id or "")


def _load_proteins(path):
    out = {}
    for name, _desc, seq in read_fasta(path):
        if seq:
            out[name] = seq.rstrip("*")
    return out


_CACHE = {}


def _cached(key, stamp, loader):
    hit = _CACHE.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    value = loader()
    _CACHE[key] = (stamp, value)
    return value


def load_demo_set():
    run_dir = latest_demo_dir()
    if not run_dir:
        return None
    ann, orfs, faa = _annotated_paths(run_dir)
    stamp = tuple(os.path.getmtime(p) if os.path.isfile(p) else 0
                  for p in (ann, orfs, faa))
    digest = hashlib.sha1(("%s|%s" % (run_dir, stamp)).encode()).hexdigest()

    def build():
        _, annotated_rows = read_tsv_rows(ann)
        _, orfs_rows = read_tsv_rows(orfs)
        proteins = _load_proteins(faa)
        rows = _merge_rows(annotated_rows, orfs_rows, proteins)
        genomes = OrderedDict()
        for path in _demo_seq_sources(run_dir):
            for name, desc, seq in read_fasta(path):
                gid = orf_finder.sanitize_id(name)
                if gid in genomes:
                    continue
                genomes[gid] = {"id": gid, "desc": desc, "seq": seq.upper(),
                                "length": len(seq), "rows": [],
                                "source": os.path.basename(path)}
        for rec in rows:
            gid = rec["genome"]
            g = genomes.get(gid)
            if g is None:            # table row without a sequence (edge case)
                g = genomes.setdefault(gid, {
                    "id": gid, "desc": "", "seq": "", "length": 0, "rows": [],
                    "source": "orfs_annotated.tsv"})
            g["rows"].append(rec)
        for g in genomes.values():
            if not g["length"] and g["rows"]:
                g["length"] = max(r["end"] for r in g["rows"])
            g["rows"].sort(key=lambda r: (r["start"], r["strand"]))
        notes = [
            "Real end-to-end output: %s" % os.path.relpath(ann, ROOT).replace("\\", "/"),
            "ORFs: orf_finder (table 11, ATG-anchored, min 100 aa, every "
            "qualifying start reported).",
            "Evidence: DIAMOND --very-sensitive + hmmscan Pfam/VOG-VFAM/RVDB on "
            "the build server (run_pipeline.sh), merged by annotate_engine.py.",
        ]
        return GenomeSet(key="demo3", title="Demo run · real end-to-end output",
                         genomes=genomes, notes=notes, origin="demo",
                         created=time.strftime(
                             "%Y-%m-%d %H:%M",
                             time.localtime(os.path.getmtime(ann))),
                         extra={"run_dir": run_dir,
                                "run_dir_rel": os.path.relpath(run_dir, ROOT).replace("\\", "/"),
                                "annotated_table": os.path.relpath(ann, ROOT).replace("\\", "/"),
                                "columns": read_tsv_rows(ann)[0]})
    return _cached("demo:" + digest, stamp, build)


def _iter_job_dirs():
    """Yield job dirs in both layouts: JOBS_DIR/<id> and JOBS_DIR/<owner>/<id>."""
    if not os.path.isdir(JOBS_DIR):
        return
    for name in sorted(os.listdir(JOBS_DIR)):
        d = os.path.join(JOBS_DIR, name)
        if not os.path.isdir(d):
            continue
        if os.path.isfile(os.path.join(d, "meta.json")):
            yield d
            continue
        try:
            children = sorted(os.listdir(d))
        except OSError:
            continue
        for child in children:
            nested = os.path.join(d, child)
            if os.path.isfile(os.path.join(nested, "meta.json")):
                yield nested


def _sweep_expired_jobs(force=False):
    """删除超过 JOB_TTL_SEC 的 job 目录（支持 owner 子目录布局）。

    force=False 时按 5 分钟节流（请求路径用，避免每次渲染都扫盘）；
    后台线程用 force=True，保证到期即删。
    返回被删掉的 job id 列表。
    """
    now = time.time()
    if not force and now - _SWEEP["ts"] < 300:
        return []
    _SWEEP["ts"] = now
    removed = []
    for d in list(_iter_job_dirs()):
        name = os.path.basename(d)
        try:
            age = now - os.path.getmtime(d)
        except OSError:
            continue
        if age > JOB_TTL_SEC:
            shutil.rmtree(d, ignore_errors=True)
            _CACHE.pop("job:" + name, None)
            if not os.path.isdir(d):
                removed.append(name)
                parent = os.path.dirname(d)
                if parent != JOBS_DIR:
                    try:
                        if not os.listdir(parent):
                            os.rmdir(parent)
                    except OSError:
                        pass
    return removed


def _sweep_loop():
    """常驻清理线程：每 SWEEP_INTERVAL_SEC 秒强制扫一次。"""
    while True:
        try:
            gone = _sweep_expired_jobs(force=True)
            if gone:
                print("[ttl] removed %d expired job(s): %s"
                      % (len(gone), ", ".join(gone)), flush=True)
        except Exception as exc:  # pragma: no cover - 线程不能死
            print("[ttl] sweep error: %s" % exc, flush=True)
        time.sleep(SWEEP_INTERVAL_SEC)


_sweep_thread = None


def _start_sweeper():
    """幂等启动后台清理线程（gunicorn 每个 worker 一个，无害）。"""
    global _sweep_thread
    if _sweep_thread is not None:
        return _sweep_thread
    t = threading.Thread(target=_sweep_loop, name="job-ttl-sweeper",
                         daemon=True)
    t.start()
    _sweep_thread = t
    return t


def _job_dirs():
    if not os.path.isdir(JOBS_DIR):
        return []
    _sweep_expired_jobs()
    out = list(_iter_job_dirs())
    out.sort(key=lambda d: os.path.getmtime(d), reverse=True)
    return out


def load_job_set(job_id):
    d = _resolve_job_dir(job_id)
    meta_path = os.path.join(d, "meta.json")
    if not os.path.isfile(meta_path):
        return None
    ann = os.path.join(d, "orfs_annotated.tsv")
    orfs = os.path.join(d, "orfs.tsv")
    faa = os.path.join(d, "orfs.faa")
    stamp = tuple(os.path.getmtime(p) if os.path.isfile(p) else 0
                  for p in (meta_path, ann, orfs, faa))
    digest = hashlib.sha1(("%s|%s" % (job_id, stamp)).encode()).hexdigest()

    def build():
        with open(meta_path, "r", encoding="utf-8", errors="replace") as fh:
            meta = json.load(fh)
        _, annotated_rows = read_tsv_rows(ann)
        _, orfs_rows = read_tsv_rows(orfs)
        proteins = _load_proteins(faa)
        rows = _merge_rows(annotated_rows, orfs_rows, proteins)
        genomes = OrderedDict()
        if os.path.isfile(os.path.join(d, "genomes.fna")):
            for name, desc, seq in read_fasta(os.path.join(d, "genomes.fna")):
                gid = orf_finder.sanitize_id(name)
                genomes[gid] = {"id": gid, "desc": desc, "seq": seq.upper(),
                                "length": len(seq), "rows": [],
                                "source": "genomes.fna"}
        for rec in rows:
            gid = rec["genome"]
            g = genomes.get(gid)
            if g is None:
                g = genomes.setdefault(gid, {
                    "id": gid, "desc": "", "seq": "", "length": 0, "rows": [],
                    "source": "orfs_annotated.tsv"})
            g["rows"].append(rec)
        for g in genomes.values():
            if not g["length"] and g["rows"]:
                g["length"] = max(r["end"] for r in g["rows"])
            g["rows"].sort(key=lambda r: (r["start"], r["strand"]))
        # 存活期从目录 mtime 起算（_sweep_expired_jobs 也按 mtime 判定），
        # 页面据此显示确切过期时刻，不让用户自己算。
        try:
            expires_ts = os.path.getmtime(d) + JOB_TTL_SEC
        except OSError:
            expires_ts = time.time() + JOB_TTL_SEC
        return GenomeSet(key=job_id, title=meta.get("title") or ("Job " + job_id),
                         genomes=genomes, notes=meta.get("notes") or [],
                         origin="job", created=meta.get("created"),
                         extra={"meta": meta, "dir": d,
                                "expires_ts": expires_ts,
                                "expires": time.strftime(
                                    "%Y-%m-%d %H:%M",
                                    time.localtime(expires_ts)),
                                "ttl_hours": JOB_TTL_SEC // 3600})
    return _cached("job:" + digest, stamp, build)


def list_datasets():
    """All browsable sets: the demo first, then uploaded jobs (newest first).

    参考库（/reference）按需加载，不进这个列表——它有 2.2 万条 CDS，
    每次都扫一遍会拖慢普通请求。find_set/find_orf 会单独回退到它。
    """
    sets = []
    demo = load_demo_set()
    if demo is not None:
        sets.append(demo)
    for d in _job_dirs():
        job = load_job_set(os.path.basename(d))
        if job is not None:
            sets.append(job)
    return sets


# ── reference library (22,110 curated CDS / 8,110 genomes) ──────────────────
REFERENCE_TSV = os.path.join(STATIC_DATA, "reference_cds.tsv")
REFERENCE_META = os.path.join(STATIC_DATA, "reference_meta.json")
REFERENCE_FASTA = os.path.join(STATIC_DATA, "reference_genomes.fna")
REFERENCE_VMAP = os.path.join(STATIC_DATA, "ref_all_vmap.tsv")
DARK_MATTER_JSON = os.path.join(STATIC_DATA, "dark_matter.json")
#: 参考 CDS 的 GenBank 提交翻译（29k 条全量 CDS，按 protein_id 建索引）。
#: 文件不在时退回按 reference_genomes.fna 坐标现场翻译。
REFERENCE_PROTEINS = os.path.join(ROOT, "analysis", "hyp_protein", "pv_all_cds.faa")
_REF_INDEX = {}
_VMAP_INDEX = {"data": None, "stamp": None}
_REF_PROT_INDEX = {"data": None, "stamp": None}


def reference_available():
    return os.path.isfile(REFERENCE_TSV)


def load_reference_meta():
    if not os.path.isfile(REFERENCE_META):
        return {}
    try:
        with open(REFERENCE_META, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def load_reference_vmap():
    """protein_id -> ViralMap 残基特征（全量库级运行）。

    reference_cds.tsv 生成于 2026-11-01，当时只并入了暗物质子集的 492 条
    ViralMap 结果；2026-11-16 的全量运行（22,100 条 CDS）写在
    ref_all_vmap.tsv。加载参考库时按 protein_id 补齐缺列，避免详情页把
    「已跑」误报成「未跑」。not_run 仍视为没有结果。
    """
    if not os.path.isfile(REFERENCE_VMAP):
        return {}
    mt = os.path.getmtime(REFERENCE_VMAP)
    if _VMAP_INDEX["data"] is not None and _VMAP_INDEX["stamp"] == mt:
        return _VMAP_INDEX["data"]
    _, rows = read_tsv_rows(REFERENCE_VMAP)
    out = {}
    for r in rows:
        pid = (r.get("protein_id") or "").strip()
        prof = (r.get("VM_PROFILE") or "").strip()
        if not pid or not prof or prof.lower() == "not_run":
            continue
        out[pid] = {
            "vm_profile": prof,
            "vm_sp": (r.get("VM_SP") or "0").strip(),
            "vm_tm": (r.get("VM_TM") or "0").strip(),
            "vm_cc": (r.get("VM_CC") or "0").strip(),
            "vm_dr": (r.get("VM_DR") or "0").strip(),
            "vm_ng": (r.get("VM_NG") or "0").strip(),
            "vm_db": (r.get("VM_DB") or "0").strip(),
        }
    _VMAP_INDEX.update(data=out, stamp=mt)
    return out


def load_reference_proteins():
    """protein_id -> GenBank 提交的蛋白序列（pv_all_cds.faa）。

    参考库 22,110 条 CDS 中 22,100 条带 protein_id，且都能在这个 FASTA 里
    按 protein_id 找到（header 形如
    ``>lcl|NC_116488.1_prot_YP_013024979.1_1 [protein_id=YP_013024979.1]``）。
    文件缺失或个别条目没有 protein_id 时，调用方按基因组坐标翻译兜底。
    """
    if not os.path.isfile(REFERENCE_PROTEINS):
        return {}
    mt = os.path.getmtime(REFERENCE_PROTEINS)
    if _REF_PROT_INDEX["data"] is not None and _REF_PROT_INDEX["stamp"] == mt:
        return _REF_PROT_INDEX["data"]
    out = {}
    for name, desc, seq in read_fasta(REFERENCE_PROTEINS):
        if not seq:
            continue
        m = re.search(r"protein_id=([^\]]+)", desc or "")
        pid = (m.group(1) if m else name).strip()
        if pid:
            out[pid] = seq.rstrip("*")
    _REF_PROT_INDEX.update(data=out, stamp=mt)
    return out


def translate_reference_cds(rec, genome_seq):
    """无 GenBank translation 时按坐标翻译参考 CDS（1-based，含终止密码子）。"""
    try:
        start, end = int(rec["start"]), int(rec["end"])
    except (TypeError, ValueError, KeyError):
        return ""
    if not genome_seq or start < 1 or end < start or end > len(genome_seq):
        return ""
    sub = genome_seq[start - 1:end]
    if (rec.get("strand") or "+") == "-":
        sub = orf_finder.revcomp(sub)
    return orf_finder.translate(sub, orf_finder.TABLES[1]).rstrip("*")


STRUCTURE_LINKS = os.path.join(STATIC_DATA, "structure_links.json")
STRUCTURE_VIEWER = "/structures3d/rvpsd.html"
_STRUCT_INDEX = {"data": None}


def load_structure_index():
    """Protein accession / species -> RVPSD 3D viewer deep link.

    Built by scripts/build_structure_links.py from the best-per-protein
    RVPSD library. Loaded once per worker; missing file is not an error.
    """
    if _STRUCT_INDEX["data"] is not None:
        return _STRUCT_INDEX["data"]
    data = {}
    if os.path.isfile(STRUCTURE_LINKS):
        try:
            with open(STRUCTURE_LINKS, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            data = {}
    _STRUCT_INDEX["data"] = data
    return data


def _struct_norm(value):
    text = re.sub(r"[^a-z0-9]+", " ", str(value or "").lower())
    return re.sub(r"\s+", " ", text).strip()


def structure_link(row):
    """Exact protein model when available, species viewer as fallback."""
    idx = load_structure_index()
    if not idx:
        return None
    pid = (row.get("protein_id") or "").strip()
    by_acc = idx.get("acc") or {}
    if pid and pid in by_acc:
        species = by_acc[pid]
        return {
            "href": "%s?species=%s&acc=%s" % (
                STRUCTURE_VIEWER, quote(species), quote(pid)),
            "label": "3D",
            "exact": True,
            "species": species,
        }
    key = _struct_norm(row.get("species"))
    species = (idx.get("sp") or {}).get(key)
    if species:
        return {
            "href": "%s?species=%s" % (STRUCTURE_VIEWER, quote(species)),
            "label": "物种 3D",
            "exact": False,
            "species": species,
            "n": (idx.get("spn") or {}).get(key),
        }
    return None


def load_dark_matter():
    """42 科基线内的暗物质进展（build_reference_web.py 生成）。"""
    if not os.path.isfile(DARK_MATTER_JSON):
        return {}
    try:
        with open(DARK_MATTER_JSON, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def load_reference_set():
    """参考库（注释表 + 可选基因组序列）-> GenomeSet。

    懒加载 + 缓存：首次访问 /reference 才读 20 MB 表；之后走 _cached。
    基因组序列是可选的（reference_genomes.fna 不存在时 seq 为空，
    线性图退化成只有 CDS 轨道）。
    """
    if not reference_available():
        return None
    stamp = (os.path.getmtime(REFERENCE_TSV),
             os.path.getmtime(REFERENCE_FASTA) if os.path.isfile(REFERENCE_FASTA) else 0,
             os.path.getmtime(REFERENCE_VMAP) if os.path.isfile(REFERENCE_VMAP) else 0)

    def build():
        _, rows_raw = read_tsv_rows(REFERENCE_TSV)
        vmap = load_reference_vmap()
        proteins = load_reference_proteins()
        seqs = {}
        if os.path.isfile(REFERENCE_FASTA):
            for name, _desc, seq in read_fasta(REFERENCE_FASTA):
                seqs[orf_finder.sanitize_id(name)] = seq.upper()
        genomes = OrderedDict()
        index = {}
        for row in rows_raw:
            rec = {c: (row.get(c) or "") for c in ORF_COLS}
            rec["extra_cols"] = OrderedDict(
                (k, v) for k, v in row.items() if k not in ORF_COLS)
            # 矫正列 + 分类列提升为顶层，模板里直接 r.corrected_start 取
            for k in ("corrected_start", "corrected_end", "segments",
                      "species", "genus", "family", "protein_id",
                      "vm_profile", "vm_sp", "vm_tm", "vm_cc", "vm_dr",
                      "vm_ng", "vm_db"):
                rec[k] = row.get(k, "") or ""
            # 老表只并了 492 条；全量 ViralMap 结果按 protein_id 补齐
            if not rec["vm_profile"]:
                vm = vmap.get(rec["protein_id"])
                if vm:
                    rec.update(vm)
            # PhageScope 风格的 "ORF Prediction Source"：参考库的 CDS 是
            # GenBank 已提交注释，不是我们预测的——如实标注，别写成 orf_finder
            rec["extra_cols"].setdefault("orf_source", "GenBank CDS")
            rec["is_gene_call"] = is_gene_call(row)
            rec["function_class"] = function_class(rec.get("canonical_function"))
            rec["start"] = _to_int(rec.get("start"))
            rec["end"] = _to_int(rec.get("end"))
            rec["strand"] = (rec.get("strand") or "+").strip()
            rec["aa_len"] = _aa_len(rec)
            rec["nt_len"] = _nt_len(rec)
            gid = orf_finder.sanitize_id(rec.get("genome") or "")
            g = genomes.get(gid)
            if g is None:
                seq = seqs.get(gid, "")
                g = genomes.setdefault(gid, {
                    "id": gid, "desc": "", "seq": seq,
                    "length": len(seq), "rows": [],
                    "source": "reference_cds.tsv",
                    "species": rec["extra_cols"].get("species", ""),
                    "family": rec["extra_cols"].get("family", ""),
                    "genus": rec["extra_cols"].get("genus", ""),
                })
            # GenBank 提交翻译优先（含非标准遗传密码的 CDS 也准），
            # 没有 protein_id 的条目按基因组坐标现场翻译。
            rec["protein"] = (proteins.get((rec.get("protein_id") or "").strip())
                              or translate_reference_cds(rec, g.get("seq") or ""))
            # 蛋白长度以实际序列为准：GenBank protein_id 可能指向成熟肽
            # （segments 列）或核糖体移码产物，按 CDS 跨度算会偏长。
            if rec["protein"]:
                rec["aa_len"] = len(rec["protein"])
            g["rows"].append(rec)
            index[rec["orf_id"]] = (gid, rec)
        for g in genomes.values():
            if not g["length"] and g["rows"]:
                g["length"] = max(r["end"] for r in g["rows"])
            g["rows"].sort(key=lambda r: (r["start"], r["strand"]))
        meta = load_reference_meta()
        vmap_rows = [r for g in genomes.values() for r in g["rows"]
                     if r.get("vm_profile")]
        vmap_feat = sum(
            1 for r in vmap_rows
            if any((r.get("vm_" + k) or "0") not in ("", "0")
                   for k in ("sp", "tm", "cc", "dr", "ng", "db")))
        notes = [
            "参考库：%d 条 CDS / %d 个基因组 / %d 个物种 / %d 个科"
            % (len(rows_raw), len(genomes),
               meta.get("n_species", 0), meta.get("n_families", 0)),
            "注释：规范名归一 + 结构域 (Pfam/VOG/RVDB) + 证据层级 E0–E7",
            "矫正：命名冲突 %d 条、起点纠正 %d 条、成分段 %d 条"
            % (meta.get("n_conflict", 0), meta.get("n_corrected", 0),
               meta.get("n_segmented", 0)),
        ]
        gs = GenomeSet(key="reference", title="参考库 · 植物病毒蛋白注释",
                       genomes=genomes, notes=notes, origin="reference",
                       extra={"meta": meta,
                              "vmap": {"n_total": len(rows_raw),
                                       "n_results": len(vmap_rows),
                                       "n_features": vmap_feat}})
        _REF_INDEX.clear()
        _REF_INDEX.update(index)
        _REF_INDEX["__gid__"] = genomes
        return gs

    return _cached("reference:", stamp, build)


def find_reference(key):
    """按 genome id 或 orf_id 在参考库里找。返回 (GenomeSet, gid, row)。"""
    s = load_reference_set()
    if s is None:
        return None, None, None
    key = (key or "").strip()
    # 先精确匹配 orf_id：个别 orf_id 以 '|' 结尾（如 'OU862947.1|'），
    # sanitize_id 会把它截成 genome id，先查 genome 会让详情页 404。
    hit = _REF_INDEX.get(key)
    if hit and hit != s.genomes:
        return s, hit[0], hit[1]
    gid = orf_finder.sanitize_id(key)
    if gid in s.genomes:
        return s, gid, None
    return s, None, None


def find_set(key):
    """Resolve a URL key: demo, job id, an individual genome id, or the reference."""
    key = (key or "").strip()
    if not key:
        return None, None
    demo = load_demo_set()
    if demo is not None and key in demo.genomes:
        return demo, key
    if demo is not None and key in ("demo3", "demo", "demo3_run2"):
        return demo, None
    job = load_job_set(key)
    if job is not None:
        return job, None
    for s in list_datasets():
        if key in s.genomes:
            return s, key
    # 参考库兜底（最后，避免抢占 demo/job 的 key）
    if reference_available():
        rs, gid, _row = find_reference(key)
        if rs is not None and gid:
            return rs, gid
    return None, None


def find_orf(orf_id):
    """Locate one ORF across every loaded set (reference last)."""
    for s in list_datasets():
        for gid, g in s.genomes.items():
            for r in g["rows"]:
                if r["orf_id"] == orf_id:
                    return s, gid, r
    if reference_available():
        rs, gid, row = find_reference(orf_id)
        if row is not None:
            return rs, gid, row
    return None, None, None


# ── repeat / IR detection (map ticks) ───────────────────────────────────────
def _revcomp(seq):
    return orf_finder.revcomp(seq)


def detect_repeats(seq, max_len=120_000):
    """Cheap terminal-repeat probe used for the optional map ticks.

    Not a repeat-finder: only terminal inverted repeats (hairpin-like genome
    ends) and a repeated 5' leader are reported, each with the k used, so the
    page can say exactly how the tick was obtained.
    """
    marks = []
    s = (seq or "").upper()
    n = len(s)
    if n < 200 or n > max_len:
        return marks
    for k in (30, 24, 20):
        if n < 2 * k + 40:
            continue
        head = s[:k]
        tail = s[-k:]
        # terminal inverted repeat: revcomp(tail) == head
        if _revcomp(tail) == head:
            marks.append({"kind": "TIR", "k": k, "start": 1, "end": k,
                          "label": "terminal inverted repeat %d bp" % k})
            marks.append({"kind": "TIR", "k": k, "start": n - k + 1, "end": n,
                          "label": "terminal inverted repeat %d bp" % k})
            break
    # repeated 5' leader (direct repeat of the first 40 nt)
    k = 40
    if n > 4 * k:
        head = s[:k]
        idx = s.find(head, k + 10)
        if idx > 0:
            marks.append({"kind": "DR", "k": k, "start": idx + 1, "end": idx + k,
                          "label": "direct repeat of the 5' %d nt" % k})
    return marks


# ── OGDRAW-style linear map (server-generated SVG) ──────────────────────────
def build_map_svg(genome, rows, set_name="calls", width=1060, max_lanes=5,
                  reference=False):
    """Linear genome map: arrows by strand/coords coloured by function class."""
    L = int(genome.get("length") or 0)
    gid = genome.get("id", "genome")
    ml, mr = 92, 34
    plot_w = max(120, width - ml - mr)
    repeats = detect_repeats(genome.get("seq") or "")

    plus = [r for r in rows if (r.get("strand") or "+") == "+"]
    minus = [r for r in rows if (r.get("strand") or "+") == "-"]

    def pack(items):
        lanes, ends = [], []
        for r in sorted(items, key=lambda x: x["start"]):
            placed = False
            for i, e in enumerate(ends):
                if r["start"] > e + max(1, L * 0.002):
                    lanes.append((r, i))
                    ends[i] = r["end"]
                    placed = True
                    break
            if not placed:
                if len(ends) < max_lanes:
                    lanes.append((r, len(ends)))
                    ends.append(r["end"])
                else:
                    lanes.append((r, max_lanes - 1))
        return lanes, max(1, min(len(ends), max_lanes))

    plus_lanes, n_plus = pack(plus) if plus else ([], 1)
    minus_lanes, n_minus = pack(minus) if minus else ([], 1)

    lane_h, lane_gap = 15, 3
    pad_top = 26 + (14 if repeats else 0)
    plus_h = n_plus * (lane_h + lane_gap)
    minus_h = n_minus * (lane_h + lane_gap)
    has_ref = any((r.get("function_source") or "") == "reference" for r in rows)
    ref_h = 26 if has_ref else 0
    height = pad_top + plus_h + 26 + minus_h + ref_h + 40

    axis_y = pad_top + plus_h + 13
    x_of = (lambda pos: ml + (max(0, min(pos, L)) / float(L)) * plot_w) if L else (lambda pos: ml)

    out = []
    out.append('<svg class="genome-map" viewBox="0 0 %d %d" width="100%%" '
               'height="%d" xmlns="http://www.w3.org/2000/svg" '
               'role="img" aria-label="linear genome map of %s">'
               % (width, height, height, _esc(gid)))
    out.append('<rect class="bg" x="0" y="0" width="%d" height="%d" '
               'fill="#ffffff"/>' % (width, height))

    # ---- repeat ticks -----------------------------------------------------
    if repeats:
        ty = 14
        for m in repeats:
            x1, x2 = x_of(m["start"] - 1), x_of(m["end"])
            out.append('<rect class="rep" x="%.1f" y="%d" width="%.1f" height="8" '
                       'fill="#9970ab" fill-opacity="0.55"><title>%s</title></rect>'
                       % (x1, ty, max(1.0, x2 - x1), _esc(m["label"])))
        for m in repeats:
            if m["kind"] == "TIR":
                x = x_of(m["start"] - 1)
                out.append('<line class="rep-tick" x1="%.1f" y1="8" x2="%.1f" y2="26" '
                           'stroke="#9970ab" stroke-width="1"/>' % (x, x))

    # ---- scale bar / ticks ------------------------------------------------
    out.append('<path class="axis" d="M%d,%d L%d,%d" stroke="#4a4a4a" '
               'stroke-width="1.6" fill="none"/>'
               % (ml, axis_y, ml + plot_w, axis_y))
    nticks = 8
    for i in range(nticks + 1):
        pos = int(round(L * i / float(nticks)))
        x = x_of(pos)
        out.append('<line class="tick" x1="%.1f" y1="%d" x2="%.1f" y2="%d" '
                   'stroke="#8a8a8a" stroke-width="1"/>'
                   % (x, axis_y - 3, x, axis_y + 3))
        if i % 2 == 0 or i == nticks:
            out.append('<text class="tick-label" x="%.1f" y="%d" text-anchor="middle">'
                       '%s</text>' % (x, axis_y + 20, _fmt_bp(pos)))
    out.append('<text class="bp-end" x="%d" y="14" text-anchor="end">'
               '%s bp</text>' % (ml + plot_w, format(L, ",")))
    out.append('<text class="genome-label" x="%d" y="%d" text-anchor="end">%s</text>'
               % (ml - 8, axis_y + 4, _esc(_short(gid, 16))))

    # ---- ORF arrows -------------------------------------------------------
    seg_palette = ["#2b6cb8", "#0f9d58", "#d97706", "#7c3aed", "#dc2626",
                   "#0891b2", "#ca8a04", "#be185d", "#4b5563", "#16a34a",
                   "#2563eb", "#b45309", "#6d28d9"]
    drawn = 0
    for items, lanes, sign in ((plus_lanes, n_plus, -1), (minus_lanes, n_minus, 1)):
        for r, lane in items:
            x1, x2 = x_of(r["start"] - 1), x_of(r["end"])
            w = x2 - x1
            if sign < 0:  # + strand: above the axis, arrow head to the right
                yc = axis_y - 8 - lane * (lane_h + lane_gap)
            else:         # - strand: below the axis, arrow head to the left
                yc = axis_y + 8 + 6 + lane * (lane_h + lane_gap)
            h = 11 if w >= 6 else 7
            cls = r.get("function_class", "unknown")
            key = reference_evidence_key(r) if reference else evidence_key(r)
            color = EV_COLORS.get(key, "#bdbdbd")
            labels = REF_LABELS if reference else EV_LABELS
            opacity = "0.45" if (w < 2.5 and not r.get("is_gene_call")) else "0.95"
            segs = _segments_list(r)
            tip = "%s · %s · %s-%s (%s) · %s aa · %s" % (
                r["orf_id"], r.get("canonical_function") or "unannotated",
                r["start"], r["end"], r.get("strand"), r.get("aa_len") or "?",
                "%s(%s)" % (labels.get(key, "-"), r.get("tier") or "-"))
            if len(segs) > 1 and w >= 7:
                # Polyprotein: draw a light envelope + mature-peptide blocks
                # along the ORF.  Each segment gets its own colour/label.
                out.append(
                    '<rect class="orf poly-envelope %s%s" x="%.1f" y="%.1f" '
                    'width="%.1f" height="%.1f" rx="2" fill="#e2e8f0" '
                    'fill-opacity="0.55" stroke="#64748b" stroke-width="0.8" '
                    'data-orf="%s" data-call="%d"><title>%s</title></rect>'
                    % (cls, " call" if r.get("is_gene_call") else "", x1,
                       yc - h / 2, max(1.5, w), h, _esc(r["orf_id"]),
                       1 if r.get("is_gene_call") else 0, _esc(tip)))
                for si, (sa, sb, sprod) in enumerate(segs):
                    try:
                        lo, hi = _seg_nt(r, sa, sb)
                    except Exception:
                        continue
                    sx1, sx2 = x_of(max(0, lo - 1)), x_of(hi)
                    sw = max(1.4, sx2 - sx1 - 0.6)
                    sc = seg_palette[si % len(seg_palette)]
                    out.append(
                        '<rect class="orf seg-block %s" x="%.1f" y="%.1f" '
                        'width="%.1f" height="%.1f" rx="1.5" fill="%s" '
                        'stroke="#ffffff" stroke-width="0.5" data-orf="%s" '
                        'data-call="%d"><title>%s · %s (aa %d-%d)</title></rect>'
                        % (cls, sx1 + 0.3, yc - h / 2 + 1, sw, h - 2, sc,
                           _esc(r["orf_id"]), 1 if r.get("is_gene_call") else 0,
                           _esc(sprod), _esc(r["orf_id"]), sa, sb))
                    if sw >= 9:
                        fs = 8.0 if sw >= 30 else (6.8 if sw >= 16 else 5.8)
                        room = max(1, int((sw - 2) / (fs * 0.58)))
                        txt = (sprod or "") if len(sprod) <= room else (sprod[:max(1, room - 1)] + "…")
                        out.append(
                            '<text class="orf-label seg-label" x="%.1f" y="%.1f" '
                            'text-anchor="middle" font-size="%.1f" fill="#ffffff" '
                            'pointer-events="none">%s</text>'
                            % ((sx1 + sx2) / 2.0, yc + 2.8, fs, _esc(txt)))
                drawn += 1
                continue
            if w >= 7:
                head = min(7.0, w * 0.45)
                if sign < 0:
                    pts = [(x1, yc - h / 2), (x2 - head, yc - h / 2), (x2, yc),
                           (x2 - head, yc + h / 2), (x1, yc + h / 2)]
                else:
                    pts = [(x2, yc - h / 2), (x1 + head, yc - h / 2), (x1, yc),
                           (x1 + head, yc + h / 2), (x2, yc + h / 2)]
                d = " ".join("%.1f,%.1f" % p for p in pts)
                out.append(
                    '<polygon class="orf arrow %s%s" points="%s" fill="%s" '
                    'fill-opacity="%s" stroke="#333" stroke-width="0.4" '
                    'data-orf="%s" data-call="%d"><title>%s</title></polygon>'
                    % (cls, " call" if r.get("is_gene_call") else "", d, color,
                       opacity, _esc(r["orf_id"]), 1 if r.get("is_gene_call") else 0,
                       _esc(tip)))
            else:
                out.append(
                    '<rect class="orf tick %s%s" x="%.1f" y="%.1f" width="%.1f" '
                    'height="%d" fill="%s" fill-opacity="%s" '
                    'data-orf="%s" data-call="%d"><title>%s</title></rect>'
                    % (cls, " call" if r.get("is_gene_call") else "", x1,
                       yc - h / 2, max(1.2, w), h, color, opacity,
                       _esc(r["orf_id"]), 1 if r.get("is_gene_call") else 0,
                       _esc(tip)))
            # 功能名直接写在色块上（放得下才写；白字 8.5px，居中，
            # pointer-events:none 保证点击仍落在箭头上）
            fn = (r.get("canonical_function") or "").strip()
            if fn and w >= 30:
                room = int((w - 6) / 5.4)
                if room >= 4:
                    txt = fn if len(fn) <= room else fn[:max(4, room - 1)] + "…"
                    out.append(
                        '<text class="orf-label" x="%.1f" y="%.1f" '
                        'text-anchor="middle" font-size="8.5" fill="#ffffff" '
                        'pointer-events="none">%s</text>'
                        % ((x1 + x2) / 2.0, yc + 3, _esc(txt)))
            drawn += 1

    # ---- reference CDS overlay (GenBank input only) ----------------------
    if has_ref:
        ry = axis_y + minus_h + 18
        out.append('<text class="track-label" x="%d" y="%d" text-anchor="end">'
                   'ref CDS</text>' % (ml - 8, ry + 8))
        for r in rows:
            if (r.get("function_source") or "") != "reference":
                continue
            x1, x2 = x_of(r["start"] - 1), x_of(r["end"])
            out.append('<rect class="ref-cds" x="%.1f" y="%d" width="%.1f" '
                       'height="9" fill="#08519c" fill-opacity="0.85">'
                       '<title>%s · %s</title></rect>'
                       % (x1, ry, max(1.4, x2 - x1),
                          _esc(r.get("verbatim") or r["orf_id"]),
                          _esc(r.get("canonical_function") or "")))
        out.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#c8c8c8" '
                   'stroke-width="0.8"/>' % (ml, ry + 12, ml + plot_w, ry + 12))

    # ---- strand labels ----------------------------------------------------
    out.append('<text class="strand-label" x="%d" y="%d">+</text>'
               % (ml - 8, axis_y - 10))
    out.append('<text class="strand-label" x="%d" y="%d">−</text>'
               % (ml - 8, axis_y + 20))
    out.append("</svg>")
    meta = {
        "genome": gid, "length": L, "set": set_name,
        "n_drawn": drawn, "n_rows": len(rows),
        "repeats": repeats, "lanes_plus": n_plus, "lanes_minus": n_minus,
        "has_reference_track": has_ref,
    }
    return "\n".join(out), meta


def _short(text, n):
    text = text or ""
    return text if len(text) <= n else text[:n - 1] + "…"


def _fmt_bp(pos):
    if pos >= 1_000_000:
        return "%.2f Mb" % (pos / 1e6)
    if pos >= 1000:
        return "%.1f kb" % (pos / 1e3)
    return "%d" % pos


def build_locus_svg(genome, row, rows_hint=None, width=1000, flank=2500,
                    reference=False):
    """Small locus view for the ORF card: the ORF plus its neighbours."""
    L = int(genome.get("length") or 0) or (int(row.get("end") or 0) + 1)
    start, end = int(row.get("start") or 1), int(row.get("end") or 1)
    if L <= 4 * flank * 2:
        w0, w1 = 1, L
        pad = 40
    else:
        w0 = max(1, start - flank)
        w1 = min(L, end + flank)
        pad = 70
    plot_w = width - 2 * pad
    span = max(1, w1 - w0)
    x_of = lambda pos: pad + ((pos - w0) / float(span)) * plot_w
    h = 96
    out = ['<svg class="locus-map" viewBox="0 0 %d %d" width="100%%" height="%d" '
           'xmlns="http://www.w3.org/2000/svg" role="img" '
           'aria-label="locus of %s">' % (width, h, h, _esc(row.get("orf_id", "")))]
    out.append('<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (width, h))
    axis_y = 60
    out.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#4a4a4a" '
               'stroke-width="1.2"/>' % (pad, axis_y, pad + plot_w, axis_y))
    # neighbours first (grey), then the focus ORF on top
    neighbours = [r for r in (rows_hint or [])
                  if r is not row and r.get("end", 0) >= w0 and r.get("start", 0) <= w1]
    for r in neighbours[:400]:
        x1, x2 = x_of(r["start"] - 1), x_of(r["end"])
        minus = (r.get("strand") or "+") == "-"
        yc = axis_y + 14 if minus else axis_y - 14
        out.append('<rect class="locus-neighbour" x="%.1f" y="%.1f" width="%.1f" '
                   'height="8" fill="#c9c9c9"><title>%s · %s</title></rect>'
                   % (x1, yc - 4, max(1.2, x2 - x1),
                      _esc(r.get("canonical_function") or "ORF"),
                      _esc(r.get("orf_id"))))
    x1, x2 = x_of(start - 1), x_of(end)
    minus = (row.get("strand") or "+") == "-"
    yc = axis_y + 14 if minus else axis_y - 14
    color = ref_ev_color(row) if reference else ev_color(row)
    head = min(9.0, max(3.0, (x2 - x1) * 0.35))
    if minus:
        pts = [(x2, yc - 6), (x1 + head, yc - 6), (x1, yc), (x1 + head, yc + 6),
               (x2, yc + 6)]
    else:
        pts = [(x1, yc - 6), (x2 - head, yc - 6), (x2, yc), (x2 - head, yc + 6),
               (x1, yc + 6)]
    out.append('<polygon class="locus-focus" points="%s" fill="%s" stroke="#222" '
               'stroke-width="0.6"><title>%s</title></polygon>'
               % (" ".join("%.1f,%.1f" % p for p in pts), color,
                  _esc(row.get("orf_id"))))
    label = "%s · %s aa" % (row.get("canonical_function") or "unannotated ORF",
                            row.get("aa_len") or "?")
    out.append('<text x="%.1f" y="%d" text-anchor="middle" font-size="11" '
               'fill="#222">%s</text>'
               % ((x1 + x2) / 2.0, yc - 12 if not minus else yc + 24,
                  _esc(label)))
    out.append('<text x="%d" y="%d" font-size="10" fill="#777">%s</text>'
               % (pad, axis_y + 34, _fmt_bp(w0)))
    out.append('<text x="%d" y="%d" font-size="10" fill="#777" text-anchor="end">%s</text>'
               % (pad + plot_w, axis_y + 34, _fmt_bp(w1)))
    out.append("</svg>")
    return "\n".join(out)


def _esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


# ── validation / benchmarks ─────────────────────────────────────────────────
HEADLINE_PATTERNS = [
    ("recovery_100aa", r"CDS sensitivity, >=100 aa\s*:\s*([\d.]+)\s*%"),
    ("recovery_100aa_n", r"CDS sensitivity, >=100 aa\s*:\s*[\d.]+ %\s*\((\d+)/(\d+)\)"),
    ("recovery_clean", r"CDS sensitivity, clean subset\s*:\s*([\d.]+)\s*%"),
    ("fp_rate", r"false-positive ORF rate\s*:\s*([\d.]+)\s*%"),
    ("fp_rate_n", r"false-positive ORF rate\s*:\s*[\d.]+ %\s*\((\d+) of (\d+)"),
    ("func_precision", r"precision excluding 'uncertain'\s*:\s*([\d.]+)\s*%"),
    ("func_strict", r"correct / uncertain / wrong\s*:\s*([\d]+) / ([\d]+) / ([\d]+)"),
    ("diamond_hit", r"DIAMOND `--very-sensitive` reaches \*\*([\d.]+) % hit rate"),
    ("contam_rvdb", r"RVDB-v31 \(virus-only\) \|\s*([\d]+)/50"),
    ("contam_ppn", r"(\d+) % of non-viral proteins hit RVDB"),
]


def bench_headlines():
    """Parse the headline numbers out of validation/BENCHMARKS.md."""
    text = ""
    if os.path.isfile(BENCH_MD):
        with open(BENCH_MD, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    out = OrderedDict()
    for name, pat in HEADLINE_PATTERNS:
        m = re.search(pat, text)
        if not m:
            out[name] = None
        elif len(m.groups()) == 1:
            out[name] = m.group(1)
        else:
            out[name] = list(m.groups())
    # the FP-rate line in BENCHMARKS wraps "(3136 of 3310 emitted ORFs are" on a
    # continuation line, so fall back to the phrase without the digits
    if out.get("fp_rate_n") is None:
        m = re.search(r"\((\d+) of (\d+) emitted ORFs", text)
        out["fp_rate_n"] = list(m.groups()) if m else None
    # the DIAMOND sentence wraps between "hit rate" and "and 88.2 % name precision"
    m = re.search(r"DIAMOND `--very-sensitive` reaches \*\*([\d.]+) % hit rate"
                  r"\s+and ([\d.]+) % name precision", text)
    if m:
        out["diamond_hit"], out["diamond_prec"] = m.group(1), m.group(2)
    else:
        out.setdefault("diamond_prec", None)
    return out


def md_to_html(text):
    """Markdown -> HTML: `markdown` if importable, else a small converter.

    The fallback understands the subset BENCHMARKS.md actually uses: ATX
    headings, fenced code, pipe tables, bullet/numbered lists, inline code,
    bold and links.  It exists so /bench never depends on an extra package.
    """
    try:
        import markdown  # type: ignore
        return markdown.markdown(text, extensions=["tables", "fenced_code",
                                                   "sane_lists"])
    except Exception:
        return _md_to_html_fallback(text)


def _md_inline(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
    return s


def _md_to_html_fallback(text):
    lines = (text or "").replace("\r\n", "\n").split("\n")
    out, i = [], 0
    list_open = False

    def close_list():
        nonlocal list_open
        if list_open:
            out.append("</ul>")
            list_open = False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            close_list()
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(html.escape(lines[i]))
                i += 1
            out.append("<pre><code>%s</code></pre>" % "\n".join(buf))
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            close_list()
            level = len(m.group(1))
            out.append("<h%d>%s</h%d>" % (level, _md_inline(m.group(2)), level))
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and \
                re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            close_list()
            head = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            body = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                body.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append("<table class=\"data\"><thead><tr>"
                       + "".join("<th>%s</th>" % _md_inline(c) for c in head)
                       + "</tr></thead><tbody>")
            for row in body:
                out.append("<tr>" + "".join("<td>%s</td>" % _md_inline(c)
                                            for c in row) + "</tr>")
            out.append("</tbody></table>")
            continue
        m = re.match(r"^[-*]\s+(.*)$", stripped)
        if m:
            if not list_open:
                out.append("<ul>")
                list_open = True
            out.append("<li>%s</li>" % _md_inline(m.group(1)))
            i += 1
            continue
        m = re.match(r"^\d+\.\s+(.*)$", stripped)
        if m:
            if not list_open:
                out.append("<ul>")
                list_open = True
            out.append("<li>%s</li>" % _md_inline(m.group(1)))
            i += 1
            continue
        if not stripped:
            close_list()
            i += 1
            continue
        close_list()
        buf = [stripped]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(
                r"^(#{1,6}\s|\||[-*]\s|\d+\.\s|```)", lines[i].strip()):
            buf.append(lines[i].strip())
            i += 1
        out.append("<p>%s</p>" % _md_inline(" ".join(buf)))
    close_list()
    return "\n".join(out)


def bench_page_context():
    raw = ""
    if os.path.isfile(BENCH_MD):
        with open(BENCH_MD, "r", encoding="utf-8", errors="replace") as fh:
            raw = fh.read()
    return {
        "present": bool(raw),
        "headlines": bench_headlines(),
        "body_html": md_to_html(raw) if raw else "",
        "mtime": time.strftime("%Y-%m-%d %H:%M",
                               time.localtime(os.path.getmtime(BENCH_MD)))
        if os.path.isfile(BENCH_MD) else "",
        "path": os.path.relpath(BENCH_MD, ROOT).replace("\\", "/"),
        "src/web/site": _bench_doc_index(),
    }


def _bench_doc_index():
    """The other validation documents, with their first heading as the label."""
    out = []
    if not os.path.isdir(VALIDATION_DIR):
        return out
    for name in sorted(os.listdir(VALIDATION_DIR)):
        if not name.lower().endswith(".md") or name.upper() == "BENCHMARKS.MD":
            continue
        path = os.path.join(VALIDATION_DIR, name)
        title = name
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.startswith("#"):
                        title = line.lstrip("#").strip()
                        break
        except OSError:
            pass
        out.append({"name": name, "title": title, "rel": name})
    return out


# ── app / config ────────────────────────────────────────────────────────────
LITE = lite_annotate.LiteRef()
#: mode=full 的全量参考（29,053 条 curated CDS）。懒加载：只在有人真的选
#: full 时解析 cds_annot.tsv + 建/复用 full_blast 库，不影响首页冷启动。
_FULL = {"ref": None, "error": "", "lock": threading.Lock()}


def full_ref():
    """返回 FullRef（失败时返回 None 并把原因记在 _FULL['error']）。"""
    if _FULL["ref"] is not None or _FULL["error"]:
        return _FULL["ref"]
    # gunicorn 是多线程：首次建库（几十秒）只能有一个线程在做
    with _FULL["lock"]:
        if _FULL["ref"] is None and not _FULL["error"]:
            try:
                _FULL["ref"] = full_annotate.FullRef(
                    threads=max(1, min(4, os.cpu_count() or 1)))
            except Exception as exc:      # pragma: no cover - defensive
                _FULL["error"] = "%s: %s" % (type(exc).__name__, exc)
    return _FULL["ref"]


def pvdb_state():
    """plant 模式可用性 -> (available, problem, info)。

    只看文件与可执行工具，不建库、不读大表；healthz / 首页也能安全调用。
    """
    if pvdb_annotate is None:
        return False, "pvdb_annotate import failed: " + _PVDB_IMPORT_ERROR, {}
    try:
        p = pvdb_annotate.paths(PVDB_DIR)
        st = pvdb_annotate.layer_state(p)
    except Exception as exc:              # pragma: no cover - defensive
        return False, "%s: %s" % (type(exc).__name__, exc), {}
    info = {
        "db": PVDB_DIR,
        "seq_backend": st.get("seq_backend", ""),
        "seq_db": p.get("prot_blast") or p.get("prot_dmnd") or "",
        "profile": pvdb_annotate.resolve_proj_profile(PVDB_PROFILE_DEFAULT),
        "layers": {k: bool(v) for k, v in st.items() if k != "seq_backend"},
    }
    if not st.get("seq"):
        return False, ("PVDB sequence layer unavailable: no diamond + "
                       "pvdb-v1.0.prot.dmnd and no blastp + pvdb_blast"), info
    for key in ("prot_faa", "proteins"):
        if not os.path.isfile(p.get(key) or ""):
            return False, "PVDB file missing: %s" % (p.get(key) or key), info
    return True, "", info


def pvdb_ref_count():
    """PVDB 参考蛋白条数（按 proteins.tsv 指纹缓存，healthz 可安全调用）。"""
    if pvdb_annotate is None:
        return 0
    path = os.path.join(PVDB_DIR, "meta", "pvdb-v1.0.proteins.tsv")
    try:
        st = os.stat(path)
    except OSError:
        return 0
    key = (os.path.abspath(path), getattr(st, "st_mtime_ns", 0), st.st_size)
    if _PVDB_COUNT["key"] == key:
        return _PVDB_COUNT["n"]
    try:
        n = len(pvdb_annotate.read_tsv(path))
    except Exception:                     # pragma: no cover - 坏表只影响计数
        n = 0
    _PVDB_COUNT.update(key=key, n=n)
    return n


def _plant_annotate(rows, proteins, job_dir, family="", layers=None,
                    segments=True):
    """跑 PVDB 注释并把结果写回 job 行；返回 (ok, stats, problem)。

    输出列：canonical_function / function_source / function_confidence /
    tier / evidence / segments / seg_method / cs_support / cs_conf，另从
    evidence 的 `seq:<ref>@<pid>%` 回填 diamond_ref / diamond_pid。
    """
    ok, problem, info = pvdb_state()
    if not ok:
        return False, {}, problem
    _state = (pvdb_annotate.layer_state(pvdb_annotate.paths(PVDB_DIR))
              if hasattr(pvdb_annotate, "layer_state") else {})
    _ran = ["seq"] if (_state.get("seq") and
                       (layers is None or "seq" in layers)) else []
    for _k in ("hmm", "cdd", "bfvd"):
        if layers is None or _k in layers:
            _ran.append(_k)
    _ran = _ran or ["seq"]
    if not rows:
        return True, {"mode": "plant", "backend": info.get("seq_backend", ""),
                      "layers": _ran, "n_annotated": 0, "seconds": 0.0,
                      "n_refs": pvdb_ref_count(), "tiers": {}}, ""
    qfa = os.path.join(job_dir, "pvdb_query.faa")
    qseqs = OrderedDict()
    for r in rows:
        seq = (proteins.get(r["orf_id"]) or "").strip().rstrip("*")
        if seq:
            qseqs[r["orf_id"]] = seq
    pvdb_annotate.write_fasta(qseqs, qfa)
    fam = (family or "").strip()
    cleave_thr = FAMILY_CLEAVE_THR.get(fam) if fam else None
    t0 = time.time()
    _sign = os.path.join(PVDB_DIR, "meta", "pvdb-v1.0.sign2func.tsv")
    summary, ann_rows = pvdb_annotate.annotate(
        PVDB_DIR, qfa, os.path.join(job_dir, "pvdb_annotation"),
        threads=max(1, min(4, os.cpu_count() or 1)),
        sign2func_path=(_sign if os.path.isfile(_sign) else ""),
        cleave_thr=cleave_thr, family=fam, profile=PVDB_PROFILE_DEFAULT,
        layers=layers, segments=segments)
    by_id = {a.get("query"): a for a in ann_rows}
    n_named = 0
    for r in rows:
        a = by_id.get(r["orf_id"]) or {}
        product = (a.get("product") or "").strip()
        source = (a.get("source") or "none").strip() or "none"
        r["canonical_function"] = product
        r["function_source"] = source
        r["function_confidence"] = a.get("confidence") or "none"
        r["tier"] = a.get("tier") or lite_annotate.TIER_NONE
        r["evidence"] = a.get("evidence") or ""
        r["segments"] = a.get("segments") or ""
        r["seg_method"] = a.get("seg_method") or ""
        for _k in ("seq_hit", "hmm_hit", "cdd_hit", "bfvd_hit"):
            r[_k] = a.get(_k) or ""
        if not r["segments"] and product and "polyprotein" not in product.lower():
            # 非多聚蛋白：整条 ORF 就是一个成熟段。与 fast/full 的
            # segment_orfs 单段输出保持一致，segments 列不留空。
            r["segments"] = "1-%d:%s" % (a.get("length") or len(proteins.get(r["orf_id"], "")),
                                         product)
            r["seg_method"] = "homology"
        r["cs_support"] = a.get("cs_support") or ""
        r["cs_conf"] = a.get("cs_conf") or ""
        # 参考 ID 里可能带 '|'（如 NC_116488.1|YP_013024979.1），不能截断。
        m = re.match(r"seq:(.+?)@([0-9.]+)%", r["evidence"])
        if m:
            r["diamond_ref"] = m.group(1)
            r["diamond_pid"] = m.group(2)
        if product:
            n_named += 1
            r["is_gene_call"] = "1"
            r["call_reason"] = "pvdb_" + source
        else:
            r["is_gene_call"] = "0"
            r["call_reason"] = "no_evidence"
    tiers = Counter(r["tier"] for r in rows)
    stats = {
        "mode": "plant",
        "backend": info.get("seq_backend") or "blastp",
        "layers": _ran,
        "n_annotated": n_named,
        "seconds": round(time.time() - t0, 1),
        "n_refs": pvdb_ref_count(),
        "tiers": dict(sorted(tiers.items(), key=lambda kv: -kv[1])),
        "thresholds": {
            "seq_min_pident": pvdb_annotate.SEQ_MIN_PID,
            "seq_min_qcov": pvdb_annotate.SEQ_MIN_QCOV,
            "cleave_thr": summary.get("cleave_thr"),
        },
        "family": fam,
        "profile": summary.get("proj_profile") or PVDB_PROFILE_DEFAULT,
        "pvdb": {k: summary.get(k) for k in (
            "ref_cuts_loaded", "projection_used", "projection_strong",
            "projection_mid", "projection_rejected", "proj_profile",
            "global_align", "seq_backend", "seq_db", "seconds")},
    }
    return True, stats, ""


DEMO = load_demo_set()
SAMPLE_MODE = DEMO is None          # mirrors src/db_builder/protein_annotation's banner
DATA_MODE = "real" if DEMO is not None else "missing-demo"

app = Flask(__name__,
            template_folder=os.path.join(MODULE_DIR, "templates"),
            static_folder=os.path.join(MODULE_DIR, "static"))
app.json.ensure_ascii = False
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES + 65536
pvdb_sso.install_identity(app)


def _prefix():
    try:
        hdr = request.headers.get("X-Forwarded-Prefix") or ""
    except RuntimeError:
        hdr = ""
    p = hdr or os.environ.get("ORFANN_PREFIX", "")
    p = "/" + p.strip("/") if p.strip("/") else ""
    return p


@app.before_request
def _apply_script_name():
    p = _prefix()
    if p:
        request.environ["SCRIPT_NAME"] = p


@app.template_global()
def u(endpoint, **values):
    return _prefix() + url_for(endpoint, **values)


#: 参考蛋白合并页的挂载点（nginx：location /reference/protein/ -> 本应用根路由）。
REF_PROTEIN_MOUNT = "/reference/protein"


def _is_reference_protein_mount():
    """本请求是否来自 /reference/protein/ 这一挂载点。

    该挂载下 / 渲染参考蛋白浏览页，/reference、/reference/cluster
    等旧子页 301 回该页（不再作为独立页面存在）。
    """
    return _prefix().rstrip("/") == REF_PROTEIN_MOUNT


@app.template_filter("acc_linkable")
def acc_linkable(acc):
    """NCBI 蛋白链接守卫：像 YP_010839433.1 / WP_0123 / AGH12345 才挂链接，
    扩展成熟参考里的短代号（如 "P"）只显示文本。"""
    a = str(acc or "").strip()
    return bool(re.match(r"^[A-Za-z]{2,5}_?\d{4,}[.\d]*$", a)) and len(a) >= 6


@app.template_filter("fmt_int")
def fmt_int(value):
    try:
        return format(int(float(value)), ",")
    except (TypeError, ValueError):
        return str(value if value is not None else "")


@app.template_filter("shorten")
def shorten(value, n=60):
    value = str(value or "")
    return value if len(value) <= n else value[:n - 1] + "…"


# ── 结构域签名 -> 外部链接 ──────────────────────────────────────────────────
# Pfam 走 InterPro（每个 PF 都有稳定条目页）；VOG/VFAM/FAM 走 VOGDB 搜索；
# CDD 走 NCBI CDD。认不出的签名原样输出，不加链接。
_DOM_SIG = re.compile(r"^(PF\d+|VOG\d+|VFAM\d+|FAM\d+|CDD:\d+|\d{5,})$")


_CDD_URL = "https://www.ncbi.nlm.nih.gov/Structure/cdd/cddsrv.cgi?uid=%s"
_PFAM_URL = "https://www.ebi.ac.uk/interpro/entry/pfam/%s/"
_RFAM_URL = "https://rfam.org/family/%s"


def domain_href(sig):
    """结构域签名 -> 外部数据库链接。支持 'PF02407'、'CDD:cd01699'、'cd01699'。"""
    s = (sig or "").strip()
    low = s.lower()
    # 带库名前缀的写法：pfam:PF02407 / cdd:cd01699 / rfam:RF00177
    for pre, acc in (("pfam:", None), ("cdd:", None), ("rfam:", None)):
        if low.startswith(pre):
            s = s.split(":", 1)[1].strip()
            low = s.lower()
            break
    if re.match(r"^pf\d{5}$", s, re.I):
        return _PFAM_URL % s.upper()
    if re.match(r"^(cd\d{3,}|COG\d{3,}|pfam\d{3,}|smart\d{4,})$", s, re.I):
        return _CDD_URL % s
    if re.match(r"^RF\d{5}$", s, re.I):
        return _RFAM_URL % s.upper()
    if low.startswith(("vog", "vfam", "fam")) and re.match(
            r"^(vog|vfam|fam)[a-z0-9]+$", s, re.I):
        return "https://vogdb.org/search?query=%s" % s
    return ""


@app.template_filter("domain_links")
def domain_links(text, limit=8):
    """'PF02407:Viral_Rep;PF00910:RNA_helicase' -> 带链接的 HTML 片段。"""
    parts = [p.strip() for p in str(text or "").split(";") if p.strip()]
    out = []
    for p in parts[:limit]:
        sig, name = (p.split(":", 1) + [""])[:2] if ":" in p else (p, "")
        sig = sig.strip()
        name = name.strip()
        # 'CDD:cd01699:Viral_helicase1' —— 第二次 split 才是域描述
        if sig.lower() in ("cdd", "pfam", "rfam", "vog", "vfam", "fam") and name:
            acc, _, desc = name.partition(":")
            sig = "%s:%s" % (sig, acc)
            name = desc or acc
        label = html.escape(name or sig)
        href = domain_href(sig)
        if href:
            out.append('<a href="%s" target="_blank" rel="noopener" '
                       'title="%s">%s</a>' % (href, html.escape(sig), label))
        else:
            out.append(html.escape(label))
    more = len(parts) - limit
    tail = " <span class=\"tiny muted\">+%d</span>" % more if more > 0 else ""
    return Markup(" · ".join(out) + tail)


@app.template_filter("hit_link")
def hit_link(sseqid, stitle=""):
    """参考命中 ID -> 外部数据库链接（NCBI protein / UniProt / EMBL）。"""
    sid = (sseqid or "").strip()
    if not sid:
        return Markup("—")
    label = html.escape(str(stitle or sid))
    # sp|P12345|NAME -> UniProt
    if sid.startswith("sp|") or sid.startswith("tr|"):
        acc = sid.split("|")[1] if sid.count("|") >= 2 else sid
        return Markup('<a href="https://www.uniprot.org/uniprotkb/%s" '
                      'target="_blank" rel="noopener">%s</a>'
                      % (html.escape(acc), label))
    # lcl|ACC_prot_PROTID_N -> 取 PROTEIN_ID
    m = re.search(r"_prot_([A-Z]{2,3}_?\d+\.\d+)", sid)
    pid = m.group(1) if m else sid
    if re.match(r"^[A-Z]{1,3}_?\d+\.\d+$", pid):
        return Markup('<a href="https://www.ncbi.nlm.nih.gov/protein/%s" '
                      'target="_blank" rel="noopener">%s</a>'
                      % (html.escape(pid), label))
    return Markup(label)


@app.context_processor
def inject_globals():
    # resolved per request (cached by mtime) so a regenerated demo table from a
    # concurrent pipeline run shows up without restarting the server
    demo_now = load_demo_set()
    return {
        "sample_mode": demo_now is None,
        "data_mode": "real" if demo_now is not None else "missing-demo",
        "active": "",
        "lite": LITE,
        "lite_meta": LITE.meta(),
        "demo": demo_now,
        "demo_dir": (demo_now.extra.get("run_dir_rel") if demo_now else ""),
        "n_jobs": len(_job_dirs()),
        "port": os.environ.get("ORFANN_PORT", "8160"),
        "class_colors": {c: class_color(c) for c in CLASS_ORDER},
        "domain_href": domain_href,
    }


@app.after_request
def no_cache(resp):
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.errorhandler(404)
def not_found(_exc):
    return render_template("404.html", active=""), 404


@app.errorhandler(413)
def too_large(_exc):
    return jsonify({"error": "upload too large",
                    "max_bytes": MAX_UPLOAD_BYTES}), 413


# ── views: health, index, genome, orf, demo, bench ──────────────────────────
def _active_orf_engine():
    """当前进程可用的 ORF 主引擎（不改环境变量；只做模块可用性探测）。"""
    try:
        import pyrodigal_rv  # noqa: F401
        return "pyrodigal-rv + orf_refine (fallback: orfipy six-frame)"
    except Exception:
        return "stdlib/orfipy six-frame (tables 1/4/11); pyrodigal_rv not installed"


@app.route("/healthz")
def healthz():
    demo = load_demo_set()
    plant_ok, plant_problem, plant_info = pvdb_state()
    return jsonify({
        "status": "ok",
        "module": "src/db_builder/orf_annotation",
        "app": "orfann",
        "data_mode": "real" if demo is not None else "missing-demo",
        "sample_data": demo is None,
        "demo_run_dir": demo.extra.get("run_dir_rel") if demo else "",
        "n_demo_genomes": len(demo.genomes) if demo else 0,
        "n_demo_orfs": demo.n_rows if demo else 0,
        "n_jobs": len(_job_dirs()),
        "lite_ref": {
            "available": LITE.available(),
            "backend": LITE.backend,
            "n_refs": len(LITE.rows),
            "db": LITE.db_path,
        },
        # mode=full 的全量参考：只报"文件在不在 + 条数"，不在这里建库
        # （建库要几十秒，healthz 必须保持轻量）。
        "full_ref": {
            "configured": bool(full_annotate.n_reference_seqs()),
            "n_seqs": full_annotate.n_reference_seqs(),
            "source": "analysis/hyp_protein/pv_all_cds.faa",
        },
        # mode=plant 的精简 PVDB：序列层可用 + ref_cuts/cleave 权重在不在。
        "plant_ref": {
            "available": plant_ok,
            "problem": plant_problem,
            "db": plant_info.get("db", PVDB_DIR),
            "backend": plant_info.get("seq_backend", ""),
            "seq_db": plant_info.get("seq_db", ""),
            "n_refs": pvdb_ref_count() if plant_ok else 0,
            "profile": plant_info.get("profile", PVDB_PROFILE_DEFAULT),
            "layers": plant_info.get("layers", {}),
        },
        "tools": {
            "blastp": LITE.blastp or "",
            "mmseqs": LITE.mmseqs or "",
            "makeblastdb": LITE.makeblastdb or "",
        },
        "engine": {
            "orf_finder": _active_orf_engine(),
            "server_mode": "run_pipeline.sh (DIAMOND + hmmscan) not reachable "
                           "from this process",
        },
    })


@app.route("/")
def index():
    if _is_reference_protein_mount():
        return _reference_protein_page()
    demo = load_demo_set()
    me = _client_ip()
    local = me in ("127.0.0.1", "::1", "localhost", "")
    jobs = []
    for s in list_datasets():
        if s.origin == "job":
            # 登录用户看自己的任务；访客按共享 guest cookie；旧任务只给 localhost。
            jm = s.extra.get("meta") or {}
            juid = jm.get("user_id") or ""
            jowner = jm.get("owner") or ""
            if juid:
                if juid != _sso_uid():
                    continue
            elif jowner:
                if jowner not in {_sso_owner(), (request.cookies.get("pvdb_guest") or "")}:
                    continue
            elif not local:
                continue
            jobs.append({
                "key": s.key, "title": s.title, "created": s.created,
                "n_genomes": len(s.genomes), "n_rows": s.n_rows,
                "n_calls": s.n_calls,
                "first_genome": next(iter(s.genomes), ""),
                "mode": (s.extra.get("meta") or {}).get("mode", ""),
            })
    return render_template("index.html", active="index", demo=demo,
                           jobs=jobs[:12], n_jobs=len(jobs),
                           ref_meta=load_reference_meta(),
                           dark=load_dark_matter(),
                           full_refs=full_annotate.n_reference_seqs(),
                           has_reference=reference_available(),
                           plant_refs=pvdb_ref_count(),
                           plant_available=pvdb_state()[0])


# ── genome plot (gbdraw) ────────────────────────────────────────────────────
# 生产 Flask 跑在 Python 3.8，而 gbdraw 要 ≥3.10 —— 所以不 import，走
# /opt/miniconda3 的 3.14 子进程（实测 8 kb 基因组 1.9 s / 121 MB）。
GBDRAW_BIN = os.environ.get("ORFANN_GBDRAW") or "/opt/miniconda3/bin/gbdraw"
CHR_LF = chr(10)
PLOT_CACHE = os.environ.get("ORFANN_PLOT_CACHE") or os.path.join(
    os.path.dirname(STATIC_DATA), ".plot_cache")


def gbdraw_available():
    return os.path.isfile(GBDRAW_BIN) and os.access(GBDRAW_BIN, os.X_OK)


def _write_gff3(rows, path, genome_id, label_max=28):
    """ORF 行 -> GFF3，返回实际写了 label 的特征数。

    坐标已是 1-based inclusive，终止密码子不含在内。

    关键：同一个功能名只给**第一次出现**的那条写 name/label，其余只留 ID。
    植物病毒基因组里 polyprotein / coat protein 重复几十遍，逐条打标签时
    gbdraw 会因为放不下直接拒绝出图（"labels do not fit"）；按名字去重后
    标签数降到「不同功能数」（通常 3–12 个），图既清楚又不会失败。
    """
    seen = set()
    n_labels = 0
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("##gff-version 3\n")
        for i, r in enumerate(rows, 1):
            name = (r.get("canonical_function") or r.get("verbatim") or "")
            name = re.sub(r"[;=&\t\n,]", " ", str(name)).strip()
            if len(name) > label_max:
                name = name[:label_max - 1].rstrip() + "…"
            attrs = "ID=orf%d" % i
            if name and name not in seen:
                seen.add(name)
                n_labels += 1
                attrs += ";Name=%s;product=%s;label=%s" % (name, name, name)
            # 重复功能名只留 ID：gbdraw 会退回用 product 打标签，
            # 所以这里连 product 都不能写，否则又变回逐条标注。
            fh.write("%s\torfann\tCDS\t%d\t%d\t.\t%s\t0\t%s\n" % (
                genome_id, int(r["start"]), int(r["end"]),
                r.get("strand") or "+", attrs))
    return n_labels


def _plot_label_arg_sets(n_labels, ring=False):
    """gbdraw 标签参数候选：按「不同功能名个数」选字号，放不下就降级。

    gbdraw 放不下会 rc=1 拒绝出图（"labels do not fit" / lane 用尽），
    所以逐级降字号，最后一档是空参数（只画色块，保证有图）。
    注意不要加 --resolve_overlaps：几百条特征时它会占满 100 条 lane 直接报错。
    """
    if n_labels <= 6:
        sizes = [12, 10]
    elif n_labels <= 12:
        sizes = [10, 8]
    elif n_labels <= 24:
        sizes = [8, 6]
    else:
        sizes = [6, 5]
    if ring:
        sets = [["--labels", "out", "--label_font_size", str(s)]
                for s in sizes]
    else:
        sets = [["--show_labels", "all",
                 "--label_font_size", str(s),
                 "--label_placement", "above_feature"] for s in sizes]
    sets.append([])          # 保底：不带标签，至少有图
    return sets


@app.route("/plot/<path:key>.svg")
def genome_plot(key):
    """按需生成基因组线性图（SVG），结果按基因组+内容指纹缓存。

    页面上的按钮走 genome_plot_clean（无 .svg 后缀）：下载管理器会把
    带后缀的 URL 截成文件下载，新开标签反而看不到图。
    """
    ring = (request.args.get("type") or "linear") == "circular"
    return app.response_class(_gbdraw_plot_svg(key, ring=ring),
                              mimetype="image/svg+xml")


def _poly_circular_overlay(svg, g, rows):
    """叠加多聚蛋白成熟肽段到 gbdraw 圈图上。

    gbdraw 会过滤掉 GFF 里的 mature_peptide / mat_peptide，只画一条 CDS 环，
    所以多聚蛋白在圈图上永远是一整条 "polyprotein"。这里按 gbdraw 的圆环
    几何（12 点钟为 0 bp、顺时针）在 CDS 环上重绘：浅灰 polyprotein 外框 +
    每条 mature peptide 一个彩色弧段 + 沿弧标签，并在图例区补上成熟肽清单。
    普通（单 CDS）基因组不会带 segments，函数直接原样返回。
    """
    poly = []
    for r in rows:
        segs = _segments_list(r)
        if len(segs) > 1:
            poly.append((r, segs))
    if not poly:
        return svg
    L = int(g.get("length") or len(g.get("seq") or ""))
    if L <= 0:
        return svg

    # 复用 gbdraw 记录组的变换（即圆心坐标）和特征环内外半径
    m = re.search(r'<g[^>]*data-gbdraw-record-id="[^"]*"[^>]*>', svg)
    tm = re.search(r'transform="([^"]+)"', m.group(0)) if m else None
    transform = tm.group(1) if tm else "translate(0,0)"
    r_in, r_out = 349.05, 386.1
    pm = re.search(
        r'<path[^>]*data-gbdraw-feature-id="[^"]*"[^>]*d="([^"]+)"', svg)
    if pm:
        rr = re.findall(
            r'A\s+([0-9.]+),([0-9.]+)\s+0\s+\d\s+\d', pm.group(1))
        vals = sorted({float(x) for pair in rr for x in pair if float(x) > 200})
        if len(vals) >= 2:
            r_in, r_out = vals[0], vals[-1]

    seg_palette = ["#2b6cb8", "#0f9d58", "#d97706", "#7c3aed", "#dc2626",
                   "#0891b2", "#ca8a04", "#be185d", "#4b5563", "#16a34a",
                   "#2563eb", "#b45309", "#6d28d9"]
    r_lo, r_hi = r_in + 0.6, r_out - 0.6

    def pol(rad, t):
        # SVG y 轴向下：12 点钟方向为 0，顺时针增大
        return (rad * math.sin(t), -rad * math.cos(t))

    def annular(rad1, rad2, t1, t2):
        delta = t2 - t1
        large = 1 if delta > math.pi else 0
        xo1, yo1 = pol(rad2, t1)
        xo2, yo2 = pol(rad2, t2)
        xi2, yi2 = pol(rad1, t2)
        xi1, yi1 = pol(rad1, t1)
        return ("M %.2f,%.2f A %.2f,%.2f 0 %d 1 %.2f,%.2f "
                "L %.2f,%.2f A %.2f,%.2f 0 %d 0 %.2f,%.2f Z"
                % (xo1, yo1, rad2, rad2, large, xo2, yo2,
                   xi2, yi2, rad1, rad1, large, xi1, yi1))

    parts = ['<g data-gbdraw-composition-role="primary" '
             'id="polyprotein_segments" transform="%s">' % transform]
    seg_i = 0
    legend_items = []
    for r, segs in poly:
        try:
            oa, ob = int(r["start"]), int(r["end"])
        except (TypeError, ValueError, KeyError):
            continue
        try:
            ta = 2 * math.pi * max(0, oa - 1) / L
            tb = 2 * math.pi * min(L, ob) / L
            if tb > ta:
                parts.append(
                    '<path class="poly-envelope" d="%s" fill="#e2e8f0" '
                    'stroke="#64748b" stroke-width="1.0"><title>%s</title></path>'
                    % (annular(r_lo, r_hi, ta, tb),
                       html.escape("%s polyprotein (%d-%d nt)" % (
                           r.get("orf_id") or "", oa, ob))))
        except Exception:
            pass
        for sa, sb, sprod in segs:
            try:
                lo, hi = _seg_nt(r, sa, sb)
            except Exception:
                continue
            lo = max(1, min(L, int(lo)))
            hi = max(1, min(L, int(hi)))
            if hi <= lo:
                continue
            t1 = 2 * math.pi * (lo - 1) / L
            t2 = 2 * math.pi * hi / L
            delta = t2 - t1
            if delta <= 0:
                continue
            color = seg_palette[seg_i % len(seg_palette)]
            seg_i += 1
            label = (sprod or "").strip()
            orf_id = str(r.get("orf_id") or "")
            tip = "%s · %s (aa %d-%d, %d-%d nt)" % (
                label, orf_id, sa, sb, lo, hi)
            parts.append(
                '<path class="poly-segment" data-orf="%s" d="%s" fill="%s" '
                'stroke="#ffffff" stroke-width="1.2" stroke-linejoin="round">'
                '<title>%s</title></path>'
                % (html.escape(orf_id), annular(r_lo, r_hi, t1, t2),
                   color, html.escape(tip)))
            legend_items.append((color, label, sa, sb))

            # 沿环中线写成熟肽名称；下半圈反向绘制，避免文字倒置
            r_mid = (r_in + r_out) / 2.0
            arc_len = r_mid * delta
            fs = 11.0 if arc_len >= 70 else (9.5 if arc_len >= 36 else 7.5)
            max_chars = max(1, int((arc_len - 4) / (fs * 0.56)))
            txt = label if len(label) <= max_chars else (
                label[:max(1, max_chars - 1)] + "…")
            mid_n = ((t1 + t2) / 2.0) % (2 * math.pi)
            large = 1 if delta > math.pi else 0
            pid = "poly_seg_arc_%d" % seg_i
            if math.pi / 2 < mid_n < 3 * math.pi / 2:
                x1, y1 = pol(r_mid, t2)
                x2, y2 = pol(r_mid, t1)
                dpath = "M %.2f,%.2f A %.2f,%.2f 0 %d 0 %.2f,%.2f" % (
                    x1, y1, r_mid, r_mid, large, x2, y2)
            else:
                x1, y1 = pol(r_mid, t1)
                x2, y2 = pol(r_mid, t2)
                dpath = "M %.2f,%.2f A %.2f,%.2f 0 %d 1 %.2f,%.2f" % (
                    x1, y1, r_mid, r_mid, large, x2, y2)
            parts.append(
                '<path id="%s" d="%s" fill="none" stroke="none" />'
                '<text class="poly-seg-label" font-family="Liberation Sans,'
                'Arial,sans-serif" font-size="%.1f" font-weight="600" '
                'fill="#ffffff" pointer-events="none"><textPath '
                'xlink:href="#%s" startOffset="50%%" text-anchor="middle">'
                '%s</textPath></text>'
                % (pid, dpath, fs, pid, html.escape(txt)))
    parts.append("</g>")
    overlay = "".join(parts)

    # 图例：把原来单调的 CDS 蓝色块标成 Polyprotein，并补成熟肽色卡
    svg = re.sub(
        r'(<g data-legend-key="CDS">.*?)fill="#54bcf8"(.*?)>CDS</text>',
        r'\1fill="#cbd5e1"\2>Polyprotein</text>', svg, count=1, flags=re.S)
    idx = svg.find('<g data-gbdraw-composition-role="legend"')
    if idx > 0:
        svg = svg[:idx] + overlay + svg[idx:]
    else:
        svg = svg.replace("</svg>", overlay + "</svg>", 1)

    lm = re.search(
        r'<g[^>]*data-gbdraw-composition-role="legend"[^>]*'
        r'transform="translate\(([-0-9.]+),([-0-9.]+)\)"', svg)
    hm = re.search(r'height="([0-9.]+)px"', svg)
    if lm and legend_items:
        x_leg, y_leg = float(lm.group(1)), float(lm.group(2))
        H = float(hm.group(1)) if hm else 817.0
        start_y = 172.0
        rows_n = len(legend_items)
        avail = max(60.0, H - (y_leg + start_y) - 18.0)
        step = min(19.0, avail / max(1, rows_n))
        fs = min(13.0, max(8.0, step * 0.70))
        leg = ['<g data-gbdraw-composition-role="legend" id="poly_legend" '
               'transform="translate(%.2f,%.2f)">' % (x_leg, y_leg + start_y)]
        leg.append(
            '<text font-family="Liberation Sans,Arial,sans-serif" '
            'font-size="%.1f" font-weight="700" fill="#1c2733" x="0" y="0">'
            'Mature peptides (%d)</text>' % (min(14.0, fs + 1.0), rows_n))
        for i, (color, label, sa, sb) in enumerate(legend_items):
            yy = 14.0 + i * step
            short = label if len(label) <= 24 else label[:23] + "…"
            leg.append(
                '<rect x="0" y="%.2f" width="12" height="12" rx="2" '
                'fill="%s" stroke="#64748b" stroke-width="0.5" />'
                '<text font-family="Liberation Sans,Arial,sans-serif" '
                'font-size="%.1f" fill="#1c2733" x="18" y="%.2f">%s '
                '<tspan fill="#64748b">(aa %d-%d)</tspan></text>'
                % (yy - 10.0, color, fs, yy,
                   html.escape(short), sa, sb))
        leg.append("</g>")
        svg = svg.replace("</svg>", "".join(leg) + "</svg>", 1)
    return svg


def _gbdraw_plot_svg(key, ring=False, gid=None):
    """gbdraw SVG 文本（环形/线性）。供下载/报告复用。"""
    if not gbdraw_available():
        abort(503, "gbdraw not installed")
    s, gid0 = find_set(key)
    if s is not None and not _can_read_set(s):
        abort(403)
    if s is None:
        abort(404)
    gid = gid or gid0
    if not gid:
        if not s.genomes:
            abort(404)
        gid = max(s.genomes,
                  key=lambda k: len(s.genomes[k].get("rows") or []))
    g = s.genomes[gid]
    seq = g.get("seq") or ""
    if not seq:
        abort(404, "genome sequence not loaded")
    rows = g["rows"]
    import hashlib as _hl
    fp = _hl.sha1(("%s|%d|%d|%s|labelnames3_polyseg"
                   % (gid, len(seq), len(rows), ring)).encode()).hexdigest()[:16]
    os.makedirs(PLOT_CACHE, exist_ok=True)
    cached = os.path.join(PLOT_CACHE, "%s_%s.svg" % (re.sub(r"\W+", "_", gid), fp))
    if os.path.isfile(cached) and os.path.getsize(cached) > 1000:
        return open(cached, encoding="utf-8").read()

    import subprocess, tempfile
    with tempfile.TemporaryDirectory() as td:
        fa = os.path.join(td, "g.fa")
        gff = os.path.join(td, "g.gff3")
        out = os.path.join(td, "plot")
        with open(fa, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(">%s\n" % gid)
            for i in range(0, len(seq), 70):
                fh.write(seq[i:i + 70] + "\n")
        label_max = 28 if len(rows) <= 80 else (20 if len(rows) <= 150 else 16)
        n_labels = _write_gff3(rows, gff, gid, label_max=label_max)
        base = [GBDRAW_BIN, "circular" if ring else "linear",
                "--fasta", fa, "--gff", gff,
                "--output", out, "--format", "svg"]

        def _run(extra):
            try:
                return subprocess.run(base + extra, capture_output=True,
                                      text=True, timeout=180)
            except subprocess.TimeoutExpired:
                abort(504, "gbdraw timeout")

        # 带基因名出图；标签挤不下时 gbdraw 会 rc=1 拒绝出图，
        # 按字号从大到小重试，最后一次是「只画色块」保底。
        svg = out + ".svg"
        proc = None
        for extra in _plot_label_arg_sets(n_labels, ring):
            proc = _run(extra)
            if proc.returncode == 0 and os.path.isfile(svg):
                break
        if proc is None or proc.returncode != 0 or not os.path.isfile(svg):
            abort(500, "gbdraw failed: %s" % (proc.stderr or "")[-300:])
        body = open(svg, encoding="utf-8").read()
        if ring:
            try:
                body = _poly_circular_overlay(body, g, rows)
            except Exception:
                pass
        try:
            with open(cached, "w", encoding="utf-8") as f2:
                f2.write(body)
        except OSError:
            pass
    return body


@app.route("/genomeplot/<path:key>")
def genome_plot_clean(key):
    ring = (request.args.get("type") or "linear") == "circular"
    return app.response_class(_gbdraw_plot_svg(key, ring=ring),
                              mimetype="image/svg+xml")


@app.route("/genome/<path:key>")
def genome_page(key):
    s, gid = find_set(key)
    if s is None:
        abort(404)
    if not _can_read_set(s):
        abort(403)
    genomes = []
    for g in s.genomes.values():
        if gid and g["id"] != gid:
            continue
        genomes.append(_genome_view(s, g))
    if not genomes:
        abort(404)
    rows_all = [r for g in genomes for r in g["rows"]]
    return render_template("genome.html", active="genome", gset=s,
                           genomes=genomes, summary=_summarise(rows_all),
                           highlight=gid or "")


@app.route("/orf/<path:orf_id>")
def orf_page(orf_id):
    s, gid, row = find_orf(orf_id)
    if row is None:
        abort(404)
    if not _can_read_set(s):
        abort(403)
    genome = s.genomes[gid]
    return render_template("orf.html", active="genome", gset=s, genome=genome,
                           orf=_orf_view(row, genome), back=gid)


# ── reference filters (PhageScope-style browse) ─────────────────────────────
REF_PER_PAGE = 50
REF_FILTERS = ("q", "family", "genus", "species", "cls", "tier", "conf",
               "fix", "seg", "cfl", "len_min", "len_max")
#: 分类树里的“未定”桶名，与筛选面板的 (未定科) 保持一致。
UNASSIGNED_FAMILY = "(未定科)"
UNASSIGNED_GENUS = "(未定属)"
UNASSIGNED_SPECIES = "(未定种)"

def _ref_filter_args():
    return {k: (request.args.get(k) or "").strip() for k in REF_FILTERS}


def _ref_q_terms(q):
    """q 的扩展检索词：原词 + 共享别名索引里的 ICTV/NCBI/缩写拼写。

    参考库 species 列用 NCBI 名（如 Garlic virus D），而 taxa 深链传的是
    ICTV 名（如 Allexivirus deltallii）。只做 substring 会让链接 0 命中；
    这里用根目录 virus_names.py 的同一份别名索引补齐同物种的其它写法。
    """
    terms = [q]
    try:
        from virus_names import names as vnames
        terms += vnames.expand(q)
        terms += vnames.aliases_for(q)
    except Exception:
        pass
    out, seen = [], set()
    for term in terms:
        term = (term or "").strip().lower()
        if term and term not in seen:
            seen.add(term)
            out.append(term)
    return out


def _ref_filter_rows(rows, f):
    """应用筛选，返回过滤后的行列表（全库口径：基线内外一并收录，不按 42 科过滤）。"""
    out = rows
    q = (f.get("q") or "").strip().lower()
    if q:
        def hit(row, terms):
            return any(t in (row.get("species") or "").lower()
                       or t in (row.get("genome") or "").lower()
                       or t in (row.get("canonical_function") or "").lower()
                       or t in (row.get("protein_id") or "").lower()
                       for t in terms)
        out = [r for r in out if hit(r, [q])]
        if not out:
            # 原词 0 命中时才展开别名，避免正常检索多跑一遍全表
            terms = _ref_q_terms(q)
            if len(terms) > 1:
                out = [r for r in rows if hit(r, terms)]
    if f.get("family"):
        fam = f["family"]
        if fam == UNASSIGNED_FAMILY:
            out = [r for r in out if not (r.get("family") or "").strip()]
        else:
            out = [r for r in out if (r.get("family") or "") == fam]
    if f.get("genus"):
        gen = f["genus"]
        if gen == UNASSIGNED_GENUS:
            out = [r for r in out if not (r.get("genus") or "").strip()]
        else:
            out = [r for r in out if (r.get("genus") or "") == gen]
    if f.get("species"):
        sp = f["species"]
        if sp == UNASSIGNED_SPECIES:
            out = [r for r in out if not (r.get("species") or "").strip()]
        else:
            out = [r for r in out if (r.get("species") or "") == sp]
    if f.get("cls"):
        out = [r for r in out if r.get("function_class") == f["cls"]]
    if f.get("tier"):
        out = [r for r in out if (r.get("tier") or "") == f["tier"]]
    if f.get("conf"):
        out = [r for r in out if (r.get("function_confidence") or "") == f["conf"]]
    if f.get("fix") == "1":
        out = [r for r in out if r.get("corrected_start")]
    if f.get("seg") == "1":
        out = [r for r in out if ";" in (r.get("segments") or "")]
    if f.get("cfl") == "1":
        out = [r for r in out
               if (r.get("extra_cols") or {}).get("conflict") == "1"]
    try:
        lo = int(f["len_min"]) if f.get("len_min") else None
    except ValueError:
        lo = None
    try:
        hi = int(f["len_max"]) if f.get("len_max") else None
    except ValueError:
        hi = None
    if lo is not None:
        out = [r for r in out if (r.get("aa_len") or 0) >= lo]
    if hi is not None:
        out = [r for r in out if (r.get("aa_len") or 0) <= hi]
    return out


def _ref_facets(rows):
    """筛选面板的可选值 + 计数。"""
    def cnt(key):
        c = Counter((r.get(key) or "") for r in rows)
        return [{"v": k, "n": n} for k, n in c.most_common() if k]

    fam = Counter((r.get("family") or "(未定科)") for r in rows)
    cls = Counter(r.get("function_class") or "unknown" for r in rows)
    tier = Counter((r.get("tier") or "") for r in rows)
    conf = Counter((r.get("function_confidence") or "") for r in rows)
    return {
        "family": [{"v": k, "n": n} for k, n in fam.most_common()],
        "genus": cnt("genus")[:200],
        "cls": [{"v": k, "n": n} for k, n in cls.most_common()],
        "tier": [{"v": k, "n": n} for k, n in tier.most_common() if k],
        "conf": [{"v": k, "n": n} for k, n in conf.most_common() if k],
    }


def _ref_taxonomy(rows):
    """把参考蛋白行聚成 科 -> 属 -> 种 三级树，计数为蛋白条数。

    没有科/属/种的蛋白分别归入 (未定科)/(未定属)/(未定种)，
    保证 22,110 条蛋白都能在树里点到。前端按需展开，不一次性塞进 DOM。
    """
    tree = {}
    for r in rows:
        fam = (r.get("family") or "").strip() or UNASSIGNED_FAMILY
        gen = (r.get("genus") or "").strip() or UNASSIGNED_GENUS
        sp = (r.get("species") or "").strip() or UNASSIGNED_SPECIES
        f = tree.setdefault(fam, {"p": 0, "species": set(), "genera": {}})
        g = f["genera"].setdefault(gen, {"p": 0, "species": set(), "sp": {}})
        f["p"] += 1
        g["p"] += 1
        f["species"].add(sp)
        g["species"].add(sp)
        g["sp"][sp] = g["sp"].get(sp, 0) + 1

    families = []
    for fam, f in tree.items():
        genera = []
        for gen, g in f["genera"].items():
            sps = [[name, n] for name, n in
                   sorted(g["sp"].items(), key=lambda kv: (-kv[1], kv[0].lower()))]
            genera.append({"n": gen, "p": g["p"], "s": len(g["species"]), "sp": sps})
        genera.sort(key=lambda d: (-d["p"], d["n"].lower()))
        families.append({"n": fam, "p": f["p"], "s": len(f["species"]),
                         "g": genera})
    families.sort(key=lambda d: (-d["p"], d["n"].lower()))
    return {"total": len(rows), "families": families}


def _reference_browse_context():
    """参考蛋白表的渲染上下文（独立页 /orfann/reference 与合并页共用）。"""
    ctx = dict(available=False, meta={}, facets={}, flt={}, page=1, pages=1,
               total=0, per_page=REF_PER_PAGE, rows=[], n_fix=0, n_seg=0,
               dark=None, qs="")
    if not reference_available():
        return ctx
    rs = load_reference_set()
    all_rows = [r for g in rs.genomes.values() for r in g["rows"]]
    flt = _ref_filter_args()
    matched = _ref_filter_rows(all_rows, flt)
    try:
        page = max(1, int(request.args.get("page") or 1))
    except ValueError:
        page = 1
    per = REF_PER_PAGE
    pages = max(1, (len(matched) + per - 1) // per)
    page = min(page, pages)
    meta = load_reference_meta()
    page_rows = []
    for row in matched[(page - 1) * per: page * per]:
        item = dict(row)
        item["struct"] = structure_link(row)
        page_rows.append(item)
    ctx.update(
        available=True, meta=meta, families=meta.get("families") or [],
        facets=_ref_facets(all_rows), flt=flt, page=page, pages=pages,
        total=len(matched), per_page=per,
        rows=page_rows,
        n_fix=sum(1 for r in all_rows if r.get("corrected_start")),
        n_seg=sum(1 for r in all_rows if ";" in (r.get("segments") or "")),
        dark=load_dark_matter(), qs=_ref_qs(flt),
        tax_url=u("api_taxonomy"))
    return ctx


@app.route("/api/taxonomy")
def api_taxonomy():
    """参考蛋白分类树（科 -> 属 -> 种，计数为蛋白条数）。

    单独走接口而不是嵌进页面 HTML：5,851 个种一次渲染会让首屏多出
    几百 KB，前端拿到 JSON 后按展开的节点懒渲染。
    """
    if not reference_available():
        abort(404)
    rs = load_reference_set()
    all_rows = [r for g in rs.genomes.values() for r in g["rows"]]
    resp = jsonify(_ref_taxonomy(all_rows))
    resp.headers["Cache-Control"] = "public, max-age=600"
    return resp


def _reference_protein_page():
    """/reference/protein/ 页面：参考蛋白全库浏览。

    筛选、分页都提交回当前 URL，不再链接到其它子页。
    """
    ctx = _reference_browse_context()
    base = _prefix() + url_for("index")
    ctx.update(ref_form_url=base + "#proteins", ref_page_url=base)
    return render_template("reference_protein.html", active="reference",
                           ref_merged=True, **ctx)


@app.route("/tracks")
def reference_tracks():
    """残基特征轨道：UniProt 参考层 + ViralMap 预测层（试点蛋白）。

    2026-12-01 从 /features/ 移入：蛋白特征属于参考蛋白页，不应和 RNA 结构混在一起。
    数据由 /data/sequence_features.json + /data/vmap_library_stats.json 在前端加载。
    """
    return render_template("reference_tracks.html", active="reference")


@app.route("/reference")
def reference_page():
    """参考库浏览：多维筛选 + 服务端分页。"""
    if _is_reference_protein_mount():
        # 合并页之后没有独立 Proteins 页：旧链接（含筛选参数）301 回同页。
        qs = request.query_string.decode("utf-8", "replace")
        return redirect((_prefix() + url_for("index"))
                        + ("?" + qs if qs else ""), code=301)
    return render_template("reference.html", active="reference",
                           **_reference_browse_context())


def _ref_qs(flt, drop=()):
    """把当前筛选拼成 query string（去掉空值 / 指定键）。"""
    from urllib.parse import quote, urlencode
    d = {k: v for k, v in flt.items() if v and k not in drop}
    return urlencode(d)


@app.route("/reference/export")
def reference_export():
    """导出当前筛选结果为 TSV。"""
    if not reference_available():
        abort(404)
    rs = load_reference_set()
    all_rows = [r for g in rs.genomes.values() for r in g["rows"]]
    matched = _ref_filter_rows(all_rows, _ref_filter_args())
    cols = ["orf_id", "genome", "species", "genus", "family", "strand",
            "start", "end", "length", "aa_len", "canonical_function",
            "verbatim", "function_source", "function_confidence", "tier",
            "domains", "corrected_start", "corrected_end", "segments",
            "protein_id"]
    lines = ["\t".join(cols)]
    for r in matched:
        lines.append("\t".join(str(r.get(c, "") or "") for c in cols))
    body = "\n".join(lines) + "\n"
    resp = app.response_class(body, mimetype="text/tab-separated-values")
    resp.headers["Content-Disposition"] = (
        "attachment; filename=reference_cds_%d.tsv" % len(matched))
    return resp


@app.route("/reference/cluster")
def reference_cluster_page():
    """蛋白聚类页已下线（2026-11-24）：旧链接 301 到参考蛋白页。

    聚类表 reference_clusters.tsv 仍保留在 static_data/，
    供注释流水线做 E1 同源簇传播，只是不再单独上页。
    """
    q = (request.args.get("q") or request.args.get("cq") or "").strip()
    if _is_reference_protein_mount():
        target = _prefix() + url_for("index")
    else:
        target = _prefix() + url_for("reference_page")
    return redirect(target + ("?" + urlencode({"q": q}) if q else ""),
                    code=301)


@app.route("/reference/genome/<path:key>")
def reference_genome(key):
    rs, gid, _row = find_reference(key)
    if rs is None or not gid:
        abort(404)
    g = rs.genomes[gid]
    return render_template("genome.html", active="reference", gset=rs,
                           genomes=[_genome_view(rs, g)], summary=_summarise(g["rows"]),
                           highlight=gid)


@app.route("/reference/orf/<path:orf_id>")
def reference_orf(orf_id):
    rs, gid, row = find_reference(orf_id)
    if rs is None or row is None:
        abort(404)
    g = rs.genomes[gid]
    return render_template("orf.html", active="reference", gset=rs, genome=g,
                           orf=_orf_view(row, g, reference=True), back=gid)


@app.route("/api/reference")
def api_reference():
    meta = load_reference_meta()
    return jsonify({"available": reference_available(), "meta": meta})


# ── 示例基因组（10 条，跨科代表）──────────────────────────────────────────
EXAMPLES_JSON = os.path.join(STATIC_DATA, "examples.json")
_EXAMPLES = {"data": None, "mtime": 0}


def _load_examples():
    """示例表（含序列）。带缓存，文件变了自动重载。"""
    if not os.path.isfile(EXAMPLES_JSON):
        return []
    mt = os.path.getmtime(EXAMPLES_JSON)
    if _EXAMPLES["data"] is not None and _EXAMPLES["mtime"] == mt:
        return _EXAMPLES["data"]
    try:
        with open(EXAMPLES_JSON, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return []
    _EXAMPLES["data"] = data
    _EXAMPLES["mtime"] = mt
    return data


@app.route("/api/examples")
def api_examples():
    """示例元数据（不含序列），供首页渲染卡片。"""
    return jsonify([{k: v for k, v in e.items() if k != "seq"}
                    for e in _load_examples()])


def _example_fasta_text(accession):
    """(fasta 文本, species) ；找不到返回 (None, "")。"""
    for e in _load_examples():
        if e.get("accession") == accession:
            body = ">%s %s\n" % (e["accession"], e.get("species", ""))
            s = e.get("seq") or ""
            for i in range(0, len(s), 70):
                body += s[i:i + 70] + "\n"
            return body, e.get("species", "")
    return None, ""


@app.route("/api/example/<path:accession>/seq")
def api_example_seq(accession):
    """示例序列（JSON）。

    首页 chip 走这里而不是 .fasta 直链：URL 带 .fasta 后缀时，
    迅雷/IDM 这类下载管理器的浏览器监视会把 XHR 当成文件下载截走，
    弹出「下载文件信息」框，页面就填不进序列了。
    """
    body, species = _example_fasta_text(accession)
    if body is None:
        abort(404)
    return jsonify({"accession": accession, "species": species, "fasta": body})


@app.route("/api/example/<path:accession>.fasta")
def api_example_fasta(accession):
    """单条示例的 FASTA（直链下载；页面不再用，保留给脚本和手点）。"""
    body, _ = _example_fasta_text(accession)
    if body is None:
        abort(404)
    return app.response_class(body, mimetype="text/plain")


@app.route("/demo3")
def demo_page():
    s = load_demo_set()
    if s is None:
        return render_template("demo3.html", active="demo3", gset=None,
                               genomes=[], summary=_summarise([]))
    genomes = [_genome_view(s, g) for g in s.genomes.values()]
    rows_all = [r for g in genomes for r in g["rows"]]
    return render_template("demo3.html", active="demo3", gset=s,
                           genomes=genomes, summary=_summarise(rows_all))


@app.route("/bench")
def bench_page():
    return render_template("bench.html", active="bench", bench=bench_page_context())


@app.route("/job/<job_id>")
def job_page(job_id):
    s = load_job_set(job_id)
    if s is None:
        abort(404)
    if not _can_read_set(s):
        abort(403)
    return redirect(u("genome_page", key=s.key))


@app.route("/fasta/<path:key>")
def genome_fasta(key):
    """Download the nucleotide FASTA of a genome (round-trips any dataset)."""
    s, gid = find_set(key)
    if s is None:
        abort(404)
    if not _can_read_set(s):
        abort(403)
    targets = [g for g in s.genomes.values() if not gid or g["id"] == gid]
    if not targets:
        abort(404)
    buf = io.StringIO()
    for g in targets:
        buf.write(">%s %s\n" % (g["id"], g.get("desc") or ""))
        seq = g.get("seq") or ""
        for i in range(0, len(seq), 70):
            buf.write(seq[i:i + 70] + "\n")
    body = buf.getvalue()
    resp = app.response_class(body, mimetype="text/x-fasta")
    resp.headers["Content-Disposition"] = (
        'attachment; filename="%s.fna"' % (gid or s.key))
    return resp


# ── NCBI submission export ──────────────────────────────────────────────────
def _tsv_safe(value):
    """One TSV cell: no tab/newline may leak into the check table."""
    return re.sub(r"[\t\r\n]+", " ", str(value or ""))


@app.route("/ncbi_export/<job_id>")
def ncbi_export(job_id):
    """Download a GenBank submission bundle for one uploaded job.

    Zip contents: ``submit.fsa`` + ``submit.tbl`` (5-column feature table,
    written by ``cds_to_tbl.py`` from the job's persisted files),
    ``ncbi_product_check.tsv`` (advisory product-name warnings) and
    ``README.txt``.  ``orfs_annotated.tsv`` is only read — its 19-column
    contract is never rewritten by this route.
    """
    jobs_root = os.path.abspath(JOBS_DIR)
    job_dir = os.path.abspath(_resolve_job_dir(job_id))
    meta_path = os.path.join(job_dir, "meta.json")
    if (os.path.basename(job_dir) != job_id
            or not job_dir.startswith(jobs_root + os.sep)
            or not os.path.isfile(meta_path)):
        return jsonify({"error": "unknown job", "job": job_id}), 404
    if not _can_read_set(load_job_set(job_id)):
        return jsonify({"error": "forbidden", "job": job_id}), 403

    ann_path = os.path.join(job_dir, "orfs_annotated.tsv")
    _header, rows = read_tsv_rows(ann_path)
    if not rows:
        return jsonify({"error": "job %s has no ORF rows; nothing to export"
                        % job_id}), 400

    fasta_path = os.path.join(job_dir, "genomes.fna")
    work = tempfile.mkdtemp(prefix="orfann_ncbi_")
    try:
        if not os.path.isfile(fasta_path):
            # Older/partial job dirs may lack genomes.fna: rebuild it from the
            # loaded set (same sequences /fasta/<key> serves).
            job = load_job_set(job_id)
            if job is None:
                return jsonify({"error": "job metadata unreadable",
                                "job": job_id}), 400
            fasta_path = os.path.join(work, "genomes.fna")
            with open(fasta_path, "w", encoding="utf-8", newline="\n") as fh:
                for g in job.genomes.values():
                    fh.write(">%s %s\n" % (g["id"], g.get("desc") or ""))
                    seq = g.get("seq") or ""
                    for i in range(0, len(seq), 70):
                        fh.write(seq[i:i + 70] + "\n")

        out_fsa = os.path.join(work, "submit.fsa")
        out_tbl = os.path.join(work, "submit.tbl")
        argv = ["--from", "orfs", "--orfs", ann_path, "--fasta", fasta_path,
                "--out-tbl", out_tbl, "--out-fsa", out_fsa]
        try:
            cds_to_tbl.main(argv)
        except SystemExit as exc:
            return jsonify({"error": "cds_to_tbl rejected the job table: %s"
                            % exc}), 500
        except Exception as exc:  # pragma: no cover - defensive
            traceback.print_exc()
            return jsonify({"error": "cds_to_tbl failed: %s" % exc}), 500

        if (not os.path.isfile(out_tbl) or os.path.getsize(out_tbl) == 0
                or not os.path.isfile(out_fsa)
                or os.path.getsize(out_fsa) == 0):
            return jsonify({"error": "no CDS features could be written; check "
                            "start/end/strand in orfs_annotated.tsv"}), 400

        report = ncbi_product_check.check_rows(rows)
        check_lines = ["orf_id\tgenome\tproduct\twarning_codes\twarning_messages"]
        for item in report:
            check_lines.append("\t".join([
                _tsv_safe(item["orf_id"]),
                _tsv_safe(item["genome"]),
                _tsv_safe(item["product"]),
                _tsv_safe(";".join(w["code"] for w in item["warnings"])),
                _tsv_safe(" | ".join(w["message"] for w in item["warnings"])),
            ]))
        check_tsv = "\n".join(check_lines) + "\n"
        n_warn = ncbi_product_check.warning_count(report)
        readme = (
            "Generated: %s · job %s · %d ORF row(s) · %d product-name "
            "warning(s)\n"
            "Usage: submit.fsa + submit.tbl -> NCBI table2asn "
            "(table2asn -i submit.fsa -t <template.sbt> -o submit.sqn; legacy "
            "tbl2asn -p . -t <template.sbt>); ncbi_product_check.tsv warnings "
            "are advisory.\n"
            % (time.strftime("%Y-%m-%d %H:%M:%S"), job_id, len(report),
               n_warn))

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(out_fsa, "submit.fsa")
            zf.write(out_tbl, "submit.tbl")
            zf.writestr("ncbi_product_check.tsv", check_tsv)
            zf.writestr("README.txt", readme)
        buf.seek(0)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name="orfann_%s_ncbi_submission.zip"
                     % re.sub(r"[^A-Za-z0-9._-]", "_", job_id))


# ── job 下载中心：CDS / PEP / genome / GFF3 / GenBank / SVG / HTML / ZIP ────
NL = chr(10)
_COMP = re.compile(r"^[A-Za-z]+$")


def _rc(seq):
    return str(seq or "").translate(_RC_TABLE)[::-1]


_RC_TABLE = str.maketrans("ACGTNacgtnRYSWKMBDHVryswkmbdhv",
                          "TGCANtgcanYRSWMKVHDByrswmkvhdb")


def _dl_job(key):
    s, _gid = find_set(key)
    if s is None or s.origin != "job":
        abort(404)
    if not _can_read_set(s):
        abort(403)
    return s


def _wrap60(seq):
    return NL.join(seq[i:i + 60] for i in range(0, len(seq), 60))


def _fasta_text(name, seq):
    return ">" + str(name) + NL + _wrap60(str(seq)) + NL


def _job_fna(s):
    return "".join(_fasta_text(g["id"], g.get("seq") or "")
                   for g in s.genomes.values())


def _job_ffn(s):
    out = []
    for g in s.genomes.values():
        seq = (g.get("seq") or "").upper()
        for r in g["rows"]:
            try:
                a, b = int(r["start"]), int(r["end"])
            except (TypeError, ValueError):
                continue
            a = max(1, a)
            b = min(len(seq), b)
            if b <= a:
                continue
            sub = seq[a - 1:b]
            if (r.get("strand") or "+").startswith("-"):
                sub = _rc(sub)
            out.append(_fasta_text("%s_%s_%s-%s" % (
                g["id"], r.get("orf_id"), a, b), sub))
    return "".join(out)


def _job_faa(s):
    out = []
    for g in s.genomes.values():
        for r in g["rows"]:
            aa = r.get("protein") or ""
            if aa:
                out.append(_fasta_text(r.get("orf_id") or "ORF", aa))
    return "".join(out)


def _segments_list(row):
    """Parse `1-451:P1;452-892:HC Pro` -> [(aa_start, aa_end, product), ...]."""
    out = []
    for part in str(row.get("segments") or "").split(";"):
        part = part.strip()
        if not part or ":" not in part:
            continue
        rng, prod = part.split(":", 1)
        if "-" not in rng:
            continue
        try:
            a, b = rng.split("-", 1)
            a, b = int(a), int(b)
        except ValueError:
            continue
        if a < 1 or b < a:
            continue
        out.append((a, b, prod.strip()))
    return out


def _seg_nt(row, aa_start, aa_end):
    """Map an aa segment (1-based inclusive) to genomic nt coordinates."""
    start, end = int(row["start"]), int(row["end"])
    if str(row.get("strand") or "+").startswith("-"):
        lo = end - aa_end * 3 + 1
        hi = end - (aa_start - 1) * 3
    else:
        lo = start + (aa_start - 1) * 3
        hi = start + aa_end * 3 - 1
    return max(start, lo), min(end, hi)


def _job_gff(s):
    lines = ["##gff-version 3"]
    for g in s.genomes.values():
        for r in g["rows"]:
            try:
                a, b = int(r["start"]), int(r["end"])
            except (TypeError, ValueError):
                continue
            if b <= a:
                continue
            strand = "-" if str(r.get("strand") or "+").startswith("-") else "+"
            prod = (r.get("canonical_function") or "ORF")
            prod = prod.replace(";", "；").replace("=", "＝")
            oid = str(r.get("orf_id") or "ORF").replace(";", "；")
            segs = _segments_list(r)
            attr = "ID=" + oid + ";product=" + prod
            if len(segs) > 1:
                attr += ";note=" + ";".join(
                    "%d-%d:%s" % (x, y, p.replace(";", "；").replace("=", "＝"))
                    for x, y, p in segs).replace(";", ",")
            lines.append(chr(9).join([
                g["id"], "PVDB", "CDS", str(a), str(b), ".", strand, "0",
                attr]))
            if len(segs) > 1:
                for i, (sa, sb, sprod) in enumerate(segs, 1):
                    lo, hi = _seg_nt(r, sa, sb)
                    if hi <= lo:
                        continue
                    lines.append(chr(9).join([
                        g["id"], "PVDB", "mature_peptide", str(lo), str(hi),
                        ".", strand, ".", "ID=%s_seg%d;Parent=%s;product=%s;note=aa %d-%d"
                        % (oid, i, oid,
                           sprod.replace(";", "；").replace("=", "＝"), sa, sb)]))
    return NL.join(lines) + NL


def _job_gbk(s):
    """极简 GenBank 扁平文件（LOCUS/FEATURES/ORIGIN）。"""
    today = time.strftime("%d-%b-%Y").upper()
    out = []
    for g in s.genomes.values():
        seq = (g.get("seq") or "").upper()
        gid = _tsv_safe(g["id"])
        out.append("LOCUS       %-16s %9d bp    DNA     linear BCT %s"
                   % (gid[:16], len(seq), today))
        out.append("DEFINITION  %s" % gid)
        out.append("ACCESSION   %s" % gid)
        out.append("KEYWORDS    .")
        out.append("SOURCE      .")
        out.append("  ORGANISM  .")
        out.append("FEATURES             Location/Qualifiers")
        out.append("     source          1..%d" % max(1, len(seq)))
        out.append('                     /organism="%s"' % gid)
        for r in g["rows"]:
            try:
                a, b = int(r["start"]), int(r["end"])
            except (TypeError, ValueError):
                continue
            if b <= a:
                continue
            mir = str(r.get("strand") or "+").startswith("-")
            loc = ("%d..%d" % (a, b)) if not mir else (
                "complement(%d..%d)" % (a, b))
            out.append("     CDS             " + loc)
            prod = (r.get("canonical_function") or "hypothetical protein")
            prod = prod.replace('"', "'")
            out.append('                     /product="%s"' % prod)
            out.append('                     /label="%s"'
                       % str(r.get("orf_id") or "ORF").replace('"', "'"))
            segs = _segments_list(r)
            if len(segs) > 1:
                for i, (sa, sb, sprod) in enumerate(segs, 1):
                    lo, hi = _seg_nt(r, sa, sb)
                    if hi <= lo:
                        continue
                    mloc = ("%d..%d" % (lo, hi)) if not mir else (
                        "complement(%d..%d)" % (lo, hi))
                    out.append("     mat_peptide     " + mloc)
                    out.append('                     /product="%s"'
                               % sprod.replace('"', "'"))
                    out.append('                     /note="%s aa %d-%d"'
                               % (str(r.get("orf_id") or "ORF").replace('"', "'"),
                                  sa, sb))
        out.append("ORIGIN" + (" " * 53))
        idx = 1
        while idx <= len(seq):
            chunk = seq[idx - 1:idx + 59]
            parts = [chunk[i:i + 10] for i in range(0, len(chunk), 10)]
            out.append("%9d %s" % (idx, " ".join(parts)))
            idx += 60
        out.append("//")
        out.append("")
    return NL.join(out) + NL


def _dl_name(key, what, ext):
    return "orfann_%s_%s.%s" % (re.sub(r"[^A-Za-z0-9._-]", "_", key),
                                what, ext)


def _report_html(s):
    """自包含 HTML 报告：线性/圈图内嵌 + 全表 + 证据链接。"""
    esc = html.escape
    ring_svg = ""
    try:
        ring_svg = _gbdraw_plot_svg(s.key, ring=True)
    except Exception:
        ring_svg = ""
    blocks = []
    for g in s.genomes.values():
        rows = g["rows"]
        svg, _m = build_map_svg(g, [r for r in rows if r.get("is_gene_call")]
                                or rows, set_name="all",
                                reference=(getattr(s, "origin", "") == "reference"))
        trs = []
        for r in rows:
            tds = "".join("<td>%s</td>" % esc(str(r.get(c, "") or "—") if str(
                r.get(c, "")) else "—")
                for c in ("orf_id", "start", "end", "strand", "length",
                          "canonical_function", "tier", "pident",
                          "seq_hit", "hmm_hit", "cdd_hit", "bfvd_hit",
                          "segments"))
            trs.append("<tr>" + tds + "</tr>")
        blocks.append(
            "<h2>%s <small>%s bp · %d ORF</small></h2>"
            "<div class='map'>%s</div>"
            "<table><tr><th>ORF</th><th>Start</th><th>End</th><th>Strand</th>"
            "<th>aa</th><th>Function</th><th>Tier</th><th>pid%%</th>"
            "<th>seq</th><th>hmm</th><th>cdd</th><th>bfvd</th>"
            "<th>Segments</th></tr>%s</table>"
            % (esc(g["id"]), esc(format(int(g.get("length") or 0), ",")),
               len(rows), svg, "".join(trs)))
    css = ("body{font-family:Segoe UI,Arial,sans-serif;margin:24px;"
           "color:#1c2733}" +
           "h1{font-size:20px}h2{font-size:16px;margin:18px 0 8px}" +
           "table{border-collapse:collapse;font-size:12px;margin:8px 0 18px}"
           "th,td{border:1px solid #d7dde3;padding:4px 8px;text-align:left}"
           "th{background:#eef2f6}" +
           ".map{overflow:auto;max-width:100%%;margin:8px 0 14px}" +
           ".muted{color:#667}")
    head = ("<html><head><meta charset='utf-8'><title>PVDB annotation · %s"
            "</title><style>%s</style></head><body>" % (esc(s.title), css))
    ring_h = ("<h2>圈图 / circular（gbdraw）</h2><div class='map'>%s</div>"
              % ring_svg) if ring_svg else ""
    foot = ("<p class='muted'>PVDB plant-virus annotation · generated %s · "
            "job %s</p></body></html>"
            % (time.strftime("%Y-%m-%d %H:%M:%S"), esc(s.key)))
    return head + ("<h1>%s</h1><p class='muted'>%d 基因组 · 共 %d ORF</p>"
                   % (esc(s.title), len(s.genomes),
                      sum(len(g["rows"]) for g in s.genomes.values()))
                   ) + ring_h + "".join(blocks) + foot


@app.route("/job/<key>/download/<what>")
def job_download(key, what):
    s = _dl_job(key)
    nm = lambda w, e: _dl_name(key, w, e)
    if what == "genome.fna":
        return send_file(io.BytesIO(_job_fna(s).encode("utf-8")),
                         as_attachment=True, download_name=nm("genome", "fna"),
                         mimetype="text/plain")
    if what == "cds.ffn":
        return send_file(io.BytesIO(_job_ffn(s).encode("utf-8")),
                         as_attachment=True, download_name=nm("cds", "ffn"),
                         mimetype="text/plain")
    if what == "pep.faa":
        return send_file(io.BytesIO(_job_faa(s).encode("utf-8")),
                         as_attachment=True, download_name=nm("pep", "faa"),
                         mimetype="text/plain")
    if what == "orfs.gff3":
        return send_file(io.BytesIO(_job_gff(s).encode("utf-8")),
                         as_attachment=True, download_name=nm("orfs", "gff3"),
                         mimetype="text/plain")
    if what == "genomes.gbk":
        return send_file(io.BytesIO(_job_gbk(s).encode("utf-8")),
                         as_attachment=True, download_name=nm("genomes", "gbk"),
                         mimetype="text/plain")
    if what == "orfs.tsv":
        rows = []
        for g in s.genomes.values():
            rows.extend(g["rows"])
        cols = list(ORF_COLS) + ["is_gene_call", "call_reason", "segments",
                                 "corrected_start", "corrected_end",
                                 "seg_method", "cs_support", "cs_conf",
                                 "evidence", "seq_hit", "hmm_hit", "cdd_hit",
                                 "bfvd_hit"]
        lines = [chr(9).join(cols)]
        for r in rows:
            lines.append(chr(9).join(str(r.get(c, "") or "")
                                     for c in cols))
        return send_file(io.BytesIO((NL.join(lines) + NL).encode("utf-8")),
                         as_attachment=True, download_name=nm("orfs", "tsv"),
                         mimetype="text/tab-separated-values")
    if what == "map_linear.svg":
        gid = max(s.genomes, key=lambda k: len(
            s.genomes[k].get("rows") or []))
        g = s.genomes[gid]
        svg, _m = build_map_svg(g, [r for r in g["rows"]
                                    if r.get("is_gene_call")] or g["rows"],
                                set_name="all",
                                reference=(getattr(s, "origin", "") == "reference"))
        return app.response_class(svg, mimetype="image/svg+xml")
    if what == "map_circular.svg":
        return app.response_class(_gbdraw_plot_svg(s.key, ring=True),
                                  mimetype="image/svg+xml")
    if what == "report.html":
        return send_file(io.BytesIO(_report_html(s).encode("utf-8")),
                         as_attachment=True, download_name=nm("report", "html"),
                         mimetype="text/html")
    if what == "bundle.zip":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(nm("genome", "fna"), _job_fna(s))
            zf.writestr(nm("cds", "ffn"), _job_ffn(s))
            zf.writestr(nm("pep", "faa"), _job_faa(s))
            zf.writestr(nm("orfs", "gff3"), _job_gff(s))
            zf.writestr(nm("genomes", "gbk"), _job_gbk(s))
            zf.writestr(nm("orfs", "tsv"), _job_tsv_text(s))
            zf.writestr(nm("map", "linear.svg"),
                        _dl_linear_svg_text(s))
            try:
                zf.writestr(nm("map", "circular.svg"),
                            _gbdraw_plot_svg(s.key, ring=True))
            except Exception:
                pass
            zf.writestr(nm("report", "html"), _report_html(s))
        buf.seek(0)
        return send_file(buf, mimetype="application/zip",
                         as_attachment=True,
                         download_name=nm("bundle", "zip"))
    abort(404)


def _job_tsv_text(s):
    rows = []
    for g in s.genomes.values():
        rows.extend(g["rows"])
    cols = list(ORF_COLS) + ["is_gene_call", "call_reason", "segments",
                             "corrected_start", "corrected_end",
                             "seg_method", "cs_support", "cs_conf",
                             "evidence", "seq_hit", "hmm_hit", "cdd_hit",
                             "bfvd_hit"]
    lines = [chr(9).join(cols)]
    for r in rows:
        lines.append(chr(9).join(str(r.get(c, "") or "") for c in cols))
    return NL.join(lines) + NL


def _dl_linear_svg_text(s):
    gid = max(s.genomes, key=lambda k: len(s.genomes[k].get("rows") or []))
    g = s.genomes[gid]
    svg, _m = build_map_svg(g, [r for r in g["rows"]
                                if r.get("is_gene_call")] or g["rows"],
                            set_name="all",
                            reference=(getattr(s, "origin", "") == "reference"))
    return svg


# ── view models ─────────────────────────────────────────────────────────────
def _summarise(rows):
    tiers = Counter((r.get("tier") or "-") for r in rows)
    funcs = Counter((r.get("canonical_function") or "").strip() for r in rows)
    classes = Counter(r.get("function_class") for r in rows)
    calls = sum(1 for r in rows if r.get("is_gene_call"))
    annotated = sum(1 for r in rows if (r.get("canonical_function") or "").strip())
    return {
        "n_rows": len(rows),
        "n_calls": calls,
        "n_annotated": annotated,
        "tiers": tiers.most_common(),
        "functions": [(k, v) for k, v in funcs.most_common(12) if k],
        "classes": [(c, classes.get(c, 0)) for c in CLASS_ORDER],
        "n_sources": Counter((r.get("function_source") or "-") for r in rows),
    }



def _genome_view(gset, genome):
    rows = genome["rows"]
    calls = [r for r in rows if r.get("is_gene_call")]
    default_set = "calls" if calls else "all"
    svg, map_meta = build_map_svg(
        genome, calls if calls else rows, set_name=default_set,
        reference=(getattr(gset, "origin", "") == "reference"))
    try:
        gb_url = (_prefix() + url_for("genome_plot_clean",
                                      key=(gset.key or ""))
                  + "?type=circular")             if (getattr(gset, "origin", "") == "job"
                and gbdraw_available()) else ""
    except Exception:
        gb_url = ""
    dl_base = ((_prefix() + "/job/%s/download") % gset.key)         if getattr(gset, "origin", "") == "job" else ""
    return {
        "gb_url": gb_url,
        "dl_base": dl_base,
        "id": genome["id"],
        "desc": genome.get("desc") or "",
        "seq": genome.get("seq") or "",
        "length": genome.get("length") or 0,
        "source": genome.get("source") or "",
        "rows": rows,
        "n_rows": len(rows),
        "n_calls": len(calls),
        "summary": _summarise(rows),
        "svg": svg,
        "map_meta": map_meta,
        "default_set": default_set,
        "has_reference": map_meta.get("has_reference_track", False),
        "repeats": map_meta.get("repeats") or [],
        "set_key": gset.key,
    }


def _orf_view(row, genome, reference=False):
    domains = [d.strip() for d in (row.get("domains") or "").split(";") if d.strip()]
    segs = []
    for d in domains[:16]:
        if ":" in d:
            sig, name = d.split(":", 1)
        else:
            sig, name = d, d
        segs.append({"sig": sig.strip(), "name": name.strip()})
    links = external_links(row)
    struct = structure_link(row)
    if struct:
        links.append({
            "label": ("3D model (RVPSD / AlphaFold2) · exact"
                      if struct.get("exact")
                      else "Species 3D viewer (RVPSD / AlphaFold2)"),
            "href": struct["href"]})
    return {
        "row": row,
        "genome_id": genome.get("id"),
        "genome_length": genome.get("length") or 0,
        "protein": row.get("protein") or "",
        "domains": segs,
        "n_domains": len(segs),
        "links": links,
        "struct": struct,
        "uniprot": uniprot_entries(row),
        "evidence": _evidence_rows(row),
        "locus_svg": build_locus_svg(genome, row, genome.get("rows") or [],
                                     reference=reference),
    }


def _evidence_rows(row):
    labels = OrderedDict([
        ("verbatim", "Verbatim function / 原注释"),
        ("canonical_function", "Canonical function / 归一功能"),
        ("function_source", "Function source / 功能来源"),
        ("function_confidence", "Confidence / 置信度"),
        ("tier", "Evidence tier / 证据层级"),
        ("diamond_ref", "Reference hit / 参考命中"),
        ("diamond_pid", "Identity / 一致性 (%)"),
        ("diamond_eval", "E-value"),
        ("naming_ref", "Naming reference / 命名来源"),
        ("diamond_desc", "Reference description / 参考描述"),
        ("start_codon", "Start codon / 起始密码子"),
        ("stop_codon", "Stop codon / 终止密码子"),
        ("complete", "Complete ORF / 完整"),
        ("frame", "Frame / 读框"),
        ("nt_len", "Nucleotide length / 核苷酸长度"),
        ("aa_len", "Protein length / 蛋白长度"),
    ])
    out = []
    for key, label in labels.items():
        value = row.get(key)
        if value in (None, ""):
            continue
        if key == "complete":
            value = "yes" if truthy(value) else "no (partial)"
        out.append((label, str(value)))
    for key, value in (row.get("extra_cols") or {}).items():
        if not value:
            continue
        if key in ("is_gene_call", "gene_call"):
            continue          # already shown in the sidebar
        if key == "call_reason":
            out.append(("Gene-call reason / 判定依据", str(value)))
            continue
        out.append(("extra: " + key, str(value)))
    return out


def protein_ann_base():
    """Base URL of the src/db_builder/protein_annotation app for cross-links ('' = none)."""
    base = (os.environ.get("PROTEIN_ANN_BASE") or "").strip().rstrip("/")
    if base:
        return base
    port = (os.environ.get("PROTEIN_ANN_PORT") or "").strip()
    if port:
        return "http://127.0.0.1:%s" % port
    return ""


#: 参考串里内嵌的 UniProt 登录号：sp|P36279|REP_TLCVA / tr|A0A123|NAME
_UNIPROT_RE = re.compile(r"\b(?:sp|tr)\|([A-Z0-9]{6,10})\|([A-Za-z0-9_]+)")


def uniprot_entries(row):
    """参考蛋白行里的 UniProt 登录号 -> [(acc, entry_name)]（保序去重）。

    参考库把 Swiss-Prot 命中写在结构域串里（如
    ``VFAM00357:sp|P36279|REP_TLCVA``），少数行写在 diamond_ref / naming_ref，
    两处都收，供详情页挂 UniProtKB 外链。
    """
    found = OrderedDict()
    for key in ("diamond_ref", "naming_ref", "domains"):
        for m in _UNIPROT_RE.finditer(str(row.get(key) or "")):
            found.setdefault(m.group(1), m.group(2))
    return list(found.items())


@app.template_filter("uniprot_acc")
def uniprot_acc(text):
    """从单条结构域/命中描述里取 UniProt 登录号（没有返回空串）。"""
    m = _UNIPROT_RE.search(str(text or ""))
    return m.group(1) if m else ""


def external_links(row):
    links = []
    acc = (row.get("genome") or "").strip()
    if acc:
        links.append({
            "label": "GenBank / NCBI nucleotide",
            "href": "https://www.ncbi.nlm.nih.gov/nuccore/%s" % acc})
    nam = (row.get("naming_ref") or "").strip()
    pid = ""
    if nam and "|" in nam:
        pid = nam.split("|", 1)[1]
    elif nam and re.match(r"^[A-Z]{1,3}_?\d", nam):
        pid = nam
    if pid:
        links.append({
            "label": "NCBI protein %s" % pid,
            "href": "https://www.ncbi.nlm.nih.gov/protein/%s" % pid})
        base = protein_ann_base()
        if base:
            links.append({
                "label": "Protein Card (src/db_builder/protein_annotation)",
                "href": "%s/protein/%s" % (base, pid)})
    for uacc, uname in uniprot_entries(row):
        links.append({
            "label": "UniProt %s · %s" % (uacc, uname),
            "href": "https://www.uniprot.org/uniprotkb/%s" % uacc})
    return links


# ── upload / submit ─────────────────────────────────────────────────────────
def _new_job_id():
    return "j%s_%s" % (time.strftime("%Y%m%d_%H%M%S"),
                       hashlib.sha1(str(time.time()).encode()).hexdigest()[:6])


def _detect_format(filename, text):
    name = (filename or "").lower()
    head = (text or "").lstrip()[:400].upper()
    if name.endswith((".gb", ".gbk", ".gbff", ".genbank")) or head.startswith("LOCUS"):
        return "genbank"
    if head.startswith(">"):
        return "fasta"
    if "LOCUS" in head and "ORIGIN" in (text or "").upper():
        return "genbank"
    return "unknown"


def _parse_input(text, fmt):
    """Return [(gid, desc, seq)] from FASTA text or GenBank text."""
    if fmt == "fasta":
        out = []
        name, desc, buf = None, "", []
        for line in text.splitlines():
            if line.startswith(">"):
                if name is not None:
                    out.append((orf_finder.sanitize_id(name), desc,
                                "".join(buf).upper()))
                head = line[1:].strip()
                parts = head.split(None, 1)
                name = parts[0] if parts else "unnamed"
                desc = parts[1] if len(parts) > 1 else ""
                buf = []
            else:
                s = line.strip()
                if s:
                    buf.append(s)
        if name is not None:
            out.append((orf_finder.sanitize_id(name), desc, "".join(buf).upper()))
        return out
    from Bio import SeqIO  # lazy: only GenBank input needs Biopython
    out = []
    for record in SeqIO.parse(io.StringIO(text), "genbank"):
        out.append((orf_finder.sanitize_id(record.id),
                    record.description or "", str(record.seq).upper()))
    return out


def _genbank_cds_rows(records_by_id, text, table_id):
    """Reference-annotated rows straight from GenBank CDS features.

    No ORF prediction happens here (the module's 'reference-annotated' mode):
    coordinates, product and protein come from the deposited annotation.
    """
    from Bio import SeqIO
    from Bio.Seq import Seq
    rows = []
    for record in SeqIO.parse(io.StringIO(text), "genbank"):
        gid = orf_finder.sanitize_id(record.id)
        for feat in record.features:
            if feat.type != "CDS":
                continue
            loc = feat.location
            try:
                start = int(loc.start) + 1
                end = int(loc.end)
            except (TypeError, AttributeError):
                continue
            strand = "-" if getattr(loc, "strand", 1) == -1 else "+"
            q = feat.qualifiers
            product = (q.get("product") or [""])[0].strip()
            pid = (q.get("protein_id") or q.get("db_xref") or [""])[0]
            translated = (q.get("translation") or [""])[0].replace(" ", "")
            if not translated:
                try:
                    sub = record.seq[max(0, start - 1):end]
                    if strand == "-":
                        sub = sub.reverse_complement()
                    translated = str(Seq(sub[:len(sub) - len(sub) % 3]).translate(
                        table=table_id)).rstrip("*")
                except Exception:
                    translated = ""
            aa_len = len(translated) or max(1, (end - start + 1) // 3 - 1)
            orf_id = "%s_1%s_%d_%d" % (gid, strand, start, end)
            rows.append({
                "orf_id": orf_id, "genome": gid, "strand": strand,
                "start": str(start), "end": str(end), "length": str(end - start + 1),
                "verbatim": product,
                "canonical_function": product,
                "function_source": "reference",
                "function_confidence": "reference",
                "domains": "",
                "diamond_ref": "", "diamond_pid": "", "diamond_eval": "",
                "tier": "E1_reference_annotated",
                "diamond_desc": "GenBank CDS feature (deposited annotation)",
                "naming_ref": pid,
                "_protein": translated,
                "_aa_len": str(aa_len),
                "_frame": "1",
                "_nt_len": str(end - start + 1),
                "_start_codon": "", "_stop_codon": "",
                "_complete": "1",
            })
    return rows


_REFINE_REF = None
_REFINE_DB = None
_REFINE_DB_STATE = {"tried": False}


def _env_flag(name, default=True):
    v = (os.environ.get(name) or "").strip().lower()
    if not v:
        return default
    return v not in ("0", "false", "no", "off")


def _diamond_bin():
    import shutil
    p = (os.environ.get("ORFANN_DIAMOND") or "").strip()
    if p:
        return p
    for cand in ("diamond", "diamond.exe"):
        q = shutil.which(cand)
        if q:
            return q
    return ""


def _refine_assets():
    """精修用的参考蛋白与 DIAMOND 库；库不存在时尝试现场建（一次）。

    env：
      ORFANN_REFINE_REF 参考蛋白 FASTA（默认 static_data/orfann_lite_ref.faa）
      ORFANN_REFINE_DB  DIAMOND 库（默认与 REF 同名 .dmnd）
    两者必须来自同一份参考集，否则纠正用的模板和检索用的库不一致。
    """
    global _REFINE_REF, _REFINE_DB
    import subprocess
    src = (os.environ.get("ORFANN_REFINE_REF") or "").strip() or \
        os.path.join(STATIC_DATA, "orfann_lite_ref.faa")
    if _REFINE_REF is None or _REFINE_REF[0] != src:
        ref = {}
        if os.path.exists(src):
            for name, _desc, seq in orf_finder.read_fasta(src):
                ref[name] = seq
        _REFINE_REF = (src, ref)
    refseq = _REFINE_REF[1]
    if _REFINE_DB is None and not _REFINE_DB_STATE["tried"]:
        _REFINE_DB_STATE["tried"] = True
        db = (os.environ.get("ORFANN_REFINE_DB") or "").strip()
        if not db:
            db = os.path.splitext(src)[0] + ".dmnd"
        binp = _diamond_bin()
        if binp and not os.path.exists(db + ".dmnd") and not os.path.exists(db):
            if os.path.exists(src):
                try:
                    subprocess.run([binp, "makedb", "--in", src, "--db", db,
                                    "--quiet"], check=True,
                                   stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
                except Exception:
                    db = ""
        _REFINE_DB = db if (db and (os.path.exists(db) or os.path.exists(db + ".dmnd"))) else ""
    return refseq, _REFINE_DB


def _predict_orfs(name, seq, table_id, start_set, min_aa, job_dir):
    """ORF 预测：pyrodigal-rv（默认）+ 可选 orf_refine 精修。

    env 开关：
      ORFANN_ORF_ENGINE=rv|orfipy   默认 rv（导入失败自动退回 orfipy）
      ORFANN_REFINE=0               关闭精修（默认开启）
      ORFANN_REFINE_DB=/path/x.dmnd 参考库位置（默认 static_data/orfann_lite_ref.dmnd）
      ORFANN_DIAMOND=/path/diamond  指定 DIAMOND 可执行文件
    """
    engine = (os.environ.get("ORFANN_ORF_ENGINE") or "").strip().lower()
    if not engine:
        try:
            import pyrodigal_rv  # noqa: F401
            engine = "rv"
        except Exception:
            engine = "orfipy"
    if engine == "rv":
        try:
            orfs = orf_finder.predict_rv(name, seq, table_id, min_aa)
        except Exception:
            orfs = orf_finder.predict(name, seq, table_id, start_set, min_aa)
            engine = "orfipy"
    else:
        orfs = orf_finder.predict(name, seq, table_id, start_set, min_aa)
    if not orfs:
        return orfs, engine, {}

    if not _env_flag("ORFANN_REFINE", True):
        return orfs, engine, {}

    try:
        from orf_refine import refine, RefineConfig, _run_diamond
        refseq, dmnd = _refine_assets()
        if not refseq:
            return orfs, engine, {}
        cfg = RefineConfig(
            refseq=refseq, dmnd=dmnd or None, diamond_bin=_diamond_bin() or "diamond",
            threads=int(os.environ.get("ORFANN_THREADS") or 4), min_aa=min_aa,
            workdir=os.path.join(job_dir, "refine_%s" % name.replace("/", "_")),
            log=lambda m: None)
        base = [{"orf_id": o["orf_id"], "genome": name, "strand": o["strand"],
                 "start": int(o["start"]), "end": int(o["end"]),
                 "length": int(o["aa_len"])} for o in orfs]
        hits = {}
        if cfg.dmnd:
            faa = os.path.join(cfg.workdir, "base.faa")
            with open(faa, "w", encoding="utf-8") as fh:
                for o in orfs:
                    fh.write(">%s\n%s\n" % (o["orf_id"], o["protein"]))
            hits = _run_diamond(cfg, faa, os.path.join(cfg.workdir, "base.tsv"))
        base, _hits, stats = refine({name: seq}, base, hits, cfg)
        by_id = {o["orf_id"]: o for o in orfs}
        merged = []
        for o in base:
            old = by_id.get(o["orf_id"])
            if old is not None:
                rec = dict(old)
                rec["start"], rec["end"] = o["start"], o["end"]
                rec["nt_len"] = o["end"] - o["start"] + 1
                rec["aa_len"] = rec["nt_len"] // 3
                rec["protein"] = orf_finder.translate(
                    seq[o["start"] - 1:o["end"]] if o["strand"] == "+"
                    else orf_finder.revcomp(seq[o["start"] - 1:o["end"]]),
                    orf_finder.TABLES[table_id])
                merged.append(rec)
            else:
                nt = o["end"] - o["start"] + 1
                sub = seq[o["start"] - 1:o["end"]]
                if o["strand"] == "-":
                    sub = orf_finder.revcomp(sub)
                L = len(seq)
                frame = ((o["start"] - 1) % 3 + 1) if o["strand"] == "+" \
                    else ((L - o["end"]) % 3 + 1)
                merged.append({
                    "orf_id": o["orf_id"], "genome": name, "strand": o["strand"],
                    "frame": frame, "start": o["start"], "end": o["end"],
                    "nt_len": nt, "aa_len": nt // 3,
                    "start_codon": (sub[:3] if o["strand"] == "+" else sub[-3:]).upper(),
                    "stop_codon": (sub[-3:] if o["strand"] == "+" else sub[:3]).upper(),
                    "complete": 1,
                    "protein": orf_finder.translate(sub, orf_finder.TABLES[table_id]),
                })
        return merged, engine, stats
    except Exception:
        return orfs, engine, {}


def _collapse_nested_orfs(rows):
    """Drop nested same-frame ORFs that are just truncated isoforms of a longer ORF.

    Typical case: Potyviridae polyprotein (3,209 aa) + internal-start fragments
    (3,083 / 547 / 289 aa) emitted by orf_refine.  Keep the longest ORF; remove
    a shorter same-strand same-frame ORF contained within it when both share the
    same canonical function, or the parent is an annotated polyprotein and the
    child has the same/empty function.  Different-frame nested genes (PIPO, AC4,
    etc.) are preserved.
    """
    def norm(x):
        return re.sub(r"[^a-z0-9]+", " ", (x or "").lower()).strip()

    def frame_of(r):
        f = r.get("_frame") or r.get("frame")
        if f not in (None, ""):
            return str(f)
        try:
            st, en = int(r["start"]), int(r["end"])
        except (TypeError, ValueError, KeyError):
            return "?"
        return str(((st - 1) % 3 + 1) if str(r.get("strand") or "+") == "+"
                   else ((int(r.get("_genome_len") or 0) - en) % 3 + 1))

    removed = []
    kept = []
    order = sorted(rows, key=lambda r: (-(int(r.get("end") or 0) - int(r.get("start") or 0)),
                                        int(r.get("start") or 0)))
    for r in order:
        try:
            rs, re_ = int(r["start"]), int(r["end"])
        except (TypeError, ValueError, KeyError):
            kept.append(r); continue
        parent = None
        rfn = norm(r.get("canonical_function"))
        for q in kept:
            if (q.get("genome") != r.get("genome")
                    or str(q.get("strand") or "+") != str(r.get("strand") or "+")
                    or frame_of(q) != frame_of(r)):
                continue
            try:
                qs, qe = int(q["start"]), int(q["end"])
            except (TypeError, ValueError, KeyError):
                continue
            if not (qs <= rs and re_ <= qe):
                continue
            qfn = norm(q.get("canonical_function"))
            longer = (qe - qs) > (re_ - rs)
            same_coord = (qs == rs and qe == re_)
            if same_coord:
                parent = q; break
            if not longer:
                continue
            if qfn and rfn and qfn == rfn:
                parent = q; break
            if "polyprotein" in qfn and (not rfn or "polyprotein" in rfn):
                parent = q; break
            if qfn and not rfn:
                parent = q; break
        if parent is not None:
            removed.append((r.get("orf_id"), parent.get("orf_id")))
        else:
            kept.append(r)
    if removed:
        keep_ids = {id(x) for x in kept}
        rows[:] = [r for r in rows if id(r) in keep_ids]
    return removed


def run_job(fasta_text, fmt, table_id=1, min_aa=30, starts="ATG,GTG,TTG", mode="fast",
            title=None, origin="upload", family="", layers=None,
            segments=True):
    """Predict ORFs and annotate against PVDB, then persist a job.

    layers: 勾选的证据层（seq/hmm/cdd/bfvd 子集），None=仅 seq；
    segments: 酶切分段开关。mode 参数仅为兼容旧表单保留，统一走 PVDB。"""
    records = _parse_input(fasta_text, fmt)
    if not records:
        raise ValueError("no sequences parsed from the submitted input")
    if len(records) > MAX_GENOMES:
        raise ValueError("too many sequences (%d); limit is %d"
                         % (len(records), MAX_GENOMES))
    too_long = [(n, len(s)) for n, _d, s in records if len(s) > MAX_GENOME_LEN]
    if too_long:
        raise ValueError("sequence too long: %s (%d nt, limit %d)"
                         % (too_long[0][0], too_long[0][1], MAX_GENOME_LEN))

    job_id = _new_job_id()
    job_dir = _job_dir(job_id, _sso_owner())
    os.makedirs(job_dir, exist_ok=True)
    t0 = time.time()

    with open(os.path.join(job_dir, "genomes.fna"), "w", encoding="utf-8",
              newline="\n") as fh:
        for name, desc, seq in records:
            fh.write(">%s %s\n" % (name, desc))
            for i in range(0, len(seq), 70):
                fh.write(seq[i:i + 70] + "\n")
    with open(os.path.join(job_dir, "input.%s" % ("gb" if fmt == "genbank" else "fa")),
              "w", encoding="utf-8", newline="\n") as fh:
        fh.write(fasta_text)

    notes = []
    proteins = {}
    if fmt == "genbank":
        rows = _genbank_cds_rows(records, fasta_text, table_id)
        for r in rows:
            proteins[r["orf_id"]] = r.pop("_protein", "")
        notes.append("Reference-annotated mode: CDS features parsed from the "
                     "GenBank records; no ORF re-prediction was run.")
        notes.append("Evidence columns are the deposited annotation "
                     "(function_source=reference, tier=E1_reference_annotated).")
        annotation_stats = {"mode": "reference", "n_annotated": len(rows)}
    else:
        start_set = set(s.strip().upper() for s in (starts or "ATG").split(",")
                        if s.strip()) or {"ATG"}
        rows = []
        engine_used = "orfipy"
        refine_stats = {}
        for name, _desc, seq in records:
            _orfs, engine_used, refine_stats = _predict_orfs(
                name, seq, table_id, start_set, min_aa, job_dir)
            for o in _orfs:
                rows.append({
                    "orf_id": o["orf_id"], "genome": o["genome"],
                    "strand": o["strand"], "start": str(o["start"]),
                    "end": str(o["end"]), "length": str(o["nt_len"]),
                    "verbatim": "", "canonical_function": "",
                    "function_source": "none", "function_confidence": "none",
                    "domains": "", "diamond_ref": "", "diamond_pid": "",
                    "diamond_eval": "", "tier": lite_annotate.TIER_NONE,
                    "diamond_desc": "", "naming_ref": "",
                    "_protein": o["protein"], "_aa_len": str(o["aa_len"]),
                    "_frame": str(o["frame"]), "_nt_len": str(o["nt_len"]),
                    "_start_codon": o["start_codon"],
                    "_stop_codon": o["stop_codon"],
                    "_complete": str(o["complete"]),
                })
                proteins[o["orf_id"]] = o["protein"]
        t_pred = time.time() - t0
        notes.append("ORF prediction: %s, translation table %d, starts %s, "
                     "min %d aa, both strands."
                     % ("pyrodigal-rv" if engine_used == "rv" else "orf_finder",
                        table_id, ",".join(sorted(start_set)), min_aa))
        if refine_stats:
            notes.append("orf_refine: %d ORFs added, %d start codons corrected."
                         % (refine_stats.get("added", 0),
                            refine_stats.get("corrected", 0)))
        notes.append("Prediction ran offline in %.1f s." % t_pred)
        annotation_stats = {"mode": "lite", "n_annotated": 0}
        # 统一 PVDB 注释（mode 参数仅兼容旧表单）；失败回落 lite。
        plant_ok = False
        plant_stats = {}
        plant_why = ""
        try:
            plant_ok, plant_stats, plant_why = _plant_annotate(
                rows, proteins, job_dir, family=family,
                layers=layers, segments=segments)
        except Exception as exc:          # pragma: no cover - defensive
            plant_ok, plant_stats = False, {}
            plant_why = "%s: %s" % (type(exc).__name__, exc)
        if plant_ok:
            annotation_stats = plant_stats
            notes.append(
                "PVDB annotation: %s proteins, backend=%s, layers=%s; "
                "projection profile=%s; cleavage family=%s thr=%s; "
                "segments=%s; %.1f s."
                % (format(plant_stats.get("n_refs", 0), ","),
                   plant_stats.get("backend", "blastp"),
                   "+".join(plant_stats.get("layers") or ["seq"]),
                   plant_stats.get("profile", PVDB_PROFILE_DEFAULT),
                   plant_stats.get("family") or "(global)",
                   (plant_stats.get("thresholds") or {}).get("cleave_thr"),
                   "on" if segments else "off",
                   plant_stats.get("seconds", 0.0)))
        else:
            notes.append(
                "PVDB unavailable (%s); fell back to the lite reference."
                % (plant_why or "unknown"))
        if (not plant_ok) and LITE.available() and rows:
            t1 = time.time()
            ann = LITE.annotate({r["orf_id"]: proteins.get(r["orf_id"], "")
                                 for r in rows}, workdir=job_dir)
            for r in rows:
                a = ann.get(r["orf_id"]) or {}
                for k in ("canonical_function", "function_source",
                          "function_confidence", "domains", "diamond_ref",
                          "diamond_pid", "diamond_eval", "tier",
                          "diamond_desc", "naming_ref"):
                    if a.get(k):
                        r[k] = a[k]
            # segment_orfs: 融合蛋白成分分解 + 起点纠正（2026-11）。
            # 放宽 min_qcov 到 25：成分段常只覆盖 query 的一部分，默认 60
            # 会把短成分段先滤掉；segment_orfs 自带 min_seg_aa / min_pident
            # / 覆盖规则兜底。
            seg_multi = seg_fix = 0
            if segment_orfs is not None:
                try:
                    seqs = {n: s for n, _d, s in records}
                    hit_all = LITE.search_hits(
                        {r["orf_id"]: proteins.get(r["orf_id"], "")
                         for r in rows}, workdir=job_dir, min_qcov=25)
                    for r in rows:
                        hits = hit_all.get(r["orf_id"], [])
                        if not hits:
                            continue
                        # lite 命中用 ref_id 键名且无 stitle；segment_orfs 要
                        # sseqid/stitle——用 lite 参考表的规范功能名补上。
                        conv = []
                        for h in hits:
                            lrow = LITE.rows.get(h.get("ref_id", ""))
                            stitle = ((lrow.get("canonical_function") or
                                       lrow.get("family_consensus") or "")
                                      if lrow else "")
                            conv.append({
                                "sseqid": h.get("ref_id", ""),
                                "stitle": stitle,
                                "pident": h.get("pident"),
                                "qstart": h.get("qstart"),
                                "qend": h.get("qend"),
                                "bitscore": h.get("bitscore"),
                                "evalue": h.get("evalue"),
                            })
                        sres = segment_orfs.segment_orf(
                            {"start": int(r["start"]), "end": int(r["end"]),
                             "strand": r["strand"],
                             "aa_len": int(r["_aa_len"] or 0)
                             or int(r["length"]) // 3},
                            conv, seq=seqs.get(r["genome"]))
                        if sres["segments"]:
                            r["segments"] = ";".join(
                                "%d-%d:%s" % (s["qstart"], s["qend"],
                                              s["product"] or s["sseqid"])
                                for s in sres["segments"])
                        if sres["corrected_start"]:
                            r["corrected_start"] = str(sres["corrected_start"])
                            r["corrected_end"] = str(sres["corrected_end"])
                            seg_fix += 1
                        if len(sres["segments"]) >= 2:
                            seg_multi += 1
                    if seg_multi or seg_fix:
                        notes.append("segment_orfs: multi=%d startfix=%d"
                                     % (seg_multi, seg_fix))
                except Exception as exc:  # pragma: no cover - defensive
                    notes.append("segment_orfs skipped: %s" % exc)
            annotation_stats = {
                "mode": "lite", "backend": LITE.backend,
                "n_annotated": sum(1 for r in rows if r["canonical_function"]),
                "seconds": round(time.time() - t1, 1),
                "n_refs": len(LITE.rows),
                "thresholds": {"evalue": LITE.evalue,
                               "min_pident": LITE.min_pident,
                               "min_qcov": LITE.min_qcov},
            }
            notes.append(
                "Local annotation: BLASTP (%s) against %s proteins (our own CDS "
                "subsample), E<=%g, >=%d%% identity, >=%d%% query coverage; "
                "%.1f s."
                % (LITE.backend, format(len(LITE.rows), ","), LITE.evalue,
                   LITE.min_pident, LITE.min_qcov,
                   annotation_stats["seconds"]))
        else:
            notes.append("Local annotation unavailable (%s); ORF prediction only."
                         % (LITE.problem or "no protein search backend on PATH"))

    # Collapse nested same-frame truncated polyprotein isoforms (display + calls)
    if fmt != "genbank":
        _removed = _collapse_nested_orfs(rows)
        if _removed:
            notes.append("ORF collapse: %d nested same-frame isoform(s) merged into the longer ORF (%s)"
                         % (len(_removed), ", ".join(c for c, _p in _removed[:6])))
            if isinstance(annotation_stats, dict) and "n_annotated" in annotation_stats:
                annotation_stats["n_annotated"] = sum(
                    1 for r in rows if (r.get("canonical_function") or "").strip())

    # ---- persist ---------------------------------------------------------
    with open(os.path.join(job_dir, "orfs.tsv"), "w", encoding="utf-8",
              newline="\n") as fh:
        fh.write("orf_id\tgenome\tstrand\tframe\tstart\tend\tnt_len\taa_len\t"
                 "start_codon\tstop_codon\tcomplete\n")
        for r in sorted(rows, key=lambda x: (x["genome"], int(x["start"]),
                                             x["strand"])):
            fh.write("\t".join([r["orf_id"], r["genome"], r["strand"],
                                r.get("_frame", "1"), r["start"], r["end"],
                                r.get("_nt_len", ""), r.get("_aa_len", ""),
                                r.get("_start_codon", ""),
                                r.get("_stop_codon", ""),
                                r.get("_complete", "1")]) + "\n")
    with open(os.path.join(job_dir, "orfs.faa"), "w", encoding="utf-8",
              newline="\n") as fh:
        for r in rows:
            seq = proteins.get(r["orf_id"], "")
            if not seq:
                continue
            fh.write(">%s\n" % r["orf_id"])
            for i in range(0, len(seq), 60):
                fh.write(seq[i:i + 60] + "\n")
    # The two columns Agent E appends to annotate_engine.py's output are written
    # here too, so a web job and a pipeline run share one schema (the original 17
    # columns keep their names and positions).
    # 2026-11: +3 列（segment_orfs）——与 annotate_engine 的 22 列对齐。
    call_cols = ["is_gene_call", "call_reason",
                 "segments", "corrected_start", "corrected_end"]
    # PVDB 统一口径：分段来源 + 投影支撑 + 证据串 + 每层证据列恒定输出。
    call_cols += ["seg_method", "cs_support", "cs_conf", "evidence",
                  "seq_hit", "hmm_hit", "cdd_hit", "bfvd_hit"]
    for r in rows:
        if fmt == "genbank":
            call, reason = "1", "reference_annotation"
        elif r.get("call_reason"):
            # _plant_annotate 已按 PVDB 证据判定（pvdb_<source>），沿用
            call, reason = r["is_gene_call"], r["call_reason"]
        elif (r.get("canonical_function") or "").strip():
            call, reason = "1", "lite_ref_homology"
        else:
            call, reason = "0", "no_evidence"
        r["is_gene_call"], r["call_reason"] = call, reason
    with open(os.path.join(job_dir, "orfs_annotated.tsv"), "w", encoding="utf-8",
              newline="\n") as fh:
        fh.write("\t".join(ORF_COLS + call_cols) + "\n")
        for r in rows:
            fh.write("\t".join(str(r.get(c, "")) for c in ORF_COLS + call_cols) + "\n")

    if mode == "full":
        notes.append("Mode 'full' requested: the HMM half (hmmscan Pfam / "
                     "VOG+VFAM / RVDB) needs the build server. Nothing ran here; "
                     "re-run this input with  bash run_pipeline.sh --fasta "
                     "genomes.fna --outdir <dir>  for the full evidence set.")

    meta = {
        "job": job_id,
        "title": title or ("Upload · %s" % ", ".join(n for n, _d, _s in records[:3])
                           + (" …" if len(records) > 3 else "")),
        "origin": origin,
        "owner": _sso_owner(),
        "user_id": _sso_uid(),
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "format": fmt,
        "mode": mode,
        "table": table_id,
        "min_aa": min_aa,
        "starts": starts,
        "genomes": [{"id": n, "length": len(s), "desc": d} for n, d, s in records],
        "n_orfs": len(rows),
        "n_gene_calls": sum(1 for r in rows if is_gene_call(r)),
        "annotation": annotation_stats,
        "lite_ref": {"backend": LITE.backend, "n_refs": len(LITE.rows),
                     "available": LITE.available()},
        "elapsed_s": round(time.time() - t0, 1),
        "notes": notes,
        "columns": ORF_COLS + call_cols,
    }
    with open(os.path.join(job_dir, "meta.json"), "w", encoding="utf-8",
              newline="\n") as fh:
        json.dump(meta, fh, indent=2, ensure_ascii=False)
    if pvdb_jobs is not None:
        try:
            pvdb_jobs.register_job(
                "orf", job_id, owner=meta.get("owner") or "",
                user_uid=meta.get("user_id") or "", title=meta.get("title") or "",
                status="done", url="/orfann/job/" + job_id, public=False,
                meta={"n_orfs": meta.get("n_orfs"), "genomes": len(meta.get("genomes") or []),
                      "table": meta.get("table")})
        except Exception:
            pass
    _prune_jobs()
    _CACHE.pop("demo:", None)
    return meta


def _prune_jobs():
    """数量上限只淘汰已过保留期的任务，不早于 JOB_TTL_SEC 删除。"""
    dirs = _job_dirs()
    now = time.time()
    for d in dirs[MAX_JOBS_KEPT:]:
        try:
            if now - os.path.getmtime(d) <= JOB_TTL_SEC:
                continue
        except OSError:
            continue
        shutil.rmtree(d, ignore_errors=True)
        if pvdb_jobs is not None:
            try:
                pvdb_jobs.remove_job("orf", os.path.basename(d))
            except Exception:
                pass


def _read_submission():
    """(text, filename, is_upload) from a multipart form or JSON body."""
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        text = payload.get("fasta") or payload.get("sequence") or ""
        return text, payload.get("filename") or "", isinstance(text, str)
    text = request.form.get("fasta_text") or ""
    upload = request.files.get("fasta_file")
    filename = ""
    if upload is not None and upload.filename:
        filename = upload.filename
        raw = upload.read()
        text = raw.decode("utf-8", "replace")
    return text, filename, True


def _form_options():
    try:
        table_id = int(request.form.get("table") or request.args.get("table") or 1)
    except ValueError:
        table_id = 1
    if table_id not in orf_finder.TABLES:
        table_id = 1
    try:
        min_aa = int(request.form.get("min_aa") or request.args.get("min_aa") or 30)
    except ValueError:
        min_aa = 30
    min_aa = max(20, min(1000, min_aa))
    starts = (request.form.get("starts") or request.args.get("starts")
              or "ATG,GTG,TTG").strip()
    starts = ",".join(s.strip().upper() for s in starts.split(",") if s.strip())
    mode = (request.form.get("mode") or request.args.get("mode") or "").strip()
    if mode not in ("fast", "full", "plant"):
        mode = ""          # 模式已废弃：统一 PVDB，mode 仅兼容旧表单
    # 可选科名：只影响 MOTIF 酶切阈值与按科权重文件，留空用全局
    family = (request.form.get("family") or request.args.get("family") or "").strip()
    if family not in ("", "Potyviridae", "Secoviridae"):
        family = ""
    # 证据层勾选：seq 默认开，hmm/cdd/bfvd 可选；酶切分段开关
    _raw = (request.form.get("layers") or request.args.get("layers") or "")
    if _raw:
        layers = _parse_layers(_raw)
    else:
        layers = [k[3:] for k in ("ly_seq", "ly_hmm", "ly_cdd", "ly_bfvd")
                  if request.form.get(k) or request.args.get(k)]
        layers = [x for x in layers if x in ALLOWED_LAYERS] or ["seq"]
    _seg = str(request.form.get("segments") or request.args.get("segments")
               or "").lower()
    segments = _seg in ("1", "on", "true", "yes")
    return table_id, min_aa, starts or "ATG", mode, family, layers, segments


@app.route("/submit", methods=["POST"])
def submit():
    wants_json = _wants_json()
    denied = _quota_gate(wants_json)
    if denied:
        return denied
    text, filename, _is_upload = _read_submission()
    (table_id, min_aa, starts, mode, family,
     layers, segments) = _form_options()
    if not (text or "").strip():
        return _submit_error("Empty submission: paste a FASTA/GenBank sequence "
                             "or choose a file.", 400)
    fmt = _detect_format(filename, text)
    if fmt == "unknown":
        return _submit_error(
            "Unrecognised input: expected FASTA (starting with '>') or GenBank "
            "(starting with 'LOCUS').", 400)
    try:
        with ORF_JOB_SEM:
            with pvdb_sso.job_lease("orfann", _sso_owner()):
                meta = run_job(text, fmt, table_id=table_id, min_aa=min_aa,
                               starts=starts, mode=mode, family=family,
                               layers=layers, segments=segments,
                               title=("Upload · %s" % (filename or "pasted sequence")))
    except ValueError as exc:
        return _submit_error(str(exc), 400)
    except Exception as exc:  # pragma: no cover - defensive
        traceback.print_exc()
        return _submit_error("Pipeline error: %s" % exc, 500)
    if wants_json:
        # 同页提交：前端拿到地址后把 /genome/<job> 正文注入当前页。
        return jsonify({"ok": True, "job": meta["job"],
                        "url": u("genome_page", key=meta["job"]),
                        "title": meta.get("title", ""),
                        "genomes": len(meta.get("genomes") or []),
                        "n_orfs": meta.get("n_orfs", 0),
                        "n_gene_calls": meta.get("n_gene_calls", 0),
                        "elapsed_s": meta.get("elapsed_s", 0),
                        "annotation": meta.get("annotation", {})})
    return redirect(u("genome_page", key=meta["job"]), code=303)


def _submit_error(message, code):
    if _wants_json():
        return jsonify({"ok": False, "error": message}), code
    demo = load_demo_set()
    return render_template("index.html", active="index", demo=demo,
                           jobs=[], n_jobs=len(_job_dirs()),
                           lite_meta=LITE.meta(),
                           ref_meta=load_reference_meta(),
                           dark=load_dark_matter(),
                           full_refs=full_annotate.n_reference_seqs(),
                           has_reference=reference_available(),
                           plant_refs=pvdb_ref_count(),
                           plant_available=pvdb_state()[0],
                           error=message), code


# ── JSON API ────────────────────────────────────────────────────────────────
def _row_json(row):
    out = OrderedDict()
    for c in ORF_COLS:
        out[c] = row.get(c, "")
    for c in ORF_EXTRA_COLS:
        if row.get(c):
            out.setdefault(c, row.get(c))
    out["is_gene_call"] = bool(row.get("is_gene_call"))
    out["function_class"] = row.get("function_class")
    for k, v in (row.get("extra_cols") or {}).items():
        out.setdefault(k, v)
    return out


def _set_json(s, genomes=None, rows_limit=None, offset=0, set_name="calls"):
    genomes = genomes if genomes is not None else list(s.genomes.values())
    payload = OrderedDict()
    payload["key"] = s.key
    payload["title"] = s.title
    payload["origin"] = s.origin
    payload["created"] = s.created
    payload["notes"] = s.notes
    payload["n_genomes"] = len(genomes)
    payload["genomes"] = []
    for g in genomes:
        rows = g["rows"]
        if set_name == "calls":
            rows = [r for r in rows if r.get("is_gene_call")]
        total = len(rows)
        page = rows[offset:offset + rows_limit] if rows_limit else rows
        payload["genomes"].append(OrderedDict([
            ("id", g["id"]),
            ("length", g["length"]),
            ("desc", g.get("desc") or ""),
            ("source", g.get("source") or ""),
            ("n_orfs", len(g["rows"])),
            ("n_calls", sum(1 for r in g["rows"] if r.get("is_gene_call"))),
            ("n_annotated", sum(1 for r in g["rows"]
                                if (r.get("canonical_function") or "").strip())),
            ("set", set_name),
            ("returned", len(page)),
            ("total", total),
            ("rows", [_row_json(r) for r in page]),
        ]))
    payload["summary"] = _summarise([r for g in genomes for r in g["rows"]])
    payload["summary"]["tiers"] = list(payload["summary"]["tiers"])
    payload["summary"]["functions"] = list(payload["summary"]["functions"])
    payload["summary"]["classes"] = list(payload["summary"]["classes"])
    payload["summary"]["n_sources"] = dict(payload["summary"]["n_sources"])
    return payload


@app.route("/api/stats")
def api_stats():
    s = load_demo_set()
    demo_payload = None
    if s is not None:
        demo_payload = {
            "key": s.key, "title": s.title,
            "run_dir": s.extra.get("run_dir_rel"),
            "n_genomes": len(s.genomes), "n_orfs": s.n_rows,
            "n_calls": s.n_calls, "n_annotated": s.n_annotated,
            "genomes": [{"id": g["id"], "length": g["length"],
                         "n_orfs": len(g["rows"]),
                         "n_calls": sum(1 for r in g["rows"] if r.get("is_gene_call"))}
                        for g in s.genomes.values()],
        }
    return jsonify({
        "module": "src/db_builder/orf_annotation",
        "data_mode": "real" if s is not None else "missing-demo",
        "demo": demo_payload,
        "jobs": [{"key": j.key, "title": j.title, "created": j.created,
                  "n_genomes": len(j.genomes), "n_orfs": j.n_rows,
                  "n_calls": j.n_calls} for j in list_datasets()
                 if j.origin == "job" and _can_read_set(j)],
        "lite_ref": LITE.meta(),
        "contract": {"columns": ORF_COLS, "extra_columns": ORF_EXTRA_COLS,
                     "is_gene_call_fallback":
                         "tier not in ('', 'none', 'E0_unannotated')"},
    })


@app.route("/api/genomes")
def api_genomes():
    out = []
    for s in list_datasets():
        if not _can_read_set(s):
            continue
        for gid, g in s.genomes.items():
            out.append({
                "set": s.key, "origin": s.origin, "genome": gid,
                "length": g.get("length") or 0,
                "n_orfs": len(g["rows"]),
                "n_calls": sum(1 for r in g["rows"] if r.get("is_gene_call")),
                "n_annotated": sum(1 for r in g["rows"]
                                   if (r.get("canonical_function") or "").strip()),
                "url": u("genome_page", key=(s.key if s.origin == "job" else gid)),
            })
    return jsonify({"n": len(out), "genomes": out})


@app.route("/api/genome/<path:key>")
def api_genome(key):
    s, gid = find_set(key)
    if s is None:
        return jsonify({"error": "unknown genome or job", "key": key}), 404
    if not _can_read_set(s):
        return jsonify({"error": "forbidden", "key": key}), 403
    set_name = request.args.get("set", "all")
    if set_name not in ("all", "calls"):
        set_name = "all"
    try:
        limit = int(request.args.get("limit") or 0)
        offset = max(0, int(request.args.get("offset") or 0))
    except ValueError:
        limit, offset = 0, 0
    genomes = [g for g in s.genomes.values() if not gid or g["id"] == gid]
    payload = _set_json(s, genomes=genomes, rows_limit=(limit or None),
                        offset=offset, set_name=set_name)
    if request.args.get("svg"):
        payload["svg"] = {
            g["id"]: build_map_svg(
                g, (g["rows"] if set_name == "all"
                    else [r for r in g["rows"] if r.get("is_gene_call")])
                or g["rows"], set_name=set_name,
                reference=(getattr(s, "origin", "") == "reference"))[0]
            for g in genomes}
    return jsonify(payload)


@app.route("/api/map/<path:key>")
def api_map(key):
    s, gid = find_set(key)
    if s is None:
        return jsonify({"error": "unknown genome or job", "key": key}), 404
    if not _can_read_set(s):
        return jsonify({"error": "forbidden", "key": key}), 403
    set_name = request.args.get("set", "calls")
    if set_name not in ("all", "calls"):
        set_name = "calls"
    out = {}
    for g in s.genomes.values():
        if gid and g["id"] != gid:
            continue
        rows = g["rows"]
        if set_name == "calls":
            rows = [r for r in rows if r.get("is_gene_call")] or rows
        svg, meta = build_map_svg(
            g, rows, set_name=set_name,
            reference=(getattr(s, "origin", "") == "reference"))
        out[g["id"]] = {"svg": svg, "meta": meta}
    return jsonify({"key": s.key, "set": set_name, "maps": out})


@app.route("/api/orf/<path:orf_id>")
def api_orf(orf_id):
    s, gid, row = find_orf(orf_id)
    if row is None:
        return jsonify({"error": "unknown ORF", "orf_id": orf_id}), 404
    if not _can_read_set(s):
        return jsonify({"error": "forbidden", "orf_id": orf_id}), 403
    view = _orf_view(row, s.genomes[gid],
                     reference=(getattr(s, "origin", "") == "reference"))
    return jsonify({
        "orf": _row_json(row),
        "set": s.key,
        "genome": gid,
        "genome_length": view["genome_length"],
        "protein": view["protein"],
        "domains": view["domains"],
        "evidence": [{"label": l, "value": v} for l, v in view["evidence"]],
        "links": view["links"],
        "url": u("orf_page", orf_id=orf_id),
    })


@app.route("/api/demo3")
def api_demo3():
    s = load_demo_set()
    if s is None:
        return jsonify({"error": "demo output not found",
                        "looked_for": "tests/demo3/run*/orfs_annotated.tsv"}), 404
    set_name = request.args.get("set", "all")
    payload = _set_json(s, set_name=set_name if set_name in ("all", "calls") else "all")
    payload["run_dir"] = s.extra.get("run_dir_rel")
    payload["annotated_table"] = s.extra.get("annotated_table")
    return jsonify(payload)


@app.route("/api/bench")
def api_bench():
    ctx = bench_page_context()
    return jsonify({"present": ctx["present"], "source": ctx["path"],
                    "mtime": ctx["mtime"], "headlines": ctx["headlines"],
                    "src/web/site": ctx["src/web/site"]})


@app.route("/api/lite-ref")
def api_lite_ref():
    meta = LITE.meta()
    meta["tsv"] = os.path.relpath(lite_annotate.REF_TSV, ROOT).replace("\\", "/")
    meta["faa"] = os.path.relpath(lite_annotate.REF_FAA, ROOT).replace("\\", "/")
    try:
        size = os.path.getsize(lite_annotate.REF_FAA)
    except OSError:
        size = 0
    meta["faa_bytes"] = size
    return jsonify(meta)


@app.route("/api/submit", methods=["POST"])
def api_submit():
    denied = _quota_gate(True)
    if denied:
        return denied
    text, filename, _ = _read_submission()
    payload = request.get_json(silent=True) or {}
    table_id = int(payload.get("table", 1) or 1)
    min_aa = int(payload.get("min_aa", 30) or 30)
    starts = payload.get("starts", "ATG,GTG,TTG") or "ATG,GTG,TTG"
    mode = str(payload.get("mode", "") or "")
    if mode not in ("fast", "full", "plant"):
        mode = ""
    family = str(payload.get("family", "") or "").strip()
    if family not in ("", "Potyviridae", "Secoviridae"):
        family = ""
    layers = _parse_layers(payload.get("layers"))
    segments = bool(payload.get("segments", True))
    try:
        table_id = int(table_id)
        min_aa = int(min_aa)
    except (TypeError, ValueError):
        return jsonify({"error": "table/min_aa must be integers"}), 400
    if table_id not in orf_finder.TABLES:
        return jsonify({"error": "unsupported genetic code"}), 400
    fmt = _detect_format(filename, text)
    if fmt == "unknown":
        return jsonify({"error": "unrecognised input format"}), 400
    try:
        with ORF_JOB_SEM:
            with pvdb_sso.job_lease("orfann", _sso_owner()):
                meta = run_job(text, fmt, table_id=table_id, min_aa=min_aa,
                               starts=str(starts), mode=str(mode), family=family,
                               layers=layers, segments=segments,
                               title=payload.get("title") or ("API upload · %s"
                                                              % (filename or "sequence")))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"job": meta["job"], "genomes": meta["genomes"],
                    "n_orfs": meta["n_orfs"],
                    "annotation": meta["annotation"],
                    "url": u("genome_page", key=meta["job"])}), 201


# ── AUTO-INGEST (自动收录) ──────────────────────────────────────────────────
# Additive only: the 19-column ORF contract and every route above are untouched.
# Quarantine -> auto_triage -> explicit promotion; the policy and the monthly
# hand-off live in ingest.py / INGEST.md.  `cds_annot.tsv` is never written here.
def _ingest():
    """Import ingest.py lazily so a deploy that ships only app.py still serves."""
    import importlib
    mod = sys.modules.get("ingest")
    if mod is None:
        mod = importlib.import_module("ingest")
    return mod


def _client_ip():
    """Advisory submitter address (nginx sets X-Real-IP; XFF is client-editable)."""
    real = (request.headers.get("X-Real-IP") or "").strip()
    if real:
        return real
    fwd = request.headers.get("X-Forwarded-For") or ""
    if fwd:
        return fwd.split(",")[0].strip()
    return (request.remote_addr or "").strip()


def _wants_json():
    return (request.is_json or request.args.get("format") == "json"
            or "application/json" in (request.headers.get("Accept") or ""))


def _confirmed():
    value = request.form.get("confirm") or request.args.get("confirm") or ""
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        value = payload.get("confirm", value)
    return str(value).strip().lower() in ("1", "yes", "true", "on")


def _admin_guard():
    """Gate the curation write API behind a shared admin token.

    2026-11-23 review fix: promote/reject/collect were callable by anyone
    (the confirm=yes check is attacker-controlled in the same request), so a
    third-party page could forge a POST that writes fabricated sequences into
    the curated submissions_promoted.tsv/.faa that feeds the database.
    Set ORFANN_ADMIN_TOKEN (e.g. in the systemd unit or nginx env) to enable;
    when unset the endpoints fail closed with 503.
    """
    expected = (os.environ.get("ORFANN_ADMIN_TOKEN") or "").strip()
    if not expected:
        return 503, "curation write API disabled: ORFANN_ADMIN_TOKEN is not set"
    given = (request.headers.get("X-Admin-Token") or "").strip()
    if not given and request.is_json:
        payload = request.get_json(silent=True) or {}
        if isinstance(payload, dict):
            given = (payload.get("admin_token") or "").strip()
    if not given:
        given = (request.form.get("admin_token") or "").strip()
    if not given or not secrets.compare_digest(given, expected):
        return 403, "admin token missing or wrong"
    return None


def _ids_from_request():
    ids = []
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        raw = payload.get("ids") or payload.get("id") or []
        if isinstance(raw, str):
            raw = re.split(r"[,\s]+", raw)
        for x in raw:
            ids.append(str(x))
    ids.extend(request.form.getlist("ids"))
    for key in ("ids", "id"):
        value = request.form.get(key)
        if value:
            ids.extend(re.split(r"[,\s]+", value))
    out = []
    for sid in ids:
        sid = (sid or "").strip()
        if sid and sid not in out:
            out.append(sid)
    return out


def _submissions_context(status="pending", novelty="", error=""):
    ing = _ingest()
    if str(status).lower() == "all":
        status = ""
    rows, total = ing.list_submissions(status=status or None,
                                       novelty=novelty or None, limit=300)
    return {"active": "submissions", "rows": rows, "total": total,
            "summary": ing.status_summary(), "status": status or "all",
            "novelty": novelty or "", "error": error,
            "submissions_path": ing.SUBMISSIONS,
            "promoted_path": ing.PROMOTED}


@app.route("/submissions")
def submissions_page():
    try:
        ctx = _submissions_context(request.args.get("status", "pending"),
                                   request.args.get("novelty", ""))
    except Exception as exc:                          # pragma: no cover
        traceback.print_exc()
        return render_template("submissions.html", active="submissions",
                               rows=[], total=0, summary={"status": {},
                                                          "novelty": {}},
                               status="all", novelty="",
                               error="ingest.py unavailable: %s" % exc,
                               submissions_path="", promoted_path=""), 503
    ctx["msg"] = request.args.get("msg", "")
    return render_template("submissions.html", **ctx)


@app.route("/api/submissions")
def api_submissions():
    ing = _ingest()
    status = request.args.get("status", "")
    novelty = request.args.get("novelty", "")
    try:
        limit = int(request.args.get("limit") or 100)
        offset = int(request.args.get("offset") or 0)
    except ValueError:
        return jsonify({"error": "limit/offset must be integers"}), 400
    rows, total = ing.list_submissions(status=status or None,
                                       novelty=novelty or None,
                                       limit=max(1, min(5000, limit)),
                                       offset=max(0, offset))
    return jsonify({"total": total, "returned": len(rows), "offset": offset,
                    "limit": limit, "summary": ing.status_summary(),
                    "rows": rows})


@app.route("/api/job/<path:job_id>/collect", methods=["POST"])
def api_job_collect(job_id):
    denied = _admin_guard()
    if denied:
        return jsonify({"error": denied[1]}), denied[0]
    try:
        ing = _ingest()
    except Exception as exc:
        return jsonify({"error": "ingest.py unavailable: %s" % exc}), 503
    payload = (request.get_json(silent=True) or {}) if request.is_json else {}
    dry = str(request.args.get("dry_run", payload.get("dry_run", ""))).lower()
    triage = str(request.args.get("triage", payload.get("triage", "1"))).lower()
    dry = dry in ("1", "true", "yes", "on")
    triage = triage not in ("0", "false", "no", "off")
    try:
        res = ing.collect_job(job_id, submitter_ip=_client_ip(), commit=not dry)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404
    except Exception as exc:                          # pragma: no cover
        traceback.print_exc()
        return jsonify({"error": "collect failed: %s" % exc}), 500
    out = {"job": job_id, "dry_run": dry, "collect": res}
    if triage and not dry:
        out["triage"] = ing.auto_triage()
    if request.form.get("redirect") and not request.is_json:
        # the genome-page button is a plain form post: go back to the queue
        tri = out.get("triage") or {}
        msg = ("collected %d new / %d duplicate; triage: %d accepted, "
               "%d rejected, %d pending"
               % (res.get("n_new", 0), res.get("n_duplicate", 0),
                  tri.get("auto_accepted", 0), tri.get("auto_rejected", 0),
                  tri.get("still_pending", 0)))
        return redirect(u("submissions_page", msg=msg), code=303)
    return jsonify(out)


@app.route("/api/submissions/<path:sid>/promote", methods=["POST"])
def api_submission_promote(sid):
    denied = _admin_guard()
    if denied:
        return jsonify({"error": denied[1]}), denied[0]
    ing = _ingest()
    if not _confirmed():
        return jsonify({"error": "promotion must be confirmed (confirm=yes)"}), 400
    note = request.form.get("note") or ""
    if request.is_json:
        note = (request.get_json(silent=True) or {}).get("note", note)
    res = ing.promote([sid], reviewed_by=_client_ip() or "web", note=note)
    if _wants_json():
        return jsonify({"submission_id": sid, "result": res})
    if res.get("missing"):
        return redirect(u("submissions_page", msg="not found: %s" % sid),
                        code=303)
    return redirect(u("submissions_page",
                      msg="promoted %s" % sid), code=303)


@app.route("/api/submissions/<path:sid>/reject", methods=["POST"])
def api_submission_reject(sid):
    denied = _admin_guard()
    if denied:
        return jsonify({"error": denied[1]}), denied[0]
    ing = _ingest()
    if not _confirmed():
        return jsonify({"error": "rejection must be confirmed (confirm=yes)"}), 400
    reason = request.form.get("reason") or ""
    if request.is_json:
        reason = (request.get_json(silent=True) or {}).get("reason", reason)
    res = ing.reject([sid], reason=reason, reviewed_by=_client_ip() or "web")
    if _wants_json():
        return jsonify({"submission_id": sid, "result": res})
    return redirect(u("submissions_page", msg="rejected %s" % sid), code=303)


@app.route("/api/submissions/promote", methods=["POST"])
def api_submissions_promote_bulk():
    denied = _admin_guard()
    if denied:
        return jsonify({"error": denied[1]}), denied[0]
    ing = _ingest()
    if not _confirmed():
        return jsonify({"error": "promotion must be confirmed (confirm=yes)"}), 400
    ids = _ids_from_request()
    if not ids:
        return jsonify({"error": "no submission ids selected"}), 400
    note = request.form.get("note") or ""
    res = ing.promote(ids, reviewed_by=_client_ip() or "web", note=note)
    if _wants_json():
        return jsonify({"ids": ids, "result": res})
    return redirect(u("submissions_page",
                      msg="promoted %d/%d" % (res["promoted"], len(ids))),
                    code=303)


@app.route("/api/submissions/reject", methods=["POST"])
def api_submissions_reject_bulk():
    denied = _admin_guard()
    if denied:
        return jsonify({"error": denied[1]}), denied[0]
    ing = _ingest()
    if not _confirmed():
        return jsonify({"error": "rejection must be confirmed (confirm=yes)"}), 400
    ids = _ids_from_request()
    if not ids:
        return jsonify({"error": "no submission ids selected"}), 400
    reason = request.form.get("reason") or ""
    res = ing.reject(ids, reason=reason, reviewed_by=_client_ip() or "web")
    if _wants_json():
        return jsonify({"ids": ids, "result": res})
    return redirect(u("submissions_page",
                      msg="rejected %d/%d" % (res["rejected"], len(ids))),
                    code=303)


# ── main ────────────────────────────────────────────────────────────────────
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    host = os.environ.get("ORFANN_HOST", "127.0.0.1")
    port = int(os.environ.get("ORFANN_PORT", "8160"))
    debug = "--debug" in argv
    sys.stderr.write(
        "src/db_builder/orf_annotation app · http://%s:%d/ · data=%s · lite-ref=%s (%d refs)\n"
        % (host, port, DATA_MODE, LITE.backend, len(LITE.rows)))
    if DEMO is not None:
        sys.stderr.write("demo: %s · %d genomes · %d ORFs\n"
                         % (DEMO.extra.get("run_dir_rel"), len(DEMO.genomes),
                            DEMO.n_rows))
    else:
        sys.stderr.write("demo: MISSING (tests/demo3/run*/orfs_annotated.tsv)\n")
    app.run(host=host, port=port, debug=debug, threaded=True, use_reloader=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())

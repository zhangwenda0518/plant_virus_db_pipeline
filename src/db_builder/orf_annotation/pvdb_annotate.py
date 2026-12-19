#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pvdb_annotate.py -- run the plant-virus PVDB against query proteins and
decide ONE final annotation per query (sequence / HMM / CDD evidence merged).

PVDB layout it expects (built by src/db_builder/build_databases/pvdb_build/build_pvdb.py):

    <db>/seq/pvdb-v1.0.prot.faa|.dmnd
    <db>/hmm/pvdb-v1.0.pfam.hmm | .vog.hmm | .vfam.hmm  (+ .h3* pressed)
    <db>/hmm/pvdb-v1.0.pfamviral.hmm | .profilehmm.hmm | .rvdbaux.hmm
                                                       (2026-12-15 PVDB 新增层，可选)
    <db>/meta/pvdb-v1.0.sign2func.tsv                  (signature → function_text)
    <db>/meta/pvdb-v1.0.profile_models.tsv             (自定义 profilehmm model → product)
    <db>/meta/pvdb-v1.0.hmm_refz.tsv (layer,full_models,kept_models) 每源 E 值校准
    <db>/cdd/pvdb-v1.0.cdd                               (mmseqs profile db)
    <db>/meta/pvdb-v1.0.manifest.json
    <db>/meta/pvdb-v1.0.proteins.tsv
    <db>/meta/pvdb-v1.0.model_support.tsv

Final-call cascade (one row per query)
    1. 序列同源 (DIAMOND vs pvdb prot)     pident>=40 & qcov>=60  -> 用参考蛋白的功能名
       pident>=90 high / >=50 medium / else low
    2. HMM 结构域 (Pfam/VOG/VFAM)          i-E<=1e-3 & 覆盖>=0.5  -> 用域的功能名
    3. CDD 结构域 (mmseqs profile)         i-E<=1e-3             -> 用域的功能名
    4. 都没有                                  -> uncharacterized（保留 domains 列）
    冲突：序列名与域名的功能不同 -> conflict=1，采用序列名，另一个进 evidence 列。

分段证据（seg_method 标注来源，互不覆盖）
    0. projection      参考多聚蛋白切点投影；档位阈值由 --proj-profile 选择：
                         strict   strong >=80/>=90，mid >=60/>=80（宁可少投影）
                         balanced strong >=70/>=80，mid >=50/>=70（默认）
                         recall   strong >=60/>=70，mid >=40/>=60（尽量投影）
                       strong 档直接采用；mid 档（projection+motif）逐边界要求
                       ±10 aa 内有 Q|X（或 snap 移动了位置），保留 >=2 条才采用，
                       否则回退 motif
    1. homology        segment_orfs 用成熟蛋白 HSP 贪心切段
    2. cleavage_motif  potyviral Q|X log-odds 酶切模型（weak 档的唯一投影路径）
    投影需要 <db>/meta/pvdb-v1.0.ref_cuts.tsv；文件缺失时完全不启用。
    PVDB_PROJ_MODE=off 关闭全部投影（等价于没有 ref_cuts 表的旧行为）。
    PVDB_PROJ_PROFILE=strict|balanced|recall 选档；显式设置的 4 个阈值环境变量
    （PVDB_PROJ_STRONG_PIDENT/_QCOV、PVDB_PROJ_MID_PIDENT/_QCOV）优先于 profile。
    同目录有 global_align.py 时优先用全局比对映射切点，失败回退线性缩放。
    输出在原有 10 列后追加 cs_support / cs_conf（投影支撑切点数 / 最小 pident）。

用法
    python3 pvdb_annotate.py report   --db <db> --out pvdb_report.html
    python3 pvdb_annotate.py annotate --db <db> --query q.faa --out prefix
    python3 pvdb_annotate.py annotate --db <db> --query q.faa --out prefix \
        --proj-profile recall
    python3 pvdb_annotate.py selftest        # 三档 profile 的 tier 判定表
"""
from __future__ import annotations

import argparse
import collections
import csv
import html
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

NAME = "pvdb"
VERSION = "v1.0"

#: segment_orfs：同目录，用来把多聚蛋白按同源证据切成成熟产物
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import segment_orfs
except Exception:            # pragma: no cover - 可选依赖
    segment_orfs = None
F = lambda layer, ext: "%s-%s.%s.%s" % (NAME, VERSION, layer, ext)
#: 库版本目录按需命名时可用 PVDB_VERSION=v1.2-ie1e-3 覆盖（默认 v1.0 文件名布局）。
VERSION = os.environ.get("PVDB_VERSION", VERSION)

#: 判定阈值
SEQ_MIN_PID = 40.0
SEQ_MIN_QCOV = 60.0
SEQ_HIGH_PID = 90.0
SEQ_MED_PID = 50.0
HMM_MAX_IE = 1e-3
HMM_MIN_COV = 0.5
#: E 值校准：hmmscan 的 E = P x Z（库内模型数）。v1.2 起 HMM 子集按 i-E<=1e-2
#: 裁剪到 1,027 个模型（全量 6,538），Z 变小会让同一命中「变显著」；
#: 这里把 Z 钉回全量模型数，保证域判定与全量库逐条一致（PVDB_HMM_REF_Z 可覆盖）。
HMM_REF_Z = int(os.environ.get("PVDB_HMM_REF_Z", "6538"))
#: 每源 REF_Z：裁剪子集的 E = P×Z 里 Z 必须钉回各自**全库**模型数，否则同一
#: 命中在精简库里会「变显著」。pfam/vog/vfam 沿用全局 HMM_REF_Z（与既有行为
#: 一致）；三个新源（virbot/rdrpcatch/rvdbp）优先级：环境变量
#: PVDB_HMM_REF_Z_<大写层名> > meta/pvdb-<V>.hmm_refz.tsv > HMM_REF_Z 兜底。
#: 精确值由构建时写进该表（full_models 列）；新层未列在表时沿用 HMM_REF_Z。
HMM_REF_ZS = {}
#: 扩展 HMM 层（2026-12-15 PVDB-merged）：Pfam-viral、自定义 profileHMM、RVDB 辅助模型。
#: 缺文件时自动跳过，不影响原有 pfam/vog/vfam 行为。
EXTRA_HMM_LAYERS = ("pfamviral", "profilehmm", "rvdbaux")


def load_refz(db):
    """读 meta/pvdb-<V>.hmm_refz.tsv -> {layer: full_models}；文件缺失返回 {}。"""
    out = {}
    path = os.path.join(db, "meta", F("hmm_refz", "tsv"))
    if not os.path.isfile(path):
        return out
    with io.open(path, encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            k = (r.get("layer") or "").strip()
            try:
                v = int(r.get("full_models") or 0)
            except (TypeError, ValueError):
                continue
            if k and v > 0:
                out[k] = v
    return out


def _ref_z(layer, refz=None):
    """每源 REF_Z 解析：env > refz 表 > 每源默认 > 全局 HMM_REF_Z。"""
    up = layer.upper()
    raw = (os.environ.get("PVDB_HMM_REF_Z_" + up) or "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    v = (refz or {}).get(layer) or HMM_REF_ZS.get(layer) or HMM_REF_Z
    return v
BFVD_MAX_IE = 1e-3
CDD_MAX_IE = 1e-3

#: 域层顺序（可用环境变量切换做 A/B）：默认 序列 -> BFVD -> HMM -> CDD
ORDER = [x.strip() for x in os.environ.get("PVDB_ORDER", "bfvd,hmm").split(",") if x.strip()]

UNINFORMATIVE = {
    "", "hypothetical protein", "unknown protein", "uncharacterized protein",
    "putative uncharacterized protein", "putative protein", "protein",
    "predicted protein", "orf", "unnamed protein product", "conserved protein",
    "refseq hypothetical protein", "pseudoprotein",
}


# ---------------------------------------------------------------- helpers
def _env_float(name, default):
    """环境变量里的浮点阈值；缺失或非法时用默认值（模块导入时求值）。"""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return float(default)
    try:
        return float(raw)
    except ValueError:
        return float(default)


def _env_int(name, default):
    """环境变量里的整数阈值；缺失或非法时用默认值（模块导入时求值）。"""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return int(default)
    try:
        return int(raw)
    except ValueError:
        return int(default)


def find_blast_db(db):
    """makeblastdb 建库产物（pvdb_blast.pin/.phr/.psq）的路径；没有返回 ""。

    兼容两种放置方式：<db>/pvdb_blast（线上精简库）与
    <db>/seq/pvdb_blast（与 fasta 放一起）。
    """
    for base in (os.path.join(db, "pvdb_blast"),
                 os.path.join(db, "seq", "pvdb_blast")):
        if any(os.path.isfile(base + ext) for ext in (".pin", ".phr", ".psq")):
            return base
    return ""


def paths(db):
    return {
        "prot_faa": os.path.join(db, "seq", F("prot", "faa")),
        "prot_dmnd": os.path.join(db, "seq", F("prot", "dmnd")),
        "prot_blast": find_blast_db(db),
        "pfam": os.path.join(db, "hmm", F("pfam", "hmm")),
        "vog": os.path.join(db, "hmm", F("vog", "hmm")),
        "vfam": os.path.join(db, "hmm", F("vfam", "hmm")),
        # 2026-12-15 PVDB-merged 新增 HMM 层（缺文件自动跳过）
        "pfamviral": os.path.join(db, "hmm", F("pfamviral", "hmm")),
        "profilehmm": os.path.join(db, "hmm", F("profilehmm", "hmm")),
        "rvdbaux": os.path.join(db, "hmm", F("rvdbaux", "hmm")),
        "sign2func": os.path.join(db, "meta", F("sign2func", "tsv")),
        "profile_models": os.path.join(db, "meta", F("profile_models", "tsv")),
        "cdd": os.path.join(db, "cdd", "%s-%s.cdd" % (NAME, VERSION)),
        "bfvd": os.path.join(db, "bfvd", "%s-%s.bfvd" % (NAME, VERSION)),
        "bfvd_names": os.path.join(db, "meta", F("bfvd_names", "tsv")),
        "bfvd_meta": os.path.join(db, "meta", F("bfvd_metadata", "tsv")),
        "manifest": os.path.join(db, "meta", F("manifest", "json")),
        "proteins": os.path.join(db, "meta", F("proteins", "tsv")),
        "support": os.path.join(db, "meta", F("model_support", "tsv")),
    }


def informative(text):
    t = (text or "").strip()
    return bool(t) and t.lower() not in UNINFORMATIVE and "hypothetical" not in t.lower() \
        and "uncharacterized" not in t.lower()


def read_tsv(path, key="id"):
    out = {}
    if not os.path.isfile(path):
        return out
    with io.open(path, encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            k = (r.get(key) or "").strip()
            if k:
                out[k] = r
    return out


def read_fasta(path):
    seqs, cur, buf = {}, None, []
    with io.open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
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


def write_fasta(seqs, path, width=60):
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        for k, v in seqs.items():
            fh.write(">%s\n" % k)
            for i in range(0, len(v), width):
                fh.write(v[i:i + width] + "\n")


# ---------------------------------------------------------------- evidence
def seq_backend(p):
    """序列层后端 -> (backend, exe)；无法搜索时返回 ("", "")。

    选择顺序：PVDB_SEQ_BACKEND=auto（默认）先看 DIAMOND（可执行 + .dmnd 存在），
    否则用 BLAST+ blastp（可执行 + makeblastdb 的 pvdb_blast 存在）。
    显式 diamond / blastp 时只试指定后端，缺失就返回空，由调用方降级。
    """
    want = (os.environ.get("PVDB_SEQ_BACKEND") or "auto").strip().lower()
    diamond = shutil.which("diamond") or os.path.expanduser("~/biosoft/binary/diamond")
    diamond_ok = bool(diamond) and os.path.isfile(diamond) \
        and os.access(diamond, os.X_OK) and os.path.isfile(p.get("prot_dmnd") or "")
    blastp = shutil.which("blastp") or ""
    blast_ok = bool(blastp) and bool(p.get("prot_blast"))
    if want == "diamond":
        return ("diamond", diamond) if diamond_ok else ("", "")
    if want == "blastp":
        return ("blastp", blastp) if blast_ok else ("", "")
    if diamond_ok:
        return "diamond", diamond
    if blast_ok:
        return "blastp", blastp
    return "", ""


def layer_state(p):
    backend, _exe = seq_backend(p)
    return {
        "seq": bool(backend),
        "seq_backend": backend,
        "hmm_pfam": os.path.isfile(p["pfam"]),
        "hmm_vog": os.path.isfile(p["vog"]),
        "hmm_vfam": os.path.isfile(p["vfam"]),
        "hmm_pfamviral": os.path.isfile(p["pfamviral"]),
        "hmm_profilehmm": os.path.isfile(p["profilehmm"]),
        "hmm_rvdbaux": os.path.isfile(p["rvdbaux"]),
        "bfvd": os.path.isfile(p["bfvd"]),
        "cdd": os.path.isfile(p["cdd"]),
    }


def run_seq(p, qfa, workdir, threads=4, max_targets=25):
    """序列同源 -> {qid: [ {target,pident,qcov,evalue,bitscore,...} ]}。

    后端自动选择：有 DIAMOND 与 .dmnd 时用 diamond blastp；否则用 BLAST+
    blastp 对 makeblastdb 建的 pvdb_blast 库搜索（线上无 diamond 的环境）。
    两者输出同一 11 列格式，解析逻辑共用。
    """
    backend, exe = seq_backend(p)
    if not backend:
        return {}
    out = os.path.join(workdir, "seq.tsv")
    outfmt = ("6 qseqid sseqid pident length qcovhsp evalue bitscore "
              "qstart qend sstart send")
    if backend == "diamond":
        cmd = [exe, "blastp", "--db", p["prot_dmnd"], "--query", qfa,
               "--out", out, "--outfmt", "6", "qseqid", "sseqid", "pident",
               "length", "qcovhsp", "evalue", "bitscore", "qstart", "qend",
               "sstart", "send",
               "--evalue", "1e-3", "--max-target-seqs", str(max_targets),
               "--threads", str(threads), "--quiet"]
    else:
        cmd = [exe, "-query", qfa, "-db", p["prot_blast"], "-out", out,
               "-outfmt", outfmt, "-evalue", "1e-3",
               "-max_target_seqs", str(max_targets),
               "-num_threads", str(threads), "-seg", "no"]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    hits = collections.defaultdict(list)
    with io.open(out, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 7:
                continue
            rec = {"target": f[1], "pident": float(f[2]),
                   "alnlen": int(f[3]), "qcov": float(f[4]),
                   "evalue": float(f[5]), "bitscore": float(f[6])}
            if len(f) >= 9:
                try:
                    rec["qstart"], rec["qend"] = int(f[7]), int(f[8])
                except ValueError:
                    pass
            if len(f) >= 11:
                try:
                    rec["sstart"], rec["send"] = int(f[9]), int(f[10])
                except ValueError:
                    pass
            hits[f[0]].append(rec)
    return hits


def run_hmm(p, qfa, workdir, layers=None, threads=4, refz=None):
    """pyhmmer hmmscan against the PVDB subsets -> ({qid: [domain hits]}, err)

    layers 缺省 = pfam/vog/vfam + EXTRA_HMM_LAYERS（缺文件的层自动跳过）。
    每层 Z 用 _ref_z() 钉回该源全库模型数；命中额外记录查询蛋白上的包络
    坐标（qf/qt），供区域聚类去冗余用。
    """
    if layers is None:
        layers = ("pfam", "vog", "vfam") + EXTRA_HMM_LAYERS
    try:
        import pyhmmer
    except ImportError:
        return {}, "pyhmmer not installed"
    seqs = read_fasta(qfa)
    names = list(seqs)
    alph = pyhmmer.easel.Alphabet.amino()
    hits = collections.defaultdict(list)
    err = None
    for layer in layers:
        path = p[layer]
        if not os.path.isfile(path):
            continue
        try:
            with pyhmmer.plan7.HMMFile(path) as hf:
                hmms = list(hf)
            _acc_of = {}
            for _h in hmms:
                _n = _h.name.decode() if isinstance(_h.name, bytes) else _h.name
                _a = _h.accession
                _acc_of[_n] = (_a.decode() if isinstance(_a, bytes) else (_a or ""))
            with pyhmmer.easel.SequenceFile(qfa, digital=True, alphabet=alph) as sf:
                targets = sf.read_block()
            for name, top in zip(names, pyhmmer.hmmer.hmmscan(
                    targets, hmms, cpus=threads, Z=_ref_z(layer, refz))):
                for hit in top:
                    hname = hit.name.decode() if isinstance(hit.name, bytes) else hit.name
                    mlen = float(getattr(getattr(hit, "hmm", None), "M", 0) or
                                 getattr(hit, "length", 0) or 0)
                    for dom in hit.domains:
                        if not dom.included:
                            continue
                        cov = (dom.env_to - dom.env_from + 1) / max(mlen, 1.0)
                        hits[name].append({"layer": layer, "model": hname,
                                           "acc": _acc_of.get(hname, ""),
                                           "ievalue": float(dom.i_evalue), "cov": cov,
                                           "qf": int(dom.env_from), "qt": int(dom.env_to)})
        except Exception as exc:            # pragma: no cover - env specific
            err = "%s: %s" % (layer, exc)
    return hits, err


def run_cdd(p, qfa, workdir, threads=4):
    mm = shutil.which("mmseqs") or os.path.expanduser("~/biosoft/binary/mmseqs")
    if not os.path.isfile(p["cdd"]):
        return {}
    qdb = os.path.join(workdir, "cddq")
    res = os.path.join(workdir, "cddres")
    subprocess.run([mm, "createdb", qfa, qdb, "-v", "0"], check=True,
                   capture_output=True, text=True)
    subprocess.run([mm, "search", qdb, p["cdd"], res, os.path.join(workdir, "cddtmp"),
                    "--search-type", "1", "-s", "5", "-e", "1e-3", "-v", "0",
                    "--threads", str(threads), "--max-seqs", "25"],
                   check=True, capture_output=True, text=True)
    out = os.path.join(workdir, "cdd.tsv")
    subprocess.run([mm, "convertalis", qdb, p["cdd"], res, out,
                    "--format-output", "query,target,pident,evalue,bits", "-v", "0"],
                   check=True, capture_output=True, text=True)
    hits = collections.defaultdict(list)
    with io.open(out, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 5:
                continue
            hits[f[0]].append({"target": f[1], "model": f[1], "pident": float(f[2]),
                               "ievalue": float(f[3]), "bitscore": float(f[4])})
    return hits


# ---------------------------------------------------------------- decision
def load_bfvd_tables(p):
    """BFVD: model -> entry -> (protein names, organism)。"""
    model2entry = {}
    if os.path.isfile(p["bfvd_meta"]):
        with io.open(p["bfvd_meta"], encoding="utf-8", errors="replace") as fh:
            for line in fh:
                f = line.rstrip("\n").split("\t")
                if len(f) >= 2:
                    m = f[1]
                    model2entry[m[:-4] if m.endswith(".pdb") else m] = f[0]
    names = {}
    if os.path.isfile(p["bfvd_names"]):
        with io.open(p["bfvd_names"], encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                k = (r.get("From") or "").strip()
                if k:
                    names[k] = {"product": r.get("Protein names") or "",
                                "organism": r.get("Organism") or ""}
    return model2entry, names


_TRAIL_BRACKET = re.compile(r"[\(\[].*?[\)\]]$")


def run_bfvd(p, qfa, workdir, threads=4, max_targets=300):
    """mmseqs search vs the BFVD subset -> {qid: [{model,pident,ievalue}]}"""
    if not os.path.isfile(p["bfvd"]):
        return {}
    mm = shutil.which("mmseqs") or os.path.expanduser("~/biosoft/binary/mmseqs")
    qdb = os.path.join(workdir, "bfvdq")
    res = os.path.join(workdir, "bfvdres")
    subprocess.run([mm, "createdb", qfa, qdb, "-v", "0"], check=True,
                   capture_output=True, text=True)
    subprocess.run([mm, "search", qdb, p["bfvd"], res, os.path.join(workdir, "bfvdtmp"),
                    "--search-type", "1", "-s", "7.5", "-e", str(BFVD_MAX_IE), "-v", "0",
                    "--threads", str(threads), "--max-seqs", str(max_targets)],
                   check=True, capture_output=True, text=True)
    out = os.path.join(workdir, "bfvd.tsv")
    subprocess.run([mm, "convertalis", qdb, p["bfvd"], res, out,
                    "--format-output", "query,target,pident,evalue,bits,qstart,qend", "-v", "0"],
                   check=True, capture_output=True, text=True)
    hits = collections.defaultdict(list)
    with io.open(out, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 5:
                continue
            rec = {"target": f[1], "model": f[1], "pident": float(f[2]),
                   "ievalue": float(f[3]), "bitscore": float(f[4])}
            if len(f) >= 7:
                try:
                    rec["qstart"], rec["qend"] = int(f[5]), int(f[6])
                except ValueError:
                    pass
            hits[f[0]].append(rec)
    return hits


def name_from_bfvd(bfvd_hits, model2entry, names, max_ie=BFVD_MAX_IE):
    """BFVD 层：结构域级序列证据，命名取 UniProt Protein names。"""
    best = None
    for h in sorted(bfvd_hits, key=lambda x: x["ievalue"]):
        if h["ievalue"] > max_ie:
            continue
        entry = model2entry.get(h["model"])
        if not entry:
            continue
        rec = names.get(entry) or {}
        fn = _TRAIL_BRACKET.sub("", (rec.get("product") or "")).strip()
        if not informative(fn):
            continue
        hit = dict(h)
        hit["organism"] = rec.get("organism") or ""
        hit["entry"] = entry
        best = (fn, hit)
        break
    return best


def name_from_seq(proteins, hits, exclude_self=None):
    """序列层：取 pident 最高且带功能名的参考蛋白。

    exclude_self: 基准测试时传 query id，命中到自身（target == qid）直接跳过，
    否则 100% 自命中会让"已知蛋白"的召回虚高。
    """
    best = None
    for h in hits:
        if exclude_self and h["target"] == exclude_self:
            continue
        row = proteins.get(h["target"])
        fn = (row or {}).get("canonical_function", "")
        if not informative(fn):
            continue
        if h["pident"] < SEQ_MIN_PID or h["qcov"] < SEQ_MIN_QCOV:
            continue
        if best is None or h["pident"] > best[1]["pident"]:
            best = (fn, h, row)
    return best


def _cluster_regions(domain_hits, min_overlap=0.5):
    """把同一条蛋白上的域命中按包络坐标聚成「区域」，区域去冗余的基本单元。

    两命中重叠长度 >= min_overlap×短包络 → 同区（传递闭包）。有坐标的命中
    参与聚类；无坐标的旧命中各自成区（行为与去冗余之前一致）。
    返回 [(代表命中(区内 i-E 最优), [区内全部命中]), ...]，代表排前。
    """
    withc = [h for h in domain_hits if h.get("qf") is not None and h.get("qt")]
    without = [h for h in domain_hits if h not in withc]
    withc.sort(key=lambda x: (x["qf"], x["qt"]))
    clusters = []                       # [best_hit, [members]]
    for h in withc:
        placed = False
        for c in clusters:
            for m in c[1]:
                ov = min(h["qt"], m["qt"]) - max(h["qf"], m["qf"]) + 1
                if ov > 0 and ov >= min_overlap * min(h["qt"] - h["qf"] + 1,
                                                      m["qt"] - m["qf"] + 1):
                    c[1].append(h)
                    if h["ievalue"] < c[0]["ievalue"]:
                        c[0] = h
                    placed = True
                    break
            if placed:
                break
        if not placed:
            clusters.append([h, [h]])
    out = [(c[0], c[1]) for c in clusters] + [(h, [h]) for h in without]
    out.sort(key=lambda x: x[0]["ievalue"])
    return out


def name_from_domains(sign2func, domain_hits, max_ie, min_cov=None):
    """域层：先按包络聚成区域（同区多源命中只投一票），再投票取多数功能名。

    去冗余：同一区域被 Pfam/VOG/vFam/RdRpCatch/RVDB 多路命中时，只有区内
    i-E 最优者代表该区投票（权重 = -log10(i-E)），其余被吸收——避免同一
    palm 区被 5 个「RdRp」名字重复加权。每个通过阈值的区域把吸收数写进代表
    命中的 region_absorbed 字段，供输出列统计。
    """
    votes = collections.Counter()
    rep = {}
    import math
    for best, members in _cluster_regions(domain_hits):
        if best["ievalue"] > max_ie:
            continue
        if min_cov is not None and best.get("cov", 0) < min_cov:
            continue
        fn = sign2func.get(best["model"], "")
        if not informative(fn):
            continue
        w = max(0.1, -math.log10(max(best["ievalue"], 1e-300)))
        votes[fn] += w
        best = dict(best)
        best["region_absorbed"] = max(0, len(members) - 1)
        if fn not in rep or best["ievalue"] < rep[fn]["ievalue"]:
            rep[fn] = best
    if not votes:
        return None
    fn, _w = votes.most_common(1)[0]
    return fn, rep[fn]


def load_sign2func(path):
    out = {}
    if not os.path.isfile(path):
        return out
    with io.open(path, encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            sig = (r.get("signature") or "").strip()
            if sig:
                fn = (r.get("function_text") or r.get("name") or "").strip()
                fn = re.sub(r"^sp\|[^|]+\|\S+\s+", "", fn)
                if fn:
                    out[sig] = fn
    # 自定义 profileHMM 的 model -> product 映射（2026-12-15 PVDB-merged）
    pm = os.path.join(os.path.dirname(path), "pvdb-v1.0.profile_models.tsv")
    if os.path.isfile(pm):
        with io.open(pm, encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                model = (r.get("model") or "").strip()
                fn = (r.get("product") or "").strip() or (
                    (r.get("product_id") or "").split(":", 1)[-1].strip())
                if model and fn:
                    out.setdefault(model, fn)
    return out


_SYNONYM = [
    # 复制 / 聚合酶
    (r"\breplicase\b|\brna dependent rna polymerase\b|\brd ?rp\b|\bnib\b|\bnia\b",
     "rna directed rna polymerase"),
    (r"\breplication associated protein\b|\brep protein\b|\brepa\b|\bac1\b|\bal1\b|\bc1\b|\brep\b",
     "replication associated protein"),
    (r"\breplication enhancer protein\b|\bren\b|\bac3\b|\bal3\b|\bc3\b", "replication enhancer protein"),
    (r"\btranscriptional activator protein\b|\btrap\b|\bac2\b|\bal2\b|\bc2\b",
     "transcriptional activator protein"),
    # 外壳 / 运动
    (r"\bcoat protein\b|\bcapsid protein\b|\bcp protein\b|\bcp\b|\bav1\b|\bar1\b", "coat protein"),
    (r"\bmovement protein\b|\bmp protein\b|\bmp\b|\bbc1\b|\bbv1\b|\btgbp?\b|\btgb[123]\b",
     "movement protein"),
    (r"\bnuclear shuttle protein\b|\bnsp\b|\bbv1\b", "nuclear shuttle protein"),
    (r"\bcucumovirus coat protein\b|\bcapsid\b", "coat protein"),
    # 多聚蛋白加工产物
    (r"\bgenome polyprotein\b|\bpolyprotein\b|\bpol1\b", "polyprotein"),
    (r"\bhelper component proteinase\b|\bhc pro\b|\bhcpro\b", "helper component proteinase"),
    (r"\bcylindrical inclusion protein\b|\bci protein\b|\bci\b", "cylindrical inclusion protein"),
    (r"\bviral protein genome linked\b|\bvpg\b", "viral protein genome linked"),
    (r"\bp1 protein\b|\bp1\b", "p1 protein"),
    (r"\bp3 protein\b|\bp3\b", "p3 protein"),
    (r"\bp3n pipo\b|\bpipo\b", "pipo"),
    # 结构蛋白 / 其它
    (r"\bcapsid\b", "coat protein"),
    (r"\bmajor coat protein\b|\bminor coat protein\b", "coat protein"),
    (r"\brna silencing suppressor\b|\bsilencing suppressor\b", "rna silencing suppressor"),
    (r"\bnucleocapsid protein\b|\bnucleoprotein\b|\bnp\b", "nucleocapsid protein"),
    (r"\bsingle stranded dna binding protein\b|\bssb\b", "ssdna binding protein"),
    (r"\bhypothetical protein\b|\buncharacterized protein\b", ""),
]


def _norm_fn(s):
    t = (s or "").lower()
    t = re.sub(r"[\(\)\[\],.;:/_\-]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    for pat, rep in _SYNONYM:
        t = re.sub(pat, rep, t)
    return re.sub(r"\s+", " ", t).strip()


def same_function(a, b):
    """两个功能名是否指向同一件事（忽略括号、大小写、词序差异）。"""
    na, nb = _norm_fn(a), _norm_fn(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    stop = {"protein", "putative", "the", "of", "and", "a", "viral"}
    ta = set(na.split()) - stop
    tb = set(nb.split()) - stop
    if not ta or not tb:
        return False
    return len(ta & tb) / min(len(ta), len(tb)) >= 0.5


def decide(seq_hit, hmm_hit, bfvd_hit, cdd_hit):
    """返回 (product, source, tier, confidence, conflict, evidence_str)。

    级联：序列同源 -> HMM(Pfam/VOG/VFAM) -> BFVD(结构域级序列证据) -> CDD -> 无。
    """
    ev = []
    # CDD 库里含 Pfam 来源的模型（pfamXXXXX），与 HMM 层重复，有 HMM 命中时不重复列
    cdd_dup = bool(cdd_hit and hmm_hit and (cdd_hit[1]["model"] or "").lower().startswith("pfam"))
    if cdd_hit and not cdd_dup:
        ev.append("cdd:%s@%.1e" % (cdd_hit[1]["model"], cdd_hit[1]["ievalue"]))
    if bfvd_hit:
        h = bfvd_hit[1]
        ev.append("bfvd:%s@%.1e" % (h["entry"], h["ievalue"]))
    if hmm_hit:
        ev.append("%s:%s@%.1e" % (hmm_hit[1].get("layer", "hmm"), hmm_hit[1]["model"],
                                  hmm_hit[1]["ievalue"]))
    if seq_hit:
        h = seq_hit[1]
        ev.insert(0, "seq:%s@%.1f%%" % (h["target"], h["pident"]))
    if seq_hit:
        fn, h, _row = seq_hit
        pid = h["pident"]
        conf = "high" if pid >= SEQ_HIGH_PID else ("medium" if pid >= SEQ_MED_PID else "low")
        conflict = 1 if ((hmm_hit and not same_function(fn, hmm_hit[0])) or
                         (bfvd_hit and not same_function(fn, bfvd_hit[0]))) else 0
        return fn, "homology", "E4_our_cds_homology", conf, conflict, " | ".join(ev)
    for layer in ORDER:
        if layer == "bfvd" and bfvd_hit:
            fn, h = bfvd_hit
            conf = "high" if h["ievalue"] <= 1e-10 else ("medium" if h["ievalue"] <= BFVD_MAX_IE else "low")
            return fn, "structure", "E6_bfvd", conf, 0, " | ".join(ev)
        if layer == "hmm" and hmm_hit:
            fn, h = hmm_hit
            conf = "high" if h["ievalue"] <= 1e-10 else ("medium" if h["ievalue"] <= HMM_MAX_IE else "low")
            return fn, "domain", "E6_domain", conf, 0, " | ".join(ev)
    if cdd_hit:
        fn, h = cdd_hit
        conf = "high" if h["ievalue"] <= 1e-10 else ("medium" if h["ievalue"] <= CDD_MAX_IE else "low")
        return fn, "domain", "E6_domain_cdd", conf, 0, " | ".join(ev)
    return "", "none", "E0_unannotated", "none", 0, " | ".join(ev)



# ---------------------------------------------------------------- 酶切位点分段
#: potyvirus 型多聚蛋白的加工顺序（N→C），GenBank 常整条注释为 polyprotein
POTY_PRODUCTS = ["P1", "HC-Pro", "P3", "6K1", "CI", "6K2", "VPg", "NIa-Pro", "NIb", "CP"]
_POTY_P1PRIME = set("SGVYATMFLE")      # 切点 Q 之后常见残基
_HYDRO = set("VILAFYMW")


def cleavage_sites(seq, min_gap=20):
    """扫描 potyviral Q|X 切点：P1=Q，P1'∈{S,G,V,Y,A,T,M,F,L,E}，
    Q 前 7 aa 至少 2 个疏水残基（七肽特征）。返回切点位置（1-based，Q 之后）。"""
    sites = []
    for i in range(7, len(seq) - 1):
        if seq[i] != "Q" or seq[i + 1] not in _POTY_P1PRIME:
            continue
        if sum(1 for c in seq[i - 7:i] if c in _HYDRO) < 2:
            continue
        pos = i + 1
        if not sites or pos - sites[-1] >= min_gap:
            sites.append(pos)
    return sites


def potyviral_segments(seq, thr=None):
    """按酶切位点把多聚蛋白切成成熟产物；段数=10 时套用标准加工顺序。

    **加权模型只在位点数 >= _CLEAVE_MIN_SITES（默认 4）时才采用**：位点太少说明
    证据不足，宁可返回空、标注"证据不足"，也不输出错误分段。未加载权重时退回
    裸七肽规则，且仍要求位点数落在 8–10（potyvirus 真实为 9）：裸规则在 3,000 aa
    的 potyvirus 多聚蛋白上会扫出 20–32 个候选位点（中位 20），直接切会把假位点
    当切点。要放开需要先用 GenBank mat_peptide 金标准做校准。

    thr: 传给 weighted_cleavage_sites 的阈值；None 时用 _CLEAVE_THR。
    """
    if len(seq) < 1500:          # potyvirus 多聚蛋白 ~3,000 aa；短序列不是这种结构
        return []
    sites = weighted_cleavage_sites(seq, thr=thr) if _CLEAVE_W else cleavage_sites(seq)
    if _CLEAVE_W:
        if len(sites) < _CLEAVE_MIN_SITES:   # 加权模型：至少切出 min_sites+1 个产物才当作有信息
            return []
    elif not (8 <= len(sites) <= 10):
        return []
    bounds = [0] + sites + [len(seq)]
    if min(bounds[i+1] - bounds[i] for i in range(len(bounds)-1)) < 60:
        return []                # 出现 <60 aa 的"产物"说明位点是噪声
    n = len(bounds) - 1
    names = POTY_PRODUCTS if n == len(POTY_PRODUCTS) else ["segment%d" % (i + 1) for i in range(n)]
    return [{"qstart": bounds[i] + 1, "qend": bounds[i + 1], "product": names[i]}
            for i in range(n)]


#: potyvirus 酶切位点权重（P6..P2 相对 P1 的 log-odds，由 139 个 RefSeq 基因组的
#: mat_peptide 金标准学习；留出集上 thr=2 时 P≈73%、R≈55%，thr=4 时 P≈90%、R≈49%）
#: 按科权重文件：meta/pvdb-v1.0.cleave_weights.<Family>.json，缺失时回退全局文件。
_CLEAVE_W = {}
_CLEAVE_THR = 2.0
_CLEAVE_MIN_SITES = int(os.environ.get("PVDB_CLEAVE_MIN_SITES", "4"))
_CLEAVE_W_CACHE = {}


def resolve_cleave_thr(thr=None):
    """酶切阈值优先级：CLI > 环境变量 PVDB_CLEAVE_THR > 模块默认 2.0。"""
    if thr is not None:
        return float(thr)
    env = (os.environ.get("PVDB_CLEAVE_THR") or "").strip()
    if env:
        try:
            return float(env)
        except ValueError:
            pass
    return _CLEAVE_THR


def resolve_family(family=""):
    """科名优先级：CLI > 环境变量 PVDB_FAMILY > 空（只用全局权重）。"""
    fam = (family or "").strip()
    if fam:
        return fam
    return (os.environ.get("PVDB_FAMILY") or "").strip()


def cleave_weights_paths(db, family=""):
    """按科权重文件优先、全局权重文件兜底；文件名沿用 F() 命名规范。"""
    out = []
    fam = re.sub(r"[\\/]+", "_", (family or "").strip())
    if fam:
        out.append(os.path.join(db, "meta", F("cleave_weights.%s" % fam, "json")))
    out.append(os.path.join(db, "meta", F("cleave_weights", "json")))
    return out


def load_cleave_weights(db, family=""):
    """加载酶切位点权重：优先 meta/...cleave_weights.<Family>.json，
    回退 meta/...cleave_weights.json；两者都缺省返回 {}（保持原有降级行为）。"""
    global _CLEAVE_W
    key = (os.path.abspath(db), (family or "").strip())
    if key in _CLEAVE_W_CACHE:
        _CLEAVE_W = _CLEAVE_W_CACHE[key]
        return _CLEAVE_W
    w = {}
    for path in cleave_weights_paths(db, family):
        if not os.path.isfile(path):
            continue
        raw = json.load(io.open(path, encoding="utf-8"))
        w = {}
        for k, v in raw.items():
            off, aa = k.split(":")
            w[(int(off), aa)] = float(v)
        break
    _CLEAVE_W_CACHE[key] = w
    _CLEAVE_W = w
    return w


def cleavage_score(seq, i):
    return sum(_CLEAVE_W.get((off, seq[i + off]), 0.0) for off in range(-6, 3))


def weighted_cleavage_sites(seq, thr=None, max_sites=12, min_gap=60):
    """按学习到的权重给所有 Q 位点打分，取 thr 以上、间隔 >=min_gap 的位点。"""
    if not _CLEAVE_W or len(seq) < 300:
        return []
    thr = _CLEAVE_THR if thr is None else thr
    cand = []
    for i, c in enumerate(seq):
        if c != "Q" or i < 7 or i > len(seq) - 4:
            continue
        sc = cleavage_score(seq, i)
        if sc >= thr:
            cand.append((sc, i + 1))
    cand.sort(reverse=True)
    out = []
    for _sc, pos in cand:
        if all(abs(pos - p) >= min_gap for p in out):
            out.append(pos)
        if len(out) >= max_sites:
            break
    return sorted(out)


def name_segments(bounds, mature_hits):
    """按重叠最长给每个酶切段命名；mature_hits: [(qstart, qend, product)]。"""
    out = []
    for i in range(len(bounds) - 1):
        s, e = bounds[i] + 1, bounds[i + 1]
        best, best_ov = None, 0
        for qs, qe, prod in mature_hits:
            if not informative(prod):
                continue
            ov = max(0, min(e, qe) - max(s, qs) + 1)
            if ov > best_ov:
                best, best_ov = prod, ov
        out.append({"qstart": s, "qend": e, "product": best or "segment%d" % (i + 1)})
    return out


# ---------------------------------------------------------------- 参考切点投影
#: 三档自适应投影的命名 profile（阈值可被 4 个 PVDB_PROJ_* 环境变量逐个覆盖）
#:   strong: pident>=strong_pident 且 qcov>=strong_qcov -> 投影直接采用
#:   mid   : pident>=mid_pident 且 qcov>=mid_qcov       -> 每边界需 ±10 aa 内有 Q|X
#:   weak  : 其余 -> 不投影，只用 motif 模型
PROJ_PROFILES = {
    "strict":   {"strong_pident": 80.0, "strong_qcov": 90.0,
                 "mid_pident": 60.0, "mid_qcov": 80.0},
    "balanced": {"strong_pident": 70.0, "strong_qcov": 80.0,
                 "mid_pident": 50.0, "mid_qcov": 70.0},
    "recall":   {"strong_pident": 60.0, "strong_qcov": 70.0,
                 "mid_pident": 40.0, "mid_qcov": 60.0},
}
PROJ_PROFILE_DEFAULT = "balanced"
PROJ_PROFILE_ENV = "PVDB_PROJ_PROFILE"
PROJ_THRESHOLD_KEYS = ("strong_pident", "strong_qcov", "mid_pident", "mid_qcov")
_PROJ_THRESHOLD_ENVS = {
    "strong_pident": "PVDB_PROJ_STRONG_PIDENT",
    "strong_qcov": "PVDB_PROJ_STRONG_QCOV",
    "mid_pident": "PVDB_PROJ_MID_PIDENT",
    "mid_qcov": "PVDB_PROJ_MID_QCOV",
}


def _env_opt_float(name):
    """环境变量显式存在且可解析时返回 float，否则 None（用于判断是否覆盖 profile）。"""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def resolve_proj_profile(profile=""):
    """投影档位优先级：CLI > PVDB_PROJ_PROFILE > balanced；未知值回退 balanced。"""
    cand = (profile or "").strip().lower()
    if not cand:
        cand = (os.environ.get(PROJ_PROFILE_ENV) or "").strip().lower()
    return cand if cand in PROJ_PROFILES else PROJ_PROFILE_DEFAULT


def resolve_proj_thresholds(profile=""):
    """4 个生效阈值：profile 打底，显式设置的 4 个环境变量逐个覆盖（向后兼容）。"""
    thr = dict(PROJ_PROFILES[resolve_proj_profile(profile)])
    for key in PROJ_THRESHOLD_KEYS:
        val = _env_opt_float(_PROJ_THRESHOLD_ENVS[key])
        if val is not None:
            thr[key] = val
    return thr


def format_proj_thresholds(thresholds):
    """阈值显示串：strong ≥70/≥80，mid ≥50/≥70（整数省略 .0）。"""
    def one(x):
        try:
            v = float(x)
        except (TypeError, ValueError):
            return str(x)
        return "%d" % v if v == int(v) else "%g" % v
    t = dict(PROJ_PROFILES[PROJ_PROFILE_DEFAULT])
    t.update({k: v for k, v in (thresholds or {}).items() if k in t})
    return "strong ≥%s/≥%s，mid ≥%s/≥%s" % (
        one(t["strong_pident"]), one(t["strong_qcov"]),
        one(t["mid_pident"]), one(t["mid_qcov"]))


#: 模块导入时求值的生效值（保留旧常量的可读性；运行时请用 resolve_*）
PROJ_PROFILE = resolve_proj_profile()
_PROJ_THRESHOLDS = resolve_proj_thresholds(PROJ_PROFILE)
PROJ_STRONG_PIDENT = _PROJ_THRESHOLDS["strong_pident"]
PROJ_STRONG_QCOV = _PROJ_THRESHOLDS["strong_qcov"]
PROJ_MID_PIDENT = _PROJ_THRESHOLDS["mid_pident"]
PROJ_MID_QCOV = _PROJ_THRESHOLDS["mid_qcov"]
PROJ_SNAP_WINDOW = _env_int("PVDB_PROJ_SNAP_WINDOW", 10)
#: mid 档：有 motif 支持的边界占比达到该值即整条采用（旧行为=1.0，等价"每边界都要"）
PROJ_MID_MIN_SUPPORT = _env_float("PVDB_PROJ_MID_MIN_SUPPORT", 0.5)
#: global_align.project_positions 的容差（aa）
PROJ_ALIGN_TOL = _env_int("PVDB_PROJ_ALIGN_TOL", 3)
#: auto = 三档自适应；off = 完全不投影（等价于没有 ref_cuts 表的旧行为）
PROJ_MODE = (os.environ.get("PVDB_PROJ_MODE") or "auto").strip().lower()
PROJ_OFF_VALUES = {"off", "0", "false", "no", "none", "disabled"}

PROJ_TIER_STRONG = "strong"
PROJ_TIER_MID = "mid"
PROJ_TIER_WEAK = "weak"

#: 旧门槛，保留为绝对下限/外部调用兼容；三档判定实际用上面的 PROJ_* 常量
PROJ_MIN_PIDENT = 40.0
PROJ_MIN_QCOV = 60.0
PROJ_MIN_GAP = 20


def projection_enabled():
    """PVDB_PROJ_MODE=off 时返回 False（整条投影链关闭）。"""
    return PROJ_MODE not in PROJ_OFF_VALUES


def active_proj_thresholds(thresholds=None):
    """当前生效阈值：None 用模块导入值；传入则按 4 个键合并到默认值之上。"""
    if thresholds is None:
        return _PROJ_THRESHOLDS
    out = dict(_PROJ_THRESHOLDS)
    for k in PROJ_THRESHOLD_KEYS:
        if k in thresholds and thresholds[k] is not None:
            try:
                out[k] = float(thresholds[k])
            except (TypeError, ValueError):
                pass
    return out


def projection_tier(pident, qcov, thresholds=None):
    """按 (pident, qcov) 分档：strong / mid / weak。

    先判 strong，再判 mid（pident 达到 strong 但 qcov 落在 mid 区间的命中归 mid）。
    thresholds 为 None 时用模块生效阈值；annotate() 会把所选 profile 传进来。
    """
    thr = active_proj_thresholds(thresholds)
    try:
        pid = float(pident or 0.0)
        cov = float(qcov or 0.0)
    except (TypeError, ValueError):
        return PROJ_TIER_WEAK
    if pid >= thr["strong_pident"] and cov >= thr["strong_qcov"]:
        return PROJ_TIER_STRONG
    if pid >= thr["mid_pident"] and cov >= thr["mid_qcov"]:
        return PROJ_TIER_MID
    return PROJ_TIER_WEAK



#: load_ref_cuts / load_ref_seqs 的缓存
_REF_CUTS_CACHE = {}
_REF_SEQ_CACHE = {}

#: global_align.py 懒加载状态
_GLOBAL_ALIGN_MODULE = None
_GLOBAL_ALIGN_TRIED = False
_GLOBAL_ALIGN_ERROR = ""
#: 全局比对映射缓存：同一 (ref_seq, query_seq) 只算一次（同一 target 的多个 HSP
#: 会重复调用），最多保留 8 对，避免 3000x3000 DP 被重复执行。
_ALIGN_MAP_CACHE = collections.OrderedDict()
_ALIGN_MAP_CACHE_MAX = 8


def _load_global_align():
    """尝试导入同目录 global_align.py；不可用/接口不符返回 None（调用方回退线性缩放）。"""
    global _GLOBAL_ALIGN_MODULE, _GLOBAL_ALIGN_TRIED, _GLOBAL_ALIGN_ERROR
    if _GLOBAL_ALIGN_TRIED:
        return _GLOBAL_ALIGN_MODULE
    _GLOBAL_ALIGN_TRIED = True
    try:
        import global_align as mod
    except Exception as exc:            # pragma: no cover - 取决于部署布局
        _GLOBAL_ALIGN_ERROR = "import: %s: %s" % (type(exc).__name__, exc)
        return None
    if not (callable(getattr(mod, "align_proteins", None)) and
            callable(getattr(mod, "project_positions", None))):
        _GLOBAL_ALIGN_ERROR = "missing align_proteins/project_positions"
        return None
    _GLOBAL_ALIGN_MODULE = mod
    _GLOBAL_ALIGN_ERROR = ""
    return mod


def _global_align_status():
    if not _GLOBAL_ALIGN_TRIED:
        return "not_attempted"
    if _GLOBAL_ALIGN_MODULE is None:
        return "unavailable: " + (_GLOBAL_ALIGN_ERROR or "unknown")
    return "available"


def _align_mapping(ref_seq, query_seq):
    """ref_to_qry 映射（带小缓存）；模块不可用/异常返回 None。"""
    global _GLOBAL_ALIGN_ERROR
    mod = _load_global_align()
    if mod is None or not ref_seq or not query_seq:
        return None
    key = (ref_seq, query_seq)
    if key in _ALIGN_MAP_CACHE:
        _ALIGN_MAP_CACHE.move_to_end(key)
        return _ALIGN_MAP_CACHE[key]
    try:
        res = mod.align_proteins(ref_seq, query_seq)
        mapping = getattr(res, "ref_to_qry", None)
        if mapping is None and isinstance(res, dict):
            mapping = res.get("ref_to_qry")
        if mapping is None:
            raise AttributeError("AlignResult has no ref_to_qry")
    except Exception as exc:            # 任何异常都只降级，不中断整批
        _GLOBAL_ALIGN_ERROR = "%s: %s" % (type(exc).__name__, exc)
        return None
    if len(_ALIGN_MAP_CACHE) >= _ALIGN_MAP_CACHE_MAX:
        _ALIGN_MAP_CACHE.popitem(last=False)
    _ALIGN_MAP_CACHE[key] = mapping
    return mapping


def _global_align_project(cuts, ref_seq, query_seq, tol=None):
    """用 global_align 把参考切点映射到 query。

    返回映射后的 query 位置列表；成功但无映射时返回 []；
    模块不可用/抛异常返回 None（调用方回退现有线性缩放）。
    """
    global _GLOBAL_ALIGN_ERROR
    mod = _load_global_align()
    mapping = _align_mapping(ref_seq, query_seq)
    if mod is None or mapping is None:
        return None
    try:
        mapped = mod.project_positions(mapping, list(cuts),
                                       PROJ_ALIGN_TOL if tol is None else int(tol))
    except Exception as exc:            # project_positions 异常同样降级
        _GLOBAL_ALIGN_ERROR = "%s: %s" % (type(exc).__name__, exc)
        return None
    if mapped is None:
        return None
    out = []
    for x in mapped:
        if x is None:
            continue
        if isinstance(x, (tuple, list)):    # 容忍 (ref_pos, qry_pos) 形式
            x = x[-1] if x else None
        try:
            q = int(x)
        except (TypeError, ValueError):
            continue
        if q >= 1:
            out.append(q)
    return out


class CutProjection(tuple):
    """(positions, support_n, min_pident) 三元组，另带 .method / .tier。

    做成 tuple 子类是为了同时满足两条约定：
      - 调用方按 ``a, b, c = project_cuts(...)`` 解包仍是三元组；
      - 投影方式（align / linear / scaled / none）与档位（strong/mid/weak）
        挂在属性上，便于写 evidence 与统计。
    """

    def __new__(cls, positions, support_n, min_pident, method="none",
                tier=PROJ_TIER_WEAK):
        obj = super(CutProjection, cls).__new__(cls, (positions, support_n, min_pident))
        obj.method = method
        obj.tier = tier
        return obj


def load_ref_cuts(db):
    """读 meta/<NAME>-<VERSION>.ref_cuts.tsv -> {protein_key: rec}；无文件返回 {}。

    rec = {"cut_positions": list[int], "family": str, "acc": str,
           "protein_len": int | None}

    cut_positions 为参考蛋白上的 1-based 切点（逗号分隔）。按
    (绝对路径, mtime_ns, size) 缓存，文件被替换后自动重读。
    """
    path = os.path.join(db, "meta", F("ref_cuts", "tsv"))
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (os.path.abspath(path),
           getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)), st.st_size)
    if key in _REF_CUTS_CACHE:
        return _REF_CUTS_CACHE[key]
    out = {}
    if os.path.isfile(path):
        with io.open(path, encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                k = (r.get("protein_key") or "").strip()
                if not k:
                    continue
                cuts = []
                for tok in (r.get("cut_positions") or "").split(","):
                    tok = tok.strip()
                    if not tok:
                        continue
                    try:
                        p = int(tok)
                    except ValueError:
                        continue
                    if p >= 1:
                        cuts.append(p)
                try:
                    plen = int(float((r.get("protein_len") or "").strip() or 0)) or None
                except ValueError:
                    plen = None
                prods = [x.strip() for x in (r.get("products") or "").split("|")]
                out[k] = {"cut_positions": sorted(set(cuts)),
                          "products": prods,
                          "family": (r.get("family") or "").strip(),
                          "acc": (r.get("acc") or "").strip(),
                          "protein_len": plen}
    _REF_CUTS_CACHE[key] = out
    return out


def load_ref_seqs(db):
    """读 db/seq/pvdb-v1.0.prot.faa -> {target_id: seq}，按文件指纹缓存。

    只有 global_align 可用时才调用；整条 faa 只解析一次，
    避免每条 query 都重读（供切点映射取参考序列）。
    """
    path = os.path.join(db, "seq", F("prot", "faa"))
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (os.path.abspath(path),
           getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)), st.st_size)
    if key in _REF_SEQ_CACHE:
        return _REF_SEQ_CACHE[key]
    try:
        seqs = read_fasta(path)
    except Exception:                   # 读失败只降级为线性缩放
        seqs = {}
    _REF_SEQ_CACHE[key] = seqs
    return seqs


def project_cuts(query_len, hit, ref_cuts, ref_len, query_seq=None, ref_seq=None,
                 tol=None, thresholds=None):
    """把参考蛋白的切点投影到 query，返回 CutProjection。

    hit: seq 命中，需含 qstart/qend/pident/qcov；可选 sstart/send 与
          canonical_function（调用方从 proteins.tsv 带进来）。
    thresholds: 投影档位的 4 个阈值（None 用模块生效值，由 annotate 传 profile）。
    门槛: 三档判定后 weak 档不投影（见 projection_tier）；参考须为多聚蛋白
          （canonical_function 含 polyprotein，或 target 在 ref_cuts 中）。
    query_seq/ref_seq: 给了且同目录 global_align.py 可用时，优先用全局比对映射；
          不可用/异常则回退线性缩放。

    坐标:
      - global_align: q = project_positions(ref_to_qry, cuts)，method="align"
      - 有 sstart/send: q = qstart + (p - sstart) * (qend - qstart)
                                  / (send - sstart)，四舍五入，method="linear"
      - 无 sstart/send: q = qstart + (p - 1) / ref_len * (qend - qstart)，
                        四舍五入，method="scaled"
      只保留落在 [qstart, qend] 内、且与已保留切点间隔 >= 20 aa 的点。
    """
    try:
        target = (hit.get("target") or "").strip()
        qs = int(hit.get("qstart"))
        qe = int(hit.get("qend"))
        pid = float(hit.get("pident") or 0.0)
        qcov = float(hit.get("qcov") or 0.0)
    except (TypeError, ValueError):
        return CutProjection([], 0, 0.0, "none")
    if qs > qe:
        qs, qe = qe, qs
    tier = projection_tier(pid, qcov, thresholds)
    if tier == PROJ_TIER_WEAK:          # 弱档不投影：交给 motif 模型
        return CutProjection([], 0, 0.0, "none", tier)

    entry = ref_cuts.get(target) if isinstance(ref_cuts, dict) else None
    if isinstance(entry, dict):
        cuts = entry.get("cut_positions") or []
        ref_fn = entry.get("canonical_function") or ""
        if not ref_len:
            ref_len = entry.get("protein_len") or 0
    else:                       # 容忍 {key: [positions]} 这种简易写法
        cuts = entry or []
        ref_fn = ""
    ref_fn = hit.get("canonical_function") or ref_fn or ""
    if not entry and "polyprotein" not in ref_fn.lower():
        return CutProjection([], 0, 0.0, "none", tier)
    if not cuts:
        return CutProjection([], 0, 0.0, "none", tier)

    try:
        ref_len = int(float(ref_len or 0))
    except (TypeError, ValueError):
        ref_len = 0
    if not ref_len and ref_seq:
        ref_len = len(ref_seq)
    try:
        qlen = int(query_len or 0)
    except (TypeError, ValueError):
        qlen = 0

    ss = se = None
    try:
        ss, se = int(hit.get("sstart")), int(hit.get("send"))
        if ss > se:
            ss, se = se, ss
        linear = se > ss
    except (TypeError, ValueError):
        linear = False
    if not linear and ref_len <= 0 and not ref_seq:
        return CutProjection([], 0, 0.0, "none", tier)

    # 长度一致性：短蛋白命中长多聚蛋白（或反之）时，切点在 query 上没有意义
    if ref_len > 0 and qlen > 0:
        ratio = float(qlen) / float(ref_len)
        if ratio < 0.5 or ratio > 2.0:
            return CutProjection([], 0, 0.0, "none", tier)
    if linear and ref_len > 0:
        subj_cov = float(se - ss + 1) / float(ref_len)
        if subj_cov < 0.5:
            return CutProjection([], 0, 0.0, "none", tier)

    mapped = None
    if ref_seq and query_seq:
        try:
            norm_cuts = [int(p) for p in cuts]
        except (TypeError, ValueError):
            norm_cuts = [int(p) for p in cuts
                         if isinstance(p, (int, float)) or str(p).strip().isdigit()]
        mapped = _global_align_project(norm_cuts, ref_seq, query_seq, tol)
        used = "align"
    if mapped is None:                  # 导入失败/异常 -> 原线性缩放
        mapped = []
        for p in cuts:
            try:
                p = int(p)
            except (TypeError, ValueError):
                continue
            if linear:
                if p < ss or p > se:
                    continue
                q = qs + (p - ss) * float(qe - qs) / float(se - ss)
            else:
                if p < 1 or p > ref_len:
                    continue
                q = qs + (p - 1) * float(qe - qs) / float(ref_len)
            mapped.append(int(math.floor(q + 0.5)))    # 四舍五入（非银行家舍入）
        used = "linear" if linear else "scaled"
    mapped.sort()

    kept = []
    for q in mapped:
        if q < qs or q > qe:
            continue
        if qlen > 0 and not (1 <= q <= qlen):
            continue
        if kept and q - kept[-1] < PROJ_MIN_GAP:
            continue
        kept.append(q)
    method = used if kept else "none"
    return CutProjection(kept, len(kept), pid if kept else 0.0, method, tier)


def _best_cut_projection(query_len, hits, proteins, ref_cuts, query_seq=None,
                         ref_seqs=None, thresholds=None):
    """挑 bitscore 最高的合格多聚蛋白命中做投影。

    弱档命中直接跳过（不投影），继续找下一条；返回
    (CutProjection, 参考名, ref_cuts 条目)，条目里带 products（各区间产物名）。
    thresholds: 所选 profile 的 4 个阈值，逐层透传给 project_cuts。
    """
    for hh in sorted(hits, key=lambda x: (-float(x.get("bitscore") or 0.0),
                                          -float(x.get("pident") or 0.0))):
        target = (hh.get("target") or "").strip()
        row = proteins.get(target) or {}
        entry = ref_cuts.get(target) if isinstance(ref_cuts, dict) else None
        ref_fn = row.get("canonical_function") or ""
        if isinstance(entry, dict) and not ref_fn:
            ref_fn = entry.get("canonical_function") or ""
        if projection_tier(hh.get("pident"), hh.get("qcov"), thresholds) == PROJ_TIER_WEAK:
            continue
        if not entry and "polyprotein" not in ref_fn.lower():
            continue
        ref_len = 0
        if isinstance(entry, dict):
            ref_len = entry.get("protein_len") or 0
        if not ref_len:
            for k in ("protein_len", "length", "aa_len"):
                try:
                    ref_len = int(float(row.get(k) or 0))
                except (TypeError, ValueError):
                    ref_len = 0
                if ref_len:
                    break
        ref_seq = (ref_seqs or {}).get(target) or ""
        enriched = dict(hh)
        enriched["canonical_function"] = ref_fn
        proj = project_cuts(query_len, enriched, ref_cuts, ref_len,
                            query_seq=query_seq, ref_seq=ref_seq,
                            thresholds=thresholds)
        if proj[1] >= 2:
            return proj, (ref_fn or target), (entry if isinstance(entry, dict) else {})
    return None, "", {}


#: P1' 常见残基（Q|X 切点）
_P1PRIME = set("SGVYATMFLE")


def _motif_near(seq, pos, window=PROJ_SNAP_WINDOW):
    """返回 ±window 内最近的 Q|X 位点；没有则 None。"""
    if not seq:
        return None
    n = len(seq)
    for d in range(0, int(window) + 1):
        for cand in ((pos - d, pos + d) if d else (pos,)):
            i = cand - 1
            if 0 <= i < n - 1 and seq[i] == "Q" and seq[i + 1] in _P1PRIME:
                return cand
    return None


def _snap_to_motif(seq, pos, window=PROJ_SNAP_WINDOW):
    """把投影切点 snap 到最近的 Q|X 位点（±window），找不到就原样返回。"""
    found = _motif_near(seq, pos, window)
    return pos if found is None else found


def _filter_projected_cuts(query_len, positions, seq, tier=None,
                           window=None):
    """按档位过滤投影切点，返回 (kept_positions, details)。

    strong: 保留全部切点（有 Q|X 就 snap）。
    mid   : 先算"有 motif 支持的边界占比"，>= PROJ_MID_MIN_SUPPORT（默认 0.5）
            就**整条采用**（无支持的边界保留投影位置，support="reference"）；
            占比不足才整条回退。旧规则是"每条边界都必须有 motif"，会让整条
            通过率从 37/88 崩到 6/88，这里按占比放宽。
    details 每项 = {"raw": 原始投影位置, "cut": 最终位置, "support": 原因}。
    """
    w = PROJ_SNAP_WINDOW if window is None else int(window)
    cand = sorted({int(x) for x in (positions or []) if 1 <= int(x) <= query_len})
    if not cand:
        return [], []

    probed = [(p, (_motif_near(seq, p, w) if seq else None)) for p in cand]
    if tier == PROJ_TIER_MID:
        supported = sum(1 for _p, f in probed if f is not None)
        ratio = supported / float(len(probed))
        if ratio < PROJ_MID_MIN_SUPPORT:
            return [], [{"raw": p, "cut": None, "support": "rejected_motif_ratio"}
                        for p in cand]

    kept, details = [], []
    for p, found in probed:
        snap = p if found is None else found
        support = "reference" if found is None else ("snap" if snap != p else "motif")
        if kept and snap - kept[-1] < PROJ_MIN_GAP:
            details.append({"raw": p, "cut": snap, "support": "gap"})
            continue
        kept.append(snap)
        details.append({"raw": p, "cut": snap, "support": support})
    return kept, details


def _segments_from_cuts(query_len, positions, ref_fn, products=None, seq=None,
                        window=None):
    """按投影切点切段。

    段名优先用参考自身的产物名（ref_cuts.products，按区间顺序）；
    缺失或数量不匹配时退回参考的 canonical_function。
    给 seq 时，每个切点先 snap 到 ±PROJ_SNAP_WINDOW aa 内的 Q|X 位点。
    """
    w = PROJ_SNAP_WINDOW if window is None else int(window)
    base = (ref_fn or "polyprotein").strip() or "polyprotein"
    cuts = []
    for p in sorted({int(p) for p in positions if 1 <= int(p) <= query_len}):
        q = _snap_to_motif(seq, p, w) if seq else p
        if 1 <= q <= query_len and (not cuts or q - cuts[-1] >= PROJ_MIN_GAP):
            cuts.append(q)
    bounds = [0] + cuts + [query_len]
    out = []
    n_seg = len(bounds) - 1
    names = [x for x in (products or []) if x]
    for i in range(n_seg):
        s, e = bounds[i] + 1, bounds[i + 1]
        if s > e:
            continue
        prod = names[i] if len(names) == n_seg else base
        out.append({"qstart": s, "qend": e, "product": prod})
    return out


def project_segments(query_len, query_seq, hits, proteins, ref_cuts,
                     ref_seqs=None, thresholds=None):
    """三档自适应投影，返回分段决策 dict。

    strong -> segments 直接用投影（seg_method="projection"）
    mid    -> 逐边界要求 motif 支持，保留 >=2 条才用（"projection+motif"），
              否则标记 rejected，让调用方回退 motif 模型
    weak   -> 不投影（空结果，走 motif）
    thresholds: 所选 profile 的 4 个阈值（None 用模块生效值）。

    返回键: segments / method / support / min_pident / tier / rejected / cuts /
            details。投影采用时，无 motif 支持的中档边界逐条丢弃，不整条回退。
    """
    empty = {"segments": [], "method": "", "support": 0, "min_pident": 0.0,
             "tier": "", "rejected": False, "cuts": 0, "details": []}
    if not projection_enabled() or not ref_cuts or not hits:
        return empty
    proj, ref_fn, entry = _best_cut_projection(
        query_len, hits, proteins, ref_cuts, query_seq=query_seq,
        ref_seqs=ref_seqs, thresholds=thresholds)
    if proj is None or proj[1] < 2:
        return empty
    tier = getattr(proj, "tier", PROJ_TIER_STRONG) or PROJ_TIER_STRONG
    positions = list(proj[0])
    method = "projection"
    details = []
    if tier == PROJ_TIER_MID:
        positions, details = _filter_projected_cuts(
            query_len, positions, query_seq, tier)
        method = "projection+motif"
        if len(positions) < 2:          # 支持边界不足 -> 整条回退 motif
            empty.update({"tier": tier, "rejected": True, "details": details})
            return empty
    segs = _segments_from_cuts(query_len, positions, ref_fn,
                               products=(entry or {}).get("products"),
                               seq=query_seq)
    if len(segs) < 2:                   # snap/间隔过滤后不足两段 -> 回退
        empty.update({"tier": tier, "rejected": True, "details": details})
        return empty
    return {"segments": segs, "method": method, "support": len(positions),
            "min_pident": float(proj[2]), "tier": tier, "rejected": False,
            "cuts": len(positions), "details": details}


def annotate(db, qfa, out_prefix, threads=4, sign2func_path="",
             cleave_thr=None, family="", profile="", layers=None,
             segments=True):
    """跑完整注释级联，写出 <out_prefix>.tsv/.json 并返回 (summary, rows)。

    cleave_thr / family: 酶切位点阈值与科名；均为 None/"" 时按
    PVDB_CLEAVE_THR / PVDB_FAMILY 环境变量解析，再回退 2.0 / 无科。
    profile: 投影档位 strict/balanced/recall；"" 时按 PVDB_PROJ_PROFILE，
    再回退 balanced；显式设置的 4 个阈值环境变量仍覆盖 profile。
    新增参数一律带默认值，保持 annotate(db, qfa, out, threads, sign2func) 兼容。
    layers: 要跑的证据层子集（seq/hmm/cdd/bfvd）；None=全部可用层。
    segments: False 时跳过分段三条路（投影/同源/酶切），segments 列留空。
    """
    p = paths(db)
    state = layer_state(p)
    thr = resolve_cleave_thr(cleave_thr)
    fam = resolve_family(family)
    proj_profile = resolve_proj_profile(profile)
    proj_thr = resolve_proj_thresholds(proj_profile)
    work = tempfile.mkdtemp(prefix="pvdb_anno_")
    t0 = time.time()
    proteins = read_tsv(p["proteins"])
    sign = load_sign2func(sign2func_path) if sign2func_path else {}
    seqs = read_fasta(qfa)
    want = {str(x).strip().lower() for x in (layers or []) if str(x).strip()}
    if not want:
        want = {"seq", "hmm", "cdd", "bfvd"}

    seq_hits = run_seq(p, qfa, work, threads) if (state["seq"] and "seq" in want) else {}
    refz = load_refz(db)
    hmm_hits, hmm_err = ({}, "layer missing") \
        if (not (state["hmm_pfam"] or state["hmm_vog"] or state["hmm_vfam"]
                 or state.get("hmm_pfamviral") or state.get("hmm_profilehmm")
                 or state.get("hmm_rvdbaux"))
            or "hmm" not in want) \
        else run_hmm(p, qfa, work, threads=threads, refz=refz)
    bfvd_hits = run_bfvd(p, qfa, work, threads) if (state["bfvd"] and "bfvd" in want) else {}
    cdd_hits = run_cdd(p, qfa, work, threads) if (state["cdd"] and "cdd" in want) else {}
    bfvd_model2entry, bfvd_names = load_bfvd_tables(p) if state["bfvd"] else ({}, {})
    # 旧 VirBot/RVDB 分类表已下线（2026-12-18 PVDB-merged 不再带 taxa 层）。
    taxa_tbl = {}
    cleave_w = load_cleave_weights(db, fam)

    # 参考切点表（可选）：缺失时 ref_cuts={}，投影分支完全不启用。
    ref_cuts = {}
    projection_errors = []
    try:
        ref_cuts = load_ref_cuts(db)
    except Exception as exc:            # 坏表/读失败都不能让整批注释失败
        projection_errors.append("load_ref_cuts: %s: %s" % (type(exc).__name__, exc))
    projection_used = 0
    projection_strong = 0
    projection_mid = 0
    projection_rejected = 0

    # 只有 global_align 可用时才载入参考 faa；load_ref_seqs 内部按文件指纹缓存，
    # 整条 faa 只解析一次（不是每条 query 一次）。
    ref_seqs = {}
    if ref_cuts and projection_enabled():
        try:
            if _load_global_align() is not None:
                ref_seqs = load_ref_seqs(db)
        except Exception as exc:        # 参考序列缺失只降级为线性缩放
            projection_errors.append("load_ref_seqs: %s: %s"
                                     % (type(exc).__name__, exc))

    rows = []
    for qid in seqs:
        s = name_from_seq(proteins, seq_hits.get(qid, []))
        h = name_from_domains(sign, hmm_hits.get(qid, []), HMM_MAX_IE, HMM_MIN_COV)
        b = name_from_bfvd(bfvd_hits.get(qid, []), bfvd_model2entry, bfvd_names)
        c = name_from_domains(sign, cdd_hits.get(qid, []), CDD_MAX_IE)
        product, source, tier, conf, conflict, ev = decide(s, h, b, c)

        # 分段证据优先级：三档自适应投影 -> homology -> log-odds 酶切。
        # strong 直接采用；mid 需每条边界有 motif 支持（>=2 条），否则回退 motif。
        aa_len = len(seqs[qid])
        seg_txt = ""
        seg_method = ""
        segs = []
        cs_support = ""
        cs_conf = ""
        if segments and ref_cuts and projection_enabled():
            try:
                pj = project_segments(
                    aa_len, seqs[qid], seq_hits.get(qid, []), proteins, ref_cuts,
                    ref_seqs=ref_seqs, thresholds=proj_thr)
                if pj["segments"]:
                    segs = pj["segments"]
                    seg_txt = ";".join("%d-%d:%s" % (x["qstart"], x["qend"],
                                                     x["product"]) for x in segs)
                    seg_method = pj["method"]
                    cs_support = str(pj["support"])
                    cs_conf = str(pj["min_pident"])
                    projection_used += 1
                    if pj["tier"] == PROJ_TIER_STRONG:
                        projection_strong += 1
                    elif pj["tier"] == PROJ_TIER_MID:
                        projection_mid += 1
                elif pj.get("rejected"):
                    projection_rejected += 1
            except Exception as exc:        # 单条 query 失败不影响整批
                projection_errors.append("%s: %s: %s" % (qid, type(exc).__name__, exc))

        # segment_orfs：多聚蛋白按同源证据切成成分段。
        # 关键：**排除多聚蛋白类的 HSP**——它们会以接近全长的比对吞掉所有成熟肽
        # （3000 aa 的 potyvirus polyprotein 对同长度参考蛋白 100% 覆盖），
        # 只有 NIb/VPg/CP 这类成熟蛋白模型才能定义真正的切分位置。
        if segments and not segs and segment_orfs is not None and aa_len >= 600:
            hsps = []
            for hh in seq_hits.get(qid, []):
                row = proteins.get(hh["target"]) or {}
                fn = row.get("canonical_function") or ""
                if "polyprotein" in fn.lower():
                    continue
                hsps.append({"sseqid": hh["target"], "stitle": fn,
                             "pident": hh["pident"], "qstart": hh.get("qstart"),
                             "qend": hh.get("qend"), "bitscore": hh["bitscore"],
                             "evalue": hh["evalue"]})
            for hh in bfvd_hits.get(qid, []):
                if "qstart" not in hh:
                    continue
                rec = bfvd_names.get(bfvd_model2entry.get(hh["model"], "")) or {}
                prod = rec.get("product") or ""
                if "polyprotein" in prod.lower():
                    continue
                if (hh["qend"] - hh["qstart"] + 1) >= 0.9 * aa_len:
                    continue
                hsps.append({"sseqid": hh["model"], "stitle": prod,
                             "pident": hh["pident"], "qstart": hh["qstart"], "qend": hh["qend"],
                             "bitscore": hh["bitscore"], "evalue": hh["ievalue"]})
            hsps = [h for h in hsps if h.get("qstart") is not None]
            if hsps:
                segs = segment_orfs.segment_protein(hsps, aa_len)
                # 只保留有功能名的段（Uncharacterized 等不参与展示）
                named_segs = [x for x in segs if informative(x.get("product"))]
                if len(named_segs) >= 2:
                    segs = named_segs
                else:
                    segs = []
            if len(segs) >= 2:
                seg_txt = ";".join("%d-%d:%s" % (x["qstart"], x["qend"],
                                                 x["product"] or x["sseqid"]) for x in segs)
                seg_method = "homology"
        if segments and not segs and segment_orfs is not None and aa_len >= 600 \
                and "polyprotein" in (product or "").lower():
            # 同源证据只能到多聚蛋白级（potyvirus 全库都是整条 polyprotein），
            # 退到蛋白酶切位点：Q|X 七肽特征扫切点，段数=10 时套标准加工顺序。
            csegs = potyviral_segments(seqs[qid], thr=thr)
            if len(csegs) >= 2:
                # 酶切段再用成熟蛋白命中命名（BFVD/seq 的 NIb、CP 等）
                def _mature_only(prod):
                    return bool(prod) and "polyprotein" not in prod.lower()
                mature = [(hh["qstart"], hh["qend"],
                           (bfvd_names.get(bfvd_model2entry.get(hh["model"], ""), {}) or {}).get("product", ""))
                          for hh in bfvd_hits.get(qid, []) if "qstart" in hh]
                mature = [m for m in mature if _mature_only(m[2])]
                mature += [(hh["qstart"], hh["qend"],
                            (proteins.get(hh["target"], {}) or {}).get("canonical_function", ""))
                           for hh in seq_hits.get(qid, []) if "qstart" in hh]
                mature = [m for m in mature if _mature_only(m[2])]
                named = name_segments([0] + [x["qend"] for x in csegs[:-1]] + [aa_len], mature)
                if sum(1 for x in named if not x["product"].startswith("segment")) >= max(2, len(named) // 2):
                    csegs = named
                segs = csegs
                seg_txt = ";".join("%d-%d:%s" % (x["qstart"], x["qend"], x["product"])
                                   for x in csegs)
                seg_method = "cleavage_motif"

        # 每层证据的「可读 + 可链接」摘要：seq=蛋白 acc@pid%；hmm/cdd=模型@i-E；
        _hh = hmm_hits.get(qid) or []
        # VirBot/RVDBp 分类档：taxon 特异模型的最优命中 → 属/种级支持。
        # 只产 taxon 列，不参与 product 命名竞争。
        _taxhits = [x for x in _hh
                    if x.get("layer") in ("virbot", "rvdbp")
                    and x["ievalue"] <= HMM_MAX_IE
                    and x.get("cov", 0) >= HMM_MIN_COV
                    and x["model"] in taxa_tbl]
        _taxon, _taxev, _taxconf = "", "", ""
        if _taxhits:
            _tb = min(_taxhits, key=lambda x: x["ievalue"])
            _taxon = str((taxa_tbl[_tb["model"]].get("taxon") or "")).strip()
            _taxev = "%s:%s@%.1e" % (_tb["layer"], _tb["model"], _tb["ievalue"])
            _taxconf = "high" if _tb["ievalue"] <= 1e-10 else "medium"
        # 去冗余审计列：原始命中数 / 区域数 / 被吸收命中数。
        _regions = _cluster_regions(_hh)
        _absorbed = sum(max(0, len(m) - 1) for _, m in _regions)
        # bfvd=UniProt acc@i-E。网页据此出 4 列并挂 NCBI/Pfam/VOG/CDD/UniProt 链接。
        _sh = seq_hits.get(qid) or []
        _acc = ((_sh[0].get("target") or "").split("|")[-1] if _sh else "")
        _pid = ("%0.1f" % float(_sh[0].get("pident") or 0.0)) if _sh else ""
        _bm = ((_hh[0].get("acc") or _hh[0].get("model") or "") if _hh else "")
        _cb = (bfvd_hits.get(qid) or [{}])[0]
        _bacc = str(bfvd_model2entry.get(_cb.get("model"), "") or "")
        _bname = str((bfvd_names.get(_bacc, {}) or {}).get("product", ""))
        rows.append({"query": qid, "length": len(seqs[qid]), "product": product,
                     "source": source, "tier": tier, "confidence": conf,
                     "conflict": conflict, "evidence": ev, "segments": seg_txt,
                     "seg_method": seg_method, "cs_support": cs_support,
                     "cs_conf": cs_conf,
                     "seq_hit": ("%s@%s%%" % (_acc, _pid)) if _acc else "",
                     "hmm_hit": ("%s@%.0e" % (_bm, _hh[0]["ievalue"])) if _hh else "",
                     "cdd_hit": ("%s@%.0e" % ((cdd_hits.get(qid) or [{}])[0].get("model", ""),
                                              (cdd_hits.get(qid) or [{}])[0].get("ievalue", 1.0)))
                                if cdd_hits.get(qid) else "",
                     "bfvd_hit": ("%s@%.0e %s" % (_bacc, float(_cb.get("ievalue") or 1.0), _bname))
                                 if _bacc else "",
                     "taxon": _taxon, "taxon_evidence": _taxev,
                     "taxon_confidence": _taxconf,
                     "hmm_raw": len(_hh), "hmm_regions": len(_regions),
                     "hmm_absorbed": _absorbed,
                     "hmm_hits_all": ";".join("%s:%s@%.1e" % (x.get("layer", "hmm"),
                                                              x["model"],
                                                              x["ievalue"])
                                              for x in sorted(_hh, key=lambda x: x["ievalue"])[:30])})

    cols = ["query", "length", "product", "source", "tier", "confidence", "conflict",
            "evidence", "segments", "seg_method", "cs_support", "cs_conf",
            "seq_hit", "hmm_hit", "cdd_hit", "bfvd_hit",
            "taxon", "taxon_evidence", "taxon_confidence",
            "hmm_raw", "hmm_regions", "hmm_absorbed", "hmm_hits_all"]
    with io.open(out_prefix + ".tsv", "w", encoding="utf-8", newline="\n") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    summary = {
        "db": os.path.abspath(db), "queries": len(rows),
        "layers": state, "hmm_error": hmm_err,
        # 每层生效的 REF_Z（构建期裁剪必须钉回全库模型数的校准值）
        "hmm_refz": {k: _ref_z(k, refz)
                     for k in (("pfam", "vog", "vfam") + EXTRA_HMM_LAYERS)
                     if os.path.isfile(p[k])},
        # 序列层实际后端与库路径（线上无 diamond 时是 blastp + pvdb_blast）
        "seq_backend": state.get("seq_backend", ""),
        "seq_db": p.get("prot_blast") or p.get("prot_dmnd") or "",
        "by_tier": dict(collections.Counter(r["tier"] for r in rows)),
        "by_source": dict(collections.Counter(r["source"] for r in rows)),
        "conflicts": sum(r["conflict"] for r in rows),
        "named": sum(1 for r in rows if r["product"]),
        # 复现用：实际生效的酶切参数与权重来源
        "cleave_thr": thr,
        "family": fam,
        "weights_loaded": len(cleave_w),
        "min_sites": _CLEAVE_MIN_SITES,
        # 参考切点投影：加载条数 / 实际采用条数 / 三档计数 / 异常（正常为空串）
        "ref_cuts_loaded": len(ref_cuts),
        "projection_used": projection_used,
        "projection_strong": projection_strong,
        "projection_mid": projection_mid,
        "projection_rejected": projection_rejected,
        "projection_mode": PROJ_MODE,
        # 当前生效的投影档位与 4 个阈值（复现用；环境变量覆盖已反映在这里）
        "proj_profile": proj_profile,
        "proj_thresholds": {k: proj_thr[k] for k in PROJ_THRESHOLD_KEYS},
        "projection_thresholds": {
            "strong_pident": proj_thr["strong_pident"],
            "strong_qcov": proj_thr["strong_qcov"],
            "mid_pident": proj_thr["mid_pident"], "mid_qcov": proj_thr["mid_qcov"],
            "snap_window": PROJ_SNAP_WINDOW,
        },
        "global_align": _global_align_status(),
        "projection_error": " | ".join(projection_errors),
        "seconds": round(time.time() - t0, 1),
    }
    io.open(out_prefix + ".json", "w", encoding="utf-8", newline="\n").write(
        json.dumps(summary, ensure_ascii=False, indent=1))
    return summary, rows


# ---------------------------------------------------------------- report
def html_report(db, out_path, demo_tsv="", profile=""):
    p = paths(db)
    # 报告里显示的投影档位与实际 annotate 一致：CLI > PVDB_PROJ_PROFILE > balanced，
    # 4 个阈值环境变量仍覆盖 profile。
    proj_profile = resolve_proj_profile(profile)
    proj_note = "投影档位：%s（%s）" % (
        proj_profile, format_proj_thresholds(resolve_proj_thresholds(proj_profile)))
    man = {}
    if os.path.isfile(p["manifest"]):
        man = json.load(io.open(p["manifest"], encoding="utf-8"))
    support = []
    if os.path.isfile(p["support"]):
        with io.open(p["support"], encoding="utf-8", errors="replace") as fh:
            rd = csv.DictReader(fh, delimiter="\t")
            support = sorted(rd, key=lambda r: -int(r.get("n_proteins") or 0))[:25]
    demo = []
    if demo_tsv and os.path.isfile(demo_tsv):
        with io.open(demo_tsv, encoding="utf-8", errors="replace") as fh:
            demo = list(csv.DictReader(fh, delimiter="\t"))

    def esc(x):
        return html.escape(str(x))

    layers = man.get("layers", {})
    total_mb = man.get("total_bytes", 0) / 1e6
    pfam_rows = layers.get("pfam") or []
    vogvfam_rows = layers.get("vog_vfam") or []
    n_pfam = sum(int(x.get("kept") or 0) for x in pfam_rows)
    n_vogvfam = sum(int(x.get("kept") or 0) for x in vogvfam_rows)
    cards = [
        ("版本", "%s %s" % (man.get("version", VERSION), "")),
        ("体积", "%.0f MB" % total_mb if total_mb else "—"),
        ("蛋白", "{:,}".format(layers.get("seq", {}).get("proteins", 0))),
        ("Pfam 模型", "{:,}".format(n_pfam)),
        ("VOG / VFAM", "{:,}".format(n_vogvfam)),
        ("CDD 模型", "{:,}".format(layers.get("cdd", {}).get("models", 0))),
        ("BFVD 模型", "{:,}".format(layers.get("bfvd", {}).get("models", 0))),
    ]
    layer_items = [("Pfam", x) for x in pfam_rows]
    layer_items += [("VOG" if "vog" in (x.get("file") or "") else "VFAM", x) for x in vogvfam_rows]
    if layers.get("bfvd"):
        layer_items.append(("BFVD", {"file": layers["bfvd"].get("file", ""),
                                     "kept": layers["bfvd"].get("models", "")}))
    if layers.get("cdd"):
        layer_items.append(("CDD", {"file": "cdd/%s-%s.cdd" % (NAME, VERSION),
                                    "kept": layers["cdd"].get("models", "")}))
    if layers.get("seq"):
        layer_items.append(("蛋白", {"file": "seq/" + F("prot", "faa"),
                                     "kept": layers["seq"].get("proteins", "")}))
    rows_support = "".join(
        "<tr><td class=mono>%s</td><td>%s</td><td class=num>%s</td><td class=num>%s</td></tr>"
        % (esc(r.get("model_id")), esc(r.get("source")), esc(r.get("n_hits")), esc(r.get("n_proteins")))
        for r in support)
    rows_demo = "".join(
        "<tr><td class=mono>%s</td><td>%s</td><td>%s</td><td><span class=tier>%s</span> %s</td>"
        "<td>%s</td><td class=mono>%s</td></tr>"
        % (esc(r.get("query")), esc(r.get("product") or "—"), esc(r.get("source")),
           esc(r.get("tier")), esc(r.get("confidence")), esc(r.get("conflict")),
           esc(r.get("evidence")))
        for r in demo)
    css = """body{font:14px/1.6 -apple-system,"Microsoft YaHei",sans-serif;color:#1f2d3d;background:#f4f7fa;margin:0;padding:28px}
.wrap{max-width:1080px;margin:auto}
h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:26px 0 10px;color:#24506b}
.sub{color:#63727f;font-size:12.5px;margin-bottom:18px}
.cards{display:flex;gap:12px;flex-wrap:wrap;margin:14px 0 6px}
.card{flex:1 1 150px;background:#fff;border:1px solid #dfe6ec;border-radius:9px;padding:12px 14px}
.card b{display:block;font-size:20px;font-weight:650}.card span{font-size:12px;color:#63727f}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #dfe6ec;border-radius:9px;overflow:hidden}
th,td{padding:7px 10px;border-bottom:1px solid #eef3f8;text-align:left;font-size:13px;vertical-align:top}
th{background:#f8fafc;color:#4a5b6c;font-weight:600}
.mono{font-family:Consolas,monospace;font-size:12px}.num{text-align:right;font-variant-numeric:tabular-nums}
.tier{background:#eaf2f6;color:#24506b;border-radius:4px;padding:1px 6px;font-size:11.5px}
.note{color:#63727f;font-size:12px;margin-top:6px}"""
    cards_html = "".join("<div class=card><b>%s</b><span>%s</span></div>" % (esc(v), esc(k))
                         for k, v in cards)
    layer_rows = "".join(
        "<tr><td>%s</td><td class=mono>%s</td><td class=num>%s</td><td class=num>%s</td><td class=num>%s</td></tr>"
        % (esc(k), esc(x.get("file", "")), esc(x.get("kept", "")),
           esc(x.get("missing", "")), esc(x.get("seconds", "")))
        for k, x in layer_items) or "<tr><td colspan=5>manifest 缺失（建库尚未完成）</td></tr>"
    doc = ("<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'><title>PVDB 报告</title>"
           "<style>" + css + "</style></head><body><div class='wrap'>"
           "<h1>" + esc(man.get("name", "PVDB")) + " · " + esc(man.get("version", VERSION)) + "</h1>"
           "<div class='sub'>" + esc(man.get("scope", "")) + "　" + esc(man.get("hits", "")) + "</div>"
           "<div class='cards'>" + cards_html + "</div>"
           "<h2>各层构成</h2><table><thead><tr><th>层</th><th>文件</th><th>模型 / 序列</th><th>缺失</th><th>耗时(s)</th></tr></thead><tbody>"
           + layer_rows + "</tbody></table>"
           "<h2>支撑度最高的 25 个模型</h2><table><thead><tr><th>model_id</th><th>source</th><th>命中数</th><th>支撑蛋白数</th></tr></thead><tbody>"
           + (rows_support or "<tr><td colspan=4>无 model_support.tsv</td></tr>") + "</tbody></table>"
           "<h2>注释示例（最终判定）</h2><table><thead><tr><th>query</th><th>最终 product</th><th>来源</th><th>tier / 置信度</th><th>冲突</th><th>证据</th></tr></thead><tbody>"
           + (rows_demo or "<tr><td colspan=6>未提供注释示例</td></tr>") + "</tbody></table>"
           "<div class='note'>" + esc(proj_note) + "</div>"
           "<div class='note'>判定级联：序列同源(pident>=40 &amp; qcov>=60) -&gt; HMM 结构域(i-E<=1e-3 &amp; 覆盖>=0.5) -&gt; BFVD(结构域级序列证据, i-E<=1e-3) -&gt; CDD(i-E<=1e-3) -&gt; uncharacterized。序列名与域/BFVD 名不一致时 conflict=1，仍采用序列名。</div>"
           "</div></body></html>")
    with io.open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(doc)
    return out_path


def selftest_proj_profiles(out=None):
    """三档 profile × 固定假命中 的 tier 判定表（--proj-profile 自测）。"""
    out = out or sys.stdout
    pairs = [(85.0, 95.0), (75.0, 85.0), (65.0, 75.0), (55.0, 65.0), (45.0, 55.0)]
    names = ["strict", "balanced", "recall"]
    thr = {n: resolve_proj_thresholds(n) for n in names}
    out.write("投影档位 tier 判定表（固定假命中；最后一组为低于门槛的对照）\n")
    for n in names:
        mark = "  (默认)" if n == PROJ_PROFILE_DEFAULT else ""
        out.write("  %-8s %s%s\n" % (n, format_proj_thresholds(thr[n]), mark))
    header = "%-7s %-6s" % ("pident", "qcov") + "".join("  %-8s" % n for n in names)
    out.write(header + "\n" + "-" * len(header) + "\n")
    for pid, cov in pairs:
        cells = "".join("  %-8s" % projection_tier(pid, cov, thr[n]) for n in names)
        out.write("%-7g %-6g%s\n" % (pid, cov, cells))
    out.write("\n用法: python pvdb_annotate.py annotate --db <db> --query q.faa "
              "--out prefix --proj-profile {strict,balanced,recall}\n")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="PVDB evidence + final-call annotator")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("report"); rp.add_argument("--db", required=True)
    rp.add_argument("--out", required=True); rp.add_argument("--demo", default="")
    rp.add_argument("--proj-profile", choices=sorted(PROJ_PROFILES), default="",
                    help="投影档位（默认取 PVDB_PROJ_PROFILE，再回退 balanced）")
    an = sub.add_parser("annotate"); an.add_argument("--db", required=True)
    an.add_argument("--query", required=True); an.add_argument("--out", required=True)
    an.add_argument("--threads", type=int, default=4)
    an.add_argument("--sign2func", default="")
    an.add_argument("--cleave-thr", type=float, default=None,
                    help="酶切位点阈值（默认取 PVDB_CLEAVE_THR，再回退 2.0）")
    an.add_argument("--family", default="",
                    help="科名，如 Potyviridae；优先加载 meta/*cleave_weights.<Family>.json")
    an.add_argument("--proj-profile", choices=sorted(PROJ_PROFILES), default="",
                    help="投影档位 strict/balanced/recall（默认取 PVDB_PROJ_PROFILE，"
                         "再回退 balanced；显式设置的 4 个阈值环境变量优先）")
    sub.add_parser("selftest", help="打印三档 profile 的 tier 判定表")
    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        return selftest_proj_profiles()
    if a.cmd == "report":
        print(html_report(a.db, a.out, a.demo, profile=a.proj_profile))
        return 0
    summary, rows = annotate(a.db, a.query, a.out, a.threads, a.sign2func,
                             cleave_thr=a.cleave_thr, family=a.family,
                             profile=a.proj_profile)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""full_annotate.py -- "full" evidence layer for the web app (mode=full).

lite_annotate 搜的是 15,000 条蒸馏参考；这里的 full 模式换两件东西：

  1. **参考集换成全量**：直接比对 analysis/hyp_protein/pv_all_cds.faa 的
     29,053 条 curated CDS（= cds_annot.tsv 的 29,038 行），建独立 BLAST 库
     ``full_blast``（不覆盖 lite 的 ``lite_blast``，两种模式可并行存在）。
     精简库为了装进 15k 会丢掉家族尾部的成员，full 不再丢。
  2. **命名与判定换成 pipeline 口径**：
     - 命名级联 homology → cluster consensus（后者记 E1_cluster_propagated，
       lite 模式只会有 E4/E0）；
     - is_gene_call 用 annotate_engine 的同一套门槛
       （pident>=40 且 qcov>=60 且 E<=1e-5；命中我们自己的 curated CDS
       则 pident>=95 且 qcov>=90），lite 模式是"有功能名就算"。

仍然**不是** de novo HMM：Pfam/VOG/RVDB 的 hmmscan 需要构建服务器
（diamond/hmmscan + 8.7 GB profile 库），网页机只有 3 GB 内存、1.9 GB 空闲
磁盘且连不到构建服务器。这条路的入口是 ``run_pipeline.sh``，full 模式在任务
备注里照旧写清楚。
"""
from __future__ import annotations

import io
import os
import re
import subprocess

import lite_annotate

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(MODULE_DIR)))

#: 全量参考：所有 curated CDS 的蛋白序列
REF_FAA = os.path.join(REPO, "analysis", "hyp_protein", "pv_all_cds.faa")
#: 每条 CDS 的注释（canonical_function / domains / family / evidence_tier …）
ANNOT_TSV = os.path.join(REPO, "analysis", "protein_annotation", "cds_annot.tsv")

DB_BASENAME = "full_blast"

#: cds_annot.evidence_tier 里能直接当"名字可信"用的层级；verbatim 是 GenBank
#: 原始注释，等同 homology 命名。
TIER_HOMOLOGY = "E4_our_cds_homology"
TIER_CLUSTER = "E1_cluster_propagated"
TIER_NONE = "E0_unannotated"

#: pipeline 的基因判定门槛（annotate_engine.GATE_* / CURATED_*）
GATE_PIDENT = 40.0
GATE_QCOV = 60.0
GATE_EVALUE = 1e-5
CURATED_PIDENT = 95.0
CURATED_QCOV = 90.0

_HDR = re.compile(r"^lcl\|(?P<acc>.+?)_prot_(?P<pid>.+?)_\d+$")
_ACC_PID = re.compile(r"^lcl\|(?P<acc>.+?)_prot_")

_COUNT = {"n": 0}


def n_reference_seqs():
    """全量参考的序列条数（只数 FASTA header，不建库；进程内缓存）。"""
    if _COUNT["n"] or not os.path.isfile(REF_FAA):
        return _COUNT["n"]
    n = 0
    with io.open(REF_FAA, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                n += 1
    _COUNT["n"] = n
    return n



def _sseq_key(sid):
    """BLAST 的 sseqid -> cds_annot.key（accession|protein_id）。

    头形如 ``lcl|NC_116488.1_prot_YP_013024979.1_1``；少数记录（26 条）
    没有 protein_id，返回空串（命中它们的 ORF 按 E0 处理）。
    """
    m = _HDR.match(sid or "")
    return "%s|%s" % (m.group("acc"), m.group("pid")) if m else ""


class FullRef(lite_annotate.LiteRef):
    """全量参考 + pipeline 口径命名。接口与 LiteRef 对齐（search/annotate/rows）。"""

    def __init__(self, threads=4, evalue=1e-5, min_pident=30.0,
                 min_qcov=40.0, timeout=900):
        # LiteRef.__init__ 会调用下面两个 override，ref_tsv 只是占位
        super().__init__(ref_tsv=ANNOT_TSV, ref_faa=REF_FAA, threads=threads,
                         evalue=evalue, min_pident=min_pident,
                         min_qcov=min_qcov, timeout=timeout)

    # -- loading -----------------------------------------------------------
    def _load(self):
        self.problem = ""
        if not os.path.isfile(ANNOT_TSV) or not os.path.isfile(REF_FAA):
            self.problem = ("full reference missing (need "
                            "analysis/protein_annotation/cds_annot.tsv + "
                            "analysis/hyp_protein/pv_all_cds.faa)")
            return
        by_key = {}
        with io.open(ANNOT_TSV, "r", encoding="utf-8", errors="replace",
                     newline="") as fh:
            header = fh.readline().rstrip("\r\n").split("\t")
            for line in fh:
                line = line.rstrip("\r\n")
                if not line:
                    continue
                parts = line.split("\t")
                if len(parts) < len(header):
                    parts += [""] * (len(header) - len(parts))
                row = dict(zip(header, parts))
                key = "%s|%s" % ((row.get("accession") or "").strip(),
                                 (row.get("protein_id") or "").strip())
                if key != "|":
                    by_key[key] = row
        # sseqid -> row，segment_orfs 与 annotate 都按 sseqid 取值
        rows = {}
        with io.open(REF_FAA, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.startswith(">"):
                    continue
                sid = line[1:].split(None, 1)[0]
                row = by_key.get(_sseq_key(sid))
                if row is not None:
                    rows[sid] = row
        self.rows = rows
        self.order = list(rows)
        self.n_annot = len(by_key)
        if not rows:
            self.problem = "no overlap between pv_all_cds.faa headers and cds_annot.tsv"
        # LiteRef 在它自己的 _load 末尾探测后端；我们 override 了 _load，得自己来
        self.backend, self.db_path = self._probe_backend()
        if self.backend == "none" and not self.problem:
            self.problem = "no protein search backend on PATH (blastp/mmseqs)"

    def _probe_backend(self):
        if self.blastp:
            db = _ensure_db(self)
            if db:
                return "blastp-db", db
            return "blastp-subject", None
        if self.mmseqs:
            return "mmseqs", None
        return "none", None

    # -- search ------------------------------------------------------------
    def _run_search(self, qfa, workdir):
        """同 LiteRef，但每个 query 保留 25 个目标（lite 是 5）。

        成分分段（segment_orfs）靠多个 HSP 才能把融合 ORF 切开，全量参考
        下多留目标是有意义的；BLAST 对 29k 库的这点开销可以忽略。
        """
        if self.backend == "blastp-db":
            cmd = [self.blastp, "-query", qfa, "-db", self.db_path,
                   "-outfmt", lite_annotate.BLAST_OUTFMT,
                   "-evalue", str(self.evalue),
                   "-max_target_seqs", "25",
                   "-num_threads", str(self.threads)]
        elif self.backend == "blastp-subject":
            cmd = [self.blastp, "-query", qfa, "-subject", self.ref_faa,
                   "-outfmt", lite_annotate.BLAST_OUTFMT,
                   "-evalue", str(self.evalue),
                   "-max_target_seqs", "25"]
        else:
            return super()._run_search(qfa, workdir)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=self.timeout, errors="replace")
        except Exception as exc:      # pragma: no cover - env specific
            self.problem = "search failed: %s" % exc
            return ""
        if proc.returncode != 0:
            self.problem = (proc.stderr or "").strip()[:400]
            return ""
        return proc.stdout

    # -- annotation --------------------------------------------------------
    def annotate(self, queries, workdir=None):
        hits = self.search(queries, workdir=workdir)
        out = {}
        for qid in queries:
            hit = hits.get(qid)
            row = self.rows.get(hit["ref_id"]) if hit else None
            if not hit or row is None:
                out[qid] = self._empty()
                continue
            fn = (row.get("canonical_function") or "").strip()
            if fn.lower() in lite_annotate.UNINFORMATIVE:
                fn = ""
            source, tier = "homology", TIER_HOMOLOGY
            if not fn:
                # 直接命中没有功能名：退到同源簇共识（E1，lite 模式没有这一档）
                fn = (row.get("family_consensus") or "").strip()
                if fn.lower() in lite_annotate.UNINFORMATIVE:
                    fn = ""
                source, tier = "consensus_cluster", TIER_CLUSTER
            if not fn:
                out[qid] = self._empty(ref_id=hit["ref_id"],
                                       pident=hit["pident"],
                                       evalue=hit["evalue"])
                out[qid]["_pident"] = hit["pident"]
                out[qid]["_qcov"] = hit["qcov"]
                out[qid]["_evalue"] = hit["evalue"]
                continue
            pid = hit["pident"]
            conf = "high" if pid >= 90 else ("medium" if pid >= 50 else "low")
            fam_id = (row.get("family_id") or "").strip()
            fam_size = (row.get("family_size") or "").strip()
            fam_species = (row.get("family_n_species") or "").strip()
            desc = (row.get("verbatim_function") or "").strip()
            extra = []
            if fam_id:
                extra.append("%s n=%s sp=%s" % (fam_id, fam_size or "?",
                                                fam_species or "?"))
            ref_tier = (row.get("evidence_tier") or "").strip()
            if ref_tier:
                extra.append("ref=%s" % ref_tier)
            out[qid] = {
                "canonical_function": fn,
                "function_source": source,
                "function_confidence": conf,
                "domains": lite_annotate._trim_domains(
                    row.get("domain_architecture", "")),
                "diamond_ref": hit["ref_id"],
                "diamond_pid": "%.1f" % pid,
                "diamond_eval": "%.3g" % hit["evalue"],
                "tier": tier,
                "diamond_desc": " · ".join([x for x in [desc] + extra if x]),
                "naming_ref": "%s|%s" % (row.get("accession", ""),
                                         row.get("protein_id", "")),
                "ref_species": row.get("species", ""),
                "ref_family": row.get("family", ""),
                "ref_family_id": fam_id,
                "qcov": "%.0f" % hit["qcov"],
                "_pident": pid,
                "_qcov": hit["qcov"],
                "_evalue": hit["evalue"],
                "_ref_tier": ref_tier,
            }
        return out

    @staticmethod
    def gene_call(ann):
        """annotate_engine 的基因判定门槛 -> (is_gene_call, call_reason)。

        (a) 同源：pident>=40 且 qcov>=60 且 E<=1e-5
        (b) 命中我们自己的 curated CDS：pident>=95 且 qcov>=90
        这里用 qcov 代替 aln/min(qlen,slen)（无 subject 长度时是它的上界）。
        """
        if not ann:
            return "0", "no_evidence"
        pid = float(ann.get("_pident") or 0.0)
        qcov = float(ann.get("_qcov") or 0.0)
        ev = float(ann.get("_evalue") or 1.0)
        reasons = []
        if pid >= GATE_PIDENT and qcov >= GATE_QCOV and ev <= GATE_EVALUE:
            reasons.append("diamond")
        if pid >= CURATED_PIDENT and qcov >= CURATED_QCOV:
            reasons.append("curated")
        if not reasons:
            return "0", "no_evidence"
        return "1", "+".join(reasons)

    # -- introspection -----------------------------------------------------
    def meta(self):
        base = super().meta()
        base.update({
            "mode": "full",
            "reference": "analysis/hyp_protein/pv_all_cds.faa (all curated CDS)",
            "n_annot": getattr(self, "n_annot", 0),
            "gate": {"pident": GATE_PIDENT, "qcov": GATE_QCOV,
                     "evalue": GATE_EVALUE,
                     "curated_pident": CURATED_PIDENT,
                     "curated_qcov": CURATED_QCOV},
        })
        return base


def _ascii_ok(path):
    try:
        path.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _ensure_db(ref):
    """建/复用独立的全量 BLAST 库（basename full_blast，绝不碰 lite_blast）。"""
    if not ref.makeblastdb or not os.path.isfile(REF_FAA):
        return ""
    try:
        ref_mtime = os.path.getmtime(REF_FAA)
    except OSError:
        ref_mtime = 0
    for d in lite_annotate.db_candidates():
        if not _ascii_ok(d):
            continue
        base = os.path.join(d, DB_BASENAME)
        pin = base + ".pin"
        if os.path.isfile(pin) and os.path.getmtime(pin) + 1 >= ref_mtime:
            return base
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            continue
        try:
            proc = subprocess.run(
                [ref.makeblastdb, "-in", REF_FAA, "-dbtype", "prot",
                 "-out", base],
                capture_output=True, text=True, timeout=900, errors="replace")
        except Exception:
            continue
        if proc.returncode == 0 and os.path.isfile(pin):
            return base
    return ""

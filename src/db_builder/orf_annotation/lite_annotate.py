#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lite_annotate.py -- offline "local annotation" for src/db_builder/orf_annotation's web app.

The full pipeline (`run_pipeline.sh`) needs the build server: DIAMOND against a
715k-representative viral reference plus hmmscan against Pfam/VOG/VFDB (~15 min
per genome).  A Flask app on a laptop cannot do that, so the app annotates
predicted ORFs against a *light* local reference distilled from our own 29,053
CDS (`build_lite_ref.py` -> `static_data/orfann_lite_ref.{tsv,faa}`).

Search backends, in order of preference (probed, never assumed):

    1. ``blastp -db <lite_blast>``   -- needs makeblastdb; fastest, threaded
    2. ``blastp -subject <ref.faa>`` -- no database needed, single-threaded
    3. ``mmseqs easy-search``        -- if BLAST is absent but mmseqs is present
    4. none -> ``available() == False`` and the app reports "server-only mode"

Windows note: BLAST's LMDB database cannot be created inside a path containing
non-ASCII characters (``mdb_env_open: 系统找不到指定的路径``).  ``ensure_db()``
therefore builds the database in the first ASCII-only candidate directory
(env ``ORFANN_BLASTDB_DIR`` -> module ``static_data`` -> %TEMP% -> %LOCALAPPDATA%)
and falls back to ``-subject`` searching if none is writable.

Evidence vocabulary matches `annotate_engine.py` so the tables are comparable:
    function_source = 'homology' | 'none'
    tier            = 'E4_our_cds_homology' | 'E0_unannotated'
    function_confidence = high (>=90 % id) | medium (>=50 %) | low
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))

REF_TSV = os.path.join(MODULE_DIR, "static_data", "orfann_lite_ref.tsv")
REF_FAA = os.path.join(MODULE_DIR, "static_data", "orfann_lite_ref.faa")
DB_BASENAME = "lite_blast"

TIER_LOCAL = "E4_our_cds_homology"
TIER_NONE = "E0_unannotated"

# strings that carry no gene-level information (the B1 finding: domain models and
# hypothetical entries name almost every hit, but the name is not the gene)
UNINFORMATIVE = {
    "", "hypothetical protein", "unknown protein", "uncharacterized protein",
    "putative uncharacterized protein", "putative protein", "protein",
    "predicted protein", "orf", "unnamed protein product", "conserved protein",
    "pseudoprotein",
}

# BLAST 2.13 accepts but silently drops ``scovhsp`` for protein queries, which
# yields 7 columns instead of 8 -- keep the spec minimal (7) so the parser and
# the output agree.  mmseqs writes its own 8-column layout (see _parse).
# 2026-11: +qstart/qend (segment_orfs 需要每个 HSP 的坐标才能分段).
BLAST_OUTFMT = "6 qseqid sseqid pident length qcovhsp evalue bitscore qstart qend"


class LiteRef:
    """Light local protein reference + best-hit search."""

    def __init__(self, ref_tsv=REF_TSV, ref_faa=REF_FAA, threads=4,
                 evalue=1e-3, min_pident=30.0, min_qcov=60.0, timeout=600):
        self.ref_tsv = ref_tsv
        self.ref_faa = ref_faa
        self.threads = max(1, int(threads))
        self.evalue = float(evalue)
        self.min_pident = float(min_pident)
        self.min_qcov = float(min_qcov)
        self.timeout = timeout
        self.rows = {}
        self.order = []
        self.backend = "none"
        self.db_path = None
        self.problem = ""
        self.blastp = shutil.which("blastp")
        self.mmseqs = shutil.which("mmseqs")
        self.makeblastdb = shutil.which("makeblastdb")
        self._load()

    # -- loading -----------------------------------------------------------
    def _load(self):
        if not os.path.isfile(self.ref_tsv) or not os.path.isfile(self.ref_faa):
            self.problem = ("lite reference missing (run "
                            "build_lite_ref.py)")
            return
        with open(self.ref_tsv, "r", encoding="utf-8", errors="replace",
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
                rid = row.get("ref_id")
                if rid:
                    self.rows[rid] = row
                    self.order.append(rid)
        self.backend, self.db_path = self._probe_backend()

    def _probe_backend(self):
        if self.blastp:
            db = ensure_db(self)
            if db:
                return "blastp-db", db
            return "blastp-subject", None
        if self.mmseqs:
            return "mmseqs", None
        return "none", None

    # -- introspection -----------------------------------------------------
    def available(self):
        return bool(self.rows) and self.backend != "none"

    def meta(self):
        meta = {
            "available": self.available(),
            "backend": self.backend,
            "n_refs": len(self.rows),
            "blastp": self.blastp or "",
            "mmseqs": self.mmseqs or "",
            "makeblastdb": self.makeblastdb or "",
            "db_path": self.db_path or "",
            "problem": self.problem,
            "thresholds": {
                "evalue": self.evalue, "min_pident": self.min_pident,
                "min_qcov": self.min_qcov,
            },
            "source": "analysis/protein_annotation/cds_annot.tsv "
                      "+ families.tsv (our 29,053 CDS, subsampled)",
        }
        stats_path = os.path.join(MODULE_DIR, "static_data", "LITE_REF_STATS.txt")
        if os.path.isfile(stats_path):
            stats = {}
            with open(stats_path, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.startswith("#") or not line.strip():
                        continue
                    parts = line.rstrip("\r\n").split(None, 1)
                    if len(parts) == 2:
                        stats[parts[0]] = parts[1]
            meta["build_stats"] = stats
        return meta

    # -- search ------------------------------------------------------------
    def search(self, queries, workdir=None):
        """queries: {orf_id: protein}. Returns {orf_id: best hit dict}."""
        if not queries or not self.available():
            return {}
        workdir = workdir or tempfile.mkdtemp(prefix="orfann_q_")
        os.makedirs(workdir, exist_ok=True)
        qfa = os.path.join(workdir, "queries.faa")
        with open(qfa, "w", encoding="utf-8", newline="\n") as fh:
            for qid, seq in queries.items():
                if not seq:
                    continue
                fh.write(">%s\n" % qid)
                for i in range(0, len(seq), 60):
                    fh.write(seq[i:i + 60] + "\n")
        raw = self._run_search(qfa, workdir)
        return self._parse(raw, fmt=("mmseqs" if self.backend == "mmseqs" else "blast"))

    def _run_search(self, qfa, workdir):
        if self.backend == "blastp-db":
            cmd = [self.blastp, "-query", qfa, "-db", self.db_path,
                   "-outfmt", BLAST_OUTFMT, "-evalue", str(self.evalue),
                   "-max_target_seqs", "5", "-num_threads", str(self.threads)]
        elif self.backend == "blastp-subject":
            cmd = [self.blastp, "-query", qfa, "-subject", self.ref_faa,
                   "-outfmt", BLAST_OUTFMT, "-evalue", str(self.evalue),
                   "-max_target_seqs", "5"]
        elif self.backend == "mmseqs":
            out = os.path.join(workdir, "mmseqs.tsv")
            tmp = os.path.join(workdir, "mmseqs_tmp")
            cmd = [self.mmseqs, "easy-search", qfa, self.ref_faa, out, tmp,
                   "-e", str(self.evalue), "--max-seqs", "5",
                   "--format-output",
                   "query,target,pident,alnlen,qcov,tcov,evalue,bits,qstart,qend",
                   "--threads", str(self.threads)]
        else:
            return ""
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=self.timeout,
                                  errors="replace")
        except Exception as exc:  # pragma: no cover - env specific
            self.problem = "search failed: %s" % exc
            return ""
        if proc.returncode != 0:
            self.problem = (proc.stderr or "").strip()[:400]
            return ""
        if self.backend == "mmseqs":
            with open(os.path.join(workdir, "mmseqs.tsv"), "r",
                      encoding="utf-8", errors="replace") as fh:
                return fh.read()
        return proc.stdout

    def _parse(self, raw, fmt="blast", keep_all=False):
        """按身份/覆盖门槛过滤后，每个 query 的命中（bitscore 降序）。

        blast  : qseqid sseqid pident length qcovhsp evalue bitscore [qstart qend]
        mmseqs : query target pident alnlen qcov tcov evalue bits [qstart qend]

        默认返回 {qid: 最优 hit}（旧契约，search()/annotate() 用）；
        ``keep_all=True`` 返回 ({qid: [hit,...]}, best) —— segment_orfs 需要
        全部 HSP 才能把融合 ORF 拆成成分段。
        """
        best = {}
        all_hits = {}
        for line in (raw or "").splitlines():
            parts = line.rstrip("\r\n").split("\t")
            if fmt == "mmseqs":
                if len(parts) < 8:
                    continue
                qid, sid, pident, alnlen, qcov, _tcov, ev, bits = parts[:8]
                qs = parts[8] if len(parts) > 8 else "0"
                qe = parts[9] if len(parts) > 9 else "0"
            else:
                if len(parts) < 7:
                    continue
                qid, sid, pident, alnlen, qcov, ev, bits = parts[:7]
                qs = parts[7] if len(parts) > 7 else "0"
                qe = parts[8] if len(parts) > 8 else "0"
            try:
                rec = {
                    "ref_id": sid,
                    "pident": float(pident),
                    "alnlen": int(float(alnlen)),
                    "qcov": float(qcov),
                    "evalue": float(ev),
                    "bitscore": float(bits),
                    "qstart": int(float(qs)) if qs else 0,
                    "qend": int(float(qe)) if qe else 0,
                }
            except ValueError:
                continue
            if rec["pident"] < self.min_pident or rec["qcov"] < self.min_qcov:
                continue
            all_hits.setdefault(qid, []).append(rec)
            prev = best.get(qid)
            if prev is None or rec["bitscore"] > prev["bitscore"]:
                best[qid] = rec
        for lst in all_hits.values():
            lst.sort(key=lambda r: -r["bitscore"])
        return (all_hits, best) if keep_all else best

    # -- all-hits search (segment_orfs) -------------------------------------
    def search_hits(self, queries, workdir=None, min_qcov=None, min_pident=None):
        """{orf_id: [hit,...]}（bitscore 降序，带 qstart/qend）。

        search() 只保留最优命中，成分信息会丢——融合 ORF 的成分分段需要
        每个成分自己的 HSP，所以单独开这个口子。

        min_qcov/min_pident: 可选地放宽本调用的门槛（不改动实例默认值）。
        成分段常常只覆盖 query 的一部分，默认的 min_qcov=60 会把短成分段
        先滤掉；segment_orfs 自己还有 min_seg_aa / min_pident / 覆盖规则，
        所以这里放宽是安全的。临时改 self 值是因为 _parse 直接读它们；
        gunicorn sync worker 一次处理一个请求，无并发竞争。
        """
        if not queries or not self.available():
            return {}
        workdir = workdir or tempfile.mkdtemp(prefix="orfann_q_")
        os.makedirs(workdir, exist_ok=True)
        qfa = os.path.join(workdir, "queries.faa")
        with open(qfa, "w", encoding="utf-8", newline="\n") as fh:
            for qid, seq in queries.items():
                if not seq:
                    continue
                fh.write(">%s\n" % qid)
                for i in range(0, len(seq), 60):
                    fh.write(seq[i:i + 60] + "\n")
        old = None
        if min_qcov is not None or min_pident is not None:
            old = (self.min_qcov, self.min_pident)
            self.min_qcov = float(min_qcov) if min_qcov is not None else old[0]
            self.min_pident = (float(min_pident)
                               if min_pident is not None else old[1])
        try:
            raw = self._run_search(qfa, workdir)
            all_hits, _best = self._parse(
                raw, fmt=("mmseqs" if self.backend == "mmseqs" else "blast"),
                keep_all=True)
        finally:
            if old is not None:
                self.min_qcov, self.min_pident = old
        return all_hits

    # -- annotation --------------------------------------------------------
    def annotate(self, queries, workdir=None, fallback_name="protein"):
        """Return {orf_id: annotation dict} for every query id."""
        hits = self.search(queries, workdir=workdir)
        out = {}
        for qid in queries:
            hit = hits.get(qid)
            row = self.rows.get(hit["ref_id"]) if hit else None
            if not hit or row is None:
                out[qid] = self._empty()
                continue
            fn = (row.get("canonical_function") or "").strip()
            if fn.lower() in UNINFORMATIVE:
                fn = fn or ""
            if not fn:
                out[qid] = self._empty(ref_id=hit["ref_id"],
                                       pident=hit["pident"],
                                       evalue=hit["evalue"])
                continue
            pid = hit["pident"]
            conf = "high" if pid >= 90 else ("medium" if pid >= 50 else "low")
            out[qid] = {
                "canonical_function": fn,
                "function_source": "homology",
                "function_confidence": conf,
                "domains": _trim_domains(row.get("domains", "")),
                "diamond_ref": hit["ref_id"],
                "diamond_pid": "%.1f" % pid,
                "diamond_eval": "%.3g" % hit["evalue"],
                "tier": TIER_LOCAL,
                "diamond_desc": _describe(row, hit),
                "naming_ref": "%s|%s" % (row.get("accession", ""),
                                         row.get("protein_id", "")),
                "ref_species": row.get("species", ""),
                "ref_family": row.get("family", ""),
                "ref_family_id": row.get("family_id", ""),
                "qcov": "%.0f" % hit["qcov"],
            }
        return out

    @staticmethod
    def _empty(ref_id="", pident=None, evalue=None):
        return {
            "canonical_function": "",
            "function_source": "none",
            "function_confidence": "none",
            "domains": "",
            "diamond_ref": ref_id,
            "diamond_pid": ("%.1f" % pident) if pident is not None else "",
            "diamond_eval": ("%.3g" % evalue) if evalue is not None else "",
            "tier": TIER_NONE,
            "diamond_desc": "",
            "naming_ref": "",
            "ref_species": "",
            "ref_family": "",
            "ref_family_id": "",
            "qcov": "",
        }


def _trim_domains(text, limit=10):
    parts = [p.strip() for p in (text or "").split(";") if p.strip()]
    return ";".join(parts[:limit])


def _describe(row, hit):
    fn = (row.get("canonical_function") or "").strip() or "protein"
    sp = (row.get("species") or "").strip()
    fam = (row.get("family") or "").strip()
    tail = " · ".join(x for x in (sp, fam) if x)
    return "%s%s (%d aa, %.1f%% id)" % (
        fn, (" — " + tail) if tail else "", int(hit.get("alnlen") or 0),
        hit.get("pident") or 0.0)


# --------------------------------------------------------------------------
# BLAST database handling
# --------------------------------------------------------------------------
def _is_ascii_path(path):
    try:
        path.encode("ascii")
        return True
    except (UnicodeEncodeError, AttributeError):
        return False


def db_candidates():
    """Directories to try for the BLAST database, most specific first."""
    cands = []
    env = os.environ.get("ORFANN_BLASTDB_DIR")
    if env:
        cands.append(env)
    cands.append(os.path.join(MODULE_DIR, "static_data"))
    tmp = tempfile.gettempdir()
    if tmp:
        cands.append(os.path.join(tmp, "orfann_lite_blast"))
    local = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME")
    if local:
        cands.append(os.path.join(local, "orfann_lite_blast"))
    seen, out = set(), []
    for c in cands:
        c = os.path.abspath(c)
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def find_db(ref_faa=REF_FAA):
    """Return the newest existing BLAST db base older than ref_faa, else ''."""
    try:
        ref_mtime = os.path.getmtime(ref_faa)
    except OSError:
        return ""
    for d in db_candidates():
        base = os.path.join(d, DB_BASENAME)
        pin = base + ".pin"
        if not os.path.isfile(pin):
            continue
        # a db older than the reference FASTA is stale: rebuild it
        if os.path.getmtime(pin) + 1 < ref_mtime:
            continue
        return base
    return ""


def ensure_db(ref, force=False):
    """Build (or reuse) the BLAST database; return its base path or ''."""
    if not ref.makeblastdb or not os.path.isfile(ref.ref_faa):
        return ""
    if not force:
        existing = find_db(ref.ref_faa)
        if existing:
            return existing
    for d in db_candidates():
        # BLAST's LMDB fails on non-ASCII paths, so only try ASCII ones
        if not _is_ascii_path(d):
            continue
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            continue
        base = os.path.join(d, DB_BASENAME)
        try:
            proc = subprocess.run(
                [ref.makeblastdb, "-in", ref.ref_faa, "-dbtype", "prot",
                 "-out", base],
                capture_output=True, text=True, timeout=300, errors="replace")
        except Exception:
            continue
        if proc.returncode == 0 and os.path.isfile(base + ".pin"):
            return base
    return ""


def probe(verbose=True):
    """Command-line report: what a browser submit will use for annotation."""
    ref = LiteRef()
    meta = ref.meta()
    lines = ["lite reference : %d proteins" % meta["n_refs"],
             "backend        : %s" % meta["backend"],
             "blast db       : %s" % (meta["db_path"] or "-"),
             "available      : %s" % meta["available"]]
    if meta["problem"]:
        lines.append("problem        : %s" % meta["problem"])
    text = "\n".join(lines)
    if verbose:
        print(text)
    return meta


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(probe(), indent=2, ensure_ascii=False))
    sys.exit(0)

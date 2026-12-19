#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""H2_assign_families.py — 给「新增 CDS 蛋白」分配 family_id（既有科 or 新族）

三层降级（每一层都独立可跑，越往下越不需要外部依赖）
------------------------------------------------------
L1 基因组继承（无需任何工具）
   新蛋白所属基因组的 ICTV Family（data/site/Plant_Virus_Full.Info.tsv）
   → 直接落在注释层的 family 命名空间（analysis/protein_annotation/families.tsv）
   → family_source=genome。这是绝大多数新病毒的情形，离线也能出结果。

L2 聚类 + 回比既有代表集（需要 mmseqs/diamond：本地 PATH 或 ssh 到计算服务器）
   * mmseqs easy-cluster 新蛋白（A1 同参：--min-seq-id 0.3 -c 0.5 --cov-mode 0 -s 7）
   * mmseqs easy-search 新蛋白 vs ~/hyp_annot_20261029/out/A1_cluster_rep_seq.fasta
     （本地没有该文件时，用 analysis/hyp_protein/A1_cluster_cluster.tsv 的第一列
      + pv_all_cds.faa 现搭一份 rep 集，口径与服务器一致）
   → 命中（pident≥40% & qcov≥60%，沿用 ANNOTATION_REPORT E3/E4 命名阈值）且 rep 有 family
     时补全 L1 空缺；L1 与命中科不一致 → conflict=1（供 H4/H5 盯跨科污染）

L3 新族候选
   既没继承、也没命中 → 按聚类簇给 NEWF_000N；无聚类时给 UNASSIGNED（不猜）

产出
----
  stage/new_families.tsv        每蛋白一行（family_id / 来源 / 命中证据 / conflict）
  stage/new_families.stats.json 汇总（各来源计数、失败原因、是否 SKIP）

离线/工具缺失：写出仍能算出的部分 + status=SKIP/PARTIAL，退出码 0。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent.parent
PIPE = REPO / "src/db_builder/prepare"
DATA = Path(os.environ.get("PVDB_DATA", str(REPO / "data" / "site")))
STAGE = Path(os.environ.get("PA_STAGE", str(PIPE / "stage")))
PA_DIR = Path(os.environ.get("PA_ANNOT_DIR", str(REPO / "analysis" / "protein_annotation")))

FULL_INFO = DATA / "Plant_Virus_Full.Info.tsv"
PROT_FAA = DATA / "new_cds_stage.faa"           # 默认读 H1 暂存
CDS_META = REPO / "analysis" / "hyp_protein" / "pv_cds_meta.tsv"
A1_CLUSTER = REPO / "analysis" / "hyp_protein" / "A1_cluster_cluster.tsv"
A1_ALL_CDS = REPO / "analysis" / "hyp_protein" / "pv_all_cds.faa"
FAMILIES_TSV = PA_DIR / "families.tsv"
REMOTE_DIR = os.environ.get("PA_REMOTE_DIR", "hyp_annot_20261029")
SSH_ALIAS = os.environ.get("PA_SSH", "success")

HDR_ACC = re.compile(r"^>lcl\|(?P<acc>[^_|]+(?:_[^_|]+)*?)_prot_(?P<pid>[^_\s\]]+)")
TAG = re.compile(r"\[(?P<k>[a-z_]+)=(?P<v>[^\]]*)\]")
NAMED_MIN_PID = float(os.environ.get("PA_MIN_PIDENT", "40"))
NAMED_MIN_QCOV = float(os.environ.get("PA_MIN_QCOV", "0.60"))


def log(msg: str) -> None:
    print(f"[H2 {datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def run(cmd, timeout=3600, check=False):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"{type(exc).__name__}: {exc}"
    if check and r.returncode != 0:
        return None, (r.stderr or r.stdout or f"rc={r.returncode}").strip()[:400]
    return r, ""


def ssh(remote_cmd: str, timeout=120) -> tuple:
    return run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
                SSH_ALIAS, remote_cmd], timeout=timeout)


def ssh_ok() -> bool:
    r, err = ssh("echo PA_OK", timeout=40)
    return bool(r and r.returncode == 0 and "PA_OK" in (r.stdout or ""))


def scp_to(local: Path, remote: str) -> str:
    r, err = run(["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
                  str(local), f"{SSH_ALIAS}:{remote}"], timeout=900)
    return "" if (r and r.returncode == 0) else (err or "scp failed")


def scp_from(remote: str, local: Path) -> str:
    local.parent.mkdir(parents=True, exist_ok=True)
    r, err = run(["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
                  f"{SSH_ALIAS}:{remote}", str(local)], timeout=900)
    return "" if (r and r.returncode == 0) else (err or "scp failed")


# ═══════════════════════════════════════════════════════════
#  FASTA / 注释层 schema 适配
# ═══════════════════════════════════════════════════════════

def parse_faa(path: Path) -> list:
    """→ [{key, genome, pid, product, location, seq}]，key=ACC|PID（F_merge 口径）"""
    out = []
    cur = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith(">"):
                if cur:
                    out.append(cur)
                token = line[1:].split()[0] if line[1:].split() else ""
                key = _qid2key(token)
                if "|" not in key:
                    cur = None
                    continue
                acc, pid = key.split("|", 1)
                tags = {mm.group("k"): mm.group("v") for mm in TAG.finditer(line)}
                cur = {"key": key, "genome": acc, "pid": pid,
                       "product": tags.get("protein", ""),
                       "location": tags.get("location", ""),
                       "seq": []}
            elif cur is not None:
                cur["seq"].append(line.strip())
    if cur:
        out.append(cur)
    for c in out:
        c["seq"] = "".join(c["seq"]).replace("*", "")
    return out


def genome_family_map() -> dict:
    """Full.Info: Accession(去版本) → Family。"""
    m = {}
    if not FULL_INFO.exists():
        return m
    with open(FULL_INFO, encoding="utf-8", errors="replace") as fh:
        hdr = fh.readline().rstrip("\n").split("\t")
        ix = {k: i for i, k in enumerate(hdr)}
        if "Accession" not in ix:
            return m
        jf = ix.get("Family")
        for line in fh:
            p = line.rstrip("\n").split("\t")
            if len(p) <= ix["Accession"]:
                continue
            a = p[ix["Accession"]].split(".")[0].upper()
            if jf is not None and len(p) > jf:
                m[a] = p[jf]
    return m


def existing_family_universe() -> set:
    """注释层已登记的 family（Agent B 的 families.tsv 优先，退化到 pv_cds_meta）。"""
    fams = set()
    if FAMILIES_TSV.exists():
        with open(FAMILIES_TSV, encoding="utf-8", errors="replace") as fh:
            hdr = fh.readline().rstrip("\n").split("\t")
            ix = {k: i for i, k in enumerate(hdr)}
            col = next((ix[k] for k in ("family_id", "Family", "family", "name") if k in ix), 0)
            for line in fh:
                p = line.rstrip("\n").split("\t")
                if len(p) > col and p[col].strip():
                    fams.add(p[col].strip())
    if not fams and CDS_META.exists():
        with open(CDS_META, encoding="utf-8", errors="replace") as fh:
            hdr = fh.readline().rstrip("\n").split("\t")
            ix = {k: i for i, k in enumerate(hdr)}
            if "family" in ix:
                for line in fh:
                    p = line.rstrip("\n").split("\t")
                    if len(p) > ix["family"] and p[ix["family"]].strip():
                        fams.add(p[ix["family"]].strip())
    return fams


def rep_family_map() -> dict:
    """rep 蛋白 key(ACC|PID) → family（注释层 cds_annot.tsv，退化到 pv_cds_meta）。"""
    m = {}
    for cand, keycol, famcol in (
            (PA_DIR / "cds_annot.tsv", ("protein_key", "cds_key", "key"), ("family", "family_id")),
            (CDS_META, ("protein_id",), ("family",))):
        if not cand.exists():
            continue
        with open(cand, encoding="utf-8", errors="replace") as fh:
            hdr = fh.readline().rstrip("\n").split("\t")
            ix = {k: i for i, k in enumerate(hdr)}
            kc = next((ix[k] for k in keycol if k in ix), None)
            fc = next((ix[k] for k in famcol if k in ix), None)
            if kc is None or fc is None:
                continue
            for line in fh:
                p = line.rstrip("\n").split("\t")
                if len(p) <= max(kc, fc) or not p[fc].strip():
                    continue
                k = p[kc].strip()
                if cand == CDS_META and "accession" in ix:
                    k = f"{p[ix['accession']]}|{k}"
                m.setdefault(k, p[fc].strip())
        if m:
            break
    return m


# ═══════════════════════════════════════════════════════════
#  代表集 / 聚类 / 回比
# ═══════════════════════════════════════════════════════════

def local_rep_fasta(out: Path) -> Path | None:
    """本地无 A1_cluster_rep_seq.fasta 时，从 cluster.tsv 第一列 + pv_all_cds.faa 现搭。"""
    if not (A1_CLUSTER.exists() and A1_ALL_CDS.exists()):
        return None
    if out.exists() and out.stat().st_size > 0:
        return out
    reps = set()
    with open(A1_CLUSTER, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            col = line.split("\t", 1)[0].strip()
            if col:
                reps.add(col)
    n = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    keep = False
    with open(A1_ALL_CDS, encoding="utf-8", errors="replace") as src, \
            open(out, "w", encoding="utf-8") as dst:
        for line in src:
            if line.startswith(">"):
                keep = line[1:].split()[0] in reps
                if keep:
                    n += 1
            if keep:
                dst.write(line)
    log(f"本地 rep 集：{n} 条 → {out}")
    return out if n else None


def have_local_mmseqs() -> str:
    for t in ("mmseqs", "diamond"):
        p = shutil.which(t)
        if p:
            return t
    return ""


def run_local(tool: str, faa: Path, rep: Path, tag: str) -> tuple:
    """本地 mmseqs/diamond：→ (search_tsv, cluster_tsv) 路径，失败给 (None, None)。"""
    work = STAGE / f"h2_work_{tag}"
    work.mkdir(parents=True, exist_ok=True)
    search = work / "new_vs_rep.tsv"
    cluster = work / "cluster.tsv"
    if tool == "mmseqs":
        r, err = run(["mmseqs", "easy-search", str(faa), str(rep), str(search), str(work / "tmp"),
                      "-s", "7", "--threads", str(os.environ.get("PA_THREADS", "8")), "-e", "1e-5",
                      "--format-output",
                      "query,target,pident,evalue,alnlen,qcov,tcov,bits"], timeout=3600)
        if not search.exists():
            log(f"WARN 本地 mmseqs search 失败: {err[-200:] if err else 'no output'}")
            search = None
        run(["mmseqs", "easy-cluster", str(faa), str(work / "clu"), str(work / "ctmp"),
             "--min-seq-id", "0.3", "-c", "0.5", "--cov-mode", "0", "-s", "7",
             "--threads", str(os.environ.get("PA_THREADS", "8"))], timeout=3600)
        cl = work / "clu_cluster.tsv"
        if cl.exists():
            shutil.copyfile(cl, cluster)
        else:
            cluster = None
    else:  # diamond
        db = work / "rep"
        r, err = run(["diamond", "makedb", "--in", str(rep), "-d", str(db), "--quiet"], timeout=1800)
        r, err = run(["diamond", "blastp", "-q", str(faa), "-d", str(db), "-o", str(search),
                      "--very-sensitive", "-e", "1e-5", "--threads",
                      str(os.environ.get("PA_THREADS", "8")),
                      "--outfmt", "6", "qseqid", "sseqid", "pident", "evalue",
                      "length", "qcovhsp", "scovhsp", "bitscore"], timeout=3600)
        if not search.exists():
            log(f"WARN 本地 diamond 失败: {err[-200:] if err else 'no output'}")
            search = None
        cluster = None
    return (str(search) if search else None), (str(cluster) if cluster else None)


def run_remote(faa: Path, rep_local: Path | None, tag: str) -> tuple:
    """上传 → 服务器 mmseqs（nice -n 10, ≤24 线程）→ 取回。返回 (search, cluster, note)。"""
    remote_in = f"~/{REMOTE_DIR}/input/H2_new_{tag}.faa"
    err = scp_to(faa, remote_in)
    if err:
        return None, None, f"upload failed: {err}"
    remote_rep = f"~/{REMOTE_DIR}/out/A1_cluster_rep_seq.fasta"
    r, _ = ssh(f"test -s {remote_rep} && echo HAVE_REP || echo NO_REP", timeout=60)
    if not (r and "HAVE_REP" in (r.stdout or "")):
        if not rep_local:
            return None, None, "server lacks A1_cluster_rep_seq.fasta and no local rep available"
        rrep = f"~/{REMOTE_DIR}/input/H2_rep_{tag}.faa"
        err = scp_to(rep_local, rrep)
        if err:
            return None, None, f"rep upload failed: {err}"
        remote_rep = rrep
        r, _ = ssh(f"test -s {remote_rep} && echo HAVE_REP || echo NO_REP", timeout=60)
        if not (r and "HAVE_REP" in (r.stdout or "")):
            return None, None, "remote rep still missing after upload"

    thr = os.environ.get("PA_THREADS", "24")
    script = f"""
set -u
cd ~/{REMOTE_DIR} || exit 3
MM=$(command -v mmseqs || echo ~/biosoft/binary/mmseqs)
mkdir -p out work
nice -n 10 $MM easy-search {remote_in} {remote_rep} out/H2_{tag}_vs_rep.tsv work/tmp_H2_{tag}_s \
  -s 7 --threads {thr} -e 1e-5 --format-output query,target,pident,evalue,alnlen,qcov,tcov,bits \
  > logs/H2_{tag}.log 2>&1 || echo "SEARCH_RC=$?"
nice -n 10 $MM easy-cluster {remote_in} out/H2_{tag}_clu work/tmp_H2_{tag}_c \
  --min-seq-id 0.3 -c 0.5 --cov-mode 0 -s 7 --threads {thr} >> logs/H2_{tag}.log 2>&1 \
  || echo "CLUSTER_RC=$?"
ls -l out/H2_{tag}_vs_rep.tsv out/H2_{tag}_clu_cluster.tsv 2>&1 | tail -3
"""
    r, err = ssh(script, timeout=3600)
    if r is None or r.returncode not in (0, 1):
        return None, None, f"remote run failed: {err or (r.stdout or '')[-200:]}"
    # remote 输出核对
    r2, _ = ssh(f"ls ~/{REMOTE_DIR}/out/H2_{tag}_vs_rep.tsv 2>/dev/null", timeout=60)
    search_l = STAGE / "raw_new_vs_rep.tsv"
    cluster_l = STAGE / "raw_cluster.tsv"
    s_ok = bool(r2 and (r2.stdout or "").strip())
    if s_ok:
        e = scp_from(f"~/{REMOTE_DIR}/out/H2_{tag}_vs_rep.tsv", search_l)
        s_ok = not e
    r3, _ = ssh(f"ls ~/{REMOTE_DIR}/out/H2_{tag}_clu_cluster.tsv 2>/dev/null", timeout=60)
    c_ok = bool(r3 and (r3.stdout or "").strip())
    if c_ok:
        e = scp_from(f"~/{REMOTE_DIR}/out/H2_{tag}_clu_cluster.tsv", cluster_l)
        c_ok = not e
    note = ""
    if not s_ok:
        note += "search-missing;"
    if not c_ok:
        note += "cluster-missing;"
    return (str(search_l) if s_ok else None), (str(cluster_l) if c_ok else None), note


# ═══════════════════════════════════════════════════════════
#  主流程
# ═══════════════════════════════════════════════════════════

def parse_args(argv=None):
    p = argparse.ArgumentParser(description="H2: 新增蛋白的 family_id 分配（基因组继承 + 聚类回比）")
    p.add_argument("--faa", default=os.environ.get("PA_STAGE_FAA", str(PROT_FAA)))
    p.add_argument("--out", default=str(STAGE / "new_families.tsv"))
    p.add_argument("--no-server", action="store_true", help="不 ssh（只用本地工具/仅 L1）")
    p.add_argument("--tag", default=datetime.now().strftime("%Y%m%d_%H%M%S"))
    p.add_argument("--max-proteins", type=int, default=int(os.environ.get("PA_MAX_PROT", "20000")))
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    tag = re.sub(r"[^0-9A-Za-z_]", "", args.tag)[:32] or "run"
    faa = Path(args.faa)
    out = Path(args.out)
    stage = out.parent
    stage.mkdir(parents=True, exist_ok=True)
    stats = {"date": datetime.now().strftime("%Y%m%d"), "faa": str(faa), "proteins": 0,
             "sources": {}, "conflicts": 0, "novel_families": 0, "tool": "none",
             "status": "OK", "notes": []}

    if not faa.exists() or faa.stat().st_size == 0:
        log(f"SKIP 暂存 faa 不存在或为空: {faa}（H1 无新增时属正常）")
        _write_empty(out)
        stats["status"] = "SKIP"
        stats["notes"].append("no staged proteins")
        _dump_json(stage / "new_families.stats.json", stats)
        return 0

    prots = parse_faa(faa)
    if args.max_proteins and len(prots) > args.max_proteins:
        log(f"WARN 蛋白数 {len(prots)} > 上限 {args.max_proteins}，只处理前 {args.max_proteins}")
        prots = prots[: args.max_proteins]
    stats["proteins"] = len(prots)
    if not prots:
        log("SKIP 暂存 faa 无合法 CDS 头")
        _write_empty(out)
        stats["status"] = "SKIP"
        _dump_json(stage / "new_families.stats.json", stats)
        return 0
    log(f"新蛋白 {len(prots)} 条 ← {faa.name}")

    gfam = genome_family_map()
    universe = existing_family_universe()
    rep_fam = rep_family_map()
    log(f"family 域: {len(universe)} 个（注释层 families.tsv={'有' if FAMILIES_TSV.exists() else '无'}）, "
        f"rep→family: {len(rep_fam)}")

    # L1：基因组继承（不依赖任何工具；ICTV 科名即注释层的 family_id）
    for p in prots:
        fam = gfam.get(p["genome"].split(".")[0].upper(), "")
        p["genome_family"] = fam if fam and fam.lower() not in ("", "nan") else ""
        p["family_id"] = p["genome_family"]
        p["family_source"] = "genome" if p["family_id"] else ""
        p["hit_family"] = ""
        p["identity"] = p["qcov"] = p["evalue"] = ""
        p["cluster_id"] = p["cluster_size"] = p["cluster_rep"] = ""
        p["conflict"] = "0"
    n_l1 = sum(1 for p in prots if p["family_source"] == "genome")
    log(f"L1 基因组继承: {n_l1}/{len(prots)}"
        + (f"（其中 {len({p['family_id'] for p in prots if p['family_id']} - universe)} 个科尚未登记进注释层）"
           if universe else ""))

    # L2/L3：聚类 + 回比（本地工具优先，否则服务器）
    search_tsv = cluster_tsv = None
    tool = have_local_mmseqs()
    if tool:
        rep = local_rep_fasta(STAGE / "rep_seqs.faa")
        if rep:
            log(f"L2 本地 {tool} 回比 {rep.name}")
            search_tsv, cluster_tsv = run_local(tool, faa, rep, tag)
            stats["tool"] = f"local:{tool}"
        else:
            stats["notes"].append("local tool present but rep fasta unavailable")
    if not (search_tsv or cluster_tsv) and not args.no_server:
        if ssh_ok():
            log("L2 回退到计算服务器（mmseqs, nice -n 10, ≤24 线程）")
            search_tsv, cluster_tsv, note = run_remote(faa, STAGE / "rep_seqs.faa", tag)
            stats["tool"] = "remote:mmseqs"
            if note:
                stats["notes"].append(note)
            if search_tsv:
                log(f"L2 服务器回比完成 → {Path(search_tsv).name}")
            if cluster_tsv:
                log(f"L3 服务器聚类完成 → {Path(cluster_tsv).name}")
        else:
            stats["notes"].append("ssh unreachable")
            log("SKIP 服务器不可达：跳过聚类/回比（L1 结果照常输出）")

    # 应用 search 命中
    hit_by_key = {}
    if search_tsv and Path(search_tsv).exists():
        best = {}
        with open(search_tsv, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                p = line.rstrip("\n").split("\t")
                if len(p) < 7:
                    continue
                q, t = p[0].split()[0], p[1].split()[0]
                try:
                    pid, ev, qcov = float(p[2]), float(p[3]), float(p[5])
                except ValueError:
                    continue
                if pid < NAMED_MIN_PID or qcov < NAMED_MIN_QCOV:
                    continue
                qk = _qid2key(q)
                if qk not in best or ev < best[qk][0]:
                    best[qk] = (ev, t, pid, qcov)
        for k, (ev, t, pid, qcov) in best.items():
            hit_by_key[k] = {"target": t, "pident": pid, "qcov": qcov, "evalue": ev}

    n_fill = n_conf = 0
    for p in prots:
        h = hit_by_key.get(p["key"])
        if not h:
            continue
        p["identity"] = f"{h['pident']:.1f}"
        p["qcov"] = f"{h['qcov']:.2f}"
        p["evalue"] = f"{h['evalue']:.2g}"
        rf = rep_fam.get(_qid2key(h["target"]), "")
        p["hit_family"] = rf
        if rf and p["genome_family"] and rf != p["genome_family"]:
            p["conflict"] = "1"
            n_conf += 1
        if not p["family_id"] and rf:
            p["family_id"] = rf
            p["family_source"] = "cluster_rep"
            n_fill += 1
    log(f"L2 补全 {n_fill} 条（回比命中）；跨科冲突 {n_conf} 条")

    # 聚类簇：补 cluster_id / 新族候选
    key2cluster = {}
    cluster_size = {}
    cluster_rep = {}
    if cluster_tsv and Path(cluster_tsv).exists():
        with open(cluster_tsv, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                p = line.rstrip("\n").split("\t")
                if len(p) < 2:
                    continue
                rep, mem = _qid2key(p[0]), _qid2key(p[1])
                key2cluster[mem] = rep
                cluster_rep[rep] = rep
                cluster_size[rep] = cluster_size.get(rep, 0) + 1
    for p in prots:
        rep = key2cluster.get(p["key"])
        if rep:
            p["cluster_rep"] = rep
            # 稳定 ID（不能再用内建 hash：字符串 hash 每次进程启动都变，跨月不可比）
            p["cluster_id"] = "C" + hashlib.md5(rep.encode("utf-8")).hexdigest()[:8].upper()
            p["cluster_size"] = str(cluster_size.get(rep, 0))

    novel = {}
    for p in prots:
        if p["family_id"]:
            continue
        if p["cluster_id"]:
            cid = p["cluster_id"]
            if cid not in novel:
                novel[cid] = f"NEWF_{len(novel) + 1:04d}"
            p["family_id"] = novel[cid]
            p["family_source"] = "novel_cluster"
        else:
            p["family_id"] = "UNASSIGNED"
            p["family_source"] = "unassigned"
    stats["novel_families"] = len(novel)
    stats["conflicts"] = n_conf

    for p in prots:
        stats["sources"][p["family_source"]] = stats["sources"].get(p["family_source"], 0) + 1

    cols = ["protein_key", "genome_acc", "protein_id", "product", "location",
            "family_id", "family_source", "genome_family", "hit_family",
            "identity", "qcov", "evalue", "cluster_id", "cluster_size", "cluster_rep", "conflict"]
    fieldmap = {"protein_key": "key", "genome_acc": "genome", "protein_id": "pid"}
    tmp = out.with_suffix(".tsv.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(cols) + "\n")
        for p in prots:
            fh.write("\t".join(str(p.get(fieldmap.get(c, c), "")) for c in cols) + "\n")
    os.replace(tmp, out)

    if stats["sources"].get("unassigned"):
        stats["status"] = "PARTIAL"
    _dump_json(stage / "new_families.stats.json", stats)
    log(f"OK {out}  sources={stats['sources']}  新族候选={len(novel)}  tool={stats['tool']}")
    return 0


def _qid2key(tok: str) -> str:
    """MMseqs/DIAMOND 序列 ID → ACC|PID（与 F_merge.qid2key 完全同口径）。"""
    tok = tok.split()[0]
    tok = tok[4:] if tok.startswith("lcl|") else tok
    m = re.match(r"^(?P<acc>.+?)_prot_(?P<rest>.+)$", tok)
    if m:
        rest = m.group("rest")
        pid = rest.rsplit("_", 1)[0] if re.search(r"_\d+$", rest) else rest
        return f"{m.group('acc')}|{pid}"
    return tok


def _write_empty(out: Path) -> None:
    cols = ["protein_key", "genome_acc", "protein_id", "product", "location",
            "family_id", "family_source", "genome_family", "hit_family",
            "identity", "qcov", "evalue", "cluster_id", "cluster_size", "cluster_rep", "conflict"]
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tsv.tmp")
    tmp.write_text("\t".join(cols) + "\n", encoding="utf-8")
    os.replace(tmp, out)


def _dump_json(path: Path, obj: dict) -> None:
    try:
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        log(f"WARN 写 {path} 失败: {exc}")


if __name__ == "__main__":
    sys.exit(main())

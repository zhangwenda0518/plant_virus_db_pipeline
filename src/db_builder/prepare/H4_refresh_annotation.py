#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""H4_refresh_annotation.py — 触发注释层重建 + 与上次快照做 delta

职责
----
1) 若 analysis/protein_annotation/build_canonical.py 存在 → `python -I` 跑它
   （Agent B 的规范层构建器：重生成 cds_annot.tsv / families.tsv / conflicts.tsv …）。
   构建失败只告警，不影响后续用「上一次成功产物」做 delta。
2) 把规范产物快照到 analysis/protein_annotation/.snapshot/（原子换目录），
   与【上一次】快照逐项对比，产出 reports/protein_annotation_delta_<date>.tsv：
     - 新增/消失的冲突（key 级）
     - "从无到有"具名的 family（families.tsv consensus 由空→有）
     - family 新增/消失
     - 假定蛋白率 / 规范覆盖率的整体变化
3) 首次运行（无 .snapshot）→ 只建快照，delta 里写明 baseline=absent。

降级：规范产物缺失（Agent B 尚未落地）→ SKIP + 退出 0；构建超时 → WARN + 继续。
"""
from __future__ import annotations

import argparse
import csv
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
PA_DIR = Path(os.environ.get("PA_ANNOT_DIR", str(REPO / "analysis" / "protein_annotation")))
STAGE = Path(os.environ.get("PA_STAGE", str(PIPE / "stage")))
REPORTS = Path(os.environ.get("PA_REPORTS", str(PIPE / "reports")))
SNAPSHOT = PA_DIR / ".snapshot"

CANONICAL_FILES = ["cds_annot.tsv", "families.tsv", "conflicts.tsv", "run_stats.json",
                   "synonyms.tsv", "sign2func.tsv", "domains_vog_full.tsv",
                   "domains_rvdb_full.tsv"]

HYP_PAT = re.compile(r"(hypothetical|uncharacteri[sz]ed|^unknown$|unknown protein|"
                     r"protein of unknown function)", re.I)


def log(msg: str) -> None:
    print(f"[H4 {datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def read_tsv(path: Path) -> list:
    if not path.exists():
        return []
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def is_named(s: str) -> bool:
    s = (s or "").strip()
    return bool(s) and not HYP_PAT.search(s)


def metrics(pa: Path, conflicts_tsv: Path = None) -> dict:
    """从一个产物目录抽 delta 需要的轻量指标。"""
    out = {"cds_total": 0, "hyp": 0, "canonical": 0, "conflicts": 0,
           "families_total": 0, "families_named": 0, "conflict_keys": set(),
           "family_state": {}}
    rows = read_tsv(pa / "cds_annot.tsv")
    out["cds_total"] = len(rows)
    for r in rows:
        v = r.get("verbatim_function", "")
        c = r.get("canonical_function", "")
        if HYP_PAT.search(v or ""):
            out["hyp"] += 1
        if (c or "").strip():
            out["canonical"] += 1
        if str(r.get("conflict", "0")).strip() == "1":
            out["conflicts"] += 1

    fams = read_tsv(pa / "families.tsv")
    out["families_total"] = len(fams)
    for f in fams:
        fid = (f.get("family_id") or "").strip()
        if not fid:
            continue
        consensus = (f.get("consensus_function") or "").strip()
        label = (f.get("families") or "").strip()
        named = bool(consensus) and not HYP_PAT.search(consensus)
        if named:
            out["families_named"] += 1
        out["family_state"][fid] = {"consensus": consensus, "ictv": label,
                                    "named": "1" if named else "0",
                                    "size": (f.get("family_size") or "").strip(),
                                    "n_hyp": (f.get("n_members_hyp") or "").strip()}

    cpath = conflicts_tsv if conflicts_tsv else (pa / "conflicts.tsv")
    for c in read_tsv(cpath):
        k = (c.get("key") or "").strip()
        if k:
            out["conflict_keys"].add(k)
    return out


def pct(a: int, b: int) -> float:
    return round(100.0 * a / b, 2) if b else 0.0


def run_builder(builder: Path, timeout: int) -> tuple:
    """python -I build_canonical.py（隔离模式，不继承 PYTHONPATH/用户 site）。"""
    py = os.environ.get("PA_PYTHON") or sys.executable
    extra = os.environ.get("PA_BUILDER_ARGS", "").split()
    cmd = [py, "-I", str(builder)] + extra
    log("运行 " + " ".join(cmd))
    try:
        r = subprocess.run(cmd, cwd=str(builder.parent), capture_output=True,
                           text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-8:]
    if r.returncode != 0:
        return False, f"rc={r.returncode}: " + " | ".join(tail)[-500:]
    return True, " | ".join(tail)[-500:]


def swap_snapshot(pa: Path, files: list) -> None:
    tmp = pa / ".snapshot.tmp"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    for f in files:
        src = pa / f
        if src.exists():
            shutil.copy2(src, tmp / f)
    old = pa / ".snapshot.old"
    if old.exists():
        shutil.rmtree(old, ignore_errors=True)
    if SNAPSHOT.exists():
        os.replace(SNAPSHOT, old)
    os.replace(tmp, SNAPSHOT)
    shutil.rmtree(old, ignore_errors=True)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="H4: 注释层重建 + 与上次快照的 delta")
    p.add_argument("--annot-dir", default=str(PA_DIR))
    p.add_argument("--builder", default="", help="默认 <annot-dir>/build_canonical.py")
    p.add_argument("--no-build", action="store_true", help="不跑构建器，只做快照/对比")
    p.add_argument("--date", default=datetime.now().strftime("%Y%m%d"))
    p.add_argument("--timeout", type=int, default=int(os.environ.get("PA_BUILD_TIMEOUT", "5400")))
    p.add_argument("--reports-dir", default=str(REPORTS))
    return p.parse_args(argv)


def main(argv=None) -> int:
    global PA_DIR, SNAPSHOT
    args = parse_args(argv)
    PA_DIR = Path(args.annot_dir)
    SNAPSHOT = PA_DIR / ".snapshot"
    reports = Path(args.reports_dir)
    reports.mkdir(parents=True, exist_ok=True)
    STAGE.mkdir(parents=True, exist_ok=True)

    builder = Path(args.builder) if args.builder else PA_DIR / "build_canonical.py"

    # 先跑构建器（首次落地时产物还不存在，必须先建再看）；失败则退回已有产物
    build_ok, build_note = None, ""
    if args.no_build:
        log("跳过构建器（--no-build）")
    elif not builder.exists():
        log(f"WARN 构建器不存在: {builder}（跳过重建，只对比现有产物）")
        build_ok, build_note = False, "builder missing"
    else:
        build_ok, build_note = run_builder(builder, args.timeout)
        if build_ok:
            log(f"构建成功：{build_note}")
        else:
            log(f"WARN 构建失败（继续用旧产物做 delta）: {build_note}")

    present = [f for f in CANONICAL_FILES if (PA_DIR / f).exists()]
    if not present:
        log(f"SKIP 注释层产物不存在（{PA_DIR}）——Agent B 尚未落地或路径不对；退出 0")
        _write_status(STAGE, {"status": "SKIP", "reason": "no canonical artifacts",
                              "annot_dir": str(PA_DIR), "build_ok": build_ok,
                              "note": build_note})
        return 0

    before = metrics(SNAPSHOT) if SNAPSHOT.exists() else None
    after = metrics(PA_DIR)
    baseline = "snapshot" if before else "absent"

    rows = []  # section, key, before, after, delta, note

    def add(section, key, b, a, note=""):
        try:
            delta = round(float(a) - float(b), 4) if str(b) != "" and str(a) != "" else ""
        except (TypeError, ValueError):
            delta = ""
        rows.append({"section": section, "key": key, "before": b, "after": a,
                     "delta": delta, "note": note})

    # ── 汇总指标 ────────────────────────────────────────
    has_base = before is not None
    bt = before or {"cds_total": 0, "hyp": 0, "canonical": 0, "conflicts": 0,
                    "families_total": 0, "families_named": 0, "conflict_keys": set(),
                    "family_state": {}}

    def b_or_empty(key):
        """首次快照（无上期）时 before 留空，而不是伪造 0。"""
        if not has_base:
            return ""
        if key in ("hyp_rate_pct", "canonical_coverage_pct"):
            return pct(bt["hyp"], bt["cds_total"]) if key == "hyp_rate_pct" \
                else pct(bt["canonical"], bt["cds_total"])
        return bt[key]

    add("summary", "cds_total", b_or_empty("cds_total"), after["cds_total"],
        "" if has_base else "首次快照，无上期")
    add("summary", "hyp_rate_pct", b_or_empty("hyp_rate_pct"),
        pct(after["hyp"], after["cds_total"]), "假定蛋白占比（越低越好）")
    add("summary", "canonical_coverage_pct", b_or_empty("canonical_coverage_pct"),
        pct(after["canonical"], after["cds_total"]), "有 canonical_function 的 CDS 占比")
    add("summary", "conflicts", b_or_empty("conflicts"), after["conflicts"],
        "conflict 列=1 的 CDS")
    add("summary", "families_total", b_or_empty("families_total"), after["families_total"])
    add("summary", "families_named", b_or_empty("families_named"), after["families_named"],
        "consensus_function 非空且非 hyp 的 family")
    if not has_base:
        add("baseline", "state", "", "absent",
            "首次运行只建快照；下月起该文件才有 key 级差分")

    # ── 冲突 key 级 diff（无上期快照时跳过，避免把存量全报成"新增"） ──
    new_c, gone_c = set(), set()
    if has_base:
        new_c = after["conflict_keys"] - bt["conflict_keys"]
        gone_c = bt["conflict_keys"] - after["conflict_keys"]
    conf_meta = {r.get("key"): r for r in read_tsv(PA_DIR / "conflicts.tsv")}
    for k in sorted(new_c)[:5000]:
        m = conf_meta.get(k, {})
        add("new_conflict", k, "", "", note=" | ".join(
            str(m.get(x, "")) for x in ("accession", "family", "verbatim", "canonical", "why")))
    for k in sorted(gone_c)[:5000]:
        add("resolved_conflict", k, "", "", note="上一版有、本版已消失")
    if len(new_c) > 5000:
        add("new_conflict", "__truncated__", "", "", note=f"另有 {len(new_c) - 5000} 条未列出")

    # ── family 级 diff ──────────────────────────────────
    bs, as_ = bt["family_state"], after["family_state"]
    gained = 0
    if has_base:
        for fid in sorted(set(as_) - set(bs)):
            add("family_new", fid, "", as_[fid]["ictv"] or "(unlabeled)",
                note=f"size={as_[fid]['size']} consensus={as_[fid]['consensus'][:80]}")
        for fid in sorted(set(bs) - set(as_)):
            add("family_lost", fid, bs[fid]["ictv"] or "(unlabeled)", "", note="上一版有、本版消失")
        for fid in sorted(set(bs) & set(as_)):
            b, a = bs[fid], as_[fid]
            if b["named"] != "1" and a["named"] == "1":
                gained += 1
                add("family_gained_name", fid, b["consensus"] or "(无)",
                    a["consensus"], note=f"ictv={a['ictv'] or '(unlabeled)'} size={a['size']}")
            elif b["named"] == "1" and a["named"] != "1":
                add("family_lost_name", fid, b["consensus"], a["consensus"] or "(无)")
    log(f"delta: 新冲突 {len(new_c)} / 消失冲突 {len(gone_c)} / 新具名 family {gained}"
        + ("" if has_base else "（首次快照，仅记录基线）"))

    out = reports / f"protein_annotation_delta_{args.date}.tsv"
    cols = ["section", "key", "before", "after", "delta", "note"]
    tmp = out.with_suffix(".tsv.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    os.replace(tmp, out)
    log(f"报告 {out} ({len(rows)} 行, baseline={baseline})")

    swap_snapshot(PA_DIR, CANONICAL_FILES)
    log(f"快照已更新 → {SNAPSHOT}")

    _write_status(STAGE, {"status": "OK", "baseline": baseline, "build_ok": build_ok,
                          "build_note": build_note, "delta_report": str(out),
                          "new_conflicts": len(new_c), "resolved_conflicts": len(gone_c),
                          "families_gained_name": gained,
                          "hyp_rate_pct": pct(after["hyp"], after["cds_total"]),
                          "canonical_coverage_pct": pct(after["canonical"], after["cds_total"])})
    return 0


def _write_status(stage: Path, obj: dict) -> None:
    try:
        (stage / "refresh_status.json").write_text(
            json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        log(f"WARN 写 refresh_status.json 失败: {exc}")


if __name__ == "__main__":
    sys.exit(main())

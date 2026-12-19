#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""H1_fetch_new_cds.py — 增量蛋白注释层：只抓「本轮新增」基因组的 GenBank CDS 蛋白

定位
----
U1_incremental_update.py 每月把新增核苷酸序列并入 Plant_Virus_Full.Info.tsv / .fasta，
但 data/site/Plant_Virus_proteins.faa（2026-10 一次性抓取）不会跟着长。
本脚本因此只做一件事：把「新增 accession」对应的 NCBI 官方 CDS 蛋白
（efetch db=nuccore rettype=fasta_cds_aa）抓到**暂存区**，
绝不碰 Plant_Virus_proteins.faa —— 合库留给 H4/H5 之后的显式步骤。

抓取模式（--source，默认 auto 依次尝试）
---------------------------------------
  list         --acc-list 显式给出（每行一个 accession，# 注释）
  incremental  读 U1 本轮落盘 data/site/incremental_updates/<ts>/incremental_plant_viruses_info.tsv
               的 Accession 列（--since 之后、--until 之前的目录；缺省取最新一个）
  protein-gap  Full.Info 里有、Plant_Virus_proteins.faa 里还没蛋白的 accession
               （最稳的兜底：不依赖 U1 目录是否还在）

约定（沿用 oneoff_scripts/pv_proteome/fetch_all_proteins.py）
-----------------------------------------------------------
  * 每批 ≤80 个 accession，NCBI 无 key 时限速 0.35s/次，有 key 0.12s
  * 断点续传：STAGE/fetch_done.txt 记录**已成功 accession**（不是批号），
    因此换 --since / 增删输入都不会重抓已完成的条目
  * 幂等：已在 Plant_Virus_proteins.faa 或暂存 faa 里的 accession 直接跳过
  * 批次体先落临时文件，校验通过（以 '>' 开头且含 protein_id=）才追加到暂存 faa

产出（默认）
------------
  data/site/new_cds_stage.faa            新增蛋白（append-only 暂存）
  <pipeline>/stage/fetch_done.txt        已成功的 accession
  <pipeline>/stage/fetch_report_<date>.tsv  每个 accession 的抓取状态
  <pipeline>/stage/fetch_status.json     本次运行汇总（H0 读它判断下一步）

退出码：0 = 正常（含「无新增」与「NCBI 不可达但已记录 SKIP」）；
        2 = 参数错误（只有这种情况会让 H0 记 FAIL）。月度作业永不因本步失败中断。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# ── 路径推导（与 monthly_update.sh 一致：全部由脚本位置推导，不硬编码） ──
REPO = Path(__file__).resolve().parent.parent.parent.parent
PIPE = REPO / "src/db_builder/prepare"
DATA = Path(os.environ.get("PVDB_DATA", str(REPO / "data" / "site")))
STAGE = Path(os.environ.get("PA_STAGE", str(PIPE / "stage")))
PROTEINS_FAA = DATA / "Plant_Virus_proteins.faa"
FULL_INFO = DATA / "Plant_Virus_Full.Info.tsv"
STATE_FILE = DATA / ".incremental_state.json"
FULL_SEQ = DATA / "Plant_Virus_Full.fasta"

STAGE_FAA = DATA / "new_cds_stage.faa"
DONE_TXT = STAGE / "fetch_done.txt"
STATUS_JSON = STAGE / "fetch_status.json"

EUTILS = ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
          "?db=nuccore&rettype=fasta_cds_aa&retmode=text&id={ids}{key}")
BATCH_MAX = 80

ACC_RE = re.compile(r"^[A-Za-z]{1,4}_?[A-Za-z0-9]{4,12}(?:\.\d+)?$")


# ═══════════════════════════════════════════════════════════
#  小工具
# ═══════════════════════════════════════════════════════════

def log(msg: str) -> None:
    print(f"[H1 {datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def norm(acc: str) -> str:
    """版本号归一（与 U1 同口径：同条序列不因 .1/.2 重复入库）。"""
    return acc.strip().split(".")[0].upper()


def read_acc_list(path: Path) -> list:
    accs, seen = [], set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        a = line.strip().split("\t")[0].split()[0] if line.strip() else ""
        if not a or a.startswith("#"):
            continue
        if not ACC_RE.match(a):
            continue
        n = norm(a)
        if n not in seen:
            seen.add(n)
            accs.append(a)
    return accs


HDR_ACC = re.compile(r"^>lcl\|(?P<acc>[^_|]+(?:_[^_|]+)*?)_prot_")
HDR_ACC_ALT = re.compile(r"\|([A-Z]{1,4}_?[A-Z0-9]{4,12}(?:\.\d+)?)_prot_")


def hdr_acc(line: str):
    """从 efetch fasta_cds_aa 头里取基因组 accession（lcl|ACC_prot_XP_..._1）。

    与 F_merge.qid2key / pv_cds_meta.tsv 同口径：ACC 保留版本号，用于对齐 GenBank。
    """
    m = HDR_ACC.match(line) or HDR_ACC_ALT.search(line)
    return m.group(1) if m else None


def accs_in_faa_text(text: str) -> dict:
    """header 文本 → {accession: 蛋白条数}（用于批次级入库核对，不再二次猜）。"""
    counts = {}
    for line in text.splitlines():
        if not line.startswith(">"):
            continue
        a = hdr_acc(line)
        if a:
            counts[a] = counts.get(a, 0) + 1
    return counts


def resolved_cds_accs(faa: Path) -> set:
    """faa 里已经覆盖到的基因组 accession（lcl|ACC_prot_XP_..._1 头）。"""
    done = set()
    if not faa.exists():
        return done
    with open(faa, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                a = hdr_acc(line)
                if a:
                    done.add(norm(a))
    return done


def latest_sync_date() -> str:
    try:
        st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if st.get("last_sync_date"):
            return str(st["last_sync_date"])
    except (OSError, ValueError):
        pass
    return "1970-01-01"


def incremental_tsvs(since: str, until: str) -> list:
    """U1 落盘的增量 TSV，按时间倒序（--since/--until 过滤目录名日期）。"""
    pat = str(DATA / "incremental_updates" / "*" / "incremental_plant_viruses_info.tsv")
    out = []
    for p in glob.glob(pat):
        stamp = Path(p).parent.name[:8]
        if not re.match(r"^\d{8}$", stamp):
            # 目录不是 YYYYMMDD_*：退化为按 mtime 判断
            out.append((datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d"), p))
            continue
        d = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
        if since <= d <= until:
            out.append((d, p))
    out.sort(key=lambda x: x[0], reverse=True)
    return [p for _, p in out]


def accs_from_incremental(since: str, until: str, limit: int) -> tuple:
    tsvs = incremental_tsvs(since, until)
    if not tsvs:
        return [], "no incremental_updates dir in window"
    accs, seen = [], set()
    for p in tsvs:
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                hdr = fh.readline().rstrip("\n").split("\t")
                ix = {k: i for i, k in enumerate(hdr)}
                if "Accession" not in ix:
                    continue
                for line in fh:
                    row = line.rstrip("\n").split("\t")
                    if len(row) <= ix["Accession"]:
                        continue
                    a = row[ix["Accession"]].strip()
                    if a and norm(a) not in seen:
                        seen.add(norm(a))
                        accs.append(a)
        except OSError as exc:
            log(f"WARN 读增量 TSV 失败 {p}: {exc}")
        if limit and len(accs) >= limit:
            accs = accs[:limit]
            break
    return accs, f"{len(tsvs)} incremental TSV(s), newest={Path(tsvs[0]).parent.name}"


def accs_from_protein_gap(limit: int) -> tuple:
    """Full.Info 有、protein faa 没覆盖的 accession（按 Full.Info 顺序）。"""
    covered = resolved_cds_accs(PROTEINS_FAA)
    covered |= resolved_cds_accs(STAGE_FAA)
    if not FULL_INFO.exists():
        return [], "Full.Info missing"
    accs, seen, hit = [], set(), 0
    with open(FULL_INFO, encoding="utf-8", errors="replace") as fh:
        hdr = fh.readline().rstrip("\n").split("\t")
        ix = {k: i for i, k in enumerate(hdr)}
        if "Accession" not in ix:
            return [], "Full.Info has no Accession column"
        for line in fh:
            row = line.rstrip("\n").split("\t")
            if len(row) <= ix["Accession"]:
                continue
            a = row[ix["Accession"]].strip()
            n = norm(a) if a else ""
            if not n or n in seen:
                continue
            seen.add(n)
            if n in covered:
                continue
            accs.append(a)
            hit += 1
            if limit and hit >= limit:
                break
    return accs, f"protein-gap vs {len(covered)} covered genomes"


# ═══════════════════════════════════════════════════════════
#  eutils 抓取
# ═══════════════════════════════════════════════════════════

def fetch_batch(batch: list, api_key: str, work: Path, attempt_max: int = 4) -> tuple:
    """返回 (body 或 None, 错误信息)。校验口径与 fetch_all_proteins.py 一致。"""
    ids = ",".join(batch)
    url = EUTILS.format(ids=ids, key=(f"&api_key={api_key}" if api_key else ""))
    tmp = work / "batch.cur"
    last_err = ""
    for attempt in range(attempt_max):
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        cmd = ["curl", "-sS", "--ssl-no-revoke", "--max-time", "300",
               "-o", str(tmp), url]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=330)
        except (OSError, subprocess.TimeoutExpired) as exc:
            last_err = f"curl {type(exc).__name__}: {exc}"
        else:
            if r.returncode != 0:
                last_err = (r.stderr or "").strip()[:200] or f"curl rc={r.returncode}"
            elif tmp.exists():
                body = tmp.read_text(encoding="utf-8", errors="replace")
                if body.startswith(">") and "protein_id=" in body:
                    return body, ""
                last_err = "empty/no-CDS response"
            else:
                last_err = "no output file"
        if attempt < attempt_max - 1:
            time.sleep(4 * (attempt + 1))
    return None, last_err


def append_body(body: str) -> int:
    """原子追加：先写临时文件，再以二进制追加，最后 flush+fsync。"""
    work = STAGE
    tmp = work / "append.cur"
    if not body.endswith("\n"):
        body += "\n"
    tmp.write_text(body, encoding="utf-8")
    n = body.count("\n>") + (1 if body.startswith(">") else 0)
    with open(STAGE_FAA, "ab") as dst, open(tmp, "rb") as src:
        dst.write(src.read())
        dst.flush()
        os.fsync(dst.fileno())
    try:
        tmp.unlink()
    except OSError:
        pass
    return n


# ═══════════════════════════════════════════════════════════
#  main
# ═══════════════════════════════════════════════════════════

def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="H1: 只抓新增基因组的 CDS 蛋白到暂存区（不碰 Plant_Virus_proteins.faa）",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--acc-list", help="显式 accession 清单（每行一个）")
    p.add_argument("--since", help="起始日期 YYYY-MM-DD（缺省读 .incremental_state.json）")
    p.add_argument("--until", help="结束日期 YYYY-MM-DD（缺省今天）")
    p.add_argument("--source", default="auto",
                   choices=["auto", "list", "incremental", "protein-gap"],
                   help="取 accession 的口径（auto=list→incremental；protein-gap 需显式指定或 PA_BACKFILL=1）")
    p.add_argument("--backfill", action="store_true",
                   default=os.environ.get("PA_BACKFILL", "0") == "1",
                   help="允许 auto 模式回落到 protein-gap 历史缺口补抓（可能一次抓上千条）")
    p.add_argument("--faa", default=str(STAGE_FAA), help="暂存输出 faa（默认 data/site/new_cds_stage.faa）")
    p.add_argument("--stage-dir", default=str(STAGE), help="state/报告目录（默认 <pipeline>/stage）")
    p.add_argument("--batch-size", type=int, default=BATCH_MAX, help=f"每批 accession 数（≤{BATCH_MAX}，默认 40→上限 80）")
    p.add_argument("--limit", type=int, default=0, help="本轮最多抓多少 accession（0=不限）")
    p.add_argument("--max-gap", type=int, default=int(os.environ.get("PA_MAX_GAP", "2000")),
                   help="protein-gap 模式的安全上限（默认 2000，防止一次性抓 20 万条）")
    p.add_argument("--api-key", default=os.environ.get("NCBI_API_KEY", ""), help="NCBI API key（或 NCBI_API_KEY 环境变量）")
    p.add_argument("--dry-run", action="store_true", help="只打印计划批次，不发请求")
    p.add_argument("--force", action="store_true", help="忽略 fetch_done.txt 断点（重抓）")
    a = p.parse_args(argv)
    if a.batch_size < 1 or a.batch_size > BATCH_MAX:
        a.batch_size = BATCH_MAX
    return a


def main(argv=None) -> int:
    args = parse_args(argv)
    global STAGE_FAA, STAGE, DONE_TXT, STATUS_JSON
    STAGE_FAA = Path(os.environ.get("PA_STAGE_FAA", args.faa))
    STAGE = Path(os.environ.get("PA_STAGE", args.stage_dir))
    DONE_TXT = STAGE / "fetch_done.txt"
    STATUS_JSON = STAGE / "fetch_status.json"
    try:
        STAGE.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log(f"FAIL 无法创建 stage 目录 {STAGE}: {exc}")
        return 0  # 月度作业：不因注释层目录问题中断

    since = args.since or latest_sync_date()
    until = args.until or datetime.now().strftime("%Y-%m-%d")
    today = datetime.now().strftime("%Y%m%d")

    # ── 1. 定 accession 集合 ────────────────────────────
    # auto 只走 list→incremental：月度作业不应因为"这月没有 U1 增量表"就去补 20 万条历史缺口。
    # 历史补抓必须显式 --source protein-gap 或 PA_BACKFILL=1。
    accs, src_note = [], ""
    if args.source == "auto":
        order = ["list", "incremental"] + (["protein-gap"] if args.backfill else [])
    else:
        order = [args.source]
    for src in order:
        if src == "list":
            if not args.acc_list:
                continue
            lp = Path(args.acc_list)
            if not lp.exists():
                log(f"WARN --acc-list 不存在: {lp}")
                continue
            accs = read_acc_list(lp)
            src_note = f"list:{lp.name}"
        elif src == "incremental":
            accs, src_note = accs_from_incremental(since, until, args.limit)
        else:
            accs, src_note = accs_from_protein_gap(args.limit or args.max_gap)
            if args.max_gap > 0 and len(accs) > args.max_gap:
                log(f"WARN protein-gap 候选 {len(accs)} > 上限 {args.max_gap}，本轮只取前 {args.max_gap} 个")
                accs = accs[: args.max_gap]
                src_note += f" (capped {args.max_gap})"
        if accs:
            break
        log(f"SKIP source={src}: {src_note or '无 accession'}")

    log(f"source={src_note or 'none'} since={since} until={until} candidates={len(accs)}")

    # ── 2. 幂等过滤：已覆盖的 genome 不再抓 ─────────────
    covered = resolved_cds_accs(PROTEINS_FAA)
    n_existing_prot = len(covered)
    covered |= resolved_cds_accs(STAGE_FAA)

    done = set()
    if DONE_TXT.exists() and not args.force:
        done = {norm(x) for x in DONE_TXT.read_text(encoding="utf-8").split() if x.strip()}
    st = {"date": today, "since": since, "until": until, "source": src_note,
          "candidates": len(accs), "skipped_existing": 0, "skipped_done": 0,
          "batches": 0, "ok_batches": 0, "failed_batches": 0, "proteins_added": 0,
          "status": "OK", "warnings": []}

    todo, skip_existing, skip_done = [], 0, 0
    for a in accs:
        n = norm(a)
        if n in covered:
            skip_existing += 1
            continue
        if n in done:
            skip_done += 1
            continue
        todo.append(a)
    st["skipped_existing"] = skip_existing
    st["skipped_done"] = skip_done
    log(f"已有蛋白覆盖 {n_existing_prot} 个基因组；本轮待抓 {len(todo)} "
        f"(跳过已存在 {skip_existing} / 已完成 {skip_done})")

    if not todo:
        st["status"] = "NOOP"
        _write_json(STATUS_JSON, st)
        log("NOOP 无新增需要抓取（月度正常情况）")
        return 0

    # ── 3. 分批抓取（限速 + 重试 + 断点） ────────────────
    bs = args.batch_size
    batches = [todo[i:i + bs] for i in range(0, len(todo), bs)]
    st["batches"] = len(batches)
    delay = 0.12 if args.api_key else 0.35
    report = STAGE / f"fetch_report_{today}.tsv"

    if args.dry_run:
        log(f"DRY-RUN {len(batches)} 批 × ≤{bs} = {len(todo)} 个 accession")
        for i, b in enumerate(batches[:5], 1):
            log(f"  batch {i}: {b[0]} .. {b[-1]} ({len(b)})")
        if len(batches) > 5:
            log(f"  ... 其余 {len(batches) - 5} 批略")
        log(f"DRY-RUN 不写 {STAGE_FAA} / 不更新断点")
        st["status"] = "DRYRUN"
        _write_json(STATUS_JSON, st)
        return 0

    ok_body = 0
    with open(report, "a", encoding="utf-8") as rep:
        if rep.tell() == 0:
            rep.write("accession\tstatus\tn_proteins\terror\n")
        for bi, batch in enumerate(batches, 1):
            body, err = fetch_batch(batch, args.api_key, STAGE)
            if body is None:
                st["failed_batches"] += 1
                st["warnings"].append(f"batch{bi}: {err}")
                log(f"WARN batch {bi}/{len(batches)} 失败（{len(batch)} accs）: {err}")
                for a in batch:
                    rep.write(f"{a}\tFAILED\t0\t{err}\n")
            else:
                n = append_body(body)
                ok_body += n
                st["ok_batches"] += 1
                st["proteins_added"] += n
                with open(DONE_TXT, "a", encoding="utf-8") as dfh:
                    dfh.write("\n".join(batch) + "\n")
                log(f"OK  batch {bi}/{len(batches)} +{n} proteins (累计 {st['proteins_added']})")
                have = {norm(a): c for a, c in accs_in_faa_text(body).items()}
                for a in batch:
                    cnt = have.get(norm(a), 0)
                    rep.write(f"{a}\t{'OK' if cnt else 'NOCDS'}\t{cnt}\t\n")
            rep.flush()
            time.sleep(delay)

    if ok_body == 0:
        st["status"] = "SKIP"
        st["warnings"].append("所有批次失败（NCBI 不可达或无 CDS）——已记录，退出 0")
        log("SKIP 全部批次失败：NCBI 不可达或无 CDS 注释；暂存区未变更（月度作业继续）")
    elif st["failed_batches"]:
        st["status"] = "PARTIAL"
        log(f"PARTIAL {st['ok_batches']} 批成功 / {st['failed_batches']} 批失败，下轮自动续抓")
    else:
        st["status"] = "OK"
        log(f"OK 完成：+{st['proteins_added']} 条蛋白 → {STAGE_FAA}")

    _write_json(STATUS_JSON, st)
    log(f"报告 {report}")
    return 0


def _write_json(path: Path, obj: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        log(f"WARN 写 {path} 失败: {exc}")


if __name__ == "__main__":
    sys.exit(main())

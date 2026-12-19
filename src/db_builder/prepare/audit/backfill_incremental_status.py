#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""backfill_incremental_status.py — 回填 /reference/ 月更卡片 2026-08..11

背景（2026-11-21）:
  incremental_status.json 的 months 数组停在 2026-07（legacy run_v3 写入后冻结）。
  8/9/10 月的 cron 增量实际都跑了，但旧状态逻辑只推进 last_sync_date、不追加卡片；
  2026-11-01 的 U1 又因 Python 3.8 注解 TypeError 秒退（被 tee 吞掉退出码）。
  结果页面显示「All 7 months completed」，最近四个月消失。

本脚本只改状态文件，不碰数据:
  - 按 since 幂等 upsert 四张卡（Aug / Sep / Oct / Nov 1-12）
  - 汇总字段重算为卡片求和；removed_*/ref_* 等历史键保留
  - last_sync_date 保持真实数据边界 2026-11-12（不伪造已同步范围）

数据来源（逐项可复核）:
  Aug  2026-09-01 run  /var/log/monthly_update.log: 去重后 58,503 / 植物病毒命中 942
  Sep  2026-10-01 run  同日志:                       去重后 80,493 / 植物病毒命中 1,405
  Oct  2026-11-16 run  archive/incremental_update.log: 去重后 63,517 / 植物病毒命中 1,537
  Nov  产物 20261112_220015 按 Release_Date 拆分: 11-01..11-10 共 393 行;
       scanned=17,405 为同窗口 NCBI esearch 计数（2026-11-21 实查）

new_taxids 口径:
  legacy 7 个月的 new_taxids 来自「窗口内首次出现序列的 taxid」。回填月份没有当时的
  基线快照，改用 Plant_Virus_Full.Info.tsv 的 min(Release_Date) 复算（同一口径）。
  对 Jan-Jul 验证: 29/35/62/24/56/27/45 vs 原卡 36/42/70/25/56/36/46，偏差 0-8，
  量级与趋势一致，故回填值可用；未来月份继续由 monthly_update.sh 解析 NEW_REF_TAXIDS。

用法:
  python audit/backfill_incremental_status.py            # dry-run，打印将写入的卡片
  python audit/backfill_incremental_status.py --apply    # 原子写回
"""

import argparse
import json
import os
import tempfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
DEFAULT_STATUS = os.path.join(REPO, "data", "site", "incremental_status.json")

# (label, since, until, scanned, new_plant_sequences, new_taxids, source)
BACKFILL = [
    ("Aug", "2026-08-01", "2026-09-01", 58503, 942, 43,
     "U1 2026-09-01 run (Aug window)"),
    ("Sep", "2026-09-01", "2026-10-01", 80493, 1405, 50,
     "U1 2026-10-01 run (Sep window)"),
    ("Oct", "2026-10-01", "2026-11-01", 63517, 1537, 24,
     "U1 2026-11-16 run (Oct window)"),
    ("Nov (1-12)", "2026-11-01", "2026-11-12", 17405, 393, 23,
     "artifact 20261112_220015 split by Release_Date + NCBI esearch count"),
]

NOTE = ("Rolling totals from {n} month cards. Aug-Nov backfilled from U1/merge logs "
        "(new taxa = first sequence release in window). Data boundary {last_sync}.")


def build_cards(existing):
    by_since = {m.get("since"): m for m in existing}
    for label, since, until, scanned, seq, taxa, src in BACKFILL:
        by_since[since] = {
            "label": label,
            "since": since,
            "until": until,
            "scanned": scanned,
            "status": "done",
            "new_taxids": taxa,
            "new_plant_sequences": seq,
            "source": src,
        }
    return sorted(by_since.values(), key=lambda m: m.get("since", ""))


def main():
    ap = argparse.ArgumentParser(description="Backfill 2026-08..11 incremental status cards")
    ap.add_argument("--status", default=DEFAULT_STATUS)
    ap.add_argument("--apply", action="store_true", help="写回文件（默认 dry-run）")
    args = ap.parse_args()

    with open(args.status, encoding="utf-8") as f:
        s = json.load(f)

    months = build_cards(s.get("months", []))
    s["months"] = months
    s["total_months"] = len(months)
    s["completed_months"] = len(months)
    s["status"] = "complete"
    if months:
        s["started_at"] = months[0]["since"]
    s["last_sync_date"] = max(
        [s.get("last_sync_date") or ""] + [m.get("until", "") for m in months]
    )
    s["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")

    summ = s.get("summary", {})
    summ["total_scanned"] = sum(m.get("scanned") or 0 for m in months)
    summ["total_new_plant_sequences"] = sum(m.get("new_plant_sequences") or 0 for m in months)
    summ["total_new_taxids"] = sum(m.get("new_taxids") or 0 for m in months)
    summ["note"] = NOTE.format(n=len(months), last_sync=s["last_sync_date"])
    s["summary"] = summ

    note = ("2026-11-21: 回填 2026-08-01..2026-11-12 四张月卡（来源见各卡 source 字段）。"
            "根因: 旧状态逻辑不追加卡片 + U1 的 PEP585 注解在 python3.8 下 TypeError。")
    notes = s.setdefault("manual_notes", [])
    if not any(n.get("note") == note for n in notes):
        notes.append({"date": "2026-11-21", "note": note})

    print(f"status: {len(months)} cards ({months[0]['label']} .. {months[-1]['label']})")
    print(f"totals: plant={summ['total_new_plant_sequences']:,} "
          f"scanned={summ['total_scanned']:,} taxa={summ['total_new_taxids']:,}")
    print(f"last_sync={s['last_sync_date']} updated_at={s['updated_at']}")
    for m in BACKFILL:
        print(f"  + {m[0]:<12} {m[1]} -> {m[2]}  seq={m[4]:,} scanned={m[3]:,} taxa={m[5]}")

    if not args.apply:
        print("\n(dry-run) 加 --apply 写入")
        return

    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(args.status), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, args.status)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    print(f"\nwritten: {args.status}")


if __name__ == "__main__":
    main()

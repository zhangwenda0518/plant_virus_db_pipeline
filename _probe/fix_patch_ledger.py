"""修 patch 台账：516 行 patch 只有 506 行进表，把掉队的 10 行连同 skip_reason 落盘，
并把 stats.json 的口径从"516 病毒"改成"516 有证据 / 506 入库"。

判定逻辑：patch 行按 (virus, source, entry, symptoms) 与表内同键多集比对；
表内没有该键的 patch 行即为掉队行，再按原因分类：
  - duplicate_name_collision : 表内已有同名（大小写不敏感）但内容不同的行，合并脚本按名去重跳过
  - empty_symptom_tags       : symptoms/symptoms_std 为空，写入时被过滤
"""
import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VER = ROOT / "21.symptom_harvest" / "out" / "verified"
TBL = ROOT / "docs" / "data" / "symptom_table.json"

patch = json.loads((VER / "patch.json").read_text(encoding="utf-8"))
table = json.loads(TBL.read_text(encoding="utf-8"))

key = lambda r: (r.get("virus", ""), r.get("source", ""),
                 str(r.get("entry", "")), r.get("symptoms", ""))
have = Counter(key(r) for r in table)
by_name = {}
for r in table:
    by_name.setdefault((r.get("virus") or "").strip().lower(), []).append(r)

skipped = []
for p in patch:
    k = key(p)
    if have.get(k, 0) > 0:
        have[k] -= 1
        continue
    sym = (p.get("symptoms") or "").strip()
    std = (p.get("symptoms_std") or "").strip()
    name = (p.get("virus") or "").strip().lower()
    if not sym and not std:
        reason = "empty_symptom_tags"
        detail = "症状字段与标准标签均为空，写入时被过滤"
    elif name in by_name:
        reason = "duplicate_name_collision"
        detail = f"表内已有同名行（{len(by_name[name])} 条，大小写不敏感），合并按名去重跳过"
    else:
        reason = "unknown"
        detail = "未匹配到既有行，需人工确认"
    skipped.append({
        "virus": p.get("virus"), "ictv": p.get("ictv"), "grade": p.get("grade"),
        "source": p.get("source"), "entry": p.get("entry"),
        "symptoms": sym, "symptoms_std": std,
        "evidence_url": ((p.get("evidence") or [{}])[0] or {}).get("url", ""),
        "skip_reason": reason, "skip_detail": detail,
    })

out = VER / "patch_skipped.json"
out.write_text(json.dumps({
    "generated": "2026-10-27",
    "patch_rows": len(patch),
    "landed_in_table": len(patch) - len(skipped),
    "skipped": len(skipped),
    "by_reason": dict(Counter(s["skip_reason"] for s in skipped)),
    "rows": skipped,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[write] {out.relative_to(ROOT)} patch={len(patch)} landed={len(patch)-len(skipped)} skipped={len(skipped)}")
for s in skipped:
    print(f"  - {s['skip_reason']:<24} {s['virus']}")

# 回写 stats.json 的口径
sp = VER / "stats.json"
st = json.loads(sp.read_text(encoding="utf-8"))
st["patch_rows"] = len(patch)
st["viruses_landed_in_table"] = len(patch) - len(skipped)
st["viruses_skipped"] = len(skipped)
st["skipped_by_reason"] = dict(Counter(s["skip_reason"] for s in skipped))
st["table_rows_after"] = len(table)
st["table_rows_before"] = 3818
st["note"] = ("viruses_with_evidence=516 指「有可核对证据的病毒」；"
              "viruses_landed_in_table=506 指真正写进 docs/data/symptom_table.json 的行数，"
              "差值 10 见 patch_skipped.json。表从 3,818 行增到 4,324 行（+506）。")
sp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[write] {sp.relative_to(ROOT)}: viruses_with_evidence={st['viruses_with_evidence']} "
      f"landed={st['viruses_landed_in_table']} skipped={st['viruses_skipped']}")

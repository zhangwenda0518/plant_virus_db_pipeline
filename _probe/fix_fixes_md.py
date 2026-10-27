# -*- coding: utf-8 -*-
"""修 FIXES.md 里的转义事故 + 追加第二轮检索/部署章节。"""
import pathlib
import re

P = pathlib.Path("analysis/audit_20261027/FIXES.md")
s = P.read_text(encoding="utf-8")
s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
s = s.replace("nalysis/audit_20261027/nonplant_review.tsv",
              "analysis/audit_20261027/nonplant_review.tsv")
s = s.replace("5,177 -> **5,098**", "5,177 → **5,098**")

extra = """
## 附：第二轮真实检索落库（2026-10-27 晚）
- 检索：`deepseek_search.py --stratify` 437 次检索（vector 100 / host 100 / detection 50 / management 30）、428 次 search、26 次 fetch，`billable_requests: 0`（免费窗口至 2026-11-01），`search_results.tsv` 394→553 行。
- 抽取：`extract_assertions.py --allow-unstructured-facts` → 122 条断言 / 116 条结构化事实；`reconcile_internal.py` → new 113 / duplicate 3 / conflict 0。
- 审核台账（本轮新增机制）：`_probe/make_facts_review.py` 生成 `20.coverage_audit/supplement/facts_review.tsv` 50 行（accept 12 / skip 38，逐条理由可查）。
- 落库：`apply_facts.py --apply` +9 行 → `8.plant-insect/virus_vector_host.tsv` **2,083→2,092 行**、病毒 674→**682**、介体 158→**164**、无宿主 247→256；`evidence_status` 新增 9 条 `database_only`（无 DOI）。
- 未落库：host 40 条 + detection 23 条（`out/facts_detection_pending.tsv`）、vector 38 条（媒介名只在引文里，vector_taxon 为空，待补抽取规则）。
- 派生库重建：`build_vector_db.py` → merged total_viruses 1,866 / vh_relationships 1,795；`docs/network/build_network.py` → network.json vh_triplets 2,092 / vh_no_host 256 / vh_viruses 682 / vh_vectors 164 / vh_hosts 468。
- 站内文案：`_probe/sync_vector_numbers.py` 行级替换 8 个文件 63 处（2,083→2,092、674→682、158→164、247→256、1,858→1,866、889→897、1,228→1,170），随后把 VIP-DB 卡片口径定为 `897 virus-insect / 1,084 virus-plant / 2,092 triples`（1,084 = distinct (virus,host) 去 NA）。

## 附：覆盖分母非植物剔除（同轮）
- 主分母 5,177 → **5,098**（剔 79 种有据可查的非植物病毒），`docs/data/nonplant_species.tsv` 为权威清单，`docs/data/species_crosswalk_excluded.tsv` 留档被剔 79 行。
- 连带效应：`platform_stats.species` 5,171→**5,131**、`full_sequences` 210,982→**210,886**、`global_search_index.json` 重建（5,091 实体轴）；审计 has_any_host 4,963→4,979、has_vector 1,323→1,383、has_photo 393→495、has_symptom 352→813。
"""

if "第二轮真实检索落库" not in s:
    s = s.rstrip("\n") + "\n" + extra
P.write_text(s, encoding="utf-8")
print("lines", s.count("\n") + 1, "| bell:", "\x07" in s, "| bad path:", "nalysis/audit" in s)

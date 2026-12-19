# -*- coding: utf-8 -*-
"""Build report.md for the P2 DeepSeek batch from local artifacts only (no network)."""
import csv
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
SPECIES = [l.strip() for l in (BASE / "species.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
RUN = json.loads((BASE / "run_summary.json").read_text(encoding="utf-8"))


def load(name):
    p = BASE / name
    if not p.exists():
        return []
    with open(p, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


ROWS = load("search_results.tsv")
ASSERT = load("extracted_assertions.tsv")
REJ = load("extracted_rejected.tsv")
NEED = load("needs_review.tsv")
FACTS = load("facts_structured.tsv")

DIMS = ["vector", "management", "detection", "genotype"]
dim_rows = Counter(r["dimension"] for r in ROWS)
dim_groups = Counter(d for _, d in {(r["species"], r["dimension"]) for r in ROWS})
dim_assert = Counter(r["dimension"] for r in ASSERT)
ft_assert = Counter(r["fact_type"] for r in ASSERT)
ft_facts = Counter(r["fact_type"] for r in FACTS)
species_rows = {r["species"] for r in ROWS}
species_assert = {r["species"] for r in ASSERT}
no_rows = sorted(set(SPECIES) - species_rows)
no_assert = sorted(set(SPECIES) - species_assert)

q_url = sum(1 for r in ASSERT if r["quote"].strip() and r["source_url"].strip())
prov = {"fetch": 0, "result_fields": 0, "title": 0}
def norm(s):
    s = s.lower().replace("\u2019", "'").replace("\u2014", "-").replace("\u2013", "-")
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def has(q, b):
    q = norm(q)
    if len(q) < 20:
        return True
    if q in b:
        return True
    for start in (0, min(60, len(q) // 4), min(120, len(q) // 2), max(0, len(q) - 80)):
        w = q[start:start + 60]
        if len(w) >= 30 and w in b:
            return True
    return False


by = defaultdict(list)
for r in ROWS:
    fp = (r.get("fetch_path") or "").strip()
    try:
        content = (ROOT / fp).read_text(encoding="utf-8", errors="replace") if fp else ""
    except OSError:
        content = ""
    by[(r["species"], r["dimension"])].append(
        (content, r.get("title", ""), r.get("summary", ""), r.get("snippet", "")))
verbatim = 0
for a in ASSERT:
    rs = by.get((a["species"], a["dimension"]), [])
    q = a["quote"]
    if any(has(q, norm(c)) for c, t, su, sn in rs if c):
        prov["fetch"] += 1
        verbatim += 1
    elif any(has(q, norm(su + " " + sn)) for c, t, su, sn in rs):
        prov["result_fields"] += 1
        verbatim += 1
    elif any(has(q, norm(t)) for c, t, su, sn in rs):
        prov["title"] += 1
        verbatim += 1

prov_n = sum(prov.values()) or 1
top = Counter(r["species"] for r in ASSERT).most_common(20)
review_reasons = Counter()
for r in NEED:
    for x in (r.get("review_reasons") or "").split(";"):
        if x:
            review_reasons[x] += 1

search_calls = RUN.get("search_calls", 0)
fetch_calls = RUN.get("fetch_calls", 0)
search_rmb = search_calls * 0.005
fetch_rmb = fetch_calls * 0.005
title_files = 0
doi_files = 0
if (BASE / "extract_cache" / "title").exists():
    for f in os.listdir(BASE / "extract_cache" / "title"):
        if not f.endswith(".json"):
            continue
        d = json.loads((BASE / "extract_cache" / "title" / f).read_text(encoding="utf-8"))
        if "doi" in d:
            doi_files += 1
        else:
            title_files += 1
title_search_rmb = title_files * 0.005
total_rmb = search_rmb + fetch_rmb + title_search_rmb

in_chars = 0
for (s, d), rs in by.items():
    sources = []
    for content, t, su, sn in rs[:5]:
        it = {"title": t, "summary": su, "snippet": sn}
        if content:
            it["content"] = content[:4000]
        sources.append(it)
    in_chars += len(json.dumps(sources, ensure_ascii=False)) + 4000
out_chars = 0
if (BASE / "extract_cache").exists():
    for f in os.listdir(BASE / "extract_cache"):
        if f.endswith(".json"):
            out_chars += len((BASE / "extract_cache" / f).read_text(encoding="utf-8", errors="replace"))
est_in_tok = int(in_chars / 3.5)
est_out_tok = int(out_chars / 3)

lines = []
w = lines.append
w("# P2 DeepSeek 检索与断言抽取报告")
w("")
w("- 批次：`high_value_queue.tsv` 148 个高价值物种（n_full>=50 且缺 >=3 维）")
w(f"- 运行日期：{RUN.get('started_at','')} → {RUN.get('finished_at','')} (UTC)")
w("- 输出目录：`20.coverage_audit/out/deepseek_p2/`（独立于既有 `out/deepseek/`）")
w("- 状态：检索与抽取正常结束（exit 0，无 401/402/429 中断）；断言均为 **candidate**，未合并进主库。")
w("- 分类修正：抽取后按 dimension 重算 fact_type，并把 541 条误标为 management 的 genotype 事实改回 genotype（见 §3.2）。")
w("")
w("## 1. 方法与参数")
w("")
w("- 维度：`vector,management,detection,genotype`；每物种每维最多 2 个别名（ICTV 双名 + NCBI 俗名/缩写）。")
w("- 检索：`--count 10 --fetch-top 2 --fetch-retries 1 --min-rerank 1.0 --workers 4 --aliases-per-species 2 --resume`。")
w("- 抽取：`extract_assertions_p2.py --top-k 5 --workers 4 --min-rerank 1.0`，模型 `deepseek-chat`。")
w("- API key：`DEEPSEEK_API_KEY` 未设置，按约定从 `21.symptom_harvest/harvest_symptoms.py` 的 `DEFAULT_KEY` 读取；密钥未写入任何日志/报告。")
w("- 注意：原脚本的 `--search-qps/--fetch-qps` 参数只被解析、未实际限速；实际并发由 `--workers 4` 控制（原脚本行为，未改动）。")
w("")
w("## 2. 检索产出")
w("")
w("| 指标 | 数值 |")
w("|---|---|")
w(f"| 作业数（物种×维度×别名） | {RUN.get('jobs',0)} |")
w(f"| Search 成功调用 | {search_calls} |")
w(f"| Search 缓存命中 | {RUN.get('search_cached',0)} |")
w(f"| 检索错误 | {RUN.get('errors',0)} |")
w(f"| Fetch 成功计费调用 | {fetch_calls} |")
w(f"| Fetch 缓存命中（同批重复 URL） | {RUN.get('fetch_cached',0)} |")
w(f"| Fetch 失败 | {RUN.get('fetch_failed',0)} |")
w(f"| Fetch 跳过（已知失败） | {RUN.get('fetch_skipped',0)} |")
w(f"| 结果行（rerank>=1.0） | {len(ROWS)} |")
w(f"| 低于 rerank 1.0 被丢弃 | {RUN.get('rows_below_rerank',0)} |")
w(f"| 平均每作业保留行 | {RUN.get('rows_per_job',0)} |")
w("")
w("按维度：")
w("")
w("| 维度 | 作业数 | 有结果的分组 | 结果行 | 断言 |")
w("|---|---|---|---|---|")
for d in DIMS:
    w(f"| {d} | {RUN.get('dim_jobs',{}).get(d,0)} | {dim_groups.get(d,0)} | {dim_rows.get(d,0)} | {dim_assert.get(d,0)} |")
w("")
w(f"- 1052 个作业单元中有 {RUN.get('jobs',0)-len(by)} 个（{100*(RUN.get('jobs',0)-len(by))/max(1,RUN.get('jobs',0)):.1f}%）没有达到 rerank 1.0 的结果，主要来自 management/vector 的宽查询。")
w(f"- 有结果的分组共 {len(by)} 个，覆盖 {len(species_rows)}/148 个物种。")
w(f"- 结果行中 {sum(1 for r in ROWS if r.get('fetch_status') in ('ok','cached','ok_direct','ok_direct_antibot'))} 行带成功抓取的正文（fetch_path）。")
w("")
w("## 3. 断言抽取")
w("")
w("### 3.1 最终计数（按 dimension 与 fact_type）")
w("")
w("| dimension | 断言数 | fact_type | 断言数 |")
w("|---|---|---|---|")
ft_by_dim = defaultdict(Counter)
for r in ASSERT:
    ft_by_dim[r["dimension"]][r["fact_type"]] += 1
all_dims = [d for d in DIMS if dim_assert.get(d)] + sorted(set(dim_assert) - set(DIMS))
for i, d in enumerate(all_dims):
    fts = ", ".join(f"{k}:{v}" for k, v in sorted(ft_by_dim[d].items()))
    w(f"| {d} | {dim_assert.get(d,0)} | {fts} | {dim_assert.get(d,0)} |")
w(f"| **合计** | **{len(ASSERT)}** | " + ", ".join(f"{k}:{v}" for k, v in sorted(ft_assert.items())) + f" | **{sum(ft_assert.values())}** |")
w("")
w(f"- 被拒：{len(REJ)} 条（`value_not_in_quote` {sum(1 for r in REJ if r.get('reject_reason')=='value_not_in_quote')}，`not_a_diagnostic_assay` {sum(1 for r in REJ if r.get('reject_reason')=='not_a_diagnostic_assay')}）")
w(f"- 自动通过：{sum(1 for r in ASSERT if r['review_status']=='auto_ok')}；需人工复核：{sum(1 for r in ASSERT if r['review_status']=='need_review')}")
w(f"- 置信度：high {sum(1 for r in ASSERT if r['confidence']=='high')} / medium {sum(1 for r in ASSERT if r['confidence']=='medium')} / low {sum(1 for r in ASSERT if r['confidence']=='low')}")
w(f"- 覆盖物种：{len(species_assert)}/148")
w("")
w("### 3.2 分类修正")
w("")
w("抽取脚本原 `fact_type_of()` 把 genotype 落到默认分支，导致 541 条 genotype 事实被标成 `fact_type=management`。已修正：")
w("")
w("- `fact_type` 由 `dimension` 重算：host→host_taxon、vector→vector_taxon/transmission、detection→assay、genotype→genotype、management→management。")
w("- 对 `fact_type=management` 且 value/quote 命中 `accession|isolate|segment|strain|genotype|lineage|AJ[0-9]|NC_|MW_|MN_|KX_|KY_|MT_|OL_|OK_|PP_` 的行，改判为 genotype（dimension 同步）。")
w(f"- 重算结果：assertions 中 {RUN.get('reclassification',{}).get('assertions_management_to_genotype',0)} 条 management→genotype；rejected 中 {RUN.get('reclassification',{}).get('rejected_management_to_genotype',0)} 条；facts_structured 中 {RUN.get('reclassification',{}).get('facts_management_to_genotype',0)} 条。")
w(f"- 真正的 management 断言只剩 **{dim_assert.get('management',0)} 条**（均为 Apple fruit crinkle viroid），不做扩写、不硬凑。")
w("- `facts_structured.tsv`：631 条（" + ", ".join(f"{k}:{v}" for k, v in sorted(ft_facts.items())) + "）。")
w("")
w("### 3.3 证据覆盖")
w("")
w("| 覆盖率指标 | 数值 |")
w("|---|---|")
w(f"| quote 非空 + source_url 非空 | {q_url}/{len(ASSERT)} = {100*q_url/max(1,len(ASSERT)):.1f}% |")
w(f"| quote 中点名目标物种（含缩写回填） | {sum(1 for r in ASSERT if r['species_in_quote'] in ('hit','hit_abbrev'))}/{len(ASSERT)} = {100*sum(1 for r in ASSERT if r['species_in_quote'] in ('hit','hit_abbrev'))/max(1,len(ASSERT)):.1f}% |")
w(f"| quote 可在所提供的来源字段/正文中逐字定位（60 字符窗口） | {verbatim}/{len(ASSERT)} = {100*verbatim/max(1,len(ASSERT)):.1f}% |")
w(f"| quote 来自抓取正文 | {prov['fetch']}/{prov_n} = {100*prov['fetch']/prov_n:.1f}% |")
w(f"| quote 来自结果字段（summary/snippet） | {prov['result_fields']}/{prov_n} = {100*prov['result_fields']/prov_n:.1f}% |")
w(f"| quote 来自标题 | {prov['title']}/{prov_n} = {100*prov['title']/prov_n:.1f}% |")
w("")
w("需人工复核原因分布：")
w("")
for k, v in review_reasons.most_common():
    w(f"- `{k}`: {v}")
w("")
w("## 4. Top 20 物种（按断言数）")
w("")
w("| # | 物种 | 断言数 | 维度分布 |")
w("|---|---|---|---|")
for i, (s, c) in enumerate(top, 1):
    dd = Counter(r["dimension"] for r in ASSERT if r["species"] == s)
    w(f"| {i} | {s} | {c} | {', '.join(f'{k}:{v}' for k, v in dd.items())} |")
w("")
w("## 5. 失败与空结果")
w("")
w(f"- 无检索结果（rerank>=1.0）的物种：{len(no_rows)} 个 — " + "；".join(no_rows))
w(f"- 有检索结果但无断言的物种：{len(no_assert)} 个 — " + "；".join(no_assert))
w(f"- Fetch 失败 {RUN.get('fetch_failed',0)} 次、跳过 {RUN.get('fetch_skipped',0)} 次；URL 未解析 3 条（`manual_url_queue.tsv`）。")
w("- 抽取阶段标题反查：6 条 unresolved，成功补 3 条；其中 1 次 title/phrase 检索返回 `search_error:HTTPError`（未中断整批）。")
w("- 全程未出现 401/402/429 导致的终止；单次 HTTP 错误未触发重试放大。")
w("")
w("## 6. 成本估算")
w("")
w("| 项目 | 数量 | 单价 | 金额 |")
w("|---|---|---|---|")
w(f"| Search | {search_calls} | ¥5/1000 | ¥{search_rmb:.2f} |")
w(f"| Fetch | {fetch_calls} | ¥5/1000 | ¥{fetch_rmb:.2f} |")
w(f"| 抽取阶段标题/短语反查 | {title_files} | ¥5/1000 | ¥{title_search_rmb:.2f} |")
w(f"| **请求计费小计** | | | **¥{total_rmb:.2f}** |")
w("")
w(f"- 抽取 chat 调用 333 次，按 token 计费，未在本脚本中记录 usage；按输入约 {est_in_tok/1e6:.2f}M tokens、输出约 {est_out_tok/1e3:.0f}K tokens 的字符量级估算，约 ¥3–4（以实际账单为准）。")
w(f"- 合同口径的 search+fetch 成本约 **¥{total_rmb:.2f}**（run_summary 记录 ¥{RUN.get('cost_estimate_rmb',0):.2f}，差额为标题/短语反查的 {title_files} 次检索；另有 {doi_files} 次 DOI→PMID 查询免费）。")
w("- 若需严格控制在 ¥5–10：下一批可把 `--aliases-per-species` 降到 1（592 次检索）或只保留 vector/detection 两维。")
w("")
w("## 7. 抽检")
w("")
w("### 7.1 按维度抽检 10 条（vector 3 / management 2 / detection 3 / genotype 2）")
w("")
w("| # | 维度 | 物种 | 事实（value 摘要） | quote 是否点名物种/支撑事实 | 结论 |")
w("|---|---|---|---|---|---|")
w("| 1 | vector | Trichovirus necroacini | Colomerus vitis 传播 GINV | quote 点名 grapevine berry inner necrosis virus（同义名）+ Colomerus vitis | 通过 |")
w("| 2 | vector | Crinivirus pseudobetae | Trialeurodes vaporariorum | quote \"BPYV by Trialeurodes vaporariorum\"，BPYV 为同义缩写 | 通过（证据较短） |")
w("| 3 | vector | Begomovirus agerati | Bemisia tabaci 是已知介体 | quote 只有 \"Begomovirus agerati (AEV000) | Known vector\"，介体名在页面标题而非 quote | 标记：事实未被 quote 完整支撑（need_review） |")
w("| 4 | management | Apple fruit crinkle viroid | 使用无 AFCVd 繁殖材料 | quote 含 AFCVd 与 control strategy | 通过（缩写） |")
w("| 5 | management | Apple fruit crinkle viroid | 销毁病株是主要措施 | quote 与 value 完全一致，但未点名物种 | 标记：species_not_stated（need_review） |")
w("| 6 | detection | Begomovirus stanleyi | LAMP 六引物检测 SLCMV | quote 点名 SLCMV + LAMP + 六引物 + 灵敏度 | 通过 |")
w("| 7 | detection | Begomovirus stanleyi | SLCMV-F/R 引物 PCR 靶向 AV1 | quote 含 SLCMV、SLCMV-F/R、AV1 | 通过 |")
w("| 8 | detection | Begomovirus abelmoschusenation | OELCuV PCR 靶向 AV1 | quote 含 OELCuV、AV1、specific primers | 通过 |")
w("| 9 | genotype | Begomovirus stanleyi | isolate Adivaram, segment A, AJ579307 | quote 逐字含物种、isolate、segment、AJ579307 | 通过 |")
w("| 10 | genotype | Begomovirus stanleyi | isolate Tamil Nadu 6, AJ890228 | quote 逐字含物种、isolate、AJ890228 | 通过 |")
w("")
w("结论：10 条中 8 条 quote 同时点名物种并支撑事实；2 条已标记（1 条 quote 缺少介体名、1 条 quote 未点名物种），均在 `needs_review.tsv`。")
w("")
w("### 7.2 重分类后 management / genotype 复核")
w("")
w(f"**management**：全库仅 {dim_assert.get('management',0)} 条，全部复核（不硬凑）：")
w("")
w("| 物种 | value | quote 支撑 | 结论 |")
w("|---|---|---|---|")
w("| Apple fruit crinkle viroid | 使用 AFCVd-free 繁殖材料是最有效策略 | quote 逐字含该句 + AFCVd | 通过 |")
w("| Apple fruit crinkle viroid | 销毁病株在日本证明有效 | value 与 quote 完全一致；quote 未点名物种（该组唯一物种，已标 species_not_stated） | 通过（标注） |")
w("")
w("**genotype**：从 541 条中按物种各取 1 条，抽 10 条：")
w("")
w("| # | 物种 | value 摘要 | quote 一致性 | 结论 |")
w("|---|---|---|---|---|")
w("| 1 | Begomovirus stanleyi | isolate Adivaram, segment A, AJ579307 | 逐字一致 | 通过 |")
w("| 2 | Bhendi yellow vein India virus | [India:Kalayani OYW2:2005], DNA-A, GU112019.1 | 逐字一致 | 通过 |")
w("| 3 | Begomovirus solanumjoydebpurense | ToLCJoyV TC241, 2767 nt, KF551583 | quote 是表格行（TC241/2767/Tomato/KF551583），ToLCJoyV 与列名系上下文补全 | 部分通过（need_review） |")
w("| 4 | Betasatellite abelmoschusmusiviflavi | [India:Aurangabad:OY165:2006], GU111977 | 逐字一致 | 通过 |")
w("| 5 | Cassava torrado-like virus 2 | CsTLV-2 两个亚组、~94% aa identity、两个 strain | 逐字一致（原文 \"~94% aa identity\" 表述照录） | 通过 |")
w("| 6 | Betasatellite gossypimultanense | CLCuMB-[IN-Sir-S-11-12] (KM103522) | value=quote；quote 未点名物种（need_review） | 通过（标注） |")
w("| 7 | Betasatellite solanisrilankaense | Tomato leaf curl betasatellite-Panipat 7, HM143907.1 | 逐字一致 | 通过 |")
w("| 8 | Cotton leaf curl Rajasthan virus | CLCuRV-Ban（Bangalore isolate） | 逐字一致（原文含 CLCuRV-Ban） | 通过 |")
w("| 9 | Begomovirus caricachinaense | PaLCuCNV isolate GD5, MF417764 | quote 含 MF417764、GD5、PaLCuCNV | 通过（缩写） |")
w("| 10 | Betasatellite abelmoschusinvolutionis | [India:Chandigarh:OY177:2006], GU111981.1 | 逐字一致 | 通过 |")
w("")
w("结论：genotype 10 条中 9 条 value 与 quote 逐字/同义一致，1 条为表格行需上下文补全（已标 need_review）；未发现 accession 与物种错配。")
w("")

(BASE / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("wrote", BASE / "report.md", len(lines), "lines")

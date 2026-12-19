#!/usr/bin/env python3
"""
Two-phase batch summarization for plant virus papers.
Phase 1: Quality gate (20 papers/batch) → filter out non-plant-virology papers
Phase 2: Per-category extraction (5 papers/batch) for relevant papers only
"""
import json, os, sys, time, argparse
from datetime import datetime
from pathlib import Path
from collections import Counter
from urllib.request import Request, urlopen

from config import PAPERS_JSON, LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_DELAY

# ═════════════════════════════════════════════
#  Phase 1 — Quality Gate
# ═════════════════════════════════════════════
QUALITY_GATE_PROMPT = """你是植物病毒学文献质量评审助手。

对以下论文逐一判定：是否真正属于**植物病毒学/植物类病毒学**研究？

判定标准：
- 论文**必须**涉及植物病毒(plant virus)或植物类病毒(plant viroid)
- 仅研究真菌/细菌/昆虫/线虫、且未涉及其传播的植物病毒的 → 不相关
- 仅研究植物基因组、但未涉及病毒互作的 → 不相关
- 动物病毒/人类病毒/噬菌体 → 不相关，除非明确与植物病毒比较
- 综述类论文如果主题是植物病毒防控/检测/互作则相关

返回 JSON 数组，每个元素对应一篇论文：
[{"relevant": true/false, "reason": "简述为何不相关（仅 relevant=false 时填写）"}, ...]

论文列表："""


# ═════════════════════════════════════════════
#  Phase 2 — Per-Category Prompts
# ═════════════════════════════════════════════
NEW_VIRUS_PROMPT = """你是植物病毒学信息抽取助手。提取以下字段（中文；缺失填"未提及"）：
1. virus_name: 病毒名称
2. taxonomy: 分类（科/属）
3. genome_type: 基因组类型
4. genome_size: 基因组大小
5. symptoms: 症状
6. host_plant: 宿主植物
7. location: 采样地
8. sample_date: 采样时间
9. vector: 媒介
10. transmission: 传播方式
11. is_novel: "是"/"否"
12. overview: 概况≤80字
13. methods: 方法≤60字
14. results: 结果≤100字
15. discussion: 讨论≤80字
16. is_review: "综述"/"研究论文"

返回 JSON 数组，每篇论文一个对象。"""

MOLECULAR_PROMPT = """你是植物病毒学信息抽取助手。提取以下字段（中文；缺失填"未提及"）：
1. virus_name: 病毒名称
2. taxonomy: 分类
3. genome_info: 基因组关键信息
4. sequencing_approach: 测序策略
5. phylogenetic_context: 系统发育位置
6. recombination: 是否涉及重组
7. molecular_finding: 主要分子发现≤100字
8. overview: 概况≤80字
9. methods: 方法≤60字
10. is_review: "综述"/"研究论文"

返回 JSON 数组，每篇论文一个对象。"""

DETECTION_PROMPT = """你是植物病毒学信息抽取助手。提取以下字段（中文；缺失填"未提及"）：
1. virus_name: 靶标病毒
2. detection_technique: 检测技术
3. target_molecule: 检测靶标
4. sensitivity: 灵敏度
5. specificity: 特异性
6. sample_type: 样本类型
7. field_deployable: "是"/"否"
8. method_advantage: 方法优势≤60字
9. overview: 概况≤80字
10. is_review: "综述"/"研究论文"

返回 JSON 数组，每篇论文一个对象。"""

HOST_INTERACTION_PROMPT = """你是植物病毒学信息抽取助手。提取以下字段（中文；缺失填"未提及"）：
1. virus_name: 病毒名称
2. host_plant: 宿主植物
3. viral_factor: 病毒蛋白/因子
4. host_factor: 宿主因子/基因
5. interaction_type: 互作类型
6. defense_pathway: 防御通路
7. phenotype: 表型
8. mechanistic_finding: 机制发现≤100字
9. overview: 概况≤80字
10. methods: 方法≤60字
11. is_review: "综述"/"研究论文"

返回 JSON 数组，每篇论文一个对象。"""

ANTIVIRAL_PROMPT = """你是植物病毒学信息抽取助手。提取以下字段（中文；缺失填"未提及"）：
1. virus_name: 靶标病毒
2. host_plant: 宿主植物
3. resistance_gene: 抗性基因名
4. gene_family: 基因类别
5. resistance_mechanism: 抗性机制
6. signaling_pathway: 信号通路
7. defense_response: 防御反应类型
8. key_finding: 核心发现≤100字
9. overview: 概况≤80字
10. methods: 方法≤60字
11. is_review: "综述"/"研究论文"

返回 JSON 数组，每篇论文一个对象。"""

TRANSMISSION_PROMPT = """你是植物病毒学信息抽取助手。提取以下字段（中文；缺失填"未提及"）：
1. virus_name: 病毒名称
2. vector_species: 媒介物种
3. vector_type: 媒介类型
4. transmission_mode: 传播方式
5. host_plant: 宿主植物
6. location: 研究地点
7. epidemiology_finding: 流行病学发现≤100字
8. environmental_factor: 环境因子
9. overview: 概况≤80字
10. methods: 方法≤60字
11. is_review: "综述"/"研究论文"

返回 JSON 数组，每篇论文一个对象。"""

CONTROL_PROMPT = """你是植物病毒学信息抽取助手。提取以下字段（中文；缺失填"未提及"）：
1. virus_name: 靶标病毒
2. host_plant: 保护作物
3. control_strategy: 防控策略
4. method_category: 方法类别
5. efficacy: 防控效果
6. application_scale: 应用规模
7. key_finding: 核心发现≤100字
8. overview: 概况≤80字
9. methods: 方法≤60字
10. is_review: "综述"/"研究论文"

返回 JSON 数组，每篇论文一个对象。"""

DIVERSITY_PROMPT = """你是植物病毒学信息抽取助手。提取以下字段（中文；缺失填"未提及"）：
1. virus_groups: 涉及病毒类群
2. ecosystem: 生态系统
3. host_range: 宿主范围
4. sequencing_approach: 测序方法
5. diversity_finding: 多样性发现≤100字
6. novel_elements: 是否发现新病毒
7. ecological_insight: 生态学意义≤80字
8. overview: 概况≤80字
9. methods: 方法≤60字
10. is_review: "综述"/"研究论文"

返回 JSON 数组，每篇论文一个对象。"""

BIOTECH_PROMPT = """你是植物病毒学信息抽取助手。提取以下字段（中文；缺失填"未提及"）：
1. virus_name: 病毒/载体名称
2. application_type: 应用类型
3. host_plant: 宿主/表达系统
4. target_gene_or_purpose: 靶标/目的
5. methodology: 技术路线≤60字
6. application_advantage: 技术优势≤80字
7. key_finding: 核心发现≤100字
8. overview: 概况≤80字
9. methods: 方法≤60字
10. is_review: "综述"/"研究论文"

返回 JSON 数组，每篇论文一个对象。"""

CATEGORY_PROMPTS = {
    "New_Virus":                  (NEW_VIRUS_PROMPT,        ["virus_name","taxonomy","genome_type","genome_size","symptoms","host_plant","location","sample_date","vector","transmission","is_novel","overview","methods","results","discussion","is_review"]),
    "Molecular_Characterization": (MOLECULAR_PROMPT,        ["virus_name","taxonomy","genome_info","sequencing_approach","phylogenetic_context","recombination","molecular_finding","overview","methods","is_review"]),
    "Detection_Methods":          (DETECTION_PROMPT,        ["virus_name","detection_technique","target_molecule","sensitivity","specificity","sample_type","field_deployable","method_advantage","overview","is_review"]),
    "Host_Virus_Interactions":    (HOST_INTERACTION_PROMPT, ["virus_name","host_plant","viral_factor","host_factor","interaction_type","defense_pathway","phenotype","mechanistic_finding","overview","methods","is_review"]),
    "Antiviral_Resistance_Genes": (ANTIVIRAL_PROMPT,       ["virus_name","host_plant","resistance_gene","gene_family","resistance_mechanism","signaling_pathway","defense_response","key_finding","overview","methods","is_review"]),
    "Transmission_Epidemiology":  (TRANSMISSION_PROMPT,     ["virus_name","vector_species","vector_type","transmission_mode","host_plant","location","epidemiology_finding","environmental_factor","overview","methods","is_review"]),
    "Control_Management":         (CONTROL_PROMPT,          ["virus_name","host_plant","control_strategy","method_category","efficacy","application_scale","key_finding","overview","methods","is_review"]),
    "Viral_Diversity_Ecology":    (DIVERSITY_PROMPT,        ["virus_groups","ecosystem","host_range","sequencing_approach","diversity_finding","novel_elements","ecological_insight","overview","methods","is_review"]),
    "Biotechnology_Applications": (BIOTECH_PROMPT,          ["virus_name","application_type","host_plant","target_gene_or_purpose","methodology","application_advantage","key_finding","overview","methods","is_review"]),
}
_DEFAULT_CFG = CATEGORY_PROMPTS["New_Virus"]


def _select_prompt(categories: list):
    for cat in (categories or []):
        if cat in CATEGORY_PROMPTS:
            return CATEGORY_PROMPTS[cat]
    return _DEFAULT_CFG


def _parse_json_array(content: str) -> list:
    """Parse LLM output into list of dicts."""
    content = content.strip()
    if content.startswith("```"):
        lines = content.split("\n")
        content = "\n".join(lines[1:]) if len(lines) > 1 else content
        if content.endswith("```"):
            content = content[:-3].strip()
    try:
        result = json.loads(content)
        if isinstance(result, list):
            return result
        if isinstance(result, dict):
            return [result]
    except Exception:
        pass
    # Try extracting array
    start = content.find("[")
    end = content.rfind("]")
    if start >= 0 and end > start:
        try:
            return json.loads(content[start:end+1])
        except Exception:
            pass
    return []


def _call_llm(system_prompt: str, user_msg: str, model: str, base_url: str, api_key: str):
    """Single LLM call with retries."""
    url = f"{base_url.rstrip('/')}/chat/completions"
    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.0,
    }).encode()

    for attempt in range(5):
        try:
            req = Request(url, data=payload, headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            })
            with urlopen(req, timeout=120) as resp:
                if resp.status == 429:
                    wait = 2 ** attempt + 1
                    time.sleep(wait)
                    continue
                return json.loads(resp.read())["choices"][0]["message"]["content"].strip()
        except Exception as e:
            err = str(e)
            if "429" in err or "Too Many" in err:
                time.sleep(2 ** attempt + 1)
            elif attempt < 4:
                time.sleep(0.5)
    return ""


def phase1_quality_gate(papers_to_check: list, model: str, base_url: str, api_key: str,
                        batch_size: int = 20, delay: float = 0.2, save_cb=None):
    """Batch quality gate: 20 papers per call, returns relevance list."""
    total = len(papers_to_check)
    results = {}  # pmid → {relevant, reason}
    stats = Counter()
    last_milestone = 0  # track 10% milestones
    t_start = time.time()

    for i in range(0, total, batch_size):
        batch = papers_to_check[i:i+batch_size]
        # Build user message
        lines = []
        for j, paper in enumerate(batch):
            pmid = paper.get("pmid", f"#{i+j}")
            title = (paper.get("title") or "").strip()
            abstract = (paper.get("abstract") or "").strip()
            lines.append(f"论文{j+1} (PMID={pmid}):\n标题: {title}\n摘要: {abstract[:800]}\n")

        user_msg = QUALITY_GATE_PROMPT + "\n\n" + "\n".join(lines)
        content = _call_llm("", user_msg, model, base_url, api_key)

        parsed = _parse_json_array(content)
        if len(parsed) != len(batch):
            for paper in batch:
                pmid = paper.get("pmid", "")
                results[pmid] = {"relevant": True, "reason": ""}
                stats["parse_mismatch"] += 1
        else:
            for paper, result in zip(batch, parsed):
                pmid = paper.get("pmid", "")
                rel = result.get("relevant", True)
                results[pmid] = {
                    "relevant": bool(rel),
                    "reason": result.get("reason", "") if not rel else "",
                }
                paper["relevant"] = bool(rel)
                if not rel:
                    paper["_irrelevant_reason"] = result.get("reason", "")
                    paper["ai_done"] = True
                if rel:
                    stats["relevant"] += 1
                else:
                    stats["irrelevant"] += 1

        processed = min(i + batch_size, total)
        pct = processed / total * 100
        # Milestone every 10%
        milestone = int(pct // 10)
        if milestone > last_milestone:
            elapsed = time.time() - t_start
            eta = elapsed / pct * (100 - pct) if pct > 0 else 0
            print(f"\n{'='*50}")
            print(f"  MILESTONE {milestone*10}%  |  {processed}/{total}")
            print(f"  Relevant: {stats['relevant']}  |  Irrelevant: {stats['irrelevant']}")
            print(f"  Elapsed: {elapsed/60:.1f} min  |  ETA: {eta/60:.0f} min")
            print(f"{'='*50}\n")
            last_milestone = milestone

        if processed % 500 == 0:
            save_cb()
            print(f"    [saved]")

        time.sleep(delay)

    print(f"\nPhase 1 done: {stats['relevant']} relevant, "
          f"{stats['irrelevant']} irrelevant, "
          f"mismatch={stats.get('parse_mismatch',0)}")
    return results


def phase2_extract(relevant_papers: list, model: str, base_url: str, api_key: str,
                   batch_size: int = 5, delay: float = 0.3, save_cb=None):
    """Per-category extraction for relevant papers only. Batch by category."""
    # Group by category
    by_cat = {}
    for paper in relevant_papers:
        cats = paper.get("categories", [])
        cat = cats[0] if cats else "New_Virus"
        if cat not in CATEGORY_PROMPTS:
            cat = "New_Virus"
        by_cat.setdefault(cat, []).append(paper)

    stats = Counter()
    grand_total = len(relevant_papers)
    processed = 0

    for cat, papers in by_cat.items():
        system_prompt, fields = CATEGORY_PROMPTS[cat]
        print(f"\n  [{cat}] {len(papers)} papers")
        for i in range(0, len(papers), batch_size):
            batch = papers[i:i+batch_size]
            lines = []
            for j, paper in enumerate(batch):
                title = (paper.get("title") or "").strip()
                abstract = (paper.get("abstract") or "").strip()
                lines.append(f"论文{j+1}:\n标题: {title}\n摘要: {abstract[:1000]}\n")

            user_msg = "\n".join(lines)
            content = _call_llm(system_prompt, user_msg, model, base_url, api_key)
            parsed = _parse_json_array(content)

            for j, paper in enumerate(batch):
                if j < len(parsed):
                    for fld in fields:
                        paper[fld] = parsed[j].get(fld, "未提及") if isinstance(parsed[j], dict) else "未提及"
                    paper["_category_used"] = cat
                else:
                    for fld in fields:
                        paper[fld] = "未提及"
                    stats["extract_mismatch"] += 1
                paper["ai_done"] = True
                stats["extracted"] += 1

            processed += len(batch)
            if processed % 100 == 0:
                print(f"  Phase2 {processed}/{grand_total}")

            if save_cb and processed % 250 == 0:
                save_cb()
                print(f"    [saved]")

            time.sleep(delay)

    print(f"\nPhase 2 done: {stats['extracted']} extracted, "
          f"mismatch={stats.get('extract_mismatch',0)}")
    return stats


def main():
    p = argparse.ArgumentParser(description="Two-phase batch summarization")
    p.add_argument("--input", default=str(PAPERS_JSON))
    p.add_argument("--output", default=None)
    p.add_argument("--model", default=LLM_MODEL)
    p.add_argument("--base-url", default=LLM_BASE_URL or "https://api.deepseek.com/v1")
    p.add_argument("--api-key", default=LLM_API_KEY)
    p.add_argument("--force", action="store_true")
    p.add_argument("--delay", type=float, default=0.15)
    p.add_argument("--phase1-batch", type=int, default=20)
    p.add_argument("--phase2-batch", type=int, default=5)
    p.add_argument("--max-papers", type=int, default=None)
    p.add_argument("--pmids", nargs="+", default=None)
    p.add_argument("--phase1-only", action="store_true",
                   help="Only run quality gate, skip extraction")
    p.add_argument("--phase2-only", action="store_true",
                   help="Only run extraction (Phase 1 already done)")
    args = p.parse_args()

    api_key = args.api_key or os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("ERROR: No API key")
        sys.exit(1)

    base_url = args.base_url
    model = args.model

    out_path = Path(args.output or args.input)
    if not Path(args.input).exists():
        print(f"No input: {args.input}")
        sys.exit(1)

    with open(args.input, encoding="utf-8") as f:
        data = json.load(f)

    all_papers = data.get("papers", [])
    if args.pmids:
        pmid_set = set(args.pmids)
        all_papers = [p for p in all_papers if p.get("pmid") in pmid_set]
    if args.max_papers:
        all_papers = sorted(all_papers, key=lambda x: x.get("year", 0) or 0, reverse=True)
        all_papers = all_papers[:args.max_papers]

    def save():
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    pending = [p for p in all_papers if args.force or not p.get("ai_done")]
    print(f"Papers to process: {len(pending)} (total: {len(all_papers)})")
    print(f"Model: {model} | Phase1 batch={args.phase1_batch} | Phase2 batch={args.phase2_batch}")

    if args.phase2_only:
        # Skip Phase 1, directly do Phase 2 on relevant papers
        relevant = [p for p in all_papers if p.get("relevant") is True and not p.get("ai_done")]
        print(f"\n=== Phase 2: Extraction ({len(relevant)} papers) ===")
        t0 = time.time()
        phase2_extract(relevant, model, base_url, api_key,
                       batch_size=args.phase2_batch, delay=args.delay, save_cb=save)
        t1 = time.time()
        print(f"Phase 2 time: {(t1-t0)/60:.1f} min")
        save()
        done = sum(1 for p in all_papers if p.get("ai_done"))
        print(f"Final: {done}/{len(all_papers)} done → {out_path}")
        return

    # Phase 1
    print("\n=== Phase 1: Quality Gate ===")
    t0 = time.time()
    phase1_quality_gate(pending, model, base_url, api_key,
                        batch_size=args.phase1_batch, delay=args.delay, save_cb=save)
    t1 = time.time()
    print(f"Phase 1 time: {(t1-t0)/60:.1f} min")

    if args.phase1_only:
        save()
        done = sum(1 for p in all_papers if p.get("ai_done"))
        rel = sum(1 for p in all_papers if p.get("relevant"))
        irr = sum(1 for p in all_papers if p.get("relevant") is False)
        unprocessed = len(all_papers) - done
        print(f"\nPhase 1 complete: {rel} relevant, {irr} irrelevant, "
              f"{unprocessed} awaiting Phase 2 → {out_path}")
        print(f"Total time: {(t1-t0)/60:.1f} min")
        return

    # Phase 2: only relevant papers
    relevant = [p for p in pending if p.get("relevant") is not False]
    print(f"\n=== Phase 2: Extraction ({len(relevant)} papers) ===")
    phase2_extract(relevant, model, base_url, api_key,
                   batch_size=args.phase2_batch, delay=args.delay, save_cb=save)
    t2 = time.time()
    print(f"Phase 2 time: {t2-t1:.0f}s")

    save()

    done = sum(1 for p in all_papers if p.get("ai_done"))
    rel = sum(1 for p in all_papers if p.get("relevant"))
    print(f"\nFinal: {done}/{len(all_papers)} done, {rel} relevant → {out_path}")
    print(f"Total time: {(t2-t0)/60:.1f} min")


if __name__ == "__main__":
    main()

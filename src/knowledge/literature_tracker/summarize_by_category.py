#!/usr/bin/env python3
"""
Per-category AI summarization for plant virus papers.
Each of 9 topics gets a custom prompt with quality gate + field extraction.
Quality gate: if paper is NOT plant-virology-related → {"relevant": false}.
"""

import json, os, sys, time, argparse, re
from datetime import datetime
from pathlib import Path
from collections import Counter
from urllib.request import Request, urlopen

from config import (
    PAPERS_JSON, LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_DELAY,
)

# ── Quality gate shared prefix ──
QUALITY_GATE = """首先严格判定：这篇论文是否真正属于**植物病毒学/植物类病毒学**研究？（关键词搜索抓到的论文可能不相关）

判定标准：
- 论文**必须**涉及植物病毒(plant virus)或植物类病毒(plant viroid)或植原体(phytoplasma)
- 仅研究真菌/细菌/昆虫/线虫病害、但未涉及其传播的植物病毒的 → 不相关
- 仅研究植物基因组/转录组、但未涉及病毒互作的 → 不相关
- 仅研究抗菌/抗真菌、但未涉及抗病毒的 → 不相关
- 动物病毒/人类病毒/噬菌体 → 不相关，除非明确与植物病毒比较

如果不相关，仅返回：{"relevant": false, "reason": "一句话说明为何不相关"}
如果相关，继续提取以下字段。"""


# ═══════════════════════════════════════════════════════
#  1. New_Virus — 新病毒/类病毒发现
# ═══════════════════════════════════════════════════════
NEW_VIRUS_PROMPT = QUALITY_GATE + """

提取字段（中文，拉丁名/缩写可保留英文；信息缺失填"未提及"）：
1. virus_name: 研究涉及的病毒/类病毒名称（新病毒给出暂定名/缩写）
2. taxonomy: 分类地位（目/科/属，如 Geminiviridae, Begomovirus）
3. genome_type: 基因组类型（ssRNA+/ssRNA-/dsRNA/ssDNA/dsDNA 等）
4. genome_size: 基因组大小（如 ~7.5kb 或 2 segments）
5. symptoms: 引起的植物症状
6. host_plant: 宿主植物（学名/俗名）
7. location: 采样/发现地（国家、地区）
8. sample_date: 采样时间
9. vector: 传播媒介（如烟粉虱、蚜虫）
10. transmission: 传播方式
11. is_novel: 是否为新病毒/新种/新株系（"是"/"否"/"未提及"）
12. overview: 研究概况，≤80字
13. methods: 主要方法（HTS/RT-PCR/电镜等），≤60字
14. results: 主要结果，≤100字
15. discussion: 讨论要点，≤80字
16. is_review: "综述" 或 "研究论文"

返回严格 JSON（不要 markdown 代码块）"""
NEW_VIRUS_FIELDS = [
    "virus_name","taxonomy","genome_type","genome_size","symptoms",
    "host_plant","location","sample_date","vector","transmission",
    "is_novel","overview","methods","results","discussion","is_review",
]


# ═══════════════════════════════════════════════════════
#  2. Molecular_Characterization — 分子特征/基因组分析
# ═══════════════════════════════════════════════════════
MOLECULAR_PROMPT = QUALITY_GATE + """

提取字段（中文；缺失填"未提及"）：
1. virus_name: 研究的病毒/类病毒名称
2. taxonomy: 分类地位
3. genome_info: 基因组关键信息（大小、结构、ORF数等）
4. sequencing_approach: 测序策略（Sanger/HTS/nanopore/克隆等）
5. phylogenetic_context: 系统发育位置（与哪些已知病毒最近缘）
6. recombination: 是否涉及重组分析（"是"+"简述" 或 "否"）
7. molecular_finding: 主要分子发现，≤100字
8. overview: 研究概况，≤80字
9. methods: 主要方法，≤60字
10. is_review: "综述" 或 "研究论文"

返回严格 JSON"""
MOLECULAR_FIELDS = [
    "virus_name","taxonomy","genome_info","sequencing_approach",
    "phylogenetic_context","recombination","molecular_finding",
    "overview","methods","is_review",
]


# ═══════════════════════════════════════════════════════
#  3. Detection_Methods — 检测与诊断方法
# ═══════════════════════════════════════════════════════
DETECTION_PROMPT = QUALITY_GATE + """

提取字段（中文；缺失填"未提及"）：
1. virus_name: 检测靶标病毒/类病毒
2. detection_technique: 检测技术（PCR/qPCR/LAMP/RPA/CRISPR/ELISA/HTS/生物传感器等）
3. target_molecule: 检测靶标（DNA/RNA/蛋白/特定基因名）
4. sensitivity: 检测灵敏度（LOD，如 "10 copies/μL"）
5. specificity: 特异性表现
6. sample_type: 适用样本类型（叶片/种子/土壤/昆虫等）
7. field_deployable: 是否可田间应用（"是"/"否"/"未提及"）
8. method_advantage: 该方法相比现有方法的优势，≤60字
9. overview: 研究概况，≤80字
10. is_review: "综述" 或 "研究论文"

返回严格 JSON"""
DETECTION_FIELDS = [
    "virus_name","detection_technique","target_molecule","sensitivity",
    "specificity","sample_type","field_deployable","method_advantage",
    "overview","is_review",
]


# ═══════════════════════════════════════════════════════
#  4. Host_Virus_Interactions — 宿主-病毒互作
# ═══════════════════════════════════════════════════════
HOST_INTERACTION_PROMPT = QUALITY_GATE + """

提取字段（中文；缺失填"未提及"）：
1. virus_name: 病毒名称
2. host_plant: 宿主植物
3. viral_factor: 涉及的病毒蛋白/因子（如 CP/MP/Rep/suppressor 等）
4. host_factor: 涉及的宿主因子/基因
5. interaction_type: 互作类型（抗性/感病/RNA沉默/症状形成/蛋白互作等）
6. defense_pathway: 涉及的防御通路（SA/JA/ET/RNAi/自噬等）
7. phenotype: 表型（坏死/黄化/花叶/矮化/无症等）
8. mechanistic_finding: 核心机制发现，≤100字
9. overview: 研究概况，≤80字
10. methods: 主要方法，≤60字
11. is_review: "综述" 或 "研究论文"

返回严格 JSON"""
HOST_INTERACTION_FIELDS = [
    "virus_name","host_plant","viral_factor","host_factor",
    "interaction_type","defense_pathway","phenotype",
    "mechanistic_finding","overview","methods","is_review",
]


# ═══════════════════════════════════════════════════════
#  5. Antiviral_Resistance_Genes — 抗病毒基因与机制
# ═══════════════════════════════════════════════════════
ANTIVIRAL_PROMPT = QUALITY_GATE + """

提取字段（中文；缺失填"未提及"）：
1. virus_name: 靶标病毒
2. host_plant: 宿主植物
3. resistance_gene: 抗性基因名称（如 N, Rx, Sw-5, eIF4E 等）
4. gene_family: 基因类别（NBS-LRR/NLR/eIF/RNAi/自噬相关等）
5. resistance_mechanism: 抗性机制简述
6. signaling_pathway: 涉及的信号通路（SA/NPR1/ROS/MAPK等）
7. defense_response: 防御反应类型（HR/系统性获得抗性/RNA沉默等）
8. key_finding: 核心发现，≤100字
9. overview: 研究概况，≤80字
10. methods: 主要方法，≤60字
11. is_review: "综述" 或 "研究论文"

返回严格 JSON"""
ANTIVIRAL_FIELDS = [
    "virus_name","host_plant","resistance_gene","gene_family",
    "resistance_mechanism","signaling_pathway","defense_response",
    "key_finding","overview","methods","is_review",
]


# ═══════════════════════════════════════════════════════
#  6. Transmission_Epidemiology — 传播与流行病学
# ═══════════════════════════════════════════════════════
TRANSMISSION_PROMPT = QUALITY_GATE + """

提取字段（中文；缺失填"未提及"）：
1. virus_name: 病毒名称
2. vector_species: 媒介生物（种名，如 Bemisia tabaci）
3. vector_type: 媒介类型（蚜虫/粉虱/蓟马/叶蝉/飞虱/线虫/真菌等）
4. transmission_mode: 传播方式（持久性/非持久性/半持久性/种传/机械/嫁接等）
5. host_plant: 宿主植物
6. location: 研究地点
7. epidemiology_finding: 流行病学发现，≤100字
8. environmental_factor: 相关环境因子（温度/降雨/种植制度等）
9. overview: 研究概况，≤80字
10. methods: 主要方法，≤60字
11. is_review: "综述" 或 "研究论文"

返回严格 JSON"""
TRANSMISSION_FIELDS = [
    "virus_name","vector_species","vector_type","transmission_mode",
    "host_plant","location","epidemiology_finding","environmental_factor",
    "overview","methods","is_review",
]


# ═══════════════════════════════════════════════════════
#  7. Control_Management — 防控与管理
# ═══════════════════════════════════════════════════════
CONTROL_PROMPT = QUALITY_GATE + """

提取字段（中文；缺失填"未提及"）：
1. virus_name: 靶标病毒
2. host_plant: 保护作物
3. control_strategy: 防控策略简述
4. method_category: 方法类别（抗性品种/生物防治/化学药剂/交叉保护/RNAi/栽培管理/物理防治/检疫等）
5. efficacy: 防控效果（如 "防效75%" 或 "显著降低发病率"）
6. application_scale: 应用规模（实验室/温室/田间/大面积推广）
7. key_finding: 核心发现，≤100字
8. overview: 研究概况，≤80字
9. methods: 主要方法，≤60字
10. is_review: "综述" 或 "研究论文"

返回严格 JSON"""
CONTROL_FIELDS = [
    "virus_name","host_plant","control_strategy","method_category",
    "efficacy","application_scale","key_finding",
    "overview","methods","is_review",
]


# ═══════════════════════════════════════════════════════
#  8. Viral_Diversity_Ecology — 病毒多样性与生态
# ═══════════════════════════════════════════════════════
DIVERSITY_PROMPT = QUALITY_GATE + """

提取字段（中文；缺失填"未提及"）：
1. virus_groups: 涉及的主要病毒类群（科/属级别）
2. ecosystem: 研究生态系统（农田/森林/湿地/果园/野生植物群落等）
3. host_range: 宿主范围（单一作物/多物种/群落水平）
4. sequencing_approach: 测序方法（宏病毒组/sRNA-seq/宏转录组/nanopore等）
5. diversity_finding: 多样性发现，≤100字
6. novel_elements: 是否发现新病毒/新类群（"是"+"简述" 或 "否"）
7. ecological_insight: 生态学意义，≤80字
8. overview: 研究概况，≤80字
9. methods: 主要方法，≤60字
10. is_review: "综述" 或 "研究论文"

返回严格 JSON"""
DIVERSITY_FIELDS = [
    "virus_groups","ecosystem","host_range","sequencing_approach",
    "diversity_finding","novel_elements","ecological_insight",
    "overview","methods","is_review",
]


# ═══════════════════════════════════════════════════════
#  9. Biotechnology_Applications — 生物技术应用
# ═══════════════════════════════════════════════════════
BIOTECH_PROMPT = QUALITY_GATE + """

提取字段（中文；缺失填"未提及"）：
1. virus_name: 使用的病毒/载体名称
2. application_type: 应用类型（VIGS/病毒载体/病毒纳米颗粒VLP/VNP/瞬时表达/疫苗生产等）
3. host_plant: 宿主/表达系统
4. target_gene_or_purpose: 靶标基因或应用目的
5. methodology: 技术路线，≤60字
6. application_advantage: 该方法的技术优势，≤80字
7. key_finding: 核心发现，≤100字
8. overview: 研究概况，≤80字
9. methods: 主要方法，≤60字
10. is_review: "综述" 或 "研究论文"

返回严格 JSON"""
BIOTECH_FIELDS = [
    "virus_name","application_type","host_plant","target_gene_or_purpose",
    "methodology","application_advantage","key_finding",
    "overview","methods","is_review",
]


# ── Prompt & field registry ──
CATEGORY_CONFIG = {
    "New_Virus":                  (NEW_VIRUS_PROMPT,        NEW_VIRUS_FIELDS),
    "Molecular_Characterization": (MOLECULAR_PROMPT,        MOLECULAR_FIELDS),
    "Detection_Methods":          (DETECTION_PROMPT,        DETECTION_FIELDS),
    "Host_Virus_Interactions":    (HOST_INTERACTION_PROMPT, HOST_INTERACTION_FIELDS),
    "Antiviral_Resistance_Genes": (ANTIVIRAL_PROMPT,       ANTIVIRAL_FIELDS),
    "Transmission_Epidemiology":  (TRANSMISSION_PROMPT,     TRANSMISSION_FIELDS),
    "Control_Management":         (CONTROL_PROMPT,          CONTROL_FIELDS),
    "Viral_Diversity_Ecology":    (DIVERSITY_PROMPT,        DIVERSITY_FIELDS),
    "Biotechnology_Applications": (BIOTECH_PROMPT,          BIOTECH_FIELDS),
}

# Default fallback: use New_Virus prompt for unknown/ELink-family categories
_DEFAULT_CFG = CATEGORY_CONFIG["New_Virus"]


def _select_prompt(categories: list) -> tuple:
    """Pick the first matching category config, or default."""
    if not categories:
        return _DEFAULT_CFG
    for cat in categories:
        if cat in CATEGORY_CONFIG:
            return CATEGORY_CONFIG[cat]
    return _DEFAULT_CFG


def _parse_json_lenient(content: str) -> dict:
    """Robust JSON parse with fallback strategies."""
    content = content.strip()
    # Remove markdown fences
    if content.startswith("```"):
        lines = content.split("\n")
        content = "\n".join(lines[1:]) if len(lines) > 1 else content
        if content.endswith("```"):
            content = content[:-3].strip()

    try:
        return json.loads(content)
    except Exception:
        pass

    start = content.find("{")
    end = content.rfind("}")
    if start >= 0 and end > start:
        blob = content[start:end + 1]
        try:
            return json.loads(blob)
        except Exception:
            pass
        try:
            fixed = blob.replace("\n", "\\n").replace("\r", "")
            return json.loads(fixed)
        except Exception:
            pass

    return {}


def summarize_papers(papers: list, model: str = None, base_url: str = None,
                     api_key: str = None, delay: float = None, force: bool = False,
                     save_cb=None, save_every: int = 25):
    """Per-category summarization with quality gate."""
    model = model or LLM_MODEL
    base_url = (base_url or LLM_BASE_URL or "https://api.openai.com/v1").rstrip("/")
    api_key = api_key or LLM_API_KEY
    delay = delay or LLM_DELAY
    url = f"{base_url}/chat/completions"

    if not api_key:
        print("ERROR: No LLM_API_KEY set")
        return

    pending = [p for p in papers if force or not p.get("ai_done")]
    total = len(pending)
    print(f"Summarizing {total} papers (model={model}, per-category prompts)")

    stats = Counter()
    for i, paper in enumerate(pending):
        title = paper.get("title", "") or ""
        abstract = paper.get("abstract", "") or ""
        pmid = paper.get("pmid", "?")
        categories = paper.get("categories", [])

        if not abstract and not title:
            paper["ai_done"] = True
            paper["relevant"] = False
            paper["_skip_reason"] = "no content"
            stats["skip_no_content"] += 1
            continue

        # Select prompt for this paper's category
        system_prompt, fields = _select_prompt(categories)
        cat_used = next((c for c in categories if c in CATEGORY_CONFIG), "New_Virus(default)")

        user_msg = f"标题: {title}\n\n摘要: {abstract}"

        payload = json.dumps({
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_msg},
            ],
            "temperature": 0.0,
        }).encode()

        success = False
        for attempt in range(5):
            try:
                req = Request(url, data=payload, headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                })
                with urlopen(req, timeout=25) as resp:
                    if resp.status == 429:
                        wait = 2 ** attempt + 1
                        time.sleep(wait)
                        continue
                    result = json.loads(resp.read())
                    content = result["choices"][0]["message"]["content"].strip()
                    ai = _parse_json_lenient(content)

                    if not ai:
                        # Last resort: treat as parse failure → mark irrelevant
                        paper["ai_done"] = True
                        paper["relevant"] = False
                        paper["_parse_error"] = content[:100]
                        stats["parse_error"] += 1
                        success = True
                        break

                    # Check quality gate
                    if ai.get("relevant") is False:
                        paper["ai_done"] = True
                        paper["relevant"] = False
                        paper["_irrelevant_reason"] = ai.get("reason", "")
                        paper["_category_used"] = cat_used
                        stats["irrelevant"] += 1
                    else:
                        # Populate category-specific fields
                        for fld in fields:
                            paper[fld] = ai.get(fld, "未提及")
                        paper["ai_done"] = True
                        paper["relevant"] = True
                        paper["_category_used"] = cat_used
                        stats["relevant"] += 1
                    success = True
                    break

            except Exception as e:
                err_msg = str(e)
                if "429" in err_msg or "Too Many" in err_msg:
                    wait = 2 ** attempt + 1
                    time.sleep(wait)
                elif attempt < 4:
                    time.sleep(1)
                else:
                    paper["ai_done"] = True
                    paper["relevant"] = False
                    paper["_error"] = err_msg[:100]
                    stats["api_error"] += 1

        if not success:
            paper["ai_done"] = True
            paper["relevant"] = False
            paper["_error"] = "all retries exhausted"
            stats["retry_exhausted"] += 1

        if (i + 1) % 10 == 0:
            print(f"  {i+1}/{total} | relevant={stats['relevant']} "
                  f"irrelevant={stats['irrelevant']} err={stats['parse_error']+stats['api_error']}")

        if save_cb and (i + 1) % save_every == 0:
            save_cb()
            print(f"    [saved checkpoint at {i+1}]")

        time.sleep(delay)

    # Final summary
    print(f"\nDone: {total} processed")
    print(f"  Relevant (plant virology): {stats['relevant']}")
    print(f"  Irrelevant (filtered out): {stats['irrelevant']}")
    print(f"  Parse errors:             {stats['parse_error']}")
    print(f"  API errors:               {stats['api_error']}")
    print(f"  Skip (no content):        {stats['skip_no_content']}")
    print(f"  Retry exhausted:          {stats['retry_exhausted']}")
    return stats


def main():
    p = argparse.ArgumentParser(
        description="Per-category AI summarization with quality gate")
    p.add_argument("--input", default=str(PAPERS_JSON))
    p.add_argument("--output", default=None)
    p.add_argument("--model", default=None)
    p.add_argument("--base-url", default=None)
    p.add_argument("--api-key", default=None)
    p.add_argument("--force", action="store_true",
                   help="Re-summarize even if ai_done=True")
    p.add_argument("--delay", type=float, default=None)
    p.add_argument("--max-papers", type=int, default=None)
    p.add_argument("--pmids", nargs="+", default=None)
    args = p.parse_args()

    out_path = Path(args.output or args.input)
    if not Path(args.input).exists():
        print(f"No input file: {args.input}")
        sys.exit(1)

    with open(args.input, encoding="utf-8") as f:
        data = json.load(f)

    papers = data.get("papers", [])
    subset = papers

    if args.pmids:
        pmid_set = set(args.pmids)
        subset = [p for p in papers if p.get("pmid") in pmid_set]
    if args.max_papers:
        subset = sorted(papers, key=lambda x: x.get("year", 0) or 0, reverse=True)
        subset = subset[:args.max_papers]

    def save():
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    summarize_papers(subset, args.model, args.base_url, args.api_key,
                     args.delay, args.force, save_cb=save, save_every=25)
    save()

    done = sum(1 for p in papers if p.get("ai_done"))
    rel = sum(1 for p in papers if p.get("relevant"))
    print(f"Final: {done}/{len(papers)} summarized, {rel} relevant → {out_path}")


if __name__ == "__main__":
    main()

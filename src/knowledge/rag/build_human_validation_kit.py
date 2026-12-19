# -*- coding: utf-8 -*-
"""Build the human-validation annotation kit for the paper's judge-reliability study.

Samples 120 questions stratified 30 per source from the clean eval set, joins the
anchor passage text, gold answer, the production baseline model answer and the
LLM judge's verdict, and writes:
  eval/human_validation/annotation_kit.tsv   (open in Excel; 4 empty columns to fill)
  eval/human_validation/guidelines.md        (annotation rubric, ~10 min read)

    python src/knowledge/rag/build_human_validation_kit.py
"""
from __future__ import annotations

import json
import random
import sqlite3
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVAL = ROOT / "src/knowledge/rag" / "eval"
OUT = EVAL / "human_validation"
OUT.mkdir(exist_ok=True)
DB = "D:/acdrun/kb_sag2.sqlite"


def main() -> None:
    rows = [json.loads(l) for l in (EVAL / "eval_dataset_v1_clean.jsonl")
            .read_text(encoding="utf-8").splitlines() if l.strip()]
    e2e = {}
    for l in (EVAL / "e2e_rag_v1.jsonl").read_text(encoding="utf-8").splitlines():
        if l.strip():
            r = json.loads(l)
            e2e[r["id"]] = r

    manifest = json.loads((EVAL / "manifest.json").read_text(encoding="utf-8"))
    rowid_by_key = {}
    for sid, m in manifest["sections"].items():
        rowid_by_key[(m["source"], m["title"], m["section"])] = m.get("rowid")

    con = sqlite3.connect(DB)

    def anchor_text(a) -> str:
        rid = rowid_by_key.get((a["source"], a.get("title"), a.get("section")))
        if not rid:
            return ""
        row = con.execute("SELECT text FROM passages WHERE rowid=?", (rid,)).fetchone()
        return (row[0] or "")[:900] if row else ""

    by_source = defaultdict(list)
    for r in rows:
        by_source[r["anchors"][0]["source"]].append(r)

    rng = random.Random(2024)
    sample = []
    for src in sorted(by_source):
        pool = by_source[src][:]
        rng.shuffle(pool)
        sample.extend(pool[:30])

    cols = ["id", "source", "human_answerable", "human_supported", "human_complete",
            "human_model_correctness", "human_comment",
            "question", "gold_answer", "anchor_text", "model_answer",
            "judge_correctness", "judge_reason"]
    lines = ["\t".join(cols)]
    for r in sample:
        e = e2e.get(r["id"], {})
        a = r["anchors"][0]
        lines.append("\t".join([
            r["id"], a["source"], "", "", "", "", "",
            r["question"].replace("\t", " ").replace("\n", " "),
            (r.get("answer") or "").replace("\t", " ").replace("\n", " ")[:600],
            (anchor_text(a) or "").replace("\t", " ").replace("\n", " "),
            (e.get("answer") or "").replace("\t", " ").replace("\n", " ")[:600],
            str(e.get("correctness", "")),
            (e.get("reason") or "").replace("\t", " ").replace("\n", " ")[:200],
        ]))

    kit = OUT / "annotation_kit.tsv"
    kit.write_text("\n".join(lines), encoding="utf-8-sig")
    print("kit:", kit, len(sample), "questions",
          {s: sum(1 for r in sample if r["anchors"][0]["source"] == s)
           for s in sorted(by_source)})

    guide = """# 人工验证标注指南（预计 60-90 分钟）

打开 `annotation_kit.tsv`（Excel/沃PS/记事本均可，UTF-8 BOM）。共 120 题，每来源 30 题。
只需填写第 3-7 列（`human_` 前缀），其余列是参考材料。

## 逐题看三样东西
1. **question** — 问题
2. **gold_answer** — LLM 当时写的标准答案
3. **anchor_text** — 出题原文（知识库片段，可能被截断到 900 字符）

`model_answer / judge_correctness / judge_reason` 是生产系统当时的回答和 LLM 判官的评分，
做第 6 列时参考。

## 填写规则

### 第 3-5 列：gold answer 质量（对照 anchor_text 打分）
- `human_answerable`：只凭 anchor_text 能回答这个问题吗？ 2=能 1=勉强（需原文其余部分） 0=不能
- `human_supported`：gold_answer 的每个事实都被 anchor_text 支持吗？ 2=全部 1=大部分/细节超出 0=多处无中生有
- `human_complete`：gold_answer 相对 anchor_text 完整吗？ 2=完整 1=漏了次要信息 0=漏了关键信息

### 第 6 列：模型回答评分（对照 gold_answer 与 anchor_text）
- `human_model_correctness`：模型回答和 gold 及原文一致吗？ 2=正确 1=部分正确/答偏 0=错误或拒答不当
（这正是 LLM 判官当时打的分——你的打分将用来计算人机一致性 κ）

### 第 7 列：`human_comment`
有问题才填（如"问题含糊""答案编造了年份"），无问题留空。

## 判分原则
- 凭你的领域知识发现事实错误时，即使 anchor_text 看不出来也要在 comment 里指出
- 拿不准就给 1 而不是 2
- 每题预期 30 秒左右，中途随时可停（Excel 保存即可）

## 交回
把填好的 TSV 发回来，我们将计算：
- gold answer 质量分布（论文的评测集可信度证据）
- 人工 vs LLM 判官的 Cohen's κ 与一致率（审稿人最关心的数字）
"""
    (OUT / "guidelines.md").write_text(guide, encoding="utf-8")
    print("guidelines:", OUT / "guidelines.md")


if __name__ == "__main__":
    main()

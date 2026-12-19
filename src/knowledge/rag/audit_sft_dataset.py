# -*- coding: utf-8 -*-
"""Audit the assembled plant-virus SFT splits.

Checks: citation markers resolve to real fragments, single-passage samples cite
only [1], questions are unique, documents never cross splits, and no document
from the retrieval eval set leaks into training. Writes sft/audit.json and a
20-row manual-review sample.

    python src/knowledge/rag/audit_sft_dataset.py
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
SFT = ROOT / "src/knowledge/rag" / "sft"
EVAL = ROOT / "src/knowledge/rag" / "eval"
DB = Path("D:/acdrun/kb_sag2.sqlite")
CJK = re.compile(r"[\u4e00-\u9fff]")
CITE = re.compile(r"\[(\d+)\]")
FRAG = re.compile(r"\n\[(\d+)\] ")


def read_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def raw_provenance() -> dict:
    """Check the raw multihop/refusal records against their source evidence."""
    out = {}
    multi = read_jsonl(SFT / "raw_multihop.jsonl")
    if multi:
        host_missing = country_mismatch = title_absent = same_doc = 0
        for r in multi:
            ent = r.get("entities") or {}
            f1, f2 = r["fragments"][0], r["fragments"][1]
            if ent.get("host") and ent["host"].lower() not in f2["text"].lower():
                host_missing += 1
            if ent.get("country") and ent["country"].lower() not in f1["title"].lower():
                country_mismatch += 1
            if ent.get("virus") and ent["virus"].lower() not in f1["text"].lower():
                title_absent += 1
            if (f1["source"], f1["title"]) == (f2["source"], f2["title"]):
                same_doc += 1
        out["multihop"] = {
            "n": len(multi), "host_missing": host_missing,
            "country_title_mismatch": country_mismatch,
            # title may legitimately be an ICTV synonym; see README
            "dpv_title_absent_synonym_used": title_absent,
            "same_evidence_doc": same_doc,
        }

    refusals = read_jsonl(SFT / "raw_refusal.jsonl")
    if refusals:
        singles = {}
        for name in ("raw_single.jsonl", "raw_single2.jsonl"):
            for r in read_jsonl(SFT / name):
                singles[r["id"]] = r
        names = []
        if DB.exists():
            import sqlite3
            con = sqlite3.connect(DB)
            names = [r[0].lower() for r in con.execute(
                "SELECT DISTINCT title FROM passages WHERE source='DPV'")]
            con.close()
        source_missing = answer_in_evidence = same_doc = 0
        for r in refusals:
            src = singles.get(r.get("source_id"))
            if not src:
                source_missing += 1
                continue
            blob = (r["fragments"][0]["text"] + " " + r["fragments"][1]["text"]).lower()
            if any(v in src["answer"].lower() and v in blob for v in names):
                answer_in_evidence += 1
            f1, f2 = r["fragments"]
            if (f1["source"], f1["title"]) == (f2["source"], f2["title"]):
                same_doc += 1
        out["refusal"] = {
            "n": len(refusals), "source_missing": source_missing,
            "answer_virus_in_evidence": answer_in_evidence,
            "same_evidence_doc": same_doc, "dpv_titles_checked": len(names),
        }
    return out


def load_eval_keys() -> set:
    path = EVAL / "manifest.json"
    if not path.exists():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))["sections"].values()
    return {(x["source"], x["title"]) for x in data}


def main() -> int:
    eval_keys = load_eval_keys()
    rows = []
    for split in ("train", "val", "test"):
        path = SFT / (split + ".jsonl")
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                r["_split"] = split
                rows.append(r)

    problems = defaultdict(list)
    q_tasks = defaultdict(set)
    q_count = Counter()
    docs = defaultdict(set)
    for i, r in enumerate(rows):
        instr, out = r["instruction"], r["output"]
        frags = {int(x) for x in FRAG.findall(instr)}
        cites = {int(x) for x in CITE.findall(out)}
        if not frags:
            problems["no_fragments"].append(i)
        if not cites:
            problems["no_citation"].append(i)
        if cites - frags:
            problems["dangling_citation"].append(i)
        if r["task"] == "single" and cites != {1}:
            problems["single_not_cite1"].append(i)
        if r["task"] in ("multihop", "refusal") and len(frags) >= 2 and not {1, 2} <= cites:
            problems["multihop_missing_cites"].append(i)
        q = r["instruction"].rsplit("Question:", 1)[-1].strip().lower()
        q_tasks[q].add(r["task"])
        q_count[q] += 1
        docs[r["_split"]].add(r["doc_key"])
        has_cjk = bool(CJK.search(out))
        if r["lang"] == "zh" and not has_cjk:
            problems["zh_without_chinese"].append(i)
        if r["lang"] == "en" and has_cjk:
            problems["en_with_chinese"].append(i)
        min_len = 10 if r["lang"] == "zh" else 20
        body = CITE.sub("", out).strip()
        if len(body) < min_len:
            problems["short_answer"].append(i)
        src, title = r["doc_key"].split("|", 1)
        if (src, title) in eval_keys:
            problems["eval_doc_leak"].append(i)

    contrastive = sum(1 for tasks in q_tasks.values() if len(tasks) > 1)
    within_task_dup = {q: c for q, c in q_count.items()
                       if c > 1 and len(q_tasks[q]) == 1}
    split_overlap = (docs["train"] & docs["val"]) | (docs["train"] & docs["test"]) | (
        docs["val"] & docs["test"])

    stats = {
        "total": len(rows),
        "by_split": Counter(r["_split"] for r in rows),
        "by_task": Counter(r["task"] for r in rows),
        "by_lang": Counter(r["lang"] for r in rows),
        "by_task_lang": {f"{t}/{lang}": c for (t, lang), c in
                         Counter((r["task"], r["lang"]) for r in rows).items()},
        "docs_by_split": {k: len(v) for k, v in docs.items()},
        "contrastive_single_refusal_questions": contrastive,
        "within_task_duplicate_questions": len(within_task_dup),
        "split_doc_overlap": len(split_overlap),
        "eval_doc_leak": len(problems["eval_doc_leak"]),
        "problems": {k: len(v) for k, v in sorted(problems.items())},
        "problem_examples": {k: v[:5] for k, v in problems.items() if v},
        "raw_provenance": raw_provenance(),
    }
    (SFT / "audit.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=1, default=dict), encoding="utf-8")

    sample = rows[:: max(1, len(rows) // 20)][:20]
    with (SFT / "audit_sample.tsv").open("w", encoding="utf-8") as f:
        f.write("split\ttask\tlang\tdoc_key\tquestion\tanswer\n")
        for r in sample:
            q = r["instruction"].rsplit("Question:", 1)[-1].strip()
            f.write("\t".join([r["_split"], r["task"], r["lang"], r["doc_key"],
                               q, r["output"]]).replace("\n", " ") + "\n")

    print(json.dumps(stats, ensure_ascii=False, indent=1, default=dict))
    failed = any(v for k, v in problems.items())
    for sec, vals in stats["raw_provenance"].items():
        for key in ("host_missing", "country_title_mismatch", "same_evidence_doc",
                    "source_missing", "answer_virus_in_evidence"):
            if vals.get(key):
                failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""Read-only comparison of the post-upgrade 594-question run (full594_prod_v2)
against the archived baseline (fusion_prod_594) and previous production run
(full594_prod).

No network, no model calls, no edits to input archives. Stdlib only.
"""
from __future__ import annotations
import json, math, random, sys, hashlib
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE / "e2e_rag_v1_fusion_prod_594.jsonl"
V1 = HERE / "e2e_rag_v1_full594_prod.jsonl"
V2 = HERE / "e2e_rag_v1_full594_prod_v2.jsonl"
GOLD = HERE / "eval_dataset_v1_clean.jsonl"
OUT_MD = HERE / "full594_v2_report.md"
OUT_JSON = HERE / "metrics_v2.json"


def load(path):
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def index(rows):
    out = {}
    for r in rows:
        if r.get("id") in out:
            raise SystemExit("duplicate id in input")
        out[r.get("id")] = r
    return out


def source_map(gold):
    out = {}
    for k, g in gold.items():
        a = g.get("anchors")
        if isinstance(a, str):
            try: a = json.loads(a)
            except Exception: a = []
        if a and isinstance(a[0], dict):
            out[k] = a[0].get("source", "?")
        else:
            out[k] = "none"
    return out


def mcnemar_exact(b, c):
    d = b + c
    if d == 0:
        return 1.0
    return min(1.0, 2 * sum(math.comb(d, i) for i in range(min(b, c) + 1)) / (2 ** d))


def boot_ci(vals, seed=20261217, B=10000):
    if not vals:
        return [None, None]
    rnd = random.Random(seed)
    means = []
    n = len(vals)
    for _ in range(B):
        means.append(sum(vals[rnd.randrange(n)] for _ in range(n)) / n)
    means.sort()
    return [round(means[int(0.025 * B)], 4), round(means[int(0.975 * B) - 1], 4)]


def pair_stats(a, b, ids):
    # a = reference, b = candidate; full-credit = correctness == 2
    af = [1 if a[i].get("correctness") == 2 else 0 for i in ids]
    bf = [1 if b[i].get("correctness") == 2 else 0 for i in ids]
    both = sum(1 for x, y in zip(af, bf) if x and y)
    improved = sum(1 for x, y in zip(af, bf) if not x and y)
    regressed = sum(1 for x, y in zip(af, bf) if x and not y)
    neither = sum(1 for x, y in zip(af, bf) if not x and not y)
    n = len(ids)
    delta = (sum(bf) - sum(af)) / n if n else 0.0
    diffs = [y - x for x, y in zip(af, bf)]
    am = [a[i].get("correctness", 0) for i in ids]
    bm = [b[i].get("correctness", 0) for i in ids]
    score_diffs = [y - x for x, y in zip(am, bm)]
    lats_a = sorted(float(a[i]["latency_ms"]) for i in ids if str(a[i].get("latency_ms", "")).replace(".", "", 1).isdigit())
    lats_b = sorted(float(b[i]["latency_ms"]) for i in ids if str(b[i].get("latency_ms", "")).replace(".", "", 1).isdigit())
    def q(xs, p):
        if not xs: return None
        return round(xs[min(len(xs) - 1, int(len(xs) * p))], 1)
    def mean(xs):
        return round(sum(xs) / len(xs), 4) if xs else None
    return {
        "n": n,
        "ref_full": sum(af), "cand_full": sum(bf),
        "ref_full_rate": round(sum(af) / n, 6), "cand_full_rate": round(sum(bf) / n, 6),
        "delta_pp": round(100 * (sum(bf) - sum(af)) / n, 3),
        "delta_ci95": [round(100 * x, 2) for x in boot_ci(diffs)],
        "both_full": both, "improved": improved, "regressed": regressed, "neither_full": neither,
        "mcnemar_p": mcnemar_exact(improved, regressed),
        "ref_mean_score": mean(am), "cand_mean_score": mean(bm),
        "mean_score_delta": round(sum(score_diffs) / n, 4),
        "mean_score_ci95": boot_ci(score_diffs),
        "ref_0_1_2": dict(Counter(am)), "cand_0_1_2": dict(Counter(bm)),
        "ref_latency_p50": q(lats_a, .50), "ref_latency_p90": q(lats_a, .90), "ref_latency_mean": mean(lats_a),
        "cand_latency_p50": q(lats_b, .50), "cand_latency_p90": q(lats_b, .90), "cand_latency_mean": mean(lats_b),
        "cand_anchor_hit": round(sum(1 for i in ids if b[i].get("anchor_hit_in_citations")) / n, 6),
        "cand_section_hit": round(sum(1 for i in ids if b[i].get("anchor_section_hit")) / n, 6),
        "cand_grounded": round(sum(1 for i in ids if b[i].get("grounded") == 1) / n, 6),
        "cand_hallucination": round(sum(1 for i in ids if b[i].get("hallucination") == 1) / n, 6),
        "cand_citation_valid": round(sum(1 for i in ids if b[i].get("citation_valid") in (True, "True", 1, "1")) / n, 6),
        "cand_errors": sum(1 for i in ids if "error" in b[i]),
    }


def main():
    old, v1, v2, gold = index(load(OLD)), index(load(V1)), index(load(V2)), index(load(GOLD))
    if not (488 <= len(v2) <= 594):
        raise SystemExit("v2 output incomplete: %d rows" % len(v2))
    ids = sorted(set(gold) & set(old) & set(v1) & set(v2))
    if len(ids) != len(v2):
        missing = sorted(set(gold) - set(v2))
        print("WARNING: v2 missing ids:", len(missing), file=sys.stderr)
    src = source_map(gold)
    out = {
        "inputs": {p.name: {"n": len(load(p)), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                   for p in (OLD, V1, V2, GOLD)},
        "overall_v1_vs_v2": pair_stats(v1, v2, ids),
        "overall_old_vs_v2": pair_stats(old, v2, ids),
        "overall_old_vs_v1": pair_stats(old, v1, ids),
        "by_source_v1_vs_v2": {},
        "by_source_old_vs_v2": {},
    }
    for s in sorted(set(src.values())):
        sub = [i for i in ids if src[i] == s]
        out["by_source_v1_vs_v2"][s] = pair_stats(v1, v2, sub)
        out["by_source_old_vs_v2"][s] = pair_stats(old, v2, sub)
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    def row(label, st):
        return (f"| {label} | {st['n']} | {st['ref_full']}/{st['n']} ({100*st['ref_full_rate']:.1f}%) | "
                f"{st['cand_full']}/{st['n']} ({100*st['cand_full_rate']:.1f}%) | {st['delta_pp']:+.2f} "
                f"[{st['delta_ci95'][0]:+.1f}, {st['delta_ci95'][1]:+.1f}] | {st['mcnemar_p']:.3g} | "
                f"{st['improved']}/{st['regressed']} |")
    lines = ["# Full-594 post-upgrade evaluation (v2) vs archived baseline and v1", "",
             "**Scope.** Read-only comparison of archived JSONL runs; v2 was produced by `eval_e2e_rag.py --out full594_prod_v2` after deploying structured retrieval + answer prompt changes. Same script/default judge prompt as the archived runs (single LLM judge pass; internal, not human validation).", "",
             "## v1 (previous production) → v2 (post-upgrade)", "",
             "| Scope | n | v1 full | v2 full | Δ pp [bootstrap 95% CI] | exact McNemar p | improved/regressed |",
             "|---|---:|---|---:|---|---:|---:|"]
    o = out["overall_v1_vs_v2"]; lines.append(row("Overall", o))
    for s, st in out["by_source_v1_vs_v2"].items():
        lines.append(row(s, st))
    lines += ["", "## v2 vs archived old baseline (k12/cap2)", "",
              "| Scope | n | old full | v2 full | Δ pp [CI] | p | improved/regressed |", "|---|---:|---|---:|---|---:|---:|"]
    lines.append(row("Overall", out["overall_old_vs_v2"]))
    for s, st in out["by_source_old_vs_v2"].items():
        lines.append(row(s, st))
    lines += ["", "## Score distributions, latency, evidence flags", "",
              "| Run | n | score 0/1/2 | mean score | latency p50 / p90 / mean (ms) | anchor title hit | section hit | grounded=1 | hallucination=1 | errors |",
              "|---|---:|---|---:|---|---:|---:|---:|---:|---:|"]
    for label, r in (("archived old", old), ("archived v1", v1), ("new v2", v2)):
        vals = [r[i].get("correctness", 0) for i in ids]
        c = Counter(vals)
        lats = sorted(float(r[i]["latency_ms"]) for i in ids if str(r[i].get("latency_ms", "")).replace(".", "", 1).isdigit())
        def q(p):
            return round(lats[min(len(lats)-1, int(len(lats)*p))]) if lats else None
        ah = sum(1 for i in ids if r[i].get("anchor_hit_in_citations")) / len(ids)
        sh = sum(1 for i in ids if r[i].get("anchor_section_hit")) / len(ids)
        gr = sum(1 for i in ids if r[i].get("grounded") == 1) / len(ids)
        ha = sum(1 for i in ids if r[i].get("hallucination") == 1) / len(ids)
        errs = sum(1 for i in ids if "error" in r[i])
        lines.append(f"| {label} | {len(ids)} | {c.get(0,0)}/{c.get(1,0)}/{c.get(2,0)} | {sum(vals)/len(vals):.3f} | "
                     f"{q(.5)} / {q(.9)} / {round(sum(lats)/len(lats),1) if lats else None} | {ah:.3f} | {sh:.3f} | {gr:.3f} | {ha:.3f} | {errs} |")
    lines += ["", "## Caveats", "",
              "- 79.8%-style full-credit rates are internal automated 0/1/2 rubric rates, not accuracy; questions/reference answers were model-generated and grading is a single archived LLM judge pass of the same model family.",
              "- The v2 run invoked the live production `/knowledge/query` endpoint after deploying the retrieval/prompt changes; single run, not repeated, and judge noise is not quantified.",
              "- Per-source strata are exploratory (no multiplicity claims).", ""]
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"v1_vs_v2": {"ref_full": o["ref_full"], "cand_full": o["cand_full"], "delta_pp": o["delta_pp"], "ci": o["delta_ci95"], "p": o["mcnemar_p"], "improved": o["improved"], "regressed": o["regressed"]},
                      "old_vs_v2": {"ref_full": out["overall_old_vs_v2"]["ref_full"], "cand_full": out["overall_old_vs_v2"]["cand_full"], "delta_pp": out["overall_old_vs_v2"]["delta_pp"], "p": out["overall_old_vs_v2"]["mcnemar_p"]},
                      "latency_v1": [o["ref_latency_p50"], o["ref_latency_p90"]], "latency_v2": [o["cand_latency_p50"], o["cand_latency_p90"]]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

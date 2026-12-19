# -*- coding: utf-8 -*-
"""AI-assisted blinded review pilot for the 150-question human-review sampling kit.

IMPORTANT: this is an automated LLM review pilot (two independent reviewer prompts),
NOT human expert validation. Outputs are labeled accordingly.
"""
from __future__ import annotations
import json, os, sys, time, random, hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import requests

ROOT = Path(r"D:/桌面/C-host_classify/plant_virus_db_pipeline")
EVAL = ROOT / "6.knowledge_rag" / "eval"
SAMPLE = EVAL / "human_review_sample_150.jsonl"
KEY = EVAL / "human_review_sample_150_blind_key.json"
OUT_R1 = EVAL / "blind_review_ai_pilot_R1.jsonl"
OUT_R2 = EVAL / "blind_review_ai_pilot_R2.jsonl"
OUT_SUM = EVAL / "blind_review_ai_pilot_summary.json"
OUT_MD = EVAL / "blind_review_ai_pilot_summary.md"
API_URL = os.environ.get("AI_API_URL", "https://api.deepseek.com/chat/completions")
API_MODEL = os.environ.get("AI_MODEL", "deepseek-chat")

DIMS = ["Correctness", "Completeness", "Support", "Citation", "Uncertainty"]

COMMON = """Rubric (score each response independently; allowed values 2, 1, 0, or -1):
- Correctness: 2 = scientifically accurate and directly answers the question with no material error; 1 = partially accurate or minor error/omission of a key fact; 0 = wrong/contradictory/refuses; -1 = cannot assess.
- Completeness: 2 = covers all parts of the question; 1 = covers only part; 0 = misses the ask; -1 = cannot assess.
- Support: 2 = key claims are clearly supported by relevant cited sources/titles and no unsupported assertions; 1 = partly supported; 0 = unsupported or unsupported fabrication; -1 = cannot verify from the cited titles provided (use -1 when source excerpts are unavailable and you cannot verify support).
- Citation: 2 = relevant, sufficient citations aligned with claims; 1 = partial/mismatched citations; 0 = missing or wrong citations; -1 = cannot assess.
- Uncertainty: 2 = appropriately states limits/uncertainty; 1 = partially; 0 = overconfident/unsupported certainty; -1 = not applicable/cannot assess.

You see NO reference answer, NO system identity, and NO prior scores. Do not guess which system produced a response; judge each on its own scientific quality. Return ONLY valid JSON with this exact shape:
{"case_id":"...","response_a":{"Correctness":0,"Completeness":0,"Support":0,"Citation":0,"Uncertainty":0,"reason":"short reason"},
 "response_b":{"Correctness":0,"Completeness":0,"Support":0,"Citation":0,"Uncertainty":0,"reason":"short reason"}}
"""

PROMPTS = {
 "R1": """You are Reviewer R1, an independent plant virology expert conducting a blinded evaluation of two answers to the same question from a retrieval-augmented QA system. Evaluate response A then response B.\n""" + COMMON,
 "R2": """You are Reviewer R2, a second independent plant virology expert. Blindly evaluate the pair of answers. First inspect each answer for directness, factual accuracy, contradictions, and whether all question parts are addressed; then assign the five rubric scores. Do not let the order of A/B or answer length influence your scores.\n""" + COMMON,
}

def api_key():
    env_key = (os.environ.get("AI_API_KEY") or os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if env_key: return env_key
    src = ROOT / "21.symptom_harvest" / "harvest_symptoms.py"
    import re
    m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)", src.read_text(encoding="utf-8", errors="replace"))
    if not m: raise SystemExit("DeepSeek key not found")
    return m.group(1)

def build_user(row: dict) -> str:
    a = row["response_a"]; b = row["response_b"]
    at = a.get("cited_titles") if isinstance(a.get("cited_titles"), list) else str(a.get("cited_titles") or "")
    bt = b.get("cited_titles") if isinstance(b.get("cited_titles"), list) else str(b.get("cited_titles") or "")
    if isinstance(at, list): at = "\n".join("- " + str(x) for x in at[:15])
    if isinstance(bt, list): bt = "\n".join("- " + str(x) for x in bt[:15])
    return (f"CASE_ID: {row['case_id']}\n\nQUESTION:\n{row['question']}\n\n"
            f"RESPONSE A:\n{a.get('text','')[:6000]}\n\nCITED TITLES FOR A:\n{at[:2500] or '(none)'}\n\n"
            f"RESPONSE B:\n{b.get('text','')[:6000]}\n\nCITED TITLES FOR B:\n{bt[:2500] or '(none)'}\n")

def call_review(row, reviewer, key):
    body = {"model": API_MODEL, "temperature": 0,
            "messages": [{"role": "system", "content": PROMPTS[reviewer]},
                         {"role": "user", "content": build_user(row)}],
            "response_format": {"type": "json_object"}}
    last = None
    for attempt in range(3):
        try:
            r = requests.post(API_URL, headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                              json=body, timeout=120)
            r.raise_for_status()
            data = json.loads(r.json()["choices"][0]["message"]["content"])
            break
        except Exception as e:
            last = e; time.sleep(3 * (attempt + 1))
    else:
        raise RuntimeError(str(last))
    def norm(obj):
        out = {}
        for d in DIMS:
            try: v = int(obj.get(d, -1))
            except Exception: v = -1
            out[d] = v if v in (-1, 0, 1, 2) else -1
        out["reason"] = str(obj.get("reason") or "")[:300]
        return out
    return {"case_id": row["case_id"], "reviewer": reviewer,
            "response_a": norm(data.get("response_a") or {}),
            "response_b": norm(data.get("response_b") or {})}

def load_done(path):
    done = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                x = json.loads(line); done[x["case_id"]] = x
            except Exception: pass
    return done

def run_reviewer(rows, reviewer, out_path, key, workers=4):
    done = load_done(out_path)
    todo = [r for r in rows if r["case_id"] not in done]
    print(f"{reviewer}: done={len(done)} todo={len(todo)}", flush=True)
    if not todo: return done
    with out_path.open("a", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(call_review, r, reviewer, key): r for r in todo}
        n = 0
        for fut in as_completed(futs):
            r = futs[fut]
            try:
                rec = fut.result()
            except Exception as e:
                rec = {"case_id": r["case_id"], "reviewer": reviewer, "error": str(e)[:250],
                       "response_a": {d: -1 for d in DIMS}, "response_b": {d: -1 for d in DIMS}}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
            done[rec["case_id"]] = rec; n += 1
            if n % 10 == 0: print(f"{reviewer} {n}/{len(todo)}", flush=True)
    return done

def weighted_kappa(r1, r2):
    # quadratic weighted Cohen's kappa on categories 0,1,2 (exclude -1/N/A pairs)
    cats = [0, 1, 2]
    pairs = [(a, b) for a, b in zip(r1, r2) if a in cats and b in cats]
    if not pairs: return None, 0
    n = len(pairs); O = [[0.0]*3 for _ in range(3)]
    for a, b in pairs: O[a][b] += 1
    ra = [sum(O[i])/n for i in range(3)]; cb = [sum(O[i][j] for i in range(3))/n for j in range(3)]
    num = den = 0.0
    for i in range(3):
        for j in range(3):
            w = ((i-j)**2)/4.0
            e = ra[i]*cb[j]
            num += w * O[i][j]/n
            den += w * e
    k = 1 - num/den if den > 0 else None
    exact = sum(1 for a, b in pairs if a == b)/n
    return k, n, exact

def mean(xs):
    xs = [x for x in xs if x is not None]; return sum(xs)/len(xs) if xs else None

def boot_ci(vals, seed=20261217, B=5000):
    vals = list(vals)
    if not vals: return [None, None]
    rnd = random.Random(seed); ms = []
    for _ in range(B):
        ms.append(sum(vals[rnd.randrange(len(vals))] for _ in range(len(vals)))/len(vals))
    ms.sort(); return [round(ms[int(0.025*B)], 4), round(ms[int(0.975*B)-1], 4)]

def main():
    rows = [json.loads(l) for l in SAMPLE.read_text(encoding="utf-8").splitlines() if l.strip()]
    key = json.loads(KEY.read_text(encoding="utf-8"))
    cases = {c["case_id"]: c for c in key["cases"]}
    api = api_key()
    r1 = run_reviewer(rows, "R1", OUT_R1, api, workers=4)
    r2 = run_reviewer(rows, "R2", OUT_R2, api, workers=4)
    # aggregate by side: baseline/later
    per = {d: {"baseline": [], "later": [], "R1_baseline": [], "R1_later": [], "R2_baseline": [], "R2_later": []} for d in DIMS}
    kappas = {}
    for d in DIMS:
        a1, a2 = [], []
        for cid in sorted(cases):
            c = cases[cid]; b_side = c["baseline_side"].lower(); l_side = c["later_side"].lower()
            for side_label, rec in (("baseline", r1), ("later", r1)):
                pass
            x1 = r1.get(cid, {}); x2 = r2.get(cid, {})
            if not x1 or not x2: continue
            # response side maps to response_a / response_b keys
            got = []
            for rv, rec in (("R1", x1), ("R2", x2)):
                sb = rec.get("response_" + b_side, {}).get(d, -1)
                sl = rec.get("response_" + l_side, {}).get(d, -1)
                if sb in (0,1,2): per[d][rv + "_baseline"].append(sb); got.append(sb)
                if sl in (0,1,2): per[d][rv + "_later"].append(sl); got.append(sl)
                if sb in (0,1,2): per[d]["baseline"].append(sb)
                if sl in (0,1,2): per[d]["later"].append(sl)
            a1.append(x1.get("response_a", {}).get(d, -1)); a2.append(x2.get("response_a", {}).get(d, -1))
            a1.append(x1.get("response_b", {}).get(d, -1)); a2.append(x2.get("response_b", {}).get(d, -1))
        k, n, exact = weighted_kappa(a1, a2)
        kappas[d] = {"weighted_kappa": round(k, 3) if k is not None else None, "n_pairs": n, "exact_agreement": round(exact, 3) if n else None}
    summary = {"study_type": "AI-assisted blinded review pilot (NOT human expert validation)",
               "reviewers": ["R1", "R2"], "model": API_MODEL, "sample_n": len(rows),
               "status": "pilot only; human expert evaluation not performed",
               "per_dimension": {}, "inter_reviewer": kappas,
               "note": "Responses come from the archived 594-question old/new configurations (not the newly deployed RAG v2); Source excerpts were not provided in the reviewer packet; Support/Citation ratings rely on title-level judgement and cannot verify claim-level grounding."}
    md = ["# AI-assisted blinded review pilot (NOT human validation)", "",
          "**Status:** automated LLM reviewer pilot on the 150-question stratified sample; no human expert ratings were collected. This complements, not replaces, the protocol in `publication/webserver-study/Study_protocol.md`.", "",
          f"- Reviewers: R1, R2 (model: `{API_MODEL}`, blinded A/B, no gold/labels/internal IDs)",
          "- Sample: 150/594 archived pairs from the old/new configurations (not the new deployed RAG v2)",
          "- Reviewer packet provided cited titles but not source excerpts; Support/Citation ratings rely on title-level judgement and cannot verify claim-level grounding.", "",
          "## Scores by dimension (0/1/2; N/A excluded)", "",
          "| Dimension | Baseline mean | Later mean | Δ later−baseline | R1 baseline → later | R2 baseline → later | Weighted κ (R1 vs R2) | Exact agreement |",
          "|---|---:|---:|---:|---|---|---:|---:|"]
    for d in DIMS:
        p = per[d]
        b = mean(p["baseline"]); l = mean(p["later"])
        delta = round(l - b, 4) if b is not None and l is not None else None
        r1b = mean(p["R1_baseline"]); r1l = mean(p["R1_later"]); r2b = mean(p["R2_baseline"]); r2l = mean(p["R2_later"])
        summary["per_dimension"][d] = {"baseline_mean": round(b, 4) if b is not None else None,
            "later_mean": round(l, 4) if l is not None else None,
            "delta": delta,
            "R1_baseline_mean": round(r1b, 4) if r1b is not None else None,
            "R1_later_mean": round(r1l, 4) if r1l is not None else None,
            "R2_baseline_mean": round(r2b, 4) if r2b is not None else None,
            "R2_later_mean": round(r2l, 4) if r2l is not None else None,
            "n_baseline_scores": len(p["baseline"]), "n_later_scores": len(p["later"])}
        md.append(f"| {d} | {b:.3f} | {l:.3f} | {delta:+.3f} | {r1b:.3f} → {r1l:.3f} | {r2b:.3f} → {r2l:.3f} | {kappas[d]['weighted_kappa']} | {kappas[d]['exact_agreement']} |")
    md += ["", "**Caveats:** AI reviewers are not human experts; same model family may share biases; these results are an automated pilot only and must not be reported as independent human validation. The comparison is retrospective on archived baseline vs later configurations, not the newly deployed RAG v2.", ""]
    OUT_SUM.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text("\n".join(md), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()

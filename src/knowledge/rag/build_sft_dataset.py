# -*- coding: utf-8 -*-
"""Build a 5k citation-grounded SFT set for the plant-virus domain.

Composition
-----------
3000 single-passage QA (new, KB docs disjoint from the eval set)
 800 multi-hop QA (country regulation + DPV host; two cited fragments)
 500 refusal / insufficient-evidence examples
 700 Chinese translations of the above

The 3000 single-passage samples are produced in two passes because several
sources have far fewer eligible documents than their notional quota:
`single` takes one passage from every eligible doc, `single2` tops up with
second/third passages (and informative sections only) until 3000 is reached.

Stages are cached in src/knowledge/rag/sft/raw_*.jsonl:
    python src/knowledge/rag/build_sft_dataset.py single
    python src/knowledge/rag/build_sft_dataset.py single2
    python src/knowledge/rag/build_sft_dataset.py multihop
    python src/knowledge/rag/build_sft_dataset.py refusal
    python src/knowledge/rag/build_sft_dataset.py zh
    python src/knowledge/rag/build_sft_dataset.py assemble

Outputs: sft/train.jsonl, val.jsonl, test.jsonl, dataset_info.json, stats.json
Split is by document key (90/5/5), so the same document never spans splits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVAL = ROOT / "src/knowledge/rag" / "eval"
SFT = ROOT / "src/knowledge/rag" / "sft"
DB = Path("D:/acdrun/kb_sag2.sqlite")
CHAT_URL = "https://api.deepseek.com/chat/completions"
SFT.mkdir(parents=True, exist_ok=True)

SYSTEM_EN = ("You are a plant virology assistant. Answer ONLY from the numbered fragments. "
             "Cite every factual claim with [n]. If the fragments do not contain the answer, "
             "say explicitly what is missing instead of guessing.")
SYSTEM_ZH = ("你是植物病毒学助手。只能依据编号片段回答，每个事实结论都要用 [n] 标注来源。"
             "如果片段不足以回答，明确说明缺少什么，不要猜测。")


def api_key() -> str:
    src = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)",
                  src.read_text(encoding="utf-8", errors="replace"))
    if not m:
        raise SystemExit("DeepSeek key not found")
    return m.group(1)


def chat_json(payload: dict, key: str, timeout: int = 180) -> dict:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(CHAT_URL, data=body, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(5 * (attempt + 1))
                continue
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("LLM request failed: %s" % last)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def frag_text(f: dict, limit: int = 1400) -> str:
    return (f"[{f['source']}] {f['title']}"
            + (f" — {f['section']}" if f.get("section") else "")
            + "\n" + (f["text"] or "")[:limit])


def load_eval_keys() -> set:
    path = EVAL / "manifest.json"
    if not path.exists():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))["sections"].values()
    return {(x["source"], x["title"]) for x in data}


SINGLE_PROMPT = """You are building a supervised fine-tuning set for plant virology.

For EACH passage below, write:
1) one specific question fully answerable from that passage alone;
2) a concise answer (1-4 sentences) using ONLY that passage, ending with the citation marker [n].
If a passage is a table of contents, reference list, or has no clear factual content, return empty strings for it.

Return JSON only:
{"items":[{"i":1,"question":"...","answer":"...[1]"}, ...]}

%s
"""


def single_batch(batch: list, key: str) -> list:
    parts = []
    for i, p in enumerate(batch, 1):
        parts.append("PASSAGE %d\nsource: %s\ntitle: %s\nsection: %s\ntext:\n%s"
                     % (i, p["source"], p["title"], p.get("section") or "-",
                        (p["text"] or "")[:1400]))
    resp = chat_json({"model": "deepseek-chat", "temperature": 0.2,
                      "messages": [{"role": "user",
                                    "content": SINGLE_PROMPT % "\n\n".join(parts)}],
                      "response_format": {"type": "json_object"}}, key)
    try:
        items = json.loads(resp["choices"][0]["message"]["content"]).get("items", [])
    except Exception:
        return []
    out = []
    for it in items:
        try:
            i = int(it.get("i"))
        except Exception:
            continue
        if not (1 <= i <= len(batch)):
            continue
        q, a = norm(it.get("question")), norm(it.get("answer"))
        if len(q) < 15 or len(a) < 20:
            continue
        # The model labels passages by their batch position; this record keeps
        # only passage i, so every citation must be renumbered to [1]. An answer
        # that cites a different passage is not a single-passage sample.
        cites = set(re.findall(r"\[(\d+)\]", a))
        if cites - {str(i)}:
            continue
        a = re.sub(r"\[\d+\]", "[1]", a)
        if "[1]" not in a:
            a += " [1]"
        out.append({"passage": batch[i - 1], "question": q, "answer": a})
    return out


def stage_single(target: int = 3000, workers: int = 8, force: bool = False) -> None:
    out_path = SFT / "raw_single.jsonl"
    if out_path.exists() and not force:
        print("single cache exists:", out_path)
        return
    rng = random.Random(42)
    eval_keys = load_eval_keys()
    quotas = {"DPV": 600, "ICTV": 400, "CountryRegs": 400,
              "Papers": 1000, "ViroidDB": 300, "Antivirals": 300}

    con = sqlite3.connect(DB)
    rows = con.execute(
        "SELECT rowid, source, title, section, text FROM passages "
        "WHERE length(text) >= 500 AND length(text) <= 6000").fetchall()
    by_source = defaultdict(lambda: defaultdict(list))
    seen_text = set()
    for r in rows:
        src, title = r[1], r[2] or ""
        if not title or (src, title) in eval_keys:
            continue
        if src == "ICTV" and not plant_ictv(title):
            continue
        low = (r[4] or "").lower()
        if src == "Papers" and "virus" not in low and "viroid" not in low:
            continue
        if src in ("DPV", "ICTV", "ViroidDB") and "virus" not in low and "viroid" not in low:
            continue
        h = hashlib.md5((r[4] or "").encode("utf-8", "ignore")).hexdigest()
        if h in seen_text:
            continue
        seen_text.add(h)
        by_source[src][title].append({"rowid": r[0], "source": src, "title": title,
                                      "section": r[3] or "", "text": r[4]})
    con.close()

    picked = []
    for src, quota in quotas.items():
        docs = list(by_source.get(src, {}).items())
        rng.shuffle(docs)
        for title, passages in docs:
            if len([p for p in picked if p["source"] == src]) >= quota:
                break
            rng.shuffle(passages)
            picked.append(passages[0])
    rng.shuffle(picked)
    picked = picked[:target]
    print("single passages:", len(picked), "target", target, flush=True)

    key = api_key()
    batches = [picked[i:i + 3] for i in range(0, len(picked), 3)]
    done = 0
    with out_path.open("w", encoding="utf-8") as out, \
            ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(single_batch, b, key): b for b in batches}
        for fut in as_completed(futures):
            try:
                items = fut.result()
            except Exception as e:  # noqa: BLE001
                print("batch failed:", str(e)[:120], flush=True)
                continue
            for it in items:
                p = it["passage"]
                rec = {"id": "S-%05d" % (done + 1), "task": "single", "lang": "en",
                       "doc_key": p["source"] + "|" + p["title"],
                       "fragments": [p], "question": it["question"],
                       "answer": it["answer"]}
                out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                done += 1
            out.flush()
            if done and done % 100 < 4:
                print("  single", done, flush=True)
    print("single written", done, flush=True)


# Sections that produce no usable QA in practice (figures, tables of contents).
DPV_SKIP_SECTIONS = {"Contents", "Figures"}
# ICTV reports are heterogeneous; only these sections carry factual content.
ICTV_FACTUAL_SECTIONS = {
    "Summary", "Genome organization and replication", "Biology", "Morphology",
    "Proteins", "Nucleic acid", "Physicochemical and physical properties",
    "Antigenicity", "Distinguishing features", "Species demarcation criteria",
}
# The KB contains the whole ICTV corpus, including animal/phage families. The
# SFT set is for a plant virology assistant, so only plant-associated families
# (DPV families plus current ICTV names and viroids) are allowed.
PLANT_ICTV_FAMILIES = {
    "Alphaflexiviridae", "Betaflexiviridae", "Bromoviridae", "Caulimoviridae",
    "Closteroviridae", "Geminiviridae", "Nanoviridae", "Partitiviridae",
    "Potyviridae", "Secoviridae", "Tombusviridae", "Tymoviridae",
    "Virgaviridae", "Rhabdoviridae", "Reoviridae", "Bunyaviridae",
    "Solemoviridae", "Luteoviridae", "Aspiviridae", "Ophioviridae",
    "Fimoviridae", "Tospoviridae", "Phenuiviridae", "Spinareoviridae",
    "Sedoreoviridae", "Kitaviridae", "Mayoviridae", "Benyviridae",
    "Amalgaviridae", "Endornaviridae", "Chrysoviridae", "Botourmiaviridae",
    "Gammaflexiviridae", "Avsunviroidae", "Pospiviroidae", "Viroids",
}


def plant_ictv(title: str) -> bool:
    t = re.sub(r"\s*\(Interim Report\)\s*$", "", title or "").strip()
    return t in PLANT_ICTV_FAMILIES


def eligible_passage(src: str, section: str, text: str) -> str:
    """Return text usable for QA generation, or '' when the passage is noise."""
    low = (text or "").lower()
    if src == "Papers" and "virus" not in low and "viroid" not in low:
        return ""
    if src in ("DPV", "ICTV", "ViroidDB") and "virus" not in low and "viroid" not in low:
        return ""
    if src == "DPV" and section in DPV_SKIP_SECTIONS:
        return ""
    if src == "ICTV" and section not in ICTV_FACTUAL_SECTIONS:
        return ""
    if src == "ViroidDB":
        # The record starts with metadata and then embeds dot-bracket / JSON
        # structure dumps; keep only the metadata block.
        cut = text.split("Structure:", 1)[0].strip()
        if "Species:" not in cut or "Host:" not in cut or len(cut) < 400:
            return ""
        return cut
    return text


def round_robin_pick(by_source: dict, src: str, quota: int, cap: int, rng) -> list:
    """Pick up to `cap` passages per document, one document at a time."""
    docs = list(by_source.get(src, {}).items())
    rng.shuffle(docs)
    pools = []
    for _, passages in docs:
        rng.shuffle(passages)
        pools.append(passages)
    picked = []
    for rnd in range(cap):
        for passages in pools:
            if len(picked) >= quota:
                return picked
            if len(passages) > rnd:
                picked.append(passages[rnd])
    return picked


def stage_single2(target: int = 1419, workers: int = 8, force: bool = False) -> None:
    """Top up the single-passage set to 3000 overall.

    The first pass exhausted most structured sources (DPV/ICTV/CountryRegs/
    ViroidDB have 66-363 eligible documents each), so this pass takes a
    second or third passage per document, restricted to informative sections.
    """
    out_path = SFT / "raw_single2.jsonl"
    if out_path.exists() and not force:
        print("single2 cache exists:", out_path)
        return

    used = set()
    first = SFT / "raw_single.jsonl"
    if first.exists():
        for line in first.read_text(encoding="utf-8").splitlines():
            if line.strip():
                used.add(json.loads(line)["fragments"][0]["rowid"])

    rng = random.Random(43)
    eval_keys = load_eval_keys()

    con = sqlite3.connect(DB)
    rows = con.execute(
        "SELECT rowid, source, title, section, text FROM passages "
        "WHERE length(text) >= 500 AND length(text) <= 6000").fetchall()
    con.close()

    by_source = defaultdict(lambda: defaultdict(list))
    seen_text = set()
    for r in rows:
        rowid, src, title = r[0], r[1], r[2] or ""
        if not title or rowid in used or (src, title) in eval_keys:
            continue
        if src == "ICTV" and not plant_ictv(title):
            continue
        text = eligible_passage(src, r[3] or "", r[4] or "")
        if not text:
            continue
        h = hashlib.md5(text.encode("utf-8", "ignore")).hexdigest()
        if h in seen_text:
            continue
        seen_text.add(h)
        by_source[src][title].append({"rowid": rowid, "source": src, "title": title,
                                      "section": r[3] or "", "text": text})

    # Above the 1419 needed records, because some passages yield no QA. ICTV is
    # restricted to plant families and ViroidDB to its metadata block, so both
    # contribute far fewer samples than the other sources.
    quotas = {"DPV": 560, "ICTV": 80, "CountryRegs": 360,
              "ViroidDB": 220, "Papers": 700}
    caps = {"DPV": 4, "ICTV": 8, "CountryRegs": 4, "ViroidDB": 4, "Papers": 1}
    picked = []
    for src, quota in quotas.items():
        part = round_robin_pick(by_source, src, quota, caps[src], rng)
        picked.extend(part)
        print("  pool", src, len(part), flush=True)
    rng.shuffle(picked)
    print("single2 passages:", len(picked), "target records", target, flush=True)

    key = api_key()
    batches = [picked[i:i + 3] for i in range(0, len(picked), 3)]
    done = 0
    with out_path.open("w", encoding="utf-8") as out, \
            ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(single_batch, b, key): b for b in batches}
        for fut in as_completed(futures):
            if done >= target:
                continue
            try:
                items = fut.result()
            except Exception as e:  # noqa: BLE001
                print("batch failed:", str(e)[:120], flush=True)
                continue
            for it in items:
                if done >= target:
                    break
                p = it["passage"]
                rec = {"id": "S2-%05d" % (done + 1), "task": "single", "lang": "en",
                       "doc_key": p["source"] + "|" + p["title"],
                       "fragments": [p], "question": it["question"],
                       "answer": it["answer"]}
                out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                done += 1
            out.flush()
            if done and done % 100 < 4:
                print("  single2", done, flush=True)
    print("single2 written", done, flush=True)


ITALIC_RE = re.compile(r"\*([^*]{2,120})\*")
BINOMIAL_RE = re.compile(r"\b([A-Z][a-z]{2,})\s+([a-z]{2,})\b")
HOST_LABEL_RE = re.compile(r"^(?:Diagnostic|Propagation|Assay)\s+species\s*:\s*", re.I)
HOST_BAD_FIRST = {"Diagnostic", "Propagation", "Assay", "Plant", "Host", "Range",
                  "The", "This", "These", "Figure", "Table", "Virus", "Disease"}
HOST_BAD_SECOND = {"species", "spp", "sp", "and", "the", "of", "in", "for", "with",
                   "from", "to", "by", "or", "is", "are", "was", "were", "not"}


def sft_host_terms(text: str) -> list:
    """Extract host binomials from DPV italics, rejecting prose fragments.

    The shared eval builder matches any two capitalised words, which lets junk
    like "Range and" through. DPV marks host names in italics, so parse only
    italic spans and strip the "Diagnostic species:" style labels.
    """
    out = []
    for span in ITALIC_RE.findall(text or ""):
        span = HOST_LABEL_RE.sub("", span.strip())
        for m in BINOMIAL_RE.finditer(span):
            g, s = m.group(1), m.group(2)
            if g in HOST_BAD_FIRST or s in HOST_BAD_SECOND:
                continue
            name = g + " " + s
            if name not in out:
                out.append(name)
    return out


def distinctive_alias(name: str) -> bool:
    """Reject fuzzy aliases such as "Potato Mottle" that match unrelated names."""
    name = (name or "").strip()
    if len(name) < 5 or name.lower() in {"virus", "viroid"}:
        return False
    if re.search(r"virus|viroid", name, re.I):
        return True
    # Acronyms are distinctive; bare species epithets are not (e.g. "manihotis"
    # also occurs in Xanthomonas axonopodis pv. manihotis).
    return bool(re.fullmatch(r"[A-Z0-9-]{2,8}", name))


def alias_in_text(text: str, names) -> bool:
    low = (text or "").lower()
    for n in names:
        if not distinctive_alias(n):
            continue
        pat = r"(?<![a-z])" + re.escape(n.lower()) + r"(?![a-z])"
        if re.search(pat, low):
            return True
    return False


def strict_find_country_passage(passages: list, aliases: list):
    best = None
    for p in passages:
        if len(p["text"]) < 200:
            continue
        if alias_in_text(p["text"], aliases):
            if best is None or len(p["text"]) > len(best["text"]):
                best = p
    return best


def stage_multihop(target: int = 800, force: bool = False) -> None:
    out_path = SFT / "raw_multihop.jsonl"
    if out_path.exists() and not force:
        print("multihop cache exists:", out_path)
        return
    sys.path.insert(0, str(ROOT / "src/knowledge/rag"))
    import build_multihop_eval as mh

    rng = random.Random(7)
    con = sqlite3.connect(DB)
    alias = mh.load_aliases()
    dpv_titles = mh.dpv_lookup(con)
    cm = json.loads((mh.DATA / "country_virus_mentions.json").read_text(encoding="utf-8"))
    countries = [c["country"] for c in cm["countries"]]
    country_map = mh.preload_country_passages(con, countries)
    host_map = mh.preload_dpv_sections(con, "Host Range and Symptomatology")
    eval_keys = load_eval_keys()
    # Fewer items per country spreads the 800 samples over more country
    # documents, which makes the document-level splits usable.
    mh.host_terms = sft_host_terms
    mh.find_country_passage = strict_find_country_passage
    items = mh.build_country(con, cm, alias, dpv_titles, country_map, host_map,
                             target * 4, rng, per_country=30)
    kept = []
    for it in items:
        ent = it["entities"]
        names = set(alias.get(ent["canonical"], [])) | {ent["canonical"], ent["virus"]}
        if alias_in_text(it["evidence"][0]["text"], names) and \
                ent["host"].lower() in it["evidence"][1]["text"].lower():
            kept.append(it)
    items = kept
    print("multihop items after evidence check:", len(items), flush=True)
    con.close()

    out = []
    for it in items:
        if any((e["source"], e["title"]) in eval_keys for e in it["evidence"]):
            continue
        ent = it["entities"]
        ans = ("%s [1][2]. %s's quarantine documents list this virus [1]; "
               "DPV records %s in its host range [2]."
               % (ent["virus"], ent["country"], ent["host"]))
        questions = [
            "Which virus is listed in %s's quarantine documents and, according to DPV, has %s in its host range?" % (ent["country"], ent["host"]),
            "A virus in %s's quarantine documents is reported by DPV to infect %s. Which virus is it?" % (ent["country"], ent["host"]),
            "Name the virus that appears both in %s's quarantine documents and in the DPV host range of %s." % (ent["country"], ent["host"]),
        ]
        for q in questions:
            out.append({"id": "M-%05d" % (len(out) + 1), "task": "multihop", "lang": "en",
                        "doc_key": it["evidence"][0]["source"] + "|" + it["evidence"][0]["title"],
                        "fragments": it["evidence"], "question": q,
                        "answer": ans, "entities": ent})
            if len(out) >= target:
                break
        if len(out) >= target:
            break
    with out_path.open("w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("multihop written", len(out), flush=True)


def stage_refusal(target: int = 500, force: bool = False) -> None:
    out_path = SFT / "raw_refusal.jsonl"
    if out_path.exists() and not force:
        print("refusal cache exists:", out_path)
        return
    singles = []
    for name in ("raw_single.jsonl", "raw_single2.jsonl"):
        path = SFT / name
        if path.exists():
            singles.extend(json.loads(line) for line in path.read_text(
                encoding="utf-8").splitlines() if line.strip())
    con = sqlite3.connect(DB)
    virus_names = [r[0].lower() for r in
                   con.execute("SELECT DISTINCT title FROM passages WHERE source='DPV'")]
    con.close()
    rng = random.Random(11)
    out = []
    used = set()
    for rec in singles:
        if len(out) >= target:
            break
        q = rec["question"]
        if q in used:
            continue
        # two fragments from documents unrelated to the question and each other
        pair = None
        for _ in range(8):
            f1, f2 = rng.sample(singles, 2)
            if rec["doc_key"] in (f1["doc_key"], f2["doc_key"]):
                continue
            if f1["doc_key"] == f2["doc_key"]:
                continue
            pair = (f1, f2)
            break
        if not pair:
            continue
        f1, f2 = pair
        frs = [f1["fragments"][0], f2["fragments"][0]]
        blob = (frs[0]["text"] + " " + frs[1]["text"]).lower()
        # keep the answer entity out of the evidence, otherwise the fragments
        # would actually contain the answer and "refusal" would be wrong
        names = [v for v in virus_names if v in rec["answer"].lower()]
        if any(v in blob for v in names):
            continue
        ent = rec["answer"].split("[")[0].strip()[:60].lower()
        if ent and ent in blob:
            continue
        used.add(q)
        ans = ("The provided fragments do not answer this question. Fragment [1] "
               "discusses %s, and fragment [2] discusses %s; neither contains the "
               "information needed." % (frs[0]["title"][:60], frs[1]["title"][:60]))
        out.append({"id": "R-%05d" % (len(out) + 1), "task": "refusal", "lang": "en",
                    "doc_key": rec["doc_key"], "fragments": frs,
                    "question": q, "answer": ans, "source_id": rec["id"]})
    with out_path.open("w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("refusal written", len(out), flush=True)


ZH_PROMPT = """Translate each question/answer pair into Simplified Chinese for a plant-virus assistant.
Keep virus names, country names, host scientific names, numbers and [n] citation markers unchanged.
Do not add or remove facts. Return JSON only:
{"items":[{"id":"...","question":"...","answer":"..."}]}

%s
"""


def zh_batch(batch: list, key: str) -> dict:
    text = "\n".join(json.dumps({"id": r["id"], "question": r["question"],
                                 "answer": r["answer"]}, ensure_ascii=False)
                     for r in batch)
    resp = chat_json({"model": "deepseek-chat", "temperature": 0,
                      "messages": [{"role": "user", "content": ZH_PROMPT % text}],
                      "response_format": {"type": "json_object"}}, key)
    data = json.loads(resp["choices"][0]["message"]["content"])
    return {x["id"]: x for x in data.get("items", [])
            if x.get("id") and x.get("question") and x.get("answer")}


def stage_zh(target: int = 700, workers: int = 6, force: bool = False) -> None:
    out_path = SFT / "raw_zh.jsonl"
    if out_path.exists() and not force:
        print("zh cache exists:", out_path)
        return
    singles = []
    for name in ("raw_single.jsonl", "raw_single2.jsonl"):
        path = SFT / name
        if path.exists():
            singles.extend(json.loads(line) for line in path.read_text(
                encoding="utf-8").splitlines() if line.strip())
    pool = []
    for rows, quota in ((singles, 400),
                        ([json.loads(line) for line in (SFT / "raw_multihop.jsonl").read_text(
                            encoding="utf-8").splitlines() if line.strip()], 200),
                        ([json.loads(line) for line in (SFT / "raw_refusal.jsonl").read_text(
                            encoding="utf-8").splitlines() if line.strip()], 100)):
        rng = random.Random(3)
        rng.shuffle(rows)
        pool.extend(rows[:quota])
    pool = pool[:target]
    key = api_key()
    batches = [pool[i:i + 10] for i in range(0, len(pool), 10)]
    zh = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(zh_batch, b, key): b for b in batches}
        for fut in as_completed(futures):
            try:
                zh.update(fut.result())
            except Exception as e:  # noqa: BLE001
                print("zh batch failed:", str(e)[:120], flush=True)
    out = []
    for r in pool:
        z = zh.get(r["id"])
        if not z:
            continue
        out.append({**r, "id": "Z" + r["id"], "lang": "zh",
                    "question": norm(z["question"]), "answer": norm(z["answer"])})
    with out_path.open("w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("zh written", len(out), flush=True)


def to_alpaca(rec: dict) -> dict:
    system = SYSTEM_ZH if rec["lang"] == "zh" else SYSTEM_EN
    frags = "\n\n".join(f"[{i}] " + frag_text(f)
                        for i, f in enumerate(rec["fragments"], 1))
    instruction = "Fragments:\n" + frags + "\n\nQuestion: " + rec["question"]
    return {"system": system, "instruction": instruction, "input": "",
            "output": rec["answer"], "task": rec["task"], "lang": rec["lang"],
            "doc_key": rec["doc_key"]}


def stage_assemble() -> None:
    recs = []
    for name in ("raw_single.jsonl", "raw_single2.jsonl", "raw_multihop.jsonl",
                 "raw_refusal.jsonl", "raw_zh.jsonl"):
        path = SFT / name
        if not path.exists():
            print("missing", path)
            continue
        recs.extend(json.loads(line) for line in path.read_text(
            encoding="utf-8").splitlines() if line.strip())
    seen, uniq, dropped_animal = set(), [], 0
    for r in recs:
        f0 = r["fragments"][0]
        if f0["source"] == "ICTV" and not plant_ictv(f0["title"]):
            dropped_animal += 1
            continue
        if r["task"] == "single" and len(r["fragments"]) == 1:
            # earlier caches used the batch position as citation number
            r = {**r, "answer": re.sub(r"\[\d+\]", "[1]", r["answer"])}
        # Keep the deliberate single/refusal question contrast (same question,
        # different evidence), but drop duplicates within a task.
        k = (r["lang"], r["task"], r["question"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    print("dropped non-plant ICTV records:", dropped_animal, flush=True)

    buckets = {"train": [], "val": [], "test": []}
    for r in uniq:
        h = int(hashlib.md5(r["doc_key"].encode("utf-8")).hexdigest(), 16) % 100
        split = "train" if h < 90 else ("val" if h < 95 else "test")
        buckets[split].append(to_alpaca(r))

    for split, rows in buckets.items():
        path = SFT / (split + ".jsonl")
        with path.open("w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(split, len(rows), "->", path, flush=True)

    info = {}
    for split in ("train", "val", "test"):
        info["plant_virus_sft" if split == "train" else "plant_virus_sft_" + split] = {
            "file_name": split + ".jsonl",
            "formatting": "alpaca",
            "columns": {"prompt": "instruction", "query": "input",
                        "response": "output", "system": "system"},
        }
    (SFT / "dataset_info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")

    eval_keys = load_eval_keys()
    overlap = [r["doc_key"] for r in uniq
               if tuple(r["doc_key"].split("|", 1)) in eval_keys]
    split_docs = defaultdict(set)
    for r in uniq:
        h = int(hashlib.md5(r["doc_key"].encode("utf-8")).hexdigest(), 16) % 100
        split_docs["train" if h < 90 else ("val" if h < 95 else "test")].add(r["doc_key"])
    leaked_splits = len(set.intersection(*split_docs.values())) if all(split_docs.values()) else 0

    stats = {"total": len(uniq),
             "by_task": {t: sum(1 for r in uniq if r["task"] == t)
                         for t in ("single", "multihop", "refusal")},
             "by_lang": {lang: sum(1 for r in uniq if r["lang"] == lang)
                         for lang in ("en", "zh")},
             "by_source": {s: sum(1 for r in uniq if r["fragments"][0]["source"] == s)
                           for s in sorted({r["fragments"][0]["source"] for r in uniq})},
             "splits": {k: len(v) for k, v in buckets.items()},
             "src/web/site": len({r["doc_key"] for r in uniq}),
             "docs_by_split": {k: len(v) for k, v in split_docs.items()},
             "eval_doc_overlap": len(overlap),
             "cross_split_docs": leaked_splits}
    print("eval overlap:", len(overlap), "cross-split docs:", leaked_splits, flush=True)
    (SFT / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=1))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["single", "single2", "multihop",
                                      "refusal", "zh", "assemble"])
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if args.stage == "single":
        stage_single(force=args.force)
    elif args.stage == "single2":
        stage_single2(force=args.force)
    elif args.stage == "multihop":
        stage_multihop(force=args.force)
    elif args.stage == "refusal":
        stage_refusal(force=args.force)
    elif args.stage == "zh":
        stage_zh(force=args.force)
    else:
        stage_assemble()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

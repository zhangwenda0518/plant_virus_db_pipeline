#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补齐宿主 / 媒介 / 传播方式：合并已有层 + PDF 全文规则挖掘 + DeepSeek Search 补洞。

三段互相独立，产物都在 data/relations_supplement/ 下，不直接改线上数据。

  --stage hosts   把 data/site/host_analysis/virus_host_range.tsv 的宿主列表并进卡片口径
  --stage pdf     4,086 篇本地 PDF 全文跑 mine_vector_literature 的句型规则（免费）
  --stage deepseek 对仍缺媒介/传播方式的病毒做 Search+Fetch，逐句回原文校验（付费）
  --stage report  统计当前卡片覆盖率与补充层增量

规则复用 src/tools/plant_insect/mine_vector_literature.py 的词表、句型、否定/掩蔽判据，
保证与现有 vector_literature.json 同一口径；PDF 段只是把语料从摘要换成全文。

用法：
  python -I src/tools/plant_insect/mine_missing_relations.py --stage hosts
  python -I src/tools/plant_insect/mine_missing_relations.py --stage pdf --limit 200
  python -I src/tools/plant_insect/mine_missing_relations.py --stage pdf --all
  python -I src/tools/plant_insect/mine_missing_relations.py --stage deepseek --limit 10 --tag pilot
  python -I src/tools/plant_insect/mine_missing_relations.py --stage report
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent import futures
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE))

import mine_vector_literature as M  # noqa: E402

SUPP = HERE / "data" / "relations_supplement"
MERGED = HERE / "virus_vector_merged.json"
HOST_RANGE = ROOT / "data" / "site" / "host_analysis" / "virus_host_range.tsv"
NAME_MAPPING = ROOT / "data" / "site" / "name_mapping.tsv"
PDF_ROOTS = [
    ROOT / "src/knowledge/literature_tracker" / "pubmed_records" / "scihub_pdfs",
    ROOT / "src/knowledge/literature_tracker" / "pubmed_records" / "scihub_v2",
    ROOT / "src/knowledge/literature_tracker" / "pubmed_records" / "semantic_pdfs",
    ROOT / "src/knowledge/literature_tracker" / "pubmed_records" / "vpn_pdfs",
    ROOT / "src/knowledge/literature_tracker" / "pubmed_records" / "browser_pdfs",
    ROOT / "src/knowledge/literature_tracker" / "pubmed_records" / "multi_pdfs",
]
SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
FETCH_URL = "https://api.deepseek.com/v1/tools/fetch"
FETCH_SKIP = re.compile(r"\.(pdf|zip|jpg|png|xlsx|docx?)($|\?)", re.I)

MODE_RULES = [
    ("persistent_nonpropagative", re.compile(r"non-?\s?propagativ", re.I)),
    ("persistent_propagative",
     re.compile(r"(?<!non)(?<!non-)(?<!non )propagativ|"
                r"multiplies? in the (?:vector|insect)|replicat\w+ in the vector", re.I)),
    ("persistent_circulative", re.compile(r"circulativ\w+.{0,30}persistent|"
                                          r"persistent.{0,30}circulativ", re.I)),
    ("semi_persistent", re.compile(r"semi-?\s?persistent", re.I)),
    ("non_persistent", re.compile(r"\bnon-?\s?persistent", re.I)),
]


# --------------------------------------------------------------------------- #
# 公共
# --------------------------------------------------------------------------- #
def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_merged() -> list[dict]:
    with open(MERGED, encoding="utf-8") as fh:
        doc = json.load(fh)
    viruses = doc.get("viruses") if isinstance(doc, dict) else doc
    return viruses or []


def card_key(entry: dict) -> str:
    return (entry.get("ictv_name") or entry.get("canonical_name") or "").strip().lower()


def load_ref_counts() -> dict[str, int]:
    """物种名（ICTV/NCBI）→ 参考序列条数，用作挖掘优先级。"""
    counts: collections.Counter = collections.Counter()
    ref = ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv"
    if not ref.exists():
        return counts
    with open(ref, encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            for col in ("Species_ICTV", "Species_NCBI"):
                name = (row.get(col) or "").strip()
                if name:
                    counts[name.lower()] += 1
    return counts


def gap_targets(valid_only: bool = True, counts: dict | None = None) -> list[dict]:
    """按卡片口径算缺口：缺媒介或缺传播方式。

    valid_only 只保留能在 Ref.Info 里对上的真实物种名——合并层里约 1,700 条
    是缩写/表行残留（"14 viruses"、"AGCaV"），拿去搜只会浪费配额。
    """
    counts = counts if counts is not None else load_ref_counts()
    out = []
    for e in load_merged():
        key = card_key(e)
        if not key:
            continue
        if valid_only and key not in counts:
            continue
        vec = [v for v in (e.get("vectors") or []) if v]
        modes = [m for m in (e.get("transmission_modes") or []) if m]
        cats = [c for c in (e.get("transmission_categories") or []) if c]
        if vec and (modes or cats):
            continue
        out.append({
            "key": key,
            "canonical": e.get("canonical_name") or "",
            "ictv": e.get("ictv_name") or "",
            "family": e.get("family") or "",
            "has_vector": bool(vec),
            "has_mode": bool(modes or cats),
            "vectors": vec,
            "ref_records": counts.get(key, 0),
        })
    return out


def mode_from_sentence(sentence: str) -> str:
    for label, rx in MODE_RULES:
        if rx.search(sentence):
            return label
    return "unspecified"


def vector_pick(sentence: str) -> tuple[str, str, str]:
    """取句子里第一个媒介词；种级双名才算 supported，泛称（whitefly/aphid）算 candidate。"""
    vms = M.vector_mentions(sentence.lower()) or []
    best = next((v for v in vms
                 if re.match(r"^[A-Z][a-z]{2,}\s+[a-z]{2,}$", v.get("term") or "")), None)
    vm = best or (vms[0] if vms else {})
    term = vm.get("term") or ""
    kind = vm.get("type") or ""
    tier = "supported" if re.match(r"^[A-Z][a-z]{2,}\s+[a-z]{2,}$", term) else "candidate"
    return term, kind, tier


def load_query_names() -> dict[str, list[str]]:
    """ICTV/学名 → 可检索的俗名列表（来自 name_mapping.tsv）。"""
    idx: dict[str, list[str]] = collections.defaultdict(list)
    if not NAME_MAPPING.exists():
        return idx
    with open(NAME_MAPPING, encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            ictv = (row.get("ICTV_Name") or row.get("Lookup_Key") or "").strip()
            common = (row.get("Common_Name") or "").strip()
            abbr = (row.get("Abbreviation") or "").strip()
            if not ictv:
                continue
            for v in (common, abbr):
                if v and v.lower() not in {x.lower() for x in idx[ictv.lower()]}:
                    idx[ictv.lower()].append(v)
    return idx


# --------------------------------------------------------------------------- #
# 1) 宿主合并
# --------------------------------------------------------------------------- #
def stage_hosts(_args) -> int:
    if not HOST_RANGE.exists():
        print("missing", HOST_RANGE)
        return 2
    rows = list(csv.DictReader(open(HOST_RANGE, encoding="utf-8"), delimiter="\t"))
    cards = {card_key(e): e for e in load_merged() if card_key(e)}
    supp, stats = {}, collections.Counter()
    for r in rows:
        sp = (r.get("Species") or "").strip()
        host_list = (r.get("Host_List") or "").strip()
        if not sp or not host_list:
            continue
        hosts = [h.strip() for h in re.split(r"[;|,]", host_list) if h.strip()]
        if not hosts:
            continue
        key = sp.lower()
        cur = cards.get(key)
        have = set(x.strip().lower() for x in ((cur or {}).get("hosts") or []) if x)
        new = [h for h in hosts if h.lower() not in have]
        stats["species_rows"] += 1
        if not new:
            stats["no_gain"] += 1
            continue
        supp[key] = {
            "species": sp,
            "family": (r.get("Family") or "").strip(),
            "hosts": hosts,
            "added": len(new),
            "source": "virus_host_range.tsv",
            "doi": (r.get("Evidence_DOI") or "").strip(),
        }
        stats["with_gain"] += 1
        stats["hosts_added"] += len(new)
        if cur and (cur.get("hosts") or []):
            stats["cards_already_had_some"] += 1
        elif cur:
            stats["cards_were_empty"] += 1
    out = SUPP / "hosts_from_range.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"generated": now(), "stats": dict(stats), "species": supp}, fh,
                  ensure_ascii=False, indent=1)
    print("cards:", len(cards), "| host-range species:", len(rows))
    print("gain:", dict(stats))
    print("->", out)
    return 0


# --------------------------------------------------------------------------- #
# 2) PDF 全文规则挖掘
# --------------------------------------------------------------------------- #
def iter_pdfs() -> list[Path]:
    seen, files = set(), []
    for root in PDF_ROOTS:
        if not root.exists():
            continue
        for p in root.rglob("*.pdf"):
            rp = str(p.resolve()).lower()
            if rp in seen:
                continue
            seen.add(rp)
            files.append(p)
    return sorted(files)


def doi_from_name(p: Path) -> str:
    stem = p.stem
    if stem.startswith("10.") and "_" in stem:
        head, tail = stem.split("_", 1)
        return head + "/" + tail
    return stem if stem.startswith("10.") else ""


def stage_pdf(args) -> int:
    import fitz  # PyMuPDF

    out_path = SUPP / "pdf_edges.jsonl"
    stats_path = SUPP / "pdf_stats.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    species = M.load_species(M.REF_INFO)
    aliases = M.load_alias_index(M.VIRUS_ALIASES, species)
    gap = {g["key"] for g in gap_targets()} if args.only_gap else None

    done = {r.get("pdf") for r in read_jsonl(out_path)
            if r.get("pdf") and not r.get("error")}
    files = [p for p in iter_pdfs() if str(p) not in done]
    if args.limit:
        files = files[:args.limit]
    print("pdf to scan:", len(files), "| already done:", len(done),
          "| only_gap:", bool(gap))

    stats = collections.Counter()
    t0 = time.time()
    for i, p in enumerate(files, 1):
        stats["pdfs"] += 1
        try:
            doc = fitz.open(str(p))
            pages = doc.page_count
            text = "\n".join(doc[i].get_text("text")
                             for i in range(min(pages, args.max_pages)))
            doc.close()
        except Exception as exc:  # noqa: BLE001
            stats["pdf_error"] += 1
            append_jsonl(out_path, {"pdf": str(p), "error": str(exc)[:160]})
            continue
        text = re.sub(r"[ \t]+", " ", text or "").strip()
        if len(text) < args.min_chars:
            stats["pdf_too_short"] += 1
            continue
        text = text[:args.max_chars]
        doi = doi_from_name(p)
        paper = {"title": "", "abstract": text, "doi": doi, "pmid": ""}
        try:
            edges, est = M.mine([paper], species, aliases)
        except Exception as exc:  # noqa: BLE001
            stats["mine_error"] += 1
            append_jsonl(out_path, {"pdf": str(p), "error": str(exc)[:160]})
            continue
        stats["chars"] += len(text)
        stats["edges"] += len(edges)
        if edges:
            stats["pdfs_with_edges"] += 1
        for e in edges:
            if gap is not None:
                vk = (e.get("virus") or "").strip().lower()
                if vk not in gap:
                    stats["skipped_not_gap"] += 1
                    continue
            append_jsonl(out_path, {
                "pdf": str(p),
                "doi": e.get("doi") or doi,
                "pmid": e.get("pmid") or "",
                "virus": e.get("virus"),
                "vector_term": e.get("vector_term"),
                "vector_type": e.get("vector_type"),
                "vector_genus": e.get("vector_genus"),
                "evidence_class": e.get("evidence_class"),
                "evidence_status": e.get("evidence_status"),
                "attribution": e.get("attribution"),
                "sentence": e.get("sentence"),
                "transmission_mode": mode_from_sentence(e.get("sentence") or ""),
                "via": "pdf_fulltext",
                "mined_at": now(),
            })
            stats["kept"] += 1
        if i % 25 == 0 or i == len(files):
            el = time.time() - t0
            rate = i / el if el else 0
            print("[%d/%d] edges=%d kept=%d %.1f pdf/s eta=%.0fs"
                  % (i, len(files), stats["edges"], stats["kept"], rate,
                     (len(files) - i) / rate if rate else 0), flush=True)
            with open(stats_path, "w", encoding="utf-8") as fh:
                json.dump({"generated": now(), "stats": dict(stats),
                           "remaining": len(files) - i}, fh, ensure_ascii=False, indent=1)
    with open(stats_path, "w", encoding="utf-8") as fh:
        json.dump({"generated": now(), "stats": dict(stats), "remaining": 0},
                  fh, ensure_ascii=False, indent=1)
    print("done:", dict(stats))
    return 0


# --------------------------------------------------------------------------- #
# 3) DeepSeek Search 补洞
# --------------------------------------------------------------------------- #
def api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    legacy = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    if legacy.exists():
        m = re.search(r"DEFAULT_KEY\s*=\s*'([^']+)'", legacy.read_text(encoding="utf-8"))
        if m:
            return m.group(1)
    return ""


def post(url: str, payload: dict, key: str, timeout: int = 60, retries: int = 3) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last = ""
    for attempt in range(retries):
        req = urllib.request.Request(
            url, data=data, method="POST",
            headers={"Authorization": "Bearer " + key,
                     "Content-Type": "application/json",
                     "User-Agent": "pvdb-relation-harvest/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:200]
            last = "HTTP %s %s" % (exc.code, body)
            if exc.code in (401, 402):
                raise SystemExit("DeepSeek key/余额问题: " + last)
            if exc.code in (408, 429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            break
        except Exception as exc:  # noqa: BLE001
            last = str(exc)[:200]
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(last or "request failed")


def relation_sentences(text: str, target_gid: int, index: dict,
                       limit: int = 6) -> list[tuple[str, str]]:
    """同句里必须命中**目标物种**（走 virus_mentions 的最长匹配与掩蔽），
    避免 "soilborne wheat mosaic virus" 被当成 "Wheat mosaic virus"。"""
    text = re.sub(r"\s+", " ", text or "")
    out, seen = [], set()
    for sent in M.split_sentences(text):
        s = sent.strip(" .;:•-")
        if not (40 <= len(s) <= 400):
            continue
        low = s.lower()
        if not M.VECTOR_ANY_RX.search(low):
            continue
        if not M.TRANSMIT_RX.search(low):
            continue
        if "?" in s or M.NEGATION_RX.search(low):
            continue
        vecs = M.vector_mentions(low)
        if not vecs:
            continue
        tokens = set(M.TOKEN_RE.findall(low))
        vmentions = M.virus_mentions(low, tokens, index, low)
        if not vmentions:
            continue
        M.apply_masking(vmentions)
        hit = [m for m in vmentions if not m["masked"] and m["gid"] == target_gid
               and m["start"] < len(s) and s[m["start"]].isupper()]
        if not hit:
            continue
        k = low[:80]
        if k in seen:
            continue
        seen.add(k)
        out.append((s, hit[0].get("matched") or hit[0].get("name") or ""))
        if len(out) >= limit:
            break
    return out


def stage_deepseek(args) -> int:
    key = api_key()
    if not key:
        print("DEEPSEEK_API_KEY 未设置，且未在 src/knowledge/symptom_harvest 找到 legacy key")
        return 2
    tag = re.sub(r"[^A-Za-z0-9_.-]", "_", args.tag or "pilot")
    out_path = SUPP / ("ds_%s.jsonl" % tag)
    targets = gap_targets(valid_only=not args.all_targets)
    done = {(r.get("virus_key") or "") for r in read_jsonl(out_path) if r.get("done")}
    targets = [t for t in targets if t["key"] not in done]
    targets.sort(key=lambda t: (0 if t["has_vector"] else 1,
                                -t["ref_records"], t["canonical"]))
    seen_keys, uniq = set(), []
    for t in targets:
        if t["key"] in seen_keys:
            continue
        seen_keys.add(t["key"])
        uniq.append(t)
    targets = uniq
    if args.shard:
        shard, total = args.shard.split("/")
        shard, total = int(shard), int(total)
        targets = [t for i, t in enumerate(targets) if i % total == shard]
    if args.limit:
        targets = targets[:args.limit]
    print("gap targets:", len(targets),
          "| with-vector-only-mode:", sum(1 for t in targets if t["has_vector"]),
          "| workers:", args.workers,
          "| key:", "from env" if os.environ.get("DEEPSEEK_API_KEY") else "legacy")
    species = M.load_species(M.REF_INFO)
    aliases_idx = M.load_alias_index(M.VIRUS_ALIASES, species)
    vindex = M.build_virus_index(species, aliases_idx)
    names_idx = load_query_names()
    lock = threading.Lock()
    stats = collections.Counter()
    progress = {"n": 0}

    def mine_one(t: dict) -> None:
        ictv = t["ictv"] or t["canonical"]
        rows = []
        local = collections.Counter()
        gid = species.resolve(ictv) or species.resolve(t["canonical"])
        if gid is None:
            rows.append({"virus_key": t["key"], "virus": ictv, "error": "no gid",
                         "done": True, "harvested_at": now()})
            with lock:
                for r in rows:
                    append_jsonl(out_path, r)
                stats["skipped_no_gid"] += 1
            return
        aliases = names_idx.get(ictv.lower(), [])[:2]
        query = ('%s %s vector transmission' % (
            ('"%s"' % ictv) if ictv else "", " ".join(aliases[:1]))).strip()
        try:
            res = post(SEARCH_URL, {"query": query, "max_results": 8}, key)
        except Exception as exc:  # noqa: BLE001
            rows.append({"virus_key": t["key"], "virus": ictv, "query": query,
                         "error": str(exc)[:200], "done": True,
                         "harvested_at": now()})
            with lock:
                for r in rows:
                    append_jsonl(out_path, r)
                stats["search_error"] += 1
            return
        results = res.get("results") or []
        local["searches"] += 1
        found = 0
        for r in results:
            body = " ".join(x for x in (r.get("snippet"), r.get("summary")) if x)
            for s, matched in relation_sentences(body, gid, vindex, limit=3):
                vterm, vtype, vtier = vector_pick(s)
                rows.append({
                    "virus_key": t["key"], "virus": ictv, "query": query,
                    "matched_name": matched, "vector_term": vterm,
                    "vector_type": vtype, "tier": vtier, "sentence": s,
                    "transmission_mode": mode_from_sentence(s),
                    "url": r.get("url") or "", "site": r.get("site_name") or "",
                    "title": (r.get("title") or "")[:160],
                    "via": "search_snippet", "verified": False,
                    "done": False, "harvested_at": now(),
                })
                found += 1
        cand = [r for r in results if (r.get("url") or "")
                and not FETCH_SKIP.search(r["url"])]
        cand.sort(key=lambda r: -float(r.get("rerank_score") or 0))
        for r in cand[:args.fetches]:
            url = r["url"]
            try:
                page = post(FETCH_URL, {"url": url}, key)
            except Exception:  # noqa: BLE001
                local["fetch_error"] += 1
                continue
            body = page.get("content") or page.get("text") or page.get("markdown") or ""
            if isinstance(body, dict):
                body = body.get("content") or ""
            body = re.sub(r"\s+", " ", str(body))
            local["fetches"] += 1
            for s, matched in relation_sentences(body, gid, vindex, limit=6):
                vterm, vtype, vtier = vector_pick(s)
                rows.append({
                    "virus_key": t["key"], "virus": ictv, "query": query,
                    "matched_name": matched, "vector_term": vterm,
                    "vector_type": vtype, "tier": vtier, "sentence": s,
                    "transmission_mode": mode_from_sentence(s),
                    "url": url, "site": r.get("site_name") or "",
                    "title": (r.get("title") or "")[:160],
                    "via": "page_fetch", "verified": s in body,
                    "done": False, "harvested_at": now(),
                })
                found += 1
        rows.append({"virus_key": t["key"], "virus": ictv, "query": query,
                     "done": True, "n_hits": found, "harvested_at": now()})
        with lock:
            for row in rows:
                append_jsonl(out_path, row)
            stats.update(local)
            stats["viruses"] += 1
            stats["hits"] += found
            if found:
                stats["viruses_with_hits"] += 1
            progress["n"] += 1
            print("[%d/%d] %s -> %d" % (progress["n"], len(targets), ictv[:48], found),
                  flush=True)
        time.sleep(args.sleep)

    if args.workers > 1:
        with futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            list(pool.map(mine_one, targets))
    else:
        for t in targets:
            mine_one(t)
    print("done:", dict(stats), "->", out_path)
    return 0


# --------------------------------------------------------------------------- #
# 4) 汇总成可并入 build_vector_db 的补充卡
# --------------------------------------------------------------------------- #
MODE_TO_SITE = {
    "non_persistent": "Non-Persistent Transmission",
    "semi_persistent": "Semi-Persistent Transmission",
    "persistent_circulative": "Persistent, circulative",
    "persistent_nonpropagative": "Circulative, Persistent Non-Propagative Transmission",
    "persistent_propagative": "Circulative, Persistent-Propagative Transmission",
}
BINOMIAL = re.compile(r"^[A-Z][a-z]{2,}\s+[a-z]{2,}$")


def load_alias_to_ictv() -> dict[str, str]:
    """别名/NCBI 名 → ICTV 名。合并层卡片按 ICTV 名建键，不折这一步会有 2/3 对不上。"""
    out: dict[str, str] = {}
    nm = ROOT / "data" / "site" / "name_mapping.tsv"
    if nm.exists():
        with open(nm, encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("ICTV_Name") or "").strip().lower()
                if not ictv:
                    continue
                for col in ("Lookup_Key", "Common_Name", "Abbreviation"):
                    key = (row.get(col) or "").strip().lower()
                    if key:
                        out.setdefault(key, ictv)
    cw = ROOT / "data" / "site" / "species_crosswalk.tsv"
    if cw.exists():
        with open(cw, encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("ictv_name") or "").strip().lower()
                if not ictv:
                    continue
                out.setdefault(ictv, ictv)
                for name in re.split(r"[;|,]", row.get("ncbi_names") or ""):
                    name = name.strip().lower()
                    if name:
                        out.setdefault(name, ictv)
    ref = ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv"
    if ref.exists():
        with open(ref, encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("Species_ICTV") or "").strip().lower()
                if not ictv:
                    continue
                out.setdefault(ictv, ictv)
                ncbi = (row.get("Species_NCBI") or "").strip().lower()
                if ncbi:
                    out.setdefault(ncbi, ictv)
    return out


def fold_aliases(supp: dict[str, dict]) -> dict[str, dict]:
    amap = load_alias_to_ictv()
    for key in list(supp):
        canon = amap.get(key)
        if not canon or canon == key:
            continue
        tgt = supp.setdefault(canon, {"species": canon, "vectors": [], "modes": [],
                                      "hosts": [], "evidence": []})
        for field in ("vectors", "modes", "hosts", "evidence"):
            tgt[field].extend(supp[key][field])
    return supp


def stage_merge(_args) -> int:
    supp: dict[str, dict] = {}

    def slot(key: str, name: str) -> dict:
        return supp.setdefault(key, {"species": name, "vectors": [], "modes": [],
                                     "hosts": [], "evidence": []})

    # 宿主：来自 range 表（已核过 4,755 种）
    hp = SUPP / "hosts_from_range.json"
    n_host = 0
    if hp.exists():
        doc = json.load(open(hp, encoding="utf-8"))
        for key, row in (doc.get("species") or {}).items():
            s = slot(key, row.get("species") or key)
            s["hosts"].extend(row.get("hosts") or [])
            n_host += 1

    # 媒介/传播方式：PDF 全文 + DeepSeek，只收种级媒介与可判定的方式
    n_edge = 0
    for path in [SUPP / "pdf_edges.jsonl"] + sorted(SUPP.glob("ds_*.jsonl")):
        for row in read_jsonl(path):
            sent = row.get("sentence")
            if not sent:
                continue
            key = ((row.get("virus") or "").strip().lower())
            if not key:
                continue
            tier = row.get("tier") or ("supported" if row.get("evidence_status") == "supported"
                                       else "candidate")
            s = slot(key, row.get("virus") or key)
            term = (row.get("vector_term") or "").strip()
            if term and BINOMIAL.match(term):
                s["vectors"].append(term)
            mode = MODE_TO_SITE.get(row.get("transmission_mode") or "")
            if mode:
                s["modes"].append(mode)
            s["evidence"].append({
                "sentence": sent[:400], "tier": tier,
                "vector_term": term,
                "mode": row.get("transmission_mode") or "unspecified",
                "doi": row.get("doi") or "", "url": row.get("url") or "",
                "via": row.get("via") or "", "verified": bool(row.get("verified")),
            })
            n_edge += 1

    fold_aliases(supp)
    for row in supp.values():
        row["vectors"] = sorted({v for v in row["vectors"] if v})
        row["hosts"] = sorted({h for h in row["hosts"] if h})
        row["modes"] = sorted({m for m in row["modes"] if m})
        row["evidence"] = row["evidence"][:30]

    out = SUPP / "cards_supplement.json"
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"generated": now(),
                   "stats": {"species": len(supp), "host_species": n_host,
                             "evidence_rows": n_edge,
                             "with_vectors": sum(1 for r in supp.values() if r["vectors"]),
                             "with_modes": sum(1 for r in supp.values() if r["modes"])},
                   "species": supp}, fh, ensure_ascii=False, indent=1)
    print("species in supplement:", len(supp),
          "| vectors:", sum(1 for r in supp.values() if r["vectors"]),
          "| modes:", sum(1 for r in supp.values() if r["modes"]),
          "| hosts:", sum(1 for r in supp.values() if r["hosts"]))
    print("->", out)
    return 0


# --------------------------------------------------------------------------- #
# 5) 报告
# --------------------------------------------------------------------------- #
def stage_apply(_args) -> int:
    """把补充卡直接并进现有 merged（不重建，避免丢卡），写前自动备份。"""
    sp = SUPP / "cards_supplement.json"
    if not sp.exists():
        print("run --stage merge first")
        return 2
    supp = json.load(open(sp, encoding="utf-8")).get("species") or {}
    doc = json.load(open(MERGED, encoding="utf-8"))
    viruses = doc["viruses"] if isinstance(doc, dict) else doc
    bak = SUPP / "backup" / ("virus_vector_merged.%s.json" % datetime.now().strftime("%Y%m%d_%H%M%S"))
    bak.parent.mkdir(parents=True, exist_ok=True)
    with open(bak, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    gained = collections.Counter()
    for card in viruses:
        key = (card.get("ictv_name") or card.get("canonical_name") or "").strip().lower()
        row = supp.get(key)
        if not row:
            continue
        for field, src in (("vectors", "vectors"), ("hosts", "hosts"),
                           ("transmission_modes", "modes")):
            before = len(card.get(field) or [])
            vals = list(card.get(field) or []) + list(row.get(src) or [])
            seen, out = set(), []
            for v in vals:
                k = str(v).strip().lower()
                if k and k not in seen:
                    seen.add(k)
                    out.append(str(v).strip())
            card[field] = out
            if len(out) > before:
                gained[field] += 1
        if row.get("evidence"):
            card["mined_evidence"] = row["evidence"][:20]
        card["sources"] = sorted(set(card.get("sources") or []) | {"MINED"})
    if isinstance(doc, dict) and isinstance(doc.get("stats"), dict):
        doc["stats"]["cards_with_vectors"] = sum(1 for c in viruses if c.get("vectors"))
        doc["stats"]["cards_with_hosts"] = sum(1 for c in viruses if c.get("hosts"))
        doc["stats"]["cards_with_modes"] = sum(
            1 for c in viruses if c.get("transmission_modes") or c.get("transmission_categories"))
        doc["stats"]["supplement_applied"] = datetime.now().isoformat(timespec="seconds")
    tmp = MERGED.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    os.replace(tmp, MERGED)
    print("cards gained:", dict(gained), "| backup:", bak)
    return 0


def stage_report(_args) -> int:
    cards = load_merged()
    print("cards:", len(cards))
    print("with vector:", sum(1 for e in cards if e.get("vectors")))
    print("with host:", sum(1 for e in cards if e.get("hosts")))
    print("with mode:", sum(1 for e in cards if e.get("transmission_modes")
                            or e.get("transmission_categories")))
    hosts = SUPP / "hosts_from_range.json"
    if hosts.exists():
        d = json.load(open(hosts, encoding="utf-8"))
        print("hosts supplement:", d.get("stats"))
    pdf = read_jsonl(SUPP / "pdf_edges.jsonl")
    if pdf:
        real = [r for r in pdf if r.get("sentence")]
        print("pdf edges:", len(pdf), "| with sentence:", len(real))
        print("  viruses:", len({(r.get('virus') or '').lower() for r in real}))
        print("  transmission_stated:",
              sum(1 for r in real if r.get("evidence_class") == "transmission_stated"))
        print("  with mode:",
              sum(1 for r in real if r.get("transmission_mode") not in (None, "unspecified")))
    for p in sorted(SUPP.glob("ds_*.jsonl")):
        rows = [r for r in read_jsonl(p) if r.get("sentence")]
        print("deepseek %s: %d sentences / %d viruses" % (
            p.name, len(rows), len({r.get("virus_key") for r in rows})))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True,
                    choices=["hosts", "pdf", "deepseek", "merge", "apply", "report"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only-gap", action="store_true",
                    help="只保留当前缺媒介/传播方式的病毒")
    ap.add_argument("--all-targets", action="store_true",
                    help="不过滤非物种残留名（默认只挖真实物种）")
    ap.add_argument("--min-chars", type=int, default=800)
    ap.add_argument("--max-chars", type=int, default=100000)
    ap.add_argument("--max-pages", type=int, default=40)
    ap.add_argument("--tag", default="pilot")
    ap.add_argument("--fetches", type=int, default=2)
    ap.add_argument("--sleep", type=float, default=0.4)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--shard", default="", help="i/n 分片，例如 0/4")
    args = ap.parse_args(argv)
    return {"hosts": stage_hosts, "pdf": stage_pdf, "deepseek": stage_deepseek,
            "merge": stage_merge, "apply": stage_apply,
            "report": stage_report}[args.stage](args)


if __name__ == "__main__":
    sys.exit(main())

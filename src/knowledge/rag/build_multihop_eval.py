# -*- coding: utf-8 -*-
"""Build a multi-hop evaluation set from linked KB entities.

Chain types
-----------
country_dpv   virus listed in a country's quarantine document AND present in DPV
              with a distinctive host -> bridge question (country + host -> virus)
compound_dpv  compound active against a virus + DPV genome type -> two-fact question
resistance_dpv resistance claim host + DPV host range -> two-fact question

Every item stores the exact evidence passages (rowid/source/title/section) so
retrieval can be scored with "all hops retrieved" instead of "any anchor hit".

Outputs
-------
eval/multihop_v1.jsonl
eval/multihop_manifest.json

Usage:
    python src/knowledge/rag/build_multihop_eval.py [--country 50] [--compound 20] [--resistance 10]
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
DATA = ROOT / "data" / "site"
OUT = ROOT / "src/knowledge/rag" / "eval"
DB = Path("D:/acdrun/kb_sag2.sqlite")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def load_aliases() -> dict:
    alias = defaultdict(set)
    path = DATA / "name_mapping.tsv"
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) < 3:
            continue
        canon, common = cols[1].strip(), cols[2].strip()
        abbr = cols[3].strip() if len(cols) > 3 else ""
        if not canon:
            continue
        alias[canon].add(canon)
        if common:
            alias[canon].add(common)
        if abbr:
            alias[canon].add(abbr)
    return alias


def dpv_lookup(con) -> dict:
    """alias (lower) -> DPV title, plus set of DPV titles."""
    titles = {r[0].lower(): r[0] for r in
              con.execute("SELECT DISTINCT title FROM passages WHERE source='DPV'")}
    return titles


def preload_country_passages(con, countries: list) -> dict:
    """country -> list of CountryRegs passages, loaded once instead of per alias."""
    out = defaultdict(list)
    rows = con.execute(
        "SELECT rowid, source, title, section, text FROM passages "
        "WHERE source='CountryRegs'").fetchall()
    for r in rows:
        title = r[2] or ""
        for c in countries:
            if title == c or title.startswith(c + " "):
                out[c].append({"rowid": r[0], "source": r[1], "title": r[2],
                               "section": r[3], "text": r[4]})
                break
    return out


def find_country_passage(passages: list, aliases: list):
    best = None
    for p in passages:
        low = p["text"].lower()
        if len(p["text"]) < 200:
            continue
        if any(a.lower() in low for a in aliases if len(a) >= 5):
            if best is None or len(p["text"]) > len(best["text"]):
                best = p
    return best


def preload_dpv_sections(con, section: str) -> dict:
    """DPV title -> longest passage in the requested section."""
    out = {}
    rows = con.execute(
        "SELECT rowid, source, title, section, text FROM passages "
        "WHERE source='DPV' AND section=?", (section,)).fetchall()
    for r in rows:
        if len(r[4]) < 120:
            continue
        cur = out.get(r[2])
        if cur is None or len(r[4]) > len(cur["text"]):
            out[r[2]] = {"rowid": r[0], "source": r[1], "title": r[2],
                         "section": r[3], "text": r[4]}
    return out


def dpv_host_passage(host_map: dict, dpv_title: str):
    return host_map.get(dpv_title)


def dpv_section(con, dpv_title: str, section_kw: str, min_len=120):
    rows = con.execute(
        "SELECT rowid, source, title, section, text FROM passages "
        "WHERE source='DPV' AND title=? AND section LIKE ? ORDER BY length(text) DESC",
        (dpv_title, "%" + section_kw + "%")).fetchall()
    for r in rows:
        if len(r[4]) >= min_len:
            return {"rowid": r[0], "source": r[1], "title": r[2],
                    "section": r[3], "text": r[4]}
    return None


HOST_RE = re.compile(r"\*?([A-Z][a-z]{2,}\s+[a-z]{2,})\*?")
HOST_STOP = {"Plant Species", "Host Range", "The Virus", "This Virus", "Diagnostic Species"}


def host_terms(text: str) -> list:
    out = []
    for m in HOST_RE.finditer(text):
        t = m.group(1).strip()
        if t in HOST_STOP or "virus" in t.lower():
            continue
        if t not in out:
            out.append(t)
    return out


def build_country(con, cm, alias, dpv_titles, country_map, host_map, target: int, rng, per_country: int = 2) -> list:
    by_country = defaultdict(list)
    for c in cm["countries"]:
        country = c["country"]
        cands = []
        for v in c["viruses"]:
            canon = v["virus"]
            names = alias.get(canon) or {canon}
            dpv_title = next((dpv_titles[n.lower()] for n in names if n.lower() in dpv_titles), None)
            if not dpv_title:
                continue
            cp = find_country_passage(country_map.get(country, []), list(names) + [canon])
            if not cp:
                continue
            hp = host_map.get(dpv_title)
            if not hp:
                continue
            cands.append({"canon": canon, "dpv": dpv_title, "cp": cp, "hp": hp,
                          "hosts": host_terms(hp["text"])})
        if cands:
            by_country[country] = cands

    items = []
    countries = list(by_country)
    rng.shuffle(countries)
    for country in countries:
        cands = by_country[country]
        rng.shuffle(cands)
        picked = 0
        for cand in cands:
            if picked >= per_country:
                break
            host = None
            for h in cand["hosts"]:
                if len(h) < 6:
                    continue
                # the host must single out this virus inside the country's list
                n = sum(1 for other in cands
                        if h.lower() in other["hp"]["text"].lower())
                if n == 1:
                    host = h
                    break
            if not host:
                continue
            q = rng.choice([
                "Which virus is listed in %s's quarantine documents and, according to DPV, has %s in its host range?" % (country, host),
                "A virus in %s's quarantine documents is reported by DPV to infect %s. Which virus is it?" % (country, host),
                "Name the virus that appears both in %s's quarantine documents and in the DPV host range of %s." % (country, host),
            ])
            items.append({
                "id": None,
                "type": "country_dpv",
                "question": q,
                "answer": cand["dpv"],
                "entities": {"country": country, "virus": cand["dpv"],
                             "canonical": cand["canon"], "host": host},
                "hops": 2,
                "evidence": [cand["cp"], cand["hp"]],
            })
            picked += 1
            if len(items) >= target:
                return items
    return items


def build_compound(con, alias, dpv_titles, genome_map, target: int, rng) -> list:
    acts = json.loads((DATA / "compound_activity.json").read_text(encoding="utf-8"))["activities"]
    rng.shuffle(acts)
    items, seen = [], set()
    for a in acts:
        virus = a.get("virus") or ""
        compound = a.get("compound_name") or ""
        if not virus or not compound:
            continue
        names = alias.get(virus) or {virus}
        dpv = next((dpv_titles[n.lower()] for n in names if n.lower() in dpv_titles), None)
        if not dpv:
            continue
        gp = genome_map.get(dpv)
        if not gp:
            continue
        # compound page in Antivirals, title "<name> (antiviral compound)"
        rows = con.execute(
            "SELECT rowid, source, title, section, text FROM passages "
            "WHERE source='Antivirals' AND lower(title)=? LIMIT 1",
            ((compound + " (antiviral compound)").lower(),)).fetchall()
        if not rows:
            continue
        r = rows[0]
        if len(r[4]) < 100:
            continue
        key = (compound.lower(), dpv)
        if key in seen:
            continue
        seen.add(key)
        genome = genome_sentence(gp["text"])
        if not genome:
            continue
        val = a.get("value")
        unit = a.get("unit") or ""
        endpoint = a.get("endpoint") or "activity"
        q = rng.choice([
            "Which compound is reported active against %s, and what genome type does DPV assign to the virus?" % dpv,
            "DPV classifies the genome of %s in a specific way; which compound has reported activity against the same virus?" % dpv,
        ])
        items.append({
            "id": None,
            "type": "compound_dpv",
            "question": q,
            "answer": "%s (%s%s %s); DPV genome: %s" % (
                compound, "" if val is None else ("%g" % val), unit, endpoint, genome),
            "entities": {"virus": dpv, "compound": compound},
            "hops": 2,
            "evidence": [
                {"rowid": r[0], "source": r[1], "title": r[2], "section": r[3], "text": r[4]},
                gp,
            ],
        })
        if len(items) >= target:
            break
    return items


def genome_sentence(text: str) -> str:
    clean = text.strip()
    # drop the markdown heading line ("### Genome Properties") so it does not
    # get glued to the first sentence
    clean = re.sub(r"^#+\s*[^\n]*\n+", "", clean)
    clean = re.sub(r"^#+\s*", "", clean)
    for sent in re.split(r"(?<=[.!?])\s+", clean):
        s = sent.strip()
        if 30 <= len(s) <= 260 and re.search(
                r"genome|ssRNA|dsRNA|ssDNA|dsDNA|positive-sense|negative-sense|ambisense", s, re.I):
            return s
    return ""


def build_resistance(con, alias, dpv_titles, host_map, target: int, rng) -> list:
    claims = json.loads((DATA / "resistance_literature.json").read_text(encoding="utf-8"))["claims"]
    rng.shuffle(claims)
    items = []
    papers_cache = {}
    for c in claims:
        virus, host_lat, host_common = c.get("virus"), c.get("host_latin"), c.get("host_common")
        sent = c.get("sentence") or ""
        if not virus or not host_lat or not sent:
            continue
        names = alias.get(virus) or {virus}
        dpv = next((dpv_titles[n.lower()] for n in names if n.lower() in dpv_titles), None)
        if not dpv:
            continue
        hp = host_map.get(dpv)
        if not hp:
            continue
        if virus not in papers_cache:
            papers_cache[virus] = con.execute(
                "SELECT rowid, source, title, section, text FROM passages "
                "WHERE source='Papers' AND lower(title) LIKE ? LIMIT 20",
                ("%" + virus.lower() + "%",)).fetchall()
        rows = [r for r in papers_cache[virus]
                if norm(sent) in norm(r[4]) and virus.lower() in r[4].lower()
                and (host_lat.lower() in r[4].lower()
                     or (host_common and host_common.lower() in r[4].lower()))]
        if len(rows) != 1:
            continue
        r = rows[0]
        if len(r[4]) < 200:
            continue
        q = rng.choice([
            "Which host has a documented resistance claim against %s, and what host range does DPV report for the virus?" % dpv,
            "A resistance claim against %s names one host; according to DPV, what is the virus's host range?" % dpv,
        ])
        items.append({
            "id": None,
            "type": "resistance_dpv",
            "question": q,
            "answer": "%s (%s); DPV host range: %s" % (
                host_common or host_lat, host_lat, host_summary(hp["text"])),
            "entities": {"virus": dpv, "host": host_lat, "host_common": host_common},
            "hops": 2,
            "evidence": [
                {"rowid": r[0], "source": r[1], "title": r[2], "section": r[3], "text": r[4]},
                hp,
            ],
        })
        if len(items) >= target:
            break
    return items


def host_summary(text: str) -> str:
    clean = text.strip()
    clean = re.sub(r"^#+\s*[^\n]*\n+", "", clean)
    clean = re.sub(r"^#+\s*", "", clean)
    # drop markdown links / anchors that bleed into the first words
    clean = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", clean)
    clean = re.sub(r"\]\([^)]*\)", "", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    sentences = re.split(r"(?<=[.!?])\s+", clean)
    for s in sentences:
        if re.search(r"host range|known hosts?|species in .*famil", s, re.I) and len(s) >= 40:
            return s[:260]
    for s in sentences:
        if re.search(r"\b[A-Z][a-z]{2,}\s+[a-z]{2,}\b", s) and len(s) >= 40:
            return s[:260]
    return clean[:220]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--country", type=int, default=50)
    ap.add_argument("--compound", type=int, default=20)
    ap.add_argument("--resistance", type=int, default=10)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    rng = random.Random(args.seed)
    con = sqlite3.connect(DB)
    alias = load_aliases()
    dpv_titles = dpv_lookup(con)
    cm = json.loads((DATA / "country_virus_mentions.json").read_text(encoding="utf-8"))
    countries = [c["country"] for c in cm["countries"]]
    country_map = preload_country_passages(con, countries)
    host_map = preload_dpv_sections(con, "Host Range and Symptomatology")
    genome_map = preload_dpv_sections(con, "Genome Properties")

    items = []
    items += build_country(con, cm, alias, dpv_titles, country_map, host_map, args.country, rng)
    items += build_compound(con, alias, dpv_titles, genome_map, args.compound, rng)
    items += build_resistance(con, alias, dpv_titles, host_map, args.resistance, rng)

    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {}
    with (OUT / "multihop_v1.jsonl").open("w", encoding="utf-8") as f:
        for i, it in enumerate(items, 1):
            it["id"] = "MH-%03d" % i
            for ev in it["evidence"]:
                ev["text"] = re.sub(r"\s+", " ", ev["text"])[:2400]
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
            manifest[it["id"]] = {"type": it["type"], "entities": it["entities"],
                                  "evidence": [{"rowid": e["rowid"], "source": e["source"],
                                                "title": e["title"], "section": e["section"]}
                                               for e in it["evidence"]]}
    (OUT / "multihop_manifest.json").write_text(
        json.dumps({"n": len(items), "items": manifest}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    from collections import Counter
    print("items", len(items), Counter(i["type"] for i in items))
    print("written", OUT / "multihop_v1.jsonl")
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

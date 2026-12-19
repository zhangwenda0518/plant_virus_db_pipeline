# -*- coding: utf-8 -*-
"""Round 3 (spot): third-pass retrieval for countries in country_files_gaps.json.

Uses two query shapes that differ from rounds 1 and 2:
  1. "<country>" national plant protection organization quarantine list filetype:pdf
  2. "<country>" phytosanitary legislation "regulated pests" OR "quarantine organisms"
Small territories/islands get a third query:
  3. import requirements plants "<country>"

Per country the merged, de-duplicated candidates are ranked with
deepseek_country_files.score(); the top 3 are fetched with tools/fetch and
verified (TERMS + country_hit), then verified candidates are judged with
deepseek-chat via judge_country_files.judge().

Outputs
-------
data/site/country_files_round3_spot.json          candidates + judgments
data/site/country_files_promoted_round3_spot.json accepted documents

Incremental: both files are rewritten after every country (atomic replace),
so an interrupted run can resume without repeating finished countries.

Usage:
    python -I src/knowledge/quarantine_registry/deepseek_country_files_round3_spot.py \
        [--limit N] [--sleep 0.35] [--budget-min 18]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/quarantine_registry"))

from deepseek_country_files import (  # noqa: E402
    TERMS, api_key, country_hit, fetch_text, score, search,
)
from judge_country_files import judge  # noqa: E402

GAPS = ROOT / "data" / "site" / "country_files_gaps.json"
OUT = ROOT / "data" / "site" / "country_files_round3_spot.json"
PROMOTED = ROOT / "data" / "site" / "country_files_promoted_round3_spot.json"

PRIMARY_TLDS = (".gov", ".gob", ".go.", ".govt", ".gc.ca", ".europa.eu", ".gov.uk")

# Common search names for long official names (output keeps the official name).
SEARCH_NAME = {
    "Korea, Democratic People's Republic of": "North Korea",
    "Venezuela (Bolivarian Republic of)": "Venezuela",
    "Taiwan, China": "Taiwan",
    "Hong Kong, China": "Hong Kong",
    "Côte d'Ivoire": "Cote d'Ivoire",
    "Syrian Arab Republic": "Syria",
    "Brunei Darussalam": "Brunei",
    "libya": "Libya",
    "Reunion": "Réunion",
    "Virgin Islands (British)": "British Virgin Islands",
    "Wallis and Futuna Islands": "Wallis and Futuna",
    "United States Minor Outlying Islands": "United States Minor Outlying Islands",
}

# Small territories / islands: add the import-requirements query.
SMALL_TERRITORIES = {
    "American Samoa", "Andorra", "Anguilla", "Aruba", "Cayman Islands",
    "Falkland Islands", "Faroe Islands", "French Guiana", "Greenland",
    "Guernsey", "Kiribati", "Liechtenstein", "Maldives", "Monaco",
    "Montserrat", "Nauru", "Pitcairn", "Reunion", "Saint Helena",
    "Saint Pierre and Miquelon", "Tokelau", "Turks and Caicos Islands",
    "United States Minor Outlying Islands", "Virgin Islands (British)",
    "Wallis and Futuna Islands",
}


def queries_for(country: str) -> list[str]:
    name = SEARCH_NAME.get(country, country)
    qs = [
        '"%s" national plant protection organization quarantine list filetype:pdf' % name,
        '"%s" phytosanitary legislation "regulated pests" OR "quarantine organisms"' % name,
    ]
    if country in SMALL_TERRITORIES:
        qs.append('import requirements plants "%s"' % name)
    return qs


def write_json(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def build_promoted(countries: list[dict]) -> dict:
    docs = []
    for c in countries:
        for x in c.get("candidates", []):
            j = x.get("judgment") or {}
            if j.get("verdict") in ("full_list", "partial") and j.get("country_match"):
                url = x.get("url", "")
                low = url.lower()
                docs.append({
                    "country": c.get("country", ""),
                    "region": c.get("region", ""),
                    "title": x.get("title", ""),
                    "url": url,
                    "provider": x.get("site") or (url.split("/")[2] if "://" in url else ""),
                    "source_kind": "government" if any(t in low for t in PRIMARY_TLDS) else "other",
                    "tier": "primary" if any(t in low for t in PRIMARY_TLDS) else "secondary",
                    "verdict": j.get("verdict"),
                    "evidence": j.get("evidence", ""),
                    "judged_at": j.get("judged_at"),
                })
    return {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": ("Round-3 spot-retrieval accepted documents (deepseek-chat verdict "
                 "full_list/partial with country_match). Verify before citing."),
        "n_documents": len(docs),
        "n_countries": len({d["country"] for d in docs}),
        "documents": docs,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.35)
    ap.add_argument("--budget-min", type=float, default=18.0)
    args = ap.parse_args()
    key = api_key()

    gaps = json.loads(GAPS.read_text(encoding="utf-8"))["gaps"]
    if args.limit:
        gaps = gaps[: args.limit]
    print("targets:", len(gaps), flush=True)

    done: dict[str, dict] = {}
    if OUT.exists():
        try:
            prev = json.loads(OUT.read_text(encoding="utf-8"))
            done = {x["country"]: x for x in prev.get("countries", [])}
            print("resume:", len(done), flush=True)
        except Exception as exc:
            print("resume ignored:", exc, flush=True)
            done = {}

    out = list(done.values())
    deadline = time.monotonic() + args.budget_min * 60.0

    # Backfill: a previous run may have verified candidates but stopped before judging.
    for entry in out:
        for cand in entry.get("candidates", [])[:3]:
            if not cand.get("verified") or cand.get("judgment"):
                continue
            if time.monotonic() >= deadline:
                break
            try:
                cand["judgment"] = judge(entry["country"], cand, key)
            except Exception as exc:
                cand["judgment"] = {
                    "verdict": "error", "reason": str(exc)[:120],
                    "judged_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            time.sleep(random.uniform(0.3, 0.5))

    def save() -> None:
        write_json(OUT, {
            "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source": "DeepSeek tools/search + tools/fetch + deepseek-chat judge",
            "note": ("Round-3 spot retrieval: two query shapes not used in rounds 1/2. "
                     "Scores are heuristics; verify before citing."),
            "n": len(out),
            "countries": out,
        })
        write_json(PROMOTED, build_promoted(out))

    try:
        for i, g in enumerate(gaps):
            country = g["country"]
            if country in done:
                continue
            if time.monotonic() >= deadline:
                print("budget reached before %s" % country.encode("ascii", "replace").decode(), flush=True)
                break

            queries = queries_for(country)
            seen: dict[str, dict] = {}
            for q in queries:
                try:
                    results = search(q, key, max_results=8)
                except Exception as exc:
                    print("search fail", country.encode("ascii", "replace").decode(), repr(exc)[:90], flush=True)
                    results = []
                for r in results:
                    url = (r.get("url") or "").strip()
                    if not url.startswith("http"):
                        continue
                    if url in seen:
                        continue
                    seen[url] = {
                        "title": (r.get("title") or "").strip(),
                        "url": url,
                        "site": r.get("site_name") or "",
                        "date": r.get("date"),
                        "score": score(r),
                        "snippet": (r.get("snippet") or "")[:300],
                        "query": q,
                    }
                time.sleep(random.uniform(0.3, 0.5))

            cands = sorted(seen.values(), key=lambda x: -x["score"])
            for cand in cands[:3]:
                try:
                    text = fetch_text(cand["url"], key)
                    covered = bool(TERMS.search(text)) and country_hit(text, country)
                    cand["verified"] = covered
                    cand["content_chars"] = len(text)
                    if covered:
                        m = TERMS.search(text)
                        start = max(0, m.start() - 120)
                        cand["excerpt"] = " ".join(text[start:start + 360].split())
                except Exception as exc:
                    cand["verified"] = False
                    cand["fetch_error"] = str(exc)[:120]
                    time.sleep(random.uniform(0.3, 0.5))
                    continue
                time.sleep(random.uniform(0.3, 0.5))
                if cand["verified"] and time.monotonic() < deadline:
                    try:
                        cand["judgment"] = judge(country, cand, key)
                    except Exception as exc:
                        cand["judgment"] = {
                            "verdict": "error", "reason": str(exc)[:120],
                            "judged_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        }
                    time.sleep(random.uniform(0.3, 0.5))

            entry = {
                "country": country,
                "region": g.get("region") or "",
                "qpd_url": g.get("qpd_url") or "",
                "queries": queries,
                "n_candidates": len(cands),
                "candidates": cands[:8],
            }
            out.append(entry)
            done[country] = entry
            save()
            verdicts = [x.get("judgment", {}).get("verdict") for x in cands[:3] if x.get("judgment")]
            print("%3d/%d %s -> %d cands, verified %d, verdicts %s" % (
                i + 1, len(gaps), country.encode("ascii", "replace").decode(),
                len(cands), sum(1 for x in cands[:3] if x.get("verified")),
                ",".join(v for v in verdicts if v) or "-"), flush=True)
    finally:
        save()

    promoted = build_promoted(out)
    zero = [c["country"] for c in out if c.get("n_candidates", len(c.get("candidates", []))) == 0]
    print("wrote", OUT, "countries", len(out), "zero-candidate", len(zero))
    print("promoted:", promoted["n_documents"], "documents /", promoted["n_countries"], "countries")
    if zero:
        print("zero:", ", ".join(zero))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

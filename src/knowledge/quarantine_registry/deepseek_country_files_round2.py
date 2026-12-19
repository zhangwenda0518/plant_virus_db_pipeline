# -*- coding: utf-8 -*-
"""Round 2: targeted retrieval for countries still without any regulation source.

Targets countries in data/site/qpd_country_files.json that have no QPD file,
no matched WTO SPS document and no accepted auto-found list.

Per country it runs two sharper queries, verifies bodies with tools/fetch and
judges them with deepseek-chat (same verdict schema as judge_country_files.py).

Outputs
-------
data/site/country_files_round2.json          candidates + judgments
data/site/country_files_promoted_round2.json accepted documents

Usage:
    python src/knowledge/quarantine_registry/deepseek_country_files_round2.py [--limit N] [--sleep 0.3]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/quarantine_registry"))

from deepseek_country_files import api_key, fetch_text, score, search  # noqa: E402
from judge_country_files import judge  # noqa: E402

INDEX = ROOT / "data" / "site" / "qpd_country_files.json"
OUT = ROOT / "data" / "site" / "country_files_round2.json"
PROMOTED = ROOT / "data" / "site" / "country_files_promoted_round2.json"


def queries(country: str):
    return [
        '"%s" "quarantine pest list" official' % country,
        '%s regulated pests list phytosanitary requirements pdf' % country,
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.3)
    args = ap.parse_args()
    key = api_key()

    index = json.loads(INDEX.read_text(encoding="utf-8"))
    todo = [c for c in index["countries"]
            if not c.get("files") and not c.get("wto_docs") and not c.get("found_docs")]
    if args.limit:
        todo = todo[: args.limit]
    print("targets:", len(todo), flush=True)

    done = {}
    if OUT.exists():
        try:
            prev = json.loads(OUT.read_text(encoding="utf-8"))
            done = {x["country"]: x for x in prev.get("countries", [])}
            print("resume:", len(done), flush=True)
        except Exception:
            done = {}

    out = list(done.values())
    for i, c in enumerate(todo):
        country = c["country"]
        if country in done:
            continue
        seen, cands = set(), []
        for q in queries(country):
            try:
                results = search(q, key)
            except Exception as exc:
                print("search fail", country.encode("ascii", "replace").decode(), exc, flush=True)
                results = []
            for r in results:
                url = r.get("url") or ""
                if not url or url in seen:
                    continue
                seen.add(url)
                cands.append({
                    "title": (r.get("title") or "").strip(), "url": url,
                    "site": r.get("site_name") or "", "date": r.get("date"),
                    "score": score(r), "snippet": (r.get("snippet") or "")[:300],
                })
            time.sleep(args.sleep)

        cands.sort(key=lambda x: -x["score"])
        # verify + judge the top candidates
        for cand in cands[:4]:
            try:
                text = fetch_text(cand["url"], key)
                from deepseek_country_files import TERMS, country_hit  # local import for clarity
                ok = bool(TERMS.search(text)) and country_hit(text, country)
                cand["verified"] = ok
                cand["content_chars"] = len(text)
            except Exception as exc:
                cand["verified"] = False
                cand["fetch_error"] = str(exc)[:120]
                continue
            if cand["verified"]:
                try:
                    cand["judgment"] = judge(country, cand, key)
                except Exception as exc:
                    cand["judgment"] = {"verdict": "error", "reason": str(exc)[:120]}
            time.sleep(args.sleep)

        out.append({"country": country, "region": c.get("region") or "",
                    "qpd_url": c.get("qpd_url") or "",
                    "candidates": cands[:8]})
        print("%3d/%d %s -> %d cands" % (i + 1, len(todo),
                                         country.encode("ascii", "replace").decode(), len(cands)), flush=True)
        if len(out) % 5 == 0:
            OUT.write_text(json.dumps({"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                       "n": len(out), "countries": out}, ensure_ascii=False), encoding="utf-8")

    OUT.write_text(json.dumps({"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                               "n": len(out), "countries": out}, ensure_ascii=False), encoding="utf-8")

    promoted = []
    for c in out:
        for x in c["candidates"]:
            j = x.get("judgment") or {}
            if j.get("verdict") in ("full_list", "partial") and j.get("country_match"):
                tier = "primary" if x.get("source_kind") == "government" or ".gov" in (x.get("url") or "") else "secondary"
                promoted.append({
                    "country": c["country"], "region": c.get("region", ""),
                    "title": x.get("title", ""), "url": x["url"],
                    "provider": x.get("site") or x.get("url", "").split("/")[2] if "://" in x.get("url", "") else "",
                    "tier": tier, "verdict": j.get("verdict"),
                    "evidence": j.get("evidence", ""), "judged_at": j.get("judged_at"),
                })
    PROMOTED.write_text(json.dumps({
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "Round-2 accepted documents (deepseek-chat verdict full_list/partial). Verify before citing.",
        "n_documents": len(promoted),
        "n_countries": len({p["country"] for p in promoted}),
        "documents": promoted,
    }, ensure_ascii=False), encoding="utf-8")
    print("promoted round2:", len(promoted), "docs /", len({p["country"] for p in promoted}), "countries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

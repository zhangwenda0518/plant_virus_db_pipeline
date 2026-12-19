# -*- coding: utf-8 -*-
"""Judge whether candidate documents actually contain a national quarantine pest list.

Second pass over the DeepSeek-search candidates from deepseek_country_files.py:
  1. fetch the document body via DeepSeek tools/fetch
  2. ask deepseek-chat for a structured verdict (full_list / partial / no_list / unrelated)
  3. promote only accepted verdicts to the curated source layer

Inputs : data/site/country_files_candidates.json
Outputs: data/site/country_files_candidates.json   (judgment added)
         data/site/country_files_promoted.json     (accepted sources only)

Usage:
    set DEEPSEEK_API_KEY=...    (falls back to the repo key)
    python src/knowledge/quarantine_registry/judge_country_files.py [--limit N] [--sleep 0.5]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
CAND = ROOT / "data" / "site" / "country_files_candidates.json"
PROMOTED = ROOT / "data" / "site" / "country_files_promoted.json"
FETCH_URL = "https://api.deepseek.com/v1/tools/fetch"
CHAT_URL = "https://api.deepseek.com/chat/completions"

SYSTEM = (
    "You are a phytosanitary data auditor. Decide whether a fetched web document "
    "contains an enumerated national quarantine / regulated pest list for the named "
    "country. Reply with JSON only: "
    '{"verdict":"full_list|partial|no_list|unrelated","country_match":true|false,'
    '"pest_enumeration":true|false,"evidence":"<=50 word quote","reason":"<=30 words"}'
)
PROMPT = (
    "Country: {country}\nDocument URL: {url}\nDocument provider: {provider}\n\n"
    "Does this document contain an enumerated list of quarantine/regulated pests for "
    "this country? full_list = a substantial enumerated list; partial = some pest names "
    "but not a complete list; no_list = discusses quarantine but no enumeration; "
    "unrelated = wrong country/topic or not a regulation. Quote the evidence.\n\n"
    "TEXT:\n{text}"
)


def api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY")
    if key:
        return key
    src = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)", src.read_text(encoding="utf-8", errors="replace"))
    if not m:
        raise SystemExit("DEEPSEEK_API_KEY not set")
    return m.group(1)


def post_json(url: str, payload: dict, key: str, timeout: int = 90) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def fetch_text(url: str, key: str) -> str:
    return (post_json(FETCH_URL, {"url": url}, key, 120).get("content") or "")


def trim(text: str, limit: int = 6000) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) <= limit:
        return text
    low = text.lower()
    i = low.find("quarantine")
    if i < 0:
        i = low.find("pest")
    if i > limit // 2:
        start = max(0, i - 1500)
        return text[start:start + limit]
    return text[:limit]


def judge(country: str, cand: dict, key: str) -> dict:
    text = fetch_text(cand["url"], key)
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": PROMPT.format(
                country=country, url=cand.get("url", ""), provider=cand.get("provider", ""),
                text=trim(text))},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }
    resp = post_json(CHAT_URL, payload, key)
    content = resp["choices"][0]["message"]["content"]
    try:
        data = json.loads(content)
    except ValueError:
        data = {"verdict": "unrelated", "reason": "unparseable model output", "evidence": content[:200]}
    data["judged_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data["model"] = "deepseek-chat"
    data["content_chars"] = len(text)
    return data


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.5)
    args = ap.parse_args()
    key = api_key()

    data = json.loads(CAND.read_text(encoding="utf-8"))
    targets = []
    for c in data["countries"]:
        for x in c["candidates"]:
            if x.get("verified") and not x.get("judgment"):
                targets.append((c["country"], x))
    if args.limit:
        targets = targets[: args.limit]
    print("targets:", len(targets), flush=True)

    done = 0
    for country, cand in targets:
        try:
            cand["judgment"] = judge(country, cand, key)
            v = cand["judgment"].get("verdict")
            print("%3d %s | %s | %s" % (done + 1, country.encode("ascii", "replace").decode(),
                                        v, (cand["judgment"].get("reason") or "")[:60]), flush=True)
        except Exception as exc:
            cand["judgment"] = {"verdict": "error", "reason": str(exc)[:160],
                                "judged_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            print("ERR", country.encode("ascii", "replace").decode(), exc, flush=True)
        done += 1
        time.sleep(args.sleep)
        if done % 10 == 0:
            CAND.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    CAND.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    promoted = []
    for c in data["countries"]:
        accepted = []
        for x in c["candidates"]:
            j = x.get("judgment") or {}
            if j.get("verdict") in ("full_list", "partial") and j.get("country_match"):
                tier = "primary" if x.get("source_kind") == "government" else "secondary"
                accepted.append({
                    "country": c["country"], "region": c.get("region", ""),
                    "title": x.get("title", ""), "url": x.get("url", ""),
                    "provider": x.get("provider", ""), "source_kind": x.get("source_kind"),
                    "verdict": j.get("verdict"), "evidence": j.get("evidence", ""),
                    "tier": tier, "judged_at": j.get("judged_at"),
                })
        if accepted:
            promoted.extend(accepted)
    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": ("Accepted by deepseek-chat as containing an enumerated quarantine pest list "
                 "(full_list or partial) for the named country. primary = government domain; "
                 "secondary = aggregator/international source. Verify before citing."),
        "n_documents": len(promoted),
        "n_countries": len({p["country"] for p in promoted}),
        "documents": promoted,
    }
    PROMOTED.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print("promoted:", payload["n_documents"], "documents /", payload["n_countries"], "countries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

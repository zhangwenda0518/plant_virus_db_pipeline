#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pre-generate AI summaries into data/site/virus_ai_summaries/.

The static /viruspage/ reads <slug>.<lang>.json directly. This script only
fills missing files (or regenerates with --refresh) by calling the Explorer
JSON endpoint, which injects database facts, calls knowledge-rag, and writes
the cache atomically.

Typical use
-----------
  # first batch: 200 richest profiles, Chinese
  python src/knowledge/virus_profiles/build_ai_summaries.py --limit 200 --workers 2

  # resume where it stopped (existing files are skipped)
  python src/knowledge/virus_profiles/build_ai_summaries.py --limit 200 --workers 2

  # regenerate a specific virus
  python src/knowledge/virus_profiles/build_ai_summaries.py --only CTV --refresh

  # full library (slow; run in tmux/nohup)
  python src/knowledge/virus_profiles/build_ai_summaries.py --all --workers 2

  # English as well
  python src/knowledge/virus_profiles/build_ai_summaries.py --limit 200 --lang en

The Explorer service must be running (http://127.0.0.1:8050); local requests
are exempt from the public 4/min generation limit.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
INDEX = DATA / "virus_pages" / "index.json"
OUT = DATA / "virus_ai_summaries"
DEFAULT_API = "http://127.0.0.1:8050/explorer/api/virus-summary"
BREADTH_KEYS = (
    "diseases", "hosts", "vectors", "symptoms", "photos", "regulations",
    "outbreaks", "control_strategies", "primers", "dpv", "eppo",
)


def log(msg: str) -> None:
    print(msg, flush=True)


def read_index():
    with open(INDEX, encoding="utf-8") as fh:
        return json.load(fh)["entities"]


def score(entity):
    c = entity.get("c") or {}
    return (
        sum(1 for k in BREADTH_KEYS if c.get(k)),
        sum(int(v or 0) for v in c.values()),
    )


def cache_path(slug, lang):
    return OUT / ("%s.%s.json" % (slug, lang))


def cache_valid(path):
    if not path.exists():
        return False
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return bool((data.get("answer") or "").strip())
    except Exception:
        return False


def select_entities(entities, args):
    wanted = [x.strip() for x in (args.only or "").split(",") if x.strip()]
    if wanted:
        out = []
        for ent in entities:
            keys = {str(ent.get("s") or "").lower(), str(ent.get("n") or "").lower(),
                    str(ent.get("i") or "").lower()}
            if any(w.lower() in keys for w in wanted):
                out.append(ent)
        return out
    ranked = sorted(entities, key=lambda e: (score(e), e.get("n") or ""), reverse=True)
    if args.all:
        return ranked
    return ranked[: max(0, args.limit)]


def fetch_one(api, entity, lang, refresh, timeout, retries=3):
    slug = entity["s"]
    name = entity.get("n") or entity.get("i") or slug
    qs = urlencode({
        "name": name,
        "ictv": entity.get("i") or "",
        "slug": slug,
        "lang": lang,
        "refresh": "1" if refresh else "0",
    })
    url = api + "?" + qs
    last = None
    for attempt in range(max(1, retries)):
        try:
            req = Request(url, headers={"User-Agent": "pvdb-ai-summary-batch/1.0"})
            t0 = time.time()
            with urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if not payload.get("ok"):
                raise RuntimeError(payload.get("error") or "API returned ok=false")
            return slug, name, time.time() - t0, payload
        except HTTPError as exc:
            last = exc
            if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < retries:
                time.sleep(8 * (attempt + 1))
                continue
            raise
        except (URLError, TimeoutError, OSError) as exc:
            last = exc
            if attempt + 1 < retries:
                time.sleep(8 * (attempt + 1))
                continue
            raise
    raise RuntimeError(str(last) if last else "request failed")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=200, help="top N by coverage (default 200)")
    ap.add_argument("--all", action="store_true", help="all entities (overrides --limit)")
    ap.add_argument("--only", default="", help="comma-separated slug/name/ICTV subset")
    ap.add_argument("--only-file", default="",
                    help="newline-separated slug/name/ICTV subset")
    ap.add_argument("--lang", default="zh", choices=("zh", "en"))
    ap.add_argument("--workers", type=int, default=2, help="parallel API calls (default 2)")
    ap.add_argument("--retries", type=int, default=3, help="retries per item on 429/5xx (default 3)")
    ap.add_argument("--refresh", action="store_true", help="regenerate even if cache exists")
    ap.add_argument("--dry-run", action="store_true", help="list selection only")
    ap.add_argument("--base-url", default=DEFAULT_API)
    ap.add_argument("--timeout", type=int, default=240)
    args = ap.parse_args(argv)
    if args.only_file:
        with open(args.only_file, encoding="utf-8") as fh:
            extra = [line.strip() for line in fh
                     if line.strip() and not line.lstrip().startswith("#")]
        args.only = ",".join([x for x in (args.only, ",".join(extra)) if x])

    if not INDEX.exists():
        log("missing %s — run build_profiles.py first" % INDEX)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    entities = select_entities(read_index(), args)
    if not entities:
        log("no entities selected")
        return 2
    log("selected %d entities for lang=%s" % (len(entities), args.lang))
    if args.dry_run:
        for ent in entities[:50]:
            log("  %-55s %s" % (ent.get("n"), ent.get("s")))
        if len(entities) > 50:
            log("  … and %d more" % (len(entities) - 50))
        return 0

    todo = [e for e in entities if args.refresh or not cache_valid(cache_path(e["s"], args.lang))]
    skipped = len(entities) - len(todo)
    log("todo=%d skipped_existing=%d workers=%d" % (len(todo), skipped, max(1, args.workers)))
    if not todo:
        return 0

    ok = failed = 0
    errors = []
    t_start = time.time()
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(fetch_one, args.base_url, ent, args.lang, args.refresh, args.timeout, args.retries): ent
            for ent in todo
        }
        for n, fut in enumerate(as_completed(futures), start=1):
            ent = futures[fut]
            try:
                slug, name, secs, _payload = fut.result()
                ok += 1
                log("[%d/%d] OK  %-48s %5.1fs" % (n, len(todo), name[:48], secs))
            except HTTPError as exc:
                failed += 1
                body = ""
                try:
                    body = exc.read().decode("utf-8", "replace")[:200]
                except Exception:
                    pass
                msg = "HTTP %s %s" % (exc.code, body)
                errors.append((ent.get("s"), msg))
                log("[%d/%d] FAIL %-45s %s" % (n, len(todo), ent.get("s"), msg))
            except (URLError, TimeoutError, RuntimeError, OSError, ValueError) as exc:
                failed += 1
                msg = str(exc)[:200]
                errors.append((ent.get("s"), msg))
                log("[%d/%d] FAIL %-45s %s" % (n, len(todo), ent.get("s"), msg))

    meta = {
        "schema": "pvdb-virus-ai-summaries/1",
        "generated": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lang": args.lang,
        "selected": len(entities),
        "todo": len(todo),
        "skipped_existing": skipped,
        "ok": ok,
        "failed": failed,
        "elapsed_sec": round(time.time() - t_start, 1),
        "api": args.base_url,
        "errors": errors[-30:],
    }
    with open(OUT / "meta.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    log("done ok=%d failed=%d elapsed=%.1fs" % (ok, failed, meta["elapsed_sec"]))
    log("cache: %s" % OUT)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

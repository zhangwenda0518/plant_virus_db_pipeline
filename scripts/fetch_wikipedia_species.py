#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch Wikipedia pages for plant-virus species that already have DPV/EPPO.

Species pages need name-variant resolution: the local canonical name is the
2023 ICTV binomial (e.g. *Begomovirus coheni*), while English Wikipedia often
still uses the NCBI/common name (Tomato yellow leaf curl virus).  This script
queries ICTV / NCBI / synonym / abbreviation variants, chooses the best page,
then reuses the fetch/clean/image pipeline from ``fetch_wikipedia_taxa.py``.

Outputs are merged into the same static bundle:

  docs/data/taxa/wiki/index.json
  docs/data/taxa/wiki/pages/<pageid>.json
  docs/data/taxa/wiki/media/<pageid>/*
  docs/data/taxa/wiki/missing_species.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import importlib.util
import json
import re
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
TAXA = ROOT / "docs" / "data" / "taxa"
OUT = TAXA / "wiki"

spec = importlib.util.spec_from_file_location(
    "wp_taxa", Path(__file__).with_name("fetch_wikipedia_taxa.py")
)
wp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wp)


def norm(value):
    return wp.norm(value)


def build_variants(row):
    """Return [(priority, type, value)] best-first for a species record."""
    names = row.get("names") or {}
    entries = []

    def add(priority, vtype, value):
        if isinstance(value, str):
            value = re.sub(r"\s+", " ", value).strip()
            if value:
                entries.append((priority, vtype, value))

    add(0, "name", row.get("name"))
    add(0, "ictv", names.get("ictv"))
    add(1, "ncbi", names.get("ncbi"))
    for value in names.get("ictv_all") or []:
        add(0, "ictv_all", value)
    for value in names.get("ncbi_all") or []:
        add(2, "ncbi_all", value)
    for value in row.get("synonyms") or []:
        add(3, "synonym", value)
    # Deliberately no abbreviation-only matching: short acronyms collide with
    # airports, roads and unrelated viruses.  A full ICTV/NCBI/synonym match is
    # required for a species page to be shown.

    # strip strain qualifiers: "Tobacco mosaic virus (vulgare)" / "... - [G66]"
    for priority, vtype, value in list(entries):
        if vtype == "abbr":
            continue
        base = re.sub(r"\s*-\s*\[[^\]]*\]\s*$", "", value).strip()
        base = re.sub(r"\s*\([^)]*\)\s*", " ", base)
        base = re.sub(r"\s+", " ", base).strip()
        if base and base != value and len(base) >= 8:
            add(4, "base", base)

    # de-duplicate by normalised title, keeping the best priority
    best = {}
    for priority, vtype, value in entries:
        key = norm(value)
        if not key:
            continue
        if vtype != "abbr":
            if len(key) < 5:
                continue
            # A bare epithet such as "tabaci" often points to a moth genus,
            # not to the virus.  Require a virus-like title for full names.
            if " " not in value and "virus" not in value.lower() and len(value) < 15:
                continue
        if vtype == "abbr" and len(key) < 3:
            continue
        if key not in best or priority < best[key][0]:
            best[key] = (priority, vtype, value)
    return sorted(best.values(), key=lambda item: (item[0], item[1], item[2]))


def load_species(args):
    rows = []
    for path in glob.glob(str(TAXA / "species" / "*.json")):
        try:
            row = json.load(open(path, encoding="utf-8"))
        except Exception:
            continue
        dpv = bool(row.get("dpv"))
        eppo = bool(row.get("eppo"))
        if args.scope == "dpv" and not dpv:
            continue
        if args.scope == "eppo" and not eppo:
            continue
        if args.scope == "both" and not (dpv or eppo):
            continue
        if args.scope == "gap" and (dpv or eppo):
            continue
        name = row.get("name")
        slug = row.get("slug")
        if not name or not slug:
            continue
        variants = build_variants(row)
        if not variants:
            continue
        rows.append({"row": row, "name": name, "slug": slug, "variants": variants})
    only = {norm(x) for x in args.only.split(",") if x.strip()}
    if only:
        rows = [r for r in rows if norm(r["name"]) in only]
    if args.limit:
        rows = rows[: args.limit]
    return rows


def resolve_variants(session, rows, sleep):
    titles = []
    seen = set()
    for row in rows:
        for _, _, value in row["variants"]:
            key = norm(value)
            if key and key not in seen:
                seen.add(key)
                titles.append(value)
    by_title, normalized, redirects = {}, {}, {}
    for start in range(0, len(titles), 50):
        chunk = titles[start:start + 50]
        data = wp.api_get(session, {
            "action": "query",
            "prop": "info|pageprops|pageimages",
            "redirects": 1,
            "piprop": "thumbnail",
            "pithumbsize": 640,
            "titles": "|".join(chunk),
        })
        query = data.get("query", {})
        pages = query.get("pages", [])
        if isinstance(pages, dict):
            pages = list(pages.values())
        for page in pages:
            by_title[norm(page.get("title", ""))] = page
        for item in query.get("normalized", []):
            normalized[norm(item["from"])] = item["to"]
        for item in query.get("redirects", []):
            redirects[norm(item["from"])] = item["to"]
        print("resolved variants", min(start + 50, len(titles)), "/", len(titles),
              flush=True)
        time.sleep(sleep)

    ok = 0
    missing = []
    for row in rows:
        chosen = None
        for priority, vtype, value in row["variants"]:
            key = norm(value)
            page = by_title.get(key)
            if not page:
                page = by_title.get(norm(normalized.get(key, key)))
            if not page and redirects.get(key):
                page = by_title.get(norm(redirects[key]))
            if (not page or page.get("missing") or page.get("invalid")
                    or "pageid" not in page):
                continue
            if page.get("pageprops", {}).get("disambiguation"):
                continue
            chosen = (page, vtype)
            break
        if chosen:
            row["page"], row["match"] = chosen
            ok += 1
        else:
            missing.append({
                "rank": "species",
                "name": row["name"],
                "slug": row["slug"],
                "reason": "no page",
            })
    print("species with page", ok, "/", len(rows), flush=True)
    return missing


def fetch_summaries(session, pageids):
    out = {}
    pageids = [str(x) for x in sorted({int(x) for x in pageids})]
    for start in range(0, len(pageids), 20):
        chunk = pageids[start:start + 20]
        data = wp.api_get(session, {
            "action": "query",
            "prop": "extracts",
            "exintro": 1,
            "explaintext": 1,
            "exlimit": "max",
            "pageids": "|".join(chunk),
        })
        pages = data.get("query", {}).get("pages", [])
        if isinstance(pages, dict):
            pages = list(pages.values())
        for page in pages:
            out[str(page.get("pageid"))] = (page.get("extract") or "").strip()
        time.sleep(0.15)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=("all", "both", "dpv", "eppo", "gap"),
                    default="both")
    ap.add_argument("--only", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--proxy", default="auto")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--no-images", action="store_true")
    ap.add_argument("--max-images", type=int, default=4)
    ap.add_argument("--sleep", type=float, default=0.25)
    args = ap.parse_args()

    proxy = wp.detect_proxy() if args.proxy == "auto" else (
        None if args.proxy == "none" else args.proxy
    )
    session = wp.make_session(proxy)
    print("proxy:", proxy or "(direct)", flush=True)

    rows = load_species(args)
    print("species in scope", len(rows), flush=True)

    cache_path = Path(tempfile.gettempdir()) / "pvdb_wiki_species_resolve.json"
    cached = {}
    if cache_path.exists() and not args.refresh:
        try:
            cached = json.load(open(cache_path, encoding="utf-8"))
        except Exception:
            cached = {}
    if cached:
        for row in rows:
            item = cached.get(row["slug"])
            if (item and item.get("page", {}).get("pageid")
                    and item.get("match") != "abbr"):
                row["page"] = item["page"]
                row["match"] = item.get("match", "cached")
        print("resolve cache hit", sum(1 for r in rows if r.get("page")),
              "/", len(rows), flush=True)

    pending = [r for r in rows if not r.get("page")]
    if pending:
        resolve_variants(session, pending, args.sleep)
        cache_data = {k: v for k, v in cached.items() if v.get("match") != "abbr"}
        cache_data.update({
            r["slug"]: {"page": r["page"], "match": r.get("match", "")}
            for r in rows if r.get("page")
        })
        json.dump(cache_data, open(cache_path, "w", encoding="utf-8"),
                  ensure_ascii=False)
    missing_path = OUT / "missing_species.json"
    existing_missing = (
        json.load(open(missing_path, encoding="utf-8")) if missing_path.exists() else []
    )
    current_slugs = {r["slug"] for r in rows}
    missing = [m for m in existing_missing if m.get("slug") not in current_slugs]
    missing += [
        {"rank": "species", "name": r["name"], "slug": r["slug"],
         "reason": "no page"}
        for r in rows if not r.get("page")
    ]
    chosen = [r for r in rows if r.get("page") and r["page"].get("pageid")]
    pageids = [int(r["page"]["pageid"]) for r in chosen]
    summaries = fetch_summaries(session, pageids)
    print("unique pages", len(set(pageids)), flush=True)

    name_sets = wp.load_name_sets()
    index_path = OUT / "index.json"
    if index_path.exists():
        index = json.load(open(index_path, encoding="utf-8"))
    else:
        index = {
            "schema": "pvdb-wikipedia-taxa/1",
            "source": "https://en.wikipedia.org",
            "license": wp.LICENSE,
            "license_url": wp.LICENSE_URL,
            "api": wp.API,
            "pages": {},
            "taxa": {},
        }
    index.setdefault("pages", {})
    index.setdefault("taxa", {})
    index["generated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    page_args = SimpleNamespace(max_images=args.max_images, no_images=args.no_images)
    fetched = cached = 0
    for i, row in enumerate(chosen, 1):
        page = row["page"]
        pageid = int(page["pageid"])
        page_file = OUT / "pages" / ("%d.json" % pageid)
        if page_file.exists() and not args.refresh:
            payload = json.load(open(page_file, encoding="utf-8"))
            cached += 1
        else:
            try:
                payload = wp.fetch_page(session, pageid, page.get("title", row["name"]),
                                        page_args)
            except Exception as exc:  # noqa: BLE001
                print("fetch failed", pageid, row["name"], exc, flush=True)
                missing.append({"rank": "species", "name": row["name"],
                                "slug": row["slug"], "reason": "fetch failed: %s" % exc})
                continue
            payload["summary"] = summaries.get(str(pageid), "")
            thumb = (page.get("thumbnail") or {}).get("source")
            if thumb and not args.no_images:
                local = wp.download_image(session, wp.image_url(thumb), pageid,
                                          payload["url"])
                payload["thumbnail"] = local or ""
            page_file.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
            fetched += 1
        if not payload.get("summary"):
            payload["summary"] = summaries.get(str(pageid), "") or payload.get("summary", "")

        title = payload.get("title", page.get("title", row["name"]))
        kind = wp.page_kind(title, name_sets)
        index["pages"][str(pageid)] = {
            "title": title,
            "url": payload.get("url", wp.ARTICLE_BASE + title.replace(" ", "_")),
            "file": "pages/%d.json" % pageid,
            "summary": payload.get("summary", ""),
            "sections": len(payload.get("sections") or []),
            "images": len(payload.get("images") or []),
            "references": payload.get("references", 0),
            "tables": payload.get("tables", 0),
            "thumbnail": payload.get("thumbnail", ""),
            "page_kind": kind,
            "revid": payload.get("revid"),
        }
        index["taxa"]["species/%s" % row["slug"]] = {
            "pageid": pageid,
            "name": row["name"],
            "rank": "species",
            "title": title,
            "url": payload.get("url", wp.ARTICLE_BASE + title.replace(" ", "_")),
            "match": row["match"],
            "page_kind": kind,
            "note": "",
        }
        if i % 25 == 0:
            print("pages", i, "/", len(chosen), "fetched", fetched,
                  "cached", cached, flush=True)
        time.sleep(args.sleep)

    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    missing_path.write_text(
        json.dumps(missing, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print("done. species taxa", len([k for k in index["taxa"] if k.startswith("species/")]),
          "pages", len(index["pages"]), "fetched", fetched, "cached", cached,
          "missing", len(missing), flush=True)


if __name__ == "__main__":
    main()

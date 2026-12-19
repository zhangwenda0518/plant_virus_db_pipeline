#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Batch-run CNKI searches with CloakBrowser for viruses that have Chinese names.

It reuses the persistent profile and the extraction helpers from
``cnki_cloak_fetch.py``.  One search page is read per virus; the resulting JSON
files can be fed to ``import_cnki_export.py``.

Usage
-----
    # pilot: 10 zero-literature viruses with a Chinese name
    python -I scripts/cnki_cloak_batch.py --limit 10

    # all Chinese-named viruses (slow; watch CNKI rate limits)
    python -I scripts/cnki_cloak_batch.py --all --delay 9

The browser is visible so you can solve a slider if CNKI shows one.  Keep the
page count at 1 and the delay >= 6 s; CNKI rate-limits aggressive clients.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from cnki_cloak_fetch import (  # noqa: E402
    article_links, build_url, has_verify, wait_for_verify,
)
from import_cnki_export import ALIASES, PAGES, has_cjk, norm  # noqa: E402

OUT_DEFAULT = ROOT / "data/imports" / "cnki" / "queries"
PROFILE_DEFAULT = ROOT / ".cloak_cnki_profile"
VAGUE = ("植物病毒", "病毒", "植物", "作物", "病害")


def load_slug2zh() -> dict[str, str]:
    index = json.loads((PAGES / "index.json").read_text(encoding="utf-8"))
    slug2zh: dict[str, str] = {}
    for ent in index.get("entities") or []:
        z = (ent.get("z") or "").strip()
        if z and ent.get("s"):
            slug2zh[ent["s"]] = z

    va = json.loads((ROOT / "data" / "site" / "virus_aliases.json").read_text(
        encoding="utf-8"))
    canon = va.get("canon") or []
    pages_alias = json.loads(ALIASES.read_text(encoding="utf-8"))["aliases"]
    for zh, val in (va.get("alias") or {}).items():
        z = zh.strip()
        if not has_cjk(z):
            continue
        idxs = val if isinstance(val, list) else [val]
        for i in idxs:
            if isinstance(i, int) and 0 <= i < len(canon):
                slug = pages_alias.get(norm(canon[i]))
                if slug:
                    slug2zh.setdefault(slug, z)
    return slug2zh


def load_targets(limit: int, all_flag: bool) -> list[tuple[str, str, str]]:
    """Return (slug, latin_name, chinese_name_or_empty) targets."""
    zero_path = ROOT / "data" / "site" / "literature_backfill" / "zero_lit_species.json"
    zero: dict[str, str] = {}
    if zero_path.exists():
        for row in json.loads(zero_path.read_text(encoding="utf-8")).get("species") or []:
            zero[row["slug"]] = row.get("name") or ""

    slug2zh = load_slug2zh()
    if all_flag:
        index = json.loads((PAGES / "index.json").read_text(encoding="utf-8"))
        pool = {e["s"]: e.get("n") or "" for e in index.get("entities") or []}
    else:
        pool = zero

    seen_latin: set[str] = set()
    out: list[tuple[str, str, str]] = []
    for slug, latin in sorted(pool.items()):
        latin = (latin or "").strip()
        if not latin or " - [" in latin or " isolate " in latin.lower():
            continue
        key = norm(latin)
        if key in seen_latin:
            continue
        seen_latin.add(key)
        zh = slug2zh.get(slug, "")
        if zh in VAGUE:
            zh = ""
        out.append((slug, latin, zh))
    # targets with a Chinese name first, then the long tail
    out.sort(key=lambda x: (0 if x[2] else 1, x[1]))
    return out[:limit] if limit else out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--all", action="store_true",
                    help="all page bundles, not only zero-literature ones")
    ap.add_argument("--delay", type=float, default=7.0,
                    help="seconds between searches (>=6 recommended)")
    ap.add_argument("--wait", type=int, default=180,
                    help="seconds to wait for a manual slider")
    ap.add_argument("--pages", type=int, default=1)
    ap.add_argument("--profile", default=str(PROFILE_DEFAULT))
    ap.add_argument("--out-dir", default=str(OUT_DEFAULT))
    args = ap.parse_args()

    targets = load_targets(args.limit, args.all)
    if not targets:
        print("no query targets found", flush=True)
        return 1
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    from cloakbrowser import launch_persistent_context

    print(f"targets: {len(targets)}  out: {out_dir}", flush=True)
    ctx = launch_persistent_context(
        user_data_dir=args.profile,
        headless=False,
        humanize=True,
        locale="zh-CN",
        timezone="Asia/Shanghai",
    )
    page = ctx.pages[0] if ctx.pages else ctx.new_page()

    def run_query(term: str, field: str, exact: bool) -> list[dict] | None:
        try:
            page.goto(build_url(term, field, exact),
                      timeout=60000, wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
        except Exception as exc:  # noqa: BLE001
            print(f"  goto failed: {type(exc).__name__}: {exc}", flush=True)
            return []
        if not wait_for_verify(page, args.wait):
            return None
        rows = article_links(page)
        for r in rows:
            r["query"] = term
            r["field"] = field
        return rows

    done = 0
    for idx, (slug, latin, zh) in enumerate(targets, 1):
        print(f"[{idx}/{len(targets)}] {slug} <- AB:\"{latin}\""
              + (f" / SU:\"{zh}\"" if zh else ""), flush=True)
        all_rows: list[dict] = []
        rows = run_query(latin, "AB", True)
        if rows is None:
            print("  slider not solved; stop batch", flush=True)
            break
        all_rows.extend(rows)
        page.wait_for_timeout(2000)

        if zh:
            rows = run_query(zh, "SU", True)
            if rows is None:
                print("  slider not solved; stop batch", flush=True)
                break
            all_rows.extend(rows)
            page.wait_for_timeout(2000)

        seen: set[str] = set()
        uniq = []
        for r in all_rows:
            key = r.get("url") or r.get("title")
            if key in seen:
                continue
            seen.add(key)
            uniq.append(r)
        payload = {
            "slug": slug,
            "latin": latin,
            "chinese": zh,
            "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "count": len(uniq),
            "records": uniq,
        }
        (out_dir / f"{slug}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        done += 1
        print(f"  saved {len(uniq)} rows", flush=True)

        if idx < len(targets):
            delay = args.delay + random.uniform(0, 2.5)
            print(f"  sleep {delay:.1f}s", flush=True)
            page.wait_for_timeout(int(delay * 1000))

    ctx.close()
    print(f"done {done}/{len(targets)} -> {out_dir}", flush=True)
    print("next: python -I scripts/import_cnki_export.py "
          f"{out_dir}/*.json", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Harvest CNKI search results page-by-page using the official EndNote export.

For each result page this script:
  1. selects all records (20 per page),
  2. triggers 导出与分析 → 导出文献 → EndNote,
  3. captures the tagged text from the export tab (#result),
  4. saves it as imports/cnki/harvest/<query>/page_NNN.enw,
  5. clicks 下一页 and repeats.

The exported EndNote records include %T title, %A authors, %J journal, %D year,
%K keywords, %X abstract, %R DOI and %U URL — everything needed for the CNKI
literature layer.

Usage
-----
    # full harvest of the 植物病毒 subject search (210 pages)
    python -I scripts/cnki_cloak_harvest.py --query "植物病毒" --max-pages 0

    # resume / test
    python -I scripts/cnki_cloak_harvest.py --query "植物病毒" --max-pages 5
    python -I scripts/cnki_cloak_harvest.py --query "植物病毒" --start-page 50

The browser is visible.  If CNKI shows a slider, solve it manually; the script
waits.  Do not increase the pace: one page every ~4-6 s is already fast.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from cnki_cloak_fetch import build_url, has_verify, wait_for_verify  # noqa: E402

OUT_DEFAULT = ROOT / "data/imports" / "cnki" / "harvest"
PROFILE_DEFAULT = ROOT / ".cloak_cnki_profile"


def page_mark(page) -> tuple[int, int]:
    try:
        txt = page.inner_text("#countPageDiv .countPageMark")
    except Exception:  # noqa: BLE001
        return (0, 0)
    m = re.search(r"(\d+)\s*/\s*(\d+)", txt)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def cur_page(page) -> str:
    try:
        return page.eval_on_selector("#curPageHid", "e => e.value")
    except Exception:  # noqa: BLE001
        return ""


def current_page(page) -> int:
    try:
        return int(cur_page(page))
    except (TypeError, ValueError):
        return 0


def select_all(page) -> int:
    # CNKI keeps a global selection across pages.  Clear it first, otherwise
    # "全选" is additive and the EndNote export keeps returning page 1.
    page.evaluate(
        """() => {
            const clear = [...document.querySelectorAll('a')].find(
                a => (a.getAttribute('href') || '').includes('filenameClear'));
            if (clear) clear.click();
        }"""
    )
    page.wait_for_timeout(1200)
    page.evaluate(
        """() => {
            const cb = document.querySelector('#selectCheckAll1');
            if (cb && !cb.checked) cb.click();
        }"""
    )
    page.wait_for_timeout(1200)
    try:
        return int(page.inner_text("#selectCount"))
    except Exception:  # noqa: BLE001
        return 0


def export_endnote(ctx, page, timeout: int = 25000) -> str | None:
    """Click the hidden EndNote export link and capture #result text."""
    try:
        with ctx.expect_page(timeout=timeout) as newp:
            page.evaluate(
                """() => {
                    const a = document.querySelector('a[exporttype="EndNote"]');
                    if (a) a.click();
                }"""
            )
        np = newp.value
        np.wait_for_load_state("domcontentloaded")
        np.wait_for_timeout(3500)
        try:
            txt = np.inner_text("#result")
        except Exception:  # noqa: BLE001
            txt = np.inner_text("body")
        np.close()
        return txt
    except Exception:  # noqa: BLE001
        return None


def next_page(page) -> bool:
    before = cur_page(page)

    def changed() -> bool:
        after = cur_page(page)
        return bool(after and after != before)

    # The page advertises keyboard navigation; it is the most reliable path.
    try:
        page.keyboard.press("ArrowRight")
    except Exception:  # noqa: BLE001
        pass
    for _ in range(12):
        page.wait_for_timeout(500)
        if has_verify(page):
            return True
        if changed():
            return True

    # Fallbacks: top and bottom next controls.
    for sel in ("#Page_next_top", "#PageNext"):
        try:
            page.evaluate(
                "sel => { const a=document.querySelector(sel); if(a) a.click(); }", sel)
        except Exception:  # noqa: BLE001
            continue
        for _ in range(24):
            page.wait_for_timeout(500)
            if has_verify(page):
                return True
            if changed():
                return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", required=True)
    ap.add_argument("--field", default="SU", choices=("SU", "TI", "AB", "KY"))
    ap.add_argument("--exact", action="store_true")
    ap.add_argument("--max-pages", type=int, default=0,
                    help="0 = all pages")
    ap.add_argument("--start-page", type=int, default=1)
    ap.add_argument("--delay", type=float, default=4.0)
    ap.add_argument("--wait", type=int, default=300,
                    help="seconds to wait for a manual slider")
    ap.add_argument("--profile", default=str(PROFILE_DEFAULT))
    ap.add_argument("--out-dir", default=str(OUT_DEFAULT))
    args = ap.parse_args()

    from cloakbrowser import launch_persistent_context

    safe = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "_", args.query)[:60] or "query"
    out_dir = Path(args.out_dir) / safe
    out_dir.mkdir(parents=True, exist_ok=True)

    ctx = launch_persistent_context(
        user_data_dir=args.profile,
        headless=False,
        humanize=True,
        locale="zh-CN",
        timezone="Asia/Shanghai",
    )
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto(build_url(args.query, args.field, args.exact),
              timeout=60000, wait_until="domcontentloaded")
    page.wait_for_timeout(5000)

    if not wait_for_verify(page, args.wait):
        print("slider not solved; abort", flush=True)
        ctx.close()
        return 2

    cur_mark, total = page_mark(page)
    cur = current_page(page) or cur_mark
    print(f"query={args.query!r} page={cur}/{total}", flush=True)
    if not total:
        print("could not read total page count", flush=True)
        ctx.close()
        return 2

    # advance to start-page without exporting
    while cur and cur < args.start_page:
        if not next_page(page):
            print(f"could not reach page {args.start_page}", flush=True)
            break
        if not wait_for_verify(page, args.wait):
            print("slider not solved; abort", flush=True)
            ctx.close()
            return 2
        cur = current_page(page) or (cur + 1)
        print(f"advanced to {cur}", flush=True)

    saved = 0
    last = total if args.max_pages <= 0 else min(total, cur + args.max_pages - 1)
    while cur and cur <= last:
        out_path = out_dir / f"page_{cur:03d}.enw"
        if out_path.exists() and out_path.stat().st_size > 100:
            print(f"[{cur}/{last}] exists, skip", flush=True)
        else:
            selected = select_all(page)
            txt = export_endnote(ctx, page)
            if not txt or "%0" not in txt:
                print(f"[{cur}/{last}] export failed (selected={selected})", flush=True)
            else:
                out_path.write_text(txt, encoding="utf-8")
                n = txt.count("%0")
                saved += 1
                print(f"[{cur}/{last}] saved {n} records", flush=True)
        if cur >= last:
            break
        if not next_page(page):
            print(f"[{cur}/{last}] no next page / page change", flush=True)
            break
        if not wait_for_verify(page, args.wait):
            print("slider not solved; stop", flush=True)
            break
        cur = current_page(page) or (cur + 1)
        page.wait_for_timeout(int(args.delay * 1000))

    # manifest
    files = sorted(out_dir.glob("page_*.enw"))
    records = 0
    for f in files:
        records += f.read_text(encoding="utf-8", errors="replace").count("%0")
    (out_dir / "manifest.json").write_text(json.dumps({
        "query": args.query,
        "field": args.field,
        "exact": args.exact,
        "pages": len(files),
        "records": records,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done: {len(files)} pages / {records} records -> {out_dir}", flush=True)
    print("next: python -I scripts/import_cnki_export.py "
          f"{out_dir}/*.enw", flush=True)
    ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

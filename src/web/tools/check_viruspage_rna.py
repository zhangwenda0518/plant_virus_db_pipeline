import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8777"
ROOT = Path(__file__).resolve().parents[1].parent.parent
OUT = ROOT / ".cache" / "shots"
RNA_JSON = (ROOT / ".cache" / "livedata" / "nepovirus-lycopersici.json").read_bytes()


def run():
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1400, "height": 1000})
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        # The deployed site carries per-virus RNA bundles that the working copy does
        # not (see CHANGELOG 2026-11-29); serve a cached copy for local testing.
        pg.route(
            "**/data/virus_rna/nepovirus-lycopersici.json",
            lambda route: route.fulfill(status=200, content_type="application/json", body=RNA_JSON),
        )
        pg.goto(BASE + "/viruspage/sequence.html?v=nepovirus-lycopersici", wait_until="networkidle", timeout=90000)
        pg.wait_for_timeout(1500)
        pg.eval_on_selector("#rna-content", "e => e.scrollIntoView({block:'center'})")  # lazySection trigger
        pg.wait_for_timeout(3500)

        cards = pg.locator("#rna-content .rna-card").count()
        labels = pg.eval_on_selector_all("#rna-content .rna-details summary", "els => els.map(e => e.textContent.trim())")
        print("rna cards:", cards)
        print("labels:", [l.encode("ascii", "backslashreplace").decode() for l in labels])
        if not cards:
            print("FAIL: no RNA cards rendered")
            b.close()
            return 1

        pg.locator("#rna-content .rna-details summary").first.click()
        pg.wait_for_timeout(4500)
        info = pg.evaluate(
            """() => {
              const box = document.querySelector('#rna-content .rna-detail');
              if (!box) return {detail: false};
              const svgs = box.querySelectorAll('.rna-figure svg');
              let clipped = 0;
              svgs.forEach(s => {
                const vb = s.viewBox.baseVal;
                s.querySelectorAll('path').forEach(pa => {
                  let bb; try { bb = pa.getBBox(); } catch (e) { return; }
                  if (bb.y < vb.y - 0.5 || bb.y + bb.height > vb.y + vb.height + 0.5) clipped++;
                });
              });
              return {detail: true, figures: box.querySelectorAll('.rna-figure').length,
                      svgs: svgs.length, clipped, zoomBars: box.querySelectorAll('.svgz-bar').length};
            }"""
        )
        print("detail:", str(info).encode("ascii", "backslashreplace").decode())

        pg.locator("#rna-content .rna-card").first.scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(OUT / "viruspage-rna.png"))

        ok = info.get("svgs", 0) >= 2 and info.get("clipped", 1) == 0 and info.get("zoomBars", 0) >= 2
        if errs:
            print("PAGE ERRORS:", [e.encode("ascii", "backslashreplace").decode() for e in errs[:5]])
            ok = False
        b.close()
        print("RESULT:", "OK" if ok else "FAIL")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8777"
OUT = Path(__file__).resolve().parents[1].parent.parent / ".cache" / "shots"
OUT.mkdir(parents=True, exist_ok=True)


def run():
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1400, "height": 950})
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/features/?acc=NC_001462.1", wait_until="networkidle", timeout=60000)
        pg.wait_for_timeout(3000)

        # 1) zoom interaction on the first arc plot
        fig = pg.locator('[data-fig="arc"]').first
        fig.scroll_into_view_if_needed()
        before = fig.locator("svg").get_attribute("viewBox")
        fig.locator('[data-z="plus"]').click()
        fig.locator('[data-z="plus"]').click()
        after = fig.locator("svg").get_attribute("viewBox")
        print("arc viewBox:", before, "->", after)
        pg.screenshot(path=str(OUT / "zoom-arc.png"))

        # 2) 2D diagram inlined?
        pg.wait_for_timeout(1200)
        d2 = pg.evaluate(
            """() => {
              const host = document.querySelector('.d-host');
              if (!host) return {present: false};
              const svg = host.querySelector('svg');
              return {present: true, inlined: !!svg, viewBox: svg ? svg.getAttribute('viewBox') : null,
                      paths: svg ? svg.querySelectorAll('path,line,circle,text').length : 0,
                      bar: !!host.querySelector('.svgz-bar')};
            }"""
        )
        print("2D:", str(d2).encode("ascii","backslashreplace").decode())
        pg.locator(".d-host").first.scroll_into_view_if_needed()
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(OUT / "diagram2d.png"))

        # 3) library tab
        pg.goto(BASE + "/features/", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        pg.click('#tabs .tab[data-k="library"]')
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(OUT / "library.png"))
        lib = pg.evaluate(
            """() => ({
              kpis: [...document.querySelectorAll('.kpi .v')].map(e => e.textContent.trim()),
              hist: !!document.querySelector('#lib-hist svg'),
              rows: document.querySelectorAll('#ltab tbody tr.rowlink').length
            })"""
        )
        print("library:", str(lib).encode("ascii","backslashreplace").decode())

        # 4) protein tab
        pg.click('#tabs .tab[data-k="protein"]')
        pg.wait_for_timeout(700)
        pg.screenshot(path=str(OUT / "protein-before.png"))
        pg.evaluate("() => document.querySelector('#pfirst').click()")
        pg.wait_for_timeout(900)
        pg.screenshot(path=str(OUT / "protein.png"))
        prot = pg.evaluate(
            """() => {
              const s = document.querySelector('#ptrack-svg svg');
              if (!s) return {svg: false};
              const vb = s.viewBox.baseVal;
              let maxOut = 0;
              s.querySelectorAll('rect').forEach(r => {
                const bb = r.getBBox();
                if (bb.y < vb.y) maxOut = Math.max(maxOut, vb.y - bb.y);
                if (bb.y + bb.height > vb.y + vb.height) maxOut = Math.max(maxOut, bb.y + bb.height - (vb.y + vb.height));
              });
              return {svg: true, vb: [vb.width, vb.height], rects: s.querySelectorAll('rect').length, overflow: maxOut};
            }"""
        )
        print("protein:", str(prot).encode("ascii","backslashreplace").decode())

        if errs:
            print("PAGE ERRORS:", errs[:5])
        b.close()
    return 0


if __name__ == "__main__":
    sys.exit(run())

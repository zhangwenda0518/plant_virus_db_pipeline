import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8777"
OUT = Path(__file__).resolve().parents[1].parent.parent / ".cache" / "shots"
OUT.mkdir(parents=True, exist_ok=True)

TARGETS = [
    ("torsv", "/features/?q=Tomato%20ringspot%20virus"),
    ("pstvd", "/features/?acc=NC_001462.1"),
    ("empty", "/features/?q=Tomato%20mosaic%20virus"),
    ("browse", "/features/"),
]


def run():
    errors = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
        for name, path in TARGETS:
            pg = ctx.new_page()
            msgs = []
            pg.on("console", lambda m, msgs=msgs: msgs.append((m.type, m.text)))
            pg.on("pageerror", lambda e, msgs=msgs: msgs.append(("pageerror", str(e))))
            pg.goto(BASE + path, wait_until="networkidle", timeout=60000)
            pg.wait_for_timeout(2500)
            pg.screenshot(path=str(OUT / f"{name}.png"), full_page=False)
            # record any svg whose drawn content exceeds its viewBox
            info = pg.evaluate(
                """() => {
                  const out = {svgCount: 0, clipped: [], svgs: []};
                  document.querySelectorAll('polyline, path, rect, line, text').forEach(el => {});
                  document.querySelectorAll('svg').forEach(svg => {
                    out.svgCount++;
                    const vb = svg.viewBox.baseVal;
                    let maxUp = 0, worst = null;
                    svg.querySelectorAll('path').forEach(path => {
                      let bb;
                      try { bb = path.getBBox(); } catch (e) { return; }
                      const over = (vb.y) - bb.y;
                      if (over > 0.5 && over > maxUp) { maxUp = over; worst = bb.y; }
                    });
                    out.svgs.push({w: Math.round(vb.width), h: Math.round(vb.height),
                                   childPaths: svg.querySelectorAll('path').length});
                    if (maxUp > 0.5) out.clipped.push({overflowPx: Math.round(maxUp * 10) / 10, vbH: Math.round(vb.height)});
                  });
                  return out;
                }"""
            )
            rows = pg.evaluate(
                """() => {
                  const t = document.querySelector('#btab tbody');
                  return t ? t.querySelectorAll('tr.rowlink').length : 0;
                }"""
            )
            print(f"== {name} {path}")
            print("   svgs:", info["svgCount"], "clipped:", info["clipped"][:4], "tableRows:", rows)
            for kind, text in msgs:
                if kind in ("error", "pageerror"):
                    errors.append((name, kind, text))
                    print("   !!", kind, text[:200])
            pg.close()
        b.close()
    if errors:
        print("\nERRORS:", json.dumps(errors, indent=1)[:2000])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run())

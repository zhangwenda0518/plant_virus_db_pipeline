"""Offline browser regression and byte-for-byte source checks; run after build.py."""

import csv
import hashlib
import io
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright
from build import OUT, CACHE, CROPS, STAGES


def verify_layers(t):
    with zipfile.ZipFile(CACHE / "importantcrops.zip") as archive:
        for i, (name, cn, *_) in enumerate(CROPS):
            t.click(f'#strip [data-index="{i}"]')
            t.wait_for_function(f"cropIndex==={i}")
            assert t.inner_text("#title").startswith(cn)
            hashes = t.evaluate("""async () => Promise.all(data.map(async view=>{
              const digest=await crypto.subtle.digest('SHA-256',view);
              return Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,'0')).join('');
            }))""")
            arrays = []
            for k, scenario in enumerate(STAGES):
                t.click(f'#tabs [data-id="{k}"]')
                assert t.evaluate("active") == k
                path = f"importantcrops/{i + 1:02}_{name}{scenario}.tif"
                with Image.open(io.BytesIO(archive.read(path))) as f:
                    dx, dy, _ = f.tag_v2[33550]
                    a = np.array(f, dtype="<f4")
                assert hashlib.sha256(a.tobytes()).hexdigest() == hashes[k], path
                arrays.append(a)
            valid = np.isfinite(arrays).all(axis=0)
            for threshold in [5, 60, 95]:
                t.eval_on_selector(
                    "#limit",
                    "(el,x)=>{el.value=x;el.dispatchEvent(new Event('input'))}",
                    threshold,
                )
                area = t.eval_on_selector_all(
                    ".stat", "els=>els.map(e=>+e.dataset.area)"
                )
                for k, a in enumerate(arrays):
                    n = np.count_nonzero(a[valid].astype(float) >= threshold / 100)
                    assert abs(area[k] - dx * dy * n / 1e10) < 0.000051, (
                        name,
                        threshold,
                        k,
                    )
    print("Verified browser float bytes against all 36 TIFFs and 108 area results.")


def verify_controls(t):
    t.eval_on_selector(
        "#limit", "(el)=>{el.value=60;el.dispatchEvent(new Event('input'))}"
    )
    for q, i in [
        ("corn", 1),
        ("土豆", 4),
        ("Camellia sinensis", 9),
        ("香蕉", 11),
        ("Rice", 0),
    ]:
        t.fill("#search", q)
        t.press("#search", "Enter")
        t.wait_for_function(f"cropIndex==={i}")
    t.fill("#search", "Definitely absent")
    assert "未找到" in t.inner_text("#results")
    t.press("#search", "Escape")
    t.click("#compare")
    t.select_option("#left", "0")
    t.select_option("#right", "2")
    t.mouse.move(1, 1)
    t.screenshot(path=OUT / "crop-atlas-preview.png")
    t.press("#divider", "ArrowRight")
    assert t.get_attribute("#divider", "aria-valuenow") == "55"
    t.click("#difference")
    t.mouse.move(1, 1)
    t.screenshot(path=OUT / "crop-atlas-difference.png")
    for left, right in [(0, 1), (0, 2), (1, 2)]:
        t.select_option("#left", str(left))
        t.select_option("#right", str(right))
        assert t.evaluate("[leftId,active]") == [left, right]
        assert t.evaluate("""()=>{
          const pixels=layers[3].getContext('2d').getImageData(0,0,W,H).data;
          for(let i=0;i<N;i+=67){
            const delta=data[active][i]-data[leftId][i];
            if(!Number.isFinite(delta)){if(pixels[4*i+3]!==0)return false;continue}
            const rgb=diffLut[Math.round(Math.max(0,Math.min(1,Math.fround(.5+delta/.6)))*1024)];
            if(pixels[4*i+3]!==255||rgb.some((v,n)=>pixels[4*i+n]!==v))return false;
          }
          return true;
        }""")
        t.click("#swap")
        assert t.evaluate("[leftId,active]") == [right, left]
    t.click("#plus")
    t.locator("#map").click(position={"x": 640, "y": 255})
    state = t.evaluate("[pinned,zoom,active,leftId,cut]")
    assert state[0] >= 0 and state[1] > 1
    t.click("#prev")
    t.wait_for_function("cropIndex===11")
    assert t.evaluate("[pinned,zoom,active,leftId,cut]") == state
    assert t.locator("#readings .change").count() == 1
    with t.expect_download() as d:
        t.click("#shot")
    assert d.value.suggested_filename == "Banana-RCP4.5-minus-RCP8.5.png"
    with Image.open(d.value.path()) as f:
        assert f.format == "PNG"
        f.verify()
    with t.expect_download() as d:
        t.click("#csv")

    def rows(p):
        with Path(p).open(encoding="utf-8-sig", newline="") as f:
            return [
                (r[2], int(r[5]), int(r[6]), float(r[7]), int(r[8]), float(r[9]))
                for r in list(csv.reader(f))[1:]
            ]

    values = rows(d.value.path())
    assert len(values) == 36 and values == rows(OUT / "crop-atlas-areas.csv")
    t.click("#difference")
    t.evaluate("()=>{selectCrop(3);selectCrop(5);selectCrop(7)}")
    t.wait_for_function("cropIndex===7")
    t.click("#next")
    t.wait_for_function("cropIndex===8")
    t.set_viewport_size({"width": 375, "height": 830})
    t.click("#difference")
    t.click("#compare")
    assert t.evaluate("document.body.scrollWidth<=innerWidth")
    assert t.locator("#divider").is_visible()
    print("Verified search, swipe, differences, switching, PNG, CSV and mobile width.")


if __name__ == "__main__":
    with sync_playwright() as p:
        browser = p.chromium.launch()
        t = browser.new_page(
            viewport={"width": 1380, "height": 1030},
            offline=True,
            accept_downloads=True,
        )
        t.set_default_timeout(20000)
        errors = []
        t.on("pageerror", lambda e: errors.append(str(e)[:180]))
        t.goto((OUT / "crop-atlas.html").as_uri())
        t.wait_for_selector(".stat")
        verify_layers(t)
        verify_controls(t)
        assert not errors, errors
        browser.close()

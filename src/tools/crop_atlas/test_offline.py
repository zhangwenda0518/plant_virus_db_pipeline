from playwright.sync_api import sync_playwright
from offline import dest

with sync_playwright() as p:
    b = p.chromium.launch()
    t = b.new_page(offline=True, viewport={"width": 1360, "height": 960})
    t.set_default_timeout(5000)
    errors = []
    t.on("pageerror", lambda e: errors.append(str(e)))
    t.goto((dest / "index.html").as_uri())
    f = t.frame_locator("iframe")
    f.locator(".stat").first.wait_for()
    print(f.locator("#title").inner_text())
    t.click("#z")
    f.locator("#msg:not(:empty)").wait_for()
    print(f.locator("#msg").inner_text())
    t.screenshot(path=dest / "preview.png")
    f.locator("#c").select_option("6")
    f.locator("#d").select_option("1")
    f.locator("#apply").click()
    from playwright.sync_api import expect

    expect(f.locator("#msg")).to_contain_text("2070")
    t.fill("#q", "barley")
    t.press("#q", "Enter")
    expect(f.locator("#label")).to_contain_text("Barley")
    t.fill("#q", "corn")
    t.press("#q", "Enter")
    expect(f.locator("#label")).to_contain_text("Maize")
    t.click("#g")
    expect(f.locator("#title")).to_contain_text("玉米")
    assert not errors, errors
    print("Offline test passed")
    b.close()

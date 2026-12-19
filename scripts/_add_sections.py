from pathlib import Path

# ---------------- generator: sections in the payload
p = Path("scripts/build_overview.py")
s = p.read_text(encoding="utf-8")

anchor = '''    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),'''
assert s.count(anchor) == 1
s = s.replace(anchor, '''    SECTION_DEFS = [
        ("Sequences & reference", "序列与参考", 4),
        ("Primers & detection", "引物与检测", 4),
        ("Immunity & chemistry", "免疫与化学", 1),
        ("Hosts, vectors & transmission", "宿主·介体·传播", 3),
        ("Disease, quarantine & control", "病害·检疫·防控", 4),
        ("Coverage quality", "覆盖质量", 4),
        ("Taxonomy & sequence features", "分类与序列特征", 6),
        ("Structures & knowledge", "结构与知识层", 4),
    ]
    secs = []
    pos = 0
    for i, (en, zh, n) in enumerate(SECTION_DEFS, 1):
        ids = []
        for pnl in ordered[pos:pos + n]:
            pnl["section"] = i
            ids.append(pnl["id"])
        secs.append({"id": i, "title": en, "title_zh": zh, "panels": ids})
        pos += n
    assert pos == len(ordered), (pos, len(ordered))

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sections": secs,''', 1)
p.write_text(s, encoding="utf-8")

# ---------------- page: sidebar + sectioned render + scrollspy
a = Path("src/web/site/coverage/overview/app.js")
js = a.read_text(encoding="utf-8")

old_render = '''    if (!grid) return;
    grid.innerHTML = panels.map(function (p) { return card(p, t(p.sub, p.sub_zh) || subOf(p), chipsOf(p)); }).join('');'''
new_render = '''    if (!grid) return;
    var secs = payload.sections || [];
    var bySec = {};
    panels.forEach(function (p) { (bySec[p.section || 1] = bySec[p.section || 1] || []).push(p); });
    var toc = document.getElementById('toc');
    if (toc) {
      toc.innerHTML = secs.map(function (s) {
        return '<a href="#sec-' + s.id + '"><span class="n">' + s.id + '</span>' +
          t(s.title, s.title_zh) + '<span class="c">' + (bySec[s.id] || []).length + '</span></a>';
      }).join('');
    }
    grid.innerHTML = secs.map(function (s) {
      var inner = (bySec[s.id] || []).map(function (p) {
        return card(p, t(p.sub, p.sub_zh) || subOf(p), chipsOf(p));
      }).join('');
      return '<section class="sec" id="sec-' + s.id + '">' +
        '<div class="sec-head"><span class="num">' + s.id + '</span>' +
        '<h2>' + t(s.title, s.title_zh) + '</h2>' +
        '<span class="cnt">' + (bySec[s.id] || []).length + ' ' + t('panels', '个面板') + '</span></div>' +
        '<div class="grid">' + inner + '</div></section>';
    }).join('');'''
assert js.count(old_render) == 1
js = js.replace(old_render, new_render)

old_click = '''    // click a panel -> open its module (but let legend / tooltip clicks work)
    grid.querySelectorAll('.panel').forEach(function (sec) {'''
new_click = '''    // scrollspy for the section sidebar
    if ('IntersectionObserver' in window) {
      var links = {};
      (document.querySelectorAll('#toc a') || []).forEach(function (a) {
        links[a.getAttribute('href').slice(1)] = a;
      });
      var obs = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) {
          if (e.isIntersecting && links[e.target.id]) {
            Object.keys(links).forEach(function (k) { links[k].classList.remove('on'); });
            links[e.target.id].classList.add('on');
          }
        });
      }, { rootMargin: '-15% 0px -70% 0px' });
      document.querySelectorAll('.sec').forEach(function (s) { obs.observe(s); });
    }

    // click a panel -> open its module (but let legend / tooltip clicks work)
    grid.querySelectorAll('.panel').forEach(function (sec) {'''
assert js.count(old_click) == 1
js = js.replace(old_click, new_click)
a.write_text(js, encoding="utf-8")

# ---------------- page markup + styles
h = Path("src/web/site/coverage/overview/index.html")
t = h.read_text(encoding="utf-8")

old_body = '''<main class="wrap">
  <div class="grid" id="grid"></div>'''
new_body = '''<main class="wrap">
  <div class="layout">
    <aside class="toc" aria-label="Sections">
      <div class="toc-title">Sections</div>
      <nav id="toc"></nav>
    </aside>
    <div id="grid"></div>
  </div>'''
assert t.count(old_body) == 1
t = t.replace(old_body, new_body)

old_css = '''.chartbox{position:relative;height:230px}'''
new_css = '''.layout{display:flex;gap:16px;align-items:flex-start}
#grid{flex:1;min-width:0}
.toc{position:sticky;top:14px;flex:0 0 212px;background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px 8px}
.toc-title{font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:#95a3b0;padding:2px 8px 6px}
.toc a{display:flex;align-items:center;gap:7px;font-size:12px;padding:5px 8px;border-radius:6px;color:#3d566e;line-height:1.3}
.toc a:hover{background:#f4f7fa;text-decoration:none}
.toc a.on{background:#eaf3ee;color:#1e7a4b;font-weight:650}
.toc a .n{display:inline-flex;align-items:center;justify-content:center;min-width:17px;height:17px;border-radius:4px;background:#eef2f6;font-size:10px;color:#5d6b7a}
.toc a.on .n{background:#2c6e49;color:#fff}
.toc a .c{margin-left:auto;font-size:10px;color:#95a3b0}
.sec{margin-bottom:14px;scroll-margin-top:14px}
.sec-head{display:flex;align-items:center;gap:8px;margin:16px 0 8px}
.sec-head .num{display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:6px;background:#1a5276;color:#fff;font-size:11.5px;font-weight:700}
.sec-head h2{margin:0;font-size:15px;color:var(--ink)}
.sec-head .cnt{margin-left:auto;font-size:11px;color:#95a3b0}
.sec .grid{margin:0}
.chartbox{position:relative;height:230px}'''
assert t.count(old_css) == 1
t = t.replace(old_css, new_css)

old_mq = '''@media (max-width:760px){.chartbox{height:200px}}'''
new_mq = '''@media (max-width:980px){.layout{display:block}.toc{position:static;margin-bottom:10px;overflow-x:auto}.toc nav{display:flex;gap:4px}.toc a{white-space:nowrap}.toc-title{display:none}}
@media (max-width:760px){.chartbox{height:200px}}'''
assert t.count(old_mq) == 1
t = t.replace(old_mq, new_mq)

t = t.replace('/coverage/overview/app.js?v=8', '/coverage/overview/app.js?v=9')
h.write_text(t, encoding="utf-8", newline="")
print("sections + sidebar wired")

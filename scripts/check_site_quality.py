# -*- coding: utf-8 -*-
"""站点质量门：对 src/web/site/ 静态网站做一次性全面体检。

用法：python scripts/check_site_quality.py [--quiet]
退出码：0 = 全部通过（可有 warning）；1 = 存在 FAIL。可挂 pre-commit / CI。

检查面：
  A. 页面注册表一致性 —— 文件存在、head 完备（charset/lang/viewport/favicon/
     title/description/canonical/og/robots noindex）、site-nav 引用、JSON-LD 可解析
  B. sitemap.xml —— 可解析、URL 集与注册表 canonical 完全一致
  C. robots.txt —— Sitemap 行指向 SITE_BASE/sitemap.xml
  D. lib/site-version.js —— 存在且版本号与 DATA_VERSION 一致
  E. 内链解析 —— 所有页面 href/src 引用的站内路径必须落到 src/web/site/ 真实文件
     或 nginx 已声明的动态路由前缀；相对路径按页面所在目录解析
  F. 部署根卫生 —— src/web/site/ 下不允许 .orig*/.bak*/hosted_*/__pycache__/.pyc
  G. JSON 可解析 —— src/web/site/ 下全部 .json（>30MB 跳过并告警）
  H. DATA_VERSION —— VERSION= 行存在且为 ISO 日期
  I. 体积预算 —— 单页 HTML > 300KB 告警（不判失败）
"""
import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_pages as SP  # noqa: E402

# nginx plant-virus.conf 中 proxy_pass / 独立应用的动态路由前缀（不存在于 src/web/site/，
# 但页面可以合法引用）。换 nginx 路由时同步维护。
DYNAMIC_ROUTES = [
    "/explorer/", "/primers/", "/onekp/", "/identify/", "/pamirdb/",
    "/literature/", "/knowledge/", "/structures3d/", "/foldweb/", "/vector/",
    "/species/", "/primer/", "/api/", "/reference/protein/",
    "/task-center/",  # 2026-12-17: 统一任务中心（Flask blueprint, :8072）
    "/analyze/api/",  # 2026-12-17: 分析工作台异步 API（:8073）
    # 工具与后台服务路由（nginx proxy_pass，无 src/web/site/ 文件；2026-12-18 补齐）
    "/taxablast/", "/orfann/", "/tools/sdt/", "/tools/phylo/",
    "/tools/wasm-consensus/", "/tools/walrus/", "/sra/", "/serratus/",
    "/protein_annotation/", "/ncbisub/", "/static-api/", "/dev/",
    "/account/", "/admin/", "/submit/api/",
    "/explorer/_dash-component-suites/", "/_dash-component-suites/",
    "/_dash-dependencies/", "/_dash-update-component/", "/_reload-hash/",
    # 301 跳转路由（不落文件，但引用合法）
    "/virus/", "/te/", "/te", "/uniprot3d/", "/uniprot3d", "/miRNA/", "/miRNA",
    "/methods.html", "/methods",  # 2026-12-06 并入 /help/#methods，nginx 301
    "/hosts/", "/hosts",  # 301 → /relations/#hosts
]

# nginx alias 型路由 → src/web/site/ 内路径（plant-virus.conf 同步维护）
ROUTE_ALIASES = [
    ("/reference/data/", "data/"),
    ("/photos/data/", "data/"),
]
# alias 目录型路由的目录索引页
ROUTE_INDEX_PAGES = {
    "/reference/": "reference_index.html",
    "/photos/": "photos.html",
}
# 前缀剥离后按 src/web/site/ 相对路径解析（/reference/segmented.html → src/web/site/segmented.html）
STRIP_PREFIX_ROUTES = ["/reference/", "/photos/"]

JUNK_RE = re.compile(r"(\.orig|\.bak|hosted_|\.pyc$)|(__pycache__)")
SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"

fails, warns = [], []


def fail(msg):
    fails.append(msg)


def warn(msg):
    warns.append(msg)


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def resolve_internal(url, page_dir):
    """站内 URL → src/web/site/ 文件路径；返回 (ok, 命中方式)。"""
    path = url.split("#", 1)[0].split("?", 1)[0]
    if not path or not path.startswith("/"):
        return None, "external"
    if path == "/":
        return os.path.join(SP.DOCS_ROOT, "index.html"), "file"
    if any(path == r.rstrip("/") or path.startswith(r) for r in DYNAMIC_ROUTES):
        return None, "dynamic"
    for prefix, target in ROUTE_ALIASES:
        if path.startswith(prefix):
            fs = os.path.join(SP.DOCS_ROOT, (target + path[len(prefix):]).replace("/", os.sep))
            return (fs, "file") if os.path.isfile(fs) else (None, "missing")
    if path in ROUTE_INDEX_PAGES:
        fs = os.path.join(SP.DOCS_ROOT, ROUTE_INDEX_PAGES[path])
        return (fs, "file") if os.path.isfile(fs) else (None, "missing")
    for prefix in STRIP_PREFIX_ROUTES:
        if path.startswith(prefix) and len(path) > len(prefix):
            fs = os.path.join(SP.DOCS_ROOT, path[len(prefix):].replace("/", os.sep))
            if os.path.isfile(fs):
                return fs, "file"
            if path.endswith("/"):
                idx = os.path.join(fs, "index.html")
                if os.path.isfile(idx):
                    return idx, "dir-index"
            return None, "missing"
    fs = os.path.join(SP.DOCS_ROOT, path.lstrip("/").replace("/", os.sep))
    if os.path.isfile(fs):
        return fs, "file"
    # 目录型路由 /xxx/ → src/web/site/xxx/index.html
    if path.endswith("/"):
        idx = os.path.join(SP.DOCS_ROOT, path.lstrip("/").replace("/", os.sep), "index.html")
        if os.path.isfile(idx):
            return idx, "dir-index"
    return None, "missing"


def check_page(p):
    rel = p["file"]
    fs = os.path.join(SP.DOCS_ROOT, rel.replace("/", os.sep))
    if not os.path.isfile(fs):
        fail("A missing file: %s" % rel)
        return
    src = read(fs)
    head = src[:src.find("</head>")] if "</head>" in src else ""
    tag = "A %s" % rel

    if not re.search(r"<html[^>]*\blang=", src[:200]):
        fail(tag + ": <html> missing lang")
    if len(re.findall(r"<meta\s+charset", head, re.I)) != 1:
        fail(tag + ": charset meta not exactly 1")
    if len(re.findall(r"name=[\"']viewport", head)) != 1:
        fail(tag + ": viewport meta not exactly 1")
    if len(re.findall(r"rel=\"(?:shortcut )?icon\"", head)) != 1:
        fail(tag + ": favicon link not exactly 1")
    if "<title" not in head or "</title>" not in head:
        fail(tag + ": missing title")

    is_stub = p["kind"] == "stub" or p.get("noindex")
    if not is_stub:
        if len(re.findall(r"name=\"description\"", head)) != 1:
            fail(tag + ": description meta not exactly 1")
        if p["url"]:
            want = SP.canonical_url(p["url"])
            m = re.search(r'rel="canonical" href="([^"]+)"', head)
            if not m:
                fail(tag + ": missing canonical")
            elif m.group(1) != want:
                fail(tag + ": canonical %s != %s" % (m.group(1), want))
        for prop in ("og:title", "og:description", "og:url"):
            if 'property="%s"' % prop not in head:
                fail(tag + ": missing %s" % prop)
    else:
        if "noindex" not in head:
            fail(tag + ": stub page missing robots noindex")

    if not is_stub and "site-nav.js" not in src and rel != "index.html":
        fail(tag + ": site-nav.js not included")

    for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', head, re.S):
        try:
            json.loads(m.group(1))
        except ValueError as e:
            fail(tag + ": invalid JSON-LD (%s)" % e)
    if not is_stub and p["kind"] in ("hub", "dataset") and "application/ld+json" not in head:
        fail(tag + ": JSON-LD expected for kind=%s" % p["kind"])

    size = os.path.getsize(fs)
    if size > 300 * 1024:
        warn("I %s: %.0f KB HTML (budget 300KB)" % (rel, size / 1024))


def check_links():
    route_hits = file_hits = missing = 0
    for root, dirs, files in os.walk(SP.DOCS_ROOT):
        dirs[:] = [d for d in dirs if d != "__pycache__" and not d.startswith("backup-")]
        if "__pycache__" in root:
            continue
        for fn in files:
            if not fn.endswith(".html"):
                continue
            fs = os.path.join(root, fn)
            rel = os.path.relpath(fs, SP.DOCS_ROOT).replace(os.sep, "/")
            # 下载中心保存的是第三方监管页面快照，其中的根相对链接属于原站。
            if rel.startswith("downloads/regulatory/"):
                continue
            src = read(fs)
            # Markup inside <script>/<style>/comments is not a rendered link and
            # routinely contains JS string concatenation fragments.
            src = re.sub(r"<!--.*?-->", "", src, flags=re.S)
            src = re.sub(r"<script\b[^>]*>.*?</script>", "", src, flags=re.S | re.I)
            src = re.sub(r"<style\b[^>]*>.*?</style>", "", src, flags=re.S | re.I)
            for m in re.finditer(r'(?:href|src)="([^"]+)"', src):
                u = m.group(1)
                if u.startswith(("http://", "https://", "mailto:", "javascript:", "data:", "#")):
                    continue
                if not u.startswith("/"):
                    u2 = os.path.normpath(os.path.join(os.path.dirname(rel), u)).replace("\\", "/")
                else:
                    u2 = u
                target, how = resolve_internal(u2, rel)
                if how == "file" or how == "dir-index":
                    file_hits += 1
                elif how == "dynamic" or how == "external":
                    route_hits += 1
                else:
                    missing += 1
                    fail("E %s: broken ref %s" % (rel, u))
    print("E links: %d file hits, %d external/dynamic, %d missing" % (file_hits, route_hits, missing))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    # A. registry & heads
    for p in SP.PAGES:
        check_page(p)

    # B. sitemap
    sm = os.path.join(SP.DOCS_ROOT, "sitemap.xml")
    if os.path.isfile(sm):
        try:
            root = ET.parse(sm).getroot()
            sm_urls = {e.text for e in root.iter(SITEMAP_NS + "loc")}
            want = {SP.canonical_url(p["url"]) for p in SP.sitemap_entries() if p.get("url")}
            if sm_urls != want:
                only_sm = sm_urls - want
                only_want = want - sm_urls
                fail("B sitemap mismatch; extra=%s missing=%s" % (sorted(only_sm), sorted(only_want)))
        except ET.ParseError as e:
            fail("B sitemap unparseable: %s" % e)
    else:
        fail("B sitemap.xml missing")

    # C. robots
    robots = read(os.path.join(SP.DOCS_ROOT, "robots.txt")) if os.path.exists(
        os.path.join(SP.DOCS_ROOT, "robots.txt")) else ""
    if ("Sitemap: " + SP.SITE_BASE + "/sitemap.xml") not in robots:
        fail("C robots.txt Sitemap line must be: Sitemap: %s/sitemap.xml" % SP.SITE_BASE)

    # D. site-version.js
    sv = os.path.join(SP.DOCS_ROOT, "lib", "site-version.js")
    ver = SP.data_version()
    if not os.path.isfile(sv):
        fail("D lib/site-version.js missing (run build_site_meta.py)")
    elif ver:
        if ("version: \"%s\"" % ver) not in read(sv) and ("version: '%s'" % ver) not in read(sv):
            fail("D site-version.js version != DATA_VERSION (%s)" % ver)

    # E. links
    check_links()

    # F. web-root hygiene
    for root, dirs, files in os.walk(SP.DOCS_ROOT):
        for d in list(dirs):
            if d == "__pycache__":
                fail("F __pycache__ in web root: %s" % os.path.relpath(os.path.join(root, d), SP.DOCS_ROOT))
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if JUNK_RE.search(fn):
                fail("F junk in web root: %s" % os.path.relpath(os.path.join(root, fn), SP.DOCS_ROOT))

    # G. JSON parse
    for root, dirs, files in os.walk(SP.DOCS_ROOT):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if not fn.endswith(".json"):
                continue
            fs = os.path.join(root, fn)
            if os.path.getsize(fs) > 30 * 1024 * 1024:
                warn("G %s: >30MB skipped" % os.path.relpath(fs, SP.DOCS_ROOT))
                continue
            try:
                with open(fs, encoding="utf-8") as f:
                    json.load(f)
            except (ValueError, UnicodeDecodeError) as e:
                fail("G invalid JSON %s: %s" % (os.path.relpath(fs, SP.DOCS_ROOT), e))

    # H. DATA_VERSION
    if not ver:
        fail("H DATA_VERSION missing or no VERSION= line")
    elif not re.match(r"^\d{4}-\d{2}-\d{2}$", ver):
        fail("H DATA_VERSION VERSION not ISO date: %s" % ver)

    if not args.quiet:
        for w in warns:
            print("WARN  " + w)
    if fails:
        print("\n== FAIL (%d) ==" % len(fails))
        for f in fails:
            print("  " + f)
        sys.exit(1)
    print("\nPASS — %d pages, %d warnings" % (len(SP.PAGES), len(warns)))


if __name__ == "__main__":
    main()

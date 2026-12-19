# -*- coding: utf-8 -*-
"""
serratus_app_v2.py — PVDP 模块 26 v2：Serratus 植物病毒科 · Run/OTU/Contig 展示
参照 src/tools/sra_surveillance（STAT）的服务端渲染多页架构。

路由:
  /serratus/            默认落到 /serratus/overview（概览）
  /serratus/search      候选检索页（index.html）
  /serratus/family      科 -> Run（42 科口径 + 门1-4 漏斗）
  /serratus/otu         OTU 浏览器
  /serratus/contig      明确植物样本 contig 浏览器
  /serratus/compare     Serratus vs OpenVirome
  /serratus/methods     方法与口径
  /serratus/api/*       原有 JSON + 新增 family/otu/contig CSV 导出

只读 SQLite；Python 3.8 兼容；端口 5012（本地测试）/ systemd 部署时 5011。
"""
import csv
import io
import json
import os
import re
import sqlite3
import threading
import sys as _sys
from urllib.parse import quote

from flask import Flask, Response, jsonify, redirect, request, send_file

_sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso

HERE = os.path.dirname(os.path.abspath(__file__))
SERRATUS_DATA_DIR = os.path.normpath(os.path.join(HERE, "..", "..", "..", "data", "modules", "serratus_explorer"))
DB = os.path.join(SERRATUS_DATA_DIR, "serratus_v2.db")

app = Flask(__name__)
pvdb_sso.install_identity(app, whoami_path="/serratus/whoami")


_WARMED = {"done": False}


@app.before_request
def _warm_once():
    """首次请求时后台预热热表，让整库常驻内存（DB 仅 128MB）。"""
    if _WARMED["done"]:
        return
    _WARMED["done"] = True
    try:
        import threading

        def _run():
            try:
                c = sqlite3.connect(DB, check_same_thread=False)
                c.execute("PRAGMA query_only=1")
                c.execute("PRAGMA cache_size=-1048576")
                c.execute("PRAGMA mmap_size=1073741824")
                for q in ("SELECT COUNT(*) FROM candidates",
                          "SELECT * FROM agg_overview",
                          "SELECT organism, runs, cand FROM agg_host ORDER BY cand DESC LIMIT 100",
                          "SELECT country, runs, cand FROM agg_country ORDER BY cand DESC LIMIT 100",
                          "SELECT * FROM sv_meta",
                          "SELECT half, status, COUNT(*) FROM sv_logan GROUP BY half, status"):
                    c.execute(q).fetchall()
                c.close()
            except Exception:
                pass
        threading.Thread(target=_run, daemon=True).start()
    except Exception:
        pass


@app.after_request
def no_cache_html(resp):
    """HTML 一律不缓存：避免用户拿到旧版页面/旧 JS。"""
    if resp.mimetype == "text/html":
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
    return resp

PER_PAGE = 60
# 12 个纯植物病毒科（VMR 4,149 属全量裁决：科内无 mixed/非植物属）——门2 属未定放行白名单
PURE_FAMS = ("Aspiviridae", "Benyviridae", "Betaflexiviridae", "Bromoviridae",
             "Closteroviridae", "Fimoviridae", "Kitaviridae", "Potyviridae",
             "Secoviridae", "Tospoviridae", "Tymoviridae", "Virgaviridae")
PURE_SQL = "(" + ",".join("?" * len(PURE_FAMS)) + ")"
ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}


def esc(v):
    s = "" if v is None else str(v)
    return "".join(ESC.get(c, c) for c in s)


def fmt(n):
    try:
        return "{:,}".format(int(n))
    except (TypeError, ValueError):
        return esc(n)


_conn = None


def get_db():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB, check_same_thread=False)
        _conn.execute("PRAGMA query_only=1")
        _conn.execute("PRAGMA cache_size=-1048576")    # 1GB page cache（ECS 14GB 内存）
        _conn.execute("PRAGMA mmap_size=1073741824")   # 1GB mmap
    return _conn


_CACHE = {}
_IDX = {"conn": None, "missing": False}
IDX_DB = os.path.join(SERRATUS_DATA_DIR, "contig_index.db")


def get_idx():
    """run→contig 元数据索引库（独立文件，可缺失）。"""
    if _IDX["missing"]:
        return None
    if _IDX["conn"] is None:
        if not os.path.exists(IDX_DB):
            _IDX["missing"] = True
            return None
        _IDX["conn"] = sqlite3.connect(IDX_DB, check_same_thread=False)
        _IDX["conn"].execute("PRAGMA query_only=1")
        _IDX["conn"].execute("PRAGMA cache_size=-262144")
        _IDX["conn"].execute("PRAGMA mmap_size=536870912")
    return _IDX["conn"]
_TABLES = {"checked": False, "names": set()}


def _has_table(name):
    if not _TABLES["checked"]:
        _TABLES["names"] = {r["name"] for r in rows(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        _TABLES["checked"] = True
    return name in _TABLES["names"]


def cached(key, fn, ttl=300):
    """进程内小缓存：只用于与筛选无关的基线条数/聚合。"""
    import time
    now = time.time()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    val = fn()
    _CACHE[key] = (now, val)
    return val


def rows(sql, params=()):
    db = get_db()
    cur = db.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def one(sql, params=()):
    r = rows(sql, params)
    return r[0] if r else {}


def _parse_otu(value):
    """Accept both 1205 and the fmt()-rendered 1,205 used in page links."""
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


FULL_FASTA = os.path.join(SERRATUS_DATA_DIR, "plant_contigs_all.fa")
FULL_FASTA_GZ = os.path.join(SERRATUS_DATA_DIR, "plant_contigs_all.fa.gz")

_V4_SEQ = {"data": None}
_V4_LOCK = threading.Lock()


def _v4_sequences():
    """contig name -> sequence: full 39,944 mirror, v4 file as fallback."""
    if _V4_SEQ["data"] is None:
        with _V4_LOCK:
            if _V4_SEQ["data"] is None:
                data = {}
                path = FULL_FASTA if os.path.exists(FULL_FASTA) else os.path.join(SERRATUS_DATA_DIR, "v4_contigs.fa")
                if os.path.exists(path):
                    name, chunks = None, []
                    with open(path, "r", encoding="utf-8", errors="replace") as fh:
                        for line in fh:
                            if line.startswith(">"):
                                if name:
                                    data[name] = "".join(chunks)
                                name = line[1:].split()[0]
                                chunks = []
                            elif name:
                                chunks.append(line.strip())
                    if name:
                        data[name] = "".join(chunks)
                _V4_SEQ["data"] = data
    return _V4_SEQ["data"]


_SEQ_NAMES = {"data": None}
_SEQ_LOCK = threading.Lock()


def _seq_contigs():
    """Every contig name with a local sequence (v4 FASTA + sv_otu_seq reps)."""
    if _SEQ_NAMES["data"] is None:
        with _SEQ_LOCK:
            if _SEQ_NAMES["data"] is None:
                names = set(_v4_sequences())
                names.update(r["contig"] for r in rows(
                    "SELECT contig FROM sv_otu_seq WHERE seq IS NOT NULL"))
                _SEQ_NAMES["data"] = names
    return _SEQ_NAMES["data"]


# ---------------------------------------------------------------- layout
CSS = """
*{box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'PingFang SC','Microsoft YaHei',sans-serif;
 margin:0;background:#f4f6f8;color:#2c3e50;font-size:14px}
header.top{background:linear-gradient(135deg,#134e6f 0%,#1a5276 45%,#1f6fa9 100%);color:#fff;padding:16px 0 0}
.wrap{max-width:1440px;margin:0 auto;padding:0 22px}
header.top h1{margin:0;font-size:20px;letter-spacing:.4px}
header.top p{margin:5px 0 12px;color:rgba(255,255,255,.82);font-size:12.5px}
nav.tabs{display:flex;gap:2px;flex-wrap:wrap}
nav.tabs a{color:rgba(255,255,255,.85);text-decoration:none;padding:8px 15px;font-size:13.5px;
 border-radius:8px 8px 0 0}
nav.tabs a:hover{background:rgba(255,255,255,.14);color:#fff}
nav.tabs a.on{background:#f4f6f8;color:#12324a;font-weight:650}
main{padding:18px 0 40px}
.card{background:#fff;border:1px solid #e3eaf0;border-radius:10px;padding:16px 18px;
 box-shadow:0 1px 4px rgba(20,50,74,.04);margin-bottom:16px;min-width:0}
.card h2{margin:0 0 12px;font-size:15px;color:#12324a;display:flex;align-items:center;gap:8px}
.card h2 .n{background:#eef5fa;color:#1f6fa9;font-size:11px;padding:2px 8px;border-radius:10px;font-weight:600}
.grid{display:grid;gap:14px}
.g4{grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}
.g2{grid-template-columns:repeat(auto-fit,minmax(340px,1fr))}
.stat{background:#fff;border:1px solid #e3eaf0;border-radius:10px;padding:14px 16px}
.stat .k{font-size:11.5px;color:#7b8c9c;letter-spacing:.4px;text-transform:uppercase}
.stat .v{font-size:23px;font-weight:680;color:#12324a;margin-top:4px;font-variant-numeric:tabular-nums}
.stat .s{font-size:11.5px;color:#7b8c9c;margin-top:2px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:7px 9px;text-align:left;border-bottom:1px solid #eef3f7;white-space:nowrap}
th{background:#f8fbfd;font-weight:600;color:#3d5163;font-size:11.5px;text-transform:uppercase;
 letter-spacing:.3px;position:sticky;top:0;z-index:1}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
tr:hover td{background:#fafcfe}
.scroll{max-height:640px;overflow:auto;border:1px solid #e3eaf0;border-radius:8px}
.tag{display:inline-block;padding:1px 7px;border-radius:9px;font-size:11px;font-weight:600}
.tRNA{background:#e6f5ec;color:#1f8a5f}.tDNA{background:#e8f1fb;color:#1f6fa9}
.tViroid{background:#fdf3e2;color:#a9761a}.tFungal{background:#f0edf8;color:#6b4f9e}
.tNo{background:#f2f4f6;color:#8a9aa8}
.bar{height:5px;border-radius:3px;background:#e8eef3;overflow:hidden;margin-top:4px}
.bar>i{display:block;height:100%;background:linear-gradient(90deg,#4a9fd4,#1f6fa9)}
.note{background:#f8fbfd;border-left:3px solid #1f6fa9;padding:10px 14px;border-radius:0 7px 7px 0;
 font-size:12.5px;color:#42586a;margin:12px 0}
.warn{background:#fdf8ee;border-left:3px solid #d9a52a;padding:10px 14px;border-radius:0 7px 7px 0;
 font-size:12.5px;color:#7a5c14;margin:12px 0}
form.f{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
select,input[type=search]{padding:7px 11px;border:1px solid #cfdde8;border-radius:7px;font:inherit;font-size:13px;background:#fff}
button{padding:7px 15px;border:0;border-radius:7px;background:#1f6fa9;color:#fff;font:inherit;font-size:13px;font-weight:600;cursor:pointer}
button.gh{background:#eef5fa;color:#1f6fa9}
.pg{display:flex;gap:8px;align-items:center;margin-top:12px;font-size:12.5px;color:#7b8c9c}
.pg a{padding:4px 10px;border:1px solid #e3eaf0;border-radius:6px;background:#fff;text-decoration:none;color:#1f6fa9}
.mono{font-family:'SF Mono',Consolas,monospace;font-size:12px}
.ext{font-size:11px;color:#7b8c9c}
footer{margin-top:26px;padding:16px 0 0;border-top:1px solid #e3eaf0;font-size:12px;color:#7b8c9c;text-align:center;line-height:1.9}
a.dl{color:#1f6fa9;text-decoration:none;font-size:12.5px}
.subnav{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 12px}
.subnav a{background:#fff;border:1px solid #e3eaf0;color:#3d6b93;padding:6px 14px;
 border-radius:16px;cursor:pointer;font-size:13px;text-decoration:none;display:inline-block}
.subnav a:hover{background:#eef5fa}
.subnav a.on{background:#1f6fa9;border-color:#1f6fa9;color:#fff;font-weight:600}
.chart-grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:16px}
.chart-card{background:#fff;border:1px solid #e3eaf0;border-radius:10px;padding:12px 14px 8px;
 box-shadow:0 1px 4px rgba(20,50,74,.04);min-width:0}
.chart-card h2{margin:0 0 6px;font-size:14px;color:#12324a;display:flex;align-items:center;
 gap:8px;flex-wrap:wrap}
.chart-card h2 .n{background:#eef5fa;color:#1f6fa9;font-size:11px;padding:2px 8px;
 border-radius:10px;font-weight:600}
.chart-card h2 .lnk{margin-left:auto;font-size:12px;font-weight:400;color:#1f6fa9;
 text-decoration:none}
.chart-box{height:300px;width:100%}
.chart-foot{font-size:11.5px;color:#7b8c9c;line-height:1.5;margin-top:4px}
@media(max-width:900px){.chart-grid{grid-template-columns:1fr}}
"""

TABS = [
    ("/serratus/overview", "概览"),
    ("/serratus/search", "样本检索"),
    ("/serratus/taxonomy", "植物病毒"),
    ("/serratus/hosts", "宿主植物"),
    ("/serratus/novelty", "发现分级"),
]


def render(title, subtitle, active, body, extra_head=""):
    tabs = "".join(
        '<a href="%s"%s>%s</a>' % (h, ' class="on"' if h == active else "", t)
        for h, t in TABS)
    return """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s · Serratus 植物病毒科监测 | PVDP</title>
<meta name="description" content="Serratus plant virus family surveillance: browse overview, sample, taxonomy, host and discovery-tier views for plant virus candidates from Serratus RdRP v230110.">
<link rel="canonical" href="https://39.106.101.94/serratus/">
<link rel="stylesheet" href="/lib/design-tokens.css">
<style>%s</style>%s
</head><body>
<header class="top"><div class="wrap">
  <h1>Serratus 植物病毒科监测</h1>
  <p>%s</p>
  <nav class="tabs">%s</nav>
</div></header>
<main><div class="wrap">
%s
<footer>Serratus RdRP v230110 · LOGAN v1.2 · 数据 CC0 · 构建 2026-11-29<br>
<span class="ext">候选层：identity 50–100 · score≥50；窗口 45–89（新带）/ 90–100（已知档，按 Explorer 命名）· 覆盖层为 Explorer 全量 score≥10</span>
</footer>
</div></main>
<script src="/i18n.js?v=9"></script>
<script src="/lib/site-nav.js?v=14"></script>
</body></html>""" % (esc(title), CSS, extra_head, esc(subtitle), tabs, body)


def page_links(base_qs, page, total, per=PER_PAGE):
    pages = max(1, (total + per - 1) // per)
    out = []
    if page > 1:
        out.append('<a href="?%s&page=%d">‹ 上一页</a>' % (base_qs, page - 1))
    out.append("<span>第 %d / %d 页 · 共 %s 条</span>" % (page, pages, fmt(total)))
    if page < pages:
        out.append('<a href="?%s&page=%d">下一页 ›</a>' % (base_qs, page + 1))
    return '<div class="pg">%s</div>' % "".join(out)


# ---------------------------------------------------------------- pages
@app.route("/serratus/novelty")
def novelty_page():
    """发现分级：已知近缘 / 新种 / 新属 / 新科 候选（OTU 级）。"""
    lv = (request.args.get("level") or "").strip()
    fam = (request.args.get("family") or "").strip()
    w, p = [], []
    if lv:
        w.append("level = ?")
        p.append(lv)
    if fam:
        w.append("family = ?")
        p.append(fam)
    where = (" WHERE " + " AND ".join(w)) if w else ""
    counts = {r["level"]: r["n"] for r in rows(
        "SELECT level, COUNT(*) n FROM sv_novelty GROUP BY level")}
    data = rows("SELECT * FROM sv_novelty" + where +
                " ORDER BY CASE level WHEN 'new_family' THEN 1 WHEN 'new_genus' THEN 2 "
                "WHEN 'new_species' THEN 3 WHEN 'known' THEN 4 WHEN 'identity_missing' THEN 6 "
                "ELSE 5 END, best_len DESC LIMIT 300", p)
    fams = [r["family"] for r in rows("SELECT DISTINCT family FROM sv_novelty ORDER BY 1")]
    total = sum(counts.values())

    LV = [("known", "已知近缘", "identity ≥90（种内）", "#e8f1fb"),
          ("new_species", "新种候选", "80 ≤ identity <90", "#e6f5ec"),
          ("new_genus", "新属候选", "60 ≤ identity <80 或 纯科内属未定", "#fdf3e2"),
          ("new_family", "新科/高阶候选", "identity <60（推断，非分类学确证）", "#f0edf8"),
          ("mixed_unassigned", "混合科属未定", "混合科内属未定（门2 不列为新属）", "#f2f4f6"),
          ("identity_missing", "identity 缺失", "代表 run 无该科候选 identity，未分级", "#f2f4f6")]

    body = ['<div class="grid g4" style="margin-bottom:16px">']
    for k, name, desc, _ in LV:
        body.append('<div class="stat"><div class="k">%s</div><div class="v">%s</div>'
                    '<div class="s">%s</div></div>'
                    % (name, fmt(counts.get(k, 0)), desc))
    body.append("</div>")
    body.append('<div class="note">分级按 identity 档：<b>≥90</b> 已知种内、<b>80–89</b> 新种、'
                '<b>60–79</b> 新属、<b>&lt;60</b> 新科/高阶（推断，非分类学确证；阈值随属而异）。'
                '属未定且落在 12 个纯植物病毒科内者直接记新属候选。'
                'identity 取该 OTU 代表 run 在该科的最优比对。</div>')

    body.append('<div class="card"><h2>分级列表 <span class="n">%s / %s</span></h2>'
                % (fmt(len(data)), fmt(total)))
    body.append('<form class="f"><select name="level"><option value="">全部级别</option>')
    for k, name, _, _ in LV:
        body.append('<option value="%s"%s>%s（%s）</option>'
                    % (k, " selected" if k == lv else "", name, fmt(counts.get(k, 0))))
    body.append('</select><select name="family"><option value="">全部科</option>')
    for f in fams:
        body.append('<option%s>%s</option>' % (' selected' if f == fam else "", esc(f)))
    body.append('</select><button>筛选</button>'
                '<a class="dl" href="/serratus/api/novelty.csv?level=%s&family=%s">导出 CSV</a></form>'
                % (esc(lv), esc(fam)))
    body.append('<div class="scroll"><table><thead><tr><th>级别</th><th>OTU</th><th>科</th>'
                '<th>属</th><th class="num">identity</th><th class="num">长度</th>'
                '<th class="num">contigs</th><th class="num">runs</th><th>宿主</th>'
                '<th>序列</th></tr></thead><tbody>')
    for r in data:
        name = {"known": "已知近缘", "new_species": "新种候选",
                "new_genus": "新属候选", "new_family": "新科/高阶候选",
                "identity_missing": "identity 缺失"}.get(
                    r["level"], "混合科属未定")
        body.append('<tr><td>%s</td><td class="num">%s</td><td>%s</td><td><i>%s</i></td>'
                    '<td class="num">%s</td><td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td><td class="ext">%s</td>'
                    '<td><a class="dl" href="/serratus/api/otu_seq/%s">FASTA</a></td></tr>'
                    % (name, fmt(r["otu"]), esc(r["family"]), esc(r["genus"] or "—"),
                       esc(r["identity"] if r["identity"] is not None else "—"),
                       fmt(r["best_len"]), fmt(r["n_contigs"]), fmt(r["n_runs"]),
                       esc(r["host_labels"]), fmt(r["otu"])))
    body.append("</tbody></table></div></div>")
    return render("发现分级", "已知近缘 / 新种 / 新属 候选 · OTU 级", "/serratus/novelty",
                  "".join(body))


@app.route("/serratus/api/novelty.csv")
def api_novelty_csv():
    data = rows("SELECT * FROM sv_novelty ORDER BY level, best_len DESC")
    return _csv_response(["otu", "family", "genus", "level", "identity", "best_len",
                          "n_contigs", "n_runs", "host_labels"], data, "serratus_novelty.csv")


@app.route("/serratus/novel")
def novel_page():
    """新病毒发现：45-89 新带信号 + 纯植物病毒科内属未定 OTU（潜在新属/新种候选）。"""
    fam = (request.args.get("family") or "").strip()
    tier = (request.args.get("tier") or "").strip()
    minlen = request.args.get("minlen", 0, type=int) or 0
    page = max(1, request.args.get("page", 1, type=int))

    TIER_SQL = ("CASE WHEN best_len>=2000 AND n_contigs>=2 THEN 'A' "
                "WHEN best_len>=1500 THEN 'B' WHEN best_len>=1000 THEN 'C' ELSE 'D' END")
    base_w = (" WHERE genus_state='genus_unassigned' AND consensus_family IN " + PURE_SQL)
    w, p = [base_w], list(PURE_FAMS)
    if fam:
        w.append("consensus_family = ?")
        p.append(fam)
    if minlen:
        w.append("best_len >= ?")
        p.append(minlen)
    where = " AND ".join(w)
    if tier:
        where += " AND " + TIER_SQL + " = ?"
        p.append(tier)

    total = one("SELECT COUNT(*) c FROM sv_otu" + where, p)["c"]

    def _base():
        t = {r["t"]: r["n"] for r in rows(
            "SELECT " + TIER_SQL + " t, COUNT(*) n FROM sv_otu" + base_w + " GROUP BY t",
            list(PURE_FAMS))}
        nf = one("SELECT COUNT(DISTINCT consensus_family) c FROM sv_otu" + base_w,
                 list(PURE_FAMS))["c"]
        ba = one("SELECT COUNT(*) c FROM candidates WHERE window='45-89'")["c"]
        bp = one("SELECT COUNT(*) c FROM candidates WHERE window='45-89' "
                 "AND (host_label='plants' OR plant_exact=1)")["c"]
        vu = one("SELECT COUNT(*) c FROM sv_contig "
                 "WHERE pass_reason='pure_family_genus_unassigned'")["c"]
        return t, nf, ba, bp, vu
    mv = {r["k"]: r["v"] for r in rows(
        "SELECT k, v FROM sv_meta WHERE k LIKE 'novel_%'")}
    if "novel_tiers" in mv:
        tiers = {}
        for part in mv["novel_tiers"].split(","):
            k, _, v = part.partition(":")
            if k:
                tiers[k] = int(v or 0)
        nfams = int(mv.get("novel_nfams", 0))
        band_all = int(mv.get("novel_band_all", 0))
        band_plant = int(mv.get("novel_band_plant", 0))
        v4_un = int(mv.get("novel_v4_un", 0))
    else:
        tiers, nfams, band_all, band_plant, v4_un = cached("novel_base", _base, 600)
    fams = [r["consensus_family"] for r in rows(
        "SELECT DISTINCT consensus_family FROM sv_otu" + base_w + " ORDER BY 1",
        list(PURE_FAMS))]

    data = rows("SELECT otu, consensus_family, best_len, best_depth, best_run, n_contigs, "
                "n_runs, host_labels, " + TIER_SQL + " tier FROM sv_otu" + where +
                " ORDER BY tier ASC, best_len DESC LIMIT ? OFFSET ?",
                p + [PER_PAGE, (page - 1) * PER_PAGE])
    qs = "family=%s&tier=%s&minlen=%d" % (esc(fam), esc(tier), minlen)

    body = ['<div class="grid g4" style="margin-bottom:16px">']
    body.append('<div class="stat"><div class="k">新带候选（45-89）</div><div class="v">%s</div>'
                '<div class="s">植物样本 %s 条</div></div>' % (fmt(band_all), fmt(band_plant)))
    body.append('<div class="stat"><div class="k">潜在新病毒 OTU</div><div class="v">%s</div>'
                '<div class="s">12 纯植物病毒科内 · 属未定 · 覆盖 %d 科</div></div>'
                % (fmt(sum(tiers.values())), nfams))
    body.append('<div class="stat"><div class="k">A 级强候选</div><div class="v">%s</div>'
                '<div class="s">≥2kb 且 ≥2 contigs</div></div>' % fmt(tiers.get("A", 0)))
    body.append('<div class="stat"><div class="k">门1-4 属未定 contig</div><div class="v">%s</div>'
                '<div class="s">纯科例外放行</div></div>' % fmt(v4_un))
    body.append("</div>")

    # 分级说明
    body.append('<div class="card"><h2>候选分级 <span class="n">A–D</span></h2>')
    body.append('<table><thead><tr><th>等级</th><th>判据</th><th class="num">OTU 数</th>'
                '<th>解读</th></tr></thead><tbody>')
    tier_desc = [("A", "长度 ≥2kb 且 ≥2 条 contig", "近完整候选，优先做系统发育与基因组完成度评估"),
                 ("B", "长度 ≥1.5kb", "较长片段，可做 RdRP 域比对与属级归属判定"),
                 ("C", "长度 ≥1kb", "域级可分类片段，候选池主体"),
                 ("D", "长度 <1kb", "短片段，仅作检出记录")]
    for t, crit, note in tier_desc:
        body.append('<tr><td><span class="tag t%s">%s</span></td><td>%s</td>'
                    '<td class="num">%s</td><td class="ext">%s</td></tr>'
                    % ("A" if t == "A" else ("B" if t == "B" else ("C" if t == "C" else "E")),
                       t, crit, fmt(tiers.get(t, 0)), note))
    body.append("</tbody></table>")
    body.append('<div class="note">分级只用于排序优先级，<b>不等于已确证新种</b>：确证需系统发育定位 + 基因组完成度 + 与最近已知种的 ANI/氨基酸一致性阈值。'
                'OTU 层来自门1-4 通过的 10,452 条植物样本 contig 按科 90% 聚类。'
                '混合科（如 Rhabdoviridae / Phenuiviridae）的属未定 OTU 按门2 规则不进本表。</div></div>')

    # 候选表
    body.append('<div class="card"><h2>潜在新病毒 OTU <span class="n">属未定 · 纯植物病毒科</span></h2>')
    body.append('<form class="f"><select name="family"><option value="">全部科</option>')
    for f in fams:
        body.append('<option%s>%s</option>' % (' selected' if f == fam else "", esc(f)))
    body.append('</select><select name="tier"><option value="">全部分级</option>')
    for t in ("A", "B", "C", "D"):
        body.append('<option%s>%s 级</option>' % (' selected' if t == tier else "", t))
    body.append('</select><input name="minlen" size="6" placeholder="最短长度" value="%s">'
                % (str(minlen) if minlen else ""))
    body.append('<button>筛选</button>')
    body.append('<a class="dl" href="/serratus/api/novel_otu.csv?family=%s&tier=%s">导出 CSV</a></form>'
                % (esc(fam), esc(tier)))
    body.append('<div class="scroll"><table><thead><tr><th>等级</th><th>OTU</th><th>病毒科</th>'
                '<th class="num">长度</th><th class="num">深度</th><th class="num">contigs</th>'
                '<th class="num">runs</th><th>代表 Run</th><th>宿主标签</th><th>序列</th>'
                '</tr></thead><tbody>')
    for r in data:
        body.append('<tr><td><span class="tag t%s">%s</span></td><td class="num">%s</td>'
                    '<td>%s</td><td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td>'
                    '<td class="mono"><a class="dl" href="https://www.ncbi.nlm.nih.gov/sra/?term=%s">%s</a></td>'
                    '<td class="ext">%s</td><td><a class="dl" href="/serratus/api/otu_seq/%s">FASTA</a></td></tr>'
                    % ("A" if r["tier"] == "A" else ("B" if r["tier"] == "B" else ("C" if r["tier"] == "C" else "E")),
                       esc(r["tier"]), fmt(r["otu"]), esc(r["consensus_family"]),
                       fmt(r["best_len"]), esc(r["best_depth"]), fmt(r["n_contigs"]),
                       fmt(r["n_runs"]), esc(r["best_run"]), esc(r["best_run"]),
                       esc(r["host_labels"]), fmt(r["otu"])))
    body.append("</tbody></table></div>")
    body.append(page_links(qs, page, total))
    body.append("</div>")

    # 新带 run 证据
    band = rows("SELECT run_id, family, identity, score, n_reads, depth, organism, country, logan "
                "FROM candidates WHERE window='45-89' AND (host_label='plants' OR plant_exact=1) "
                "ORDER BY score DESC, n_reads DESC LIMIT 30")
    body.append('<div class="card"><h2>新带证据 · Run 层 <span class="n">identity 45-89 · 植物样本</span></h2>')
    body.append('<div class="scroll"><table><thead><tr><th>Run</th><th>病毒科</th>'
                '<th class="num">identity</th><th class="num">score</th><th class="num">reads</th>'
                '<th class="num">depth</th><th>物种</th><th>国家</th><th>Logan</th></tr></thead><tbody>')
    for r in band:
        body.append('<tr><td class="mono"><a class="dl" href="https://www.ncbi.nlm.nih.gov/sra/?term=%s">%s</a></td>'
                    '<td>%s</td><td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td><td><i>%s</i></td><td>%s</td>'
                    '<td>%s</td></tr>'
                    % (esc(r["run_id"]), esc(r["run_id"]), esc(r["family"]), esc(r["identity"]),
                       esc(r["score"]), fmt(r["n_reads"]), esc(r["depth"]), esc(r["organism"]),
                       esc(r["country"]),
                       '<span class="tag tRNA">有</span>' if r["logan"] else '<span class="tag tNo">无</span>'))
    body.append("</tbody></table></div>")
    body.append('<div class="note">新带 = 与 palmDB RdRP 簇 identity 45-89（已知档为 90-100）；'
                '该层是<b>信号层</b>，需经门3/门1/门2 与 OTU 化后才进入上面的「潜在新病毒 OTU」。</div></div>')

    # 年份趋势
    if mv.get("novel_years"):
        years = [{"y": p.split(":")[0], "n": int(p.split(":")[1])}
                 for p in mv["novel_years"].split(",") if ":" in p]
    else:
        years = cached("novel_years", lambda: rows(
        "SELECT substr(release_date,1,4) y, COUNT(*) n FROM candidates "
        "WHERE window='45-89' AND (host_label='plants' OR plant_exact=1) "
            "AND release_date >= '2005' GROUP BY y ORDER BY y"), 600)
    if years:
        mx = max(r["n"] for r in years) or 1
        body.append('<div class="card"><h2>新带证据年份分布 <span class="n">植物样本 · 45-89</span></h2>')
        body.append('<table><thead><tr><th>年份</th><th class="num">候选</th><th>占比</th>'
                    '</tr></thead><tbody>')
        for r in years:
            body.append('<tr><td>%s</td><td class="num">%s</td>'
                        '<td><div class="bar"><i style="width:%.1f%%"></i></div></td></tr>'
                        % (esc(r["y"]), fmt(r["n"]), 100.0 * r["n"] / mx))
        body.append("</tbody></table>")
        body.append('<div class="note">按 SRA release_date 统计；近年占比上升部分是 Logan/Serratus '
                    '快照与测序量增长共同作用，不作趋势外推。</div></div>')
    return render("新病毒发现", "45-89 新带信号 · 属未定纯科 OTU · 代表序列可下载",
                  "/serratus/novel", "".join(body))


@app.route("/serratus/genus")
def genus_page():
    fam = (request.args.get("family") or "").strip()
    src = (request.args.get("src") or "merged").strip()
    q = (request.args.get("q") or "").strip()
    only_multi = (request.args.get("multi") or "").strip() == "1"
    scope = "plant"
    FUNGAL = ("Mitoviridae", "Narnaviridae", "Totiviridae", "Chrysoviridae", "Orthototiviridae")
    w, p = [], []
    if scope == "plant":
        w.append("family NOT IN (%s)" % ",".join("?" * len(FUNGAL)))
        p.extend(FUNGAL)
    if fam:
        w.append("family = ?")
        p.append(fam)
    if only_multi:
        w.append("n_multi > 0")
    if q:
        w.append("genus LIKE ?")
        p.append("%" + q + "%")
    where = (" WHERE " + " AND ".join(w)) if w else ""
    table = {"orig": "sv_genus", "v280": "sv_genus_v280",
             "union": "sv_genus_union"}.get(src, "sv_genus_merged")
    data = rows("SELECT * FROM " + table + where + " ORDER BY otus DESC", p)
    tot = one("SELECT COUNT(DISTINCT genus) g, SUM(otus) o, SUM(n_multi) m FROM "
              + table + where, p)
    # tot 已在 data 查询后按同一 where 计算
    _wg_sql = {"orig": "SELECT COUNT(*) c FROM sv_otu WHERE genus != ''",
               "v280": "SELECT COUNT(*) c FROM sv_otu WHERE genus_v280 != ''",
               "union": "SELECT COUNT(*) c FROM sv_otu WHERE genus != '' OR genus_v280 != ''",
               "merged": "SELECT COUNT(*) c FROM sv_otu WHERE genus_merged != ''"}[src]
    withg = one(_wg_sql)["c"]
    if scope == "plant":
        _ph = ",".join("?" * len(FUNGAL))
        otu_all = one("SELECT COUNT(*) c FROM sv_otu WHERE consensus_family NOT IN (" + _ph + ")",
                      list(FUNGAL))["c"]
    else:
        otu_all = one("SELECT COUNT(*) c FROM sv_otu")["c"]
    fams = [r["family"] for r in rows(
        "SELECT DISTINCT family FROM " + table + where + " ORDER BY 1", p)]
    mv = {r["k"]: r["v"] for r in rows("SELECT k, v FROM sv_meta WHERE k LIKE 'unassigned_%'")}

    body = ['<div class="grid g4" style="margin-bottom:16px">']
    body.append('<div class="stat"><div class="k">已注释属（%s）</div><div class="v">%s</div>'
                '<div class="s">属-科经 VMR 一致性校验</div></div>'
                % ({"orig": "原始六工具", "v280": "280 复核", "union": "所有来源并集",
                    "merged": "三工具合并"}[src],
                   fmt(tot.get("g") or 0)))
    body.append('<div class="stat"><div class="k">有属注释 OTU（%s）</div><div class="v">%s</div>'
                '<div class="s">占 OTU 总数 %.1f%% · ≥2 工具 %s</div></div>'
                % ({"orig": "原始", "v280": "280", "union": "并集", "merged": "合并"}[src],
                   fmt(tot.get("o") or 0), 100.0 * (tot.get("o") or 0) / max(1, otu_all),
                   fmt(tot.get("m") or 0)))
    body.append('<div class="stat"><div class="k">属未定 OTU</div><div class="v">%s</div>'
                '<div class="s">信号可聚类但无一致属归属</div></div>'
                % fmt(otu_all - (tot.get("o") or 0)))
    body.append('<div class="stat"><div class="k">覆盖病毒科</div><div class="v">%s</div>'
                '<div class="s">属级注释涉及科数</div></div>' % fmt(len(fams)))
    body.append("</div>")

    pre = ("unassigned_plant_" if (src == "merged" and scope == "plant")
           else ("unassigned_merged_" if src == "merged" else (
               "unassigned_union_" if src == "union" else "unassigned_")))
    un_total = int(mv.get(pre + "total", 0) or 0)
    if un_total:
        _scope_note = "（植物病毒科口径）" if scope == "plant" else ""
        body.append('<div class="card"><h2>为什么还有 %s 个 OTU 属未定%s</h2>'
                    % (fmt(un_total), _scope_note))
        body.append('<table><thead><tr><th>原因</th><th class="num">OTU</th><th>说明</th>'
                    '</tr></thead><tbody>')
        if src == "merged":
            body.append('<tr><td>三工具均未给出属</td><td class="num">%s</td>'
                        '<td class="ext">ACvirus/MetaBuli/MMseqs2 都只返回科级或 NA——'
                        '与已知属差异过大，可能本身代表潜在新属（发现价值所在，不是错误）</td></tr>'
                        % fmt(int(mv.get(pre + "no_call", 0) or 0)))
            body.append('<tr><td>属判定被一致性规则剔除</td><td class="num">%s</td>'
                        '<td class="ext">有属名但不在 VMR 植物病毒属表（多为真菌属）或与科映射冲突，'
                        '为避免误标按门2 规则置为未定</td></tr>'
                        % fmt(int(mv.get(pre + "mismatch", 0) or 0)))
        else:
            body.append('<tr><td>未进入六工具注释池</td><td class="num">%s</td>'
                        '<td class="ext">六工具跑的是原始 26,759 条植物 contig；元数据回填扩到 39,944 条后，'
                        '回收子集未跑五工具，其代表 contig 不在 merged_taxonomy 中</td></tr>'
                        % fmt(int(mv.get(pre + "no_pipeline", 0) or 0)))
            body.append('<tr><td>工具只给到科</td><td class="num">%s</td>'
                        '<td class="ext">工具均只返回科级判定或 NA——可能代表潜在新属</td></tr>'
                        % fmt(int(mv.get(pre + "tools_family_only", 0) or 0)))
            body.append('<tr><td>属-科不一致被剔除</td><td class="num">%s</td>'
                        '<td class="ext">有属名但与 VMR 科属映射冲突（或非植物属），按门2 规则置为未定</td></tr>'
                        % fmt(int(mv.get(pre + "family_mismatch", 0) or 0)))
        body.append('</tbody></table>')
        body.append('<div class="note">属未定 ≠ 低质量：门1-4 已通过科级与植物样本过滤；'
                    '「工具只给到科」这一档正是潜在新属候选池，可在「新病毒发现」页按长度/深度排序查看。</div></div>')

    body.append('<div class="card"><h2>属 → Run <span class="n">%s 个属</span></h2>' % fmt(tot.get("g") or 0))
    body.append('<form class="f"><select name="src">')
    for v, t in [("merged", "合并（ACvirus+MetaBuli+MMseqs2）"), ("v280", "仅 280 复核"),
                 ("orig", "仅原始六工具（含 geNomad/DIAMOND-LCA）"), ("union", "所有来源并集")]:
        body.append('<option value="%s"%s>%s</option>' % (v, " selected" if v == src else "", t))
    body.append('</select><select name="family"><option value="">全部科</option>')
    for f in fams:
        body.append('<option%s>%s</option>' % (' selected' if f == fam else "", esc(f)))
    body.append('</select><input name="q" placeholder="属名搜索" value="%s">' % esc(q))
    body.append('<label class="ext" style="display:flex;align-items:center;gap:4px">'
                '<input type="checkbox" name="multi" value="1"%s> 仅多工具共识</label>'
                % (" checked" if only_multi else ""))
    body.append('<button>筛选</button>'
                '<a class="dl" href="/serratus/api/genus.csv?family=%s">导出 CSV</a></form>' % esc(fam))
    body.append('<div class="scroll"><table><thead><tr><th>属</th><th>病毒科</th>'
                '<th class="num">OTU</th><th class="num">其中≥2 工具</th><th class="num">contigs</th>'
                '<th class="num">runs</th><th class="num">最长 contig</th>'
                '<th class="num">平均长度</th></tr></thead><tbody>')
    for r in data:
        pct = (' <span class="ext">(%.0f%%)</span>'
               % (100.0 * (r["n_multi"] or 0) / max(1, r["otus"] or 1)))
        body.append('<tr><td><i>%s</i></td><td>%s</td>'
                    '<td class="num">%s</td><td class="num">%s%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td></tr>'
                    % (esc(r["genus"]), esc(r["family"]), fmt(r["otus"]),
                       fmt(r["n_multi"]), pct,
                       fmt(r["contigs"]), fmt(r["runs"]),
                       fmt(r["max_len"]), fmt(r["avg_len"])))
    body.append("</tbody></table></div>")
    body.append('<div class="note"><b>属注释 = 三工具合并共识</b>：以 <b>ACvirus / MetaBuli / MMseqs2</b> 为准'
                '（geNomad、DIAMOND-LCA 结果较弱，已不参与判定）。246 原始注释与 280 复核两轮的同工具判定合并后逐 contig 投票：'
                '≥2 工具一致为「共识」，单工具为弱证据（可勾选「仅多工具共识」过滤）。'
                '所有属均经 VMR 属-科一致性校验；不一致或非植物属剔除。'
                '科级仍为六方法多数投票（DIAMOND / ACvirus / geNomad / MetaBuli / DIAMOND-LCA / MMseqs2）。'
                '属未定 OTU 仍可在「OTU」页查看并下载代表序列。</div></div>')
    return render("属", "属级归属 · 属-科一致性校验", "/serratus/genus", "".join(body))


@app.route("/serratus/api/genus.csv")
def api_genus_csv():
    data = rows("SELECT genus, family, otus, contigs, runs, max_len, avg_len FROM sv_genus ORDER BY otus DESC")
    return _csv_response(["genus", "family", "otus", "contigs", "runs", "max_len", "avg_len"],
                         data, "serratus_genus.csv")


@app.route("/serratus/overview")
def overview_page():
    """概览：KPI + ECharts 交互图表（与 SRA 模块同一套可视化语言）。

    所有计数统一用 weak=0 口径（199,329 条植物病毒科候选），
    避免 KPI 与图表分母不一致。
    """
    k = cached("ov_kpi", lambda: one("""
        SELECT (SELECT COUNT(*) FROM candidates WHERE plant_family=1 AND weak=0) cands,
               (SELECT COUNT(DISTINCT run_id) FROM candidates WHERE plant_family=1 AND weak=0) runs,
               (SELECT COUNT(DISTINCT family) FROM candidates WHERE plant_family=1 AND weak=0) fams,
               (SELECT COUNT(*) FROM sv_otu WHERE plant_family=1 AND blacklisted=0) otus,
               (SELECT COUNT(*) FROM sv_family WHERE plant_family=1) total_fams
    """), 600)
    nv = {r["level"]: r["n"] for r in rows(
        "SELECT level, COUNT(*) n FROM sv_novelty GROUP BY level")}
    novel = nv.get("new_genus", 0)
    new_species = nv.get("new_species", 0)
    tops = cached("ov_tops", lambda: {
        "fam": rows("SELECT family, SUM(n) n FROM agg_overview GROUP BY family "
                    "ORDER BY n DESC LIMIT 12"),
        "host": rows("SELECT organism, runs, cand FROM agg_host ORDER BY cand DESC LIMIT 12"),
        "cty": rows("SELECT country, runs, cand FROM agg_country ORDER BY cand DESC LIMIT 12"),
    }, 600)
    idist = rows("SELECT CAST(identity/5 AS INTEGER)*5 b, COUNT(*) n FROM candidates "
                 "WHERE plant_family=1 AND weak=0 GROUP BY b ORDER BY b")
    win = {r["window"]: r["n"] for r in rows(
        "SELECT window, COUNT(*) n FROM candidates WHERE plant_family=1 AND weak=0 "
        "GROUP BY window")}

    charts = {
        "fam": [{"name": r["family"], "n": r["n"]} for r in tops["fam"]],
        "host": [{"name": r["organism"] or "", "n": r["cand"]} for r in tops["host"]],
        "cty": [{"name": r["country"] or "", "n": r["cand"]} for r in tops["cty"]],
        "id": [{"name": ("100" if r["b"] >= 100 else "%d–%d" % (r["b"], r["b"] + 4)),
                "n": r["n"], "novel": 1 if r["b"] < 90 else 0} for r in idist],
        "nov": [{"key": key, "en": en, "zh": zh, "n": nv.get(key, 0)} for key, en, zh in (
            ("new_species", "Novel species candidates", "新种候选"),
            ("mixed_unassigned", "Mixed family/genus unassigned", "混合科属未定"),
            ("known", "Known close relatives", "已知近缘"),
            ("new_genus", "Novel genus candidates", "新属候选"),
        )],
        "win": [{"key": "45-89", "en": "45–89 novel band", "zh": "45–89 新带",
                 "n": win.get("45-89", 0)},
                {"key": "90-100", "en": "90–100 known band", "zh": "90–100 已知档",
                 "n": win.get("90-100", 0)}],
    }
    cfg = json.dumps(charts, ensure_ascii=False).replace("</", "<\\/")

    body = ['<div class="grid g4" style="margin-bottom:16px">']
    body.append(
        '<div class="stat"><div class="k" data-i18n="Plant-virus-family candidates|植物病毒科候选">'
        '植物病毒科候选</div><div class="v">%s</div>'
        '<div class="s"><span data-i18n="%d families in scope|%d 科口径">%d 科口径</span>'
        ' · %s <span data-i18n="runs|个 run">个 run</span></div></div>'
        % (fmt(k["cands"]), k["total_fams"], k["total_fams"], k["total_fams"], fmt(k["runs"])))
    body.append(
        '<div class="stat"><div class="k" data-i18n="Detectable families|可检出科">可检出科</div>'
        '<div class="v">%s</div><div class="s">'
        '<span data-i18n="RdRP-visible among %d families|%d 科中 RdRP 可见">'
        '%d 科中 RdRP 可见</span></div></div>'
        % (fmt(k["fams"]), k["total_fams"], k["total_fams"], k["total_fams"]))
    body.append(
        '<div class="stat"><div class="k" data-i18n="Plant-family OTUs|植物科 OTU">植物科 OTU</div>'
        '<div class="v">%s</div><div class="s" '
        'data-i18n="Per-family 90%% clustering|分科 90%% 聚类">分科 90%% 聚类</div></div>'
        % fmt(k["otus"]))
    body.append(
        '<div class="stat"><div class="k" data-i18n="New-genus candidates|新属候选">新属候选</div>'
        '<div class="v">%s</div><div class="s">'
        '<span data-i18n="12 genus-unassigned within pure families|12 纯科内属未定">'
        '12 纯科内属未定</span> · <span data-i18n="novel-species candidates|新种候选">'
        '新种候选</span> %s</div></div>' % (fmt(novel), fmt(new_species)))
    body.append("</div>")

    body.append('<div class="chart-grid">')
    body.append(
        '<div class="chart-card"><h2>'
        '<span data-i18n="Top virus families|病毒科 Top 12">病毒科 Top 12</span>'
        '<span class="n">TOP 12</span></h2><div id="ch-fam" class="chart-box"></div>'
        '<div class="chart-foot" data-i18n="Horizontal axis: candidates (weak signals excluded)|'
        '横轴：候选数（不含弱信号）">横轴：候选数（不含弱信号）</div></div>')
    body.append(
        '<div class="chart-card"><h2>'
        '<span data-i18n="Identity spectrum|Identity 谱">Identity 谱</span>'
        '<span class="n">50–100</span></h2><div id="ch-id" class="chart-box"></div>'
        '<div class="chart-foot" data-i18n="45–89 novel band; 90–100 known band|'
        '45–89 新带；90–100 已知档">45–89 新带；90–100 已知档</div></div>')
    body.append(
        '<div class="chart-card"><h2>'
        '<span data-i18n="Sample hosts|样本宿主">样本宿主</span>'
        '<span class="n">TOP 12</span>'
        '<a class="lnk" href="/serratus/hosts" data-i18n="Plant hosts →|宿主植物 →">'
        '宿主植物 →</a></h2><div id="ch-host" class="chart-box"></div>'
        '<div class="chart-foot" data-i18n="Includes environmental and non-plant sample hosts|'
        '含环境与非植物样本宿主">含环境与非植物样本宿主</div></div>')
    body.append(
        '<div class="chart-card"><h2>'
        '<span data-i18n="Country distribution|国家分布">国家分布</span>'
        '<span class="n">TOP 12</span></h2><div id="ch-cty" class="chart-box"></div>'
        '<div class="chart-foot" data-i18n="Horizontal axis: candidates|横轴：候选数">'
        '横轴：候选数</div></div>')
    body.append(
        '<div class="chart-card"><h2>'
        '<span data-i18n="Discovery tiers · OTUs|发现分级 · OTU">发现分级 · OTU</span>'
        '<span class="n">OTU</span></h2><div id="ch-nov" class="chart-box"></div>'
        '<div class="chart-foot" data-i18n="OTU-level novelty calls; click a bar for details|'
        'OTU 级新颖度判定；点击柱条看明细">OTU 级新颖度判定；点击柱条看明细</div></div>')
    body.append(
        '<div class="chart-card"><h2>'
        '<span data-i18n="Candidate windows|候选窗口构成">候选窗口构成</span>'
        '<span class="n">45–89 / 90–100</span></h2><div id="ch-win" class="chart-box"></div>'
        '<div class="chart-foot" data-i18n="Novel band vs known band|新带与已知档占比">'
        '新带与已知档占比</div></div>')
    body.append("</div>")
    body.append(
        '<div class="note"><b data-i18n="Basis|口径">口径</b>：'
        '<span data-i18n="All charts use the same weak=0 candidate set|'
        '所有图表统一使用 weak=0 候选集">所有图表统一使用 weak=0 候选集</span>'
        '（%s）；<span data-i18n="identity 90–100 is the known band; 45–89 is the novel band.|'
        'identity 90–100 为已知档、45–89 为新带。">'
        'identity 90–100 为已知档、45–89 为新带。</span>'
        '<span data-i18n="Host list includes environmental / non-plant samples; see Plant hosts for the plant-only view.|'
        '宿主含环境/非植物样本，植物宿主请见「宿主植物」页。">'
        '宿主含环境/非植物样本，宿主植物请见「宿主植物」页。</span></div>'
        % fmt(k["cands"]))

    script = """
<script>
(function () {
  var D = __CFG__;
  var charts = [];

  function lang() { return (window.PVDB_i18n && PVDB_i18n.lang) ? PVDB_i18n.lang() : 'en'; }
  function L(en, zh) { return lang() === 'zh' ? zh : en; }
  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }
  function num(n) { return Number(n || 0).toLocaleString('en-US'); }
  function trunc(s, n) {
    s = String(s == null ? '' : s);
    return s.length > n ? s.slice(0, n - 1) + '…' : s;
  }
  var AX = { fontSize: 10, color: '#7b8c9c' };
  var SPLIT = { lineStyle: { color: '#eef3f7' } };

  function hbar(id, rows, color, labelEn, labelZh, maxName, urlFn) {
    var el = document.getElementById(id);
    if (!el || !window.echarts) return;
    var rr = rows.slice().reverse();
    var tot = rows.reduce(function (a, b) { return a + (b.n || 0); }, 0) || 1;
    var c = echarts.init(el, null, { locale: (window.PVDB_i18n && PVDB_i18n.lang() === 'zh') ? 'ZH' : 'EN' });
    c.setOption({
      animationDuration: 500,
      aria: { enabled: true },
      grid: { left: 6, right: 54, top: 10, bottom: 6, containLabel: true },
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: function (ps) {
          var r = rr[ps[0].dataIndex];
          return '<b>' + esc(r.name || L('Unknown', '未知')) + '</b><br>' +
            L(labelEn, labelZh) + '：<b>' + num(r.n) + '</b>（' +
            (100 * r.n / tot).toFixed(1) + '%）';
        }
      },
      xAxis: { type: 'value', axisLabel: AX, splitLine: SPLIT },
      yAxis: {
        type: 'category',
        data: rr.map(function (r) {
          return trunc(r.name || L('Unknown', '未知'), maxName || 22);
        }),
        axisLabel: { fontSize: 10.5, color: '#3d5163' },
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#e3eaf0' } }
      },
      series: [{
        type: 'bar',
        data: rr.map(function (r) { return r.n; }),
        barMaxWidth: 16,
        itemStyle: { color: color, borderRadius: [0, 3, 3, 0] },
        label: {
          show: true, position: 'right', fontSize: 10, color: '#7b8c9c',
          formatter: function (p) { return num(p.value); }
        }
      }]
    });
    if (urlFn) {
      c.on('click', function (p) {
        var r = rr[p.dataIndex];
        if (r) { var u = urlFn(r); if (u) location.href = u; }
      });
    }
    charts.push(c);
  }

  function identity() {
    var el = document.getElementById('ch-id');
    if (!el || !window.echarts) return;
    var rows = D.id;
    var tot = rows.reduce(function (a, b) { return a + (b.n || 0); }, 0) || 1;
    var c = echarts.init(el, null, { locale: (window.PVDB_i18n && PVDB_i18n.lang() === 'zh') ? 'ZH' : 'EN' });
    c.setOption({
      animationDuration: 500,
      aria: { enabled: true },
      grid: { left: 8, right: 18, top: 26, bottom: 6, containLabel: true },
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: function (ps) {
          var r = rows[ps[0].dataIndex];
          return '<b>Identity ' + esc(r.name) + '%</b><br>' + L('Candidates', '候选数') +
            '：<b>' + num(r.n) + '</b>（' + (100 * r.n / tot).toFixed(1) + '%）<br>' +
            (r.novel ? L('Novel band', '新带') : L('Known band', '已知档'));
        }
      },
      xAxis: {
        type: 'category',
        data: rows.map(function (r) { return r.name; }),
        axisLabel: { fontSize: 9.5, color: '#7b8c9c' },
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#e3eaf0' } }
      },
      yAxis: { type: 'value', axisLabel: AX, splitLine: SPLIT },
      series: [{
        type: 'bar',
        barMaxWidth: 26,
        data: rows.map(function (r) {
          return {
            value: r.n,
            itemStyle: { color: r.novel ? '#d9a52a' : '#3f7fbf', borderRadius: [3, 3, 0, 0] }
          };
        }),
        markLine: {
          silent: true, symbol: 'none',
          lineStyle: { color: '#b0413e', type: 'dashed', width: 1 },
          data: [{ xAxis: 7.5 }],
          label: {
            formatter: L('90 (known)', '90（已知）'), fontSize: 10,
            color: '#b0413e', position: 'insideEndTop'
          }
        }
      }]
    });
    charts.push(c);
  }

  function novelty() {
    var el = document.getElementById('ch-nov');
    if (!el || !window.echarts) return;
    var rows = D.nov.slice().sort(function (a, b) { return b.n - a.n; });
    var rr = rows.slice().reverse();
    var tot = rows.reduce(function (a, b) { return a + (b.n || 0); }, 0) || 1;
    var color = {
      known: '#1f6fa9', new_species: '#1f8a5f',
      new_genus: '#b8860b', mixed_unassigned: '#8a9aa8'
    };
    var c = echarts.init(el, null, { locale: (window.PVDB_i18n && PVDB_i18n.lang() === 'zh') ? 'ZH' : 'EN' });
    c.setOption({
      animationDuration: 500,
      aria: { enabled: true },
      grid: { left: 6, right: 54, top: 10, bottom: 6, containLabel: true },
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: function (ps) {
          var r = rr[ps[0].dataIndex];
          return '<b>' + esc(L(r.en, r.zh)) + '</b><br>' + L('OTUs', 'OTU 数') +
            '：<b>' + num(r.n) + '</b>（' + (100 * r.n / tot).toFixed(1) + '%）' +
            '<br><i>' + L('Click for details', '点击看明细') + '</i>';
        }
      },
      xAxis: { type: 'value', axisLabel: AX, splitLine: SPLIT },
      yAxis: {
        type: 'category',
        data: rr.map(function (r) { return L(r.en, r.zh); }),
        axisLabel: { fontSize: 10.5, color: '#3d5163' },
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#e3eaf0' } }
      },
      series: [{
        type: 'bar',
        data: rr.map(function (r) {
          return { value: r.n, itemStyle: { color: color[r.key] || '#1f6fa9', borderRadius: [0, 3, 3, 0] } };
        }),
        barMaxWidth: 20,
        label: {
          show: true, position: 'right', fontSize: 10, color: '#7b8c9c',
          formatter: function (p) { return num(p.value); }
        }
      }]
    });
    c.on('click', function (p) {
      var r = rr[p.dataIndex];
      if (r) location.href = '/serratus/novelty?level=' + encodeURIComponent(r.key);
    });
    charts.push(c);
  }

  function windows() {
    var el = document.getElementById('ch-win');
    if (!el || !window.echarts) return;
    var c = echarts.init(el, null, { locale: (window.PVDB_i18n && PVDB_i18n.lang() === 'zh') ? 'ZH' : 'EN' });
    c.setOption({
      animationDuration: 500,
      aria: { enabled: true },
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          return '<b>' + esc(p.name) + '</b><br>' + L('Candidates', '候选数') +
            '：<b>' + num(p.value) + '</b>（' + p.percent + '%）';
        }
      },
      legend: {
        bottom: 4, icon: 'circle', itemWidth: 8, itemHeight: 8,
        textStyle: { fontSize: 11, color: '#5d6b7a' }
      },
      series: [{
        type: 'pie',
        radius: ['50%', '74%'],
        center: ['50%', '44%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: '#fff', borderWidth: 2 },
        label: { show: true, formatter: '{d}%', fontSize: 11, color: '#3d5163' },
        data: D.win.map(function (r) {
          return {
            name: L(r.en, r.zh), value: r.n,
            itemStyle: { color: r.key === '45-89' ? '#d9a52a' : '#1f6fa9' }
          };
        })
      }]
    });
    charts.push(c);
  }

  function build() {
    charts.forEach(function (c) { try { c.dispose(); } catch (e) {} });
    charts = [];
    hbar('ch-fam', D.fam, '#1f6fa9', 'Candidates', '候选数', 20,
      function (r) { return '/serratus/taxonomy?family=' + encodeURIComponent(r.name); });
    identity();
    hbar('ch-host', D.host, '#1f8a5f', 'Candidates', '候选数', 26,
      function (r) { return '/serratus/hosts?q=' + encodeURIComponent(r.name); });
    hbar('ch-cty', D.cty, '#6b4f9e', 'Candidates', '候选数', 18);
    novelty();
    windows();
  }

  function whenReady(fn) {
    if (window.PVDB_i18n) { fn(); return; }
    var n = 0;
    var t = setInterval(function () {
      if (window.PVDB_i18n || ++n > 40) { clearInterval(t); fn(); }
    }, 50);
  }

  var rt;
  window.addEventListener('resize', function () {
    clearTimeout(rt);
    rt = setTimeout(function () {
      charts.forEach(function (c) { try { c.resize(); } catch (e) {} });
    }, 120);
  });
  document.addEventListener('pvdb:langchange', build);
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { whenReady(build); });
  } else {
    whenReady(build);
  }
})();
</script>
"""
    body.append(script.replace("__CFG__", cfg))
    return render("概览", "Serratus 植物病毒科监测 · 数据总览", "/serratus/overview",
                  "".join(body), extra_head='<script src="/lib/echarts.min.js"></script>')


@app.route("/serratus/taxonomy")
def taxonomy_page():
    """科 · 属：左侧分类树（科 → 属），右侧明细。"""
    fam = (request.args.get("family") or "").strip()
    gen = (request.args.get("genus") or "").strip()

    fams = rows("""SELECT f.family, f.category,
                          COALESCE(g.otus,0) otus, COALESCE(g.genera,0) genera
                   FROM sv_family f
                   LEFT JOIN (SELECT family, SUM(otus) otus, COUNT(*) genera
                              FROM sv_genus_merged GROUP BY family) g
                     ON g.family = f.family
                   WHERE f.plant_family=1
                   ORDER BY f.v4_contigs DESC, f.family""")
    genera = []
    if fam:
        genera = rows("SELECT * FROM sv_genus_merged WHERE family=? ORDER BY otus DESC", [fam])

    tree = []
    for f in fams:
        sel = " sel" if f["family"] == fam else ""
        tree.append('<a class="trow%s" href="?family=%s">%s'
                    '<span class="tc">%s 属 / %s OTU</span></a>'
                    % (sel, esc(f["family"]), esc(f["family"]),
                       fmt(f["genera"]), fmt(f["otus"])))
        if f["family"] == fam:
            tree.append('<div class="tkids">')
            for g in genera:
                gsel = " sel" if g["genus"] == gen else ""
                tree.append('<a class="trow lv2%s" href="?family=%s&genus=%s">%s'
                            '<span class="tc">%s</span></a>'
                            % (gsel, esc(fam), esc(g["genus"]), esc(g["genus"]), fmt(g["otus"])))
            tree.append("</div>")

    body = ['<div class="page-split"><aside class="side-pane"><div class="card tree-card">'
            '<h2>植物病毒科 · 属</h2><div class="ttree">', "".join(tree), "</div>",
            '<div class="tree-note">点击科展开属；点击属查看 OTU 明细。</div></div></aside>',
            '<div class="page-main">']

    if gen:
        g = one("SELECT * FROM sv_genus_merged WHERE genus=? AND family=?", [gen, fam])
        otus = rows("SELECT otu, best_len, best_depth, n_contigs, n_runs, host_labels, "
                    "genus_merged_n FROM sv_otu WHERE genus_merged=? AND consensus_family=? "
                    "AND blacklisted=0 ORDER BY best_len DESC LIMIT 200", [gen, fam])
        body.append('<div class="grid g4" style="margin-bottom:14px">')
        body.append('<div class="stat"><div class="k">属</div><div class="v">%s</div>'
                    '<div class="s">%s</div></div>' % (esc(gen), esc(fam)))
        body.append('<div class="stat"><div class="k">OTU</div><div class="v">%s</div>'
                    '<div class="s">≥2 工具 %s</div></div>'
                    % (fmt((g or {}).get("otus") or 0), fmt((g or {}).get("n_multi") or 0)))
        body.append('<div class="stat"><div class="k">Contig</div><div class="v">%s</div>'
                    '<div class="s">run %s</div></div>'
                    % (fmt((g or {}).get("contigs") or 0), fmt((g or {}).get("runs") or 0)))
        body.append('<div class="stat"><div class="k">最长 contig</div><div class="v">%s</div>'
                    '<div class="s">平均 %s bp</div></div>'
                    % (fmt((g or {}).get("max_len") or 0), fmt((g or {}).get("avg_len") or 0)))
        body.append("</div>")
        body.append('<div class="card"><h2>%s · OTU <span class="n">%s 个</span></h2>'
                    % (esc(gen), fmt(len(otus))))
        body.append('<div class="scroll"><table><thead><tr><th>OTU</th><th class="num">长度</th>'
                    '<th class="num">深度</th><th class="num">contigs</th><th class="num">runs</th>'
                    '<th>宿主</th><th class="num">工具数</th><th>序列</th></tr></thead><tbody>')
        for o in otus:
            body.append('<tr><td class="num"><a class="dl" href="/serratus/otu/%s">%s</a></td>'
                        '<td class="num">%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td><td class="num">%s</td><td class="ext">%s</td>'
                        '<td class="num">%s</td>'
                        '<td><a class="dl" href="/serratus/api/otu_seq/%s">FASTA</a></td></tr>'
                        % (fmt(o["otu"]), fmt(o["otu"]), fmt(o["best_len"]),
                           esc(o["best_depth"]), fmt(o["n_contigs"]), fmt(o["n_runs"]),
                           esc(o["host_labels"]), fmt(o["genus_merged_n"]), fmt(o["otu"])))
        body.append("</tbody></table></div></div>")
    elif fam:
        view = (request.args.get("view") or "genus").strip()
        tabs = [("genus", "属"), ("novel", "潜在新病毒"), ("seq", "序列"),
                ("geo", "地理"), ("host", "宿主")]
        body.append('<div class="card"><div class="subnav" style="margin-bottom:12px">')
        for k, t in tabs:
            body.append('<a class="%s" href="?family=%s&view=%s">%s</a>'
                        % ("on" if view == k else "", esc(fam), k, t))
        body.append("</div>")

        if view == "novel":
            if fam not in PURE_FAMS:
                body.append('<div class="note">%s 不属于 12 个纯植物病毒科，'
                            '按门2 规则其属未定 OTU 不列为潜在新病毒。</div>' % esc(fam))
                body.append("</div>")
            else:
                nos = rows("SELECT otu, best_len, best_depth, n_contigs, n_runs, host_labels, "
                           "genus_merged_n FROM sv_otu WHERE genus_merged='' "
                           "AND consensus_family=? AND blacklisted=0 "
                           "ORDER BY best_len DESC LIMIT 300", [fam])
                body.append('<h2>潜在新病毒 OTU <span class="n">属未定 · %s</span></h2>'
                            % fmt(len(nos)))
                if not nos:
                    body.append('<div class="note">该科暂无属未定 OTU。</div>')
                else:
                    body.append('<div class="scroll"><table><thead><tr><th>OTU</th>'
                                '<th class="num">长度</th><th class="num">深度</th>'
                                '<th class="num">contigs</th><th class="num">runs</th>'
                                '<th>宿主</th><th>序列</th></tr></thead><tbody>')
                    for o in nos:
                        body.append('<tr><td class="num">%s</td><td class="num">%s</td>'
                                    '<td class="num">%s</td><td class="num">%s</td>'
                                    '<td class="num">%s</td><td class="ext">%s</td>'
                                    '<td><a class="dl" href="/serratus/api/otu_seq/%s">FASTA</a></td></tr>'
                                    % (fmt(o["otu"]), fmt(o["best_len"]), esc(o["best_depth"]),
                                       fmt(o["n_contigs"]), fmt(o["n_runs"]),
                                       esc(o["host_labels"]), fmt(o["otu"])))
                    body.append("</tbody></table></div>")
                body.append('<div class="note">属未定 = 三工具均未给出与科一致的属；'
                            '按长度降序，A 级判据见「新病毒发现」页（保留为独立深链）。</div>')
                body.append("</div>")
        elif view == "seq":
            min_score = request.args.get("min_score", 0, type=float) or 0
            min_id = request.args.get("min_id", 0, type=float) or 0
            cov = rows("SELECT run, score, identity, n_reads, bins FROM sv_cov "
                       "WHERE family=? AND score>=? AND identity>=? "
                       "ORDER BY score DESC, n_reads DESC LIMIT 40",
                       [fam, min_score, min_id])
            hist = rows("SELECT CAST(identity/5 AS INTEGER)*5 AS b, COUNT(*) n "
                        "FROM sv_cov WHERE family=? AND identity>=? GROUP BY b ORDER BY b",
                        [fam, min_id])
            if hist:
                hmax = max(h["n"] for h in hist) or 1
                body.append('<div class="card" style="box-shadow:none;padding:10px 0 0;border:0">'
                            '<h2 style="font-size:13px;color:#7b8c9c;font-weight:600">'
                            'Identity 分布 <span class="n">匹配数</span></h2>'
                            '<table><tbody>')
                for h in hist:
                    body.append('<tr><td class="num" style="width:52px">%d–%d</td>'
                                '<td><div class="bar" style="margin-top:0;height:10px">'
                                '<i style="width:%.1f%%"></i></div></td>'
                                '<td class="num" style="width:64px">%s</td></tr>'
                                % (h["b"], h["b"] + 4, 100.0 * h["n"] / hmax, fmt(h["n"])))
                body.append("</tbody></table></div>")
            body.append('<h2>Coverage Heatmap <span class="n">Top %s runs</span>'
                        '<a class="dl" style="margin-left:10px;font-weight:400" '
                        'href="/serratus/api/export?family=%s">Download Matches CSV</a></h2>'
                        % (fmt(len(cov)), esc(fam)))
            body.append('<form class="f"><input name="family" type="hidden" value="%s">'
                        '<input name="view" type="hidden" value="seq">'
                        'Score ≥ <input name="min_score" size="5" value="%s"> '
                        'Identity ≥ <input name="min_id" size="5" value="%s"> '
                        '<button>筛选</button></form>'
                        % (esc(fam), ("%g" % min_score) if min_score else "",
                           ("%g" % min_id) if min_id else ""))
            if not cov:
                body.append('<div class="note">该科没有逐 run 覆盖数据（Explorer 空返回/网关 502 的科无 CSV）。</div>')
            else:
                def _cell(ch):
                    v = max(0, ord(ch) - 46)
                    for lim, col in ((1, "#f7f7f7"), (8, "#fee5d9"), (16, "#fcbba1"),
                                     (24, "#fc9272"), (32, "#fb6a4a"), (40, "#de2d26")):
                        if v <= lim:
                            return col
                    return "#a50f15"
                body.append('<div class="scroll"><table><thead><tr><th>Run</th>'
                            '<th>Coverage（25 bin）</th><th>Score</th><th>Identity</th>'
                            '<th>Reads</th></tr></thead><tbody>')
                for r in cov:
                    cells = "".join('<i style="display:inline-block;width:9px;height:14px;'
                                    'margin:0 1px 0 0;background:%s"></i>' % _cell(ch)
                                    for ch in (r["bins"] or "")[:25])
                    body.append('<tr><td class="mono"><a class="dl" href="/serratus/sample/%s">%s</a></td>'
                                '<td style="white-space:nowrap">%s</td>'
                                '<td><div class="bar" style="width:80px"><i style="width:%.0f%%;background:#4a9fd4"></i></div></td>'
                                '<td><div class="bar" style="width:80px"><i style="width:%.0f%%;background:#7fb069"></i></div></td>'
                                '<td class="num">%s</td></tr>'
                                % (esc(r["run"]), esc(r["run"]), cells,
                                   float(r["score"] or 0), float(r["identity"] or 0),
                                   fmt(r["n_reads"])))
                body.append("</tbody></table></div>")
                body.append('<div class="note">覆盖条：Serratus 25-bin 覆盖编码（字符越靠后覆盖越高，'
                            '白→红六级）。点击 Run 进入样本详情。</div>')
            body.append("</div>")
        elif view == "geo":
            cts = rows("SELECT country, COUNT(DISTINCT run_id) runs FROM candidates "
                       "WHERE family=? GROUP BY country ORDER BY runs DESC LIMIT 25", [fam])
            mx = max([c["runs"] for c in cts] or [1]) or 1
            body.append('<h2>地理分布 <span class="n">%s 个国家</span></h2>' % fmt(len(cts)))
            body.append('<table><thead><tr><th>国家</th><th class="num">Runs</th>'
                        '<th>占比</th></tr></thead><tbody>')
            for c in cts:
                body.append('<tr><td>%s</td><td class="num">%s</td>'
                            '<td><div class="bar"><i style="width:%.1f%%"></i></div></td></tr>'
                            % (esc(c["country"] or "(未知)"), fmt(c["runs"]),
                               100.0 * c["runs"] / mx))
            body.append("</tbody></table></div>")
        elif view == "host":
            orgs = rows("SELECT organism, COUNT(DISTINCT run_id) runs FROM candidates "
                        "WHERE family=? GROUP BY organism ORDER BY runs DESC LIMIT 25", [fam])
            mx = max([o["runs"] for o in orgs] or [1]) or 1
            body.append('<h2>宿主分布 <span class="n">Top 25</span></h2>')
            body.append('<table><thead><tr><th>宿主</th><th class="num">Runs</th>'
                        '<th>占比</th></tr></thead><tbody>')
            for o in orgs:
                body.append('<tr><td><i>%s</i></td><td class="num">%s</td>'
                            '<td><div class="bar"><i style="width:%.1f%%"></i></div></td></tr>'
                            % (esc(o["organism"] or "(未知)"), fmt(o["runs"]),
                               100.0 * o["runs"] / mx))
            body.append("</tbody></table></div>")
        else:
            body.append('<div class="card"><h2>%s · 属 <span class="n">%s 个</span></h2>'
                        % (esc(fam), fmt(len(genera))))
            body.append('<table><thead><tr><th>属</th><th class="num">OTU</th>'
                        '<th class="num">≥2 工具</th><th class="num">contigs</th>'
                        '<th class="num">runs</th><th class="num">最长</th></tr></thead><tbody>')
            for g in genera:
                body.append('<tr><td><a class="dl" href="?family=%s&genus=%s"><i>%s</i></a></td>'
                            '<td class="num">%s</td><td class="num">%s</td>'
                            '<td class="num">%s</td><td class="num">%s</td>'
                            '<td class="num">%s</td></tr>'
                            % (esc(fam), esc(g["genus"]), esc(g["genus"]), fmt(g["otus"]),
                               fmt(g["n_multi"]), fmt(g["contigs"]), fmt(g["runs"]),
                               fmt(g["max_len"])))
            body.append("</tbody></table></div>")
    else:
        body.append('<div class="card"><h2>选择左侧的科开始</h2>'
                    '<div class="note">左侧为 42 个植物病毒科的属级注释汇总'
                    '（三工具合并、VMR 一致口径）。选择科后展示属列表，选择属后展示 OTU 与代表序列。</div></div>')
    body.append("</div></div>")

    extra = """<style>
.page-split{display:grid;grid-template-columns:340px minmax(0,1fr);gap:16px;align-items:start}
.side-pane{position:sticky;top:12px;max-height:calc(100vh - 30px)}
.tree-card{padding:14px}
.ttree{max-height:calc(100vh - 190px);overflow:auto;font-size:13px;line-height:1.5}
.trow{display:flex;gap:6px;padding:5px 8px;border-radius:6px;color:#12324a;text-decoration:none}
.trow:hover{background:#eef5fa}
.trow.sel{background:#e3f0fa;font-weight:600}
.trow .tc{margin-left:auto;color:#7b8c9c;font-size:10.5px}
.trow.lv2{padding-left:22px}
.tkids{border-left:1px dotted #d3e2ee;margin-left:10px;padding-left:3px}
.tree-note{font-size:11px;color:#7b8c9c;margin-top:8px}
@media(max-width:1000px){.page-split{grid-template-columns:1fr}}
</style>"""
    return render("植物病毒", "42 个植物病毒科 → 属 → OTU（左侧树导航）",
                  "/serratus/taxonomy", "".join(body), extra)


@app.route("/serratus/hosts")
def hosts_page():
    """植物宿主库：科 → 属 → 种 下钻，种级可看 run 与病毒科命中。"""
    fam = (request.args.get("family") or "").strip()
    gen = (request.args.get("genus") or "").strip()
    sp = (request.args.get("species") or "").strip()
    q = (request.args.get("q") or "").strip()

    fams = rows("SELECT family, COUNT(*) species, SUM(n_runs) runs, SUM(n_cand) cand "
                "FROM sv_host WHERE family!='' GROUP BY family ORDER BY runs DESC")
    genera = rows("SELECT genus, COUNT(*) species, SUM(n_runs) runs, SUM(n_cand) cand "
                  "FROM sv_host WHERE family=? AND genus!='' GROUP BY genus "
                  "ORDER BY runs DESC", [fam]) if fam else []
    species = []
    if gen:
        species = rows("SELECT organism, n_runs, n_cand FROM sv_host "
                       "WHERE family=? AND genus=? ORDER BY n_runs DESC", [fam, gen])
    elif q:
        species = rows("SELECT organism, genus, family, n_runs, n_cand FROM sv_host "
                       "WHERE organism LIKE ? ORDER BY n_runs DESC LIMIT 100", ["%" + q + "%"])

    tree = []
    for f in fams:
        sel = " sel" if f["family"] == fam else ""
        tree.append('<a class="trow%s" href="?family=%s">%s'
                    '<span class="tc">%s 种</span></a>'
                    % (sel, esc(f["family"]), esc(f["family"]), fmt(f["species"])))
        if f["family"] == fam:
            tree.append('<div class="tkids">')
            for g in genera:
                gsel = " sel" if g["genus"] == gen else ""
                tree.append('<a class="trow lv2%s" href="?family=%s&genus=%s">%s'
                            '<span class="tc">%s 种</span></a>'
                            % (gsel, esc(fam), esc(g["genus"]), esc(g["genus"]), fmt(g["species"])))
            tree.append("</div>")

    body = ['<div class="page-split"><aside class="side-pane"><div class="card tree-card">'
            '<h2>宿主植物</h2>'
            '<form class="f" style="margin-bottom:8px"><input name="q" placeholder="物种搜索" '
            'value="%s" style="width:100%%"></form>'
            '<div class="ttree">' % esc(q), "".join(tree), "</div>",
            '<div class="tree-note">%s 个植物科 · %s 个物种。点科展开属，点属看种与 run。'
            '</div></div></aside><div class="page-main">' % (fmt(len(fams)), fmt(one("SELECT COUNT(*) c FROM sv_host")["c"]))]

    if sp:
        cands = rows("SELECT run_id, family, window, band, identity, score, n_reads, country "
                     "FROM candidates WHERE organism=? AND plant_family=1 AND weak=0 "
                     "ORDER BY score DESC, n_reads DESC LIMIT 300", [sp])
        body.append('<div class="card"><h2>%s <span class="n">run × 病毒科</span></h2>'
                    % esc(sp))
        _tot = one("SELECT COUNT(*) c FROM candidates WHERE organism=? AND plant_family=1 "
                   "AND weak=0", [sp])["c"]
        body.append('<div class="note">%s · %s · %s ｜ 候选 %s 条%s</div>'
                    % (esc(fam or "—"), esc(gen or "—"), esc(sp), fmt(_tot),
                       "（显示前 %s 条）" % fmt(len(cands)) if _tot > len(cands) else ""))
        if cands:
            body.append('<div class="scroll"><table><thead><tr><th>Run</th><th>病毒科</th>'
                        '<th>窗口</th><th class="num">identity</th><th class="num">score</th>'
                        '<th class="num">reads</th><th>国家</th></tr></thead><tbody>')
            for c in cands:
                body.append('<tr><td class="mono"><a class="dl" href="/serratus/sample/%s">%s</a></td>'
                            '<td>%s</td><td>%s</td><td class="num">%s</td>'
                            '<td class="num">%s</td><td class="num">%s</td><td>%s</td></tr>'
                            % (esc(c["run_id"]), esc(c["run_id"]), esc(c["family"]),
                               esc(c["band"] or c["window"]), esc(c["identity"]), esc(c["score"]),
                               fmt(c["n_reads"]), esc(c["country"])))
            body.append("</tbody></table></div>")
        else:
            body.append('<div class="note">该物种暂无植物病毒科候选。</div>')
        body.append("</div>")
    elif gen:
        body.append('<div class="card"><h2>%s · %s <span class="n">种</span></h2>'
                    % (esc(fam), esc(gen)))
        body.append('<table><thead><tr><th>物种</th><th class="num">runs</th>'
                    '<th class="num">候选</th></tr></thead><tbody>')
        for x in species:
            body.append('<tr><td><a class="dl" href="?family=%s&genus=%s&species=%s"><i>%s</i></a></td>'
                        '<td class="num">%s</td><td class="num">%s</td></tr>'
                        % (esc(fam), esc(gen), esc(x["organism"]), esc(x["organism"]),
                           fmt(x["n_runs"]), fmt(x["n_cand"])))
        body.append("</tbody></table></div>")
    elif q and species:
        body.append('<div class="card"><h2>搜索结果 <span class="n">%s</span></h2>' % fmt(len(species)))
        body.append('<table><thead><tr><th>物种</th><th>属</th><th>科</th>'
                    '<th class="num">runs</th><th class="num">候选</th></tr></thead><tbody>')
        for x in species:
            body.append('<tr><td><a class="dl" href="?family=%s&genus=%s&species=%s"><i>%s</i></a></td>'
                        '<td>%s</td><td>%s</td><td class="num">%s</td><td class="num">%s</td></tr>'
                        % (esc(x["family"]), esc(x["genus"]), esc(x["organism"]),
                           esc(x["organism"]), esc(x["genus"]), esc(x["family"]),
                           fmt(x["n_runs"]), fmt(x["n_cand"])))
        body.append("</tbody></table></div>")
    elif fam:
        body.append('<div class="card"><h2>%s · 属 <span class="n">%s 个</span></h2>'
                    % (esc(fam), fmt(len(genera))))
        body.append('<table><thead><tr><th>属</th><th class="num">种</th>'
                    '<th class="num">runs</th><th class="num">候选</th></tr></thead><tbody>')
        for g in genera:
            body.append('<tr><td><a class="dl" href="?family=%s&genus=%s"><i>%s</i></a></td>'
                        '<td class="num">%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td></tr>'
                        % (esc(fam), esc(g["genus"]), esc(g["genus"]), fmt(g["species"]),
                           fmt(g["runs"]), fmt(g["cand"])))
        body.append("</tbody></table></div>")
    else:
        body.append('<div class="card"><h2>选择左侧的科开始</h2>'
                    '<div class="note">左树：科 → 属 → 种。点属列出种，点种列出该宿主的 run 与病毒科命中，'
                    '可继续点 Run 进入样本详情。</div></div>')
    body.append("</div></div>")
    return render("宿主植物", "科 → 属 → 种 下钻 · run 与病毒科命中", "/serratus/hosts",
                  "".join(body), _TREE_CSS)


_TREE_CSS = """<style>
.page-split{display:grid;grid-template-columns:320px minmax(0,1fr);gap:16px;align-items:start}
.side-pane{position:sticky;top:12px;max-height:calc(100vh - 30px)}
.tree-card{padding:14px}
.ttree{max-height:calc(100vh - 220px);overflow:auto;font-size:13px;line-height:1.5}
.trow{display:flex;gap:6px;padding:5px 8px;border-radius:6px;color:#12324a;text-decoration:none}
.trow:hover{background:#eef5fa}
.trow.sel{background:#e3f0fa;font-weight:600}
.trow .tc{margin-left:auto;color:#7b8c9c;font-size:10.5px}
.trow.lv2{padding-left:22px}
.tkids{border-left:1px dotted #d3e2ee;margin-left:10px;padding-left:3px}
.tree-note{font-size:11px;color:#7b8c9c;margin-top:8px}
@media(max-width:1000px){.page-split{grid-template-columns:1fr}}
</style>"""


@app.route("/serratus/samples")
def samples_page():
    """样本列表：每个 run 的 contig / OTU / 候选计数。"""
    q = (request.args.get("q") or "").strip()
    fam = (request.args.get("family") or "").strip()
    tier = (request.args.get("tier") or "").strip()
    page = max(1, request.args.get("page", 1, type=int))
    w, p = [], []
    if q:
        w.append("(s.acc LIKE ? OR s.organism LIKE ? OR s.country LIKE ?)")
        p.extend(["%" + q + "%"] * 3)
    if fam:
        w.append("EXISTS (SELECT 1 FROM candidates c WHERE c.run_id=s.acc AND c.family=?)")
        p.append(fam)
    if tier:
        w.append("s.tier = ?")
        p.append(tier)
    where = (" WHERE " + " AND ".join(w)) if w else ""
    total = one("SELECT COUNT(*) c FROM sv_sample s" + where, p)["c"]
    data = rows("SELECT s.* FROM sv_sample s" + where +
                " ORDER BY CASE s.tier WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 "
                "WHEN 'D' THEN 4 ELSE 5 END, s.cands DESC LIMIT ? OFFSET ?",
                p + [PER_PAGE, (page - 1) * PER_PAGE])
    fams = [r["family"] for r in rows("SELECT DISTINCT family FROM candidates ORDER BY 1")]
    qs = "q=%s&family=%s&tier=%s" % (esc(q), esc(fam), esc(tier))
    tcounts = {r["tier"]: r["n"] for r in rows(
        "SELECT tier, COUNT(*) n FROM sv_sample GROUP BY tier")}

    body = ['<div class="card"><h2>样本 <span class="n">%s 个</span></h2>' % fmt(total)]
    body.append('<form class="f"><select name="family"><option value="">全部科</option>')
    for f in fams:
        body.append('<option%s>%s</option>' % (' selected' if f == fam else "", esc(f)))
    body.append('</select><select name="tier"><option value="">全部等级</option>')
    for t, note in [("A", "新带强信号 ≥5 条 + contig"), ("B", "有新带信号"),
                    ("C", "已知科级高信号"), ("D", "已知科级信号"), ("E", "弱信号")]:
        body.append('<option value="%s"%s>%s 级 · %s（%s）</option>'
                    % (t, " selected" if t == tier else "", t, note, fmt(tcounts.get(t, 0))))
    body.append('</select><input name="q" placeholder="Run / 物种 / 国家" value="%s">' % esc(q))
    body.append('<button>筛选</button></form>')
    body.append('<div class="scroll"><table><thead><tr><th>Run</th><th>宿主</th>'
                '<th>宿主科</th><th>宿主属</th><th>国家</th><th>等级</th>'
                '<th class="num">科命中</th><th class="num">最高id</th>'
                '<th class="num">最高score</th><th class="num">新带候选</th>'
                '<th>命中的病毒科</th><th class="num">contigs</th><th>Logan</th>'
                '</tr></thead><tbody>')
    for r in data:
        a = esc(r["acc"])
        body.append('<tr><td class="mono"><a class="dl" href="/serratus/sample/%s">%s</a></td>'
                    '<td><i>%s</i></td><td class="ext">%s</td><td class="ext">%s</td>'
                    '<td>%s</td><td><span class="tag t%s">%s</span></td>'
                    '<td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td>'
                    '<td class="ext">%s</td><td class="num">%s</td><td>%s</td></tr>'
                    % (a, a, esc(r["organism"]), esc(r["host_family"] or "—"),
                       esc(r["host_genus"] or "—"), esc(r["country"]),
                       {"A": "A", "B": "B", "C": "C", "D": "D"}.get(r["tier"], "E"),
                       esc(r["tier"]), fmt(r["n_families"]), esc(r["max_identity"]),
                       esc(r["max_score"]), fmt(r["novel_n"]), esc(r["top_families"]),
                       fmt(r["contigs"]),
                       '<span class="tag tRNA">有</span>' if r["logan"]
                       else '<span class="tag tNo">无</span>'))
    body.append("</tbody></table></div>")
    body.append(page_links(qs, page, total))
    body.append('<div class="note">等级（参照 STAT 样本表）：<b>A</b> 新带 45-89 ≥5 条且 score≥100 且有 contig；'
                '<b>B</b> 有新带信号；<b>C</b> 已知 90-100 且 score≥100；<b>D</b> 已知信号；'
                '<b>E</b> 其余。科命中/信号仅统计植物病毒科（真菌科不计）。点击 Run 进入详情。</div></div>')
    return render("样本", "门3 植物样本 run · contig / OTU / 候选汇总",
                  "/serratus/samples", "".join(body))


@app.route("/serratus/sample/<acc>")
def sample_detail(acc):
    s0 = one("SELECT * FROM sv_sample WHERE acc=?", [acc])
    cands = rows("SELECT family, window, band, identity, score, n_reads, depth, host_label "
                 "FROM candidates WHERE run_id=? AND plant_family=1 AND weak=0 "
                 "ORDER BY score DESC LIMIT 200", [acc])
    contigs = rows("SELECT p.contig, p.length, p.depth, p.family, p.gclass, "
                   "(SELECT s.otu FROM sv_otu_seq s WHERE s.contig=p.contig) otu "
                   "FROM sv_plant_contig p WHERE p.run=? ORDER BY p.length DESC LIMIT 300", [acc])
    otus = rows("SELECT otu, consensus_family, genus_merged, best_len, n_contigs, n_runs "
                "FROM sv_otu WHERE best_run=? ORDER BY best_len DESC", [acc])
    cov = rows("SELECT family, score, identity, n_reads, depth, aligned_len, bins "
               "FROM sv_cov WHERE run=? ORDER BY score DESC", [acc])
    idx = get_idx()
    idx_rows = []
    if idx:
        idx_rows = idx.execute("SELECT contig, length, depth FROM contig WHERE run=? "
                               "ORDER BY length DESC LIMIT 500", (acc,)).fetchall()
    meta0 = one("SELECT organism, country, host_label FROM candidates "
                "WHERE run_id=? ORDER BY n_reads DESC LIMIT 1", [acc])
    if not s0 and meta0:
        s0 = {"organism": meta0.get("organism"), "country": meta0.get("country"),
              "logan": 0, "sdate": "", "assay": ""}
    if not s0 and not cands and not contigs:
        return render("样本详情", "未找到该样本", "/serratus/samples",
                      '<div class="card"><h2>未找到 %s</h2>'
                      '<p>该 run 不在门3 植物样本或候选库中。</p></div>' % esc(acc))

    ext = ('<div class="note">外链：'
           '<a class="dl" href="https://www.ncbi.nlm.nih.gov/sra/?term=%s" target="_blank">NCBI SRA</a> · '
           '<a class="dl" href="https://www.ebi.ac.uk/ena/browser/view/%s" target="_blank">ENA</a> · '
           '<a class="dl" href="https://logan-pub.s3.us-east-1.amazonaws.com/c/%s/%s.contigs.fa.zst">'
           'Logan contigs（.fa.zst）</a></div>'
           % (esc(acc), esc(acc), esc(acc), esc(acc)))
    body = [ext, '<div class="grid g4" style="margin-bottom:14px">']
    body.append('<div class="stat"><div class="k">Run</div>'
                '<div class="v" style="font-size:17px">%s</div>'
                '<div class="s">%s · %s</div></div>'
                % (esc(acc), esc((s0 or {}).get("organism") or "—"),
                   esc((s0 or {}).get("country") or "—")))
    body.append('<div class="stat"><div class="k">Contig</div><div class="v">%s</div>'
                '<div class="s">其中 novel 植物 %s 条</div></div>'
                % (fmt(len(idx_rows) if idx_rows else len(contigs)), fmt(len(contigs))))
    body.append('<div class="stat"><div class="k">OTU（代表 run）</div><div class="v">%s</div>'
                '<div class="s">聚类代表为本 run</div></div>' % fmt(len(otus)))
    body.append('<div class="stat"><div class="k">Logan</div><div class="v">%s</div>'
                '<div class="s">候选命中 %s 条</div></div>'
                % ("有" if (s0 or {}).get("logan") else "无", fmt(len(cands))))
    body.append("</div>")

    body.append('<div class="card"><h2>候选命中 <span class="n">科 × 窗口</span></h2>')
    if cands:
        body.append('<div class="scroll"><table><thead><tr><th>科</th><th>窗口</th>'
                    '<th class="num">identity</th><th class="num">score</th>'
                    '<th class="num">reads</th><th class="num">depth</th><th>宿主类</th>'
                    '</tr></thead><tbody>')
        for c in cands:
            body.append('<tr><td>%s</td><td>%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td><td>%s</td></tr>'
                        % (esc(c["family"]), esc(c["band"] or c["window"]), esc(c["identity"]),
                           esc(c["score"]), fmt(c["n_reads"]), esc(c["depth"]),
                           esc(c["host_label"])))
        body.append("</tbody></table></div>")
    else:
        body.append('<div class="note">该 run 无候选命中。</div>')
    body.append("</div>")

    if cov:
        def _cell(ch):
            v = max(0, ord(ch) - 46)
            for lim, col in ((1, "#f7f7f7"), (8, "#fee5d9"), (16, "#fcbba1"),
                             (24, "#fc9272"), (32, "#fb6a4a"), (40, "#de2d26")):
                if v <= lim:
                    return col
            return "#a50f15"
        body.append('<div class="card"><h2>Serratus 覆盖 <span class="n">%s 个科命中</span></h2>'
                    % fmt(len(cov)))
        body.append('<table><thead><tr><th>科</th><th>Coverage（25 bin）</th>'
                    '<th class="num">Score</th><th class="num">Identity</th>'
                    '<th class="num">Reads</th><th class="num">Depth</th>'
                    '<th class="num">Aligned</th></tr></thead><tbody>')
        for r in cov:
            cells = "".join('<i style="display:inline-block;width:9px;height:14px;'
                            'margin:0 1px 0 0;background:%s"></i>' % _cell(ch)
                            for ch in (r["bins"] or "")[:25])
            body.append('<tr><td>%s</td><td style="white-space:nowrap">%s</td>'
                        '<td class="num">%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td></tr>'
                        % (esc(r["family"]), cells, esc(r["score"]), esc(r["identity"]),
                           fmt(r["n_reads"]), esc(r["depth"]), fmt(r["aligned_len"])))
        body.append("</tbody></table>")
        body.append('<div class="note">覆盖条为 Serratus 25-bin 编码（字符越靠后覆盖越高，白→红六级）；'
                    '这是该 run 在 Serratus 平台上的原始比对证据。</div></div>')
    body.append('<div class="card" id="contigs"><h2>Contig <span class="n">%s 条</span></h2>'
                % fmt(len(idx_rows) if idx_rows else len(contigs)))
    if idx_rows:
        novel = {r["contig"]: r for r in contigs}
        seqnames = _seq_contigs()
        body.append('<div class="scroll"><table><thead><tr><th>Contig</th>'
                    '<th class="num">长度</th><th class="num">深度</th><th>类型</th>'
                    '<th>科 / gclass</th><th class="num">OTU</th><th>序列</th>'
                    '</tr></thead><tbody>')
        for ctg, ln, dp in idx_rows:
            nv = novel.get(ctg)
            if nv:
                if ctg in seqnames:
                    seqcell = ('<a class="dl" href="/serratus/api/contig_seq/%s">FASTA</a>'
                               % quote(ctg, safe=""))
                elif nv["otu"]:
                    seqcell = ('<a class="dl" href="/serratus/api/otu_seq/%s">OTU 代表</a>'
                               % nv["otu"])
                else:
                    seqcell = "—"
                body.append('<tr><td class="mono">%s</td><td class="num">%s</td>'
                            '<td class="num">%s</td><td><span class="tag tRNA">novel</span></td>'
                            '<td>%s / %s</td><td class="num">%s</td><td>%s</td></tr>'
                            % (esc(ctg), fmt(ln), esc(dp), esc(nv["family"]),
                               esc(nv["gclass"]), fmt(nv["otu"] or ""), seqcell))
            else:
                body.append('<tr><td class="mono">%s</td><td class="num">%s</td>'
                            '<td class="num">%s</td><td><span class="tag tNo">已知/未入池</span></td>'
                            '<td class="ext">—</td><td class="num">—</td><td>—</td></tr>'
                            % (esc(ctg), fmt(ln), esc(dp)))
        body.append("</tbody></table></div>")
        body.append('<div class="note">Contig 来自 rdrp1 微组装索引（本 run 共 %s 条，按长度取前 500）。'
                    '「novel」为进入 39,944 条 novel 植物 contig 层的片段：有本地序列的直接下载 FASTA，'
                    '其余走 OTU 代表序列。「已知/未入池」为已知序列或未通过门1-4 的片段，本地未镜像序列。</div>'
                    % fmt(len(idx_rows)))
    else:
        if not contigs:
            body.append('<div class="note">索引库未命中该 run：Serratus 平台未为其产出 rdrp1 微组装'
                        '（随机抽样 15/15 在 S3 也返回 404），因此没有 contig 可展示；'
                        '该 run 的候选命中与覆盖证据见上方。</div>')
        else:
            body.append('<div class="scroll"><table><thead><tr><th>Contig</th>'
                        '<th class="num">长度</th><th class="num">深度</th><th>科</th>'
                        '<th>gclass</th><th class="num">OTU</th><th>序列</th>'
                        '</tr></thead><tbody>')
            seqnames = _seq_contigs()
            for c in contigs:
                if c["contig"] in seqnames:
                    seqcell = ('<a class="dl" href="/serratus/api/contig_seq/%s">FASTA</a>'
                               % quote(c["contig"], safe=""))
                elif c["otu"]:
                    seqcell = ('<a class="dl" href="/serratus/api/otu_seq/%s">OTU 代表</a>'
                               % c["otu"])
                else:
                    seqcell = "—"
                body.append('<tr><td class="mono">%s</td><td class="num">%s</td>'
                            '<td class="num">%s</td><td>%s</td><td>%s</td>'
                            '<td class="num">%s</td><td>%s</td></tr>'
                            % (esc(c["contig"]), fmt(c["length"]), esc(c["depth"]),
                               esc(c["family"]), esc(c["gclass"]), fmt(c["otu"] or ""),
                               seqcell))
            body.append("</tbody></table></div>")
    body.append("</div>")

    seqnames = _seq_contigs()
    dl_rows = [r for r in rows(
        "SELECT p.contig, p.length, p.family, p.gclass, "
        "(SELECT s.otu FROM sv_otu_seq s WHERE s.contig=p.contig) otu "
        "FROM sv_plant_contig p WHERE p.run=? ORDER BY p.length DESC", [acc])
        if r["contig"] in seqnames]
    if dl_rows:
        body.append('<div class="card"><h2>可下载 contig <span class="n">本地镜像 %s 条</span></h2>'
                    % fmt(len(dl_rows)))
        body.append('<div class="scroll"><table><thead><tr><th>Contig</th>'
                    '<th class="num">长度</th><th>科 / gclass</th><th class="num">OTU</th>'
                    '<th>序列</th></tr></thead><tbody>')
        for d in dl_rows:
            body.append('<tr><td class="mono">%s</td><td class="num">%s</td>'
                        '<td>%s / %s</td><td class="num">%s</td>'
                        '<td><a class="dl" href="/serratus/api/contig_seq/%s">FASTA</a></td></tr>'
                        % (esc(d["contig"]), fmt(d["length"]), esc(d["family"]),
                           esc(d["gclass"]), fmt(d["otu"] or ""), quote(d["contig"], safe="")))
        body.append("</tbody></table></div>")
        body.append('<div class="note">这些 contig 的序列已本地镜像，可直接下载 FASTA；'
                    '未列出的 contig 只有索引元数据。</div>')
        body.append("</div>")

    body.append('<div class="card"><h2>OTU <span class="n">代表 run 为本样本</span></h2>')
    if otus:
        body.append('<div class="scroll"><table><thead><tr><th>OTU</th><th>科</th><th>属</th>'
                    '<th class="num">长度</th><th class="num">contigs</th>'
                    '<th class="num">runs</th><th>序列</th></tr></thead><tbody>')
        for o in otus:
            body.append('<tr><td class="num"><a class="dl" href="/serratus/otu/%s">%s</a></td>'
                        '<td>%s</td><td><i>%s</i></td>'
                        '<td class="num">%s</td><td class="num">%s</td><td class="num">%s</td>'
                        '<td><a class="dl" href="/serratus/api/otu_seq/%s">FASTA</a></td></tr>'
                        % (fmt(o["otu"]), fmt(o["otu"]), esc(o["consensus_family"]),
                           esc(o["genus_merged"] or "—"), fmt(o["best_len"]),
                           fmt(o["n_contigs"]), fmt(o["n_runs"]), fmt(o["otu"])))
        body.append("</tbody></table></div>")
    else:
        body.append('<div class="note">本样本不是任何 OTU 的代表 run；'
                    '其 contig 仍可在上方清单查看。</div>')
    body.append("</div>")
    return render("样本 " + acc, "候选命中 · contig · OTU", "/serratus/", "".join(body))


@app.route("/serratus/family")
def family_page():
    cat = (request.args.get("cat") or "").strip()
    where, params = "", []
    if cat == "fungal":
        where, params = " WHERE category = ''", []
    elif cat:
        where, params = " WHERE category = ?", [cat]
    fams = rows("SELECT * FROM sv_family" + (where.replace(" WHERE ", " WHERE plant_family=1 AND ") if where else " WHERE plant_family=1") +
                " ORDER BY (category='') ASC, v4_contigs DESC, plant_contigs DESC", params)

    # KPI
    k = one("""SELECT COUNT(*) fam, SUM(rdrp) rdrp, SUM(serr_runs) runs,
               (SELECT COUNT(DISTINCT run) FROM sv_plant_contig) pruns,
               SUM(plant_contigs) pctg,
               SUM(v4_contigs) v4, SUM(v4_otus_keep) otu FROM sv_family""")

    body = ['<div class="grid g4" style="margin-bottom:16px">']
    body.append('<div class="stat"><div class="k">42 科口径</div><div class="v">42</div><div class="s">RdRP 可检出 %d 科 · 其余为 DNA/类病毒盲区</div></div>' % (k.get("rdrp") or 0))
    body.append('<div class="stat"><div class="k">植物样本 Run</div><div class="v">%s</div><div class="s">门3 明确植物样本</div></div>' % fmt(k.get("pruns") or 0))
    body.append('<div class="stat"><div class="k">植物样本 Contig</div><div class="v">%s</div><div class="s">门1-4 通过 %s</div></div>' % (fmt(k.get("pctg") or 0), fmt(k.get("v4") or 0)))
    body.append('<div class="stat"><div class="k">OTU（严格保留）</div><div class="v">%s</div>'
                '<div class="s">分科 90%% 核酸聚类</div></div>' % fmt(k.get("otu") or 0))
    body.append("</div>")

    body.append('<div class="card"><h2>科 → Run <span class="n">42 科 + 真菌对照</span></h2>')
    body.append('<form class="f"><select name="cat">')
    for v, t in [("", "全部"), ("RNA", "RNA 病毒"), ("DNA", "DNA 病毒"),
                 ("Viroid", "类病毒"), ("DNA-pararetrovirus", "DNA-逆转录"),
                 ("fungal", "真菌科（对照）")]:
        body.append('<option value="%s"%s>%s</option>' % (v, " selected" if v == cat else "", t))
    body.append('</select><button>筛选</button>')
    body.append('<a class="dl" href="/serratus/api/family.csv">导出 CSV</a></form>')

    maxctg = max([f["plant_contigs"] or 0 for f in fams] or [1]) or 1
    body.append('<div class="scroll"><table><thead><tr>'
                '<th>病毒科</th><th>类型</th><th class="num">Serratus Run</th>'
                '<th class="num">已知 ≥90</th><th class="num">新 45-89</th>'
                '<th class="num">植物 Run（科内）</th><th>植物 Contig</th>'
                '<th class="num">门1-4</th><th class="num">OTU</th><th class="num">OV Run</th>'
                '</tr></thead><tbody>')
    for f in fams:
        c = f["category"] or ""
        cls = {"RNA": "tRNA", "DNA": "tDNA", "Viroid": "tViroid"}.get(c, "tFungal")
        tag = c or "真菌/未分类"
        pct = 100.0 * (f["plant_contigs"] or 0) / maxctg
        body.append(
            '<tr><td><b>%s</b></td><td><span class="tag %s">%s</span></td>'
            '<td class="num">%s</td><td class="num">%s</td><td class="num">%s</td>'
            '<td class="num">%s</td>'
            '<td><div>%s</div><div class="bar"><i style="width:%.1f%%"></i></div></td>'
            '<td class="num">%s</td><td class="num">%s</td><td class="num">%s</td></tr>'
            % (esc(f["family"]), cls, esc(tag),
               (fmt(f["serr_runs"]) if (f["serr_runs"] or 0) > 0
                else '<span class="ext" title="%s">—</span>' % esc(f["serr_status"] or "no_hit")),
               (fmt(f["known_ge90"]) if (f["serr_runs"] or 0) > 0 else "—"),
               (fmt(f["novel_45_90"]) if (f["serr_runs"] or 0) > 0 else "—"),
               fmt(f["plant_runs"]),
               fmt(f["plant_contigs"]), pct, fmt(f["v4_contigs"]),
               fmt(f["v4_otus_keep"]), fmt(f["ov_runs"])))
    body.append("</tbody></table></div>")
    body.append('<div class="note">漏斗：植物样本 contig %s → 门1 剔真菌科 → 门2 属（12 纯植物病毒科例外）→ 门4 分科 90%% 聚类。'
                '"门1-4"列为最终通过 contig。DNA/卫星/类病毒科 Serratus Run=0 属 RdRP 设计性盲区，不是无检出。</div>'
                % fmt(k.get("pctg") or 0))
    body.append("</div>")
    return render("科 → Run", "42 个植物病毒科 · Serratus RdRP 检出与门1-4 筛选漏斗", "/serratus/family", "".join(body))


@app.route("/serratus/otu")
def otu_page():
    fam = (request.args.get("family") or "").strip()
    gs = (request.args.get("gs") or "").strip()
    page = max(1, request.args.get("page", 1, type=int))
    w, p = [], []
    if fam:
        w.append("consensus_family = ?")
        p.append(fam)
    if gs:
        w.append("genus_state = ?")
        p.append(gs)
    w.insert(0, "scope2='KEEP_PLANT_FAMILY'")
    where = " WHERE " + " AND ".join(w)
    total = one("SELECT COUNT(*) c FROM sv_otu" + where, p)["c"]
    fams = [r["consensus_family"] for r in rows(
        "SELECT DISTINCT consensus_family FROM sv_otu ORDER BY 1")]
    w.append("blacklisted=0")
    where = " WHERE " + " AND ".join(w)
    data = rows("SELECT * FROM sv_otu" + where + " ORDER BY best_len DESC LIMIT ? OFFSET ?",
                p + [PER_PAGE, (page - 1) * PER_PAGE])
    qs = "family=%s&gs=%s" % (esc(fam), esc(gs))
    ids = [r["otu"] for r in data]
    mem_counts, mem_rows = {}, {}
    if ids:
        qm = ",".join("?" * len(ids))
        for r in rows("SELECT otu, COUNT(*) n, COUNT(DISTINCT run) nr FROM sv_otu_member "
                      "WHERE otu IN (" + qm + ") GROUP BY otu", ids):
            mem_counts[r["otu"]] = (r["n"], r["nr"])
        for r in rows("SELECT otu, contig, run, length, depth FROM sv_otu_member "
                      "WHERE otu IN (" + qm + ") ORDER BY length DESC", ids):
            mem_rows.setdefault(r["otu"], []).append(r)

    body = ['<div class="card"><h2>OTU 浏览器 <span class="n">%s 个</span></h2>' % fmt(total)]
    body.append('<form class="f"><select name="family"><option value="">全部科</option>')
    for f in fams:
        body.append('<option%s>%s</option>' % (' selected' if f == fam else "", esc(f)))
    body.append('</select><select name="gs"><option value="">全部属状态</option>')
    for v, t in [("genus_confirmed_plant", "属确认（植物属）"),
                 ("genus_unassigned", "属未定（纯科例外）")]:
        body.append('<option value="%s"%s>%s</option>' % (v, " selected" if v == gs else "", t))
    body.append('</select><button>筛选</button>')
    body.append('<a class="dl" href="/serratus/api/otu.csv?family=%s">导出 CSV</a>'
                ' · <a class="dl" href="/serratus/api/otu_all.fasta.gz">代表序列 gz（9,048 条 · 3.2MB）</a>'
                ' · <a class="dl" href="/serratus/api/otu_all.fasta">未压缩 FASTA（11MB）</a></form>' % esc(fam))
    body.append('<div class="scroll"><table><thead><tr><th>OTU</th><th>代表 contig</th>'
                '<th class="num">长度</th><th class="num">深度</th><th>代表 Run</th>'
                '<th class="num">contigs</th><th class="num">runs</th><th>科</th>'
                '<th>属（合并）</th><th>属状态</th>'
                '<th class="num">族方法</th><th>成员 / run</th>'
                '<th>序列</th></tr></thead><tbody>')
    for r in data:
        _mc = mem_counts.get(r["otu"], (0, 0))
        _ml = mem_rows.get(r["otu"], [])
        _gen = (("<i>%s</i>" % esc(r["genus_merged"])) +
                (" <span class=\"ext\">%d工具</span>" % (r.get("genus_merged_n") or 0)
                 if (r.get("genus_merged_n") or 0) >= 2 else "")
                if r.get("genus_merged") else "—")
        _gstate = {"genus_confirmed_plant": "属确认（植物属）",
                   "genus_unassigned": "属未定"}.get(r["genus_state"], esc(r["genus_state"]))
        _mhtml = ('<a class="dl" href="/serratus/otu/%s">%s 成员<br>%s run</a>'
                  % (fmt(r["otu"]), fmt(_mc[0]), fmt(_mc[1]))) if _mc[0] else "—"
        body.append('<tr><td class="num">%s</td><td class="mono">%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td>'
                    '<td class="mono"><a class="dl" href="https://www.ncbi.nlm.nih.gov/sra/?term=%s">%s</a></td>'
                    '<td class="num">%s</td><td class="num">%s</td><td>%s</td>'
                    '<td>%s</td><td>%s</td><td class="num">%s</td><td>%s</td>'
                    '<td><a class="dl" href="/serratus/api/otu_seq/%s">FASTA</a></td></tr>'
                    % (fmt(r["otu"]), esc(r["best_contig"]), fmt(r["best_len"]),
                       esc(r["best_depth"]), esc(r["best_run"]), esc(r["best_run"]),
                       fmt(r["n_contigs"]), fmt(r["n_runs"]), esc(r["consensus_family"]),
                       _gen, _gstate, fmt(r["fam_methods"]), _mhtml, fmt(r["otu"])))
    body.append("</tbody></table></div>")
    body.append(page_links(qs, page, total))
    body.append('<div class="note">OTU = 门1-4 通过的植物样本 contig 按科执行 cd-hit-est -c 0.9 -aS 0.9 的簇；'
                '代表 contig 取长度最大者；「序列」列可直接下载该代表 contig 的 FASTA（取自 Serratus rdrp1 微组装）。'
                '「属未定」仅保留在 12 个纯植物病毒科内。</div></div>')
    return render("OTU", "分科 90% 核酸聚类 OTU · 代表 contig 与属状态", "/serratus/otu", "".join(body))


@app.route("/serratus/otu/<otu>")
def otu_detail(otu):
    n = _parse_otu(otu)
    if n is None:
        return Response("bad otu\n", mimetype="text/plain", status=404)
    otu = n
    o = one("SELECT * FROM sv_otu WHERE otu=?", [otu])
    mem = rows("SELECT contig, run, length, depth FROM sv_otu_member WHERE otu=? "
               "ORDER BY length DESC", [otu])
    if not o:
        return render("OTU", "未找到", "/serratus/", '<div class="card"><h2>OTU %s 不存在</h2></div>' % otu)
    body = ['<div class="grid g4" style="margin-bottom:14px">']
    body.append('<div class="stat"><div class="k">OTU</div><div class="v">%s</div>'
                '<div class="s">%s</div></div>' % (fmt(otu), esc(o["consensus_family"])))
    body.append('<div class="stat"><div class="k">属</div><div class="v" style="font-size:17px">%s</div>'
                '<div class="s">%s</div></div>'
                % (esc(o["genus_merged"] or "—"),
                   {"genus_confirmed_plant": "属确认", "genus_unassigned": "属未定"
                    }.get(o["genus_state"], "")))
    body.append('<div class="stat"><div class="k">成员</div><div class="v">%s</div>'
                '<div class="s">%s 个 run</div></div>'
                % (fmt(len(mem)), fmt(len({m["run"] for m in mem}))))
    body.append('<div class="stat"><div class="k">代表 contig</div>'
                '<div class="v" style="font-size:14px">%s bp</div>'
                '<div class="s"><a class="dl" href="/serratus/api/otu_seq/%s">下载 FASTA</a></div></div>'
                % (fmt(o["best_len"]), fmt(otu)))
    body.append("</div>")
    body.append('<div class="card"><h2>成员清单 <span class="n">%s 条</span></h2>' % fmt(len(mem)))
    body.append('<div class="scroll"><table><thead><tr><th>#</th><th>Contig</th><th>Run</th>'
                '<th class="num">长度</th><th class="num">深度</th></tr></thead><tbody>')
    for i, m in enumerate(mem, 1):
        body.append('<tr><td class="num">%s</td><td class="mono">%s</td>'
                    '<td class="mono"><a class="dl" href="/serratus/sample/%s">%s</a></td>'
                    '<td class="num">%s</td><td class="num">%s</td></tr>'
                    % (i, esc(m["contig"]), esc(m["run"]), esc(m["run"]),
                       fmt(m["length"]), esc(m["depth"])))
    body.append("</tbody></table></div>")
    body.append('<div class="note">成员来自 v4 90%% nt 聚类（cd-hit-est -c 0.9 -aS 0.9）；'
                '代表 contig 为簇内最长片段。</div></div>')
    return render("OTU " + str(otu), "成员清单 · 代表序列", "/serratus/", "".join(body))


@app.route("/serratus/contig")
def contig_page():
    fam = (request.args.get("family") or "").strip()
    gs = (request.args.get("gs") or "").strip()
    page = max(1, request.args.get("page", 1, type=int))
    w, p = [], []
    if fam:
        w.append("family = ?")
        p.append(fam)
    if gs:
        w.append("gclass = ?")
        p.append(gs)
    where = (" WHERE " + " AND ".join(w)) if w else ""
    only_seq = (request.args.get("seq") or "") == "1"
    total_all = one("SELECT COUNT(*) c FROM sv_plant_contig" + where, p)["c"]
    fams = [r["family"] for r in rows(
        "SELECT DISTINCT family FROM sv_plant_contig WHERE family != '' ORDER BY 1")]
    if only_seq:
        seqnames = _seq_contigs()
        matched = [r for r in rows("SELECT * FROM sv_plant_contig" + where +
                                   " ORDER BY length DESC", p)
                   if r["contig"] in seqnames]
        total = len(matched)
        data = matched[(page - 1) * PER_PAGE: page * PER_PAGE]
    else:
        total = total_all
        data = rows("SELECT * FROM sv_plant_contig" + where +
                    " ORDER BY length DESC LIMIT ? OFFSET ?",
                    p + [PER_PAGE, (page - 1) * PER_PAGE])
    qs = "family=%s&gs=%s&seq=%s" % (esc(fam), esc(gs), "1" if only_seq else "")
    body = ['<div class="card"><h2>明确植物样本 Contig <span class="n">%s 条</span></h2>' % fmt(total)]
    body.append('<form class="f"><select name="family"><option value="">全部科</option>')
    for f in fams:
        body.append('<option%s>%s</option>' % (' selected' if f == fam else "", esc(f)))
    body.append('</select><select name="gs"><option value="">全部 gclass</option>')
    for v, t in [("plant_genus", "植物属"), ("unknown_keep", "未知保留"),
                 ("unresolved", "未解析"), ("unknown_drop", "未知剔除")]:
        body.append('<option value="%s"%s>%s</option>' % (v, " selected" if v == gs else "", t))
    body.append('</select><button>筛选</button>')
    body.append('<a class="dl" href="/serratus/api/contig.csv?family=%s">导出 CSV</a>'
                ' · <a class="dl" href="/serratus/api/contig_all_full.fasta.gz">contig 序列 gz（本地镜像 39,877 / 39,944 条）</a>'
                ' · <a class="dl" href="/serratus/api/contig_all_full.fasta">未压缩 FASTA</a></form>' % esc(fam))
    seqnames = _seq_contigs()
    body.append('<div class="scroll"><table><thead><tr><th>Contig</th><th>Run</th>'
                '<th class="num">长度</th><th class="num">深度</th><th>科</th>'
                '<th>gclass</th><th>宿主标签</th><th>序列</th></tr></thead><tbody>')
    for r in data:
        seqcell = ('<a class="dl" href="/serratus/api/contig_seq/%s">FASTA</a>'
                   % quote(r["contig"], safe="")) if r["contig"] in seqnames else "—"
        body.append('<tr><td class="mono">%s</td>'
                    '<td class="mono"><a class="dl" href="https://www.ncbi.nlm.nih.gov/sra/?term=%s">%s</a></td>'
                    '<td class="num">%s</td><td class="num">%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'
                    % (esc(r["contig"]), esc(r["run"]), esc(r["run"]), fmt(r["length"]),
                       esc(r["depth"]), esc(r["family"]), esc(r["gclass"]), esc(r["host_label"]),
                       seqcell))
    body.append("</tbody></table></div>")
    body.append(page_links(qs, page, total))
    body.append('<div class="note">门3 明确植物样本（SRA host_sam/organism 经 NCBI taxdump 解析到 Viridiplantae）；'
                '环境样本已全部排除。本层为门1/门2 之前的口径。'
                '本地镜像 39,877 / 39,944 条（micro 33,596 + macro 6,281，长度按索引校验；'
                '67 条在公开 Serratus 装配版本中缺失）：「序列」列有镜像的给 FASTA；'
                '整层下载见上方 gz/FASTA。</div></div>')
    return render("Contig", "明确植物样本 contig · 门3 口径", "/serratus/contig", "".join(body))


@app.route("/serratus/logan")
def logan_page():
    """Logan v1.2 资产台账：两半区实存/缺失 + 科级覆盖 + 缺失清单下载。"""
    inv = rows("SELECT half, status, COUNT(*) n FROM sv_logan GROUP BY half, status")
    got = {(r["half"], r["status"]): r["n"] for r in inv}
    h246, m246 = got.get(("246", "have"), 0), got.get(("246", "missing"), 0)
    h241, m241 = got.get(("241", "have"), 0), got.get(("241", "missing"), 0)
    tot_have, tot_miss = h246 + h241, m246 + m241

    # 科级覆盖（候选层 logan=1 的行数 + 去重 run 数）
    fams = cached("logan_fam", lambda: rows(
        "SELECT family, COUNT(*) cand, COUNT(DISTINCT run_id) runs "
        "FROM candidates WHERE logan=1 GROUP BY family ORDER BY runs DESC"), 600)
    maxruns = max([f["runs"] or 0 for f in fams] or [1]) or 1

    body = ['<div class="grid g4" style="margin-bottom:16px">']
    body.append('<div class="stat"><div class="k">Logan contigs 在库</div><div class="v">%s</div>'
                '<div class="s">2,791 计划 run 的 %.1f%%</div></div>'
                % (fmt(tot_have), 100.0 * tot_have / max(1, tot_have + tot_miss)))
    body.append('<div class="stat"><div class="k">246 半区</div><div class="v">%s</div>'
                '<div class="s">缺失 %s（S3 404/dehost 失败）</div></div>' % (fmt(h246), fmt(m246)))
    body.append('<div class="stat"><div class="k">241 半区</div><div class="v">%s</div>'
                '<div class="s">缺失 %s</div></div>' % (fmt(h241), fmt(m241)))
    body.append('<div class="stat"><div class="k">形态</div><div class="v">dehosted</div>'
                '<div class="s">kraken2 去宿主后 contigs（.fa.zst）</div></div>')
    body.append("</div>")

    body.append('<div class="card"><h2>资产说明</h2>'
                '<table><thead><tr><th>项</th><th>值</th></tr></thead><tbody>'
                '<tr><td>数据源</td><td>LOGAN v1.2（s3://logan-pub）预组装 contigs</td></tr>'
                '<tr><td>覆盖对象</td><td>Serratus OTU 2,791 run（246 前 1,396 / 241 后 1,395，零重叠）</td></tr>'
                '<tr><td>处理</td><td>kraken2 PlusPFP 去宿主 → {acc}.dehosted.fa.zst</td></tr>'
                '<tr><td>存放</td><td>iyun280：246_data/.../logan_contigs、241_data/.../logan_contigs</td></tr>'
                '<tr><td>缺失构成</td><td>Logan S3 404 + dehost 失败；清单可下载逐条核对</td></tr>'
                '</tbody></table>'
                '<div class="note">命中候选层的 run 在「检索表」中带 Logan 有/无标记（8,024 行候选、2,598 runs）。'
                '<a class="dl" href="/serratus/api/logan_missing.csv">下载缺失清单 CSV</a></div></div>')

    body.append('<div class="card"><h2>科级 Logan 覆盖 <span class="n">命中候选层</span></h2>')
    body.append('<div class="scroll"><table><thead><tr><th>病毒科</th>'
                '<th class="num">候选行</th><th class="num">runs</th><th>runs 占比</th>'
                '</tr></thead><tbody>')
    for f in fams:
        pct = 100.0 * (f["runs"] or 0) / maxruns
        body.append('<tr><td>%s</td><td class="num">%s</td><td class="num">%s</td>'
                    '<td><div class="bar"><i style="width:%.1f%%"></i></div></td></tr>'
                    % (esc(f["family"]), fmt(f["cand"]), fmt(f["runs"]), pct))
    body.append("</tbody></table></div></div>")

    # 逐 run 表（分页，S3 微组装外链）
    pg = max(1, request.args.get("page", 1, type=int))
    per = 100
    tot = one("SELECT COUNT(*) c FROM sv_logan WHERE status='have'")["c"]
    runs = rows("SELECT acc, half FROM sv_logan WHERE status='have' "
                "ORDER BY half, acc LIMIT ? OFFSET ?", [per, (pg - 1) * per])
    body.append('<div class="card"><h2>在库 run 清单 <span class="n">2,598</span></h2>')
    body.append('<div class="scroll"><table><thead><tr><th>Run</th><th>半区</th>'
                '<th>SRA</th><th>样本页</th></tr></thead><tbody>')
    for r in runs:
        a = esc(r["acc"])
        body.append('<tr><td class="mono">%s</td><td>%s</td>'
                    '<td><a class="dl" href="https://www.ncbi.nlm.nih.gov/sra/?term=%s">SRA</a></td>'
                    '<td><a class="dl" href="/serratus/sample/%s#contigs">contigs</a></td>'
                    '</tr>' % (a, esc(r["half"]), a, a))
    body.append("</tbody></table></div>")
    body.append(page_links("", pg, tot, per))
    body.append('<div class="note">dehosted contigs（kraken2 去宿主）存于 iyun280，未开放公网下载；'
                '样本页列出该 run 的 contig 清单与可下载序列。</div></div>')
    return render("Logan 数据", "LOGAN v1.2 预组装 contigs 资产 · 两半区在库与缺失",
                  "/serratus/logan", "".join(body))


@app.route("/serratus/api/logan_missing.csv")
def api_logan_missing_csv():
    data = rows("SELECT acc, half FROM sv_logan WHERE status='missing' ORDER BY half, acc")
    return _csv_response(["acc", "half"], data, "serratus_logan_missing.csv")


@app.route("/serratus/api/contig_all.fasta")
def api_contig_all_fasta_raw():
    plain = os.path.join(SERRATUS_DATA_DIR, "v4_contigs.fa")
    if os.path.exists(plain):
        return send_file(plain, mimetype="text/plain", as_attachment=True,
                         download_name="serratus_v4_contigs.fasta", max_age=86400)
    return Response("not built\n", mimetype="text/plain", status=404)


@app.route("/serratus/api/otu_all.fasta")
def api_otu_all_fasta_raw():
    def _gen():
        for r in rows("SELECT contig, otu, length, seq FROM sv_otu_seq "
                      "WHERE seq IS NOT NULL ORDER BY otu"):
            yield ">%s OTU=%s length=%s\n" % (r["contig"], r["otu"], r["length"])
            s0 = r["seq"]
            yield "\n".join(s0[i:i + 70] for i in range(0, len(s0), 70)) + "\n"
    return Response(_gen(), mimetype="text/plain",
                    headers={"Content-Disposition": "attachment; filename=serratus_otu_reps.fasta"})


@app.route("/serratus/api/contig_all_full.fasta")
def api_contig_all_full_raw():
    if os.path.exists(FULL_FASTA):
        return send_file(FULL_FASTA, mimetype="text/plain", as_attachment=True,
                         download_name="serratus_plant_contigs_39944.fasta", max_age=86400)
    return Response("not built\n", mimetype="text/plain", status=404)


@app.route("/serratus/api/contig_all_full.fasta.gz")
def api_contig_all_full_gz():
    if os.path.exists(FULL_FASTA_GZ):
        return send_file(FULL_FASTA_GZ, mimetype="application/gzip",
                         as_attachment=True,
                         download_name="serratus_plant_contigs_39944.fasta.gz",
                         max_age=86400)
    return Response("not built\n", mimetype="text/plain", status=404)


@app.route("/serratus/api/contig_all.fasta.gz")
def api_contig_all_fasta():
    static_gz = os.path.join(SERRATUS_DATA_DIR, "v4_contigs.fa.gz")
    if os.path.exists(static_gz):
        return send_file(static_gz, mimetype="application/gzip",
                         as_attachment=True, download_name="serratus_v4_contigs.fasta.gz",
                         max_age=86400)
    return Response("not built\n", mimetype="text/plain", status=404)


@app.route("/serratus/api/otu_all.fasta.gz")
def api_otu_all_fasta():
    static_gz = os.path.join(SERRATUS_DATA_DIR, "sv_otu_reps.fasta.gz")
    if os.path.exists(static_gz):
        return send_file(static_gz, mimetype="application/gzip",
                         as_attachment=True, download_name="serratus_otu_reps.fasta.gz",
                         max_age=86400)
    import gzip
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        for r in rows("SELECT contig, otu, length, seq FROM sv_otu_seq WHERE seq IS NOT NULL ORDER BY otu"):
            gz.write((">%s OTU=%s length=%s\n" % (r["contig"], r["otu"], r["length"])).encode())
            s0 = r["seq"]
            gz.write(("\n".join(s0[i:i + 70] for i in range(0, len(s0), 70)) + "\n").encode())
    return Response(buf.getvalue(), mimetype="application/gzip",
                    headers={"Content-Disposition": "attachment; filename=serratus_otu_reps.fasta.gz"})


@app.route("/serratus/compare")
def compare_page():
    data = rows("SELECT * FROM sv_compare ORDER BY serr_runs DESC")
    body = ['<div class="card"><h2>平台对比 · Serratus vs OpenVirome <span class="n">42 科</span></h2>']
    body.append('<div class="scroll"><table><thead><tr><th>病毒科</th>'
                '<th class="num">Serratus Run</th><th class="num">已知 ≥90</th>'
                '<th class="num">新 45-89</th><th class="num">OpenVirome Run</th>'
                '<th class="num">交集</th><th class="num">仅 Serratus</th><th class="num">仅 OV</th>'
                '<th>Serratus 状态</th></tr></thead><tbody>')
    for r in data:
        body.append('<tr><td><b>%s</b></td><td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td><td class="ext">%s</td></tr>'
                    % (esc(r["family"]), fmt(r["serr_runs"]), fmt(r["serr_known_ge90"]),
                       fmt(r["serr_novel_45_90"]), fmt(r["ov_runs"]), fmt(r["both_runs"]),
                       fmt(r["only_serr"]), fmt(r["only_ov"]), esc(r["serr_status"])))
    body.append("</tbody></table></div>")
    body.append('<div class="note">Serratus 口径 identity≥45 & score≥10（弱信号档），OpenVirome 为 palmprint 判定；'
                'Serratus ⊃ OV 在 13/13 可比科出现，是口径更松而非更灵敏。两平台数字不可直接相加减。</div>')
    body.append('<div class="warn">EMPTY_EXPLORER = Serratus 库 0 命中（DNA/卫星/类病毒科，RdRP 设计性盲区）；'
                'GATEWAY_502 = 平台网关故障，非真实 0。</div></div>')
    return render("平台对比", "42 科逐 run 集合对比（2026-10-31 实测）", "/serratus/compare", "".join(body))


@app.route("/serratus/methods")
def methods_page():
    meta = {r["k"]: r["v"] for r in rows("SELECT * FROM sv_meta")}
    body = ['<div class="card"><h2>方法与口径</h2>']
    body.append('<table><thead><tr><th>字段</th><th>值</th></tr></thead><tbody>')
    for k, v in meta.items():
        body.append('<tr><td class="mono">%s</td><td>%s</td></tr>' % (esc(k), esc(v)))
    body.append("</tbody></table>")
    body.append('<div class="note">'
                '<b>四道闸</b>：门3 样本源（明确植物，硬门）→ 门1 科（植物病毒科，剔真菌科）→ '
                '门2 属（植物病毒属；属未定仅限 12 个纯植物病毒科）→ 门4 分科 90% 核酸聚类（cd-hit-est -c 0.9 -aS 0.9）。'
                '</div>')
    body.append('<div class="warn"><b>盲区声明</b>：RdRP 法对 DNA 病毒、卫星 DNA、类病毒共 11 科为设计性零命中；'
                '这些科的数字必须由 STAT/Kraken2 通道补位，不能解释为"无检出"。</div>')
    body.append('<div class="note"><b>数字冻结</b>：候选 325,249（28 科 × 2 窗口）；'
                '植物样本 contig 39,944；门1-4 通过 10,452；严格保留 OTU 6,371（含回收子集）。'
                '历史口径（4,747 / 3,302 / 2,247）见 STATUS 文档，不再用于页面展示。</div></div>')
    return render("方法与口径", "阈值、漏斗与冻结数字", "/serratus/methods", "".join(body))


# ---------------------------------------------------------------- original APIs
def _headline_stats():
    """页头口径：与概览 KPI 一致（weak=0）。"""
    return cached("headline_stats", lambda: one(
        "SELECT COUNT(*) cands, COUNT(DISTINCT family) fams FROM candidates "
        "WHERE plant_family=1 AND weak=0"), 600)


@app.route("/serratus/search")
def search_page():
    """候选检索页（原 /serratus/ 首页，含筛选与 CSV 导出）。"""
    html = open(os.path.join(HERE, "index.html"), encoding="utf-8").read()
    hs = _headline_stats()
    html = (html.replace("{{FAM_DETECT}}", fmt(hs["fams"]))
                .replace("{{CAND_N}}", fmt(hs["cands"])))
    return Response(html, mimetype="text/html")


# 旧版 ?tab= 深链 → 新页面
_LEGACY_TABS = {
    "ov": "/serratus/overview",
    "se": "/serratus/search",
    "ho": "/serratus/hosts",
    "ph": "/serratus/taxonomy",
    "mt": "/serratus/methods",
}


@app.route("/serratus/")
@app.route("/serratus")
def page():
    """入口默认落到概览；旧 ?tab= 深链继续可用。"""
    k = (request.args.get("tab") or "").strip()
    resp = redirect(_LEGACY_TABS.get(k, "/serratus/overview"), code=302)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/serratus/api/overview")
def api_overview():
    def _build():
        agg = rows("SELECT family, window, n, plant, insect, fungi, animal, env "
                   "FROM agg_overview ORDER BY family, window") if _has_table("agg_overview") else []
        if agg:
            fams = sorted(set(r["family"] for r in agg))
            return {"families": fams, "windows": ["45-89", "90-100"], "rows": agg,
                    "labels_zh": {"plants": "植物", "insects": "昆虫媒介", "fungi": "真菌",
                                  "animals": "动物", "env_metagenome": "环境宏基因组",
                                  "plant_exact": "白名单实锤"}}
        fams = [r["family"] for r in rows("SELECT DISTINCT family FROM candidates ORDER BY 1")]
        data = rows("""SELECT family, window, COUNT(*) n,
        SUM(CASE WHEN host_label='plants' OR plant_exact=1 THEN 1 ELSE 0 END) plant,
        SUM(CASE WHEN host_label='insects' THEN 1 ELSE 0 END) insect,
        SUM(CASE WHEN host_label='fungi' THEN 1 ELSE 0 END) fungi,
        SUM(CASE WHEN host_label='animals' THEN 1 ELSE 0 END) animal,
        SUM(CASE WHEN host_label='env_metagenome' THEN 1 ELSE 0 END) env
            FROM candidates WHERE plant_family=1 GROUP BY family, window""")
        return {"families": fams, "windows": ["45-89", "90-100"], "rows": data,
                "labels_zh": {"plants": "植物", "insects": "昆虫媒介", "fungi": "真菌",
                              "animals": "动物", "env_metagenome": "环境宏基因组",
                              "plant_exact": "白名单实锤"}}
    return jsonify(cached("overview", _build, 600))


def _cand_where(args):
    w, p = [], []
    if (args.get("scope") or "") != "all":
        w.append("plant_family=1")
    if (args.get("weak") or "") != "1":
        w.append("weak=0")
    fam = (args.get("family") or "").strip()
    if fam:
        w.append("family = ?"); p.append(fam)
    win = (args.get("window") or "").strip()
    if win:
        w.append("window = ?"); p.append(win)
    band = (args.get("band") or "").strip()
    if band:
        w.append("band = ?"); p.append(band)
    host = (args.get("host") or "").strip()
    if host == "plants_any":
        w.append("plant_exact = 1")
    elif host:
        w.append("host_label = ?"); p.append(host)
    sm = args.get("score_min", type=float)
    if sm is not None:
        w.append("score >= ?"); p.append(sm)
    im = args.get("identity_min", type=float)
    if im is not None:
        w.append("identity >= ?"); p.append(im)
    nr = args.get("nreads_min", type=int)
    if nr is not None:
        w.append("n_reads >= ?"); p.append(nr)
    lg = (args.get("logan") or "").strip()
    if lg == "1":
        w.append("logan = 1")
    elif lg == "0":
        w.append("(logan = 0 OR logan IS NULL)")
    runq = (args.get("run") or "").strip()
    if runq:
        w.append("run_id LIKE ?")
        p.append("%" + runq + "%")
    q = (args.get("q") or "").strip()
    if q:
        w.append("(organism LIKE ? OR country LIKE ?)")
        p.extend(["%" + q + "%", "%" + q + "%"])
    return ((" WHERE " + " AND ".join(w)) if w else ""), p


CAND_COLS = ("run_id", "family", "window", "identity", "score", "n_reads", "depth",
             "host_label", "organism", "plant_exact", "country", "release_date", "assay_type",
             "logan", "weak", "band")


@app.route("/serratus/api/candidates")
def api_candidates():
    where, params = _cand_where(request.args)
    sort = request.args.get("sort") or "score_desc"
    order = {
        "score_desc": "score DESC, n_reads DESC", "score_asc": "score ASC, n_reads ASC",
        "nreads_desc": "n_reads DESC", "nreads_asc": "n_reads ASC",
        "identity_desc": "identity DESC, score DESC", "identity_asc": "identity ASC, score DESC",
        "depth_desc": "depth DESC", "depth_asc": "depth ASC",
        "date_desc": "release_date DESC", "date_asc": "release_date ASC",
        "run_asc": "run_id ASC", "run_desc": "run_id DESC",
        "family_asc": "family ASC", "family_desc": "family DESC",
        "window_asc": "window ASC", "window_desc": "window DESC",
        "organism_asc": "organism ASC", "organism_desc": "organism DESC",
        "country_asc": "country ASC", "country_desc": "country DESC",
        "host_asc": "host_label ASC", "logan_desc": "logan DESC, score DESC",
        "band_asc": "identity DESC, score DESC", "band_desc": "identity ASC, score ASC",
    }.get(sort, "score DESC, n_reads DESC")
    pg = max(1, request.args.get("page", 1, type=int))
    per = min(100, max(10, request.args.get("per_page", 50, type=int)))
    total = one("SELECT COUNT(*) c FROM candidates" + where, params)["c"]
    data = rows("SELECT " + ",".join(CAND_COLS) + " FROM candidates" + where +
                " ORDER BY " + order + " LIMIT ? OFFSET ?",
                params + [per, (pg - 1) * per])
    return jsonify({"total": total, "page": pg, "per_page": per, "rows": data})


@app.route("/serratus/api/hostagg")
def api_hostagg():
    args = request.args
    filtered = any(args.get(k) for k in ("family", "window", "host", "score_min",
                                         "identity_min", "nreads_min", "q", "logan"))
    if not filtered:
        data = rows("SELECT organism, runs, cand FROM agg_host ORDER BY cand DESC LIMIT 100")
        if data:
            return jsonify(data)
    where, params = _cand_where(args)
    data = rows("SELECT organism, COUNT(DISTINCT run_id) runs, COUNT(*) cand FROM candidates" +
                where + " GROUP BY organism ORDER BY cand DESC LIMIT 100", params)
    return jsonify(data)


@app.route("/serratus/api/countries")
def api_countries():
    args = request.args
    filtered = any(args.get(k) for k in ("family", "window", "host", "score_min",
                                         "identity_min", "nreads_min", "q", "logan"))
    if not filtered:
        data = rows("SELECT country, runs, cand FROM agg_country ORDER BY cand DESC LIMIT 100")
        if data:
            return jsonify(data)
    where, params = _cand_where(args)
    data = rows("SELECT country, COUNT(DISTINCT run_id) runs, COUNT(*) cand FROM candidates" +
                where + " GROUP BY country ORDER BY cand DESC LIMIT 100", params)
    return jsonify(data)


@app.route("/serratus/api/plant_host")
def api_plant_host():
    agg = (request.args.get("agg") or "family").strip()
    col = {"family": "family", "genus": "genus", "order": "rank_order",
           "species": "organism"}.get(agg, "family")
    data = rows("SELECT %s name, SUM(n_runs) runs, SUM(n_cand) cand FROM plant_host "
                "WHERE %s != '' GROUP BY %s ORDER BY SUM(n_runs) DESC LIMIT 100"
                % (col, col, col))
    return jsonify(data)


@app.route("/serratus/api/candidates.csv")
@app.route("/serratus/api/export")
def api_export():
    where, params = _cand_where(request.args)
    data = rows("SELECT " + ",".join(CAND_COLS) + " FROM candidates" + where +
                " ORDER BY score DESC, n_reads DESC LIMIT 200000", params)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(CAND_COLS))
    w.writeheader()
    w.writerows(data)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=serratus_candidates.csv"})


def _csv_response(header, data, name):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in data:
        w.writerow([r.get(h, "") for h in header])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=" + name})


@app.route("/serratus/api/otu_seq/<otu>")
def api_otu_seq(otu):
    n = _parse_otu(otu)
    if n is None:
        return Response(">bad OTU\n", mimetype="text/plain", status=404)
    otu = n
    r = one("SELECT contig, length, seq FROM sv_otu_seq WHERE otu = ?", [otu])
    if not r or not r.get("seq"):
        return Response(">OTU%d not available\n" % otu, mimetype="text/plain", status=404)
    fa = ">%s OTU=%d length=%s\n" % (r["contig"], otu, r["length"])
    seq = r["seq"]
    fa += "\n".join(seq[i:i + 70] for i in range(0, len(seq), 70)) + "\n"
    return Response(fa, mimetype="text/plain",
                    headers={"Content-Disposition":
                             "attachment; filename=OTU%d_%s.fa" % (otu, r["contig"].split(".")[0])})


@app.route("/serratus/api/contig_seq/<path:contig>")
def api_contig_seq(contig):
    """Download one contig: v4_contigs.fa first, sv_otu_seq rep as fallback."""
    seq = _v4_sequences().get(contig) or ""
    if not seq:
        r = one("SELECT seq FROM sv_otu_seq WHERE contig=?", [contig])
        seq = (r or {}).get("seq") or ""
    if not seq:
        return Response("contig sequence not mirrored\n", mimetype="text/plain", status=404)
    fa = ">%s\n" % contig
    fa += "\n".join(seq[i:i + 70] for i in range(0, len(seq), 70)) + "\n"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", contig)[:120] or "contig"
    return Response(fa, mimetype="text/plain",
                    headers={"Content-Disposition":
                             "attachment; filename=%s.fasta" % safe})


@app.route("/serratus/api/novel_otu.csv")
def api_novel_otu_csv():
    TIER_SQL = ("CASE WHEN best_len>=2000 AND n_contigs>=2 THEN 'A' "
                "WHEN best_len>=1500 THEN 'B' WHEN best_len>=1000 THEN 'C' ELSE 'D' END")
    data = rows("SELECT otu, consensus_family, genus_state, " + TIER_SQL + " tier, "
                "best_len, best_depth, best_run, n_contigs, n_runs, host_labels "
                "FROM sv_otu WHERE genus_state='genus_unassigned' "
                "AND consensus_family IN " + PURE_SQL + " ORDER BY tier, best_len DESC",
                list(PURE_FAMS))
    return _csv_response(["otu", "consensus_family", "genus_state", "tier", "best_len",
                          "best_depth", "best_run", "n_contigs", "n_runs", "host_labels"],
                         data, "serratus_novel_otu.csv")


@app.route("/serratus/api/family.csv")
def api_family_csv():
    data = rows("SELECT * FROM sv_family ORDER BY plant_contigs DESC")
    return _csv_response(["family", "category", "rdrp", "serr_runs", "known_ge90",
                          "novel_45_90", "plant_runs", "plant_contigs", "v4_contigs",
                          "v4_otus_keep", "ov_runs", "both_runs"], data, "serratus_family42.csv")


@app.route("/serratus/api/otu.csv")
def api_otu_csv():
    fam = (request.args.get("family") or "").strip()
    if fam:
        data = rows("SELECT * FROM sv_otu WHERE consensus_family=? ORDER BY best_len DESC", [fam])
    else:
        data = rows("SELECT * FROM sv_otu ORDER BY best_len DESC")
    return _csv_response(["otu", "consensus_family", "genus_state", "n_contigs", "n_runs",
                          "best_run", "best_len", "best_depth", "host_labels"], data,
                         "serratus_otu.csv")


@app.route("/serratus/api/contig.csv")
def api_contig_csv():
    fam = (request.args.get("family") or "").strip()
    if fam:
        data = rows("SELECT * FROM sv_plant_contig WHERE family=? ORDER BY length DESC", [fam])
    else:
        data = rows("SELECT * FROM sv_plant_contig ORDER BY length DESC LIMIT 100000")
    return _csv_response(["contig", "run", "length", "depth", "family", "gclass", "host_label"],
                         data, "serratus_plant_contigs.csv")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5012, threaded=True)

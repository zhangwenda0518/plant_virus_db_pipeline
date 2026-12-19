#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SRA Plant Virus Surveillance — Flask 服务
路由前缀 /sra/（nginx 反代 127.0.0.1:5007）

页面：
  /sra/                 概览
  /sra/virus            病毒科/属/种 × 植物/昆虫样本
  /sra/plant            植物科/属 → 植物病毒
  /sra/insect           昆虫科/属 → 植物病毒
  /sra/triple           植物-昆虫-病毒 三方共现
  /sra/candidates       潜在样本（植物 / 昆虫）
  /sra/methods          方法与口径（入口在帮助信息 Help & Docs）

已下线（旧链接 301 到 /sra/）：
  /sra/network          关联网络（与表格板块重复）
  /sra/sankey           桑基流向（与表格板块重复）

下钻：
  /sra/virus/<tax_id>              病毒（种/属/科）检出明细
  /sra/taxon/<side>/<level>/<name> 植物或昆虫分类单元明细（family / genus）
  /sra/taxon/<side>/species?name=  植物或昆虫物种明细
  /sra/run/<acc>                   单个 Run 的病毒清单

LOGAN 下载（logan-pub S3 直连，口径对齐 MMPV-RNA logan_download.py）：
  /sra/logan/<acc>                 302 → contigs（缺失回退 reads）
  /sra/logan/<acc>?kind=contigs    只取 {acc}.contigs.fa.zst
  /sra/logan/<acc>?kind=reads      只取 {acc}.fa.zst
"""

import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from flask import Flask, request, jsonify, render_template_string, abort, redirect

import sys as _sys
_sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "sra_surveillance.db")
DB_DETAIL = os.path.join(BASE, "sra_detail.db")


# ── 明细页 payload 缓存：SQLite 查询 + json.dumps 对大页要 2.5s+，数据月更，
#    按 DB mtime 版本化落盘（首访生成，之后 TTFB 降到毫秒级）────────────────
_PAYLOAD_MEM = {}                      # key -> (version, text)；只存 ≤2MB 条目
_PAYLOAD_LOCK = threading.Lock()
_PAYLOAD_DIR = os.path.join(BASE, "_cache", "payload")
_PAYLOAD_VERSION = {"v": None}


def _data_version():
    """缓存版本 = 两个 DB 的最新 mtime；版本变化时清内存缓存并删除旧版本目录"""
    try:
        v = str(int(max(os.path.getmtime(DB), os.path.getmtime(DB_DETAIL))))
    except OSError:
        v = "dev"   # 本地无库时（如开发机）退化为固定版本，仍可用内存缓存
    if _PAYLOAD_VERSION["v"] == v:
        return v
    with _PAYLOAD_LOCK:
        if _PAYLOAD_VERSION["v"] == v:   # 双检锁：并发首请求只清一次
            return v
        _PAYLOAD_MEM.clear()
        try:
            os.makedirs(_PAYLOAD_DIR, exist_ok=True)
            for d in os.listdir(_PAYLOAD_DIR):
                if d != v:
                    shutil.rmtree(os.path.join(_PAYLOAD_DIR, d), ignore_errors=True)
        except OSError:
            pass
        _PAYLOAD_VERSION["v"] = v
    return v


def _payload_path(key, v):
    # taxon 名可能带空格/特殊字符，文件名统一用 md5
    return os.path.join(_PAYLOAD_DIR, v,
                        hashlib.md5(key.encode("utf-8")).hexdigest() + ".json")


def _payload_get(key):
    """命中返回缓存文本（第一行=stat JSON，其余=payload 文本），未命中返回 None"""
    v = _data_version()
    with _PAYLOAD_LOCK:
        hit = _PAYLOAD_MEM.get(key)
    if hit and hit[0] == v:
        return hit[1]
    path = _payload_path(key, v)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    with _PAYLOAD_LOCK:
        _PAYLOAD_MEM[key] = (v, text)
    return text


def _payload_set(key, text):
    v = _data_version()
    if len(text) <= 2_000_000:          # 内存 L1 只留小条目，大页走磁盘（页缓存足够快）
        with _PAYLOAD_LOCK:
            _PAYLOAD_MEM[key] = (v, text)
    d = os.path.join(_PAYLOAD_DIR, v)
    path = _payload_path(key, v)
    try:
        os.makedirs(d, exist_ok=True)
        tmp = path + ".tmp." + str(os.getpid()) + "." + str(threading.get_ident())
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)   # 原子替换，多线程同 key 并发生成无害
    except OSError:
        pass  # 缓存盘不可写时降级为无缓存，页面功能不受影响
    return None


# ── 共享病毒名索引（ICTV 现用名 / NCBI 曾用名 / 缩写），别名检索用 ──
def _load_virus_names():
    try:
        import importlib.util as _ilu
        from pathlib import Path as _P
        here = _P(__file__).resolve().parent
        for _cand in (here / "virus_names.py",
                      here.parent.parent.parent / "virus_names.py",
                      _P("/opt/plant_virus_db/plant_virus_db_pipeline/virus_names.py")):
            if _cand.exists():
                _spec = _ilu.spec_from_file_location("pv_virus_names", _cand)
                _mod = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(_mod)
                return _mod
    except Exception as _e:  # pragma: no cover
        print("virus name index unavailable:", _e)
    return None


_VN_MOD = _load_virus_names()
_VN = getattr(_VN_MOD, "names", None) if _VN_MOD is not None else None
if _VN is not None:
    _VN.load()


def _alias_needles(q):
    """q → SQL LIKE 词干列表：原始词 + 该物种的全部已知拼写（ICTV 现用名、
    NCBI/俗名、缩写、株系拼写）。库内存的是哪个名字、用户输的是哪个名字，
    两个方向都能命中（如 Tobamovirus fructirugosum ↔ Tomato brown rugose
    fruit virus ↔ ToBRFV）。"""
    if not q:
        return []
    out, seen = [q], {q.casefold()}

    def _add(v):
        v = (v or "").strip()
        if v and v.casefold() not in seen and len(seen) < 24:
            seen.add(v.casefold())
            out.append(v)

    if _VN is not None and _VN.ready:
        try:
            ids, variants = _VN.resolve(q)
            for v in (variants or []):
                _add(v)
            for i in (ids or [])[:12]:
                if 0 <= i < len(_VN.canon):
                    _add(_VN.canon[i])
                    for a in _VN.aliases_for(_VN.canon[i], limit=6):
                        _add(a)
        except Exception:
            pass
    return out


def _alias_note_html(q):
    """q 经别名命中现用名时的提示行；无别名命中或索引不可用时返回空串。"""
    if not q or _VN is None or not _VN.ready:
        return ""
    try:
        ids, _ = _VN.resolve(q)
        extra = [_VN.canon[i] for i in ids if 0 <= i < len(_VN.canon)]
        extra = [c for c in extra if c.casefold() != q.casefold()]
        if not extra:
            return ""
        return ('<div class="note">别名检索：「%s」的同义名称：<b>%s</b>，'
                'ICTV 现用名与 NCBI/俗名均可检索。</div>' % (esc(q), " / ".join(esc(c) for c in extra[:3])))
    except Exception:
        return ""

STD_SPOTS = 10
STR_SPOTS = 100

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean_q(raw):
    """Drop a bare email from ?q=.  Chrome password restore can put the saved
    account address here, and the page would otherwise echo it back into the
    search box forever (including in shared links)."""
    q = (raw or "").strip()
    return "" if _EMAIL_RE.match(q) else q

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False
pvdb_sso.install_identity(app)

PREFIX = "/sra"


class StripPrefix:
    def __init__(self, wsgi_app, prefix=PREFIX):
        self.wsgi_app = wsgi_app
        self.prefix = prefix

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        if path == self.prefix or path.startswith(self.prefix + "/"):
            environ["PATH_INFO"] = path[len(self.prefix):] or "/"
            environ["SCRIPT_NAME"] = self.prefix
        return self.wsgi_app(environ, start_response)


app.wsgi_app = StripPrefix(app.wsgi_app)


def db(path=None):
    conn = sqlite3.connect(path or DB, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def rows(sql, args=(), path=None):
    conn = db(path)
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def one(sql, args=(), path=None):
    r = rows(sql, args, path)
    return r[0] if r else {}


def drows(sql, args=()):
    return rows(sql, args, DB_DETAIL)


def done(sql, args=()):
    r = drows(sql, args)
    return r[0] if r else {}


def meta():
    conn = db()
    try:
        return {r["k"]: r["v"] for r in conn.execute("SELECT * FROM meta")}
    finally:
        conn.close()


def page_size(default=50, cap=500):
    try:
        n = int(request.args.get("n", default))
    except (TypeError, ValueError):
        n = default
    return max(1, min(n, cap))


def offset():
    try:
        return max(0, int(request.args.get("o", 0)))
    except (TypeError, ValueError):
        return 0


def fmt(n):
    try:
        return "{:,}".format(int(n))
    except (TypeError, ValueError):
        return str(n) if n is not None else ""


def esc(s):
    return (str(s if s is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


LAYOUT = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>{{ title }} · SRA 植物病毒监测</title>
<meta name="description" content="SRA plant virus surveillance: explore plant and insect RNA-seq Run detections across virus and host taxonomy, with detection thresholds, host trees and Run-level details.">
<link rel="canonical" href="https://39.106.101.94/sra/">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<script src="/lib/echarts.min.js"></script>
<script src="/sra/static/sra_table.js?v=20261211c"></script>
<script src="/sra/static/sra_charts.js"></script>
<style>
html:not([data-pvdb-mode="dev"]) a[href="/sra/onekp"]{display:none!important}

:root{--ink:#1a2b3c;--mut:#5d6b7a;--line:#e3ebf2;--blue:#1f6fa9;--bg:#f6f9fb;
      --green:#1f8a5f;--amber:#b8860b;--red:#b0413e;--violet:#6b4f9e}
*{box-sizing:border-box}
body{margin:0;font:14px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans SC",sans-serif;
     color:var(--ink);background:var(--bg)}
a{color:var(--blue);text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:none;margin:0 auto;padding:0 24px 40px}
header.top{background:linear-gradient(135deg,#12324a,#1f6fa9);color:#fff;padding:22px 0 18px;margin-bottom:22px}
header.top .wrap{padding-bottom:0}
header.top h1{margin:0;font-size:22px;font-weight:650;letter-spacing:.3px}
header.top p{margin:6px 0 0;font-size:13px;color:rgba(255,255,255,.82)}
nav.tabs{display:flex;gap:6px;flex-wrap:wrap;margin-top:16px}
nav.tabs a{color:rgba(255,255,255,.78);padding:6px 13px;border-radius:6px;font-size:13px;
           background:rgba(255,255,255,.1);text-decoration:none;transition:.15s}
nav.tabs a:hover{background:rgba(255,255,255,.2);color:#fff}
nav.tabs a.on{background:#fff;color:#12324a;font-weight:600}
nav.tabs a.has-pop:hover{text-decoration:none}
.nav-pop{display:none;position:fixed;z-index:500;width:min(720px,calc(100vw - 32px));
  max-height:72vh;overflow:auto;background:#fff;color:var(--ink);border:1px solid var(--line);
  border-radius:12px;box-shadow:0 18px 44px rgba(8,40,70,.28);padding:14px 16px 12px;
  font-size:12.5px;line-height:1.6;text-align:left;text-decoration:none;cursor:default}
nav.tabs a.pop-open .nav-pop{display:block}
.nav-pop .pop-title{font-size:14.5px;font-weight:650;color:#12324a;margin-bottom:10px;
  display:flex;align-items:center;gap:8px}
.nav-pop .pop-n{background:#eef5fa;color:var(--blue);font-size:11px;padding:2px 8px;
  border-radius:10px;font-weight:600}
.nav-pop .pop-grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.nav-pop .pop-k{font-size:12px;color:var(--mut);margin-bottom:6px}
.nav-pop .pop-t{table-layout:fixed;width:100%;font-size:12px}
.nav-pop .pop-t th,.nav-pop .pop-t td{white-space:normal;padding:5px 6px;font-size:12px}
.nav-pop .pop-note{margin-top:10px;padding:8px 11px;background:#f8fbfd;border-left:3px solid var(--blue);
  border-radius:0 6px 6px 0;font-size:11.5px;color:#42586a}
@media(max-width:760px){.nav-pop .pop-grid{grid-template-columns:1fr}}
.grid{display:grid;gap:14px;min-width:0}
.grid>*{min-width:0}
.g2{grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}
.g3{grid-template-columns:repeat(auto-fit,minmax(230px,1fr))}
.g4{grid-template-columns:repeat(auto-fit,minmax(180px,1fr))}
.card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:16px 18px;
      box-shadow:0 1px 4px rgba(20,50,74,.04);min-width:0}
.card h2{margin:0 0 12px;font-size:15px;font-weight:650;color:#12324a;
         display:flex;align-items:center;gap:8px}
.card h2 .n{background:#eef5fa;color:var(--blue);font-size:11px;padding:2px 8px;
            border-radius:10px;font-weight:600}
.page-split{display:grid;grid-template-columns:300px minmax(0,1fr);gap:16px;align-items:start}
.page-main{min-width:0}
.side-pane{position:sticky;top:56px;max-height:calc(100vh - 72px)}
.tree-card{padding:14px 14px 12px}
.tree-card h2{margin-bottom:9px}
.tree-q{width:100%;margin-bottom:8px;padding:6px 9px;border:1px solid #cfdde8;border-radius:7px;
  font:inherit;font-size:12.5px;background:#fff;color:var(--ink)}
.ttree{max-height:calc(100vh - 230px);overflow:auto;font-size:12.5px;line-height:1.5;
  scrollbar-width:thin;scrollbar-color:#c9d6e2 transparent}
.ttree::-webkit-scrollbar{width:7px}
.ttree::-webkit-scrollbar-thumb{background:#c9d6e2;border-radius:4px}
.trow{display:flex;align-items:center;gap:6px;padding:4px 7px;border-radius:6px;
  color:var(--ink);text-decoration:none;white-space:nowrap}
.trow:hover{background:#eef5fa;text-decoration:none}
.trow.sel{background:#e3f0fa;color:#12324a;font-weight:600}
.trow .tn{min-width:0;overflow:hidden;text-overflow:ellipsis}
.trow .tc{margin-left:auto;padding-left:6px;color:var(--mut);font-size:10.5px;
  font-variant-numeric:tabular-nums;flex:0 0 auto}
.trow .tbadge{flex:0 0 auto;font-size:9.5px;line-height:1.6;color:var(--blue);
  background:#eef5fa;border-radius:4px;padding:0 4px}
.trow .tctx{color:var(--mut);font-size:10.5px;min-width:0;overflow:hidden;
  text-overflow:ellipsis}
.tsearch-hint,.tempty{font-size:11.5px;color:var(--mut);padding:4px 7px;line-height:1.6}
.trow.lv2{padding-left:19px}
.trow.lv3{padding-left:33px}
.tkids{border-left:1px dotted #d3e2ee;margin-left:9px;padding-left:3px}
.tree-note{font-size:11px;color:var(--mut);margin-top:7px;line-height:1.55}
@media(max-width:1100px){
  .page-split{grid-template-columns:1fr}
  .side-pane{position:static;max-height:none}
  .ttree{max-height:340px}
}
.stat{background:#fff;border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.stat .k{font-size:11.5px;color:var(--mut);letter-spacing:.4px;text-transform:uppercase}
.stat .v{font-size:23px;font-weight:680;color:#12324a;margin-top:4px;font-variant-numeric:tabular-nums}
.stat .s{font-size:11.5px;color:var(--mut);margin-top:2px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:7px 9px;text-align:left;border-bottom:1px solid #eef3f7;white-space:nowrap}
th{background:#f8fbfd;font-weight:600;color:#3d5163;font-size:11.5px;
   text-transform:uppercase;letter-spacing:.3px;position:sticky;top:0;z-index:1}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
tr:hover td{background:#fafcfe}
table.ov{table-layout:fixed}
table.ov th,table.ov td{white-space:normal;overflow-wrap:anywhere}
.scroll{max-height:620px;overflow:auto;border:1px solid var(--line);border-radius:8px}
.tag{display:inline-block;padding:1px 7px;border-radius:9px;font-size:11px;font-weight:600}
.tA{background:#e6f5ec;color:#1f8a5f}
.tB{background:#e8f1fb;color:#1f6fa9}
.tC{background:#fdf3e2;color:#a9761a}
.tD{background:#f0edf8;color:#6b4f9e}
.tE{background:#f2f4f6;color:#6b7c8c}
.bar{height:5px;border-radius:3px;background:#e8eef3;overflow:hidden;margin-top:5px}
.bar>i{display:block;height:100%;background:linear-gradient(90deg,#4a9fd4,#1f6fa9)}
form.f{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
input[type=text],input[type=search],select{padding:7px 11px;border:1px solid #cfdde8;
  border-radius:7px;font:inherit;font-size:13px;background:#fff;color:var(--ink)}
input[type=search]{min-width:240px}
button{padding:7px 15px;border:0;border-radius:7px;background:var(--blue);color:#fff;
  font:inherit;font-size:13px;font-weight:600;cursor:pointer}
button.gh{background:#eef5fa;color:var(--blue)}
button:hover{opacity:.9}
.note{background:#f8fbfd;border-left:3px solid var(--blue);padding:10px 14px;
      border-radius:0 7px 7px 0;font-size:12.5px;color:#42586a;margin:12px 0}
.warn{background:#fdf8ee;border-left:3px solid var(--amber);padding:10px 14px;
      border-radius:0 7px 7px 0;font-size:12.5px;color:#7a5c14;margin:12px 0}
.pg{display:flex;gap:8px;align-items:center;margin-top:12px;font-size:12.5px;color:var(--mut)}
.pg a{padding:4px 10px;border:1px solid var(--line);border-radius:6px;background:#fff}
.mono{font-family:'SF Mono',Consolas,monospace;font-size:12px}
.ext{font-size:11px;color:var(--mut)}
a.dlico{display:inline-block;margin-left:3px;font-size:13px;line-height:1;
  color:var(--blue);text-decoration:none;vertical-align:-1px}
a.dlico:hover{color:#0f4f7d}
.loganbtn{display:inline-block;padding:5px 11px;margin:2px 6px 2px 0;border-radius:7px;
  background:#eef5fa;border:1px solid #d5e5f1;color:var(--blue);text-decoration:none;
  font-size:12.5px;font-weight:600;white-space:nowrap}
.loganbtn:hover{background:#e2eefa}
footer{margin-top:30px;padding:18px 0 0;border-top:1px solid var(--line);
       font-size:12px;color:var(--mut);text-align:center;line-height:1.9}
.dt-bar{display:flex;gap:6px;flex-wrap:nowrap;align-items:center;margin-bottom:12px}
.dt-bar input[type=search]{flex:1 1 190px;min-width:150px;max-width:340px}
.dt-bar select.dt-f{flex:0 1 134px;width:134px;min-width:108px}
.dt-bar select.dt-f[data-id="vname"],
.dt-bar select.dt-f[data-id="host_species"],
.dt-bar select.dt-f[data-id="host"]{flex-basis:170px;width:170px}
.dt-bar .gh{flex:0 0 auto;padding-left:10px;padding-right:10px}
.dt-bar .dt-count{font-size:12.5px;color:var(--mut);margin-left:auto;white-space:nowrap;flex:0 0 auto}
@media(max-width:1460px){.dt-bar{flex-wrap:wrap}.dt-bar .dt-count{margin-left:0}}
.dt-sort{cursor:pointer;user-select:none;white-space:nowrap}
.dt-sort:hover{background:#eef5fa;color:var(--blue)}
.dt-arrow{font-size:10px;color:var(--blue)}
.dt-pg{display:flex;gap:8px;align-items:center;margin-top:12px;font-size:12.5px;color:var(--mut)}
.dt-pg button{padding:4px 10px;font-size:12.5px}
.chart-grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:4px}
.chart-box{height:300px;border:1px solid var(--line);border-radius:8px;background:#fff}
.chart-chips{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:0 0 10px}
.chart-chip{display:inline-flex;align-items:center;gap:4px;background:#eef5fa;border:1px solid #d7e6f2;
  color:#12324a;border-radius:12px;padding:2px 8px;font-size:11.5px;line-height:1.5}
.chart-chip button{border:0;background:none;color:#5d6b7a;cursor:pointer;font-size:13px;
  line-height:1;padding:0 0 0 2px}
.chart-chip button:hover{color:var(--red)}
.chart-clear{border:1px solid #d7e6f2;background:#fff;color:var(--blue);border-radius:12px;
  padding:2px 9px;font:inherit;font-size:11.5px;cursor:pointer}
.chart-clear:hover{background:#eef5fa}
.chip-hint{font-size:11.5px;color:var(--mut)}
@media(max-width:900px){.chart-grid{grid-template-columns:1fr}}
@media(max-width:640px){
  .wrap{padding:0 12px 30px}
  header.top h1{font-size:18px}
  th,td{padding:6px 7px;font-size:12px}
  .dt-bar .dt-count{margin-left:0}
}
</style>
</head>
<body>
<header class="top"><div class="wrap">
  <h1>SRA 植物病毒监测</h1>
  <p>{{ subtitle }}</p>
  <nav class="tabs">
    {% for t in nav %}<a href="{{ t.href }}" class="{% if t.key == active %}on {% endif %}{% if t.key == 'candidates' %}has-pop{% endif %}">{{ t.label }}{% if t.key == 'candidates' %}{{ cand_pop|safe }}{% endif %}</a>{% endfor %}
  </nav>
</div></header>
<div class="wrap">
{% if side_tree %}
<div class="page-split">
  <aside class="side-pane">{{ side_tree|safe }}</aside>
  <div class="page-main">{{ body|safe }}</div>
</div>
{% else %}
{{ body|safe }}
{% endif %}
<footer>
  数据源 NCBI SRA STAT + 元数据 ·
  植物声明 Run {{ "{:,}".format(n_plant) }} · 昆虫声明 Run {{ "{:,}".format(n_insect) }} ·
  构建 {{ build_time }}<br>
  <span class="ext">标准档：种级 spots ≥ {{ thr_std }} · 严格档 ≥ {{ thr_str }} · 材料侧 ≥ {{ thr_mat }}</span>
</footer>
</div>
<script>
(function(){
  var q = document.getElementById('ttree-q');
  var box = document.getElementById('ttree');
  if (!q || !box) return;
  var orig = box.innerHTML;
  var kind = box.getAttribute('data-kind') || 'virus';
  var side = box.getAttribute('data-side') || '';
  var seq = 0, timer = null, ctrl = null;

  function escHtml(s){
    return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }
  function num(n){
    return String(n == null ? 0 : n).replace(/\\B(?=(\\d{3})+(?!\\d))/g, ',');
  }
  function hint(html){ box.innerHTML = '<div class="tsearch-hint">' + html + '</div>'; }
  var LEVEL = {family:'科', genus:'属', species:'种'};
  var ORD = {family:1, genus:2, species:3};
  function rowHtml(r){
    var lv = ORD[r.level] || 3;
    var ctx = [];
    if (r.family && r.level !== 'family') ctx.push(r.family);
    if (r.genus && r.level === 'species') ctx.push(r.genus);
    return '<a class="trow lv' + lv + '" href="' + escHtml(r.href) + '" title="' +
      escHtml(r.name) + '"><span class="tbadge">' + (LEVEL[r.level] || '种') + '</span>' +
      '<span class="tn">' + escHtml(r.name) + '</span>' +
      (ctx.length ? '<span class="tctx">' + escHtml(ctx.join(' · ')) + '</span>' : '') +
      '<span class="tc">' + num(r.n) + '</span></a>';
  }

  q.addEventListener('input', function(){
    var v = this.value.trim();
    if (timer) clearTimeout(timer);
    if (ctrl) { ctrl.abort(); ctrl = null; }
    if (!v) {
      seq++;
      box.innerHTML = orig;
      return;
    }
    var my = ++seq;
    /* 先做本地筛选，等接口回来再替换为跨层级结果 */
    Array.prototype.forEach.call(box.querySelectorAll('.trow'), function(a){
      a.style.display = a.textContent.toLowerCase().indexOf(v.toLowerCase()) >= 0 ? '' : 'none';
    });
    hint('搜索中…');
    timer = setTimeout(function(){
      ctrl = window.AbortController ? new AbortController() : null;
      var url = '/sra/api/taxon_search?kind=' + encodeURIComponent(kind) +
                '&side=' + encodeURIComponent(side) + '&q=' + encodeURIComponent(v);
      var opt = ctrl ? {signal: ctrl.signal} : {};
      fetch(url, opt).then(function(r){ return r.json(); }).then(function(d){
        if (my !== seq) return;
        var rs = d.results || [];
        if (!rs.length) {
          hint('无匹配分类单元：请尝试科名、属名或完整种名（如 Solanaceae / Nicotiana / Nicotiana tabacum）。');
          return;
        }
        box.innerHTML = '<div class="tsearch-hint">匹配 <b>' + rs.length +
          '</b> 个分类单元</div>' + rs.map(rowHtml).join('');
      }).catch(function(){
        if (my !== seq) return;
        hint('搜索失败，请刷新后重试。');
      });
    }, 220);
  });
})();
</script>
<script>
(function(){
  var a = document.querySelector('nav.tabs a.has-pop');
  if (!a) return;
  var p = a.querySelector('.nav-pop');
  if (!p) return;
  var timer = null;
  function place(){
    if (!a.classList.contains('pop-open')) return;
    var r = a.getBoundingClientRect(), w = p.offsetWidth, h = p.offsetHeight;
    var vw = window.innerWidth, vh = window.innerHeight;
    var left = Math.min(Math.max(8, r.left), Math.max(8, vw - w - 8));
    var top = r.bottom + 8;
    if (top + h > vh - 8) top = Math.max(8, r.top - h - 8);
    p.style.left = left + 'px';
    p.style.top = top + 'px';
  }
  function show(){
    clearTimeout(timer);
    a.classList.add('pop-open');
    place();
  }
  function hide(){
    clearTimeout(timer);
    timer = setTimeout(function(){ a.classList.remove('pop-open'); }, 160);
  }
  a.addEventListener('mouseenter', show);
  a.addEventListener('mouseleave', hide);
  a.addEventListener('focusin', show);
  a.addEventListener('focusout', hide);
  p.addEventListener('mouseenter', function(){ clearTimeout(timer); });
  p.addEventListener('mouseleave', hide);
  p.addEventListener('click', function(e){ e.preventDefault(); e.stopPropagation(); });
  window.addEventListener('resize', place);
  window.addEventListener('scroll', place, {passive: true});
})();
</script>
<script src="/lib/site-nav.js?v=14"></script>
</body>
</html>"""

NAV = [
    {"key": "overview",   "href": "/sra/",            "label": "概览"},
    {"key": "virus",      "href": "/sra/virus",       "label": "病毒 → 宿主域"},
    {"key": "plant",      "href": "/sra/plant",       "label": "植物 → 病毒"},
    {"key": "insect",     "href": "/sra/insect",      "label": "昆虫 → 病毒"},
    {"key": "triple",     "href": "/sra/triple",      "label": "三方共现"},
    {"key": "candidates", "href": "/sra/candidates",  "label": "潜在样本"},
    {"key": "onekp",      "href": "/sra/onekp",       "label": "1KP 病毒组"},
]

TIER_DESC = {
    "A": ("科/属级强信号，无标准种级命中", "spots ≥ 100 的科/属级直接命中"),
    "B": ("多种弱种级信号互证", "≥3 个弱种级命中且合计 ≥10 spots"),
    "C": ("两种弱种级信号互证", "≥2 个弱种级命中且合计 ≥5 spots"),
    "D": ("科/属级中等信号", "spots 10–99 的科/属级命中"),
    "E": ("弱信号", "仅少量弱种级 spots"),
}


_TIER_POP_CACHE = {}


def _tier_pop_html(thr):
    """「潜在样本」页签的悬浮预览：A–E 分级统计 + 口径说明。"""
    try:
        stamp = os.path.getmtime(DB)
    except OSError:
        stamp = 0
    hit = _TIER_POP_CACHE.get("html")
    if hit and _TIER_POP_CACHE.get("stamp") == stamp and _TIER_POP_CACHE.get("thr") == thr:
        return hit
    try:
        cp = rows("SELECT tier, count(*) AS n FROM candidate_plant GROUP BY 1 ORDER BY 1")
        ci = rows("SELECT tier, count(*) AS n FROM candidate_insect GROUP BY 1 ORDER BY 1")
    except Exception:
        return ""

    def body(rs):
        out = []
        for r in rs:
            d = TIER_DESC.get(r["tier"])
            if not d:
                continue
            out.append('<tr><td><span class="tag t%s">%s</span></td><td>%s</td>'
                       '<td class="num">%s</td></tr>' % (
                           esc(r["tier"]), esc(r["tier"]), esc(d[0]), fmt(r["n"])))
        return "".join(out)

    def table(label, rs):
        return (
            f'<div class="pop-col"><div class="pop-k">{label}</div>'
            '<table class="pop-t"><colgroup><col style="width:16%">'
            '<col style="width:54%"><col style="width:30%"></colgroup>'
            '<thead><tr><th>等级</th><th>含义</th><th class="num">样本数</th></tr></thead>'
            f'<tbody>{body(rs)}</tbody></table></div>')

    html = (
        '<div class="nav-pop" role="tooltip"><div class="pop-title">潜在样本候选'
        ' <span class="pop-n">A–E 分级</span></div><div class="pop-grid">'
        + table("植物样本", cp) + table("昆虫样本", ci)
        + '</div><div class="pop-note">潜在样本 = 有病毒信号但未达到标准种级证据的 Run。'
          'A 级为科/属级信号强（spots ≥ ' + esc(thr) + '），'
          'B–C 级为多个弱种级信号互相支持，D 级为科/属级中等信号。'
          '分级仅用于排序优先级，不代表确诊。</div></div>')
    _TIER_POP_CACHE.update(stamp=stamp, thr=thr, html=html)
    return html


def _trow(href, name, count, level, selected=False):
    cls = "trow lv%d%s" % (level, " sel" if selected else "")
    return ('<a class="%s" href="%s" title="%s"><span class="tn">%s</span>'
            '<span class="tc">%s</span></a>' % (
                cls, href, esc(name), esc(name), fmt(count)))


_TSEARCH_CACHE = {}
_TSEARCH_LOCK = threading.Lock()
_TSEARCH_TTL = 600
_LIKE_ESC = str.maketrans({"\\": "\\\\", "%": "\\%", "_": "\\_"})


def _taxon_search(kind, side, raw_q, limit=40):
    """分类树搜索：跨科 / 属 / 种层级匹配名称，返回可直跳详情的条目。

    树默认只渲染「科」一层，前端本地过滤找不到种名，所以这里由服务端查库。
    结果按 科 → 属 → 种 分组、组内按 Run 数降序，并做 10 分钟进程内缓存。
    """
    q = _clean_q(raw_q)
    if not q or len(q) > 80:
        return []
    key = (kind, side, q.casefold())
    now = time.time()
    with _TSEARCH_LOCK:
        hit = _TSEARCH_CACHE.get(key)
        if hit and now - hit[0] < _TSEARCH_TTL:
            return hit[1]

    like = "%" + q.translate(_LIKE_ESC) + "%"
    out = []
    if kind == "virus":
        # 与病毒列表页一致：现用名 / NCBI 曾用名 / 缩写都能命中
        needles = _alias_needles(q)[:24] or [q]
        conds, args = [], []
        for t in needles:
            conds.append("name LIKE ? ESCAPE '\\'")
            args.append("%" + t.translate(_LIKE_ESC) + "%")
        data = rows("SELECT tax_id, name, rank, family, genus, "
                    "coalesce(plant_runs,0) + coalesce(insect_runs,0) AS n "
                    "FROM virus_host_stats WHERE (" + " OR ".join(conds) + ") "
                    "ORDER BY n DESC LIMIT ?", args + [limit])
        for r in data:
            if r["rank"] not in ("family", "genus", "species"):
                continue
            out.append({"level": r["rank"], "name": r["name"],
                        "family": r["family"] or "", "genus": r["genus"] or "",
                        "n": int(r["n"] or 0),
                        "href": "/sra/virus/%s" % r["tax_id"]})
    else:
        is_plant = side == "plant"
        fs = "plant_family_summary" if is_plant else "insect_family_summary"
        gs = "plant_genus_summary" if is_plant else "insect_genus_summary"
        fcol = "plant_family" if is_plant else "insect_family"
        gcol = "plant_genus" if is_plant else "insect_genus"
        for r in rows("SELECT %s AS name, n_runs AS n FROM %s "
                      "WHERE %s LIKE ? ESCAPE '\\' "
                      "ORDER BY n_runs DESC LIMIT 10" % (fcol, fs, fcol), (like,)):
            out.append({"level": "family", "name": r["name"], "family": r["name"],
                        "genus": "", "n": int(r["n"] or 0),
                        "href": "/sra/taxon/%s/family/%s" % (side, _q(r["name"]))})
        for r in rows("SELECT %s AS name, %s AS family, n_runs AS n FROM %s "
                      "WHERE %s LIKE ? ESCAPE '\\' "
                      "ORDER BY n_runs DESC LIMIT 12" % (gcol, fcol, gs, gcol), (like,)):
            out.append({"level": "genus", "name": r["name"], "family": r["family"],
                        "genus": r["name"], "n": int(r["n"] or 0),
                        "href": "/sra/taxon/%s/genus/%s" % (side, _q(r["name"]))})
        for r in drows("SELECT host AS name, host_family AS family, "
                       "host_genus AS genus, count(*) AS n FROM run_meta "
                       "WHERE side=? AND host LIKE ? ESCAPE '\\' "
                       "GROUP BY host, host_family, host_genus "
                       "ORDER BY n DESC LIMIT ?", (side, like, limit)):
            out.append({"level": "species", "name": r["name"],
                        "family": r["family"] or "", "genus": r["genus"] or "",
                        "n": int(r["n"] or 0),
                        "href": "/sra/taxon/%s/species?name=%s" % (side, _q(r["name"]))})

    order = {"family": 0, "genus": 1, "species": 2}
    out.sort(key=lambda r: (order.get(r["level"], 9), -r["n"], r["name"]))
    out = out[:limit]
    with _TSEARCH_LOCK:
        if len(_TSEARCH_CACHE) > 256:
            _TSEARCH_CACHE.clear()
        _TSEARCH_CACHE[key] = (now, out)
    return out


def _tree_shell(title, nodes_html, note, kind="virus", side=""):
    return (
        '<div class="card tree-card"><h2>' + title +
        ' <span class="n">科 → 属 → 种</span></h2>'
        # readonly until focus: Chrome's password manager otherwise fills the
        # first text box with the saved account email.  This input used to have
        # no type attribute, which also hid it from the global guard.
        '<input class="tree-q" id="ttree-q" type="search" autocomplete="off" '
        'readonly onfocus="this.readOnly=false" onmousedown="this.readOnly=false" '
        'onkeydown="this.readOnly=false" ontouchstart="this.readOnly=false" '
        'placeholder="搜索科、属、种名称（例：Nicotiana tabacum）">'
        '<div class="ttree" id="ttree" data-kind="' + esc(kind) +
        '" data-side="' + esc(side) + '">' + nodes_html + '</div>'
        '<div class="tree-note">' + note + '</div></div>')


def _virus_tree(sel_family=None, sel_genus=None, sel_species=None):
    """病毒分类树：科 → 属 → 种，点击进入该 taxon 的检出明细。"""
    fams = rows("""SELECT tax_id, name,
                          coalesce(plant_runs,0) + coalesce(insect_runs,0) AS n
                   FROM virus_host_stats WHERE rank='family' ORDER BY n DESC""")
    out = []
    for f in fams:
        out.append(_trow("/sra/virus/%s" % f["tax_id"], f["name"], f["n"], 1,
                         f["name"] == sel_family))
        if f["name"] != sel_family:
            continue
        gens = rows("""SELECT tax_id, name,
                              coalesce(plant_runs,0) + coalesce(insect_runs,0) AS n
                       FROM virus_host_stats WHERE rank='genus' AND family=?
                       ORDER BY n DESC""", (f["name"],))
        out.append('<div class="tkids">')
        for g in gens:
            out.append(_trow("/sra/virus/%s" % g["tax_id"], g["name"], g["n"], 2,
                             g["name"] == sel_genus))
            if g["name"] != sel_genus:
                continue
            sps = rows("""SELECT tax_id, name,
                                 coalesce(plant_runs,0) + coalesce(insect_runs,0) AS n
                          FROM virus_host_stats WHERE rank='species' AND genus=?
                          ORDER BY n DESC""", (g["name"],))
            out.append('<div class="tkids">')
            out += [_trow("/sra/virus/%s" % s["tax_id"], s["name"], s["n"], 3,
                          s["name"] == sel_species) for s in sps]
            out.append('</div>')
        out.append('</div>')
    return _tree_shell("病毒分类树", "".join(out),
                       "点击科 / 属 / 种进入该分类单元的检出明细；"
                       "数字为该分类单元在植物与昆虫样本中的检出 Run 合计。")


def _host_tree(side, sel_family=None, sel_genus=None, sel_species=None):
    """宿主分类树：科 → 属 → 种，点击进入该分类单元的 Run × 病毒明细。"""
    is_plant = side == "plant"
    fs = "plant_family_summary" if is_plant else "insect_family_summary"
    gs = "plant_genus_summary" if is_plant else "insect_genus_summary"
    fcol = "plant_family" if is_plant else "insect_family"
    gcol = "plant_genus" if is_plant else "insect_genus"
    unit = "植物" if is_plant else "昆虫"

    fams = rows("SELECT %s AS name, n_runs FROM %s ORDER BY n_runs DESC" % (fcol, fs))
    out = []
    for f in fams:
        out.append(_trow("/sra/taxon/%s/family/%s" % (side, _q(f["name"])),
                         f["name"], f["n_runs"], 1, f["name"] == sel_family))
        if f["name"] != sel_family:
            continue
        gens = rows("SELECT %s AS name, n_runs FROM %s WHERE %s=? ORDER BY n_runs DESC"
                    % (gcol, gs, fcol), (f["name"],))
        out.append('<div class="tkids">')
        for g in gens:
            out.append(_trow("/sra/taxon/%s/genus/%s" % (side, _q(g["name"])),
                             g["name"], g["n_runs"], 2, g["name"] == sel_genus))
            if g["name"] != sel_genus:
                continue
            sps = drows("SELECT host AS name, count(*) AS n FROM run_meta "
                        "WHERE side=? AND host_genus=? GROUP BY host ORDER BY n DESC",
                        (side, g["name"]))
            out.append('<div class="tkids">')
            out += [_trow("/sra/taxon/%s/species?name=%s" % (side, _q(s["name"])),
                          s["name"], s["n"], 3, s["name"] == sel_species) for s in sps]
            out.append('</div>')
        out.append('</div>')
    return _tree_shell(unit + "分类树", "".join(out),
                       "点击科 / 属 / 种进入该分类单元的 Run × 病毒明细；数字为该分类单元的 Run 数。",
                       kind="host", side=side)


CROSS_HOST_NOTE = {
    "Retroviridae": "成员含大量内源性逆转录病毒，植物样本中的信号多为宿主基因组内源序列",
    "Flaviviridae": "成员多为节肢动物/脊椎动物病毒，植物样本信号需谨慎解读",
    "Orthototiviridae": "成员多为真菌/昆虫相关病毒，植物样本信号需谨慎解读",
    "Rhabdoviridae": "科内兼有植物、昆虫、脊椎动物病毒，需按种判断",
    "Phenuiviridae": "科内兼有植物、昆虫病毒，需按种判断",
    "Tombusviridae": "科内部分成员为真菌病毒",
    "Partitiviridae": "科内兼有植物、真菌病毒",
}


def render(title, subtitle, active, body, side_tree=""):
    m = meta()
    return render_template_string(
        LAYOUT, title=title, subtitle=subtitle, active=active, body=body,
        nav=NAV, n_plant=int(m.get("plant_runs", 0)),
        n_insect=int(m.get("insect_runs", 0)),
        build_time=m.get("build_time", "-"),
        thr_std=m.get("threshold_standard_spots", 10),
        thr_str=m.get("threshold_stringent_spots", 100),
        thr_mat=m.get("threshold_material_spots", 1000),
        cand_pop=_tier_pop_html(m.get("threshold_stringent_spots", 100)),
        side_tree=side_tree,
    )


def pager(base_qs, n, o, total):
    prev_o = max(0, o - n)
    nxt = o + n
    out = ['<div class="pg">']
    out.append("<span>第 %s–%s 条 / 共 %s</span>" % (
        fmt(o + 1), fmt(min(o + n, total)), fmt(total)))
    if o > 0:
        out.append('<a href="?%s&n=%d&o=%d">上一页</a>' % (base_qs, n, prev_o))
    if nxt < total:
        out.append('<a href="?%s&n=%d&o=%d">下一页</a>' % (base_qs, n, nxt))
    out.append("</div>")
    return "".join(out)


# --------------------------------------------------------------------------
# 概览
# --------------------------------------------------------------------------
@app.route("/")
def overview():
    m = meta()
    s1 = one("""SELECT count(*) AS n_species,
                       sum(plant_runs) AS plant_runs_sum,
                       sum(insect_runs) AS insect_runs_sum
                FROM virus_host_stats WHERE rank='species'""")
    top_plant = rows("""SELECT name, family, plant_runs FROM virus_host_stats
                        WHERE rank='species' ORDER BY plant_runs DESC LIMIT 10""")
    top_insect = rows("""SELECT name, family, insect_runs FROM virus_host_stats
                         WHERE rank='species' ORDER BY insect_runs DESC LIMIT 10""")
    tf = rows("""SELECT plant_family, n_runs, n_virus_species FROM plant_family_summary
                 ORDER BY n_runs DESC LIMIT 8""")
    ti = rows("""SELECT insect_family, insect_order, n_runs, n_virus_species
                 FROM insect_family_summary ORDER BY n_runs DESC LIMIT 8""")
    tr = one("""SELECT sum(CASE WHEN side='plant' THEN n_triple END) AS plant_triple,
                       sum(CASE WHEN side='insect' THEN n_triple END) AS insect_triple
                FROM triple_by_country""")

    def bars(rs, key):
        mx = max([r[key] or 0 for r in rs] or [1]) or 1
        out = []
        for r in rs:
            v = r[key] or 0
            out.append(
                '<tr><td>%s</td><td class="ext">%s</td><td class="num">%s</td></tr>'
                '<tr><td colspan="3" style="padding:0 9px 6px">'
                '<div class="bar"><i style="width:%.1f%%"></i></div></td></tr>' % (
                    esc(r.get("name") or r.get("plant_family") or r.get("insect_family")),
                    esc(r.get("family") or r.get("insect_order") or ""),
                    fmt(v), 100.0 * v / mx))
        return "".join(out)

    body = """
<div class="grid g4" style="margin-bottom:16px">
  <div class="stat"><div class="k">植物病毒物种</div>
    <div class="v">%s</div>
    <div class="s">%s 个科 · 有检出的 %s</div></div>
  <div class="stat"><div class="k">植物样本 Run</div>
    <div class="v">%s</div>
    <div class="s">含病毒信号 %s 条记录</div></div>
  <div class="stat"><div class="k">昆虫样本 Run</div>
    <div class="v">%s</div>
    <div class="s">含植物病毒 %s 条记录</div></div>
  <div class="stat"><div class="k">三方共现</div>
    <div class="v">%s</div>
    <div class="s">植物侧 %s · 昆虫侧 %s</div></div>
</div>

<div class="grid g2">
  <div class="card"><h2>植物样本中检出最多的病毒 <span class="n">Top 10</span></h2>
    <table class="ov"><colgroup><col style="width:56%%"><col style="width:28%%"><col style="width:16%%"></colgroup>
    <thead><tr><th>病毒</th><th>科</th><th class="num">Run</th></tr></thead>
    <tbody>%s</tbody></table></div>
  <div class="card"><h2>昆虫样本中检出最多的病毒 <span class="n">Top 10</span></h2>
    <table class="ov"><colgroup><col style="width:56%%"><col style="width:28%%"><col style="width:16%%"></colgroup>
    <thead><tr><th>病毒</th><th>科</th><th class="num">Run</th></tr></thead>
    <tbody>%s</tbody></table></div>
  <div class="card"><h2>植物科 → 病毒 <span class="n">Top 8</span></h2>
    <table class="ov"><colgroup><col style="width:52%%"><col style="width:24%%"><col style="width:24%%"></colgroup>
    <thead><tr><th>植物科</th><th class="num">Run</th><th class="num">病毒种</th></tr></thead>
    <tbody>%s</tbody></table></div>
  <div class="card"><h2>昆虫科 → 病毒 <span class="n">Top 8</span></h2>
    <table class="ov"><colgroup><col style="width:40%%"><col style="width:24%%"><col style="width:18%%"><col style="width:18%%"></colgroup>
    <thead><tr><th>昆虫科</th><th>目</th><th class="num">Run</th><th class="num">病毒种</th></tr></thead>
    <tbody>%s</tbody></table></div>
</div>
""" % (
        fmt(m.get("plant_virus_species")), fmt(m.get("plant_virus_families")),
        fmt(s1.get("n_species")), fmt(m.get("plant_runs")), fmt(s1.get("plant_runs_sum")),
        fmt(m.get("insect_runs")), fmt(s1.get("insect_runs_sum")),
        fmt((tr.get("plant_triple") or 0) + (tr.get("insect_triple") or 0)),
        fmt(tr.get("plant_triple")), fmt(tr.get("insect_triple")),
        bars(top_plant, "plant_runs"), bars(top_insect, "insect_runs"),
        "".join('<tr><td>%s</td><td class="num">%s</td><td class="num">%s</td></tr>' % (
            esc(r["plant_family"]), fmt(r["n_runs"]), fmt(r["n_virus_species"]))
            for r in tf),
        "".join('<tr><td>%s</td><td class="ext">%s</td><td class="num">%s</td>'
                '<td class="num">%s</td></tr>' % (
                    esc(r["insect_family"]), esc(r["insect_order"]),
                    fmt(r["n_runs"]), fmt(r["n_virus_species"]))
                for r in ti))

    return render("概览", "从 311 万植物 Run 与 84 万昆虫 Run 中提取的植物病毒监测视图",
                  "overview", body)


# --------------------------------------------------------------------------
# 病毒 → 宿主域
# --------------------------------------------------------------------------
@app.route("/virus")
def virus():
    rank = request.args.get("rank", "species")
    q = _clean_q(request.args.get("q"))
    fam = (request.args.get("family") or "").strip()
    if rank not in ("species", "genus", "family"):
        rank = "species"

    where = ["rank=?"]
    args = [rank]
    needles = _alias_needles(q)
    if needles:
        conds = []
        for t in needles:
            conds.append("(name LIKE ? OR genus LIKE ?)")
            args += ["%" + t + "%", "%" + t + "%"]
        where.append("(" + " OR ".join(conds) + ")")
    if fam:
        where.append("family=?")
        args.append(fam)
    w = " AND ".join(where)

    n, o = page_size(), offset()
    total = one("SELECT count(*) AS n FROM virus_host_stats WHERE " + w, args)["n"]
    data = rows("SELECT * FROM virus_host_stats WHERE " + w +
                " ORDER BY plant_runs DESC, insect_runs DESC LIMIT ? OFFSET ?",
                args + [n, o])
    fams = rows("SELECT DISTINCT family FROM virus_host_stats "
                "WHERE family IS NOT NULL ORDER BY 1")

    def vrow(r):
        tid = r["tax_id"]
        nm = '<a href="/sra/virus/%s">%s</a>' % (tid, esc(r["name"]))
        return ('<tr><td>' + nm + '</td>'
                '<td class="ext">' + esc(r["family"]) + '</td>'
                '<td class="ext">' + esc(r["genus"]) + '</td>'
                '<td class="num"><a href="/sra/virus/%s?side=plant">%s</a></td>'
                '<td class="num">%s</td>'
                '<td class="num"><a href="/sra/virus/%s?side=insect">%s</a></td>'
                '<td class="num">%s</td></tr>' % (
                    tid, fmt(r["plant_runs"]), fmt(r["plant_host_species"]),
                    tid, fmt(r["insect_runs"]), fmt(r["insect_host_species"])))

    trs = "".join(vrow(r) for r in data)

    fam_opts = "".join(
        '<option value="%s"%s>%s</option>' % (
            esc(f["family"]), " selected" if f["family"] == fam else "",
            esc(f["family"])) for f in fams)

    note = CROSS_HOST_NOTE.get(fam)
    warn = ('<div class="warn"><b>%s</b>：%s。</div>' % (esc(fam), esc(note))
            if note else "")

    qs = "rank=%s&q=%s&family=%s" % (rank, esc(q), esc(fam))
    body = """
<form class="f" method="get">
  <select name="rank">
    <option value="species"%s>物种</option>
    <option value="genus"%s>属</option>
    <option value="family"%s>科</option>
  </select>
  <select name="family"><option value="">全部病毒科</option>%s</select>
  <input type="search" name="q" value="%s" autocomplete="off" readonly onfocus="this.readOnly=false" onmousedown="this.readOnly=false" onkeydown="this.readOnly=false" ontouchstart="this.readOnly=false" placeholder="搜索病毒名 / 属名">
  <button type="submit">筛选</button>
  <a href="/sra/virus"><button type="button" class="gh">重置</button></a>
</form>
%s
<div class="scroll"><table>
<thead><tr><th>病毒</th><th>科</th><th>属</th>
  <th class="num">植物 Run</th><th class="num">植物宿主种</th>
  <th class="num">昆虫 Run</th><th class="num">昆虫宿主种</th></tr></thead>
<tbody>%s</tbody>
</table></div>
%s
<div class="note">「植物 Run」= 该病毒在声明宿主为植物的 Run 中被检出的数量（种级 spots ≥ %s）。
「昆虫 Run」同理，来自声明宿主为昆虫的 Run。两级都从原始检出直接聚合，不是下级求和。<br>
<b>注意</b>：检出数 ≠ 感染证据。植物病毒科名单中个别科（如 Retroviridae、Flaviviridae）的成员
大量为昆虫或脊椎动物病毒，在植物样本中的信号可能来自内源序列或环境背景；选择这些科时页面会给出提示。</div>
""" % (
        " selected" if rank == "species" else "",
        " selected" if rank == "genus" else "",
        " selected" if rank == "family" else "",
        fam_opts, esc(q), warn + _alias_note_html(q), trs, pager(qs, n, o, total),
        m_thr())

    return render("病毒 → 宿主域", "同一病毒在植物样本与昆虫样本中的检出对照", "virus", body,
                  side_tree=_virus_tree(sel_family=fam or None))


def m_thr():
    return meta().get("threshold_standard_spots", 10)


# --------------------------------------------------------------------------
# 植物 → 病毒
# --------------------------------------------------------------------------
def _taxon_page(side):
    """植物/昆虫 → 病毒的共用逻辑。side: 'plant' | 'insect'。"""
    is_plant = side == "plant"
    q = _clean_q(request.args.get("q"))
    fam = (request.args.get("family") or "").strip()
    vfam = (request.args.get("vfam") or "").strip()
    level = request.args.get("level", "genus")
    if level not in ("family", "genus"):
        level = "genus"

    fam_col = "plant_family" if is_plant else "insect_family"
    gen_col = "plant_genus" if is_plant else "insect_genus"
    ord_col = "insect_order"
    fs_tbl = "plant_family_summary" if is_plant else "insect_family_summary"
    gs_tbl = "plant_genus_summary" if is_plant else "insect_genus_summary"
    tv_tbl = "plant_taxon_virus" if is_plant else "insect_taxon_virus"
    label = ("植物" if is_plant else "昆虫") + ("科" if level == "family" else "属")
    unit = "植物" if is_plant else "昆虫"

    n, o = page_size(), offset()

    if level == "family":
        where, args = [], []
        if q:
            where.append(fam_col + " LIKE ?")
            args.append("%" + q + "%")
        if fam:
            where.append(fam_col + "=?")
            args.append(fam)
        w = (" WHERE " + " AND ".join(where)) if where else ""
        total = one("SELECT count(*) AS n FROM " + fs_tbl + w, args)["n"]
        data = rows("SELECT * FROM " + fs_tbl + w +
                    " ORDER BY n_runs DESC LIMIT ? OFFSET ?", args + [n, o])

        def frow(r):
            u = "/sra/taxon/%s/family/%s" % (side, _q(r[fam_col]))
            cells = ['<td><a href="%s">%s</a></td>' % (u, esc(r[fam_col]))]
            if not is_plant:
                cells.append('<td class="ext">%s</td>' % esc(r.get(ord_col)))
            cells += ['<td class="num"><a href="%s">%s</a></td>' % (u, fmt(r["n_runs"])),
                      '<td class="num">%s</td>' % fmt(r["n_virus_species"]),
                      '<td class="num">%s</td>' % fmt(r["n_virus_families"]),
                      '<td class="num">%s</td>' % fmt(
                          r["n_plant_species"] if is_plant else r["n_insect_species"])]
            return "<tr>" + "".join(cells) + "</tr>"

        trs = "".join(frow(r) for r in data)
        if is_plant:
            head = ('<th>植物科</th><th class="num">Run</th><th class="num">病毒种</th>'
                    '<th class="num">病毒科</th><th class="num">植物种</th>')
            colspan = 5
        else:
            head = ('<th>昆虫科</th><th>目</th><th class="num">Run</th>'
                    '<th class="num">病毒种</th><th class="num">病毒科</th>'
                    '<th class="num">昆虫种</th>')
            colspan = 6
    else:
        where, args = [], []
        if q:
            where.append("(%s LIKE ? OR %s LIKE ?)" % (fam_col, gen_col))
            args += ["%" + q + "%", "%" + q + "%"]
        if fam:
            where.append(fam_col + "=?")
            args.append(fam)
        if vfam:
            where.append("virus_family=?")
            args.append(vfam)
        w = (" WHERE " + " AND ".join(where)) if where else ""

        if vfam:
            total = one("SELECT count(*) AS n FROM " + tv_tbl + w, args)["n"]
            data = rows("SELECT * FROM " + tv_tbl + w +
                        " ORDER BY n_runs DESC LIMIT ? OFFSET ?", args + [n, o])

            def grow(r):
                u = "/sra/taxon/%s/genus/%s" % (side, _q(r[gen_col]))
                uf = u + "?vfam=" + _q(r["virus_family"])
                cells = ['<td>%s</td>' % esc(r[fam_col]),
                         '<td><a href="%s">%s</a></td>' % (u, esc(r[gen_col]))]
                if not is_plant:
                    cells.append('<td class="ext">%s</td>' % esc(r.get(ord_col)))
                cells += ['<td><a href="%s">%s</a></td>' % (uf, esc(r["virus_family"])),
                          '<td class="ext">%s</td>' % esc(r["virus_genus"]),
                          '<td class="num"><a href="%s">%s</a></td>' % (uf, fmt(r["n_runs"])),
                          '<td class="num">%s</td>' % fmt(r["n_virus_species"])]
                if not is_plant:
                    cells.append('<td class="num">%s</td>' % fmt(r["n_insect_species"]))
                return "<tr>" + "".join(cells) + "</tr>"

            trs = "".join(grow(r) for r in data)
            if is_plant:
                head = ('<th>植物科</th><th>植物属</th><th>病毒科</th><th>病毒属</th>'
                        '<th class="num">Run</th><th class="num">病毒种</th>')
                colspan = 6
            else:
                head = ('<th>昆虫科</th><th>昆虫属</th><th>目</th><th>病毒科</th>'
                        '<th>病毒属</th><th class="num">Run</th>'
                        '<th class="num">病毒种</th><th class="num">昆虫种</th>')
                colspan = 8
        else:
            total = one("SELECT count(*) AS n FROM " + gs_tbl + w, args)["n"]
            data = rows("SELECT * FROM " + gs_tbl + w +
                        " ORDER BY n_runs DESC LIMIT ? OFFSET ?", args + [n, o])

            def grow2(r):
                u = "/sra/taxon/%s/genus/%s" % (side, _q(r[gen_col]))
                cells = ['<td>%s</td>' % esc(r[fam_col]),
                         '<td><a href="%s">%s</a></td>' % (u, esc(r[gen_col]))]
                if not is_plant:
                    cells.append('<td class="ext">%s</td>' % esc(r.get(ord_col)))
                cells += ['<td class="num"><a href="%s">%s</a></td>' % (u, fmt(r["n_runs"])),
                          '<td class="num">%s</td>' % fmt(r["n_virus_species"]),
                          '<td class="num">%s</td>' % fmt(r["n_virus_families"]),
                          '<td class="num">%s</td>' % fmt(
                              r["n_plant_species"] if is_plant else r["n_insect_species"])]
                return "<tr>" + "".join(cells) + "</tr>"

            trs = "".join(grow2(r) for r in data)
            if is_plant:
                head = ('<th>植物科</th><th>植物属</th><th class="num">Run</th>'
                        '<th class="num">病毒种</th><th class="num">病毒科</th>'
                        '<th class="num">植物种</th>')
                colspan = 6
            else:
                head = ('<th>昆虫科</th><th>昆虫属</th><th>目</th><th class="num">Run</th>'
                        '<th class="num">病毒种</th><th class="num">病毒科</th>'
                        '<th class="num">昆虫种</th>')
                colspan = 7

    fams = rows("SELECT DISTINCT %s FROM %s ORDER BY 1" % (fam_col, fs_tbl))
    vfams = rows("SELECT DISTINCT virus_family FROM %s ORDER BY 1" % tv_tbl)
    fam_opts = "".join('<option value="%s"%s>%s</option>' % (
        esc(f[fam_col]), " selected" if f[fam_col] == fam else "", esc(f[fam_col]))
        for f in fams)
    vfam_opts = "".join('<option value="%s"%s>%s</option>' % (
        esc(f["virus_family"]), " selected" if f["virus_family"] == vfam else "",
        esc(f["virus_family"])) for f in vfams)

    qs = "level=%s&q=%s&family=%s&vfam=%s" % (level, esc(q), esc(fam), esc(vfam))
    body = """
<form class="f" method="get">
  <select name="level">
    <option value="genus"%s>按%s属</option>
    <option value="family"%s>按%s科</option>
  </select>
  <select name="family"><option value="">全部%s科</option>%s</select>
  <select name="vfam"><option value="">全部病毒科</option>%s</select>
  <input type="search" name="q" value="%s" autocomplete="off" readonly onfocus="this.readOnly=false" onmousedown="this.readOnly=false" onkeydown="this.readOnly=false" ontouchstart="this.readOnly=false" placeholder="搜索%s科 / 属">
  <button type="submit">筛选</button>
  <a href="/sra/%s"><button type="button" class="gh">重置</button></a>
</form>
<div class="scroll"><table>
<thead><tr>%s</tr></thead>
<tbody>%s</tbody>
</table></div>
%s
<div class="note">按%s科/属汇总：该分类单元下所有声明宿主为%s的 Run 中检出的植物病毒。
选择病毒科后展开到「%s属 × 病毒科 × 病毒属」明细。分类归属来自 SRA 元数据与 NCBI 分类树，未标注的归入 (unknown)。</div>
""" % (
        " selected" if level == "genus" else "", unit,
        " selected" if level == "family" else "", unit,
        unit, fam_opts, vfam_opts, esc(q), unit, side,
        head, trs or '<tr><td colspan="%d" style="text-align:center;color:#8a97a4;padding:26px">无匹配记录</td></tr>' % colspan,
        pager(qs, n, o, total), unit, unit, unit)

    return render(unit + " → 病毒", "%s科/属分类单元上发现的植物病毒" % unit, side, body,
                  side_tree=_host_tree(side, sel_family=fam or None))


def _q(s):
    from urllib.parse import quote
    return quote(str(s if s is not None else ""), safe="")


@app.route("/plant")
def plant():
    return _taxon_page("plant")


@app.route("/insect")
def insect():
    return _taxon_page("insect")


def _overview_block(title, subtitle, specs, ov, note):
    """服务端聚合 → 两列 ECharts 概览卡（specs 指定横/竖柱状图）。

    specs: [{id, key, title, color, kind:'hbar'|'vbar', label, top, noSpots}]
    ov:    {key: [{name, n, spots}, ...]}
    """
    boxes = "".join('<div id="%s" class="chart-box"></div>' % esc(s["id"])
                    for s in specs)
    cfg = json.dumps({"data": ov, "specs": specs},
                     ensure_ascii=False).replace("</", "<\\/")
    return """
<div class="card"><h2>%s <span class="n">%s</span></h2>
<div class="chart-grid">%s</div>
<div class="note">%s</div>
</div>
<script>
(function(){
  var CFG = %s;
  if (!window.echarts) return;
  function fmt(n){ return (window.PVDB_table && PVDB_table.fmtNum) ? PVDB_table.fmtNum(n) : String(n == null ? '' : n); }
  function esc(s){ return (window.PVDB_table && PVDB_table.esc) ? PVDB_table.esc(s) : String(s == null ? '' : s); }
  function nm(r){ return (r.name == null || r.name === '') ? '未知' : String(r.name); }
  function hbar(s){
    var rows = (CFG.data[s.key] || []).slice(0, s.top || 15).reverse();
    if (!rows.length) return;
    var c = echarts.init(document.getElementById(s.id));
    c.setOption({
      title: { text: s.title, left: 'center', top: 4, textStyle: { fontSize: 12, color: '#3d5163' } },
      grid: { left: 150, right: 56, top: 30, bottom: 24 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: function (ps) {
          var r = rows[ps[0].dataIndex];
          var out = esc(nm(r)) + '<br>' + s.label + '：<b>' + fmt(r.n) + '</b>';
          if (!s.noSpots) out += '<br>spots 合计：' + fmt(r.spots);
          return out;
        } },
      xAxis: { type: 'value', axisLabel: { fontSize: 10 } },
      yAxis: { type: 'category',
        data: rows.map(function (r) { var v = nm(r); return v.length > 22 ? v.slice(0, 21) + '…' : v; }),
        axisLabel: { fontSize: 10.5 } },
      series: [{ type: 'bar', data: rows.map(function (r) { return r.n; }),
        itemStyle: { color: s.color, borderRadius: [0, 3, 3, 0] }, barMaxWidth: 15,
        label: { show: true, position: 'right', fontSize: 10, color: '#5d6b7a' } }]
    });
    window.addEventListener('resize', function () { c.resize(); });
  }
  function vbar(s){
    var rows = CFG.data[s.key] || [];
    if (!rows.length) return;
    var c = echarts.init(document.getElementById(s.id));
    c.setOption({
      title: { text: s.title, left: 'center', top: 4, textStyle: { fontSize: 12, color: '#3d5163' } },
      grid: { left: 56, right: 30, top: 32, bottom: 26 },
      tooltip: { trigger: 'axis',
        formatter: function (ps) {
          var r = rows[ps[0].dataIndex];
          return esc(nm(r)) + '<br>' + s.label + '：<b>' + fmt(r.n) + '</b><br>spots 合计：' + fmt(r.spots);
        } },
      xAxis: { type: 'category', data: rows.map(nm), axisLabel: { fontSize: 10 } },
      yAxis: { type: 'value', name: 'Run', nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
      series: [{ type: 'bar', data: rows.map(function (r) { return r.n; }),
        itemStyle: { color: s.color, borderRadius: [3, 3, 0, 0] }, barMaxWidth: 26,
        label: { show: true, position: 'top', fontSize: 10, color: '#5d6b7a' } }]
    });
    window.addEventListener('resize', function () { c.resize(); });
  }
  CFG.specs.forEach(function (s) { if (s.kind === 'vbar') vbar(s); else hbar(s); });
})();
</script>
""" % (title, subtitle, boxes, note, cfg)


# --------------------------------------------------------------------------
# 三方共现
# --------------------------------------------------------------------------
@app.route("/triple")
def triple():
    side = request.args.get("side", "plant")
    if side not in ("plant", "insect"):
        side = "plant"
    q = _clean_q(request.args.get("q"))

    summ = {r["metric"]: r["value"] for r in rows("SELECT * FROM triple_summary")}
    by_country = rows("SELECT * FROM triple_by_country WHERE side=? "
                      "ORDER BY n_triple DESC LIMIT 40", (side,))
    agg = rows("SELECT * FROM triple_by_%s ORDER BY n_triple DESC LIMIT 300" % side)

    where = ["side=?"]
    args = [side]
    if q:
        where.append("(host LIKE ? OR acc LIKE ? OR top_viruses LIKE ?)")
        args += ["%" + q + "%"] * 3
    w = " AND ".join(where)
    n, o = page_size(30), offset()
    total = one("SELECT count(*) AS n FROM triple_examples WHERE " + w, args)["n"]
    data = rows("SELECT * FROM triple_examples WHERE " + w +
                " ORDER BY pv_spots DESC LIMIT ? OFFSET ?", args + [n, o])

    # 概览图：按当前样本侧全量聚合（不受下方搜索/分页影响）
    ov_host = rows("""SELECT host AS name, count(*) AS n, sum(pv_spots) AS spots
                      FROM triple_examples WHERE side=?
                      GROUP BY host ORDER BY n DESC LIMIT 15""", (side,))
    ov_country = rows("""SELECT country AS name, count(*) AS n, sum(pv_spots) AS spots
                         FROM triple_examples WHERE side=?
                         GROUP BY country ORDER BY n DESC LIMIT 15""", (side,))
    ov_species = rows("""SELECT CASE
                           WHEN n_pv_species IS NULL OR n_pv_species <= 1 THEN '1'
                           WHEN n_pv_species = 2 THEN '2'
                           WHEN n_pv_species <= 5 THEN '3–5'
                           WHEN n_pv_species <= 10 THEN '6–10'
                           WHEN n_pv_species <= 20 THEN '11–20'
                           ELSE '>20' END AS name,
                         count(*) AS n, sum(pv_spots) AS spots
                         FROM triple_examples WHERE side=? GROUP BY 1""", (side,))
    _bins = {"1": 1, "2": 2, "3–5": 3, "6–10": 4, "11–20": 5, ">20": 6}
    ov_species.sort(key=lambda r: _bins.get(r["name"], 99))
    vcount = {}
    for r in rows("SELECT top_viruses FROM triple_examples WHERE side=?", (side,)):
        for nm in (r["top_viruses"] or "").split(";"):
            nm = nm.strip()
            if nm:
                vcount[nm] = vcount.get(nm, 0) + 1
    ov_virus = [{"name": k, "n": v, "spots": 0}
                for k, v in sorted(vcount.items(), key=lambda kv: -kv[1])[:15]]
    ov_n = sum(r["n"] for r in ov_species)
    side_label = "植物侧" if side == "plant" else "昆虫侧"
    overview_html = _overview_block(
        "共现概览图", "主要病毒 · 宿主 · 国家 · 病毒种数",
        [{"id": "tch-virus", "key": "virus", "title": "主要病毒 Top 15（共现 Run 出现次数）",
          "color": "#6b4f9e", "kind": "hbar", "label": "共现 Run", "noSpots": True},
         {"id": "tch-host", "key": "host", "title": "宿主 Top 15（Run 数）",
          "color": "#1f6fa9", "kind": "hbar", "label": "共现 Run"},
         {"id": "tch-country", "key": "country", "title": "国家 / 地区 Top 15（Run 数）",
          "color": "#1f8a5f", "kind": "hbar", "label": "共现 Run"},
         {"id": "tch-species", "key": "species", "title": "共现病毒种数分布",
          "color": "#d35400", "kind": "vbar", "label": "共现 Run"}],
        {"virus": ov_virus, "host": ov_host, "country": ov_country,
         "species": ov_species},
        "基于当前样本侧（%s）全部 %s 条共现记录聚合，不受下方搜索与分页影响；"
        "主要病毒按每条记录的主要病毒列表统计。" % (side_label, fmt(ov_n)))

    mx = max([r["n_triple"] for r in by_country] or [1]) or 1
    ctry = "".join(
        '<tr><td>%s</td><td class="num">%s</td></tr>'
        '<tr><td colspan="2" style="padding:0 9px 5px">'
        '<div class="bar"><i style="width:%.1f%%"></i></div></td></tr>' % (
            esc(r["country"] or "(未标注)"), fmt(r["n_triple"]),
            100.0 * r["n_triple"] / mx)
        for r in by_country)

    if side == "plant":
        agg_html = "".join(
            '<tr><td>%s</td><td>%s</td><td class="num">%s</td><td class="num">%s</td></tr>' % (
                esc(r["plant_family"]), esc(r["organism"]), fmt(r["n_triple"]),
                fmt(int(r["n_stringent"] or 0))) for r in agg)
        agg_head = "<th>植物科</th><th>植物种</th>"
    else:
        agg_html = "".join(
            '<tr><td>%s</td><td class="ext">%s</td><td>%s</td>'
            '<td class="num">%s</td><td class="num">%s</td></tr>' % (
                esc(r["insect_family"]), esc(r["insect_order"]),
                esc(r["insect_species"]), fmt(r["n_triple"]),
                fmt(int(r["n_stringent"] or 0))) for r in agg)
        agg_head = "<th>昆虫科</th><th>目</th><th>昆虫种</th>"

    trs = "".join(
        '<tr><td>%s</td><td>%s</td><td class="ext">%s</td>'
        '<td class="num">%s</td><td class="num">%s</td>'
        '<td class="num">%s</td><td class="num">%s</td>'
        '<td class="ext" style="white-space:normal;max-width:320px">%s</td></tr>' % (
            run_cell(r["acc"]), esc(r["host"]), esc(r["country"]),
            fmt(r["n_pv_species"]), fmt(r["n_pv_stringent"]),
            fmt(int(r["pv_spots"] or 0)), fmt(int(r["material_spots"] or 0)),
            esc((r["top_viruses"] or "")[:150])) for r in data)

    body = """
<div class="grid g4" style="margin-bottom:16px">
  <div class="stat"><div class="k">昆虫侧三方共现</div>
    <div class="v">%s</div>
    <div class="s">严格档 %s</div></div>
  <div class="stat"><div class="k">植物侧三方共现</div>
    <div class="v">%s</div>
    <div class="s">严格档 %s</div></div>
  <div class="stat"><div class="k">昆虫 Run 有植物病毒</div>
    <div class="v">%s</div>
    <div class="s">占全部昆虫 Run %s</div></div>
  <div class="stat"><div class="k">植物 Run 有植物病毒</div>
    <div class="v">%s</div>
    <div class="s">占全部植物 Run %s</div></div>
</div>

<div class="grid g2">
  <div class="card"><h2>按国家 <span class="n">Top 40</span></h2>
    <div class="scroll" style="max-height:480px"><table>
    <thead><tr><th>国家</th><th class="num">共现 Run</th></tr></thead>
    <tbody>%s</tbody></table></div></div>
  <div class="card"><h2>按%s分类单元 <span class="n">Top 300</span></h2>
    <div class="scroll" style="max-height:480px"><table>
    <thead><tr>%s<th class="num">共现 Run</th><th class="num">严格档</th></tr></thead>
    <tbody>%s</tbody></table></div></div>
</div>

<div class="card" style="margin-top:16px">
  <h2>共现明细 <span class="n">证据最强的 30 条/页</span></h2>
  <form class="f" method="get">
    <select name="side">
      <option value="plant"%s>植物侧</option>
      <option value="insect"%s>昆虫侧</option>
    </select>
    <input type="search" name="q" value="%s" autocomplete="off" readonly onfocus="this.readOnly=false" onmousedown="this.readOnly=false" onkeydown="this.readOnly=false" ontouchstart="this.readOnly=false" placeholder="搜索宿主 / Run / 病毒名">
    <button type="submit">筛选</button>
    <a href="/sra/triple?side=%s"><button type="button" class="gh">重置</button></a>
  </form>
  <div class="scroll"><table>
  <thead><tr><th>Run</th><th>宿主</th><th>国家</th>
    <th class="num">病毒种</th><th class="num">严格档</th>
    <th class="num">病毒 spots</th><th class="num">材料 spots</th><th>主要病毒</th></tr></thead>
  <tbody>%s</tbody>
  </table></div>
  %s
</div>

<div class="note">
<b>三方共现</b>指同一个 Run 里同时满足：① 检出植物病毒（种级 spots ≥ 10）；
② 存在材料侧证据（植物侧要求昆虫序列 spots ≥ 1,000，昆虫侧要求植物序列 spots ≥ 1,000）。
这表示样本中同时存在病毒序列与另一类宿主的序列，提示可能的跨宿主关联，但不等于传播关系已证实。
严格档要求病毒种级 spots ≥ 100。
</div>
""" % (
        fmt(summ.get("A3_triple_virus_standard_x_material_ge1000")),
        fmt(summ.get("A3_triple_stringent_subset")),
        fmt(summ.get("B3_triple_virus_standard_x_insect_ge1000")),
        fmt(summ.get("B3_triple_stringent_subset")),
        fmt(summ.get("A1_insect_runs_with_plant_virus_standard")),
        fmt(summ.get("A_insect_declared_runs")),
        fmt(summ.get("B1_plant_runs_with_plant_virus_standard")),
        fmt(summ.get("B_plant_declared_runs")),
        ctry, "植物" if side == "plant" else "昆虫", agg_head, agg_html,
        " selected" if side == "plant" else "",
        " selected" if side == "insect" else "",
        esc(q), side, trs, pager("side=%s&q=%s" % (side, esc(q)), n, o, total))

    # 概览卡插在统计卡之后、国家/分类单元表之前
    body = body.replace('<div class="grid g2">',
                        overview_html + '\n<div class="grid g2">', 1)

    return render("三方共现", "植物-昆虫-病毒 三方在同一 Run 中的共现证据", "triple", body,
                  side_tree=_virus_tree())


# --------------------------------------------------------------------------
# 潜在样本
# --------------------------------------------------------------------------
@app.route("/candidates")
def candidates():
    side = request.args.get("side", "plant")
    if side not in ("plant", "insect"):
        side = "plant"
    tbl = "candidate_plant" if side == "plant" else "candidate_insect"

    tier = (request.args.get("tier") or "").strip().upper()
    q = _clean_q(request.args.get("q"))
    fam = (request.args.get("family") or "").strip()

    where, args = ["tier IS NOT NULL"], []
    if tier:
        where.append("tier=?")
        args.append(tier)
    if q:
        where.append("(host LIKE ? OR acc LIKE ? OR fg_genera LIKE ? OR fg_families LIKE ?)")
        args += ["%" + q + "%"] * 4
    if fam:
        where.append("host_family=?")
        args.append(fam)
    w = " AND ".join(where)

    n, o = page_size(40), offset()
    total = one("SELECT count(*) AS n FROM " + tbl + " WHERE " + w, args)["n"]
    data = rows("SELECT * FROM " + tbl + " WHERE " + w +
                " ORDER BY CASE tier WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 "
                "WHEN 'D' THEN 4 ELSE 5 END, fg_spots DESC, weak_spots DESC "
                "LIMIT ? OFFSET ?", args + [n, o])
    fams = rows("SELECT host_family, count(*) AS n FROM " + tbl +
                " WHERE host_family IS NOT NULL GROUP BY 1 ORDER BY n DESC LIMIT 80")

    # 概览图：按当前样本侧全量聚合（不受下方筛选/分页影响）
    ov_tier = rows("""SELECT tier AS name, count(*) AS n, sum(fg_spots) AS spots
                      FROM %s WHERE tier IS NOT NULL GROUP BY tier ORDER BY tier""" % tbl)
    ov_country = rows("""SELECT country AS name, count(*) AS n, sum(fg_spots) AS spots
                         FROM %s GROUP BY country ORDER BY n DESC LIMIT 15""" % tbl)
    ov_host = rows("""SELECT host_family AS name, count(*) AS n, sum(fg_spots) AS spots
                      FROM %s WHERE host_family IS NOT NULL
                      GROUP BY host_family ORDER BY n DESC LIMIT 15""" % tbl)
    ov_spots = rows("""SELECT CASE
                         WHEN fg_spots IS NULL OR fg_spots < 100 THEN '<100'
                         WHEN fg_spots < 1000 THEN '100–1k'
                         WHEN fg_spots < 10000 THEN '1k–10k'
                         WHEN fg_spots < 100000 THEN '10k–100k'
                         ELSE '≥100k' END AS name,
                       count(*) AS n, sum(fg_spots) AS spots
                       FROM %s GROUP BY 1""" % tbl)
    _sbins = {"<100": 1, "100–1k": 2, "1k–10k": 3, "10k–100k": 4, "≥100k": 5}
    ov_spots.sort(key=lambda r: _sbins.get(r["name"], 99))
    ov = {"tier": ov_tier, "country": ov_country, "host": ov_host, "spots": ov_spots}
    specs = [
        {"id": "cch-tier", "key": "tier", "title": "候选等级分布（A–E）",
         "color": "#1f8a5f", "kind": "vbar", "label": "候选 Run"},
        {"id": "cch-country", "key": "country", "title": "国家 / 地区 Top 15（Run 数）",
         "color": "#1f6fa9", "kind": "hbar", "label": "候选 Run"},
        {"id": "cch-host", "key": "host", "title": "宿主科 Top 15（Run 数）",
         "color": "#6b4f9e", "kind": "hbar", "label": "候选 Run"},
        {"id": "cch-spots", "key": "spots", "title": "科/属 spots 分布（对数分桶）",
         "color": "#d35400", "kind": "vbar", "label": "候选 Run"},
    ]
    subtitle = "等级 · 国家 · 宿主科 · 科/属 spots 分布"
    if side == "plant":
        ov_year = rows("""SELECT theyear AS name, count(*) AS n, sum(fg_spots) AS spots
                          FROM candidate_plant WHERE theyear IS NOT NULL
                          GROUP BY theyear ORDER BY theyear""")
        ov["year"] = ov_year
        specs.insert(1, {"id": "cch-year", "key": "year", "title": "候选 Run 年度趋势",
                         "color": "#2d8fa8", "kind": "vbar", "label": "候选 Run"})
        subtitle = "等级 · 年度 · 国家 · 宿主科 · 科/属 spots 分布"
    ov_n = sum(r["n"] for r in ov_tier)
    side_label = "植物样本" if side == "plant" else "昆虫样本"
    overview_html = _overview_block(
        "样本概览图", subtitle, specs, ov,
        "基于当前样本侧（%s）全部 %s 条候选记录聚合，不随下方筛选变化；"
        "spots 为科/属级命中合计。" % (side_label, fmt(ov_n)))

    fam_opts = "".join('<option value="%s"%s>%s (%s)</option>' % (
        esc(f["host_family"]), " selected" if f["host_family"] == fam else "",
        esc(f["host_family"]), fmt(f["n"])) for f in fams)

    def tier_tag(t):
        return '<span class="tag t%s">%s</span>' % (t, t) if t else ""

    trs = "".join(
        '<tr><td>%s</td><td>%s</td><td class="ext">%s</td>'
        '<td class="ext">%s</td><td class="ext">%s</td>'
        '<td>%s</td><td class="num">%s</td><td class="num">%s</td>'
        '<td class="num">%s</td><td class="num">%s</td>'
        '<td class="ext" style="white-space:normal;max-width:260px">%s</td></tr>' % (
            run_cell(r["acc"]), esc(r["host"]), esc(r["host_family"]),
            esc(r["host_genus"]), esc(r["country"]), tier_tag(r["tier"]),
            fmt(int(r["fg_spots"] or 0)), fmt(int(r["fg_taxa"] or 0)),
            fmt(int(r["n_weak_species"] or 0)), fmt(int(r["weak_spots"] or 0)),
            esc((r["fg_families"] or "")[:90])) for r in data)

    qs = "side=%s&tier=%s&q=%s&family=%s" % (side, tier, esc(q), esc(fam))

    body = """
<form class="f" method="get">
  <select name="side">
    <option value="plant"%s>植物样本</option>
    <option value="insect"%s>昆虫样本</option>
  </select>
  <select name="tier"><option value="">全部等级</option>%s</select>
  <select name="family"><option value="">全部宿主科</option>%s</select>
  <input type="search" name="q" value="%s" autocomplete="off" readonly onfocus="this.readOnly=false" onmousedown="this.readOnly=false" onkeydown="this.readOnly=false" ontouchstart="this.readOnly=false" placeholder="搜索宿主 / Run / 病毒科属">
  <button type="submit">筛选</button>
  <a href="/sra/candidates?side=%s"><button type="button" class="gh">重置</button></a>
</form>

<div class="scroll"><table>
<thead><tr><th>Run</th><th>宿主</th><th>宿主科</th><th>宿主属</th><th>国家</th>
  <th>等级</th><th class="num">科/属 spots</th><th class="num">科/属 taxa</th>
  <th class="num">弱种数</th><th class="num">弱种 spots</th><th>命中的病毒科</th></tr></thead>
<tbody>%s</tbody>
</table></div>
%s
<div class="note">
潜在样本 = 检出植物病毒信号、但<b>没有</b>达到标准种级证据（spots ≥ 10）的 Run。
A 级：科/属级直接命中 spots ≥ 100（信号强但停在科/属水平，可能参考库覆盖不足）；
B/C 级：多个弱种级命中互相支持；D 级：科/属级中等信号；E 级：仅少量弱 spots。<br>
<b>与三方共现的区别</b>：共现板块要求同时有另一类宿主的材料证据，候选板块只要求病毒信号本身。
</div>
""" % (
        " selected" if side == "plant" else "",
        " selected" if side == "insect" else "",
        "".join('<option value="%s"%s>%s</option>' % (
            k, " selected" if k == tier else "", k) for k in sorted(TIER_DESC)),
        fam_opts, esc(q), side, trs, pager(qs, n, o, total))

    # 概览卡放在筛选表单与明细表之前
    body = overview_html + body

    return render("潜在样本", "有病毒信号但未达标准种级证据的样本，按可信度分级",
                  "candidates", body, side_tree=_host_tree(side, sel_family=fam or None))


# --------------------------------------------------------------------------
# 关联网络 / 桑基流向：与表格板块重复，已下线（旧链接 301 到概览）
# --------------------------------------------------------------------------
@app.route("/network")
def network_view():
    return redirect("/sra/", code=301)


@app.route("/sankey")
def sankey_view():
    return redirect("/sra/", code=301)


# --------------------------------------------------------------------------
# LOGAN 下载（logan-pub S3 直连）
#   口径对齐 MMPV-RNA public_metadata_pipeline/logan_download.py：
#   contigs = {acc}.contigs.fa.zst（预组装，省去本地组装）
#   reads   = {acc}.fa.zst（原始 reads，免去 .sra 解码）
#   默认 contigs 优先、404 回退 reads。302 到 S3，由浏览器直接下载到本机。
# --------------------------------------------------------------------------
LOGAN_S3 = "https://logan-pub.s3.amazonaws.com/c"
LOGAN_ACC_RE = re.compile(r"^(?:SRR|ERR|DRR)\d+$", re.I)
LOGAN_SUFFIX = {"contigs": ".contigs.fa.zst", "reads": ".fa.zst"}


def logan_url(acc, kind="contigs"):
    return "%s/%s/%s%s" % (LOGAN_S3, acc, acc, LOGAN_SUFFIX[kind])


def _logan_probe(url, timeout=6.0):
    """HEAD 探测 S3 对象：True=存在，False=确定 404，None=探测失败（超时/网络）。"""
    req = urllib.request.Request(url, method="HEAD",
                                 headers={"User-Agent": "pvdb-sra/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except urllib.error.HTTPError as e:
        return False if e.code == 404 else None
    except Exception:
        return None


def _logan_missing(acc, why):
    body = (
        '<div class="card"><h2>LOGAN 下载不可用</h2>'
        '<p style="font-size:13px">%s：<code class="mono">%s</code></p>'
        '<p style="font-size:13px">LOGAN 只覆盖其已处理的 SRA Run；'
        '该 Run 可用 ENA / NCBI 获取原始数据，或先用平台完成组装。</p>'
        '<p style="font-size:13px;line-height:2">'
        '<a href="/sra/run/%s">← 返回 Run 详情</a> · '
        '<a href="https://www.ebi.ac.uk/ena/browser/view/%s" target="_blank" rel="noopener">ENA Browser</a> · '
        '<a href="https://www.ncbi.nlm.nih.gov/sra/?term=%s" target="_blank" rel="noopener">NCBI SRA</a>'
        '</p></div>' % (esc(why), esc(acc), esc(acc), esc(acc), esc(acc))
    )
    return render("LOGAN 下载", "LOGAN 预组装产物不存在", "", body)


@app.route("/logan/<acc>")
def logan_download(acc):
    acc = (acc or "").strip()
    if not LOGAN_ACC_RE.match(acc):
        return _logan_missing(acc, "Run 编号不合法（应为 SRR / ERR / DRR + 数字）"), 400
    kind = (request.args.get("kind") or "auto").lower()
    if kind not in ("auto", "contigs", "reads"):
        kind = "auto"
    order = (["reads"] if kind == "reads"
             else ["contigs"] if kind == "contigs" else ["contigs", "reads"])
    optimistic = None
    for k in order:
        url = logan_url(acc, k)
        ok = _logan_probe(url)
        if ok is True:
            return redirect(url, code=302)
        if ok is None and optimistic is None:
            optimistic = url
    if optimistic:          # 出网探测失败：交给浏览器自己试，不误报不存在
        return redirect(optimistic, code=302)
    return _logan_missing(acc, "该 Run 在 LOGAN 暂无 contigs / reads 产物"), 404


# --------------------------------------------------------------------------
# NCBI SRA RunInfo（Run 详情页元数据）
#   RunInfo CSV 覆盖文库/平台/中心/数据量等本地库没有的字段；落盘缓存 30 天，
#   NCBI 不通时退回旧缓存/仅本地字段，页面不因外部依赖报错。
# --------------------------------------------------------------------------
NCBI_RUNINFO_URL = "https://www.ncbi.nlm.nih.gov/Traces/sra-db-be/runinfo?acc="
NCBI_CACHE_DIR = os.path.join(BASE, "_cache", "ncbi_runinfo")
NCBI_CACHE_TTL = 30 * 86400
_NCBI_RUNINFO_MEM = {}
_NCBI_NEG_MEM = {}          # acc -> 上次拉取失败时刻（负缓存 1h，避免每次访问都重试 NCBI）
_NCBI_NEG_TTL = 3600


def _fetch_ncbi_runinfo(acc):
    req = urllib.request.Request(NCBI_RUNINFO_URL + acc,
                                 headers={"User-Agent": "pvdb-sra/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            raw = r.read(2 * 1024 * 1024).decode("utf-8-sig", "replace")
    except Exception:
        return {}
    try:
        rows = list(csv.DictReader(raw.splitlines()))
    except Exception:
        return {}
    for row in rows:
        if (row.get("Run") or "").strip() == acc:
            return {k: (v or "").strip() for k, v in row.items() if k}
    return {}


def ncbi_runinfo(acc):
    """NCBI RunInfo（dict）。内存/磁盘缓存优先；取不到返回 {}。"""
    hit = _NCBI_RUNINFO_MEM.get(acc)
    if hit is not None:
        return hit
    neg = _NCBI_NEG_MEM.get(acc)
    if neg and time.time() - neg < _NCBI_NEG_TTL:
        return {}
    path = os.path.join(NCBI_CACHE_DIR, acc + ".json")
    disk = None
    fresh = False
    try:
        fresh = (time.time() - os.stat(path).st_mtime) < NCBI_CACHE_TTL
        with open(path, encoding="utf-8") as fh:
            disk = json.load(fh)
    except Exception:
        disk = None
    if disk is not None and fresh:
        _NCBI_RUNINFO_MEM[acc] = disk
        return disk
    got = _fetch_ncbi_runinfo(acc)
    if got:
        _NCBI_RUNINFO_MEM[acc] = got
        try:
            os.makedirs(NCBI_CACHE_DIR, exist_ok=True)
            tmp = "%s.tmp%d" % (path, os.getpid())
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(got, fh, ensure_ascii=False)
            os.replace(tmp, path)
        except Exception:
            pass
        return got
    if disk:
        _NCBI_RUNINFO_MEM[acc] = disk
        return disk
    _NCBI_NEG_MEM[acc] = time.time()   # 负缓存：1h 内不再重试 NCBI
    return {}


def ncbi_runinfo_cached(acc):
    """只读缓存版：内存/磁盘命中返回 dict，未命中返回 None（绝不发网络请求）。
    run 页同步渲染用它保证零阻塞；真正的拉取交给 /api/ncbi_meta/<acc> 异步做。"""
    hit = _NCBI_RUNINFO_MEM.get(acc)
    if hit is not None:
        return hit
    path = os.path.join(NCBI_CACHE_DIR, acc + ".json")
    try:
        fresh = (time.time() - os.stat(path).st_mtime) < NCBI_CACHE_TTL
        if fresh:
            with open(path, encoding="utf-8") as fh:
                disk = json.load(fh)
            _NCBI_RUNINFO_MEM[acc] = disk
            return disk
    except Exception:
        pass
    return None


def _run_meta_card(rm, ni):
    rows = []

    def add(label, value):
        rows.append("<tr><td>%s</td><td>%s</td></tr>" % (esc(label), value))

    def link(url, text):
        return ('<a href="%s" target="_blank" rel="noopener">%s</a>'
                % (esc(url), esc(text)))

    add("样本类型", "植物样本" if rm["side"] == "plant" else "昆虫样本")
    bits = [x for x in (rm.get("host_family"), rm.get("host_genus"),
                        rm.get("host_order")) if x]
    add("宿主", esc(rm["host"]) + (
        ' <span class="ext">（%s）</span>' % " · ".join(esc(x) for x in bits)
        if bits else ""))
    add("国家 / 年份", esc(rm["country"] or "未标注国家") + " · " +
        esc(str(rm["theyear"] or "未标注年份")))
    if rm.get("seq_type"):
        add("序列类型", esc(rm["seq_type"]))

    if ni:
        if ni.get("ScientificName"):
            add("NCBI 物种", esc(ni["ScientificName"]) + (
                ' <span class="ext">TaxID %s</span>' % esc(ni["TaxID"])
                if ni.get("TaxID") else ""))
        exp, study = ni.get("Experiment"), ni.get("SRAStudy")
        links = [link("https://www.ncbi.nlm.nih.gov/sra/?term=" + x, x)
                 for x in (exp, study) if x]
        if links:
            add("Experiment / Study", " · ".join(links))
        bp, bs = ni.get("BioProject"), ni.get("BioSample")
        links = []
        if bp:
            links.append(link("https://www.ncbi.nlm.nih.gov/bioproject/" + bp, bp))
        if bs:
            links.append(link("https://www.ncbi.nlm.nih.gov/biosample/" + bs, bs))
        if ni.get("Sample"):
            links.append('<span class="ext">Sample %s</span>' % esc(ni["Sample"]))
        if links:
            add("BioProject / BioSample", " · ".join(links))
        lib = " · ".join(x for x in (ni.get("LibraryStrategy"), ni.get("LibrarySelection"),
                                     ni.get("LibrarySource"), ni.get("LibraryLayout")) if x)
        if lib:
            add("文库", esc(lib))
        plat = " · ".join(x for x in (ni.get("Platform"), ni.get("Model")) if x)
        if plat:
            add("平台 / 机型", esc(plat))
        if ni.get("CenterName"):
            add("提交中心", esc(ni["CenterName"]))
        data = []
        if ni.get("spots"):
            data.append(fmt(ni["spots"]) + " spots")
        if ni.get("bases"):
            data.append(fmt(ni["bases"]) + " bases")
        if ni.get("avgLength"):
            data.append("平均读长 " + esc(ni["avgLength"]) + " bp")
        if str(ni.get("size_MB", "")).isdigit():
            data.append("%.1f GB" % (int(ni["size_MB"]) / 1024.0))
        if data:
            add("数据量", " · ".join(data))
        if ni.get("ReleaseDate"):
            add("发布日期", esc(ni["ReleaseDate"][:10]))
        if ni.get("download_path"):
            name = ni["download_path"].rstrip("/").rsplit("/", 1)[-1]
            add("原始文件", link(ni["download_path"], name) +
                ' <span class="ext">.sra（NCBI 直下）</span>')
    else:
        if ni is None:
            rows.append('<tr><td>NCBI 元数据</td><td><span class="ext">'
                        '后台加载中…</span></td></tr>')
        else:
            rows.append('<tr><td>NCBI 元数据</td><td><span class="ext">'
                        'RunInfo 暂不可用（网络或缓存失败）；可点下方 NCBI 链接查看。</span></td></tr>')

    return ('<div class="card" style="margin-top:14px"><h2>样本与 NCBI 元数据</h2>'
            '<table><thead><tr><th style="width:160px">字段</th><th>值</th></tr></thead>'
            '<tbody>' + "".join(rows) + '</tbody></table>'
            '<div class="note">宿主/国家/年份/序列类型来自本地 SRA 元数据落库；'
            '文库、平台、中心、数据量为 NCBI SRA RunInfo（缓存 30 天）。</div></div>')


def _run_ncbi_card(acc):
    a = esc(acc)
    base = "https://www.ncbi.nlm.nih.gov/Traces/?view=run_browser&acc=" + a
    return """
<div class="card" style="margin-top:14px"><h2>NCBI 内容</h2>
<p style="font-size:13px;line-height:2.2">
<a class="loganbtn" href="%s&amp;display=analysis" target="_blank" rel="noopener">&#8599; NCBI Run Browser · analysis</a>
<a class="loganbtn" href="%s&amp;display=reads" target="_blank" rel="noopener">&#8599; NCBI Run Browser · reads</a>
<a class="loganbtn" href="https://www.ncbi.nlm.nih.gov/sra/?term=%s" target="_blank" rel="noopener">&#8599; SRA Run 页面</a>
</p>
<p class="ext" style="margin-top:6px">点击直接跳转 NCBI（新窗口）；本站不内嵌、不镜像 NCBI 页面。</p>
</div>
""" % (base, base, a)


# --------------------------------------------------------------------------
# 下钻：Run 详情
# --------------------------------------------------------------------------
def run_cell(acc):
    a = esc(acc)
    return ('<a class="mono" href="/sra/run/' + a + '">' + a + '</a> '
            '<a class="ext" href="https://www.ebi.ac.uk/ena/browser/view/' + a +
            '" target="_blank" rel="noopener" title="在 ENA 打开">&#8599;</a>'
            '<a class="dlico" href="/sra/logan/' + a +
            '" title="下载 LOGAN 预组装序列（contigs，缺失回退 reads）">&#11015;</a>')


def tier_tag(spots):
    if spots >= STR_SPOTS:
        return '<span class="tag tA">严格</span>'
    return '<span class="tag tB">标准</span>'


@app.route("/run/<acc>")
def run_detail(acc):
    acc = acc.strip()
    rms = drows("SELECT * FROM run_meta WHERE acc=?", (acc,))
    if not rms:
        body = ('<div class="card"><h2>未找到 ' + esc(acc) + '</h2>'
                '<p>该 Run 不属于植物/昆虫声明队列，或没有达到最低检出阈值。</p>'
                '<p><a href="/sra/virus">返回病毒浏览</a></p></div>')
        return render("Run 未找到", "该 Run 不在本库索引范围内", "", body), 404

    rm = rms[0]
    vs = drows("""SELECT rv.tax_id, rv.spots, vt.name, vt.family, vt.genus
                  FROM run_virus rv LEFT JOIN virus_tax vt ON vt.tax_id = rv.tax_id
                  WHERE rv.acc=? AND rv.spots >= ?
                  ORDER BY rv.spots DESC""", (acc, STD_SPOTS))
    total_spots = sum(v["spots"] or 0 for v in vs)
    strict = sum(1 for v in vs if (v["spots"] or 0) >= STR_SPOTS)
    std = len(vs)

    trs = "".join(
        '<tr><td>%s</td><td>%s</td><td class="ext">%s</td>'
        '<td class="num">%s</td><td>%s</td></tr>' % (
            esc(v["name"] or v["tax_id"]), esc(v["family"]),
            esc(v["genus"]), fmt(v["spots"]), tier_tag(v["spots"] or 0))
        for v in vs)

    side_txt = "植物样本" if rm["side"] == "plant" else "昆虫样本"
    meta_card = _run_meta_card(rm, ncbi_runinfo_cached(acc))
    ncbi_card = _run_ncbi_card(acc)
    body = """
<div class="grid g4" style="margin-bottom:16px">
  <div class="stat"><div class="k">Run</div><div class="v" style="font-size:16px">%s</div>
    <div class="s">%s</div></div>
  <div class="stat"><div class="k">宿主</div><div class="v" style="font-size:15px">%s</div>
    <div class="s">%s · %s</div></div>
  <div class="stat"><div class="k">植物病毒种数</div><div class="v">%s</div>
    <div class="s">标准 %s · 严格 %s</div></div>
  <div class="stat"><div class="k">病毒 spots 合计</div><div class="v">%s</div>
    <div class="s">%s · %s</div></div>
</div>

<div class="card"><h2>检出的植物病毒 <span class="n">%s 种</span></h2>
<div class="scroll"><table>
<thead><tr><th>病毒种</th><th>科</th><th>属</th><th class="num">spots</th><th>证据档</th></tr></thead>
<tbody>%s</tbody>
</table></div>
<div class="note">spots 为 SRA STAT 的 k-mer 命中数。<b>严格</b> ≥ %s，<b>标准</b> ≥ %s。
低于 %s 的弱信号不在此列出（与全站口径一致）。低 spots 可能来自环境背景或参考库交叉映射，需实验验证。</div>
</div>

<div id="ncbi-meta-card">%s</div>

<script>
(function(){
  var acc = decodeURIComponent(location.pathname.split('/').pop() || '');
  if (!acc) return;
  var xhr = new XMLHttpRequest();
  xhr.open('GET', '/sra/api/ncbi_meta/' + encodeURIComponent(acc));
  xhr.onload = function(){
    var w = document.getElementById('ncbi-meta-card');
    if (w && xhr.status === 200) w.innerHTML = xhr.responseText;
  };
  xhr.send();
})();
</script>

%s

<div class="card" style="margin-top:14px"><h2>外部资源与 LOGAN 下载</h2>
<p style="font-size:13px;line-height:2">
<a href="https://www.ebi.ac.uk/ena/browser/view/%s" target="_blank" rel="noopener">ENA Browser</a> ·
<a href="https://www.ncbi.nlm.nih.gov/sra/?term=%s" target="_blank" rel="noopener">NCBI SRA</a>
</p>
<p style="font-size:13px;line-height:2.2;margin-top:2px">
<a class="loganbtn" href="/sra/logan/%s">&#11015; LOGAN contigs（.fa.zst）</a>
<a class="loganbtn" href="/sra/logan/%s?kind=reads">&#11015; LOGAN reads（.fa.zst）</a>
</p>
<div class="note" style="margin:8px 0 0">
LOGAN（logan-pub）对全量 SRA 提供预组装产物，直连 S3 下载到本机：<b>contigs</b> 省去本地组装；
无 contigs 时「contigs」按钮自动回退 <b>reads</b>（免去 .sra 解码）。文件为 zstd 压缩 FASTA，
下载后 <code class="mono">zstd -d</code> 解压。两者都没有说明该 Run 不在 LOGAN 产物范围内。
</div>
</div>
""" % (
        esc(acc), side_txt, esc(rm["host"]), esc(rm["host_family"]),
        esc(rm["host_genus"]), fmt(len(vs)), fmt(std), fmt(strict),
        fmt(total_spots), esc(rm["country"] or "未标注国家"),
        esc(str(rm["theyear"] or "")), fmt(len(vs)),
        trs or '<tr><td colspan="5" style="text-align:center;color:#8a97a4;padding:26px">无检出</td></tr>',
        fmt(STR_SPOTS), fmt(STD_SPOTS), fmt(STD_SPOTS),
        meta_card, ncbi_card,
        esc(acc), esc(acc), esc(acc), esc(acc))

    return render("Run " + acc, "单个测序 Run 的植物病毒检出明细", "", body)


@app.route("/api/ncbi_meta/<acc>")
def api_ncbi_meta(acc):
    """run 页 NCBI 元数据卡（异步填充用）：全卡 HTML 片段，前端 JS 替换占位卡。"""
    acc = (acc or "").strip()
    rms = drows("SELECT * FROM run_meta WHERE acc=?", (acc,))
    if not rms:
        abort(404)
    return app.response_class(
        _run_meta_card(rms[0], ncbi_runinfo(acc)),
        mimetype="text/html; charset=utf-8")


# --------------------------------------------------------------------------
# 下钻：病毒详情（种/属/科）
# --------------------------------------------------------------------------
@app.route("/virus/<int:tax_id>")
def virus_detail(tax_id):
    # 明细库 virus_tax 只收物种；属/科先由聚合库认出级别，再展开成其下全部物种
    vt = one("SELECT * FROM virus_tax WHERE tax_id=?", (tax_id,), DB_DETAIL)
    agg = one("SELECT * FROM virus_host_stats WHERE tax_id=?", (tax_id,))

    if vt:
        kind = "species"
        if vt["name"] and vt["name"] == vt["family"]:
            kind = "family"
        elif vt["name"] and vt["name"] == vt["genus"]:
            kind = "genus"
        name = vt["name"]
        family = vt["family"]
        genus = vt["genus"]
    elif agg:
        kind = agg["rank"]
        name = agg["name"]
        family = agg["family"]
        genus = agg["genus"]
        vt = {"name": name, "family": family, "genus": genus}
    else:
        body = ('<div class="card"><h2>未找到 taxid ' + str(tax_id) + '</h2>'
                '<p>该 taxid 既不是本库收录的植物病毒物种，也不在 50 个植物病毒科内。</p>'
                '<p><a href="/sra/virus">返回病毒浏览</a></p></div>')
        return render("病毒未找到", "该 taxid 不在本库索引范围内", "", body), 404

    if kind == "species":
        tids = [tax_id]
        vlabel = name
        tid_w = "rv.tax_id=?"
        tid_args = [tax_id]
    elif kind == "genus":
        tids = [r["tax_id"] for r in drows(
            "SELECT tax_id FROM virus_tax WHERE genus=? AND name<>?", (name, name))]
        vlabel = name + "（属）"
        tid_w = ("rv.tax_id IN (SELECT tax_id FROM virus_tax "
                 "WHERE genus=? AND name<>?)")
        tid_args = [name, name]
    else:
        tids = [r["tax_id"] for r in drows(
            "SELECT tax_id FROM virus_tax WHERE family=? AND name<>?", (name, name))]
        vlabel = name + "（科）"
        tid_w = ("rv.tax_id IN (SELECT tax_id FROM virus_tax "
                 "WHERE family=? AND name<>?)")
        tid_args = [name, name]

    if not tids:
        body = ('<div class="card"><h2>' + esc(vlabel) + '</h2>'
                '<p>该分类单元下暂无达到标准档的物种级检出。</p>'
                '<p><a href="/sra/virus">返回病毒浏览</a></p></div>')
        return render(esc(vlabel), "该分类单元下暂无明细", "virus", body), 404

    side = request.args.get("side", "both")
    if side not in ("plant", "insect", "both"):
        side = "both"

    # 科/属展开的物种数可超 python3.8+sqlite3.26 的 999 变量上限，用子查询替代 IN(?,?,...)
    where = [tid_w, "rv.spots >= ?"]
    args = tid_args + [STD_SPOTS]
    if side != "both":
        where.append("rm.side=?")
        args.append(side)
    w = " AND ".join(where)
    base = "FROM run_virus rv JOIN run_meta rm ON rm.acc = rv.acc"

    # payload 缓存：命中跳过 stat/全量行查询（缓存格式：第一行 stat JSON，其余 payload 文本）
    ckey = "virus:%d:%s:v2" % (tax_id, side)
    cached = _payload_get(ckey)
    stat = payload = None
    if cached:
        i = cached.find("\n")
        if i > 0:
            try:
                stat = json.loads(cached[:i])
                payload = cached[i + 1:]
            except ValueError:
                stat = payload = None

    if stat is None:
        stat = done("SELECT count(*) AS n_runs, "
                "sum(CASE WHEN rm.side='plant' THEN 1 ELSE 0 END) AS n_plant, "
                "sum(CASE WHEN rm.side='insect' THEN 1 ELSE 0 END) AS n_insect, "
                "sum(CASE WHEN rv.spots >= ? THEN 1 ELSE 0 END) AS n_strict, "
                "max(rv.spots) AS max_spots " + base + " WHERE " + w,
                [STR_SPOTS] + args)

    MAX_CLIENT_ROWS = 150000
    n_rows = stat.get("n_runs") or 0
    client_mode = n_rows <= MAX_CLIENT_ROWS

    if payload is None:
        limit_sql = "" if client_mode else " LIMIT 2000"
        data = drows("SELECT rm.acc, rm.side, rm.host, rm.host_family, rm.host_genus, "
                     "rm.country, rm.theyear, rv.spots " + base + " WHERE " + w +
                     " ORDER BY rv.spots DESC" + limit_sql, args)
        payload = json.dumps(
            [[r["acc"], r["side"], r["host"], r["host_family"], r["country"],
              r["theyear"], r["spots"], r["host_genus"]] for r in data],
            ensure_ascii=False, separators=(",", ":"))
        if len(payload) >= 100000:
            _payload_set(ckey, json.dumps(stat) + "\n" + payload)

    badge = ("全量 " + fmt(n_rows) + " 行 · 可筛选排序" if client_mode
             else "数据量过大，仅展示前 2000 行（按 spots 降序）")
    chart_note = ("图表与表格联动：点击柱 / 点可筛选表格，表格筛选 / 搜索也会实时刷新图表。"
                  + ("当前基于全部 " + fmt(n_rows) + " 行检出聚合。"
                     if client_mode else
                     "当前数据量过大，图表仅基于 spots 前 2000 行，仅供参考。"))

    body = """
<div class="grid g4" style="margin-bottom:16px">
  <div class="stat"><div class="k">病毒</div><div class="v" style="font-size:15px">%s</div>
    <div class="s">%s · %s</div></div>
  <div class="stat"><div class="k">检出 Run</div><div class="v">%s</div>
    <div class="s">植物 %s · 昆虫 %s</div></div>
  <div class="stat"><div class="k">严格档</div><div class="v">%s</div>
    <div class="s">spots ≥ %s</div></div>
  <div class="stat"><div class="k">最高 spots</div><div class="v">%s</div>
    <div class="s">单 Run 峰值</div></div>
</div>

<div class="card"><h2>检出概览图 <span class="n">时间 · 地理 · 宿主 · spots 分布</span></h2>
<div class="chart-chips" id="chart-chips"></div>
<div class="chart-grid">
  <div id="ch-year" class="chart-box"></div>
  <div id="ch-country" class="chart-box"></div>
  <div id="ch-host" class="chart-box"></div>
  <div id="ch-spots" class="chart-box"></div>
</div>
<div class="note">%s</div>
</div>

<div class="card"><h2>检出明细 <span class="n">%s</span></h2>
<div id="tbl"></div>
<div class="note">统计口径与列表页一致：只计入种级 spots ≥ %s 的检出。
点击表头可按该列排序；点击 Run 号可查看该样本检出的全部植物病毒。</div>
</div>

<script>
(function(){
  /* 服务端下发紧凑数组行 [acc, side, host, host_family, country, theyear, spots, host_genus]，前端还原为对象 */
  var RAW = %s;
  var DATA = RAW.map(function(r){
    return {acc:r[0], side:r[1], host:r[2], host_family:r[3], country:r[4], theyear:r[5], spots:r[6], host_genus:r[7]};
  });
  window.PVDB_DETAIL_DATA = DATA;
  var esc = PVDB_table.esc, fmt = PVDB_table.fmtNum;

  function matchField(v, want) {
    if (want === '未知') return v == null || v === '' || v === 'uncalculated';
    return String(v == null ? '' : v) === want;
  }
  var SPOT_BUCKETS = [
    {key:'10-99', label:'10–99', lo:10, hi:100},
    {key:'100-999', label:'100–999', lo:100, hi:1000},
    {key:'1k-10k', label:'1k–10k', lo:1000, hi:10000},
    {key:'10k-100k', label:'10k–100k', lo:10000, hi:100000},
    {key:'100k-1M', label:'100k–1M', lo:100000, hi:1000000},
    {key:'1M+', label:'≥1M', lo:1000000, hi:Infinity}
  ];
  window.PVDB_SPOT_BUCKETS = SPOT_BUCKETS;
  function matchSpots(v, want) {
    var s = Number(v) || 0;
    for (var i = 0; i < SPOT_BUCKETS.length; i++) {
      var b = SPOT_BUCKETS[i];
      if (b.key === want) return s >= b.lo && s < b.hi;
    }
    return true;
  }

  window.PVDB_DETAIL_TABLE = PVDB_table.mount({
    el: '#tbl', data: DATA, totalAll: %d, pageSize: 50,
    searchPlaceholder: '搜索 Run / 宿主 / 国家…',
    filters: [
      {id:'side', field:'side', label:'样本类型',
       options:[{value:'plant',label:'植物'},{value:'insect',label:'昆虫'}]},
      {id:'host_family', field:'host_family', label:'宿主科', match: matchField},
      {id:'host_genus', field:'host_genus', label:'宿主属', match: matchField},
      {id:'host', field:'host', label:'宿主种', match: matchField},
      {id:'country', field:'country', label:'国家/地区', hidden:true, match: matchField},
      {id:'theyear', field:'theyear', label:'年份', hidden:true},
      {id:'spots_bucket', field:'spots', label:'spots 区间', hidden:true, match: matchSpots}
    ],
    columns: [
      {key:'acc', label:'Run', type:'text', render:function(r){
          var a = esc(r.acc);
          return '<a class="mono" href="/sra/run/' + a + '">' + a + '</a> ' +
                 '<a class="ext" href="https://www.ebi.ac.uk/ena/browser/view/' + a +
                 '" target="_blank" rel="noopener" title="ENA">&#8599;</a>' +
                 '<a class="dlico" href="/sra/logan/' + a +
                 '" title="下载 LOGAN 预组装序列（contigs，缺失回退 reads）">&#11015;</a>';
      }},
      {key:'side', label:'样本类型', type:'text', render:function(r){
          return r.side === 'plant' ? '植物' : '昆虫';
      }, exportValue:function(r){ return r.side === 'plant' ? '植物' : '昆虫'; }},
      {key:'host_family', label:'宿主科', type:'text'},
      {key:'host_genus', label:'宿主属', type:'text'},
      {key:'host', label:'宿主种', type:'text'},
      {key:'country', label:'国家', type:'text',
       exportValue:function(r){ return r.country === 'uncalculated' ? '未标注' : r.country; }},
      {key:'theyear', label:'年份', type:'year'},
      {key:'spots', label:'spots', type:'num', render:function(r){ return fmt(r.spots); }}
    ]
  });
})();
</script>
<script>
/* 检出概览联动图：表格筛选 / 搜索 → 图表重算；点击图表 → 反向筛选表格 */
(function(){
  var DATA = window.PVDB_DETAIL_DATA || [];
  var T = window.PVDB_DETAIL_TABLE;
  var BUCKETS = window.PVDB_SPOT_BUCKETS || [];
  if (!window.echarts || !DATA.length || !T) return;

  var BLUE = '#1f6fa9', GREEN = '#1f8a5f', AMBER = '#a9761a',
      PURPLE = '#6b4f9e', ORANGE = '#d35400';
  var fmt = PVDB_table.fmtNum, esc = PVDB_table.esc;
  var DISPLAY = { 'uncalculated': '未标注' };
  var UNK = '未知';
  var CHARTS = {};
  var DIM = {
    theyear:      { label: '年份' },
    country:      { label: '国家/地区' },
    host:         { label: '宿主种' },
    host_family:  { label: '宿主科' },
    host_genus:   { label: '宿主属' },
    spots_bucket: { label: 'spots 区间' },
    side:         { label: '样本类型' }
  };

  function chart(id) {
    if (!CHARTS[id]) CHARTS[id] = echarts.init(document.getElementById(id));
    return CHARTS[id];
  }

  function agg(rows, key) {
    var m = {};
    rows.forEach(function (r) {
      var raw = r[key];
      var k = (raw === null || raw === undefined || raw === '') ? UNK : String(raw);
      k = DISPLAY[k] || k;
      if (!m[k]) m[k] = { name: k, n: 0, spots: 0, seen: {} };
      if (!m[k].seen[r.acc]) { m[k].seen[r.acc] = 1; m[k].n++; }
      m[k].spots += (r.spots || 0);
    });
    return Object.keys(m).map(function (k) {
      var g = m[k]; delete g.seen; return g;
    }).sort(function (a, b) { return b.n - a.n; });
  }

  function current(dim) { return T.getState().f[dim] || ''; }

  function bindClick(c, rows, dim, valueOf) {
    c.off('click');
    c.on('click', function (p) {
      if (p.componentType !== 'series' || p.seriesType !== 'bar') return;
      var r = rows[p.dataIndex];
      if (!r) return;
      var val = valueOf ? valueOf(r) : r.name;
      var patch = {};
      patch[dim] = (current(dim) === val) ? '' : val;
      T.setFilters(patch);
      refresh();
    });
  }

  function drawBar(id, rows, color, title, dim) {
    var top = rows.slice(0, 15).reverse();
    var sel = current(dim);
    var c = chart(id);
    c.setOption({
      title: { text: title,
        subtext: sel ? ('已选：' + sel + '（点击柱取消）') : '',
        left: 'center', top: 4, textStyle: { fontSize: 12, color: '#3d5163' },
        subtextStyle: { fontSize: 10, color: AMBER } },
      grid: { left: 150, right: 56, top: sel ? 40 : 30, bottom: 24 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: function (ps) {
          var p = ps[0], r = top[p.dataIndex];
          if (!r) return '';
          return esc(r.name) + '<br>检出 Run：<b>' + fmt(r.n) + '</b><br>spots 合计：' + fmt(r.spots);
        } },
      xAxis: { type: 'value', axisLabel: { fontSize: 10 } },
      yAxis: { type: 'category',
        data: top.map(function (r) { return r.name.length > 22 ? r.name.slice(0, 21) + '…' : r.name; }),
        axisLabel: { fontSize: 10.5 } },
      series: [{ type: 'bar', cursor: 'pointer', barMaxWidth: 15,
        data: top.map(function (r) {
          return { value: r.n, itemStyle: { color: r.name === sel ? AMBER : color } };
        }),
        itemStyle: { borderRadius: [0, 3, 3, 0] },
        label: { show: true, position: 'right', fontSize: 10, color: '#5d6b7a' } }]
    }, true);
    c.resize();
    bindClick(c, top, dim);
  }

  function drawYear(rows) {
    var all = agg(rows, 'theyear');
    var series = all.filter(function (r) { return r.name !== UNK; })
      .sort(function (a, b) { return Number(a.name) - Number(b.name); });
    var unk = all.filter(function (r) { return r.name === UNK; })[0];
    var sel = current('theyear');
    var c = chart('ch-year');
    c.setOption({
      title: { text: '年度趋势',
        subtext: sel ? ('已选：' + sel + '（点击柱取消）')
                     : (unk ? ('年份未知 ' + fmt(unk.n) + ' Run 未计入') : ''),
        left: 'center', top: 4, textStyle: { fontSize: 12, color: '#3d5163' },
        subtextStyle: { fontSize: 10, color: sel ? AMBER : '#8a9aa8' } },
      grid: { left: 56, right: 60, top: 44, bottom: 26 },
      tooltip: { trigger: 'axis' },
      legend: { top: 4, right: 6, itemWidth: 12, itemHeight: 8, textStyle: { fontSize: 10.5 } },
      xAxis: { type: 'category', data: series.map(function (r) { return r.name; }),
        axisLabel: { fontSize: 10 } },
      yAxis: [
        { type: 'value', name: 'Run', nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
        { type: 'value', name: 'spots', nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 }, splitLine: { show: false } }
      ],
      series: [
        { name: '检出 Run', type: 'bar', cursor: 'pointer', barMaxWidth: 18,
          data: series.map(function (r) {
            return { value: r.n, itemStyle: { color: r.name === sel ? AMBER : BLUE } };
          }), itemStyle: { borderRadius: [3, 3, 0, 0] } },
        { name: 'spots 合计', type: 'line', yAxisIndex: 1, silent: true,
          data: series.map(function (r) { return r.spots; }),
          itemStyle: { color: AMBER }, lineStyle: { width: 1.6 }, symbolSize: 4 }
      ]
    }, true);
    c.resize();
    bindClick(c, series, 'theyear');
  }

  function drawSpots(rows) {
    var labels = BUCKETS.map(function (b) { return b.label; });
    var ns = BUCKETS.map(function () { return 0; });
    var ss = BUCKETS.map(function () { return 0; });
    rows.forEach(function (r) {
      var s = r.spots || 0;
      for (var i = 0; i < BUCKETS.length; i++) {
        if (s >= BUCKETS[i].lo && s < BUCKETS[i].hi) { ns[i]++; ss[i] += s; break; }
      }
    });
    var sel = current('spots_bucket');
    var selLabel = '';
    BUCKETS.forEach(function (b) { if (b.key === sel) selLabel = b.label; });
    var c = chart('ch-spots');
    c.setOption({
      title: { text: '单 Run spots 分布（对数分桶）',
        subtext: sel ? ('已选：' + selLabel + '（点击柱取消）') : '',
        left: 'center', top: 4, textStyle: { fontSize: 12, color: '#3d5163' },
        subtextStyle: { fontSize: 10, color: AMBER } },
      grid: { left: 56, right: 30, top: sel ? 42 : 32, bottom: 26 },
      tooltip: { trigger: 'axis',
        formatter: function (ps) {
          var p = ps[0];
          return labels[p.dataIndex] + ' spots<br>检出数：<b>' + fmt(p.value) +
            '</b><br>spots 合计：' + fmt(ss[p.dataIndex]);
        } },
      xAxis: { type: 'category', data: labels, axisLabel: { fontSize: 10 } },
      yAxis: { type: 'value', name: '检出数', nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
      series: [{ type: 'bar', cursor: 'pointer', barMaxWidth: 26,
        data: ns.map(function (n, i) {
          return { value: n, itemStyle: { color: BUCKETS[i].key === sel ? AMBER : ORANGE } };
        }),
        itemStyle: { borderRadius: [3, 3, 0, 0] },
        label: { show: true, position: 'top', fontSize: 10, color: '#5d6b7a' } }]
    }, true);
    c.resize();
    bindClick(c, BUCKETS.map(function (b) { return { name: b.key }; }),
      'spots_bucket', function (r) { return r.name; });
  }

  function chip(label, val, id) {
    return '<span class="chart-chip">' + esc(label) + '：<b>' + esc(val) + '</b>' +
      '<button type="button" data-id="' + esc(id) + '" title="清除该筛选">×</button></span>';
  }

  function displayVal(id, val) {
    if (id === 'side') return val === 'plant' ? '植物' : (val === 'insect' ? '昆虫' : val);
    if (id === 'spots_bucket') {
      for (var i = 0; i < BUCKETS.length; i++) {
        if (BUCKETS[i].key === val) return BUCKETS[i].label;
      }
    }
    return val;
  }

  function chips() {
    var el = document.getElementById('chart-chips');
    if (!el) return;
    var st = T.getState(), out = [];
    if (st.q) out.push(chip('搜索', st.q, 'q'));
    Object.keys(DIM).forEach(function (id) {
      if (st.f[id]) out.push(chip(DIM[id].label, displayVal(id, st.f[id]), id));
    });
    if (!out.length) {
      el.innerHTML = '<span class="chip-hint">点击图表柱 / 点可筛选下方表格；表格筛选与搜索会同步刷新图表。</span>';
      return;
    }
    el.innerHTML = out.join('') +
      '<button type="button" class="chart-clear" id="chart-clear">清除全部</button>';
  }

  function refresh() {
    drawYear(T.getFiltered(['theyear']));
    drawBar('ch-country', agg(T.getFiltered(['country']), 'country'),
      GREEN, '国家 / 地区 Top 15（检出 Run）', 'country');
    drawBar('ch-host', agg(T.getFiltered(['host']), 'host'),
      PURPLE, '宿主物种 Top 15（检出 Run）', 'host');
    drawSpots(T.getFiltered(['spots_bucket']));
    chips();
  }

  var chipsEl = document.getElementById('chart-chips');
  if (chipsEl) {
    chipsEl.addEventListener('click', function (e) {
      var b = e.target.closest('button');
      if (!b) return;
      if (b.id === 'chart-clear') { T.clearAll(); refresh(); return; }
      var id = b.getAttribute('data-id');
      if (id === 'q') T.setSearch('');
      else T.setFilter(id, '');
      refresh();
    });
  }

  var timer = null;
  T.onChange = function () {
    if (timer) clearTimeout(timer);
    timer = setTimeout(refresh, 120);
  };

  refresh();
  window.addEventListener('resize', function () {
    Object.keys(CHARTS).forEach(function (k) { CHARTS[k].resize(); });
  });
})();
</script>
""" % (
        esc(vlabel), esc(family), esc(genus),
        fmt(n_rows), fmt(stat.get("n_plant")), fmt(stat.get("n_insect")),
        fmt(stat.get("n_strict")), fmt(STR_SPOTS), fmt(stat.get("max_spots")),
        chart_note, badge, fmt(STD_SPOTS), payload, n_rows)

    return render(vlabel, "该病毒在全部 SRA Run 中的检出明细", "virus", body,
                  side_tree=_virus_tree(
                      sel_family=family,
                      sel_genus=genus if kind != "family" else None,
                      sel_species=name if kind == "species" else None))


# --------------------------------------------------------------------------
# 下钻：植物/昆虫分类单元
# --------------------------------------------------------------------------
@app.route("/taxon/<side>/")
def taxon_root(side):
    """兼容旧链接 /sra/taxon/plant/、/sra/taxon/insect/。"""
    if side not in ("plant", "insect"):
        abort(404)
    return redirect("/sra/%s" % side)


@app.route("/taxon/<side>/<level>/<name>")
def taxon_detail(side, level, name):
    return _taxon_detail(side, level, name)


@app.route("/taxon/<side>/species")
def taxon_species_detail(side):
    return _taxon_detail(side, "species", request.args.get("name", ""))


def _taxon_detail(side, level, name):
    if side not in ("plant", "insect"):
        abort(404)
    if level not in ("family", "genus", "species") or not name:
        abort(404)

    col = {"family": "host_family", "genus": "host_genus", "species": "host"}[level]
    base2 = ("FROM run_meta rm "
             "JOIN run_virus rv ON rv.acc = rm.acc "
             "JOIN virus_tax vt ON vt.tax_id = rv.tax_id")
    w2 = "rm.side=? AND rm." + col + "=? AND rv.spots >= ?"
    a2 = [side, name, STD_SPOTS]
    vfam = (request.args.get("vfam") or "").strip()
    if vfam:
        w2 += " AND vt.family=?"
        a2.append(vfam)

    # payload 缓存：命中跳过 stat/全量行查询
    # 缓存文件格式：第一行 stat JSON，其余 payload 文本
    ckey = "taxon:%s:%s:%s:%s:v2" % (side, level, name, vfam or "-")
    cached = _payload_get(ckey)
    stat = payload = None
    if cached:
        i = cached.find("\n")
        if i > 0:
            try:
                stat = json.loads(cached[:i])
                payload = cached[i + 1:]
            except ValueError:
                stat = payload = None

    if stat is None:
        stat = done("SELECT count(*) AS n_rows, "
                "count(DISTINCT rm.acc) AS n_runs, "
                "count(DISTINCT rv.tax_id) AS n_virus, "
                "count(DISTINCT vt.family) AS n_vfam, "
                "count(DISTINCT vt.genus) AS n_vgenus, "
                "sum(rv.spots) AS spots " + base2 + " WHERE " + w2, a2)
    elif stat.get("n_vgenus") is None:
        # 旧 payload 缓存里没有属级计数，命中时补一次轻量查询
        stat["n_vgenus"] = done("SELECT count(DISTINCT vt.genus) AS n "
                                + base2 + " WHERE " + w2, a2).get("n")

    MAX_CLIENT_ROWS = 150000
    n_rows = stat.get("n_rows") or 0
    client_mode = n_rows <= MAX_CLIENT_ROWS

    if payload is None:
        limit_sql = "" if client_mode else " LIMIT 2000"
        cols_sql = ("SELECT rm.acc, rm.host, rm.host_family, rm.host_genus, "
                "rm.country, rm.theyear, rv.spots, vt.name AS vname, "
                "vt.family AS vfamily, vt.genus AS vgenus ")
        if vfam:
            data = drows(cols_sql +
                     "FROM run_virus rv "
                     "JOIN virus_tax vt ON vt.tax_id = rv.tax_id "
                     "CROSS JOIN run_meta rm ON rm.acc = rv.acc "
                     "WHERE " + w2 + " ORDER BY rv.spots DESC" + limit_sql, a2)
        else:
            data = drows(cols_sql + base2 +
                     " WHERE " + w2 + " ORDER BY rv.spots DESC" + limit_sql, a2)
        payload = json.dumps(
            [[r["acc"], r["host"], r["host_family"], r["country"],
              r["theyear"], r["spots"], r["vname"], r["vfamily"], r["vgenus"],
              r["host_genus"]]
             for r in data],
            ensure_ascii=False, separators=(",", ":"))
        if len(payload) >= 100000:
            _payload_set(ckey, json.dumps(stat) + "\n" + payload)

    vfams = drows("SELECT vt.family, count(*) AS n " + base2 +
                  " WHERE rm.side=? AND rm." + col + "=? AND rv.spots >= ? "
                  "AND vt.family IS NOT NULL GROUP BY 1 ORDER BY n DESC LIMIT 200",
                  [side, name, STD_SPOTS])
    vgens = drows("SELECT vt.genus, count(*) AS n " + base2 +
                  " WHERE rm.side=? AND rm." + col + "=? AND rv.spots >= ? "
                  "AND vt.genus IS NOT NULL GROUP BY 1 ORDER BY n DESC LIMIT 200",
                  [side, name, STD_SPOTS])

    label = ("植物" if side == "plant" else "昆虫") + {
        "family": "科", "genus": "属", "species": "种"}[level]
    vf_json = json.dumps([{"value": f["family"],
                           "label": f["family"] + " (" + fmt(f["n"]) + ")"}
                          for f in vfams], ensure_ascii=False)
    vg_json = json.dumps([{"value": g["genus"],
                           "label": g["genus"] + " (" + fmt(g["n"]) + ")"}
                          for g in vgens], ensure_ascii=False)
    badge = ("全量 " + fmt(n_rows) + " 行 · 可筛选排序" if client_mode
             else "数据量过大，仅展示前 2000 行（按 spots 降序）")
    chart_note = ("图表与表格联动：点击柱 / 点可筛选表格，表格筛选 / 搜索也会实时刷新图表。"
                  + ("当前基于全部 " + fmt(n_rows) + " 行检出聚合。"
                     if client_mode else
                     "当前数据量过大，图表仅基于 spots 前 2000 行，仅供参考。"))

    body = """
<div class="grid g4" style="margin-bottom:16px">
  <div class="stat"><div class="k">%s</div>
    <div class="v" style="font-size:16px">%s</div>
    <div class="s">%s样本</div></div>
  <div class="stat"><div class="k">检出 Run</div><div class="v">%s</div>
    <div class="s">去重样本数</div></div>
  <div class="stat"><div class="k">病毒科 · 属 · 种</div>
    <div class="v" style="font-size:17px">%s · %s · %s</div>
    <div class="s">去重分类阶元数</div></div>
  <div class="stat"><div class="k">spots 合计</div><div class="v">%s</div>
    <div class="s">全部检出累加</div></div>
</div>

<div class="card"><h2>检出概览图 <span class="n">时间 · 地理 · 病毒科 / 属 / 种 · spots 分布</span></h2>
<div class="chart-chips" id="chart-chips"></div>
<div class="chart-grid">
  <div id="ch-year" class="chart-box"></div>
  <div id="ch-country" class="chart-box"></div>
  <div id="ch-vfamily" class="chart-box"></div>
  <div id="ch-vgenus" class="chart-box"></div>
  <div id="ch-vspecies" class="chart-box"></div>
  <div id="ch-spots" class="chart-box"></div>
</div>
<div class="note">%s</div>
</div>

<div class="card"><h2>Run × 病毒明细 <span class="n">%s</span></h2>
<div id="tbl"></div>
<div class="note">每行是一个 Run × 一种植物病毒，只计入 spots ≥ %s 的检出。
点击表头可按该列排序；点击 Run 号可查看该样本检出的全部病毒。</div>
</div>

<script>
(function(){
  /* 服务端下发紧凑数组行 [acc, host, host_family, country, theyear, spots, vname, vfamily, vgenus]，前端还原为对象 */
  var RAW = %s;
  var DATA = RAW.map(function(r){
    return {acc:r[0], host:r[1], host_family:r[2], country:r[3], theyear:r[4], spots:r[5], vname:r[6], vfamily:r[7], vgenus:r[8], host_genus:r[9]};
  });
  window.PVDB_DETAIL_DATA = DATA;
  var esc = PVDB_table.esc, fmt = PVDB_table.fmtNum;

  function matchField(v, want) {
    if (want === '未知') return v == null || v === '' || v === 'uncalculated';
    return String(v == null ? '' : v) === want;
  }
  var SPOT_BUCKETS = [
    {key:'10-99', label:'10–99', lo:10, hi:100},
    {key:'100-999', label:'100–999', lo:100, hi:1000},
    {key:'1k-10k', label:'1k–10k', lo:1000, hi:10000},
    {key:'10k-100k', label:'10k–100k', lo:10000, hi:100000},
    {key:'100k-1M', label:'100k–1M', lo:100000, hi:1000000},
    {key:'1M+', label:'≥1M', lo:1000000, hi:Infinity}
  ];
  window.PVDB_SPOT_BUCKETS = SPOT_BUCKETS;
  function matchSpots(v, want) {
    var s = Number(v) || 0;
    for (var i = 0; i < SPOT_BUCKETS.length; i++) {
      var b = SPOT_BUCKETS[i];
      if (b.key === want) return s >= b.lo && s < b.hi;
    }
    return true;
  }

  window.PVDB_DETAIL_TABLE = PVDB_table.mount({
    el: '#tbl', data: DATA, totalAll: %d, pageSize: 50,
    searchPlaceholder: '搜索 Run / 宿主 / 病毒…',
    filters: [
      {id:'vfamily', field:'vfamily', label:'病毒科', options: %s, match: matchField},
      {id:'vgenus', field:'vgenus', label:'病毒属', options: %s, match: matchField},
      {id:'vname', field:'vname', label:'病毒种', match: matchField},
      {id:'host_family', field:'host_family', label:'宿主科', match: matchField},
      {id:'host_genus', field:'host_genus', label:'宿主属', match: matchField},
      {id:'host_species', field:'host', label:'宿主种', match: matchField},
      {id:'country', field:'country', label:'国家/地区', hidden:true, match: matchField},
      {id:'theyear', field:'theyear', label:'年份', hidden:true},
      {id:'spots_bucket', field:'spots', label:'spots 区间', hidden:true, match: matchSpots}
    ],
    columns: [
      {key:'acc', label:'Run', type:'text', render:function(r){
          var a = esc(r.acc);
          return '<a class="mono" href="/sra/run/' + a + '">' + a + '</a> ' +
                 '<a class="ext" href="https://www.ebi.ac.uk/ena/browser/view/' + a +
                 '" target="_blank" rel="noopener" title="ENA">&#8599;</a>' +
                 '<a class="dlico" href="/sra/logan/' + a +
                 '" title="下载 LOGAN 预组装序列（contigs，缺失回退 reads）">&#11015;</a>';
      }},
      {key:'host_family', label:'宿主科', type:'text'},
      {key:'host_genus', label:'宿主属', type:'text'},
      {key:'host', label:'宿主种', type:'text'},
      {key:'country', label:'国家', type:'text',
       exportValue:function(r){ return r.country === 'uncalculated' ? '未标注' : r.country; }},
      {key:'theyear', label:'年份', type:'year'},
      {key:'vfamily', label:'病毒科', type:'text'},
      {key:'vgenus', label:'病毒属', type:'text'},
      {key:'vname', label:'病毒种', type:'text'},
      {key:'spots', label:'spots', type:'num', render:function(r){ return fmt(r.spots); }}
    ]
  });
})();
</script>
<script>
/* 检出概览联动图：表格筛选 / 搜索 → 图表重算；点击图表 → 反向筛选表格 */
(function(){
  var DATA = window.PVDB_DETAIL_DATA || [];
  var T = window.PVDB_DETAIL_TABLE;
  var BUCKETS = window.PVDB_SPOT_BUCKETS || [];
  if (!window.echarts || !DATA.length || !T) return;

  var BLUE = '#1f6fa9', GREEN = '#1f8a5f', AMBER = '#a9761a',
      PURPLE = '#6b4f9e', TEAL = '#2d8fa8', RED = '#b0413e', ORANGE = '#d35400';
  var fmt = PVDB_table.fmtNum, esc = PVDB_table.esc;
  var DISPLAY = { 'uncalculated': '未标注' };
  var UNK = '未知';
  var CHARTS = {};
  var DIM = {
    theyear:      { label: '年份' },
    country:      { label: '国家/地区' },
    vfamily:      { label: '病毒科' },
    vgenus:       { label: '病毒属' },
    vname:        { label: '病毒种' },
    spots_bucket: { label: 'spots 区间' },
    host_family:  { label: '宿主科' },
    host_genus:   { label: '宿主属' },
    host_species: { label: '宿主种' }
  };

  function chart(id) {
    if (!CHARTS[id]) CHARTS[id] = echarts.init(document.getElementById(id));
    return CHARTS[id];
  }

  /* 按分类值聚合，n 为去重 Run 数（同一 Run 检出多种病毒不重复计数） */
  function agg(rows, key) {
    var m = {};
    rows.forEach(function (r) {
      var raw = r[key];
      var k = (raw === null || raw === undefined || raw === '') ? UNK : String(raw);
      k = DISPLAY[k] || k;
      if (!m[k]) m[k] = { name: k, n: 0, spots: 0, seen: {} };
      if (!m[k].seen[r.acc]) { m[k].seen[r.acc] = 1; m[k].n++; }
      m[k].spots += (r.spots || 0);
    });
    return Object.keys(m).map(function (k) {
      var g = m[k]; delete g.seen; return g;
    }).sort(function (a, b) { return b.n - a.n; });
  }

  function current(dim) { return T.getState().f[dim] || ''; }

  function bindClick(c, rows, dim, valueOf) {
    c.off('click');
    c.on('click', function (p) {
      if (p.componentType !== 'series' || p.seriesType !== 'bar') return;
      var r = rows[p.dataIndex];
      if (!r) return;
      var val = valueOf ? valueOf(r) : r.name;
      var next = (current(dim) === val) ? '' : val;
      var patch = {};
      patch[dim] = next;
      /* 父级分类变化时清掉子级筛选，避免出现无结果的组合 */
      if (dim === 'vfamily') { patch.vgenus = ''; patch.vname = ''; }
      if (dim === 'vgenus') patch.vname = '';
      T.setFilters(patch);
      refresh();
    });
  }

  function drawBar(id, rows, color, title, dim) {
    var top = rows.slice(0, 15).reverse();
    var sel = current(dim);
    var c = chart(id);
    c.setOption({
      title: { text: title,
        subtext: sel ? ('已选：' + sel + '（点击柱取消）') : '',
        left: 'center', top: 4, textStyle: { fontSize: 12, color: '#3d5163' },
        subtextStyle: { fontSize: 10, color: AMBER } },
      grid: { left: 150, right: 56, top: sel ? 40 : 30, bottom: 24 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: function (ps) {
          var p = ps[0], r = top[p.dataIndex];
          if (!r) return '';
          return esc(r.name) + '<br>检出 Run：<b>' + fmt(r.n) + '</b><br>spots 合计：' + fmt(r.spots);
        } },
      xAxis: { type: 'value', axisLabel: { fontSize: 10 } },
      yAxis: { type: 'category',
        data: top.map(function (r) { return r.name.length > 22 ? r.name.slice(0, 21) + '…' : r.name; }),
        axisLabel: { fontSize: 10.5 } },
      series: [{ type: 'bar', cursor: 'pointer', barMaxWidth: 15,
        data: top.map(function (r) {
          return { value: r.n, itemStyle: { color: r.name === sel ? AMBER : color } };
        }),
        itemStyle: { borderRadius: [0, 3, 3, 0] },
        label: { show: true, position: 'right', fontSize: 10, color: '#5d6b7a' } }]
    }, true);
    c.resize();
    bindClick(c, top, dim);
  }

  function drawYear(rows) {
    var all = agg(rows, 'theyear');
    var series = all.filter(function (r) { return r.name !== UNK; })
      .sort(function (a, b) { return Number(a.name) - Number(b.name); });
    var unk = all.filter(function (r) { return r.name === UNK; })[0];
    var sel = current('theyear');
    var c = chart('ch-year');
    c.setOption({
      title: { text: '年度趋势',
        subtext: sel ? ('已选：' + sel + '（点击柱取消）')
                     : (unk ? ('年份未知 ' + fmt(unk.n) + ' Run 未计入') : ''),
        left: 'center', top: 4, textStyle: { fontSize: 12, color: '#3d5163' },
        subtextStyle: { fontSize: 10, color: sel ? AMBER : '#8a9aa8' } },
      grid: { left: 56, right: 60, top: 44, bottom: 26 },
      tooltip: { trigger: 'axis' },
      legend: { top: 4, right: 6, itemWidth: 12, itemHeight: 8, textStyle: { fontSize: 10.5 } },
      xAxis: { type: 'category', data: series.map(function (r) { return r.name; }),
        axisLabel: { fontSize: 10 } },
      yAxis: [
        { type: 'value', name: 'Run', nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
        { type: 'value', name: 'spots', nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 }, splitLine: { show: false } }
      ],
      series: [
        { name: '检出 Run', type: 'bar', cursor: 'pointer', barMaxWidth: 18,
          data: series.map(function (r) {
            return { value: r.n, itemStyle: { color: r.name === sel ? AMBER : BLUE } };
          }), itemStyle: { borderRadius: [3, 3, 0, 0] } },
        { name: 'spots 合计', type: 'line', yAxisIndex: 1, silent: true,
          data: series.map(function (r) { return r.spots; }),
          itemStyle: { color: AMBER }, lineStyle: { width: 1.6 }, symbolSize: 4 }
      ]
    }, true);
    c.resize();
    bindClick(c, series, 'theyear');
  }

  function drawSpots(rows) {
    var labels = BUCKETS.map(function (b) { return b.label; });
    var ns = BUCKETS.map(function () { return 0; });
    var ss = BUCKETS.map(function () { return 0; });
    rows.forEach(function (r) {
      var s = r.spots || 0;
      for (var i = 0; i < BUCKETS.length; i++) {
        if (s >= BUCKETS[i].lo && s < BUCKETS[i].hi) { ns[i]++; ss[i] += s; break; }
      }
    });
    var sel = current('spots_bucket');
    var selLabel = '';
    BUCKETS.forEach(function (b) { if (b.key === sel) selLabel = b.label; });
    var c = chart('ch-spots');
    c.setOption({
      title: { text: '单 Run spots 分布（对数分桶）',
        subtext: sel ? ('已选：' + selLabel + '（点击柱取消）') : '',
        left: 'center', top: 4, textStyle: { fontSize: 12, color: '#3d5163' },
        subtextStyle: { fontSize: 10, color: AMBER } },
      grid: { left: 56, right: 30, top: sel ? 42 : 32, bottom: 26 },
      tooltip: { trigger: 'axis',
        formatter: function (ps) {
          var p = ps[0];
          return labels[p.dataIndex] + ' spots<br>检出数：<b>' + fmt(p.value) +
            '</b><br>spots 合计：' + fmt(ss[p.dataIndex]);
        } },
      xAxis: { type: 'category', data: labels, axisLabel: { fontSize: 10 } },
      yAxis: { type: 'value', name: '检出数', nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
      series: [{ type: 'bar', cursor: 'pointer', barMaxWidth: 26,
        data: ns.map(function (n, i) {
          return { value: n, itemStyle: { color: BUCKETS[i].key === sel ? AMBER : ORANGE } };
        }),
        itemStyle: { borderRadius: [3, 3, 0, 0] },
        label: { show: true, position: 'top', fontSize: 10, color: '#5d6b7a' } }]
    }, true);
    c.resize();
    bindClick(c, BUCKETS.map(function (b) { return { name: b.key }; }),
      'spots_bucket', function (r) { return r.name; });
  }

  function chip(label, val, id) {
    return '<span class="chart-chip">' + esc(label) + '：<b>' + esc(val) + '</b>' +
      '<button type="button" data-id="' + esc(id) + '" title="清除该筛选">×</button></span>';
  }

  function displayVal(id, val) {
    if (id === 'side') return val === 'plant' ? '植物' : (val === 'insect' ? '昆虫' : val);
    if (id === 'spots_bucket') {
      for (var i = 0; i < BUCKETS.length; i++) {
        if (BUCKETS[i].key === val) return BUCKETS[i].label;
      }
    }
    return val;
  }

  function chips() {
    var el = document.getElementById('chart-chips');
    if (!el) return;
    var st = T.getState(), out = [];
    if (st.q) out.push(chip('搜索', st.q, 'q'));
    Object.keys(DIM).forEach(function (id) {
      if (st.f[id]) out.push(chip(DIM[id].label, displayVal(id, st.f[id]), id));
    });
    if (!out.length) {
      el.innerHTML = '<span class="chip-hint">点击图表柱 / 点可筛选下方表格；表格筛选与搜索会同步刷新图表。</span>';
      return;
    }
    el.innerHTML = out.join('') +
      '<button type="button" class="chart-clear" id="chart-clear">清除全部</button>';
  }

  function refresh() {
    drawYear(T.getFiltered(['theyear']));
    drawBar('ch-country', agg(T.getFiltered(['country']), 'country'),
      GREEN, '国家 / 地区 Top 15（检出 Run）', 'country');
    drawBar('ch-vfamily', agg(T.getFiltered(['vfamily']), 'vfamily'),
      PURPLE, '病毒科 Top 15（检出 Run）', 'vfamily');
    drawBar('ch-vgenus', agg(T.getFiltered(['vgenus']), 'vgenus'),
      TEAL, '病毒属 Top 15（检出 Run）', 'vgenus');
    drawBar('ch-vspecies', agg(T.getFiltered(['vname']), 'vname'),
      RED, '病毒种 Top 15（检出 Run）', 'vname');
    drawSpots(T.getFiltered(['spots_bucket']));
    chips();
  }

  var chipsEl = document.getElementById('chart-chips');
  if (chipsEl) {
    chipsEl.addEventListener('click', function (e) {
      var b = e.target.closest('button');
      if (!b) return;
      if (b.id === 'chart-clear') { T.clearAll(); refresh(); return; }
      var id = b.getAttribute('data-id');
      if (id === 'q') T.setSearch('');
      else T.setFilter(id, '');
      refresh();
    });
  }

  var timer = null;
  T.onChange = function () {
    if (timer) clearTimeout(timer);
    timer = setTimeout(refresh, 120);
  };

  refresh();
  window.addEventListener('resize', function () {
    Object.keys(CHARTS).forEach(function (k) { CHARTS[k].resize(); });
  });
})();
</script>
""" % (
        esc(label), esc(name), "植物" if side == "plant" else "昆虫",
        fmt(stat.get("n_runs")), fmt(stat.get("n_vfam")),
        fmt(stat.get("n_vgenus")), fmt(stat.get("n_virus")),
        fmt(stat.get("spots")),
        chart_note, badge, fmt(STD_SPOTS), payload, n_rows, vf_json, vg_json)

    sel_family = sel_genus = sel_species = None
    if level == "family":
        sel_family = name
    elif level == "genus":
        sel_genus = name
        r0 = done("SELECT host_family FROM run_meta WHERE side=? AND host_genus=? LIMIT 1",
                  (side, name))
        sel_family = r0.get("host_family")
    else:
        sel_species = name
        r0 = done("SELECT host_family, host_genus FROM run_meta "
                  "WHERE side=? AND host=? LIMIT 1", (side, name))
        sel_family = r0.get("host_family")
        sel_genus = r0.get("host_genus")

    return render(label + " " + name, label + "分类单元上的病毒检出明细", side, body,
                  side_tree=_host_tree(side, sel_family, sel_genus, sel_species))


# --------------------------------------------------------------------------
# 1KP 病毒组（嵌入既有 OneKP Dashboard）
# --------------------------------------------------------------------------
@app.route("/onekp")
def onekp_embed():
    body = (
        '<div class="note">1KP（千植物转录组，1,341 样本）病毒组检测的交互式分析已整合进本模块：'
        '下方为 1KP Dashboard 的分析内容（KPI 指标与图表），完整页面可 <a href="/onekp/" target="_blank" rel="noopener">新窗口打开</a>。</div>'
        '<iframe src="/onekp/?embed=1" loading="lazy" title="1KP Virome Dashboard" '
        'style="width:100%;height:calc(100vh - 200px);min-height:640px;'
        'border:1px solid var(--line);border-radius:10px;background:#fff"></iframe>'
    )
    return render("1KP Virome — 千植物转录组病毒组",
                  "1,341 plant transcriptomes · 96 virus species · embedded dashboard",
                  "onekp", body)


# --------------------------------------------------------------------------
# 方法与口径
# --------------------------------------------------------------------------
@app.route("/methods")
def methods():
    m = meta()
    summ = {r["metric"]: r["value"] for r in rows("SELECT * FROM triple_summary")}
    rows_html = "".join('<tr><td class="mono">%s</td><td>%s</td></tr>' % (
        esc(k), esc(v)) for k, v in sorted(m.items()))
    summ_html = "".join('<tr><td class="mono">%s</td><td class="num">%s</td></tr>' % (
        esc(k), fmt(v)) for k, v in sorted(summ.items()))

    body = """
<div class="grid g2">
  <div class="card"><h2>构建元信息</h2>
    <table><thead><tr><th>字段</th><th>值</th></tr></thead><tbody>%s</tbody></table></div>
  <div class="card"><h2>三方共现统计</h2>
    <table><thead><tr><th>指标</th><th class="num">值</th></tr></thead><tbody>%s</tbody></table></div>
</div>

<div class="card" style="margin-top:16px">
<h2>数据来源与处理</h2>
<ol style="padding-left:20px;line-height:1.9;font-size:13px">
<li><b>Run 队列</b>：NCBI SRA 全量元数据，取 <code>organism</code> 落在植物界（taxid 33090 子树）
或昆虫纲（taxid 50557 子树）的 Run。植物 %s 个，昆虫 %s 个。</li>
<li><b>病毒检出</b>：SRA STAT 分类表（17.9B 行）按 Run 聚合，取病毒域（taxid 10239）下所有 taxon 的
<code>total_count</code>（k-mer spots）。</li>
<li><b>LOGAN 下载</b>：Run 详情与明细表的 ⬇ 按钮直连 LOGAN（logan-pub S3）取预组装产物
<code>{acc}.contigs.fa.zst</code>，未见 contigs 时自动回退原始 reads <code>{acc}.fa.zst</code>；
口径对齐 MMPV-RNA <code>public_metadata_pipeline/logan_download.py</code>。文件为 zstd 压缩
FASTA，由浏览器直接下载到本机，下载后 <code>zstd -d</code> 解压。</li>
<li><b>植物病毒界定</b>：以 50 个植物病毒科为种子，沿 NCBI 分类树向下取全部后代。</li>
<li><b>同义名折叠</b>：ICTV 新命名迁移后，NCBI 把旧病毒名保留成 <code>no rank</code> 同义节点
（如 Potato virus S 为 Carlavirus sigmasolani 的异名）。本库按 parent_id 递归把每个 taxid
映射到最近的 species 级祖先，避免旧名漏检。</li>
<li><b>宿主分类</b>：植物科/属/目来自 SRA 元数据 <code>host_*</code> 字段；昆虫科/属/目由物种名
经 NCBI 分类树解析。</li>
<li><b>证据阈值</b>：标准档种级 spots ≥ %s，严格档 ≥ %s，材料侧 ≥ %s。</li>
<li><b>Run 页 NCBI 元数据</b>：文库、平台、提交中心、数据量取自 NCBI SRA RunInfo
（缓存 30 天）；NCBI Run Browser（analysis / reads）点击直接跳转新窗口，
本站不内嵌、不镜像 NCBI 页面。</li>
</ol>
<div class="warn">
<b>重要说明</b>：STAT 的 spots 是 k-mer 命中数，反映序列丰度，不等于感染确认。
低 spots 命中可能来自环境背景、试剂污染或参考库交叉映射。
本平台所有结论均为<b>基于公共数据的关联证据</b>，需实验验证。
</div>
</div>

<div class="card" style="margin-top:16px">
<h2>接口</h2>
<table><thead><tr><th>端点</th><th>说明</th></tr></thead><tbody>
<tr><td class="mono">/sra/api/summary</td><td>全部板块的汇总统计</td></tr>
<tr><td class="mono">/sra/api/virus</td><td>病毒 → 宿主域（参数 rank, q, family, n, o）</td></tr>
<tr><td class="mono">/sra/api/plant</td><td>植物 → 病毒（参数 level, q, family, vfam, n, o）</td></tr>
<tr><td class="mono">/sra/api/insect</td><td>昆虫 → 病毒（参数 level, q, family, vfam, n, o）</td></tr>
<tr><td class="mono">/sra/api/triple</td><td>三方共现（参数 side, q, n, o）</td></tr>
<tr><td class="mono">/sra/api/candidates</td><td>潜在样本（参数 side, tier, q, family, n, o）</td></tr>
<tr><td class="mono">/sra/logan/&lt;acc&gt;</td><td>302 到 LOGAN 预组装产物（默认 contigs，缺失回退 reads；<code>?kind=contigs|reads</code> 指定）</td></tr>
</tbody></table>
</div>
""" % (
        rows_html, summ_html, fmt(m.get("plant_runs")), fmt(m.get("insect_runs")),
        fmt(m.get("threshold_standard_spots", 10)),
        fmt(m.get("threshold_stringent_spots", 100)),
        fmt(m.get("threshold_material_spots", 1000)))

    return render("方法与口径", "数据处理流程、阈值定义与接口说明", "methods", body)


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
@app.route("/api/summary")
def api_summary():
    m = meta()
    out = {"meta": m}
    for t in ("virus_host_stats", "plant_taxon_virus", "plant_family_summary",
              "plant_genus_summary", "insect_taxon_virus", "insect_family_summary",
              "insect_genus_summary", "triple_by_plant", "triple_by_insect",
              "candidate_plant", "candidate_insect",
              "graph_plant_family", "graph_insect_family",
              "sankey_plant", "sankey_insect"):
        out[t] = one("SELECT count(*) AS n FROM " + t)["n"]
    out["triple_summary"] = rows("SELECT * FROM triple_summary")
    out["candidate_tiers"] = {
        "plant": rows("SELECT tier, count(*) AS n FROM candidate_plant GROUP BY 1"),
        "insect": rows("SELECT tier, count(*) AS n FROM candidate_insect GROUP BY 1"),
    }
    return jsonify(out)


@app.route("/api/virus")
def api_virus():
    rank = request.args.get("rank", "species")
    if rank not in ("species", "genus", "family"):
        rank = "species"
    where, args = ["rank=?"], [rank]
    q = _clean_q(request.args.get("q"))
    fam = (request.args.get("family") or "").strip()
    needles = _alias_needles(q)
    if needles:
        conds = []
        for t in needles:
            conds.append("(name LIKE ? OR genus LIKE ?)")
            args += ["%" + t + "%", "%" + t + "%"]
        where.append("(" + " OR ".join(conds) + ")")
    if fam:
        where.append("family=?")
        args.append(fam)
    w = " AND ".join(where)
    n, o = page_size(100, 2000), offset()
    total = one("SELECT count(*) AS n FROM virus_host_stats WHERE " + w, args)["n"]
    data = rows("SELECT * FROM virus_host_stats WHERE " + w +
                " ORDER BY plant_runs DESC, insect_runs DESC LIMIT ? OFFSET ?",
                args + [n, o])
    return jsonify({"total": total, "offset": o, "limit": n, "rows": data})


@app.route("/api/taxon_search")
def api_taxon_search():
    """分类树搜索：kind=host|virus，side=plant|insect。"""
    kind = request.args.get("kind", "host")
    if kind not in ("host", "virus"):
        kind = "host"
    side = request.args.get("side", "plant")
    if side not in ("plant", "insect"):
        side = "plant"
    q = _clean_q(request.args.get("q"))
    try:
        results = _taxon_search(kind, side, q)
    except Exception:
        results = []
    return jsonify({"q": q, "results": results})


@app.route("/api/plant")
def api_plant():
    return _api_taxon("plant")


@app.route("/api/insect")
def api_insect():
    return _api_taxon("insect")


def _api_taxon(side):
    is_plant = side == "plant"
    level = request.args.get("level", "genus")
    n, o = page_size(100, 2000), offset()

    if level == "family":
        tbl = "plant_family_summary" if is_plant else "insect_family_summary"
        total = one("SELECT count(*) AS n FROM " + tbl)["n"]
        data = rows("SELECT * FROM " + tbl + " ORDER BY n_runs DESC LIMIT ? OFFSET ?",
                    (n, o))
        return jsonify({"level": "family", "table": tbl, "total": total,
                        "offset": o, "limit": n, "rows": data})

    where, args = [], []
    q = _clean_q(request.args.get("q"))
    fam = (request.args.get("family") or "").strip()
    vfam = (request.args.get("vfam") or "").strip()
    fam_col = "plant_family" if is_plant else "insect_family"
    gen_col = "plant_genus" if is_plant else "insect_genus"
    if q:
        where.append("(%s LIKE ? OR %s LIKE ?)" % (fam_col, gen_col))
        args += ["%" + q + "%", "%" + q + "%"]
    if fam:
        where.append(fam_col + "=?")
        args.append(fam)
    if vfam:
        where.append("virus_family=?")
        args.append(vfam)
    w = (" WHERE " + " AND ".join(where)) if where else ""
    tbl = (("plant_taxon_virus" if is_plant else "insect_taxon_virus")
           if vfam else ("plant_genus_summary" if is_plant else "insect_genus_summary"))
    total = one("SELECT count(*) AS n FROM " + tbl + w, args)["n"]
    data = rows("SELECT * FROM " + tbl + w +
                " ORDER BY n_runs DESC LIMIT ? OFFSET ?", args + [n, o])
    return jsonify({"level": "genus", "table": tbl, "total": total,
                    "offset": o, "limit": n, "rows": data})


@app.route("/api/triple")
def api_triple():
    side = request.args.get("side", "plant")
    if side not in ("plant", "insect"):
        side = "plant"
    n, o = page_size(100, 2000), offset()
    total = one("SELECT count(*) AS n FROM triple_examples WHERE side=?", (side,))["n"]
    data = rows("SELECT * FROM triple_examples WHERE side=? "
                "ORDER BY pv_spots DESC LIMIT ? OFFSET ?", (side, n, o))
    return jsonify({"side": side, "total": total, "offset": o, "limit": n,
                    "summary": rows("SELECT * FROM triple_summary"),
                    "by_taxon": rows("SELECT * FROM triple_by_" + side +
                                     " ORDER BY n_triple DESC"),
                    "by_country": rows("SELECT * FROM triple_by_country WHERE side=? "
                                       "ORDER BY n_triple DESC", (side,)),
                    "rows": data})


@app.route("/api/candidates")
def api_candidates():
    side = request.args.get("side", "plant")
    if side not in ("plant", "insect"):
        side = "plant"
    tbl = "candidate_plant" if side == "plant" else "candidate_insect"
    where, args = [], []
    tier = (request.args.get("tier") or "").strip().upper()
    q = _clean_q(request.args.get("q"))
    fam = (request.args.get("family") or "").strip()
    if tier:
        where.append("tier=?")
        args.append(tier)
    if q:
        where.append("(host LIKE ? OR acc LIKE ? OR fg_genera LIKE ?)")
        args += ["%" + q + "%"] * 3
    if fam:
        where.append("host_family=?")
        args.append(fam)
    w = (" WHERE " + " AND ".join(where)) if where else ""
    n, o = page_size(100, 2000), offset()
    total = one("SELECT count(*) AS n FROM " + tbl + w, args)["n"]
    data = rows("SELECT * FROM " + tbl + w +
                " ORDER BY CASE tier WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 "
                "WHEN 'D' THEN 4 ELSE 5 END, fg_spots DESC, weak_spots DESC "
                "LIMIT ? OFFSET ?", args + [n, o])
    return jsonify({"side": side, "total": total, "offset": o, "limit": n, "rows": data})


@app.route("/api/graph")
def api_graph():
    side = request.args.get("side", "plant")
    tbl = "graph_plant_family" if side == "plant" else "graph_insect_family"
    return jsonify({"side": side,
                    "rows": rows("SELECT * FROM " + tbl + " ORDER BY n_runs DESC")})


@app.route("/api/sankey")
def api_sankey():
    side = request.args.get("side", "plant")
    tbl = "sankey_plant" if side == "plant" else "sankey_insect"
    return jsonify({"side": side,
                    "rows": rows("SELECT * FROM " + tbl + " ORDER BY n_runs DESC")})


# --------------------------------------------------------------------------
# 静态文件
# --------------------------------------------------------------------------
@app.route("/static/sra_table.js")
def static_table_js():
    from flask import send_from_directory
    return send_from_directory(BASE, "sra_table.js",
                               mimetype="application/javascript")


@app.route("/static/sra_charts.js")
def static_charts_js():
    from flask import send_from_directory
    return send_from_directory(BASE, "sra_charts.js",
                               mimetype="application/javascript")


@app.errorhandler(404)
def nf(e):
    return render("未找到", "请求的页面不存在", "",
                  '<div class="card"><h2>404</h2>'
                  '<p>页面不存在。<a href="/sra/">返回概览</a></p></div>'), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5007, debug=False)

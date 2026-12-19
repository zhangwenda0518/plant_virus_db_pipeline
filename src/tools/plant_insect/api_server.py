#!/usr/bin/env python3
"""Virus-Vector-Host + WUR Database Browser."""

import csv, json, os, re, hashlib, threading
from datetime import datetime, timezone
from pathlib import Path
from collections import defaultdict
from flask import Flask, Response, request, jsonify, render_template_string

from query_api import QueryEngine, norm_text

app = Flask(__name__)
VH_FILE = Path(__file__).parent / "virus_vector_host.tsv"
WUR_FILE = Path(__file__).parent / "wur_virus_full.tsv"
MERGED_FILE = Path(__file__).parent / "virus_vector_merged.json"

def load_tsv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))

vh = load_tsv(VH_FILE)
wur = load_tsv(WUR_FILE) if WUR_FILE.exists() else []
# refs 列为 scrape_wur.py 输出的 JSON 数组，解析为结构化对象供前端展示
for _r in wur:
    _raw = (_r.get("refs", "") or "").strip()
    try:
        _r["refs"] = json.loads(_raw) if _raw.startswith("[") else []
    except (ValueError, TypeError):
        _r["refs"] = []

# 预合并数据（由 build_vector_db.py 生成），作为「整合视图」的权威来源。
# 缺失时不再静默渲染空视图: 置 data_missing 标志, /vector/ 顶部渲染警告条 (审计修复)。
if MERGED_FILE.exists():
    with open(MERGED_FILE, encoding="utf-8") as f:
        merged = json.load(f)
    merged.setdefault("data_missing", False)
else:
    print(f"[warn] {MERGED_FILE.name} 缺失 — Integrated Cards 视图将为空; "
          f"请先在 src/tools/plant_insect/ 运行: python build_vector_db.py")
    merged = {"stats": {}, "viruses": [], "data_missing": True}

# LIT-AUDIT supplement (scripts/build_litmin_supplement.py): the 866 audited
# literature edges compared against curated VH/WUR + the legacy 9,958-edge LIT
# pass. Attached to cards as `lit_audit`; curated sources are never overwritten.
LITA_FILE = Path(__file__).parent.parent.parent.parent / "data" / "site" / "litmin_supplement_vector.json"
if LITA_FILE.exists():
    with open(LITA_FILE, encoding="utf-8") as _lf:
        LITA = json.load(_lf)
else:
    LITA = {"stats": {}, "by_virus": {}, "pairs": {}}


def _attach_lit_audit():
    by_virus = LITA.get("by_virus") or {}
    pair_doc = LITA.get("pairs") or {}
    for card in merged.get("viruses") or []:
        keys = set()
        for field in ("canonical_name", "ictv_name"):
            val = card.get(field)
            if not val:
                continue
            keys.add(norm_text(val))
            keys.add(norm_text(re.sub(r"\([^)]*\)", "", str(val))))
        matched = {}
        for key in keys:
            slot = by_virus.get(key)
            if not slot:
                continue
            for pkey in slot.get("pairs") or []:
                rec = pair_doc.get(pkey)
                if rec:
                    matched[pkey] = rec
        if not matched:
            continue
        n_edges = 0
        novel = 0
        pairs_out = []
        for rec in matched.values():
            n_edges += int(rec.get("n_edges") or 0)
            if rec.get("match_level") == "none":
                novel += 1
            pairs_out.append({
                "vector": rec.get("vector"),
                "vector_type": rec.get("vector_type"),
                "match_level": rec.get("match_level") or "none",
                "matched_in": rec.get("matched_in") or [],
                "n_edges": int(rec.get("n_edges") or 0),
                "evidence": (rec.get("evidence") or [])[:8],
            })
        pairs_out.sort(key=lambda x: (-x["n_edges"], x.get("vector") or ""))
        card["lit_audit"] = {
            "n_pairs": len(matched),
            "n_edges": n_edges,
            "novel_pairs": novel,
            "pairs": pairs_out,
        }


_attach_lit_audit()

# 文献挖掘边（kg 三元组生成，见 build_lit_edges.py）
LIT_FILE = Path(__file__).parent / "vector_host_lit.json"
if LIT_FILE.exists():
    with open(LIT_FILE, encoding="utf-8") as f:
        lit = json.load(f)
else:
    lit = {"stats": {}, "edges": []}

# TaxID → ICTV 学名映射 + 病毒俗名 → ICTV 学名映射。
# Explorer 的 profile 深链只认 ICTV 双名（PROFILE_SPECIES），
# 而本页数据用的是俗名（Tomato spotted wilt virus），
# 通过参考库 TSV 的 Taxid 列桥接二者，供前端生成 /explorer/?profile= 链接。
REF_TSV = Path(__file__).parent.parent.parent.parent / "data" / "site" / "Plant_Virus_Ref.Info.tsv"
tmap = {}
if REF_TSV.exists():
    with open(REF_TSV, encoding="utf-8", errors="replace") as f:
        for _row in csv.DictReader(f, delimiter="\t"):
            _tx = (_row.get("Taxid", "") or "").strip()
            _sp = (_row.get("Species_ICTV", "") or _row.get("Species_NCBI", "")).strip()
            if _tx and _sp:
                tmap[_tx] = _sp
nmap = {}
for _r in vh:
    _nm = (_r.get("Virus Name", "") or "").strip()
    _tx = (_r.get("Virus TaxID", "") or "").strip()
    if _nm and _tx and _tx in tmap:
        nmap[_nm] = tmap[_tx]

with open(Path(__file__).parent / "vector_page.html", encoding="utf-8") as f:
    PAGE = f.read()


# ── page stats (small; safe to render into the shell) ─────────────────────
def _summary():
    ms = merged.get("stats", {})
    ls = lit.get("stats", {})
    return {
        "total": len(vh),
        "viruses": len(set(r["Virus Name"] for r in vh)),
        "vectors": len(set(r["Vector"] for r in vh)),
        "hosts": len(set(r["Virus Host"] for r in vh)),
        "families": len(set(r["Virus Family"] for r in vh)),
        "wur_count": len(wur),
        "merged": {
            "total": ms.get("total_viruses", 0),
            "both": ms.get("source_both", 0),
            "vh_only": ms.get("source_vh_only", 0),
            "wur_only": ms.get("source_wur_only", 0),
            "conflicts": ms.get("family_conflicts", 0),
            "data_missing": bool(merged.get("data_missing", False)),
        },
        "lit": {
            "edges": ls.get("total_edges", 0),
            "viruses": ls.get("viruses", 0),
            "papers": ls.get("papers", 0),
        },
        "lit_audit": {
            "edges": (LITA.get("stats") or {}).get("edges", 0),
            "pairs": (LITA.get("stats") or {}).get("unique_pairs", 0),
            "novel": (LITA.get("stats") or {}).get("novel", 0),
            "viruses": sum(1 for c in (merged.get("viruses") or []) if (c.get("lit_audit") or {}).get("n_edges")),
        },
    }

SUMMARY = _summary()

# ── server-side query engine (2026-11-18) ─────────────────────────────────
# /vector/ used to download the whole 7 MB merged file and filter in JS.
# The engine keeps filter / pagination / aggregation / export on the server;
# the browser now receives only the current page plus a compact facet payload.
_ROOT = Path(__file__).parent.parent.parent.parent
ENGINE = QueryEngine(
    merged.get("viruses", []),
    host_bridge_path=_ROOT / "data" / "site" / "host_analysis" / "host_name_bridge.tsv",
    alias_path=_ROOT / "data" / "site" / "virus_aliases.json",
    ref_path=_ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv",
)
_META_CACHE = {}
_META_LOCK = threading.Lock()


def _meta_payload():
    ent = _META_CACHE.get("meta")
    if ent is None:
        with _META_LOCK:
            ent = _META_CACHE.get("meta")
            if ent is None:
                doc = ENGINE.meta()
                doc["summary"] = SUMMARY
                # name -> slug for the static entity pages generated by
                # src/web/site/relations/work/build_entity_pages.py
                idx_file = _ROOT / "src/web/site" / "relations" / "entity_index.json"
                if idx_file.exists():
                    try:
                        doc["entity_slugs"] = json.loads(idx_file.read_text(encoding="utf-8"))
                    except (ValueError, OSError):
                        pass
                body = json.dumps(doc, ensure_ascii=False,
                                  separators=(",", ":")).encode("utf-8")
                ent = (body, hashlib.sha1(body).hexdigest())
                _META_CACHE["meta"] = ent
    return ent


@app.route("/vector/api/meta")
def vector_api_meta():
    body, etag = _meta_payload()
    resp = Response(body, mimetype="application/json")
    resp.set_etag(etag)
    resp.headers["Cache-Control"] = "public, max-age=600"
    resp.headers["Vary"] = "Accept-Encoding"
    return resp.make_conditional(request)


@app.route("/vector/api/query")
def vector_api_query():
    doc = ENGINE.query(request.args, base_stats=SUMMARY)
    resp = jsonify(doc)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/vector/api/export")
def vector_api_export():
    level = (request.args.get("level") or "cards").strip().lower()
    if level not in ("cards", "triplets", "agg"):
        level = "cards"
    params = request.args.to_dict(flat=True)
    cards = ENGINE.filter(params)
    view = (request.args.get("view") or "").strip()
    body = ENGINE.export_tsv(cards, level=level, dim=view if level == "agg" else None)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    suffix = {"cards": "viruses", "triplets": "triplets", "agg": "aggregated"}[level]
    resp = Response(body, content_type="text/tab-separated-values; charset=utf-8")
    resp.headers["Content-Disposition"] = (
        'attachment; filename="plant_virus_relations_%s_%s.tsv"' % (suffix, stamp))
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ── lazy JSON datasets ────────────────────────────────────────────────────
# The page used to inline ~10 MB of JSON into the HTML on every request.
# Each dataset is now a separate cacheable document fetched on first use.
# Payload bytes and ETags are built once per worker, so repeated requests
# do not re-serialize; the JSON shape is unchanged.
def _mtimes(*paths):
    ts = [p.stat().st_mtime for p in paths if p.exists()]
    return max(ts) if ts else None

_DATA_BUILDERS = {
    "summary": lambda: SUMMARY,
    "vh": lambda: vh,
    "wur": lambda: wur,
    "merged": lambda: merged.get("viruses", []),
    "lit": lambda: lit,
    "nmap": lambda: nmap,
}
_DATA_SOURCES = {
    "summary": (VH_FILE, WUR_FILE, MERGED_FILE, LIT_FILE, REF_TSV),
    "vh": (VH_FILE,),
    "wur": (WUR_FILE,),
    "merged": (MERGED_FILE,),
    "lit": (LIT_FILE,),
    "nmap": (VH_FILE, REF_TSV),
}
_PAYLOAD_CACHE = {}
_PAYLOAD_LOCK = threading.Lock()


def _payload(name):
    ent = _PAYLOAD_CACHE.get(name)
    if ent is None:
        with _PAYLOAD_LOCK:
            ent = _PAYLOAD_CACHE.get(name)
            if ent is None:
                body = json.dumps(_DATA_BUILDERS[name](), ensure_ascii=False,
                                  separators=(",", ":")).encode("utf-8")
                ent = (body, hashlib.sha1(body).hexdigest(),
                       _mtimes(*_DATA_SOURCES[name]))
                _PAYLOAD_CACHE[name] = ent
    return ent


@app.route("/vector/data/<name>")
def vector_data(name):
    if name not in _DATA_BUILDERS:
        return jsonify(error="unknown dataset", dataset=name), 404
    body, etag, last_modified = _payload(name)
    resp = Response(body, mimetype="application/json")
    resp.set_etag(etag)
    resp.headers["Cache-Control"] = "public, max-age=600"
    resp.headers["Vary"] = "Accept-Encoding"
    if last_modified is not None:
        resp.last_modified = last_modified
    return resp.make_conditional(request)


@app.route("/vector/")
@app.route("/vector")
def index():
    return render_template_string(PAGE,
        total=SUMMARY["total"], viruses=SUMMARY["viruses"],
        vectors=SUMMARY["vectors"], hosts=SUMMARY["hosts"],
        families=SUMMARY["families"],
        wur_count=SUMMARY["wur_count"],
        data_missing=SUMMARY["merged"]["data_missing"],
        m_total=SUMMARY["merged"]["total"],
        m_both=SUMMARY["merged"]["both"],
        m_vh_only=SUMMARY["merged"]["vh_only"],
        m_wur_only=SUMMARY["merged"]["wur_only"],
        m_conflicts=SUMMARY["merged"]["conflicts"],
        lit_edges=SUMMARY["lit"]["edges"],
        lit_viruses=SUMMARY["lit"]["viruses"],
        lit_papers=SUMMARY["lit"]["papers"],
        lit_audit_edges=SUMMARY["lit_audit"]["edges"],
        lit_audit_pairs=SUMMARY["lit_audit"]["pairs"],
        lit_audit_novel=SUMMARY["lit_audit"]["novel"],
        lit_audit_viruses=SUMMARY["lit_audit"]["viruses"])


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5005)), debug=False)

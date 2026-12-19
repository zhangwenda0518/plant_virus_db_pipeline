#!/usr/bin/env python3
"""
1KP Transcriptome Virus Detection Dashboard
============================================
独立 Dash 应用，挂载于 /onekp/，展示 1,341 个植物转录组样本的病毒组检测结果。

访问: http://localhost:8051/onekp/
"""

import os, sys, pickle, re
from urllib.parse import quote
from flask import Response
import pandas as pd
import numpy as np
import dash
from dash import dcc, html, Input, Output, State, callback, dash_table
import dash_mantine_components as dmc
import plotly.express as px
import plotly.graph_objects as go

# ── 路径设置 ──────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(BASE_DIR, ".cache")
CACHE_FILE = os.path.join(CACHE_DIR, "onekp_data.pkl")
ENRICHED_FILE = os.path.join(CACHE_DIR, "onekp_enriched.pkl")
RESULTS_DIR = BASE_DIR  # data TSVs/CSVs are alongside app
ENC = "utf-16-le"

# ── 加载数据（优先 enriched pickle → 基础 pickle → TSV 直接加载）──
def _load_data():
    """Try enriched pickle first; fall back to basic pickle; then raw TSV."""

    # Try enriched pickle
    if os.path.exists(ENRICHED_FILE):
        try:
            with open(ENRICHED_FILE, "rb") as f:
                cache = pickle.load(f)
            print("Loaded from enriched pickle cache")
            summary = {
                "total_samples_in_run": 1341,
                "infected_samples_raw": int(cache["all_data"]["Sample"].nunique()),
                "infected_samples_hc": int(cache["hc"]["Sample"].nunique()),
                "virus_species_raw": int(cache["all_data"]["Adjusted_Species"].nunique()),
                "virus_species_hc": int(cache["hc"]["Adjusted_Species"].nunique()),
                "records_raw": int(len(cache["all_data"])),
                "records_hc": int(len(cache["hc"])),
                "records_discarded": int(len(cache["discarded"])),
                "pipeline_runtime": "1h 56m 34s",
                "peak_memory_mb": 2069.7,
            }
            return cache["all_data"], cache["hc"], cache["discarded"], summary, cache.get("host_summary", {})
        except Exception as e:
            print(f"Enriched pickle failed ({e}), trying basic...")

    # Try basic pickle
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "rb") as f:
                cache = pickle.load(f)
            print("Loaded from basic pickle cache")
            return cache["all_data"], cache["hc"], cache["discarded"], cache["summary"], {}
        except Exception as e:
            print(f"Basic pickle failed ({e}), loading from TSV...")

    # Fall back to TSV
    raw = pd.read_csv(os.path.join(RESULTS_DIR, "all_viruses.best.summary.tsv"),
                      sep="\t", encoding=ENC, low_memory=False)
    hc = pd.read_csv(os.path.join(RESULTS_DIR, "high_conf.summary.tsv"),
                     sep="\t", encoding=ENC, low_memory=False)
    disc = pd.read_csv(os.path.join(RESULTS_DIR, "high_conf.summary.discarded.tsv"),
                       sep="\t", encoding=ENC, low_memory=False)
    raw["Confidence"] = "Low"
    hc["Confidence"] = "High"
    disc["Confidence"] = "Low"

    # Try to enrich with host metadata
    host_summary = {}
    try:
        links_path = os.path.join(BASE_DIR, "onekp_download_links.csv")
        samples_path = os.path.join(BASE_DIR, "onekp_all_samples.csv")
        if os.path.exists(links_path) and os.path.exists(samples_path):
            import re
            links = pd.read_csv(links_path, encoding=ENC, low_memory=False)
            samples = pd.read_csv(samples_path, encoding=ENC, low_memory=False)
            def _extract_acc(url):
                if pd.isna(url): return None
                m = re.search(r'/([EDS]RR\d+)/', str(url))
                return m.group(1) if m else None
            links["accession"] = links["SRA Download"].apply(_extract_acc)
            acc_to_code = dict(zip(links["accession"], links["Sample Code"]))
            code_to_info = {}
            for _, r in samples.iterrows():
                code = str(r.get("Sample Code", "")).strip()
                if code:
                    code_to_info[code] = {
                        "host_species": str(r.get("Species", "")),
                        "host_clade": str(r.get("Clade", "")),
                        "host_order": str(r.get("Order", "")),
                        "host_family": str(r.get("Family", "")),
                        "host_tissue": str(r.get("Tissue", "")),
                    }
            acc_to_host = {}
            for acc, code in acc_to_code.items():
                if code in code_to_info:
                    acc_to_host[acc] = code_to_info[code]
            for df in [raw, hc, disc]:
                df["host_species"] = df["Sample"].map(lambda x: acc_to_host.get(x, {}).get("host_species", ""))
                df["host_clade"] = df["Sample"].map(lambda x: acc_to_host.get(x, {}).get("host_clade", ""))
                df["host_order"] = df["Sample"].map(lambda x: acc_to_host.get(x, {}).get("host_order", ""))
                df["host_family"] = df["Sample"].map(lambda x: acc_to_host.get(x, {}).get("host_family", ""))
                df["host_tissue"] = df["Sample"].map(lambda x: acc_to_host.get(x, {}).get("host_tissue", ""))
            matched = raw[raw["host_species"] != ""]
            host_summary = {
                "total_host_species": int(matched["host_species"].nunique()),
                "total_host_families": int(matched["host_family"].nunique()),
                "total_host_orders": int(matched["host_order"].nunique()),
                "total_host_clades": int(matched["host_clade"].nunique()),
            }
            print(f"Enriched with host metadata: {len(acc_to_host)} accessions mapped")
    except Exception as e:
        print(f"Host enrichment skipped: {e}")
    summary = {
        "total_samples_in_run": 1341,
        "infected_samples_raw": int(raw["Sample"].nunique()),
        "infected_samples_hc": int(hc["Sample"].nunique()),
        "virus_species_raw": int(raw["Adjusted_Species"].nunique()),
        "virus_species_hc": int(hc["Adjusted_Species"].nunique()),
        "records_raw": int(len(raw)),
        "records_hc": int(len(hc)),
        "records_discarded": int(len(disc)),
        "pipeline_runtime": "1h 56m 34s",
        "peak_memory_mb": 2069.7,
    }
    print(f"Loaded from TSV: {len(raw)} records")
    return raw, hc, disc, summary, host_summary

ALL_DATA, HC_DATA, DISCARDED, SUMMARY, HOST_SUMMARY = _load_data()
HAS_HOST = bool(HOST_SUMMARY)

# ═══════════════════════════════════════════════════════════
# 病毒–宿主关联层（manuscript association layer）
# ═══════════════════════════════════════════════════════════
# 118 条高置信病毒–宿主记录。优先读 results/，兼容早期放在 app 同目录的布局。
ASSOC_FILENAME = "virus_host_full_analysis.csv"
ASSOC_CANDIDATES = [
    os.path.join(BASE_DIR, "results", ASSOC_FILENAME),
    os.path.join(BASE_DIR, ASSOC_FILENAME),
]
ASSOC_SOURCE_COLUMNS = [
    "virus", "host_species", "host_genus", "host_family", "host_clade",
    "host_order", "category", "detail", "db_matched_name", "known_hosts_sample",
    "coverage", "depth", "reads", "tpm",
]
ASSOC_EXPORT_COLUMNS = [
    "virus", "host_species", "host_family", "host_clade", "category",
    "coverage", "depth", "reads", "db_matched_name",
]
# Explorer 深链只支持 ?profile=<ICTV/NCBI 名>（大小写不敏感，未命中时静默忽略）；
# ?virus=<name> 在 src/tools/virus_explorer/app.py 中无解析逻辑，因此不使用。
ASSOC_PROFILE_URL = "/explorer/?profile="


def _load_associations():
    """读取 association CSV；缺失/损坏/空表时退化为空表 + 警告，绝不抛异常。"""
    warnings = []
    for path in ASSOC_CANDIDATES:
        if not os.path.exists(path):
            continue
        df, err = None, None
        for enc in ("utf-8-sig", "utf-8", "latin-1"):
            try:
                df = pd.read_csv(path, encoding=enc, low_memory=False)
                break
            except UnicodeDecodeError as exc:
                err = exc
            except Exception as exc:  # 文件损坏/权限错误
                err = exc
                break
        if df is None:
            warnings.append(f"Could not read {os.path.basename(path)}: {err}")
            continue

        missing = [c for c in ASSOC_SOURCE_COLUMNS if c not in df.columns]
        if missing:
            warnings.append(
                f"{os.path.basename(path)} is missing columns: {', '.join(missing)}"
            )
            for col in missing:
                df[col] = pd.NA
        df = df[ASSOC_SOURCE_COLUMNS].copy()

        text_cols = ("virus", "host_species", "host_genus", "host_family",
                     "host_clade", "host_order", "category", "detail",
                     "db_matched_name", "known_hosts_sample")
        for col in text_cols:
            df[col] = df[col].fillna("").astype(str).str.strip()
        for col in ("coverage", "depth", "reads", "tpm"):
            df[col] = pd.to_numeric(df[col], errors="coerce")

        if df.empty:
            warnings.append(f"{os.path.basename(path)} contains no rows")
        else:
            print(f"Loaded {len(df)} virus-host association records from {path}")
        return df, warnings, os.path.basename(path)

    labels = []
    for p in ASSOC_CANDIDATES:
        try:
            labels.append(os.path.relpath(p, BASE_DIR))
        except ValueError:  # Windows: 跨盘符无法计算相对路径
            labels.append(p)
    warnings.append(
        "Association layer not found (looked for "
        + " and ".join(labels)
        + "). The Associations tab will be empty."
    )
    return pd.DataFrame(columns=ASSOC_SOURCE_COLUMNS), warnings, ""


ASSOC_DF, ASSOC_WARNINGS, ASSOC_SOURCE = _load_associations()
ASSOC_AVAILABLE = not ASSOC_DF.empty
ASSOC_TOTAL = int(len(ASSOC_DF))
_ASSOC_CAT = ASSOC_DF["category"].astype(str)
ASSOC_NOVEL = int((_ASSOC_CAT == "Novel association").sum())
ASSOC_KNOWN = int((_ASSOC_CAT == "Known (host match)").sum())
ASSOC_EXTENDED = int(_ASSOC_CAT.str.startswith("Extended").sum())
ASSOC_CATEGORY_OPTIONS = [
    {"value": c, "label": c}
    for c in sorted(ASSOC_DF["category"].dropna().unique().tolist())
]
ASSOC_FAMILY_OPTIONS = [
    {"value": f, "label": f}
    for f in sorted(ASSOC_DF["host_family"].dropna().unique().tolist())
]

# ── 预计算 ────────────────────────────────────────────

# ── 共享病毒名索引（ICTV / NCBI / 缩写 / 模糊）──
def _load_virus_names():
    try:
        import importlib.util as _ilu
        from pathlib import Path as _P
        for _cand in (_P(__file__).resolve().parent.parent.parent.parent / "virus_names.py",
                      _P("/opt/plant_virus_db/plant_virus_db_pipeline/virus_names.py")):
            if _cand.exists():
                _spec = _ilu.spec_from_file_location("pv_virus_names", _cand)
                _mod = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(_mod)
                return _mod
    except Exception as _e:  # pragma: no cover
        print("virus name index unavailable:", _e)
    return None


_VIRUS_NAMES = _load_virus_names()
_ALIAS_BY_ID = None


def _alias_reverse():
    global _ALIAS_BY_ID
    if _ALIAS_BY_ID is None:
        rev = {}
        if _VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready:
            for k, ids in _VIRUS_NAMES.names.alias.items():
                for i in ids:
                    rev.setdefault(i, []).append(k)
        _ALIAS_BY_ID = rev
    return _ALIAS_BY_ID


def _virus_label(name):
    """下拉标签：物种名后附另一套学名与缩写，使 ICTV/NCBI 两种写法都能搜到。"""
    extra = []
    if _VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready:
        idx = _VIRUS_NAMES.names
        ids = set(idx.ids(name)) or set(idx.resolve(name)[0])
        # 1) 同一物种的另一套学名（ICTV <-> NCBI）
        for i in sorted(ids):
            if 0 <= i < len(idx.canon) and idx.canon[i] != name:
                extra.append(idx.canon[i])
                break
        # 2) 缩写（短、无空格）
        rev = _alias_reverse() if '_alias_reverse' in globals() else _build_alias_reverse()
        abbr = set()
        for i in ids:
            for k in rev.get(i, ()):
                if ' ' not in k and 3 <= len(k) <= 12:
                    abbr.add(k.upper())
        extra.extend(sorted(abbr)[:1])
    label = name + (' · ' + ' · '.join(extra) if extra else '')
    return label


VIRUS_LIST = sorted(ALL_DATA["Adjusted_Species"].dropna().unique().tolist())
VIRUS_OPTIONS = [{"value": v, "label": _virus_label(v)} for v in VIRUS_LIST]

MOL_TYPES = sorted(ALL_DATA["Molecule_type"].dropna().unique().tolist())
MOL_OPTIONS = [{"value": m, "label": m} for m in MOL_TYPES]

# ── 颜色方案 ───────────────────────────────────────────
COLORS = ["#2e86c1", "#e74c3c", "#27ae60", "#f39c12", "#8e44ad",
          "#1abc9c", "#e67e22", "#2980b9", "#c0392b", "#16a085"]
NAV_BG = "#1a5276"

# ── Dash 应用 ──────────────────────────────────────────
app = dash.Dash(
    __name__,
    url_base_pathname="/onekp/",
    external_stylesheets=[],
    title="1KP Virome — PlantVirusDB",
    update_title=None,
)
# 全站统一 AI 悬浮窗（/api/chat 由 nginx 路由到引物服务后端）
app.index_string = '''<!DOCTYPE html>
<html lang="en">
    <head>
        {%metas%}
        <meta name="description" content="OneKP virome dashboard: 1,341 plant transcriptomes, 96 virus species, 118 high-confidence virus–host records (76 novel associations).">
        <link rel="canonical" href="http://39.106.101.94/onekp/">
        <title>{%title%}</title>
        {%favicon%}
        {%css%}
    </head>
    <body>
        <script>
        /* 2026-12-09: 1KP 仅管理员可见（与站内 nav 的 dev-only 同步） */
        fetch('/account/whoami', {credentials: 'same-origin'})
          .then(function (r) { return r.ok ? r.json() : {}; })
          .then(function (d) {
            if (!(d && (d.is_admin || d.role === 'admin'))) {
              location.replace('/account/?error=administrator+required+for+1KP');
            }
          })
          .catch(function () {
            location.replace('/account/?error=administrator+required+for+1KP');
          });
        </script>
        <script>if(!/[?&]embed=1/.test(location.search))document.write('<script src="/lib/site-nav.js?v=14"><\\/script>');</script>
        <script>if(/[?&]embed=1/.test(location.search))document.documentElement.classList.add('pvdb-embed');</script>
        <style>html.pvdb-embed #kp-badges,html.pvdb-embed #kp-hero{display:none!important}</style>
        {%app_entry%}
        <footer>
            {%config%}
            {%scripts%}
            {%renderer%}
        </footer>
        <script>if(!/[?&]embed=1/.test(location.search))document.write('<script src="/lib/ai-assistant.js?v=11" data-context="onekp" defer><\\/script>');</script>
    </body>
</html>'''
server = app.server


@server.route("/onekp/associations.csv")
def _onekp_assoc_csv():
    """下载完整 118 条 OneKP 病毒—寄主关联表（表格内的筛选在浏览器端完成）。"""
    return Response(
        ASSOC_DF.to_csv(index=False),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=onekp_virus_host_associations.csv"},
    )


# ═══════════════════════════════════════════════════════════
# 布局
# ═══════════════════════════════════════════════════════════

def make_kpi_card(label, value, color="#2e86c1", subtitle=""):
    return dmc.Card(
        withBorder=True, shadow="sm", p="md", radius="md",
        style={"textAlign": "center", "minWidth": "140px"},
        children=[
            dmc.Text(str(value), size="xl", fw=700, c=color),
            dmc.Text(label, size="xs", c="dimmed"),
            dmc.Text(subtitle, size="xs", c="dimmed", mt=2) if subtitle else None,
        ],
    )


# ── Associations 标签页构件 ──────────────────────────────

def _assoc_md_cell(name):
    """Virus 单元格 → Markdown 链接到 Explorer 的 Virus Profile 深链。"""
    label = str(name).replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
    return f"[{label}]({ASSOC_PROFILE_URL}{quote(str(name))})"


def _assoc_num(value, ndigits):
    """NaN/None → None（表格留空），否则保留 ndigits 位小数。"""
    if value is None or pd.isna(value):
        return None
    try:
        return round(float(value), ndigits)
    except (TypeError, ValueError):
        return None


def _assoc_int(value):
    """NaN/None → None，否则取整（reads 计数用）。"""
    if value is None or pd.isna(value):
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _filter_assoc(categories=None, families=None, search=None):
    """按标签页筛选器过滤 association 表。"""
    df = ASSOC_DF
    if categories:
        df = df[df["category"].isin(categories)]
    if families:
        df = df[df["host_family"].isin(families)]
    if search and str(search).strip():
        q = str(search).strip()
        ql = q.lower()
        match = (
            df["virus"].astype(str).str.lower().str.contains(ql, regex=False)
            | df["db_matched_name"].astype(str).str.lower().str.contains(ql, regex=False)
        )
        # ICTV / NCBI / 缩写互查 + 拼写容错：先把查询解析到规范物种，
        # 再按同一物种匹配行；仍未命中时对唯一病毒名做模糊匹配。
        if _VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready:
            idx = _VIRUS_NAMES.names
            want = set(idx.resolve(q)[0])
            if want:
                match = match | df["virus"].astype(str).map(
                    lambda v: bool(want.intersection(idx.ids(v))))
            if not match.any():
                uniq = df["virus"].dropna().astype(str).unique()
                hit = [v for v in uniq if idx.matches(q, v)][:200]
                if hit:
                    match = match | df["virus"].isin(hit)
        df = df[match]
    return df


def _assoc_table(df):
    """构造 association DataTable（原生排序 + 列筛选）。"""
    rows = []
    for _, r in df.iterrows():
        rows.append({
            "virus": _assoc_md_cell(r["virus"]),
            "host_species": r["host_species"],
            "host_family": r["host_family"],
            "host_clade": r["host_clade"],
            "category": r["category"],
            "coverage": _assoc_num(r["coverage"], 2),
            "depth": _assoc_num(r["depth"], 2),
            "reads": _assoc_int(r["reads"]),
            "db_matched_name": r["db_matched_name"],
        })

    columns = [
        {"name": "Virus", "id": "virus", "presentation": "markdown"},
        {"name": "Host species", "id": "host_species"},
        {"name": "Host family", "id": "host_family"},
        {"name": "Host clade", "id": "host_clade"},
        {"name": "Category", "id": "category"},
        {"name": "Coverage %", "id": "coverage", "type": "numeric"},
        {"name": "Depth", "id": "depth", "type": "numeric"},
        {"name": "Reads", "id": "reads", "type": "numeric"},
        {"name": "DB matched name", "id": "db_matched_name"},
    ]

    return dash_table.DataTable(
        id="assoc-table",
        data=rows,
        columns=columns,
        page_size=25,
        page_action="native",
        sort_action="native",
        filter_action="native",
        style_table={"overflowX": "auto", "minWidth": "100%"},
        style_cell={
            "fontSize": "12px", "padding": "6px 8px", "textAlign": "left",
            "fontFamily": "Inter, sans-serif", "minWidth": "90px",
            "maxWidth": "320px", "overflow": "hidden", "textOverflow": "ellipsis",
        },
        style_header={"backgroundColor": "#f1f3f5", "fontWeight": "bold", "fontSize": "12px"},
        style_data_conditional=[
            {
                "if": {"filter_query": '{category} = "Novel association"', "column_id": "category"},
                "backgroundColor": "rgba(231,76,60,0.10)", "color": "#c0392b", "fontWeight": 600,
            },
            {
                "if": {"filter_query": '{category} = "Known (host match)"', "column_id": "category"},
                "backgroundColor": "rgba(39,174,96,0.12)", "color": "#1e8449", "fontWeight": 600,
            },
            {
                "if": {"filter_query": '{category} contains "Extended"', "column_id": "category"},
                "backgroundColor": "rgba(243,156,18,0.14)", "color": "#b9770e", "fontWeight": 600,
            },
        ],
    )


def build_associations_tab():
    """Associations 标签页：KPI + 筛选器 + 可排序表 + CSV 下载。"""
    notices = []
    if ASSOC_WARNINGS:
        notices.append(
            dmc.Alert(
                children=" ".join(ASSOC_WARNINGS),
                title="Association data degraded",
                color="yellow", radius="md", mb="md",
            )
        )
    if ASSOC_AVAILABLE:
        notices.append(
            dmc.Text(
                (
                    f"Manuscript association layer: {ASSOC_TOTAL} high-confidence virus–host records "
                    f"({ASSOC_NOVEL} novel, {ASSOC_KNOWN} known, {ASSOC_EXTENDED} extended). "
                    "Click a virus name to open its Explorer profile (deep link ?profile=<name>)."
                ),
                size="xs", c="dimmed", mb="sm",
            )
        )

    return [
        *notices,

        # ── KPI 行 ──
        dmc.SimpleGrid(
            cols={"base": 2, "sm": 4},
            spacing="md",
            mb="md",
            children=[
                make_kpi_card("Association records", f"{ASSOC_TOTAL:,}", "#2e86c1", "virus–host pairs"),
                make_kpi_card("Novel", f"{ASSOC_NOVEL:,}", "#e74c3c", "host outside known range"),
                make_kpi_card("Known", f"{ASSOC_KNOWN:,}", "#27ae60", "host matches DB record"),
                make_kpi_card("Extended", f"{ASSOC_EXTENDED:,}", "#f39c12", "same genus / family"),
            ],
        ),

        # ── 筛选器 + 下载 ──
        dmc.Paper(
            withBorder=True, shadow="xs", p="sm", radius="md", mb="md",
            children=dmc.Group(
                gap="md", align="flex-end", wrap="wrap",
                children=[
                    dmc.MultiSelect(
                        id="assoc-category",
                        label="Category",
                        data=ASSOC_CATEGORY_OPTIONS,
                        placeholder="All categories",
                        searchable=True, clearable=True,
                        style={"minWidth": 260},
                        nothingFoundMessage="No matching category",
                    ),
                    dmc.MultiSelect(
                        id="assoc-family",
                        label="Host family",
                        data=ASSOC_FAMILY_OPTIONS,
                        placeholder="All families",
                        searchable=True, clearable=True,
                        style={"minWidth": 260},
                        nothingFoundMessage="No matching family",
                    ),
                    dmc.TextInput(
                        id="assoc-virus-search",
                        label="Virus search",
                        placeholder="e.g. cucumber mosaic",
                        style={"minWidth": 260},
                    ),
                    html.A(
                        "⬇ Download CSV",
                        href="/onekp/associations.csv",
                        download="onekp_virus_host_associations.csv",
                        style={
                            "display": "inline-flex", "alignItems": "center",
                            "padding": "7px 16px", "borderRadius": "6px",
                            "background": "#228be6", "color": "#fff",
                            "fontSize": "13px", "fontWeight": 600,
                            "textDecoration": "none", "whiteSpace": "nowrap",
                        },
                    ),
                ],
            ),
        ),

        # ── 关联表 ──
        dmc.Paper(
            withBorder=True, shadow="xs", p="md", radius="md", mb="md",
            children=[
                dmc.Group(
                    justify="space-between", align="center", mb="sm",
                    children=[
                        dmc.Title("Virus–Host Associations", order=5),
                        dmc.Text(
                            id="assoc-result-count",
                            children=f"{ASSOC_TOTAL} of {ASSOC_TOTAL} records",
                            size="xs", c="dimmed",
                        ),
                    ],
                ),
                dmc.Text(
                    "Sortable, filterable table of the manuscript association layer "
                    "(coverage ≥50%, depth ≥5x). Category reflects host-range evidence: "
                    "Novel = host outside the known host range; Known = host matches the DB record; "
                    "Extended = same host genus or family.",
                    size="xs", c="dimmed", mb="sm",
                ),
                dcc.Loading(
                    type="cube", color="#2e86c1",
                    children=html.Div(
                        id="assoc-table-container",
                        children=_assoc_table(ASSOC_DF),
                        style={"overflowX": "auto"},
                    ),
                ),
            ],
        ),
    ]

app.layout = dmc.MantineProvider(
    theme={"fontFamily": "Inter, -apple-system, sans-serif", "primaryColor": "blue"},
    children=[
        dcc.Store(id="confidence-mode", data="high"),  # high / all

        # ── 导航栏 ──
        dmc.AppShell(
            padding="md",
            children=[
                html.Div(
                    id="kp-badges",
                    children=dmc.Group(
                        justify="flex-end", gap="xs",
                        children=[
                            dmc.Badge("1,341 samples", color="gray", variant="filled"),
                            dmc.Badge(f"{SUMMARY['virus_species_raw']} virus species", color="blue", variant="filled"),
                            dmc.Badge("1KP Project", color="green", variant="light"),
                        ]
                    ),
                    style={"padding": "2px 6px 8px 0"},
                ),
                dmc.AppShellMain(children=[

                    # ── Hero 区（?embed=1 嵌入态下隐藏，见 index_string 内 CSS）──
                    dmc.Paper(
                        id="kp-hero",
                        withBorder=True, shadow="sm", p="lg", radius="md", mb="md",
                        style={"background": f"linear-gradient(135deg, {NAV_BG}, #2e86c1)"},
                        children=[
                            # 唯一 H1（size="h2" 保持原视觉字号不变）
                            dmc.Title("1KP Transcriptome — Plant Virome Survey", order=1, size="h2", c="white", mb="xs"),
                            dmc.Text(
                                "Virus detection across 1,341 plant transcriptomes from the One Thousand Plant Transcriptomes (1KP) Initiative. "
                                "Powered by MMPV-RNA pipeline: Salmon pseudoalignment → species-level virus identification → high-confidence filtering.",
                                size="sm", c="rgba(255,255,255,0.85)", style={"maxWidth": "900px", "lineHeight": 1.6},
                            ),
                            dmc.Space(h="sm"),
                            dmc.Text(
                                f"Pipeline runtime: {SUMMARY['pipeline_runtime']} · Peak memory: {SUMMARY['peak_memory_mb']:.0f} MB",
                                size="xs", c="rgba(255,255,255,0.6)",
                            ),
                        ],
                    ),

                    # ── KPI 行 ──
                    dmc.SimpleGrid(
                        cols={"base": 2, "sm": 3, "md": 6},
                        spacing="md",
                        mb="md",
                        children=[
                            make_kpi_card("Total Samples", f"{SUMMARY['total_samples_in_run']:,}", "#2e86c1"),
                            make_kpi_card("Infected Samples", str(SUMMARY['infected_samples_raw']), "#e74c3c"),
                            make_kpi_card("Virus Species", str(SUMMARY['virus_species_raw']), "#27ae60"),
                            make_kpi_card("High-Confidence", str(SUMMARY['records_hc']), "#f39c12"),
                            make_kpi_card("Filtered Out", str(SUMMARY['records_discarded']), "#8e44ad", "cov<50% or depth<5x"),
                            make_kpi_card("HC Samples", str(SUMMARY['infected_samples_hc']), "#1abc9c", "≥1 high-conf hit"),
                        ],
                    ),

                    # ── Host diversity KPI (if enriched data available) ──
                    dmc.SimpleGrid(
                        cols={"base": 2, "sm": 3, "md": 4},
                        spacing="md",
                        mb="md",
                        id="host-kpi-row",
                        children=[
                            make_kpi_card("Host Species", str(HOST_SUMMARY.get("total_host_species", "—")), "#e67e22"),
                            make_kpi_card("Host Families", str(HOST_SUMMARY.get("total_host_families", "—")), "#d35400"),
                            make_kpi_card("Host Orders", str(HOST_SUMMARY.get("total_host_orders", "—")), "#c0392b"),
                            make_kpi_card("Host Clades", str(HOST_SUMMARY.get("total_host_clades", "—")), "#8e44ad"),
                        ],
                    ) if HAS_HOST else None,

                    # ── 主标签页：Overview / Associations ──
                    dmc.Tabs(
                        id="main-tabs",
                        value="overview",
                        color="blue",
                        keepMounted=True,
                        children=[
                            dmc.TabsList([
                                dmc.TabsTab("Overview", value="overview"),
                                dmc.TabsTab("Virus–Host Associations", value="assoc"),
                            ]),
                            dmc.TabsPanel(
                                value="overview", keepMounted=True,
                                children=[

                    # ── 置信度切换 + 病毒筛选 ──
                    dmc.Paper(
                        withBorder=True, shadow="xs", p="sm", radius="md", mb="md",
                        children=dmc.Group(
                            gap="md", align="center",
                            children=[
                                dmc.Text("Confidence:", size="sm", fw=600),
                                dmc.SegmentedControl(
                                    id="conf-toggle",
                                    value="high",
                                    data=[
                                        {"value": "high", "label": f"High-Confidence ({SUMMARY['records_hc']})"},
                                        {"value": "all", "label": f"All Detections ({SUMMARY['records_raw']})"},
                                    ],
                                ),
                                dmc.Text("Virus filter:", size="sm", fw=600, ml="lg"),
                                dmc.MultiSelect(
                                    id="virus-select",
                                    data=VIRUS_OPTIONS,
                                    placeholder="All species",
                                    searchable=True,
                                    clearable=True,
                                    style={"minWidth": 320},
                                    nothingFoundMessage="No matching virus",
                                ),
                            ],
                        ),
                    ),

                    # ── 图表网格 ──
                    dmc.SimpleGrid(
                        cols={"base": 1, "md": 2},
                        spacing="md",
                        mb="md",
                        children=[

                            # 病毒发生率排名
                            dmc.Paper(
                                withBorder=True, shadow="xs", p="md", radius="md",
                                children=[
                                    dmc.Title("Virus Prevalence (Top 15)", order=5, mb="xs"),
                                    dmc.Text("Number of infected samples per virus species",
                                             size="xs", c="dimmed", mb="sm"),
                                    dcc.Loading(
                                        type="cube", color="#2e86c1",
                                        children=dcc.Graph(
                                            id="chart-prevalence",
                                            config={"displayModeBar": False},
                                            style={"height": "400px"},
                                        ),
                                    ),
                                ],
                            ),

                            # 覆盖度 vs 深度散点图
                            dmc.Paper(
                                withBorder=True, shadow="xs", p="md", radius="md",
                                children=[
                                    dmc.Title("Coverage vs Depth", order=5, mb="xs"),
                                    dmc.Text("Each point = one virus detection. High-conf threshold: cov≥50%, depth≥5x.",
                                             size="xs", c="dimmed", mb="sm"),
                                    dcc.Loading(
                                        type="cube", color="#2e86c1",
                                        children=dcc.Graph(
                                            id="chart-cov-depth",
                                            config={"displayModeBar": False},
                                            style={"height": "400px"},
                                        ),
                                    ),
                                ],
                            ),
                        ],
                    ),

                    dmc.SimpleGrid(
                        cols={"base": 1, "md": 2},
                        spacing="md",
                        mb="md",
                        children=[

                            # 分子类型分布
                            dmc.Paper(
                                withBorder=True, shadow="xs", p="md", radius="md",
                                children=[
                                    dmc.Title("Molecule Type Distribution", order=5, mb="xs"),
                                    dcc.Loading(
                                        type="cube", color="#2e86c1",
                                        children=dcc.Graph(
                                            id="chart-moltype",
                                            config={"displayModeBar": False},
                                            style={"height": "360px"},
                                        ),
                                    ),
                                ],
                            ),

                            # 覆盖度直方图
                            dmc.Paper(
                                withBorder=True, shadow="xs", p="md", radius="md",
                                children=[
                                    dmc.Title("Genome Coverage Distribution", order=5, mb="xs"),
                                    dmc.Text("Red dashed line = 50% high-confidence threshold",
                                             size="xs", c="dimmed", mb="sm"),
                                    dcc.Loading(
                                        type="cube", color="#2e86c1",
                                        children=dcc.Graph(
                                            id="chart-coverage-hist",
                                            config={"displayModeBar": False},
                                            style={"height": "360px"},
                                        ),
                                    ),
                                ],
                            ),
                        ],
                    ),

                    # ── 宿主-病毒关联 (enriched data only) ──
                    dmc.SimpleGrid(
                        cols={"base": 1, "md": 2},
                        spacing="md",
                        mb="md",
                        id="host-charts-row1",
                        children=[
                            dmc.Paper(
                                withBorder=True, shadow="xs", p="md", radius="md",
                                children=[
                                    dmc.Title("Virus × Host Family Heatmap", order=5, mb="xs"),
                                    dmc.Text("Top 12 viruses vs Top 10 host families. Color = infected samples.",
                                             size="xs", c="dimmed", mb="sm"),
                                    dcc.Loading(
                                        type="cube", color="#2e86c1",
                                        children=dcc.Graph(
                                            id="chart-virus-host-heatmap",
                                            config={"displayModeBar": False},
                                            style={"height": "420px"},
                                        ),
                                    ),
                                ],
                            ),
                            dmc.Paper(
                                withBorder=True, shadow="xs", p="md", radius="md",
                                children=[
                                    dmc.Title("Tissue Type Distribution (Infected Samples)", order=5, mb="xs"),
                                    dmc.Text("Plant tissue types from virus-positive transcriptomes",
                                             size="xs", c="dimmed", mb="sm"),
                                    dcc.Loading(
                                        type="cube", color="#2e86c1",
                                        children=dcc.Graph(
                                            id="chart-tissue-dist",
                                            config={"displayModeBar": False},
                                            style={"height": "420px"},
                                        ),
                                    ),
                                ],
                            ),
                        ],
                    ) if HAS_HOST else None,

                    dmc.SimpleGrid(
                        cols={"base": 1, "md": 2},
                        spacing="md",
                        mb="md",
                        id="host-charts-row2",
                        children=[
                            dmc.Paper(
                                withBorder=True, shadow="xs", p="md", radius="md",
                                children=[
                                    dmc.Title("Virus Species per Host Clade", order=5, mb="xs"),
                                    dmc.Text("Unique virus species detected in each plant evolutionary clade",
                                             size="xs", c="dimmed", mb="sm"),
                                    dcc.Loading(
                                        type="cube", color="#2e86c1",
                                        children=dcc.Graph(
                                            id="chart-clade-virus",
                                            config={"displayModeBar": False},
                                            style={"height": "380px"},
                                        ),
                                    ),
                                ],
                            ),
                            dmc.Paper(
                                withBorder=True, shadow="xs", p="md", radius="md",
                                children=[
                                    dmc.Title("Infected Samples per Host Family", order=5, mb="xs"),
                                    dmc.Text("Plant families ranked by number of virus-positive samples",
                                             size="xs", c="dimmed", mb="sm"),
                                    dcc.Loading(
                                        type="cube", color="#2e86c1",
                                        children=dcc.Graph(
                                            id="chart-host-family",
                                            config={"displayModeBar": False},
                                            style={"height": "380px"},
                                        ),
                                    ),
                                ],
                            ),
                        ],
                    ) if HAS_HOST else None,

                    # ── 数据表 ──
                    dmc.Paper(
                        withBorder=True, shadow="xs", p="md", radius="md", mb="md",
                        children=[
                            dmc.Title("Detection Records", order=5, mb="sm"),
                            dmc.Text(
                                "Sortable, filterable table. High-confidence records meet coverage ≥50%, depth ≥5x, reads ≥100.",
                                size="xs", c="dimmed", mb="sm",
                            ),
                            dcc.Loading(
                                type="cube", color="#2e86c1",
                                children=html.Div(
                                    id="records-table-container",
                                    style={"overflowX": "auto"},
                                ),
                            ),
                        ],
                    ),

                                ],  # end Overview panel children
                            ),      # end Overview TabsPanel
                            dmc.TabsPanel(
                                value="assoc", keepMounted=True,
                                children=build_associations_tab(),
                            ),
                        ],  # end Tabs children
                    ),      # end Tabs

                    # ── Footer ──
                    dmc.Center(
                        mt="lg",
                        children=dmc.Text(
                            "1KP Virome Dashboard · PlantVirusDB · MMPV-RNA Pipeline · Data generated 2026-07-25",
                            size="xs", c="dimmed",
                        ),
                    ),

                ]),  # end AppShellMain
            ],
        ),  # end AppShell
    ],
)

# ═══════════════════════════════════════════════════════════
# 回调
# ═══════════════════════════════════════════════════════════

def _get_filtered_df(conf_mode, virus_filter):
    """根据置信度模式和病毒筛选返回 DataFrame"""
    if conf_mode == "high":
        df = HC_DATA.copy()
    else:
        df = ALL_DATA.copy()

    if virus_filter:
        df = df[df["Adjusted_Species"].isin(virus_filter)]

    return df


@callback(
    Output("chart-prevalence", "figure"),
    Input("conf-toggle", "value"),
    Input("virus-select", "value"),
)
def update_prevalence(conf_mode, virus_filter):
    df = _get_filtered_df(conf_mode, virus_filter)
    vc = df.groupby("Adjusted_Species")["Sample"].nunique().sort_values(ascending=True).tail(15)
    if vc.empty:
        return go.Figure()
    fig = go.Figure(go.Bar(
        x=vc.values, y=vc.index, orientation="h",
        marker=dict(
            color=vc.values, colorscale="Blues", showscale=False,
            line=dict(color="rgba(0,0,0,0.1)", width=0.5),
        ),
        text=vc.values, textposition="outside",
        hovertemplate="%{y}<br>Samples: %{x}<extra></extra>",
    ))
    fig.update_layout(
        margin=dict(l=8, r=30, t=4, b=4),
        xaxis_title="Infected Samples",
        yaxis=dict(tickfont=dict(size=11)),
        plot_bgcolor="white",
        bargap=0.3,
    )
    return fig


@callback(
    Output("chart-cov-depth", "figure"),
    Input("conf-toggle", "value"),
    Input("virus-select", "value"),
)
def update_cov_depth(conf_mode, virus_filter):
    if conf_mode == "high":
        df = ALL_DATA.copy()
        df["Confidence"] = pd.Series(df.index.isin(HC_DATA.index)).map({True: "High", False: "Low"})
    else:
        df = ALL_DATA.copy()
        df["Confidence"] = "All"

    if virus_filter:
        df = df[df["Adjusted_Species"].isin(virus_filter)]

    if df.empty:
        return go.Figure()

    color_map = {"High": "#27ae60", "Low": "#e74c3c", "All": "#2e86c1"}

    fig = go.Figure()
    for conf, color in [("High", "#27ae60"), ("Low", "#e74c3c")]:
        sub = df[df["Confidence"] == conf]
        if not sub.empty:
            fig.add_trace(go.Scatter(
                x=sub["Rep_Coverage(%)"],
                y=sub["Rep_MeanDepth"].clip(upper=10000),
                mode="markers",
                name=conf,
                marker=dict(size=7, opacity=0.65, color=color,
                            line=dict(width=0.5, color="rgba(0,0,0,0.15)")),
                text=sub["Adjusted_Species"],
                hovertemplate="%{text}<br>Coverage: %{x:.1f}%<br>Depth: %{y:.1f}x<extra></extra>",
            ))

    # 阈值线
    fig.add_vline(x=50, line_dash="dash", line_color="gray", opacity=0.5,
                  annotation_text="cov=50%", annotation_position="top")
    fig.add_hline(y=5, line_dash="dash", line_color="gray", opacity=0.5,
                  annotation_text="depth=5x", annotation_position="right")

    fig.update_layout(
        margin=dict(l=8, r=8, t=4, b=4),
        xaxis_title="Genome Coverage (%)",
        yaxis_title="Mean Depth (×)",
        yaxis_type="log",
        plot_bgcolor="white",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig


@callback(
    Output("chart-moltype", "figure"),
    Input("conf-toggle", "value"),
    Input("virus-select", "value"),
)
def update_moltype(conf_mode, virus_filter):
    df = _get_filtered_df(conf_mode, virus_filter)
    mc = df["Molecule_type"].value_counts()
    if mc.empty:
        return go.Figure()
    fig = go.Figure(go.Pie(
        labels=mc.index, values=mc.values,
        hole=0.45,
        marker=dict(colors=COLORS[:len(mc)]),
        textinfo="label+percent",
        textfont=dict(size=11),
    ))
    fig.update_layout(
        margin=dict(l=8, r=8, t=4, b=4),
        plot_bgcolor="white",
        showlegend=False,
    )
    return fig


@callback(
    Output("chart-coverage-hist", "figure"),
    Input("conf-toggle", "value"),
    Input("virus-select", "value"),
)
def update_coverage_hist(conf_mode, virus_filter):
    if conf_mode == "high":
        df = ALL_DATA.copy()
        df["Confidence"] = pd.Series(df.index.isin(HC_DATA.index)).map({True: "High", False: "Low"})
    else:
        df = ALL_DATA.copy()
        df["Confidence"] = "All"

    if virus_filter:
        df = df[df["Adjusted_Species"].isin(virus_filter)]

    if df.empty:
        return go.Figure()

    fig = go.Figure()
    for conf, color in [("High", "#27ae60"), ("Low", "#e74c3c")]:
        sub = df[df["Confidence"] == conf]
        if not sub.empty:
            fig.add_trace(go.Histogram(
                x=sub["Rep_Coverage(%)"], name=conf,
                marker_color=color, opacity=0.7,
                xbins=dict(start=0, end=100, size=10),
            ))

    fig.add_vline(x=50, line_dash="dash", line_color="gray", line_width=1.5,
                  annotation_text="50% threshold", annotation_position="top right")

    fig.update_layout(
        margin=dict(l=8, r=8, t=4, b=4),
        xaxis_title="Genome Coverage (%)",
        yaxis_title="Count",
        plot_bgcolor="white",
        barmode="overlay",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig


@callback(
    Output("records-table-container", "children"),
    Input("conf-toggle", "value"),
    Input("virus-select", "value"),
)
def update_table(conf_mode, virus_filter):
    df = _get_filtered_df(conf_mode, virus_filter)

    display_cols = {
        "Sample": "Sample",
        "host_species": "Host Species",
        "host_clade": "Host Clade",
        "host_family": "Host Family",
        "host_order": "Host Order",
        "host_tissue": "Tissue",
        "Adjusted_Species": "Virus Species",
        "Rep_Coverage(%)": "Coverage %",
        "Rep_MeanDepth": "Mean Depth",
        "Asm_EM_Reads": "EM Reads",
        "Asm_TPM": "TPM",
        "Asm_Rel_Abund(%)": "Rel Abund %",
        "Molecule_type": "Molecule Type",
        "Rep_Length": "Ref Length",
        "Avg_Read_ANI": "Avg ANI",
        "Predicted_Support": "Support",
    }
    available = [k for k in display_cols if k in df.columns]

    table = dash_table.DataTable(
        data=df[available].to_dict("records"),
        columns=[{"name": display_cols.get(c, c), "id": c} for c in available],
        page_size=50,
        page_action="native",
        sort_action="native",
        filter_action="native",
        style_table={"overflowX": "auto", "minWidth": "100%"},
        style_cell={
            "fontSize": "12px", "padding": "6px 8px", "textAlign": "left",
            "fontFamily": "Inter, sans-serif", "minWidth": "80px",
        },
        style_header={"backgroundColor": "#f1f3f5", "fontWeight": "bold", "fontSize": "12px"},
        style_data_conditional=[
            {
                "if": {"filter_query": "{Rep_Coverage(%)} >= 50 && {Rep_MeanDepth} >= 5"},
                "backgroundColor": "rgba(39,174,96,0.06)",
            },
        ],
    )
    return table


# ── Host-aware chart callbacks ──
@callback(
    Output("chart-clade-virus", "figure"),
    Input("conf-toggle", "value"),
    Input("virus-select", "value"),
)
def update_clade_virus(conf_mode, virus_filter):
    df = _get_filtered_df(conf_mode, virus_filter)
    if "host_clade" not in df.columns or df["host_clade"].eq("").all():
        return go.Figure()
    cv = df.groupby("host_clade")["Adjusted_Species"].nunique().sort_values(ascending=True).tail(15)
    if cv.empty:
        return go.Figure()
    fig = go.Figure(go.Bar(
        x=cv.values, y=cv.index, orientation="h",
        marker=dict(color=cv.values, colorscale="Oranges", showscale=False,
                    line=dict(color="rgba(0,0,0,0.1)", width=0.5)),
        text=cv.values, textposition="outside",
        hovertemplate="%{y}<br>Virus species: %{x}<extra></extra>",
    ))
    fig.update_layout(
        margin=dict(l=8, r=30, t=4, b=4),
        xaxis_title="Unique Virus Species Detected",
        plot_bgcolor="white", bargap=0.3,
    )
    return fig


@callback(
    Output("chart-host-family", "figure"),
    Input("conf-toggle", "value"),
    Input("virus-select", "value"),
)
def update_host_family(conf_mode, virus_filter):
    df = _get_filtered_df(conf_mode, virus_filter)
    if "host_family" not in df.columns or df["host_family"].eq("").all():
        return go.Figure()
    fc = df.groupby("host_family")["Sample"].nunique().sort_values(ascending=True).tail(15)
    if fc.empty:
        return go.Figure()
    fig = go.Figure(go.Bar(
        x=fc.values, y=fc.index, orientation="h",
        marker=dict(color=fc.values, colorscale="Reds", showscale=False,
                    line=dict(color="rgba(0,0,0,0.1)", width=0.5)),
        text=fc.values, textposition="outside",
        hovertemplate="%{y}<br>Infected samples: %{x}<extra></extra>",
    ))
    fig.update_layout(
        margin=dict(l=8, r=30, t=4, b=4),
        xaxis_title="Virus-Positive Samples",
        plot_bgcolor="white", bargap=0.3,
    )
    return fig


@callback(
    Output("chart-virus-host-heatmap", "figure"),
    Input("conf-toggle", "value"),
    Input("virus-select", "value"),
)
def update_virus_host_heatmap(conf_mode, virus_filter):
    df = _get_filtered_df(conf_mode, virus_filter)
    if "host_family" not in df.columns or df["host_family"].eq("").all():
        return go.Figure()
    # Top 12 viruses × Top 10 host families
    top_v = df.groupby("Adjusted_Species")["Sample"].nunique().nlargest(12).index
    top_f = df.groupby("host_family")["Sample"].nunique().nlargest(10).index
    sub = df[df["Adjusted_Species"].isin(top_v) & df["host_family"].isin(top_f)]
    if sub.empty:
        return go.Figure()
    mat = sub.pivot_table(index="Adjusted_Species", columns="host_family",
                          values="Sample", aggfunc="nunique", fill_value=0)
    fig = go.Figure(go.Heatmap(
        z=mat.values, x=mat.columns.tolist(), y=mat.index.tolist(),
        colorscale="YlOrRd", text=mat.values, texttemplate="%{text}",
        hovertemplate="Virus: %{y}<br>Family: %{x}<br>Samples: %{z}<extra></extra>",
        colorbar=dict(title="Samples", thickness=12),
    ))
    fig.update_layout(
        margin=dict(l=8, r=8, t=4, b=8),
        xaxis=dict(tickfont=dict(size=9), tickangle=30),
        yaxis=dict(tickfont=dict(size=10)),
        plot_bgcolor="white",
    )
    return fig


@callback(
    Output("chart-tissue-dist", "figure"),
    Input("conf-toggle", "value"),
    Input("virus-select", "value"),
)
def update_tissue_dist(conf_mode, virus_filter):
    df = _get_filtered_df(conf_mode, virus_filter)
    if "host_tissue" not in df.columns or df["host_tissue"].eq("").all():
        return go.Figure()
    # Normalize tissue names
    def simplify_tissue(t):
        t = str(t).strip().lower()
        if "leaf" in t or "leaves" in t:
            return "Leaf / Leaves"
        if "algal" in t or "algae" in t:
            return "Algal Cells"
        if "flower" in t or "floral" in t or "bud" in t:
            return "Flower / Bud"
        if "root" in t:
            return "Root"
        if "shoot" in t or "stem" in t:
            return "Shoot / Stem"
        if "fruit" in t:
            return "Fruit"
        if "seed" in t:
            return "Seed / Seedling"
        if "gametophyte" in t:
            return "Gametophyte"
        if "whole plant" in t or "whole shoot" in t:
            return "Whole Plant/Shoot"
        if "sporo" in t:
            return "Sporophyte"
        return "Other"
    df["tissue_cat"] = df["host_tissue"].apply(simplify_tissue)
    tc = df.groupby("tissue_cat")["Sample"].nunique().sort_values(ascending=True)
    if tc.empty:
        return go.Figure()
    fig = go.Figure(go.Bar(
        x=tc.values, y=tc.index, orientation="h",
        marker=dict(color=tc.values, colorscale="Greens", showscale=False,
                    line=dict(color="rgba(0,0,0,0.1)", width=0.5)),
        text=tc.values, textposition="outside",
        hovertemplate="%{y}<br>Samples: %{x}<extra></extra>",
    ))
    fig.update_layout(
        margin=dict(l=8, r=30, t=4, b=4),
        xaxis_title="Infected Samples",
        plot_bgcolor="white", bargap=0.3,
    )
    return fig


# ═══════════════════════════════════════════════════════════
# Associations 回调（ID 统一 assoc- 前缀，独立于置信度模式）
# ═══════════════════════════════════════════════════════════

@callback(
    Output("assoc-table-container", "children"),
    Output("assoc-result-count", "children"),
    Input("assoc-category", "value"),
    Input("assoc-family", "value"),
    Input("assoc-virus-search", "value"),
)
def update_assoc_table(categories, families, search):
    df = _filter_assoc(categories, families, search)
    return _assoc_table(df), f"{len(df)} of {ASSOC_TOTAL} records"


_MD_LINK_RE = re.compile(r"^\[(.*)\]\((.*)\)$")


def _strip_md_link(value):
    """把表格里的 Markdown 链接还原为纯文本，供 CSV 导出。"""
    s = str(value)
    m = _MD_LINK_RE.match(s)
    if not m:
        return s
    return m.group(1).replace("\\[", "[").replace("\\]", "]").replace("\\\\", "\\")


def _assoc_export_df(categories, families, search, virtual_data):
    """导出当前可见表（含列内原生筛选）；无可见数据时回退到筛选器结果。"""
    if virtual_data:
        df = pd.DataFrame(virtual_data)
        for col in ASSOC_EXPORT_COLUMNS:
            if col not in df.columns:
                df[col] = None
        df = df[ASSOC_EXPORT_COLUMNS].copy()
        df["virus"] = df["virus"].map(_strip_md_link)
    else:
        df = _filter_assoc(categories, families, search)[ASSOC_EXPORT_COLUMNS].copy()
    df["reads"] = df["reads"].map(_assoc_int)
    return df


# ═══════════════════════════════════════════════════════════
# 启动
# ═══════════════════════════════════════════════════════════

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8051))
    print(f"1KP Virome Dashboard → http://localhost:{port}/onekp/")
    app.run(debug=False, host="127.0.0.1", port=port, dev_tools_ui=False)

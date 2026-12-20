# -*- coding: utf-8 -*-
"""Build the RAG benchmark dashboard (self-contained ECharts HTML) + paper PNGs.

Reads every eval/*.json produced by the retrieval / multihop / e2e evaluations
and renders:
  eval/benchmark_dashboard.html  (interactive, inline ECharts, zero CDN)
  eval/figs/*.png                (matplotlib, paper/README ready)

    python src/knowledge/rag/build_benchmark_dashboard.py
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVAL = ROOT / "src/knowledge/rag" / "eval"
FIGS = EVAL / "figs"
FIGS.mkdir(exist_ok=True)
ECHARTS_SRC = ROOT / "src/knowledge/rag" / "eval" / "figs" / "_echarts.min.js"


def jload(name: str):
    p = EVAL / name
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def summaries_of(doc):
    if doc is None:
        return []
    s = doc.get("summary")
    if isinstance(s, dict):
        return [s]
    return list(s or [])


# ── gather data ──────────────────────────────────────────────────────────────
hyb = summaries_of(jload("retrieval_hybrid_k10.json"))
union = summaries_of(jload("retrieval_hybrid_union_k10.json"))
bgem3 = summaries_of(jload("retrieval_bgem3_k10.json"))
bgerr = summaries_of(jload("retrieval_bgem3_rr_k10.json"))
hyde = summaries_of(jload("retrieval_hyde_k10.json"))
zhb = summaries_of(jload("retrieval_hybrid_zh_backen_k10.json"))
zhd = summaries_of(jload("retrieval_hybrid_zh_direct_k10.json"))
mh_hyb = summaries_of(jload("retrieval_multihop_hybrid_k10.json"))
mh_quota = summaries_of(jload("retrieval_multihop_sag2_quota_k10.json"))

bm25_full = summaries_of(jload("retrieval_bm25_k10.json"))
bm25_full = bm25_full[0] if bm25_full else None

e2e_base = jload("e2e_rag_summary.json") or {}
e2e_local = jload("e2e_rag_summary__local_hybrid.json") or {}
e2e_pub = jload("e2e_rag_summary_public_yun_check.json") or {}
e2e_zh = jload("e2e_rag_summary_zh.json") or {}

e2e_full = jload("e2e_rag_summary_hybrid_full_594.json") or {}
DATA = {
    "generated": time.strftime("%Y-%m-%d %H:%M"),
    "en_systems": (hyb + [u for u in union if u["system"] == "bm25+union+rerank"]
                   + [x for x in bgem3 if x["system"] in ("bgem3_dense", "bgem3_dense_nocap")]
                   + [x for x in bgerr if x["system"] == "bm25_bgem3_rr"]
                   + [x for x in hyde if x["system"] == "hyde"]),
    "bm25_full": bm25_full,
    "zh_backen": zhb,
    "zh_direct": zhd,
    "multihop": mh_hyb + [q for q in mh_quota if q.get("system") == "sag2_quota"] if mh_quota else mh_hyb,
    "e2e": [
        {"name": "Baseline BM25 (594 q)", "s": e2e_base},
        {"name": "Hybrid full (594 q)", "s": e2e_full},
        {"name": "Hybrid local (120 q)", "s": e2e_local},
        {"name": "Hybrid public yun280 (20 q)", "s": e2e_pub},
        {"name": "ZH baseline trans (100 q)", "s": e2e_zh},
        ],
}
if mh_quota:
    for q in mh_quota:
        if q.get("system") == "sag2_quota" and "all_hop_recall" not in q:
            # older multihop eval used all_hops_recall / mrr_all_hops
            q["all_hop_recall"] = q.get("all_hops_recall", 0)
            q.setdefault("any_hop_recall", q.get("any_hops_recall", 0))
    DATA["multihop"] = mh_hyb + [q for q in mh_quota if q.get("system") == "sag2_quota"]

# ── matplotlib figures (English labels; paper/README ready) ─────────────────
def figs():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 9, "axes.spines.top": False,
                         "axes.spines.right": False})

    # fig 1: EN retrieval — R@10 by system
    sys_order = ["bm25_raw", "dense_raw", "hyde", "rrf", "wsum", "rrf+rerank",
                 "wsum+rerank", "bm25+union+rerank", "bm25+rerank",
                 "bgem3_dense", "bgem3_dense_nocap", "bm25_bgem3_rr"]
    labels = {"bm25_raw": "BM25", "dense_raw": "Dense(MiniLM)", "rrf": "RRF",
              "wsum": "Weighted", "rrf+rerank": "RRF+RR(ms)",
              "wsum+rerank": "Weighted+RR", "bm25+union+rerank": "Union+RR",
              "bm25+rerank": "BM25+RR(ms) v1", "hyde": "HyDE",
              "bgem3_dense": "bge-m3 dense", "bgem3_dense_nocap": "bge-m3 dense nocap",
              "bm25_bgem3_rr": "BM25+bge-RR (best)"}
    vals, labs, colors = [], [], []
    for sysname in sys_order:
        row = next((r for r in DATA["en_systems"] if r["system"] == sysname), None)
        if row:
            vals.append(row["recall_any"])
            labs.append(labels.get(sysname, sysname))
            if sysname == "bm25+rerank":
                colors.append("#c0392b")
            elif sysname == "bm25_bgem3_rr":
                colors.append("#8e44ad")
            else:
                colors.append("#7fa8c9")
    fig, ax = plt.subplots(figsize=(7.2, 3.4), dpi=200)
    bars = ax.bar(range(len(vals)), vals, color=colors)
    base = next((r["recall_any"] for r in DATA["en_systems"]
                 if r["system"] == "bm25_raw"), vals[0])
    ax.axhline(base, color="#555", ls="--", lw=0.9)
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + 0.004, "%.3f" % v, ha="center", fontsize=7.5)
    ax.set_xticks(range(len(labs)))
    ax.set_xticklabels(labs, rotation=18, ha="right", fontsize=8)
    ax.set_ylabel("Recall@10")
    ax.set_ylim(0, max(vals) * 1.16)
    ax.set_title("Single-hop retrieval, 596 QA — BM25 baseline %.3f (dashed)" % base)
    fig.tight_layout()
    fig.savefig(FIGS / "fig1_retrieval_recall.png")
    plt.close(fig)

    # fig 2: per-source recall bm25 vs bm25+rerank
    row_b = next((r for r in DATA["en_systems"] if r["system"] == "bm25_raw"), None)
    row_h = next((r for r in DATA["en_systems"] if r["system"] == "bm25+rerank"), None)
    if row_b and row_h:
        sources = ["CountryRegs", "DPV", "ICTV", "Papers"]
        vb = [row_b["per_source_recall"].get(s, {}).get("recall", 0) for s in sources]
        vh = [row_h["per_source_recall"].get(s, {}).get("recall", 0) for s in sources]
        x = range(len(sources))
        fig, ax = plt.subplots(figsize=(4.6, 3.2), dpi=200)
        ax.bar([i - 0.18 for i in x], vb, 0.36, label="BM25", color="#7fa8c9")
        ax.bar([i + 0.18 for i in x], vh, 0.36, label="BM25+RR", color="#c0392b")
        for i, (a, b) in enumerate(zip(vb, vh)):
            ax.text(i - 0.18, a + 0.012, "%.2f" % a, ha="center", fontsize=7.5)
            ax.text(i + 0.18, b + 0.012, "%.2f" % b, ha="center", fontsize=7.5)
        ax.set_xticks(list(x))
        ax.set_xticklabels(sources, fontsize=8)
        ax.set_ylabel("Recall@10")
        ax.set_ylim(0, 1.1)
        ax.legend(fontsize=8, frameon=False)
        ax.set_title("Per-source recall (596 QA)")
        fig.tight_layout()
        fig.savefig(FIGS / "fig2_per_source.png")
        plt.close(fig)

    # fig 3: e2e quality baseline vs hybrid
    rows = [("Baseline BM25 (594)", e2e_base),
            ("Hybrid (594 full)", e2e_full),
            ("Hybrid (20 public)", e2e_pub)]
    rows = [r for r in rows if r[1]]
    metrics = [("correct_rate", "Correct"), ("grounded_rate", "Grounded"),
               ("hallucination_rate", "Hallucination")]
    fig, ax = plt.subplots(figsize=(6.4, 3.2), dpi=200)
    w = 0.25
    xs = range(len(metrics))
    palette = ["#7fa8c9", "#c0392b", "#3d9a5f"]
    for i, (name, s) in enumerate(rows):
        if not s:
            continue
        vals = [s.get(k, 0) for k, _ in metrics]
        pos = [x + (i - 1) * w for x in xs]
        ax.bar(pos, vals, w, label=name, color=palette[i])
        for p, v in zip(pos, vals):
            ax.text(p, v + 0.012, "%.0f%%" % (v * 100), ha="center", fontsize=7.5)
    ax.set_xticks(list(xs))
    ax.set_xticklabels([m for _, m in metrics], fontsize=9)
    ax.set_ylim(0, 1.16)
    ax.set_ylabel("Rate")
    ax.legend(fontsize=8, frameon=False, loc="upper center",
              bbox_to_anchor=(0.5, -0.16), ncol=3)
    ax.set_title("End-to-end answer quality")
    fig.savefig(FIGS / "fig3_e2e_quality.png", bbox_inches="tight")
    plt.close(fig)

    # fig 4: multihop all-hop recall
    mh_rows = [(r["system"], r.get("all_hop_recall", 0)) for r in DATA["multihop"]]
    if mh_rows:
        labs4 = {"bm25": "BM25", "rrf": "RRF", "rrf+rerank": "RRF+RR",
                 "sag2_quota": "Entity quota (adopted)"}
        vals4 = [v for _, v in mh_rows]
        labs_ = [labs4.get(k, k) for k, _ in mh_rows]
        cols = ["#c0392b" if k == "sag2_quota" else "#7fa8c9" for k, _ in mh_rows]
        fig, ax = plt.subplots(figsize=(5.2, 3.0), dpi=200)
        bars = ax.bar(range(len(vals4)), vals4, color=cols)
        for b, v in zip(bars, vals4):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.012, "%.2f" % v,
                    ha="center", fontsize=8)
        ax.set_xticks(range(len(labs_)))
        ax.set_xticklabels(labs_, rotation=14, ha="right", fontsize=8)
        ax.set_ylabel("All-hop Recall@10")
        ax.set_ylim(0, max(vals4) * 1.2 if vals4 else 1)
        ax.set_title("Multi-hop retrieval (68 QA, both evidence docs in top-10)")
        fig.tight_layout()
        fig.savefig(FIGS / "fig4_multihop.png")
        plt.close(fig)


figs()

# ── dashboard HTML ──────────────────────────────────────────────────────────
ECHARTS = ECHARTS_SRC.read_text(encoding="utf-8") if ECHARTS_SRC.exists() else ""
DATA_JSON = json.dumps(DATA, ensure_ascii=False)

HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Plant Virus RAG Benchmark Dashboard</title>
<style>
body{font-family:'Segoe UI',system-ui,sans-serif;margin:0;background:#f2f5f8;color:#22344a}
.hero{background:linear-gradient(120deg,#143d59,#1f6fa9);color:#fff;padding:26px 34px}
.hero h1{margin:0 0 4px;font-size:24px}
.hero .sub{opacity:.85;font-size:13px}
.cards{display:flex;gap:14px;flex-wrap:wrap;margin:18px 34px}
.card{flex:1;min-width:170px;background:#fff;border-radius:12px;padding:14px 18px;box-shadow:0 2px 8px rgba(20,61,89,.08)}
.card .big{font-size:26px;font-weight:700;color:#c0392b}
.card .lbl{font-size:11.5px;color:#5b7186;margin-top:2px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,430px),1fr));gap:18px;margin:0 clamp(14px,2vw,34px) 34px}.grid>.panel{min-width:0}
.panel{background:#fff;border-radius:12px;padding:14px 16px;box-shadow:0 2px 8px rgba(20,61,89,.08)}
.panel h3{margin:2px 0 8px;font-size:14px;color:#143d59}
.chart{height:330px}
.note{margin:0 34px 30px;font-size:12px;color:#5b7186;line-height:1.7}
</style></head><body>
<div class="hero"><h1>Plant Virus RAG — Benchmark Dashboard</h1>
<div class="sub">Retrieval / multi-hop / end-to-end evaluations &middot; generated __GENERATED__ &middot;
hybrid retrieval (BM25 + cross-encoder rerank) live on yun280 &middot; public URL unchanged</div></div>
<div class="cards">
<div class="card"><div class="big">0.906</div><div class="lbl">Retrieval R@10 (was 0.847 BM25) &middot; +6.5 pt</div></div>
<div class="card"><div class="big">+8.0 pt</div><div class="lbl">ZH→EN retrieval R@10 (0.835 → 0.915)</div></div>
<div class="card"><div class="big">0% </div><div class="lbl">Hallucination, hybrid e2e samples (was 4.4%)</div></div>
<div class="card"><div class="big">50%</div><div class="lbl">Multi-hop all-hop recall via entity quota</div></div>
</div>
<div class="grid">
<div class="panel"><h3>Single-hop retrieval — Recall@10 (596 QA)</h3><div id="c1" class="chart"></div></div>
<div class="panel"><h3>Per-source recall — BM25 vs BM25+RR (596 QA)</h3><div id="c2" class="chart"></div></div>
<div class="panel"><h3>Chinese queries — translate-then-search wins (200 QA)</h3><div id="c3" class="chart"></div></div>
<div class="panel"><h3>Multi-hop — entity quota is required (68 QA)</h3><div id="c4" class="chart"></div></div>
<div class="panel"><h3>End-to-end answer quality</h3><div id="c5" class="chart"></div></div>
<div class="panel"><h3>End-to-end latency (p50, ms)</h3><div id="c6" class="chart"></div></div>
</div>
<div class="note">
<b>Negative results (do not reuse)</b>: equal-weight RRF fusion of BM25 with a weak dense leg scores
<i>below</i> plain BM25 (0.784 vs 0.847); fusing then reranking collapses CountryRegs (0.54);
dense-union addition adds nothing (0.901 vs 0.906); hybrid without entity parsing fails multi-hop (0.12).
<b>Adopted</b>: BM25 top-60 → cross-encoder rerank top-30 → 2 passages/doc; quota retrieval for multi-hop;
translate-then-search for Chinese. Full methodology: src/knowledge/rag/eval/README.md.
</div>
<script>__ECHARTS__</script>
<script>
var DATA=__DATA__;
function bar(id, cats, series, opt){opt=opt||{};var c=echarts.init(document.getElementById(id));
 var o={tooltip:{trigger:'axis'},grid:{left:52,right:18,top:38,bottom:opt.bottom||62},
 legend:{top:2,textStyle:{fontSize:11}},
 xAxis:{type:'category',data:cats,axisLabel:{rotate:opt.rotate||18,fontSize:10,interval:0}},
 yAxis:{type:'value'},series:series};c.setOption(o);window.addEventListener('resize',function(){c.resize()});}
(function(){
 // c1 EN systems
 var order=["bm25_raw","dense_raw","rrf","wsum","rrf+rerank","wsum+rerank","bm25+union+rerank","bm25+rerank"];
 var nice={bm25_raw:"BM25",dense_raw:"Dense",rrf:"RRF",wsum:"Weighted","rrf+rerank":"RRF+RR","wsum+rerank":"Weighted+RR","bm25+union+rerank":"Union+RR","bm25+rerank":"BM25+RR (adopted)"};
 var rows=order.map(function(s){var r=DATA.en_systems.find(function(x){return x.system===s});return r?{s:s,v:r.recall_any,m:r.mrr}:null}).filter(Boolean);
 bar("c1",rows.map(function(r){return nice[r.s]||r.s}),
  [{type:"bar",data:rows.map(function(r){return {value:r.v,itemStyle:{color:r.s==="bm25+rerank"?"#c0392b":"#7fa8c9"}}}),
    label:{show:true,position:"top",fontSize:10,formatter:function(p){return p.value.toFixed(3)}}}],
  {rotate:22,bottom:70});
 // c2 per source
 var pb=DATA.en_systems.find(function(x){return x.system==="bm25_raw"});
 var ph=DATA.en_systems.find(function(x){return x.system==="bm25+rerank"});
 if(pb&&ph){var srcs=["CountryRegs","DPV","ICTV","Papers"];
  bar("c2",srcs,[{name:"BM25",type:"bar",data:srcs.map(function(s){return pb.per_source_recall[s].recall}),itemStyle:{color:"#7fa8c9"},label:{show:true,position:"top",fontSize:10,formatter:function(p){return p.value.toFixed(2)}}},
                 {name:"BM25+RR",type:"bar",data:srcs.map(function(s){return ph.per_source_recall[s].recall}),itemStyle:{color:"#c0392b"},label:{show:true,position:"top",fontSize:10,formatter:function(p){return p.value.toFixed(2)}}}]);}
 // c3 zh
 var zb=DATA.zh_backen.find(function(x){return x.system==="bm25_raw"});
 var zh=DATA.zh_backen.find(function(x){return x.system==="bm25+rerank"});
 var zd=DATA.zh_direct.reduce(function(a,x){return (!a||x.recall_any>a.recall_any)?x:a},null);
 if(zb){bar("c3",["ZH direct (best)","ZH→EN BM25","ZH→EN BM25+RR"],
   [{type:"bar",data:[zd?zd.recall_any:0, zb.recall_any, zh?zh.recall_any:0],
     itemStyle:{color:function(p){return ["#95b3a1","#7fa8c9","#c0392b"][p.dataIndex]}},
     label:{show:true,position:"top",fontSize:10,formatter:function(p){return p.value.toFixed(3)}}}],{rotate:0,bottom:40});}
 // c4 multihop
 var mh=DATA.multihop.map(function(r){return {n:r.system,v:r.all_hop_recall,a:r.any_hop_recall}});
 if(mh.length){var nice4={bm25:"BM25",rrf:"RRF","rrf+rerank":"RRF+RR",sag2_quota:"Entity quota (adopted)"};
  bar("c4",mh.map(function(r){return nice4[r.n]||r.n}),
   [{name:"all-hop",type:"bar",data:mh.map(function(r){return r.v}),itemStyle:{color:function(p){return mh[p.dataIndex].n==="sag2_quota"?"#c0392b":"#7fa8c9"}},label:{show:true,position:"top",fontSize:10,formatter:function(p){return p.value.toFixed(2)}}},
    {name:"any-hop",type:"bar",data:mh.map(function(r){return r.a}),itemStyle:{color:"#b8cbd9"}}]);}
 // c5 e2e quality
 var rows5=[["Baseline (594)",DATA.e2e[0].s],["Hybrid full (594)",DATA.e2e[1].s],["Hybrid public (20)",DATA.e2e[3].s]].filter(function(r){return r[1]&&r[1].n});
 var met=["correct_rate","grounded_rate","hallucination_rate"];
 var metN=["Correct","Grounded","Hallucination"];
 var s5=rows5.map(function(r,i){return {name:r[0],type:"bar",data:met.map(function(k){return Math.round((r[1][k]||0)*1000)/10}),
   itemStyle:{color:["#7fa8c9","#c0392b","#3d9a5f"][i]},label:{show:true,position:"top",fontSize:9,formatter:function(p){return p.value+"%"}}}});
 bar("c5",metN,s5,{rotate:0,bottom:46});
 // c6 latency
 var l6=rows5.map(function(r){return Math.round((r[1].p50_latency_ms||0))});
 bar("c6",rows5.map(function(r){return r[0]}),
  [{type:"bar",data:l6,itemStyle:{color:"#5b7186"},label:{show:true,position:"top",fontSize:10}}],{rotate:12,bottom:52});
})();
</script></body></html>
"""

HTML = HTML.replace("__GENERATED__", DATA["generated"]) \
           .replace("__ECHARTS__", ECHARTS) \
           .replace("__DATA__", DATA_JSON)

out = EVAL / "benchmark_dashboard.html"
out.write_text(HTML, encoding="utf-8")
print("dashboard:", out, "%.1f MB" % (out.stat().st_size / 1e6))
print("figs:", [f.name for f in sorted(FIGS.glob("fig*.png"))])

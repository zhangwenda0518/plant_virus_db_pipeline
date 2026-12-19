# -*- coding: utf-8 -*-
"""
12. 属级跨界网络聚类图 (Genus cross-host network, colored by ICTV Order)

数据口径与 1_cross_kingdom_overlap.py / 2_plot_overlap.py 完全一致:
  - 输入 classified_clean/<Category>.tsv, Virus_lineage 分号 8 级
    (Realm;Kingdom;Phylum;Class;Order;Family;Genus;Species)
  - CATEGORIES_SKIP / META_FILE_PREFIXES 排除非宿主类别与步骤产物
  - --exclude-hvt 可选过滤 HVT 家族 (默认不过滤, 与 2 号脚本一致)

网络构成:
  - 属节点 (圆): 出现在 >= --min-cats 个宿主类别的跨界属 (默认 2, 即柱状图
    "shared" 斜纹段的属); 大小 = 属内 Species 数, 颜色 = ICTV Order (进化关系,
    top --top-orders 个目各一色, 其余归 Other)
  - 宿主类别 hub 节点 (方): 属感染该类别则连边, 边色 = 类别色 (与柱状图同款)
  - 属-属边: 共享 >=1 个宿主类别即连边, 边宽 = 共享类别数 (灰细线)
  - Louvain 社区在属-属子图上检测, 输出社区 <-> Order/Family 构成对照

输出:
  figures/genus_network_taxonomy.png          (300 dpi)
  cross_analysis/genus_network_nodes.tsv      属节点属性表
  cross_analysis/genus_network_edges.tsv      边表
  cross_analysis/genus_network_communities.tsv 社区构成表

用法 (服务器, 在 C-host_classify/ 下):
  python 12_plot_genus_network.py -i classified_clean/ -o cross_analysis/
  python 12_plot_genus_network.py -i classified_clean/ --exclude-hvt
"""
import argparse
import csv
import importlib.util as _ilu
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent

# 复用 1 号脚本的口径常量 (与 2_plot_overlap.py 相同的按路径加载方式)
_spec = _ilu.spec_from_file_location(
    "c1_cross_kingdom_overlap", SCRIPT_DIR / "1_cross_kingdom_overlap.py")
_c1 = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_c1)
CATEGORIES_SKIP = _c1.CATEGORIES_SKIP
META_FILE_PREFIXES = _c1.META_FILE_PREFIXES
HVT_FAMS = _c1.HVT_FAMS
is_category_file = _c1.is_category_file
load_taxa = _c1.load_taxa

# 柱状图 (11_plot_exclusive_vs_shared.py) 同款类别配色, 未列出的类别自动补 tab10
CAT_COLORS = {
    "Bacteria": "#1f77b4",
    "Animal_other": "#ff7f0e",
    "Insecta": "#d62728",
    "Plant": "#8c564b",
    "Aves": "#e377c2",
    "Fungi": "#bcbd22",
    "Arachnida": "#17becf",
    "Human": "#7f7f7f",
    "Mammalia": "#e7969c",
}

try:
    import polars as pl
except ImportError:
    pl = None


# ---------------------------------------------------------------- 数据加载
def iter_category_files(input_dir: Path):
    for fn in sorted(os.listdir(input_dir)):
        if is_category_file(fn):
            yield fn[:-4], input_dir / fn


def load_category_tsv(path: Path):
    """读单个类别 TSV, 返回属级聚合 (G, F, O, C, K, R, SP, n_records) 行列表."""
    if pl is not None:
        df = load_taxa(str(path))
        vp = pl.col("Virus_lineage") + ";;;;;;;;"
        df = df.with_columns([
            vp.str.split(";").list.get(5).str.strip_chars().alias("F"),
            vp.str.split(";").list.get(6).str.strip_chars().alias("G"),
            vp.str.split(";").list.get(4).str.strip_chars().alias("O"),
            vp.str.split(";").list.get(3).str.strip_chars().alias("C"),
            vp.str.split(";").list.get(2).str.strip_chars().alias("P"),
            vp.str.split(";").list.get(1).str.strip_chars().alias("K"),
            vp.str.split(";").list.get(0).str.strip_chars().alias("R"),
        ]).filter(pl.col("G") != "")
        return df.group_by("G").agg(
            pl.len().alias("n_records"),
            pl.col("F").filter(pl.col("F") != "").first().alias("F"),
            pl.col("O").filter(pl.col("O") != "").first().alias("O"),
            pl.col("C").filter(pl.col("C") != "").first().alias("C"),
            pl.col("P").filter(pl.col("P") != "").first().alias("P"),
            pl.col("K").filter(pl.col("K") != "").first().alias("K"),
            pl.col("R").filter(pl.col("R") != "").first().alias("R"),
        ).iter_rows(named=True)
    # polars 不可用时的纯标准库回退
    agg = {}
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            lv = (row.get("Virus_lineage") or "").split(";") + [""] * 8
            g = lv[6].strip()
            if not g:
                continue
            rec = agg.setdefault(g, {"n_records": 0, "F": "", "O": "", "C": "", "P": "", "K": "", "R": ""})
            rec["n_records"] += 1
            for k, i in (("F", 5), ("O", 4), ("C", 3), ("P", 2), ("K", 1), ("R", 0)):
                if not rec[k]:
                    rec[k] = lv[i].strip()
    return ({**v, "G": g} for g, v in agg.items())


# ---------------------------------------------------------------- 主流程
def main():
    p = argparse.ArgumentParser(description="属级跨界网络聚类图")
    p.add_argument("--input_dir", "-i", default="classified_clean/")
    p.add_argument("--output_dir", "-o", default="cross_analysis/")
    p.add_argument("--fig_dir", default="figures/")
    p.add_argument("--min-cats", type=int, default=2,
                   help="属至少出现在几个宿主类别才入网 (默认 2 = 跨界共享属)")
    p.add_argument("--top-orders", type=int, default=12,
                   help="单独配色的目数, 其余归 Other (默认 12)")
    p.add_argument("--max-label", type=int, default=40,
                   help="标注属名的节点数上限 (按度数取, 默认 40)")
    p.add_argument("--no-genus-edges", action="store_true",
                   help="不画属-属灰边 (只保留属-类别 hub 边)")
    p.add_argument("--exclude-hvt", action="store_true",
                   help="过滤 HVT 家族 (Mitoviridae/Partitiviridae/Endornaviridae/"
                        "Botourmiaviridae/Narnaviridae), 图题注明")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--dpi", type=int, default=300)
    args = p.parse_args()

    input_dir = Path(args.input_dir)
    out_dir = Path(args.output_dir)
    fig_dir = Path(args.fig_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fig_dir.mkdir(parents=True, exist_ok=True)

    # 1) 属级聚合: genus -> 谱系 / 类别集合 / 计数
    genus = {}
    cats_seen = []
    for cat, path in iter_category_files(input_dir):
        cats_seen.append(cat)
        for r in load_category_tsv(path):
            if args.exclude_hvt and r["F"] in HVT_FAMS:
                continue
            g = genus.setdefault(r["G"], {
                "F": "", "O": "", "C": "", "P": "", "K": "", "R": "",
                "cats": set(), "n_records": 0})
            g["cats"].add(cat)
            g["n_records"] += r["n_records"]
            for k in ("F", "O", "C", "P", "K", "R"):
                if not g[k]:
                    g[k] = r.get(k) or ""

    selected = {g: v for g, v in genus.items() if len(v["cats"]) >= args.min_cats}
    print(f"宿主类别: {len(cats_seen)} 个 {sorted(cats_seen)}")
    print(f"属总数 {len(genus)}, 入网属 (>= {args.min_cats} 类别): {len(selected)}")
    if not selected:
        sys.exit("无入网属, 请检查输入目录或放宽 --min-cats")

    # 2) 目配色: 按属数取 top N, 其余 Other
    order_cnt = Counter((v["O"] or "Unclassified order") for v in selected.values())
    top_orders = [o for o, _ in order_cnt.most_common(args.top_orders)]
    order_color = {}
    for i, o in enumerate(top_orders):
        order_color[o] = matplotlib.colors.to_hex(plt.cm.tab20.colors[i % 20])
    order_color["Other"] = "#b0b0b0"
    order_color["Unclassified order"] = "#606060"

    # 3) 建图
    G = nx.Graph()
    label_top = None
    for g, v in selected.items():
        o = v["O"] or "Unclassified order"
        G.add_node(g, kind="genus", order=o if o in order_color else "Other",
                   cats=v["cats"], n_rec=v["n_records"])
    for cat in sorted(cats_seen):
        if any(cat in v["cats"] for v in selected.values()):
            G.add_node(f"hub::{cat}", kind="hub", cat=cat)
    for g, v in selected.items():
        for cat in sorted(v["cats"]):
            G.add_edge(g, f"hub::{cat}", kind="genus-hub", w=1)
    if not args.no_genus_edges:
        genera = list(selected)
        for i in range(len(genera)):
            for j in range(i + 1, len(genera)):
                shared = selected[genera[i]]["cats"] & selected[genera[j]]["cats"]
                if shared:
                    G.add_edge(genera[i], genera[j], kind="genus-genus",
                               w=len(shared), shared=",".join(sorted(shared)))
    label_top = {n for n, d in sorted(
        ((n, d) for n, d in G.nodes(data=True) if d["kind"] == "genus"),
        key=lambda t: G.degree(t[0]), reverse=True)[:args.max_label]}

    # 4) Louvain 社区 (属-属子图, 不受 hub 吸引影响)
    sub = nx.Graph([(u, v, d) for u, v, d in G.edges(data=True)
                    if d["kind"] == "genus-genus"])
    sub.add_nodes_from(selected)
    try:
        communities = sorted(nx.community.louvain_communities(sub, seed=args.seed),
                             key=len, reverse=True)
    except AttributeError:
        communities = sorted(nx.community.greedy_modularity_communities(sub, weight="w"),
                             key=len, reverse=True)
    comm_of = {g: ci for ci, com in enumerate(communities) for g in com}

    # 5) 布局与绘制
    hub_nodes = [n for n, d in G.nodes(data=True) if d["kind"] == "hub"]
    genus_nodes = [n for n, d in G.nodes(data=True) if d["kind"] == "genus"]
    sp_proxy = {g: len(selected[g]["cats"]) * 10 + np.log1p(selected[g]["n_records"])
                for g in genus_nodes}
    sp_max = max(sp_proxy.values())
    node_size = {g: 30 + 320 * (sp_proxy[g] / sp_max) ** 1.4 for g in genus_nodes}

    pos = nx.spring_layout(G, k=1.6 / np.sqrt(G.number_of_nodes()),
                           iterations=400, weight="w", seed=args.seed)

    fig, ax = plt.subplots(figsize=(15.0, 11.5))
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.margins(0.09)

    if not args.no_genus_edges:
        gg = [(u, v) for u, v, d in G.edges(data=True) if d["kind"] == "genus-genus"]
        lc = nx.draw_networkx_edges(G, pos, ax=ax, edgelist=gg, edge_color="#ababab",
                                    width=[G[u][v]["w"] * 0.6 for u, v in gg],
                                    alpha=0.55)
        lc.set_zorder(1)
    for cat in sorted({d["cat"] for _, d in G.nodes(data=True) if d["kind"] == "hub"}):
        eh = []
        for u, v in G.edges():
            hub = u if u.startswith("hub::") else v
            if G.edges[u, v]["kind"] == "genus-hub" and G.nodes[hub]["cat"] == cat:
                eh.append((u, v))
        lc = nx.draw_networkx_edges(G, pos, ax=ax, edgelist=eh,
                                    edge_color=CAT_COLORS.get(cat, "#888888"),
                                    width=0.9, alpha=0.35)
        lc.set_zorder(2)

    pc = nx.draw_networkx_nodes(G, pos, ax=ax, nodelist=genus_nodes,
                                node_color=[order_color[G.nodes[g]["order"]] for g in genus_nodes],
                                node_size=[node_size[g] for g in genus_nodes],
                                edgecolors="white", linewidths=0.6)
    pc.set_zorder(3)
    pc = nx.draw_networkx_nodes(G, pos, ax=ax, nodelist=hub_nodes,
                                node_shape="s", node_size=1100,
                                node_color=[CAT_COLORS.get(G.nodes[h]["cat"], "#888888")
                                            for h in hub_nodes],
                                edgecolors="#333333", linewidths=1.2)
    pc.set_zorder(4)
    hub_labels = {h: h.replace("hub::", "") for h in hub_nodes}
    for h in hub_nodes:                       # 类别标签放方块下方, 避免方块内截断
        x, y = pos[h]
        ax.text(x, y - 0.055, hub_labels[h], ha="center", va="top", fontsize=8.5,
                fontweight="bold", color="#222222", zorder=6)
    for g in sorted(label_top):
        x, y = pos[g]
        ax.text(x, y + 0.018, g, ha="center", va="bottom", fontsize=7.2,
                color="#222222", zorder=6)

    ax.set_axis_off()
    hvt_note = " [HVT families excluded]" if args.exclude_hvt else ""
    ax.set_title(
        f"Virus Genus Cross-Host Network — nodes colored by ICTV Order, "
        f"clustered by shared host categories{hvt_note}",
        fontsize=13, fontweight="bold", pad=14)

    # 图例: Order 颜色 (进化) + 宿主类别 hub + 大小说明
    order_handles = [plt.Line2D([], [], marker="o", linestyle="", markersize=8,
                                markerfacecolor=order_color[o], markeredgecolor="white",
                                label=f"{o} (n={n})")
                     for o, n in order_cnt.most_common()
                     if o in order_color or o == "Other"]
    cat_handles = [plt.Line2D([], [], marker="s", linestyle="", markersize=9,
                              markerfacecolor=CAT_COLORS.get(hub_labels[h], "#888888"),
                              markeredgecolor="#333333", label=hub_labels[h])
                   for h in sorted(hub_nodes)]
    leg1 = ax.legend(handles=order_handles, title="ICTV Order",
                     loc="upper left", fontsize=7.5, title_fontsize=8.5,
                     framealpha=0.9, bbox_to_anchor=(0.0, 1.0))
    ax.add_artist(leg1)
    ax.legend(handles=cat_handles, title="Host category hub",
              loc="upper right", fontsize=8, title_fontsize=8.5, framealpha=0.9)

    fig.tight_layout()
    out_png = fig_dir / "genus_network_taxonomy.png"
    fig.savefig(out_png, dpi=args.dpi, bbox_inches="tight")
    plt.close(fig)
    print("已保存:", out_png)

    # 6) 表格输出
    def esc(s):
        return (s or "").replace("\t", " ")
    with open(out_dir / "genus_network_nodes.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["Genus", "Realm", "Kingdom", "Phylum", "Class", "Order", "Family",
                    "n_records", "host_categories", "degree", "community", "order_color"])
        for g in sorted(genus_nodes):
            v = selected[g]
            w.writerow([esc(g), esc(v["R"]), esc(v["K"]), esc(v["P"]),
                        esc(v["C"]), esc(v["O"]), esc(v["F"]), v["n_records"],
                        ";".join(sorted(v["cats"])), G.degree(g), comm_of[g],
                        order_color[G.nodes[g]["order"]]])
    with open(out_dir / "genus_network_edges.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["src", "dst", "kind", "weight_or_shared_cats"])
        for u, v, d in G.edges(data=True):
            u2 = u.replace("hub::", "")
            v2 = v.replace("hub::", "")
            w.writerow([esc(u2), esc(v2), d["kind"],
                        d.get("shared") or d.get("w", "")])
    with open(out_dir / "genus_network_communities.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["community", "n_genera", "top_orders", "top_families",
                    "host_categories", "genera"])
        for ci, com in enumerate(communities):
            oc = Counter(selected[g]["O"] or "Unclassified order" for g in com)
            fc = Counter(selected[g]["F"] or "Unclassified family" for g in com)
            cc = Counter()
            for g in com:
                cc.update(selected[g]["cats"])
            w.writerow([ci, len(com),
                        "; ".join(f"{o}({n})" for o, n in oc.most_common(5)),
                        "; ".join(f"{fa}({n})" for fa, n in fc.most_common(5)),
                        "; ".join(f"{c}({n})" for c, n in cc.most_common()),
                        ";".join(sorted(com))])

    # 7) 摘要: 社区 <-> 进化一致性
    print(f"\n社区数: {len(communities)}  (属-属子图 Louvain, seed={args.seed})")
    for ci, com in enumerate(communities[:12]):
        oc = Counter(selected[g]["O"] or "Unclassified order" for g in com)
        top_o, top_n = oc.most_common(1)[0]
        print(f"  社区{ci}: {len(com)}属 | 主导目 {top_o} {top_n}/{len(com)}"
              f" | 类别 {','.join(sorted(set().union(*(selected[g]['cats'] for g in com))))}")
    purity = np.mean([
        Counter(selected[g]["O"] or "Unclassified order" for g in com).most_common(1)[0][1]
        / len(com) for com in communities])
    print(f"\n社区-目纯度 (平均主导目占比): {purity:.2f}  "
          f"(越接近 1 = 共享宿主聚类与进化关系越一致)")


if __name__ == "__main__":
    raise SystemExit(main())

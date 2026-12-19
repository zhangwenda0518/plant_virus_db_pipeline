"""Deterministic taxonomy-grouped association networks from SSH-aggregated data.

Usage: python src/db_builder/host_classify/13_plot_host_taxonomy_clusters.py
No inferred virus-virus edges, dimensionality reduction, or infection claims.
"""
import argparse
import csv
import html
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Circle
import numpy as np
import pandas as pd

COLORS = {
    "Plant": "#009E73", "Bacteria": "#0072B2", "Fungi": "#D55E00",
    "Insecta": "#CC79A7", "Arachnida": "#7A5195", "Aves": "#E69F00",
    "Mammalia": "#56B4E9", "Human": "#A64B64", "Animal_other": "#B79B38",
    "Archaea": "#635C52", "Protist": "#6F9C91", "Oomycetes": "#9384BC",
}
NAVY = "#25354C"
STATUS_COLORS = {"Plant only":"#009E73", "Shared Plant/non-Plant":"#7A5195", "Non-Plant only":"#D55E00"}
GOLDEN = math.pi * (3 - math.sqrt(5))


def pack(radii, seed=42):
    """Place non-overlapping disks, with larger disks first and fixed seed."""
    radii = np.asarray(radii, dtype=float)
    if not len(radii):
        return np.empty((0, 2)), 1.0
    order = np.argsort(-radii, kind="stable")
    positions = np.zeros((len(radii), 2))
    placed = []
    rng = np.random.default_rng(seed)
    area = 0.0
    for index in order:
        r = radii[index]
        if not placed:
            placed.append(index)
            area += r*r
            continue
        previous = np.array(placed)
        xy = positions[previous]
        rr = radii[previous]
        start = max(0.0, math.sqrt(area) * 0.53 - 2*r)
        radius = start
        phase = rng.uniform(0, 2*math.pi)
        found = False
        for attempt in range(300):
            angles = np.arange(48) * (2*math.pi/48) + phase + attempt*0.19
            candidates = np.column_stack((np.cos(angles), np.sin(angles))) * radius
            d2 = ((candidates[:, None, :] - xy[None, :, :])**2).sum(axis=2)
            valid = np.all(d2 >= (rr[None, :] + r + 0.05)**2, axis=1)
            if valid.any():
                candidates = candidates[valid]
                # Prefer a compact overall outline.
                score = np.max(np.sqrt(((candidates[:, None, :] - xy[None, :, :])**2).sum(2)) + rr, axis=1)
                positions[index] = candidates[np.argmin(score)]
                found = True
                break
            radius += max(r*0.27, 0.12)
        if not found:
            positions[index] = (max(np.linalg.norm(xy, axis=1)+rr) + r + 0.1, 0)
        placed.append(index)
        area += r*r
    lo = (positions-radii[:, None]).min(axis=0)
    hi = (positions+radii[:, None]).max(axis=0)
    positions -= (lo+hi)/2
    enclosing = float(np.max(np.linalg.norm(positions, axis=1)+radii))
    return positions, enclosing


def export_table(path, rows):
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def family_scene(frame, host_rank, prefix, include_families=None):
    """One genus hub and its contextual host leaves within each family island."""
    islands = []
    grouped = {family:fam for family,fam in frame.groupby("family", sort=True)}
    for family in sorted(include_families or grouped):
        fam = grouped.get(family, frame.iloc[:0])
        genus_data = []
        for genus, gf in fam.groupby("genus", sort=True):
            leaves = []
            keys = ["category"] if host_rank == "category" else ["category", host_rank]
            for key, group in gf.groupby(keys, sort=True):
                key = key if isinstance(key, tuple) else (key,)
                cat = key[0]
                label = cat if host_rank == "category" else key[1]
                leaves.append((cat, label, int(group["pairs"].sum()), int(group["records"].sum())))
            # All leaves are shown; disk radius scales with leaf count.
            r = 0.48 + 0.20*math.sqrt(max(len(leaves), 1))
            genus_data.append((genus, leaves, r))
        centers, enclosing = pack([x[2] for x in genus_data])
        nodes, edges = [], []
        for (genus, leaves, r), center in zip(genus_data, centers):
            gid = f"{prefix}|{family}|{genus}"
            cats = {x[0] for x in leaves}
            status = ("Shared Plant/non-Plant" if "Plant" in cats and len(cats)>1 else
                      ("Plant only" if cats=={"Plant"} else "Non-Plant only")) if host_rank=="category" else ""
            nodes.append(dict(id=gid, family=family, genus=genus, category="",
                              label=genus, kind="virus_genus", x=float(center[0]), y=float(center[1]),
                              pairs=sum(x[2] for x in leaves), records=sum(x[3] for x in leaves),status=status))
            for j, (cat, label, pairs, records) in enumerate(leaves):
                theta = j*GOLDEN
                rho = (r-0.13)*math.sqrt((j+0.65)/(len(leaves)+0.2))
                leafxy = center + rho*np.array([math.cos(theta), math.sin(theta)])
                nid = gid + "|" + cat + "|" + label
                nodes.append(dict(id=nid, family=family, genus=genus, category=cat,
                                  label=label, kind="host_category" if host_rank == "category" else host_rank,
                                  x=float(leafxy[0]), y=float(leafxy[1]), pairs=pairs, records=records,status=""))
                edges.append(dict(source=gid, target=nid, family=family, genus=genus,
                                  category=cat, host=label, unique_taxon_pairs=pairs, records=records))
        islands.append(dict(family=family, radius=enclosing+0.45, nodes=nodes, edges=edges,
                            genera=len(genus_data), leaves=len(nodes)-len(genus_data)))
    centers, _ = pack([x["radius"] for x in islands], seed=71)
    for island, center in zip(islands, centers):
        island["center"] = center
        for node in island["nodes"]:
            node["x"] += float(center[0])
            node["y"] += float(center[1])
    return islands


def draw_scene(ax, islands, label_limit=22):
    all_nodes = [n for f in islands for n in f["nodes"]]
    byid = {n["id"]:n for n in all_nodes}
    segments, colors = [], []
    for island in islands:
        cx, cy = island["center"]
        ax.add_patch(Circle((cx, cy), island["radius"], facecolor="#F3F5F8",
                            edgecolor="#D8DEE7", linewidth=0.65, zorder=0))
        if not island["nodes"]:
            ax.text(cx,cy,"No classified\nrecords",ha="center",va="center",fontsize=6,color="#8792A3")
        for edge in island["edges"]:
            a, b = byid[edge["source"]], byid[edge["target"]]
            segments.append([(a["x"],a["y"]), (b["x"],b["y"])])
            colors.append(COLORS.get(b["category"], "#999999"))
    if segments:
        ax.add_collection(LineCollection(segments, colors=colors, linewidths=0.33, alpha=0.33, zorder=1))
    for cat in sorted({n["category"] for n in all_nodes if n["category"]}):
        ns = [n for n in all_nodes if n["category"] == cat]
        ax.scatter([n["x"] for n in ns], [n["y"] for n in ns], s=5.0,
                   c=COLORS.get(cat, "#999999"), linewidths=0, alpha=0.85, zorder=3)
    hubs = [n for n in all_nodes if n["kind"] == "virus_genus"]
    ax.scatter([n["x"] for n in hubs], [n["y"] for n in hubs], s=18 if any(n["status"] for n in hubs) else 13,
               marker="D", c=[STATUS_COLORS.get(n["status"],NAVY) for n in hubs],
               edgecolors="white", linewidths=0.25, zorder=4)
    top = sorted(islands, key=lambda f:f["leaves"], reverse=True)[:label_limit]
    for island in top:
        x, y = island["center"]
        ax.text(x, y+island["radius"]+0.12, island["family"], fontsize=7.2,
                ha="center", va="bottom", color=NAVY, fontweight="normal", zorder=5,
                bbox=dict(facecolor="white", edgecolor="none", alpha=.82, pad=.7))
    if islands:
        lo = np.array([f["center"]-f["radius"] for f in islands]).min(axis=0)
        hi = np.array([f["center"]+f["radius"] for f in islands]).max(axis=0)
        margin = (hi-lo)*0.04+0.4
        ax.set_xlim(lo[0]-margin[0], hi[0]+margin[0])
        ax.set_ylim(lo[1]-margin[1], hi[1]+margin[1])
    ax.set_aspect("equal")
    ax.axis("off")


def save(fig, stem):
    for ext in ["png", "pdf", "svg"]:
        fig.savefig(str(stem)+"."+ext, dpi=300, facecolor="white")
    plt.close(fig)


def interactive(path, scenes, title, note):
    """Standalone SVG: native hover tooltips, search, zoom and pan."""
    sections = []
    for name, islands in scenes:
        nodes = [n for f in islands for n in f["nodes"]]
        if not nodes:
            continue
        byid = {n["id"]:n for n in nodes}
        lo = np.array([f["center"]-f["radius"] for f in islands]).min(0)
        hi = np.array([f["center"]+f["radius"] for f in islands]).max(0)
        span = max(hi-lo)
        factor = 1000/span
        def xy(n):
            return (n["x"]-lo[0])*factor+35, (hi[1]-n["y"])*factor+35
        parts = []
        for f in islands:
            x,y=xy(dict(x=f["center"][0],y=f["center"][1]))
            parts.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{f["radius"]*factor:.3f}" fill="#f3f5f8" stroke="#d8dee7" stroke-width=".6"/>')
            parts.append(f'<text x="{x:.3f}" y="{y-f["radius"]*factor-2:.3f}" text-anchor="middle" font-size="6" fill="#25354c">{html.escape(f["family"])}</text>')
        for f in islands:
            for e in f["edges"]:
                x1,y1=xy(byid[e["source"]]); x2,y2=xy(byid[e["target"]])
                parts.append(f'<line x1="{x1:.3f}" y1="{y1:.3f}" x2="{x2:.3f}" y2="{y2:.3f}" stroke="{COLORS.get(e["category"],"#999")}" opacity=".3" stroke-width=".5"/>')
        for n in nodes:
            x,y=xy(n)
            color=STATUS_COLORS.get(n["status"],COLORS.get(n["category"], NAVY))
            text=f'{n["label"]} | {n["family"]} / {n["genus"]} | {n["category"] or n["status"] or "Virus genus"} | taxon pairs: {n["pairs"]}; records: {n["records"]}'
            radius=2.4 if n["kind"]=="virus_genus" else 1.65
            attributes=f'class="node" data-search="{html.escape(text.lower(),quote=True)}" fill="{color}"'
            if n["kind"]=="virus_genus":
                points=f"{x:.3f},{y-radius:.3f} {x+radius:.3f},{y:.3f} {x:.3f},{y+radius:.3f} {x-radius:.3f},{y:.3f}"
                parts.append(f'<polygon {attributes} points="{points}"><title>{html.escape(text)}</title></polygon>')
            else:
                parts.append(f'<circle {attributes} cx="{x:.3f}" cy="{y:.3f}" r="{radius}"><title>{html.escape(text)}</title></circle>')
        width=(hi[0]-lo[0])*factor+70; height=(hi[1]-lo[1])*factor+70
        sections.append(f'<h2>{html.escape(name)}</h2><svg viewBox="0 0 {width:.2f} {height:.2f}" data-original="0 0 {width:.2f} {height:.2f}">{"".join(parts)}</svg>')
    content = """<!doctype html><html lang="zh"><meta charset="utf-8">
<title>__TITLE__</title><style>
body{font:15px system-ui,sans-serif;margin:28px;color:#25354c;background:#fff}
h1{font-size:26px}h2{font-size:20px}p{max-width:1100px;line-height:1.7}
svg{display:block;width:100%;max-height:85vh;border:1px solid #e1e5eb;touch-action:none;cursor:grab}
input{padding:10px;width:360px}button{padding:10px;margin:8px}.node:hover{stroke:#111;stroke-width:1.5}
.dim{opacity:.09}.match{stroke:#000;stroke-width:1.2}
</style><h1>__TITLE__</h1><p>__NOTE__</p>
<input id="search" placeholder="搜索科、属或宿主名称"><button id="reset">重置视图与搜索</button>
<p>悬停查看名称和记录数；滚轮缩放，拖动平移。菱形为病毒属；圆点为宿主。</p>
__SECTIONS__
<script>
const input=document.querySelector('#search');
input.oninput=()=>{let q=input.value.trim().toLowerCase();document.querySelectorAll('.node').forEach(n=>{
n.classList.toggle('dim',!!q&&!n.dataset.search.includes(q));n.classList.toggle('match',!!q&&n.dataset.search.includes(q));});};
document.querySelectorAll('svg').forEach(s=>{
s.addEventListener('wheel',e=>{e.preventDefault();let v=s.viewBox.baseVal;
let p=new DOMPoint(e.clientX,e.clientY).matrixTransform(s.getScreenCTM().inverse());
let k=e.deltaY>0?1.16:1/1.16;s.setAttribute('viewBox',[p.x+(v.x-p.x)*k,p.y+(v.y-p.y)*k,v.width*k,v.height*k].join(' '));},{passive:false});
let start=null;s.onpointerdown=e=>{start={x:e.clientX,y:e.clientY,v:[s.viewBox.baseVal.x,s.viewBox.baseVal.y]};s.setPointerCapture(e.pointerId);};
s.onpointermove=e=>{if(!start)return;let v=s.viewBox.baseVal;let scale=s.getScreenCTM().a;
s.setAttribute('viewBox',[start.v[0]-(e.clientX-start.x)/scale,start.v[1]-(e.clientY-start.y)/scale,v.width,v.height].join(' '));};
s.onpointerup=()=>start=null;s.onpointercancel=()=>start=null;});
document.querySelector('#reset').onclick=()=>{input.value='';input.oninput();document.querySelectorAll('svg').forEach(s=>s.setAttribute('viewBox',s.dataset.original));};
</script></html>"""
    path.write_text(content.replace("__TITLE__", html.escape(title)).replace("__NOTE__", html.escape(note))
                    .replace("__SECTIONS__", "\n".join(sections)), encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    here=Path(__file__).resolve().parent
    p.add_argument("--input", type=Path, default=(here if (here/"aggregated_data.json").exists()
                                                 else here/"network_figures_20261108")/"aggregated_data.json")
    p.add_argument("--output-dir", type=Path)
    args = p.parse_args()
    out = args.output_dir or args.input.parent
    out.mkdir(parents=True, exist_ok=True)
    data = json.loads(args.input.read_text(encoding="utf-8"))
    df = pd.DataFrame(data["edges"])
    clean = df[~df.cross_species].copy()
    classified = clean[(clean.family != "Unclassified virus family") &
                       (clean.genus != "Unclassified virus genus")].copy()
    observed_plant_families = sorted(set(clean.loc[clean.category=="Plant","family"]) - {"Unclassified virus family"})
    crosswalk = Path(__file__).resolve().parent.parent.parent.parent/"data/site/plant_virus_taxonomy_crosswalk.tsv"
    if data.get("baseline_families"):
        plant_families=sorted(data["baseline_families"])
    else:
        with crosswalk.open(encoding="utf-8",newline="") as f:
            plant_families = sorted({r["Family"] for r in csv.DictReader(f,delimiter="\t")
                                     if r.get("In_strict_baseline")=="1" and r.get("Family")})
    export_table(out/"plant_42_family_baseline.tsv",
                 [dict(Family=family,In_strict_baseline=1) for family in plant_families])
    export_table(out/"plant_family_scope_comparison.tsv",
                 [dict(family=family,in_42_family_baseline=family in plant_families,
                       observed_in_clean_plant=family in observed_plant_families)
                  for family in sorted(set(plant_families)|set(observed_plant_families))])
    full_audit_path=args.input.parent/"source_full_scan_audit.json"
    full_audit={r["file"]:r for r in json.loads(full_audit_path.read_text(encoding="utf-8"))} if full_audit_path.exists() else {}
    file_audit=[]
    for row in data["files"]:
        row=dict(row)
        if row.get("row_count_scope")=="family_prefilter_matches" and row["file"] in full_audit:
            original=full_audit[row["file"]]
            if original["sha256"]!=row["sha256"]:
                raise ValueError("Source changed during collection: "+row["file"])
            row["prefilter_matched_rows"]=row["rows"]
            row["rows"]=original["rows"]
            row["row_count_scope"]="full_file_from_verified_previous_scan"
        else:
            row["prefilter_matched_rows"]=""
        file_audit.append(row)
    export_table(out/"source_file_audit.tsv", file_audit)
    df.to_csv(out/"all_aggregated_associations.tsv", sep="\t", index=False, encoding="utf-8")
    df[df.cross_species].to_csv(out/"cross_species_audit_only.tsv", sep="\t", index=False, encoding="utf-8")
    plt.rcParams.update({"font.family":"DejaVu Sans", "font.size":10, "svg.fonttype":"none",
                         "pdf.fonttype":42, "axes.titleweight":"bold"})
    figure1_scenes=[]
    fig, axes=plt.subplots(1,3,figsize=(24,12.5))
    fig.subplots_adjust(left=.025,right=.975,bottom=.14,top=.82,wspace=.12)
    fig.text(.04,.95,"Virus–host associations across three host groups",fontsize=25,fontweight="bold",color=NAVY)
    fig.text(.04,.915,"Viral family islands · virus genus hubs · host genus satellites",fontsize=14,color="#617086")
    stats=[]
    allnodes=[]; alledges=[]
    for i,(ax,cat) in enumerate(zip(axes,["Plant","Bacteria","Fungi"])):
        subset=classified[classified.category==cat]
        islands=family_scene(subset,"host_genus","fig1:"+cat)
        figure1_scenes.append((cat,islands))
        draw_scene(ax,islands,label_limit=16)
        n_gen=len(subset[["family","genus"]].drop_duplicates())
        n_host=subset.loc[subset.host_genus!="Unclassified host genus","host_genus"].nunique()
        ax.set_title(f"{chr(65+i)}   {cat}\n{len(islands)} families · {n_gen:,} viral genera · {n_host:,} host genera",
                     loc="left",fontsize=12,color=NAVY,pad=24)
        total=int(clean.loc[clean.category==cat,"records"].sum())
        shown=int(subset.records.sum())
        stats.append(dict(category=cat,clean_records=total,plotted_records=shown,
                          missing_viral_family_or_genus_records=total-shown,
                          plotted_families=len(islands),plotted_viral_genera=n_gen,
                          plotted_host_genera=n_host,
                          unclassified_host_genus_records=int(subset.loc[subset.host_genus=="Unclassified host genus","records"].sum())))
        allnodes.extend(n for f in islands for n in f["nodes"])
        alledges.extend(e for f in islands for e in f["edges"])
    handles=[Line2D([],[],marker="D",color="none",markerfacecolor=NAVY,label="Virus genus",markersize=6)]
    handles += [Line2D([],[],marker="o",color="none",markerfacecolor=COLORS[c],label=c+" host genus",markersize=6)
                for c in ["Plant","Bacteria","Fungi"]]
    fig.legend(handles=handles,loc="lower center",bbox_to_anchor=(.5,.075),ncol=4,frameon=False,fontsize=11)
    fig.text(.04,.047,"Taxonomic grouping, not inferred communities. A host genus is repeated when associated with different viral genera.",fontsize=10,color="#617086")
    fig.text(.04,.025,"All classified associations are shown; largest family islands are labelled. Missing viral ranks are retained in the accompanying tables.",fontsize=10,color="#617086")
    save(fig,out/"figure1_three_host_groups")
    export_table(out/"figure1_nodes.tsv",allnodes); export_table(out/"figure1_edges.tsv",alledges)
    export_table(out/"figure1_coverage.tsv",stats)
    interactive(out/"figure1_interactive.html",figure1_scenes,
                "图1｜植物、细菌、真菌：病毒科—属与宿主属关联网络",
                "灰色岛为病毒科，深蓝节点为病毒属，彩色节点为宿主属。同一宿主属在关联不同病毒属时重复显示；所有可分配病毒科、属的关联均显示。")
    # Figure 2 scope is defined by Plant families, not by Plant genera.
    scope=clean[clean.family.isin(plant_families)]
    scope_classified=classified[classified.family.isin(plant_families)]
    family_rows=[]
    genus_rows=[]
    for family in plant_families:
        ff=scope[scope.family==family]
        gs=scope_classified[scope_classified.family==family]
        plant_g=set(gs.loc[gs.category=="Plant","genus"])
        nonplant_g=set(gs.loc[gs.category!="Plant","genus"])
        family_rows.append(dict(family=family,plant_genera=len(plant_g),nonplant_only_genera=len(nonplant_g-plant_g),
                                plant_only_genera=len(plant_g-nonplant_g),shared_genera=len(plant_g&nonplant_g),all_classified_genera=len(plant_g|nonplant_g),
                                host_categories=";".join(sorted(set(ff.category))),
                                records=int(ff.records.sum())))
        for genus,gf in gs.groupby("genus",sort=True):
            cats=sorted(set(gf.category))
            status="Shared Plant/non-Plant" if "Plant" in cats and len(cats)>1 else ("Plant only" if cats==["Plant"] else "Non-Plant only")
            genus_rows.append(dict(family=family,genus=genus,status=status,host_categories=";".join(cats),
                                   unique_taxon_pairs=int(gf.pairs.sum()),records=int(gf.records.sum())))
    islands=family_scene(scope_classified,"category","fig2",include_families=plant_families)
    fig=plt.figure(figsize=(24,18))
    ax=fig.add_axes([.025,.13,.72,.70])
    draw_scene(ax,islands,label_limit=len(islands))
    fig.text(.04,.95,"Host diversity within plant-associated viral families",fontsize=25,fontweight="bold",color=NAVY)
    fig.text(.04,.922,f"Project baseline: {len(plant_families)} viral families · includes genera recorded only in non-plant hosts",fontsize=14,color="#617086")
    status_counts=Counter(r["status"] for r in genus_rows)
    fig.text(.04,.89,"   |   ".join(f'{key}: {status_counts[key]:,}' for key in ["Plant only","Shared Plant/non-Plant","Non-Plant only"]),
             fontsize=12,color=NAVY)
    # Small distribution inset makes the non-plant-only message quantitatively readable.
    barax=fig.add_axes([.79,.25,.195,.56])
    fr=pd.DataFrame(family_rows).sort_values(["nonplant_only_genera","all_classified_genera"],ascending=False).head(22).iloc[::-1]
    y=np.arange(len(fr))
    left=np.zeros(len(fr))
    for field,color,label in [("plant_only_genera","#009E73","Plant only"),
                              ("shared_genera","#7A5195","Shared"),
                              ("nonplant_only_genera","#D55E00","Non-plant only")]:
        values=fr[field].to_numpy()
        barax.barh(y,values,left=left,color=color,height=.65,label=label)
        left+=values
    barax.set_yticks(y,fr.family,fontsize=8)
    barax.set_xlabel("Number of viral genera",fontsize=10)
    barax.set_title("Family composition\nTop 22 by non-plant-only genera",loc="left",fontsize=11,pad=14)
    barax.spines[["top","right","left"]].set_visible(False)
    barax.tick_params(axis="y",length=0)
    barax.legend(frameon=False,fontsize=9,loc="lower right")
    cats=sorted(set(scope_classified.category),key=lambda c:(c!="Plant",c))
    handles=[Line2D([],[],marker="D",color="none",markerfacecolor=color,label="Genus: "+status,markersize=6)
             for status,color in STATUS_COLORS.items()]
    handles += [Line2D([],[],marker="o",color="none",markerfacecolor=COLORS.get(c,"#999"),label=c,markersize=6) for c in cats]
    fig.legend(handles=handles,loc="lower center",bbox_to_anchor=(.5,.07),ncol=7,frameon=False,fontsize=10)
    fig.text(.04,.04,"Baseline family islands contain all classified genera observed in the cleaned host tables, including genera absent from Plant.tsv.",fontsize=10,color="#617086")
    fig.text(.04,.021,"Coloured satellites represent recorded host categories. Shared genus membership does not establish cross-host infection by an individual virus.",fontsize=10,color="#617086")
    save(fig,out/"figure2_plant_family_host_diversity")
    export_table(out/"figure2_nodes.tsv",[n for f in islands for n in f["nodes"]])
    export_table(out/"figure2_edges.tsv",[e for f in islands for e in f["edges"]])
    export_table(out/"plant_family_summary.tsv",family_rows)
    export_table(out/"plant_family_genus_host_status.tsv",genus_rows)
    interactive(out/"figure2_interactive.html",[("全部植物相关病毒科",islands)],
                f"图2｜植物相关的 {len(plant_families)} 个病毒科：属与宿主类别网络",
                "采用项目既定42科清单。病毒属中心节点：绿色=仅植物，紫色=植物/非植物共享，橙色=仅非植物；外围节点颜色表示宿主类别。灰色岛为病毒科；空岛表示没有可分配科、属的记录。")
    summary=dict(plant_family_count=len(plant_families),plant_families=plant_families,
                 observed_plant_family_count=len(observed_plant_families),
                 observed_plant_families_outside_baseline=sorted(set(observed_plant_families)-set(plant_families)),
                 baseline_families_absent_from_plant=sorted(set(plant_families)-set(observed_plant_families)),
                 genus_status_counts=dict(status_counts),figure1_coverage=stats,
                 figure2_classified_records=int(scope_classified.records.sum()),
                 figure2_missing_genus_records=int(scope.records.sum()-scope_classified.records.sum()),
                 excluded_categories=["Algae","Unknown","Environmental_NCBI","Animal"],
                 cross_species_in_main_figures=False)
    (out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    readme=f"""# 病毒—宿主科属网络图

数据来源：`{data['source']}`，读取日期：2026-11-08。

本次使用清洗后主表，沿用已有跨宿主分析口径，排除 Unknown、Environmental_NCBI、
Algae 与拆分前的 Animal 类别。miss 不纳入；cross_species 独立保留核查，不混入主图。
两张图都是按病毒科、属分组的真实关联网络，布局距离不表示进化距离或宿主相似度，
没有添加推断的病毒—病毒边，也没有执行 K-means、UMAP 或社区检测。

## 图1

植物、细菌、真菌各一个面板。灰色岛为病毒科，深蓝菱形为病毒属，
彩色节点为宿主属。宿主属节点按“类别、病毒科、病毒属、宿主属”上下文重复显示，
以便把同一病毒属的宿主聚在一起。因此图中节点总数不是独立宿主属数。
连线代表表内存在的关联；所有节点大小固定，不代表感染能力或序列数量。
仅有完整病毒科、属的记录进入主图；缺失分类的覆盖率见 figure1_coverage.tsv。
宿主缺失属显示为 Unclassified host genus，并非一个真实属。
静态图仅标注每个面板最大的16个科，完整名称在交互图及节点表中。

## 图2

采用项目 data/site/plant_virus_taxonomy_crosswalk.tsv 内 In_strict_baseline=1 的 **{len(plant_families)} 科**。
当前 Plant.tsv 实际出现 {len(observed_plant_families)} 个已命名病毒科；两者差异见 plant_family_scope_comparison.tsv。
先选基线科，再从所有纳入的宿主类别中取出这些科的属；空岛表示无可分配科、属的记录。
中心菱形为病毒属：绿色=仅植物，紫色=植物/非植物共享，橙色=仅非植物。
彩色卫星节点为宿主类别，而非宿主物种；仅非植物宿主的属也保留。
Plant only：{status_counts['Plant only']} 属；
Shared Plant/non-Plant：{status_counts['Shared Plant/non-Plant']} 属；
Non-Plant only：{status_counts['Non-Plant only']} 属。
“only”仅表示当前纳入数据内的记录分布，不是生物学上的宿主专一性结论。
右侧条形图分别显示植物独有、植物/非植物共享及仅非植物宿主的属数。
这些统计不使用交叉衍生目录，也不代表已经证实的跨界感染。
缺少病毒属的 {summary['figure2_missing_genus_records']:,} 条记录保留在聚合表中。

## 去重与计数

在各来源内，按 accession、病毒taxid、宿主taxid、类别及病毒科属去除重复行；
每个聚合单元的 unique_taxon_pairs 按病毒taxid与宿主taxid去重，缺失taxid时回退名称。
跨不同科属/宿主分类上下文的计数相加是关联计数，不是全库独立病毒数或宿主数。
records 为去重后的 accession 关联记录数，不用于布局或节点大小。
病毒谱系按项目既有固定列位解析：Family=5、Genus=6；宿主同样按项目8级谱系取列位。
未引入新的在线分类学修订。

## 文件

figure1_three_host_groups 与 figure2_plant_family_host_diversity 均有 PNG（300 dpi）、PDF、SVG。
figure1_interactive.html / figure2_interactive.html 无需联网，支持搜索、悬停、缩放与平移。
节点表中的 x/y 是确定性布局坐标；不同图、不同面板之间不应比较坐标距离。
source_file_audit.tsv 记录源文件行数、保留行数、重复行数和 SHA256。
宿主类别以清洗后文件名为准；原表 Host_Category 有遗留 Animal 汇总标签，未用其覆盖细分类别。
all_aggregated_associations.tsv 包含缺失分类及交叉目录的独立标记。

在本项目根目录复现绘图：

```powershell
python src/db_builder/host_classify/13_plot_host_taxonomy_clusters.py
```

若使用独立交付包，可直接在包目录运行 `python 13_plot_host_taxonomy_clusters.py`。
Python依赖见 requirements.txt；绘图从 aggregated_data.json 读取，不需要连接服务器。

刷新服务器汇总数据：

```powershell
python src/db_builder/host_classify/collect_network_data.py
```

SSH密码交互输入或通过 SSH_PASSWORD 环境变量提供，脚本不保存密码。
"""
    (out/"README.md").write_text(readme,encoding="utf-8")
    print(json.dumps({"output":str(out.resolve()),"baseline_families":len(plant_families),
                      "genus_status_counts":dict(status_counts),"figure1_coverage":stats},ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()

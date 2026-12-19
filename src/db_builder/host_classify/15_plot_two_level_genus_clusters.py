"""Family islands, host-category subclusters, and genus membership dots.

All drawn lines connect repeated displays of the SAME shared viral genus.
"""
import argparse
import csv
import hashlib
import html
import importlib.util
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
import openpyxl
import pandas as pd

HERE = Path(__file__).resolve().parent
helper = HERE/"13_plot_host_taxonomy_clusters.py"
spec = importlib.util.spec_from_file_location("previous_plot_helpers", helper)
helpers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helpers)
COLORS = {**helpers.COLORS, "No clean records":"#A4ACB8", "No records in these hosts":"#A4ACB8"}
PURPLE = "#9153BA"
NAVY = "#25354C"
GOLDEN = math.pi*(3-math.sqrt(5))


def table(path, rows):
    if rows:
        pd.DataFrame(rows).to_csv(path, sep="\t", index=False, encoding="utf-8")
    else:
        path.write_text("",encoding="utf-8")


def sheet_records(path, sheet):
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    iterator = workbook[sheet].iter_rows(values_only=True)
    header = next(iterator)
    rows = [{str(k).strip():str(v or "").strip() for k,v in zip(header,line) if k}
            for line in iterator if any(line)]
    workbook.close()
    return rows


def build_scene(frame, curated, placeholders=False, missing_label="No clean records"):
    """A dot is a (current viral family, viral genus, recorded host category)."""
    catsets = frame.groupby(["family","genus"]).category.agg(set).to_dict()
    grouped = {f:part for f,part in frame.groupby("family")}
    fams = sorted(set(grouped) | ({f for f,g in curated} if placeholders else set()))
    islands=[]
    genus_rows=[]
    for family_number,family in enumerate(fams,start=1):
        ff=grouped.get(family,frame.iloc[:0])
        byhost=defaultdict(list)
        for (fam,genus),cats in sorted(catsets.items()):
            if fam!=family:
                continue
            status=("Plant/non-Plant shared" if "Plant" in cats and len(cats)>1 else
                    ("Plant records only" if cats=={"Plant"} else "Non-Plant records only"))
            genus_rows.append(dict(family=fam,genus=genus,status=status,
                                   in_project_plant_genus_baseline=(fam,genus) in curated,
                                   host_categories=";".join(sorted(cats))))
            for cat in sorted(cats):
                byhost[cat].append((genus,status))
        if placeholders:
            for fam,genus in sorted(curated):
                if fam==family and (fam,genus) not in catsets:
                    byhost[missing_label].append((genus,"No clean records"))
                    genus_rows.append(dict(family=fam,genus=genus,status="No clean records",
                                           in_project_plant_genus_baseline=True,host_categories=""))
        host_data=[]
        for cat,members in sorted(byhost.items(),key=lambda item:(item[0]!="Plant",item[0])):
            radius=.25+.155*math.sqrt(len(members))
            host_data.append(dict(category=cat,members=members,radius=radius))
        xy,enclosing=helpers.pack([h["radius"]+.16 for h in host_data],seed=19)
        if host_data and host_data[0]["category"]=="Plant" and xy[0,0]>0:
            xy*=-1
        nodes=[]; groups=[]
        for host,center in zip(host_data,xy):
            cat=host["category"];members=host["members"];r=host["radius"]
            groups.append(dict(category=cat,x=float(center[0]),y=float(center[1]),radius=r,
                               family=family,n_dots=len(members)))
            for i,(genus,status) in enumerate(members):
                theta=i*GOLDEN
                rho=(r-.13)*math.sqrt((i+.45)/(len(members)+.2))
                point=center+rho*np.array([math.cos(theta),math.sin(theta)])
                gf=ff[(ff.genus==genus)&(ff.category==cat)]
                nodes.append(dict(id=family+"|"+genus+"|"+cat,family=family,genus=genus,
                                  category=cat,status=status,
                                  in_project_plant_genus_baseline=(family,genus) in curated,
                                  x=float(point[0]),y=float(point[1]),
                                  records=int(gf.records.sum()),taxon_pair_contexts=int(gf.pairs.sum()),
                                  color=PURPLE if status=="Plant/non-Plant shared" else COLORS.get(cat,"#999999")))
        bygenus=defaultdict(list)
        for node in nodes:
            bygenus[node["genus"]].append(node)
        edges=[]
        for genus,members in bygenus.items():
            plant=next((n for n in members if n["category"]=="Plant"),None)
            if plant is None or plant["status"]!="Plant/non-Plant shared":
                continue
            for node in members:
                if node is not plant:
                    edges.append(dict(source=plant["id"],target=node["id"],family=family,genus=genus,
                                      source_host="Plant",target_host=node["category"],
                                      meaning="same viral genus displayed in two host clusters"))
        islands.append(dict(family=family,family_number=family_number,radius=enclosing+.45,groups=groups,nodes=nodes,edges=edges))
    centers,_=helpers.pack([f["radius"] for f in islands],seed=43)
    for island,center in zip(islands,centers):
        island["center"]=center
        for item in island["nodes"]+island["groups"]:
            item["x"]+=float(center[0]);item["y"]+=float(center[1])
    return islands,genus_rows


def draw(ax,islands,label_limit):
    nodes=[n for f in islands for n in f["nodes"]]
    node_by_id={n["id"]:n for n in nodes}
    segments=[]
    for island in islands:
        ax.add_patch(Circle(island["center"],island["radius"],facecolor="#F5F6F8",
                            edgecolor="#D4DAE3",linewidth=.8,zorder=0))
        for group in island["groups"]:
            color=COLORS.get(group["category"],"#999999")
            ax.add_patch(Circle((group["x"],group["y"]),group["radius"],
                                facecolor=matplotlib.colors.to_rgba(color,.065),
                                edgecolor=matplotlib.colors.to_rgba(color,.33),
                                linewidth=.6,linestyle=(0,(2,2)),zorder=1))
            if len(islands)<=50:
                ax.text(group["x"],group["y"]+group["radius"]+.025,
                        group["category"].replace("Animal_other","Other animal"),
                        ha="center",va="bottom",fontsize=5.3,color="#647086",zorder=4)
        for e in island["edges"]:
            a,b=node_by_id[e["source"]],node_by_id[e["target"]]
            segments.append([(a["x"],a["y"]),(b["x"],b["y"])])
    if segments:
        ax.add_collection(LineCollection(segments,colors=PURPLE,linewidths=.9,alpha=.52,zorder=2))
    for color in sorted({n["color"] for n in nodes}):
        selected=[n for n in nodes if n["color"]==color]
        ax.scatter([n["x"] for n in selected],[n["y"] for n in selected],s=18 if len(islands)<=50 else 10,
                   c=color,edgecolors="white",linewidths=.35,zorder=3)
    top=sorted(islands,key=lambda f:len(f["nodes"]),reverse=True)[:label_limit]
    for island in top:
        x,y=island["center"]
        ax.text(x,y+island["radius"]+.06,f'{island["family_number"]:02d}  {island["family"]}',ha="center",va="bottom",
                fontsize=7.4,color=NAVY,fontweight="bold",zorder=5,
                bbox=dict(facecolor="white",edgecolor="none",alpha=.85,pad=.6))
    if islands:
        low=np.array([f["center"]-f["radius"] for f in islands]).min(0)
        high=np.array([f["center"]+f["radius"] for f in islands]).max(0)
        pad=(high-low)*.035+.25
        ax.set_xlim(low[0]-pad[0],high[0]+pad[0]);ax.set_ylim(low[1]-pad[1],high[1]+pad[1])
    ax.set_aspect("equal");ax.axis("off")


def interactive(path,islands,title,note):
    low=np.array([f["center"]-f["radius"] for f in islands]).min(0)
    high=np.array([f["center"]+f["radius"] for f in islands]).max(0)
    factor=1250/max(high-low)
    def xy(x,y):
        return (x-low[0])*factor+35,(high[1]-y)*factor+35
    content=[]
    allnodes=[n for f in islands for n in f["nodes"]]
    byid={n["id"]:n for n in allnodes}
    for family in islands:
        x,y=xy(*family["center"]);r=family["radius"]*factor
        content.append(f'<circle class="family-boundary" data-family="{html.escape(family["family"],quote=True)}" data-family-number="{family["family_number"]}" cx="{x:.3f}" cy="{y:.3f}" r="{r:.3f}" fill="#f5f6f8" stroke="#d4dae3" stroke-width=".6"/>')
        content.append(f'<text x="{x:.3f}" y="{y-r-3:.3f}" text-anchor="middle" font-size="7" font-weight="bold">{family["family_number"]:02d}  {html.escape(family["family"])}</text>')
        for group in family["groups"]:
            x,y=xy(group["x"],group["y"]);r=group["radius"]*factor;color=COLORS.get(group["category"],"#999")
            content.append(f'<circle class="host-subcluster" cx="{x:.3f}" cy="{y:.3f}" r="{r:.3f}" fill="{color}" fill-opacity=".07" stroke="{color}" stroke-opacity=".3" stroke-width=".5" stroke-dasharray="2 2"/>')
            content.append(f'<text x="{x:.3f}" y="{y-r-1:.3f}" text-anchor="middle" font-size="5" fill="#647086">{html.escape(group["category"])}</text>')
        for edge in family["edges"]:
            a,b=byid[edge["source"]],byid[edge["target"]]
            x1,y1=xy(a["x"],a["y"]);x2,y2=xy(b["x"],b["y"])
            key=html.escape(family["family"]+"|"+edge["genus"],quote=True)
            content.append(f'<line class="bridge" data-genus="{key}" x1="{x1:.3f}" y1="{y1:.3f}" x2="{x2:.3f}" y2="{y2:.3f}" stroke="{PURPLE}" opacity=".5" stroke-width=".8"/>')
    for n in allnodes:
        x,y=xy(n["x"],n["y"])
        info=f'{n["family"]} / {n["genus"]} | {n["category"]} | {n["status"]} | records: {n["records"]} | project plant-genus baseline: {n["in_project_plant_genus_baseline"]}'
        key=html.escape(n["family"]+"|"+n["genus"],quote=True)
        content.append(f'<circle class="node" data-genus="{key}" data-search="{html.escape(info.lower(),quote=True)}" cx="{x:.3f}" cy="{y:.3f}" r="2.5" fill="{n["color"]}" stroke="white" stroke-width=".45"><title>{html.escape(info)}</title></circle>')
    w=(high[0]-low[0])*factor+70;h=(high[1]-low[1])*factor+70
    legend=" ".join(f'<span style="margin-right:16px;color:{color}">● {html.escape(cat)}</span>'
                    for cat,color in [("Plant records only",COLORS["Plant"]),("Plant/non-Plant shared",PURPLE)]+
                    [(c,COLORS[c]) for c in sorted({n["category"] for n in allnodes}) if c!="Plant"])
    document="""<!doctype html><html lang="zh"><meta charset="utf-8"><title>__TITLE__</title>
<style>body{font:15px system-ui;color:#25354c;margin:24px}p{max-width:1200px;line-height:1.7}
svg{width:100%;height:82vh;display:block;border:1px solid #ddd;touch-action:none}
input{padding:9px;width:360px}button{padding:9px;margin:8px}
.dim{opacity:.07}.highlight{stroke:#111!important;stroke-width:1.6!important;opacity:1!important}</style>
<h1>__TITLE__</h1><p>__NOTE__</p><p>__LEGEND__</p>
<input id="q" placeholder="搜索病毒科、病毒属或宿主类别"><button id="reset">重置</button>
<p>仅编号01–42的实线外圈表示病毒科；科内的彩色虚线小圈是宿主子簇，不是额外的科。每个点均为病毒属。共享属按宿主类别重复显示，紫线连接同一个属的不同显示位置。悬停查看名称；滚轮缩放、拖动平移。</p>
<svg viewBox="__BOX__" data-original="__BOX__">__SVG__</svg><script>
const svg=document.querySelector('svg'),q=document.querySelector('#q');
q.oninput=()=>{let t=q.value.trim().toLowerCase();document.querySelectorAll('.node').forEach(n=>n.classList.toggle('dim',!!t&&!n.dataset.search.includes(t)));};
document.querySelectorAll('.node').forEach(n=>{n.onpointerenter=()=>{document.querySelectorAll('[data-genus]').forEach(m=>{if(m.dataset.genus===n.dataset.genus)m.classList.add('highlight');});};
n.onpointerleave=()=>document.querySelectorAll('.highlight').forEach(m=>m.classList.remove('highlight'));});
svg.addEventListener('wheel',e=>{e.preventDefault();let v=svg.viewBox.baseVal,p=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse()),k=e.deltaY>0?1.15:1/1.15;svg.setAttribute('viewBox',[p.x+(v.x-p.x)*k,p.y+(v.y-p.y)*k,v.width*k,v.height*k].join(' '));},{passive:false});
let start=null;svg.onpointerdown=e=>{start=[e.clientX,e.clientY,svg.viewBox.baseVal.x,svg.viewBox.baseVal.y];svg.setPointerCapture(e.pointerId);};
svg.onpointermove=e=>{if(!start)return;let v=svg.viewBox.baseVal,s=svg.getScreenCTM().a;svg.setAttribute('viewBox',[start[2]-(e.clientX-start[0])/s,start[3]-(e.clientY-start[1])/s,v.width,v.height].join(' '));};
svg.onpointerup=()=>start=null;svg.onpointercancel=()=>start=null;
document.querySelector('#reset').onclick=()=>{q.value='';q.oninput();svg.setAttribute('viewBox',svg.dataset.original);};
</script></html>"""
    for a,b in {"__TITLE__":html.escape(title),"__NOTE__":html.escape(note),"__LEGEND__":legend,
                "__BOX__":f"0 0 {w:.3f} {h:.3f}","__SVG__":"".join(content)}.items():
        document=document.replace(a,b)
    path.write_text(document,encoding="utf-8")


def render(out,stem,islands,genus_rows,title,subtitle):
    assert len(islands)==42 and len({f["family"] for f in islands})==42
    fig=plt.figure(figsize=(23,19))
    ax=fig.add_axes([.025,.11,.95,.74])
    fig.text(.04,.96,title,fontsize=24,fontweight="bold",color=NAVY)
    fig.text(.04,.93,subtitle,fontsize=12,color="#617086")
    counts=Counter(r["status"] for r in genus_rows)
    n_dots=sum(len(f["nodes"]) for f in islands)
    n_lines=sum(len(f["edges"]) for f in islands)
    fig.text(.04,.905,f'{len(islands)} families | {len(genus_rows):,} unique viral genera | {n_dots:,} membership dots | {n_lines:,} same-genus bridges',
             fontsize=11,color=NAVY)
    draw(ax,islands,label_limit=len(islands) if len(islands)<=50 else 32)
    categories=sorted({n["category"] for f in islands for n in f["nodes"]})
    handles=[Line2D([],[],marker="o",color="none",markerfacecolor=COLORS["Plant"],label="Plant records only",markersize=6),
             Line2D([],[],marker="o",color="none",markerfacecolor=PURPLE,label="Plant/non-Plant shared genus",markersize=6),
             Line2D([],[],color=PURPLE,label="Same genus across host clusters",linewidth=1.3)]
    handles += [Line2D([],[],marker="o",color="none",markerfacecolor=COLORS.get(c,"#999"),label=c,markersize=6)
                for c in categories if c!="Plant"]
    fig.legend(handles=handles,loc="lower center",bbox_to_anchor=(.5,.065),ncol=7,fontsize=9,frameon=False)
    fig.text(.04,.038,"Exactly 42 numbered solid outer circles = viral families. Dashed inner circles = host subclusters, not additional families. Dots = viral genera.",fontsize=9,color="#617086")
    fig.text(.04,.02,"Purple lines link the SAME genus, not different genera. Host-record patterns are not classifier accuracy; genus classifier accuracy is not independently validated in this release (see REVIEW: HMM leakage; open-set false-call 46-54%).",fontsize=9,color="#617086")
    helpers.save(fig,out/stem)
    table(out/(stem+"_nodes.tsv"),[n for f in islands for n in f["nodes"]])
    table(out/(stem+"_bridges.tsv"),[e for f in islands for e in f["edges"]])
    table(out/(stem+"_genera.tsv"),genus_rows)
    table(out/(stem+"_families.tsv"),[
        dict(family_number=f["family_number"],family=f["family"],
             unique_genera=len({n["genus"] for n in f["nodes"]}),
             membership_dots=len(f["nodes"]),host_subclusters=len(f["groups"])) for f in islands])
    interactive(out/(stem+"_interactive.html"),islands,title,
                "两层分组：外层按病毒科，科内按宿主类别；点均为病毒属。绿色、紫色按清洗后宿主记录定义，不表示分类器预测正确或错误。灰色属仅表示项目植物属基线中存在、清洗表无可分配记录。")
    return dict(families=len(islands),unique_genera=len(genus_rows),membership_dots=n_dots,
                purple_same_genus_bridges=n_lines,status_counts=dict(counts))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,default=HERE/"network_figures_20261108/aggregated_data.json")
    p.add_argument("--audit-dir",type=Path,default=HERE/"network_audit_20261108")
    p.add_argument("--output-dir",type=Path,default=HERE/"network_two_level_20261108")
    args=p.parse_args();out=args.output_dir;out.mkdir(parents=True,exist_ok=True)
    data=json.loads(args.input.read_text(encoding="utf-8"))
    raw=pd.DataFrame(data["edges"])
    msl=args.audit_dir/"ICTV_Master_Species_List_2025_MSL41.v1.xlsx"
    vmr=args.audit_dir/"VMR_MSL41.v1.20260729.xlsx"
    mslrows=sheet_records(msl,"MSL")
    vmrrows=sheet_records(vmr,"VMR MSL41")
    mslg=defaultdict(set)
    for r in mslrows:
        if r["Genus"] and r["Family"]:mslg[r["Genus"]].add(r["Family"])
    genusfamily={g:next(iter(fs)) for g,fs in mslg.items() if len(fs)==1}
    baseline_path=HERE.parent.parent.parent/"src/web/site/phylo/data/plant_taxa.tsv"
    if not baseline_path.exists():baseline_path=args.audit_dir/"project_plant_taxa.tsv"
    with baseline_path.open(encoding="utf-8") as f:
        curated={(r["family"],r["genus"]) for r in csv.DictReader(f,delimiter="\t") if r["rank"]=="genus"}
    families={f for f,g in curated}
    assert len(curated)==200 and len(families)==42
    assert all(genusfamily.get(g)==f for f,g in curated),"Project baseline not consistent with current MSL"
    raw["original_family"]=raw.family
    raw["current_family"]=raw.genus.map(genusfamily)
    remaps=raw[(raw.current_family.notna())&(raw.current_family!=raw.family)]
    table(out/"family_remapping_audit.tsv",remaps.to_dict("records"))
    table(out/"unresolved_or_legacy_genus_records.tsv",raw[raw.current_family.isna()].to_dict("records"))
    current=raw[(~raw.cross_species)&raw.current_family.notna()].copy()
    current["family"]=current.current_family
    table(out/"current_taxonomy_aggregated_associations.tsv",current.to_dict("records"))
    scope=current[current.family.isin(families)]
    original_plant={(r["family"],r["genus"]) for r in data["edges"]
                    if not r["cross_species"] and r["category"]=="Plant" and r["family"] in families
                    and r["genus"]!="Unclassified virus genus"}
    observed_plant=set(map(tuple,scope.loc[scope.category=="Plant",["family","genus"]].drop_duplicates().to_numpy()))
    observed_all=set(map(tuple,scope[["family","genus"]].drop_duplicates().to_numpy()))
    genus_audit=[]
    for f,g in sorted(curated|original_plant|observed_all):
        cats=sorted(set(scope.loc[(scope.family==f)&(scope.genus==g),"category"]))
        genus_audit.append(dict(family=f,genus=g,in_project_plant_genus_baseline=(f,g) in curated,
                                raw_plot_had_plant_record=(f,g) in original_plant,
                                current_clean_plant_record=(f,g) in observed_plant,
                                current_clean_categories=";".join(cats),
                                current_msl_family=genusfamily.get(g,"Unresolved legacy genus")))
    table(out/"plant_genus_reconciliation.tsv",genus_audit)
    table(out/"project_plant_genus_baseline.tsv",[dict(family=f,genus=g) for f,g in sorted(curated)])
    # Do not silently add the newly plant-labelled Guaicovirus row to a fixed 42-family project baseline.
    vmr_plant={(r["Family"],r["Genus"]) for r in vmrrows if r.get("Host source") in {"plants","invertebrates, plants"} and r.get("Genus")}
    additions=[r for r in vmrrows if r.get("Host source") in {"plants","invertebrates, plants"} and
               r.get("Family") not in families and r.get("Genus")=="Guaicovirus"]
    table(out/"new_vmr_plant_label_pending_review.tsv",additions)
    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":10,"svg.fonttype":"none","pdf.fonttype":42})
    first=scope[scope.category.isin(["Plant","Bacteria","Fungi"])]
    islands1,rows1=build_scene(first,curated,placeholders=True,missing_label="No records in these hosts")
    assert {f["family"] for f in islands1}==families
    stats1=render(out,"figure1_three_hosts_two_levels",islands1,rows1,
                  "42 plant-associated viral families: Plant, Bacteria and Fungi",
                  "Exactly 42 numbered family circles | Within each family: host-category subclusters containing viral genus dots")
    islands2,rows2=build_scene(scope,curated,placeholders=True)
    assert {f["family"] for f in islands2}==families
    stats2=render(out,"figure2_plant42_two_levels",islands2,rows2,
                  "Two-level clustering within the 42 plant-associated viral families",
                  "Family → host-category cluster → viral genus dots | Purple bridges connect the same Plant/non-Plant shared genus")
    current_check=json.loads((args.audit_dir/"current_server_plant.json").read_text(encoding="utf-8"))
    report=dict(verified_date="2026-11-08",official_msl="2025 MSL41.v1",
                official_vmr="VMR_MSL41.v1.20260729",
                official_msl_sha256=hashlib.sha256(msl.read_bytes()).hexdigest(),
                official_vmr_sha256=hashlib.sha256(vmr.read_bytes()).hexdigest(),
                server_plant_file=next(f for f in current_check["files"] if f["name"]=="Plant.tsv"),
                server_plant_sha256=current_check["plant_sha256"],
                project_plant_genera=len(curated),project_plant_families=len(families),
                raw_figure_plant_genera_in42=len(original_plant),
                current_clean_plant_genera_in42=len(observed_plant),
                baseline_genera_without_any_clean_records=sorted([list(x) for x in curated-observed_all]),
                baseline_genera_without_clean_plant_records=sorted([list(x) for x in curated-observed_plant]),
                plant_record_genera_outside_curated_baseline=sorted([list(x) for x in observed_plant-curated]),
                classifier_accuracy_called=.925,classifier_accuracy_all=.911,
                accuracy_source="src/tools/acvirus_plant/pipeline/REVIEW.md (2026-11-02); independent classifier evaluation",
                latest_vmr_new_plant_label_pending_review=[{k:r.get(k) for k in ["Family","Genus","Species","Host source","Virus name(s)"]} for r in additions],
                figure1=stats1,figure2=stats2)
    (out/"audit_summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    readme=f"""# 两层聚类修正版（2026-11-08）

独立交付包复现：安装 requirements.txt 中的依赖后运行 `python reproduce.py`。
图片、交互版和表格均写入本包目录；无需再次连接服务器。

每个点代表病毒属；不再绘制宿主节点。外层为病毒科，科内的浅色子簇为宿主类别。
两张图都严格限定同一42科清单。仅01–42编号的实线外圈代表科；
科内彩色虚线小圈是宿主子簇，不应计作额外的科。逐科编号见各图的 _families.tsv。
同一属存在多个宿主类别时按类别重复显示；独立属数与显示点数分别报告。
绿色表示当前清洗记录仅见于植物；紫色表示同时有植物和非植物记录。
紫线仅连接同一个属在植物簇与非植物簇中的显示点，不表示不同属之间的生物学关系。
其他宿主类别各自形成子簇；宿主模式来自清洗表，不等于分类器预测的对错。

## 数据与版本核查

- 服务器 Plant.tsv 共 {current_check['plant_rows']:,} 行，修改时间为 2026-06-01 14:07（北京时间），
  SHA256 与上一版绘图输入一致。2026-11-08 重新读取不等于数据更新至该日期。
- 官网当前 MSL 为 2025 MSL41.v1；当前 VMR 为 2026-07-29 发布版本。
  下载原件、官网页面快照及校验和均保留在 network_audit_20261108。
- 本项目植物病毒属基线为42科、200属；不使用 Plant.tsv 中是否出现来替代这个分类基线。
- 依据当前 MSL 按唯一现行属名修正所属科，保留原始科字段和逐条修正表。
  Ourmiavirus 从 Botourmiaviridae 归入 Ourmiaviridae；
  Betarhizoulivirus / Rhizoulivirus 归入 Rhizouliviridae，不属于42科范围。
- Nucleorhabdovirus 为非现行属名，在缺少种级映射时不猜测其新属；保留在待核对表。
- 42科内当前清洗表中有植物记录的现行属为 {len(observed_plant)}；
  它与项目200属基线是不同集合，差异见 plant_genus_reconciliation.tsv。
- 基线中 {len(curated-observed_all)} 个属在本次全部纳入的清洗关联中都没有记录，图2以灰色点、
  No clean records 子簇显示，不虚构植物—其他宿主连线。
- Magoulivirus 属于项目植物病毒属基线，当前仅有真菌分表记录：
  其点的宿主记录颜色不表示“该属不是植物病毒”，悬停与核对表保留基线归属。
- 新版 VMR 有 Guaicovirus culicis 的 exemplar 标注 plants，
  同种另有 invertebrates 记录；该条与项目既定42科范围不同，列入待复核表，
  没有直接更改项目基线或声称其生物学归属已核实。

## 约93%的含义

src/tools/acvirus_plant/pipeline/REVIEW.md（2026-11-02）记录属级分类器 5折准确率：
分类器准确率未在本发布包独立验证（REVIEW 记录 HMM 训练集泄漏、开集 false-call 46-54%）。
这是独立评估指标，不是植物独占属比例，也不是图中绿色点的比例。
本图不将共享属或非植物宿主记录判为分类错误，也不把绿色比例强制调整成93%。

## 两张图

图1：严格限定既定42科，只展示植物、细菌、真菌类别的记录；科内按宿主类别分簇。
No records in these hosts 表示基线属在这三个展示类别中没有记录，并非断言全库无记录。
本次这42科范围内没有匹配到可绘制的细菌宿主属记录，故图1实际显示植物、真菌子簇。
图2：既定42科内全部纳入宿主类别；包含非植物属，并补上200属基线中缺少清洗记录的7个属。
灰色外圈表示分类分组，内部距离是布局，不是进化距离、预测置信度或聚类准确率。
cross_species/miss 未混入主图；Unknown/Environmental_NCBI/Algae/拆分前Animal 仍排除。
当前宿主类别取自清洗后文件名，不使用遗留 Host_Category=Animal 标签覆盖细分。
未对原始服务器数据做修改；仅转换绘图副本中的现行属—科对应关系。

图1统计：{json.dumps(stats1,ensure_ascii=False)}

图2统计：{json.dumps(stats2,ensure_ascii=False)}
"""
    (out/"README.md").write_text(readme,encoding="utf-8")
    print(json.dumps({k:report[k] for k in ["project_plant_genera","current_clean_plant_genera_in42","figure1","figure2"]},ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()

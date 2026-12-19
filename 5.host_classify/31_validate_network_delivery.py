"""Independent checks and a concise Chinese report for the completed delivery."""
import json
from pathlib import Path
import pandas as pd

HERE = Path(__file__).resolve().parent
AUDIT = HERE / "network_bridge_audit_20261108"
OUT = HERE / "network_corrected_20261108"
summary = json.loads((OUT / "validation_summary.json").read_text(encoding="utf-8"))
full = json.loads((AUDIT / "full42_taxonomy_summary.json").read_text(encoding="utf-8"))
genus = pd.read_csv(OUT / "corrected_genus_status_all335.tsv", sep="\t", keep_default_na=False)
inventory = pd.read_csv(AUDIT / "complete_42_family_genus_inventory.tsv", sep="\t")
msl = pd.read_excel(HERE / "network_audit_20261108/ICTV_Master_Species_List_2025_MSL41.v1.xlsx", sheet_name="MSL")
msl_pairs = set(msl[["Family", "Genus"]].dropna().itertuples(index=False, name=None))
expected = set(inventory[["family", "genus"]].itertuples(index=False, name=None))
checks = []


def verify(name, condition):
    checks.append(dict(check=name, passed=bool(condition)))
    assert condition, name


verify("All 335 genera match current ICTV family assignments", expected <= msl_pairs and len(expected) == 335)
verify("Genus status table contains exactly the complete inventory",
       set(genus[["family", "genus"]].itertuples(index=False, name=None)) == expected)
verify("Project plant baseline remains 200 unique genera", int(genus.in_project_plant_genus_baseline.sum()) == 200)
for stem, stats in summary["figures"].items():
    nodes = pd.read_csv(OUT / (stem + "_nodes.tsv"), sep="\t")
    edges = pd.read_csv(OUT / (stem + "_bridges.tsv"), sep="\t")
    families = pd.read_csv(OUT / (stem + "_families.tsv"), sep="\t")
    verify(stem + ": exactly 42 numbered families", len(families) == 42 and
           set(families.family_number) == set(range(1, 43)) and families.family.nunique() == 42)
    verify(stem + ": exactly 335 unique genus/family pairs",
           set(nodes[["family", "genus"]].itertuples(index=False, name=None)) == expected)
    verify(stem + ": unique membership node IDs", nodes.id.nunique() == len(nodes))
    actual_nodes = nodes[~nodes.category.isin(["No clean records", "No selected-host records"])]
    status_lookup = genus.set_index("genus").status.to_dict()
    verify(stem + ": node status uses all-host evidence consistently",
           all(r.status == status_lookup[r.genus] for r in actual_nodes.itertuples()))
    verify(stem + ": no unknown genera", set(nodes[["family", "genus"]].itertuples(index=False, name=None)) <= msl_pairs)
    by_id = nodes.set_index("id")
    valid = True
    for row in edges.itertuples():
        a, b = by_id.loc[row.source], by_id.loc[row.target]
        valid &= (a.genus == b.genus == row.genus and a.family == b.family == row.family and
                  a.category == "Plant" and b.category != "Plant")
    verify(stem + ": all bridges connect same genus within same family", valid)
    html = (OUT / (stem + "_interactive.html")).read_text(encoding="utf-8")
    verify(stem + ": interactive has exactly 42 family boundaries", html.count('class="family-boundary"') == 42)
    verify(stem + ": interactive node count agrees", html.count('class="node"') == len(nodes))
    verify(stem + ": published counts agree", len(nodes) == stats["membership_dots"] and len(edges) == stats["bridges"])
decisions = pd.read_csv(OUT / "all31_bridges_corrected_decisions.tsv", sep="\t")
edges = pd.read_csv(OUT / "figure2_all_hosts_corrected_bridges.tsv", sep="\t")
keep = decisions[decisions.retained_in_corrected_graph]
verify("All plotted purple bridges are covered by retained audit decisions",
       set(keep[["genus", "nonplant_category"]].itertuples(index=False, name=None)) ==
       set(edges[["genus", "target_host"]].itertuples(index=False, name=None)))
for g, host in [("Begomovirus", "Arachnida"), ("Orthotospovirus", "Arachnida"),
                ("Orthotospovirus", "Protist"), ("Potyvirus", "Protist"),
                ("Alohovirus", "Mammalia"), ("Janusivirus", "Mammalia"), ("Laulavirus", "Oomycetes")]:
    verify(f"Erroneous/unsupported bridge removed: {g}/{host}",
           not ((edges.genus == g) & (edges.target_host == host)).any())
proportions = pd.read_csv(OUT / "corrected_proportions.tsv", sep="\t")
for name, part in proportions.groupby("denominator_name"):
    verify("Proportion denominator reconciles: " + name,
           part.genera.sum() == part.denominator.iloc[0] and abs(part.percent.sum() - 100) < 1e-8)
corrected = pd.read_csv(OUT / "corrected_shared_genus_records.tsv.gz", sep="\t")
quarantine = pd.read_csv(OUT / "quarantined_records.tsv", sep="\t")
duplicates = pd.read_csv(OUT / "removed_duplicate_associations.tsv", sep="\t")
verify("Shared-genus record conservation", len(corrected) + len(quarantine) + len(duplicates) == summary["input_records"])
verify("Pylecuvirus is restored from obsolete Begomovirus assignment", ((corrected.genus == "Pylecuvirus") &
       (corrected.virus_taxid.astype(str) == "2683337")).any())
scope = pd.read_csv(OUT / "corrected_aggregated_associations.tsv", sep="\t")
eligible = full["status_records"]["retained_current_genus"] + full["status_records"]["updated_to_current_genus"]
verify("Full-scope record conservation", int(scope.records.sum()) ==
       eligible - len(quarantine) - len(duplicates) - full["restored_records_quarantined_by_source"])
source = json.loads((AUDIT / "all_source_validation_summary.json").read_text(encoding="utf-8"))
restored_source = json.loads((AUDIT / "restored_source_summary.json").read_text(encoding="utf-8"))
verify("Both endpoints retrieved without missing accessions", source["unique_accessions_requested"] == source["unique_accessions_retrieved"])
verify("Restored-source accessions retrieved without missing records",
       restored_source["requested_unique_accessions"] == restored_source["retrieved_unique_accessions"])
report = dict(checks=checks, passed=len(checks), failed=0, scope_records=int(scope.records.sum()))
(OUT / "independent_validation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
coverage = pd.read_csv(AUDIT / "family_coverage_42.tsv", sep="\t")
after = genus.groupby(["family", "status"]).size().unstack(fill_value=0)
coverage = coverage.merge(after, left_on="family", right_index=True, how="left")
coverage["corrected_displayed_genera"] = coverage.current_msl_total_genera
coverage.to_csv(OUT / "family_coverage_before_after.tsv", sep="\t", index=False)
outside = genus[(~genus.in_project_plant_genus_baseline) & genus.host_categories.str.split(";").apply(lambda x: "Plant" in x)]
outside.to_csv(OUT / "plant_source_genera_outside_baseline_review.tsv", sep="\t", index=False)
missing = genus[genus.in_project_plant_genus_baseline &
                ~genus.host_categories.str.split(";").apply(lambda x: "Plant" in x)]
missing.to_csv(OUT / "baseline_genera_without_Plant_records.tsv", sep="\t", index=False)
tax_decisions = pd.read_csv(AUDIT / "full42_taxonomy_decisions.tsv", sep="\t")
tax_decisions[tax_decisions.status.eq("genus_unresolved")].to_csv(
    OUT / "unresolved_genus_contexts_not_plotted.tsv", sep="\t", index=False)


def md_table(part):
    return "\n".join(["| " + " | ".join(map(str, part.columns)) + " |",
        "| " + " | ".join(["---"] * len(part.columns)) + " |"] +
        ["| " + " | ".join(map(str, values)) + " |" for values in part.itertuples(index=False, name=None)])


baseline = proportions[proportions.denominator_name.eq("project_plant_baseline_200")][["status", "genera", "percent"]].copy()
baseline["status"] = baseline.status.map({"Plant records only": "仅植物来源记录",
    "Plant/non-Plant shared": "植物/非植物共享记录", "Non-Plant records only": "当前仅非植物记录",
    "No clean records": "当前无合格记录"})
baseline["percent"] = baseline.percent.map(lambda x: f"{x:.1f}%")
baseline.columns = ["基线200属中的记录模式", "属数", "比例"]
small = coverage[coverage.naturally_one_or_two_genera][["family", "current_msl_total_genera"]]
small.columns = ["科", "完整现行属数"]
report_text = f"""# 42科网络图：完整核查与修正结果

冻结日期：2026-11-08。保持项目42科、200个植物病毒属基线；完整42科名录含335个现行病毒属。
原始服务器分表未修改，修正写入派生数据。本目录是最终交付目录。

## 主要结果与比例

{md_table(baseline)}

上表分母固定为200，不剔除缺失属。植物记录存在的基线属为198；
在这198属内部，179属仅有植物记录（90.40%），19属有植物/非植物共享记录（9.60%）。
完整335属图中：182属仅植物来源记录、19属共享、118属仅非植物记录、16属没有纳入的合格记录。
335是完整分类名录；445是图2重复显示不同宿主成员后的点数，不是445个不同属。

此前约 93% 的说法来自分类器交叉验证；本发布包未独立复现（REVIEW 记录 HMM 训练集泄漏与开集 false-call 46-54%）。
该指标与宿主记录独占/共享比例的分母和含义不同。本次未重新训练或评估分类器。

## 修正了什么

- 原22个共享属、31条紫线全部核查；保留24条记录关联线、移除7条错误或证据不足的线。
- Perilla、Nemesia、Stokesia、Sagittaria、Dahlia、Iris、Colocasia存在植物与动物/原生生物同名问题。
  原始GenBank宿主和NCBI分类用于消歧。已明确的植物误配移回植物类别，重复关联去重。
- 植物分表中也有按病毒名称推断植物宿主的记录，实际来源为昆虫、粪便或其他样本；
  这类明确冲突记录进入待核实表，不作为植物宿主依据。
- 两条熊猫粪便关联、受卵菌感染葡萄叶的混合样本关联，均未作为已确认的跨宿主感染证据。
- 42科全量检查覆盖451,497条源记录、10,050个病毒taxid；对照当前NCBI分类与冻结的ICTV MSL。
  1,687条源记录更新到现行属，包括 Pylecuvirus、Miraophiovirus、Banaphisatellite、
  Whedwasatellite、Cobecusvirus、Oleurovirus，以及旧Phlebovirus等的重归类。
- 7,886条记录仍不能可靠分到现行属，另34条现行分类在42科范围之外；
  两类都保留核查表，未创造“未分类属”点。
- 原图只显示316个属，本图补齐完整335属。恢复旧分类中的记录后，
  当前有记录的属为319；16个无合格记录的属仍用灰点明确展示。

## 为什么很多科只有1—2个属

完整现行名录中，9个科本来只有1属、7个科本来只有2属，共16科。

{md_table(small)}

其余科也逐科对账，见 family_coverage_before_after.tsv。
Ourmiaviridae完整名录为11属，旧图只有1属；新图包含全部11属，
未检出合格记录的属用灰色展示，不能将旧图的1属当成该科完整属数。

## 数据与证据覆盖

- 原22属两端：{source['unique_accessions_retrieved']:,}个唯一登录号，原始来源信息全部取回；
  非植物端1,462个唯一登录号全部核查。
- 新恢复/重归类记录：另核查{restored_source['retrieved_unique_accessions']:,}个唯一登录号。
- 原22属源行对账：{summary['input_records']:,} =
  {summary['retained_corrected_records']:,}条保留关联 +
  {summary['quarantined_records']:,}条待核实/冲突 +
  {summary['removed_duplicate_associations']:,}条重复关联。
  其中48条明确误配改归植物；“改归”不是额外增加48条独立样本。
- 新恢复记录另隔离9条有来源冲突/粪便或泄殖腔来源的记录。
- 全42科最终汇总记录数为{int(scope.records.sum()):,}，按独立守恒检查对账。
- {len(checks)}项独立检查通过，详见 independent_validation.json。

多数植物端来源以GenBank第1个碱基区间获取，保留source限定词及随摘录返回的参考文献；
这些缓存是来源元数据摘录，不是完整病毒基因组。非植物端另保留完整GenBank解析副本。

## 保留的证据边界

紫线只表示“同一个病毒属存在植物和非植物来源记录”，不表示跨属连线，
也不直接证明同一病毒物种跨宿主感染、在媒介中复制或传播方向。
逐条表分别给出相同病毒taxid/当前ICTV物种的重叠情况；同属不同物种不作为跨物种感染证据。
原22属来源核查中，{source['status_counts'].get('no_explicit_host_or_isolation_source',0):,}条源行缺少显式host/isolation_source，
{source['status_counts'].get('unresolved_source_name',0):,}条来源名称尚未自动解析，
{source['status_counts'].get('ambiguous_source_name',0):,}条名称存在多类别歧义；
这些不是自动判错，也不是感染实验的阳性证据，原始字段和标记全部保留。
其他非共享属进行了全量属/科分类核对；未对其全部非植物记录逐篇验证宿主感染实验。

图中金色描边为基线外的植物来源属：Epsilonourmiavirus、Rimosavirus、Somasatellite。
前两属VMR包含plants (S)（来源标签），Somasatellite的VMR宿主标签与植物来源记录存在差异。
它们没有被悄悄加入项目200属基线，相关来源记录也未被当作感染已证实。

基线中的Magoulivirus在当前分表仅有真菌/卵菌记录；Betagymnorhavirus没有合格记录。
植物代表MN386963、BK061818已另取原始记录核查，在所检索的相关清洗/移除分表未检出代表登录号；
没有把新下载的外部代表记录硬补成该快照中的原有观测。

## 图形与文件

- figure1_three_hosts_corrected：植物/细菌/真菌展示范围，完整335属、42科；
  这42科当前无可绘制的细菌属记录，灰点表示所选类别缺少记录。
  点的绿/紫颜色按全部类别的记录模式定义，部分紫点的其他宿主未在图1展示，因此没有可见紫线。
- figure2_all_hosts_corrected：全部纳入宿主类别，335属、445个成员点、24条紫线。
- corrected_genus_proportions：200属与335属两个分母的比例图。
- family_genus_coverage_all42：42科逐科完整属数与记录模式。
- 每张网络图提供PNG、PDF、SVG、可缩放搜索HTML及点/边/科/属表。
- all31_bridges_corrected_decisions.tsv：原31条线逐条处置及物种重叠。
- corrected_shared_genus_records.tsv.gz、correction_log.tsv、quarantined_records.tsv：
  修正记录、完整变更、待核实记录。
- audit/：冻结原始来源、NCBI分类响应、GenBank元数据、42科全量核查表。
- reproduce.py：使用本包冻结输入离线重绘，不需要SSH密码或访问服务器。

宿主大类取清洗分表文件名，遗留Host_Category=Animal字段未覆盖细分类别。
cross_species、miss、Unknown、Environmental_NCBI、Algae和拆分前Animal未混入主图。
距离和圈大小来自排版与点数，不表示进化距离、统计聚类准确率或感染概率。
"""
(OUT / "README.md").write_text(report_text, encoding="utf-8")
(OUT / "核查结论与比例.md").write_text(report_text, encoding="utf-8")
print(json.dumps(dict(passed=len(checks), failed=0, scope_records=int(scope.records.sum()),
                     baseline_proportions=baseline.to_dict("records")), ensure_ascii=False, indent=2))

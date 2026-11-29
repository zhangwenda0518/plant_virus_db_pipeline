"""Summarize source associations without treating detection as infection."""
from pathlib import Path
import json
import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "network_bridge_audit_20261108"
raw = pd.read_csv(OUT / "raw_record_audit.tsv", sep="\t", dtype={"virus_taxid": str})
raw = raw[~raw.cross_species.astype(str).str.lower().eq("true")]
bridges = pd.read_csv(ROOT / "network_two_level_20261108/figure2_plant42_two_levels_bridges.tsv", sep="\t")
vmr = pd.read_excel(ROOT / "network_audit_20261108/VMR_MSL41.v1.20260729.xlsx", sheet_name="VMR MSL41")
special = {
    ("Begomovirus", "Arachnida"): ("host_name_collision", "KJ754193.1: Perilla植物名称被匹配为同名蜘蛛属；该连线应排除。"),
    ("Orthotospovirus", "Arachnida"): ("host_name_collision", "FR750360.1: 原始host为Nemesia x hybrida，误配同名蜘蛛属；该连线应排除。"),
    ("Orthotospovirus", "Protist"): ("host_name_collision", "AF135032.1: Stokesia植物名称误配同名纤毛虫属；该连线应排除。"),
    ("Potyvirus", "Protist"): ("host_name_collision", "PQ653483.1: 原记录为aquatic plants/single symptomatic plant，Sagittaria误配同名纤毛虫属；该连线应排除。"),
    ("Alohovirus", "Mammalia"): ("different_species_fecal_detection", "MZ556204.1来自小熊猫粪便；植物端为其他病毒物种，无感染熊猫证据。"),
    ("Janusivirus", "Mammalia"): ("different_species_fecal_detection", "MZ556154.1来自大熊猫粪便；植物端为其他病毒物种，无感染熊猫证据。"),
    ("Laulavirus", "Oomycetes"): ("mixed_sample_source", "MN520754.1原host为grapevine，isolation_source为受Plasmopara viticola感染的葡萄叶；混合样本不能确定卵菌宿主。"),
}
rows = []
for b in bridges.itertuples():
    p = raw[raw.genus.eq(b.genus) & raw.category.eq("Plant")]
    n = raw[raw.genus.eq(b.genus) & raw.category.eq(b.target_host)]
    overlap = sorted(set(p.virus_taxid.dropna()) & set(n.virus_taxid.dropna()))
    status = "same_taxid_detected_pending_infection_evidence" if overlap else "different_taxids_same_genus"
    note = "同一病毒taxid在两类记录出现；仅证明记录关联，需逐物种核查感染/媒介/来源。" if overlap else "两端未见相同病毒taxid；同属不同病毒记录，不构成同一病毒跨宿主证据。"
    status, note = special.get((b.genus, b.target_host), (status, note))
    v = vmr[vmr.Genus.eq(b.genus)]
    rows.append(dict(family=b.family, genus=b.genus, nonplant_category=b.target_host,
        plant_records=int(p.records.sum()), nonplant_records=int(n.records.sum()),
        plant_taxids=p.virus_taxid.nunique(), nonplant_taxids=n.virus_taxid.nunique(),
        shared_taxid_count=len(overlap), shared_taxids=";".join(overlap),
        nonplant_species=";".join(sorted(set(n.virus_species.dropna()))),
        nonplant_host_names=";".join(sorted(set(n.host_name.dropna()))),
        sample_accessions=";".join(n.sample_accessions.dropna().head(4)),
        source_lines=";".join(n.source_file.astype(str)+":"+n.sample_lines.astype(str)),
        vmr_genus_host_sources=";".join(sorted(set(v["Host source"].dropna().astype(str)))),
        audit_status=status, interpretation=note))
result = pd.DataFrame(rows)
result.to_csv(OUT / "bridge_evidence_31.tsv", sep="\t", index=False, encoding="utf-8")
summary = dict(bridges=len(result), genera=result.genus.nunique(),
    status_counts=result.audit_status.value_counts().to_dict(),
    bridges_with_same_virus_taxid=int(result.shared_taxid_count.gt(0).sum()),
    interpretation="Genus membership/detection associations; not demonstrated cross-host infections.")
(OUT / "bridge_audit_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
report = """# 紫色连线核查

核查日期：2026-11-08。范围：原图22属、31条植物/非植物连线；保持42科范围。原始数据未修改。

紫色线实际连接同一个病毒属在不同宿主分类中的副本，不是跨属连线，也不是已证实的跨宿主感染。
bridge_evidence_31.tsv逐条给出两端记录数、相同病毒taxid交集、物种、宿主、来源行号、VMR属级来源及判读。
taxid交集为源表ID的精确交集；尚未做全量历史taxid合并，所以无交集不能绝对证明物种不同。
VMR属级宿主标签仅作背景，不能作为某条记录或某物种的感染实验证据。

## 已确认的问题

1. Begomovirus—Arachnida：KJ754193.1，原host为Perilla，题名为Perilla来源的番茄黄化曲叶病毒；源表却映射为蜘蛛属Perilla。
2. Orthotospovirus—Arachnida：FR750360.1，原host为Nemesia x hybrida，源表映射成蜘蛛属Nemesia。
3. Orthotospovirus—Protist：AF135032.1，植物病毒记录的Stokesia被映射成纤毛虫属Stokesia。
4. Potyvirus—Protist：PQ653483.1，题名aquatic plants、来源single symptomatic plant；Sagittaria被映射为纤毛虫属。

以上四条应从当前跨宿主图排除。修复时需回到宿主名称消歧步骤，不应直接改写科学名称或猜测植物taxid。

## 需降级的解释

- Alohovirus—Mammalia：小熊猫粪便MZ556204.1；与植物端病毒物种不同。
- Janusivirus—Mammalia：大熊猫粪便MZ556154.1；与植物端病毒物种不同。
- Laulavirus—Oomycetes：MN520754.1的host是grapevine，来源是受卵菌感染的葡萄叶。植物和卵菌混合样本不能单独确定病毒感染卵菌；该结论不自动外推到所有卵菌记录。

## 证据和限制

evidence/*.gb为从NCBI sviewer读取的原始GenBank文本，保留host、isolation_source和论文题名。
raw_record_audit.tsv保留服务器来源文件和行号；raw_record_audit.json保留读取前后文件状态检查。
公开来源端点：https://www.ncbi.nlm.nih.gov/sviewer/viewer.fcgi （db=nuccore, report=genbank, id=登录号）。
ICTV参考文件：../network_audit_20261108/VMR_MSL41.v1.20260729.xlsx。

其余连线只完成源表逐条关联核查，尚未完成全部物种的原始论文/复制实验验证，应保留pending状态。
同一taxid的多条片段、RefSeq/GenBank副本、重复提交都不是独立感染实验。
当前图仍为核查前版本，不能以“31条均为已证实跨宿主感染”用于论证。
"""
(OUT / "核查报告.md").write_text(report, encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2))

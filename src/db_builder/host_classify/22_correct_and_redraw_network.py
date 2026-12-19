"""Produce audited derivatives, explicit denominators, and complete 42-family figures."""
from collections import Counter, defaultdict
import importlib.util
import json
from pathlib import Path
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import pandas as pd

HERE = Path(__file__).resolve().parent
AUDIT = HERE / "network_bridge_audit_20261108"
OUT = HERE / "network_corrected_20261108"
OUT.mkdir(exist_ok=True)
spec = importlib.util.spec_from_file_location("plot_helpers", HERE / "15_plot_two_level_genus_clusters.py")
plot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plot)
plot.COLORS["No selected-host records"] = "#A4ACB8"


def plant_taxon(t):
    return 33090 in set(t.get("parents", [])) | {t.get("tax_id")}


def main():
    raw = json.loads((AUDIT / "full_accession_audit.json").read_text(encoding="utf-8"))
    taxa = json.loads((AUDIT / "current_host_taxonomy.json").read_text(encoding="utf-8"))
    virus_taxa = json.loads((AUDIT / "current_virus_taxonomy.json").read_text(encoding="utf-8"))
    msl = pd.read_excel(HERE / "network_audit_20261108/ICTV_Master_Species_List_2025_MSL41.v1.xlsx", sheet_name="MSL")
    species_to_genus = dict(msl[["Species", "Genus"]].dropna().itertuples(index=False, name=None))
    evidence = pd.read_csv(AUDIT / "all_nonplant_accession_checks.tsv", sep="\t", keep_default_na=False)
    check = {(int(r.context_id), r.accession): r for r in evidence.itertuples()}
    plant_conflicts = set()
    conflict_path = AUDIT / "plant_side_source_conflicts.tsv"
    if conflict_path.exists():
        conflict_frame = pd.read_csv(conflict_path, sep="\t", keep_default_na=False)
        plant_conflicts = {(int(r.context_id), r.accession) for r in conflict_frame.itertuples()}
    inventory = pd.read_csv(AUDIT / "complete_42_family_genus_inventory.tsv", sep="\t")
    all_pairs = set(map(tuple, inventory[["family", "genus"]].to_numpy()))
    plant_pairs = set(map(tuple, inventory.loc[inventory.in_plant_baseline, ["family", "genus"]].to_numpy()))
    genus_family = dict(inventory[["genus", "family"]].itertuples(index=False, name=None))
    assert len(all_pairs) == 335 and len(plant_pairs) == 200
    by_accession = defaultdict(list)
    plant_by_name = {}
    for r in raw["records"]:
        if r["category"] == "Plant" and not r["cross_species"]:
            plant_by_name[r["host_name"].lower()] = r
            for a in r["all_accessions"]:
                by_accession[(r["genus"], a)].append(r)
    accepted, quarantined, log = [], [], []
    for i, r in enumerate(raw["records"]):
        if r["cross_species"]:
            continue
        assert r["records"] == len(r["all_accessions"]), "Unexpected repeated accession inside context"
        for accession in r["all_accessions"]:
            viral_class = virus_taxa.get(r["virus_taxid"], {}).get("classification", {})
            canonical_genus = (species_to_genus.get(r["virus_species"]) or
                species_to_genus.get(viral_class.get("species", {}).get("name", "")) or
                viral_class.get("genus", {}).get("name", "") or r["genus"])
            assert canonical_genus in genus_family
            action, reason = "retain", "unchanged Plant-table association"
            e = check.get((i, accession))
            if r["category"] == "Plant" and (i, accession) in plant_conflicts:
                action, reason = "quarantine", "Plant assignment contradicts original nonplant source host; sampling/carriage is not confirmed infection"
            if e:
                action, reason = "retain", e.status
                if e.status == "confirmed_plant_homonym":
                    action, reason = "reassign_Plant", "botanical/zoological homonym; GenBank source and NCBI disambiguated"
                elif e.status in {"fecal_detection_only", "mixed_plant_oomycete_sample"}:
                    action, reason = "quarantine", e.status + ": host infection unresolved"
                elif r["genus"] == "Alphapartitivirus" and r["host_name"] == "Fungi":
                    action, reason = "quarantine", "putative/unidentified fungus in mixed cherry sample; uncertain biological host"
                elif accession in {"ON812658.1", "OL472028.1", "GU108599.1"}:
                    action, reason = "quarantine", "virus name was used as fungal host; actual source is tick/plant sample"
                elif e.status == "plant_host_in_nonplant_table":
                    action, reason = "reassign_Plant", "explicit botanical host/leaf source contradicts nonplant assignment"
                elif r["genus"] == "Orthotospovirus" and r["host_name"] == "Simulium":
                    action, reason = "reassign_Plant", "GenBank host is blackberry; no Simulium source"
                elif r["genus"] == "Orthotospovirus" and r["host_name"] == "Thrips parvispinus" and (
                        e.source_host.startswith("BLACKGRAM") or e.source_host == "Dolichus bean"):
                    action, reason = "reassign_Plant", "GenBank host/source is a plant; no insect sampling evidence"
                elif r["genus"] == "Orthotospovirus" and r["host_name"] == "Frankliniella schultzei" and not e.source_host:
                    if e.isolation_source:
                        action, reason = "reassign_Plant", "explicit plant isolation source; no thrips sample specified"
                    else:
                        action, reason = "quarantine", "no host or isolation source supports assigned thrips taxon"
                elif e.status == "unretrieved":
                    action, reason = "quarantine", "primary source not retrieved"
            host_name, host_taxid, category = r["host_name"], str(r["host_taxid"]), r["category"]
            if action == "reassign_Plant":
                category = "Plant"
                candidates = by_accession.get((r["genus"], accession), [])
                if candidates:
                    chosen = candidates[0]
                    host_name, host_taxid = chosen["host_name"], str(chosen["host_taxid"])
                else:
                    source_name = r["host_name"] if e.status == "confirmed_plant_homonym" else (e.source_host or e.isolation_source)
                    source_name = re.sub(r"\s*\([^)]*\)", "", source_name).strip()
                    source_name = {"grapevine": "Vitis vinifera", "blackberry cv. Apache": "Rubus"}.get(source_name, source_name)
                    named = plant_by_name.get(source_name.lower())
                    if not named:
                        names = [n for n in plant_by_name if len(n.split()) >= 2 and
                                 re.search(r"\b" + re.escape(n) + r"\b", source_name.lower())]
                        if names:
                            named = plant_by_name[max(names, key=len)]
                    if named:
                        source_name = named["host_name"]
                    candidates = [t for t in taxa.values() if plant_taxon(t) and
                        (t.get("current_scientific_name", {}).get("name", "").lower() == source_name.lower()
                         or (named and str(t["tax_id"]) == str(named["host_taxid"])))]
                    if len({t["tax_id"] for t in candidates}) == 1:
                        chosen = candidates[0]
                        host_name = chosen["current_scientific_name"]["name"]
                        host_taxid = str(chosen["tax_id"])
                    else:
                        action, reason = "quarantine", "botanical sample contradicts original nonplant assignment; precise host taxon unresolved"
                        category = r["category"]
            t = taxa.get(host_taxid, {})
            if not t and host_name == "Paspalum notatum":
                candidates = [x for x in taxa.values() if x.get("current_scientific_name", {}).get("name") == "Paspalum"]
                assert len({x["tax_id"] for x in candidates}) == 1
                t = candidates[0]
                host_taxid = str(t["tax_id"])
                host_name = "Paspalum"
                reason += "; legacy species taxid unresolved; retain only validated host genus, original species label preserved separately"
            elif t:
                host_taxid = str(t["tax_id"])
            classification = t.get("classification", {})
            if canonical_genus != r["genus"]:
                reason += "; viral genus updated against current NCBI species and ICTV MSL"
            item = dict(accession=accession, family=genus_family[canonical_genus], genus=canonical_genus,
                virus_taxid=r["virus_taxid"], virus_species=r["virus_species"], category=category,
                host_taxid=host_taxid, host_name=host_name,
                host_family=classification.get("family", {}).get("name", "Unclassified host family"),
                host_genus=classification.get("genus", {}).get("name", host_name.split()[0]),
                original_source_file=r["source_file"], original_category=r["category"],
                original_genus=r["genus"],
                original_host_name=r["host_name"], original_host_taxid=r["host_taxid"],
                context_id=i, action=action, evidence_status=reason)
            (quarantined if action == "quarantine" else accepted).append(item)
            if action != "retain" or str(r["host_taxid"]) != host_taxid or canonical_genus != r["genus"]:
                log.append(item.copy())
    frame = pd.DataFrame(accepted)
    key = ["accession", "genus", "category", "host_taxid"]
    # Prefer existing Plant records over their reassigned duplicate copies.
    frame["_priority"] = frame.action.ne("retain").astype(int)
    frame = frame.sort_values("_priority", kind="stable")
    duplicate = frame[frame.duplicated(key, keep="first")].drop(columns="_priority")
    corrected = frame.drop_duplicates(key, keep="first").drop(columns="_priority")
    corrected.to_csv(OUT / "corrected_shared_genus_records.tsv.gz", sep="\t", index=False,
                     compression={"method": "gzip", "mtime": 0})
    duplicate.to_csv(OUT / "removed_duplicate_associations.tsv", sep="\t", index=False)
    pd.DataFrame(quarantined).to_csv(OUT / "quarantined_records.tsv", sep="\t", index=False)
    pd.DataFrame(log).to_csv(OUT / "correction_log.tsv", sep="\t", index=False)
    assert len(accepted) + len(quarantined) == sum(r["records"] for r in raw["records"] if not r["cross_species"])
    assert len(corrected) + len(duplicate) == len(accepted)
    assert not corrected.duplicated(key).any()
    contexts = []
    for (family, genus, category, hf, hg), part in corrected.groupby(
            ["family", "genus", "category", "host_family", "host_genus"]):
        contexts.append(dict(family=family, genus=genus, category=category,
            host_family=hf, host_genus=hg, records=len(part),
            pairs=len(part[["virus_taxid", "host_taxid"]].drop_duplicates()),
            viruses=part.virus_taxid.nunique(), hosts=part.host_taxid.nunique()))
    canonical_other_path = AUDIT / "nonshared_canonical_aggregated_associations.tsv"
    if canonical_other_path.exists():
        other = pd.read_csv(canonical_other_path, sep="\t")
    else:
        original = pd.read_csv(HERE / "network_two_level_20261108/current_taxonomy_aggregated_associations.tsv", sep="\t")
        other = original[original.family.isin(inventory.family) & ~original.genus.isin(raw["targets"])]
    scope = pd.concat([other, pd.DataFrame(contexts)], ignore_index=True)
    assert set(scope.genus) <= set(inventory.genus)
    scope.to_csv(OUT / "corrected_aggregated_associations.tsv", sep="\t", index=False)
    genus = []
    for family, g in sorted(all_pairs):
        cats = set(scope.loc[scope.genus.eq(g), "category"])
        status = ("No clean records" if not cats else "Plant/non-Plant shared" if "Plant" in cats and len(cats) > 1
                  else "Plant records only" if cats == {"Plant"} else "Non-Plant records only")
        genus.append(dict(family=family, genus=g, status=status, in_project_plant_genus_baseline=(family, g) in plant_pairs,
                          host_categories=";".join(sorted(cats))))
    gf = pd.DataFrame(genus)
    gf.to_csv(OUT / "corrected_genus_status_all335.tsv", sep="\t", index=False)
    ratios = []
    subsets = [
        ("project_plant_baseline_200", gf[gf.in_project_plant_genus_baseline]),
        ("all_42_family_genera_335", gf),
        ("observed_Plant_record_genera", gf[gf.host_categories.str.split(";").apply(lambda x: "Plant" in x)]),
        ("baseline_genera_with_Plant_records", gf[gf.in_project_plant_genus_baseline &
            gf.host_categories.str.split(";").apply(lambda x: "Plant" in x)])]
    for name, sub in subsets:
        for status in ["Plant records only", "Plant/non-Plant shared", "Non-Plant records only", "No clean records"]:
            count = int(sub.status.eq(status).sum())
            ratios.append(dict(denominator_name=name, denominator=len(sub), status=status,
                               genera=count, percent=100 * count / len(sub)))
    pd.DataFrame(ratios).to_csv(OUT / "corrected_proportions.tsv", sep="\t", index=False)
    # Current accepted species and crosswalk are used for species overlap, never genus-level inference.
    accepted_species = set(msl.Species.dropna())
    crosswalk = pd.read_csv(HERE.parent.parent.parent / "data/site/plant_virus_taxonomy_crosswalk.tsv", sep="\t", keep_default_na=False)
    tid_species = defaultdict(set)
    for r in crosswalk.itertuples():
        for taxid in re.findall(r"\d+", str(r.NCBI_Taxids)):
            tid_species[taxid].add(r.Species_ICTV)
    def current_species(row):
        ncbi_name = virus_taxa.get(str(row.virus_taxid), {}).get("classification", {}).get("species", {}).get("name", "")
        if ncbi_name in accepted_species:
            return ncbi_name
        if row.virus_species in accepted_species:
            return row.virus_species
        candidates = tid_species.get(str(row.virus_taxid), set())
        return next(iter(candidates)) if len(candidates) == 1 else ""
    corrected["current_ictv_species"] = corrected.apply(current_species, axis=1)
    corrected[corrected.current_ictv_species.eq("")][["genus", "virus_taxid", "virus_species"]].drop_duplicates().to_csv(
        OUT / "unresolved_species_names.tsv", sep="\t", index=False)
    old_bridges = pd.read_csv(HERE / "network_two_level_20261108/figure2_plant42_two_levels_bridges.tsv", sep="\t")
    overlap_records = corrected.copy()
    restored_path = AUDIT / "newly_restored_taxonomy_contexts.json"
    restored_decisions_path = AUDIT / "restored_source_decisions.tsv"
    if restored_path.exists() and restored_decisions_path.exists():
        restored = json.loads(restored_path.read_text(encoding="utf-8"))
        decisions = pd.read_csv(restored_decisions_path, sep="\t")
        excluded = {(int(r.full_context_id), r.accession) for r in decisions.itertuples() if r.action == "quarantine"}
        extra = []
        for r in restored:
            if r["canonical_genus"] not in raw["targets"]:
                continue
            for accession in r["all_accessions"]:
                if (r["full_context_id"], accession) not in excluded:
                    extra.append(dict(accession=accession, genus=r["canonical_genus"], category=r["category"],
                        virus_taxid=r["virus_taxid"], virus_species=r["virus_species"], host_taxid=r["host_taxid"]))
        if extra:
            additional = pd.DataFrame(extra)
            additional["current_ictv_species"] = additional.apply(current_species, axis=1)
            overlap_records = pd.concat([overlap_records, additional], ignore_index=True).drop_duplicates(
                ["accession", "genus", "category", "host_taxid"])
    results = []
    for b in old_bridges.itertuples():
        p = overlap_records[overlap_records.genus.eq(b.genus) & overlap_records.category.eq("Plant")]
        n = overlap_records[overlap_records.genus.eq(b.genus) & overlap_records.category.eq(b.target_host)]
        shared_ids = set(p.virus_taxid.astype(str)) & set(n.virus_taxid.astype(str))
        shared_species = (set(p.current_ictv_species) & set(n.current_ictv_species)) - {""}
        q = [r for r in quarantined if r["genus"] == b.genus and r["original_category"] == b.target_host]
        results.append(dict(family=b.family, genus=b.genus, nonplant_category=b.target_host,
            retained_in_corrected_graph=len(n) > 0, retained_nonplant_records=len(n),
            quarantined_records=len(q), shared_current_species_count=len(shared_species),
            shared_current_species=";".join(sorted(shared_species)), shared_original_taxids=";".join(sorted(shared_ids)),
            interpretation=("Source-supported category association; infection not established" if len(n)
                            else "Removed: erroneous or insufficiently supported nonplant assignment")))
    bridge_frame = pd.DataFrame(results)
    bridge_frame.to_csv(OUT / "all31_bridges_corrected_decisions.tsv", sep="\t", index=False)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "svg.fonttype": "none", "pdf.fonttype": 42})
    stats = {}
    global_status = gf.set_index("genus").status.to_dict()
    global_hosts = gf.set_index("genus").host_categories.to_dict()
    for number, (stem, selected, title) in enumerate([
        ("figure1_three_hosts_corrected", scope[scope.category.isin(["Plant", "Bacteria", "Fungi"])],
         "42 viral families: Plant, Bacteria and Fungi records"),
        ("figure2_all_hosts_corrected", scope,
         "42 viral families: audited host-category associations")], 1):
        islands, rows = plot.build_scene(selected, all_pairs, placeholders=True,
            missing_label="No selected-host records" if number == 1 else "No clean records")
        assert len(islands) == 42 and len(rows) == 335
        for row in rows:
            row["in_project_plant_genus_baseline"] = (row["family"], row["genus"]) in plant_pairs
            row["displayed_host_categories"] = row["host_categories"]
            row["host_categories"] = global_hosts[row["genus"]]
            row["record_status_all_hosts"] = global_status[row["genus"]]
            if row["status"] != "No clean records":
                row["status"] = global_status[row["genus"]]
        for island in islands:
            for node in island["nodes"]:
                node["in_project_plant_genus_baseline"] = (node["family"], node["genus"]) in plant_pairs
                if node["status"] != "No clean records":
                    node["status"] = global_status[node["genus"]]
                    node["color"] = plot.PURPLE if node["status"] == "Plant/non-Plant shared" else plot.COLORS.get(node["category"], "#999999")
        fig = plt.figure(figsize=(23, 19))
        ax = fig.add_axes([.025, .12, .95, .73])
        fig.text(.04, .96, title, fontsize=24, fontweight="bold", color=plot.NAVY)
        dots = sum(len(x["nodes"]) for x in islands)
        lines = sum(len(x["edges"]) for x in islands)
        fig.text(.04, .93, f"42 numbered family circles | 335 current ICTV genera | {dots} membership dots | {lines} same-genus bridges",
                 fontsize=12, color=plot.NAVY)
        fig.text(.04, .905, "Family > reported host category > viral genus; point colors use all-host record patterns; grey dots mark missing displayed records",
                 fontsize=11, color="#617086")
        plot.draw(ax, islands, label_limit=42)
        outside_plant = [n for f in islands for n in f["nodes"] if n["category"] == "Plant" and
                         not n["in_project_plant_genus_baseline"]]
        if outside_plant:
            ax.scatter([n["x"] for n in outside_plant], [n["y"] for n in outside_plant],
                s=38, facecolors="none", edgecolors="#C58A16", linewidths=.9, zorder=5)
        cats = sorted({n["category"] for f in islands for n in f["nodes"]})
        handles = [
            Line2D([], [], marker="o", color="none", markerfacecolor=plot.COLORS["Plant"], markersize=6, label="Plant records only"),
            Line2D([], [], marker="o", color="none", markerfacecolor=plot.PURPLE, markersize=6, label="Plant/non-Plant association"),
            Line2D([], [], color=plot.PURPLE, linewidth=1, label="Same genus across categories")]
        handles += [Line2D([], [], marker="o", color="none", markerfacecolor=plot.COLORS.get(c, "#A4ACB8"),
                     markersize=6, label=c) for c in cats if c != "Plant"]
        if outside_plant:
            handles.append(Line2D([], [], marker="o", color="none", markerfacecolor="none",
                markeredgecolor="#C58A16", markersize=7, label="Plant record outside baseline (review)"))
        fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(.5, .065), ncol=6, fontsize=9, frameon=False)
        fig.text(.04, .04, "Solid numbered boundaries = 42 families. Dashed inner boundaries = host categories. Dots = genera; repeated memberships are not new genera.", fontsize=9, color="#617086")
        fig.text(.04, .02, "Purple bridges denote source-supported record associations, not proven infection/transmission. Grey dots have no eligible records in the displayed categories.", fontsize=9, color="#617086")
        plot.helpers.save(fig, OUT / stem)
        plt.close(fig)
        plot.table(OUT / (stem + "_nodes.tsv"), [n for f in islands for n in f["nodes"]])
        plot.table(OUT / (stem + "_bridges.tsv"), [e for f in islands for e in f["edges"]])
        plot.table(OUT / (stem + "_genera.tsv"), rows)
        plot.table(OUT / (stem + "_families.tsv"), [dict(family_number=f["family_number"], family=f["family"],
            unique_genera=len({n["genus"] for n in f["nodes"]}), host_subclusters=len(f["groups"])) for f in islands])
        plot.interactive(OUT / (stem + "_interactive.html"), islands, title,
            "固定42科、完整335属；实线外圈是科，虚线是记录宿主类别。点色按全部纳入类别定义，图1部分紫点的其他宿主未展示。紫线连接同属，不代表已证实跨宿主感染。灰点为所展示类别中没有合格记录。金色描边标记项目植物属基线外的植物来源记录，单列待核查。")
        if outside_plant:
            interactive_path = OUT / (stem + "_interactive.html")
            html_text = interactive_path.read_text(encoding="utf-8")
            css = "".join('.node[data-genus="' + n["family"] + "|" + n["genus"] +
                          '"]{stroke:#c58a16;stroke-width:1.2}' for n in outside_plant)
            interactive_path.write_text(html_text.replace("</style>", css + "</style>", 1), encoding="utf-8")
        stats[stem] = dict(families=42, genera=335, membership_dots=dots, bridges=lines,
                           status_counts=dict(Counter(r["status"] for r in rows)))
    family_report = pd.read_csv(AUDIT / "family_coverage_42.tsv", sep="\t")
    status_map = {"Plant records only": plot.COLORS["Plant"], "Plant/non-Plant shared": plot.PURPLE,
                  "Non-Plant records only": "#608DB8", "No clean records": "#B5BDC8"}
    fig, axes = plt.subplots(1, 2, figsize=(14, 7))
    for ax, (name, sub), label in zip(axes, subsets[:2], ["Project plant-genus baseline (n=200)", "Complete 42-family inventory (n=335)"]):
        counts = [int(sub.status.eq(s).sum()) for s in status_map]
        nonzero = [(s, c) for s, c in zip(status_map, counts) if c]
        wedges, _, _ = ax.pie([c for s, c in nonzero], colors=[status_map[s] for s, c in nonzero],
               autopct=lambda p: f"{p:.1f}%" if p >= 5 else "", pctdistance=.79,
               startangle=90, textprops={"fontsize": 12, "color": "white"},
               wedgeprops={"width": .42, "edgecolor": "white"})
        ax.text(0, 0, f"n = {len(sub)}", ha="center", va="center", fontsize=20, color=plot.NAVY)
        ax.legend(wedges, [f"{s}: {c} ({100*c/len(sub):.1f}%)" for s, c in nonzero],
                  loc="upper center", bbox_to_anchor=(.5, -.02), frameon=False, fontsize=10)
        ax.set_title(label, fontsize=13)
    fig.suptitle("Corrected genus proportions: explicit, separate denominators", fontsize=16)
    fig.tight_layout(rect=(0, .07, 1, .94))
    plot.helpers.save(fig, OUT / "corrected_genus_proportions")
    plt.close(fig)
    counts_by_family = gf.groupby(["family", "status"]).size().unstack(fill_value=0)
    ordered = family_report.sort_values(["current_msl_total_genera", "family"]).family.tolist()
    fig, ax = plt.subplots(figsize=(12, 14))
    left = [0] * 42
    for status, color in status_map.items():
        values = counts_by_family.reindex(ordered).get(status, pd.Series(0, index=ordered)).tolist()
        ax.barh(ordered, values, left=left, label=status, color=color)
        left = [a + b for a, b in zip(left, values)]
    for y, total in enumerate(left):
        ax.text(total + .35, y, str(total), va="center", fontsize=8)
    ax.set_xlabel("Unique current ICTV viral genera (all 335 included)")
    ax.set_title("Complete genus coverage in each of the 42 families")
    ax.legend(loc="lower right", frameon=False, fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    plot.helpers.save(fig, OUT / "family_genus_coverage_all42")
    plt.close(fig)
    summary = dict(date="2026-11-08", input_records=sum(r["records"] for r in raw["records"] if not r["cross_species"]),
        input_contexts=len(raw["records"]), nonplant_genbank_unique_accessions=1462,
        reassigned_records=sum(r["action"] == "reassign_Plant" for r in log),
        quarantined_records=len(quarantined), removed_duplicate_associations=len(duplicate),
        retained_corrected_records=len(corrected), taxonomy_total_genera=335, previous_figure_genera=316,
        added_missing_genera=19, naturally_one_or_two_genus_families=int(family_report.naturally_one_or_two_genera.sum()),
        removed_bridges=int((~bridge_frame.retained_in_corrected_graph).sum()),
        proportions=ratios, figures=stats)
    source_summary_path = AUDIT / "all_source_validation_summary.json"
    if source_summary_path.exists():
        summary["both_endpoint_source_validation"] = json.loads(source_summary_path.read_text(encoding="utf-8"))
    full_summary_path = AUDIT / "full42_taxonomy_summary.json"
    if full_summary_path.exists():
        summary["full42_taxonomy_validation"] = json.loads(full_summary_path.read_text(encoding="utf-8"))
    (OUT / "validation_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "proportions"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""Reconcile every genus in the fixed 42 families with the complete MSL."""
from pathlib import Path
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_bridge_audit_20261108"
msl = pd.read_excel(HERE / "network_audit_20261108/ICTV_Master_Species_List_2025_MSL41.v1.xlsx", sheet_name="MSL")
baseline = pd.read_csv(HERE / "network_two_level_20261108/project_plant_genus_baseline.tsv", sep="\t")
old = pd.read_csv(HERE / "network_two_level_20261108/figure2_plant42_two_levels_genera.tsv", sep="\t")
scope = msl[msl.Family.isin(baseline.family)].copy()
all_genera = scope[["Family", "Genus"]].dropna().drop_duplicates().rename(columns={"Family": "family", "Genus": "genus"})
assert len(all_genera) == len(all_genera.drop_duplicates()) and all_genera.family.nunique() == 42
bp = set(map(tuple, baseline[["family", "genus"]].to_numpy()))
op = set(map(tuple, old[["family", "genus"]].to_numpy()))
all_genera["in_plant_baseline"] = [(f, g) in bp for f, g in all_genera.itertuples(index=False, name=None)]
all_genera["in_previous_figure"] = [(f, g) in op for f, g in all_genera[["family", "genus"]].itertuples(index=False, name=None)]
all_genera.to_csv(OUT / "complete_42_family_genus_inventory.tsv", sep="\t", index=False)
assert not (op - set(map(tuple, all_genera[["family", "genus"]].to_numpy()))), "Legacy/unverified genus in previous graph"
rows = []
for family, part in all_genera.groupby("family"):
    before = old[old.family.eq(family)]
    m = scope[scope.Family.eq(family)]
    rows.append(dict(family=family, current_msl_total_genera=len(part),
        current_msl_species=m.Species.nunique(), plant_baseline_genera=int(part.in_plant_baseline.sum()),
        previous_figure_genera=len(before), omitted_from_previous_figure=int((~part.in_previous_figure).sum()),
        previous_figure_plant_record_genera=int(before.host_categories.fillna("").str.split(";").apply(lambda x: "Plant" in x).sum()),
        naturally_one_or_two_genera=len(part) <= 2,
        missing_genera=";".join(sorted(part.loc[~part.in_previous_figure, "genus"]))))
result = pd.DataFrame(rows).sort_values(["current_msl_total_genera", "family"])
result.to_csv(OUT / "family_coverage_42.tsv", sep="\t", index=False)
print(f"MSL genera: {len(all_genera)}; previous graph: {len(old)}; missing: {(~all_genera.in_previous_figure).sum()}")
print(result.loc[result.naturally_one_or_two_genera, ["family", "current_msl_total_genera", "plant_baseline_genera", "previous_figure_genera"]].to_string(index=False))

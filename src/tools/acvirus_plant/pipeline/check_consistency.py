#!/usr/bin/env python3
"""流水线一致性检查：文件存在、行数、口径一致、关键路径不指向旧版本。

用法：python src/tools/acvirus_plant/pipeline/check_consistency.py
"""
import csv
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
AP = os.path.join(ROOT, "data/analysis", "acvirus_plant")
DB = os.path.join(AP, "db")
FAIL = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAIL.append(name)


def rows(path, delim="\t"):
    with open(path, encoding="utf-8") as fh:
        return sum(1 for _ in csv.reader(fh, delimiter=delim)) - 1


def main():
    # 1) 关键产物
    key = {
        "refprot": f"{DB}/refprot.faa",
        "taxa": f"{DB}/taxa_protein.tsv",
        "allvsall": "D:/tmp/acvirus_plant/allvsall.tsv",
        "eval_calls": f"{DB}/eval_calls.tsv",
        "species_cut": f"{DB}/expansion2/species_cutoffs_expanded2.tsv",
        "genus_hmm_cut": f"{DB}/taxon_hmm_cutoffs.tsv",
        "mature_hmm_cut": f"{DB}/mature_hmm_cutoffs.tsv",
        "novelty": f"{DB}/novelty_result.tsv",
        "multi_level": f"{DB}/multi_level_cutoffs.tsv",
        "confidence_model": f"{DB}/confidence_v2_model.json",
        "acvirus_db": "D:/tmp/acvirus_db/db/database_network.tsv",
    }
    for name, path in key.items():
        check(f"exists:{name}", os.path.isfile(path), path)

    # 2) 行数/规模
    if os.path.isfile(key["species_cut"]):
        n = rows(key["species_cut"])
        check("species_cutoffs=196", n == 196, f"rows={n}")
    if os.path.isfile(key["genus_hmm_cut"]):
        n = rows(key["genus_hmm_cut"])
        files = len([f for f in os.listdir(f"{DB}/taxon_hmm") if f.endswith(".hmm")])
        check("hmm rows==files", n == files, f"rows={n} files={files}")
        check("genus_hmm>=90", n >= 90, f"rows={n}")
    if os.path.isfile(key["mature_hmm_cut"]):
        n = rows(key["mature_hmm_cut"])
        files = len([f for f in os.listdir(f"{DB}/mature_hmm") if f.endswith(".hmm")])
        check("mature rows==files", n == files, f"rows={n} files={files}")
    if os.path.isfile(key["novelty"]):
        n = rows(key["novelty"])
        check("novelty genomes=656", n == 656, f"rows={n}")
    if os.path.isfile(f"{DB}/polyprotein_segments.tsv"):
        n = rows(f"{DB}/polyprotein_segments.tsv")
        check("polyprotein segments=6848", n == 6848, f"rows={n}")

    # 3) 评估口径
    if os.path.isfile(key["eval_calls"]):
        fam = gen = 0
        for r in csv.DictReader(open(key["eval_calls"], encoding="utf-8"), delimiter="\t"):
            if r["true_family"]:
                fam += 1
            if r["true_genus"]:
                gen += 1
        check("eval family truth=7162", fam == 7162, f"n={fam}")
        check("eval genus truth=6411", gen == 6411, f"n={gen}")

    # 3b) 标签质量
    lq = f"{DB}/label_quality"
    if os.path.isfile(f"{lq}/label_fix_proposal.tsv"):
        n = rows(f"{lq}/label_fix_proposal.tsv")
        check("label proposals=491", n == 491, f"rows={n}")
    if os.path.isfile(f"{lq}/applied_fixes.tsv"):
        n = rows(f"{lq}/applied_fixes.tsv")
        check("applied AUTO fixes=77", n == 77, f"rows={n}")
    if os.path.isfile(f"{lq}/taxa_genome_fixed.tsv"):
        n = rows(f"{lq}/taxa_genome_fixed.tsv")
        check("fixed taxa rows=7309", n == 7309, f"rows={n}")

    # 4) 代码默认路径
    pp = open(os.path.join(ROOT, "src/tools/acvirus_plant", "postprocess_plant.py"), encoding="utf-8").read()
    check("postprocess uses expanded2", "species_cutoffs_expanded2" in pp)
    idf = open(os.path.join(AP, "identify.py"), encoding="utf-8").read()
    check("identify uses expansion2", "species_cutoffs_expanded2" in idf)
    ev = open(os.path.join(AP, "evaluate.py"), encoding="utf-8").read()
    check("evaluate skips empty truth", "if not truth" in ev)

    # 5) 旧版本残留提示
    dep = [
        "db/species_cutoffs.tsv（第一版，已被 expansion2 取代，保留作对照）",
        "db/expansion/species_cutoffs_expanded.tsv（第一轮补株，已被 expansion2 取代）",
        "db/calibration_map.json + calibrate_confidence.py（旧三档校准，已被 confidence_v2 取代）",
        "db/hmm_genome_scores.tsv（33 HMM 版，已被 hmm_genome_scores_all.tsv 取代）",
        "db/v1_33/（33 HMM 基线快照，只读归档）",
    ]
    print("\n[deprecated] 保留但不再是生产默认：")
    for d in dep:
        print("  -", d)

    print(f"\n{'ALL PASS' if not FAIL else 'FAILED: ' + ', '.join(FAIL)}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())

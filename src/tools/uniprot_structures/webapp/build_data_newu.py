# -*- coding: utf-8 -*-
"""Atlas 数据重建（2026-12-07 口径修正 v2）。

数据源：../structures_index_newu.tsv（线上文件名 ../structures_index.tsv）
        每物种一个代表基因组的蛋白（物种代表基因组口径）。

2026-12-07 修正：
1. 植物口径与站点主口径对齐：除 3 个非植物基因组外，再剔除
   data/site/nonplant_species.tsv 中的非植物物种（动物/真菌/卵菌/藻类/线虫等）；
2. 结构来源不再只看索引 sources 字段，而是与磁盘模型文件取并集：
   RVPSD / AF3 / ESMFold2 / SELF / HOMOLOGY(Modeller)；
   修正 24 条“索引 sources 为空、但磁盘已有自折叠模型”的漏计；
3. 来源组合、单源计数、物种级完整率、缺口分层全部按并集重算；
4. proteins.json 补充各来源的模型文件名（供 3D 查看器直接打开）；
5. PDB/AFDB 仍无法映射（新索引 protein_ids 为空），在页面注明，不计入。

产出：data/stats.json / data/proteins.json / data/virus_coverage.json
"""
import csv
import json
import collections
import re
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULE = HERE.parent
ROOT = MODULE.parent.parent.parent
DATA = HERE / "data"
DATA.mkdir(exist_ok=True)

# 线上文件名为 structures_index.tsv（= 本地 structures_index_newu.tsv）
INDEX_CANDIDATES = [
    MODULE / "structures_index_newu.tsv",
    MODULE / "structures_index.tsv",
]
NONPLANT = ROOT / "data" / "site" / "nonplant_species.tsv"

MIN_INDEX_ROWS = 15000  # 16,869 行；7,857 行是另一套旧索引，必须拦住

# 明确不属于植物病毒的三条记录：细菌染色体、鱼虹彩病毒、绿藻病毒
EXCLUDE_GENOMES = {
    "NZ_CP011102.1": "Paenilisteria weihenstephanensis（细菌，3.4 Mb 染色体）",
    "PX883867.1": "Macropharyngodon choati ranavirus（鱼虹彩病毒）",
    "PX991550.1": "Tetraselmis striata virus（绿藻病毒）",
}

SRC_ORDER = ["PDB", "AFDB", "RVPSD", "AF3", "ESM", "SELF", "HOMOLOGY", "BFVD"]
SRC_LABEL = {
    "PDB": "PDB",
    "AFDB": "AFDB",
    "RVPSD": "RVPSD",
    "AF3": "AF3",
    "ESM": "ESM",
    "SELF": "SELF",
    "HOMOLOGY": "同源",
    "BFVD": "BFVD",
}
MODEL_DIRS = {
    "AF3": ("structures_af3", (".cif", ".cif.gz")),
    "ESM": ("structures_esmfold2", (".pdb", ".pdb.gz")),
    "HOMOLOGY": ("structures_homology", (".pdb", ".pdb.gz", ".cif", ".cif.gz")),
}
SELFFOLD_DIR = "structures_selffold"


def _strip_ext(name):
    for ext in (".pdb.gz", ".cif.gz", ".pdb", ".cif", ".dope", ".json"):
        if name.endswith(ext):
            return name[:-len(ext)], ext
    return name, ""


def scan_model_dir(dirname, exts):
    """返回 {accession: filename}；只收指定后缀，跳过 .dope 等辅助文件。"""
    d = MODULE / dirname
    out = {}
    if not d.is_dir():
        return out
    for p in d.iterdir():
        if not p.is_file():
            continue
        stem, ext = _strip_ext(p.name)
        if ext not in exts:
            continue
        if stem.endswith("_model"):
            stem = stem[:-6]
        out.setdefault(stem, p.name)
    return out


def scan_selffold():
    """自折叠文件名有两种：ACC__ACC_model.cif.gz / ACC_YYYYMMDD_HHMMSS__ACC_model.cif.gz。"""
    d = MODULE / SELFFOLD_DIR
    out = {}
    if not d.is_dir():
        return out
    for p in d.iterdir():
        if not p.is_file():
            continue
        stem, ext = _strip_ext(p.name)
        if ext not in (".cif", ".cif.gz", ".pdb", ".pdb.gz"):
            continue
        if not stem.endswith("_model"):
            continue
        stem = stem[:-6]
        if "__" in stem:
            left = stem.split("__", 1)[0]
            left = re.sub(r"_\d{8}_\d{6}$", "", left)
            out.setdefault(left, p.name)
        else:
            out.setdefault(stem, p.name)
    return out


def load_nonplant():
    names = set()
    if not NONPLANT.exists():
        return names
    with open(NONPLANT, encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            name = (r.get("ictv_name") or "").strip()
            if name:
                names.add(name.casefold())
    return names


def load_index():
    for cand in INDEX_CANDIDATES:
        if not cand.exists():
            continue
        rows = list(csv.DictReader(open(cand, encoding="utf-8"), delimiter="\t"))
        if len(rows) < MIN_INDEX_ROWS:
            raise SystemExit(
                f"{cand} 只有 {len(rows)} 行（< {MIN_INDEX_ROWS}），"
                "这不是物种代表基因组索引；请使用 structures_index_newu.tsv"
            )
        return cand, rows
    raise SystemExit("找不到 structures_index_newu.tsv / structures_index.tsv")


def genome_of(row):
    return row["accession"].split("_prot_")[0]


def tokens_of(row):
    out = set()
    for tok in re.split(r"[|,;\s]+", row["sources"]):
        if not tok:
            continue
        if tok in ("ESMFOLD2",):
            tok = "ESM"
        if tok in ("MODELER", "MODELLER"):
            tok = "HOMOLOGY"
        if tok in SRC_ORDER:
            out.add(tok)
    return out


def plddt_of(row):
    raw = (row.get("bfvd_cluster") or "").strip()
    if raw.startswith("plddt="):
        return raw[len("plddt="):]
    return raw


def combo_label(srcs):
    if not srcs:
        return "无任何结构"
    return " + ".join(SRC_LABEL[s] for s in SRC_ORDER if s in srcs)


def main():
    index_path, all_rows = load_index()
    nonplant = load_nonplant()
    self_map = scan_selffold()
    model_maps = {k: scan_model_dir(d, e) for k, (d, e) in MODEL_DIRS.items()}

    # ── 排除：3 个非植物基因组 + 非植物物种清单 ──────────────
    genome_ex = [r for r in all_rows if genome_of(r) in EXCLUDE_GENOMES]
    nonplant_ex = [
        r for r in all_rows
        if genome_of(r) not in EXCLUDE_GENOMES
        and r["organism"].strip().casefold() in nonplant
    ]
    rows = [
        r for r in all_rows
        if genome_of(r) not in EXCLUDE_GENOMES
        and r["organism"].strip().casefold() not in nonplant
    ]
    N = len(rows)

    def sources_for(row):
        acc = row["accession"]
        s = tokens_of(row)
        if row["rvpsd_model"].strip():
            s.add("RVPSD")
        if row["af3_model"].strip() or acc in model_maps["AF3"]:
            s.add("AF3")
        if acc in model_maps["ESM"]:
            s.add("ESM")
        if acc in self_map:
            s.add("SELF")
        if acc in model_maps["HOMOLOGY"]:
            s.add("HOMOLOGY")
        return s

    # ── 蛋白级 / 来源组合 ────────────────────────────────────
    combos = collections.Counter()
    by_src = collections.Counter()
    species = {}
    by_acc = {}
    species_rows = collections.defaultdict(list)
    p2 = p3 = p4 = 0
    for r in rows:
        srcs = sources_for(r)
        by_acc[r["accession"]] = srcs
        species_rows[r["organism"]].append(r)
        combos["|".join(sorted(srcs))] += 1
        for s in srcs:
            by_src[s] += 1

        o = species.setdefault(r["organism"], {"n": 0, "any": 0})
        o["n"] += 1
        if srcs:
            o["any"] += 1
        else:
            L = int(r["length"]) if r["length"].isdigit() else 0
            if L > 2700:
                p3 += 1
            elif L < 50:
                p4 += 1
            else:
                p2 += 1

    own = sum(v for k, v in combos.items() if k)
    none = combos.get("", 0)
    sp_full = sum(1 for v in species.values() if v["any"] == v["n"])
    sp_part = sum(1 for v in species.values() if 0 < v["any"] < v["n"])
    sp_zero = sum(1 for v in species.values() if v["any"] == 0)

    excluded_total = len(genome_ex) + len(nonplant_ex)
    excluded_np_species = len({r["organism"] for r in nonplant_ex})

    stats = {
        "built": datetime.now().isoformat(timespec="seconds"),
        "scope": "每物种一个代表基因组的蛋白；仅植物宿主病毒",
        "index": index_path.name,
        "index_rows": len(all_rows),
        "proteins": N,
        "species": len(species),
        "reviewed": 0,
        "own": own, "any": own, "none": none,
        "own_pct": round(own / N * 100, 1), "any_pct": round(own / N * 100, 1),
        "excluded_proteins": excluded_total,
        "excluded_genome_proteins": len(genome_ex),
        "excluded_nonplant_species": excluded_np_species,
        "excluded_nonplant_proteins": len(nonplant_ex),
        "excluded_records": [
            {
                "genome": g,
                "proteins": sum(1 for r in genome_ex if genome_of(r) == g),
                "reason": why,
            }
            for g, why in EXCLUDE_GENOMES.items()
        ],
        "by_src": dict(sorted(by_src.items(), key=lambda kv: -kv[1])),
        "combos": {combo_label(set(k.split("|")) if k else set()): v
                   for k, v in sorted(combos.items(), key=lambda kv: -kv[1])},
        "species_full_own": sp_full,
        "species_partial_own": sp_part,
        "species_zero_own": sp_zero,
        "species_any": len(species) - sp_zero,
        "pending": {
            "P2-≤2700aa(待预测)": p2,
            "P3->2700aa(需切分)": p3,
            "P4-<50aa": p4,
        },
        "model_inventory": {
            "AF3": len(model_maps["AF3"]),
            "ESM": len(model_maps["ESM"]),
            "SELF": len(self_map),
            "HOMOLOGY": len(model_maps["HOMOLOGY"]),
            "RVPSD_indexed": sum(1 for r in rows if r["rvpsd_model"].strip()),
        },
        "coverage_basis": "索引 sources / rvpsd_model / af3_model 与磁盘 AF3、ESMFold2、SELF、HOMOLOGY 模型文件取并集；PDB/AFDB/BFVD 未映射，不计入",
        "pipeline_notes": {
            "索引": f"{index_path.name}（{len(all_rows):,} 条，每物种一个代表基因组）",
            "排除": (
                f"3 个非植物基因组 {len(genome_ex):,} 条（细菌 3,167 / 鱼 130 / 绿藻 18）"
                f" + 非植物物种清单 {excluded_np_species} 种 {len(nonplant_ex)} 条"
            ),
            "结构来源": "RVPSD AF2 / AF3 / ESMFold2 / SELF 自折叠 / Modeller 同源；单源计数可重叠",
            "覆盖判定": "任一来源有模型即计入；PDB/AFDB/BFVD 因新索引无 protein_ids/BFVD 字段映射，暂不计入",
            "缺口": f"{none} 条无任何结构模型",
        },
    }
    json.dump(stats, open(DATA / "stats.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    # ── 蛋白明细（含各来源文件名，供查看器使用）────────────
    proteins = []
    for r in rows:
        acc = r["accession"]
        proteins.append({
            "a": acc,
            "e": r["entry"],
            "rv": r["rvpsd_model"],
            "o": r["organism"],
            "L": r["length"],
            "s": [s for s in SRC_ORDER if s in by_acc[acc]],
            "p": r["pdb_ids"],
            "af": r["afdb_model"],
            "sf": self_map.get(acc, ""),
            "es": model_maps["ESM"].get(acc, ""),
            "hm": model_maps["HOMOLOGY"].get(acc, ""),
            "a3": model_maps["AF3"].get(acc, ""),
            "pl": plddt_of(r),
            "bf": r["bfvd_cluster"],
        })
    json.dump(proteins, open(DATA / "proteins.json", "w", encoding="utf-8"),
              ensure_ascii=False)

    # ── 物种级覆盖 ──────────────────────────────────────────
    cov = []
    for o, v in sorted(species.items()):
        src_rows = [(r, by_acc[r["accession"]]) for r in species_rows[o]]
        cov.append({
            "organism": o,
            "n_proteins": v["n"],
            "n_pdb": 0,
            "n_afdb": 0,
            "n_rvpsd": sum(1 for _, s in src_rows if "RVPSD" in s),
            "n_af3": sum(1 for _, s in src_rows if "AF3" in s),
            "n_esm": sum(1 for _, s in src_rows if "ESM" in s),
            "n_self": sum(1 for _, s in src_rows if "SELF" in s),
            "n_homology": sum(1 for _, s in src_rows if "HOMOLOGY" in s),
            "n_own_structure": v["any"],
            "n_bfvd_only": 0,
            "n_any": v["any"],
            "n_none": v["n"] - v["any"],
            "own_pct": round(v["any"] / v["n"] * 100, 1),
            "any_pct": round(v["any"] / v["n"] * 100, 1),
        })
    json.dump(cov, open(DATA / "virus_coverage.json", "w", encoding="utf-8"),
              ensure_ascii=False)

    print(
        f"stats: proteins={N} any={own} none={none} species={len(species)} "
        f"full={sp_full} partial={sp_part} zero={sp_zero} "
        f"excluded={excluded_total} (genome={len(genome_ex)}, "
        f"nonplant={len(nonplant_ex)}/{excluded_np_species} species) "
        f"index={index_path.name}"
    )


if __name__ == "__main__":
    main()

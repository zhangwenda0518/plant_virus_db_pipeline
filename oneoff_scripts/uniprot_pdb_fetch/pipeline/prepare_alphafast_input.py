# -*- coding: utf-8 -*-
"""为 365 条零覆盖蛋白生成 AlphaFast / AF3-dialect JSON 输入包。

输入：pending_prediction.tsv（365 条 = P1 reviewed 14 + P2 unreviewed 47 + P3 多聚蛋白 304；
实际长度 2,000–3,471 aa，全部在 AF3 token 预算内可直跑，切块精修可选）。
输出：15.uniprot_plant_virus_structures/alphafast_input/
  json/{acc}.json     每蛋白一个 AF3-dialect 任务（id=["A"]，seed=1，version=1）
  manifest.tsv        accession/name/length/reviewed/organism/priority/seed/json_file
  README.md           三种运行模式（Docker / SLURM / Modal）指引与结果回传说明

格式依据 AlphaFast docs/input_format.md（dialect="alphafold3"；纯蛋白用 version=1，
含 RNA/DNA 链的复合物任务才需要 version≥3）。
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from uniprot_structure_fetch import MODULE, log
from prepare_colabfold_input import fetch_fasta

OUT = MODULE / "alphafast_input"


def make_job(acc, seq, organism):
    # id 用字符串 "A"：与超算互联网曙光 AF3 平台的示例输入保持一致（该写法 AlphaFast 也接受）
    return {
        "name": acc,
        "sequences": [{"protein": {"id": "A", "sequence": seq}}],
        "modelSeeds": [1],
        "dialect": "alphafold3",
        "version": 1,
    }


def main():
    rows = list(csv.DictReader(open(MODULE / "pending_prediction.tsv",
                                    encoding="utf-8"), delimiter="\t"))
    log(f"pending rows: {len(rows)}")
    accs = [r["accession"] for r in rows]

    seqs = fetch_fasta(accs)
    missing = [a for a in accs if a not in seqs]
    if missing:
        log(f"WARNING missing sequences: {len(missing)} e.g. {missing[:5]}")

    jdir = OUT / "json"
    jdir.mkdir(parents=True, exist_ok=True)

    n_ok = 0
    manifest = []
    for r in rows:
        acc = r["accession"]
        seq = seqs.get(acc)
        if not seq:
            continue
        declared = int(r["length"] or 0)
        if declared and len(seq) != declared:
            log(f"WARNING {acc}: fasta len {len(seq)} != index len {declared}")
        (jdir / f"{acc}.json").write_text(
            json.dumps(make_job(acc, seq, r["organism"]), indent=2) + "\n",
            encoding="utf-8")
        manifest.append([acc, acc, len(seq), r["reviewed"], r["organism"],
                         r["priority"], 1, f"json/{acc}.json"])
        n_ok += 1

    with open(OUT / "manifest.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["accession", "name", "length", "reviewed", "organism",
                    "priority", "seed", "json_file"])
        w.writerows(sorted(manifest, key=lambda m: (m[5], -m[2])))

    readme = """# alphafast_input — 365 条零覆盖蛋白的 AF3-dialect JSON 输入包

每个 `json/{acc}.json` 是一个独立 AF3 折叠任务（单链蛋白，seed=1，
dialect=alphafold3，version=1），可直接作为 AlphaFast 的 `--input_dir`。
`manifest.tsv` 为逐任务清单（含 priority 分层，可按列拆子集分批跑）。
生成脚本：`oneoff_scripts/uniprot_pdb_fetch/prepare_alphafast_input.py`。

## 运行模式（权重 models/af3.bin.zst 已就位）

1. **Docker（本地/单机 GPU 服务器，NVIDIA）**
   `docker pull romerolabduke/alphafast`；先跑官方 `scripts/setup_databases.sh`
   建库（强烈建议指向 NVMe），再用官方 `run_alphafast.sh` 入口挂载本目录
   （参数名以 https://github.com/RomeroLab/alphafast 官方 README 为准）。
2. **SLURM 集群（Singularity/Apptainer）**：官方示例 `alphafast.sl`；
   共享存储够快可免拷库到本地临时盘。
3. **Modal 无服务器（本机无 GPU 时的最短路径）**：基准 $0.035/输入，
   本包输入 2,000–3,471 aa，按时长上浮，365 条全套估 $30–80；
   Modal 仅支持信用卡（Stripe），不支持支付宝/微信。

## 结果回传（暂为手动）

AlphaFast 输出为 mmCIF（B-factor 即 pLDDT），与本库 viewer/入库通道兼容。
16.fold_web 的自动入库（`foldcore.find_best_model`）目前面向 ColabFold
rank_001 命名，AF3 结果暂请手动放入
`15.uniprot_plant_virus_structures/structures_selffold/{acc}.cif`，
并在 `structures_index.tsv` 的 sources 列追加 SELF、selffold_model 列填文件名；
AF3 结果自动回传通道待接。
"""
    (OUT / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    log(f"bundle ready: {jdir} ({n_ok} jobs) + manifest.tsv + README.md")


if __name__ == "__main__":
    main()

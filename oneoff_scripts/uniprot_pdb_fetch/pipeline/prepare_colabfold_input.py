# -*- coding: utf-8 -*-
"""为 3,698 条待预测蛋白生成 ColabFold 批量输入包。

分两个批次：
  colabfold_input/batch_normal/     3,394 条 ≤2,700aa（3,333 仅BFVD覆盖 + 61 真空），
                                    每蛋白一个 .fasta，colabfold_batch 可整目录跑
  colabfold_input/batch_polyprotein/ 304 条 >2,700aa 多聚蛋白 —— 不直接折叠，
                                    先做结构域切分（列出清单）
另产出 colabfold_input/run_colabfold.sh（GPU 服务器上的执行脚本）。

序列来源：UniProt REST stream，accession 分块 OR 查询。
"""
import csv
import sys
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
from uniprot_structure_fetch import MODULE, log

OUT = MODULE / "colabfold_input"
MAX_LEN = 2700          # ColabFold 常规显存上限约 2700 残基
CHUNK = 100             # 每次查询的 accession 数（GET URL 长度限制）


def fetch_fasta(accs):
    """分块拉 FASTA（curl 子进程 + 重试，比 urllib 耐断流），返回 {accession: seq}。"""
    import subprocess, tempfile, os
    out = {}
    tmpfd, tmppath = tempfile.mkstemp(suffix=".fa"); os.close(tmpfd)
    for i in range(0, len(accs), CHUNK):
        chunk = accs[i:i + CHUNK]
        q = "%20OR%20".join("accession:" + a for a in chunk)
        url = f"https://rest.uniprot.org/uniprotkb/stream?query=({q})&format=fasta"
        for attempt in range(5):
            rc = subprocess.run(["curl", "-s", "--compressed", "--retry", "3",
                                 "--retry-all-errors", "--max-time", "600",
                                 "-o", tmppath, url]).returncode
            if rc == 0:
                break
            time.sleep(5 * (attempt + 1))
        else:
            raise RuntimeError(f"chunk {i//CHUNK+1} download failed")
        acc = None
        for line in open(tmppath, encoding="utf-8"):
            if line.startswith(">"):
                # UniProt FASTA 头: >sp|P03567|NAME ... 或 >P03567 ...
                parts = line[1:].split("|")
                acc = parts[1].strip() if len(parts) >= 3 else line[1:].split()[0].strip()
                out[acc] = []
            elif acc:
                out[acc].append(line.strip())
        log(f"fasta chunk {i//CHUNK+1}: cumulative {len(out)}")
        time.sleep(1)
    os.remove(tmppath)
    return {a: "".join(v) for a, v in out.items()}


def main():
    rows_bfvd = list(csv.DictReader(open(MODULE / "pending_prediction_bfvd_only.tsv",
                                         encoding="utf-8"), delimiter="\t"))
    rows_none = list(csv.DictReader(open(MODULE / "pending_prediction.tsv",
                                         encoding="utf-8"), delimiter="\t"))
    cand = []
    for r in rows_bfvd:
        cand.append({"accession": r["accession"], "length": int(r["length"] or 0),
                     "organism": r["organism"], "src": "bfvd_only",
                     "ref": r.get("bfvd_cluster", "")})
    for r in rows_none:
        cand.append({"accession": r["accession"], "length": int(r["length"] or 0),
                     "organism": r["organism"], "src": "vacuum",
                     "ref": ""})
    # 去重（两个清单理论上不重叠，保险）
    seen = set()
    cand = [c for c in cand if not (c["accession"] in seen or seen.add(c["accession"]))]
    log(f"candidates: {len(cand)}")

    normal = [c for c in cand if 0 < c["length"] <= MAX_LEN]
    poly = [c for c in cand if c["length"] > MAX_LEN]
    log(f"normal(<= {MAX_LEN}aa): {len(normal)} | polyprotein(> {MAX_LEN}aa): {len(poly)}")

    accs = [c["accession"] for c in normal]
    seqs = fetch_fasta(accs)
    missing = [a for a in accs if a not in seqs]
    log(f"sequences fetched: {len(seqs)}, missing: {len(missing)}")

    bdir = OUT / "batch_normal"
    bdir.mkdir(parents=True, exist_ok=True)
    (OUT / "batch_polyprotein").mkdir(parents=True, exist_ok=True)
    for c in normal:
        s = seqs.get(c["accession"])
        if not s:
            continue
        (bdir / f"{c['accession']}.fasta").write_text(
            f">{c['accession']} {c['organism']}\n" + "\n".join(s[i:i+60] for i in range(0, len(s), 60)) + "\n",
            encoding="utf-8")
    with open(OUT / "batch_polyprotein" / "polyprotein_list.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["accession", "length", "organism", "src", "bfvd_ref"])
        for c in sorted(poly, key=lambda x: -x["length"]):
            w.writerow([c["accession"], c["length"], c["organism"], c["src"], c["ref"]])
    # 逐蛋白清单（映射结果用）
    with open(OUT / "fold_manifest.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["accession", "length", "organism", "src", "bfvd_ref", "batch"])
        for c in sorted(normal, key=lambda x: -x["length"]):
            w.writerow([c["accession"], c["length"], c["organism"], c["src"], c["ref"], "normal"])
        for c in sorted(poly, key=lambda x: -x["length"]):
            w.writerow([c["accession"], c["length"], c["organism"], c["src"], c["ref"], "polyprotein"])
    # 执行脚本
    sh = f"""#!/usr/bin/env bash
# ColabFold 批量预测 —— 在 GPU 服务器（Linux/WSL2，NVIDIA 显存≥16GB）执行
# 安装参考: https://github.com/sokrypton/ColabFold (mamba install -c conda-forge colabfold)
# 预计: RTX4090 单卡约 1-2 分钟/蛋白(≤300aa, MMseqs2 API MSA)，3,394 条约 2-4 GPU-天
set -euo pipefail
INPUT_DIR="{bdir.name}/batch_normal"
OUT_DIR="colabfold_results"
mkdir -p "$OUT_DIR"
# MSA 用 ColabFold 公共 MMseqs2 API（无需本地 2TB 数据库）；限速可用 --data 需自建库
colabfold_batch \\
  --msa-mode mmseqs2_uniref_env \\
  --num-models 3 \\
  --num-recycle 3 \\
  --model-type alphafold2_ptm \\
  --rank plddt \\
  --job-name pending_fold \\
  "$INPUT_DIR" "$OUT_DIR"
"""
    (OUT / "run_colabfold.sh").write_text(sh, encoding="utf-8", newline="\n")
    log(f"bundle ready: {bdir} ({len(normal)} fasta) + batch_polyprotein ({len(poly)}) + run_colabfold.sh")


if __name__ == "__main__":
    main()

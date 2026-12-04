#!/usr/bin/env bash
set -u
export PATH=/root/miniconda3/bin:$PATH
cd /root/autodl-tmp
echo "[1] install mafft"
which mafft || (apt-get install -y mafft 2>&1 | tail -1) || conda install -y -c bioconda mafft 2>&1 | tail -1
mafft --version 2>&1 | head -1
echo "[2] prepare query + homologs"
mkdir -p msa_work
cp /root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa msa_work/query.fa
# query 改名为 PSTVd_full（predict.py 取文件第一条为 query）
cp /root/autodl-tmp/rna_full.fasta msa_work/ 2>/dev/null || true
echo "[3] concatenate query + homologs (query first)"
python - <<'P'
import io
q = io.open("/root/autodl-tmp/msa_work/query.fa", encoding="utf-8").read().splitlines()
qseq = "".join(q[1:]).replace("U", "T")
hom = io.open("/root/autodl-tmp/msa_input.fasta", encoding="utf-8").read()
with io.open("/root/autodl-tmp/msa_work/all.fa", "w", encoding="utf-8") as f:
    f.write(">PSTVd_full\n" + qseq + "\n")
    for block in hom.split(">")[1:]:
        lines = block.strip().splitlines()
        if not lines: continue
        name = lines[0].strip().replace(" ", "_")
        s = "".join(lines[1:]).replace("U", "T")
        f.write(">" + name + "\n" + s + "\n")
n = open("/root/autodl-tmp/msa_work/all.fa").read().count(">")
print("all.fa sequences:", n)
P
echo "[4] mafft align"
mafft --auto --thread 8 --quiet msa_work/all.fa > msa_work/msa.sto 2> msa_work/mafft.log || mafft --auto --thread 8 msa_work/all.fa > msa_work/msa.sto 2>/dev/null
grep -c "^>" msa_work/msa.sto || grep -c " " msa_work/msa.sto | head -1
ls -la msa_work/msa.sto
echo "[5] convert stockholm -> a3m (query first, del gap-cols in query, lowercase inserts)"
python - <<'P'
import io, re
# 简易 Stockholm 解析（mafft --quiet 输出 FASTA 兼容；若实际是 fasta 直接处理）
raw = io.open("/root/autodl-tmp/msa_work/msa.sto", encoding="utf-8").read()
recs = []
if raw.startswith("#"):
    cur = None; buf = []
    for line in raw.splitlines():
        if line.startswith("//"):
            if cur: recs.append((cur, "".join(buf)))
            cur = None; buf = []
        elif line.startswith("#"):
            continue
        elif cur is not None:
            parts = line.split()
            if len(parts) >= 2:
                if cur is None or parts[0] != cur:
                    if cur and recs and recs[-1][0] == cur:
                        recs[-1] = (cur, recs[-1][1] + parts[1])
                    else:
                        pass
                # 累积（Stockholm 多行）
                if recs and recs[-1][0] == parts[0]:
                    recs[-1] = (parts[0], recs[-1][1] + parts[1])
                else:
                    recs.append((parts[0], parts[1]))
else:
    for block in raw.split(">")[1:]:
        lines = block.strip().splitlines()
        if lines: recs.append((lines[0].strip(), "".join(lines[1:])))
print("aligned records:", len(recs))
# query 是第一条
qname, qaln = recs[0]
# 去掉 query 为 gap 的列
keep = [i for i, c in enumerate(qaln) if c != "-"]
# a3m：query 大写；其他序列在 query-gap 列的字符小写（插入）
with io.open("/root/autodl-tmp/msa_work/PSTVd_full_expanded.a3m", "w", encoding="utf-8") as f:
    f.write(">" + qname + "\n" + "".join(qaln[i] for i in keep).replace("-", "") + "\n")
    for name, aln in recs[1:200]:  # -nrows 200 上限
        s = []
        for i, c in enumerate(aln):
            if i in keep:
                s.append(c.upper() if c != "-" else "-")
            else:
                if c != "-": s.append(c.lower())
        f.write(">" + name + "\n" + "".join(s) + "\n")
qcheck = "".join(qaln[i] for i in keep).replace("-", "")
orig = io.open("/root/autodl-tmp/msa_work/query.fa", encoding="utf-8").read().splitlines()[1].replace("U", "T")
print("query roundtrip OK:", qcheck == orig, "| aln len:", len(qaln), "| n_rows written:", min(200, len(recs)))
P
ls -la /root/autodl-tmp/msa_work/PSTVd_full_expanded.a3m
echo MSA_BUILD_DONE

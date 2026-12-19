#!/usr/bin/env bash
# 为 /identify/ 的本地 BLASTX 准备蛋白参考库（refprot）。
#
# 数据源（src/db_builder/orf_annotation/A-refset，712,070 条代表蛋白）：
#   refprot.faa / refprot.dmnd / refprot.desc.tsv / refprot.source.tsv
# 代码会自动在以下位置找：~/orfann/A-refset、/root/orfann/A-refset、
# /opt/plant_virus_db/A-refset；也可用 REF_PROT_DIR 指定。
#
# 用法：
#   bash setup_local_protein.sh [REF_DIR] [BLAST_DB_DIR]
# 默认：
#   REF_DIR=$HOME/orfann/A-refset
#   BLAST_DB_DIR=/opt/plant_virus_db/blast_db/refprot
set -euo pipefail

REF_DIR="${1:-$HOME/orfann/A-refset}"
DB_DIR="${2:-/opt/plant_virus_db/blast_db/refprot}"

DIAMOND_BIN="${DIAMOND_BIN:-$(command -v diamond || true)}"
MAKEBLASTDB_BIN="${MAKEBLASTDB_BIN:-$(command -v makeblastdb || true)}"
BLASTX_BIN="${BLASTX_BIN:-$(command -v blastx || true)}"

echo "REF_DIR      = $REF_DIR"
echo "BLAST_DB_DIR = $DB_DIR"
echo "diamond      = ${DIAMOND_BIN:-<not found>}"
echo "makeblastdb  = ${MAKEBLASTDB_BIN:-<not found>}"
echo

[ -s "$REF_DIR/refprot.faa" ] || {
  echo "错误：找不到 $REF_DIR/refprot.faa" >&2
  echo "请把 A-refset 放到该目录，或用 REF_PROT_DIR 指定实际路径。" >&2
  exit 1
}

mkdir -p "$DB_DIR"

# 1) 优先 DIAMOND（快，代码默认用它）
if [ -n "$DIAMOND_BIN" ]; then
  if [ -s "$REF_DIR/refprot.dmnd" ]; then
    echo "✓ 已有 refprot.dmnd：$REF_DIR/refprot.dmnd"
  else
    echo "构建 DIAMOND 库（约 255 MB，几分钟）..."
    "$DIAMOND_BIN" makedb --in "$REF_DIR/refprot.faa" -d "$REF_DIR/refprot" --threads 8
    echo "✓ 已生成 $REF_DIR/refprot.dmnd"
  fi
  echo
  echo "冒烟测试（diamond blastx）..."
  TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
  printf ">smoke\nATGAAAACCGCGTATATTGCGAAACAACGCCAGATTAGCTTTGTGAAATCTCACTTTTCTCGTCAGCTGGAAGAACGTCTGGGTCTGATTGAAGTTCAG\n" > "$TMP/q.fna"
  "$DIAMOND_BIN" blastx -d "$REF_DIR/refprot.dmnd" -q "$TMP/q.fna" -f 6 qseqid sseqid pident evalue bitscore --evalue 1e-3 -k 3 --quiet || true
  echo
  echo "完成。代码默认读取 REF_PROT_DMND=$REF_DIR/refprot.dmnd"
  exit 0
fi

# 2) 没有 diamond：用 BLAST+ 预建蛋白库，代码会自动回退 blastx
[ -n "$MAKEBLASTDB_BIN" ] || {
  echo "错误：既没有 diamond 也没有 makeblastdb。" >&2
  echo "安装任一即可：conda install -y -c bioconda diamond   # 推荐" >&2
  echo "或：conda install -y -c bioconda blast" >&2
  exit 1
}

if [ -s "$DB_DIR/refprot.pin" ] || [ -s "$DB_DIR/refprot.psq" ]; then
  echo "✓ 已有 BLAST 蛋白库：$DB_DIR/refprot"
else
  echo "构建 BLAST 蛋白库（makeblastdb，约 2-5 分钟）..."
  "$MAKEBLASTDB_BIN" -in "$REF_DIR/refprot.faa" -dbtype prot -out "$DB_DIR/refprot" -parse_seqids
  echo "✓ 已生成 $DB_DIR/refprot"
fi

echo
echo "冒烟测试（blastx）..."
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
printf ">smoke\nATGAAAACCGCGTATATTGCGAAACAACGCCAGATTAGCTTTGTGAAATCTCACTTTTCTCGTCAGCTGGAAGAACGTCTGGGTCTGATTGAAGTTCAG\n" > "$TMP/q.fna"
"${BLASTX_BIN:-blastx}" -query "$TMP/q.fna" -db "$DB_DIR/refprot" -evalue 1e-3 -max_target_seqs 3 \
  -outfmt "6 qseqid sseqid pident evalue bitscore" 2>/dev/null | head -3 || true

echo
echo "完成。请确认服务环境变量："
echo "  REF_PROT_DIR=$REF_DIR"
echo "  REF_PROT_BLAST_DB=$DB_DIR/refprot"
echo "设置后重启 metaboluli 服务，并在页面 BLASTX 标签里选 Local DB。"

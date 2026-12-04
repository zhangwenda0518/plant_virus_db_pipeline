#!/usr/bin/env bash
# 安装本地 NCBI CDD (RPS-BLAST) 库，供 /metabuli/ 的 Conserved Domains 使用。
#
# 背景：NCBI Batch CD-Search 的 CGI 接口（Structure/bwrpsb/bwrpsb.cgi）已被
# Google reCAPTCHA 人机验证拦截，服务器端 POST 只会拿到验证页、拿不到 cdsid。
# 本地跑 RPS-BLAST + CDD PSSM 库可以完全绕开该限制，结果与网页 CD-Search 同源。
#
# 用法：  sudo bash setup_local_cdd.sh [安装目录]
# 默认：  /opt/plant_virus_db/blast_db/cdd
set -euo pipefail

DEST="${1:-/opt/plant_virus_db/blast_db/cdd}"
BASE="https://ftp.ncbi.nih.gov/pub/mmdb/cdd"
RPSBLAST="${RPSBLAST_BIN:-$(command -v rpsblast || true)}"

command -v curl >/dev/null 2>&1 || { echo "错误：需要 curl" >&2; exit 1; }
[ -n "$RPSBLAST" ] || {
  echo "错误：找不到 rpsblast。先安装 BLAST+，例如：" >&2
  echo "  /opt/miniconda3/bin/conda install -y -c bioconda blast" >&2
  exit 1
}

mkdir -p "$DEST"
cd "$DEST"

if [ ! -f .cdd_installed ]; then
  echo "[1/3] 下载 Cdd_LE.tar.gz（预格式化 RPS-BLAST 库，约 1.8 GB）..."
  curl -L --retry 3 --retry-delay 5 -o Cdd_LE.tar.gz "$BASE/little_endian/Cdd_LE.tar.gz"
  echo "[2/3] 解压到 $DEST ..."
  tar -xzf Cdd_LE.tar.gz
  rm -f Cdd_LE.tar.gz
  touch .cdd_installed
else
  echo "[1/3] 已存在 .cdd_installed，跳过库下载"
fi

if [ ! -f cddid.tbl ]; then
  echo "[3/3] 下载注释表 cddid.tbl（PSSM-ID → accession / short name / description）..."
  curl -L --retry 3 --retry-delay 5 -o cddid.tbl.gz "$BASE/cddid.tbl.gz"
  gunzip -f cddid.tbl.gz
else
  echo "[3/3] cddid.tbl 已存在"
fi

echo
echo "库文件："
ls -lh "$DEST" | sed -n '1,20p'

# 选择 -db 参数：优先裸库名，其次 .pal 别名
DB="Cdd"
if [ ! -f "Cdd.psq" ] && [ ! -f "Cdd.pin" ] && [ -f "Cdd.pal" ]; then
  DB="Cdd.pal"
fi

echo
echo "冒烟测试（rpsblast -db $DB）..."
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
printf ">smoke\nMKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQ\n" > "$TMP/q.faa"
"$RPSBLAST" -query "$TMP/q.faa" -db "$DEST/$DB" -evalue 0.01 \
  -seg no -comp_based_stats 1 -max_target_seqs 5 \
  -outfmt "6 qseqid sseqid pssmid evalue bitscore qstart qend qlen" \
  | head -5 || true

echo
echo "完成。代码默认读取："
echo "  CDD_DB=$DEST/Cdd"
echo "  CDD_ID_TBL=$DEST/cddid.tbl"
echo "若实际文件名不同，在 metabuli-api.service 里设置环境变量 CDD_DB / CDD_ID_TBL 后重启服务。"

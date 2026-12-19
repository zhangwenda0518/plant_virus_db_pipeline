#!/usr/bin/env bash
# build_refset.sh -- curated viral protein reference set for the plant-virus
# ORF annotation engine (module src/db_builder/orf_annotation, Agent A).
#
# Runs on the shared build server. Stages are idempotent: each one skips when
# its output already exists and is non-empty, so a killed run can be resumed by
# re-invoking this script.
#
# Inputs (read-only):
#   ~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.EX.acc.fasta   RVDB v31 external-accession proteins
#   ~/database/uniport_db/swiss_port/Viruses.fa                  Swiss-Prot viruses
#   ~/orfann/A-refset/src/refseq/viral.1.protein.faa             NCBI RefSeq viral protein release
#   ~/orfann/A-refset/src/our_cds.faa                            29,053 our-CDS proteins
# Outputs (in ~/orfann/A-refset/):
#   refprot.faa              representative proteins (reference set)
#   refprot.dmnd             DIAMOND db of refprot.faa
#   refprot.faa.outlist      one representative ID per line
#   refprot.faa.cluster.tsv  mmseqs cluster membership (rep <tab> member)
#   our_cds_accessions.txt   protein_ids of our CDS (keep-out list for Agent B)
#   stats.tsv                counts / sizes / dedup rate
#
# usage: bash ~/orfann/A-refset/build_refset.sh
set -euo pipefail

BASE=~/orfann/A-refset
SRC=$BASE/src
THREADS=${THREADS:-48}
MMSEQS=~/biosoft/binary/mmseqs
DIAMOND=~/biosoft/binary/diamond
IN=$BASE/refprot_input.faa
PREFIX=$BASE/clu90           # easy-cluster prefix
LOG=$BASE/logs

mkdir -p "$LOG" "$BASE/tmp"
export TMPDIR=$BASE/tmp

echo "[$(date '+%F %T')] stage 1: merge sources"
if [ ! -s "$IN" ]; then
  # headers: keep the first token (mmseqs / diamond ID); full description is kept after the space
  cat "$SRC/refseq/viral.1.protein.faa" \
      ~/database/uniport_db/swiss_port/Viruses.fa \
      ~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.EX.acc.fasta \
      "$SRC/our_cds.faa" > "$IN"
fi
N_IN=$(grep -c '^>' "$IN")
echo "  input sequences: $N_IN"

echo "[$(date '+%F %T')] stage 2: mmseqs easy-cluster 90% id / 90% cov"
if [ ! -s "${PREFIX}_rep_seq.fasta" ]; then
  nice -n 10 "$MMSEQS" easy-cluster "$IN" "$PREFIX" "$BASE/tmp/clu" \
      --min-seq-id 0.90 -c 0.9 --cov-mode 1 \
      --threads "$THREADS" -v 2 \
      > "$LOG/easy_cluster.log" 2>&1
fi
N_REP=$(grep -c '^>' "${PREFIX}_rep_seq.fasta")
N_CLU=$(cut -f1 "${PREFIX}_cluster.tsv" | sort -u | wc -l)
echo "  representatives: $N_REP   clusters: $N_CLU"
# free the cluster scratch space immediately (shared /home is tight)
rm -rf "$BASE/tmp"/* 2>/dev/null || true

echo "[$(date '+%F %T')] stage 3: publish refprot.faa"
cp -f "${PREFIX}_rep_seq.fasta" "$BASE/refprot.faa"
cp -f "${PREFIX}_cluster.tsv"  "$BASE/refprot.faa.cluster.tsv"
# representative IDs (first whitespace token after '>')
grep '^>' "$BASE/refprot.faa" | sed 's/^>//; s/[[:space:]].*$//' > "$BASE/refprot.faa.outlist"

echo "[$(date '+%F %T')] stage 4: diamond makedb"
if [ ! -s "$BASE/refprot.dmnd" ]; then
  nice -n 10 "$DIAMOND" makedb --in "$BASE/refprot.faa" -d "$BASE/refprot.dmnd" \
      --threads "$THREADS" > "$LOG/diamond_makedb.log" 2>&1
fi

echo "[$(date '+%F %T')] stage 5: keep-out list (our protein_ids)"
grep '^>' "$SRC/our_cds.faa" \
  | sed -n 's/.*\[protein_id=\([^]]*\)\].*/\1/p' \
  | sort -u > "$BASE/our_cds_accessions.txt"
echo "  our protein_ids: $(wc -l < "$BASE/our_cds_accessions.txt")"

echo "[$(date '+%F %T')] stage 6: exact-match duplicate fraction of our CDS"
# our proteins that are already present in the reference set at 100% identity
# over 100% of the query (diamond blastp, --id 100 --query-cover 100)
if [ ! -s "$BASE/our_cds_exact_in_ref.tsv" ]; then
  nice -n 10 "$DIAMOND" blastp -q "$SRC/our_cds.faa" -d "$BASE/refprot.dmnd" \
      -o "$BASE/our_cds_exact_in_ref.tsv" --id 100 --query-cover 100 \
      --max-target-seqs 1 --threads "$THREADS" -f 6 qseqid sseqid pident length \
      qcovhsp scovhsp evalue > "$LOG/our_cds_exact.log" 2>&1
fi
N_OUR=$(grep -c '^>' "$SRC/our_cds.faa")
N_EXACT=$(cut -f1 "$BASE/our_cds_exact_in_ref.tsv" | sort -u | wc -l)

echo "[$(date '+%F %T')] stage 7: representative provenance map"
if [ ! -s "$BASE/refprot.source.tsv" ]; then
  : > "$BASE/src/all_ids_source.tsv"
  for pair in "refseq:$SRC/refseq/viral.1.protein.faa" \
              "swissprot:$HOME/database/uniport_db/swiss_port/Viruses.fa" \
              "rvdb:$HOME/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.EX.acc.fasta" \
              "our_cds:$SRC/our_cds.faa"; do
    tag=${pair%%:*}; f=${pair#*:}
    awk -v t="$tag" '/^>/{print substr($1,2)"\t"t}' "$f" >> "$BASE/src/all_ids_source.tsv"
  done
  awk 'NR==FNR{src[$1]=$2; next} {print $1"\t"(src[$1]?src[$1]:"unknown")}' \
      "$BASE/src/all_ids_source.tsv" "$BASE/refprot.faa.outlist" \
      > "$BASE/refprot.source.tsv"
  rm -f "$BASE/src/all_ids_source.tsv"
fi

echo "[$(date '+%F %T')] stage 7b: representative descriptions"
if [ ! -s "$BASE/refprot.desc.tsv" ]; then
  ALL=$BASE/src/all_id_desc.tsv
  : > "$ALL"
  # RefSeq: ">ACC description"
  awk '/^>/{id=substr($1,2); $1=""; sub(/^ /,""); print id"\t"$0}' \
      "$SRC/refseq/viral.1.protein.faa" >> "$ALL"
  # Swiss-Prot: ">sp|ACC|ENTRY description"
  awk '/^>/{id=substr($1,2); $1=""; sub(/^ /,""); print id"\t"$0}' \
      ~/database/uniport_db/swiss_port/Viruses.fa >> "$ALL"
  # our CDS: description from [protein=...]
  awk '/^>/{id=substr($1,2); d=""; if (match($0,/\[protein=[^]]*\]/)) {d=substr($0,RSTART+9,RLENGTH-10)}; print id"\t"d}' \
      "$SRC/our_cds.faa" >> "$ALL"
  # RVDB: Protein_id <tab> Accession_id <tab> Protein_name <tab> Species <tab> TaxID
  awk -F'\t' 'NR>1 && $1!="" {print $1"\t"$3}' \
      ~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.info.tab >> "$ALL"
  awk -F'\t' 'NR==FNR{d[$1]=$2; next} {print $1"\t"(d[$1]?d[$1]:"")}' \
      "$ALL" "$BASE/refprot.faa.outlist" > "$BASE/refprot.desc.tsv"
  rm -f "$ALL"
fi

echo "[$(date '+%F %T')] stage 8: stats"
du -h "$BASE/refprot.faa" "$BASE/refprot.dmnd" > "$BASE/stats_sizes.txt"
# exact duplicates of our CDS that sit in another source's cluster (i.e. our
# protein is already in RefSeq/RVDB/Swiss-Prot, not merely its own representative)
N_EXACT_OTHER=$(awk -F'\t' 'NR==FNR{src[$1]=$2; next} {if (src[$2]!="our_cds") c[$1]=1} END{print length(c)}' \
    "$BASE/refprot.source.tsv" "$BASE/our_cds_exact_in_ref.tsv")
{
  printf 'metric\tvalue\n'
  printf 'input_sequences\t%s\n' "$N_IN"
  printf 'refseq_viral\t%s\n' "$(grep -c '^>' "$SRC/refseq/viral.1.protein.faa")"
  printf 'swissprot_viruses\t%s\n' "$(grep -c '^>' ~/database/uniport_db/swiss_port/Viruses.fa)"
  printf 'rvdb_v31_exacc\t%s\n' "$(grep -c '^>' ~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.EX.acc.fasta)"
  printf 'our_cds\t%s\n' "$N_OUR"
  printf 'clusters\t%s\n' "$N_CLU"
  printf 'representatives\t%s\n' "$N_REP"
  printf 'dedup_rate\t%s\n' "$(awk -v a="$N_IN" -v b="$N_REP" 'BEGIN{printf "%.4f", 1-b/a}')"
  printf 'our_cds_exact_in_ref\t%s\n' "$N_EXACT"
  printf 'our_cds_exact_frac\t%s\n' "$(awk -v a="$N_OUR" -v b="$N_EXACT" 'BEGIN{printf "%.4f", b/a}')"
  printf 'our_cds_exact_in_other_source\t%s\n' "$N_EXACT_OTHER"
  printf 'our_cds_exact_other_frac\t%s\n' "$(awk -v a="$N_OUR" -v b="$N_EXACT_OTHER" 'BEGIN{printf "%.4f", b/a}')"
  printf 'refprot_faa_bytes\t%s\n' "$(stat -c %s "$BASE/refprot.faa")"
  printf 'refprot_dmnd_bytes\t%s\n' "$(stat -c %s "$BASE/refprot.dmnd")"
  printf 'refprot_desc_ids\t%s\n' "$(wc -l < "$BASE/refprot.desc.tsv")"
} > "$BASE/stats.tsv"
{
  printf 'source\tn_reps\n'
  cut -f2 "$BASE/refprot.source.tsv" | sort | uniq -c \
    | awk '{print $2"\t"$1}'
} > "$BASE/stats_sources.tsv"

echo "[$(date '+%F %T')] done"
cat "$BASE/stats.tsv"
cat "$BASE/stats_sources.tsv"

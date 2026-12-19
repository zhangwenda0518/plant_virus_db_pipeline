#!/usr/bin/env bash
# fetch_organelle_genomes.sh -- Agent D, src/db_builder/orf_annotation
#
# Fetch the organelle / viroid test panel from NCBI E-utilities on the build
# server, 2-stage (esearch -> numeric UID -> efetch), so the panel is chosen by
# query rather than by hardcoded accessions.  Hardcoded accessions are kept only
# as a fallback when a query returns nothing.
#
#   Panel
#     plastome x2   RefSeq complete chloroplast, 120-180 kb, Viridiplantae
#     plant mito x2 RefSeq complete mitochondrion, 100-800 kb, Viridiplantae
#     virus x1      NC_116488.1 (the module's own verification genome)
#     viroid x1     Potato spindle tuber viroid NC_002030.1 (RefSeq)
#
# Usage:  bash fetch_organelle_genomes.sh [outdir]     (default: genomes)
set -uo pipefail
OUT="${1:-genomes}"
mkdir -p "$OUT"

EUT="https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
UA="orfann-agentD/1.0"

# search_fetch <label-prefix> <term> <must-match-regex> <want>
search_fetch() {
  local prefix="$1" term="$2" must="$3" want="$4"
  local ids
  ids=$(curl -sS -m 90 -A "$UA" "$EUT/esearch.fcgi?db=nuccore&retmax=${want}&retmode=json" \
        --data-urlencode "term=$term" \
        | tr ',' '\n' | sed -n 's/.*"\([0-9]\{4,\}\)".*/\1/p' | head -"$want" | paste -sd, -)
  if [ -z "$ids" ]; then echo "  [esearch] no ids for: $term"; return 1; fi
  echo "  [esearch] uids: $ids"
  curl -sS -m 180 -A "$UA" "$EUT/efetch.fcgi?db=nuccore&id=${ids}&rettype=fasta&retmode=text" \
    > "$OUT/.batch.$$.fna"
  # split multi-FASTA, keep records whose title matches the expected organism
  awk -v out="$OUT/.rec.$$." '/^>/{n++} {print > (out n ".fna")}' "$OUT/.batch.$$.fna"
  local got=0 f
  for f in "$OUT"/.rec.$$.*.fna; do
    [ -s "$f" ] || continue
    if head -1 "$f" | grep -qiE "$must"; then
      got=$((got+1))
      local dest="$OUT/${prefix}${got}.fna"
      [ -s "$dest" ] || mv "$f" "$dest"
      printf '[ok]   %-11s %8s bp  %s\n' "$(basename "$dest" .fna)" \
        "$(grep -v '^>' "$dest" | tr -d '\n' | wc -c)" "$(head -1 "$dest" | cut -c2-100)"
    fi
    rm -f "$f"
  done
  rm -f "$OUT/.batch.$$.fna"
  [ "$got" -gt 0 ]
}

fetch_acc() {   # fetch_acc <label> <accession>
  local label="$1"
  local acc="$2"
  local out="$OUT/${label}.fna"
  if [ -s "$out" ] && grep -q '^>' "$out"; then
    echo "[skip] $label ($acc) already present"; return 0
  fi
  curl -sS -m 180 -A "$UA" \
    "$EUT/efetch.fcgi?db=nuccore&id=${acc}&rettype=fasta&retmode=text" > "$out.tmp"
  if grep -q '^>' "$out.tmp"; then
    mv "$out.tmp" "$out"
    printf '[ok]   %-11s %8s bp  %s\n' "$label" \
      "$(grep -v '^>' "$out" | tr -d '\n' | wc -c)" "$(head -1 "$out" | cut -c2-100)"
  else
    echo "[FAIL] $label $acc" >&2; head -3 "$out.tmp" >&2; rm -f "$out.tmp"; return 1
  fi
  sleep 1
}

echo "== plastomes (esearch) =="
search_fetch plastome \
  'chloroplast[Title] AND complete genome[Title] AND 120000:180000[SLEN] AND refseq[filter] AND Viridiplantae[Organism]' \
  'chloroplast|plastid' 2 || true
[ -s "$OUT/plastome1.fna" ] || fetch_acc plastome1 NC_001879.2
[ -s "$OUT/plastome2.fna" ] || fetch_acc plastome2 NC_000932.1

echo "== plant mitochondria (esearch) =="
search_fetch mito \
  'mitochondrion[Title] AND complete genome[Title] AND 100000:800000[SLEN] AND refseq[filter] AND Viridiplantae[Organism]' \
  'mitochondrion' 2 || true
[ -s "$OUT/mito1.fna" ] || fetch_acc mito1 NC_006581.1
[ -s "$OUT/mito2.fna" ] || fetch_acc mito2 NC_001284.2

echo "== virus + viroid (known RefSeq) =="
fetch_acc virus  NC_116488.1
fetch_acc viroid NC_002030.1

{ printf 'label\taccession\ttitle\tbp\n'
  for f in "$OUT"/*.fna; do
    [ -s "$f" ] || continue
    printf '%s\t%s\t%s\t%s\n' \
      "$(basename "$f" .fna)" \
      "$(head -1 "$f" | awk '{print $1}' | tr -d '>')" \
      "$(head -1 "$f" | cut -d' ' -f2-)" \
      "$(grep -v '^>' "$f" | tr -d '\n' | wc -c)"
  done
} > "$OUT/PANEL.tsv"
echo "== panel =="
cat "$OUT/PANEL.tsv"

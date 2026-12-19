#!/bin/bash
# b_valid_run.sh - Agent B validation benchmarks, server side.
# Runs on the shared server; all jobs nice -n 10, <=32 threads, own outputs only.
#
#   bash ~/orfann/B-valid/b_valid_run.sh b1      # 500-CDS tool comparison
#   bash ~/orfann/B-valid/b_valid_run.sh b2      # contamination probe
#   bash ~/orfann/B-valid/b_valid_run.sh all
#
# Every step appends "TOOL<TAB>step<TAB>seconds" to out/timing.tsv so the tool
# matrix can quote real wall-clock numbers.

set -uo pipefail

B="$HOME/orfann/B-valid"
DIA="$HOME/biosoft/binary/diamond"
HMSEARCH="$HOME/mambaforge/bin/hmmsearch"
HMMSCAN="$HOME/mambaforge/bin/hmmscan"
RVDB_HMM="$HOME/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm"
RVDB_DMND="$HOME/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.EX.acc.dmnd"
PFAM="$HOME/database/pfam-v35/Pfam-A.hmm"
VOG="$HOME/hyp_annot_20261029/work/db/vog_all.hmm"
SPROT_DMND="$HOME/database/uniport_db/swiss_port/uniprot_sprot.dmnd"
SPROT_DIR="$HOME/database/uniport_db/swiss_port"
SRC_FAA="$HOME/hyp_annot_20261029/input/pv_all_cds.faa"
THREADS=16

mkdir -p "$B"/{in,out,log}

now() { date +%s.%N; }
stamp() {  # stamp <tool> <step> <start>
  local e; e=$(now)
  awk -v a="$3" -v b="$e" -v t="$1" -v s="$2" \
    'BEGIN{printf "%s\t%s\t%.1f\n", t, s, b-a}' >> "$B/out/timing.tsv"
}

log() { echo "[$(date +%H:%M:%S)] $*"; }

# ------------------------------------------------------------------ B1 query
build_b1() {
  if [ ! -s "$B/in/b1_query.faa" ]; then
    log "subsetting pv_all_cds.faa -> b1_query.faa"
    python3 -I - "$SRC_FAA" "$B/in/b1_ids.txt" "$B/in/b1_query.faa" <<'PY'
import sys
src, idfile, out = sys.argv[1], sys.argv[2], sys.argv[3]
want = {l.strip() for l in open(idfile) if l.strip()}
keep, name, buf = 0, None, []
n = 0
with open(src) as fh, open(out, "w") as w:
    for line in fh:
        if line.startswith(">"):
            if name and keep:
                w.write(name + "".join(buf)); n += 1
            name, buf = line, []
            pid = ""
            for tok in line.split():
                if tok.startswith("[protein_id="):
                    pid = tok.split("=", 1)[1].rstrip("]")
                    break
            keep = pid in want
        else:
            buf.append(line)
    if name and keep:
        w.write(name + "".join(buf)); n += 1
print("wrote", n, "of", len(want), file=sys.stderr)
PY
  fi
  grep -c '^>' "$B/in/b1_query.faa"
}

run_b1() {
  local Q="$B/in/b1_query.faa"
  local O="$B/out"
  build_b1 >/dev/null

  # --- DIAMOND, four sensitivity settings against the same virus protein DB
  local mode
  for mode in fast default sensitive verysensitive; do
    local flag=""
    [ "$mode" = "fast" ] && flag="--fast"
    [ "$mode" = "sensitive" ] && flag="--sensitive"
    [ "$mode" = "verysensitive" ] && flag="--very-sensitive"
    local out="$O/b1_diamond_${mode}.tsv"
    local s; s=$(now)
    nice -n 10 "$DIA" blastp $flag --evalue 1e-5 --max-target-seqs 5 \
      --threads "$THREADS" --quiet \
      --outfmt 6 qseqid sseqid pident length evalue bitscore qlen slen stitle \
      -d "$RVDB_DMND" -q "$Q" -o "$out" > "$B/log/b1_diamond_${mode}.log" 2>&1
    stamp "diamond_${mode}" "b1_500q" "$s"
    log "diamond ${mode}: $(wc -l < "$out") rows"
  done

  # --- refprot.dmnd (Agent A) when it exists
  local REF="$HOME/orfann/A-refset/refprot.dmnd"
  if [ -s "$REF" ]; then
    local out="$O/b1_diamond_refprot.tsv"
    local s; s=$(now)
    nice -n 10 "$DIA" blastp --very-sensitive --evalue 1e-5 --max-target-seqs 5 \
      --threads "$THREADS" --quiet \
      --outfmt 6 qseqid sseqid pident length evalue bitscore qlen slen stitle \
      -d "$REF" -q "$Q" -o "$out" > "$B/log/b1_diamond_refprot.log" 2>&1
    stamp "diamond_refprot_vs" "b1_500q" "$s"
    log "diamond refprot: $(wc -l < "$out") rows"
  else
    log "refprot.dmnd ABSENT - A-refset not built yet (recorded as 未执行)"
    echo -e "diamond_refprot_vs\tb1_500q\tNA" >> "$O/timing.tsv"
  fi

  # --- Pfam hmmscan (profile DB is the model side; query is the 500 proteins)
  local s; s=$(now)
  nice -n 10 "$HMMSCAN" --cpu 12 --noali -E 1e-5 \
    --domtblout "$O/b1_pfam.domtbl" -o "$B/log/b1_pfam.out" \
    "$PFAM" "$Q" > "$B/log/b1_pfam.err" 2>&1
  stamp "hmmscan_pfam" "b1_500q" "$s"
  log "hmmscan pfam done: $(grep -vc '^#' "$O/b1_pfam.domtbl" || true) domtbl rows"

  # --- VOG/VFAM and RVDB-FAM in hmmsearch orientation (models as queries)
  s=$(now)
  nice -n 10 "$HMSEARCH" --cpu 12 --noali -E 1e-5 \
    --domtblout "$O/b1_vog.domtbl" -o "$B/log/b1_vog.out" \
    "$VOG" "$Q" > "$B/log/b1_vog.err" 2>&1
  stamp "hmmsearch_vog" "b1_500q" "$s"
  log "hmmsearch vog done: $(grep -vc '^#' "$O/b1_vog.domtbl" || true) domtbl rows"

  s=$(now)
  nice -n 10 "$HMSEARCH" --cpu 12 --noali -E 1e-5 \
    --domtblout "$O/b1_rvdb_fam.domtbl" -o "$B/log/b1_rvdb_fam.out" \
    "$RVDB_HMM" "$Q" > "$B/log/b1_rvdb_fam.err" 2>&1
  stamp "hmmsearch_rvdb_fam" "b1_500q" "$s"
  log "hmmsearch rvdb-fam done: $(grep -vc '^#' "$O/b1_rvdb_fam.domtbl" || true) domtbl rows"

  # --- self-hit / leakage probe: is the query itself (or a 99%-identical
  #     protein) inside the virus DB?  Quantifies the leakage caveat.
  awk -F'\t' '$3>=99 && $4>=0.9*$7 {n++} END{print (n+0)"\t"NR}' \
    "$O/b1_diamond_verysensitive.tsv" > "$O/b1_selfhit.txt" 2>/dev/null
  log "self-like best hits (>=99% id, >=90% qlen): $(cat "$O/b1_selfhit.txt")"
}

# ------------------------------------------------------------------ B2 panel
build_b2() {
  local OUT="$B/in/b2_panel.faa"
  [ -s "$OUT" ] && { grep -c '^>' "$OUT"; return; }
  log "building B2 panel (30 human/animal + 20 yeast) from swiss-prot taxon files"
  python3 -I - "$SPROT_DIR" "$OUT" "$B/in/b2_manifest.tsv" <<'PY'
import sys, os
spdir, out, manifest = sys.argv[1], sys.argv[2], sys.argv[3]

def read_fa(path, want=None, stride=1, limit=None, label=""):
    picked, name, buf, seen = [], None, [], 0
    def keep(h):
        return want is None or want(h)
    with open(path, errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name and keep(name):
                    if seen % stride == 0:
                        picked.append((name, "".join(buf), label))
                    seen += 1
                    if limit and len(picked) >= limit:
                        buf = []
                        break
                name, buf = line, []
            else:
                buf.append(line)
        else:
            if name and keep(name) and (not limit or len(picked) < limit):
                if seen % stride == 0:
                    picked.append((name, "".join(buf), label))
    return picked

panel = []
panel += read_fa(os.path.join(spdir, "Human.fa"), stride=7, limit=15, label="human")
panel += read_fa(os.path.join(spdir, "Mammals.fa"), stride=37, limit=8, label="mammal")
panel += read_fa(os.path.join(spdir, "Animal.fa"), stride=53, limit=7, label="animal")
panel += read_fa(os.path.join(spdir, "Fungi.fa"),
                 want=lambda h: "OS=Saccharomyces cerevisiae" in h,
                 stride=3, limit=20, label="yeast")
with open(out, "w") as w, open(manifest, "w") as m:
    m.write("panel\thit_id\taccession\tdescription\n")
    for h, seq, label in panel:
        acc = h.split("|")[1] if "|" in h else h[1:].split()[0]
        w.write(h)
        for i in range(0, len(seq), 70):
            w.write(seq[i:i + 70])
        desc = h[1:].strip().replace("\t", " ")
        m.write("%s\t%s\t%s\t%s\n" % (label, h[1:].split()[0], acc, desc))
print("panel", len(panel), file=sys.stderr)
PY
  grep -c '^>' "$OUT"
}

run_b2() {
  local Q="$B/in/b2_panel.faa"
  local O="$B/out"
  build_b2 >/dev/null
  local s
  # virus-only refset path (RVDB EX) - the module's reference-set analogue
  s=$(now)
  nice -n 10 "$DIA" blastp --sensitive --evalue 1e-5 --max-target-seqs 5 \
    --threads "$THREADS" --quiet \
    --outfmt 6 qseqid sseqid pident length evalue bitscore qlen slen stitle \
    -d "$RVDB_DMND" -q "$Q" -o "$O/b2_vs_rvdb.tsv" > "$B/log/b2_rvdb.log" 2>&1
  stamp "diamond_vs_rvdb" "b2_50q" "$s"
  log "B2 vs RVDB: $(wc -l < "$O/b2_vs_rvdb.tsv") rows"

  local REF="$HOME/orfann/A-refset/refprot.dmnd"
  if [ -s "$REF" ]; then
    s=$(now)
    nice -n 10 "$DIA" blastp --sensitive --evalue 1e-5 --max-target-seqs 5 \
      --threads "$THREADS" --quiet \
      --outfmt 6 qseqid sseqid pident length evalue bitscore qlen slen stitle \
      -d "$REF" -q "$Q" -o "$O/b2_vs_refprot.tsv" > "$B/log/b2_refprot.log" 2>&1
    stamp "diamond_vs_refprot" "b2_50q" "$s"
  else
    echo -e "diamond_vs_refprot\tb2_50q\tNA" >> "$O/timing.tsv"
  fi

  # positive control: the panel must be findable in uniprot_sprot (proves the
  # sequences are intact; a null result against RVDB is then meaningful)
  s=$(now)
  nice -n 10 "$DIA" blastp --fast --evalue 1e-5 --max-target-seqs 1 \
    --threads "$THREADS" --quiet \
    --outfmt 6 qseqid sseqid pident length evalue bitscore qlen slen stitle \
    -d "$SPROT_DMND" -q "$Q" -o "$O/b2_vs_sprot.tsv" > "$B/log/b2_sprot.log" 2>&1
  stamp "diamond_vs_sprot" "b2_50q" "$s"
  log "B2 vs swissprot (positive control): $(wc -l < "$O/b2_vs_sprot.tsv") rows"
}

case "${1:-all}" in
  b1) run_b1 ;;
  b2) run_b2 ;;
  all) run_b1; run_b2 ;;
  *) echo "usage: $0 [b1|b2|all]" >&2; exit 2 ;;
esac
log "done"

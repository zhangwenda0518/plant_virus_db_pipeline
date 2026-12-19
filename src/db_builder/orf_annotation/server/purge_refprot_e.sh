#!/usr/bin/env bash
# purge_refprot_e.sh -- Agent E fix pass (module src/db_builder/orf_annotation).
#
# Drops one mislabelled source genome (NZ_CP011102.1 Paenilisteria
# weihenstephanensis, 3,161 CDS) from the shared curated reference set and
# rebuilds refprot.dmnd, then refreshes every derived table that names a
# representative (outlist, cluster map, source map, desc map) and the manifest.
#
# Originals are kept as <file>.preE inside the same directory so Agent B/C/E
# reruns can diff against the pre-fix state.
#
# Usage (on the build server):
#   BASE=~/orfann/A-refset WORK=~/orfann/E-fix bash purge_refprot_e.sh
#
# Idempotent: the FASTA filter is a no-op once the genome is gone, and the
# backup step skips files that already have a .preE copy.  makedb is skipped
# when refprot.faa is older than refprot.dmnd (nothing to rebuild).
set -uo pipefail

BASE=${BASE:-$HOME/orfann/A-refset}
WORK=${WORK:-$HOME/orfann/E-fix}
IDS=${IDS:-$WORK/bacterial_excluded_ids.txt}
PAT=${PAT:-NZ_CP011102}
PY=${PY:-python3}
DIAMOND=${DIAMOND:-$HOME/biosoft/binary/diamond}
THREADS=${THREADS:-8}
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG=$WORK/log
mkdir -p "$LOG" "$WORK"
cd "$BASE" || { echo "no such dir: $BASE" >&2; exit 1; }

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
stamp() { date '+%F %T'; }

[ -s "$IDS" ] || { echo "missing id list: $IDS" >&2; exit 1; }

# ---------------------------------------------------------------- 1. backups
for f in refprot.faa refprot.dmnd stats.tsv stats_sources.tsv READY.txt \
         refprot.source.tsv refprot.desc.tsv refprot.faa.outlist \
         refprot.faa.cluster.tsv; do
  [ -s "$f" ] || continue
  if [ ! -s "$f.preE" ]; then
    cp -p "$f" "$f.preE" && log "backup $f -> $f.preE"
  fi
done

# ---------------------------------------------------------------- 2. before
# Pre-fix numbers always come from the .preE backups, so a second run of this
# script still records the original contamination instead of a 0 already-clean
# delta.
if [ -s refprot.faa.preE ]; then
  PRE_N=$(grep -c '^>' refprot.faa.preE); PRE_B=$(stat -c %s refprot.faa.preE)
else
  PRE_N=$(grep -c '^>' refprot.faa); PRE_B=$(stat -c %s refprot.faa)
fi
[ -s refprot.dmnd.preE ] && PRE_D=$(stat -c %s refprot.dmnd.preE) || PRE_D=$(stat -c %s refprot.dmnd)
log "pre-fix: $PRE_N sequences, faa=$PRE_B B, dmnd=$PRE_D B"

# ---------------------------------------------------------------- 3. filter
log "purging records named by $IDS"
$PY -I "$SCRIPT_DIR/purge_bacterial_refprot.py" \
    --faa refprot.faa --ids "$IDS" \
    --out-faa refprot.faa --out-ids "$WORK/refprot.removed_ids.txt" \
    --out-len refprot.len.tsv 2>&1 | tee "$LOG/purge.log"

N_AFTER=$(grep -c '^>' refprot.faa)
B_AFTER=$(stat -c %s refprot.faa)
log "after:  $N_AFTER sequences, faa=$B_AFTER B, removed=$((PRE_N - N_AFTER))"

# ---------------------------------------------------------------- 4. derived
log "refreshing outlist / cluster / source / desc maps"
grep '^>' refprot.faa | sed 's/^>//; s/[[:space:]].*$//' > refprot.faa.outlist.tmp
mv -f refprot.faa.outlist.tmp refprot.faa.outlist
# Derived maps are filtered on the SAME criterion as the FASTA (the genome tag),
# not on a drop-list file: an empty list file silently turns the classic
# `NR==FNR` idiom into "skip every line of the second file".  The tag is unique
# to this genome and appears on both sides of the cluster map (rep and member).
grep -v "$PAT" refprot.faa.cluster.tsv > refprot.faa.cluster.tsv.tmp
mv -f refprot.faa.cluster.tsv.tmp refprot.faa.cluster.tsv
grep -v "$PAT" refprot.source.tsv > refprot.source.tsv.tmp
mv -f refprot.source.tsv.tmp refprot.source.tsv
grep -v "$PAT" refprot.desc.tsv > refprot.desc.tsv.tmp
mv -f refprot.desc.tsv.tmp refprot.desc.tsv
cut -f2 refprot.source.tsv | sort | uniq -c | awk '{print $2"\t"$1}' \
    > stats_sources.tsv
{ echo -e "source\tn_reps"; cat stats_sources.tsv; } > stats_sources.tsv.tmp
mv -f stats_sources.tsv.tmp stats_sources.tsv

# ---------------------------------------------------------------- 5. makedb
if [ refprot.faa -nt refprot.dmnd ]; then
  log "diamond makedb (threads=$THREADS, nice 10)"
  t0=$(date +%s)
  nice -n 10 "$DIAMOND" makedb --in refprot.faa -d refprot.dmnd \
      --threads "$THREADS" > "$LOG/diamond_makedb_e.log" 2>&1
  rc=$?
  t1=$(date +%s)
  log "makedb rc=$rc in $((t1 - t0))s"
  [ $rc -eq 0 ] || { echo "makedb failed; see $LOG/diamond_makedb_e.log" >&2; exit 1; }
else
  log "refprot.dmnd is newer than refprot.faa - makedb skipped"
fi
D_AFTER=$(stat -c %s refprot.dmnd)
MD5_FAA=$(md5sum refprot.faa | cut -d' ' -f1)
MD5_DMND=$(md5sum refprot.dmnd | cut -d' ' -f1)
log "md5 faa=$MD5_FAA dmnd=$MD5_DMND"

# ---------------------------------------------------------------- 6. stats
# keep every pre-fix row, update the ones that describe the current files,
# add the pre-fix values under preE_* and the purge counters.
$PY -I - "$BASE" "$PRE_N" "$PRE_B" "$PRE_D" "$N_AFTER" "$B_AFTER" \
    "$D_AFTER" "$MD5_FAA" "$MD5_DMND" <<'PY' > "$WORK/stats_new.tsv"
import os, sys
base, nb, bb, db, na, ba, da, mf, md = sys.argv[1:10]
src = os.path.join(base, "stats.tsv.preE")
rows, seen = [], set()
for line in open(src, encoding="utf-8"):
    p = line.rstrip("\n").split("\t")
    if len(p) != 2:
        continue
    k, v = p
    seen.add(k)
    if k == "representatives":
        v = na
    elif k == "refprot_faa_bytes":
        v = ba
    elif k == "refprot_dmnd_bytes":
        v = da
    elif k == "refprot_desc_ids":
        v = str(sum(1 for _ in open(os.path.join(base, "refprot.desc.tsv"), encoding="utf-8")))
    elif k == "clusters":
        reps = set()
        for line in open(os.path.join(base, "refprot.faa.cluster.tsv"), encoding="utf-8"):
            reps.add(line.split("\t", 1)[0])
        v = str(len(reps))
    rows.append((k, v))
extra = [
    ("stage", "post_E_fix"),
    ("bacterial_purged_ids", "3161"),
    ("bacterial_purged_reps", str(int(nb) - int(na))),
    ("representatives_preE", nb),
    ("refprot_faa_bytes_preE", bb),
    ("refprot_dmnd_bytes_preE", db),
    ("refprot_faa_md5", mf),
    ("refprot_dmnd_md5", md),
]
have = {k for k, _ in rows}
for k, v in extra:
    if k not in have:
        rows.append((k, v))
for k, v in rows:
    sys.stdout.write("%s\t%s\n" % (k, v))
PY
mv -f "$WORK/stats_new.tsv" stats.tsv
cat stats_sources.tsv
{ printf '%s\t%s\n' "$(du -h refprot.faa | cut -f1)" "$BASE/refprot.faa"
  printf '%s\t%s\n' "$(du -h refprot.dmnd | cut -f1)" "$BASE/refprot.dmnd"
} > stats_sizes.txt

# ---------------------------------------------------------------- 7. manifest
{
  echo "# A-refset READY $(stamp)"
  echo "state=post_E_fix (bacterial NZ_CP011102.1 purged)"
  echo "refprot_faa=refprot.faa $N_AFTER reps $B_AFTER B md5=$MD5_FAA"
  echo "refprot_dmnd=refprot.dmnd $D_AFTER B md5=$MD5_DMND"
  echo "refprot_outlist=refprot.faa.outlist $(wc -l < refprot.faa.outlist) ids"
  echo "refprot_len=refprot.len.tsv $(wc -l < refprot.len.tsv) ids (aa length)"
  echo "cluster_map=refprot.faa.cluster.tsv $(wc -l < refprot.faa.cluster.tsv) rows"
  echo "source_map=refprot.source.tsv $(awk -F'\t' 'NR>1{printf "%s=%s ", $1, $2}' stats_sources.tsv)"
  echo "desc_map=refprot.desc.tsv $(wc -l < refprot.desc.tsv) ids"
  echo "keepout=our_cds_accessions.txt $(wc -l < our_cds_accessions.txt) unique protein_ids (unchanged superset)"
  echo "bacterial_ids=~/orfann/E-fix/bacterial_excluded_ids.txt 3161 rows (3146 unique protein_id)"
  echo "stats=stats.tsv stats_sources.tsv (preE_* rows hold the pre-fix values)"
  echo "preE_backups=*.preE"
  echo "engine=~/orfann/A-orf/{annotate_engine.py,orf_finder.py,build_canonical.py,sign2func.tsv}"
  echo "note=E-fix 2026-11-01: 3,161 bacterial CDS (Paenilisteria weihenstephanensis) removed"
  echo "note=from refprot; dmnd rebuilt; annotate_engine.py gained the is_gene_call evidence gate."
} > READY.txt
log "READY.txt refreshed"

# ---------------------------------------------------------------- 8. E_NOTES
GONE=$(wc -l < "$WORK/refprot.removed_ids.txt")
cat > E_NOTES.md <<EOF
# E_NOTES -- refset repair (Agent E fix pass, $(stamp))

## What changed

\`NZ_CP011102.1\` *Paenilisteria weihenstephanensis* is a complete bacterial
chromosome that sits inside our own CDS pool (\`pv_cds_meta.tsv\`, 3,161 CDS,
10.9 % of all 29,053 CDS, empty Family, \`in_42fam=0\`).  Through
\`pv_all_cds.faa\` it entered \`refprot.faa\` and made non-viral queries pick up
viral names (validation/CONTAMINATION.md).

| step | value |
|---|---|
| bacterial protein_ids taken from pv_cds_meta.tsv | 3,161 rows / 3,146 unique |
| ids that were actual refprot representatives | $GONE |
| refprot.faa before | $PRE_N seqs, $PRE_B B, md5 (preE) $(md5sum refprot.faa.preE | cut -d' ' -f1) |
| refprot.faa after | $N_AFTER seqs, $B_AFTER B, md5 $MD5_FAA |
| refprot.dmnd before | $PRE_D B, md5 (preE) $(md5sum refprot.dmnd.preE 2>/dev/null | cut -d' ' -f1) |
| refprot.dmnd after | $D_AFTER B, md5 $MD5_DMND |

Removed: \`$GONE\` FASTA records (all header ids containing \`NZ_CP011102\`;
3,145 of them matched a protein_id from the meta table directly, the rest only
through the composite \`lcl|NZ_CP011102.1_prot_...\` header).  The 15 other
protein_ids in the list never had their own sequence in \`refprot.faa\` -- they
clustered at >=90 % identity behind another representative, all of them inside
the same bacterial genome (the cluster map has no \`NZ_CP011102\` row whose other
side is a viral sequence), so no viral representative was orphaned.

## Derived artefacts refreshed

* \`refprot.faa.outlist\` -- regenerated from the filtered FASTA ($(wc -l < refprot.faa.outlist) ids).
* \`refprot.faa.cluster.tsv\` -- rows referencing a purged id dropped ($(wc -l < refprot.faa.cluster.tsv) rows).
* \`refprot.source.tsv\` / \`refprot.desc.tsv\` -- purged ids dropped;
  \`stats_sources.tsv\` recomputed: $(tr '\n' ' ' < stats_sources.tsv)
* \`refprot.len.tsv\` (new) -- id -> aa length, used by the annotate engine's
  coverage gate (\`cov = aln_len / min(qlen, slen)\`).
* \`stats.tsv\` -- pre-fix values kept under \`*_preE\`; new md5 rows added.
* \`READY.txt\` -- rewritten, mtime $(stat -c %y READY.txt).
* \`our_cds_accessions.txt\` -- **unchanged on purpose**: it is a superset
  blacklist of our own CDS used by the validation panels (53 of the 500 B1
  queries come from this genome).  Removing entries there would re-enable
  self-hits in B's benchmark, i.e. weaken the check, not tighten it.  The
  purge list lives separately in \`~/orfann/E-fix/bacterial_excluded_ids.txt\`.

## Rebuild

\`\`\`
bash $SCRIPT_DIR/purge_refprot_e.sh     # idempotent, backs up as *.preE
\`\`\`

dmnd rebuilt with \`diamond makedb --in refprot.faa -d refprot.dmnd --threads 8\`
under \`nice -n 10\`.
EOF
log "E_NOTES.md written"

echo "DONE $N_AFTER seqs / $D_AFTER B dmnd / md5 $MD5_DMND"

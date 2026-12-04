#!/usr/bin/env bash
# verify_artifacts.sh - sanity checks on Agent A's shared reference set.
#
# Read-only. Prints facts (sizes, md5, row counts) and four checks:
#   1. does refprot.faa really contain our own CDS (so is the keep-out needed)?
#   2. how many 100%-identity subjects fall OUTSIDE the keep-out blacklist?
#   3. does refprot.dmnd hold exactly the sequences in refprot.faa?
#   4. is one of our CDS actually searchable inside refprot.dmnd?
#
# usage: bash verify_artifacts.sh   (tee it into A_ARTIFACTS_VERIFY.txt)

set -uo pipefail
SSH_OPTS="-o BatchMode=yes -o ConnectTimeout=20"
SRV="success"

echo "# Agent A artifact verification"
echo "# $(date -u '+%Y-%m-%dT%H:%M:%SZ')  host: $(ssh $SSH_OPTS $SRV hostname 2>/dev/null | tr -d '\r')"
echo

ssh $SSH_OPTS "$SRV" 'bash -s' <<'REMOTE'
set -uo pipefail
A="$HOME/orfann/A-refset"
DIA="$HOME/biosoft/binary/diamond"
cd "$A" 2>/dev/null || { echo "FATAL: $A missing"; exit 1; }

echo "## files"
for f in refprot.faa refprot.dmnd our_cds_accessions.txt our_cds_exact_in_ref.tsv \
         refprot.faa.cluster.tsv refprot.faa.outlist stats.tsv build_refset.sh; do
  if [ -s "$f" ]; then
    printf '%-32s %12s bytes  %s\n' "$f" "$(stat -c%s "$f")" "$(stat -c%y "$f" | cut -c1-19)"
  else
    printf '%-32s ABSENT\n' "$f"
  fi
done
echo

echo "## counts"
printf 'refprot.faa sequences        : %s\n' "$(grep -c '^>' refprot.faa)"
printf 'keep-out ids (unique)        : %s\n' "$(sort -u our_cds_accessions.txt | wc -l)"
printf 'our_cds_exact_in_ref rows    : %s\n' "$(( $(wc -l < our_cds_exact_in_ref.tsv) - 1 ))"
printf 'cluster.tsv rows             : %s\n' "$(wc -l < refprot.faa.cluster.tsv)"
echo

echo "## md5"
md5sum refprot.faa refprot.dmnd | sed 's/^/  /'
echo

echo "## stats.tsv"
sed 's/^/  /' stats.tsv
echo

echo "## check 1: does refprot.faa contain our own CDS?"
N=$(wc -l < our_cds_accessions.txt)
STEP=$(( N / 300 + 1 ))
awk -v s="$STEP" 'NR % s == 1' our_cds_accessions.txt > /tmp/ko_sample.txt
awk 'NR==FNR{want[$1]=1;next} /^>/{id=substr($1,2); if (id in want) found[id]=1}
     END{n=0; for (i in found) n++; print n}' /tmp/ko_sample.txt refprot.faa > /tmp/ko_found.txt
S=$(wc -l < /tmp/ko_sample.txt)
F=$(cat /tmp/ko_found.txt)
printf '  sampled keep-out ids         : %s\n' "$S"
printf '  present in refprot.faa       : %s  (%s%%)\n' "$F" \
  "$(awk -v a="$F" -v b="$S" 'BEGIN{printf "%.1f", 100*a/b}')"
echo

echo "## check 2: 100%-identity subjects OUTSIDE the blacklist"
awk -F'\t' 'NR>1{print $2}' our_cds_exact_in_ref.tsv | sort -u > /tmp/exact_subj.txt
printf '  exact-match rows                    : %s\n' "$(( $(wc -l < our_cds_exact_in_ref.tsv) - 1 ))"
printf '  distinct subject ids                : %s\n' "$(wc -l < /tmp/exact_subj.txt)"
printf '  subject ids not in the keep-out     : %s\n' \
  "$(comm -23 /tmp/exact_subj.txt <(sort -u our_cds_accessions.txt) | wc -l)"
awk -F'\t' 'NR==FNR{ko[$1]=1;next} FNR>1{tot++; if (!($2 in ko)) n++}
            END{printf "  exact-match ROWS outside blacklist  : %d of %d (%.1f%%)\n", n, tot, 100*n/tot}' \
  our_cds_accessions.txt our_cds_exact_in_ref.tsv
echo

echo "## check 3: does refprot.dmnd hold exactly the sequences in refprot.faa?"
FA=$(grep -c '^>' refprot.faa)
DB=$("$DIA" dbinfo -d refprot.dmnd 2>/dev/null | awk '/Sequences/{print $2}')
printf '  refprot.faa sequences               : %s\n' "$FA"
printf '  refprot.dmnd sequences              : %s\n' "${DB:-NA}"
if [ "$FA" = "${DB:-x}" ]; then echo "  -> consistent"; else echo "  -> MISMATCH"; fi
echo

echo "## check 4: is one of our CDS actually searchable inside refprot.dmnd?"
P=$(head -1 our_cds_accessions.txt)
awk -v id="$P" '/^>/{p=(substr($1,2)==id); next} p{print}' refprot.faa | tr -d '\n' | cut -c1-300 > /tmp/probe.seq
if [ -s /tmp/probe.seq ]; then
  printf '>probe\n' > /tmp/probe.faa
  fold -w 60 /tmp/probe.seq >> /tmp/probe.faa
  "$DIA" blastp --quiet --threads 2 --masking 0 -d refprot.dmnd -q /tmp/probe.faa \
    --outfmt 6 qseqid sseqid pident length evalue 2>/dev/null | head -2 | sed 's/^/  /'
  echo "  (probe = ${P}; identity 100 confirms a self-hit is reachable)"
else
  echo "  probe sequence ${P} not found as a subject in refprot.faa (it was clustered"
  echo "  behind another representative) - which is exactly the blacklist gap in check 2"
fi
echo
REMOTE

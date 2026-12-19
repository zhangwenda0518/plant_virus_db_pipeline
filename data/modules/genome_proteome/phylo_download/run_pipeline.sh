#!/bin/bash
# End-to-end plant-virus phylogeny pipeline (both routes: full-length and marker).
#
#   ./run_pipeline.sh download     # GenBank flat files, resumable
#   ./run_pipeline.sh prepare      # CDS + markers + segment inference + plan
#   ./run_pipeline.sh trees        # MAFFT + trimAl + IQ-TREE per job in plan.tsv
#   ./run_pipeline.sh all
#
# Every step is idempotent: re-running skips finished work.  `trees` is the only
# expensive step and it is parallel across jobs, not within a job.
set -euo pipefail
cd "$(dirname "$0")"

THREADS_PER_JOB="${THREADS_PER_JOB:-8}"
JOBS="${JOBS:-8}"
MAFFT_THREADS="${MAFFT_THREADS:-$THREADS_PER_JOB}"

step_download() {
    echo "=== download ==="
    python3 fetch_genbank.py --workers 3 --sleep 0.35 --out gb
}

step_prepare() {
    echo "=== build segment map ==="
    python3 build_segmap.py --processed ../processed_accessions_b.tsv --out segmap.tsv

    echo "=== extract CDS ==="
    python3 extract_cds.py --gb gb --out cds --segmap segmap.tsv

    echo "=== classify markers ==="
    python3 select_markers.py --cds cds --out markers

    echo "=== infer segments from CDS content ==="
    python3 infer_segment.py --cds cds --gb gb --out seg_inferred.tsv

    echo "=== family stats + plan ==="
    python3 family_stats.py --vmr ../vmr.tsv --segmap segmap.tsv \
        --processed ../processed_accessions_b.tsv \
        --seginferred seg_inferred.tsv --out stats.tsv
    python3 plan_trees.py --stats stats.tsv --out plan.tsv
}

# Build one alignment: $1=input fasta, $2=output prefix, $3=aa|nt
align_one() {
    local inp="$1" prefix="$2" kind="$3"
    if [ ! -s "$inp" ]; then
        echo "  skip (empty): $inp"; return 0
    fi
    local n
    n=$(grep -c '^>' "$inp" || true)
    if [ "$n" -lt 4 ]; then
        echo "  skip (n=$n): $inp"; return 0
    fi

    if [ ! -s "${prefix}.aln" ]; then
        # L-INS-i is accurate but quadratic in N; above ~400 sequences switch to
        # FFT-NS-2, which is what makes the big families tractable.
        if [ "$n" -gt 400 ]; then
            mafft --auto --retree 2 --maxiterate 0 --thread "$MAFFT_THREADS" \
                  "$inp" > "${prefix}.aln" 2> "${prefix}.mafft.log"
        else
            mafft --auto --thread "$MAFFT_THREADS" \
                  "$inp" > "${prefix}.aln" 2> "${prefix}.mafft.log"
        fi
    fi

    if [ ! -s "${prefix}.trim.fa" ]; then
        if [ "$kind" = "aa" ]; then
            trimal -in "${prefix}.aln" -out "${prefix}.trim.fa" -automated1 2>/dev/null \
              || cp "${prefix}.aln" "${prefix}.trim.fa"
        else
            trimal -in "${prefix}.aln" -out "${prefix}.trim.fa" -automated1 2>/dev/null \
              || cp "${prefix}.aln" "${prefix}.trim.fa"
        fi
    fi

    if [ ! -s "${prefix}.treefile" ]; then
        local model="MFP"
        [ "$kind" = "aa" ] && model="MFP"
        iqtree2 -s "${prefix}.trim.fa" -m "$model" -B 1000 -T "$THREADS_PER_JOB" \
                --prefix "${prefix}" -redo > "${prefix}.iqtree.log" 2>&1 \
          || iqtree -s "${prefix}.trim.fa" -m "$model" -B 1000 -T "$THREADS_PER_JOB" \
                --prefix "${prefix}" -redo > "${prefix}.iqtree.log" 2>&1
    fi
    echo "  done: ${prefix}.treefile ($n seqs)"
}

step_trees() {
    echo "=== trees ==="
    mkdir -p trees
    # plan.tsv is the single source of truth for what to build.
    # mode=full   -> whole genome/segment, nucleotide
    # mode=marker -> each requested marker, amino acid
    # mode=both   -> both of the above
    tail -n +2 plan.tsv | while IFS=$'\t' read -r fam mode marker segment n status note; do
        [ "$status" = "too_few" ] || [ "$status" = "no_sequence" ] && continue
        [ "$mode" = "skip" ] && continue

        local safe_fam="${fam}"
        local seg_tag=""
        [ -n "$segment" ] && seg_tag=".${segment//[^A-Za-z0-9_-]/_}"

        if [ "$mode" = "full" ] || [ "$mode" = "both" ]; then
            local full_in="cds/${fam}.genome.fna"
            if [ -n "$segment" ]; then
                full_in="trees/${safe_fam}${seg_tag}.full.fa"
                python3 filter_seg.py --markers "cds/${fam}.genome.fna" \
                    --seginferred seg_inferred.tsv --segment "$segment" \
                    --out "$full_in"
            fi
            align_one "$full_in" "trees/${safe_fam}${seg_tag}.full" nt
        fi

        if [ "$mode" = "marker" ] || [ "$mode" = "both" ]; then
            IFS=',' read -ra MK <<< "$marker"
            for m in "${MK[@]}"; do
                [ -z "$m" ] && continue
                local mk="markers/${fam}/${m}.faa"
                if [ -n "$segment" ]; then
                    # keep only accessions inferred to this segment
                    mk="trees/${safe_fam}${seg_tag}.${m}.fa"
                    python3 filter_seg.py --markers "markers/${fam}/${m}.faa" \
                        --seginferred seg_inferred.tsv --segment "$segment" \
                        --out "$mk"
                fi
                align_one "$mk" "trees/${safe_fam}${seg_tag}.${m}" aa
            done
        fi
    done
}

case "${1:-all}" in
    download) step_download ;;
    prepare)  step_prepare ;;
    trees)    step_trees ;;
    all)      step_download; step_prepare; step_trees ;;
    *) echo "usage: $0 {download|prepare|trees|all}"; exit 1 ;;
esac

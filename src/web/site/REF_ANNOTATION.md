# Ref-virus annotation layer / functional variant annotation

## What is built

`tools/build_ref_annotation.py` turns each Evolution Ref-virus record into one
annotation database with one contig per representative segment:

```text
<db_id>/sequences.fa
<db_id>/genes.gff3      # gene / mRNA / CDS, phase=0, product, protein_id
<db_id>/genes.gff       # same content, SnpEff 5.x filename
<db_id>/meta.json
```

Current build (2026-12-04):

- **4,819 databases**
- **7,155 contigs**
- **20,116 CDS**
- 297 species skipped: no usable CDS (viroids, satellites, partial records)

Location on 246:

```text
~/pvdb/ref_annotation/
```

The production web server (39) is at 100% disk, so the 95 MB annotation layer
and SnpEff DBs stay on 246; the web app uses the existing WALRUS CDS JSON
(`docs/tools/walrus/refs/`) for interactive codon annotation.

## SnpEff

`tools/build_snpeff_dbs.py` builds one SnpEff DB per annotation package.

Current build:

```text
~/pvdb/snpeff/data/<db_id>/snpEffectPredictor.bin
~/pvdb/snpeff/snpEff.config
~/pvdb/snpeff/logs/
```

- 4,819 DBs built (all packages with usable CDS)
- SnpEff 5.4c
- Build flags: `-gff3 -noCheckCds -noCheckProtein`

Regenerate:

```bash
python tools/build_ref_annotation.py --out ~/pvdb/ref_annotation
python tools/build_snpeff_dbs.py --annotation-dir ~/pvdb/ref_annotation \
  --snpeff-jar ~/biosoft/snpEff/snpEff.jar --work-dir ~/pvdb/snpeff --jobs 48
```

## Web: click a variation site

The Evolution job now sends `ref=<Ref-virus representative>` to the backend.
`compute_variation()` writes `ref_acc` and `ref_pos` (alignment column →
reference position) into `<job>.variation.json`; if the reference is not among
the selected accessions, MAFFT `--add` projects it onto the alignment.

Clicking a Variation heatmap/rate site shows:

- reference position
- overlapping CDS product / protein_id
- codon change (e.g. `TTC→TTA`)
- amino-acid change (e.g. `F→L`)
- consequence: synonymous / missense / stop_gained / stop_lost / start_lost

Old jobs without `ref_pos` show a "re-run from Step 02" message.

## VCF annotation

`tools/variant_annotate.py` supports three backends:

```bash
# builtin (no external tools)
python tools/variant_annotate.py --vcf test.vcf --acc NC_001497.2 \
  --annotation-dir ~/pvdb/ref_annotation --method builtin -o test.tsv

# SnpEff
python tools/variant_annotate.py --vcf test.vcf \
  --db-id pvdb_caulimovirus-tessellobrassicae \
  --annotation-dir ~/pvdb/ref_annotation \
  --method snpeff --snpEff-jar ~/biosoft/snpEff/snpEff.jar \
  --snpEff-config ~/pvdb/snpeff/snpEff.config -o test.snpeff.vcf

# bcftools csq (requires bcftools >= 1.10; 1.22 tested)
python tools/variant_annotate.py --vcf test.vcf --acc NC_001497.2 \
  --annotation-dir ~/pvdb/ref_annotation --method bcftools \
  --bcftools /path/to/bcftools -o test.csq.vcf
```

Validated on CaMV `NC_001497.2`:

- SnpEff: `100 C>T → synonymous p.Phe33Phe`; `500 A>G → missense p.Ile46Val`
- bcftools csq: `33F`, `46I>46V`
- builtin: same codon/AA calls

## HTTP endpoint

The production `vgv-jobs` service exposes:

```http
POST /tools/evolution/api/annotate_vcf
Content-Type: application/json

{"db_id":"pvdb_caulimovirus-tessellobrassicae","vcf":"##fileformat=VCFv4.2\n..."}
```

- Input limit 2 MB; VCF must contain `#CHROM`.
- Runs SnpEff 5.4c with the prebuilt DB and caches by SHA-256(db_id + VCF) in
  `vgv_jobs_work/annotation_cache/`.
- Returns the annotated VCF with `X-PVDB-Cache: hit|miss`.
- Validated on 39: CaMV `100 C>T → p.Phe33Phe`, `500 A>G → p.Ile46Val`.

## Caveats

- GFF3 phase is set to 0 because reference CDS calls are treated as complete
  codon-boundary CDS. Partial CDS may still produce start/stop warnings.
- Circular CDS crossing the origin is skipped in the GFF3 layer; the web
  annotator reports it as `circular CDS (not translated)`.
- Multi-segment viruses use one DB with multiple contigs.
- Production 39 has a deployed copy at `/opt/plant_virus_db/pvdb_annotation/`
  (annotation layer + SnpEff DB + Java 21 + jar); 246 keeps the build workspace.

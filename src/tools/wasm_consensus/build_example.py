#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Build the built-in demo dataset for /tools/wasm-consensus/.

The example is derived from a complete bipartite begomovirus already in the
plant reference panel (Tomato mosaic leaf curl virus, DNA-A + DNA-B) so the
page can load a real reference shard, a simulated FASTQ and simulated contigs
without shipping upstream's human-virus example.bam.

Outputs (app/public/example/):
    index.json          metadata consumed by the web UI
    reads.fastq.gz      single-end 150 bp reads, ~80x per segment, SNPs + 0.2% errors
    contigs.fasta       two overlapping contigs per segment carrying the same SNPs

Usage:
    python build_example.py
"""

from __future__ import annotations

import datetime as dt
import gzip
import io
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
PUBLIC = HERE / "app" / "public"
REFPANEL = PUBLIC / "refpanel"
OUT = PUBLIC / "example"

SPECIES_NAME = "Tomato mosaic leaf curl virus"
READ_LENGTH = 150
READ_COVERAGE = 80
ERROR_RATE = 0.002
READ_SEED = 20261216
CONTIG_SEED = 20261217

TRANSITION = {"A": "G", "G": "A", "C": "T", "T": "C"}
COMPLEMENT = str.maketrans("ACGTRYKMSWBDHVNacgtrykmswbdhvn", "TGCAYRMKSWVHDBNtgcayrmkswvhdbn")


def reverse_complement(seq: str) -> str:
    return seq.translate(COMPLEMENT)[::-1]


def pick_variants(refs: list[dict]) -> list[dict]:
    """Pick two deterministic transition SNPs per segment (1-based positions)."""
    variants: list[dict] = []
    for ref in refs:
        seq = ref["seq"].upper()
        length = len(seq)
        for frac, tag in ((0.25, "v1"), (0.72, "v2")):
            pos = int(length * frac)  # 1-based
            ref_base = seq[pos - 1]
            alt_base = TRANSITION.get(ref_base, "A")
            variants.append({
                "acc": ref["acc"],
                "seg": ref.get("seg") or "NA",
                "tag": tag,
                "pos": pos,
                "ref": ref_base,
                "alt": alt_base,
            })
    return variants


def apply_variants(seq: str, variants: list[dict]) -> str:
    chars = list(seq.upper())
    for variant in variants:
        chars[variant["pos"] - 1] = variant["alt"]
    return "".join(chars)


def wrap(seq: str, width: int = 70) -> str:
    return "\n".join(seq[i:i + width] for i in range(0, len(seq), width))


def simulate_reads(refs: list[dict], variants: list[dict]) -> tuple[bytes, int]:
    rng = random.Random(READ_SEED)
    lines: list[str] = []
    read_index = 0
    total_reads = 0
    for ref in refs:
        seg = ref.get("seg") or "NA"
        sample = apply_variants(ref["seq"], [v for v in variants if v["acc"] == ref["acc"]])
        length = len(sample)
        n_reads = max(1, round(READ_COVERAGE * length / READ_LENGTH))
        quality_alphabet = "DFGHI"  # Phred 35-40
        for _ in range(n_reads):
            start = rng.randint(0, length - READ_LENGTH)
            read_seq = list(sample[start:start + READ_LENGTH])
            for i, base in enumerate(read_seq):
                if rng.random() < ERROR_RATE:
                    read_seq[i] = rng.choice([b for b in "ACGT" if b != base])
            read_seq_str = "".join(read_seq)
            qual = "".join(rng.choice(quality_alphabet) for _ in range(READ_LENGTH))
            strand = "+"
            if rng.random() < 0.5:
                read_seq_str = reverse_complement(read_seq_str)
                qual = qual[::-1]
                strand = "-"
            read_index += 1
            lines.append(f"@ex_{seg}_{read_index:05d} {seg}:{start + 1}:{strand}")
            lines.append(read_seq_str)
            lines.append("+")
            lines.append(qual)
        total_reads += n_reads
    raw = ("\n".join(lines) + "\n").encode("ascii")
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as gz:
        gz.write(raw)
    return buf.getvalue(), total_reads


def build_contigs(refs: list[dict], variants: list[dict]) -> tuple[str, int]:
    blocks: list[str] = []
    n_contigs = 0
    for ref in sorted(refs, key=lambda r: (r.get("seg") or "NA", r["acc"])):
        seg = ref.get("seg") or "NA"
        sample = apply_variants(ref["seq"], [v for v in variants if v["acc"] == ref["acc"]])
        length = len(sample)
        first_end = round(length * 0.60)
        second_start = round(length * 0.50)
        pieces = [sample[:first_end], sample[second_start:]]
        for i, piece in enumerate(pieces, 1):
            n_contigs += 1
            blocks.append(f">contig_{seg}_{i} segment={seg} length={len(piece)}")
            blocks.append(wrap(piece))
    return "\n".join(blocks) + "\n", n_contigs


def main() -> None:
    index = json.loads((REFPANEL / "index.json").read_text(encoding="utf-8"))
    entry = next((s for s in index["species"] if s["name"] == SPECIES_NAME), None)
    if not entry:
        raise SystemExit(f"species not found in refpanel index: {SPECIES_NAME}")
    shard = json.loads((REFPANEL / "s" / f"{entry['id']}.json").read_text(encoding="utf-8"))
    refs = sorted(shard["refs"], key=lambda r: (r.get("seg") or "NA", r["acc"]))
    for ref in refs:
        seq = ref["seq"].upper()
        if "N" in seq:
            raise SystemExit(f"reference {ref['acc']} contains N; choose a clean reference")
        if len(seq) < READ_LENGTH * 2:
            raise SystemExit(f"reference {ref['acc']} too short for example reads")

    variants = pick_variants(refs)
    reads_gz, n_reads = simulate_reads(refs, variants)
    contigs_fasta, n_contigs = build_contigs(refs, variants)

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "reads.fastq.gz").write_bytes(reads_gz)
    (OUT / "contigs.fasta").write_text(contigs_fasta, encoding="utf-8")

    metadata = {
        "schema": "pvdb-wasm-consensus-example-v1",
        "generated": dt.date.today().isoformat(),
        "species_id": shard["id"],
        "species_name": shard["name"],
        "family": shard.get("family", ""),
        "references": [
            {
                "acc": ref["acc"],
                "seg": ref.get("seg") or "NA",
                "len": ref["len"],
                "topology": ref.get("topology", ""),
            }
            for ref in refs
        ],
        "refs": [ref["acc"] for ref in refs],
        "variants": variants,
        "examples": {
            "reads": {
                "input_mode": "reads",
                "files": [{
                    "path": "example/reads.fastq.gz",
                    "name": "example_reads.fastq.gz",
                    "type": "application/gzip",
                }],
                "params": {
                    "minDepth": 10,
                    "minBaseQuality": 20,
                    "minFreq": 0.5,
                    "ambigSymbol": "N",
                    "trimInput": False,
                    "keepMultimapped": "none",
                },
                "stats": {
                    "reads": n_reads,
                    "read_length": READ_LENGTH,
                    "coverage": READ_COVERAGE,
                    "error_rate": ERROR_RATE,
                },
            },
            "contigs": {
                "input_mode": "contigs",
                "files": [{
                    "path": "example/contigs.fasta",
                    "name": "example_contigs.fasta",
                    "type": "text/plain",
                }],
                "params": {
                    "alignPreset": "asm5",
                    "contigMinSupport": 1,
                    "minFreq": 0.5,
                    "ambigSymbol": "N",
                    "useIupac": False,
                    "keepMultimapped": "none",
                },
                "stats": {"contigs": n_contigs},
            },
        },
    }
    (OUT / "index.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"wrote {OUT}/index.json, reads.fastq.gz ({len(reads_gz):,} bytes, {n_reads} reads), "
        f"contigs.fasta ({n_contigs} contigs, {len(contigs_fasta):,} bytes)"
    )
    print("species: %s (%s) refs: %s" % (shard["name"], shard["id"], ", ".join(metadata["refs"])))
    for variant in variants:
        print("  variant %s %s:%d %s->%s" % (
            variant["acc"], variant["seg"], variant["pos"], variant["ref"], variant["alt"]
        ))


if __name__ == "__main__":
    main()

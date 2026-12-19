#!/usr/bin/env python3
"""MUSES-style three-source RNA secondary-structure integrator.

Integrates two independent structure predictors plus a consensus layer:

  Source 1 (thermodynamics): ViennaRNA RNAfold minimum-free-energy (MFE)
      dot-bracket structure.
  Source 2 (deep learning): BPfold base-pair probability map (probabilities
      thresholded at 0.5). Weights: HuggingFace ``multimolecule/bpfold``,
      AGPL-3.0.
  Source 3 (consensus): MUSES-style agreement tiering -- pairs predicted by
      both sources are ``consensus_high`` (confidence = BPfold probability),
      single-source pairs are ``rna_only`` / ``bpfold_only``. BPfold-only
      pairs with probability >= 0.75 are additionally counted as
      ``bpfold_strong``.

All output is COMPUTATIONAL PREDICTION, not experimentally validated
structure.

Usage (from the repository root):

    python src/tools/rna_structure/muses_ensemble.py \
        --data-dir src/tools/rna_structure/data \
        --out data/site/rna_muses.json

Inputs
------
data/rna_select.fasta       selected sequences; header ``name|region``
data/rnafold/<name>.fold.txt RNAfold output (header, sequence, dot-bracket+MFE)
data/bpfold_results.json    [{name, len, n_pairs, pairs:[[i,j,prob],...]}]

Pilot caveat
------------
RNAfold files are named from the header segment before ``|``; 5' entities
therefore reuse the 3' entity's fold file in this pilot. Those entities are
flagged with ``caution`` in the JSON.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

# --- consensus parameters -------------------------------------------------
BP_MIN_PROB = 0.5
BP_STRONG_PROB = 0.75
CAP_HIGH = 300
CAP_RNA_ONLY = 150
CAP_BPFOLD_ONLY = 150

OPEN_TO_CLOSE = {"(": ")", "[": "]", "{": "}", "<": ">"}
CLOSE_TO_OPEN = {v: k for k, v in OPEN_TO_CLOSE.items()}

MFE_RE = re.compile(r"\(\s*(-?\d+(?:\.\d+)?)\s*\)\s*$")
STRUCT_RE = re.compile(r"[().\[\]{}<>]+")

PROVENANCE = (
    "Three-source MUSES-style ensemble: (1) thermodynamic MFE structure from "
    "ViennaRNA RNAfold dot-bracket; (2) deep-learning base-pair probability "
    "map from BPfold (HuggingFace multimolecule/bpfold weights, AGPL-3.0); "
    "(3) consensus layer that intersects the two pair sets, weights shared "
    "pairs by BPfold probability, and tiers single-source pairs "
    "(rna_only / bpfold_only / bpfold_strong). All results are computational "
    "predictions, NOT experimentally validated structures."
)

CAUTION_5END = "rnafold file shared with 3end in pilot"


# --- input parsing --------------------------------------------------------
def read_fasta(path: Path) -> list[tuple[str, str]]:
    """Return [(header, sequence)] in file order; header excludes '>'."""
    entries: list[tuple[str, str]] = []
    name: str | None = None
    chunks: list[str] = []
    with io.open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(">"):
                if name is not None:
                    entries.append((name, "".join(chunks)))
                name = line[1:].strip()
                chunks = []
            else:
                chunks.append(line)
    if name is not None:
        entries.append((name, "".join(chunks)))
    return entries


def fold_path_for(header: str, data_dir: Path) -> Path:
    """RNAfold file path: header before '|', spaces -> underscores."""
    stem = header.split("|", 1)[0].strip().replace(" ", "_")
    return data_dir / "rnafold" / f"{stem}.fold.txt"


def parse_rnafold(path: Path) -> dict:
    """Parse a two/three-line RNAfold output file.

    Returns dict with ``fold_seq``, ``structure``, ``mfe``, ``pairs``
    (0-based, sorted (i, j) tuples with i < j).
    """
    lines = [line.rstrip("\r\n") for line in io.open(path, encoding="utf-8") if line.strip()]
    if len(lines) < 3:
        raise ValueError(f"{path}: expected header/sequence/structure, got {len(lines)} non-empty lines")

    name = lines[0].lstrip(">").strip()
    fold_seq = lines[1].strip().upper().replace("T", "U")
    struct_line = lines[2].strip()

    match = MFE_RE.search(struct_line)
    if match is None:
        raise ValueError(f"{path}: no MFE value in structure line: {struct_line!r}")
    mfe = float(match.group(1))

    struct_match = STRUCT_RE.match(struct_line)
    if struct_match is None:
        raise ValueError(f"{path}: no dot-bracket structure in line: {struct_line!r}")
    structure = struct_match.group(0)

    if len(structure) != len(fold_seq):
        raise ValueError(
            f"{path}: structure length {len(structure)} != sequence length {len(fold_seq)}"
        )

    return {
        "name": name,
        "fold_seq": fold_seq,
        "structure": structure,
        "mfe": mfe,
        "pairs": dotbracket_pairs(structure, source=str(path)),
    }


def dotbracket_pairs(structure: str, source: str = "<structure>") -> list[tuple[int, int]]:
    """Stack-based dot-bracket pairing, 0-based, supports () [] {} <>."""
    stacks: dict[str, list[int]] = {opener: [] for opener in OPEN_TO_CLOSE}
    pairs: list[tuple[int, int]] = []
    for index, char in enumerate(structure):
        if char in OPEN_TO_CLOSE:
            stacks[char].append(index)
        elif char in CLOSE_TO_OPEN:
            opener = CLOSE_TO_OPEN[char]
            if not stacks[opener]:
                raise ValueError(f"{source}: unbalanced {char!r} at position {index}")
            pairs.append((stacks[opener].pop(), index))
        elif char != ".":
            raise ValueError(f"{source}: unexpected character {char!r} at position {index}")
    leftovers = {opener: len(items) for opener, items in stacks.items() if items}
    if leftovers:
        raise ValueError(f"{source}: unclosed brackets {leftovers}")
    return sorted(pairs)


def load_bpfold(path: Path) -> dict[str, dict]:
    """Load BPfold records keyed by sequence name."""
    with io.open(path, encoding="utf-8") as handle:
        records = json.load(handle)
    if not isinstance(records, list):
        raise ValueError(f"{path}: expected a JSON list")
    return {record["name"]: record for record in records}


def bpfold_pairs(record: dict, entity_len: int) -> dict[tuple[int, int], float]:
    """Return {(i, j): prob} with i < j and prob >= BP_MIN_PROB."""
    result: dict[tuple[int, int], float] = {}
    for item in record.get("pairs", []):
        if len(item) < 3:
            raise ValueError(f"BPfold record {record.get('name')!r}: malformed pair {item!r}")
        i, j, prob = int(item[0]), int(item[1]), float(item[2])
        if not (0 <= i < entity_len and 0 <= j < entity_len):
            raise ValueError(
                f"BPfold record {record.get('name')!r}: pair ({i}, {j}) outside 0..{entity_len - 1}"
            )
        if i == j:
            raise ValueError(f"BPfold record {record.get('name')!r}: self-pair ({i}, {j})")
        if prob < BP_MIN_PROB:
            continue
        key = (i, j) if i < j else (j, i)
        # Keep the highest probability if a pair is reported twice.
        result[key] = max(result.get(key, 0.0), prob)
    return result


# --- consensus ------------------------------------------------------------
def build_entity(
    header: str,
    sequence: str,
    fold: dict,
    bpfold_record: dict,
) -> dict:
    """Build one entity record with tiered consensus pairs."""
    entity_len = len(sequence)
    fold_seq = fold["fold_seq"]
    rna_pairs = set(fold["pairs"])
    bp_map = bpfold_pairs(bpfold_record, entity_len)
    bp_pairs = set(bp_map)

    high_keys = sorted(rna_pairs & bp_pairs)
    rna_only_keys = sorted(rna_pairs - bp_pairs)
    bpfold_only_keys = sorted(bp_pairs - rna_pairs)

    high = [[i, j, round(min(1.0, bp_map[(i, j)]), 4)] for i, j in high_keys]
    rna_only = [[i, j] for i, j in rna_only_keys]
    bpfold_only = [[i, j, round(bp_map[(i, j)], 4)] for i, j in bpfold_only_keys]
    bpfold_strong = sum(1 for key in bpfold_only_keys if bp_map[key] >= BP_STRONG_PROB)

    denominator = min(len(rna_pairs), len(bp_pairs))
    agreement = len(high_keys) / denominator if denominator else 0.0

    region = header.split("|", 1)[1].strip() if "|" in header else ""

    entity = {
        "entity_id": header,
        "region": region,
        "length": entity_len,
        "rnafold": {
            "mfe": round(fold["mfe"], 2),
            "n_pairs": len(rna_pairs),
            # False for the 5' pilot entities that reuse the 3' fold file.
            "sequence_matches_entity": fold_seq == sequence.upper().replace("T", "U"),
        },
        "bpfold": {"n_pairs": len(bp_pairs)},
        "consensus": {
            "high": high[:CAP_HIGH],
            "rna_only": rna_only[:CAP_RNA_ONLY],
            "bpfold_only": bpfold_only[:CAP_BPFOLD_ONLY],
            "bpfold_strong": bpfold_strong,
        },
        "agreement_rate": round(agreement, 4),
    }
    if "5end" in region.lower():
        entity["caution"] = CAUTION_5END

    # Internal counts used for stats; stripped before writing.
    entity["_counts"] = {
        "high": len(high_keys),
        "rna_only": len(rna_only_keys),
        "bpfold_only": len(bpfold_only_keys),
        "bpfold_strong": bpfold_strong,
        "agreement": agreement,
    }
    return entity


def build_payload(
    fasta_entries: list[tuple[str, str]],
    data_dir: Path,
    bpfold_records: dict[str, dict],
) -> dict:
    entities: list[dict] = []
    for header, sequence in fasta_entries:
        fold_path = fold_path_for(header, data_dir)
        if not fold_path.is_file():
            raise FileNotFoundError(f"{header}: RNAfold file not found: {fold_path}")
        record = bpfold_records.get(header)
        if record is None:
            raise KeyError(f"{header}: no BPfold record with this exact name")

        fold = parse_rnafold(fold_path)
        if record.get("len") is not None and int(record["len"]) != len(sequence):
            raise ValueError(
                f"{header}: BPfold length {record['len']} != FASTA length {len(sequence)}"
            )
        entities.append(build_entity(header, sequence, fold, record))

    counts = [entity.pop("_counts") for entity in entities]
    stats = {
        "entities": len(entities),
        "pairs_high": sum(item["high"] for item in counts),
        "pairs_rna_only": sum(item["rna_only"] for item in counts),
        "pairs_bpfold_only": sum(item["bpfold_only"] for item in counts),
        "pairs_bpfold_strong": sum(item["bpfold_strong"] for item in counts),
        "agreement_rate": round(
            sum(item["agreement"] for item in counts) / len(counts), 4
        )
        if counts
        else 0.0,
    }

    return {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provenance": PROVENANCE,
        "stats": stats,
        "entities": entities,
    }


# --- output ---------------------------------------------------------------
def write_json_atomic(payload: dict, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(out_path.parent), prefix=f".{out_path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_name, out_path)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def print_summary(payload: dict) -> None:
    stats = payload["stats"]
    print(
        f"{'entity_id':44s} {'len':>5s} {'rna':>5s} {'bp':>5s} {'high':>5s} "
        f"{'r_only':>7s} {'bp_only':>8s} {'strong':>7s} {'agree':>7s}  caution"
    )
    print("-" * 118)
    for entity in payload["entities"]:
        consensus = entity["consensus"]
        caution = entity.get("caution", "")
        print(
            f"{entity['entity_id']:44s} {entity['length']:5d} "
            f"{entity['rnafold']['n_pairs']:5d} {entity['bpfold']['n_pairs']:5d} "
            f"{len(consensus['high']):5d} {len(consensus['rna_only']):7d} "
            f"{len(consensus['bpfold_only']):8d} {consensus['bpfold_strong']:7d} "
            f"{entity['agreement_rate']:7.4f}  {caution}"
        )
    print("-" * 118)
    print(
        f"entities={stats['entities']}  consensus_high={stats['pairs_high']}  "
        f"rna_only={stats['pairs_rna_only']}  bpfold_only={stats['pairs_bpfold_only']}  "
        f"bpfold_strong={stats['pairs_bpfold_strong']}  "
        f"mean_agreement={stats['agreement_rate']:.4f}"
    )
    print("NOTE: computational prediction, not experimental validation.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="MUSES-style RNAfold + BPfold consensus integrator"
    )
    parser.add_argument(
        "--data-dir",
        default="src/tools/rna_structure/data",
        help="directory containing rna_select.fasta, rnafold/, bpfold_results.json",
    )
    parser.add_argument(
        "--out",
        default="data/site/rna_muses.json",
        help="output JSON path",
    )
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir)
    out_path = Path(args.out)

    fasta_entries = read_fasta(data_dir / "rna_select.fasta")
    if not fasta_entries:
        raise ValueError(f"{data_dir / 'rna_select.fasta'}: no sequences found")
    bpfold_records = load_bpfold(data_dir / "bpfold_results.json")

    payload = build_payload(fasta_entries, data_dir, bpfold_records)
    write_json_atomic(payload, out_path)
    print_summary(payload)
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

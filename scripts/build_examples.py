#!/usr/bin/env python3
"""Build the deterministic worked example for the end_to_end analysis engine.

Extracts the Tobacco mosaic virus reference genome (NC_001367.1) from
data/site/Plant_Virus_Ref.fasta, runs `tools/analyze_jobs/engine.py` with
default parameters and a fixed timestamp, writes:

    src/web/site/examples/input/tmv_NC_001367.1.fasta
    src/web/site/examples/output/end_to_end/{summary.tsv,blocks.json,closest_hits.tsv,
        orfs.tsv,tree.newick,manifest.json,README.txt,report.html,uncertain/...}
    src/web/site/examples/manifest.json

Idempotent: re-running with the same --date produces byte-identical files.

Usage:
    python scripts/build_examples.py [--date 2026-12-17]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
ENGINE_DIR = ROOT / "src/web/tools" / "analyze_jobs"
API_DIR = ROOT / "src/web/api_gateway"
for _dir in (ENGINE_DIR, API_DIR):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))
os.environ.setdefault("PVDB_ROOT", str(ROOT))

import engine  # noqa: E402

ACCESSION = "NC_001367.1"
EXPECTED_LEN = 6395
EXAMPLE_TITLE = "TMV example (end_to_end)"
EXAMPLE_DIR = ROOT / "src/web/site" / "examples"
INPUT_DIR = EXAMPLE_DIR / "input"
OUTPUT_DIR = EXAMPLE_DIR / "output" / "end_to_end"
INPUT_NAME = "tmv_NC_001367.1.fasta"
INPUT_FASTA_PATH = INPUT_DIR / INPUT_NAME
MANIFEST_PATH = EXAMPLE_DIR / "manifest.json"


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp%d" % os.getpid())
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def extract_tmv_sequence() -> str:
    fasta_path = engine.data_dir() / "Plant_Virus_Ref.fasta"
    if not fasta_path.is_file():
        raise SystemExit("reference FASTA not found: %s" % fasta_path)
    seq = engine.fetch_fasta_sequence(fasta_path, ACCESSION)
    if not seq:
        raise SystemExit("accession %s not found in %s" % (ACCESSION, fasta_path))
    if len(seq) != EXPECTED_LEN:
        raise SystemExit(
            "unexpected length for %s: got %d, expected %d" % (ACCESSION, len(seq), EXPECTED_LEN)
        )
    return seq


def build(date_arg: str) -> Dict[str, Any]:
    ts = engine.normalize_timestamp(date_arg)
    seq = extract_tmv_sequence()

    header = ">%s Tobacco mosaic virus reference genome (TMV)" % ACCESSION
    wrapped = "\n".join(seq[i:i + 70] for i in range(0, len(seq), 70))
    fasta_text = header + "\n" + wrapped + "\n"
    _atomic_write(INPUT_FASTA_PATH, fasta_text.encode("utf-8"))

    # Clear only the generated example output directory so reruns are clean.
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    result = engine.run_analysis(
        fasta_text,
        {},
        str(OUTPUT_DIR),
        title=EXAMPLE_TITLE,
        generated_at=ts,
    )

    # Build the standalone HTML report from the real generated blocks.json.
    # Use the fixed example timestamp so reruns remain byte-identical.
    from agent_runtime.export import render_html_report  # noqa: E402
    blocks_payload = json.loads((OUTPUT_DIR / "blocks.json").read_text(encoding="utf-8"))
    report_html = render_html_report(blocks_payload, export_at=ts)
    _atomic_write(OUTPUT_DIR / "report.html", report_html.encode("utf-8"))

    # Build src/web/site/examples/manifest.json from the real generated files.
    files: Dict[str, Dict[str, Any]] = {}
    input_bytes = INPUT_FASTA_PATH.read_bytes()
    files["input/" + INPUT_NAME] = {
        "bytes": len(input_bytes),
        "sha256": _sha256_bytes(input_bytes),
    }
    engine_files = result["manifest"]["files"]
    for rel in sorted(engine_files.keys()):
        p = OUTPUT_DIR / rel
        if not p.is_file():
            raise SystemExit("expected output file missing: %s" % p)
        files["output/end_to_end/" + rel] = {
            "bytes": p.stat().st_size,
            "sha256": _sha256_file(p),
        }
    report_path = OUTPUT_DIR / "report.html"
    files["output/end_to_end/report.html"] = {
        "bytes": report_path.stat().st_size,
        "sha256": _sha256_file(report_path),
    }

    command = "python scripts/build_examples.py"
    if date_arg and ts != "2026-12-17T00:00:00Z":
        command += " --date %s" % ts
    manifest = {
        "schema": "pvdb-examples-manifest/1",
        "example": "end_to_end",
        "title": EXAMPLE_TITLE,
        "generated_at": ts,
        "engine_version": result["engine_version"],
        "data_version": result["data_version"],
        "command": command,
        "input": {
            "path": "input/" + INPUT_NAME,
            "bytes": len(input_bytes),
            "sha256": _sha256_bytes(input_bytes),
            "accession": ACCESSION,
            "n_sequences": 1,
            "total_nt": len(seq),
            "header": header,
        },
        "params": result["params"],
        "output_dir": "output/end_to_end",
        "files": files,
        "notes": [
            "Deterministic worked example generated by scripts/build_examples.py from local PVDB datasets.",
            "Best similarity hit is not a diagnosis; see README.txt inside output/end_to_end for methods and boundaries.",
            "Unknown sequences may be classified uncertain and written to uncertain/ (see uncertain/reasons.json and README.txt).",
        ],
    }
    manifest_text = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    _atomic_write(MANIFEST_PATH, manifest_text.encode("utf-8"))

    summary_row = result["summary"]["rows"][0]
    blocks = result["blocks"]
    best = blocks["classification"].get("best_hit") or {}
    print("Built worked example: src/web/site/examples/output/end_to_end")
    print("  input : %s (1 sequence, %d nt, accession %s)" % (
        INPUT_FASTA_PATH.relative_to(ROOT).as_posix(), len(seq), ACCESSION))
    print("  result: %s (%s) | best: %s - %s / %s | containment=%s | identity=%s" % (
        summary_row["status"], summary_row["confidence"],
        best.get("accession", ""), best.get("species_ncbi", ""),
        best.get("species_ictv", ""), summary_row.get("kmer_containment"),
        summary_row.get("aligned_identity_pct")))
    print("  blocks: n_orfs=%s | hosts=%s | vectors=%s | transmission=%s | diseases=%s | "
          "regulatory_rows=%s | primer_pairs=%s | evidence=%s" % (
              summary_row["n_orfs"], summary_row["n_hosts"], summary_row["n_vectors"],
              blocks["host_vector"]["n_transmission"], summary_row["n_diseases"],
              summary_row["n_regulatory_rows"], summary_row["n_primers"],
              summary_row["n_evidence_records"]))
    print("  files : %d output files + src/web/site/examples/manifest.json (data_version=%s, engine=%s)" % (
        len(engine_files) + 1, result["data_version"], result["engine_version"]))
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the deterministic TMV end_to_end worked example")
    ap.add_argument("--date", default="2026-12-17",
                    help="fixed timestamp/date for deterministic output (default 2026-12-17)")
    args = ap.parse_args(argv)
    try:
        build(args.date)
    except Exception as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

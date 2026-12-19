#!/usr/bin/env python3
"""
Primer Design Service — Web-facing wrapper for the step2 design engine.
=======================================================================
Provides:
  1. On-demand primer design for uploaded FASTA sequences
  2. On-demand primer design for known virus species (from split FASTA)
  3. Background job management (submit → poll → retrieve results)
  4. Results export in formats compatible with step4 import

Usage (from web server):
    from primer_design_service import DesignJobManager
    mgr = DesignJobManager(jobs_dir="/path/to/jobs")
    job_id = mgr.submit(fasta_path=..., design_mode="PCR", num_pairs=5)
    status = mgr.status(job_id)
    results = mgr.results(job_id)

Architecture:
    Each design job runs in a subprocess (python step2_design_primers.py --single ...)
    to avoid blocking the Flask server. Job status and results are stored in
    per-job directories under jobs_dir.
"""

import os
import sys
sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso
try:
    import pvdb_jobs
except Exception:  # pragma: no cover
    pvdb_jobs = None
import json
import uuid
import shutil
import subprocess
import tempfile
import threading
import time
import re
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, List
from dataclasses import dataclass, field, asdict

# ── Path resolution ──────────────────────────────────────────────────
_SERVICE_DIR = Path(__file__).resolve().parent
_STEP2_SCRIPT = _SERVICE_DIR / "step2_design_primers.py"
_SPLIT_SPECIES_DIR = Path("split_species/species")  # relative to CWD

# VHIRPrimerLab (GPL-3.0) lives in its own venv on the design host and is
# invoked as a subprocess; no third-party source is vendored into this repo.
_VHIR_PYTHON = os.environ.get(
    "PVDB_VHIR_PYTHON", "/opt/plant_virus_db/vhirprimerlab-venv/bin/python")
_VHIR_TIMEOUT = int(os.environ.get("PVDB_VHIR_TIMEOUT", "900"))
_MAFFT_CANDIDATES = ("/opt/miniconda3/bin/mafft", "/usr/local/bin/mafft",
                     "/usr/bin/mafft", "/opt/homebrew/bin/mafft")


# ======================================================================
# Data models
# ======================================================================

@dataclass
class DesignJob:
    """Track one primer design job."""
    job_id: str
    status: str = "pending"  # pending | running | completed | failed
    design_mode: str = "PCR"  # PCR | qPCR | DEGENERATE | TILED | LAMP | CONSENSUS
    species_name: str = ""
    user_id: str = ""
    owner: str = ""  # pvdb_guest id (or SSO uid for account jobs)
    action: str = "design"  # design | check (VHIRPrimerLab)
    options: dict = field(default_factory=dict)
    num_pairs: int = 5
    fasta_source: str = ""  # "upload" | "known_species"
    input_fasta: str = ""   # path to input FASTA
    output_dir: str = ""
    results_tsv: str = ""
    results_json: str = ""
    error: str = ""
    progress_pct: int = 0
    progress_msg: str = ""
    primer_count: int = 0
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    completed_at: str = ""


# ======================================================================
# Core design functions (in-process, light wrapper around step2)
# ======================================================================

def _primer3_works():
    """Check if primer3-py is usable (test via subprocess to avoid crash)."""
    import subprocess as sp
    try:
        r = sp.run(
            [sys.executable, "-c", "import primer3; primer3.calc_tm('ATGCATGCATGCATGCATGC')"],
            capture_output=True, timeout=10
        )
        return r.returncode == 0
    except Exception:
        return False


def _import_step2():
    """Dynamically import step2 module.
    Returns module or raises ImportError if unavailable."""
    sys.path.insert(0, str(_SERVICE_DIR))
    
    if not _primer3_works():
        raise ImportError("primer3-py is not functional on this platform")
    
    import step2_design_primers as s2
    return s2


_LAMP_ROLE_ORDER = [
    ('f3', 'F3'), ('f2', 'F2'), ('f1', 'F1c'), ('lf', 'Floop'),
    ('b1', 'B1c'), ('lb', 'Bloop'), ('b2', 'B2'), ('b3', 'B3'),
]


def _lamp_3dg(seq: str) -> float:
    """3' 端稳定性 ΔG（kcal/mol），primer3 不可用时返回 0。"""
    try:
        import primer3
        return round(float(primer3.bindings.calc_end_stability(
            seq, seq).dg) / 1000.0, 2)
    except Exception:
        return 0.0


def _design_lamp_sets(sequences: List[str], num_sets: int = 5) -> List[Dict]:
    """LAMP 六引物组设计，返回与 PCR 结果同构的 list[dict]。

    结果里既保留 uni-shine 风格字段（F3/F2/F1c/Floop/B1c/Bloop/B2/B3/
    FIP/BIP/LF/LB + Tm/GC/DG），也提供 Fwd_Seq/Rev_Seq（=FIP/BIP），
    让设计页的通用表格/TSV 导出仍可用。
    """
    try:
        import lamp_core as lc
    except Exception:
        return []
    prepared = lc.prepare_species(sequences, lc.find_mafft())
    if not prepared:
        return []
    params = {
        'top_n': max(1, min(20, int(num_sets or 5))),
        'product_min': 120, 'product_max': 220,
    }
    sets = lc.design_prepared(prepared, params)
    out = []
    for i, s in enumerate(sets, 1):
        primers = []
        for role, label in _LAMP_ROLE_ORDER:
            d = s.get(role)
            if not d:
                continue
            primers.append({
                'role': role, 'label': label, 'seq': d['seq'],
                'pos': d['start'], 'len': d['len'], 'tm': d['tm'],
                'gc': d['gc'], 'dg': _lamp_3dg(d['seq']),
            })
        warn = len(s.get('notes') or [])
        try:
            if float(s.get('qc', {}).get('max_cross_pct') or 0) >= 70:
                warn += 1
            if float(s.get('qc', {}).get('max_self_pct') or 0) >= 70:
                warn += 1
        except (TypeError, ValueError):
            pass
        r = {
            'Set_ID': 'LAMP_%02d' % i,
            'Score': s['score'],
            'Penalty': round(max(0.0, 100.0 - float(s['score'])), 2),
            'Warnings': warn,
            'Product': s['product_bp'],
            'Method': 'LAMP', 'Type': 'LAMP',
            'Consensus_Len': len(prepared['consensus']),
            'Primers': primers,
            'FIP': s['fip'], 'FIP_Tm': s['fip_tm'],
            'BIP': s['bip'], 'BIP_Tm': s['bip_tm'],
            'LF': (s.get('lf') or {}).get('seq', ''),
            'LB': (s.get('lb') or {}).get('seq', ''),
            # 通用字段（表格/TSV 导出兼容）
            'Fwd_Seq': s['fip'], 'Rev_Seq': s['bip'],
            'Fwd_Tm': s['fip_tm'], 'Rev_Tm': s['bip_tm'],
            'Fwd_Start': s['f3']['start'], 'Rev_Start': s['b3']['start'],
            'GC_Fwd': s['f3']['gc'], 'GC_Rev': s['b3']['gc'],
            'Probe_Seq': '', 'Probe_Tm': 0, 'Tile_ID': 0,
        }
        for role, label in _LAMP_ROLE_ORDER:
            d = s.get(role)
            if d:
                r[label] = d['seq']
                r[label + '_Tm'] = d['tm']
                r[label + '_GC'] = d['gc']
                r[label + '_Pos'] = d['start']
        out.append(r)
    return out


def design_from_sequences(
    sequences: List[str],
    mode: str = "PCR",
    num_pairs: int = 5,
    prod_min: int = 250,
    prod_max: int = 1000,
    do_align: bool = True,
    aligner: str = "auto",
) -> List[Dict]:
    """
    Design primers directly from a list of sequences (in-process).
    
    Falls back to pure-Python simple design if primer3/step2 unavailable.
    """
    from Bio import SeqIO
    import io
    
    # Clean sequences
    clean_seqs = [s.strip().upper().replace('U', 'T') for s in sequences if s.strip()]
    if not clean_seqs:
        return []

    # LAMP 六引物组：独立内核（lamp_core，含方向修正），不走 step2 的
    # PCR/qPCR 分支，也不需要 primer3 的 designPrimers 编排器。
    if mode.upper() == 'LAMP':
        return _design_lamp_sets(clean_seqs, num_pairs)

    # VHIRPrimerLab 共识引物：外部子进程（自比对 + 双池平铺），
    # 不依赖本机 primer3/step2。
    if mode.upper() == 'CONSENSUS':
        return _design_consensus_vhir(clean_seqs, num_pairs,
                                      prod_min=prod_min, prod_max=prod_max)

    # Try step2 (primer3-based) first; fall back to pure Python
    try:
        s2 = _import_step2()
        use_step2 = True
    except Exception:
        use_step2 = False

    if use_step2:
        if mode == "PCR":
            results = s2.design_primers(
                clean_seqs, num_pairs=num_pairs,
                prod_min=prod_min, prod_max=prod_max,
                do_align=do_align, aligner=aligner
            )
        elif mode == "qPCR":
            results = s2.design_qpcr(
                clean_seqs, n=num_pairs,
                amp_min=min(80, prod_min), amp_max=min(200, prod_max),
                do_align=do_align, aligner=aligner
            )
        elif mode == "DEGENERATE":
            results = _design_degenerate_external(clean_seqs, num_pairs)
        elif mode == "TILED":
            results = _design_tiled_external(clean_seqs, num_pairs)
        elif mode == "LAMP":
            results = _design_lamp_sets(clean_seqs, num_pairs)
        else:
            raise ValueError(f"Unknown design mode: {mode}")
    else:
        # Pure Python fallback
        results = _fallback_design_pcr(
            clean_seqs, num_pairs=num_pairs,
            prod_min=prod_min, prod_max=prod_max,
            mode=mode
        )

    return results


def design_from_fasta(
    fasta_path: Path,
    mode: str = "PCR",
    num_pairs: int = 5,
    prod_min: int = 250,
    prod_max: int = 1000,
    do_align: bool = True,
    aligner: str = "auto",
) -> List[Dict]:
    """Design primers from a FASTA file."""
    from Bio import SeqIO
    
    sequences = []
    for record in SeqIO.parse(str(fasta_path), "fasta"):
        sequences.append(str(record.seq))
    
    if not sequences:
        return []
    
    return design_from_sequences(
        sequences, mode=mode, num_pairs=num_pairs,
        prod_min=prod_min, prod_max=prod_max,
        do_align=do_align, aligner=aligner
    )


def _design_degenerate_external(sequences: List[str], num_pairs: int) -> List[Dict]:
    """Try varVAMP for degenerate primer design. Falls back to PCR mode."""
    varvamp = shutil.which("varvamp")
    if not varvamp:
        # Fallback: use PCR mode but flag as degenerate candidate
        s2 = _import_step2()
        results = s2.design_primers(sequences, num_pairs=num_pairs)
        for r in results:
            r["Method"] = "PCR_fallback_DEGENERATE"
        return results
    
    # Write sequences to temp FASTA, run varvamp
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            fasta_in = Path(tmpdir) / "input.fasta"
            with open(fasta_in, 'w') as f:
                for i, s in enumerate(sequences):
                    f.write(f">seq_{i}\n{s}\n")
            
            outdir = Path(tmpdir) / "output"
            outdir.mkdir()
            
            result = subprocess.run(
                [varvamp, "single", str(fasta_in), "-o", str(outdir),
                 "--n-designs", str(num_pairs)],
                capture_output=True, text=True, timeout=600
            )
            
            if result.returncode != 0:
                raise RuntimeError(f"varVAMP failed: {result.stderr[:500]}")
            
            # Parse varVAMP output
            return _parse_varvamp_output(outdir)
    except Exception:
        # Fallback
        s2 = _import_step2()
        results = s2.design_primers(sequences, num_pairs=num_pairs)
        for r in results:
            r["Method"] = "PCR_fallback_DEGENERATE"
        return results


def _design_tiled_external(sequences: List[str], num_pairs: int) -> List[Dict]:
    """Try Olivar for tiled amplicon design. Falls back to PCR mode."""
    olivar = shutil.which("olivar")
    if not olivar:
        s2 = _import_step2()
        results = s2.design_primers(sequences, num_pairs=num_pairs*2, prod_min=200, prod_max=500)
        for i, r in enumerate(results):
            r["Method"] = "PCR_fallback_TILED"
            r["Tile_ID"] = i + 1
        return results[:num_pairs*2]
    
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            fasta_in = Path(tmpdir) / "input.fasta"
            with open(fasta_in, 'w') as f:
                for i, s in enumerate(sequences):
                    f.write(f">seq_{i}\n{s}\n")
            
            out_csv = Path(tmpdir) / "olivar_output.csv"
            result = subprocess.run(
                [olivar, "design", str(fasta_in), "-o", str(out_csv),
                 "--max-amplicon-length", "500"],
                capture_output=True, text=True, timeout=600
            )
            
            if result.returncode != 0:
                raise RuntimeError(f"Olivar failed: {result.stderr[:500]}")
            
            return _parse_olivar_output(out_csv)
    except Exception:
        s2 = _import_step2()
        results = s2.design_primers(sequences, num_pairs=num_pairs*2, prod_min=200, prod_max=500)
        for i, r in enumerate(results):
            r["Method"] = "PCR_fallback_TILED"
            r["Tile_ID"] = i + 1
        return results[:num_pairs*2]


def _parse_varvamp_output(outdir: Path) -> List[Dict]:
    """Parse varVAMP single-mode output TSV."""
    results = []
    tsv_files = sorted(outdir.glob("*.tsv"))
    if not tsv_files:
        return results
    
    import csv
    for tsv in tsv_files:
        with open(tsv) as f:
            reader = csv.DictReader(f, delimiter='\t')
            for row in reader:
                results.append({
                    "Fwd_Seq": row.get("fwd_primer", row.get("primer_fwd", "")),
                    "Rev_Seq": row.get("rev_primer", row.get("primer_rev", "")),
                    "Fwd_Tm": float(row.get("fwd_tm", 0)),
                    "Rev_Tm": float(row.get("rev_tm", 0)),
                    "Product": int(row.get("product_size", 0)),
                    "GC_Fwd": round(float(row.get("fwd_gc", 50)), 1),
                    "GC_Rev": round(float(row.get("rev_gc", 50)), 1),
                    "Penalty": float(row.get("penalty", 10)),
                    "Method": "varVAMP",
                    "Probe_Seq": "",
                    "Probe_Tm": 0,
                })
    return results


def _parse_olivar_output(csv_path: Path) -> List[Dict]:
    """Parse Olivar tiled output CSV."""
    import csv
    results = []
    if not csv_path.exists():
        return results
    
    with open(csv_path) as f:
        reader = csv.DictReader(f)
        for row in reader:
            results.append({
                "Fwd_Seq": row.get("forward_primer", row.get("fwd", "")),
                "Rev_Seq": row.get("reverse_primer", row.get("rev", "")),
                "Fwd_Tm": float(row.get("fwd_tm", 0)),
                "Rev_Tm": float(row.get("rev_tm", 0)),
                "Product": int(row.get("amplicon_size", row.get("product_size", 0))),
                "GC_Fwd": round(float(row.get("fwd_gc", 50)), 1),
                "GC_Rev": round(float(row.get("rev_gc", 50)), 1),
                "Penalty": float(row.get("penalty", 10)),
                "Method": "Olivar",
                "Probe_Seq": "",
                "Probe_Tm": 0,
                "Tile_ID": int(row.get("tile_id", row.get("amplicon_id", 1))),
            })
    return results


def _safe_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _read_tsv_rows(path):
    import csv
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def _vhir_runtime():
    """Return the VHIRPrimerLab interpreter path, or None when not installed."""
    return _VHIR_PYTHON if os.path.exists(_VHIR_PYTHON) else None


def _vhir_env():
    """Environment for the VHIRPrimerLab subprocess: make MAFFT reachable.

    primer-web runs under systemd with a PATH that does not include conda, but
    VHIRPrimerLab aligns with `mafft` from PATH unless handed a pre-aligned
    file.
    """
    env = os.environ.copy()
    if shutil.which("mafft", path=env.get("PATH", "")):
        return env
    for cand in _MAFFT_CANDIDATES:
        if os.path.exists(cand):
            env["PATH"] = os.path.dirname(cand) + os.pathsep + env.get("PATH", "")
            break
    return env


def _vhir_error_message(detail):
    """Turn VHIRPrimerLab's log tail into an actionable message."""
    tail = (detail or "").strip()
    hits = re.findall(r"ERROR:\s*(.+)", tail)
    msg = hits[-1].strip() if hits else tail[-600:]
    low = msg.lower()
    if "left after length filtering" in low:
        return ("not enough sequences left after length filtering; consensus design "
                "needs at least 2 sequences from the same genome segment with similar "
                "lengths (default tolerance 10%). Use same-segment sequences or PCR mode.")
    if "n too large" in low:
        return msg + " — lower the Amplicons value."
    return msg[-800:]


# ── VHIRPrimerLab modes and CLI flags (mirrors the upstream web app) ──
_VHIR_LIMITS = {"max_seqs": 500, "max_seq_len": 35000, "max_amplicons": 200}

_VHIR_SHARED = {
    "max_mismatches": ("--max-mismatches", int),
    "max_ambiguous": ("--max-ambiguous", int),
    "three_prime_window": ("--three-prime-window", int),
    "min_coverage": ("--min-coverage", float),
    "aligner": ("--aligner", "aligner"),
    "reference_id": ("--reference-id", str),
    "mv_conc": ("--mv-conc", float),
    "dv_conc": ("--dv-conc", float),
    "dntp_conc": ("--dntp-conc", float),
    "dna_conc": ("--dna-conc", float),
    "tm_method": ("--tm-method", str),
    "salt_correction": ("--salt-correction", str),
    "structure_temp": ("--structure-temp", float),
    "max_dimer_dg": ("--max-dimer-dg", float),
}
_VHIR_DESIGN = {
    "tm_min": ("--tm-min", float),
    "tm_opt": ("--tm-opt", float),
    "tm_max": ("--tm-max", float),
    "max_tm_diff": ("--max-tm-diff", float),
    "primer_len_min": ("--primer-len-min", int),
    "primer_len_max": ("--primer-len-max", int),
    "gc_min": ("--gc-min", float),
    "gc_max": ("--gc-max", float),
    "max_degeneracy": ("--max-degeneracy", int),
    **_VHIR_SHARED,
}
_VHIR_SETTINGS = {
    # Whole-genome tiling: -n amplicons, split over two pools.
    "tile": {
        "amplicons": ("-n", int),
        "overlap": ("--overlap", int),
        "max_start_loss": ("--max-start-loss", int),
        "max_end_loss": ("--max-end-loss", int),
        "degenerate": ("--no-degenerate", "bool_off"),
        **_VHIR_DESIGN,
    },
    # Region design: primer3 picks pairs inside each span.
    "regions": {
        "regions": ("--region", "regions"),
        "amplicon_min": ("--amplicon-min", int),
        "amplicon_max": ("--amplicon-max", int),
        "allow_degenerate": ("--allow-degenerate", "bool_on"),
        **_VHIR_DESIGN,
    },
    # Gene picking: tile the spans around the selected genes.
    "genes": {
        "tile_regions": ("--tile-region", "regions"),
        "amplicon_len": ("--amplicon-len", int),
        "overlap": ("--overlap", int),
        "max_start_loss": ("--max-start-loss", int),
        "max_end_loss": ("--max-end-loss", int),
        **_VHIR_DESIGN,
    },
    # Check existing pairs. No design-only flags.
    "check": dict(_VHIR_SHARED),
}


def _vhir_argv(mode, params):
    """Build CLI flags for one VHIRPrimerLab mode (whitelisted settings only)."""
    allowed = _VHIR_SETTINGS.get(mode)
    if allowed is None:
        raise ValueError("unknown VHIRPrimerLab mode: %s" % mode)
    argv = []
    for key, value in (params or {}).items():
        if key not in allowed or value is None or value == "":
            continue
        flag, kind = allowed[key]
        if kind in ("bool_on", "bool_off"):
            if bool(value) == (kind == "bool_on"):
                argv.append(flag)
        elif kind == "regions":
            if isinstance(value, str):
                value = [value]
            for region in value:
                if str(region).strip():
                    argv += [flag, str(region).strip()]
        elif kind == "aligner":
            if value not in ("mafft", "muscle"):
                raise ValueError("aligner must be mafft or muscle")
            argv += [flag, str(value)]
        elif kind is str:
            argv += [flag, str(value)]
        else:
            try:
                argv += [flag, str(kind(value))]
            except (TypeError, ValueError):
                raise ValueError("setting %s has an invalid value: %r" % (key, value))

    if mode == "tile":
        n = _safe_int(params.get("amplicons"), 10)
        if not 1 <= n <= _VHIR_LIMITS["max_amplicons"]:
            raise ValueError("Number of amplicons must be 1–%d" % _VHIR_LIMITS["max_amplicons"])
        if "-n" not in argv:
            argv += ["-n", str(n)]
    elif mode in ("regions", "genes"):
        flag = "--region" if mode == "regions" else "--tile-region"
        if flag not in argv:
            raise ValueError("Provide at least one target region")
    return argv


def _vhir_fasta_records(path):
    """[(id, sequence)] from a FASTA, keeping the file's own headers."""
    records, name, chunks = [], None, []
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return records
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith(">"):
            if name is not None:
                records.append((name, "".join(chunks)))
            name, chunks = line[1:].strip() or "seq_%d" % (len(records) + 1), []
        elif name is not None:
            chunks.append(line.upper().replace("U", "T"))
    if name is not None:
        records.append((name, "".join(chunks)))
    return records


def _vhir_preflight(lengths):
    """Consensus design needs >=2 same-segment sequences of similar length."""
    lengths = sorted(lengths)
    if len(lengths) < 2:
        raise ValueError(
            "Consensus primer design needs at least 2 sequences from the same "
            "genome segment; only %d received." % len(lengths))
    median = lengths[len(lengths) // 2]
    compatible = [L for L in lengths if abs(L - median) <= 0.1 * median]
    if len(compatible) < 2:
        shown = ", ".join(str(L) for L in lengths[:8])
        if len(lengths) > 8:
            shown += ", …"
        raise ValueError(
            "Consensus primer design needs at least 2 sequences of similar length "
            "from the same genome segment (default tolerance ±10%%); received "
            "lengths: %s bp. Either upload same-segment sequences, or use PCR "
            "mode for partial/heterogeneous input." % shown)


def _vhir_parse_design(outdir):
    """amplicons.tsv + scheme.bed -> normalised result rows."""
    rows = _read_tsv_rows(Path(outdir) / "amplicons.tsv")
    bed = {}
    bed_path = Path(outdir) / "scheme.bed"
    if bed_path.exists():
        for line in bed_path.read_text(encoding="utf-8").splitlines():
            cols = line.split("\t")
            if len(cols) >= 6:
                bed[cols[3]] = _safe_int(cols[1]) + 1

    results = []
    for row in rows:
        coverage = _safe_float(row.get("coverage_pct"))
        results.append({
            "Fwd_Seq": row.get("forward_seq", ""),
            "Rev_Seq": row.get("reverse_seq", ""),
            "Fwd_Name": row.get("forward_name", ""),
            "Rev_Name": row.get("reverse_name", ""),
            "Fwd_Tm": round(_safe_float(row.get("forward_tm")), 1),
            "Rev_Tm": round(_safe_float(row.get("reverse_tm")), 1),
            "GC_Fwd": round(_safe_float(row.get("forward_gc")), 1),
            "GC_Rev": round(_safe_float(row.get("reverse_gc")), 1),
            "Fwd_Len": _safe_int(row.get("forward_len")),
            "Rev_Len": _safe_int(row.get("reverse_len")),
            "Product": _safe_int(row.get("amplicon_len")),
            # 覆盖越低罚分越高（0 = 全部序列覆盖），与其它引擎的 Penalty 同义
            "Penalty": round(max(0.0, 100.0 - coverage), 1),
            "Method": "VHIRPrimerLab",
            "Fwd_Start": bed.get(row.get("forward_name", ""), 0),
            "Rev_Start": bed.get(row.get("reverse_name", ""), 0),
            "Amplicon_Start": _safe_int(row.get("amplicon_start")),
            "Amplicon_End": _safe_int(row.get("amplicon_end")),
            "Overlap_Next": _safe_int(row.get("overlap_next")),
            "Tile_ID": _safe_int(row.get("amplicon")),
            "Pool": _safe_int(row.get("pool")),
            "Coverage_Pct": coverage,
            "N_Covered": _safe_int(row.get("n_covered")),
            "N_Total": _safe_int(row.get("n_total")),
            "Below_Threshold": str(row.get("below_threshold", "")).lower() == "true",
            "Degenerate": row.get("degenerate", ""),
            "Not_Covered": row.get("not_covered", ""),
            "Tm_Range_Fwd": row.get("forward_tm_range", ""),
            "Tm_Range_Rev": row.get("reverse_tm_range", ""),
        })
    return results


def _vhir_parse_check(outdir):
    """check.tsv -> rows with numeric fields converted."""
    rows = _read_tsv_rows(Path(outdir) / "check.tsv")
    numeric_float = ("forward_tm", "reverse_tm", "forward_gc", "reverse_gc", "coverage_pct",
                     "pair_dimer_dg")
    numeric_int = ("forward_len", "reverse_len", "forward_site_mismatches",
                   "reverse_site_mismatches", "amplicon_start", "amplicon_end",
                   "amplicon_len", "n_covered", "n_total")
    results = []
    for row in rows:
        out = dict(row)
        for key in numeric_float:
            out[key] = round(_safe_float(row.get(key)), 1)
        for key in numeric_int:
            out[key] = _safe_int(row.get(key))
        out["Coverage_Pct"] = out.get("coverage_pct", 0.0)
        out["Below_Threshold"] = str(row.get("below_threshold", "")).lower() == "true"
        out["Located"] = str(row.get("located", "")).lower() == "true"
        out["Method"] = "VHIRPrimerLab check"
        results.append(out)
    return results


def _vhir_parse_region(outdir):
    """pairs.tsv (region design) -> design-like rows for the table and map."""
    rows = _read_tsv_rows(Path(outdir) / "pairs.tsv")
    results = []
    for row in rows:
        coverage = _safe_float(row.get("coverage_pct"))
        start = _safe_int(row.get("amplicon_start"))
        end = _safe_int(row.get("amplicon_end"))
        results.append({
            "Fwd_Seq": row.get("forward_seq", ""),
            "Rev_Seq": row.get("reverse_seq", ""),
            "Fwd_Tm": round(_safe_float(row.get("forward_tm")), 1),
            "Rev_Tm": round(_safe_float(row.get("reverse_tm")), 1),
            "GC_Fwd": round(_safe_float(row.get("forward_gc")), 1),
            "GC_Rev": round(_safe_float(row.get("reverse_gc")), 1),
            "Fwd_Len": _safe_int(row.get("forward_len")),
            "Rev_Len": _safe_int(row.get("reverse_len")),
            "Product": _safe_int(row.get("amplicon_len")),
            "Penalty": round(_safe_float(row.get("penalty")), 2),
            "Method": "VHIRPrimerLab region",
            "Fwd_Start": start,
            "Rev_Start": end,
            "Amplicon_Start": start,
            "Amplicon_End": end,
            "Tile_ID": _safe_int(row.get("rank")),
            "Pool": 0,
            "Region": row.get("region", ""),
            "Coverage_Pct": coverage,
            "N_Covered": _safe_int(row.get("n_covered")),
            "N_Total": _safe_int(row.get("n_total")),
            "Below_Threshold": str(row.get("below_threshold", "")).lower() == "true",
            "Degenerate": row.get("degenerate", ""),
            "Not_Covered": row.get("not_covered", ""),
            "Tm_Range_Fwd": row.get("forward_tm_range", ""),
            "Tm_Range_Rev": row.get("reverse_tm_range", ""),
        })
    return results


def _vhir_stats(rows, mode, ref_len):
    coverages = [_safe_float(r.get("Coverage_Pct", r.get("coverage_pct"))) for r in rows]
    stats = {
        "mode": mode,
        "reference_length": ref_len,
        "min_coverage": round(min(coverages), 1) if coverages else None,
        "mean_coverage": round(sum(coverages) / len(coverages), 1) if coverages else None,
        "max_coverage": round(max(coverages), 1) if coverages else None,
    }
    if mode == "check":
        stats["n_pairs"] = len(rows)
        stats["n_passing"] = sum(1 for r in rows if not r.get("Below_Threshold"))
    else:
        stats["n_amplicons"] = len(rows)
        stats["n_pools"] = len({r.get("Pool") for r in rows if r.get("Pool")})
        stats["n_below_threshold"] = sum(1 for r in rows if r.get("Below_Threshold"))
        if mode == "regions":
            stats["n_regions"] = len({r.get("Region") for r in rows if r.get("Region")})
        ends = [r.get("Amplicon_End") for r in rows if r.get("Amplicon_End")]
        starts = [r.get("Amplicon_Start") for r in rows if r.get("Amplicon_Start")]
        if ends and starts and ref_len:
            stats["covered_bp"] = max(ends) - min(starts) + 1
            stats["covered_pct"] = round(stats["covered_bp"] / ref_len * 100, 1)
    return stats


def run_vhir_job(fasta_path, work_dir, mode="tile", params=None, primers_path=None,
                 background_path=None):
    """Run VHIRPrimerLab in any of its four modes and return a result payload.

    mode: tile | regions | genes | check. Outputs stay in work_dir so the web
    layer can serve primers.tsv / amplicons.tsv / scheme.bed / report.txt /
    alignment.fasta / check.tsv unchanged.
    """
    python = _vhir_runtime()
    if not python:
        raise RuntimeError(
            "VHIRPrimerLab runtime not found at %s (set PVDB_VHIR_PYTHON)"
            % _VHIR_PYTHON)
    mode = (mode or "tile").lower()
    if mode not in _VHIR_SETTINGS:
        raise ValueError("unknown VHIRPrimerLab mode: %s" % mode)
    params = dict(params or {})
    work_dir = Path(work_dir).resolve()
    fasta_path = Path(fasta_path).resolve()
    if primers_path:
        primers_path = Path(primers_path).resolve()
    if background_path:
        background_path = Path(background_path).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    outdir = work_dir / "vhir_out"
    shutil.rmtree(outdir, ignore_errors=True)
    outdir.mkdir(parents=True, exist_ok=True)

    records = _vhir_fasta_records(fasta_path)
    if not records:
        raise ValueError("No sequences found in the input FASTA")
    if len(records) > _VHIR_LIMITS["max_seqs"]:
        raise ValueError("Too many sequences: %d (limit %d)"
                         % (len(records), _VHIR_LIMITS["max_seqs"]))
    lengths = [len(seq.replace("-", "")) for _, seq in records]
    if max(lengths) > _VHIR_LIMITS["max_seq_len"]:
        raise ValueError("Sequence too long: %d bp (limit %d)"
                         % (max(lengths), _VHIR_LIMITS["max_seq_len"]))
    if mode != "check":
        _vhir_preflight(lengths)
    elif not records:
        raise ValueError("No sequences found in the input FASTA")

    cmd = [python, "-m", "vhirprimerlab"]
    if mode == "check":
        if not primers_path or not Path(primers_path).exists():
            raise ValueError("A primer-pair file is required for check mode")
        cmd += ["check", "-i", str(fasta_path), "--primers", str(primers_path)]
    else:
        cmd += ["-i", str(fasta_path)]
    cmd += ["-o", str(outdir)]
    cmd += _vhir_argv(mode, params)
    if background_path and Path(background_path).exists():
        cmd += ["--background", str(background_path)]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=_VHIR_TIMEOUT, env=_vhir_env(), cwd=work_dir)
    except subprocess.TimeoutExpired:
        raise RuntimeError("VHIRPrimerLab timed out after %ss" % _VHIR_TIMEOUT)

    if mode == "check":
        expected = outdir / "check.tsv"
        copies = ["check.tsv", "report.txt", "alignment.fasta"]
        parser = _vhir_parse_check
    elif mode == "regions":
        expected = outdir / "pairs.tsv"
        copies = ["pairs.tsv", "primers.tsv", "report.txt", "alignment.fasta"]
        parser = _vhir_parse_region
    else:
        expected = outdir / "amplicons.tsv"
        copies = ["primers.tsv", "amplicons.tsv", "scheme.bed", "report.txt", "alignment.fasta"]
        parser = _vhir_parse_design

    if proc.returncode not in (0, 2) or not expected.exists():
        detail = proc.stderr or proc.stdout or "VHIRPrimerLab failed"
        raise RuntimeError("VHIRPrimerLab failed (exit %s): %s"
                           % (proc.returncode, _vhir_error_message(detail[-4000:])))

    rows = parser(outdir)

    files = []
    seen = set()
    for name in copies:
        src = outdir / name
        if src.exists() and name not in seen:
            shutil.copyfile(src, work_dir / name)
            files.append(name)
            seen.add(name)
    shutil.copyfile(expected, work_dir / "results.tsv")

    ref_len = max(lengths) if lengths else 0
    ref_id = str(params.get("reference_id") or "")
    if ref_id:
        for rid, seq in records:
            if rid == ref_id:
                ref_len = len(seq.replace("-", ""))
                break

    report_tail = ""
    report_path = outdir / "report.txt"
    if report_path.exists():
        report_tail = report_path.read_text(encoding="utf-8", errors="replace")[-6000:]

    return {
        "ok": proc.returncode == 0,
        "mode": mode,
        "params": params,
        "amplicons": rows if mode != "check" else [],
        "check": rows if mode == "check" else [],
        "stats": _vhir_stats(rows, mode, ref_len),
        "files": files,
        "report_tail": report_tail,
        "generated": time.time(),
    }


def _design_consensus_vhir(sequences, num_pairs=5, prod_min=250, prod_max=1000):
    """Legacy entry used by design_from_sequences(mode='CONSENSUS').

    Keeps the two-pool whole-genome tiling defaults of the design page.
    """
    with tempfile.TemporaryDirectory(prefix="vhir_") as tmpdir:
        fasta_in = Path(tmpdir) / "input.fasta"
        with open(fasta_in, "w", encoding="utf-8") as fh:
            for i, seq in enumerate(sequences):
                fh.write(">seq_%d\n%s\n" % (i + 1, seq))
        payload = run_vhir_job(
            fasta_in, tmpdir, mode="tile",
            params={"amplicons": max(1, int(num_pairs or 5)),
                    "min_coverage": 95, "overlap": 50})
        return payload["amplicons"]


# ======================================================================
# Pure Python fallback (when primer3-py is unavailable)
# ======================================================================

def _est_tm_simple(seq):
    """Wallace rule Tm estimate (2°C for A/T, 4°C for G/C)."""
    clean = ''.join(c for c in seq.upper() if c in 'ATGC')
    if len(clean) < 14:
        return 2 * (clean.count('A') + clean.count('T')) + 4 * (clean.count('G') + clean.count('C'))
    # NN approximation
    gc = clean.count('G') + clean.count('C')
    return 64.9 + 41 * (gc - 16.4) / max(len(clean), 1)


def _gc_pct(seq):
    """GC percentage."""
    clean = ''.join(c for c in seq.upper() if c in 'ATGC')
    if not clean:
        return 50.0
    return (clean.count('G') + clean.count('C')) / len(clean) * 100


def _fallback_design_pcr(sequences, num_pairs=5, prod_min=250, prod_max=1000, mode="PCR"):
    """
    Pure Python primer design without primer3 dependency.
    Uses a sliding-window k-mer approach with basic quality filters:
      - GC 40-60%
      - Tm 52-62°C
      - 3' GC clamp (last 5bp: 1-3 G/C)
      - No poly-X >5
      - Product size in range
      - Tm difference <= 3°C
    """
    from Bio.Seq import Seq
    
    ref = sequences[0].replace('-', '')
    if not ref:
        return []
    
    L = len(ref)
    candidates = []
    
    # Collect candidate primers
    for pos in range(0, L - 23, 3):
        for plen in [19, 20, 21, 22]:
            if pos + plen > L:
                break
            oligo = ref[pos:pos + plen]
            if any(c not in 'ATGC' for c in oligo):
                continue
            
            gc = _gc_pct(oligo)
            if gc < 40 or gc > 60:
                continue
            
            tm = _est_tm_simple(oligo)
            if tm < 52 or tm > 62:
                continue
            
            # 3' GC clamp: last 5bp has 1-3 G/C
            gc_end = oligo[-5:].count('G') + oligo[-5:].count('C')
            if gc_end < 1 or gc_end > 3:
                continue
            
            # Poly-X check
            if any(nt * 6 in oligo for nt in 'ATGC'):
                continue
            
            candidates.append({
                "pos": pos, "len": plen, "seq": oligo,
                "gc": gc, "tm": tm
            })
    
    if not candidates:
        return []
    
    # Pair candidates
    results = []
    seen = set()
    for f in candidates:
        for r in candidates:
            if f["pos"] >= r["pos"]:
                continue
            
            ps = r["pos"] + r["len"] - f["pos"]
            if ps < prod_min or ps > prod_max:
                continue
            
            if abs(f["tm"] - r["tm"]) > 3:
                continue
            
            # Amplicon GC check
            amp_seq = ref[f["pos"]:r["pos"] + r["len"]]
            amp_gc = _gc_pct(amp_seq)
            if amp_gc < 40 or amp_gc > 60:
                continue
            
            # Spatial dedup: same 50bp grid
            rk = (f["pos"] // 50, r["pos"] // 50)
            if rk in seen:
                continue
            seen.add(rk)
            
            rev_seq = str(Seq(r["seq"]).reverse_complement())
            
            # Composite penalty
            tm_score = abs(f["tm"] - 60) + abs(r["tm"] - 60)
            gc_score = abs(f["gc"] - 50) * 0.5 + abs(r["gc"] - 50) * 0.5
            size_score = abs(f["len"] - 21) * 0.3 + abs(r["len"] - 21) * 0.3
            penalty = round(tm_score + gc_score + size_score, 2)
            
            method = f"Simple_Thermo_{mode}"
            
            results.append({
                "Fwd_Seq": f["seq"],
                "Rev_Seq": rev_seq,
                "Fwd_Tm": round(f["tm"], 1),
                "Rev_Tm": round(r["tm"], 1),
                "Fwd_Start": f["pos"] + 1,
                "Rev_Start": r["pos"] + 1,
                "Product": ps,
                "GC_Fwd": round(f["gc"], 1),
                "GC_Rev": round(r["gc"], 1),
                "Penalty": penalty,
                "Method": method,
                "Probe_Seq": "",
                "Probe_Tm": 0,
            })
            
            if len(results) >= num_pairs * 5:
                break
        if len(results) >= num_pairs * 5:
            break
    
    # Sort by penalty, return top N
    results.sort(key=lambda x: x["Penalty"])
    
    # Spatial diversity filter
    diverse = []
    for p in results:
        mid = (p.get("Fwd_Start", 0) + p.get("Rev_Start", 0)) / 2
        if all(abs(mid - (d.get("Fwd_Start", 0) + d.get("Rev_Start", 0)) / 2) >= max(prod_min // 4, 60)
               for d in diverse):
            diverse.append(p)
            if len(diverse) >= num_pairs:
                break
    
    return diverse[:num_pairs] if diverse else results[:num_pairs]


# ======================================================================
# Job Manager
# ======================================================================

class DesignJobManager:
    """
    Manages background primer design jobs.
    
    Each job is a subprocess that runs step2 for a single FASTA input.
    Status and results are stored in per-job directories.
    
    Args:
        jobs_dir: Directory for job storage (default: ./design_jobs/)
        species_fasta_dir: Directory with per-species FASTA files from step1
    """
    
    def __init__(
        self,
        jobs_dir: Path = None,
        species_fasta_dir: Path = None
    ):
        self.jobs_dir = Path(jobs_dir) if jobs_dir else Path("design_jobs")
        self.species_dir = Path(species_fasta_dir) if species_fasta_dir else _SPLIT_SPECIES_DIR
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # One CPU-heavy design at a time; extra submissions wait here.
        self._job_sem = threading.Semaphore(1)

    def _owner_dir(self, owner):
        """Per-user layout: jobs_dir/<owner>/<job_id>."""
        try:
            name = pvdb_sso.owner_dir_name(owner)
        except Exception:
            name = re.sub(r"[^A-Za-z0-9._-]", "_", (owner or "").strip())
            name = name or "_anonymous"
        return self.jobs_dir / name

    def _iter_job_dirs(self):
        for entry in self.jobs_dir.iterdir():
            if not entry.is_dir():
                continue
            if (entry / "job.json").is_file():
                yield entry
                continue
            try:
                children = list(entry.iterdir())
            except OSError:
                continue
            for child in children:
                if child.is_dir() and (child / "job.json").is_file():
                    yield child

    def job_dir(self, job_id):
        """Resolve new nested jobs first, then the legacy flat layout."""
        legacy = self.jobs_dir / job_id
        if (legacy / "job.json").is_file():
            return legacy
        for candidate in self._iter_job_dirs():
            if candidate.name == job_id:
                return candidate
        return legacy

    def submit(
        self,
        fasta_path: Path = None,
        sequences: List[str] = None,
        species_name: str = None,
        design_mode: str = "PCR",
        num_pairs: int = 5,
        prod_min: int = 250,
        prod_max: int = 1000,
        do_align: bool = True,
        aligner: str = "auto",
        user_id: str = "",
        owner: str = "",
        fasta_text: str = None,
        options: dict = None,
        primers_text: str = "",
        background_bytes: bytes = None,
    ) -> str:
        """
        Submit a design job. Returns job_id.
        
        Three modes:
          1. fasta_path: Design from uploaded FASTA file
          2. sequences: Design from list of sequences directly
          3. species_name: Design for known species (reads from species_fasta_dir)
        """
        job_id = uuid.uuid4().hex[:12]
        job_dir = self._owner_dir(owner) / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        options = dict(options or {})

        # Determine input FASTA
        if fasta_text and fasta_text.strip():
            input_fasta = job_dir / "input.fasta"
            clean = fasta_text.replace("\r\n", "\n").replace("\r", "\n").strip()
            with open(input_fasta, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(clean + "\n")
            source = "upload"
            sp_name = species_name or "custom_input"
        elif sequences:
            input_fasta = job_dir / "input.fasta"
            with open(input_fasta, 'w') as f:
                for i, s in enumerate(sequences):
                    f.write(f">seq_{i}\n{s.strip().upper().replace('U', 'T')}\n")
            source = "upload"
            sp_name = species_name or "custom_input"
        elif species_name and self.species_dir.exists():
            # Look for species FASTA
            candidate = self.species_dir / f"{species_name}.fasta"
            # containment check (2026-11-23 review): unquoted URL fragments may
            # carry ../ or absolute paths — resolve and require it to stay
            # inside the reference FASTA directory.
            try:
                candidate.resolve().relative_to(self.species_dir.resolve())
            except (ValueError, OSError):
                raise FileNotFoundError(
                    "invalid species reference: %r" % species_name)
            if not candidate.exists():
                # Try to match by partial name
                matches = sorted(self.species_dir.glob(f"*{species_name[:30]}*.fasta"))
                candidate = matches[0] if matches else None
            if not candidate or not candidate.exists():
                raise FileNotFoundError(
                    f"No FASTA found for species '{species_name}' in {self.species_dir}"
                )
            input_fasta = candidate
            source = "known_species"
            sp_name = species_name
        elif fasta_path and fasta_path.exists():
            input_fasta = fasta_path
            source = "upload"
            sp_name = species_name or fasta_path.stem
        else:
            raise ValueError("Must provide fasta_path, sequences, or species_name")

        if primers_text and primers_text.strip():
            clean_primers = primers_text.replace("\r\n", "\n").replace("\r", "\n").strip()
            (job_dir / "primers.tsv").write_text(clean_primers + "\n", encoding="utf-8")
        if background_bytes:
            (job_dir / "background.fa").write_bytes(background_bytes)

        # Create job record
        job = DesignJob(
            job_id=job_id,
            status="pending",
            design_mode=design_mode,
            species_name=sp_name,
            user_id=user_id or "",
            owner=owner or user_id or "",
            action=(options.get("mode") or "design") if design_mode == "CONSENSUS" else "design",
            options=options,
            num_pairs=num_pairs,
            fasta_source=source,
            input_fasta=str(input_fasta),
            output_dir=str(job_dir),
        )
        
        # Save job metadata
        with open(job_dir / "job.json", 'w') as f:
            json.dump(asdict(job), f, indent=2, ensure_ascii=False)

        if pvdb_jobs is not None:
            try:
                pvdb_jobs.register_job(
                    "primer", job_id, owner=owner or user_id or "",
                    user_uid=user_id or "",
                    title="Primer design · %s (%s)" % (sp_name, design_mode),
                    status="queued", url="/primers/design?job_id=" + job_id,
                    public=False, meta={"mode": design_mode, "species": sp_name})
            except Exception:
                pass

        # Launch in background thread
        thread = threading.Thread(
            target=self._run_design,
            args=(job, prod_min, prod_max, do_align, aligner),
            daemon=True
        )
        thread.start()
        
        return job_id
    
    def status(self, job_id: str) -> Optional[Dict]:
        """Get job status. Returns None if job not found."""
        job_file = self.job_dir(job_id) / "job.json"
        if not job_file.exists():
            return None
        
        try:
            with open(job_file) as f:
                data = json.load(f)
            return data
        except (json.JSONDecodeError, FileNotFoundError):
            # File being written — return a minimal status
            return {
                "job_id": job_id,
                "status": "pending",
                "progress_msg": "Initializing...",
                "progress_pct": 0
            }
    
    def results(self, job_id: str) -> Optional[List[Dict]]:
        """Get design results. Returns None if not completed or not found."""
        status = self.status(job_id)
        if not status or status["status"] != "completed":
            return None
        
        results_file = Path(status.get("results_json", ""))
        if not results_file.exists():
            results_file = self.job_dir(job_id) / "results.json"
        
        if results_file.exists():
            with open(results_file) as f:
                return json.load(f)
        return None
    
    def results_tsv(self, job_id: str) -> Optional[str]:
        """Get results as TSV string."""
        status = self.status(job_id)
        if not status or status["status"] != "completed":
            return None
        
        tsv_file = Path(status.get("results_tsv", ""))
        if not tsv_file.exists():
            tsv_file = self.job_dir(job_id) / "results.tsv"
        
        if tsv_file.exists():
            return tsv_file.read_text(encoding='utf-8')
        return None
    
    def list_jobs(self, limit: int = 50) -> List[Dict]:
        """List recent jobs across both legacy and per-owner layouts."""
        jobs = []
        for job_dir in sorted(self._iter_job_dirs(),
                              key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                with open(job_dir / "job.json") as f:
                    jobs.append(json.load(f))
            except (OSError, json.JSONDecodeError):
                continue
            if len(jobs) >= limit:
                break
        return jobs
    
    def list_known_species(self, query: str = "", limit: int = 100) -> List[Dict]:
        """List known virus species with FASTA files available for design."""
        species_list = []
        if not self.species_dir.exists():
            return species_list
        
        ql = query.lower().strip()
        for fa in sorted(self.species_dir.glob("*.fasta")):
            sp_name = fa.stem
            if ql and ql not in sp_name.lower():
                continue
            
            # Count sequences in FASTA
            try:
                from Bio import SeqIO
                n_seqs = sum(1 for _ in SeqIO.parse(str(fa), "fasta"))
            except Exception:
                n_seqs = 0
            
            species_list.append({
                "species_name": sp_name,
                "n_sequences": n_seqs,
                "fasta_path": str(fa),
                "file_size_kb": round(fa.stat().st_size / 1024, 1),
            })
            
            if len(species_list) >= limit:
                break
        
        return species_list
    
    def _run_design(self, job: DesignJob, pmin: int, pmax: int,
                    do_align: bool, aligner: str):
        with self._job_sem:
            with pvdb_sso.job_lease("primer", job.user_id or ""):
                return self._run_design_locked(job, pmin, pmax, do_align, aligner)

    def _run_design_locked(self, job: DesignJob, pmin: int, pmax: int,
                           do_align: bool, aligner: str):
        """Run design in background, update job status."""
        job_dir = Path(job.output_dir)
        
        try:
            # Update status
            job.status = "running"
            job.progress_msg = "Loading sequences..."
            self._save_job(job)

            if job.design_mode == "CONSENSUS":
                return self._run_vhir_locked(job)

            # Convert input FASTA to list of sequences
            from Bio import SeqIO
            sequences = [
                str(r.seq).upper().replace('U', 'T')
                for r in SeqIO.parse(job.input_fasta, "fasta")
            ]
            
            if not sequences:
                raise ValueError("No sequences found in input FASTA")
            
            job.progress_msg = f"Designing {job.design_mode} primers for {len(sequences)} sequences..."
            job.progress_pct = 30
            self._save_job(job)
            
            # Run design
            results = design_from_sequences(
                sequences=sequences,
                mode=job.design_mode,
                num_pairs=job.num_pairs,
                prod_min=pmin,
                prod_max=pmax,
                do_align=do_align,
                aligner=aligner
            )
            
            job.progress_pct = 80
            job.progress_msg = f"Designed {len(results)} primer pairs. Saving..."
            self._save_job(job)
            
            # Add species info to each result
            for r in results:
                r["Species"] = job.species_name
                r["Type"] = job.design_mode
                r.setdefault("Fwd_Start", 0)
                r.setdefault("Rev_Start", 0)
                r.setdefault("Probe_Seq", "")
                r.setdefault("Probe_Tm", 0)
                r.setdefault("Tile_ID", 0)
            
            # Save results
            results_json = job_dir / "results.json"
            with open(results_json, 'w') as f:
                json.dump(results, f, indent=2, ensure_ascii=False)
            
            # Save TSV
            results_tsv = job_dir / "results.tsv"
            self._write_tsv(results, results_tsv)
            
            # Complete
            job.status = "completed"
            job.progress_pct = 100
            job.progress_msg = "Complete"
            job.primer_count = len(results)
            job.completed_at = datetime.now().isoformat()
            job.results_json = str(results_json)
            job.results_tsv = str(results_tsv)
            self._save_job(job)
            
        except Exception as e:
            job.status = "failed"
            job.error = str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}"
            job.progress_msg = job.error
            self._save_job(job)
    
    def _run_vhir_locked(self, job: DesignJob):
        """Run one VHIRPrimerLab job (tile / regions / genes / check)."""
        opts = job.options or {}
        mode = (opts.get("mode") or "tile").lower()
        job.progress_msg = "Running VHIRPrimerLab (%s)..." % mode
        job.progress_pct = 30
        self._save_job(job)
        job_dir = Path(job.output_dir)

        payload = run_vhir_job(
            job.input_fasta, job_dir, mode=mode,
            params=opts.get("settings") or {},
            primers_path=(job_dir / "primers.tsv") if (job_dir / "primers.tsv").exists() else None,
            background_path=(job_dir / "background.fa") if (job_dir / "background.fa").exists() else None,
        )

        rows = (payload.get("check") if mode == "check" else payload.get("amplicons")) or []
        for row in rows:
            row["Species"] = job.species_name
            row["Type"] = "VHIRPrimerLab"
        payload["species_name"] = job.species_name
        payload["job_id"] = job.job_id

        results_json = job_dir / "results.json"
        with open(results_json, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)

        job.status = "completed"
        job.progress_pct = 100
        job.progress_msg = "Complete"
        job.primer_count = len(rows)
        job.completed_at = datetime.now().isoformat()
        job.results_json = str(results_json)
        tsv = job_dir / "results.tsv"
        job.results_tsv = str(tsv) if tsv.exists() else ""
        self._save_job(job)

    def _write_tsv(self, results: List[Dict], path: Path):
        """Write results as TSV compatible with step4 import."""
        if not results:
            return
        
        # Collect all keys
        all_keys = list(results[0].keys())
        
        with open(path, 'w', newline='', encoding='utf-8') as f:
            f.write('\t'.join(all_keys) + '\n')
            for r in results:
                f.write('\t'.join(str(r.get(k, '')) for k in all_keys) + '\n')
    
    def _save_job(self, job: DesignJob):
        """Thread-safe atomic save of job metadata."""
        import tempfile
        job_file = Path(job.output_dir) / "job.json"
        # Atomic write: write to temp then rename
        with self._lock:
            tmp_fd, tmp_path = tempfile.mkstemp(
                dir=job_file.parent, suffix='.json', prefix='.tmp_job_'
            )
            try:
                with os.fdopen(tmp_fd, 'w', encoding='utf-8') as f:
                    json.dump(asdict(job), f, indent=2, ensure_ascii=False)
                os.replace(tmp_path, job_file)
            except Exception:
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass
                raise
        if pvdb_jobs is not None:
            try:
                pvdb_jobs.update_job(
                    "primer", job.job_id, status=job.status,
                    message=job.error or job.progress_msg or "")
            except Exception:
                pass


# ======================================================================
# Quick test
# ======================================================================

if __name__ == "__main__":
    # Test with a simple sequence
    test_seq = (
        "ATGGCTAGCGCTAGCGCTAGCTAGCATCGATCGATCGTAGCTAGCTAGCTGATCGTAGCTAGCTAGCT"
        "AGCATCGATCGTACGATCGATCGATCGTACGATCGATCGTAGCTAGCATCGATCGTACGATCGATCGT"
        "ATCGATCGTAGCTAGCATCGATCGATCGTACGATCGATCGTAGCTAGCATCGATCGTACGATCGATCG"
        "TAGCTAGCATCGATCGTACGATCGATCGTAGCTAGCATCGATCGTACGATCGATCGTAGCTAGCATCG"
        "ATCGTACGATCGATCGTAGCTAGCATCGATCGTACGATCGATCGTAGCTAGCATCGATCGTACGATCG"
        "ATCGTAGCTAGCATCGATCGTACGATCGATCGTAGCTAGCATCGATCGTACGATCGATCGTAGCTA"
    )
    
    results = design_from_sequences([test_seq], mode="PCR", num_pairs=3)
    print(f"Designed {len(results)} primer pairs:")
    for i, r in enumerate(results):
        print(f"  Pair {i+1}: Fwd={r['Fwd_Seq']}, Rev={r['Rev_Seq']}, "
              f"Product={r['Product']}bp, Penalty={r['Penalty']}")

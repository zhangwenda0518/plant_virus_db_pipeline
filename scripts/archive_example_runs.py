#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Archive all example runs and their visualizations into a local folder.

What it does
------------
1. Copies the saved example outputs already present in the repository:
   * ``src/web/site/examples/`` (TMV ``end_to_end`` worked example + standalone report)
   * ``src/web/site/tools/evolution/examples/`` (4 archived Virus-Evolution jobs)
   * ``src/web/site/docking/{figures,demo}`` + docking result tables
   * ``src/web/site/tools/vgv/showcase/`` (showcase screenshots and page)
   * ``src/web/site/help/`` saved reports (catalogue check, QA study, review guide)
   * ``out/`` E2E / agent-runtime / benchmark artifacts and MCP test reports
   * bundled inputs for other tool examples (phylo-marker, ScanFold,
     VHIR, WALRUS, ORFANN, RhizAeon)
2. Re-exports the canonical TMV result in every supported format
   (html/markdown/csv/tsv/json/svg) and re-runs the deterministic
   ``end_to_end`` engine in a separate folder, verifying byte-identical output.
3. Optionally captures rendered pages / visualizations with Playwright:
   * local static pages served from ``src/web/site/`` (no network)
   * live public example pages (read-only GETs, plus the public example
     buttons for SDT / ScanFold / evolutionary marker tree when reachable)
4. Writes ``manifest.json``, ``checksums.sha256``, ``README.md`` and a local
   ``index.html`` gallery.

Usage
-----
    python scripts/archive_example_runs.py
    python scripts/archive_example_runs.py --skip-live
    python scripts/archive_example_runs.py --force

The default output directory is ``out/example_runs/``. Re-running with
``--force`` keeps the previous archive as ``out/example_runs.prev/``.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import html
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "out" / "example_runs"
LIVE_BASE = "https://39.106.101.94"
ENGINE_DATE = "2026-12-17"
ENGINE_TITLE = "TMV example (end_to_end)"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_data_version() -> str:
    p = ROOT / "data" / "site" / "DATA_VERSION"
    try:
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("VERSION="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def copy_file(src: Path, dst: Path) -> bool:
    if not src.is_file():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def copy_tree(src: Path, dst: Path, skip_names: Iterable[str] = ("__pycache__", ".DS_Store")) -> int:
    """Copy regular files under src into dst; returns number of files copied."""
    if not src.is_dir():
        return 0
    skip = set(skip_names)
    n = 0
    for base, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        rel_base = Path(base).relative_to(src)
        for name in sorted(files):
            if name in skip or name.endswith(".pyc"):
                continue
            s = Path(base) / name
            if not s.is_file():
                continue
            d = dst / rel_base / name
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)
            n += 1
    return n


def rel_posix(path: Path, start: Path) -> str:
    try:
        return path.relative_to(start).as_posix()
    except ValueError:
        return path.as_posix()


class Archive:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.entries: List[Dict[str, Any]] = []
        self.capture_notes: List[Dict[str, Any]] = []
        self.started_at = now_utc()

    # -- accounting -------------------------------------------------------
    def record(self, *, id: str, title: str, category: str, description: str,
               source: str, paths: Iterable[Path] = (), reproduce: str = "",
               notes: str = "", extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        entry: Dict[str, Any] = {
            "id": id,
            "title": title,
            "category": category,
            "description": description,
            "source": source,
            "reproduce": reproduce,
            "notes": notes,
        }
        if extra:
            entry.update(extra)
        entry["paths"] = [rel_posix(Path(p), self.out) for p in paths]
        self.entries.append(entry)
        return entry

    def note_capture(self, name: str, ok: bool, detail: str = "") -> None:
        self.capture_notes.append({"name": name, "ok": ok, "detail": detail})

    def collect_files(self) -> List[str]:
        files: List[str] = []
        for base, dirs, names in os.walk(self.out):
            dirs.sort()
            for name in sorted(names):
                p = Path(base) / name
                rel = p.relative_to(self.out).as_posix()
                if rel in ("manifest.json", "checksums.sha256"):
                    continue
                files.append(rel)
        return sorted(files)

    def finalize(self, data_version: str) -> Dict[str, Any]:
        file_hashes: Dict[str, Dict[str, Any]] = {}
        for rel in self.collect_files():
            p = self.out / rel
            file_hashes[rel] = {"bytes": p.stat().st_size, "sha256": sha256_file(p)}
        # attach file lists to entries
        for e in self.entries:
            owned: Dict[str, Dict[str, Any]] = {}
            for base_rel in e.get("paths", []):
                p = self.out / base_rel
                if p.is_file():
                    owned[base_rel] = file_hashes.get(base_rel, {})
                elif p.is_dir():
                    prefix = base_rel.rstrip("/") + "/"
                    for rel, meta in file_hashes.items():
                        if rel.startswith(prefix):
                            owned[rel] = meta
            e["n_files"] = len(owned)
            e["bytes"] = sum(m.get("bytes", 0) for m in owned.values())
            e["files"] = owned
        manifest = {
            "schema": "pvdb-local-example-archive/1",
            "generated_at": now_utc(),
            "started_at": self.started_at,
            "source_root": str(ROOT),
            "archive_dir": self.out.name,
            "data_version": data_version,
            "engine_version": "1.0.0",
            "entries": self.entries,
            "capture_notes": self.capture_notes,
            "notes": [
                "Local preservation archive for PVDP example runs, outputs and visualizations.",
                "Files under this directory are copies/snapshots; original sources remain untouched unless documented in README.md.",
                "Deterministic end_to_end outputs use the fixed example timestamp 2026-12-17T00:00:00Z.",
                "Live rendered captures are read-only views of https://39.106.101.94 example pages; timestamps are capture time, not data version.",
                "Best similarity hit is not a diagnosis; see each example README / manifest for boundaries.",
            ],
        }
        write_json(self.out / "manifest.json", manifest)
        lines = []
        for rel in sorted(file_hashes):
            lines.append("%s  %s" % (file_hashes[rel]["sha256"], rel))
        write_text(self.out / "checksums.sha256", "\n".join(lines) + "\n")
        return manifest


# ---------------------------------------------------------------------------
# Offline copies + regeneration
# ---------------------------------------------------------------------------

def archive_end_to_end(arc: Archive) -> None:
    out = arc.out
    src = ROOT / "src/web/site" / "examples"
    dest = out / "end_to_end_tmv"

    # Exact copies of the saved example site assets and engine outputs.
    copy_file(src / "input" / "tmv_NC_001367.1.fasta", dest / "input" / "tmv_NC_001367.1.fasta")
    copy_file(src / "index.html", dest / "site" / "index.html")
    copy_file(src / "manifest.json", dest / "site" / "manifest.json")
    copy_tree(src / "output" / "end_to_end", dest / "engine_output")

    blocks = dest / "engine_output" / "blocks.json"
    # Re-export all supported formats from the real blocks.json.
    exports = dest / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    formats = [
        ("html", "report.html"),
        ("markdown", "report.md"),
        ("csv", "report.csv"),
        ("tsv", "report.tsv"),
        ("json", "report.json"),
        ("svg", "tree.svg"),
    ]
    export_results: List[Dict[str, Any]] = []
    for fmt, filename in formats:
        target = exports / filename
        proc = subprocess.run(
            [sys.executable, "-m", "agent_runtime.export",
             "--input", str(blocks), "--format", fmt, "--out", str(target)],
            cwd=str(ROOT / "src/web/api_gateway"), capture_output=True, text=True, timeout=120,
        )
        export_results.append({
            "format": fmt,
            "file": rel_posix(target, out),
            "ok": proc.returncode == 0 and target.is_file(),
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip()[:400],
        })

    # Re-run the deterministic engine in a separate dir and compare bytes.
    rerun = dest / "rerun"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "src/web/tools" / "analyze_jobs" / "engine.py"),
         "--fasta", str(dest / "input" / "tmv_NC_001367.1.fasta"),
         "--out", str(rerun), "--title", ENGINE_TITLE, "--date", ENGINE_DATE],
        cwd=str(ROOT), capture_output=True, text=True, timeout=300,
    )
    compare: Dict[str, Any] = {}
    saved_dir = dest / "engine_output"
    if rerun.is_dir() and saved_dir.is_dir():
        saved_files = {p.relative_to(saved_dir).as_posix() for p in saved_dir.rglob("*") if p.is_file()}
        rerun_files = {p.relative_to(rerun).as_posix() for p in rerun.rglob("*") if p.is_file()}
        # report.html is an export, not an engine output.
        saved_engine = sorted(f for f in saved_files if f != "report.html")
        all_names = sorted(set(saved_engine) | rerun_files)
        for name in all_names:
            a = saved_dir / name
            b = rerun / name
            compare[name] = {
                "saved": sha256_file(a) if a.is_file() else None,
                "rerun": sha256_file(b) if b.is_file() else None,
                "match": bool(a.is_file() and b.is_file() and sha256_file(a) == sha256_file(b)),
            }
    verification = {
        "schema": "pvdb-example-archive-verification/1",
        "checked_at": now_utc(),
        "engine_rerun_command": "python tools/analyze_jobs/engine.py --fasta src/web/site/examples/input/tmv_NC_001367.1.fasta --out <rerun> --title '%s' --date %s" % (ENGINE_TITLE, ENGINE_DATE),
        "engine_rerun_returncode": proc.returncode,
        "engine_rerun_stdout": proc.stdout.strip(),
        "engine_rerun_stderr": proc.stderr.strip()[:800],
        "engine_files_identical": bool(compare) and all(v["match"] for v in compare.values()),
        "engine_files": compare,
        "exports": export_results,
        "docs_manifest_present": (src / "manifest.json").is_file(),
    }
    write_json(dest / "verification.json", verification)

    arc.record(
        id="end_to_end_tmv",
        title="TMV end_to_end worked example (results + visualizations)",
        category="worked_example",
        description=("Deterministic Tobacco mosaic virus (NC_001367.1, 6,395 nt) end_to_end analysis: "
                     "classification, identity, six-frame ORFs, hosts/vectors, symptoms, quarantine, primers, "
                     "NJ phylogeny and evidence. Includes saved engine outputs, HTML/Markdown/CSV/TSV/JSON/SVG "
                     "exports, a fresh deterministic rerun with SHA-256 comparison, and rendered page captures."),
        source="src/web/site/examples/ + src/web/api_gateway/agent_runtime/export.py + tools/analyze_jobs/engine.py",
        paths=[dest],
        reproduce=("python scripts/build_examples.py --date 2026-12-17 && "
                   "cd src/web/api_gateway && python -m agent_runtime.export --input ../docs/examples/output/end_to_end/blocks.json "
                   "--format html --out ../docs/examples/output/end_to_end/report.html && "
                   "python scripts/archive_example_runs.py"),
        notes=("exported report.md/html/json include an exported_at timestamp; engine outputs are byte-identical "
               "to src/web/site/examples/output/end_to_end. report.html is not listed in src/web/site/examples/manifest.json."),
    )


def archive_evolution(arc: Archive) -> None:
    src_root = ROOT / "src/web/site" / "tools" / "evolution" / "examples"
    dest_root = arc.out / "evolution" / "examples"
    summary = []
    if src_root.is_dir():
        for job_dir in sorted(p for p in src_root.iterdir() if p.is_dir()):
            copy_tree(job_dir, dest_root / job_dir.name)
            job_json = job_dir / "job" / "job.json"
            info: Dict[str, Any] = {"job_id": job_dir.name, "files": 0}
            if job_json.is_file():
                try:
                    jd = json.loads(job_json.read_text(encoding="utf-8"))
                    for key in ("title", "n_seqs", "created", "finished", "status"):
                        if key in jd:
                            info[key] = jd[key]
                except ValueError:
                    pass
            results_dir = job_dir / "results"
            info["results"] = sorted(p.name for p in results_dir.rglob("*") if p.is_file())
            summary.append(info)
    write_json(arc.out / "evolution" / "index.json", {"generated_at": now_utc(), "examples": summary})
    arc.record(
        id="evolution_examples",
        title="Virus-Evolution archived example jobs (4 complete runs)",
        category="example_run",
        description=("Four archived Virus-Evolution jobs with full job inputs (aligned FASTA, metadata, dates, "
                     "states, trees, timetree) and result JSON files (mutation, variation, windows, phylogeo, "
                     "treetime, treetime_plot, nwk) for TSWV RNA-S, CMV RNA3, ToBRFV and PVY."),
        source="src/web/site/tools/evolution/examples/",
        paths=[arc.out / "evolution"],
        reproduce="Archived from finished jobs via tools/evolution_example_archive.py (server-side); copied verbatim here.",
        notes="Visual renderings of these jobs are captured under evolution/rendered/ when live capture is enabled.",
    )


def archive_docking(arc: Archive) -> None:
    dest = arc.out / "docking"
    copy_tree(ROOT / "src/web/site" / "docking" / "figures", dest / "figures")
    copy_tree(ROOT / "src/web/site" / "docking" / "demo", dest / "demo")
    copy_file(ROOT / "src/tools/docking" / "results" / "docking_results_20261116.tsv",
              dest / "docking_results_20261116.tsv")
    copy_file(ROOT / "src/tools/docking" / "results" / "batch_scores_7XCD.csv",
              dest / "batch_scores_7XCD.csv")
    arc.record(
        id="docking_examples",
        title="Docking example inputs, figures and results table",
        category="example_visualization",
        description=("Example receptor 7XCD with F27 / Berberine / AHK ligands, plus the precomputed docking "
                     "figures (affinity ranking, 2D interaction diagram, style composites) and result tables."),
        source="src/web/site/docking/figures/, src/web/site/docking/demo/, src/tools/docking/results/",
        paths=[dest],
    )


def archive_vgv_showcase(arc: Archive) -> None:
    dest = arc.out / "vgv_showcase"
    copy_tree(ROOT / "src/web/site" / "tools" / "vgv" / "showcase", dest)
    arc.record(
        id="vgv_showcase",
        title="VGV complete showcase (screenshots + page)",
        category="example_visualization",
        description=("Complete VGV showcase page with 15 example screenshots covering genome browser, "
                     "multiple alignment, phylogeny, evolution timeline, phylogeography, TreeTime plots and "
                     "migration map."),
        source="src/web/site/tools/vgv/showcase/",
        paths=[dest],
    )


def archive_saved_reports(arc: Archive) -> None:
    dest = arc.out / "saved_reports"
    names = [
        "saved-result.html", "review-example.html", "qa-study.html",
        "catalogue-check-20261218.json", "catalogue-source-20261218.json",
        "qa-study-20261218.json", "qa-study-20261218.csv",
        "compare-catalogue.js",
    ]
    copied = []
    for name in names:
        if copy_file(ROOT / "src/web/site" / "help" / name, dest / name):
            copied.append(name)
    if copy_file(ROOT / "src/web/site" / "api-demo.html", dest / "api-demo.html"):
        copied.append("api-demo.html")
    arc.record(
        id="saved_reports",
        title="Saved public report examples (catalogue check, QA study, review guide, API demo)",
        category="saved_report",
        description=("Static saved-report examples from the public help section: public file-link catalogue "
                     "check, 594-question paired QA study, review-flag interpretation guide and the static API demo."),
        source="src/web/site/help/ + src/web/site/api-demo.html",
        paths=[dest],
        notes="Copied files include: " + ", ".join(copied),
    )


def archive_agent_runtime(arc: Archive) -> None:
    dest = arc.out / "agent_runtime"
    files = [
        "e2e_chain_verify.json", "e2e_chain_verify.md", "e2e_tmv_report.html",
        "end_to_end_report_example.html", "end_to_end_report_example.md",
        "end_to_end_tree_example.svg",
        "agent_runtime_eval.json", "agent_runtime_eval.md",
        "agent_benchmark_results.json", "agent_benchmark_report.md",
        "agent_benchmark_agent_smoke.json", "agent_benchmark_agent_smoke.md",
        "agent_benchmark_smoke_remaining.json", "agent_benchmark_smoke_remaining.md",
    ]
    for name in files:
        copy_file(ROOT / "out" / name, dest / name)
    copy_tree(ROOT / "src/web/api_gateway" / "test_reports", dest / "mcp_test_reports")
    arc.record(
        id="agent_runtime_artifacts",
        title="Agent runtime / MCP verification, evaluation and export examples",
        category="verification_artifact",
        description=("Saved outputs from the E2E agent-chain verification (28/28 checks, TMV report HTML), "
                     "all export formats of the TMV result, agent runtime eval, agent benchmark smoke runs and "
                     "MCP tool example validation reports."),
        source="out/ + src/web/api_gateway/test_reports/",
        paths=[dest],
        reproduce="python scripts/verify_agent_chain.py (overwrites out/e2e_chain_verify.* and out/e2e_tmv_report.html)",
    )


def archive_tool_inputs(arc: Archive) -> None:
    dest = arc.out / "tool_examples"
    copy_tree(ROOT / "src/web/site" / "tools" / "phylo-marker" / "examples", dest / "phylo_marker" / "examples")
    copy_tree(ROOT / "src/web/site" / "scanfold" / "examples", dest / "virus_structure" / "scanfold_examples")
    copy_tree(ROOT / "src/web/site" / "virus-structure" / "examples", dest / "virus_structure" / "examples")
    copy_file(ROOT / "src/web/site" / "tools" / "vhir-app" / "example.fasta", dest / "vhir" / "example.fasta")
    copy_file(ROOT / "src/web/site" / "tools" / "vhir-app" / "example-genes.fasta", dest / "vhir" / "example-genes.fasta")
    copy_tree(ROOT / "src/web/site" / "tools" / "evolution" / "vendor" / "rhizaeon" / "examples",
              dest / "evolution_vendor" / "rhizaeon_examples")
    copy_file(ROOT / "src/db_builder/orf_annotation" / "static_data" / "examples.json", dest / "orfann" / "examples.json")
    copy_file(ROOT / "src/web/site" / "tools" / "walrus" / "app" / "samples_pvdb.js", dest / "walrus" / "samples_pvdb.js")
    copy_file(ROOT / "src/web/site" / "tools" / "walrus" / "app" / "samples.js", dest / "walrus" / "samples.js")
    arc.record(
        id="tool_example_inputs",
        title="Tool examples: inputs, results and visualizations",
        category="tool_examples",
        description=("Verified example inputs, run results, rendered visualizations and status.json for the 12 homepage "
                     "tools (Identify, Consensus, TaxaBLAST, ORFANN, NCBI-Submission, Virus Structure, Docking, miRNA, "
                     "SDT, Virus tree, Evolution, WALRUS), plus Phylo-marker/VHIR/Analyze extras and the 12-tool audit matrix."),
        source="src/web/site/tools/ + module static/template data + public example runs",
        paths=[dest],
    )


# ---------------------------------------------------------------------------
# Browser rendering helpers
# ---------------------------------------------------------------------------

LOCAL_CAPTURES = [
    ("end_to_end_tmv/rendered", "/examples/", "example_page", "#result section.panel"),
    ("end_to_end_tmv/rendered", "/examples/output/end_to_end/report.html", "standalone_report", "svg"),
    ("saved_reports/rendered", "/help/saved-result.html", "saved-result", None),
    ("saved_reports/rendered", "/help/qa-study.html", "qa-study", None),
    ("saved_reports/rendered", "/help/review-example.html", "review-example", None),
    ("docking/rendered", "/docking/", "docking_page", None),
]


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return


def _auto_scroll(page: Any, step: int = 800) -> None:
    try:
        height = int(page.evaluate("document.documentElement.scrollHeight") or 0)
    except Exception:
        height = 0
    y = 0
    while y < min(height, 40000):
        page.evaluate("(y) => window.scrollTo(0, y)", y)
        page.wait_for_timeout(120)
        y += step
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(250)


def _capture_page(page: Any, out_dir: Path, name: str, *,
                  wait_selector: Optional[str] = None, wait_ms: int = 1200,
                  full_page: bool = True, auto_scroll: bool = True) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    if wait_selector:
        try:
            page.wait_for_selector(wait_selector, timeout=30000)
        except Exception:
            pass
    page.wait_for_timeout(wait_ms)
    if auto_scroll:
        _auto_scroll(page)
    png = out_dir / (name + ".png")
    page.screenshot(path=str(png), full_page=full_page)
    html_path = out_dir / (name + ".html")
    html_path.write_text(page.content(), encoding="utf-8")
    txt_path = out_dir / (name + ".txt")
    try:
        txt_path.write_text(page.locator("body").inner_text(), encoding="utf-8")
    except Exception:
        txt_path.write_text("", encoding="utf-8")
    return {"png": png, "html": html_path, "txt": txt_path,
            "bytes": png.stat().st_size if png.is_file() else 0}


def capture_local(arc: Archive) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover
        arc.note_capture("local_static", False, "playwright unavailable: %s" % exc)
        return
    handler = functools.partial(_QuietHandler, directory=str(ROOT / "src/web/site"))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            for rel_dir, path, name, selector in LOCAL_CAPTURES:
                ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
                page = ctx.new_page()
                errs: List[str] = []
                page.on("pageerror", lambda e, buf=errs: buf.append(str(e)))
                try:
                    resp = page.goto("http://127.0.0.1:%d%s" % (port, path),
                                     wait_until="load", timeout=45000)
                    _capture_page(page, arc.out / rel_dir, name, wait_selector=selector,
                                  wait_ms=1200, auto_scroll=True)
                    arc.note_capture("local:" + path, True,
                                     "status=%s errors=%d" % (resp.status if resp else "?", len(errs)))
                except Exception as exc:
                    arc.note_capture("local:" + path, False, str(exc)[:300])
                finally:
                    ctx.close()
            browser.close()
    except Exception as exc:  # pragma: no cover
        arc.note_capture("local_static", False, str(exc)[:300])
    finally:
        srv.shutdown()
        srv.server_close()


def capture_live(arc: Archive, base: str) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover
        arc.note_capture("live", False, "playwright unavailable: %s" % exc)
        return
    base = base.rstrip("/")
    try:
        import requests
    except Exception:
        requests = None  # type: ignore

    def safe(name: str, fn: Any) -> None:
        t0 = time.time()
        try:
            detail = fn()
            arc.note_capture(name, True, "%s (%.1fs)" % (detail or "ok", time.time() - t0))
        except Exception as exc:
            arc.note_capture(name, False, ("%s (%.1fs)" % (str(exc)[:300], time.time() - t0)))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        def new_page() -> Any:
            ctx = browser.new_context(viewport={"width": 1440, "height": 1000},
                                      accept_downloads=True)
            return ctx, ctx.new_page()

        # --- evolution: 4 archived example jobs -------------------------
        evo_examples = [
            ("vgv_20261213_232307_bfe929e0", "4285515bc3ce"),
            ("vgv_20261213_234211_18771ee2", "3cc1163aac60"),
            ("vgv_20261213_185205_330f5618", "4d0422c3b188"),
            ("vgv_20261213_185205_06930ac9", "43d5d58f3901"),
        ]
        for job_id, species in evo_examples:
            def _evo(job_id=job_id, species=species):
                ctx, page = new_page()
                try:
                    url = ("%s/tools/evolution/app/index.html?species=%s&jobID=%s&step=result"
                           % (base, species, job_id))
                    page.goto(url, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(9000)
                    svgs = page.locator("svg").count()
                    info = _capture_page(page, arc.out / "evolution" / "rendered" / job_id,
                                         "result", wait_ms=1000, auto_scroll=True)
                    return "svgs=%d png=%d" % (svgs, info["bytes"])
                finally:
                    ctx.close()
            safe("live:evolution:" + job_id, _evo)

        def _evo_landing():
            ctx, page = new_page()
            try:
                page.goto("%s/tools/evolution/" % base, wait_until="load", timeout=60000)
                page.wait_for_timeout(1500)
                info = _capture_page(page, arc.out / "evolution" / "rendered", "landing",
                                     wait_selector="#exampleList .result-card", wait_ms=1000)
                return "png=%d" % info["bytes"]
            finally:
                ctx.close()
        safe("live:evolution:landing", _evo_landing)

        # --- VGV showcase ------------------------------------------------
        def _vgv():
            ctx, page = new_page()
            try:
                page.goto("%s/tools/vgv/showcase/" % base, wait_until="load", timeout=60000)
                page.wait_for_timeout(2500)
                info = _capture_page(page, arc.out / "vgv_showcase" / "rendered", "showcase",
                                     wait_ms=1500, auto_scroll=True)
                return "png=%d" % info["bytes"]
            finally:
                ctx.close()
        safe("live:vgv_showcase", _vgv)

        # --- docking page (examples + figures) ---------------------------
        def _docking():
            ctx, page = new_page()
            try:
                page.goto("%s/docking/" % base, wait_until="load", timeout=60000)
                page.wait_for_timeout(2000)
                info = _capture_page(page, arc.out / "docking" / "rendered", "docking_page",
                                     wait_ms=1000, auto_scroll=True)
                return "png=%d" % info["bytes"]
            finally:
                ctx.close()
        safe("live:docking_page", _docking)

        # --- SDT client-side example + downloads -------------------------
        def _sdt():
            ctx, page = new_page()
            try:
                page.goto("%s/tools/sdt/" % base, wait_until="load", timeout=60000)
                page.wait_for_timeout(1500)
                page.click("#loadExample")
                page.wait_for_timeout(600)
                page.click("#run")
                deadline = time.time() + 90
                ready = False
                while time.time() < deadline:
                    page.wait_for_timeout(1000)
                    if page.eval_on_selector("#dlTsv", "e => !e.disabled"):
                        ready = True
                        break
                    st = page.locator("#status").inner_text()
                    if "error" in st.lower() or "fail" in st.lower():
                        raise RuntimeError("SDT run failed: " + st[:200])
                if not ready:
                    raise RuntimeError("SDT run timed out: " + page.locator("#status").inner_text()[:200])
                out_dir = arc.out / "tool_examples" / "sdt"
                status_text = page.locator("#status").inner_text()
                info = _capture_page(page, out_dir / "rendered", "result",
                                     wait_ms=800, auto_scroll=True)
                downloads = []
                for btn in ("dlSdt", "dlMat", "dlCol", "dlTsv", "dlRepresentatives",
                            "dlPng", "dlSvg", "downloadAlignedFasta"):
                    loc = page.locator("#" + btn)
                    if loc.count() == 0:
                        continue
                    try:
                        if loc.is_disabled() or not loc.is_visible():
                            continue
                        with page.expect_download(timeout=20000) as dl_info:
                            loc.click()
                        dl = dl_info.value
                        fname = dl.suggested_filename or (btn + ".bin")
                        target = out_dir / "downloads" / fname
                        target.parent.mkdir(parents=True, exist_ok=True)
                        dl.save_as(str(target))
                        downloads.append({"button": btn, "file": rel_posix(target, arc.out),
                                          "bytes": target.stat().st_size})
                    except Exception as exc:
                        downloads.append({"button": btn, "error": str(exc)[:160]})
                write_json(out_dir / "downloads.json",
                           {"generated_at": now_utc(), "status": status_text, "downloads": downloads})
                return "status=%s files=%d" % (status_text[:80], len([d for d in downloads if "file" in d]))
            finally:
                ctx.close()
        safe("live:sdt_example", _sdt)

        # --- ScanFold examples (Virus Structure page) --------------------
        def _scanfold():
            ctx, page = new_page()
            try:
                page.goto("%s/virus-structure/" % base, wait_until="load", timeout=60000)
                page.wait_for_timeout(2000)
                n = page.locator(".exbtn").count()
                if n == 0:
                    raise RuntimeError("no .exbtn on /virus-structure/")
                out_dir = arc.out / "tool_examples" / "virus_structure" / "scanfold"
                results = []
                for i in range(n):
                    label = page.locator(".exbtn").nth(i).inner_text().strip()
                    slug = "".join(c if c.isalnum() else "_" for c in label).strip("_")[:40] or ("example_%d" % i)
                    page.locator(".exbtn").nth(i).click()
                    page.wait_for_timeout(600)
                    payload = page.eval_on_selector("#seqin", "e => e.value")
                    with page.expect_response(
                        lambda r: "/api/scanfold" in r.url and r.request.method == "POST",
                        timeout=180000,
                    ) as ri:
                        page.click("#runbtn")
                    resp = ri.value
                    try:
                        body = resp.json()
                    except Exception:
                        body = {"status": resp.status, "text": resp.text()[:10000]}
                    ex_dir = out_dir / slug
                    write_text(ex_dir / "request_fasta.txt", payload)
                    write_json(ex_dir / "response.json", body)
                    page.wait_for_timeout(1200)
                    _capture_page(page, ex_dir / "rendered", "result", wait_ms=800, auto_scroll=True)
                    # also capture the RNA pane element if visible
                    try:
                        pane = page.locator("#pane-rna")
                        if pane.count() and pane.is_visible():
                            pane.screenshot(path=str(ex_dir / "rendered" / "rna_pane.png"))
                    except Exception:
                        pass
                    results.append({"label": label, "slug": slug,
                                    "http": resp.status,
                                    "response_file": rel_posix(ex_dir / "response.json", arc.out)})
                write_json(out_dir / "index.json",
                           {"generated_at": now_utc(), "examples": results})
                return "examples=%d" % len(results)
            finally:
                ctx.close()
        safe("live:scanfold_examples", _scanfold)

        # --- phylo-marker example jobs -----------------------------------
        def _phylo_marker():
            if requests is None:
                raise RuntimeError("requests unavailable")
            out_dir = arc.out / "tool_examples" / "phylo_marker" / "runs"
            payload_js = """() => ({
                fasta: document.querySelector('#seqInput').value,
                family: document.querySelector('#familySelect').value,
                genus: document.querySelector('#familySelect').value === 'auto' ? '' : document.querySelector('#genusSelect').value,
                markers: Array.from(document.querySelectorAll('#markerList input[type=checkbox]:checked')).map(e => e.value),
                input_type: document.querySelector('#inputType').value,
                concat_mode: document.querySelector('#concatMode').value,
                trim: document.querySelector('#trimMode').value,
                tree_method: document.querySelector('#treeMethod').value,
                min_len: Number(document.querySelector('#minLen').value || 500),
                min_orf_aa: Number(document.querySelector('#minOrf').value || 60),
                mcov: Number(document.querySelector('#mcov').value || 50),
                mpident: Number(document.querySelector('#mpident').value || 25),
                max_refs: Number(document.querySelector('#maxRefs').value || 60)
            })"""
            results = []
            for btn, name in (("#loadTmv", "tmv"), ("#loadCsmv", "csmv"), ("#loadTbsv", "tbsv")):
                ctx, page = new_page()
                try:
                    page.goto("%s/tools/phylo-marker/" % base, wait_until="load", timeout=60000)
                    page.wait_for_timeout(2500)
                    if page.locator(btn).count() == 0:
                        results.append({"example": name, "error": "example button missing"})
                        continue
                    page.click(btn)
                    page.wait_for_timeout(1500)
                    payload = page.evaluate(payload_js)
                    ctx.close()
                    ctx = None
                    r = requests.post("%s/tools/phylo-marker/api/jobs" % base, json=payload, timeout=30)
                    if r.status_code not in (200, 202):
                        results.append({"example": name, "error": "submit HTTP %s: %s" % (r.status_code, r.text[:200])})
                        continue
                    job_id = (r.json() or {}).get("job_id")
                    if not job_id:
                        results.append({"example": name, "error": "no job_id in submit response"})
                        continue
                    deadline = time.time() + 300
                    result_payload = None
                    status_doc: Dict[str, Any] = {}
                    while time.time() < deadline:
                        time.sleep(2)
                        try:
                            sr = requests.get("%s/tools/phylo-marker/api/jobs/%s" % (base, job_id), timeout=20)
                            if sr.status_code != 200:
                                continue  # transient 502s: keep polling
                            status_doc = sr.json()
                        except Exception:
                            continue
                        if status_doc.get("status") == "complete":
                            rr = requests.get("%s/tools/phylo-marker/api/jobs/%s/result" % (base, job_id), timeout=90)
                            if rr.ok:
                                result_payload = rr.json()
                            break
                        if status_doc.get("status") == "error":
                            break
                    ex_dir = out_dir / name
                    status = status_doc.get("status") or "timeout"
                    if result_payload is not None:
                        write_json(ex_dir / "result.json", result_payload)
                        err = ex_dir / "result_error.json"
                        if err.exists():
                            err.unlink()
                        try:
                            zr = requests.get("%s/tools/phylo-marker/api/jobs/%s/download.zip" % (base, job_id), timeout=120)
                            if zr.ok and len(zr.content) < 64 * 1024 * 1024:
                                zp = ex_dir / "download.zip"
                                zp.parent.mkdir(parents=True, exist_ok=True)
                                zp.write_bytes(zr.content)
                        except Exception:
                            pass
                    else:
                        write_json(ex_dir / "result_error.json",
                                   {"status": status, "job_id": job_id, "detail": status_doc})
                    # Render the result (or error) page at ?jobID=...
                    ctx2, page2 = new_page()
                    try:
                        page2.goto("%s/tools/phylo-marker/?jobID=%s" % (base, job_id),
                                   wait_until="load", timeout=60000)
                        try:
                            page2.wait_for_selector("#resultBody:not(.hidden)", timeout=45000)
                        except Exception:
                            pass
                        page2.wait_for_timeout(1500)
                        _capture_page(page2, ex_dir / "rendered", "result", wait_ms=800, auto_scroll=True)
                    finally:
                        ctx2.close()
                    results.append({
                        "example": name, "job_id": job_id, "status": status,
                        "result_file": rel_posix(ex_dir / "result.json", arc.out) if result_payload is not None else None,
                        "error": None if result_payload is not None else status_doc.get("error"),
                    })
                except Exception as exc:
                    results.append({"example": name, "error": str(exc)[:240]})
                finally:
                    if ctx is not None:
                        try:
                            ctx.close()
                        except Exception:
                            pass
            write_json(out_dir / "index.json", {"generated_at": now_utc(), "runs": results})
            ok = sum(1 for r in results if r.get("result_file"))
            return "runs=%d with_result=%d" % (len(results), ok)
        safe("live:phylo_marker_examples", _phylo_marker)

        # --- Phylogeny demo (client-side) --------------------------------
        def _phylo_demo():
            ctx, page = new_page()
            try:
                page.goto("%s/tools/phylo/" % base, wait_until="load", timeout=60000)
                page.wait_for_timeout(1500)
                page.click("#loadDemo")
                page.wait_for_timeout(4500)
                info = _capture_page(page, arc.out / "tool_examples" / "phylo" / "rendered", "demo",
                                     wait_ms=1000, auto_scroll=False)
                return "png=%d" % info["bytes"]
            finally:
                ctx.close()
        safe("live:phylo_demo", _phylo_demo)

        # --- VHIR primer example -----------------------------------------
        def _vhir():
            ctx, page = new_page()
            try:
                page.goto("%s/tools/vhir-app/" % base, wait_until="load", timeout=60000)
                page.wait_for_timeout(1500)
                page.click("#example")
                page.wait_for_timeout(1200)
                page.click("#run")
                deadline = time.time() + 240
                last = ""
                while time.time() < deadline:
                    page.wait_for_timeout(2000)
                    try:
                        last = page.locator("#verdict").inner_text()
                    except Exception:
                        last = ""
                    if last and "Working on it" not in last and "will appear here" not in last:
                        break
                    err = page.locator("#form-error")
                    if err.count() and err.is_visible() and err.inner_text().strip():
                        last = "ERROR: " + err.inner_text()
                        break
                out_dir = arc.out / "tool_examples" / "vhir" / "rendered"
                info = _capture_page(page, out_dir, "example", wait_ms=800, auto_scroll=True)
                write_json(arc.out / "tool_examples" / "vhir" / "status.json",
                           {"generated_at": now_utc(), "verdict": last, "png_bytes": info["bytes"]})
                return "verdict=%s" % last[:100].replace("\n", " ")
            finally:
                ctx.close()
        safe("live:vhir_example", _vhir)

        # --- Analyze workbench loaded example ----------------------------
        def _analyze():
            ctx, page = new_page()
            try:
                page.goto("%s/analyze/" % base, wait_until="load", timeout=60000)
                page.wait_for_timeout(1200)
                page.click("#load-example")
                page.wait_for_timeout(1800)
                info = _capture_page(page, arc.out / "tool_examples" / "analyze" / "rendered", "example_loaded",
                                     wait_ms=600, auto_scroll=False)
                return "png=%d" % info["bytes"]
            finally:
                ctx.close()
        safe("live:analyze_example_loaded", _analyze)

        # --- WALRUS / ORFANN landing example views -----------------------
        def _landing(path: str, rel_name: str, selector: Optional[str] = None) -> Any:
            def _run() -> str:
                ctx, page = new_page()
                try:
                    page.goto(base + path, wait_until="load", timeout=60000)
                    page.wait_for_timeout(2200)
                    info = _capture_page(page, arc.out / "tool_examples" / rel_name / "rendered",
                                         "page", wait_selector=selector, wait_ms=800, auto_scroll=True)
                    return "png=%d" % info["bytes"]
                finally:
                    ctx.close()
            return _run

        safe("live:walrus_page", _landing("/tools/walrus/", "walrus"))
        safe("live:orfann_page", _landing("/orfann/", "orfann"))

        browser.close()


# ---------------------------------------------------------------------------
# Gallery + README
# ---------------------------------------------------------------------------

def _img(path: Path, alt: str, out: Path, width: str = "100%") -> str:
    if not path.is_file():
        return ""
    rel = quote(rel_posix(path, out))
    return '<img src="%s" alt="%s" loading="lazy" style="width:%s;border:1px solid #dce5dd;border-radius:10px">' % (
        rel, html.escape(alt), width)


def _link(path: Path, label: str, out: Path) -> str:
    if not path.exists():
        return ""
    rel = quote(rel_posix(path, out))
    return '<a href="%s">%s</a>' % (rel, html.escape(label))


def write_gallery(arc: Archive, data_version: str) -> None:
    out = arc.out

    def card(title: str, body: str) -> str:
        return '<section class="card"><h2>%s</h2>%s</section>' % (html.escape(title), body)

    cards: List[str] = []

    # End-to-end TMV
    e = out / "end_to_end_tmv"
    body = [
        '<p>烟草花叶病毒 NC_001367.1（6,395 nt）确定性 end_to_end 示例：分类、identity、六框 ORF、宿主/媒介、'
        '症状、检疫、引物、NJ 进化树与证据溯源。</p>',
        _img(e / "rendered" / "example_page.png", "TMV end_to_end example page", out),
        '<p class="links">' + " · ".join(filter(None, [
            _link(e / "rendered" / "example_page.png", "示例页截图", out),
            _link(e / "rendered" / "standalone_report.png", "独立报告截图", out),
            _link(e / "exports" / "report.html", "HTML 报告", out),
            _link(e / "exports" / "report.md", "Markdown", out),
            _link(e / "exports" / "report.csv", "CSV", out),
            _link(e / "exports" / "report.tsv", "TSV", out),
            _link(e / "exports" / "report.json", "JSON", out),
            _link(e / "exports" / "tree.svg", "进化树 SVG", out),
            _link(e / "engine_output" / "blocks.json", "blocks.json", out),
            _link(e / "engine_output" / "summary.tsv", "summary.tsv", out),
            _link(e / "verification.json", "rerun 校验", out),
        ])) + "</p>",
    ]
    cards.append(card("1 · TMV end_to_end 示例（结果 + 可视化）", "".join(body)))

    # Evolution
    evo_root = out / "evolution"
    evo_cards = []
    for job_dir in sorted((evo_root / "examples").glob("*")) if (evo_root / "examples").is_dir() else []:
        jid = job_dir.name
        title = jid
        jj = job_dir / "job" / "job.json"
        if jj.is_file():
            try:
                title = json.loads(jj.read_text(encoding="utf-8")).get("title") or jid
            except ValueError:
                pass
        shot = evo_root / "rendered" / jid / "result.png"
        links = " · ".join(filter(None, [
            _link(shot, "结果页截图", out),
            _link(evo_root / "rendered" / jid / "result.html", "渲染 DOM", out),
            _link(job_dir / "job" / "tree.nwk", "tree.nwk", out),
            _link(job_dir / "job" / "timetree.nwk", "timetree.nwk", out),
            _link(job_dir / "results" / (jid + ".variation.json"), "variation.json", out),
            _link(job_dir / "results" / (jid + ".mutation.json"), "mutation.json", out),
            _link(job_dir / "results" / (jid + ".treetime.json"), "treetime.json", out),
            _link(job_dir / "results" / (jid + ".phylogeo.json"), "phylogeo.json", out),
        ]))
        evo_cards.append('<div class="subcard"><h3>%s</h3>%s<p class="links">%s</p></div>' % (
            html.escape(title), _img(shot, title, out), links))
    landing = evo_root / "rendered" / "landing.png"
    if landing.is_file():
        evo_cards.insert(0, '<p>%s</p>%s' % (
            " · ".join(filter(None, [_link(landing, "示例列表页截图", out)])),
            _img(landing, "Evolution examples landing", out)))
    if not evo_cards:
        evo_cards.append("<p>示例任务文件已归档在 <code>evolution/examples/</code>。</p>")
    cards.append(card("2 · Virus-Evolution 示例任务（4 个完整运行）", "".join(evo_cards)))

    # Docking
    dock = out / "docking"
    figs = []
    for p in sorted((dock / "figures").glob("*")) if (dock / "figures").is_dir() else []:
        if p.suffix.lower() in (".png", ".svg", ".jpg"):
            figs.append('<div class="subcard"><h3>%s</h3>%s<p>%s</p></div>' % (
                html.escape(p.name), _img(p, p.name, out),
                _link(p, "打开原图", out)))
    dock_body = '<p>7XCD 受体 + F27 / Berberine / AHK 配体示例输入、示例图与结果表（docking_results_20261116.tsv）。</p>'
    if (dock / "rendered" / "docking_page.png").is_file():
        dock_body += _img(dock / "rendered" / "docking_page.png", "Docking page", out)
    dock_body += '<p class="links">' + " · ".join(filter(None, [
        _link(dock / "docking_results_20261116.tsv", "docking_results_20261116.tsv", out),
        _link(dock / "batch_scores_7XCD.csv", "batch_scores_7XCD.csv", out),
        _link(dock / "rendered" / "docking_page.png", "页面截图", out),
    ])) + "</p><div class=\"grid\">" + "".join(figs) + "</div>"
    cards.append(card("3 · Docking 示例（输入、结果表与图）", dock_body))

    # VGV showcase
    vgv = out / "vgv_showcase"
    imgs = []
    for p in sorted((vgv / "img").glob("*")) if (vgv / "img").is_dir() else []:
        imgs.append('<div class="subcard"><h3>%s</h3>%s</div>' % (
            html.escape(p.name), _img(p, p.name, out)))
    cards.append(card("4 · VGV Complete Showcase（15 张示例截图）",
                      '<p>%s</p><div class="grid">%s</div>' % (
                          " · ".join(filter(None, [
                              _link(vgv / "rendered" / "showcase.png", "showcase 截图", out),
                              _link(vgv / "index.html", "showcase 页面副本", out),
                          ])),
                          "".join(imgs))))

    # Saved reports
    sr = out / "saved_reports"
    sr_shots = []
    for name in ("saved-result", "qa-study", "review-example"):
        p = sr / "rendered" / (name + ".png")
        if p.is_file():
            sr_shots.append('<div class="subcard"><h3>%s</h3>%s<p>%s</p></div>' % (
                html.escape(name), _img(p, name, out), _link(p, "打开截图", out)))
    cards.append(card("5 · 已保存的公开报告示例（核查示例 / QA 研究 / 证据解读）",
                      '<p class="links">%s</p><div class="grid">%s</div>' % (
                          " · ".join(filter(None, [
                              _link(sr / "saved-result.html", "saved-result.html", out),
                              _link(sr / "qa-study.html", "qa-study.html", out),
                              _link(sr / "review-example.html", "review-example.html", out),
                              _link(sr / "api-demo.html", "api-demo.html", out),
                              _link(sr / "qa-study-20261218.csv", "qa-study CSV", out),
                          ])),
                          "".join(sr_shots))))

    # Agent runtime artifacts
    ar = out / "agent_runtime"
    ar_links = " · ".join(filter(None, [
        _link(ar / "e2e_chain_verify.md", "E2E 链路验证 28/28 (MD)", out),
        _link(ar / "e2e_chain_verify.json", "E2E JSON", out),
        _link(ar / "e2e_tmv_report.html", "E2E TMV 报告 HTML", out),
        _link(ar / "end_to_end_report_example.html", "导出报告示例 HTML", out),
        _link(ar / "end_to_end_report_example.md", "导出报告示例 MD", out),
        _link(ar / "end_to_end_tree_example.svg", "导出树 SVG", out),
        _link(ar / "agent_runtime_eval.md", "Agent runtime eval", out),
        _link(ar / "agent_benchmark_report.md", "Agent benchmark report", out),
        _link(ar / "mcp_test_reports" / "MCP_TOOLS_TEST_SUMMARY_20261208.md", "MCP 工具测试摘要", out),
    ]))
    cards.append(card("6 · Agent Runtime / MCP 验证与导出示例", '<p class="links">%s</p>' % ar_links))

    # Tool examples: 12 homepage tools audit matrix + dedicated cards
    te = out / "tool_examples"
    matrix_path = te / "_audit" / "tool_examples_matrix.json"
    matrix: Dict[str, Any] = {}
    if matrix_path.is_file():
        try:
            matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
        except ValueError:
            matrix = {}
    rows = matrix.get("matrix") or []
    summary = matrix.get("summary") or {}
    slug_map = {
        "Virus-Identify": "identify",
        "Virus Consensus": "consensus",
        "Virus Classified": "taxablast",
        "Virus Annotation": "orfann",
        "Virus-Submission": "ncbisub",
        "Virus Structure": "virus_structure",
        "Virus-Docking": "docking",
        "Virus-miRNA": "mirna",
        "Virus SDT": "sdt",
        "Virus tree": "phylo",
        "Virus-Evolution": "evolution",
        "Virus-Genetics": "walrus",
    }
    shot_map = {
        "identify": [("rendered/live_tmv_result.png", "TMV 鉴定结果")],
        "consensus": [("rendered/reads_result.png", "Reads 模式结果"),
                      ("rendered/contigs_result.png", "Contigs 模式结果")],
        "taxablast": [("rendered/live_job.png", "TaxaBLAST 结果页")],
        "orfann": [("rendered/job_j20261218_163740_e04701.png", "ORF 注释结果"),
                   ("rendered/home_example_loaded.png", "示例载入")],
        "ncbisub": [("rendered/package.png", "GenBank 提交包"),
                    ("rendered/ledger.png", "提交台账")],
        "virus_structure": [("homology_7xcd_chain_a/protein_result.png", "7XCD 同源建模结果"),
                            ("scanfold/PSTVd_361_nt/rendered/result.png", "ScanFold 结果")],
        "docking": [("live_wasm_7xcd_f27/result.png", "WASM 对接结果"),
                    ("live_run_7xcd_f27/result.png", "服务端对接任务")],
        "mirna": [("rendered/mirna_targets.png", "miRNA targets"),
                  ("rendered/mirna_antiviral.png", "CMV esiRNA 示例")],
        "sdt": [("rendered/result.png", "SDT 矩阵"),
                ("local_browser/codon_mode/result.png", "Codon 模式")],
        "phylo": [("rendered/demo.png", "Demo 树"),
                  ("local_browser/build_workflow/result.png", "Build workflow 结果")],
        "evolution": [("rendered/vgv_20261213_232307_bfe929e0/tree.png", "ToBRFV Dynamics"),
                      ("rendered/vgv_20261213_232307_bfe929e0/annotation.png", "Annotation")],
        "walrus": [("rendered/walrus_stage0.png", "WALRUS Stage 0"),
                   ("rendered/walrus_full_report.png", "全流程报告")],
    }
    tool_cards = []
    matrix_rows = []
    for t in rows:
        name = t.get("tool") or ""
        route = t.get("route") or ""
        slug = slug_map.get(name, "")
        base_dir = te / slug if slug else None
        gaps = t.get("gaps") or []
        if isinstance(gaps, str):
            gaps = [gaps]
        gap_text = "; ".join(str(g) for g in gaps)
        matrix_rows.append(
            "<tr><td><b>%s</b><br><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                html.escape(name), html.escape(route),
                html.escape(str(t.get("bundled_example_in_ui"))),
                html.escape(str(t.get("example_input_exists"))),
                html.escape(str(t.get("example_result_saved"))),
                html.escape(str(t.get("visualization_saved"))),
                html.escape(gap_text[:180] + ("…" if len(gap_text) > 180 else "")),
            ))
        if base_dir is None or not base_dir.exists():
            continue
        bits = []
        for rel, caption in shot_map.get(slug, []):
            p = base_dir / rel
            if p.is_file():
                bits.append('<p class="shotcap">%s</p>%s<p class="links">%s</p>' % (
                    html.escape(caption), _img(p, caption, out), _link(p, "打开截图", out)))
        if not bits:
            for p in sorted(base_dir.rglob("*.png"))[:2]:
                bits.append(_img(p, name, out))
                bits.append('<p class="links">%s</p>' % _link(p, "打开截图", out))
        links = []
        st = base_dir / "status.json"
        if st.is_file():
            links.append(_link(st, "status.json", out))
        # key non-input artifacts only (keep the card readable)
        picked = []
        for pat in ("*.json", "*.tsv", "*.csv", "*.svg", "*.nwk", "*.fasta", "*.fa"):
            for p in sorted(base_dir.rglob(pat)):
                if p.name in ("manifest.json", "index.json"):
                    continue
                if any(part in ("inputs", "downloads", "runs", "local_browser", "demo_inputs") for part in p.parts):
                    continue
                picked.append(p)
        for p in picked[:10]:
            links.append(_link(p, rel_posix(p, base_dir), out))
        tool_cards.append('<div class="subcard"><h3>%s <small><code>%s</code></small></h3>%s<p class="links">%s</p></div>' % (
            html.escape(name), html.escape(route), "".join(bits), " · ".join(links[:14])))

    if rows:
        matrix_links = " · ".join(filter(None, [
            _link(matrix_path, "matrix.json", out),
            _link(te / "_audit" / "tool_examples_matrix.md", "matrix.md", out),
            _link(te / "_audit" / "fixes_20261218.md", "fixes_20261218.md", out),
            _link(te / "_audit" / "deployment_20261218.md", "deployment_20261218.md", out),
            _link(te / "_audit" / "export_support_matrix.md", "export_support_matrix.md", out),
            _link(te / "_audit" / "export_support_matrix.json", "export_support_matrix.json", out),
            _link(te / "_audit" / "exports_20261218.md", "exports_20261218.md", out),
            _link(te / "_audit" / "live_probe.json", "live_probe.json", out),
        ]))
        summary_html = (
            '<p class="note" style="font-size:12.5px;color:#3d4f45">12 个主页工具检查汇总：live 可访问 200 '
            '<b>%s/12</b> · 示例输入 <b>%s/12</b> · 结果已保存 <b>%s/12</b> · 可视化已保存 <b>%s/12</b> · '
            '无 UI 内置示例：<b>%s</b></p>'
            '<div style="overflow-x:auto"><table style="width:100%%;border-collapse:collapse;font-size:12px">'
            '<thead><tr><th>工具 / 路由</th><th>UI 示例</th><th>输入</th><th>结果</th><th>可视化</th><th>缺口</th></tr></thead>'
            '<tbody>%s</tbody></table></div>'
            % (
                html.escape(str(summary.get("live_reachable_200", "?"))),
                html.escape(str(summary.get("example_input_exists", "?"))),
                html.escape(str(summary.get("example_result_saved", "?"))),
                html.escape(str(summary.get("visualization_saved", "?"))),
                html.escape(", ".join(summary.get("tools_without_bundled_ui_example") or []) or "—"),
                "".join(matrix_rows),
            )
        )
        cards.append(card("7 · 12 个主页工具：示例输入 / 结果 / 可视化检查",
                          summary_html + '<p class="links">审计：' + matrix_links + '</p>'
                          + '<div class="grid">' + "".join(tool_cards) + '</div>'))

    # Real exported result / visualization files (downloadable, not screenshots)
    export_cards = []
    for tname, slug in slug_map.items():
        edir = te / slug / "exports"
        if not edir.is_dir():
            continue
        files = sorted(p for p in edir.rglob("*") if p.is_file() and p.name != "export_manifest.json")
        if not files:
            continue
        links = []
        thumbs = []
        for p in files:
            label = rel_posix(p, edir)
            links.append(_link(p, label, out))
            if p.suffix.lower() in (".png", ".svg") and len(thumbs) < 2:
                thumbs.append(_img(p, label, out, width="220px"))
        mlink = _link(edir / "export_manifest.json", "export_manifest.json", out)
        preview = " · ".join(links[:12])
        more = ""
        if len(links) > 12:
            more = ('<details style="margin-top:4px"><summary>其余 %d 个文件（点击展开全部下载链接）</summary>'
                    '<div class="links">%s</div></details>' % (len(links) - 12, " · ".join(links[12:])))
        export_cards.append(
            '<div class="subcard"><h3>%s <small><code>%s</code></small></h3>'
            '<div class="links">%s</div>%s%s<p class="links">%s · %s</p></div>' % (
                html.escape(tname), html.escape(str(len(files) + 1) + " files"),
                preview, "".join(thumbs), more,
                _link(edir, "exports/", out), mlink))
    if export_cards:
        cards.append(card("8 · 示例结果与可视化导出物（可下载文件，非截图）",
                          '<p>以下为各工具实际导出/下载的结果数据与可视化文件；'
                          '截图仍保留在对应工具目录下仅作页面记录。每个工具的完整文件清单见其 '
                          '<code>export_manifest.json</code>，能力审计见 '
                          '<a href="tool_examples/_audit/export_support_matrix.md">export_support_matrix.md</a>。</p>'
                          '<div class="grid">%s</div>' % "".join(export_cards)))

    # Legacy / extra tool examples not in the 12-card homepage list
    legacy_cards = []
    for title, rel in (
        ("Phylo-marker 示例（TMV/CSMV/TBSV）", "phylo_marker"),
        ("VHIR 引物设计示例", "vhir"),
        ("Analyze 工作台载入示例", "analyze"),
    ):
        base_dir = te / rel
        if not base_dir.exists():
            continue
        bits = []
        for p in sorted(base_dir.rglob("result.png")) + sorted(base_dir.rglob("page.png")):
            bits.append(_img(p, title, out))
            bits.append('<p class="links">%s</p>' % _link(p, "打开截图", out))
        legacy_cards.append('<div class="subcard"><h3>%s</h3>%s</div>' % (
            html.escape(title), "".join(bits)))
    if legacy_cards:
        cards.append(card("9 · 其他历史示例运行与可视化", '<div class="grid">%s</div>' % "".join(legacy_cards)))

    # Tool inputs
    ti = te
    input_links = []
    for p in sorted(ti.rglob("*")) if ti.is_dir() else []:
        if p.is_file() and p.suffix.lower() in (".fa", ".fasta", ".json", ".js") and "rendered" not in p.parts and "downloads" not in p.parts and "runs" not in p.parts:
            input_links.append(_link(p, rel_posix(p, ti), out))
    cards.append(card("10 · 其他工具示例输入文件", '<p class="links">%s</p>' % " · ".join(input_links[:120])))

    link_manifest = _link(out / "manifest.json", "manifest.json", out)
    link_checksums = _link(out / "checksums.sha256", "checksums.sha256", out)
    page = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PVDP 示例运行与可视化本地存档</title>
<style>
:root{--bg:#f4f7f4;--card:#fff;--ink:#12261c;--body:#3d4f45;--muted:#6b7f75;--green:#1f6b4a;--line:#dce5dd}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;line-height:1.6}
header{background:linear-gradient(135deg,#0e3b53,#134e6f 48%,#1f6b4a);color:#fff;padding:30px 24px}
header h1{margin:0 0 8px;font-size:26px}
header p{margin:4px 0;color:rgba(255,255,255,.86);font-size:13.5px}
main{max-width:1180px;margin:0 auto;padding:22px 20px 50px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin:0 0 18px}
.card h2{margin:0 0 10px;font-size:17px;color:#134e6f}
.card h3{margin:8px 0 6px;font-size:14px;color:#134e6f}
p{font-size:13px;color:var(--body)}
.links{font-size:12.5px;line-height:1.9;word-break:break-word}
a{color:var(--green);text-decoration:none}
a:hover{text-decoration:underline}
img{display:block;max-width:100%;height:auto;margin:6px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.subcard{border:1px solid var(--line);border-radius:10px;padding:10px 12px;background:#fbfdfb}
code{font-family:ui-monospace,Consolas,monospace;background:#eef4ef;padding:1px 5px;border-radius:4px}
footer{font-size:12px;color:var(--muted);margin-top:20px}
</style>
</head>
<body>
<header>
  <h1>PVDP 示例运行与可视化 — 本地存档</h1>
  <p>数据版本 __DATA_VERSION__ · 生成时间 __GENERATED_AT__ · 归档目录 <code>out/example_runs/</code></p>
  <p>所有示例运行结果、导出报告、渲染截图与 DOM 快照均保留在本地；原始生成链路与校验值见 manifest.json / checksums.sha256。</p>
</header>
<main>
__CARDS__
<p class="links">查看：__LINK_MANIFEST__ · __LINK_CHECKSUMS__</p>
<footer>本页为本地画廊，仅用于保存与查看示例结果；图像基于本地/公开页面的渲染快照，数据版本以各 manifest 为准。</footer>
</main>
</body>
</html>
"""
    page = (page
            .replace("__DATA_VERSION__", html.escape(data_version))
            .replace("__GENERATED_AT__", html.escape(now_utc()))
            .replace("__CARDS__", "\n".join(cards))
            .replace("__LINK_MANIFEST__", link_manifest)
            .replace("__LINK_CHECKSUMS__", link_checksums))
    write_text(out / "index.html", page)


def _yn(v: Any) -> str:
    return "yes" if v is True else ("no" if v is False else str(v if v is not None else "?"))


def write_readme(arc: Archive, manifest: Dict[str, Any]) -> None:
    counts: Dict[str, int] = {}
    for e in arc.entries:
        counts[e["category"]] = counts.get(e["category"], 0) + 1
    lines = [
        "# 示例运行结果与可视化本地存档",
        "",
        "- 生成时间: %s" % manifest["generated_at"],
        "- 数据版本: %s" % (manifest["data_version"] or "unknown"),
        "- 条目数: %d" % len(arc.entries),
        "- 打开画廊: [index.html](index.html)",
        "- 文件清单与 SHA-256: [manifest.json](manifest.json) · [checksums.sha256](checksums.sha256)",
        "",
        "本目录由 `python scripts/archive_example_runs.py` 生成，用于把全仓示例运行的结果、导出报告、",
        "可视化截图和渲染 DOM 快照集中保留在本地。原始仓库文件未被迁移；复制的产物保留各自来源目录结构。",
        "",
        "## 内容概览",
        "",
        "| 目录 | 内容 |",
        "|---|---|",
        "| `end_to_end_tmv/` | TMV \"NC_001367.1\" end_to_end 示例的输入、引擎输出（`blocks.json` 等）、6 种导出格式、确定性重跑对比 `verification.json`、示例页与独立报告的截图/DOM |",
        "| `evolution/` | 4 个已归档 Virus-Evolution 示例任务（TSWV RNA-S、CMV RNA3、ToBRFV、PVY）的 job + results 文件，及结果页截图/DOM |",
        "| `docking/` | 7XCD 示例受体/配体、示例图（affinity ranking、2D interaction、style composites）、结果表 |",
        "| `vgv_showcase/` | VGV 完整示例页与 15 张示例截图（含渲染页面截图） |",
        "| `saved_reports/` | 公开“核查示例”页面、594 题 QA 研究、证据解读示例与 `api-demo.html` 及其渲染截图 |",
        "| `agent_runtime/` | E2E 链路验证（28/28）产物与 TMV 报告 HTML、导出示例（HTML/MD/SVG）、agent runtime eval、benchmark smoke、MCP 工具测试报告 |",
        "| `tool_examples/` | 12 个主页工具的示例输入、运行结果与可视化（Identify、Consensus、TaxaBLAST、ORFANN、NCBI-Submission、Virus Structure、Docking、miRNA、SDT、Virus tree、Evolution、WALRUS），以及 Phylo-marker、VHIR、Analyze 等历史示例；每个工具含 `status.json`，总审计见 `tool_examples/_audit/tool_examples_matrix.{json,md}` |",
        "",
    ]
    matrix_path = arc.out / "tool_examples" / "_audit" / "tool_examples_matrix.json"
    if matrix_path.is_file():
        try:
            mx = json.loads(matrix_path.read_text(encoding="utf-8"))
        except ValueError:
            mx = {}
        lines.extend([
            "## 12 个主页工具示例检查结果",
            "",
        ])
        ms = mx.get("summary") or {}
        lines.append("- live 200: %s/12 · UI 内置示例: %s/12 · 示例输入: %s/12 · 结果已保存: %s/12 · 可视化已保存: %s/12" % (
            ms.get("live_reachable_200", "?"), ms.get("bundled_example_in_ui", "?"),
            ms.get("example_input_exists", "?"), ms.get("example_result_saved", "?"),
            ms.get("visualization_saved", "?")))
        lines.append("- 无 UI 内置示例：%s" % (", ".join(ms.get("tools_without_bundled_ui_example") or []) or "—"))
        lines.extend([
            "",
            "| 工具 | 路由 | UI 示例 | 输入 | 结果 | 可视化 |",
            "|---|---|---|---|---|---|",
        ])
        for t in (mx.get("matrix") or []):
            lines.append("| %s | `%s` | %s | %s | %s | %s |" % (
                t.get("tool", ""), t.get("route", ""),
                _yn(t.get("bundled_example_in_ui")), _yn(t.get("example_input_exists")),
                _yn(t.get("example_result_saved")), _yn(t.get("visualization_saved"))))
        lines.extend([
            "",
            "完整缺口与证据路径见 [tool_examples/_audit/tool_examples_matrix.md](tool_examples/_audit/tool_examples_matrix.md)。",
            "4 组缺陷的根因、修复与回归结果见 [tool_examples/_audit/fixes_20261218.md](tool_examples/_audit/fixes_20261218.md)。",
            "修复到生产主机的同步/备份/线上验证记录见 [tool_examples/_audit/deployment_20261218.md](tool_examples/_audit/deployment_20261218.md)。",
            "12 个工具的结果/可视化导出能力审计（修复前缺口、补充按钮/接口、实际导出格式）见 [tool_examples/_audit/export_support_matrix.md](tool_examples/_audit/export_support_matrix.md)。",
            "实际下载归档的示例结果与可视化导出物清单（非截图）见 [tool_examples/_audit/exports_20261218.md](tool_examples/_audit/exports_20261218.md)。",
            "",
        ])
    lines.extend([
        "## 复现方式",
        "",
        "```bash",
        "python scripts/build_examples.py --date 2026-12-17",
        "cd src/web/api_gateway && python -m agent_runtime.export \\",
        "    --input ../docs/examples/output/end_to_end/blocks.json \\",
        "    --format html --out ../docs/examples/output/end_to_end/report.html",
        "cd .. && python scripts/verify_agent_chain.py",
        "python scripts/archive_example_runs.py",
        "```",
        "",
        "- 纯离线归档（不访问公网、不截图）：`python scripts/archive_example_runs.py --skip-live --skip-render`",
        "- 加上公开页面渲染截图：去掉 `--skip-live`（使用 Playwright，仅访问公开示例页面；SDT/ScanFold 等公开示例按钮会触发公开接口计算）。",
        "- `--force` 重跑时会把旧目录保留为 `out/example_runs.prev/`。",
        "",
        "## 边界与说明",
        "",
        "- 示例结果来自本地数据快照（data_version 以上表为准）或公开服务页面渲染快照；截图时间不是数据版本时间。",
        "- `end_to_end` 示例是基于 k-mer/相似性的分析演示，不是诊断；详见 `end_to_end_tmv/engine_output/README.txt`。",
        "- 在线抓取的截图/DOM 依赖 `https://39.106.101.94` 当时可用；若某条目失败，`manifest.json` 的 `capture_notes` 会记录原因，其余归档不受影响。",
        "- `src/web/site/examples/output/end_to_end/report.html` 等报告在生成时修复了 SVG 根矩形 `width=\"100%\"` 的缺陷（原为无效的 `100%%`）；旧有文件若需对照，可参考归档前备份 `.backups/example_archive_20261218/`。",
    ])
    caps = manifest.get("capture_notes") or []
    if caps:
        lines.extend(["", "## 抓取状态", ""])
        for c in caps:
            lines.append("- %s `%s` — %s" % (
                "OK" if c.get("ok") else "注意", c.get("name", ""),
                str(c.get("detail", ""))[:240]))
    if (arc.out / "tool_examples" / "phylo_marker" / "runs" / "index.json").is_file():
        lines.extend([
            "",
            "- Phylo-marker 示例：TMV 与 CSMV 已闭合结果并保存截图/zip；TBSV 在公开服务端返回 "
            "`MAFFT 参考面板比对失败 (RdRp)`（上游错误原样保存在 `tool_examples/phylo_marker/runs/tbsv/result_error.json`），"
            "属于服务端确定性失败，不影响其余归档。",
        ])
    write_text(arc.out / "README.md", "\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def refresh_existing(out: Path) -> int:
    """Recompute manifest file hashes, gallery, README and checksums for an existing archive."""
    mf = out / "manifest.json"
    if not mf.is_file():
        sys.stderr.write("error: no manifest.json in %s\n" % out)
        return 2
    old = json.loads(mf.read_text(encoding="utf-8"))
    arc = Archive(out)
    arc.entries = old.get("entries", [])
    arc.capture_notes = old.get("capture_notes", [])
    data_version = old.get("data_version") or read_data_version()
    manifest = arc.finalize(data_version)
    write_gallery(arc, data_version)
    write_readme(arc, manifest)
    files = arc.collect_files()
    lines = ["%s  %s" % (sha256_file(out / rel), rel) for rel in sorted(files)]
    write_text(out / "checksums.sha256", "\n".join(lines) + "\n")
    print("Refreshed archive metadata: %d entries, %d files, %d captures" % (
        len(arc.entries), len(files), len(arc.capture_notes)))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(DEFAULT_OUT),
                    help="archive output directory (default: out/example_runs)")
    ap.add_argument("--force", action="store_true",
                    help="replace existing archive (previous kept as <out>.prev)")
    ap.add_argument("--refresh", action="store_true",
                    help="only recompute manifest/checksums/gallery for an existing archive")
    ap.add_argument("--skip-live", action="store_true", help="skip live site captures")
    ap.add_argument("--skip-render", action="store_true", help="skip all Playwright captures")
    ap.add_argument("--live-base", default=LIVE_BASE, help="base URL for public example pages")
    args = ap.parse_args(argv)

    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    if args.refresh:
        return refresh_existing(out)
    if out.exists():
        if not args.force:
            sys.stderr.write("error: archive dir exists: %s (use --force to replace)\n" % out)
            return 2
        prev = out.with_name(out.name + ".prev")
        if prev.exists():
            shutil.rmtree(prev)
        out.rename(prev)

    out.mkdir(parents=True, exist_ok=True)
    arc = Archive(out)
    data_version = read_data_version()
    print("Archiving example runs into %s (data_version=%s)" % (out, data_version))

    archive_end_to_end(arc)
    print("  end_to_end copied + exported + rerun-verified")
    archive_evolution(arc)
    print("  evolution examples copied")
    archive_docking(arc)
    archive_vgv_showcase(arc)
    archive_saved_reports(arc)
    archive_agent_runtime(arc)
    archive_tool_inputs(arc)
    print("  docking/vgv/saved-reports/agent-runtime/tool-inputs copied")

    if not args.skip_render:
        capture_local(arc)
        print("  local static renders captured")
    if not args.skip_live and not args.skip_render:
        capture_live(arc, args.live_base)
        print("  live example captures attempted")

    manifest = arc.finalize(data_version)
    write_gallery(arc, data_version)
    write_readme(arc, manifest)
    # re-write manifest hash list after gallery/readme? checksums should include them too
    # (manifest itself excluded; checksums excludes itself + manifest)
    manifest = None  # avoid unused warning

    # refresh checksums to include README.md/index.html generated above
    files = arc.collect_files()
    lines = []
    for rel in sorted(files):
        p = out / rel
        lines.append("%s  %s" % (sha256_file(p), rel))
    write_text(out / "checksums.sha256", "\n".join(lines) + "\n")

    ok = sum(1 for n in arc.capture_notes if n["ok"])
    fail = len(arc.capture_notes) - ok
    print("Done: %d entries, %d files, captures ok=%d failed=%d" % (
        len(arc.entries), len(files), ok, fail))
    print("Gallery: %s" % (out / "index.html"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

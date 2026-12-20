#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Explicit release manifest exporter with include/exclude rules.

Complements ``build_static_manifest.py`` (which inventories every served static
asset) by recording the exact hashes of the code/doc artifacts that make up a
PVDB release snapshot, so a deployment or archive can be verified byte-for-byte
without bundling large data files, backups or build artifacts.

Usage:
  python scripts/export_release.py --out release-manifest.json
  python scripts/export_release.py --check release-manifest.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "pvdb-release-manifest/1"

# Explicit include list: core release artifacts only.  Large generated data,
# binary tools, caches and backups are deliberately excluded.
INCLUDE_FILES = (
    "src/web/site/manifest-static.json",
    "src/web/site/local-workbench.html",
    "src/web/site/agent/index.html",
    "src/web/site/agent/agent.js",
    "src/web/site/agent/agent.css",
    "src/web/site/agent/field-notes.json",
    "src/web/site/help/agent-privacy.html",
    "src/web/site/404.html",
    "src/web/site/about.html",
    "src/web/site/index.html",
    "src/web/site/analyze/index.html",
    "src/web/site/help/index.html",
    "src/web/site/help/mcp.html",
    "src/web/site/help/api.html",
    "src/web/site/help/implementation.html",
    "src/web/site/lib/ai-assistant.js",
    "src/web/site/lib/local-workbench.js",
    "src/web/site/lib/local-tool-bridge.js",
    "src/web/site/lib/page-copilot.js",
    "src/web/site/lib/vendor/page-agent/NOTICE.md",
    "src/web/site/lib/vendor/page-agent/LICENSE",
    "data/site/browser_tools.json",
    "data/site/browser_tool_runners.json",
    "src/tools/virus_primer/agent_chat.py",
    "src/tools/virus_primer/agent_workspace.py",
    "src/tools/virus_primer/agent_identity.py",
    "src/tools/virus_primer/agent_schedule.py",
    "src/tools/virus_primer/agent_checks.py",
    "src/tools/virus_primer/agent_reviews.py",
    "src/tools/virus_primer/agent_project_worker.py",
    "src/tools/virus_primer/pvdp-project-worker.service",
    "src/tools/virus_primer/agent_recipe.py",
    "src/tools/virus_primer/agent_models.py",
    "src/tools/virus_primer/agent_uploads.py",
    "src/tools/virus_primer/agent_ofm.py",
    "tools/pvdb_retention.py",
    "src/web/api_gateway/agent_runtime/agent_loop.py",
    "src/web/api_gateway/agent_runtime/registry.py",
    "src/web/api_gateway/agent_runtime/skills.py",
    "src/web/api_gateway/agent_runtime/context.py",
    "src/web/api_gateway/agent_runtime/pvdb_tools.py",
    "src/web/api_gateway/agent_runtime/pvdp_reference.py",
    "scripts/build_static_manifest.py",
    "scripts/verify_static_assets.py",
    "scripts/version_assets.py",
    "scripts/export_release.py",
    "scripts/deploy_site.sh",
    "skills/plant-virus-db/SKILL.md",
    "skills/plant-virus-evidence/SKILL.md",
    "skills/plant-virus-workflow/SKILL.md",
)

EXCLUDE_PATTERNS = (
    ".bak", ".orig", ".old", ".tmp", ".pyc", ".pyo", ".gz", ".br", "__pycache__",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _excluded(rel: str) -> bool:
    name = rel.replace("\\", "/")
    return any(p in name for p in EXCLUDE_PATTERNS)


def build_release(root: Path = ROOT) -> Dict[str, Any]:
    root = Path(root).resolve()
    static_version = None
    static_manifest = root / "src/web/site" / "manifest-static.json"
    if static_manifest.is_file():
        try:
            static_version = json.loads(static_manifest.read_text(encoding="utf-8")).get("version")
        except (OSError, ValueError):
            static_version = None
    files: List[Dict[str, Any]] = []
    for rel in INCLUDE_FILES:
        if _excluded(rel):
            continue
        p = root / rel
        if not p.is_file():
            continue
        files.append({
            "path": rel,
            "size": p.stat().st_size,
            "sha256": _sha256_file(p),
        })
    return {
        "schema": SCHEMA,
        "version": static_version or datetime.now(timezone.utc).strftime("%Y%m%d0001"),
        "buildTime": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "include_files": list(INCLUDE_FILES),
        "exclude_patterns": list(EXCLUDE_PATTERNS),
        "file_count": len(files),
        "total_bytes": sum(f["size"] for f in files),
        "files": files,
    }


def check_release(root: Path, manifest_path: Path) -> List[str]:
    root = Path(root).resolve()
    try:
        doc = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return ["cannot read release manifest: %s" % exc]
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return ["invalid release manifest schema"]
    errors: List[str] = []
    for entry in doc.get("files") or []:
        rel = str(entry.get("path") or "")
        p = root / rel
        if not p.is_file():
            errors.append("missing file: %s" % rel)
            continue
        if p.stat().st_size != int(entry.get("size", -1)):
            errors.append("size mismatch: %s" % rel)
        if _sha256_file(p) != str(entry.get("sha256") or ""):
            errors.append("sha256 mismatch: %s" % rel)
    return errors


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Export/check explicit PVDB release manifest")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--out", default=None)
    ap.add_argument("--check", nargs="?", const="", default=None,
                    help="verify an existing release manifest (path argument optional with --out)")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    if args.check is not None:
        path = Path(args.check or args.out or (root / "release-manifest.json")).resolve()
        errors = check_release(root, path)
        if errors:
            for e in errors[:40]:
                print("FAIL: " + e, file=sys.stderr)
            return 1
        print("OK: release manifest matches %s" % path)
        return 0
    doc = build_release(root)
    out = Path(args.out).resolve() if args.out else (root / "release-manifest.json")
    tmp = out.with_name(out.name + ".tmp%d" % os.getpid())
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    print("wrote %s: %d files, %d bytes, version %s" % (
        out, doc["file_count"], doc["total_bytes"], doc["version"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

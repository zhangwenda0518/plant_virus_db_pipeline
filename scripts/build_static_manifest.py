#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build src/web/site/manifest-static.json: sha256/size/version manifest for static assets.

Inspired by code-blooming's manifest-sys.json: every tracked static asset gets
an immutable sha256 + size, the manifest has a build version (YYYYMMDDNNNN) and
buildTime, and deploy/CI can verify pre-compressed (gzip/brotli) copies match
the source bytes.

Usage:
  python scripts/build_static_manifest.py                 # write manifest
  python scripts/build_static_manifest.py --check         # verify manifest matches files
  python scripts/build_static_manifest.py --version 202612180001 --now 2026-12-18T00:00:00Z
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "pvdb-static-manifest/1"
DEFAULT_OUT = "manifest-static.json"
DEFAULT_ROOTS = ("lib", "analyze", "help", "examples", "agent",
                 "overview", "explore", "distribution", "viruspage", "statistics")
DEFAULT_INCLUDE_FILES = ("data/analysis_tools.json", "data/browser_tools.json", "data/browser_tool_runners.json")

SKIP_RE = re.compile(
    r"(?:\.bak(?:[._-]|$)|\.orig(?:[._-]|$)|\.old(?:[._-]|$)|\.tmp(?:$|[._-])"
    r"|\.pyc$|\.pyo$|\.gz$|\.br$|~$|^\.|^_)",
    re.IGNORECASE,
)
# 目录级过滤：备份目录（backup-* / backup_*）、.bak / .tmp 目录、临时后缀。
SKIP_DIR_RE = re.compile(
    r"(?:^backup(?:[._-]|$)|\.bak(?:[._-]|$)|\.tmp|~$)",
    re.IGNORECASE,
)
COMPRESSIBLE_EXT = {".html", ".htm", ".js", ".mjs", ".css", ".json", ".svg", ".xml", ".txt", ".tsv"}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _asset_path(docs: Path, rel: str) -> Path:
    # The exported URL stays /data/... even without a Windows junction.
    if (docs.parts[-3:] == ('src', 'web', 'site') and rel.startswith('data/')
            and '..' not in Path(rel).parts and not (docs / 'data').exists()):
        return docs.parents[2] / 'data' / 'site' / Path(*Path(rel).parts[1:])
    return docs / rel


def _iter_scope_files(docs: Path, roots: Iterable[str], include_files: Iterable[str]) -> List[Path]:
    files: List[Path] = []
    seen = set()
    for rel in include_files:
        p = docs / rel
        actual = _asset_path(docs, rel)
        if actual.is_file() and not SKIP_RE.search(p.name):
            rp = actual.resolve()
            if rp not in seen:
                seen.add(rp)
                files.append(p)
    for root_rel in roots:
        base = docs / root_rel
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if not p.is_file():
                continue
            rel_parts = p.relative_to(docs).parts
            dir_parts = rel_parts[:-1]
            if any(part == "__pycache__" or part.startswith(".") or SKIP_DIR_RE.search(part)
                   for part in dir_parts):
                continue
            if SKIP_RE.search(p.name):
                continue
            rp = p.resolve()
            if rp in seen:
                continue
            seen.add(rp)
            files.append(p)
    # root-level hand-maintained HTML pages (index/about/api-demo/...)
    for p in sorted(docs.glob("*.html")):
        if p.is_file() and not SKIP_RE.search(p.name):
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                files.append(p)
    files.sort(key=lambda p: p.relative_to(docs).as_posix().lower())
    return files


def _read_previous_version(out_path: Path) -> Optional[str]:
    try:
        doc = json.loads(out_path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            return None
        return str(doc.get("version") or "") or None
    except (OSError, ValueError):
        return None


def _next_version(now: datetime, previous: Optional[str]) -> str:
    day = now.strftime("%Y%m%d")
    m = re.fullmatch(r"(\d{8})(\d{4})", previous or "")
    if not m or m.group(1) != day:
        return day + "0001"
    seq = int(m.group(2)) + 1
    if seq > 9999:
        raise SystemExit("static manifest version sequence exhausted for %s" % day)
    return "%s%04d" % (day, seq)


def _parse_now(value: Optional[str]) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def build_manifest(docs: Path, *, roots: Iterable[str] = DEFAULT_ROOTS,
                   include_files: Iterable[str] = DEFAULT_INCLUDE_FILES,
                   version: Optional[str] = None, now: Optional[str] = None,
                   previous_version: Optional[str] = None) -> Dict[str, Any]:
    docs = Path(docs).resolve()
    dt = _parse_now(now)
    files = _iter_scope_files(docs, roots, include_files)
    entries: List[Dict[str, Any]] = []
    total = 0
    for p in files:
        rel = p.relative_to(docs).as_posix()
        p = _asset_path(docs, rel)
        size = p.stat().st_size
        total += size
        entries.append({
            "path": "/" + rel,
            "size": size,
            "sha256": _sha256_file(p),
        })
    ver = str(version or "").strip() or _next_version(dt, previous_version)
    return {
        "schema": SCHEMA,
        "version": ver,
        "buildTime": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "roots": ["/" + r.strip("/") for r in roots],
        "include_files": ["/" + r.lstrip("/") for r in include_files],
        "file_count": len(entries),
        "total_bytes": total,
        "files": entries,
    }


def verify_manifest(docs: Path, manifest: Dict[str, Any]) -> List[str]:
    docs = Path(docs).resolve()
    errors: List[str] = []
    for entry in manifest.get("files") or []:
        rel = str(entry.get("path") or "").lstrip("/")
        p = _asset_path(docs, rel)
        if not p.is_file():
            errors.append("missing file: %s" % entry.get("path"))
            continue
        if int(entry.get("size", -1)) != p.stat().st_size:
            errors.append("size mismatch: %s (manifest=%s disk=%s)" % (
                entry.get("path"), entry.get("size"), p.stat().st_size))
        if str(entry.get("sha256") or "") != _sha256_file(p):
            errors.append("sha256 mismatch: %s" % entry.get("path"))
    return errors


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build/check src/web/site/manifest-static.json")
    ap.add_argument("--docs", default=str(ROOT / "src/web/site"))
    ap.add_argument("--out", default=None, help="manifest path (default: <docs>/manifest-static.json)")
    ap.add_argument("--root", action="append", default=None, help="docs-relative asset directory (repeatable)")
    ap.add_argument("--include", action="append", default=None, help="extra docs-relative file")
    ap.add_argument("--version", default=None)
    ap.add_argument("--now", default=None, help="ISO timestamp (tests/deterministic build)")
    ap.add_argument("--check", action="store_true", help="verify existing manifest matches files")
    args = ap.parse_args(argv)

    docs = Path(args.docs).resolve()
    out = Path(args.out).resolve() if args.out else docs / DEFAULT_OUT
    roots = tuple(args.root) if args.root else DEFAULT_ROOTS
    include_files = tuple(args.include) if args.include else DEFAULT_INCLUDE_FILES

    if args.check:
        if not out.is_file():
            print("manifest missing: %s" % out, file=sys.stderr)
            return 1
        try:
            manifest = json.loads(out.read_text(encoding="utf-8"))
        except ValueError as exc:
            print("invalid manifest JSON: %s" % exc, file=sys.stderr)
            return 1
        errors = verify_manifest(docs, manifest)
        if errors:
            for e in errors[:50]:
                print("FAIL: " + e, file=sys.stderr)
            if len(errors) > 50:
                print("... (%d more errors)" % (len(errors) - 50), file=sys.stderr)
            return 1
        print("OK: %s (%d files, sha256/size match)" % (out.relative_to(docs) if out.is_relative_to(docs) else out,
                                                         len(manifest.get("files") or [])))
        return 0

    manifest = build_manifest(docs, roots=roots, include_files=include_files,
                              version=args.version, now=args.now,
                              previous_version=_read_previous_version(out))
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp%d" % os.getpid())
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    print("wrote %s: %d files, %d bytes, version %s at %s" % (
        out, manifest["file_count"], manifest["total_bytes"],
        manifest["version"], manifest["buildTime"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

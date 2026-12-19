#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the machine-readable dataset-card manifest for the download centre.

Scans ``src/web/site/download.html`` for ``<article class="card" ...>`` blocks and
writes ``data/site/download_manifest.json`` with one entry per card:

    {title, cat, href, format, size_bytes, sha256, version, license,
     citation, file_count, files: [{href, size_bytes, sha256}, ...]}

Only files that actually exist under ``src/web/site/`` are sized; unresolved routes
(remote API endpoints, proxied module data, portal pages) keep
``size_bytes: null`` rather than a guessed value.  SHA-256 is computed for
local files up to ``SHA256_MAX_BYTES`` (80 MiB); larger files record their
size only and leave ``sha256: null``.

The output is deterministic (card order, no timestamps derived from the
clock): the ``generated`` field is the date prefix of the candidate edition in
``data/site/DATA_VERSION``.  Run with ``--check`` to verify that the committed
manifest is up to date without writing anything.

Usage:
    python scripts/build_download_manifest.py
    python scripts/build_download_manifest.py --check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA = "pvdb-download-manifest/1.0"
SHA256_MAX_BYTES = 80 * 1024 * 1024  # 80 MiB: hash small/medium files, skip huge archives
CITATION_URL = "/citation.html"
LICENSE_URL = "/license.html"

_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}


def _norm_space(text: str) -> str:
    return " ".join((text or "").split())


class _CardParser(HTMLParser):
    """Minimal stdlib parser for ``<article class="card">`` blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: List[Dict[str, Any]] = []
        self._stack: List[Tuple[str, set]] = []
        self._in_card = False
        self._card: Optional[Dict[str, Any]] = None
        self._capture: Optional[str] = None
        self._capture_parts: List[str] = []

    # -- helpers ---------------------------------------------------------
    def _classes(self, attrs: Dict[str, str]) -> set:
        return set((attrs.get("class") or "").split())

    def _finish_capture(self) -> None:
        if self._card is None:
            return
        text = _norm_space("".join(self._capture_parts))
        if self._capture == "title" and not self._card["title"]:
            self._card["title"] = text
        elif self._capture == "fmt" and not self._card["format"]:
            self._card["format"] = text.upper()
        self._capture = None
        self._capture_parts = []

    def _finish_card(self) -> None:
        if self._card is None:
            return
        self._finish_capture()
        card = self._card
        cards_anchors = card.get("anchors") or []
        self.cards.append({
            "title": card.get("title") or "",
            "cat": card.get("cat") or "",
            "search": card.get("search") or "",
            "format": card.get("format") or "",
            "anchors": cards_anchors,
        })
        self._card = None
        self._in_card = False
        self._stack = []

    # -- HTMLParser hooks ------------------------------------------------
    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = tag.lower()
        attr_map = {k.lower(): (v if v is not None else "") for k, v in attrs}
        classes = self._classes(attr_map)

        if tag == "article" and "card" in classes:
            if self._in_card:
                self._finish_card()
            self._in_card = True
            self._card = {
                "title": "",
                "cat": attr_map.get("data-cat", "").strip(),
                "search": attr_map.get("data-search", "").strip(),
                "format": "",
                "anchors": [],
            }
            self._stack = []
            self._capture = None
            self._capture_parts = []
            return

        if not self._in_card or self._card is None:
            return

        if tag == "h3" and not self._card["title"] and self._capture is None:
            self._capture = "title"
            self._capture_parts = []
        elif tag == "span" and "fmt" in classes and not self._card["format"] and self._capture is None:
            self._capture = "fmt"
            self._capture_parts = []
        elif tag == "a":
            href = (attr_map.get("href") or "").strip()
            if href:
                in_acts = any("acts" in cls for _, cls in self._stack)
                in_filelinks = any("filelinks" in cls for _, cls in self._stack)
                self._card["anchors"].append({
                    "href": href,
                    "download": "download" in attr_map,
                    "in_acts": in_acts,
                    "in_filelinks": in_filelinks,
                })

        if tag not in _VOID_TAGS:
            self._stack.append((tag, classes))

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        # Self-closing tags (SVG paths etc.) never nest and carry no card text.
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if not self._in_card or self._card is None:
            return
        if tag == "article":
            self._finish_card()
            return
        if self._capture == "title" and tag == "h3":
            self._finish_capture()
        elif self._capture == "fmt" and tag == "span":
            self._finish_capture()
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break

    def handle_data(self, data: str) -> None:
        if self._in_card and self._capture is not None:
            self._capture_parts.append(data)


def parse_cards(html_text: str) -> List[Dict[str, Any]]:
    """Extract dataset-card records from the download HTML in document order."""
    parser = _CardParser()
    parser.feed(html_text)
    parser.close()
    if parser._in_card:
        parser._finish_card()
    return parser.cards


def _infer_format(href: str) -> str:
    path = (href or "").split("#", 1)[0].split("?", 1)[0].lower()
    ext = path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ""
    return {
        "fasta": "FASTA", "fa": "FASTA", "faa": "FASTA", "fna": "FASTA",
        "tsv": "TSV", "csv": "CSV", "json": "JSON", "zip": "ZIP",
        "md": "MD", "txt": "TXT", "gz": "GZ", "pdb": "PDB", "cif": "PDB",
    }.get(ext, "")


def _asset_path(docs_root: Path, rel: str) -> Path:
    if (docs_root.parts[-3:] == ('src', 'web', 'site') and rel.startswith('data/')
            and '..' not in Path(rel).parts and not (docs_root / 'data').exists()):
        return docs_root.parents[2] / 'data' / 'site' / Path(*Path(rel).parts[1:])
    return docs_root / rel


def read_data_version(docs_root: Path) -> Dict[str, Any]:
    """Parse data/site/DATA_VERSION into a compact deterministic mapping."""
    path = _asset_path(docs_root, "data/DATA_VERSION")
    kv: Dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        kv[key.strip()] = value.strip()
    return {
        "version": kv.get("VERSION"),
        "candidate_edition": kv.get("CANDIDATE_EDITION"),
        "candidate_status": kv.get("CANDIDATE_STATUS"),
        "pipeline_run": kv.get("PIPELINE_RUN"),
        "sources": {
            "ncbi": kv.get("SOURCE_NCBI"),
            "ictv": kv.get("SOURCE_ICTV"),
            "kegg": kv.get("SOURCE_KEGG"),
        },
    }


def resolve_local(href: Optional[str], docs_root: Path) -> Optional[Path]:
    """Resolve a site link to a real file under src/web/site/, or return None.

    Mirrors the nginx aliases only where the target is a static file inside
    src/web/site/ (``/reference/...`` is a mirror of src/web/site/).  Dynamic/proxied routes
    and remote URLs return None.
    """
    if not href:
        return None
    raw = href.strip()
    if not raw or raw.startswith(("#", "//", "http://", "https://", "mailto:", "javascript:", "data:")):
        return None
    path = raw.split("#", 1)[0].split("?", 1)[0]
    if not path:
        return None
    candidates: List[Path] = []
    rel = path.lstrip("/")
    candidates.append(_asset_path(docs_root, rel))
    if path.startswith("/reference/"):
        candidates.append(docs_root / path[len("/reference/"):].lstrip("/"))
    if path.startswith("/photos/data/"):
        candidates.append(docs_root / "data" / path[len("/photos/data/"):].lstrip("/"))
    if path.startswith("/"):
        candidates.append(docs_root / path.lstrip("/"))
    else:
        # download.html lives at the site root, so relative links resolve against src/web/site/.
        candidates.append(docs_root / path)
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _sha256_file(path: Path, max_bytes: int = SHA256_MAX_BYTES) -> Optional[str]:
    try:
        if path.stat().st_size > max_bytes:
            return None
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _license_for(card: Dict[str, Any]) -> str:
    """Return a conservative, per-card licence label.

    ``src/web/site/license.html`` separates MIT (code), CC BY 4.0 (PVDB's original
    curated contributions) and upstream terms (third-party records, mirrors,
    photos, models).  Cards that mix upstream material point at /license.html
    instead of asserting a blanket licence.
    """
    cat = (card.get("cat") or "").lower()
    title = (card.get("title") or "").lower()
    if cat == "api":
        return "MIT"
    if cat in {"reference", "annotation", "archive", "regulatory", "structures"}:
        return "See /license.html"
    for needle in ("msl41", "mirbase", "nlr repertoire", "pvsirnadb", "mirna catalog",
                   "symptom photo", "descriptions", "data version", "citation & license"):
        if needle in title:
            return "See /license.html"
    return "CC BY 4.0"


def _version_for(card: Dict[str, Any], data_version: Dict[str, Any]) -> Optional[str]:
    cat = (card.get("cat") or "").lower()
    if cat == "api":
        return None
    return data_version.get("candidate_edition") or data_version.get("version")


def _build_resource(card: Dict[str, Any], docs_root: Path, data_version: Dict[str, Any],
                    hash_cache: Dict[str, Tuple[int, Optional[str]]]) -> Dict[str, Any]:
    anchors = card.get("anchors") or []
    downloads = [a for a in anchors if a.get("download")]
    if downloads:
        primary = downloads[0]
    else:
        primary = next((a for a in anchors if a.get("in_acts")), anchors[0] if anchors else None)
    primary_href = primary.get("href") if primary else None

    files: List[Dict[str, Any]] = []
    for anchor in downloads:
        href = anchor.get("href") or ""
        local = resolve_local(href, docs_root)
        size: Optional[int] = None
        sha: Optional[str] = None
        if local is not None:
            try:
                key = str(local.resolve())
                if key not in hash_cache:
                    st = local.stat()
                    hash_cache[key] = (st.st_size, _sha256_file(local))
                size, sha = hash_cache[key]
            except OSError:
                size, sha = None, None
        files.append({"href": href, "size_bytes": size, "sha256": sha})

    fmt = card.get("format") or _infer_format(primary_href or "")
    return {
        "title": card.get("title") or "",
        "cat": card.get("cat") or "",
        "href": primary_href,
        "format": fmt,
        "size_bytes": files[0]["size_bytes"] if files else None,
        "sha256": files[0]["sha256"] if files else None,
        "version": _version_for(card, data_version),
        "license": _license_for(card),
        "citation": CITATION_URL,
        "file_count": len(files),
        "files": files,
    }


def build_manifest(docs_root: Path, html_path: Optional[Path] = None) -> Dict[str, Any]:
    """Build the manifest dict from src/web/site/download.html."""
    docs_root = Path(docs_root)
    html_path = Path(html_path) if html_path is not None else docs_root / "download.html"
    html_text = html_path.read_text(encoding="utf-8", errors="replace")
    cards = parse_cards(html_text)
    data_version = read_data_version(docs_root)
    hash_cache: Dict[str, Tuple[int, Optional[str]]] = {}

    resources: List[Dict[str, Any]] = []
    categories: Dict[str, int] = {}
    for card in cards:
        resource = _build_resource(card, docs_root, data_version, hash_cache)
        resources.append(resource)
        cat = resource.get("cat") or "uncategorized"
        categories[cat] = categories.get(cat, 0) + 1

    edition = data_version.get("candidate_edition") or ""
    match = re.match(r"(\d{4}-\d{2}-\d{2})", edition)
    generated = match.group(1) if match else (data_version.get("version") or "")

    return {
        "schema": SCHEMA,
        "generated": generated,
        "data_version": data_version,
        "count": len(resources),
        "categories": categories,
        "resources": resources,
    }


def preserve_missing_metadata(manifest: Dict[str, Any], previous: Dict[str, Any]) -> Dict[str, Any]:
    """Retain published size/hash metadata when optional binaries are absent.

    Source checkouts legitimately omit large release artifacts.  The manifest
    still records their published measurements, while any file that is present
    is measured afresh so LF/CRLF checkout differences cannot leave stale hashes.
    """
    old: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for resource in previous.get("resources", []):
        title = resource.get("title") or ""
        for entry in resource.get("files", []):
            href = entry.get("href")
            if href:
                old[(title, href)] = entry
    for resource in manifest.get("resources", []):
        title = resource.get("title") or ""
        for entry in resource.get("files", []):
            if entry.get("size_bytes") is not None or entry.get("sha256") is not None:
                continue
            prior = old.get((title, entry.get("href") or ""))
            if prior and prior.get("size_bytes") is not None:
                entry["size_bytes"] = prior.get("size_bytes")
                entry["sha256"] = prior.get("sha256")
        files = resource.get("files") or []
        if files:
            resource["size_bytes"] = files[0].get("size_bytes")
            resource["sha256"] = files[0].get("sha256")
    return manifest


def render_manifest(manifest: Dict[str, Any]) -> str:
    return json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Build data/site/download_manifest.json from src/web/site/download.html")
    parser.add_argument("--docs-root", default=str(repo_root / "src/web/site"),
                        help="Path to the src/web/site/ web root (default: repository src/web/site/)")
    parser.add_argument("--html", default=None,
                        help="Override the download centre HTML path (default: <docs-root>/download.html)")
    parser.add_argument("--output", default=None,
                        help="Override the output manifest path (default: data/site/download_manifest.json)")
    parser.add_argument("--check", action="store_true",
                        help="Exit 1 if the existing manifest differs from the generated output")
    args = parser.parse_args(argv)

    docs_root = Path(args.docs_root)
    html_path = Path(args.html) if args.html else docs_root / "download.html"
    default_docs = (repo_root / "src/web/site").resolve()
    if args.output:
        out_path = Path(args.output)
    elif docs_root.resolve() == default_docs:
        out_path = repo_root / "data" / "site" / "download_manifest.json"
    else:
        out_path = docs_root / "data" / "download_manifest.json"

    manifest = build_manifest(docs_root, html_path=html_path)
    if out_path.is_file():
        try:
            previous = json.loads(out_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous = {}
        manifest = preserve_missing_metadata(manifest, previous)
    text = render_manifest(manifest)

    if args.check:
        try:
            existing = out_path.read_text(encoding="utf-8")
        except OSError:
            print("download manifest missing: %s (run scripts/build_download_manifest.py)" % out_path,
                  file=sys.stderr)
            return 1
        if existing != text:
            print("download manifest out of date: %s (run scripts/build_download_manifest.py)" % out_path,
                  file=sys.stderr)
            return 1
        print("download manifest OK: %d resources" % manifest["count"])
        return 0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8", newline="\n")
    resolved = sum(1 for r in manifest["resources"] if r.get("size_bytes") is not None)
    files_resolved = sum(1 for r in manifest["resources"] for f in r.get("files", [])
                         if f.get("size_bytes") is not None)
    files_total = sum(len(r.get("files", [])) for r in manifest["resources"])
    print("wrote %s: %d resources, %d primary sizes resolved, %d/%d file sizes resolved" % (
        out_path, manifest["count"], resolved, files_resolved, files_total))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

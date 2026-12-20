#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Automatically append content-hash ?v=<sha12> to static asset references in HTML.

Reads src/web/site/manifest-static.json and rewrites refs under /lib, /analyze, /help,
/examples (plus root assets) so browsers never keep stale JS/CSS after deploy.
Preserves other query parameters and external/anchor links.

Usage:
  python scripts/version_assets.py                 # rewrite core pages
  python scripts/version_assets.py --all-html      # rewrite all docs HTML (excluding backups/data)
  python scripts/version_assets.py --check         # fail if core pages lack current hashes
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
from urllib.parse import parse_qsl, urlencode, urlsplit
import posixpath

ROOT = Path(__file__).resolve().parents[1]
ATTR_RE = re.compile(r"""((?:src|href)\s*=\s*)(["'])(.*?)(\2)""", re.IGNORECASE | re.DOTALL)
ASSET_EXT = {".js", ".mjs", ".css"}
# nginx 对这些入口有精确的 no-cache 规则（见 plant-virus.conf），改内容后浏览器
# 每次都会复验，不需要也不会被 ?v= 内容哈希失效；避免重写约 2 万个生成页。
NO_CACHE_ASSETS = {
    "/lib/site-nav.js",
    "/lib/mode.js",
    "/lib/ai-assistant.js",
    "/lib/autofill-guard.js",
    "/i18n.js",
}
# --all-html 只处理真正需要版本化的公开页面；data/genes/i 是海量生成页，跳过。
SKIP_TOP_DIRS = {"data", "genes", "i"}
SKIP_PATH_RE = re.compile(
    r"(?:^backup(?:[._-]|$)|\.bak(?:[._-]|$)|\.tmp(?:$|[._-])|~$)",
    re.IGNORECASE,
)


def _hash_map(manifest_path: Path) -> Dict[str, str]:
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    out: Dict[str, str] = {}
    for e in doc.get("files") or []:
        p = str(e.get("path") or "")
        h = str(e.get("sha256") or "")
        if p.startswith("/") and len(h) >= 12:
            out[p] = h[:12]
    return out


def _rewrite_url(url: str, hashes: Dict[str, str], base_dir: str = "/") -> Optional[str]:
    if not url or url.startswith(("#", "//")):
        return None
    low = url.lower()
    if low.startswith(("http://", "https://", "mailto:", "tel:", "data:", "javascript:", "blob:")):
        return None
    parsed = urlsplit(url)
    if parsed.scheme or parsed.netloc:
        return None
    path = parsed.path
    if not path:
        return None
    base_name = path.rsplit("/", 1)[-1]
    ext = "." + base_name.rsplit(".", 1)[-1].lower() if "." in base_name else ""
    if ext not in ASSET_EXT:
        return None
    key = path if path.startswith("/") else posixpath.normpath(posixpath.join(base_dir, path))
    if not key.startswith("/"):
        key = "/" + key
    if key in NO_CACHE_ASSETS:
        return None
    if key not in hashes:
        return None
    params = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != "v"]
    params.append(("v", hashes[key]))
    new_query = urlencode(params)
    rebuilt = path + ("?" + new_query if new_query else "")
    if parsed.fragment:
        rebuilt += "#" + parsed.fragment
    return rebuilt if rebuilt != url else None


def rewrite_html(text: str, hashes: Dict[str, str], base_dir: str = "/") -> Tuple[str, int]:
    count = 0

    def repl(m: re.Match) -> str:
        nonlocal count
        prefix, quote, url, tail = m.group(1), m.group(2), m.group(3), m.group(4)
        new = _rewrite_url(url, hashes, base_dir)
        if new is None:
            return m.group(0)
        count += 1
        return prefix + quote + new + tail

    return ATTR_RE.sub(repl, text), count


def _refresh_manifest_pages(manifest_path: Path, docs: Path, changed_paths: List[str]) -> None:
    """Update manifest size/sha256 for HTML pages rewritten above.

    Asset files are unchanged, so their content hashes (the ?v= values) remain
    valid; only the rewritten HTML entries need their manifest digests refreshed.
    """
    if not changed_paths or not manifest_path.is_file():
        return
    try:
        doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    files = doc.get("files") if isinstance(doc.get("files"), list) else []
    by_path = {str(e.get("path")): e for e in files if isinstance(e, dict)}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    updated = 0
    for rel in changed_paths:
        p = docs / rel
        if not p.is_file():
            continue
        key = "/" + rel.replace("\\", "/").lstrip("/")
        entry = by_path.get(key)
        if entry is None:
            # 仅刷新 manifest 范围内已存在的 HTML 条目，不向 manifest 追加新页面。
            continue
        raw = p.read_bytes()
        entry["size"] = len(raw)
        entry["sha256"] = hashlib.sha256(raw).hexdigest()
        updated += 1
    if not updated:
        return
    files.sort(key=lambda e: str(e.get("path") or "").lower())
    doc["files"] = files
    doc["file_count"] = len(files)
    doc["total_bytes"] = sum(int(e.get("size") or 0) for e in files)
    doc["buildTime"] = now
    tmp = manifest_path.with_name(manifest_path.name + ".tmp%d" % os.getpid())
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, manifest_path)


def core_pages(docs: Path) -> List[Path]:
    pages: List[Path] = []
    for name in ("index.html", "404.html", "about.html", "local-workbench.html"):
        p = docs / name
        if p.is_file():
            pages.append(p)
    for rel in ("analyze/index.html", "agent/index.html", "examples/index.html", "help/index.html",
                "help/mcp.html", "help/api.html", "help/implementation.html"):
        p = docs / rel
        if p.is_file():
            pages.append(p)
    return pages


def _skip_page_path(parts: Tuple[str, ...]) -> bool:
    for part in parts:
        if part == "__pycache__" or part.startswith("."):
            return True
        if SKIP_PATH_RE.search(part):
            return True
    return False


def all_pages(docs: Path) -> List[Path]:
    out: List[Path] = []
    for p in docs.rglob("*.html"):
        rel = p.relative_to(docs)
        parts = rel.parts
        if parts and parts[0] in SKIP_TOP_DIRS:
            continue
        if _skip_page_path(parts):
            continue
        if p.name.startswith("_"):
            continue
        out.append(p)
    return sorted(out, key=lambda p: p.relative_to(docs).as_posix().lower())


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Add content-hash ?v= to static asset refs in HTML")
    ap.add_argument("--docs", default=str(ROOT / "src/web/site"))
    ap.add_argument("--manifest", default=None)
    ap.add_argument("--all-html", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    docs = Path(args.docs).resolve()
    manifest = Path(args.manifest).resolve() if args.manifest else docs / "manifest-static.json"
    if not manifest.is_file():
        print("manifest missing: %s (run scripts/build_static_manifest.py first)" % manifest, file=sys.stderr)
        return 1
    hashes = _hash_map(manifest)
    pages = all_pages(docs) if args.all_html else core_pages(docs)
    changed = 0
    changed_paths: List[str] = []
    total_refs = 0
    missing_refs: List[str] = []
    for page in pages:
        try:
            text = page.read_text(encoding="utf-8")
        except OSError:
            continue
        rel_dir = "/" + page.parent.relative_to(docs).as_posix().strip("/")
        if rel_dir == "/.":
            rel_dir = "/"
        new_text, n = rewrite_html(text, hashes, rel_dir)
        if args.check:
            # report refs to known assets lacking the current hash
            for m in ATTR_RE.finditer(text):
                url = (m.group(3) or "").strip()
                desired = _rewrite_url(url, hashes, rel_dir)
                if desired is not None:
                    missing_refs.append("%s: %s" % (page.relative_to(docs), url))
            total_refs += n
            continue
        if new_text != text:
            tmp = page.with_name(page.name + ".tmp%d" % os.getpid())
            tmp.write_text(new_text, encoding="utf-8")
            os.replace(tmp, page)
            changed += 1
            changed_paths.append(page.relative_to(docs).as_posix())
            total_refs += n
            if not args.quiet:
                print("updated %s (%d refs)" % (page.relative_to(docs), n))
    if args.check:
        if missing_refs:
            for item in missing_refs[:40]:
                print("STALE: " + item, file=sys.stderr)
            print("%d refs need hash update" % len(missing_refs), file=sys.stderr)
            return 1
        print("OK: %d pages have current asset hashes" % len(pages))
        return 0
    if changed_paths:
        _refresh_manifest_pages(manifest, docs, changed_paths)
    print("updated %d/%d pages (%d refs)" % (changed, len(pages), total_refs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

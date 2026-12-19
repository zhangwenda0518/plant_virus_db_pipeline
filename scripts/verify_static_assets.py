#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verify static manifest hashes, pre-compressed (.gz/.br) consistency and
HTML asset references.

Examples:
  python scripts/verify_static_assets.py
  python scripts/verify_static_assets.py --compressed --html
  python scripts/verify_static_assets.py --root /opt/.../docs --manifest ... --compressed
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
ATTR_RE = re.compile(r"""(?:src|href)\s*=\s*(["\'])(.*?)\1""", re.IGNORECASE | re.DOTALL)
# Large, git-ignored release artifacts are generated outside the source
# checkout.  They are valid HTML targets even though they are absent in CI;
# source-controlled assets and all other references remain strict errors.
OPTIONAL_RELEASE_PATHS = {
    "data/Plant_Virus_Ref.nr.fasta", "data/Plant_Virus_Ref.nr.Info.tsv",
    "data/Plant_Virus_Full.Info.tsv", "data/Plant_Virus_Ref.species_rep.fasta",
    "data/Plant_Virus_Ref.species_rep.Info.tsv", "data/Plant_Virus_Ref.fasta",
    "data/Plant_Virus.complete_ref.fasta", "data/Plant_Virus_Full.fasta",
    "downloads/qpd_regulation_files.zip", "downloads/country_regulations_all.zip",
    "downloads/auto_found_docs.zip", "downloads/wto_sps_docs.zip",
    "downloads/auto_full_list_docs.zip", "data/genome_maps/catalog.tsv",
    "data/genome_maps/index.json",
}

COMPRESSIBLE_EXT = {".html", ".htm", ".js", ".mjs", ".css", ".json", ".svg", ".xml", ".txt", ".tsv"}
# Dynamic/server routes that are not static files in src/web/site/.
SKIP_PREFIXES = (
    "/api/", "/api", "/task-center", "/account", "/admin", "/whoami", "/login",
    "/logout", "/register", "/metabol", "/orfann", "/primers", "/foldweb",
    "/ncbisub", "/taxablast/api", "/tools/evolution/api", "/tools/vgv/api",
    "/docking-api", "/structure-api", "/analyze/api", "/analyze/download",
    "/search", "/submit/api", "/knowledge/query", "/mcp", "/primer/", "/species/",
    "/reference/", "/structures3d/", "/full/",
)
SKIP_EXT = {".php", ".py", ".exe", ".zip", ""}  # empty extension handled separately


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _brotli_decompress(data: bytes) -> Optional[bytes]:
    try:
        import brotli  # type: ignore
        return brotli.decompress(data)
    except Exception:
        pass
    exe = shutil.which("brotli")
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "-d", "-c"], input=data, capture_output=True, timeout=60)
        if proc.returncode == 0:
            return proc.stdout
    except Exception:
        pass
    return None


def _asset_path(docs: Path, rel: str) -> Path:
    # Exported URLs remain /data/... after the five-layer repository move.
    if (docs.parts[-3:] == ('src', 'web', 'site') and rel.startswith('data/')
            and '..' not in Path(rel).parts and not (docs / 'data').exists()):
        return docs.parents[2] / 'data' / 'site' / Path(*Path(rel).parts[1:])
    return docs / rel


def verify_manifest(docs: Path, manifest_path: Path, *, compressed: bool = True) -> Dict[str, Any]:
    docs = Path(docs).resolve()
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    errors: List[str] = []
    warnings: List[str] = []
    checked = 0
    compressed_checked = 0
    br_skipped = 0
    for entry in manifest.get("files") or []:
        rel = str(entry.get("path") or "").lstrip("/")
        path = _asset_path(docs, rel)
        checked += 1
        if not path.is_file():
            errors.append("missing file: /%s" % rel)
            continue
        actual_size = path.stat().st_size
        actual_hash = _sha256_file(path)
        if int(entry.get("size", -1)) != actual_size:
            errors.append("size mismatch: /%s (manifest=%s disk=%s)" % (
                rel, entry.get("size"), actual_size))
        if str(entry.get("sha256") or "") != actual_hash:
            errors.append("sha256 mismatch: /%s" % rel)
        if not compressed:
            continue
        ext = path.suffix.lower()
        if ext not in COMPRESSIBLE_EXT:
            continue
        gz = path.with_name(path.name + ".gz")
        if gz.is_file():
            try:
                raw = gzip.decompress(gz.read_bytes())
            except Exception as exc:
                errors.append("bad gzip: /%s.gz (%s)" % (rel, exc))
                raw = None
            if raw is not None:
                compressed_checked += 1
                if hashlib.sha256(raw).hexdigest() != actual_hash:
                    errors.append("stale gzip: /%s.gz differs from source" % rel)
        br = path.with_name(path.name + ".br")
        if br.is_file():
            raw = _brotli_decompress(br.read_bytes())
            if raw is None:
                br_skipped += 1
                warnings.append("brotli unavailable: skipped /%s.br" % rel)
            else:
                compressed_checked += 1
                if hashlib.sha256(raw).hexdigest() != actual_hash:
                    errors.append("stale brotli: /%s.br differs from source" % rel)
    return {
        "manifest": str(manifest_path),
        "manifest_version": manifest.get("version"),
        "files_checked": checked,
        "compressed_checked": compressed_checked,
        "brotli_skipped": br_skipped,
        "errors": errors,
        "warnings": warnings,
    }


def _is_skippable_url(url: str) -> bool:
    u = url.strip()
    if not u or u.startswith("#") or u.startswith("//"):
        return True
    low = u.lower()
    if low.startswith(("http://", "https://", "mailto:", "tel:", "data:", "javascript:", "blob:")):
        return True
    if "{{" in u or "{%" in u or u.startswith("${") or u.startswith("<"):
        return True
    if any(ch in u for ch in ("'", '"', "`")) or " + " in u or "+esc(" in u:
        return True
    return False


def _docs_target(docs: Path, page: Path, url: str) -> Optional[Path]:
    parsed = urlsplit(url)
    if parsed.scheme or parsed.netloc:
        return None
    path_part = unquote(parsed.path)
    if not path_part:
        return None
    if path_part.startswith("/"):
        rel = path_part.lstrip("/")
        is_abs = True
    else:
        rel = path_part
        is_abs = False
    if is_abs:
        if any(path_part == p or path_part.startswith(p) for p in SKIP_PREFIXES):
            return None
    target = (docs / rel) if is_abs else (page.parent / rel)
    try:
        target = target.resolve()
        docs_res = docs.resolve()
        relative = target.relative_to(docs_res).as_posix()
        target = _asset_path(docs_res, relative)
    except (ValueError, OSError):
        return target
    return target


def check_html_refs(docs: Path, pages: Iterable[Path], static_manifest: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    docs = Path(docs).resolve()
    known: Set[str] = set()
    if static_manifest:
        known = {str(e.get("path") or "").lstrip("/") for e in static_manifest.get("files") or []}
    errors: List[str] = []
    warnings: List[str] = []
    pages_checked = 0
    refs_checked = 0
    seen: Set[Tuple[str, str]] = set()
    for page in pages:
        page = Path(page)
        if not page.is_file():
            continue
        pages_checked += 1
        try:
            html = page.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            errors.append("cannot read page %s: %s" % (page, exc))
            continue
        for m in ATTR_RE.finditer(html):
            url = (m.group(2) or "").strip()
            if _is_skippable_url(url):
                continue
            target = _docs_target(docs, page, url)
            if target is None:
                continue
            key = (str(page), url)
            if key in seen:
                continue
            seen.add(key)
            refs_checked += 1
            ok = target.is_file()
            if not ok and target.is_dir():
                ok = (target / "index.html").is_file()
            if not ok:
                release_rel = unquote(urlsplit(url).path).lstrip("/")
                # Non-file paths (e.g. /reference/ routing handled by nginx alias)
                if release_rel in OPTIONAL_RELEASE_PATHS:
                    warnings.append("%s -> %s (optional release artifact absent)" % (page.relative_to(docs), url))
                elif str(target).startswith(str(docs)) and target.suffix == "":
                    warnings.append("%s -> %s (directory/route not present)" % (page.relative_to(docs), url))
                else:
                    errors.append("%s -> missing %s" % (page.relative_to(docs), url))
    return {
        "pages_checked": pages_checked,
        "refs_checked": refs_checked,
        "errors": errors,
        "warnings": warnings,
    }


def default_pages(docs: Path) -> List[Path]:
    docs = Path(docs)
    pages: List[Path] = []
    pages.extend(sorted(docs.glob("*.html")))
    for sub in ("analyze", "agent", "help", "examples"):
        base = docs / sub
        if base.is_dir():
            pages.extend(sorted(p for p in base.glob("*.html") if ".bak" not in p.name))
    return pages


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Verify static manifest, pre-compressed copies, and HTML refs")
    ap.add_argument("--docs", default=str(ROOT / "src/web/site"))
    ap.add_argument("--manifest", default=None)
    ap.add_argument("--compressed", dest="compressed", action="store_true", default=True)
    ap.add_argument("--no-compressed", dest="compressed", action="store_false")
    ap.add_argument("--html", dest="html", action="store_true", default=True)
    ap.add_argument("--no-html", dest="html", action="store_false")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    docs = Path(args.docs).resolve()
    manifest_path = Path(args.manifest).resolve() if args.manifest else docs / "manifest-static.json"
    report: Dict[str, Any] = {"src/web/site": str(docs), "compressed": args.compressed, "html": args.html}
    rc = 0
    manifest_doc = None
    if manifest_path.is_file():
        res = verify_manifest(docs, manifest_path, compressed=args.compressed)
        report["manifest_check"] = res
        if res["errors"]:
            rc = 1
        try:
            manifest_doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        except ValueError:
            manifest_doc = None
    else:
        report["manifest_check"] = {"errors": ["manifest missing: %s" % manifest_path]}
        rc = 1
    if args.html:
        pages = default_pages(docs)
        hres = check_html_refs(docs, pages, manifest_doc)
        report["html_check"] = hres
        if hres["errors"]:
            rc = 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        mc = report.get("manifest_check") or {}
        if "files_checked" in mc:
            print("manifest: %d files checked, %d compressed variants checked, %d errors, %d warnings" % (
                mc.get("files_checked", 0), mc.get("compressed_checked", 0),
                len(mc.get("errors") or []), len(mc.get("warnings") or [])))
        for e in (mc.get("errors") or [])[:30]:
            print("FAIL: " + e, file=sys.stderr)
        hc = report.get("html_check") or {}
        if hc:
            print("html: %d pages, %d refs checked, %d errors, %d warnings" % (
                hc.get("pages_checked", 0), hc.get("refs_checked", 0),
                len(hc.get("errors") or []), len(hc.get("warnings") or [])))
        for e in (hc.get("errors") or [])[:30]:
            print("FAIL: " + e, file=sys.stderr)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

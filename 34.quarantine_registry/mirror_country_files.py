# -*- coding: utf-8 -*-
"""Mirror QPD-hosted regulation files and accepted full_list documents.

Targets
-------
1. every file in docs/data/qpd_country_files.json countries[].files  (QPD hosted copies)
2. every found_doc with verdict == "full_list"                        (auto-found complete lists)

Outputs
-------
D:/acdrun/country_mirror/<country-slug>/<filename>
docs/data/country_files_mirror.json   manifest (sha256, bytes, content-type, status)
docs/downloads/qpd_regulation_files.zip
docs/downloads/auto_full_list_docs.zip
docs/downloads/country_regulations_all.zip

Usage:
    python 34.quarantine_registry/mirror_country_files.py [--limit N] [--sleep 0.3]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import ssl
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "docs" / "data" / "qpd_country_files.json"
MANIFEST = ROOT / "docs" / "data" / "country_files_mirror.json"
MIRROR = Path("D:/acdrun/country_mirror")
DOWNLOADS = ROOT / "docs" / "downloads"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
MAX_BYTES = 80 * 1024 * 1024


def slug(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s or "unknown")
    return s.strip("._")[:80] or "unknown"


def filename_from(url: str, ctype: str) -> str:
    name = unquote(urlparse(url).path.rsplit("/", 1)[-1]) or "document"
    name = slug(name)
    if "." not in name:
        if "pdf" in ctype:
            name += ".pdf"
        elif "html" in ctype:
            name += ".html"
        else:
            name += ".bin"
    return name


def fetch(url: str):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*",
                                               "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=90, context=ctx) as resp:
        ctype = resp.headers.get("Content-Type", "")
        data = resp.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise RuntimeError("file exceeds 80 MB cap")
    return ctype, data


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.3)
    args = ap.parse_args()

    data = json.loads(INDEX.read_text(encoding="utf-8"))
    targets = []
    for c in data["countries"]:
        for f in c.get("files", []):
            targets.append({"country": c["country"], "kind": "qpd", "url": f["url"],
                            "title": f.get("label", ""), "verdict": "qpd_hosted"})
        for d in c.get("found_docs", []):
            if d.get("verdict") == "full_list":
                targets.append({"country": c["country"], "kind": "auto_full", "url": d["url"],
                                "title": d.get("title", ""), "verdict": "full_list"})
    if args.limit:
        targets = targets[: args.limit]
    print("targets:", len(targets), flush=True)

    prev = {}
    if MANIFEST.exists():
        try:
            prev = {x["source_url"]: x for x in json.loads(MANIFEST.read_text(encoding="utf-8")).get("documents", [])}
        except Exception:
            prev = {}

    MIRROR.mkdir(parents=True, exist_ok=True)
    docs = []
    for i, t in enumerate(targets):
        url = t["url"]
        old = prev.get(url)
        if old and old.get("status") == "ok" and (MIRROR / old["local_path"]).exists():
            docs.append(old)
            continue
        outdir = MIRROR / slug(t["country"])
        outdir.mkdir(parents=True, exist_ok=True)
        try:
            ctype, body = fetch(url)
            name = filename_from(url, ctype)
            rel = str(Path(slug(t["country"])) / name)
            dest = MIRROR / rel
            if dest.exists() and dest.stat().st_size != len(body):
                dest = dest.with_name(dest.stem + "_2" + dest.suffix)
                rel = str(Path(slug(t["country"])) / dest.name)
            dest.write_bytes(body)
            rec = {"country": t["country"], "kind": t["kind"], "title": t["title"],
                   "source_url": url, "local_path": rel, "bytes": len(body),
                   "sha256": hashlib.sha256(body).hexdigest(), "content_type": ctype,
                   "status": "ok", "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            print("%3d/%d ok %s %s (%d KB)" % (i + 1, len(targets), t["country"].encode("ascii","replace").decode(),
                                               dest.name[:40], len(body) // 1024), flush=True)
        except Exception as exc:
            rec = {"country": t["country"], "kind": t["kind"], "title": t["title"],
                   "source_url": url, "local_path": "", "bytes": 0, "sha256": "",
                   "content_type": "", "status": "error", "error": str(exc)[:200],
                   "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            print("%3d/%d ERR %s %s" % (i + 1, len(targets), t["country"].encode("ascii","replace").decode(), str(exc)[:70]), flush=True)
        docs.append(rec)
        if (i + 1) % 10 == 0:
            MANIFEST.write_text(json.dumps({"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                            "n": len(docs), "documents": docs}, ensure_ascii=False), encoding="utf-8")
        time.sleep(args.sleep)

    ok = [d for d in docs if d["status"] == "ok"]
    MANIFEST.write_text(json.dumps({
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": ("Mirrored copies of QPD-hosted regulation files and auto-found full_list documents. "
                 "Local copies are for preservation; cite the source_url."),
        "n": len(docs), "n_ok": len(ok), "n_error": len(docs) - len(ok),
        "total_bytes": sum(d["bytes"] for d in ok),
        "documents": docs,
    }, ensure_ascii=False), encoding="utf-8")

    # ZIP packages
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    groups = [("qpd_regulation_files.zip", [d for d in ok if d["kind"] == "qpd"]),
              ("auto_full_list_docs.zip", [d for d in ok if d["kind"] == "auto_full"]),
              ("country_regulations_all.zip", ok)]
    for zname, items in groups:
        with zipfile.ZipFile(DOWNLOADS / zname, "w", zipfile.ZIP_DEFLATED) as z:
            for d in items:
                z.write(MIRROR / d["local_path"], arcname=d["local_path"])
        print("zip:", zname, len(items), "files", (DOWNLOADS / zname).stat().st_size // 1024, "KB")
    print("ok:", len(ok), "error:", len(docs) - len(ok), "bytes:", sum(d["bytes"] for d in ok))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

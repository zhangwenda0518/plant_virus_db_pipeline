# -*- coding: utf-8 -*-
"""Mirror every plant-virus-linked notification from the ePing/EPPO/IPPC pool.

Source: data/site/outbreak_context.json (10,083 events). We keep the entries
with a non-empty `virus_ictv_name` and a `source_url` — 643 documents as of
2026-11-27. That is the high-precision set: every document already mentions a
plant virus, so no second classification pass is needed.

Country resolution (in order):
  1. WTO notification code in the URL/title (e.g. G/SPS/N/BRA/2557, /SPS/NIC/)
     mapped through qpd_country_files.json's wto_docs, plus a small manual map
     for members QPD doesn't carry (TPKM/TUR/KOR/KGZ/KWT/SAU/EEC).
  2. `country_raw` from the event.
  3. "International".

Outputs:
  C:/pvdb_country_mirror_v2/<country>/<file>
  data/site/virus_notifications_mirror.json    manifest (sha256/bytes/status)

Usage:
    python src/knowledge/quarantine_registry/mirror_virus_notifications.py --limit 20
    python src/knowledge/quarantine_registry/mirror_virus_notifications.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import ssl
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVENTS = ROOT / "data" / "site" / "outbreak_context.json"
QPD = ROOT / "data" / "site" / "qpd_country_files.json"
MANIFEST = ROOT / "data" / "site" / "virus_notifications_mirror.json"
MIRROR = Path("C:/pvdb_country_mirror_v2")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
MAX_BYTES = 80 * 1024 * 1024
MANUAL_CODE = {
    "TPKM": "Taiwan, China",
    "TUR": "Turkey",
    "KOR": "Republic of Korea",
    "KGZ": "Kyrgyzstan",
    "KWT": "Kuwait",
    "SAU": "Saudi Arabia",
    "EEC": "Eurasian Economic Union",
    "EU": "European Union",
}
COUNTRY_FIX = {
    "united states": "United States of America",
    "usa": "United States of America",
    "russia": "Russian Federation",
    "south korea": "Republic of Korea",
    "korea": "Republic of Korea",
    "vietnam": "Viet Nam",
    "czech republic": "Czechia",
    "taiwan": "Taiwan, China",
    "the netherlands": "Netherlands",
    "netherlands": "Netherlands",
    "uk": "United Kingdom",
    "uae": "United Arab Emirates",
}


def norm_country(name: str) -> str:
    n = re.sub(r"^the\s+", "", (name or "").strip(), flags=re.I)
    if not n:
        return "International"
    fixed = COUNTRY_FIX.get(n.lower())
    if fixed:
        return fixed
    return n.title() if n.islower() else n


def slug(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s or "unknown").strip("._")
    return s[:80] or "unknown"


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


def resolve_url(url: str) -> str:
    """docs.wto.org directdoc.asp needs the DirectDoc2 endpoint."""
    if "docs.wto.org" not in url:
        return url
    m = re.search(r"DDFDocuments/(.+)$", url, re.I)
    if not m:
        return url
    path = m.group(1).strip().lstrip("/").lower()
    if path.startswith("t/"):
        path = path[2:]
    return ("https://docs.wto.org/dol2fe/Pages/SS/directdoc2.aspx?filename="
            + quote("t:/" + path, safe="") + "&language=E")


def fetch(url: str) -> tuple[str, bytes]:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=90, context=ctx) as resp:
        ctype = resp.headers.get("Content-Type", "")
        data = resp.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise RuntimeError("file exceeds 80 MB cap")
    return ctype, data


def code_of(ev: dict) -> str:
    u = ev.get("source_url") or ""
    for pat in (r"SPS/N([A-Z]{2,4})\d", r"SPS/([A-Z]{2,4})/",
                r"TBT/N([A-Z]{2,4})\d", r"TBT/([A-Z]{2,4})/"):
        m = re.search(pat, u)
        if m:
            return m.group(1)
    m = re.search(r"G/(?:SPS|TBT)/N/([A-Z]+)/", ev.get("title") or "")
    return m.group(1) if m else ""


def load_code_map() -> dict:
    qpd = json.loads(QPD.read_text(encoding="utf-8"))
    out = {}
    for c in qpd.get("countries", []):
        for w in c.get("wto_docs") or []:
            m = re.search(r"G/(?:SPS|TBT)/N/([A-Z]+)/", w.get("symbol") or "")
            if m:
                out.setdefault(m.group(1), c["country"])
    out.update(MANUAL_CODE)
    return out


def kind_of(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "wto.org" in host:
        return "wto"
    if "eppo.int" in host:
        return "eppo"
    if "ippc.int" in host:
        return "ippc"
    return "other"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.35)
    ap.add_argument("--retries", type=int, default=3)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    events = json.loads(EVENTS.read_text(encoding="utf-8"))
    code_map = load_code_map()
    virus = [x for x in events
             if (x.get("virus_ictv_name") or "").strip()
             and (x.get("source_url") or "").strip()]
    seen, targets = set(), []
    for ev in virus:
        url = ev["source_url"].strip()
        if url in seen:
            continue
        seen.add(url)
        code = code_of(ev)
        country = code_map.get(code) if code else None
        country = country or norm_country(ev.get("country_raw") or "")
        targets.append({"country": country, "iso3": ev.get("country_iso3") or "",
                        "code": code, "kind": kind_of(url), "url": url,
                        "title": (ev.get("title") or "")[:200],
                        "virus": ev.get("virus_ictv_name") or "",
                        "date": ev.get("date") or "",
                        "category": ev.get("category") or ""})
    if args.limit:
        targets = targets[:args.limit]
    print("targets:", len(targets), flush=True)

    prev = {}
    if MANIFEST.exists():
        try:
            prev = {x["source_url"]: x for x in
                    json.loads(MANIFEST.read_text(encoding="utf-8")).get("documents", [])}
        except Exception:
            prev = {}

    MIRROR.mkdir(parents=True, exist_ok=True)
    docs = []
    for i, t in enumerate(targets):
        old = prev.get(t["url"])
        if old and old.get("status") == "ok" and (MIRROR / old["local_path"]).exists():
            old.update({k: t[k] for k in ("country", "kind", "virus", "date", "category")})
            docs.append(old)
            continue
        outdir = MIRROR / slug(t["country"])
        outdir.mkdir(parents=True, exist_ok=True)
        rec = {"country": t["country"], "iso3": t["iso3"], "code": t["code"],
               "kind": t["kind"], "title": t["title"], "virus": t["virus"],
               "date": t["date"], "category": t["category"], "source_url": t["url"]}
        last = None
        for attempt in range(args.retries):
            try:
                ctype, body = fetch(resolve_url(t["url"]))
                if body[:2] == b"PK":
                    ext = ".docx"
                elif body[:4] == b"%PDF":
                    ext = ".pdf"
                elif b"<html" in body[:500].lower() or "html" in ctype.lower():
                    ext = ".html"
                else:
                    ext = "." + (filename_from(t["url"], ctype).rsplit(".", 1)[-1]
                                 if "." in filename_from(t["url"], ctype) else "bin")
                base = slug(t["title"]) if t["kind"] == "wto" else \
                    Path(filename_from(t["url"], ctype)).stem
                name = (base or "document") + ext
                rel = str(Path(slug(t["country"])) / name)
                dest = MIRROR / rel
                if dest.exists() and dest.read_bytes() != body:
                    dest = dest.with_name(dest.stem + "_2" + dest.suffix)
                    rel = str(Path(slug(t["country"])) / dest.name)
                dest.write_bytes(body)
                rec.update({"local_path": rel, "bytes": len(body),
                            "sha256": hashlib.sha256(body).hexdigest(),
                            "content_type": ctype, "status": "ok",
                            "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
                print("%3d/%d ok %-22s %-8s %-8s %5dKB %s" % (
                    i + 1, len(targets), t["country"][:22], t["kind"],
                    t["virus"][:18], len(body) // 1024, name[:34]), flush=True)
                last = None
                break
            except Exception as exc:  # noqa: BLE001
                last = str(exc)[:200]
                time.sleep(1.5 * (attempt + 1))
        if last is not None:
            rec.update({"local_path": "", "bytes": 0, "sha256": "",
                        "content_type": "", "status": "error", "error": last,
                        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
            print("%3d/%d ERR %-22s %-8s %s" % (
                i + 1, len(targets), t["country"][:22], t["kind"], last[:70]), flush=True)
        docs.append(rec)
        if (i + 1) % 5 == 0:
            MANIFEST.write_text(json.dumps({
                "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "note": "Plant-virus-linked ePing/EPPO/IPPC notifications, mirrored for the country regulation corpus.",
                "n": len(docs), "documents": docs}, ensure_ascii=False), encoding="utf-8")
        time.sleep(args.sleep)

    ok = [d for d in docs if d["status"] == "ok"]
    MANIFEST.write_text(json.dumps({
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "Plant-virus-linked ePing/EPPO/IPPC notifications, mirrored for the country regulation corpus.",
        "n": len(docs), "n_ok": len(ok), "n_error": len(docs) - len(ok),
        "total_bytes": sum(d["bytes"] for d in ok),
        "documents": docs}, ensure_ascii=False), encoding="utf-8")
    import collections
    print("done ok=%d err=%d countries=%d bytes=%.1fMB" % (
        len(ok), len(docs) - len(ok), len({d["country"] for d in ok}),
        sum(d["bytes"] for d in ok) / 1e6), flush=True)
    print("by kind:", dict(collections.Counter(d["kind"] for d in ok)), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

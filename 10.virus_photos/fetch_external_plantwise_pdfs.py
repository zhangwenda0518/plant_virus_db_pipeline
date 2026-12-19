# -*- coding: utf-8 -*-
"""Download the external PDFs referenced by Plantwise "External Factsheet"
records (10.5555/... HTML shells), so their photos can be extracted with the
same pipeline as the CABI-hosted PDFs.

Input
-----
    plantwise_harvest/html/*.html          saved abstract pages
    plantwise_harvest/plantwise_items.jsonl

Each page may link to one or more external PDFs (publisher/extension sites,
web.archive.org snapshots).  The script normalises the URL list, remembers
which DOI(s) referenced each PDF, and downloads with a direct request first,
then through the local VPN proxy (needed for archive.org / some US hosts).

Output
------
    plantwise_harvest/external_pdf/<md5>.pdf
    plantwise_harvest/external_pdf_manifest.jsonl

Manifest fields: url, pdf, bytes, ok, error, dois, viruses, titles.

Usage
-----
    python fetch_external_plantwise_pdfs.py
    python fetch_external_plantwise_pdfs.py --proxy http://127.0.0.1:17891
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
HARVEST = os.path.join(HERE, "plantwise_harvest")
HTML_DIR = os.path.join(HARVEST, "html")
OUT_DIR = os.path.join(HARVEST, "external_pdf")
MANIFEST = os.path.join(HARVEST, "external_pdf_manifest.jsonl")
ITEMS = os.path.join(HARVEST, "plantwise_items.jsonl")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")


def load_items():
    rows = {}
    if os.path.exists(ITEMS):
        with open(ITEMS, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:  # noqa: BLE001
                    continue
                rows[(r.get("doi") or "").strip()] = r
    return rows


def collect():
    """url -> {'dois': set, 'viruses': set, 'titles': set}"""
    refs = {}
    for path in glob.glob(os.path.join(HTML_DIR, "*.html")):
        h = open(path, encoding="utf-8", errors="replace").read()
        doi = os.path.basename(path)[:-5].replace("_", "/", 1)
        for url in re.findall(r'href="(https?://[^"]+?\.pdf[^"]*)"', h, re.I):
            url = url.split("#")[0].strip()
            if not url.lower().startswith(("http://", "https://")):
                continue
            r = refs.setdefault(url, {"dois": set(), "viruses": set(), "titles": set()})
            r["dois"].add(doi)
    return refs


def curl_fetch(url):
    """Fallback for hosts that reject python-requests TLS/headers."""
    fd, tmp = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        p = subprocess.run(
            ["curl", "-sL", "--max-time", "90", "-A", UA, "-o", tmp,
             "-w", "%{http_code}", url],
            capture_output=True, text=True, timeout=120)
        code = (p.stdout or "").strip()
        if code == "200" and os.path.getsize(tmp) > 20000:
            with open(tmp, "rb") as f:
                blob = f.read()
            if blob[:4] == b"%PDF":
                return blob, ""
        return None, f"curl HTTP {code}"
    except Exception as e:  # noqa: BLE001
        return None, f"curl {str(e)[:100]}"
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def fetch(url, proxy):
    headers = {"User-Agent": UA, "Accept": "application/pdf,*/*;q=0.8"}
    attempts = [None]
    if proxy:
        attempts.append({"http": proxy, "https": proxy})
    last = ""
    for proxies in attempts:
        try:
            r = requests.get(url, headers=headers, proxies=proxies, timeout=60,
                             allow_redirects=True)
            if r.status_code == 200 and r.content[:4] == b"%PDF":
                return r.content, ""
            last = f"HTTP {r.status_code} {r.headers.get('Content-Type','')[:30]}"
        except Exception as e:  # noqa: BLE001
            last = str(e)[:120]
        time.sleep(1)
    blob, err = curl_fetch(url)
    return (blob, "") if blob else (None, last + " | " + err)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--proxy", default=os.environ.get("BUGWOOD_PROXY", "http://127.0.0.1:17891"))
    ap.add_argument("--delay", type=float, default=0.5)
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    items = load_items()
    refs = collect()
    print(f"unique external PDF urls: {len(refs)}")

    out = open(MANIFEST, "w", encoding="utf-8")
    ok = bad = 0
    for i, (url, meta) in enumerate(sorted(refs.items()), 1):
        # enrich virus/title from the first referring item
        viruses, titles = [], []
        for doi in meta["dois"]:
            it = items.get(doi, {})
            v = (it.get("virus_subtitle") or it.get("title") or "").strip()
            if v:
                viruses.append(v)
            t = (it.get("title") or "").strip()
            if t:
                titles.append(t)
        name = hashlib.md5(url.encode("utf-8")).hexdigest()[:16] + ".pdf"
        path = os.path.join(OUT_DIR, name)
        rec = {
            "url": url,
            "pdf": f"plantwise_harvest/external_pdf/{name}",
            "dois": sorted(meta["dois"]),
            "viruses": viruses,
            "titles": titles,
        }
        if os.path.exists(path) and os.path.getsize(path) > 20000:
            rec["bytes"] = os.path.getsize(path)
            rec["ok"] = True
            ok += 1
        else:
            blob, err = fetch(url, args.proxy)
            if blob:
                with open(path + ".tmp", "wb") as f:
                    f.write(blob)
                os.replace(path + ".tmp", path)
                rec["bytes"] = len(blob)
                rec["ok"] = True
                ok += 1
            else:
                rec["ok"] = False
                rec["error"] = err
                bad += 1
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out.flush()
        print(f"  {i}/{len(refs)} {'OK ' if rec['ok'] else 'ERR'} {url[:80]}"
              f" {rec.get('bytes', 0)//1024} KB", flush=True)
        time.sleep(args.delay)
    out.close()
    print(f"done: {ok} downloaded, {bad} failed -> {OUT_DIR}")


if __name__ == "__main__":
    main()

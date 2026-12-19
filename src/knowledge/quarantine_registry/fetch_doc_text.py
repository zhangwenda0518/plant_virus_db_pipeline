# -*- coding: utf-8 -*-
"""Download a document and print its text (PDF via pdftotext, else HTML-stripped).

Manual-review helper: uses a browser user agent, follows redirects, caps size.

Usage:
    python src/knowledge/quarantine_registry/fetch_doc_text.py URL [--chars 1500]
"""
from __future__ import annotations

import argparse
import html
import os
import re
import subprocess
import ssl
import sys
import tempfile
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def get(url: str, dest: str) -> tuple[str, bytes]:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9",
        "Referer": url,
    })
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
        ctype = resp.headers.get("Content-Type", "")
        data = resp.read(20 * 1024 * 1024)
    with open(dest, "wb") as fh:
        fh.write(data)
    return ctype, data


def pdf_text(path: str) -> str:
    exe = "pdftotext"
    try:
        out = subprocess.run([exe, "-l", "80", "-enc", "UTF-8", path, "-"],
                             capture_output=True, timeout=90)
        return out.stdout.decode("utf-8", "replace")
    except Exception as exc:
        return "pdftotext error: %s" % exc


def html_text(data: bytes) -> str:
    text = data.decode("utf-8", "replace")
    text = re.sub(r"<script.*?</script>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--chars", type=int, default=1500)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    fd, tmp = tempfile.mkstemp(suffix=".bin")
    os.close(fd)
    try:
        ctype, data = get(args.url, tmp)
        looks_pdf = data[:5] == b"%PDF-" or "pdf" in ctype.lower()
        text = pdf_text(tmp) if looks_pdf else html_text(data)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        print("ctype=%s bytes=%d chars=%d pdf=%s" % (ctype, len(data), len(text), looks_pdf))
        print(text[: args.chars])
    except Exception as exc:
        print("ERROR:", exc)
        return 1
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

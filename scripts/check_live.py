#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Live health check for the Plant Virus Database platform.

Probes the 16 user-facing module pages, the REST API v1 liveness endpoint
(/api/v1/health) and the knowledge-base stats endpoint (/knowledge/stats).

Standard library only (urllib), so it runs on any Python 3.6+ with no pip
install. ASCII-safe output.

Exit status: 0 = every probe passed, 1 = at least one probe failed.

Examples:
    python scripts/check_live.py
    python scripts/check_live.py --base http://39.106.101.94
    python scripts/check_live.py --base http://127.0.0.1 --only api
    python scripts/check_live.py --timeout 60
"""

import argparse
import json
import socket
import sys
import time
import urllib.error
import urllib.request

USER_AGENT = "pvdb-check-live/1.0 (+urllib)"


def _ascii(text):
    """Force ASCII output (locale error strings, odd URLs) without losing bytes."""
    if not isinstance(text, str):
        text = str(text)
    return text.encode("ascii", "backslashreplace").decode("ascii")


# 16 main site routes (trailing slash as served by nginx/static root).
SITE_ROUTES = [
    "/",
    "/reference/",
    "/explorer/",
    "/primers/",
    "/relations/",
    "/vector/",
    "/eve/",
    "/identify/",
    "/photos/",
    "/genes/",
    "/pamirdb/",
    "/reference/phylo/",
    "/structures3d/",
    "/onekp/",
    "/literature/",
    "/knowledge/",
]

# Extra probes: REST API liveness, knowledge-base stats, research UI, agent
# health and the redacted trace page.
EXTRA_ROUTES = [
    "/api/v1/health",
    "/knowledge/stats",
    "/knowledge/research",
    "/api/agent/health",
    "/workflow/",
    "/agent-log/",
]

# Paths whose body must be JSON. Mapping: path -> required key/value pairs.
JSON_KEYS = {
    "/api/v1/health": ("status", "ok"),
    "/api/agent/health": ("status", "ok"),
}

# Soft-failure markers: a 200 page that actually says the upstream is down.
BAD_BODY_MARKERS = (
    b"502 Bad Gateway",
    b"504 Gateway Time-out",
    b"503 Service Temporarily Unavailable",
)


class Probe(object):
    def __init__(self, path):
        self.path = path
        self.ok = False
        self.code = None
        self.elapsed_ms = 0.0
        self.detail = ""
        self.size = 0


def _read_body(resp):
    # Cap the read: some pages are large and we only need a prefix plus size.
    chunks = []
    total = 0
    while True:
        chunk = resp.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if len(chunks) < 32:  # keep at most ~2 MB in memory for validation
            chunks.append(chunk)
    return b"".join(chunks), total


def probe(base, path, timeout):
    p = Probe(path)
    url = base.rstrip("/") + path
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept": "*/*"})
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            p.code = resp.getcode()
            body, p.size = _read_body(resp)
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
            final_url = resp.geturl()
    except urllib.error.HTTPError as exc:
        p.code = exc.code
        try:
            body, p.size = _read_body(exc)
        except Exception:
            body = b""
        ctype = (exc.headers.get("Content-Type") if exc.headers else "") or ""
        ctype = ctype.split(";")[0].strip()
        final_url = url
        p.detail = "HTTP %s" % exc.code
    except urllib.error.URLError as exc:
        p.elapsed_ms = (time.time() - started) * 1000.0
        p.detail = "connection error: %s" % _ascii(exc.reason)
        return p
    except socket.timeout:
        p.elapsed_ms = (time.time() - started) * 1000.0
        p.detail = "timeout after %ss" % timeout
        return p
    except Exception as exc:  # noqa: BLE001 - report, never crash the run
        p.elapsed_ms = (time.time() - started) * 1000.0
        p.detail = "%s: %s" % (type(exc).__name__, _ascii(exc))
        return p

    p.elapsed_ms = (time.time() - started) * 1000.0

    if p.code != 200:
        p.detail = "HTTP %s" % p.code
        if final_url and final_url != url:
            p.detail += " (final %s)" % final_url
        return p

    if p.size == 0:
        p.detail = "empty body"
        return p

    for marker in BAD_BODY_MARKERS:
        if marker in body:
            p.detail = "upstream error page in body: %s" % marker.decode("ascii")
            return p

    want = JSON_KEYS.get(path)
    if want is not None:
        try:
            payload = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            p.detail = "expected JSON, got %s" % (ctype or "unknown content type")
            return p
        key, value = want
        if not isinstance(payload, dict) or payload.get(key) != value:
            p.detail = "JSON ok but %r != %r" % (key, value)
            return p
        p.detail = "json %s=%s" % (key, value)
    elif path.endswith("/stats"):
        try:
            json.loads(body.decode("utf-8", "replace"))
            p.detail = "json ok"
        except ValueError:
            p.detail = "expected JSON, got %s" % (ctype or "unknown content type")
            return p
    else:
        p.detail = "%s %d B" % (ctype or "unknown", p.size)

    p.ok = True
    return p


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Probe the Plant Virus DB live site and REST API.")
    parser.add_argument("--base", default="http://39.106.101.94",
                        help="base URL (default: http://39.106.101.94)")
    parser.add_argument("--timeout", type=float, default=60.0,
                        help="per-request timeout in seconds (default: 60; "
                             "/vector/ can take 10-40s)")
    parser.add_argument("--only", choices=("all", "site", "api"), default="all",
                        help="probe only site pages, only API/extra endpoints, "
                             "or everything (default: all)")
    args = parser.parse_args(argv)

    if args.only == "site":
        routes = list(SITE_ROUTES)
    elif args.only == "api":
        routes = list(EXTRA_ROUTES)
    else:
        routes = list(SITE_ROUTES) + list(EXTRA_ROUTES)

    base = args.base.rstrip("/")
    print("base: %s   timeout: %gs   probes: %d"
          % (_ascii(base), args.timeout, len(routes)))
    print("-" * 78)

    started = time.time()
    results = []
    for path in routes:
        p = probe(base, path, args.timeout)
        results.append(p)
        tag = "PASS" if p.ok else "FAIL"
        print("[%s] %-3s %8.1f ms  %-22s %s"
              % (tag, p.code if p.code is not None else "---",
                 p.elapsed_ms, _ascii(path), _ascii(p.detail)))
        sys.stdout.flush()

    elapsed = time.time() - started
    passed = sum(1 for p in results if p.ok)
    failed = len(results) - passed
    print("-" * 78)
    print("summary: %d passed, %d failed, %.1fs total" % (passed, failed, elapsed))
    if failed:
        print("failed endpoints:")
        for p in results:
            if not p.ok:
                print("  %s -> %s" % (_ascii(p.path), _ascii(p.detail)))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

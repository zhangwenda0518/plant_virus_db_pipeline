#!/usr/bin/env python3
"""Detect credential-looking text in a git diff (default) or in the tracked tree.

Usage
-----
    git diff -U0 | python scripts/check_secrets.py          # pre-commit mode
    python scripts/check_secrets.py --all                   # scan tracked files
    python scripts/check_secrets.py --all --root .          # explicit root

Design notes
------------
* Patterns are intentionally stricter than the old version: any password value
  of >= 6 characters is flagged, including values with ``+``/``/``/``=``.
* Known-leaked values are stored as SHA-256 fingerprints, never as literals.
* Output masks the candidate value; the full secret is never echoed to logs.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

# SHA-256 of credentials that have appeared in this repository's history.
# Keeping hashes (not literals) blocks re-adding them without republishing them.
KNOWN_LEAKED_SHA256 = {
    # old NCBI API key (80a47d…)
    "450eece4f4309e45ff65ccd3bf01310bf9fe63cda9f963cc73047700b53a4088",
    # old ECS root password (ZWD…)
    "c92a17ab3d6726f625158732f50c4ec6af4b64591439263860e903d443d96dff",
    # DeepSeek key previously committed in src/knowledge/symptom_harvest
    "5258d6aa038f870d2c743286f392e59c355dde26fd5b324b38bee07c676ba89b",
    # DeepSeek key previously committed in the literature archive
    "544aa61f4577084943878821cace93a2919524bfcf1c0ec174de9eb35a9c90df",
    # GPU host root password previously committed in src/tools/rna_structure
    "30b958fede72f9e431fe5fd916c7db95d1846e42a7cb4d392fd58e360d779a41",
}

PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}"), "OpenAI/DeepSeek-style API key"),
    (re.compile(r"\bghp_[A-Za-z0-9]{20,}|\bgho_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"), "GitHub token"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"), "private key block"),
    (
        re.compile(
            r"(?:api[_-]?key|apikey|password|passwd|secret|token|access[_-]?key)"
            r"\s*[=:]\s*[\"'][^\"'\s]{6,}[\"']",
            re.I,
        ),
        "hardcoded credential assignment",
    ),
    (re.compile(r"(?:\d{1,3}\.){3}\d{1,3}\s*\(?\s*(?:密码|password|口令)", re.I), "IP + password"),
    (re.compile(r"root@[\w.\-]+[: ]\s*\(?\s*(?:密码|password)", re.I), "root + plaintext password"),
    (re.compile(r"Authorization\s*:\s*Bearer\s+[A-Za-z0-9._\-]{20,}", re.I), "bearer token"),
]

PLACEHOLDER_HINTS = (
    "check_secrets: ignore",
    "example",
    "placeholder",
    "your-api",
    "your_api",
    "your-key",
    "changeme",
    "os.environ",
    "environ.get",
    "${",
    "{{",
    "<redacted",
    "xxxx",
    "占位",
    "test-key",
    "dummy",
)

SKIP_EXT = {
    ".pyc", ".pyo", ".so", ".dll", ".exe", ".bin", ".zip", ".gz", ".bz2", ".xz",
    ".pdf", ".docx", ".xlsx", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg",
    ".woff", ".woff2", ".ttf", ".eot", ".ico", ".mp4", ".mov", ".npz", ".npy",
    ".pdb", ".cif", ".gb", ".gbk", ".fasta", ".fa", ".faa", ".ffn", ".fna",
}
SKIP_DIRS = {
    ".git", "node_modules", "vendor", "site-packages", "dist-packages",
    "_backup", "_archive", "archive", "tmp", "cache", ".cache",
}

# Default repo-wide scan: executable/configuration sources.  Downloaded HTML,
# test fixtures and vendored JS produce too many false positives (CSRF tokens,
# third-party API keys embedded in saved pages); pass --include-text to scan them.
SOURCE_EXT = {
    ".py", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".service", ".conf", ".cfg", ".ini", ".toml", ".yml", ".yaml", ".env",
}


def _mask(value: str) -> str:
    value = value.strip()
    if len(value) <= 8:
        return value[:2] + "…" + f"({len(value)} chars)"
    return value[:6] + "…" + f"({len(value)} chars)"


def _is_placeholder(text: str) -> bool:
    low = text.lower()
    return any(h in low for h in PLACEHOLDER_HINTS)


def _scan_line(line: str, where: str) -> list[str]:
    hits: list[str] = []
    if _is_placeholder(line):
        return hits
    for pat, label in PATTERNS:
        m = pat.search(line)
        if m:
            hits.append(f"  [{label}] {where}: {_mask(m.group(0))}")
    # Fingerprint check for known leaked values that do not match a pattern.
    for token in re.findall(r"[A-Za-z0-9@_+\-/.]{6,}", line):
        digest = hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()
        if digest in KNOWN_LEAKED_SHA256:
            hits.append(f"  [known leaked credential] {where}: {_mask(token)}")
    return hits


def scan_diff() -> int:
    hits: list[str] = []
    data = sys.stdin.buffer.read().decode("utf-8", "replace")
    for line in data.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            hits.extend(_scan_line(line[1:], "diff"))
    return _report(hits)


def scan_tree(root: Path, include_text: bool = False) -> int:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "-z"], stderr=subprocess.DEVNULL
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"[FAIL] cannot list tracked files: {exc}")
        return 2
    hits: list[str] = []
    scanned = 0
    for raw in out.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8", "replace")
        p = root / rel
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.suffix.lower() in SKIP_EXT:
            continue
        if not include_text and p.suffix.lower() not in SOURCE_EXT:
            continue
        try:
            if p.stat().st_size > 2 * 1024 * 1024:
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        scanned += 1
        for lineno, line in enumerate(text.splitlines(), 1):
            hits.extend(_scan_line(line, f"{rel}:{lineno}"))
    print(f"[INFO] scanned {scanned} tracked text files")
    return _report(hits)


def _report(hits: list[str]) -> int:
    if not hits:
        print("[PASS] no credential-like strings")
        return 0
    seen: set[str] = set()
    for hit in hits:
        if hit not in seen:
            print(hit)
            seen.add(hit)
    print(f"[FAIL] {len(seen)} credential-like finding(s)")
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--all", action="store_true", help="scan tracked source/config files instead of stdin")
    ap.add_argument("--include-text", action="store_true", help="with --all, also scan HTML/JSON/MD/JS")
    ap.add_argument("--root", default=".", help="repository root for --all")
    args = ap.parse_args(argv)
    if args.all:
        return scan_tree(Path(args.root).resolve(), include_text=args.include_text)
    return scan_diff()


if __name__ == "__main__":
    sys.exit(main())

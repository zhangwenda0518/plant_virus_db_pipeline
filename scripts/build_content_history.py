#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build revision history for content/overlays from Git.

Each overlay file is a community revision layer for one virus page.  The Git
history is the source of truth: this script reads commits touching the file,
stores old snapshots and unified diffs in docs/data/content_history/, and writes
an index consumed by /history/.

Usage:
  python scripts/build_content_history.py
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERLAYS = ROOT / "content" / "overlays"
OUT = ROOT / "docs" / "data" / "content_history"
REPO = "https://github.com/zhangwenda0518/plant_virus_db_pipeline"


def git(*args):
    return subprocess.run(
        ["git", *args], cwd=ROOT, text=True, encoding="utf-8",
        errors="replace", capture_output=True, check=False,
    ).stdout.strip()


def parse_name(path: Path):
    parts = path.name.split(".")
    if len(parts) < 3 or parts[-1] != "json":
        return None, None
    lang = parts[-2]
    if lang not in ("zh", "en"):
        return None, None
    return ".".join(parts[:-2]), lang


def revisions_for(path: Path):
    rel = path.relative_to(ROOT).as_posix()
    log = git("log", "--follow", "--format=%H%x1f%an%x1f%ad%x1f%s",
              "--date=iso", "--", rel)
    rows = []
    for line in log.splitlines():
        parts = line.split("\x1f")
        if len(parts) < 4:
            continue
        sha, author, date, message = parts[0], parts[1], parts[2], parts[3]
        raw = git("show", "%s:%s" % (sha, rel))
        try:
            snapshot = json.loads(raw)
        except Exception:
            snapshot = {"_raw": raw}
        pretty = json.dumps(snapshot, ensure_ascii=False, indent=1, sort_keys=True)
        rows.append({
            "sha": sha,
            "short": sha[:8],
            "author": author,
            "date": date,
            "message": message,
            "snapshot": snapshot,
            "pretty": pretty,
            "github": "%s/commit/%s" % (REPO, sha),
        })
    rows.sort(key=lambda x: x["date"], reverse=True)
    # diffs: compare each revision with the previous older one
    for i, row in enumerate(rows):
        older = rows[i + 1] if i + 1 < len(rows) else None
        if older:
            diff = difflib.unified_diff(
                older["pretty"].splitlines(), row["pretty"].splitlines(),
                fromfile=older["short"], tofile=row["short"], lineterm="",
            )
            row["diff"] = "\n".join(diff)
        else:
            row["diff"] = ""
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    pages = []
    files = []
    for path in sorted(OVERLAYS.glob("*.json")):
        slug, lang = parse_name(path)
        if not slug:
            continue
        rows = revisions_for(path)
        if not rows:
            # uncommitted overlay: expose it as a working-tree preview
            try:
                snapshot = json.load(open(path, encoding="utf-8"))
            except Exception:
                continue
            pretty = json.dumps(snapshot, ensure_ascii=False, indent=1, sort_keys=True)
            rows = [{
                "sha": "worktree", "short": "worktree",
                "author": "uncommitted", "date": "—",
                "message": "Uncommitted overlay / 未提交的社区修订",
                "snapshot": snapshot, "pretty": pretty, "github": "", "diff": "",
            }]
        payload = {"schema": "pvdb-content-history/1", "slug": slug, "lang": lang,
                   "file": path.relative_to(ROOT).as_posix(), "revisions": rows}
        (outdir / ("%s.%s.json" % (slug, lang))).write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        latest = rows[0]
        pages.append({
            "slug": slug, "lang": lang,
            "file": path.relative_to(ROOT).as_posix(),
            "data": "%s.%s.json" % (slug, lang),
            "revisions": len(rows),
            "latest_sha": latest["short"],
            "latest_author": latest["author"],
            "latest_date": latest["date"],
            "latest_message": latest["message"],
            "github": "%s/blob/main/%s" % (REPO, path.relative_to(ROOT).as_posix()),
        })
    (outdir / "index.json").write_text(json.dumps({
        "schema": "pvdb-content-history-index/1",
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "repo": REPO,
        "pages": pages,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("history pages", len(pages), "->", outdir, flush=True)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Backfill English translations for literature weekly/monthly AI digests.

Existing digest JSONs only carry `ai_summary` (Chinese). This script adds
`ai_summary_en` by translating each non-empty summary with the configured LLM,
so the site can show English summaries when the UI language is English.

Usage (on the server, where LLM_API_KEY is configured):
    python3 backfill_digest_en.py                 # fill missing translations
    python3 backfill_digest_en.py --dry-run       # report only
    python3 backfill_digest_en.py --limit 10      # test on 10 files
    python3 backfill_digest_en.py --force         # re-translate everything

The write is atomic (temp file + os.replace); rerunning is idempotent.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import WEB_DATA_DIR, LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_DELAY
from summarize_papers import translate_digest


def iter_digest_files(data_dir: Path, only: str = ""):
    for sub in ("weekly", "monthly"):
        if only and only != sub:
            continue
        folder = data_dir / sub
        if not folder.is_dir():
            continue
        for f in sorted(folder.glob("*.json")):
            if f.name == "index.json":
                continue
            yield sub, f


def atomic_write_json(path: Path, doc: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def main() -> int:
    ap = argparse.ArgumentParser(description="Backfill English AI digest summaries")
    ap.add_argument("--data-dir", default=str(WEB_DATA_DIR),
                    help="Directory containing weekly/ and monthly/ (default: web/data)")
    ap.add_argument("--only", choices=["weekly", "monthly"], default="",
                    help="Limit to one digest type")
    ap.add_argument("--limit", type=int, default=0, help="Max files to translate (0 = all)")
    ap.add_argument("--force", action="store_true", help="Re-translate even if ai_summary_en exists")
    ap.add_argument("--dry-run", action="store_true", help="Report what would be translated")
    ap.add_argument("--sleep", type=float, default=LLM_DELAY or 0,
                    help="Seconds to sleep between LLM calls")
    args = ap.parse_args()

    if not LLM_API_KEY and not args.dry_run:
        print("ERROR: LLM_API_KEY is not set; refusing to run without an LLM key.",
              file=sys.stderr)
        return 2

    data_dir = Path(args.data_dir)
    if not data_dir.is_dir():
        print(f"ERROR: data dir not found: {data_dir}", file=sys.stderr)
        return 2

    todo = []
    for sub, f in iter_digest_files(data_dir, args.only):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"SKIP  {sub}/{f.name}: unreadable ({e})")
            continue
        if not isinstance(doc, dict):
            continue
        zh = (doc.get("ai_summary") or "").strip()
        en = (doc.get("ai_summary_en") or "").strip()
        if not zh:
            continue
        if en and not args.force:
            continue
        todo.append((sub, f, doc))
    if args.limit and args.limit > 0:
        todo = todo[:args.limit]

    print(f"Digest files needing English: {len(todo)}")
    if args.dry_run:
        for sub, f, doc in todo[:50]:
            key = doc.get("week") or doc.get("month") or f.stem
            print(f"  would translate {sub}/{f.name} ({key}, {len(doc.get('ai_summary') or '')} chars)")
        return 0

    ok = fail = 0
    for i, (sub, f, doc) in enumerate(todo, 1):
        key = doc.get("week") or doc.get("month") or f.stem
        print(f"[{i}/{len(todo)}] {sub}/{f.name} ({key}) ...", flush=True)
        en = translate_digest(
            doc.get("ai_summary") or "",
            model=os.environ.get("LLM_MODEL") or LLM_MODEL,
            base_url=os.environ.get("LLM_BASE_URL") or LLM_BASE_URL,
            api_key=os.environ.get("LLM_API_KEY") or LLM_API_KEY,
        )
        if not en.strip():
            print(f"  FAILED {sub}/{f.name}: empty translation")
            fail += 1
            continue
        doc["ai_summary_en"] = en.strip()
        atomic_write_json(f, doc)
        print(f"  ok ({len(en)} chars)")
        ok += 1
        if args.sleep:
            time.sleep(args.sleep)

    print(f"Done: {ok} translated, {fail} failed, {ok + fail} attempted")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())

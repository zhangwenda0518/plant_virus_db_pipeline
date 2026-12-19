#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Audit pre-generated AI summaries for citation and source relevance.

Reads ``data/site/virus_ai_summaries/<slug>.<lang>.json``, adds a ``quality``
object to every summary (all other fields are left untouched), and writes an
``audit.json`` roll-up next to the cache.

Quality object
--------------
``checked_at``        ISO-8601 UTC timestamp of this audit run
``n_sources``         len(sources)
``n_cited``           number of distinct citation numbers in ``answer``
``dangling``          cited numbers that have no matching source ``ref``
``uncited``           sources whose ``ref`` is never cited
``mismatched_sources`` sources whose title/source/url has no entity token
``mismatch_ratio``    mismatched_sources / n_sources (0.0 when no sources)
``citations_ok``      dangling == []
``source_relevance``  "ok" | "partial" | "poor"

Citation extraction uses ``\\[(\\d{1,3})\\]`` over ``answer``. Markdown links
such as ``[2](https://...)`` match the same pattern, so they are counted as
citations too (deliberate: the rendered page shows them as references).

``dangling`` is computed against the integer ``ref`` labels present in
``sources`` (falling back to 1..n only when a file has no usable labels). This
matters because many cached files keep the original 1..N numbering while the
source list itself was truncated; comparing against ``range(1, n_sources+1)``
would hide real gaps and invent false ones. Example: CMV has 10 sources with
refs 1,3,5..12 and cites [2] and [4], which are dangling.

Source relevance is a conservative keyword heuristic. Tokens come from the
entity ``name`` (full epithet phrase and the final epithet word) and ``ictv``
(first genus word, plus uppercase acronyms such as CMV/CTV). Generic words
(virus, viroid, associated, latent, satellite, ...) are ignored. A source is a
"mention" when any token occurs in the normalized concatenation of
``title + source + url``. This is a warning signal, not proof: generic paper
titles can be relevant but score as mismatched, and shared disease words can
occasionally score as a match.

Usage
-----
    python src/knowledge/virus_profiles/audit_ai_summaries.py
    python src/knowledge/virus_profiles/audit_ai_summaries.py --dry-run
    python src/knowledge/virus_profiles/audit_ai_summaries.py --cache-dir /path/to/cache
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_CACHE_DIR = ROOT / "data" / "site" / "virus_ai_summaries"
SKIP_NAMES = {"meta.json", "audit.json"}
CITATION_RE = re.compile(r"\[(\d{1,3})\]")
WORD_RE = re.compile(r"[a-z0-9]+")
ACRONYM_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,7}\b")
PAREN_ACRONYM_RE = re.compile(r"\(([A-Z][A-Z0-9]{1,7})\)")
GENERIC_WORDS = {
    "a", "an", "and", "associated", "dna", "isolate", "latent", "of",
    "rna", "satellite", "satellites", "strain", "the", "viroid", "viroids",
    "virus", "viruses",
}
WORST_N = 20


def _words(text) -> list[str]:
    return WORD_RE.findall(str(text or "").lower())


def _normalize(text) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def entity_tokens(name, ictv) -> list[str]:
    """Return distinctive lowercase tokens for an entity.

    ``name`` contributes the full epithet phrase (e.g. "cucumber mosaic") and
    its final word ("mosaic"). ``ictv`` contributes the first word (usually the
    genus, e.g. "cucumovirus") and uppercase acronyms (e.g. "CMV").
    """
    original_name = str(name or "")
    cleaned = re.sub(r"\([^)]*\)", " ", original_name)
    match = re.search(r"\bvirus\b", cleaned, re.I)
    if match:
        cleaned = cleaned[: match.end()]
    content = [
        word for word in _words(cleaned)
        if word not in GENERIC_WORDS and len(word) >= 3
    ]

    tokens: set[str] = set()
    if content:
        tokens.add(" ".join(content))
        tokens.add(content[-1])

    ictv_words = _words(ictv)
    if ictv_words:
        tokens.add(ictv_words[0])
    for acronym in ACRONYM_RE.findall(str(ictv or "")):
        tokens.add(acronym.lower())
    for acronym in PAREN_ACRONYM_RE.findall(original_name):
        tokens.add(acronym.lower())

    return sorted(
        token for token in tokens
        if len(token) >= 3 and token not in GENERIC_WORDS
    )


def token_in(token: str, normalized_haystack: str) -> bool:
    pattern = r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])"
    return re.search(pattern, normalized_haystack) is not None


def source_mention(source: dict, tokens: list[str]) -> bool:
    haystack = " ".join(
        str(source.get(key) or "") for key in ("title", "source", "url")
    )
    normalized = _normalize(haystack)
    return any(token_in(token, normalized) for token in tokens)


def source_refs(sources: list) -> tuple[list[int], str]:
    """Return (refs, basis). Use real ref labels when all are integers."""
    refs: list[int] = []
    usable = True
    for index, source in enumerate(sources, start=1):
        ref = source.get("ref") if isinstance(source, dict) else None
        if isinstance(ref, bool):
            usable = False
            break
        if isinstance(ref, int):
            refs.append(ref)
        elif isinstance(ref, str) and ref.strip().isdigit():
            refs.append(int(ref.strip()))
        else:
            usable = False
            break
    if usable and len(refs) == len(sources):
        return refs, "ref"
    return list(range(1, len(sources) + 1)), "positional"


def analyze_file(data: dict, checked_at: str) -> dict:
    answer = str(data.get("answer") or "")
    sources = data.get("sources") or []
    if not isinstance(sources, list):
        sources = []

    cited_numbers = [int(value) for value in CITATION_RE.findall(answer)]
    cited_set = set(cited_numbers)
    refs, basis = source_refs(sources)
    valid_refs = set(refs)

    dangling = sorted(cited_set - valid_refs)
    uncited = len(sources) - len(cited_set & valid_refs)

    tokens = entity_tokens(data.get("name"), data.get("ictv"))
    mismatched = sum(
        1 for source in sources
        if not isinstance(source, dict) or not source_mention(source, tokens)
    )
    n_sources = len(sources)
    mismatch_ratio = round(mismatched / n_sources, 4) if n_sources else 0.0
    if mismatch_ratio >= 0.5:
        relevance = "poor"
    elif mismatch_ratio >= 0.25:
        relevance = "partial"
    else:
        relevance = "ok"

    quality = {
        "checked_at": checked_at,
        "n_sources": n_sources,
        "n_cited": len(cited_set),
        "dangling": dangling,
        "uncited": uncited,
        "mismatched_sources": mismatched,
        "mismatch_ratio": mismatch_ratio,
        "citations_ok": not dangling,
        "source_relevance": relevance,
    }
    return {
        "quality": quality,
        "basis": basis,
        "citation_marks": len(cited_numbers),
        "tokens": tokens,
    }


def atomic_write_json(path: Path, payload) -> None:
    tmp = path.with_name("%s.tmp.%d" % (path.name, os.getpid()))
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def iso_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_audit(records: list[dict], errors: list[dict], cache_dir: Path,
                checked_at: str) -> dict:
    dangling_files = sum(1 for record in records if not record["citations_ok"])
    poor = sum(1 for record in records if record["source_relevance"] == "poor")
    partial = sum(1 for record in records if record["source_relevance"] == "partial")
    worst = sorted(
        records,
        key=lambda record: (
            -len(record["dangling"]),
            -record["mismatch_ratio"],
            record["slug"],
            record["lang"],
        ),
    )[:WORST_N]
    return {
        "schema": "pvdb-virus-ai-summary-audit/1",
        "checked_at": checked_at,
        "cache_dir": str(cache_dir),
        "files": len(records),
        "citations_ok": len(records) - dangling_files,
        "dangling_files": dangling_files,
        "poor_relevance": poor,
        "partial_relevance": partial,
        "no_citations_files": sum(1 for record in records if record["n_cited"] == 0),
        "total_sources": sum(record["n_sources"] for record in records),
        "total_citation_marks": sum(record["citation_marks"] for record in records),
        "total_dangling_refs": sum(len(record["dangling"]) for record in records),
        "quality_fields": [
            "checked_at", "n_sources", "n_cited", "dangling", "uncited",
            "mismatched_sources", "mismatch_ratio", "citations_ok",
            "source_relevance",
        ],
        "notes": [
            "quality flags were injected into the audited cache files; "
            "answer/sources/model/generated fields were not modified",
            "dangling is computed against source ref labels when available "
            "(fallback 1..n), not blindly against 1..n_sources",
            "markdown links [n](url) are counted by the same citation regex",
            "source_relevance is a keyword heuristic on title+source+url "
            "(tokens from entity name/ictv; generic words ignored)",
        ],
        "worst": [
            {
                "slug": record["slug"],
                "lang": record["lang"],
                "dangling": record["dangling"],
                "mismatch_ratio": record["mismatch_ratio"],
            }
            for record in worst
        ],
        "errors": errors,
    }


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache-dir", type=Path, default=DEFAULT_CACHE_DIR,
        help="directory containing <slug>.<lang>.json (default: %(default)s)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="compute and print the audit without writing cache or audit.json",
    )
    parser.add_argument(
        "--quiet", action="store_true", help="only print the final summary",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    cache_dir = args.cache_dir
    if not cache_dir.is_dir():
        print("cache directory not found: %s" % cache_dir, file=sys.stderr)
        return 2

    paths = sorted(
        path for path in cache_dir.glob("*.json")
        if path.name not in SKIP_NAMES
    )
    if not paths:
        print("no cache JSON files in %s" % cache_dir, file=sys.stderr)
        return 2

    checked_at = iso_now()
    records: list[dict] = []
    errors: list[dict] = []

    for path in paths:
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            if not isinstance(data, dict):
                raise ValueError("top-level JSON is not an object")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            errors.append({"file": path.name, "error": str(exc)[:200]})
            print("SKIP %-50s %s" % (path.name, exc), file=sys.stderr)
            continue

        result = analyze_file(data, checked_at)
        quality = result["quality"]
        if not args.dry_run:
            data["quality"] = quality
            try:
                atomic_write_json(path, data)
            except OSError as exc:
                errors.append({"file": path.name, "error": str(exc)[:200]})
                print("FAIL %-50s %s" % (path.name, exc), file=sys.stderr)
                continue

        slug, _, lang = path.name[:-5].rpartition(".")
        records.append({
            "slug": slug or path.stem,
            "lang": lang or "",
            "n_sources": quality["n_sources"],
            "n_cited": quality["n_cited"],
            "dangling": quality["dangling"],
            "mismatch_ratio": quality["mismatch_ratio"],
            "citations_ok": quality["citations_ok"],
            "source_relevance": quality["source_relevance"],
            "citation_marks": result["citation_marks"],
            "basis": result["basis"],
        })
        if not args.quiet:
            flags = []
            if not quality["citations_ok"]:
                flags.append("dangling=%d" % len(quality["dangling"]))
            if quality["source_relevance"] != "ok":
                flags.append("relevance=%s(%.2f)" % (
                    quality["source_relevance"], quality["mismatch_ratio"]))
            if flags:
                print("%-52s %s" % (path.name, " ".join(flags)))

    audit = build_audit(records, errors, cache_dir, checked_at)
    if not args.dry_run and records:
        atomic_write_json(cache_dir / "audit.json", audit)

    print(
        "audited %d files | citations_ok=%d dangling_files=%d "
        "dangling_refs=%d | relevance poor=%d partial=%d ok=%d | errors=%d"
        % (
            audit["files"], audit["citations_ok"], audit["dangling_files"],
            audit["total_dangling_refs"], audit["poor_relevance"],
            audit["partial_relevance"],
            audit["files"] - audit["poor_relevance"] - audit["partial_relevance"],
            len(errors),
        )
    )
    if audit["worst"]:
        print("worst %d by dangling citations:" % len(audit["worst"]))
        for item in audit["worst"][:10]:
            print(
                "  %-46s %s dangling=%s ratio=%.2f"
                % (item["slug"], item["lang"], item["dangling"],
                   item["mismatch_ratio"])
            )
    if args.dry_run:
        print("dry-run: cache files and audit.json were not written")
    else:
        print("wrote %s" % (cache_dir / "audit.json"))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())

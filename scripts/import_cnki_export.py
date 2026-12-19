#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Import CNKI (中国知网) search-result exports into the literature layer.

CNKI blocks unauthenticated HTTP/headless access with a 安全验证 page, so the
practical route is: log in with your institutional account in a normal browser,
select records, use 导出/参考文献, and save the export file.  This script parses
the common CNKI export formats and matches records to virus profile bundles.

Supported inputs
----------------
* EndNote tagged text        (%0 %A %T %J %D %K %X %R %U)
* RefWorks tagged text       (RT A1 T1 JF YR K1 AB DO UL)
* NoteExpress tagged text    (same tagged family)
* CSV / XLSX                 (题名/篇名, 作者, 来源/期刊, 发表时间, 关键词, 摘要, DOI, 网址)

Usage
-----
    python -I scripts/import_cnki_export.py imports/cnki/植物病毒.enw
    python -I scripts/import_cnki_export.py imports/cnki/植物病毒.xls --out-dir data/site/literature_backfill

Outputs (default data/site/literature_backfill/)
------------------------------------------------
cnki_records.json       normalized records, deduped
cnki_records.tsv        flat table
cnki_species_map.json   slug -> records (matched by virus name in title/abstract/keywords)
cnki_species_map.tsv    slug, name, n_records, top title

Notes
-----
CNKI records usually have no PMID.  They are kept in a separate CNKI layer and
are not written into bundle ``literature`` blocks (the page renderer currently
expects PMID/DOI only).  Use the map to enrich pages/front-end later.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "data" / "site" / "virus_pages"
ALIASES = PAGES / "aliases.json"
DEFAULT_OUT = ROOT / "data" / "site" / "literature_backfill"

# CNKI / CNKI-adjacent column names seen in Excel exports.
COL_TITLE = ("题名", "篇名", "标题", "题目", "title", "ti")
COL_AUTHORS = ("作者", "责任者", "author", "authors", "au")
COL_JOURNAL = ("来源", "期刊", "刊名", "文献来源", "journal", "source", "jo")
COL_YEAR = ("发表时间", "出版时间", "年", "年份", "year", "date", "py")
COL_KEYWORDS = ("关键词", "关键字", "keywords", "kw")
COL_ABSTRACT = ("摘要", "文摘", "abstract", "ab")
COL_DOI = ("doi", "DOI")
COL_URL = ("网址", "链接", "url", "link")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_doi(s: str) -> str:
    s = str(s or "").strip()
    s = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.I)
    return s.strip().rstrip(".").lower()


def year_of(s: str) -> int:
    m = re.search(r"(19|20)\d{2}", str(s or ""))
    return int(m.group(0)) if m else 0


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def records_from_tagged(text: str) -> list[dict]:
    """Parse EndNote / RefWorks / NoteExpress tagged records."""
    records: list[dict] = []
    cur: dict[str, list[str]] = defaultdict(list)
    field_map = {
        # EndNote
        "%0": "type", "%A": "authors", "%T": "title", "%J": "journal",
        "%D": "year", "%K": "keywords", "%X": "abstract", "%R": "doi",
        "%U": "url", "%Z": "note", "%N": "issue", "%V": "volume",
        "%P": "pages", "%@": "issn",
        # RefWorks
        "RT": "type", "A1": "authors", "T1": "title", "JF": "journal",
        "YR": "year", "K1": "keywords", "AB": "abstract", "DO": "doi",
        "UL": "url", "NO": "issue", "VO": "volume", "PP": "pages",
        "SN": "issn",
    }

    last_key: list[str] = []

    def flush():
        nonlocal cur, last_key
        if not cur:
            return
        row = {k: (v[0] if v else "") for k, v in cur.items()}
        if row.get("title"):
            records.append(row)
        cur = defaultdict(list)
        last_key = []

    for line in text.splitlines():
        m = re.match(r"^\s*(%[0-9A-Z@]|[A-Z][A-Z0-9])\s+(.*)$", line)
        if m:
            tag, value = m.group(1), m.group(2).strip()
            key = field_map.get(tag)
            if key:
                cur[key].append(value)
                last_key = [key]
            continue
        if not line.strip():
            flush()
            continue
        # wrapped continuation line (common for %X abstracts)
        if last_key and line.strip():
            cur[last_key[0]][-1] += " " + line.strip()
    flush()
    return records


def pick(row: dict, names: tuple[str, ...]) -> str:
    lower = {str(k).strip().casefold(): v for k, v in row.items()}
    for name in names:
        if name.casefold() in lower:
            v = lower[name.casefold()]
            return "" if v is None else str(v).strip()
    return ""


NAV_TOKENS = {"网络首发", "下载", "HTML阅读", "CNKI AI阅读", "原版阅读",
              "AI阅读", "整本下载", "分章下载", "分页下载", "免费", "付费"}
TYPE_TOKENS = {"期刊", "学位论文", "会议", "报纸", "图书", "年鉴",
               "专利", "标准", "科技成果"}


def parse_cloak_row(title: str, row_text: str) -> dict:
    """Parse the tab/newline separated row text captured from CNKI."""
    toks = [x.strip() for x in re.split(r"[\n\t]+", row_text or "") if x.strip()]
    toks = [t for t in toks
            if not re.fullmatch(r"\d+", t)
            and norm(t) != norm(title)
            and t not in NAV_TOKENS]
    date_idx = None
    year = 0
    for i, t in enumerate(toks):
        m = re.search(r"((?:19|20)\d{2})[-年/.]", t)
        if m:
            date_idx = i
            year = int(m.group(1))
            break

    journal = ""
    journal_idx = None
    if date_idx is not None:
        for j in range(date_idx - 1, -1, -1):
            t = toks[j]
            if t in TYPE_TOKENS or re.search(r"^\d+$", t):
                continue
            journal, journal_idx = t, j
            break

    authors = ""
    if journal_idx is not None:
        author_parts = [t for t in toks[:journal_idx]
                        if t not in TYPE_TOKENS and t not in NAV_TOKENS]
        authors = ";".join(author_parts)
    else:
        author_parts = [t for t in toks
                        if ";" in t or "；" in t or (len(t) <= 30 and "病毒" not in t)]
        authors = ";".join(author_parts[:3])

    return {
        "title": title,
        "authors": authors,
        "journal": journal,
        "year": str(year or ""),
        "keywords": "",
        "abstract": "",
        "doi": "",
        "url": "",
    }


def records_from_cloak_json(doc: dict) -> list[dict]:
    out = []
    for rec in doc.get("records") or []:
        title = (rec.get("title") or "").strip()
        if not title:
            continue
        row = parse_cloak_row(title, rec.get("row_text") or "")
        row["url"] = rec.get("url") or ""
        out.append(row)
    return out


def records_from_table(path: Path) -> list[dict]:
    if path.suffix.lower() in (".xlsx", ".xls"):
        import pandas as pd  # local optional dependency
        try:
            df = pd.read_excel(path, dtype=str).fillna("")
            rows = df.to_dict(orient="records")
        except Exception:  # noqa: BLE001 - CNKI sometimes ships HTML-as-.xls
            tables = pd.read_html(path)
            if not tables:
                return []
            rows = tables[0].fillna("").astype(str).to_dict(orient="records")
    else:
        text = read_text(path)
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.DictReader(text.splitlines(), dialect=dialect))
    out = []
    for row in rows:
        title = pick(row, COL_TITLE)
        if not title:
            continue
        out.append({
            "title": title,
            "authors": pick(row, COL_AUTHORS),
            "journal": pick(row, COL_JOURNAL),
            "year": pick(row, COL_YEAR),
            "keywords": pick(row, COL_KEYWORDS),
            "abstract": pick(row, COL_ABSTRACT),
            "doi": pick(row, COL_DOI),
            "url": pick(row, COL_URL),
        })
    return out


def normalize(records: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for rec in records:
        title = re.sub(r"\s+", " ", rec.get("title") or "").strip()
        if not title:
            continue
        doi = clean_doi(rec.get("doi") or "")
        key = f"doi:{doi}" if doi else "title:" + norm(title)[:120]
        row = {
            "title": title,
            "authors": (rec.get("authors") or "").strip(),
            "journal": (rec.get("journal") or "").strip(),
            "year": year_of(rec.get("year") or ""),
            "keywords": (rec.get("keywords") or "").strip(),
            "abstract": (rec.get("abstract") or "").strip(),
            "doi": doi,
            "url": (rec.get("url") or "").strip(),
            "source": "cnki",
        }
        if key in seen:
            old = seen[key]
            for k in ("authors", "journal", "keywords", "abstract", "url"):
                if not old.get(k) and row.get(k):
                    old[k] = row[k]
            if not old.get("doi") and row.get("doi"):
                old["doi"] = row["doi"]
        else:
            seen[key] = row
    return list(seen.values())


def has_cjk(s: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in s)


def build_name_map(aliases: dict[str, str]) -> dict[str, set[str]]:
    """English aliases + Chinese aliases (virus_aliases.json) + bundle zh names."""
    name_map: dict[str, set[str]] = {}
    for key, slug in aliases.items():
        name_map.setdefault(norm(key), set()).add(slug)

    va_path = ROOT / "data" / "site" / "virus_aliases.json"
    if va_path.exists():
        va = json.loads(va_path.read_text(encoding="utf-8"))
        canon = va.get("canon") or []
        for key, val in (va.get("alias") or {}).items():
            k = norm(key)
            if not has_cjk(k):
                continue
            idxs = val if isinstance(val, list) else [val]
            for i in idxs:
                if isinstance(i, int) and 0 <= i < len(canon):
                    slug = aliases.get(norm(canon[i]))
                    if slug:
                        name_map.setdefault(k, set()).add(slug)

    try:
        index = json.loads((PAGES / "index.json").read_text(encoding="utf-8"))
        for ent in index.get("entities") or []:
            z = (ent.get("z") or "").strip()
            if z and ent.get("s"):
                name_map.setdefault(norm(z), set()).add(ent["s"])
    except Exception:  # noqa: BLE001
        pass
    return name_map


def match_species(records: list[dict], aliases: dict[str, str]):
    """Match records to slugs by normalized virus names in title/abstract/keywords."""
    # Keep names specific enough to avoid generic hits.
    pat2slug: dict[str, set[str]] = {}
    for key, slugs in build_name_map(aliases).items():
        if not key:
            continue
        if has_cjk(key):
            if len(key) >= 3:
                pat2slug.setdefault(key, set()).update(slugs)
        elif len(key) >= 8 and any(t in key for t in ("virus", "viroid", "satellite")):
            pat2slug.setdefault(key, set()).update(slugs)

    try:
        import ahocorasick
        auto = ahocorasick.Automaton()
        for k in pat2slug:
            auto.add_word(k, k)
        auto.make_automaton()
        use_ac = True
    except Exception:  # noqa: BLE001
        use_ac = False

    out: dict[str, list[dict]] = defaultdict(list)
    for rec in records:
        hay = norm(" ".join(str(rec.get(k) or "") for k in
                            ("title", "abstract", "keywords")))
        if not hay:
            continue
        hits: set[str] = set()
        if use_ac:
            for end, k in auto.iter(hay):
                if not has_cjk(k):
                    start = end - len(k) + 1
                    if start > 0 and hay[start - 1] != " ":
                        continue
                    if end + 1 < len(hay) and hay[end + 1] != " ":
                        continue
                hits.update(pat2slug.get(k, ()))
        else:
            padded = f" {hay} "
            for k, slugs in pat2slug.items():
                if has_cjk(k):
                    if k in hay:
                        hits.update(slugs)
                elif f" {k} " in padded:
                    hits.update(slugs)
        for slug in hits:
            out[slug].append(rec)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+", help="CNKI export file(s)")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    aliases = json.loads(ALIASES.read_text(encoding="utf-8"))["aliases"]
    try:
        index = json.loads((PAGES / "index.json").read_text(encoding="utf-8"))
        slug2name = {e["s"]: (e.get("n") or e["s"]) for e in index.get("entities") or []}
    except Exception:  # noqa: BLE001
        slug2name = {}

    raw: list[dict] = []
    for f in args.files:
        path = Path(f)
        text = read_text(path)
        if path.suffix.lower() == ".json":
            try:
                doc = json.loads(text)
            except Exception:  # noqa: BLE001
                doc = {}
            rows = records_from_cloak_json(doc) if isinstance(doc, dict) else []
            print(f"{path}: cloak-json records={len(rows)}", flush=True)
        elif re.search(r"^\s*(%[0-9A-Z@]|[A-Z][A-Z0-9])\s+", text, re.M):
            rows = records_from_tagged(text)
            print(f"{path}: tagged records={len(rows)}", flush=True)
        else:
            rows = records_from_table(path)
            print(f"{path}: table records={len(rows)}", flush=True)
        raw.extend(rows)

    records = normalize(raw)
    species = match_species(records, aliases)

    (out_dir / "cnki_records.json").write_text(json.dumps({
        "generated": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(),
        "count": len(records),
        "records": records,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    with open(out_dir / "cnki_records.tsv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["title", "authors", "journal", "year", "doi", "keywords", "url"])
        for r in sorted(records, key=lambda x: (-(x["year"] or 0), x["title"])):
            w.writerow([r["title"], r["authors"], r["journal"], r["year"],
                        r["doi"], r["keywords"], r["url"]])

    map_json = {}
    for slug, rows in sorted(species.items(), key=lambda kv: -len(kv[1])):
        map_json[slug] = {
            "name": slug2name.get(slug, slug),
            "count": len(rows),
            "records": rows,
        }
    (out_dir / "cnki_species_map.json").write_text(
        json.dumps(map_json, ensure_ascii=False, indent=1), encoding="utf-8")

    with open(out_dir / "cnki_species_map.tsv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["slug", "n_records", "top_title", "top_year", "top_doi"])
        for slug, rows in sorted(species.items(), key=lambda kv: -len(kv[1])):
            top = sorted(rows, key=lambda x: -(x["year"] or 0))[0]
            w.writerow([slug, len(rows), top["title"], top["year"], top["doi"]])

    print(f"records={len(records)} matched_species={len(species)} "
          f"-> {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

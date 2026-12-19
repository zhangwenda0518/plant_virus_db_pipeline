#!/usr/bin/env python3
"""Render static entity pages for the PVDB-I isolate layer.

Inputs
  data/site/isolate_index.tsv        one row per entity
  data/site/isolate_accessions.tsv   one row per member accession
  data/site/isolate_meta.json        snapshot version and counts
  data/site/virus_pages/index.json   species slug map (same slug as /virus/<slug>/)

Outputs
  src/web/site/i/<isolate_id>/index.html     one page per active entity
  src/web/site/i/index.html                  layer landing page (counts, download, API)
  src/web/site/i/sitemap.xml                 sitemap for the active entities

Review-status entities are not rendered: their designation is either
ambiguous (geo-like) or spans more than one country, and they stay in the
TSV plus the API until a curator clears them.

Usage
  python scripts/build_isolate_pages.py
  python scripts/build_isolate_pages.py --limit 50 --dry-run
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import shutil
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
OUT = ROOT / "src/web/site" / "i"
DEFAULT_BASE = "https://plantvirusdb.top"

# Display limits keep a single entity page and the landing table readable.
MAX_ACCESSION_ROWS = 100
MAX_LANDING_ROWS = 200

CSS = """
body{font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans SC",sans-serif;margin:0;background:#f7fafc;color:#1c2b36;line-height:1.6}
main{max-width:960px;margin:0 auto;padding:2rem 1.25rem}
h1{font-size:1.45rem;margin:.2rem 0 .3rem;color:#12324a}
h1 small{font-size:1rem;color:#4a5b68;font-weight:400}
h2{font-size:1.05rem;margin:2rem 0 .6rem;color:#12324a}
.sub{color:#4a5b68;font-size:.95rem;margin-bottom:1rem}
.badge{display:inline-block;background:#eef4f7;border:1px solid #c9d6de;border-radius:4px;padding:.15rem .5rem;font-size:.82rem;color:#2c4a5e;margin:0 .4rem .4rem 0}
.cta a{display:inline-block;margin:.2rem .5rem .2rem 0;padding:.45rem .9rem;background:#1a5276;color:#fff;border-radius:6px;text-decoration:none;font-size:.92rem}
.cta a.alt{background:#2c6e49}
table{border-collapse:collapse;width:100%;margin:1rem 0;font-size:.9rem}
th,td{border:1px solid #c9d6de;padding:.4rem .55rem;text-align:left;vertical-align:top}
th{background:#eef4f7}
td.num{text-align:right;font-variant-numeric:tabular-nums}
.note{background:#fff8e1;border-left:4px solid #f0b429;padding:.6rem .9rem;font-size:.88rem}
footer{color:#5d6b7a;font-size:.82rem;margin-top:2.5rem}
a{color:#1a5276}
.mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:.86rem}
"""


def esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def read_tsv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def species_slugs() -> dict[str, str]:
    path = DATA / "virus_pages" / "index.json"
    if not path.exists():
        return {}
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {e.get("i"): e.get("s") for e in doc.get("entities", []) if e.get("i") and e.get("s")}


def split_list(value: str, limit: int = 8) -> list[str]:
    items = [x for x in (value or "").split("|") if x]
    return items[:limit]


def head(title: str, description: str, canonical: str) -> str:
    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>{esc(title)}</title>\n"
        f"<meta name=\"description\" content=\"{esc(description)}\">\n"
        f"<link rel=\"canonical\" href=\"{esc(canonical)}\">\n"
        "<meta property=\"og:type\" content=\"article\">\n"
        f"<meta property=\"og:title\" content=\"{esc(title)}\">\n"
        f"<meta property=\"og:url\" content=\"{esc(canonical)}\">\n"
        f"<style>{CSS}</style>\n"
    )


def footer(version: str) -> str:
    return (
        f"<footer>Plant Virus Database Platform (IMPLAD, CAMS) &middot; isolate layer snapshot {esc(version)} "
        "&middot; <a href=\"/about.html\">About</a> &middot; <a href=\"/numbers.html\">Numbers</a> "
        "&middot; <a href=\"/methods.html\">Methods</a> &middot; <a href=\"/license.html\">License</a> "
        "&middot; <a href=\"/\">Home</a></footer>"
    )


def scripts() -> str:
    return (
        "<script src=\"/lib/site-nav.js?v=14\"></script>\n"
        "<script src=\"/i18n.js?v=9\"></script>\n"
    )


def entity_page(row: dict, members: list[dict], slug: str | None, version: str, base: str) -> str:
    iso_id = row["isolate_id"]
    species = row.get("species_ictv", "")
    designation = row.get("designation_raw") or row.get("designation_canon") or ""
    family = row.get("family", "")
    canonical = f"{base}/i/{iso_id}/"
    title = f"{species} isolate {designation} ({iso_id}) — Plant Virus Database Platform"
    description = (
        f"{species} isolate {designation}: {row.get('n_accessions','0')} GenBank accessions, "
        f"{row.get('n_segments','0')} segments, host and country metadata. Sequence-derived entity, not a culture voucher."
    )

    facts = [
        ("Species (ICTV)", species),
        ("Family", family or "—"),
        ("Isolate designation", designation),
        ("Isolate ID", iso_id),
        ("Evidence level", "sequence-derived (not a culture voucher)"),
        ("Designation source", "GenBank /isolate qualifier" if row.get("designation_source", "").startswith("qualifier") else "GenBank title"),
        ("Accessions", row.get("n_accessions", "")),
        ("Segments (annotated)", row.get("n_segments", "") or "0 (unsegmented or not annotated)"),
        ("Host(s)", ", ".join(split_list(row.get("hosts", ""))) or "—"),
        ("Country", ", ".join(split_list(row.get("countries", ""))) or "—"),
        ("Collection date(s)", ", ".join(split_list(row.get("collection_dates", ""))) or "—"),
        ("Metadata completeness", f"{row.get('completeness','0')}/3 (host, country, date)"),
    ]
    facts_html = "".join(
        f"<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>" for k, v in facts
    )

    rows_html = []
    for m in members[:MAX_ACCESSION_ROWS]:
        acc = m.get("accession", "")
        ncbi = f"https://www.ncbi.nlm.nih.gov/nuccore/{esc(acc)}"
        rows_html.append(
            "<tr>"
            f"<td><a href=\"{ncbi}\" rel=\"noopener\">{esc(acc)}</a></td>"
            f"<td>{esc(m.get('segment') or '—')}</td>"
            f"<td class=\"num\">{esc(m.get('length') or '—')}</td>"
            f"<td>{esc(m.get('nuc_completeness') or '—')}</td>"
            f"<td>{esc(m.get('host') or '—')}</td>"
            f"<td>{esc(m.get('country') or '—')}</td>"
            f"<td>{esc(m.get('collection_date') or '—')}</td>"
            "</tr>"
        )
    more = ""
    if len(members) > 100:
        more = (
            f"<p class=\"sub\">Showing {MAX_ACCESSION_ROWS} of {len(members)} accessions. "
            f"The full list is in <a href=\"/api/v1/isolates/{esc(iso_id)}/accessions\">the API</a> "
            "and in <a href=\"/data/isolate_accessions.tsv\">isolate_accessions.tsv</a>.</p>"
        )

    cta = [f"<a href=\"/api/v1/isolates/{esc(iso_id)}\">API record</a>"]
    if slug:
        cta.append(f"<a class=\"alt\" href=\"/virus/{esc(slug)}/\">Species page</a>")
    cta.append(f"<a class=\"alt\" href=\"/reference/?q={esc(members[0].get('accession','') if members else '')}\">Reference genomes</a>")
    cta.append("<a class=\"alt\" href=\"/data/isolate_index.tsv\">Download TSV</a>")

    ld = {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": f"{species} isolate {designation}",
        "identifier": iso_id,
        "url": canonical,
        "isPartOf": {
            "@type": "Dataset",
            "name": "Plant Virus Database Platform — isolate layer",
            "version": version,
        },
        "variableMeasured": ["GenBank accessions", "genome segments", "host", "country", "collection date"],
        "creator": {"@type": "Organization", "name": "Plant Virus Database Platform (IMPLAD, CAMS)"},
    }

    body = (
        "<body>\n<main>\n"
        f"<h1>{esc(species)} <small>isolate {esc(designation)}</small></h1>\n"
        f"<p class=\"sub\">{esc(family or 'unassigned family')} &middot; <span class=\"mono\">{esc(iso_id)}</span> "
        f"&middot; snapshot {esc(version)}</p>\n"
        "<p><span class=\"badge\">sequence-derived</span>"
        "<span class=\"badge\">grouped by GenBank designation</span>"
        "<span class=\"badge\">not a culture voucher</span></p>\n"
        f"<div class=\"cta\">{''.join(cta)}</div>\n"
        f"<table><tr><th>Fact</th><th>Value</th></tr>{facts_html}</table>\n"
        f"<h2>Member accessions ({len(members)})</h2>\n"
        "<table><tr><th>Accession</th><th>Segment</th><th>Length</th><th>Complete</th>"
        "<th>Host</th><th>Country</th><th>Collected</th></tr>"
        f"{''.join(rows_html)}</table>\n"
        f"{more}\n"
        "<p class=\"note\">This entity is a group of sequence records that share a designation in their "
        "GenBank entry. It is not a preserved isolate and does not imply that material is available. "
        "Grouping is derived from the frozen snapshot and is re-checked on every rebuild; the ID is a "
        "content hash and stays stable across updates. Records whose designation is a country, a "
        "collection code or a generic sample label are excluded.</p>\n"
        "<p class=\"sub\">Cite as: Plant Virus Database Platform, isolate layer, "
        f"<span class=\"mono\">{esc(iso_id)}</span>, snapshot {esc(version)}. "
        "See <a href=\"/citation.html\">citation</a>.</p>\n"
        f"{footer(version)}\n</main>\n{scripts()}</body>\n</html>\n"
    )
    return (
        head(title, description, canonical)
        + f"<script type=\"application/ld+json\">{json.dumps(ld, ensure_ascii=False)}</script>\n"
        + "</head>\n"
        + body
    )


def landing_page(rows: list[dict], version: str, base: str) -> str:
    top = sorted(rows, key=lambda r: -int(r["n_accessions"]))[:MAX_LANDING_ROWS]
    body_rows = "".join(
        "<tr>"
        f"<td class=\"mono\"><a href=\"/i/{esc(r['isolate_id'])}/\">{esc(r['isolate_id'])}</a></td>"
        f"<td>{esc(r['species_ictv'])}</td>"
        f"<td>{esc(r.get('designation_raw') or r.get('designation_canon'))}</td>"
        f"<td class=\"num\">{esc(r['n_accessions'])}</td>"
        f"<td class=\"num\">{esc(r.get('n_segments') or 0)}</td>"
        f"<td>{esc(', '.join(split_list(r.get('countries',''), 2)) or '—')}</td>"
        "</tr>"
        for r in top
    )
    total_acc = sum(int(r["n_accessions"]) for r in rows)
    multi_seg = sum(1 for r in rows if int(r.get("n_segments") or 0) >= 2)
    title = "Plant virus isolate entities (PVDB-I) — Plant Virus Database Platform"
    canonical = f"{base}/i/"
    return (
        head(title, "Sequence-derived isolate entities for plant viruses: grouped GenBank accessions with host, country and segment metadata.", canonical)
        + "</head>\n<body>\n<main>\n"
        f"<h1>Plant virus isolate entities <small>PVDB-I</small></h1>\n"
        f"<p class=\"sub\">Snapshot {esc(version)} &middot; {len(rows):,} published entities &middot; "
        f"{total_acc:,} member accessions &middot; {multi_seg:,} with two or more segments</p>\n"
        "<p>An entity is a set of GenBank accessions that share one isolate or strain designation inside "
        "one ICTV species. Designations come from the structured <span class=\"mono\">/isolate</span> "
        "qualifier when the snapshot carries it, and from the GenBank title otherwise. Countries, "
        "collection codes and generic sample labels are excluded.</p>\n"
        "<div class=\"cta\">"
        "<a href=\"/api/v1/isolates\">API list</a>"
        "<a class=\"alt\" href=\"/data/isolate_index.tsv\">Download index TSV</a>"
        "<a class=\"alt\" href=\"/data/isolate_accessions.tsv\">Download accessions TSV</a>"
        "<a class=\"alt\" href=\"/i/sitemap.xml\">Sitemap</a>"
        "</div>\n"
        "<h2>Largest entities</h2>\n"
        "<table><tr><th>ID</th><th>Species</th><th>Designation</th><th>Accessions</th>"
        "<th>Segments</th><th>Country</th></tr>"
        f"{body_rows}</table>\n"
        "<p class=\"note\">Entities are sequence-derived and do not imply that biological material is "
        "available. IDs are content hashes and remain stable across monthly rebuilds. Entities under "
        "review (ambiguous designation or more than one country) are kept in the TSV and the API but are "
        "not published as pages until a curator clears them.</p>\n"
        f"{footer(version)}\n</main>\n{scripts()}</body>\n</html>\n"
    )


def sitemap(rows: list[dict], version: str, base: str) -> str:
    lines = [
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>",
        "<!-- generated by scripts/build_isolate_pages.py, do not edit by hand -->",
        "<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">",
        f"  <url><loc>{esc(base)}/i/</loc><lastmod>{esc(version)}</lastmod>"
        "<changefreq>monthly</changefreq><priority>0.7</priority></url>",
    ]
    for r in rows:
        lines.append(
            f"  <url><loc>{esc(base)}/i/{esc(r['isolate_id'])}/</loc>"
            f"<lastmod>{esc(version)}</lastmod>"
            "<changefreq>monthly</changefreq><priority>0.6</priority></url>"
        )
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=DEFAULT_BASE)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--clean", action="store_true", help="remove src/web/site/i before writing")
    args = ap.parse_args()

    index = read_tsv(DATA / "isolate_index.tsv")
    accessions = read_tsv(DATA / "isolate_accessions.tsv")
    meta = json.loads((DATA / "isolate_meta.json").read_text(encoding="utf-8"))
    version = meta.get("version", "")
    slugs = species_slugs()

    by_id: dict[str, list[dict]] = defaultdict(list)
    for a in accessions:
        by_id[a["isolate_id"]].append(a)

    active = [r for r in index if r.get("status") == "active"]
    if args.limit:
        active = active[: args.limit]

    stats = {
        "snapshot": version,
        "entities_total": len(index),
        "entities_rendered": len(active),
        "entities_review": sum(1 for r in index if r.get("status") == "review"),
        "accession_rows": len(accessions),
        "species_with_page": sum(1 for r in active if slugs.get(r["species_ictv"])),
        "base_url": args.base_url,
    }
    if args.dry_run:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return

    if args.clean and OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True, exist_ok=True)

    for row in active:
        iso_id = row["isolate_id"]
        members = by_id.get(iso_id, [])
        page = entity_page(row, members, slugs.get(row["species_ictv"]), version, args.base_url)
        target = OUT / iso_id / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page, encoding="utf-8")

    (OUT / "index.html").write_text(
        landing_page(active, version, args.base_url), encoding="utf-8"
    )
    (OUT / "sitemap.xml").write_text(sitemap(active, version, args.base_url), encoding="utf-8")

    robots = ROOT / "src/web/site" / "robots.txt"
    if robots.exists():
        text = robots.read_text(encoding="utf-8")
        line = f"Sitemap: {args.base_url}/i/sitemap.xml"
        if line not in text:
            backup = robots.with_suffix(".txt.bak_isolate")
            if not backup.exists():
                backup.write_text(text, encoding="utf-8")
            robots.write_text(text.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")
            stats["robots_updated"] = True

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()

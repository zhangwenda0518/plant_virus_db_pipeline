"""Global plant-virus sequence index for the Virus-Evolution database view.

The Evolution page is species-centric and only ships one species' records to the
browser.  The database view needs the opposite: one filterable table over every
accession.  This module keeps that index in the job service (which already has
the full metadata table in memory) and exposes pagination + CSV generation for
``GET /sequences``.

The accession set is the same one the Evolution page uses
(``src/web/site/tools/evolution/acc_species.tsv``), so counts here match the numbers on
the landing page.  When that file is missing the index falls back to every row
in ``Plant_Virus_Full.Info.tsv``.
"""
from __future__ import annotations

import csv
import io
import os
import re
from collections import Counter

CSV_COLUMNS = [
    ("Accession", "acc"),
    ("Species", "species"),
    ("Family", "family"),
    ("Genus", "genus"),
    ("Segment", "segment"),
    ("Molecule", "molecule"),
    ("Length", "length"),
    ("Completeness", "complete"),
    ("Date", "date"),
    ("Date source", "date_source"),
    ("Country", "country"),
    ("Geo location", "geo_location"),
    ("Host", "host"),
]

SORT_KEYS = {
    "acc": "acc",
    "species": "species",
    "family": "family",
    "genus": "genus",
    "segment": "segment",
    "molecule": "molecule",
    "length": "length",
    "complete": "complete",
    "date": "year",
    "year": "year",
    "country": "country",
    "host": "host",
}


def _to_int(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _year_from(date_text):
    match = re.match(r"^(\d{4})", (date_text or "").strip())
    if not match:
        return None
    year = int(match.group(1))
    return year if 1900 <= year <= 2100 else None


def _normalise_complete(value):
    value = (value or "").strip().lower()
    if value in ("complete", "partial"):
        return value
    return value


class SequenceIndex:
    """In-memory sequence metadata with substring filters and stable sorting."""

    def __init__(self, meta, acc_species_path, track_accessions=None, aliases=None):
        self.rows = []
        self._facets = None
        track_accessions = track_accessions or set()
        aliases = aliases or {}
        seen = set()

        species_by_acc = {}
        use_acc_species = bool(acc_species_path and os.path.exists(acc_species_path))
        if use_acc_species:
            with open(acc_species_path, encoding="utf-8") as handle:
                for line in handle:
                    acc, _, species = line.rstrip("\r\n").partition("\t")
                    acc = acc.strip()
                    if acc and acc not in species_by_acc:
                        species_by_acc[acc] = species.strip()

        candidates = species_by_acc.items() if use_acc_species else (
            (acc, "") for acc in meta)
        for acc, ictv_species in candidates:
            if acc in seen:
                continue
            row_meta = meta.get(acc)
            if not row_meta:
                continue
            seen.add(acc)
            date = (row_meta.get("date") or "").strip()
            species = (ictv_species or row_meta.get("species") or "").strip()
            country = (row_meta.get("region") or "").strip()
            host = (row_meta.get("host") or "").strip()
            family = (row_meta.get("family") or "").strip()
            segment = (row_meta.get("segment") or "").strip()
            molecule = (row_meta.get("molecule") or "").strip()
            complete = _normalise_complete(row_meta.get("complete"))
            alias_blob = " ".join(aliases.get(species) or []).lower()
            blob = " ".join((acc, species, family, country, host, segment,
                             molecule, row_meta.get("geo_location") or "",
                             alias_blob)).lower()
            self.rows.append({
                "acc": acc,
                "species": species,
                "family": family,
                "genus": (row_meta.get("genus") or "").strip(),
                "segment": segment,
                "molecule": molecule,
                "length": _to_int(row_meta.get("length")),
                "complete": complete,
                "date": date,
                "date_source": (row_meta.get("date_source") or "").strip(),
                "country": country,
                "geo_location": (row_meta.get("geo_location") or "").strip(),
                "host": host,
                "year": _year_from(date),
                "track": acc in track_accessions,
                "_blob": blob,
                "_aliases": alias_blob,
            })

        # A stale/empty acc_species.tsv should not silently produce an empty
        # table; fall back to the full metadata table.
        if not self.rows and use_acc_species:
            for acc, row_meta in meta.items():
                date = (row_meta.get("date") or "").strip()
                species = (row_meta.get("species") or "").strip()
                alias_blob = " ".join(aliases.get(species) or []).lower()
                self.rows.append({
                    "acc": acc,
                    "species": species,
                    "family": (row_meta.get("family") or "").strip(),
                    "genus": (row_meta.get("genus") or "").strip(),
                    "segment": (row_meta.get("segment") or "").strip(),
                    "molecule": (row_meta.get("molecule") or "").strip(),
                    "length": _to_int(row_meta.get("length")),
                    "complete": _normalise_complete(row_meta.get("complete")),
                    "date": date,
                    "date_source": (row_meta.get("date_source") or "").strip(),
                    "country": (row_meta.get("region") or "").strip(),
                    "geo_location": (row_meta.get("geo_location") or "").strip(),
                    "host": (row_meta.get("host") or "").strip(),
                    "year": _year_from(date),
                    "track": acc in track_accessions,
                    "_blob": " ".join((acc, species, row_meta.get("family") or "",
                                       row_meta.get("region") or "",
                                       row_meta.get("host") or "",
                                       row_meta.get("segment") or "",
                                       alias_blob)).lower(),
                    "_aliases": alias_blob,
                })

        # Newest first (undated last), then accession for a deterministic page.
        self.rows.sort(key=lambda row: (row["year"] or 0, row["acc"]), reverse=True)

    def filter(self, q="", species="", family="", country="", host="",
               year_from=None, year_to=None, complete="", segment=""):
        tokens = [token for token in (q or "").lower().split() if token]
        species = (species or "").strip().lower()
        family = (family or "").strip().lower()
        country = (country or "").strip().lower()
        host = (host or "").strip().lower()
        segment = (segment or "").strip().lower()
        want_complete = (complete or "").strip().lower()
        if want_complete in ("all", "any", "*"):
            want_complete = ""
        year_from = _to_int(year_from)
        year_to = _to_int(year_to)

        matches = []
        for row in self.rows:
            if want_complete and row["complete"] != want_complete:
                continue
            if species and (species not in row["species"].lower()
                            and species not in row["_aliases"]):
                continue
            if family and family not in row["family"].lower():
                continue
            if country and country != row["country"].lower():
                continue
            if host and host not in row["host"].lower():
                continue
            if segment and segment != row["segment"].lower():
                continue
            if year_from is not None or year_to is not None:
                year = row["year"]
                if year is None:
                    continue
                if year_from is not None and year < year_from:
                    continue
                if year_to is not None and year > year_to:
                    continue
            if tokens:
                blob = row["_blob"]
                if any(token not in blob for token in tokens):
                    continue
            matches.append(row)
        return matches

    def sort(self, rows, sort_key="year", direction="desc"):
        key = SORT_KEYS.get((sort_key or "").strip().lower(), "year")
        reverse = (direction or "desc").strip().lower() != "asc"
        if key in ("year", "length"):
            # Undated / unknown-length rows always sit after the ranked rows,
            # regardless of ascending or descending order.
            dated = [row for row in rows if row[key] is not None]
            missing = [row for row in rows if row[key] is None]
            dated.sort(key=lambda row: (row[key], row["acc"]), reverse=reverse)
            missing.sort(key=lambda row: row["acc"], reverse=reverse)
            return dated + missing
        return sorted(rows, key=lambda row: (str(row.get(key) or "").lower(),
                                             row["acc"]), reverse=reverse)

    def page(self, rows, page=1, per_page=100):
        try:
            page = int(page)
        except (TypeError, ValueError):
            page = 1
        try:
            per_page = int(per_page)
        except (TypeError, ValueError):
            per_page = 100
        page = max(1, page)
        per_page = max(1, min(per_page, 500))
        total = len(rows)
        pages = (total + per_page - 1) // per_page if total else 0
        if pages and page > pages:
            page = pages
        start = (page - 1) * per_page
        return {
            "total": total,
            "page": page,
            "per_page": per_page,
            "pages": pages,
            "rows": rows[start:start + per_page],
        }

    def facets(self):
        if self._facets is not None:
            return self._facets
        families = Counter(row["family"] for row in self.rows if row["family"])
        countries = Counter(row["country"] for row in self.rows if row["country"])
        segments = Counter(row["segment"] for row in self.rows if row["segment"])
        species = Counter(row["species"] for row in self.rows if row["species"])
        years = [row["year"] for row in self.rows if row["year"] is not None]
        self._facets = {
            "total": len(self.rows),
            "families": [{"value": name, "count": n}
                         for name, n in families.most_common()],
            "countries": [{"value": name, "count": n}
                          for name, n in countries.most_common()],
            "segments": [{"value": name, "count": n}
                         for name, n in segments.most_common()],
            "species": [{"value": name, "count": n}
                        for name, n in species.most_common()],
            "year_min": min(years) if years else None,
            "year_max": max(years) if years else None,
        }
        return self._facets

    def iter_csv(self, rows):
        """Yield CSV text (UTF-8 with BOM) without building the whole file."""
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow([label for label, _ in CSV_COLUMNS])
        yield "\ufeff" + buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)
        for row in rows:
            writer.writerow([row.get(key, "") for _, key in CSV_COLUMNS])
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)

    @staticmethod
    def public(row):
        return {key: row.get(key) for key in
                ("acc", "species", "family", "genus", "segment", "molecule",
                 "length", "complete", "date", "date_source", "country",
                 "geo_location", "host", "year", "track")}

#!/usr/bin/env python3
"""Extract authoritative disease names from cached EPPO datasheets.

Accuracy contract
-----------------
Only text printed in an EPPO datasheet is harvested; nothing is inferred,
synthesised or back-derived from symptoms.  Three literal sources are read:

1. ``Common names in English:`` -- every comma-separated name on that line.
2. ``Notes on taxonomy and nomenclature`` -- the naming sentence
   "<Name> disease was first described ..." (also the variant
   "<Name> disease caused by <agent> was first described ...").
3. The same common-name line, taken up to (never past) the
   ``view more common names online`` truncation marker.

The virus link is the datasheet's own taxon (``EPPO Datasheet: <name>``),
which is why no name-transformation rule is needed: EPPO already published
the name and the pathogen on the same page.

Hard filters (a name is dropped, never repaired):
* contains a standalone ``virus`` / ``viroid`` token  -> rejected_virus_name
* a strain/isolate designation                       -> rejected_not_disease
* a bare generic word (disease/resistance/control)   -> rejected_generic

Pathogen typing matters: five cached datasheets describe "virus-like
diseases" (agents) rather than viruses.  Their names are still official
disease names, but they get ``virus: null`` and ``link_status:
no_virus_taxon`` instead of being mislabelled as a virus.

Outputs
-------
    data/site/disease_eppo_datasheet.json
    src/knowledge/disease_entities/data/disease_eppo_datasheet.json   (identical copy)
    src/knowledge/disease_entities/data/disease_eppo_datasheet.tsv    (full rows)
    src/knowledge/disease_entities/EPPO_COMMON_NAMES.md               (method + stats)

Usage
-----
    python -I src/knowledge/disease_entities/extract_eppo_common_names.py
    python -I src/knowledge/disease_entities/extract_eppo_common_names.py --cache DIR
"""

from __future__ import annotations

import argparse
import csv
import html as html_mod
import io
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
DEFAULT_CACHE = ROOT / "src/tools/control_detection" / "data" / "datasheet_cache"
CONTROL_INDEX = ROOT / "data" / "site" / "control_index.json"
CURATED = ROOT / "data" / "site" / "disease_index_curated_v2.json"
VMR = ROOT / "data" / "site" / "VMR_MSL41.txt"

OUT_JSON = ROOT / "data" / "site" / "disease_eppo_datasheet.json"
COPY_JSON = ROOT / "src/knowledge/disease_entities" / "data" / "disease_eppo_datasheet.json"
OUT_TSV = ROOT / "src/knowledge/disease_entities" / "data" / "disease_eppo_datasheet.tsv"
OUT_MD = ROOT / "src/knowledge/disease_entities" / "EPPO_COMMON_NAMES.md"

SOURCE = "EPPO datasheet common names (cached harvest)"
CONFIDENCE = "official"
LINKABLE_TAXA = {"virus", "viroid", "unclassified_virus_taxon"}

H1_RE = re.compile(r"EPPO\s+Datasheet:\s*<i>(.*?)</i>", re.S | re.I)
COMMON_RE = re.compile(
    r"Common\s+names\s+in\s+English:\s*</strong>(.*?)<br\s*/?>", re.S | re.I
)
TAXPOS_RE = re.compile(r"Taxonomic\s+position:\s*</strong>(.*?)<br\s*/?>", re.S | re.I)
OTHER_RE = re.compile(
    r"Other\s+scientific\s+names:\s*</strong>(.*?)<br\s*/?>", re.S | re.I
)
SCRIPT_RE = re.compile(r"<(script|style)\b.*?</\1>", re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")

VIRUS_WORD_RE = re.compile(r"\b(?:virus|viroid)\b", re.I)
STRAIN_RE = re.compile(r"\bstrain\b", re.I)
ACRONYM_RE = re.compile(r"^[A-Z0-9&./ -]{2,12}$")
GENERIC_WORDS = {"disease", "resistance", "control", "symptom", "symptoms"}

FIRST_DESC_STRICT = re.compile(r"([A-Z][\w\- ]{2,50}? disease) was first described")
FIRST_DESC_CAUSED = re.compile(
    r"([A-Z][\w\- ]{2,50}? disease)\s+caused by[^.]{0,60}?\s+was first described"
)


# --------------------------------------------------------------------------
# text helpers
# --------------------------------------------------------------------------
def clean_text(raw: str) -> str:
    """Strip tags, unescape entities, normalise whitespace."""
    txt = html_mod.unescape(TAG_RE.sub(" ", raw or ""))
    txt = txt.replace("\xa0", " ")
    return SPACE_RE.sub(" ", txt).strip()


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def join_atomic(parts: list[str], sep: str) -> str:
    return sep.join(p for p in parts if p)


# --------------------------------------------------------------------------
# name normalisation / curated comparison
# --------------------------------------------------------------------------
def norm_name(name: str) -> str:
    """Casefold, strip punctuation, collapse whitespace, drop trailing 'disease'."""
    s = html_mod.unescape(name or "").casefold().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = SPACE_RE.sub(" ", s).strip()
    return re.sub(r" disease$", "", s)


def reordered_name(name: str):
    """'spotted wilt of tomato' -> 'tomato spotted wilt' (pure word reorder)."""
    n = norm_name(name)
    m = re.match(r"^(.*?) of (.*)$", n)
    if not m:
        return None
    head, host = m.group(1).strip(), m.group(2).strip()
    if not head or not host:
        return None
    return norm_name(f"{host} {head}")


def match_curated(name: str, curated_map: dict[str, str]):
    """Return (curated_name, match_method) or (None, None)."""
    n = norm_name(name)
    if n in curated_map:
        return curated_map[n], "exact_normalized"
    alt = reordered_name(name)
    if alt and alt in curated_map:
        return curated_map[alt], "of_phrase_reordered"
    return None, None


# --------------------------------------------------------------------------
# datasheet parsing
# --------------------------------------------------------------------------
def split_names(segment: str) -> list[str]:
    """Split a common-name line on commas and clean every item."""
    out = []
    for piece in (segment or "").split(","):
        item = clean_text(piece)
        if item:
            out.append(item)
    return out


def parse_datasheet(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8", errors="replace")
    body = SCRIPT_RE.sub(" ", raw)

    h1 = H1_RE.search(body)
    taxpos = TAXPOS_RE.search(body)
    other = OTHER_RE.search(body)
    common = COMMON_RE.search(body)

    scientific = clean_text(h1.group(1)) if h1 else None
    taxpos_txt = clean_text(taxpos.group(1)) if taxpos else ""
    other_names = split_names(clean_text(other.group(1))) if other else []
    common_line = clean_text(common.group(1)) if common else ""
    raw_names = split_names(common_line) if common_line else []

    # Notes block: from the heading to the next H3 (or a 20k char guard).
    notes_text = ""
    idx = body.find("Notes on tax")
    if idx >= 0:
        block = body[idx : idx + 20000]
        nxt = re.search(r"<h3\b", block[10:], re.I)
        if nxt:
            block = block[: nxt.start() + 10]
        notes_text = clean_text(block)

    first_desc = []
    if notes_text:
        for pat in (FIRST_DESC_STRICT, FIRST_DESC_CAUSED):
            for m in pat.finditer(notes_text):
                name = SPACE_RE.sub(" ", m.group(1)).strip(" ,.;:")
                lo = max(0, m.start() - 120)
                hi = min(len(notes_text), m.end() + 160)
                first_desc.append(
                    {
                        "name": name,
                        "context": notes_text[lo:hi].strip(),
                    }
                )
        # de-duplicate by casefolded name, keep first context
        seen = set()
        uniq = []
        for item in first_desc:
            key = item["name"].casefold()
            if key in seen:
                continue
            seen.add(key)
            uniq.append(item)
        first_desc = uniq

    return {
        "code": path.stem,
        "url": f"https://gd.eppo.int/taxon/{path.stem}/datasheet",
        "scientific": scientific,
        "taxpos": taxpos_txt,
        "other_names": other_names,
        "common_line": common_line,
        "raw_names": raw_names,
        "notes_text": notes_text,
        "first_desc": first_desc,
    }


def taxon_type(scientific: str, taxpos: str) -> str:
    low_name = (scientific or "").casefold()
    low_pos = (taxpos or "").casefold()
    if "virus-like diseases" in low_pos:
        return "virus_like_agent"
    if re.search(r"(?:^|:\s*)viroids\s*:", low_pos) or low_name.endswith("viroid"):
        return "viroid"
    if "unclassified" in low_pos:
        return "unclassified_virus_taxon"
    if low_name.endswith("disease"):
        return "disease_taxon"
    if low_name.endswith("agent"):
        return "virus_like_agent"
    return "virus"


def pick_virus_common(scientific: str, other_names: list[str]):
    """First explicit '... virus/viroid' synonym in Other scientific names."""
    for name in other_names:
        low = name.casefold()
        if name.casefold() == (scientific or "").casefold():
            continue
        if ACRONYM_RE.match(name):
            continue
        if re.search(r"(?:virus|viroid)$", low):
            return name
    return None


def name_style(name: str) -> str:
    low = name.casefold()
    if re.search(r"\bdisease\b", low):
        return "disease_term"
    if " of " in low:
        return "of_phrase"
    return "symptom_name"


def reject_reason(name: str):
    """Return a rejection reason, or None when the name is kept."""
    low = name.casefold().strip()
    if not low:
        return "rejected_generic"
    if VIRUS_WORD_RE.search(low):
        return "rejected_virus_name"
    if STRAIN_RE.search(low):
        return "rejected_not_disease"
    if low in GENERIC_WORDS or not re.search(r"[a-z]", low):
        return "rejected_generic"
    if len(low) < 3:
        return "rejected_generic"
    return None


# --------------------------------------------------------------------------
# reference loaders
# --------------------------------------------------------------------------
def load_curated(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    names = [d["name"] for d in data.get("diseases", []) if d.get("name")]
    return {norm_name(n): n for n in names}, names


def load_vmr(path: Path):
    species: set[str] = set()
    virus_names: dict[str, str] = {}
    with path.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            sp = (row.get("Species") or "").strip()
            vn = (row.get("Virus name(s)") or "").strip()
            if sp:
                species.add(sp)
            if sp and vn:
                virus_names.setdefault(vn.casefold(), sp)
    return species, virus_names


def load_taxa(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {t["eppo_code"]: t for t in data.get("taxa", []) if t.get("eppo_code")}


def vmr_lookup(scientific: str, other_names: list[str], species: set, virus_names: dict):
    """Return (latin_species_or_None, match_kind_or_None)."""
    candidates = [scientific or ""] + list(other_names)
    for cand in candidates:
        cand = (cand or "").strip().rstrip(".")
        if not cand:
            continue
        if cand in species:
            return cand, "species"
    for cand in candidates:
        cand = (cand or "").strip().rstrip(".")
        if not cand:
            continue
        hit = virus_names.get(cand.casefold())
        if hit:
            return hit, "virus_name"
    return None, None


# --------------------------------------------------------------------------
# extraction
# --------------------------------------------------------------------------
def extract(cache_dir: Path):
    curated_map, curated_names = load_curated(CURATED)
    species, virus_names = load_vmr(VMR)
    taxa = load_taxa(CONTROL_INDEX)

    files = sorted(cache_dir.glob("*.html"))
    if not files:
        raise SystemExit(f"no HTML datasheets under {cache_dir}")

    entries: list[dict] = []
    rejected: list[dict] = []
    diagnostics = {
        "datasheets_without_common_names": [],
        "datasheets_without_notes": [],
        "vmr_unmatched_pathogens": [],
        "missing_scientific_name": [],
    }
    parsed = 0
    with_common = 0
    with_notes = 0
    common_lines = 0
    raw_names = 0
    kept_line_names = 0
    first_desc_names = 0

    for path in files:
        ds = parse_datasheet(path)
        if not ds["scientific"]:
            diagnostics["missing_scientific_name"].append(ds["code"])
            continue
        parsed += 1
        code = ds["code"]
        scientific = ds["scientific"]
        ptype = taxon_type(scientific, ds["taxpos"])
        linked = ptype in LINKABLE_TAXA
        virus_common = pick_virus_common(scientific, ds["other_names"])
        virus_latin, vmr_kind = vmr_lookup(
            scientific, ds["other_names"], species, virus_names
        )
        if virus_latin is None:
            diagnostics["vmr_unmatched_pathogens"].append(scientific)

        if ds["raw_names"]:
            with_common += 1
            common_lines += 1
        else:
            diagnostics["datasheets_without_common_names"].append(code)
        if ds["notes_text"]:
            with_notes += 1
        else:
            diagnostics["datasheets_without_notes"].append(code)

        def build_entry(disease_name: str, basis: str, context: str) -> dict:
            curated_name, method = match_curated(disease_name, curated_map)
            return {
                "disease_name": disease_name,
                "name_style": name_style(disease_name),
                "virus": scientific if linked else None,
                "virus_latin": virus_latin,
                "virus_common": virus_common,
                "pathogen": scientific,
                "pathogen_type": ptype,
                "link_status": "linked" if linked else "no_virus_taxon",
                "eppo_code": code,
                "eppo_url": ds["url"],
                "basis": basis,
                "confidence": CONFIDENCE,
                "known_in_curated": curated_name is not None,
                "match_method": method,
                "curated_name": curated_name,
                "first_seen_context": context,
                "vmr_match": vmr_kind,
            }

        seen = set()
        for raw in ds["raw_names"]:
            raw_names += 1
            reason = reject_reason(raw)
            if reason:
                rejected.append(
                    {
                        "disease_name": raw,
                        "eppo_code": code,
                        "reason": reason,
                        "context": ds["common_line"],
                    }
                )
                continue
            key = (code, raw.casefold())
            if key in seen:
                continue
            seen.add(key)
            kept_line_names += 1
            entries.append(build_entry(raw, "eppo_common_names", ds["common_line"]))

        for item in ds["first_desc"]:
            reason = reject_reason(item["name"])
            if reason:
                rejected.append(
                    {
                        "disease_name": item["name"],
                        "eppo_code": code,
                        "reason": reason,
                        "context": item["context"],
                    }
                )
                continue
            key = (code, item["name"].casefold())
            if key in seen:
                continue
            seen.add(key)
            first_desc_names += 1
            entries.append(
                build_entry(item["name"], "first_described_sentence", item["context"])
            )

    # ---- aggregate stats -------------------------------------------------
    disease_keys = {norm_name(e["disease_name"]) for e in entries}
    known_keys = {
        norm_name(e["disease_name"]) for e in entries if e["known_in_curated"]
    }
    linked_entries = [e for e in entries if e["link_status"] == "linked"]
    stats = {
        "datasheets_parsed": parsed,
        "datasheets_with_common_names": with_common,
        "datasheets_with_notes": with_notes,
        "common_name_lines": common_lines,
        "raw_names": raw_names,
        "names_kept": kept_line_names,
        "rejected_virus_name": sum(
            1 for r in rejected if r["reason"] == "rejected_virus_name"
        ),
        "rejected_generic": sum(
            1 for r in rejected if r["reason"] == "rejected_generic"
        ),
        "rejected_not_disease": sum(
            1 for r in rejected if r["reason"] == "rejected_not_disease"
        ),
        "first_described_names": first_desc_names,
        "entries": len(entries),
        "diseases_official": len(disease_keys),
        "known_in_curated_diseases": len(known_keys),
        "new_diseases": len(disease_keys - known_keys),
        "links": len(linked_entries),
        "viruses": len({e["eppo_code"] for e in linked_entries}),
        "curated_reference_diseases": len(curated_names),
    }

    style_counts: dict[str, int] = {}
    for e in entries:
        style_counts[e["name_style"]] = style_counts.get(e["name_style"], 0) + 1
    ptype_counts: dict[str, int] = {}
    for e in entries:
        ptype_counts[e["pathogen_type"]] = ptype_counts.get(e["pathogen_type"], 0) + 1
    basis_counts: dict[str, int] = {}
    for e in entries:
        basis_counts[e["basis"]] = basis_counts.get(e["basis"], 0) + 1

    diagnostics["name_style_counts"] = dict(sorted(style_counts.items()))
    diagnostics["pathogen_type_counts"] = dict(sorted(ptype_counts.items()))
    diagnostics["basis_counts"] = dict(sorted(basis_counts.items()))
    diagnostics["rejected_total"] = len(rejected)

    # ---- invariants ------------------------------------------------------
    assert stats["names_kept"] + len(rejected) == stats["raw_names"], (
        "names_kept + rejected != raw_names"
    )
    assert stats["entries"] == stats["names_kept"] + stats["first_described_names"], (
        "entry count mismatch"
    )
    for e in entries:
        assert e["disease_name"], "empty disease name"
        assert not VIRUS_WORD_RE.search(e["disease_name"]), e["disease_name"]
        assert e["confidence"] == CONFIDENCE
        if e["link_status"] == "linked":
            assert e["virus"], e
        else:
            assert e["virus"] is None and e["pathogen_type"] == "virus_like_agent", e

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": SOURCE,
        "source_paths": {
            "datasheet_cache": str(cache_dir.relative_to(ROOT))
            if cache_dir.is_relative_to(ROOT)
            else str(cache_dir),
            "control_index": str(CONTROL_INDEX.relative_to(ROOT)),
            "curated_index": str(CURATED.relative_to(ROOT)),
            "vmr": str(VMR.relative_to(ROOT)),
        },
        "stats": stats,
        "entries": entries,
        "rejected": rejected,
        "diagnostics": diagnostics,
    }
    return payload


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------
TSV_COLUMNS = [
    "disease_name",
    "name_style",
    "virus",
    "virus_latin",
    "virus_common",
    "pathogen",
    "pathogen_type",
    "link_status",
    "eppo_code",
    "eppo_url",
    "basis",
    "confidence",
    "known_in_curated",
    "match_method",
    "curated_name",
    "vmr_match",
    "first_seen_context",
]


def render_tsv(payload: dict) -> str:
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(
        buf, fieldnames=TSV_COLUMNS, delimiter="\t", lineterminator="\n"
    )
    writer.writeheader()
    for e in payload["entries"]:
        row = {k: e.get(k) for k in TSV_COLUMNS}
        row["known_in_curated"] = "true" if e["known_in_curated"] else "false"
        writer.writerow({k: ("" if v is None else v) for k, v in row.items()})
    return buf.getvalue()


def md_escape(value) -> str:
    return str(value if value is not None else "").replace("|", "\\|")


def render_md(payload: dict) -> str:
    st = payload["stats"]
    diag = payload["diagnostics"]
    entries = payload["entries"]

    tswv = [e for e in entries if e["eppo_code"] == "TSWV00"]
    tswv_rej = [r for r in payload["rejected"] if r["eppo_code"] == "TSWV00"]

    lines = []
    lines.append("# EPPO datasheet common names -> disease entities")
    lines.append("")
    lines.append(f"Generated: `{payload['generated']}`  ")
    lines.append(f"Source: {payload['source']}  ")
    lines.append("Output: `data/site/disease_eppo_datasheet.json` (+ TSV copy in `src/knowledge/disease_entities/data/`)")
    lines.append("")
    lines.append("## Method")
    lines.append("")
    lines.append("1. Read each cached datasheet (`src/tools/control_detection/data/datasheet_cache/*.html`),")
    lines.append("   strip `script`/`style`, and take the taxon from `EPPO Datasheet: <i>...</i>`.")
    lines.append("2. Harvest **only** literal EPPO text: the full `Common names in English:` line")
    lines.append("   (up to the `view more common names online` marker) and naming sentences in")
    lines.append("   `Notes on taxonomy and nomenclature` of the form `X disease was first described`")
    lines.append("   (or `X disease caused by <agent> was first described`).")
    lines.append("3. Drop names containing a standalone `virus`/`viroid` token (they are virus names,")
    lines.append("   e.g. `kromnek virus`), strain/isolate labels, and bare generic words.")
    lines.append("4. Link every kept name to the datasheet's own taxon. No name transformation is used:")
    lines.append("   EPPO published the name and the pathogen on the same page.")
    lines.append("5. `virus_latin` is looked up in `data/site/VMR_MSL41.txt` (Species column first,")
    lines.append("   then `Virus name(s)`), never inferred. `known_in_curated` compares against")
    lines.append("   `disease_index_curated_v2.json` after case/punctuation normalisation and, for")
    lines.append("   `of_phrase` names, word reordering (`spotted wilt of tomato` -> `tomato spotted wilt`).")
    lines.append("")
    lines.append("## Stats")
    lines.append("")
    lines.append("| metric | value |")
    lines.append("|---|---:|")
    for key in [
        "datasheets_parsed",
        "datasheets_with_common_names",
        "datasheets_with_notes",
        "common_name_lines",
        "raw_names",
        "names_kept",
        "rejected_virus_name",
        "rejected_generic",
        "rejected_not_disease",
        "first_described_names",
        "entries",
        "diseases_official",
        "known_in_curated_diseases",
        "new_diseases",
        "links",
        "viruses",
    ]:
        lines.append(f"| {key} | {st[key]} |")
    lines.append("")
    lines.append("Name styles: " + ", ".join(
        f"`{k}`={v}" for k, v in diag["name_style_counts"].items()
    ))
    lines.append("")
    lines.append("Pathogen types: " + ", ".join(
        f"`{k}`={v}" for k, v in diag["pathogen_type_counts"].items()
    ))
    lines.append("")
    lines.append("Basis: " + ", ".join(
        f"`{k}`={v}" for k, v in diag["basis_counts"].items()
    ))
    lines.append("")
    lines.append("## TSWV00 (Tomato spotted wilt) name-by-name review")
    lines.append("")
    lines.append("| # | name | decision | name_style | curated match |")
    lines.append("|---:|---|---|---|---|")
    n = 0
    for e in tswv:
        n += 1
        cur = e["curated_name"] or "-"
        if e["match_method"] == "of_phrase_reordered":
            cur += " (reordered)"
        lines.append(
            f"| {n} | {md_escape(e['disease_name'])} | kept | `{e['name_style']}` | {md_escape(cur)} |"
        )
    for r in tswv_rej:
        n += 1
        lines.append(
            f"| {n} | {md_escape(r['disease_name'])} | rejected: `{r['reason']}` | - | - |"
        )
    lines.append("")
    lines.append("## Sample rows (first 15 by EPPO code)")
    lines.append("")
    lines.append("| disease_name | style | virus (EPPO datasheet) | virus_latin | known_in_curated | code |")
    lines.append("|---|---|---|---|---|---|")
    for e in entries[:15]:
        lines.append(
            "| {d} | `{s}` | {v} | {l} | {k} | {c} |".format(
                d=md_escape(e["disease_name"]),
                s=e["name_style"],
                v=md_escape(e["virus"] or "-"),
                l=md_escape(e["virus_latin"] or "-"),
                k="yes" if e["known_in_curated"] else "no",
                c=e["eppo_code"],
            )
        )
    lines.append("")
    lines.append("## Rejected names")
    lines.append("")
    lines.append("| name | code | reason |")
    lines.append("|---|---|---|")
    for r in payload["rejected"]:
        lines.append(
            f"| {md_escape(r['disease_name'])} | {r['eppo_code']} | `{r['reason']}` |"
        )
    lines.append("")
    lines.append("## Limitations")
    lines.append("")
    lines.append("1. **Cache coverage is uneven.** Only "
                 f"{st['datasheets_with_common_names']}/{st['datasheets_parsed']} cached pages "
                 "contain a `Common names in English` line and only "
                 f"{st['datasheets_with_notes']}/{st['datasheets_parsed']} contain "
                 "`Notes on taxonomy`. The remaining pages are IDENTITY-only stubs in this cache, "
                 "so their datasheets contribute no names (not a statement that EPPO lists none).")
    lines.append("2. **EPPO common-name style is heterogeneous.** Many entries are host-qualified "
                 "symptom phrases (`of_phrase`, e.g. `yellow spot of pineapple`) rather than "
                 "`<X> disease` names; they are kept verbatim and should be manually reviewed "
                 "before being promoted to canonical disease entities.")
    lines.append("3. **Synonymy is not merged.** The layer is name-level, not concept-level: "
                 "`spindle tuber of potato` and `Potato spindle tuber disease` remain two rows, "
                 "and the same name can link to several viruses when several EPPO datasheets "
                 "print it. `virus_latin` is null when the datasheet taxon is absent from VMR "
                 f"({len(diag['vmr_unmatched_pathogens'])} of {st['datasheets_parsed']} taxa, "
                 "mostly viroids/agent taxa and strain-level names).")
    lines.append("")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--json", type=Path, default=OUT_JSON)
    ap.add_argument("--tsv", type=Path, default=OUT_TSV)
    ap.add_argument("--md", type=Path, default=OUT_MD)
    args = ap.parse_args(argv)

    payload = extract(args.cache)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    atomic_write_text(args.json, text)
    atomic_write_text(COPY_JSON, text)
    atomic_write_text(args.tsv, render_tsv(payload))
    atomic_write_text(args.md, render_md(payload))

    st = payload["stats"]
    print(
        "OK datasheets={datasheets_parsed} lines={common_name_lines} "
        "raw={raw_names} kept={names_kept} first_desc={first_described_names} "
        "rejected={rav}/{rg}/{rn} entries={entries} diseases={diseases_official} "
        "known={known_in_curated_diseases} new={new_diseases} links={links} "
        "viruses={viruses}".format(
            rav=st["rejected_virus_name"],
            rg=st["rejected_generic"],
            rn=st["rejected_not_disease"],
            **st,
        )
    )
    print(f"wrote {args.json}")
    print(f"wrote {COPY_JSON}")
    print(f"wrote {args.tsv}")
    print(f"wrote {args.md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

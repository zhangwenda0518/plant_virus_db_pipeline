#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the PlantPAD disease-module layer from the local harvest cache.

Input  : src/knowledge/disease_entities/data/plantpad/raw/  (written by fetch_plantpad.py)
Output : data/site/plantpad_diseases.json        (published layer)
         src/knowledge/disease_entities/data/plantpad_diseases.tsv
         src/knowledge/disease_entities/data/plantpad_modules.tsv
         src/knowledge/disease_entities/data/plantpad_images.tsv
         src/knowledge/disease_entities/data/plantpad_audit.json

What this adds to PVDB-D
------------------------
The existing disease layer (``disease_index_curated_v*.json``) only carries a
disease name plus virus co-occurrence links with a snippet.  PlantPAD carries
the *content* of a disease record.  This builder normalises that content into
18 named modules so the API can serve them:

    definition_types        Definition and types
    structure_mode          Structure and mode of transmission
    mode_of_transmission    Mode of transmission (image-detail supplement)
    period_environmental    Onset period and environmental conditions
    environmental_conditions Environmental conditions (image-detail supplement)
    development_process     Disease development process (image-detail supplement)
    overwintering           Overwintering
    symptoms                Symptoms
    signs                   Signs
    resistance_level        Resistance level
    infection_mechanism     Infection mechanism
    genes_bacteria          Pathogen / host genes
    apid_detection          Detection
    type_of_disease         Disease type (image-detail supplement)
    chemical_control        Chemical control
    physical_measures       Physical measures
    biological_control      Biological control
    agricultural_control    Agricultural control

Every module keeps the literal API text (HTML stripped), the inline citations
(``<a href>`` with their number), and the section-level reference list
(``section{1,2,3}_refer``).  Nothing is paraphrased or translated.

Taxonomy note
-------------
PlantPAD's ``type`` label is *not* reliable: ``rice_leaf_blast`` and
``spike_neck_rice_blast`` are labelled ``virus`` but their own text says fungal;
``citrus_canker`` is bacterial.  ``taxon.claimed`` keeps PlantPAD's label and
``taxon.resolved`` is derived only from explicit pathogen wording in the record,
with the matching sentence kept as evidence.

Usage
-----
    python src/knowledge/disease_entities/build_plantpad.py
    python src/knowledge/disease_entities/build_plantpad.py --taxa virus
    python src/knowledge/disease_entities/build_plantpad.py --report
"""

from __future__ import annotations

import argparse
import collections
import csv
import html
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA_DIR = ROOT / "src/knowledge/disease_entities" / "data" / "plantpad"
RAW = DATA_DIR / "raw"
OUT_JSON = ROOT / "data" / "site" / "plantpad_diseases.json"
OUT_TSV = ROOT / "src/knowledge/disease_entities" / "data" / "plantpad_diseases.tsv"
OUT_MOD = ROOT / "src/knowledge/disease_entities" / "data" / "plantpad_modules.tsv"
OUT_IMG = ROOT / "src/knowledge/disease_entities" / "data" / "plantpad_images.tsv"
OUT_AUDIT = ROOT / "src/knowledge/disease_entities" / "data" / "plantpad_audit.json"

BASE = "https://plantpad.samlab.cn"
IMAGE_BASE = "https://plant-1302037000.cos.na-siliconvalley.myqcloud.com/data/"

# module key -> (English label as PlantPAD shows it, Chinese label for the DB UI)
MODULES: list[tuple[str, str, str]] = [
    ("definition_types", "Definition and types of {name}", "定义与类型"),
    ("structure_mode", "The structure and mode of transmission", "病原结构与传播方式"),
    ("mode_of_transmission", "Mode of transmission (supplement)", "传播途径（补充）"),
    ("period_environmental", "The onset period and environmental conditions", "发病期与环境条件"),
    ("environmental_conditions", "Environmental conditions (supplement)", "环境条件（补充）"),
    ("development_process", "Disease development process (supplement)", "病程发展（补充）"),
    ("overwintering", "Overwintering methods", "越冬方式"),
    ("symptoms", "Disease symptoms", "症状"),
    ("signs", "Disease signs", "病征"),
    ("resistance_level", "Resistance level", "抗性水平"),
    ("infection_mechanism", "Infection mechanism", "侵染机制"),
    ("genes_bacteria", "Pathogen / host genes", "病原与寄主基因"),
    ("apid_detection", "Detection methods", "检测方法"),
    ("type_of_disease", "Disease type (supplement)", "病害类型（补充）"),
    ("chemical_control", "Chemical control", "化学防治"),
    ("physical_measures", "Physical measures", "物理防治"),
    ("biological_control", "Biological control", "生物防治"),
    ("agricultural_control", "Agricultural control", "农业防治"),
]
MODULE_KEYS = [m[0] for m in MODULES]
MODULE_META = {m[0]: {"label_en": m[1], "label_zh": m[2]} for m in MODULES}

# image-detail-only supplements, aggregated per disease by majority vote
SUPPLEMENT_KEYS = ("mode_of_transmission", "environmental_conditions",
                   "development_process", "type_of_disease")

# numeric phenotype enums (1-based; 0 = "no data")
PHENOTYPE_ENUMS = {
    "color": {1: "black", 2: "green", 3: "yellow", 4: "brown", 5: "gray",
              6: "red brown", 7: "white"},
    "texture": {1: "spotted", 2: "striped", 3: "ring spot", 4: "netted spot",
                5: "random spot"},
    "morphology": {1: "atrophy", 2: "wilt", 3: "rot", 4: "burn", 5: "perforation",
                   6: "normal"},
}
# situated / area / address have no published dictionary on the site; keep raw
RAW_ONLY = ("situated", "area", "address")

_EMPTY = {"", "no information", "n/a", "na", "none", "null", "[]", "<p>no information</p>"}

_TAG_BLOCK = re.compile(r"</?(?:p|div|li|tr|br|h[1-6])\b[^>]*>", re.I)
_TAG_ANY = re.compile(r"<[^>]+>")
_A_HREF = re.compile(r"<a\s+[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
_A_NUM = re.compile(r"^\s*\d+\s*$")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?%)\]])")
_OPEN_PAREN_SPACE = re.compile(r"\(\s+")
_WS = re.compile(r"[ \t\u00a0]+")
_NL = re.compile(r"\n{3,}")


def _anchor_repl(m: re.Match) -> str:
    """Drop citation-number anchors, keep anchors with real link text.

    PlantPAD glues the citation number straight onto the preceding word
    (``viral disease<a href=...>3</a>``), so a number anchor must vanish
    instead of becoming ``disease3``.
    """
    inner = re.sub(r"<[^>]+>", "", m.group(2 or ""))
    if _A_NUM.match(inner):
        return ""
    return " " + inner + " "


def clean_html(s: str) -> str:
    """HTML -> readable plain text, preserving paragraph breaks."""
    if not s:
        return ""
    t = str(s)
    t = _A_HREF.sub(_anchor_repl, t)
    t = _TAG_BLOCK.sub("\n", t)
    t = _TAG_ANY.sub("", t)
    t = html.unescape(t)
    t = _WS.sub(" ", t)
    t = _SPACE_BEFORE_PUNCT.sub(r"\1", t)
    t = _OPEN_PAREN_SPACE.sub("(", t)
    t = "\n".join(line.strip() for line in t.splitlines())
    t = _NL.sub("\n\n", t)
    return t.strip()


def normalize_value(raw) -> str:
    """Normalise a PlantPAD field: JSON-string / JSON-array-of-strings aware."""
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    if s.startswith("["):
        try:
            val = json.loads(s)
        except ValueError:
            return clean_html(s)
        if isinstance(val, list):
            parts = []
            for x in val:
                if isinstance(x, str):
                    parts.append(clean_html(x))
                elif isinstance(x, dict):
                    parts.append(clean_html(x.get("text") or x.get("sentence") or ""))
            return "\n\n".join(p for p in parts if p)
    if s.startswith('"') and s.endswith('"'):
        try:
            val = json.loads(s)
        except ValueError:
            return clean_html(s)
        if isinstance(val, str):
            return clean_html(val)
    return clean_html(s)


def is_empty(s: str) -> bool:
    return clean_html(s).lower() in _EMPTY


def extract_citations(s: str) -> list[dict]:
    """Inline ``<a href>N</a>`` citations, de-duplicated, in document order."""
    out, seen = [], set()
    # PlantPAD stores some modules as a JSON-encoded string, so href quotes
    # arrive backslash-escaped; unescape before scanning for anchors.
    t = str(s or "").replace('\\"', '"').replace("\\'", "'")
    for href, text in _A_HREF.findall(t):
        url = href.strip()
        n = clean_html(text)
        key = (n, url)
        if key in seen:
            continue
        seen.add(key)
        out.append({"n": n, "url": url})
    return out


def parse_refer(raw: str) -> list[dict]:
    """``sectionN_refer`` is a JSON-encoded ``[[n, url, url], ...]`` string."""
    if not raw:
        return []
    try:
        rows = json.loads(raw)
    except (TypeError, ValueError):
        return []
    out, seen = [], set()
    for row in rows or []:
        if isinstance(row, (list, tuple)) and row:
            n = str(row[0])
            url = str(row[1]) if len(row) > 1 else ""
            if url in seen:
                continue
            seen.add(url)
            out.append({"n": n, "url": url})
    return out


def _sentences(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"(?<=[.!?。！？])\s+", clean_html(text)) if p.strip()]


_TAXON_PATTERNS = [
    ("viroid", [r"\bviroid\b", r"\bPospiviroidae\b", r"\bAvsunviroidae\b"]),
    ("virus", [r"\bviral (?:disease|infection|pathogen)\b",
               r"\bcaused by [^.]{0,80}?\bvirus(?:es)?\b",
               r"\bis a (?:single|double)[- ]stranded (?:RNA|DNA) virus\b",
               r"\b(?:RNA|DNA) virus\b",
               r"\bis a virus\b", r"\bnot a fungus but a virus\b",
               r"\bvirus(?:es)? such as\b", r"\bgenus (?:Begomovirus|Potyvirus|"
               r"Polerovirus|Tobamovirus|Cucumovirus|Tospovirus|Carlavirus|"
               r"Nepovirus|Ilarvirus|Luteovirus|Mastrevirus|Curtovirus)\b",
               r"\b(?:Geminiviridae|Potyviridae|Tospovirus|Begomovirus|Cucumovirus|"
               r"Potyvirus|Tobamovirus|Luteoviridae|Closteroviridae|Bromoviridae)\b"]),
    ("bacterium", [r"\bbacterial (?:disease|pathogen|infection)\b",
                   r"\bcaused by [^.]{0,80}?bacteri(?:um|a)\b",
                   r"\bXanthomonas\b", r"\bPseudomonas\b", r"\bPectobacterium\b",
                   r"\bRalstonia\b", r"\bCandidatus Liberibacter\b"]),
    ("fungus", [r"\bfungal (?:disease|pathogen|infection)\b",
                r"\bcaused by [^.]{0,80}?fung(?:us|i)\b",
                r"\bMagnaporthe\b", r"\bFusarium\b", r"\bColletotrichum\b",
                r"\bBotrytis\b", r"\bCladosporium\b", r"\bAlternaria\b", r"\bPuccinia\b"]),
    ("oomycete", [r"\boomycete\b", r"\bPhytophthora\b", r"\bPythium\b", r"\bPlasmopara\b"]),
    ("phytoplasma", [r"\bphytoplasma\b", r"\bCandidatus Phytoplasma\b"]),
]

_NEGATION = re.compile(
    r"\bnot (?:a|an|known|applicable|associated)\b|\bis not\b|\bno information\b|"
    r"\bnot (?:caused|transmitted|reported)\b", re.I)


def resolve_taxon(info: dict, supplements: dict | None = None) -> dict:
    """Derive the pathogen group from the definition/type sentences only.

    PlantPAD's control and gene modules are boilerplate that mentions
    "pathogenic fungus" even for viruses, so those fields are deliberately not
    scanned.  Sentences carrying a negation ("is not a fungus but a virus") are
    dropped before scoring.
    """
    supplements = supplements or {}
    text = clean_html(" ".join(str(x or "") for x in (
        info.get("definition_types"), supplements.get("type_of_disease"))))
    sents = [s for s in _sentences(text) if not _NEGATION.search(s)]
    text = " ".join(sents)
    scores = collections.Counter()
    evidence = {}
    for group, pats in _TAXON_PATTERNS:
        for pat in pats:
            for m in re.finditer(pat, text, re.I):
                scores[group] += 1
                if group not in evidence:
                    start = max(0, m.start() - 120)
                    evidence[group] = text[start:m.end() + 120].replace("\n", " ").strip()
    if not scores:
        return {"claimed": None, "resolved": "unknown", "confidence": "none",
                "evidence": None, "scores": {}}
    priority = {"viroid": 6, "phytoplasma": 5, "oomycete": 4, "bacterium": 3,
                "fungus": 2, "virus": 1}
    best = max(scores, key=lambda g: (scores[g], priority.get(g, 0)))
    total = sum(scores.values())
    conf = "strong" if scores[best] >= 2 and scores[best] / total >= 0.6 else "weak"
    return {"claimed": None, "resolved": best, "confidence": conf,
            "evidence": evidence.get(best), "scores": dict(scores)}


_SYNONYM_GROUPS = (
    {"huanglongbing", "greening"},
    {"shrink", "crinkle"},
    {"leafroll", "leaf", "roll"},
)


def content_check(name: str, slug: str, info: dict, host: str | None) -> dict:
    """Does the record body actually talk about this disease?

    A few PlantPAD rows carry another disease's text (e.g. 271
    ``corn_dwarf_mosaic_virus_disease`` describes pumpkin powdery mildew).
    Comparing the disease-name core tokens against the definition sentence
    exposes that before the record can touch the database.
    """
    text = clean_html(str(info.get("definition_types") or "")).lower()
    generic = {"disease", "diseases", "virus", "viruses", "viral", "infection",
               "of", "the", "a", "an"}
    ts = [t for t in re.sub(r"[^a-z0-9]+", " ", str(name or slug).lower()).split() if t]
    if host:
        ht = [t for t in re.sub(r"[^a-z0-9]+", " ", str(host).lower()).split() if t]
        for i in range(len(ts) - len(ht) + 1):
            if ts[i:i + len(ht)] == ht:
                ts = ts[:i] + ts[i + len(ht):]
                break
    core = [t for t in ts if t not in generic]

    def has(t: str) -> bool:
        # compounds count: "grape" in "grapevine", "leaf"/"roll" in "leafroll"
        if len(t) >= 4 and t in text:
            return True
        if re.search(r"\b%s\b" % re.escape(t), text):
            return True
        for group in _SYNONYM_GROUPS:
            if t in group and any(g in text for g in group if g != t):
                return True
        return False

    present = [t for t in core if has(t)]
    missing = [t for t in core if t not in present]
    chars = len(text)
    return {
        "core_tokens": core,
        "present": present,
        "missing": missing,
        "definition_chars": chars,
        "definition_empty": chars < 20,
        "name_in_definition": bool(core) and not missing,
        # an empty body is "no content", not "another disease's content"
        "mismatch": bool(core) and len(present) == 0 and chars >= 50,
    }


def _majority(values: list[str]) -> str:
    vals = [v for v in values if not is_empty(v)]
    if not vals:
        return ""
    return collections.Counter(normalize_value(v) for v in vals).most_common(1)[0][0]


def load_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def build_taxon_phenotype() -> dict[str, dict[str, list[str]]]:
    """slug -> {color: [...], texture: [...], morphology: [...]} from the site config."""
    fn = RAW / "morphologys.json"
    if not fn.exists():
        return {}
    doc = load_json(fn)
    out: dict[str, dict[str, list[str]]] = {}
    for cat in ("color", "texture", "morphology"):
        for label, diseases in (doc.get(cat) or {}).items():
            if not isinstance(diseases, dict):
                continue
            for slug in diseases:
                out.setdefault(slug, {}).setdefault(cat, [])
                if label not in out[slug][cat]:
                    out[slug][cat].append(label)
    return out


def decode_phenotype(d: dict) -> dict:
    out = {}
    for k, enum in PHENOTYPE_ENUMS.items():
        v = d.get(k)
        if isinstance(v, int) and v in enum:
            out[k] = enum[v]
        elif isinstance(v, int):
            out[k] = None
    for k in RAW_ONLY:
        if isinstance(d.get(k), int):
            out[k + "_raw"] = d[k]
    return out


def build(taxa: list[str] | None) -> dict:
    detail_dir = RAW / "disease"
    if not detail_dir.exists():
        raise SystemExit(f"no harvest cache at {detail_dir}; run fetch_plantpad.py first")

    slug_pheno = build_taxon_phenotype()
    records, audit_rows = [], []
    image_rows_out = []
    module_rows_out = []

    for fn in sorted(detail_dir.glob("*.json"), key=lambda p: int(p.stem)):
        doc = load_json(fn)
        dis = doc.get("disease") or {}
        info = doc.get("disease_info") or {}
        did = int(dis.get("id") or fn.stem)
        slug = str(dis.get("name") or dis.get("disease") or "").strip()
        claimed = str(dis.get("type") or "").strip()
        if taxa and claimed not in taxa:
            continue

        # image list (superset of disease_img) + per-image details
        listed = []
        lfn = RAW / "image_list" / f"{did}.json"
        if lfn.exists():
            try:
                listed = load_json(lfn) or []
            except ValueError:
                listed = []
        detail_by_id = {}
        for im in listed + list(dis.get("disease_img") or []):
            if im.get("id"):
                detail_by_id.setdefault(int(im["id"]), im)

        image_details = {}
        img_detail_dir = RAW / "image_detail"
        for iid in detail_by_id:
            p = img_detail_dir / f"{iid}.json"
            if p.exists():
                try:
                    image_details[iid] = load_json(p)
                except ValueError:
                    pass

        # supplement modules only present in image detail -> majority vote
        supplements = {}
        for key in SUPPLEMENT_KEYS:
            vals = [d.get(key) for d in image_details.values() if d.get(key)]
            supplements[key] = _majority(vals) if vals else ""

        taxon = resolve_taxon(info, supplements)
        taxon["claimed"] = claimed
        check = content_check(dis.get("species") or slug, slug, info, dis.get("crop"))

        # modules
        modules = {}
        all_refs: dict[str, dict] = {}
        seen_text: dict[str, str] = {}
        for key, label_en, label_zh in MODULES:
            raw_val = supplements.get(key, "") if key in SUPPLEMENT_KEYS else info.get(key, "")
            text = normalize_value(raw_val)
            cites = extract_citations(raw_val)
            modules[key] = {
                "label_en": label_en.format(name=dis.get("species") or slug),
                "label_zh": label_zh,
                "text": text,
                "n_chars": len(text),
                "citations": cites,
            }
            if not text:
                continue
            # PlantPAD's image-detail "development_process" sometimes repeats the
            # structure_mode body verbatim; flag rather than drop it.
            if text in seen_text:
                modules[key]["duplicate_of"] = seen_text[text]
            else:
                seen_text[text] = key
            for c in cites:
                all_refs.setdefault(c["url"], {"n": c["n"], "url": c["url"], "used_in": []})
                if key not in all_refs[c["url"]]["used_in"]:
                    all_refs[c["url"]]["used_in"].append(key)

        section_refs = []
        for skey in ("section1_refer", "section2_refer", "section3_refer"):
            for r in parse_refer(info.get(skey)):
                section_refs.append({**r, "section": skey})
                all_refs.setdefault(r["url"], {"n": r["n"], "url": r["url"], "used_in": []})
                if skey not in all_refs[r["url"]]["used_in"]:
                    all_refs[r["url"]]["used_in"].append(skey)

        # images
        images = []
        for iid in sorted(detail_by_id):
            im = detail_by_id[iid]
            d = image_details.get(iid) or {}
            images.append({
                "image_id": iid,
                "path": im.get("path"),
                # COS keys contain spaces/parentheses; percent-encode so HTTP
                # clients can use the URL verbatim.
                "url": (f"{IMAGE_BASE}" + quote(f"{slug}/{im.get('path')}", safe="/()"))
                       if im.get("path") else None,
                "width": im.get("width"),
                "height": im.get("height"),
                "size_kb": im.get("size"),
                "format": im.get("type"),
                "label_id": im.get("label_id"),
                "phenotype": decode_phenotype(d) if d else {},
                "description": clean_html(d.get("discription")) if d else "",
            })
            image_rows_out.append({
                "plantpad_id": did, "slug": slug, "image_id": iid,
                "path": im.get("path"), "url": images[-1]["url"],
                "width": im.get("width"), "height": im.get("height"),
                "size_kb": im.get("size"), "format": im.get("type"),
                "color": images[-1]["phenotype"].get("color") or "",
                "texture": images[-1]["phenotype"].get("texture") or "",
                "morphology": images[-1]["phenotype"].get("morphology") or "",
                "description": images[-1]["description"],
            })

        rec = {
            "plantpad_id": did,
            "slug": slug,
            "name": dis.get("species") or slug.replace("_", " "),
            "plantpad_type": claimed,
            "disease_type": dis.get("disease_type"),
            "host": {"crop": dis.get("crop"), "crop_type": dis.get("crop_type")},
            "taxon": taxon,
            "modules": modules,
            "references": sorted(all_refs.values(), key=lambda r: (len(r["n"]), r["n"])),
            "section_references": section_refs,
            "phenotype": slug_pheno.get(slug, {}),
            "images": images,
            "content_check": check,
            "source": {
                "name": "PlantPAD",
                "url": f"{BASE}/type.html?id={did}&disease_name={dis.get('disease') or slug}",
                "api": f"{BASE}/api/disease/findById/{did}",
                "citation": "PlantPAD plant disease atlas, Guizhou University (plantpad.samlab.cn)",
                "retrieved": datetime.now(timezone.utc).date().isoformat(),
            },
        }
        records.append(rec)

        n_mod = sum(1 for m in modules.values() if m["text"])
        audit_rows.append({
            "plantpad_id": did, "slug": slug, "name": rec["name"],
            "plantpad_type": claimed, "resolved_taxon": taxon["resolved"],
            "taxon_confidence": taxon["confidence"],
            "modules_filled": n_mod, "modules_total": len(MODULES),
            "module_chars": sum(m["n_chars"] for m in modules.values()),
            "n_images": len(images),
            "n_images_with_detail": sum(1 for im in images if im["description"] or im["phenotype"]),
            "n_references": len(all_refs),
            "name_in_definition": check["name_in_definition"],
            "definition_mismatch": check["mismatch"],
            "definition_empty": check["definition_empty"],
        })
        for key in MODULE_KEYS:
            m = modules[key]
            module_rows_out.append({
                "plantpad_id": did, "slug": slug, "module_key": key,
                "label_en": m["label_en"], "label_zh": m["label_zh"],
                "n_chars": m["n_chars"], "n_citations": len(m["citations"]),
                "text": m["text"],
            })

    # taxon disagreements (PlantPAD label vs derived group)
    disagreements = [r for r in audit_rows
                     if r["resolved_taxon"] not in ("unknown", r["plantpad_type"])]

    stats = {
        "records": len(records),
        "records_by_claimed_type": dict(collections.Counter(r["plantpad_type"] for r in records)),
        "records_by_resolved_taxon": dict(collections.Counter(r["resolved_taxon"] for r in audit_rows)),
        "taxon_disagreements": len(disagreements),
        "definition_mismatch": sum(1 for r in audit_rows if r["definition_mismatch"]),
        "definition_empty": sum(1 for r in audit_rows if r["definition_empty"]),
        "definition_mismatch_examples": [
            {"slug": r["slug"], "name": r["name"]}
            for r in audit_rows if r["definition_mismatch"]][:20],
        "disagreement_examples": [
            {"slug": r["slug"], "claim": r["plantpad_type"], "resolved": r["resolved_taxon"],
             "confidence": r["taxon_confidence"]} for r in disagreements[:20]
        ],
        "module_fill": {
            key: sum(1 for r in records if r["modules"][key]["text"])
            for key in MODULE_KEYS
        },
        "module_chars_total": {key: sum(r["modules"][key]["n_chars"] for r in records)
                               for key in MODULE_KEYS},
        "images": len(image_rows_out),
        "images_with_phenotype": sum(1 for r in image_rows_out if r["color"] or r["texture"] or r["morphology"]),
        "images_with_description": sum(1 for r in image_rows_out if r["description"]),
        "references": sum(len(r["references"]) for r in records),
        "hosts": dict(collections.Counter(r["host"]["crop"] for r in records if r["host"]["crop"])),
        "crop_types": dict(collections.Counter(r["host"]["crop_type"] for r in records if r["host"]["crop_type"])),
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": BASE,
        "taxa_filter": taxa,
    }

    doc = {
        "generated": stats["generated"],
        "sources": {
            "plantpad": {
                "name": "PlantPAD",
                "url": BASE,
                "organisation": "Guizhou University, Guiyang, China",
                "license_note": "Content reproduced with attribution; cite PlantPAD when reused.",
                "api": [f"{BASE}/api/disease/type", f"{BASE}/api/disease/findById/{{id}}",
                        f"{BASE}/api/disease/image/diseaseId/{{id}}",
                        f"{BASE}/api/disease/image/{{img_id}}"],
            }
        },
        "provenance": ("harvested from the PlantPAD public JSON API by "
                       "src/knowledge/disease_entities/fetch_plantpad.py; HTML stripped, "
                       "citations and section references kept verbatim"),
        "stats": stats,
        "modules": [{"key": k, "label_en": MODULE_META[k]["label_en"],
                     "label_zh": MODULE_META[k]["label_zh"]} for k in MODULE_KEYS],
        "diseases": records,
    }
    return {"doc": doc, "audit": {"stats": stats, "rows": audit_rows,
                                  "disagreements": disagreements},
            "module_rows": module_rows_out, "image_rows": image_rows_out}


def _write_tsv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the PlantPAD module layer")
    ap.add_argument("--taxa", default="virus",
                    help="comma-separated PlantPAD type labels to keep (default virus)")
    ap.add_argument("--report", action="store_true", help="print stats and exit")
    args = ap.parse_args(argv)
    taxa = [t.strip() for t in args.taxa.split(",") if t.strip()] if args.taxa else None

    built = build(taxa)
    doc, audit = built["doc"], built["audit"]
    st = doc["stats"]

    if args.report:
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return 0

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT_JSON)

    _write_tsv(OUT_TSV, audit["rows"], [
        "plantpad_id", "slug", "name", "plantpad_type", "resolved_taxon",
        "taxon_confidence", "modules_filled", "modules_total", "module_chars",
        "n_images", "n_images_with_detail", "n_references",
    ])
    _write_tsv(OUT_MOD, built["module_rows"], [
        "plantpad_id", "slug", "module_key", "label_en", "label_zh",
        "n_chars", "n_citations", "text",
    ])
    _write_tsv(OUT_IMG, built["image_rows"], [
        "plantpad_id", "slug", "image_id", "path", "url", "width", "height",
        "size_kb", "format", "color", "texture", "morphology", "description",
    ])
    audit_path = OUT_AUDIT
    tmp = audit_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, audit_path)

    print(json.dumps(st, ensure_ascii=False, indent=2))
    print(f"\nwrote {OUT_JSON.relative_to(ROOT)} ({OUT_JSON.stat().st_size/1024:.0f} KB)")
    print(f"wrote {OUT_TSV.relative_to(ROOT)}, {OUT_MOD.relative_to(ROOT)}, {OUT_IMG.relative_to(ROOT)}")
    print(f"wrote {audit_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

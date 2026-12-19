#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Second-round review of the 138 non-selected disease-virus candidate links.

Scope
-----
``data/site/disease_index_validated.json`` contains 193 candidate links.  The
first-round curation log marks 55 of them ``true`` (they are already in the
curated index).  This script re-reads the remaining 138 candidate links and
rescues only links whose evidence sentence / paper title explicitly states that
the linked virus causes, induces or results in the disease.  Association,
co-occurrence, list, document-level and negative-detection links stay rejected.

Review rules
------------
rescue_true
    The sentence (or title) explicitly attributes the disease to the linked
    virus: "caused by", "causes", "causing", "inducing", "resulting in",
    "is a cause of", "implicated in causing"; the disease name occurs outside
    the virus name.
keep_weak
    Only association / co-occurrence / list / document-level evidence, a
    hedged possibility, or no specific virus named.
keep_wrong
    Wrong pathogen, false disease name (e.g. name only inside a virus isolate
    name), negative detection, animal virus, or an invalid/truncated entity.

The review is deliberately conservative.  Malformed virus labels are left as
they appear in the candidate record and are flagged in ``reason``; they are not
silently normalised.  Several rescued links duplicate an already-curated
disease-virus pair but add new sentence-level evidence, which is the purpose of
a link-level rescue file.

Outputs
-------
data/site/disease_candidate_rescue.json          (main output)
src/knowledge/disease_entities/data/disease_candidate_rescue.json (copy)
src/knowledge/disease_entities/data/rescue_review.tsv       (all 138 rows)
"""

from __future__ import annotations

import csv
import io
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
VALIDATED_PATH = ROOT / "data" / "site" / "disease_index_validated.json"
CURATION_LOG_PATH = ROOT / "src/knowledge/disease_entities" / "data" / "disease_curation_log.tsv"
OUT_JSON = ROOT / "data" / "site" / "disease_candidate_rescue.json"
OUT_JSON_COPY = ROOT / "src/knowledge/disease_entities" / "data" / "disease_candidate_rescue.json"
OUT_TSV = ROOT / "src/knowledge/disease_entities" / "data" / "rescue_review.tsv"

VERDICTS = {"rescue_true", "keep_weak", "keep_wrong"}


def link_key(row: dict) -> str:
    """Stable key for the 138 reviewed links (no duplicate keys in this pool)."""
    return "|".join(
        str(row.get(field) or "")
        for field in ("disease_id", "virus", "source", "doi", "pmid")
    )


# ---------------------------------------------------------------------------
# Rescued links.  Each quote is an exact substring of evidence_sentence and
# is <= 200 characters.  Reasons are <= 100 characters.
# ---------------------------------------------------------------------------
RESCUE = {
    "PVDB-D00119|Citrus leprosis virus|literature_pvtext|10.1094/PHYTO-02-17-0042-R|28398876": {
        "reason": "title explicitly attributes citrus leprosis to CiLV-N; generic CiLV hypernym",
        "quote": "Citrus leprosis virus N: A New Dichorhavirus Causing Citrus Leprosis Disease",
    },
    "PVDB-D00173|Grapevine leafroll-associated virus|literature_pvtext|10.1094/PHYTO-12-14-0386-R|25822183": {
        "reason": "title explicitly attributes grapevine leafroll to GLRaV-4; generic GLRaV hypernym",
        "quote": (
            "Biological, Serological, and Molecular Characterization of a Highly Divergent "
            "Strain of Grapevine leafroll-associated virus 4 Causing Grapevine Leafroll Disease"
        ),
    },
    "PVDB-D00173|Grapevine leafroll-associated virus|literature_pvtext|10.1016/bs.aivir.2024.02.001|38461030": {
        "reason": "GLRaV-3 explicitly results in grapevine leafroll disease; generic GLRaV hypernym",
        "quote": (
            "Grapevine leafroll-associated virus 3 (GLRaV-3) is a major pathogen of grapevines "
            "worldwide resulting in grapevine leafroll disease (GLD)"
        ),
    },
    "PVDB-D00209|Sugarcane mosaic virus AOP|literature_pvtext|10.3389/fpls.2020.01279|32973838": {
        "reason": "SCMV explicitly inducing maize dwarf mosaic disease; AOP is a strain label",
        "quote": (
            "Sugarcane mosaic virus (SCMV; genus Potyvirus, family Potyviridae) is the "
            "prevalent virus inducing maize dwarf mosaic disease"
        ),
    },
    "PVDB-D00212|Sugarcane mosaic virus AOP|literature_pvtext|10.1094/PDIS-07-13-0727-PDN|30708716": {
        "reason": "SCMV plus MCMV co-infection; both viruses implicated in causing MLN",
        "quote": (
            "caused by co-infection of MCMV and SCMV and the sugarcane plants harbor both "
            "viruses implicated in causing maize lethal necrosis"
        ),
    },
    "PVDB-D00212|Sugarcane mosaic virus AOP|literature_pvtext|10.3390/ijms20133146|31252649": {
        "reason": "synergistic MCMV+SCMV infection explicitly causes maize lethal necrosis",
        "quote": (
            "The synergistic infection of maize chlorotic mottle virus (MCMV) and sugarcane "
            "mosaic virus (SCMV) causes maize lethal necrosis"
        ),
    },
    "PVDB-D00255|borne mosaic virus|literature_pvtext|10.1007/s00705-021-05131-w|34132915": {
        "reason": "PWD explicitly caused by CABMV; linked label is a truncated fragment",
        "quote": (
            "Passion fruit woodiness disease (PWD), caused by cowpea aphid-borne mosaic "
            "virus (CABMV)"
        ),
    },
    "PVDB-D00306|of croton yellow vein mosaic virus|literature_pvtext|10.1186/1743-422X-9-43|22339942": {
        "reason": "CYVMV isolate explicitly causes radish leaf curl disease-Pataudi; truncated label",
        "quote": (
            "the virus causing radish leaf curl disease-Pataudi is an isolate of Croton "
            "yellow vein mosaic virus-[India] (CYVMV-IN)"
        ),
    },
    "PVDB-D00419|by Tomato yellow leaf curl virus|literature_pvtext|10.3390/microorganisms9040740|33916319": {
        "reason": "TYLCD explicitly caused by TYLCV; linked label has stray 'by'",
        "quote": (
            "Tomato yellow leaf curl disease (TYLCD) caused by tomato yellow leaf curl "
            "virus (TYLCV)"
        ),
    },
    "PVDB-D00419|by Tomato yellow leaf curl virus|literature_pvtext|10.1016/j.plantsci.2023.111955|38097048": {
        "reason": "TYLCD explicitly caused by TYLCV; linked label has stray 'by'",
        "quote": (
            "Tomato yellow leaf curl disease (TYLCD), caused by Tomato yellow leaf curl "
            "virus (TYLCV)"
        ),
    },
    "PVDB-D00419|of Tomato Yellow Leaf Curl Virus|literature_pvtext|10.1094/PDIS-06-14-0651-PDN|30699825": {
        "reason": "title explicitly names TYLCV mild strain as cause of TYLCD; stray 'of'",
        "quote": (
            "Recent Emergence of the Mild Strain of Tomato yellow leaf curl virus as a "
            "Cause of Tomato Yellow Leaf Curl Disease"
        ),
    },
}

# Clean, word-bounded quotes for long keep-row sentences.  These are exact
# substrings; apply_review() verifies every one of them.
QUOTE_OVERRIDES = {
    "PVDB-D00015|Apple necrotic mosaic virus|literature_pvtext|10.3390/v12040474|32331324": (
        "Apple mosaic disease is one of the most widely distributed and destructive "
        "diseases in apple cultivation worldwide"
    ),
    "PVDB-D00030|Barley yellow dwarf virus|literature_pvtext|10.1007/s00705-006-0846-4|17013543": (
        "plants with red/orange leaves were indicative of barley yellow dwarf disease, "
        "they were not reactive to specific antibodies corresponding to barley yellow "
        "dwarf virus"
    ),
    "PVDB-D00061|Dendrobium mosaic virus|literature_pvtext|10.1002/ps.1791|19569083": (
        "mosaic disease caused by the blackeye cowpea mosaic strain of bean common "
        "mosaic virus (BCMV)"
    ),
    "PVDB-D00070|Tobacco ringspot virus|literature_pvtext|10.1094/PDIS-94-1-0126B|30754422": (
        '"bud blight" isolate of TRSV'
    ),
    "PVDB-D00094|African cassava mosaic virus|literature_pvtext|10.1038/s41467-021-24720-6|34301941": (
        "viruses responsible for the cassava mosaic disease (CMD)"
    ),
    "PVDB-D00094|African cassava mosaic virus|literature_pvtext|10.3390/v16060941|38932233": (
        "South African cassava mosaic virus (SACMV), one of the causal agents of "
        "cassava mosaic disease (CMD)"
    ),
    "PVDB-D00132|Ageratum yellow vein virus|literature_pvtext|10.1016/j.vetmic.2003.10.005|14741124": (
        "a similar complex associated with cotton leaf curl disease (CLCuD)"
    ),
    "PVDB-D00144|sweet potato virus|literature_pvtext|10.3390/plants10020233|33504044": (
        "wheat yellow dwarf, wheat streak mosaic, potato tuber necrotic ringspot, faba "
        "bean necrotic yellows, pepino mosaic, tomato brown rugose fruit, and cucumber "
        "green mottle mosaic"
    ),
    "PVDB-D00145|Colombian datura virus|literature_pvtext|10.1094/PDIS-93-2-0196B|30764129": (
        "for several common viruses including Impatiens necrotic spot, Tobacco mosaic, "
        "Cucumber mosaic, and Tomato spotted wilt viruses and found to be negative for all"
    ),
    "PVDB-D00145|Potato virus Y|literature_pvtext|10.1094/PDIS.2001.85.4.443B|30831984": (
        "did not react with antisera to cucumber mosaic (CMV) or potato Y (PVY) viruses"
    ),
    "PVDB-D00165|sweet potato virus|literature_pvtext|10.3390/plants10020233|33504044": (
        "wheat yellow dwarf, wheat streak mosaic, potato tuber necrotic ringspot, faba "
        "bean necrotic yellows, pepino mosaic, tomato brown rugose fruit, and cucumber "
        "green mottle mosaic"
    ),
    "PVDB-D00273|Dendrobium mosaic virus|literature_pvtext|10.1007/s11033-022-07883-3|36028731": (
        "other BCMV strains of the peanut stripe (PSt) and the blackeye cowpea (BlC) strains"
    ),
    "PVDB-D00301|sweet potato virus|literature_pvtext|10.3390/plants10020233|33504044": (
        "wheat yellow dwarf, wheat streak mosaic, potato tuber necrotic ringspot, faba "
        "bean necrotic yellows, pepino mosaic, tomato brown rugose fruit, and cucumber "
        "green mottle mosaic"
    ),
    "PVDB-D00364|Beet necrotic yellow vein virus B|literature_pvtext|10.3390/v12060626|32531939": (
        "other viruses potentially associated with disease severity or the ability to "
        "overcome resistance genes used for sugar beet rhizomania disease management"
    ),
    "PVDB-D00388|Colombian datura virus|literature_pvtext|10.1094/PDIS-93-2-0196B|30764129": (
        "for several common viruses including Impatiens necrotic spot, Tobacco mosaic, "
        "Cucumber mosaic, and Tomato spotted wilt viruses and found to be negative for all"
    ),
    "PVDB-D00418|Colombian datura virus|literature_pvtext|10.1094/PDIS-93-2-0196B|30764129": (
        "for several common viruses including Impatiens necrotic spot, Tobacco mosaic, "
        "Cucumber mosaic, and Tomato spotted wilt viruses and found to be negative for all"
    ),
    "PVDB-D00419|Tomato yellow leaf curl Thailand virus|literature_pvtext|10.3390/insects16070721|40725351": (
        "its production is highly vulnerable to tomato yellow leaf curl disease (TYLCD), "
        "which is transmitted by whiteflies"
    ),
    "PVDB-D00455|sweet potato virus|literature_pvtext|10.3390/plants10020233|33504044": (
        "wheat yellow dwarf, wheat streak mosaic, potato tuber necrotic ringspot, faba "
        "bean necrotic yellows, pepino mosaic, tomato brown rugose fruit, and cucumber "
        "green mottle mosaic"
    ),
    "PVDB-D00457|sweet potato virus|literature_pvtext|10.3390/plants10020233|33504044": (
        "wheat yellow dwarf, wheat streak mosaic, potato tuber necrotic ringspot, faba "
        "bean necrotic yellows, pepino mosaic, tomato brown rugose fruit, and cucumber "
        "green mottle mosaic"
    ),
}

# Rows kept rejected but with a clearer second-round reason / quote.
RECLASSIFY = {
    "PVDB-D00255|borne mosaic virus|literature_pvtext|10.1186/s40064-015-1263-5|26413443": {
        "verdict": "keep_weak",
        "reason": "hedged 'may be caused by'; not definitive; linked label truncated",
        "quote": (
            "Passion fruit woodiness may be caused by Cowpea aphid-borne mosaic virus "
            "(CABMV)"
        ),
    },
    "PVDB-D00419|of Tomato Yellow Leaf Curl Virus|literature_pvtext|10.1094/PDIS-91-8-1056A|30780456": {
        "verdict": "keep_weak",
        "reason": "title says 'Associated with', association only; stray 'of'",
        "quote": (
            "First Report of Tomato yellow leaf curl virus Associated with Tomato Yellow "
            "Leaf Curl Disease"
        ),
    },
}


def load_review_rows() -> list[dict]:
    """Reconstruct the 138 non-true candidate links from validated + curation log.

    The curation log enumerates supported and candidate links in the same
    per-(disease, virus, source, status) order as the validated index.  We use
    that order to recover the full evidence sentence for each log row.
    """
    validated = json.loads(VALIDATED_PATH.read_text(encoding="utf-8"))
    groups: dict[tuple, list[tuple[dict, dict]]] = defaultdict(list)
    for disease in validated["diseases"]:
        for field, status in (
            ("viruses_supported", "supported"),
            ("viruses_candidate", "candidate"),
        ):
            for virus in disease.get(field) or []:
                groups[
                    (disease["disease_id"], virus["virus"], virus["source"], status)
                ].append((disease, virus))

    with CURATION_LOG_PATH.open("r", encoding="utf-8", newline="") as handle:
        log_rows = list(csv.DictReader(handle, delimiter="\t"))

    counters: Counter = Counter()
    rows: list[dict] = []
    for log in log_rows:
        group_key = (
            log["disease_id"],
            log["virus"],
            log["source"],
            log["evidence_status"],
        )
        index = counters[group_key]
        counters[group_key] += 1
        if log["evidence_status"] != "candidate" or log["verdict"] == "true":
            continue
        if group_key not in groups or index >= len(groups[group_key]):
            raise RuntimeError(f"cannot map curation-log row: {group_key} #{index}")
        disease, virus = groups[group_key][index]
        rows.append(
            {
                "disease_id": disease["disease_id"],
                "disease_name": disease["name"],
                "virus": virus["virus"],
                "source": virus["source"],
                "doi": virus.get("doi"),
                "pmid": virus.get("pmid"),
                "ictv_species": virus.get("ictv_species"),
                "family": virus.get("family"),
                "virus_scope": virus.get("virus_scope"),
                "gate_reasons": list(virus.get("gate_reasons") or []),
                "evidence_sentence": virus.get("evidence_sentence") or "",
                "first_verdict": log["verdict"],
                "first_reason": log["reason"],
                "first_note": log.get("reviewer_note", ""),
            }
        )

    # Integrity checks: every validated group was consumed exactly once and the
    # review scope is exactly the 138 candidate links not accepted in round 1.
    for group_key, members in groups.items():
        if counters[group_key] != len(members):
            raise RuntimeError(
                f"group size mismatch for {group_key}: "
                f"log={counters[group_key]} validated={len(members)}"
            )
    if len(log_rows) != 364:
        raise RuntimeError(f"unexpected curation-log size: {len(log_rows)}")
    if len(rows) != 138:
        raise RuntimeError(f"unexpected non-true candidate count: {len(rows)}")
    keys = [link_key(row) for row in rows]
    if len(keys) != len(set(keys)):
        raise RuntimeError("duplicate link keys in the 138-row review")
    return rows


def choose_quote(row: dict, verdict: str) -> str:
    """Return an exact <=200-character fragment supporting a keep verdict."""
    override = QUOTE_OVERRIDES.get(link_key(row))
    if override is not None:
        return override

    sentence = row["evidence_sentence"]
    if len(sentence) <= 200:
        return sentence

    if verdict == "keep_wrong":
        keywords = [
            "not reactive",
            "did not react",
            "negative for",
            "negative",
            "no part",
            "does not",
            "not ",
        ]
    else:
        keywords = []
    keywords.extend(
        [
            row["virus"],
            row["disease_name"],
            "associated",
            "responsible",
            "complex",
        ]
    )

    lowered = sentence.lower()
    position = None
    for keyword in keywords:
        if not keyword:
            continue
        found = lowered.find(keyword.lower())
        if found >= 0:
            position = found
            break
    if position is None:
        return sentence[:200]

    start = max(0, position - 80)
    end = min(len(sentence), start + 200)
    start = max(0, end - 200)
    fragment = sentence[start:end]
    # Prefer a word-boundary start when it does not shorten the fragment much.
    if start > 0:
        space = fragment.find(" ")
        if 0 <= space <= 30:
            fragment = fragment[space + 1 :]
    return fragment


def apply_review(rows: list[dict]) -> None:
    for row in rows:
        key = link_key(row)
        sentence = row["evidence_sentence"]
        if key in RESCUE:
            spec = RESCUE[key]
            verdict = "rescue_true"
            reason = spec["reason"]
            quote = spec["quote"]
        elif key in RECLASSIFY:
            spec = RECLASSIFY[key]
            verdict = spec["verdict"]
            reason = spec["reason"]
            quote = spec["quote"]
        else:
            verdict = "keep_weak" if row["first_verdict"] == "weak" else "keep_wrong"
            reason = row["first_reason"]
            quote = choose_quote(row, verdict)

        if verdict not in VERDICTS:
            raise RuntimeError(f"bad verdict for {key}: {verdict}")
        if not reason or len(reason) > 100:
            raise RuntimeError(f"reason missing or >100 chars for {key}: {reason!r}")
        if not quote or len(quote) > 200:
            raise RuntimeError(f"quote missing or >200 chars for {key}: {quote!r}")
        if quote not in sentence:
            raise RuntimeError(f"quote is not an exact sentence substring for {key}")
        row["verdict"] = verdict
        row["reason"] = reason
        row["quoted_phrase"] = quote


def build_payload(rows: list[dict]) -> dict:
    counts = Counter(row["verdict"] for row in rows)
    by_source = Counter(
        row["source"] for row in rows if row["verdict"] == "rescue_true"
    )
    rescued = [
        {
            "disease_id": row["disease_id"],
            "disease_name": row["disease_name"],
            "virus": row["virus"],
            "source": row["source"],
            "doi": row["doi"],
            "pmid": row["pmid"],
            "evidence_sentence": row["evidence_sentence"],
            "quoted_phrase": row["quoted_phrase"],
            "reason": row["reason"],
            "ictv_species": row["ictv_species"],
            "family": row["family"],
            "virus_scope": row["virus_scope"],
        }
        for row in rows
        if row["verdict"] == "rescue_true"
    ]
    return {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reviewed": len(rows),
        "rescued": rescued,
        "stats": {
            "rescued": counts["rescue_true"],
            "keep_weak": counts["keep_weak"],
            "keep_wrong": counts["keep_wrong"],
            "by_source_rescued": dict(sorted(by_source.items())),
        },
    }


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="")
    os.replace(temporary, path)


def write_outputs(rows: list[dict], payload: dict) -> None:
    json_text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    atomic_write_text(OUT_JSON, json_text)
    atomic_write_text(OUT_JSON_COPY, json_text)

    buffer = io.StringIO()
    fieldnames = [
        "disease_id",
        "disease_name",
        "virus",
        "source",
        "doi",
        "pmid",
        "ictv_species",
        "family",
        "virus_scope",
        "gate_reasons",
        "first_verdict",
        "first_reason",
        "first_note",
        "verdict",
        "reason",
        "quoted_phrase",
        "evidence_sentence",
    ]
    writer = csv.DictWriter(
        buffer, fieldnames=fieldnames, delimiter="\t", lineterminator="\n"
    )
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                **{field: row.get(field) or "" for field in fieldnames},
                "gate_reasons": ";".join(row["gate_reasons"]),
            }
        )
    atomic_write_text(OUT_TSV, buffer.getvalue())


def main() -> int:
    rows = load_review_rows()
    apply_review(rows)
    payload = build_payload(rows)
    write_outputs(rows, payload)
    stats = payload["stats"]
    print(f"reviewed={payload['reviewed']}")
    print(
        "rescued={rescued} keep_weak={keep_weak} keep_wrong={keep_wrong}".format(
            **stats
        )
    )
    print(f"by_source_rescued={stats['by_source_rescued']}")
    print(f"main_json={OUT_JSON}")
    print(f"copy_json={OUT_JSON_COPY}")
    print(f"review_tsv={OUT_TSV}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

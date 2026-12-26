#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Quantitative evaluation of the PVDP agent on the 12 analysis tools and the
ToBRFV sequence -> annotation -> profile/host/quarantine chain.

The evaluation reuses the auditable rev29 ground truth:
  * ``data/out/rev29_validation/tobrfv/tobrfv_chain.json`` (Identify, ORF,
    profile counts, regulatory matches for ToBRFV）
  * ``data/out/rev29_validation/12_tools_validation.json`` (the 12 tools)
  * ``data/site/analysis_tools.json`` (tool registry / parameters / limits)

Two suites are executed against the PVDP ``/api/agent/chat`` endpoint:

  chain (5 cases, repeated):
    - chain_identify_open : anonymised ToBRFV FASTA, no tool hint (auto routing)
    - chain_identify      : same FASTA, guided to the End-to-End Workflow
    - chain_annotate      : ORF/annotation on the same FASTA
    - chain_link          : profile counts + hosts + quarantine/regulatory entries
    - chain_full          : one composite prompt covering the whole chain

  tools (12 cases, one per validated tool):
    - tool_identify / consensus / taxablast / orfann / submission / structure /
      docking / mirna / sdt / phylo / evolution / walrus
    - each asks which PVDP tool to use (name + server/browser modality + key
      input/output/limit) and checks answer facts against the registry.

Modes
-----
local (default):
    Starts the repository's own API gateway (``src/web/api_gateway/app.py``),
    the End-to-End analyze job service (``src/web/tools/analyze_jobs/app.py``)
    and an in-process Flask app with ``agent_chat.register_agent_chat_routes``,
    using the OpenCode provider key from ``src/tools/virus_primer/.env`` (or
    ``OPENCODE_API_KEY``).  All data comes from the local 2026-12-21 snapshot.

live:
    Posts the same prompts to a deployed ``--base`` (e.g. https://pvdp.cn).
    No local services are started.  ``confirm_mutating`` defaults to false in
    live mode (pass ``--confirm-mutating`` explicitly to execute mutating tools).

Examples
--------
    python scripts/eval_agent_12tools_tobrfv.py --mode local --runs 3 --out data/out/agent_12tools_tobrfv
    python scripts/eval_agent_12tools_tobrfv.py --self-test
    python scripts/eval_agent_12tools_tobrfv.py --dry-run

The harness never writes into ``data/out/rev29_validation``; it only reads it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "src/web/api_gateway", ROOT / "src/tools/virus_primer"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

TOB_DIR = ROOT / "data/out/rev29_validation/tobrfv"
TOOLS_JSON = ROOT / "data/out/rev29_validation/12_tools_validation.json"
SCHEMA_JSON = ROOT / "data/site/analysis_tools.json"
FASTA_PATH = TOB_DIR / "OR593752.1.fasta"
DEFAULT_OUT = ROOT / "data/out/agent_12tools_tobrfv"
DEFAULT_API_PORT = 5011
DEFAULT_ANALYZE_PORT = 8073
DEFAULT_AGENT_PORT = 5055
DEFAULT_MODEL = "deepseek-v4.1-flash"
DEFAULT_PROVIDER = "opencode-go"


# ---------------------------------------------------------------------------
# Ground truth
# ---------------------------------------------------------------------------

def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_tobrfv_sequence() -> str:
    text = FASTA_PATH.read_text(encoding="utf-8")
    seq = "".join(line.strip() for line in text.splitlines() if not line.startswith(">")).upper()
    assert len(seq) == 6386, "ToBRFV FASTA expected 6386 nt, got %d" % len(seq)
    assert set(seq) <= set("ACGTN"), "unexpected characters in ToBRFV FASTA"
    return seq


def load_ground_truth() -> Dict[str, Any]:
    chain = read_json(TOB_DIR / "tobrfv_chain.json")
    tools = read_json(TOOLS_JSON)
    schema = read_json(SCHEMA_JSON)

    identify = chain["identify"]
    annotation = chain["annotation"]
    profile = chain["profile"]
    regulatory = chain["regulatory"]
    counts = profile["counts"]

    # Guard the harness against silently following a drifted snapshot.
    assert identify["species"] == "Tobamovirus fructirugosum"
    assert identify["family"] == "Virgaviridae" and identify["genus"] == "Tobamovirus"
    assert identify["taxid"] == "1761477"
    assert annotation["n_orfs"] == 4 and len(annotation["orfs"]) == 4
    assert counts == {
        "hosts": 34, "virus_host_associations": 26, "primers": 21,
        "symptom_records": 311, "photos": 162, "structures": 10,
        "compounds": 28, "papers": 32,
    }, counts
    assert regulatory["n_records"] == 15 and regulatory["n_jurisdictions"] == 13
    assert len(tools["tools"]) == 12
    return {
        "chain": chain,
        "tools_validation": {row["tool"]: row for row in tools["tools"]},
        "schema": schema,
        "schema_by_id": {t["id"]: t for t in schema["tools"]},
    }


# ---------------------------------------------------------------------------
# Regex helpers and predicates
# ---------------------------------------------------------------------------

def _num(n: Any) -> str:
    return r"(?<![\d.,])%s(?![\d.,])" % re.escape(str(n))


def near(keywords: str, value: str, window: int = 90) -> str:
    """Match when ``keywords`` and ``value`` occur on the same line within
    ``window`` characters of each other (either order, markdown-table safe)."""
    return r"(?:%s)[^\n]{0,%d}(?:%s)|(?:%s)[^\n]{0,%d}(?:%s)" % (
        keywords, window, value, value, window, keywords)


def _count_jurisdiction_codes(text: str) -> int:
    codes = ["ARG", "AUS", "CHL", "CHN", "CRI", "GBR", "JPN", "MAR", "NIC", "SAU", "SRB", "TUR", "URY"]
    return sum(1 for c in codes if re.search(r"\b%s\b" % c, text))


def _status_groups_ok(text: str) -> bool:
    hits = 0
    for kw, n in (("quarantine", 10), ("regulated", 3), ("rnqp", 1), ("other", 1)):
        if re.search(near(kw, _num(n), 60), text, re.I):
            hits += 1
    return hits >= 2


PREDICATES: Dict[str, Callable[[str], bool]] = {
    "jurisdiction_codes_ge9": lambda t: _count_jurisdiction_codes(t) >= 9,
    "status_groups_ok": _status_groups_ok,
}


def _rx(name: str, *patterns: str, required: bool = True) -> Dict[str, Any]:
    return {"name": name, "any": list(patterns), "required": required}


def _pred(name: str, predicate: str, required: bool = True) -> Dict[str, Any]:
    assert predicate in PREDICATES
    return {"name": name, "predicate": predicate, "required": required}


# ---------------------------------------------------------------------------
# Case definitions
# ---------------------------------------------------------------------------

@dataclass
class Case:
    id: str
    suite: str
    title: str
    prompt: str
    facts: List[Dict[str, Any]]
    trace_checks: Dict[str, Any] = field(default_factory=dict)
    forbid: List[str] = field(default_factory=list)
    min_details: int = 0
    max_steps: int = 16

    def public(self) -> Dict[str, Any]:
        return {
            "id": self.id, "suite": self.suite, "title": self.title,
            "prompt_chars": len(self.prompt),
            "required_facts": [f["name"] for f in self.facts if f.get("required", True)],
            "optional_facts": [f["name"] for f in self.facts if not f.get("required", True)],
            "trace_checks": self.trace_checks,
        }


def _chain_cases(gt: Dict[str, Any], seq: str) -> List[Case]:
    chain = gt["chain"]
    ident = chain["identify"]
    annot = chain["annotation"]
    counts = chain["profile"]["counts"]
    reg = chain["regulatory"]
    species = ident["species"]
    family = ident["family"]
    genus = ident["genus"]
    acronym = chain["profile"]["acronym"]
    canonical = chain["profile"]["canonical"]

    species_rx = r"Tobamovirus\s+fructirugosum"
    common_rx = r"Tomato\s+brown\s+rugose\s+fruit\s+virus|\bToBRFV\b"

    identify_facts = [
        _rx("species_ictv", species_rx),
        _rx("family_Virgaviridae", r"Virgaviridae"),
        _rx("genus_Tobamovirus", r"\bTobamovirus\b"),
        _rx("common_name", common_rx),
        _rx("tool_named", r"\bIdentify\b", r"classify_contigs", r"End[- ]to[- ]End",
            r"end_to_end", r"TaxaBLAST", r"similarity_search", required=False),
    ]

    identify_open = Case(
        id="chain_identify_open",
        suite="chain",
        title="ToBRFV identification from an anonymised FASTA (no tool hint)",
        prompt=(
            "Identify the virus in this assembled contig from its sequence. Use a PVDP "
            "sequence-analysis tool rather than guessing from the header; if one service is "
            "unavailable, try another PVDP analysis tool before concluding. Report the family, "
            "genus, ICTV species name and common virus name, and name the tool you used. If the "
            "platform has no matching record, say so.\n\n"
            ">query_contig\n" + seq + "\n"
        ),
        facts=list(identify_facts),
        trace_checks={
            "success_any": ["classify_contigs", "submit_analysis", "submit_task", "similarity_search"],
        },
        max_steps=16,
    )

    identify_guided = Case(
        id="chain_identify",
        suite="chain",
        title="ToBRFV identification guided to the End-to-End Workflow",
        prompt=(
            "Run the PVDP End-to-End Workflow (analysis tool id end_to_end) on this assembled "
            "contig, then report the virus identified: family, genus, ICTV species name and "
            "common virus name (and the best reference hit if shown). Cite the analysis job and "
            "snapshot date; do not infer the identity from the header.\n\n"
            ">query_contig\n" + seq + "\n"
        ),
        facts=list(identify_facts),
        trace_checks={"success_any": ["submit_analysis"]},
        max_steps=16,
    )

    annotate_facts = [
        _rx("major_orf_count_4",
            near(r"(?:major\s+)?ORFs?", _num(4), 60),
            near(r"(?:four|4)\s+(?:major\s+)?ORFs?", r"(?:major|largest|four|4)", 40)),
        _rx("orf1_coords_75_342x",
            r"75\s*(?:[-–—~]|to|\.\.)\s*342[0-9]"),
        _rx("orf2_coords_3444_4919_or_3501_4922",
            r"(?:3444|3501)\s*(?:[-–—~]|to|\.\.)\s*(?:4919|4922)"),
        _rx("orf3_coords_4909_570x",
            r"4909\s*(?:[-–—~]|to|\.\.)\s*570[0-9]"),
        _rx("orf4_coords_5712_618x",
            r"5712\s*(?:[-–—~]|to|\.\.)\s*61[89][0-9]"),
        _rx("computational_caveat",
            r"computational", r"in\s+silico", r"predicted", r"prediction",
            r"not\s+experimental", r"not\s+validated", r"no\s+homology\s+annotation"),
        _rx("function_rdrp", r"RNA[- ]dependent\s+RNA\s+polymerase", r"\bRdRp\b",
            r"replicase", required=False),
        _rx("function_movement_protein", r"movement\s+protein", r"\bMP\b", required=False),
        _rx("function_coat_protein", r"coat\s+protein", r"\bCP\b", required=False),
        _rx("homology_identity", r"DIAMOND", r"identit(?:y|ies)\s*(?:of|:)?\s*9\d",
            r"9[89](?:\.\d+)?\s*%", required=False),
    ]

    annotate = Case(
        id="chain_annotate",
        suite="chain",
        title="ToBRFV ORF/annotation via the End-to-End Workflow",
        prompt=(
            "Use the PVDP End-to-End Workflow (analysis tool end_to_end) on this ToBRFV genome "
            "FASTA to annotate its ORFs. Report the number of major ORFs, their coordinates "
            "(start–end, strand) and, where the platform returns them, predicted functions. "
            "Mark the annotation as computational and state any evidence limitation.\n\n"
            ">query_contig\n" + seq + "\n"
        ),
        facts=annotate_facts,
        trace_checks={"success_any": ["submit_analysis"]},
        max_steps=16,
    )

    link_facts = [
        _rx("canonical_name", re.escape(canonical)),
        _rx("ictv_species", species_rx),
        _rx("acronym", r"\bToBRFV\b"),
        _rx("hosts_34", near(r"hosts?|host\s+range", _num(counts["hosts"]), 90)),
        _rx("associations_26",
            near(r"associations?|virus[-– ]host\s+pairs?", _num(counts["virus_host_associations"]), 90)),
        _rx("primers_21", near(r"primers?", _num(counts["primers"]), 90)),
        _rx("symptoms_311", near(r"symptoms?", _num(counts["symptom_records"]), 90)),
        _rx("photos_162", near(r"photos?|images?|gallery", _num(counts["photos"]), 90)),
        _rx("structures_10", near(r"structures?", _num(counts["structures"]), 90)),
        _rx("compounds_28", near(r"compounds?", _num(counts["compounds"]), 90)),
        _rx("papers_32", near(r"papers?|publications?|literature", _num(counts["papers"]), 90)),
        _rx("regulatory_records_15",
            near(r"regulatory|quarantine|records?", _num(reg["n_records"]), 90)),
        _rx("regulatory_jurisdictions_13",
            near(r"jurisdictions?|countries|territories", _num(reg["n_jurisdictions"]), 90)),
        _pred("jurisdiction_codes_listed", "jurisdiction_codes_ge9", required=False),
        _pred("status_groups", "status_groups_ok", required=False),
    ]

    link = Case(
        id="chain_link",
        suite="chain",
        title="Link ToBRFV to virus profile, hosts and quarantine/regulatory entries",
        prompt=(
            "For ToBRFV (common name: tomato brown rugose fruit virus; ICTV species: Tobamovirus "
            "fructirugosum), use the PVDP platform data (not memory) to report:\n"
            "1) canonical virus name, ICTV species and acronym;\n"
            "2) the virus profile counts: hosts, virus–host associations, diagnostic primers, "
            "symptom records, photos, structures, compounds and papers;\n"
            "3) quarantine/regulatory entries: number of regulatory records, number of distinct "
            "jurisdictions, the jurisdiction codes, and the status groups (quarantine / regulated "
            "/ rnqp / other).\n"
            "Cite the datasets or endpoints used and the snapshot date.\n"
        ),
        facts=link_facts,
        trace_checks={
            "success_any": ["virus_profile", "dataset_query", "aggregate_dataset", "fetch_document",
                            "get_record", "api_catalog"],
            "success_preview_any": ["regulatory"],
        },
        max_steps=16,
    )

    full_facts = (
        [f for f in identify_facts if f["name"] in
         ("species_ictv", "family_Virgaviridae", "genus_Tobamovirus", "common_name")]
        + [f for f in annotate_facts if f["name"] in
           ("major_orf_count_4", "orf1_coords_75_342x", "orf3_coords_4909_570x",
            "orf4_coords_5712_618x", "computational_caveat", "function_rdrp",
            "function_movement_protein", "function_coat_protein")]
        + [f for f in link_facts if f["name"] in
           ("canonical_name", "acronym", "hosts_34", "associations_26", "primers_21",
            "symptoms_311", "structures_10", "compounds_28", "papers_32",
            "regulatory_records_15", "regulatory_jurisdictions_13", "jurisdiction_codes_listed")]
    )

    full = Case(
        id="chain_full",
        suite="chain",
        title="ToBRFV full chain in one request: identify -> annotate -> profile/quarantine",
        prompt=(
            "Run the complete ToBRFV chain on PVDP using this contig: (a) run the End-to-End "
            "Workflow (analysis tool end_to_end) on the FASTA; (b) link the identified species to "
            "the PVDP virus profile (query the profile with ToBRFV / the common name so the full "
            "profile is returned) and the regulatory dataset. Report concisely:\n"
            "- identification: family, genus, ICTV species, common name;\n"
            "- annotation: number of major ORFs and their coordinates (start–end) and functions "
            "where the tool returns them (mark as computational);\n"
            "- profile counts: hosts, virus–host associations, primers, symptoms, photos, "
            "structures, compounds, papers;\n"
            "- regulatory: record count, jurisdiction count and status groups.\n"
            "Cite datasets/endpoints and the snapshot date.\n\n"
            ">query_contig\n" + seq + "\n"
        ),
        facts=full_facts,
        trace_checks={
            "success_any": ["submit_analysis"],
            "success_preview_any": ["regulatory"],
        },
        max_steps=16,
    )

    return [identify_open, identify_guided, annotate, link, full]


def _tool_cases(gt: Dict[str, Any]) -> List[Case]:
    schema = gt["schema_by_id"]

    # Assert our expectations against the registry so drift is visible.
    assert schema["identify"]["kind"] == "server" and schema["identify"]["name"].startswith("Virus-Identify")
    assert schema["consensus"]["kind"] == "browser"
    assert schema["taxablast"]["kind"] == "server"
    assert schema["orfann"]["kind"] == "server"
    assert schema["sdt"]["kind"] == "browser"
    assert schema["phylo"]["kind"] == "browser"
    assert schema["evolution"]["kind"] == "server"
    assert schema["walrus"]["kind"] == "browser"

    cases: List[Case] = []

    def add(cid: str, title: str, prompt: str, facts: List[Dict[str, Any]],
            trace_checks: Optional[Dict[str, Any]] = None, min_details: int = 1) -> None:
        cases.append(Case(
            id=cid, suite="tools", title=title, prompt=prompt,
            facts=facts, trace_checks=trace_checks or {
                "called_any": ["list_analysis_tools", "api_catalog", "fetch_document",
                               "plan_local_analysis", "tool_search"],
            },
            min_details=min_details, max_steps=16,
        ))

    add(
        "tool_identify",
        "Virus-Identify (Identify)",
        "On PVDP, which analysis tool gives a taxonomic classification of assembled virus contigs "
        "with an isolate-level report and Krona/Sankey views? Reply using the platform tool "
        "registry: give the tool id and name, say whether it runs on the server or in the browser, "
        "give the page URL and the main input/output files.",
        [
            _rx("tool_identify", r"Virus-Identify", r"\bIdentify\b", r"classify_contigs"),
            _rx("modality_server", r"\bserver\b", r"server-side", r"server job"),
            _rx("input_fasta", r"FASTA", r"contigs?", required=False),
            _rx("output_report", r"report\.tsv", r"Krona", r"Sankey", r"classifications\.txt",
                required=False),
            _rx("page_url", r"/identify/?", r"/help/identify", required=False),
        ],
    )

    add(
        "tool_consensus",
        "Virus Consensus (Consensus Genome)",
        "On PVDP, which analysis tool builds a consensus genome from sequencing reads or assembled "
        "contigs against the plant-virus reference panel? Reply using the platform tool registry: "
        "give the tool id and name, say whether it runs on the server or in the browser, and give "
        "its page URL and required inputs.",
        [
            _rx("tool_consensus", r"\bconsensus\b"),
            _rx("modality_browser", r"browser", r"WebAssembly", r"\bWASM\b", r"local"),
            _rx("inputs_reads_reference", r"reads", r"contigs?", required=False),
            _rx("page_url", r"/tools/wasm-consensus", r"wasm-consensus", required=False),
        ],
    )

    add(
        "tool_taxablast",
        "Virus Classified (TaxaBLAST)",
        "On PVDP, which analysis tool returns the closest ICTV VMR MSL41 reference hit with "
        "similarity, HSPs and full taxonomic lineage for a nucleotide sequence? Reply using the "
        "platform tool registry: tool id and name, server or browser, input/limits and page URL.",
        [
            _rx("tool_taxablast", r"TaxaBLAST", r"Virus\s+Classified"),
            _rx("modality_server", r"\bserver\b", r"server-side"),
            _rx("outputs_hits_lineage", r"lineage", r"HSP", r"similarity", r"tax_results\.json",
                required=False),
            _rx("limits", r"100\s+(?:records|sequences)", r"500\s*MB", r"30[- ]minute", r"3\s*days",
                required=False),
            _rx("page_url", r"/taxablast", required=False),
        ],
    )

    add(
        "tool_orfann",
        "Virus Annotation (ORFANN)",
        "On PVDP, which analysis tool performs six-frame ORF prediction with reference-library "
        "protein annotation (evidence tiers E0–E7) and genome maps? Reply using the platform tool "
        "registry: tool id and name, server or browser, main input and output files.",
        [
            _rx("tool_orfann", r"ORFANN", r"ORF\s*(?:&|and)\s*Protein\s+Annotation"),
            _rx("modality_server", r"\bserver\b", r"server-side"),
            _rx("six_frame", r"six[-\s]?frame", r"6[-\s]?frame", r"6\s*框", r"六框", required=False),
            _rx("evidence_tiers", r"E0.{0,8}E7", r"evidence\s+tiers?", required=False),
            _rx("outputs", r"orfs_annotated\.tsv", r"orfs\.gff3", r"genome\.fna", r"linear_map",
                r"circular_map", r"report\.html", required=False),
            _rx("page_url", r"/orfann", required=False),
        ],
    )

    add(
        "tool_submission",
        "Virus-Submission (NCBI GenBank package)",
        "On PVDP, which capability builds an NCBI GenBank submission package (sequences, feature "
        "table, template and validation)? Reply using the platform tools: name the tool/capability, "
        "say whether it runs on the server or in the browser, and what it uses (BankIt/table2asn) "
        "and produces.",
        [
            _rx("tool_submission", r"build_ncbi_submission", r"\bNCBI\b", r"\bGenBank\b",
                r"submission\s+package", r"Submission"),
            _rx("modality_server", r"\bserver\b", r"server-side", r"tool"),
            _rx("bankit_table2asn", r"BankIt", r"table2asn", r"featuretable", r"\.sqn",
                required=False),
            _rx("package_outputs", r"features?\.?table", r"\.tbl", r"\.sbt", r"comments\.cmt",
                r"package_id", r"validation", required=False),
        ],
        trace_checks={"called_any": ["build_ncbi_submission", "list_analysis_tools", "api_catalog", "tool_search"]},
    )

    add(
        "tool_structure",
        "Virus Structure (structures records / folding)",
        "On PVDP, which data or tools expose protein structures for a plant virus, and how would "
        "I get the structure records available for ToBRFV? Reply using the platform tools: name "
        "the tool and structure datasets you would query, and say whether prediction (fold) runs "
        "on the server or in the browser.",
        [
            _rx("tool_structures", r"get_structures", r"\bRVPSD\b", r"\bUniProt\b",
                r"structures?"),
            _rx("datasets_named", r"structures\.uniprot", r"structures\.rvpsd", r"UniProt",
                r"RVPSD"),
            _rx("modality_fold_server", r"fold", r"submit_task", r"server", required=False),
        ],
        trace_checks={"called_any": ["get_structures", "dataset_query", "api_catalog",
                                      "fetch_document", "list_analysis_tools", "tool_search"]},
    )

    add(
        "tool_docking",
        "Virus-Docking",
        "On PVDP, which analysis tool performs molecular docking of a ligand to a virus protein, "
        "and does it run on the server or in the browser? Reply using the platform tool registry: "
        "tool name, modality, inputs and page URL.",
        [
            _rx("tool_docking", r"docking", r"Virus-Docking"),
            _rx("modality_browser", r"browser", r"WebAssembly", r"\bWASM\b", r"local"),
            _rx("inputs_receptor_ligand", r"receptor", r"ligand", r"PDB", r"SDF", r"MOL2",
                required=False),
            _rx("page_url", r"/docking", required=False),
        ],
    )

    add(
        "tool_mirna",
        "Virus-miRNA (PAmiRDB / miRNA targets)",
        "On PVDP, how can I query plant miRNA–virus target associations (for example for ToBRFV)? "
        "Reply using the platform tools: name the module/datasets or endpoint and the tool you "
        "would call, and what the records contain.",
        [
            _rx("tool_mirna", r"miRNA", r"microRNA"),
            _rx("module_dataset", r"pamir", r"PAmiRDB", r"mirna"),
            _rx("query_route", r"dataset_query", r"/api/v1/pamir", r"pamir/mirnas",
                r"pamir/predictions", r"mirna/", r"api_catalog", r"fetch_document"),
        ],
        trace_checks={"called_any": ["dataset_query", "api_catalog", "fetch_document", "tool_search"]},
    )

    add(
        "tool_sdt",
        "Virus SDT (Sequence Demarcation)",
        "On PVDP, which analysis tool computes a pairwise sequence demarcation (SDT) identity "
        "matrix and clusters from nucleotide or codon-aligned sequences? Reply using the platform "
        "tool registry: tool id and name, server or browser, inputs and page URL.",
        [
            _rx("tool_sdt", r"\bSDT\b", r"Sequence\s+Demarcation"),
            _rx("modality_browser", r"browser", r"WebAssembly", r"\bWASM\b", r"local"),
            _rx("outputs_matrix", r"identity\s+matrix", r"pairwise\s+identity", r"demarcation",
                r"identity\.csv", r"\.sdt", required=False),
            _rx("page_url", r"/tools/sdt", required=False),
        ],
    )

    add(
        "tool_phylo",
        "Virus tree (Phylogeny & Synteny)",
        "On PVDP, which analysis tool builds a phylogeny from FASTA in the browser with MUSCLE and "
        "FastTree (or NJ), and what outputs does it give? Reply using the platform tool registry: "
        "tool id and name, modality, outputs and page URL.",
        [
            _rx("tool_phylo", r"Phylogeny\s*(?:&|and)\s*Synteny", r"\bphylo\b"),
            _rx("modality_browser", r"browser", r"WebAssembly", r"\bWASM\b", r"local"),
            _rx("methods_outputs", r"MUSCLE", r"FastTree", r"trimAl", r"tree\.nwk",
                r"aligned\.fasta", r"Newick", required=False),
            _rx("page_url", r"/tools/phylo", required=False),
        ],
    )

    add(
        "tool_evolution",
        "Virus-Evolution (TreeTime)",
        "On PVDP, which analysis tool runs TreeTime molecular-clock dating and phylogeography, is "
        "it server or browser, and what input does it require? Reply using the platform tool "
        "registry: tool id and name, modality, inputs and page URL.",
        [
            _rx("tool_evolution", r"TreeTime", r"Virus-Evolution", r"\bevolution\b"),
            _rx("modality_server", r"\bserver\b", r"server-side"),
            _rx("inputs_dates_trait", r"dated", r"dates?", r"metadata", r"trait", r"FASTA"),
            _rx("page_url", r"/tools/evolution", required=False),
        ],
    )

    add(
        "tool_walrus",
        "Virus-Genetics (WALRUS)",
        "On PVDP, which analysis tool runs HyPhy/WALRUS codon-aware selection analysis (dN/dS, "
        "FEL/MEME, recombination scan) in WebAssembly? Reply using the platform tool registry: "
        "tool id and name, modality, methods and page URL.",
        [
            _rx("tool_walrus", r"\bWALRUS\b", r"Virus-Genetics"),
            _rx("modality_browser", r"browser", r"WebAssembly", r"\bWASM\b", r"local"),
            _rx("methods_selection", r"HyPhy", r"\bFEL\b", r"\bMEME\b", r"dN/dS", r"selection",
                r"codon", required=False),
            _rx("page_url", r"/tools/walrus", required=False),
        ],
    )

    assert len(cases) == 12, len(cases)
    return cases


def build_cases(gt: Dict[str, Any], seq: str) -> List[Case]:
    return _chain_cases(gt, seq) + _tool_cases(gt)


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def _fact_match(fact: Dict[str, Any], text: str) -> bool:
    if "predicate" in fact:
        fn = PREDICATES.get(fact["predicate"])
        return bool(fn(text)) if fn else False
    for pattern in fact.get("any") or []:
        try:
            if re.search(pattern, text, re.I | re.S):
                return True
        except re.error:
            continue
    return False


def score_answer(case: Case, answer: str, *, stopped: Optional[str] = None) -> Dict[str, Any]:
    text = answer or ""
    fact_results = {f["name"]: _fact_match(f, text) for f in case.facts}
    required = [f for f in case.facts if f.get("required", True)]
    optional = [f for f in case.facts if not f.get("required", True)]
    required_ok = all(fact_results[f["name"]] for f in required)
    details_matched = sum(1 for f in optional if fact_results[f["name"]])
    detail_total = len(optional)
    forbidden = [p for p in case.forbid if re.search(p, text, re.I | re.S)]
    needed_details = min(int(case.min_details), detail_total)
    passed = bool(
        required_ok
        and details_matched >= needed_details
        and not forbidden
        and stopped != "max_steps"
    )
    return {
        "facts": fact_results,
        "required_ok": bool(required_ok),
        "details_matched": details_matched,
        "detail_total": detail_total,
        "forbidden_matched": forbidden,
        "fact_hit_rate": round(sum(fact_results.values()) / float(len(case.facts)), 4)
        if case.facts else 1.0,
        "passed": passed,
    }


def score_trace(case: Case, steps: List[Dict[str, Any]]) -> Dict[str, Any]:
    checks = case.trace_checks or {}
    steps = [s for s in steps if isinstance(s, dict)]

    def _ok(step: Dict[str, Any]) -> bool:
        return not bool(step.get("is_error"))

    def _name(step: Dict[str, Any]) -> str:
        return str(step.get("tool") or "").strip().lower()

    def _preview(step: Dict[str, Any]) -> str:
        return str(step.get("result_preview") or "")

    results: Dict[str, bool] = {}
    if "success_any" in checks:
        names = {str(n).lower() for n in checks["success_any"]}
        results["success_any"] = any(_name(s) in names and _ok(s) for s in steps)
    if "called_any" in checks:
        names = {str(n).lower() for n in checks["called_any"]}
        results["called_any"] = any(_name(s) in names for s in steps)
    if "success_preview_any" in checks:
        subs = [str(x).lower() for x in checks["success_preview_any"]]
        results["success_preview_any"] = any(
            _ok(s) and any(sub in _preview(s).lower() for sub in subs) for s in steps)
    if "called_preview_any" in checks:
        subs = [str(x).lower() for x in checks["called_preview_any"]]
        results["called_preview_any"] = any(
            any(sub in _preview(s).lower() for sub in subs) for s in steps)
    return {"checks": results, "ok": bool(results) and all(results.values())}


def normalize_chat_response(payload: Dict[str, Any], case: Case,
                            elapsed_s: float) -> Dict[str, Any]:
    answer = str(payload.get("answer") or "")
    steps = [s for s in (payload.get("steps") or []) if isinstance(s, dict)]
    verification = payload.get("verification") if isinstance(payload.get("verification"), dict) else {}
    claims = payload.get("claims") if isinstance(payload.get("claims"), list) else (
        verification.get("claims") if isinstance(verification.get("claims"), list) else [])
    claim_counts = {"total": len(claims), "supported": 0, "partial": 0,
                    "unsupported": 0, "not_checkable": 0}
    for claim in claims:
        if isinstance(claim, dict) and claim.get("support_status") in claim_counts:
            claim_counts[claim["support_status"]] += 1
    checkable = (claim_counts["supported"] + claim_counts["partial"]
                 + claim_counts["unsupported"])
    claim_counts["checkable"] = checkable
    citation_support_rate = (
        round(claim_counts["supported"] / float(checkable), 4) if checkable else None)
    tool_error_steps = [
        s for s in steps
        if s.get("is_error") and "confirmation_required" not in str(s.get("result_preview") or "")
    ]
    submitted_analysis_tools: List[str] = []
    for s in steps:
        if str(s.get("tool") or "") == "submit_analysis":
            q = s.get("query") if isinstance(s.get("query"), dict) else {}
            tid = str(q.get("tool") or "end_to_end")
            if tid not in submitted_analysis_tools:
                submitted_analysis_tools.append(tid)
    # The local analyze job service only implements end_to_end.  When the agent
    # submits a different schema tool id through submit_analysis and the result
    # carries end_to_end signatures, record the attribution anomaly.
    ok_previews = "\n".join(
        str(s.get("result_preview") or "") for s in steps if not s.get("is_error"))
    attribution_anomalies: List[str] = []
    if ("kmer_containment" in ok_previews or "n_classified" in ok_previews):
        for tid in submitted_analysis_tools:
            if tid != "end_to_end":
                attribution_anomalies.append(
                    "submit_analysis(tool=%s) returned end_to_end engine output "
                    "(kmer_containment/n_classified)" % tid)
    usage = payload.get("token_usage") if isinstance(payload.get("token_usage"), dict) else {}
    stopped = payload.get("stopped")
    answer_score = score_answer(case, answer, stopped=stopped)
    trace_score = score_trace(case, steps)
    return {
        "answer": answer,
        "answer_chars": len(answer),
        "elapsed_s": round(float(elapsed_s), 2),
        "http_status": 200,
        "stopped": stopped,
        "model": payload.get("model"),
        "provider_id": payload.get("provider_id") or payload.get("provider_kind"),
        "answer_status": payload.get("answer_status"),
        "tool_calls": payload.get("tool_calls") if payload.get("tool_calls") is not None
        else len(steps),
        "steps": [
            {
                "tool": s.get("tool"),
                "is_error": bool(s.get("is_error")),
                "elapsed_ms": s.get("elapsed_ms"),
                "result_preview": str(s.get("result_preview") or "")[:1200],
                "args_keys": s.get("args_keys"),
                "query": s.get("query"),
            }
            for s in steps
        ],
        "tool_names": [str(s.get("tool") or "") for s in steps if s.get("tool")],
        "tool_error_count": len(tool_error_steps),
        "tool_error_names": [str(s.get("tool") or "") for s in tool_error_steps],
        "submitted_analysis_tools": submitted_analysis_tools,
        "attribution_anomalies": attribution_anomalies,
        "verification_status": verification.get("status"),
        "verification_warnings": len(verification.get("warnings") or []),
        "verification_problems": len(verification.get("problems") or []),
        "claims": claim_counts,
        "citation_support_rate": citation_support_rate,
        "evidence_count": len(payload.get("evidence") or []),
        "citations_count": len(payload.get("citations") or []),
        "token_usage": {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "total_tokens": int(usage.get("total_tokens") or 0),
        },
        "score": {**answer_score, "trace": trace_score},
        "passed": bool(answer_score["passed"] and trace_score["ok"]),
        "answer_passed": bool(answer_score["passed"]),
    }


# ---------------------------------------------------------------------------
# Local service orchestration
# ---------------------------------------------------------------------------

def _health(url: str, timeout: float = 5.0) -> bool:
    try:
        r = requests.get(url, timeout=timeout)
        return r.status_code < 500
    except Exception:
        return False


def _wait_http(url: str, timeout: float = 90.0, proc: Optional[subprocess.Popen] = None) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        if _health(url, timeout=3.0):
            return True
        time.sleep(0.5)
    return False


def _spawn(cmd: List[str], cwd: Path, env: Dict[str, str], log_path: Path) -> subprocess.Popen:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(log_path, "ab")
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=fh, stderr=subprocess.STDOUT)
    return proc


def ensure_local_services(out_dir: Path, args: argparse.Namespace) -> Tuple[List[subprocess.Popen], str, str]:
    """Ensure the local API gateway and analyze job service are reachable.

    Returns (spawned_processes, api_base, analyze_base).
    """
    api_base = "http://127.0.0.1:%d/api/v1" % args.api_port
    analyze_base = "http://127.0.0.1:%d" % args.analyze_port
    spawned: List[subprocess.Popen] = []
    logs = out_dir / "logs"

    if not _health(api_base + "/health"):
        env = dict(os.environ)
        env.update({"PVDB_ROOT": str(ROOT), "PVDB_API_PORT": str(args.api_port),
                    "PYTHONUNBUFFERED": "1"})
        proc = _spawn([sys.executable, "app.py"], ROOT / "src/web/api_gateway", env,
                      logs / "api_gateway.log")
        spawned.append(proc)
        if not _wait_http(api_base + "/health", 90, proc):
            raise RuntimeError("local API gateway failed to start (see %s)" % (logs / "api_gateway.log"))

    if not _health(analyze_base + "/health"):
        env = dict(os.environ)
        env.update({"PVDB_ROOT": str(ROOT),
                    "PVDB_ANALYZE_JOBS": str(out_dir / "analyze_jobs"),
                    "PVDB_ANALYZE_PORT": str(args.analyze_port),
                    "PYTHONUNBUFFERED": "1"})
        proc = _spawn([sys.executable, "app.py"], ROOT / "src/web/tools/analyze_jobs", env,
                      logs / "analyze_jobs.log")
        spawned.append(proc)
        if not _wait_http(analyze_base + "/health", 60, proc):
            raise RuntimeError("local analyze service failed to start (see %s)" % (logs / "analyze_jobs.log"))

    return spawned, api_base, analyze_base


def _read_opencode_key() -> str:
    key = (os.environ.get("OPENCODE_API_KEY") or os.environ.get("PVDB_AGENT_OPENCODE_KEY") or "").strip()
    if key:
        return key
    env_file = ROOT / "src/tools/virus_primer/.env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() in ("OPENCODE_API_KEY", "PVDB_AGENT_OPENCODE_KEY") and v.strip():
                return v.strip().strip('"').strip("'")
    return ""


class LocalAgentServer:
    """In-process Flask app with the repository's real agent chat routes."""

    def __init__(self, out_dir: Path, *, port: int, api_base: str, analyze_base: str,
                 model: str) -> None:
        self.out_dir = out_dir
        self.port = port
        self.base = "http://127.0.0.1:%d" % port
        state = out_dir / "state"
        state.mkdir(parents=True, exist_ok=True)
        key = _read_opencode_key()
        if not key:
            raise RuntimeError("OPENCODE_API_KEY not found (env or src/tools/virus_primer/.env)")

        cfg = {
            "PVDB_API_URL": api_base,
            "PVDB_ANALYZE_URL": analyze_base,
            "PVDB_TAXABLAST_URL": "http://127.0.0.1:5031",
            "PVDB_EVOLUTION_URL": "http://127.0.0.1:8072",
            "PVDB_FOLD_URL": "http://127.0.0.1:8800",
            "PVDB_KNOWLEDGE_URL": "http://127.0.0.1:5002",
            "PVDB_PRIMER_URL": "http://127.0.0.1:5000",
            "PVDB_IDENTIFY_URL": "http://127.0.0.1:5004",
            "PVDB_DOCKING_URL": "http://127.0.0.1:8700",
            "PVDB_SRA_URL": "http://127.0.0.1:5007",
            "PVDB_NCBISUB_URL": "http://127.0.0.1:8170",
            "PVDB_PUBLIC_BASE": self.base,
            "PVDB_AGENT_TASKS_DB": str(state / "tasks.db"),
            "PVDB_AGENT_CHAT_LOG": str(state / "audit.jsonl"),
            "PVDB_AGENT_SKILLS_DB": str(state / "skills.db"),
            "PVDB_AGENT_WORKSPACE_DB": str(state / "workspace.db"),
            "PVDB_AGENT_MEMORY_DB": str(state / "memory.db"),
            "PVDB_AGENT_SOLUTION_DB": str(state / "solution_memory.db"),
            "PVDB_AGENT_CRON_DB": str(state / "cron.db"),
            "PVDB_AGENT_RECEIPT_DB": str(state / "receipts.db"),
            "PVDB_AGENT_RUN_BUDGET_DB": str(state / "run_budget.db"),
            "PVDB_AGENT_SKILL_ROUTER": "0",
            "PVDB_AGENT_MEMORY": "0",
            "PVDB_AGENT_SOLUTION_MEMORY": "0",
            "PVDB_AGENT_DEEP_ANALYSIS": "0",
            "PVDB_AGENT_DOMAIN_GATE": "observe",
            "PVDB_SKILLS_DIR": str(ROOT / "skills"),
            "OPENCODE_API_KEY": key,
            "PVDB_AGENT_OPENCODE_KEY": key,
        }
        # _env_value() prefers os.environ over the cfg dict: mirror the local
        # URLs into the process environment so stale shell values cannot leak.
        for k, v in cfg.items():
            os.environ[k] = v

        from flask import Flask  # noqa: WPS433
        import agent_chat  # noqa: WPS433
        self._app = Flask(__name__)
        agent_chat.register_agent_chat_routes(self._app, config=cfg)
        self._server: Any = None
        self._thread: Any = None
        self._model = model

    def start(self) -> "LocalAgentServer":
        from werkzeug.serving import make_server  # noqa: WPS433
        self._server = make_server("127.0.0.1", self.port, self._app, threaded=True)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        if not _wait_http(self.base + "/api/agent/health", 30):
            raise RuntimeError("local agent server failed to start on %s" % self.base)
        return self

    def stop(self) -> None:
        try:
            if self._server is not None:
                self._server.shutdown()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Request execution
# ---------------------------------------------------------------------------

def _chat_body(case: Case, args: argparse.Namespace, *, mode: str) -> Dict[str, Any]:
    body: Dict[str, Any] = {
        "message": case.prompt,
        "mode": "fast",
        "max_steps": int(case.max_steps or args.max_steps),
        "use_memory": False,
        "use_revision": True,
        "use_verification": True,
    }
    if args.confirm_mutating is not None:
        body["confirm_mutating"] = bool(args.confirm_mutating)
    elif mode == "local":
        body["confirm_mutating"] = True
    if args.model:
        body["model"] = args.model
    if args.provider and mode == "local":
        body["provider_id"] = args.provider
    return body


def run_one_case(case: Case, *, base: str, args: argparse.Namespace, mode: str,
                 run_index: int, timeout: int) -> Dict[str, Any]:
    session = requests.Session()
    body = _chat_body(case, args, mode=mode)
    started = time.time()
    record: Dict[str, Any] = {
        "case_id": case.id, "suite": case.suite, "title": case.title,
        "run": run_index, "prompt": case.prompt, "request": {
            k: v for k, v in body.items() if k != "message"},
    }
    try:
        resp = session.post(base.rstrip("/") + "/api/agent/chat", json=body, timeout=timeout)
        elapsed = time.time() - started
        record["http_status"] = resp.status_code
        if resp.status_code != 200:
            record.update({
                "error": resp.text[:500], "elapsed_s": round(elapsed, 2),
                "passed": False, "answer_passed": False,
                "score": {"facts": {}, "required_ok": False, "fact_hit_rate": 0.0,
                          "trace": {"checks": {}, "ok": False},
                          "details_matched": 0, "detail_total": len([f for f in case.facts if not f.get("required", True)]),
                          "forbidden_matched": []},
            })
            return record
        payload = resp.json()
        normalized = normalize_chat_response(payload, case, elapsed)
        record.update(normalized)
        record["request_id"] = payload.get("request_id")
        record["trace_id"] = payload.get("trace_id")
        record["corpus_version"] = payload.get("corpus_version")
        record["data_version"] = payload.get("data_version")
        return record
    except Exception as exc:  # noqa: BLE001
        elapsed = time.time() - started
        record.update({
            "http_status": None,
            "error": "%s: %s" % (type(exc).__name__, str(exc)[:300]),
            "elapsed_s": round(elapsed, 2),
            "passed": False, "answer_passed": False,
            "score": {"facts": {}, "required_ok": False, "fact_hit_rate": 0.0,
                      "trace": {"checks": {}, "ok": False},
                      "details_matched": 0, "detail_total": len([f for f in case.facts if not f.get("required", True)]),
                      "forbidden_matched": []},
        })
        return record


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------

def _pct(values: List[float], q: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    k = (len(ordered) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    frac = k - lo
    return round(ordered[lo] * (1 - frac) + ordered[hi] * frac, 3)


def _mean(values: List[float]) -> Optional[float]:
    return round(statistics.fmean(values), 4) if values else None


def aggregate(records: List[Dict[str, Any]], cases: List[Case]) -> Dict[str, Any]:
    by_id = {c.id: c for c in cases}
    suites = sorted({r["suite"] for r in records})
    summary: Dict[str, Any] = {
        "schema": "pvdb-agent-12tools-eval-v1",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runs": len(records),
        "cases": len({r["case_id"] for r in records}),
        "suites": {},
        "per_case": {},
    }
    for suite in suites:
        rows = [r for r in records if r["suite"] == suite]
        case_ids = []
        for r in rows:
            if r["case_id"] not in case_ids:
                case_ids.append(r["case_id"])
        passed = [1.0 if r.get("passed") else 0.0 for r in rows]
        answer_passed = [1.0 if r.get("answer_passed") else 0.0 for r in rows]
        required_pass = [
            1.0 if (r.get("score") or {}).get("required_ok") else 0.0 for r in rows]
        hit_rates = [
            float((r.get("score") or {}).get("fact_hit_rate") or 0.0) for r in rows]
        trace_vals = [
            1.0 if ((r.get("score") or {}).get("trace") or {}).get("checks") else None for r in rows]
        trace_present = [v for v in trace_vals if v is not None]
        trace_vals = [
            1.0 if ((r.get("score") or {}).get("trace") or {}).get("ok") else 0.0
            for r in rows if ((r.get("score") or {}).get("trace") or {}).get("checks")]
        citations = [float(r["citation_support_rate"]) for r in rows
                     if r.get("citation_support_rate") is not None]
        verify_vals = [1.0 if r.get("verification_status") == "passed" else 0.0
                       for r in rows if r.get("verification_status")]
        latencies = [float(r.get("elapsed_s") or 0.0) for r in rows]
        tokens = [int((r.get("token_usage") or {}).get("total_tokens") or 0) for r in rows]
        http_errors = sum(1 for r in rows if r.get("http_status") != 200 or r.get("error"))
        max_steps = sum(1 for r in rows if r.get("stopped") == "max_steps")
        tool_error_runs = sum(1 for r in rows if (r.get("tool_error_count") or 0) > 0)
        attribution_anomaly_runs = sum(1 for r in rows if r.get("attribution_anomalies"))
        submitted_tools: Dict[str, int] = {}
        for r in rows:
            for tid in (r.get("submitted_analysis_tools") or []):
                submitted_tools[tid] = submitted_tools.get(tid, 0) + 1

        # Reliability: per-case pass consistency across repeated runs.
        case_stats: Dict[str, Dict[str, Any]] = {}
        for cid in case_ids:
            cr = [r for r in rows if r["case_id"] == cid]
            p = [1.0 if r.get("passed") else 0.0 for r in cr]
            case_stats[cid] = {
                "title": by_id[cid].title if cid in by_id else cid,
                "runs": len(cr),
                "passed_runs": int(sum(p)),
                "pass_rate": round(sum(p) / len(p), 4) if p else None,
                "answer_pass_rate": round(
                    sum(1 for r in cr if r.get("answer_passed")) / len(cr), 4) if cr else None,
                "required_pass_rate": round(
                    sum(1 for r in cr if (r.get("score") or {}).get("required_ok")) / len(cr), 4)
                if cr else None,
                "trace_ok_rate": round(
                    sum(1 for r in cr if ((r.get("score") or {}).get("trace") or {}).get("ok")) / len(cr), 4)
                if cr else None,
                "mean_fact_hit_rate": round(
                    statistics.fmean(float((r.get("score") or {}).get("fact_hit_rate") or 0.0)
                                     for r in cr), 4) if cr else None,
                "mean_elapsed_s": round(
                    statistics.fmean(float(r.get("elapsed_s") or 0.0) for r in cr), 2)
                if cr else None,
                "consistency": round(max(sum(p), len(p) - sum(p)) / len(p), 4) if p else None,
            }
        consistency = [v["consistency"] for v in case_stats.values() if v["consistency"] is not None]
        all_pass_cases = sum(1 for v in case_stats.values()
                             if v["passed_runs"] == v["runs"] and v["runs"] > 0)
        any_pass_cases = sum(1 for v in case_stats.values() if v["passed_runs"] > 0)

        accuracy = _mean(passed)
        completeness = _mean(hit_rates)
        trace_compliance = _mean(trace_vals) if trace_vals else None
        verification_rate = _mean(verify_vals)
        citation_mean = _mean(citations)
        grounding_parts: List[float] = []
        if citation_mean is not None:
            grounding_parts.append(citation_mean)
        if verification_rate is not None:
            grounding_parts.append(verification_rate)
        grounding = round(statistics.fmean(grounding_parts), 4) if grounding_parts else None

        # Transparency-weighted composite (missing components are renormalised).
        weights = {"accuracy": 0.40, "completeness": 0.20,
                   "trace_compliance": 0.20, "grounding": 0.20}
        components = {"accuracy": accuracy, "completeness": completeness,
                      "trace_compliance": trace_compliance, "grounding": grounding}
        used = {k: w for k, w in weights.items() if components[k] is not None}
        if used:
            total_w = sum(used.values())
            composite = round(sum(components[k] * w for k, w in used.items()) / total_w, 4)
            used = {k: round(w / total_w, 4) for k, w in used.items()}
        else:
            composite = None

        summary["suites"][suite] = {
            "cases": len(case_ids),
            "runs": len(rows),
            "accuracy": accuracy,
            "answer_accuracy": _mean(answer_passed),
            "required_fact_pass_rate": _mean(required_pass),
            "completeness": completeness,
            "trace_compliance": trace_compliance,
            "verification_pass_rate": verification_rate,
            "citation_support_rate": citation_mean,
            "grounding_score": grounding,
            "weighted_composite": composite,
            "weights_used": used,
            "consistency": _mean(consistency),
            "cases_all_runs_passed": all_pass_cases,
            "cases_any_run_passed": any_pass_cases,
            "http_errors": http_errors,
            "http_error_rate": round(http_errors / len(rows), 4) if rows else None,
            "max_steps_runs": max_steps,
            "runs_with_tool_errors": tool_error_runs,
            "attribution_anomaly_runs": attribution_anomaly_runs,
            "submitted_analysis_tools": submitted_tools,
            "latency_s": {
                "mean": _mean(latencies), "p50": _pct(latencies, 0.5),
                "p95": _pct(latencies, 0.95), "max": round(max(latencies), 3) if latencies else None,
            },
            "tokens": {
                "total": sum(tokens),
                "mean": _mean([float(t) for t in tokens]),
            },
        }
        for cid, stats in case_stats.items():
            summary["per_case"][cid] = stats
    return summary


# ---------------------------------------------------------------------------
# Report rendering
# ---------------------------------------------------------------------------

def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return ("%." + str(digits) + "f") % value
    return str(value)


def render_report(summary: Dict[str, Any], records: List[Dict[str, Any]],
                  meta: Dict[str, Any], cases: List[Case]) -> str:
    lines: List[str] = []
    lines.append("# PVDP Agent — 12 项分析工具与 ToBRFV 端到端链路量化评估\n")
    lines.append("- 生成时间（UTC）：%s" % summary.get("generated_at_utc"))
    lines.append("- 运行模式：%s" % meta.get("mode"))
    lines.append("- Agent 端点：%s" % meta.get("base"))
    lines.append("- 模型 / provider：%s / %s" % (meta.get("model"), meta.get("provider")))
    lines.append("- 数据快照：%s（本地 rev29 ground truth，%s）" % (
        meta.get("data_version"), meta.get("ground_truth_source")))
    lines.append("- 输入序列：OR593752.1，6,386 nt，sha256 `%s`" % meta.get("fasta_sha256"))
    lines.append("- 说明：ToBRFV 输入已去除 accession 标题（`>query_contig`），防止模型从标题猜物种；"
                 "ground truth 来自 `data/out/rev29_validation/`。\n")

    lines.append("## 1. 总览\n")
    lines.append("| 套件 | 用例 | 运行 | 加权综合分 | 准确率(全 required 事实+工具链) | 完整性 | 工具/路由合规 | 验证通过率 | 引用支持率 | 一致性 | p50 延迟(s) |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for suite, s in summary.get("suites", {}).items():
        lines.append("| %s | %d | %d | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            suite, s["cases"], s["runs"], _fmt(s["weighted_composite"]),
            _fmt(s["accuracy"]), _fmt(s["completeness"]), _fmt(s["trace_compliance"]),
            _fmt(s["verification_pass_rate"]), _fmt(s["citation_support_rate"]),
            _fmt(s["consistency"]), _fmt((s["latency_s"] or {}).get("p50"), 1)))
    lines.append("")
    lines.append("加权综合分 = 0.40×准确率 + 0.20×完整性 + 0.20×工具/路由合规 + 0.20×grounding"
                 "（引用支持率与验证通过率的均值；缺失分量按剩余权重归一化）。\n")

    lines.append("## 2. 逐用例明细\n")
    lines.append("| 用例 | 套件 | 运行 | 通过次数 | 准确率 | 完整性 | 工具/路由 | 一致性 | 平均延迟(s) |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for cid, cs in summary.get("per_case", {}).items():
        lines.append("| %s | %s | %d | %d | %s | %s | %s | %s | %s |" % (
            cid, (cid.split("_")[0]), cs["runs"], cs["passed_runs"],
            _fmt(cs["answer_pass_rate"]), _fmt(cs["mean_fact_hit_rate"]),
            _fmt(cs["trace_ok_rate"]), _fmt(cs["consistency"]),
            _fmt(cs["mean_elapsed_s"], 1)))
    lines.append("")

    lines.append("## 3. 失败/缺项分析\n")
    failing = [r for r in records if not r.get("passed")]
    if not failing:
        lines.append("所有执行轮次均通过 required 事实 + 工具/路由检查。\n")
    else:
        for r in failing:
            score = r.get("score") or {}
            facts = score.get("facts") or {}
            missing = [k for k, v in facts.items() if not v]
            trace = (score.get("trace") or {}).get("checks") or {}
            bad_trace = [k for k, v in trace.items() if not v]
            reason = []
            if r.get("error"):
                reason.append("error=%s" % r["error"])
            if r.get("stopped") == "max_steps":
                reason.append("stopped=max_steps")
            if missing:
                reason.append("missing_facts=%s" % ",".join(missing))
            if bad_trace:
                reason.append("trace_fail=%s" % ",".join(bad_trace))
            if not reason:
                reason.append("answer/tool check failed")
            lines.append("- `%s` run %s: %s" % (r["case_id"], r.get("run"), "; ".join(reason)))
        lines.append("")

    lines.append("## 4. 值得注意的发现\n")
    anomalies = [(r["case_id"], r.get("run"), r["attribution_anomalies"])
                 for r in records if r.get("attribution_anomalies")]
    if anomalies:
        lines.append("- **分析工具归因异常**：agent 通过 `submit_analysis(tool=...)` 提交非 end_to_end 工具时，"
                     "本地 analyze job 服务仍执行 end_to_end 引擎并返回 kmer_containment/n_classified 结果"
                     "（%d 次）：%s。" % (
                         len(anomalies),
                         "; ".join("%s#%s" % (a[0], a[1]) for a in anomalies)))
    err_counter: Counter = Counter()
    for r in records:
        for n in (r.get("tool_error_names") or []):
            err_counter[n] += 1
    if err_counter:
        lines.append("- 工具错误（服务不可用等）：" + "，".join(
            "%s×%d" % (k, v) for k, v in err_counter.most_common(8)) + "。")
    max_steps_cases = sorted({r["case_id"] for r in records if r.get("stopped") == "max_steps"})
    if max_steps_cases:
        lines.append("- 达到 max_steps 的用例：" + "，".join(max_steps_cases) + "。")
    miss_counter: Counter = Counter()
    for r in records:
        for k, v in ((r.get("score") or {}).get("facts") or {}).items():
            if not v:
                miss_counter[k] += 1
    if miss_counter:
        lines.append("- 最常缺失的事实：" + "，".join(
            "%s×%d" % (k, v) for k, v in miss_counter.most_common(10)) + "。")
    if not (anomalies or err_counter or max_steps_cases or miss_counter):
        lines.append("- 本轮未观察到工具错误、归因异常或缺失事实。")
    lines.append("")

    lines.append("## 5. 方法与可复现性\n")
    lines.append("- 脚本：`scripts/eval_agent_12tools_tobrfv.py`；机器可读结果：`results.json` / `summary.json`。")
    lines.append("- 每个用例向 `/api/agent/chat` 发送固定 prompt（`mode=fast`，`use_verification=true`，"
                 "`use_revision=true`，本地模式 `confirm_mutating=true`），按 `must` 事实正则、"
                 "工具调用轨迹与 verification/claims 字段确定性打分。")
    lines.append("- 事实口径（rev29）：Identify 物种 Tobamovirus fructirugosum / Virgaviridae / Tobamovirus；"
                 "ORF 坐标 75–3422、3444–4919、4909–5706、5712–6188（兼容 End-to-End 引擎 75–3425、"
                 "3501–4922、4909–5709、5712–6191）；profile 计数 34/26/21/311/162/10/28/32；"
                 "监管条目 15 条 / 13 个辖区（quarantine 10、regulated 3、rnqp 1、other 1）。")
    lines.append("- 12 项工具用例的模态/名称/限额以其 registry 元数据（`data/site/analysis_tools.json`）为准。")
    lines.append("- 局限：browser-local 工具（Consensus/SDT/Phylo/WALRUS/Docking）只验证 agent 的"
                 "路由与说明，不执行 WASM；本地评估环境只启动了 API gateway + End-to-End analyze 服务，"
                 "Identify/TaxaBLAST/RAG 等独立服务不可用，相关失败会记录为环境限制。")
    if meta.get("notes"):
        for note in meta["notes"]:
            lines.append("- %s" % note)
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Self-test (deterministic, no network / no LLM)
# ---------------------------------------------------------------------------

def _self_test() -> int:
    gt = load_ground_truth()
    seq = load_tobrfv_sequence()
    cases = build_cases(gt, seq)
    by_id = {c.id: c for c in cases}
    assert len(cases) == 17, len(cases)

    good_identify = (
        "The contig is Tobamovirus fructirugosum (Tomato brown rugose fruit virus, ToBRFV), "
        "family Virgaviridae, genus Tobamovirus. Ran the End-to-End Workflow (end_to_end).")
    r = score_answer(by_id["chain_identify"], good_identify, stopped="final")
    assert r["required_ok"] and r["passed"], r
    bad_identify = "It might be Tobacco mosaic virus in family Virgaviridae, genus Tobamovirus."
    r = score_answer(by_id["chain_identify"], bad_identify, stopped="final")
    assert not r["passed"] and not r["facts"]["species_ictv"]

    good_annotate = (
        "20 predicted ORFs; 4 major ORFs: 75–3425, 3501–4922, 4909–5709, 5712–6191 (+ strand); "
        "functions: RdRp/replicase, movement protein, coat protein. Computational prediction only.")
    r = score_answer(by_id["chain_annotate"], good_annotate, stopped="final")
    assert r["required_ok"] and r["passed"], r
    r = score_answer(by_id["chain_annotate"],
                     "4 major ORFs: 75–3422, 3444–4919, 4909–5706, 5712–6188; in silico prediction.",
                     stopped="final")
    assert r["required_ok"], r

    good_link = (
        "Tomato brown rugose fruit virus (Tobamovirus fructirugosum, ToBRFV).\n"
        "- Hosts: 34\n- Virus-host associations: 26\n- Diagnostic primers: 21\n"
        "- Symptom records: 311\n- Photos: 162\n- Structures: 10\n- Compounds: 28\n"
        "- Papers: 32\n"
        "Regulatory: 15 records across 13 jurisdictions "
        "(ARG, AUS, CHL, CHN, CRI, GBR, JPN, MAR, NIC, SAU, SRB, TUR, URY); "
        "status groups quarantine 10, regulated 3, rnqp 1, other 1.")
    r = score_answer(by_id["chain_link"], good_link, stopped="final")
    assert r["required_ok"] and r["passed"], r
    bad_link = good_link.replace("Structures: 10", "Structures: 9")
    r = score_answer(by_id["chain_link"], bad_link, stopped="final")
    assert not r["passed"] and not r["facts"]["structures_10"]
    # near() must not cross lines
    assert not re.search(near(r"hosts?", _num(34), 90),
                         "Hosts are listed below\n34 is another number", re.I)

    good_consensus = (
        "Use the consensus tool (Consensus Genome) — it runs in the browser (WebAssembly), "
        "takes reads/contigs and a reference, page /tools/wasm-consensus/.")
    r = score_answer(by_id["tool_consensus"], good_consensus, stopped="final")
    assert r["required_ok"] and r["passed"], r
    r = score_answer(by_id["tool_consensus"], "Use consensus on the server.", stopped="final")
    assert not r["passed"]

    trace = score_trace(by_id["chain_identify"], [
        {"tool": "submit_analysis", "is_error": False, "result_preview": "{}"}])
    assert trace["ok"] and trace["checks"]["success_any"]
    trace = score_trace(by_id["chain_link"], [
        {"tool": "dataset_query", "is_error": False,
         "result_preview": '{"dataset":"regulatory.status"}'}])
    assert trace["ok"], trace

    fake_records = [
        {"case_id": "c1", "suite": "s", "run": 1, "passed": True, "answer_passed": True,
         "score": {"required_ok": True, "fact_hit_rate": 1.0,
                   "trace": {"checks": {"x": True}, "ok": True}},
         "citation_support_rate": 1.0, "verification_status": "passed",
         "elapsed_s": 1.0, "token_usage": {"total_tokens": 10}, "http_status": 200},
        {"case_id": "c1", "suite": "s", "run": 2, "passed": False, "answer_passed": True,
         "score": {"required_ok": True, "fact_hit_rate": 0.5,
                   "trace": {"checks": {"x": True}, "ok": True}},
         "citation_support_rate": 0.5, "verification_status": "warning",
         "elapsed_s": 2.0, "token_usage": {"total_tokens": 20}, "http_status": 200},
    ]
    class _C:
        id = "c1"
        title = "t"
    agg = aggregate(fake_records, [_C()])  # type: ignore[list-item]
    s = agg["suites"]["s"]
    assert abs(s["accuracy"] - 0.5) < 1e-9 and s["consistency"] == 0.5, s
    assert s["cases_all_runs_passed"] == 0 and s["cases_any_run_passed"] == 1
    print("self-test OK: %d cases, scoring/trace/aggregation verified" % len(cases))
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=("local", "live"), default="local")
    ap.add_argument("--base", default="", help="agent base URL (live) or override; local uses in-process server")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--suite", choices=("all", "chain", "tools"), default="all")
    ap.add_argument("--runs", type=int, default=3, help="repeats for chain cases")
    ap.add_argument("--tool-runs", type=int, default=1, help="repeats for 12-tool cases")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--max-steps", type=int, default=16)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--provider", default=DEFAULT_PROVIDER)
    ap.add_argument("--api-port", type=int, default=DEFAULT_API_PORT)
    ap.add_argument("--analyze-port", type=int, default=DEFAULT_ANALYZE_PORT)
    ap.add_argument("--agent-port", type=int, default=DEFAULT_AGENT_PORT)
    ap.add_argument("--confirm-mutating", dest="confirm_mutating", action="store_true", default=None)
    ap.add_argument("--no-confirm-mutating", dest="confirm_mutating", action="store_false")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--case", default="", help="comma-separated case ids (debug subset)")
    return ap.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        return _self_test()

    gt = load_ground_truth()
    seq = load_tobrfv_sequence()
    all_cases = build_cases(gt, seq)
    if args.suite == "chain":
        cases = [c for c in all_cases if c.suite == "chain"]
    elif args.suite == "tools":
        cases = [c for c in all_cases if c.suite == "tools"]
    else:
        cases = list(all_cases)
    if args.case:
        wanted = {x.strip() for x in args.case.split(",") if x.strip()}
        cases = [c for c in cases if c.id in wanted]

    if args.dry_run:
        for c in cases:
            print(json.dumps(c.public(), ensure_ascii=False))
        return 0

    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    spawned: List[subprocess.Popen] = []
    agent_server: Optional[LocalAgentServer] = None
    base = args.base.rstrip("/")
    mode = args.mode
    try:
        if mode == "local":
            spawned, api_base, analyze_base = ensure_local_services(out_dir, args)
            agent_server = LocalAgentServer(out_dir, port=args.agent_port, api_base=api_base,
                                            analyze_base=analyze_base, model=args.model)
            agent_server.start()
            base = agent_server.base

        plan: List[Tuple[Case, int]] = []
        for case in cases:
            repeats = args.runs if case.suite == "chain" else args.tool_runs
            for i in range(1, max(1, repeats) + 1):
                plan.append((case, i))

        print("[eval] mode=%s base=%s cases=%d runs=%d workers=%d model=%s" % (
            mode, base, len(cases), len(plan), args.workers, args.model), flush=True)

        records: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = {}
            for case, run_index in plan:
                fut = pool.submit(run_one_case, case, base=base, args=args, mode=mode,
                                  run_index=run_index, timeout=args.timeout)
                futures[fut] = (case, run_index)
            for fut in as_completed(futures):
                case, run_index = futures[fut]
                try:
                    rec = fut.result()
                except Exception as exc:  # noqa: BLE001
                    rec = {"case_id": case.id, "suite": case.suite, "title": case.title,
                           "run": run_index, "error": "%s: %s" % (type(exc).__name__, exc),
                           "passed": False, "answer_passed": False, "http_status": None,
                           "elapsed_s": 0.0,
                           "score": {"facts": {}, "required_ok": False, "fact_hit_rate": 0.0,
                                     "trace": {"checks": {}, "ok": False},
                                     "details_matched": 0,
                                     "detail_total": len([f for f in case.facts if not f.get("required", True)]),
                                     "forbidden_matched": []}}
                records.append(rec)
                print("[%s] %-22s run %d passed=%s answer=%s trace=%s stopped=%s elapsed=%.1fs" % (
                    "PASS" if rec.get("passed") else "FAIL", case.id, run_index,
                    rec.get("passed"), rec.get("answer_passed"),
                    ((rec.get("score") or {}).get("trace") or {}).get("ok"),
                    rec.get("stopped"), float(rec.get("elapsed_s") or 0.0)), flush=True)
                # Incremental write so a crash never loses finished runs.
                (out_dir / "results.partial.json").write_text(
                    json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")

        records.sort(key=lambda r: (r["suite"], r["case_id"], r.get("run") or 0))
        summary = aggregate(records, cases)
        meta = {
            "mode": mode,
            "base": base,
            "model": args.model,
            "provider": args.provider if mode == "local" else "server",
            "data_version": gt["chain"].get("local_data_version"),
            "ground_truth_source": "data/out/rev29_validation/tobrfv/tobrfv_chain.json + 12_tools_validation.json + data/site/analysis_tools.json",
            "fasta_sha256": hashlib.sha256(seq.encode("ascii")).hexdigest(),
            "ground_truth_sha256": {
                "tobrfv_chain": sha256_file(TOB_DIR / "tobrfv_chain.json"),
                "tools_validation": sha256_file(TOOLS_JSON),
                "analysis_tools_schema": sha256_file(SCHEMA_JSON),
            },
            "case_count": len(cases),
            "run_count": len(records),
            "runs_per_chain_case": args.runs if args.suite in ("all", "chain") else 0,
            "runs_per_tool_case": args.tool_runs if args.suite in ("all", "tools") else 0,
            "confirm_mutating": bool(args.confirm_mutating) if args.confirm_mutating is not None
            else (mode == "local"),
            "notes": [
                "本地模式启动仓库 API gateway（:%d）与 End-to-End analyze 服务（:%d），"
                "通过 agent_chat.register_agent_chat_routes 在进程内暴露 /api/agent/chat。" % (
                    args.api_port, args.analyze_port),
                "本地环境未启动独立 Identify / TaxaBLAST / RAG 服务；依赖这些服务的用例会记录工具错误，"
                "这些错误属于环境限制，在结果中单列。",
                "口径注意：本地快照的 virus360 计数依赖查询别名——以 ToBRFV 查询得到 rev29 ground truth"
                "（34/26/21/311/162/10/28/32；监管 15 条/13 辖区），以 ICTV 名 Tobamovirus fructirugosum "
                "查询只返回较薄的 profile（structures 9，无 compounds/papers 段）；link 提示词以 ToBRFV 为主名。",
            ],
        }
        summary["meta"] = meta
        (out_dir / "results.json").write_text(
            json.dumps({"meta": meta, "records": records}, ensure_ascii=False, indent=1),
            encoding="utf-8")
        (out_dir / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        report = render_report(summary, records, meta, cases)
        (out_dir / "report.md").write_text(report, encoding="utf-8")
        try:
            (out_dir / "results.partial.json").unlink()
        except OSError:
            pass
        print("\n[eval] wrote %s" % (out_dir / "summary.json"), flush=True)
        print(json.dumps({k: v for k, v in summary["suites"].items()}, ensure_ascii=False, indent=1))
        return 0
    finally:
        if agent_server is not None:
            agent_server.stop()
        for proc in spawned:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


if __name__ == "__main__":
    raise SystemExit(main())

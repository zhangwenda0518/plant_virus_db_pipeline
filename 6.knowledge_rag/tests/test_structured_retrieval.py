# -*- coding: utf-8 -*-
"""Offline unit tests for structured_retrieval helpers (no KB/LLM/network)."""

import re
from collections import Counter

import structured_retrieval as sr


TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


def _tok(text):
    return TOKEN_RE.findall(str(text or "").lower())


class FakeKB:
    def __init__(self, docs):
        # docs: [{"source": str, "title": str,
        #         "passages": [{"text": str, "section": str}, ...]}]
        self._docs = []
        self._passages = []
        self._tf = []
        self._dl = []
        self._doc_passage_idx = {}
        for d in docs:
            did = len(self._docs)
            self._docs.append({"source": d["source"], "title": d["title"]})
            self._doc_passage_idx[did] = []
            for p in d["passages"]:
                pid = len(self._passages)
                self._passages.append({
                    "doc_id": did,
                    "source": d["source"],
                    "title": d["title"],
                    "section": p.get("section", ""),
                    "text": p["text"],
                    "taxon": "",
                })
                self._tf.append(Counter(_tok(p["text"])))
                self._dl.append(max(1, sum(self._tf[-1].values())))
                self._doc_passage_idx[did].append(pid)
        df = Counter()
        for tf in self._tf:
            df.update(tf.keys())
        n = len(self._passages) or 1
        self._idf = {t: 1.0 + (n - c) / float(n) for t, c in df.items()}
        self._avgdl = (sum(self._dl) / len(self._dl)) if self._dl else 1.0
        self._prefix6 = {}


def test_parse_sps_doc_numbers_handles_slashes_spaces_and_suffixes():
    assert sr.sps_doc_number("Albania — G/SPS/N/ALB/209") == "G/SPS/N/ALB/209"
    assert sr.sps_doc_number("Albania  G SPS N ALB 209") == "G/SPS/N/ALB/209"
    assert sr.sps_doc_number("United Kingdom  G SPS N GBR 50 Add.1") == "G/SPS/N/GBR/50/Add.1"
    assert sr.sps_doc_number("CRI/210/Rev.2") == ""
    parsed = sr.parse_sps_doc_numbers("G/SPS/N/CRI/210 and G/SPS/N/CRI/210/Add.1")
    assert parsed == [
        ("G/SPS/N/CRI/210", "G/SPS/N/CRI/210"),
        ("G/SPS/N/CRI/210", "G/SPS/N/CRI/210/Add.1"),
    ]


def test_country_from_title_handles_corpus_and_retriever_title_forms():
    assert sr.country_from_title("Albania — G/SPS/N/ALB/209") == "Albania"
    assert sr.country_from_title("Albania  G SPS N ALB 209") == "Albania"
    assert sr.country_from_title("Taiwan China  G SPS N TPKM 382") == "Taiwan China"
    assert sr.country_from_title("United Kingdom — Tomato brown rugose") == "United Kingdom"
    assert sr.country_from_title("") == ""


def test_parse_query_hints_extracts_counts_countries_kinds_years():
    known = ["Albania", "United Kingdom", "Taiwan, China"]
    q = ("Tell me about G/SPS/N/ALB/209/Add.1 and the Albanian emergency draft "
         "from 2025 for Taiwanese imports")
    hints = sr.parse_query_hints(q, known)
    assert hints["doc_numbers"] == ["G/SPS/N/ALB/209/Add.1"]
    assert hints["doc_bases"] == ["G/SPS/N/ALB/209"]
    assert "Albania" in hints["countries"]
    assert "Taiwan, China" in hints["countries"]
    assert "add" in hints["doc_kinds"]
    assert "emergency" in hints["doc_kinds"]
    assert "draft" in hints["doc_kinds"]
    assert hints["years"] == ["2025"]


def test_parse_query_hints_handles_demonyms_and_uk_alias():
    hints = sr.parse_query_hints(
        "UK addendum for Taiwanese imports", ["United Kingdom", "Taiwan, China"])
    assert "United Kingdom" in hints["countries"]
    assert "Taiwan, China" in hints["countries"]
    assert "add" in hints["doc_kinds"]


def test_rerank_boosts_explicit_notification_number_to_front():
    results = [
        {"source": "CountryRegs", "title": "Jordan  G SPS N JOR 43 Add.1"},
        {"source": "CountryRegs", "title": "Albania  G SPS N ALB 214"},
        {"source": "CountryRegs", "title": "Albania  G SPS N ALB 209"},
    ]
    out = sr.rerank_results(
        "What does notification G/SPS/N/ALB/209 say?", results, ["Albania"])
    assert out[0]["title"] == "Albania  G SPS N ALB 209"
    assert len(out) == 3


def test_rerank_boosts_named_country_without_dropping_other_results():
    results = [
        {"source": "CountryRegs", "title": "Jordan  G SPS N JOR 43 Add.1"},
        {"source": "CountryRegs", "title": "Albania  G SPS N ALB 214"},
    ]
    out = sr.rerank_results("Albania regulation objective", results, ["Albania", "Jordan"])
    assert out[0]["title"] == "Albania  G SPS N ALB 214"
    assert len(out) == 2
    # No hints -> original order preserved.
    same = sr.rerank_results("whitefly transmission", results, ["Albania", "Jordan"])
    assert [r["title"] for r in same] == [r["title"] for r in results]


def test_rerank_doc_kind_addendum_prefers_add_result():
    results = [
        {"source": "CountryRegs", "title": "United Kingdom  G SPS N GBR 50"},
        {"source": "CountryRegs", "title": "United Kingdom  G SPS N GBR 50 Add.1"},
    ]
    out = sr.rerank_results(
        "What does the United Kingdom addendum G/SPS/N/GBR/50 say?",
        results, ["United Kingdom"])
    assert out[0]["title"].endswith("Add.1")


def test_dedupe_results_drops_exact_and_near_duplicate_notifications():
    body = ("the notified measure requires official testing phytosanitary certificates "
            "visual inspection laboratory analysis border controls documentation storage "
            "transport packaging labelling fees record keeping import permits seed tubers "
            "solanum tuberosum consignments member states exporters importers authorities "
            "operators registration surveillance sampling tracing notification approval")
    near = body + " Note."
    results = [
        {"source": "CountryRegs", "title": "United Kingdom — Pest report 2023", "text": body},
        {"source": "CountryRegs", "title": "United Kingdom — Pest report 2023", "text": body},
        {"source": "CountryRegs", "title": "United Kingdom — Pest report 2023", "text": near},
        {"source": "CountryRegs", "title": "Spain — Different notice",
         "text": "Spain establishes separate import requirements for citrus fruit consignments."},
    ]
    out = sr.dedupe_results(results)
    assert len(out) == 2
    assert out[0]["title"].startswith("United Kingdom")
    assert out[1]["title"].startswith("Spain")


def test_section_intent_and_included_sections():
    tags = sr.section_intent_tags("How is the virus transmitted by aphids?")
    assert "transmission" in tags
    assert sr.section_matches_intent("Transmission by Vectors", tags)
    assert not sr.section_matches_intent("Genome Properties", tags)
    tags2 = sr.section_intent_tags("What is the host range?")
    assert sr.section_matches_intent("Host Range and Symptomatology", tags2)

    result = {
        "title": "Test virus A",
        "section": "Summary",
        "text": "## Summary\nText.\n\n## Host Range and Symptomatology\nHosts.\n\n"
                "## Transmission by Vectors\nAphid.",
    }
    assert "Host Range and Symptomatology" in sr.included_sections(result)
    extras = sr.extra_sections(result, primary_label="Summary")
    assert "Summary" not in extras
    assert "Host Range and Symptomatology" in extras
    assert "Transmission by Vectors" in extras


def test_bm25_score_prefers_matching_passage():
    tf_match = Counter({"host": 1, "range": 1, "tomato": 2})
    tf_other = Counter({"genome": 2, "protein": 1})
    idf = {"host": 2.0, "range": 2.0, "tomato": 1.0, "genome": 1.0, "protein": 1.0}
    s_match = sr.bm25_score({"host", "range"}, tf_match, 4, idf, 5.0)
    s_other = sr.bm25_score({"host", "range"}, tf_other, 3, idf, 5.0)
    assert s_match > 0
    assert s_other == 0


def test_enhance_results_countryregs_reranks_and_supplements_section():
    kb = FakeKB([
        {"source": "CountryRegs", "title": "Jordan  G SPS N JOR 43 Add.1",
         "passages": [{"section": "Jordan — G/SPS/N/JOR/43/Add.1",
                       "text": "Jordan addendum on seed potatoes."}]},
        {"source": "CountryRegs", "title": "Albania  G SPS N ALB 209",
         "passages": [
             {"section": "Albania — G/SPS/N/ALB/209",
              "text": "# Albania — G/SPS/N/ALB/209\n\nNOTIFICATION Order No. 113."},
             {"section": "Albania — G/SPS/N/ALB/209",
              "text": "10. Proposed date of adoption: 1 April 2026\n"
                      "11. Proposed date of entry into force: 1 July 2027"},
             {"section": "Albania — G/SPS/N/ALB/209",
              "text": "Agency responsible: Ministry of Agriculture."},
         ]},
    ])
    results = [
        {"source": "CountryRegs", "title": "Jordan  G SPS N JOR 43 Add.1",
         "section": "Jordan — G/SPS/N/JOR/43/Add.1",
         "text": "Jordan addendum on seed potatoes.", "doc_id": 0, "pid": 0, "score": 9},
        {"source": "CountryRegs", "title": "Albania  G SPS N ALB 209",
         "section": "Albania — G/SPS/N/ALB/209",
         "text": "# Albania — G/SPS/N/ALB/209\n\nNOTIFICATION Order No. 113.",
         "doc_id": 1, "pid": 1, "score": 4},
    ]
    q = ("What is the proposed date of entry into force for Albania notification "
         "G/SPS/N/ALB/209?")
    out = sr.enhance_results(q, results, kb=kb, tokenize=_tok,
                             base_chars=600, extra_chars=500, max_extra=2)
    assert out[0]["title"] == "Albania  G SPS N ALB 209"
    assert "1 July 2027" in out[0]["text"]
    assert out[0]["supplement_text"]
    assert out[0]["frag_chars"] == len(out[0]["text"])
    assert out[0]["frag_chars"] <= 600 + 500 + 4
    # Original result list/dicts are not mutated.
    assert "1 July 2027" not in results[1]["text"]


def test_enhance_results_dpv_supplements_matching_section():
    kb = FakeKB([
        {"source": "DPV", "title": "Test virus A",
         "passages": [
             {"section": "Summary", "text": "Summary text for Test virus A."},
             {"section": "Host Range and Symptomatology",
              "text": "Host range includes Solanum lycopersicum and Nicotiana benthamiana."},
             {"section": "Genome Properties",
              "text": "Genome is positive-sense RNA of 10 kb."},
         ]},
    ])
    results = [
        {"source": "DPV", "title": "Test virus A", "section": "Summary",
         "text": "Summary text for Test virus A.", "doc_id": 0, "pid": 0, "score": 5},
    ]
    q = "What is the host range of Test virus A?"
    out = sr.enhance_results(q, results, kb=kb, tokenize=_tok,
                             base_chars=600, extra_chars=500, max_extra=2)
    assert len(out) == 1
    r = out[0]
    assert "Solanum lycopersicum" in r["text"]
    assert "supplement_sections" in r
    assert "Host Range and Symptomatology" in r["supplement_sections"]
    assert sr.extra_sections(r, primary_label="Summary")
    # The primary section label stays intact and the supplemental block is marked.
    assert r["section"] == "Summary"
    assert "## Host Range and Symptomatology" in r["text"]


def test_enhance_results_returns_copy_and_handles_empty_or_no_kb():
    assert sr.enhance_results("q", [], kb=None) == []
    results = [{"source": "Papers", "title": "Paper", "text": "Text", "doc_id": 0, "pid": 0}]
    out = sr.enhance_results("what", results, kb=None)
    assert out == results
    assert out is not results
    # No matching query tokens -> no expansion.
    kb = FakeKB([{"source": "DPV", "title": "Test virus A",
                  "passages": [{"section": "Summary", "text": "Summary text."}]}])
    r2 = [{"source": "DPV", "title": "Test virus A", "section": "Summary",
           "text": "Summary text.", "doc_id": 0, "pid": 0}]
    out2 = sr.enhance_results("zzzzunknown", r2, kb=kb, tokenize=_tok)
    assert out2[0]["text"] == "Summary text."


def test_meta_refinement_fixes_anaerodiviridae_case_without_breaking_stats():
    from retriever import classify_meta_query

    q = ("When was the family Anaerodiviridae established and how many species "
         "does it currently include?")
    assert classify_meta_query(q) == "stats"  # retriever's broad pattern
    assert sr.refine_meta_kind(q, "stats") is None

    assert sr.refine_meta_kind("How many virus species are in the database?",
                               classify_meta_query("How many virus species are in the database?")) == "stats"
    assert sr.refine_meta_kind("what is the corpus size",
                               classify_meta_query("what is the corpus size")) == "stats"
    assert sr.refine_meta_kind("How many species infect tomato?", "stats") is None
    assert sr.refine_meta_kind("你是谁", "identity") == "identity"


def test_citation_report_matches_contract():
    assert sr.citation_report("Claim [1] and [3].", 3) == {"cited": [1, 3], "invalid": []}
    assert sr.citation_report("Bad [0] [4] [2].", 3) == {"cited": [0, 2, 4], "invalid": [0, 4]}
    assert sr.citation_report("No citations.", 3) == {"cited": [], "invalid": []}
    assert sr.citation_report("", 0) == {"cited": [], "invalid": []}

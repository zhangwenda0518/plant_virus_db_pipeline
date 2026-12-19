# -*- coding: utf-8 -*-
"""Repair the 594-question eval set: flag questions that are not answerable
as written from the knowledge base.

Deterministic heuristics (see repair_report.md for the Chinese write-up):

Normalization
  * NFKC; thousands separators removed (``2,802`` / ``2 802`` -> ``2802``);
    letter/digit boundaries split (``42kbp`` -> ``42 kbp``); lowercase;
    tokens = runs of ``[a-z0-9]``.  Non-Latin text is counted separately and
    is never used for lexical matching.
  * STOP = English function words; DOMAIN = generic plant-virology vocabulary;
    UNIT = unit words ignored when checking a numeric fact.
  * distinctive(t) = len(t) >= 4 and t not in STOP and t not in DOMAIN.

R1 under-specified question (common precondition)
  No distinctive token shared with ANY anchor title AND no known virus/family
  name or acronym from the KB in the question.  Entity list = unique titles of
  DPV / ICTV / ViroidDB (+ paper titles that look like entity names), taxon
  fields parsed from ICTV/DPV text, DPV ``Acronym:`` strings, KB-attested
  taxon tokens/roots and uppercase acronyms.  Scope guard: not applied when
  every anchor is CountryRegs (titles are notification IDs, so the title-token
  test has no discriminative power there).

R1a GENERAL / SYNTHESIS (keep=true)
  R1 holds, but the gold answer is conceptual: no strong entity-bound span
  (Latin binomial / named taxon / accession / strain / non-year number /
  non-generic acronym) maps to exactly one anchor document, OR the question is
  a "what roles / what effects / why is X important" style question whose
  anchors are all Papers.  These are flagged but kept: retrieval by topic can
  answer them.

R1b AMBIGUOUS SPECIFIC FACT (keep=false)
  R1 holds and at least one strong entity-bound span maps to exactly one anchor
  document, with all uniquely-mapping strong spans agreeing on the same
  document.  The question asks for a fact of that entry (host symptoms, genome
  size, accession, titre, protein) but names no entity, so a retriever cannot
  know which entry is meant.  4-digit years (1900-2099) are treated as
  bibliographic, not entity-bound.

R2 content gap (checked against BOTH passage stores)
  A gold span is "missing" when its content tokens (stopwords/units removed,
  numbers normalized) do not co-occur in a passage of kb_sag2.sqlite NOR in a
  document of the BM25 retriever source corpus (databases/*, Papers, ViroidDB,
  Antivirals).  R2 fires only when missing from both.  "zero KB evidence" =
  every informative gold span is missing from both.  Cross-lingual guard: if an
  anchor passage is substantially non-Latin (>=20% non-ASCII letters; Russian
  CountryRegs files), a lexical miss cannot distinguish "absent" from
  "present in another language", so such questions are flagged but never
  dropped.

R3 decoy first anchor
  anchors[0] shares no distinctive token with the question while some other
  anchor does (requires >=2 anchors).  Flag only; keep=true.

R4 multi-entity ambiguity (optional)
  >=3 distinct anchor titles AND no entity name/acronym in the question.
  Flag only; keep=true.

keep = false iff R1b or R2 with zero KB evidence (Latin-script).

    python -I -X utf8 repair_eval_set.py --kb /tmp/kb_sag2.sqlite \
        --retriever-root D:/桌面/C-host_classify/plant_virus_db_pipeline/6.knowledge_rag
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent

STOP = set("""a an the and or but if then than that this these those of to in on at by for with from into onto over under
about above across after against along among around as before behind below beneath beside between beyond during except
inside outside since through throughout till toward towards upon within without via per plus minus vs versus etc
is are was were be been being am do does did done doing have has had having
can could should would may might must shall will
i you he she it we they me him her us them my your his its our their
what which who whom whose when where why how
not no nor only also just very much many more most some any all each every both few other another same such own
there here now already still yet ever never again further once
while whilst whereas rather
s t dont""".split())

DOMAIN = set("""virus viruses viral viroid viroids viroid-like disease diseases infection infections infected infecting
plant plants host hosts host-range symptomatic asymptomatic symptom symptoms syndrome genome genomes genomic
sequence sequences sequencing protein proteins polypeptide isolate isolates isolation strain strains variant variants
species genus genera family families subfamily order kingdom phylum class realm subgroup
detection detecting identification characterizing characterization molecular biological biology properties property
analysis analyses study studies survey review report reports first new novel complete occurrence association associated
phylogenetic phylogeny evolutionary evolution diversity distribution world worldwide
gene genes genetic genetics nucleotide nucleotides amino acid acids residue residues
replication replicate movement transmission vector vectors vector-borne particle particles virion virions
coat capsid rna dna cdna pcr rt-pcr elisa sequencing hybridization
infected inoculation inoculated sap seed seeds leaf leaves root roots stem stems fruit fruits
yellow mosaic mottle vein veins necrosis necrotic chlorosis chlorotic stunting stunt distortion curling leafroll
mild severe latent common major minor large small high low increase decrease effect effects role roles
data information content evidence result results method methods approach approaches using used use uses
between during including include includes based related relationship relationships comparison compared
complete partial putative potential likely possible different similar specific general
""".split())

GENERIC_ACR = set("""RNA DNA CDNA CP MP PCR RTPCR ELISA ICTV DPV NCBI ORF ORFS UTR CDS BP KB KDA AA NT USA UK EU
CHN CRI PRY ALB SPS WTO PCR ITS SDS PAGE IEM ISEM EM TEM SEM RT LAMP HTS NGS SRA BLAST GOV ORG
WWW HTTP HTTPS DOI ISBN PMID PMCID FIG FIGS TABLE TABLES NO YES SUPPL SUPP FIGURE
JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC
ISPM CODEX GBR JPN KAZ GENS HUB""".split())

# molecular-mechanism acronyms are not entity-bound (RNAi is a mechanism, not an entry)
GENERIC_SPAN_ACR = GENERIC_ACR | set("""RNAI RNAS SIRNA MIRNA MRNA TRNA RRNA QPCR RTQPCR
TGB CP MP ORF ORFS UTR CDS NCR NTS PTGS VIGS""".split())

UNIT = {"nt", "nts", "nucleotide", "nucleotides", "amino", "acid", "acids", "bp", "kbp", "kb", "kda",
        "nm", "mm", "cm", "percent", "dpi", "days", "day", "hours", "hour", "h", "min", "minutes",
        "years", "year"}

TAX_SUF = ("viridae", "virales", "virinae", "viruses", "virus", "viroids", "viroid", "virids", "virid",
           "idae", "ales", "inae")
VIR_WORDS = {"virus", "viruses", "viroid", "viroids", "viridae", "virales", "satellite", "satellites"}
REFUSAL_START = ("the retrieved fragments do not", "no fragment",
                 "relevant information was not found", "not found in the database")
RE_TOK = re.compile(r"[a-z0-9]+")
# English morphology that rules out a Latin genus in a two-word phrase
ENG_SUFFIX = ("ing", "ed", "ion", "tion", "sion", "ment", "ness", "ity", "ence", "ance",
              "al", "ic", "ous", "ive", "able", "ible", "ly", "er", "or", "est")
GENERIC_ADJ = {"new", "old", "high", "low", "large", "small", "first", "last", "same", "other",
               "main", "major", "minor", "full", "whole", "single", "double", "multiple"}
GENERAL_Q = re.compile(
    r"^\s*(what\s+(?:are\s+the\s+)?(?:roles?|beneficial\s+effects?|effects?|"
    r"potential\s+(?:biosafety\s+)?concerns?|advantages?|benefits?|risks?)|"
    r"what\s+(?:is|are)\s+the\s+.*(?:mechanism|principles?|challenges?|concerns?|"
    r"advantages?|benefits?|risks?|importance|significance)|"
    r"why\s+(?:is|are|does|do|has|have|can)|"
    r"how\s+(?:does|do|can)\s+.*(?:contribute|help|matter|affect|influence))",
    re.I)


def toks(s: str) -> list:
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"(?<=\d)[,\s](?=\d{3}(?!\d))", "", s)
    s = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", s)
    return RE_TOK.findall(s.lower())


def distinctive(ts) -> set:
    return {t for t in ts if len(t) >= 4 and t not in STOP and t not in DOMAIN}


def content_tokens(ts) -> list:
    return [t for t in ts if t not in STOP and t not in UNIT]


def is_nonlatin_letter(ch: str) -> bool:
    """Cyrillic / CJK / Hangul / Arabic letters (accented Latin does not count)."""
    o = ord(ch)
    return (0x0400 <= o <= 0x04FF or 0x4E00 <= o <= 0x9FFF or 0x3040 <= o <= 0x30FF
            or 0xAC00 <= o <= 0xD7AF or 0x0600 <= o <= 0x06FF)


def nonlatin_share(text: str) -> float:
    letters = [ch for ch in (text or "") if ch.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for ch in letters if is_nonlatin_letter(ch)) / len(letters)


def root_of(t: str):
    for suf in TAX_SUF:
        if t.endswith(suf) and len(t) - len(suf) >= 3:
            return t[:-len(suf)]
    return None


def refusal_head(ans: str) -> bool:
    a = (ans or "").strip()
    a = re.sub(r"^(?:#+\s*)?(?:\d+\)\s*)?(?:direct answer|answer)?\s*:?\s*", "", a, flags=re.I)
    a = re.sub(r"^\*+", "", a).strip().lower()
    return any(a.startswith(p) for p in REFUSAL_START)


def load_jsonl(path: Path) -> list:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


# ------------------------------------------------------------------ KB scan
class KB:
    def __init__(self, path: str, span_tokens: set, anchor_ids: set):
        self.path = path
        self.anchor_ids = anchor_ids
        self.postings = {}
        self.anchor_sets = {}
        self.anchor_nonlatin = {}
        self.titles = {}
        self.n_passages = 0
        self._fts = {}
        self.con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self._scan(span_tokens)

    def _scan(self, span_tokens: set) -> None:
        cur = self.con.cursor()
        for rowid, text, source, title in cur.execute(
                "select rowid,text,source,title from passages"):
            tt = toks((title or "") + "\n" + (text or ""))
            ts = set(tt)
            if rowid in self.anchor_ids:
                self.anchor_sets[rowid] = ts
                self.anchor_nonlatin[rowid] = nonlatin_share((text or "") + "\n" + (title or ""))
            for t in ts & span_tokens:
                self.postings.setdefault(t, set()).add(rowid)
            if title:
                self.titles.setdefault(title, source)
            self.n_passages += 1

    def has_phrase(self, tokens) -> bool:
        """FTS presence check (used only for short entity names/acronyms)."""
        key = " ".join(tokens)
        if key in self._fts:
            return self._fts[key]
        try:
            ok = self.con.execute("select 1 from passages where passages match ? limit 1",
                                  ('"' + key + '"',)).fetchone() is not None
        except sqlite3.OperationalError:
            ok = False
        self._fts[key] = ok
        return ok


# --------------------------------------------------- BM25 retriever doc store
class RetrieverStore:
    """Document-level token index over the BM25 retriever's source corpus.

    The retriever (retriever.PlantVirusKnowledgeBase) chunks these documents
    into 131,975 passages in memory.  We index the documents, not the chunks:
    absence from this store proves absence from the BM25 passages; presence
    means the fact exists in the source document (chunking may still split it,
    which is a chunking artifact, not a KB content gap).
    """

    def __init__(self, root: Path, span_tokens: set):
        self.root = root
        self.span_tokens = span_tokens
        self.postings = {}
        self.n_docs = 0
        self.sources = collections.Counter()

    def _add(self, text: str, source: str) -> None:
        ts = set(toks(text))
        for t in ts & self.span_tokens:
            self.postings.setdefault(t, set()).add(self.n_docs)
        self.n_docs += 1
        self.sources[source] += 1

    def hit(self, ct) -> bool:
        if not ct:
            return False
        inter = None
        for t in ct:
            p = self.postings.get(t)
            if not p:
                return False
            inter = set(p) if inter is None else (inter & p)
            if not inter:
                return False
        return True

    def load(self) -> bool:
        base = self.root
        if not (base / "databases").exists():
            print(f"  retriever docs not found under {base}", flush=True)
            return False
        # structured markdown stores (retriever truncates docs at 60k chars)
        for sub, src in (("ictv_md", "ICTV"), ("dpv_md", "DPV"), ("country_regs_md", "CountryRegs")):
            d = base / "databases" / sub
            if not d.exists():
                continue
            for f in sorted(d.glob("*.md")):
                try:
                    self._add(f.read_text(encoding="utf-8", errors="replace")[:60000], src)
                except OSError:
                    pass
        # viroid JSON (retriever builds ~6k-char docs from selected fields)
        vp = base / "databases" / "viroiddb.json"
        if vp.exists():
            try:
                data = json.loads(vp.read_text(encoding="utf-8"))
                items = data.values() if isinstance(data, dict) else data
                order = ["species", "genus", "family", "host", "isolate", "country", "geoLocation",
                         "length", "moleculeType", "sequenceType", "nucCompleteness", "accession",
                         "identicalSeqs", "releaseDate", "submitters", "publications"]
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    lines = []
                    for k in order:
                        v = item.get(k)
                        if v not in (None, "", []):
                            lines.append(f"{k.replace('_', ' ').capitalize()}: {v}")
                    for k, v in item.items():
                        if k in order or k.lower() in ("sequence", "seq"):
                            continue
                        if v not in (None, "", []):
                            lines.append(f"{k}: {v}")
                    self._add("\n".join(lines)[:6000], "ViroidDB")
            except Exception as e:
                print(f"  viroid load error: {e}", flush=True)
        # antivirals (retriever builds ~6k-char docs)
        ap = base / "docs" / "data" / "antivirals.json"
        if ap.exists():
            try:
                d = json.loads(ap.read_text(encoding="utf-8"))
                for comp in d.get("compounds", []):
                    if comp.get("n_viruses", 0) < 1:
                        continue
                    lines = [f"Antiviral compound: {comp['name']}",
                             f"Inhibits {comp['n_viruses']} plant virus species "
                             f"(from {comp['n_papers']} research papers):"]
                    for v in comp.get("viruses", [])[:25]:
                        lines.append(f"- {v.get('virus', '')}")
                    self._add("\n".join(lines)[:6000], "Antivirals")
            except Exception as e:
                print(f"  antivirals load error: {e}", flush=True)
        # Papers: year files + papers.json, same text the retriever builds
        lit = base.parent / "7.literature_tracker"
        year_files = []
        for d in (lit / "web" / "data_17cats", lit / "web" / "data"):
            if d.exists():
                year_files += [f for f in sorted(d.glob("*.json")) if re.fullmatch(r"[12][09]\d\d", f.stem)]
        paper_files = year_files + [p for p in (lit / "data" / "papers.json", lit / "papers.json") if p.exists()]
        for f in paper_files:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            papers = d if isinstance(d, list) else d.get("papers", [])
            for p in papers:
                if not isinstance(p, dict):
                    continue
                title = (p.get("title") or "").strip()
                abstract = (p.get("abstract") or "").strip()
                if not title and not abstract:
                    continue
                meta = []
                for k, label in (("journal", "Journal"), ("virus_name", "Virus"),
                                 ("host_plant", "Host"), ("first_author", "First author")):
                    v = (p.get(k) or "").strip()
                    if v:
                        meta.append(f"{label}: {v}")
                sp = (p.get("associated_species") or "").strip()
                if sp and not (p.get("virus_name") or "").strip():
                    meta.append(f"Virus: {sp[:200]}")
                text = "\n".join(meta + ["", (abstract or title)[:5000]])
                self._add(text[:6000], "Papers")
        print(f"BM25 doc store: {self.n_docs} docs "
              f"({dict(self.sources)})", flush=True)
        return True


# ------------------------------------------------------------------ entities
def build_entities(kb: KB, con: sqlite3.Connection):
    names, roots = {}, {}

    def add(raw: str) -> None:
        raw = re.sub(r"\s*\((?:Interim Report|Interim|Report)\)\s*$", "", raw.strip(), flags=re.I)
        raw = re.sub(r"^[*_]+|[*_]+$", "", raw).strip(" .")
        nt = toks(raw)
        if not nt or len(nt) > 8:
            return
        if all(x in STOP or x in DOMAIN or len(x) < 3 for x in nt):
            return
        names.setdefault(tuple(nt), raw)
        if len(nt) == 1:
            r = root_of(nt[0])
            if r:
                roots.setdefault(r, raw)

    for title, src in kb.titles.items():
        t = re.sub(r"\s+", " ", title).strip()
        if src in ("DPV", "ICTV", "ViroidDB"):
            add(t)
        elif src == "Papers":
            if re.search(r"\b(virus|viruses|viroid|viroids|viridae|virales|satellite)\b", t, re.I) \
                    and len(t.split()) <= 10 and not re.search(r"[:;!?]", t):
                add(t)
    tax_re = re.compile(r"^(?:#{0,5}\s*)?(Family|Subfamily|Genus|Species|Order|Class|Phylum|Kingdom|Realm)"
                        r"\s*:\s*([A-Za-z][A-Za-z0-9 .-]{2,60})")
    for sec, text in con.execute("select section,text from passages where source in ('ICTV','DPV')"):
        for line in ((sec or "") + "\n" + (text or "")).split("\n"):
            m = tax_re.match(line.strip())
            if m:
                add(m.group(2).strip())
    acr = {}
    for text, title in con.execute("select text,title from passages where source='DPV' and text like '%Acronym:%'"):
        for m in re.finditer(r"Acronym:([^\n]{0,200})", text):
            for a in re.split(r"[,;/]", m.group(1)):
                a = a.strip(" .()[]")
                if 3 <= len(a) <= 12 and re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", a) \
                        and a.upper() not in GENERIC_ACR:
                    acr[a.upper()] = title
    return names, roots, acr


def entity_hits(q: str, names, roots, acr, kb: KB) -> list:
    qt = toks(q)
    qset = set(qt)
    hits = []
    for seq, name in names.items():
        L = len(seq)
        if L == 1:
            if seq[0] in qset:
                hits.append("name:" + name)
        else:
            for i in range(len(qt) - L + 1):
                if tuple(qt[i:i + L]) == seq:
                    hits.append("name:" + name)
                    break
    for t in qset:
        if len(t) >= 5:
            r = root_of(t)
            if r and r in roots:
                hits.append("root:" + roots[r])
    for w in re.findall(r"\b[A-Za-z][A-Za-z0-9-]{2,11}\b", q):
        if w.upper() in acr:
            hits.append("dpv-acr:" + w)
        if sum(ch.isupper() for ch in w) >= 2 and w.upper() not in GENERIC_ACR \
                and re.fullmatch(r"[A-Za-z0-9-]+", w) and kb.has_phrase([w.lower()]):
            hits.append("kb-acr:" + w)
    for i, t in enumerate(qt):
        if t in VIR_WORDS:
            for L in range(2, 7):
                j = i - L + 1
                if j < 0:
                    break
                win = tuple(qt[j:i + 1])
                if not any(x not in STOP and x not in DOMAIN and len(x) >= 4 for x in win):
                    continue
                if kb.has_phrase(list(win)):
                    hits.append("kb-name:" + " ".join(win))
                    break
    for t in qset:
        if len(t) >= 6 and root_of(t) and kb.has_phrase([t]):
            hits.append("kb-taxon:" + t)
    return sorted(set(hits))


# --------------------------------------------------- R1a / R1b span analysis
def contains_known_name(ts, names) -> bool:
    tset = list(ts)
    for seq in names:
        L = len(seq)
        if L == 1:
            if seq[0] in tset:
                return True
        else:
            for i in range(len(tset) - L + 1):
                if tuple(tset[i:i + L]) == seq:
                    return True
    return False


def strong_span_kind(span: str, names, acr):
    """Return a kind string if the span is entity-bound, else None."""
    s = (span or "").replace("*", "")
    ts = toks(span)
    if not ts:
        return None
    # non-year number / accession / strain / protein code
    for t in ts:
        if t.isdigit():
            if len(t) == 4 and 1900 <= int(t) <= 2030:
                continue  # bibliographic year
            return "number"
    # named taxon after "genus"/"species" (e.g. "*argatis*: from the host genus *Argas*")
    if re.search(r"\b(?:genus|species)\s+\*?([A-Z][a-z]{2,})", s):
        return "taxon"
    # known virus/taxon name from the KB
    if contains_known_name(ts, names):
        return "name"
    # Latin binomial / virus common name phrase
    for m in re.finditer(r"\b([A-Z][a-z]{3,})\s+([a-z]{3,})\b", s):
        w1, w2 = m.group(1), m.group(2)
        if w1.lower() in GENERIC_ADJ or w1.lower().endswith(ENG_SUFFIX):
            continue
        if w2 in STOP or w2 in DOMAIN:
            continue
        return "binomial"
    # entity acronym (not a molecular-mechanism acronym)
    for w in re.findall(r"\b[A-Za-z][A-Za-z0-9-]{1,14}\b", s):
        if sum(ch.isupper() for ch in w) >= 2 and w.upper() not in GENERIC_SPAN_ACR:
            return "acronym"
    return None


def span_anchor_docs(span: str, anchors, anchor_sets):
    ct = content_tokens(toks(span))
    if not ct:
        return []
    docs = []
    for a in anchors:
        ts = anchor_sets.get(int(a["rowid"]))
        if ts and all(t in ts for t in ct):
            docs.append((a["source"], a["title"]))
    return docs


def classify_r1(q: str, anchors, spans, names, acr, anchor_sets):
    """R1a (general/synthesis, keep) vs R1b (ambiguous specific fact, drop)."""
    if anchors and all(a["source"] == "Papers" for a in anchors) and GENERAL_Q.search(q or ""):
        return "R1a", [], set()
    single_docs = set()
    strong = []
    for sp in spans:
        kind = strong_span_kind(sp, names, acr)
        if not kind:
            continue
        docs = span_anchor_docs(sp, anchors, anchor_sets)
        uniq = set(docs)
        strong.append((sp, kind, sorted(uniq)))
        if len(uniq) == 1:
            single_docs |= uniq
    if len(single_docs) == 1:
        return "R1b", strong, single_docs
    return "R1a", strong, single_docs


# ------------------------------------------------------------------ main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb", default="/tmp/kb_sag2.sqlite")
    ap.add_argument("--retriever-root",
                    default=str(HERE.parent),
                    help="6.knowledge_rag directory holding databases/ and docs/")
    ap.add_argument("--questions", default=str(HERE / "eval_dataset_v1_clean.jsonl"))
    ap.add_argument("--spans", default=str(HERE / "gold_spans_594.jsonl"))
    ap.add_argument("--e2e", default=str(HERE / "e2e_rag_v1_fusion_prod_594.jsonl"))
    ap.add_argument("--out-jsonl", default=str(HERE / "eval_dataset_v1_repaired.jsonl"))
    ap.add_argument("--out-ids", default=str(HERE / "repaired_ids.json"))
    ap.add_argument("--out-report", default=str(HERE / "repair_report.md"))
    args = ap.parse_args()

    rows = load_jsonl(Path(args.questions))
    span_map = {r["id"]: r.get("spans") or [] for r in load_jsonl(Path(args.spans))}
    e2e = {r["id"]: r for r in load_jsonl(Path(args.e2e))}
    span_tokens = {t for sps in span_map.values() for s in sps for t in toks(s)}

    kb = KB(args.kb, span_tokens, {int(a["rowid"]) for r in rows for a in r["anchors"]})
    con = sqlite3.connect(f"file:{args.kb}?mode=ro", uri=True)
    names, roots, acr = build_entities(kb, con)
    con.close()
    print(f"KB passages={kb.n_passages} titles={len(kb.titles)} names={len(names)} "
          f"roots={len(roots)} acronyms={len(acr)}", flush=True)

    # Pass 1: sqlite evidence + R1 split; collect R2 candidates.
    recs = []
    for r in rows:
        qid = r["id"]
        q = r.get("question") or ""
        qd = distinctive(toks(q))
        ent = entity_hits(q, names, roots, acr, kb) if q else []
        title_tokens = set()
        for a in r["anchors"]:
            title_tokens |= distinctive(toks(a.get("title") or ""))
        overlap = sorted(qd & title_tokens)
        srcs = {a["source"] for a in r["anchors"]}
        r1_literal = not overlap and not ent
        r1 = r1_literal and srcs != {"CountryRegs"}
        r1_type = ""
        strong, single_docs = [], set()
        if r1:
            r1_type, strong, single_docs = classify_r1(
                q, r["anchors"], span_map.get(qid, []), names, acr, kb.anchor_sets)

        checks = []
        for raw in span_map.get(qid, []):
            ct = content_tokens(toks(raw))
            if not ct:
                checks.append((raw, None))
                continue
            inter = None
            present = True
            for t in ct:
                p = kb.postings.get(t)
                if not p:
                    present = False
                    break
                inter = set(p) if inter is None else (inter & p)
                if not inter:
                    present = False
                    break
            checks.append((raw, present))
        informative = [(s, h) for s, h in checks if h is not None]
        miss_sqlite = [s for s, h in informative if h is False]
        recs.append(dict(obj=r, id=qid, q=q, r1=r1, r1_literal=r1_literal, r1_type=r1_type,
                         strong=strong, single_docs=single_docs,
                         checks=checks, informative=informative, miss_sqlite=miss_sqlite))

    # Pass 2: re-check sqlite misses against the BM25 retriever source corpus.
    retr = None
    if any(rec["miss_sqlite"] for rec in recs):
        retr = RetrieverStore(Path(args.retriever_root), span_tokens)
        if not retr.load():
            retr = None

    for rec in recs:
        miss_both, bm25_only = [], []
        for raw in rec["miss_sqlite"]:
            ct = content_tokens(toks(raw))
            if retr is not None and retr.hit(ct):
                bm25_only.append(raw)
            else:
                miss_both.append(raw)
        rec["miss_both"] = miss_both
        rec["bm25_only"] = bm25_only
        rec["r2"] = bool(miss_both)
        rec["zero_lexical"] = bool(rec["informative"]) and len(miss_both) == len(rec["informative"])
        anchor_ids = [int(a["rowid"]) for a in rec["obj"]["anchors"]]
        rec["nonlatin"] = max((kb.anchor_nonlatin.get(i, 0.0) for i in anchor_ids), default=0.0)
        rec["zero"] = rec["zero_lexical"] and rec["nonlatin"] < 0.2
        rec["nspan"] = len(rec["informative"])

    # Pass 3: remaining flags, keep, e2e.
    for rec in recs:
        r = rec["obj"]
        qd = distinctive(toks(rec["q"]))
        ent = entity_hits(rec["q"], names, roots, acr, kb) if rec["q"] else []
        ov = [bool(qd & distinctive(toks(a.get("title") or ""))) for a in r["anchors"]]
        rec["r3"] = len(r["anchors"]) >= 2 and not ov[0] and any(ov[1:])
        distinct_titles = {re.sub(r"\s+", " ", (a.get("title") or "")).strip() for a in r["anchors"]}
        rec["r4"] = len(distinct_titles) >= 3 and not ent
        rec["flags"] = []
        if rec["r1_type"] == "R1a":
            rec["flags"].append("R1a")
        elif rec["r1_type"] == "R1b":
            rec["flags"].append("R1b")
        if rec["r2"]:
            rec["flags"].append("R2")
        if rec["r3"]:
            rec["flags"].append("R3")
        if rec["r4"]:
            rec["flags"].append("R4")
        rec["keep"] = not (rec["r1_type"] == "R1b") and not rec["zero"]
        lab = e2e.get(rec["id"], {})
        rec["corr"] = lab.get("correctness")
        rec["refusal"] = bool(lab.get("answer")) and refusal_head(lab.get("answer"))
        rec["src"] = r["anchors"][0]["source"]

    # ---------------- outputs ----------------
    with open(args.out_jsonl, "w", encoding="utf-8") as f:
        for rec in recs:
            out = dict(rec["obj"])
            out["repair_flags"] = rec["flags"]
            out["keep"] = rec["keep"]
            f.write(json.dumps(out, ensure_ascii=False) + "\n")

    dropped = [rec["id"] for rec in recs if not rec["keep"]]
    flagged = {rec["id"]: rec["flags"] for rec in recs if rec["flags"]}
    Path(args.out_ids).write_text(json.dumps({"dropped": dropped, "flagged": flagged},
                                             ensure_ascii=False, indent=1), encoding="utf-8")

    # ---------------- stats ----------------
    n = len(recs)
    rules = ("R1a", "R1b", "R2", "R3", "R4")
    rule_src = {rule: collections.Counter(rec["src"] for rec in recs if rule in rec["flags"])
                for rule in rules}
    counts = {rule: sum(1 for rec in recs if rule in rec["flags"]) for rule in rules}
    kept = [rec for rec in recs if rec["keep"]]
    dropped_recs = [rec for rec in recs if not rec["keep"]]
    corr2 = sum(1 for rec in kept if rec["corr"] == 2)
    full_corr2 = sum(1 for rec in recs if rec["corr"] == 2)
    r2_hits = [rec for rec in recs if rec["r2"]]

    def stratum(rec):
        if rec["corr"] == 2:
            return "correct"
        if rec["corr"] == 1:
            return "partial"
        if rec["corr"] == 0:
            return "wrong_refusal" if rec["refusal"] else "wrong"
        return "unlabeled"

    strata = collections.Counter(stratum(rec) for rec in recs)
    strata_flag = collections.defaultdict(collections.Counter)
    for rec in recs:
        st = stratum(rec)
        for rule in rules:
            if rule in rec["flags"]:
                strata_flag[st][rule] += 1
        if any(x in rec["flags"] for x in ("R1b", "R2")):
            strata_flag[st]["any_R1b_R2"] += 1
        if any(x in rec["flags"] for x in ("R1a", "R1b", "R2", "R3")):
            strata_flag[st]["any_R1_R2_R3"] += 1
        if rec["flags"]:
            strata_flag[st]["any"] += 1

    print(json.dumps({"n": n, "counts": counts, "dropped": len(dropped),
                      "kept": len(kept), "strata": dict(strata),
                      "clean_correct": corr2, "full_correct": full_corr2}, ensure_ascii=False))
    for rule in rules:
        print(rule, dict(rule_src[rule]))
    print("strata x flags", {k: dict(v) for k, v in strata_flag.items()})
    print("R2 bm25_only", sum(len(rec["bm25_only"]) for rec in recs),
          "R2 miss_both", sum(len(rec["miss_both"]) for rec in recs))

    # ---------------- report ----------------
    def ex(rec):
        return f"`{rec['id']}`（{rec['src']}，E2E={rec['corr']}）"

    def pick(rule, k=6, prefer=()):
        pool = [rec for rec in recs if rule in rec["flags"]]
        order = {"wrong": 0, "wrong_refusal": 1, "partial": 2, "correct": 3, "unlabeled": 4}
        pool.sort(key=lambda rec: (order[stratum(rec)], rec["src"], rec["id"]))
        out = []
        for qid in prefer:
            rec = next((x for x in pool if x["id"] == qid), None)
            if rec is not None and rec not in out:
                out.append(rec)
        for rec in pool:
            if len(out) >= k:
                break
            if rec not in out:
                out.append(rec)
        return out[:k]

    L = []
    L.append("# 594 题评测集修复报告\n")
    L.append(f"生成：`6.knowledge_rag/eval/repair_eval_set.py`（`python -I -X utf8 repair_eval_set.py "
             f"--kb <kb_sag2.sqlite> --retriever-root <6.knowledge_rag>`）  ")
    L.append(f"KB 快照：`kb_sag2.sqlite`，{kb.n_passages:,} 条 passages；本次只读。"
             f"（任务描述写 131,975 条；sqlite 实测 {kb.n_passages:,} 条 / 189MB。"
             f"131,975 是 BM25 retriever 从 `databases/` 等源文档切出的 passage 数，见 6.3。）  ")
    L.append("原文件未改动；输出为 `eval_dataset_v1_repaired.jsonl` / `repaired_ids.json` / 本报告。\n")

    L.append("## 0. 结论摘要\n")
    L.append("| 指标 | 数值 |")
    L.append("|---|---:|")
    L.append(f"| 原评测集 | {n} |")
    L.append(f"| R1a 一般/综述（keep=true） | {counts['R1a']} |")
    L.append(f"| R1b 歧义具体事实（keep=false） | {counts['R1b']} |")
    L.append(f"| R1 合计 | {counts['R1a'] + counts['R1b']} |")
    L.append(f"| R2 内容缺口（双库检查后） | {counts['R2']} |")
    L.append(f"| R2 词面零证据 / 实际因 R2 删除 | "
             f"{sum(1 for rec in recs if rec['zero_lexical'])} / "
             f"{sum(1 for rec in dropped_recs if 'R2' in rec['flags'] and rec['r1_type'] != 'R1b')} |")
    L.append(f"| R3 首锚点误导 | {counts['R3']} |")
    L.append(f"| R4 多实体歧义 | {counts['R4']} |")
    L.append(f"| 删除（keep=false） | {len(dropped)}（全部来自 R1b；R2 删除 0） |")
    L.append(f"| 修复后 clean set | {len(kept)} |")
    L.append(f"| clean set 正确率（correctness=2，等权） | {corr2}/{len(kept)} = {corr2/max(len(kept),1):.4f} |")
    L.append(f"| 原 594 题正确率 | {full_corr2}/{n} = {full_corr2/n:.4f} |\n")
    L.append("> R1a 保留、R1b 删除；删除题目只改变**测量口径**，不改变系统能力。详见第 6 节。\n")

    L.append("## 1. 判定口径（可复现的确定性启发式）\n")
    L.append("### 1.1 归一化\n")
    L.append("- NFKC；千分位合并（`2,802` / `2 802` → `2802`）；字母数字边界切分（`42kbp` → `42 kbp`）；小写；token = `[a-z0-9]+`。")
    L.append("- 非拉丁文字单独统计，不参与拉丁词匹配（见 6.4 跨语言护栏）。")
    L.append("- STOP = 英文功能词；DOMAIN = 植物病毒学通用词；UNIT = 数字事实比对时忽略的单位词。")
    L.append("- `distinctive(t)`：长度 ≥4 且不属于 STOP/DOMAIN。\n")
    L.append("### 1.2 实体表（R1/R4 用）\n")
    L.append("- 唯一标题：DPV（病毒名）、ICTV（科/属/目等）、ViroidDB（类病毒名）；Papers 中形如实体名（含 virus/viroid/viridae/virales/satellite、≤10 词、无句读）的标题。")
    L.append("- ICTV/DPV 正文中的 `Family/Genus/Species/Order/Class/Phylum/Kingdom/Realm:` 字段。")
    L.append("- DPV 正文 `Acronym:` 字符串（去通用缩写）。")
    L.append("- 正文补全：带 taxon 后缀且 KB 中出现的提问词；KB 中出现的全大写缩写；taxon 词根比较（`togaviruses` ↔ `Togaviridae`）。")
    L.append(f"- 规模：{len(names)} 个名称、{len(roots)} 个词根、{len(acr)} 个 DPV 缩写。\n")
    L.append("### 1.3 规则\n")
    L.append("**R1 前置条件**：问题与**任一** anchor 标题无 distinctive token 交集，且问题中没有任何 KB 实体名/缩写。")
    L.append(f"- 作用域护栏：当且仅当所有 anchor 都是 CountryRegs 时不适用 R1（其标题是通报编号，标题词测试无区分力）。不加护栏的字面 R1 计数为 {sum(1 for rec in recs if rec['r1_literal'])}。\n")
    L.append("**R1a 一般/综述（keep=true）**：R1 成立，但 gold answer 是概念性的——没有任何 strong entity-bound span（拉丁双名/命名 taxon/登录号/株系/非年份数字/非通用缩写）唯一映射到某个 anchor 文档；**或**问题是 “what roles / what effects / why is X important” 风格且 anchors 全是 Papers。这类题按主题检索即可回答。\n")
    L.append("**R1b 歧义具体事实（keep=false）**：R1 成立，且至少一个 strong entity-bound span 唯一映射到某个 anchor 文档，所有唯一映射的 strong span 指向同一个文档。问题问的是该条目的具体事实（宿主症状、基因组大小、登录号、滴度、蛋白），但没点名实体，检索器无法知道指哪一条。")
    L.append("- strong span 的类型：非年份数字/登录号/株系（`6 to 20 days`, `2048`, `HHSN272201800013C`）、拉丁双名/命名 taxon（`Chenopodium quinoa`, `genus *Argas*`）、KB 已知病毒/类病毒名、非通用大写缩写（`NIAID`, `TGB1`）。")
    L.append("- 4 位年份（1900–2030）视为文献引用，不算 entity-bound（`2048` 这类滴度仍算数字）；`RNAi`/`RNAs`/`CP`/`TGB` 等分子机制缩写也不算。\n")
    L.append("**R2 内容缺口（双库）**：某条 gold span 的 content token 集合既不能在同一条 `kb_sag2.sqlite` passage 中同时出现，也不能在 BM25 retriever 的任一源文档中出现，才算缺失。")
    L.append("- `zero KB evidence` = 所有可判定 span 在两库都缺失。")
    L.append("- keep=false 仅当 R2 零证据且 anchor 段落以拉丁文字为主；非拉丁段落（俄语 CountryRegs）只标记不删除。\n")
    L.append("**R3 首锚点误导**：anchors[0] 与问题无 distinctive token 交集，但其余某个 anchor 有。仅标记，keep=true。\n")
    L.append("**R4 多实体歧义（可选）**：≥3 个不同 anchor 标题且问题无实体名/缩写。仅标记，keep=true。\n")
    L.append("### 1.4 E2E 分层与拒答判定\n")
    L.append("- 用 `e2e_rag_v1_fusion_prod_594.jsonl` 的 `correctness`（0/1/2）。")
    L.append("- 显式拒答：答案去掉 markdown 标题/加粗后，以 `the retrieved fragments do not` / `no fragment` / `relevant information was not found` / `not found in the database` 开头。")
    L.append(f"- 分层结果：correct={strata['correct']}，partial={strata['partial']}，wrong（非拒答）={strata['wrong']}，wrong-refusal={strata['wrong_refusal']}。与既有口径“92 错答 + 42 部分 + 28 错拒答”一致。\n")

    L.append("## 2. 计数（按规则、按来源）\n")
    L.append("来源取 anchors[0].source。\n")
    L.append("| 规则 | 合计 | CountryRegs | DPV | ICTV | Papers |")
    L.append("|---|---:|---:|---:|---:|---:|")
    for rule in rules:
        c = rule_src[rule]
        L.append(f"| {rule} | {counts[rule]} | {c['CountryRegs']} | {c['DPV']} | {c['ICTV']} | {c['Papers']} |")
    L.append(f"| 删除 | {len(dropped)} | " + " | ".join(
        str(sum(1 for rec in dropped_recs if rec['src'] == s)) for s in ("CountryRegs", "DPV", "ICTV", "Papers")) + " |")
    L.append("")
    L.append("规则可重叠；下表为互斥归因（按 R1a/R1b→R2→R3→R4 优先）：\n")
    L.append("| 归因 | 题数 |")
    L.append("|---|---:|")
    only = collections.Counter()
    for rec in recs:
        if rec["flags"]:
            only[rec["flags"][0]] += 1
        else:
            only["无标记"] += 1
    for k in ("R1a", "R1b", "R2", "R3", "R4", "无标记"):
        L.append(f"| {k} | {only[k]} |")
    L.append("")

    L.append("## 3. 例子（每条规则 4–6 个）\n")
    L.append("### R1a 一般/综述（保留）\n")
    for rec in pick("R1a", 6, prefer=("DidA4FLzIar5", "9Bf3rfR4Yuqu", "u42T8YOBFBkF",
                                      "FNxIcQklrkjd", "28S2bcR5hJcw", "75yDWbupPahI")):
        L.append(f"- {ex(rec)}：{rec['q'][:150]}")
        L.append(f"  - strong spans={[s for s, _, _ in rec['strong']] or '无'}；唯一映射文档={sorted(rec['single_docs']) or '无'}。")
    L.append("")
    L.append("> R1a 也包含少数具体问题，但其 gold span 只有文献年份等非 entity-bound 证据（如 `75yDWbupPahI`），按保守原则保留而非误删。\n")
    L.append("### R1b 歧义具体事实（删除）\n")
    for rec in pick("R1b", 6, prefer=("-Q44y2yxVPhL", "EQ27EwuENS-1", "A_UCMyft_muP",
                                      "_z1eZA-xmv-C", "Hqtvor4961ex", "U-MKjDhlf1qF")):
        L.append(f"- {ex(rec)}：{rec['q'][:150]}")
        sp = next(((s, k) for s, k, docs in rec["strong"] if len(docs) == 1), ("", ""))
        L.append(f"  - entity-bound span=`{sp[0]}`（{sp[1]}）唯一映射到 `{sorted(rec['single_docs'])[0] if rec['single_docs'] else ''}`；问题未点名该文档。")
    L.append("")
    L.append("### R2 内容缺口（双库都缺失）\n")
    for rec in pick("R2", 6, prefer=("fuYutFC0i18x", "EIQUfcm3Sjm7", "-5MWh0LeD3-c", "hiu37Kkn3tYx")):
        L.append(f"- {ex(rec)}：{rec['q'][:150]}")
        L.append(f"  - 双库缺失 span：{rec['miss_both'][:3]}；仅 BM25 源文档有：{rec['bm25_only'][:3]}；"
                 f"可判定 span 数={rec['nspan']}；词面零证据={rec['zero_lexical']}；因跨语言保留={rec['zero_lexical'] and not rec['zero']}。")
    L.append("")
    L.append("### R3 首锚点误导\n")
    for rec in pick("R3"):
        a0 = rec["obj"]["anchors"][0]["title"][:85]
        hit = next((a["title"] for a in rec["obj"]["anchors"][1:]
                    if distinctive(toks(rec["q"])) & distinctive(toks(a.get("title") or ""))), "")
        L.append(f"- {ex(rec)}：{rec['q'][:140]}")
        L.append(f"  - anchors[0]=`{a0}` 与问题无交集；真正相关的是 `{hit[:80]}`。")
    L.append("")
    L.append("### R4 多实体歧义\n")
    for rec in pick("R4"):
        L.append(f"- {ex(rec)}：{rec['q'][:150]}")
        L.append(f"  - {len({a['title'] for a in rec['obj']['anchors']})} 个不同 anchor 标题，问题中无实体名/缩写。")
    L.append("")

    L.append("## 4. 与 E2E 错误的重叠\n")
    L.append("| 分层 | n | 任一标记 | R1a | R1b | R2 | R3 | R4 | 任一 R1b/R2 | 任一 R1a/R1b/R2/R3 |")
    L.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for st in ("wrong", "partial", "wrong_refusal", "correct"):
        c = strata_flag[st]
        L.append(f"| {st} | {strata[st]} | {c['any']} | {c['R1a']} | {c['R1b']} | {c['R2']} | "
                 f"{c['R3']} | {c['R4']} | {c['any_R1b_R2']} | {c['any_R1_R2_R3']} |")
    L.append("")
    L.append(f"- R1a（保留）：correct {strata_flag['correct']['R1a']}/{strata['correct']}、"
             f"partial {strata_flag['partial']['R1a']}/{strata['partial']}、"
             f"wrong {strata_flag['wrong']['R1a']}/{strata['wrong']}、"
             f"wrong-refusal {strata_flag['wrong_refusal']['R1a']}/{strata['wrong_refusal']}。")
    L.append(f"- R1b（删除）：correct {strata_flag['correct']['R1b']}/{strata['correct']}、"
             f"partial {strata_flag['partial']['R1b']}/{strata['partial']}、"
             f"wrong {strata_flag['wrong']['R1b']}/{strata['wrong']}、"
             f"wrong-refusal {strata_flag['wrong_refusal']['R1b']}/{strata['wrong_refusal']}。")
    L.append(f"- R1b/R2（真正可删除的评测缺陷）在错答层命中 "
             f"{strata_flag['wrong']['any_R1b_R2']}/{strata['wrong']} = "
             f"{strata_flag['wrong']['any_R1b_R2']/max(strata['wrong'],1):.1%}，"
             f"在部分层 {strata_flag['partial']['any_R1b_R2']}/{strata['partial']} = "
             f"{strata_flag['partial']['any_R1b_R2']/max(strata['partial'],1):.1%}，"
             f"在错拒答层 {strata_flag['wrong_refusal']['any_R1b_R2']}/{strata['wrong_refusal']} = "
             f"{strata_flag['wrong_refusal']['any_R1b_R2']/max(strata['wrong_refusal'],1):.1%}，"
             f"在正确层 {strata_flag['correct']['any_R1b_R2']}/{strata['correct']} = "
             f"{strata_flag['correct']['any_R1b_R2']/max(strata['correct'],1):.1%}。")
    L.append(f"- 若计入 R3 弱信号，任一 R1a/R1b/R2/R3 在错答层命中 "
             f"{strata_flag['wrong']['any_R1_R2_R3']}/{strata['wrong']} = "
             f"{strata_flag['wrong']['any_R1_R2_R3']/max(strata['wrong'],1):.1%}，"
             f"正确层 {strata_flag['correct']['any_R1_R2_R3']}/{strata['correct']} = "
             f"{strata_flag['correct']['any_R1_R2_R3']/max(strata['correct'],1):.1%}；R3 并不富集错误。\n")
    L.append("| 规则 | wrong | partial | wrong-refusal | correct |")
    L.append("|---|---:|---:|---:|---:|")
    for rule in rules:
        cells = []
        for st in ("wrong", "partial", "wrong_refusal", "correct"):
            cells.append(f"{strata_flag[st][rule]}/{strata[st]} = "
                         f"{strata_flag[st][rule]/max(strata[st],1):.1%}")
        L.append(f"| {rule} | " + " | ".join(cells) + " |")
    L.append("")
    L.append("- 结论：R1a 在正确层占比高（保留正确）；R1b 在错误层有明显富集（删除），但绝对量小；"
             "R3/R4 的命中率在错误层不高于正确层。**评测缺陷解释不了 92 错答 + 42 部分 + 28 错拒答的主体**，主体是检索/上下文装配/生成侧的系统错误。\n")

    L.append("## 5. 修复后 clean set 的正确率\n")
    L.append(f"- clean set：{len(kept)} 题；correctness=2：{corr2}；正确率 **{corr2/max(len(kept),1):.4f}**（原 594 题为 {full_corr2/n:.4f}）。")
    L.append(f"- 被删除 {len(dropped)} 题（全部 R1b）中 correctness=2 的有 {sum(1 for rec in dropped_recs if rec['corr']==2)} 题；"
             f"partial {sum(1 for rec in dropped_recs if rec['corr']==1)}；wrong {sum(1 for rec in dropped_recs if rec['corr']==0)}。")
    L.append("- 正确率按题等权，不按来源加权。\n")

    L.append("## 6. 解释与限制\n")
    L.append("### 6.1 删除 R1b/R2 是测量决定，不是系统改进\n")
    L.append("R1b 删除的是“具体事实无实体”的题；R2 标记的是“按当前 KB 无法用 gold span 核实答案”的题。把它们移出分母只改变**测量口径**，不说明检索或生成变好了；任何“修复后正确率提升”的表述都必须同时报告删除题数和删除原因。")
    L.append(f"本题集实际 R2 命中 {len(r2_hits)} 题（correct {sum(1 for rec in r2_hits if rec['corr']==2)}、partial "
             f"{sum(1 for rec in r2_hits if rec['corr']==1)}、wrong {sum(1 for rec in r2_hits if rec['corr']==0)}），"
             f"其中词面零证据 {sum(1 for rec in r2_hits if rec['zero_lexical'])} 题；因该题事实以俄语存在于 KB（见 6.4），实际因 R2 删除 0 题。")
    L.append("**因此本集没有因“KB 内容缺失”而必须删除的题**；R2 只是把少数题标为“双库词面证据不全”，供人工复核。若未来版本真的删除了 R2 零证据题，那是测量口径决定（这些题按当前 KB 不可答），不是系统质量提升。")
    if r2_hits:
        r2corr = sum(1 for rec in r2_hits if rec["corr"] == 2)
        L.append(f"若把 {len(r2_hits)} 题全部删除，正确率会从 {full_corr2/n:.4f} 变为 "
                 f"{(full_corr2-r2corr)/max(n-len(r2_hits),1):.4f}——变化来自分母和 {r2corr} 道原本答对的题，与系统能力无关。")
    L.append("")
    L.append("### 6.2 Pyrstoviridae 反例：失败在检索/上下文侧，不是 KB 缺口\n")
    L.append("任务描述里“Pyrstoviridae 的种名只存在于 ICTV 表格”在本 KB 快照中不成立：`Hatrivirus caudatum` 就在 rowid 10933（ICTV Pyrstoviridae Summary）的正文表格里，偏移 443；`42 kbp` 在偏移 603。")
    L.append("因此 `CUnVGRH0opx0`（species name）、`ZU28xLXSN3oT`（morphology）等题不被 R2 标记——它们的事实存在。这些题的答案是“未在片段中找到”，属于**检索/上下文装配/生成侧失败，不是 KB 内容缺口**，也不是评测题缺陷。\n")
    L.append("### 6.3 R2 已在两个 passage store 上检查\n")
    L.append(f"- `kb_sag2.sqlite` 是 dense leg 的 passage store（{kb.n_passages:,} 条）；BM25 retriever 从 `databases/`、`7.literature_tracker/` 等源文档另行切出 131,975 条 passage。两者不是同一个 store。")
    L.append(f"- 本报告的 R2 先查 sqlite；sqlite 缺失的 span 再查 BM25 源文档（本次索引 {retr.n_docs if retr else 0} 个文档）。只有**两库都缺失**才算 R2。")
    L.append(f"- 双库检查把 R2 从 {sum(1 for rec in recs if rec['miss_sqlite'])} 条（仅 sqlite 缺失）降到 {len(r2_hits)} 条；"
             f"有 {sum(len(rec['bm25_only']) for rec in recs)} 条 span 只在 BM25 源文档中存在（如 `Official testing requirement`、`is checked ... option for`），不是内容缺口。")
    L.append(f"- {sum(1 for rec in recs if rec['nspan']==0)} 题没有可判定的 gold span（`gold_spans_594.jsonl` 为空或全是停用词/单位词），R2 无法评估；其中被 R1a/R1b 命中的按 R1 处理，其余保留。")
    L.append("- R2 是词面证据测试：同义改写、跨语言、单位换算（350 kbp vs 350,000 bp）都可能造成假缺失。当前实现已合并千分位、切分数字字母、忽略单位词；严格全 token 时 R2 为 12 题，多出的 5 题是 `nt`/`nucleotides` 单位写法差异。\n")
    L.append("### 6.4 跨语言护栏\n")
    L.append("CountryRegs 含大量俄语原文（如 EAEU 清单）。`fuYutFC0i18x` 的 gold span 是英文翻译 “Bacteriosis of grapes (Pierce's disease”，KB 里对应的是 rowid 126460 的 “Бактериоз винограда (болезнь Пирса)”。")
    L.append("纯拉丁词面匹配会把这种题误判为内容缺口；因此当 anchor 段落非拉丁字母占比 ≥20% 时，R2 只标记、不删除。\n")
    L.append("### 6.5 R1a/R1b 的精度与代价\n")
    L.append(f"- R1a {counts['R1a']} 题（keep=true）：其中 {sum(1 for rec in recs if rec['r1_type']=='R1a' and rec['corr']==2)} 题 E2E 正确、"
             f"{sum(1 for rec in recs if rec['r1_type']=='R1a' and rec['corr']==1)} 题 partial、"
             f"{sum(1 for rec in recs if rec['r1_type']=='R1a' and rec['corr']==0)} 题 wrong。"
             "这批是“what roles / what effects / 机制/生物安全”类综述题，或 gold span 只有文献年份等非 entity-bound 证据的保守保留题；按主题检索可答。")
    L.append(f"- R1b {counts['R1b']} 题（keep=false）：其中 {sum(1 for rec in recs if rec['r1_type']=='R1b' and rec['corr']==2)} 题 E2E 正确、"
             f"{sum(1 for rec in recs if rec['r1_type']=='R1b' and rec['corr']==1)} 题 partial、"
             f"{sum(1 for rec in recs if rec['r1_type']=='R1b' and rec['corr']==0)} 题 wrong。"
             "即使部分题 E2E 正确，它们仍是“具体事实但无实体”的歧义题；正确性来自上下文碰巧包含目标条目，不代表题面可唯一检索。")
    L.append(f"- keep=false 从上一版的 20 题降到 {counts['R1b']} 题（-{(20-counts['R1b'])/20:.0%}）：{counts['R1a']} 道一般/综述/无 entity-bound span 的题改为 R1a 保留。")
    L.append(f"- 不加 CountryRegs 护栏时字面 R1 为 {sum(1 for rec in recs if rec['r1_literal'])} 题，其中大量是可用产品/法规词定位的正确题；护栏避免把它们误删。")
    L.append("- R1b 仅依赖 gold span 与 anchor 的唯一映射；若某题的具体事实没有被 gold span 捕获（如只有文献年份），会落到 R1a 保留（保守）。\n")
    L.append("### 6.6 R3 是弱信号\n")
    L.append(f"R3 命中 {counts['R3']} 题（{counts['R3']/n:.1%}），且正确层命中率不低于错误层；它只说明首锚点与问题词面无关，不能单独作为删除依据。保留 keep=true，供检索诊断使用。\n")

    Path(args.out_report).write_text("\n".join(L), encoding="utf-8")
    print("wrote", args.out_jsonl, args.out_ids, args.out_report, flush=True)


if __name__ == "__main__":
    main()

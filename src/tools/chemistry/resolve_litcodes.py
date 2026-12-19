#!/usr/bin/env python
"""Resolve literature compound codes (18d, 5a, (r)-9f ...) to chemical names /
SMILES by going back to the cited papers.

Strategy (all results are provenance-tracked, nothing is force-matched):
  1. Local full-text cache (src/tools/chemistry/data/fulltext_cache.jsonl) is searched
     for patterns such as ``18d (name)``, ``name (18d)``,
     ``compound 18d, namely name``.
  2. Europe PMC is queried by DOI; for open-access papers the full-text XML is
     fetched and table rows are scanned: if a cell equals the code, sibling
     cells are tested as chemical names.
  3. Derived-scaffold hints are mined from title/abstract/first paragraphs
     (``glyantrypine-family alkaloids``, ``flavone derivatives`` ...); the
     scaffold is resolved via PubChem only to infer a chemical class, never to
     pretend the derivative has the parent structure.
  4. Candidate names are resolved with PubChem PUG-REST name lookup and a
     title-token guard against synonym collisions.

Outputs
-------
data/site/litcode_resolution.json
src/tools/chemistry/data/litcode_review.tsv   (manual review sheet)
Cache: .cache/litcode/ (EPMC responses + XML), resumable.

Usage
-----
    python src/tools/chemistry/resolve_litcodes.py             # use cache
    python src/tools/chemistry/resolve_litcodes.py --no-epmc   # local text only
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree as ET

import requests

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
CACHE = ROOT / ".cache" / "litcode"
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
PMC_IDCONV = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
UA = {"User-Agent": "Mozilla/5.0 (compatible; PlantVirusDB litcode resolver)"}
TIMEOUT = 60

sys.path.insert(0, str(Path(__file__).resolve().parent))
from import_pvdcdb import pubchem_lookup  # noqa: E402
import build_compound_classes as bcc  # noqa: E402

_write_lock = threading.Lock()


# ----------------------------------------------------------------- utilities
def norm_code(code: str) -> str:
    core = re.sub(r"^\([^)]*\)-?", "", code)
    return re.sub(r"[^A-Za-z0-9]", "", core)


def load_cache(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_cache(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(data, encoding="utf-8")
    for attempt in range(4):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            time.sleep(0.4 * (attempt + 1))
    # Windows antivirus/file-lock fallback: write in place.
    path.write_text(data, encoding="utf-8")
    try:
        tmp.unlink()
    except OSError:
        pass


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


NAME_HINT = re.compile(
    r"(acid|ester|ketone|alcohol|amine|amide|aldehyde|ether|oxide|hydroxyl|methyl|ethyl|"
    r"phenyl|benzyl|pyrid|pyraz|triazol|thiazol|oxazol|quinolin|isoquinolin|indol|"
    r"flavon|coumarin|alkaloid|saponin|terpen|glycos|naphth|phenanthr|purin|pyrimidin|"
    r"carbox|sulfon|phosphon|hydrazon|imine|dione|carboxamide|piperazin|pyrrol|"
    r"chalcon|quinone|stilbene|phenol|aniline|anilide|urea|thiourea|triazine)\b",
    re.I,
)
BAD_NAME = re.compile(
    r"(ic50|ec50|cc50|inhibitory|inhibition|%|μ|µm|um\b|mg|ml|virus|tmv|cmv|pvy|"
    r"assay|table|scheme|figure|supplement|synthes|activity|compound\s*\d|"
    r"new england|biolabs|sigma|abcam|aviva|promega|thermo)", re.I
)


GENERIC = {
    "benzamide", "malonamide", "oxamide", "acetamide", "formamide", "urea",
    "thiourea", "hydrazone", "chalcone", "flavone", "quinoline", "pyrazole",
    "triazole", "thiazole", "oxadiazole", "thiadiazole", "piperazine", "pyrrole",
    "indole", "amide", "ester", "ether", "imine", "aniline", "phenol",
}


def valid_name(cand: str) -> bool:
    c = clean(cand).strip(" ,;:.()[]")
    if c.lower() in GENERIC:
        return False
    if not (4 <= len(c) <= 90):
        return False
    if not re.search(r"[A-Za-z]{3,}", c):
        return False
    if BAD_NAME.search(c):
        return False
    if not NAME_HINT.search(c):
        return False
    # reject pure Greek-letter/steroid locants without a word
    if not re.search(r"[A-Za-z]{4,}", c):
        return False
    return True


# --------------------------------------------------------- name mining rules
def name_candidates(code: str, text: str) -> list[str]:
    core = norm_code(code)
    if len(core) < 2:
        return []
    out = []
    esc = re.escape(core)
    for m in re.finditer(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", text, re.I):
        s = text[max(0, m.start() - 300): m.start() + 300]
        for pat in (
            rf"{esc}\s*\(\s*([A-Za-z][^();]{{4,90}}?)\s*\)",
            rf"([A-Za-z][^();]{{4,90}}?)\s*\(\s*(?:compound\s*)?{esc}\s*\)",
            rf"(?:compound|analogue|derivative|inhibitor)\s*{esc}\s*(?:,|is|was)?\s*"
            rf"(?:namely|named|called)\s*([^.;]{{4,100}})",
            rf"{esc}\s+(?:is|was)\s+(?:a|an)\s+([A-Za-z][^.;]{{4,90}})",
        ):
            for mm in re.finditer(pat, s, re.I):
                c = clean(mm.group(1))
                if valid_name(c):
                    out.append(c)
    return list(dict.fromkeys(out))


# --------------------------------------------------------------- XML tables
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def table_candidates(code: str, xml: str) -> list[tuple[str, str]]:
    """Return (candidate, caption) from table rows whose cell equals the code."""
    core = norm_code(code)
    if len(core) < 2:
        return []
    out = []
    try:
        root = ET.fromstring(xml.encode("utf-8"))
    except Exception:
        return []
    for tw in root.iter():
        if _local(tw.tag) != "table-wrap":
            continue
        caption = clean(" ".join((x.text or "") for x in tw.iter() if _local(x.tag) in ("caption", "label")))
        for tr in tw.iter():
            if _local(tr.tag) != "tr":
                continue
            cells = [clean("".join(c.itertext())) for c in tr
                     if _local(c.tag) in ("td", "th")]
            cells = [c for c in cells if c]
            if not cells:
                continue
            if not any(re.sub(r"[^A-Za-z0-9]", "", c).lower() == core.lower() for c in cells):
                continue
            for c in cells:
                if re.sub(r"[^A-Za-z0-9]", "", c).lower() == core.lower():
                    continue
                if valid_name(c):
                    out.append((c, caption))
    return out


# ------------------------------------------------------------ scaffold hints
SCAFFOLD_PATTERNS = [
    re.compile(
        r"([A-Za-z][A-Za-z\-]{2,30})\s+(?:family\s+)?(?:alkaloids?|flavonoids?|flavones?|"
        r"flavonols?|chalcones?|coumarins?|terpenoids?|saponins?|lignans?|quinones?|"
        r"phenolics?|pyrazoles?|triazoles?|thiazoles?|oxadiazoles?|thiadiazoles?|"
        r"indoles?|quinolines?|pyridines?|pyrimidines?|piperazines?|pyrroles?|"
        r"amides?|carboxamides?|sulfonamides?|phosphonates?|hydrazones?|imines?)\b",
        re.I),
    re.compile(
        r"(?:novel|series of|a series of|new)\s+([A-Za-z][A-Za-z\- ]{2,40}?)\s+"
        r"(?:derivatives?|analogues?|analogs?)\b", re.I),
]
STOP = {"the", "these", "those", "their", "various", "target", "title", "novel",
        "series", "new", "series of", "a series", "compound", "compounds", "both",
        "several", "different", "natural", "synthetic", "bioactive", "plant",
        "with", "containing", "based", "reported", "unreported", "marine",
        "design", "synthesis", "discovery", "evaluation", "activity", "activities",
        "potent", "some", "many", "most", "such", "which", "this", "that"}


_LEAD = re.compile(
    r"^(?:structurally\s+novel|structurally|novel|new|substituted|chiral|"
    r"range\s+of|a\s+range\s+of|series\s+of|a\s+series\s+of|various)\s+",
    re.I)
_SUBST = re.compile(
    r"^(?:tri|di|mono|bi|bis)?(?:fluoro|chloro|bromo|iodo|methyl|ethyl|hydroxy|"
    r"methoxy|amino|amido|nitro|cyano|trifluoromethyl|difluoromethyl|sulfonyl|"
    r"phosphate|oxo|thio)", re.I)
_CONTROL = {"ribavirin", "ningnanmycin", "ningnanmycin", "ribavirin",
            "compound", "compounds", "range", "series"}


def scaffold_hints(text: str) -> list[str]:
    out = []
    for rx in SCAFFOLD_PATTERNS:
        for m in rx.finditer(text or ""):
            name = clean(m.group(1)).strip(" ,;:-")
            while _LEAD.match(name):
                name = _LEAD.sub("", name, count=1).strip(" ,;:-")
            low = name.lower()
            if low in STOP or low in _CONTROL or len(name) < 3:
                continue
            if _SUBST.match(name):
                continue
            if not re.search(r"[A-Za-z]{4,}", name):
                continue
            out.append(name)
    return list(dict.fromkeys(out))


# ------------------------------------------------------------- EPMC fetching
def epmc_lookup(doi: str, session: requests.Session) -> dict | None:
    """DOI -> PMCID via NCBI PMC ID converter (Europe PMC REST is flaky)."""
    for attempt in range(3):
        try:
            r = session.get(PMC_IDCONV, params={"ids": doi, "format": "json",
                                                "tool": "plantvirusdb"},
                            headers=UA, timeout=TIMEOUT)
            if r.status_code != 200:
                time.sleep(1 + attempt)
                continue
            recs = (r.json() or {}).get("records") or []
            if not recs:
                return {"doi": doi, "found": False}
            first = recs[0]
            return {"doi": doi, "found": bool(first.get("pmcid")),
                    "pmcid": first.get("pmcid"), "pmid": first.get("pmid"),
                    "title": "", "abstract": "", "is_oa": None}
        except Exception:
            time.sleep(1.2 * (attempt + 1))
    return None


def epmc_xml(pmcid: str, session: requests.Session) -> str | None:
    """PMC full-text XML via NCBI efetch (OA subset)."""
    path = CACHE / "xml" / f"{pmcid}.xml"
    if path.exists():
        return path.read_text(encoding="utf-8", errors="ignore")
    for attempt in range(3):
        try:
            r = session.get(EUTILS, params={"db": "pmc", "id": pmcid, "rettype": "xml"},
                            headers=UA, timeout=TIMEOUT)
            if r.status_code == 200 and "<article" in r.text[:2000]:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(r.text, encoding="utf-8")
                return r.text
            if r.status_code in (400, 404, 403):
                return None
            time.sleep(1 + attempt)
        except Exception:
            time.sleep(1.2 * (attempt + 1))
    return None


# ------------------------------------------------------------ parent classify
_RDK = None


def _rdkit():
    global _RDK
    if _RDK is None:
        try:
            Chem, rules, arom, amino, acid = bcc.compile_rdkit()
            _RDK = (Chem, rules, arom, amino, acid)
        except Exception:
            _RDK = (None, None, None, None, None)
    return _RDK


def classify_smiles(smi: str) -> str | None:
    Chem, rules, arom, amino, acid = _rdkit()
    if Chem is None or not smi:
        return None
    mol = Chem.MolFromSmiles(smi)
    if mol is None:
        return None
    for patt, cls, sub, rule in rules:
        if patt is not None and mol.HasSubstructMatch(patt):
            return cls
    if amino is not None and mol.HasSubstructMatch(amino):
        return "氨基酸·肽"
    if acid is not None and mol.HasSubstructMatch(acid):
        carbons = sum(1 for a in mol.GetAtoms() if a.GetSymbol() == "C")
        if carbons >= 10 and mol.GetRingInfo().NumRings() == 0:
            return "脂肪酸·脂类"
    if arom is not None and mol.GetSubstructMatches(arom):
        return "酚类"
    return "其他小分子"


# ----------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-epmc", action="store_true", help="local full texts only")
    args = ap.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    e_cache = load_cache(CACHE / "pmc.json")
    p_cache = load_cache(CACHE / "pubchem.json")
    session = requests.Session()

    av = json.loads((DATA / "antivirals.json").read_text(encoding="utf-8"))
    cls = json.loads((DATA / "compound_classes.json").read_text(encoding="utf-8"))["compounds"]
    codes = [n for n, v in cls.items() if v.get("kind") == "code"]

    code_dois: dict[str, set[str]] = defaultdict(set)
    doi_meta: dict[str, dict] = {}
    for c in av["compounds"]:
        if c["name"] not in codes:
            continue
        for v in c.get("viruses", []):
            doi = (v.get("doi") or "").lower()
            if not doi:
                continue
            code_dois[c["name"]].add(doi)
            doi_meta.setdefault(doi, {"pmid": v.get("pmid") or "", "years": v.get("years") or []})

    # local full texts (longest record per DOI)
    local: dict[str, dict] = {}
    with open(ROOT / "src/tools/chemistry/data/fulltext_cache.jsonl", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            doi = (rec.get("doi") or "").lower()
            if doi not in doi_meta:
                continue
            if len(rec.get("text") or "") > len(local.get(doi, {}).get("text", "")):
                local[doi] = rec
    print(f"codes={len(codes)} dois={len(doi_meta)} local_texts={len(local)}")

    # EPMC metadata + XML
    dois = sorted(doi_meta)
    if not args.no_epmc:
        todo = [d for d in dois if d not in e_cache]
        print(f"PMC ID lookups to fetch: {len(todo)}")

        def one(doi):
            return doi, epmc_lookup(doi, session)

        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(one, d): d for d in todo}
            for i, fut in enumerate(as_completed(futs), 1):
                doi, meta = fut.result()
                if meta:
                    e_cache[doi] = meta
                if i % 25 == 0:
                    print(f"  pmc-id {i}/{len(todo)}", flush=True)
                save_every = i % 50 == 0
                if save_every:
                    with _write_lock:
                        save_cache(CACHE / "pmc.json", e_cache)
        save_cache(CACHE / "pmc.json", e_cache)
        pmcids = sorted({m.get("pmcid") for m in e_cache.values()
                         if isinstance(m, dict) and m.get("pmcid")})
        print(f"PMCIDs: {len(pmcids)}")
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(lambda pid: epmc_xml(pid, session), pmcids))

    # resolve candidates
    resolution: dict[str, dict] = {}
    for idx, code in enumerate(codes, 1):
        papers = []
        cands: list[dict] = []
        table_cands: list[dict] = []
        scaf_counts: Counter = Counter()
        scaf_evidence: dict[str, dict] = {}

        for doi in sorted(code_dois.get(code, ())):
            meta = e_cache.get(doi) or {}
            rec = local.get(doi) or {}
            text = rec.get("text") or ""
            source = rec.get("source_kind") or ("epmc_meta" if meta else "none")
            papers.append({"doi": doi, "pmcid": meta.get("pmcid"),
                           "source": source, "chars": len(text)})
            # names from local text
            for cand in name_candidates(code, text):
                cands.append({"name": cand, "doi": doi, "pmcid": meta.get("pmcid"),
                              "via": "local_text", "evidence": cand})
            # names from PMC XML (tables + text)
            pmcid = meta.get("pmcid")
            if pmcid:
                xml = epmc_xml(pmcid, session)
                if xml:
                    # Table cells are often substituent fragments, not compound
                    # names: keep them only in the review sheet, never resolve.
                    for cand, caption in table_candidates(code, xml):
                        table_cands.append({"name": cand, "doi": doi, "pmcid": pmcid,
                                            "via": "table", "evidence": caption[:160] or cand})
                    stripped = re.sub(r"<[^>]+>", " ", xml)
                    for cand in name_candidates(code, stripped):
                        cands.append({"name": cand, "doi": doi, "pmcid": pmcid,
                                      "via": "pmc_text", "evidence": cand})
            # scaffold hints from title/abstract/opening text
            hints = scaffold_hints(" ".join([
                meta.get("title") or "", meta.get("abstract") or "",
                (rec.get("text") or "")[:4000]]))
            for h in hints:
                scaf_counts[h] += 1
                scaf_evidence.setdefault(h, {"doi": doi, "pmcid": meta.get("pmcid")})

        # dedupe candidates, prefer table/local over abstract
        seen = set()
        uniq = []
        for c in cands:
            k = c["name"].lower()
            if k in seen:
                continue
            seen.add(k)
            uniq.append(c)

        # PubChem resolution (top candidates first)
        resolved = None
        for c in uniq[:8]:
            key = c["name"].lower()
            if key in p_cache:
                hit = p_cache[key]
            else:
                hit = pubchem_lookup(c["name"], session)
                p_cache[key] = hit
                time.sleep(0.22)
            if hit and hit.get("smiles"):
                resolved = {**c, **hit}
                break
        save_cache(CACHE / "pubchem.json", p_cache)

        # scaffold: most frequent, then resolve parent
        scaffold = None
        for name, n in scaf_counts.most_common():
            key = "scaf:" + name.lower()
            if key in p_cache:
                hit = p_cache[key]
            else:
                hit = pubchem_lookup(name, session)
                p_cache[key] = hit
                time.sleep(0.22)
            scaffold = {"name": name, "count": n, **scaf_evidence.get(name, {})}
            if hit:
                scaffold.update({k: hit.get(k) for k in ("smiles", "pubchem_cid", "title", "formula", "mw")})
            name_cls = bcc.chem_by_name(name)
            scaffold["chem_class"] = (name_cls[0] if name_cls else None) or classify_smiles((hit or {}).get("smiles"))
            if not scaffold.get("chem_class"):
                scaffold = None
                continue
            break
        save_cache(CACHE / "pubchem.json", p_cache)

        status = "resolved_structure" if resolved else ("scaffold_only" if scaffold else "unresolved")
        resolution[code] = {
            "code": code,
            "papers": papers,
            "candidates": uniq,
            "table_candidates": table_cands,
            "resolved": resolved,
            "scaffold": scaffold,
            "status": status,
        }
        if idx % 25 == 0:
            print(f"  codes {idx}/{len(codes)}", flush=True)

    stats = Counter(v["status"] for v in resolution.values())
    out = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": ("Literature-code resolution: local full-text patterns + Europe PMC "
                   "table/XML scan + PubChem name resolution with token guard; scaffold "
                   "hints are class evidence only, never a derivative structure."),
        "stats": {
            "codes": len(codes),
            "codes_with_papers": sum(1 for v in resolution.values() if v["papers"]),
            "codes_with_text": sum(1 for v in resolution.values()
                                   if any(p["chars"] for p in v["papers"])),
            "resolved_structure": stats.get("resolved_structure", 0),
            "scaffold_only": stats.get("scaffold_only", 0),
            "unresolved": stats.get("unresolved", 0),
        },
        "codes": resolution,
    }
    (DATA / "litcode_resolution.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    # Page-facing overlay: only fully resolved structures (never scaffolds).
    overlay = {"generated": out["generated"],
               "note": ("Structures recovered for literature codes from their cited "
                        "paper (DOI/PMC text/table patterns + PubChem name resolution)."),
               "stats": {}, "compounds": {}}
    for code, v in resolution.items():
        r = v.get("resolved") or {}
        if v["status"] != "resolved_structure" or not r.get("smiles"):
            continue
        overlay["compounds"][code] = {
            "smiles": r["smiles"], "pubchem_cid": r.get("pubchem_cid"),
            "formula": r.get("formula"), "mw": r.get("mw"),
            "name": r.get("name"), "source": "literature_code",
            "source_id": f"{r.get('doi') or ''} {r.get('pmcid') or ''}".strip(),
        }
    overlay["stats"] = {"resolved": len(overlay["compounds"])}
    (DATA / "litcode_overlay.json").write_text(
        json.dumps(overlay, ensure_ascii=False, indent=1), encoding="utf-8")

    # review sheet
    lines = ["code\tstatus\tchemical_name\tpubchem_cid\tsmiles\tscaffold\tscaffold_class\tdoi\tpmcid\tvia\tevidence"]
    for code, v in resolution.items():
        r = v.get("resolved") or {}
        s = v.get("scaffold") or {}
        lines.append("\t".join(str(x or "").replace("\t", " ") for x in [
            code, v["status"], r.get("name"), r.get("pubchem_cid"), r.get("smiles"),
            s.get("name"), s.get("chem_class"), r.get("doi"), r.get("pmcid"),
            r.get("via"), (r.get("evidence") or "")[:120]]))
    (ROOT / "src/tools/chemistry/data/litcode_review.tsv").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print("wrote data/site/litcode_resolution.json", out["stats"])
    print("wrote src/tools/chemistry/data/litcode_review.tsv")


if __name__ == "__main__":
    main()

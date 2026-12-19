#!/usr/bin/env python
"""Parse downloaded papers / supplementary files and resolve code -> name.

Input : .cache/litdownload/index*.json + files (download_literature.py)
Output: data/site/litcode_si_resolution.json
        data/site/litcode_overlay.json   (merged resolved structures)
        src/tools/chemistry/data/litcode_si_review.tsv

Downloaded files are untrusted data: PDF/DOCX/XLSX/ZIP/DOC are only read,
never executed. ZIP members are extracted under .cache/litdownload/_extract
with sanitized names and size caps.

Usage
-----
    python src/tools/chemistry/parse_literature_downloads.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
CACHE = ROOT / ".cache" / "litdownload"
EXTRACT = CACHE / "_extract"
OUT = DATA / "litcode_si_resolution.json"
OVERLAY = DATA / "litcode_overlay.json"
REVIEW = ROOT / "src/tools/chemistry/data/litcode_si_review.tsv"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from import_pvdcdb import pubchem_lookup  # noqa: E402
import requests  # noqa: E402


def opsin_lookup(name: str) -> dict | None:
    """Systematic IUPAC name -> SMILES via OPSIN (Java), with RDKit sanity check."""
    name = re.sub(r"-\s+(?=\d)", "-", name)
    m = re.match(r"^(\d+)-methyl-\((.*)\)acrylate$", name)
    if m:
        # SI text sometimes reverses "methyl 3-(...)-acrylate"
        name = f"methyl {m.group(1)}-({m.group(2)})acrylate"
    if len(name) < 12 or len(name.split()) > 14:
        return None
    if not re.search(r"[0-9]", name) or not re.search(r"[()]", name):
        return None
    try:
        from py2opsin import py2opsin
        smi = py2opsin(name, output_format="SMILES", allow_acid=False)
        if not smi or len(smi) < 4:
            return None
        from rdkit import Chem
        from rdkit.Chem import Descriptors, rdMolDescriptors
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            return None
        return {"smiles": smi, "formula": rdMolDescriptors.CalcMolFormula(mol),
                "mw": round(Descriptors.MolWt(mol), 2), "pubchem_cid": None,
                "source": "opsin", "source_id": "OPSIN", "title": name}
    except Exception:
        return None

UA = {"User-Agent": "Mozilla/5.0 (compatible; PlantVirusDB parser)"}
MAX_ZIP_TOTAL = 300 * 1024 * 1024
CTRL = {i: 32 for i in list(range(0, 9)) + [11, 12] + list(range(14, 32))}

NAME_HINT = re.compile(
    r"(acid|ester|ketone|alcohol|amine|amide|aldehyde|ether|oxide|hydroxyl|methyl|ethyl|"
    r"phenyl|benzyl|pyrid|pyraz|triazol|thiazol|oxazol|quinolin|isoquinolin|indol|"
    r"flavon|coumarin|alkaloid|saponin|terpen|glycos|naphth|phenanthr|purin|pyrimidin|"
    r"carbox|sulfon|phosphon|hydrazon|imine|dione|carboxamide|piperazin|pyrrol|"
    r"chalcon|quinone|stilbene|phenol|aniline|anilide|urea|thiourea|triazine|"
    r"thiophene|furan|pyrazole|isoxazole|benzoxazin|dithioacetal|biphenyl)", re.I)
BAD = re.compile(
    r"(ic50|ec50|cc50|inhibitory|inhibition|%|μ|µm|mg|ml|virus|tmv|cmv|pvy|assay|"
    r"table|scheme|figure|supplement|synthes|activity|nmr|hrms|esi|m/z|δ|ppm|"
    r"calcd|found|yield|equiv|mmol|reagent|column|silica|eluent|petroleum|"
    r"room temperature|hours?|minutes?|sequence|alignment|protein|gene|figure|table|amino acid sequence|western|blot|binding|expression)", re.I)
GENERIC = {
    "benzamide", "malonamide", "oxamide", "acetamide", "formamide", "urea",
    "thiourea", "hydrazone", "chalcone", "flavone", "quinoline", "pyrazole",
    "triazole", "thiazole", "oxadiazole", "thiadiazole", "piperazine", "pyrrole",
    "indole", "amide", "ester", "ether", "imine", "aniline", "phenol", "compound",
}
SENT = re.compile(
    r"\b(?:taken|together|these|this|here|our|the|therefore|however|moreover|"
    r"furthermore|results?|data|indicate|suggest|show|shown|found|observed|"
    r"reported|study|studies|design|series|explore|investigate|whether|determine|"
    r"examine|evaluate|assess|were|was|are|is|respectively|compared)\b", re.I)


def slugify(doi: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", doi.lower())[:120]


def clean(s: str) -> str:
    s = (s or "").translate(CTRL)
    return re.sub(r"\s+", " ", s).strip()


def valid_name(cand: str) -> bool:
    if (cand or "").rstrip().endswith((".", ";", "-", "(", "[", "/", ":")):
        return False
    c = clean(cand).strip(" ,;:.()[]")
    if not (5 <= len(c) <= 240) or c.lower() in GENERIC:
        return False
    if BAD.search(c) or not NAME_HINT.search(c):
        return False
    if len(re.findall(r"[A-Za-z]{3,}", c)) < 2 and re.search(r"\d", c):
        return False
    return True


# ------------------------------------------------------------------ extractors
def text_pdf(path: Path) -> tuple[str, int]:
    import fitz
    doc = fitz.open(str(path))
    return "\n".join(p.get_text() for p in doc), doc.page_count


def text_docx(path: Path) -> str:
    import docx
    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append("\t".join(c.text for c in row.cells))
    return "\n".join(parts)


def text_xlsx(path: Path) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells:
                out.append("\t".join(cells))
    return "\n".join(out)


def text_doc(path: Path) -> str:
    """Legacy binary .doc via antiword, LibreOffice fallback."""
    try:
        out = subprocess.run(["antiword", str(path)], capture_output=True, timeout=90)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.decode("utf-8", errors="ignore")
    except Exception:
        pass
    soffice = r"C:/Program Files/LibreOffice/program/soffice.exe"
    try:
        with tempfile.TemporaryDirectory(dir=str(CACHE)) as td:
            subprocess.run([soffice, "--headless", "--convert-to", "txt:Text",
                            "--outdir", td, str(path)], capture_output=True, timeout=180)
            for f in Path(td).glob("*.txt"):
                return f.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        pass
    return ""


def text_html(path: Path) -> str:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="ignore"), "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return soup.get_text("\n")


def extract_text(path: Path) -> tuple[str, str]:
    try:
        head = path.read_bytes()[:4]
    except OSError:
        return "", "missing"
    try:
        if head == b"%PDF":
            text, pages = text_pdf(path)
            return text, ("pdf" if len(text) > 500 else f"pdf_lowtext/{pages}p")
        if head == bytes.fromhex("d0cf11e0"):
            return text_doc(path), "doc"
        if head[:2] == b"PK":
            try:
                names = zipfile.ZipFile(path).namelist()
            except Exception:
                names = []
            if any(n.startswith("word/") for n in names):
                return text_docx(path), "docx"
            if any(n.startswith("xl/") for n in names):
                return text_xlsx(path), "xlsx"
            return "", "zip"
        if head[:2] == b"\x1f\x8b":
            return "", "gzip"
        if path.suffix.lower() in (".html", ".htm", ".bin"):
            return text_html(path), "html"
        return path.read_text(encoding="utf-8", errors="ignore"), "text"
    except Exception as exc:
        return "", f"error:{type(exc).__name__}"


def extract_zip(path: Path, outdir: Path) -> list[Path]:
    out: list[Path] = []
    total = 0
    try:
        zf = zipfile.ZipFile(path)
    except Exception:
        return out
    outdir.mkdir(parents=True, exist_ok=True)
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", info.filename.split("/")[-1])[:150]
        if not name or total + info.file_size > MAX_ZIP_TOTAL:
            continue
        dest = outdir / name
        try:
            with zf.open(info) as src, open(dest, "wb") as dst:
                while chunk := src.read(20 * 1024 * 1024):
                    dst.write(chunk)
                    total += len(chunk)
            out.append(dest)
        except Exception:
            continue
    return out


# --------------------------------------------------------------- code patterns
def candidates_for(code: str, text: str, source: str) -> list[dict]:
    core = re.sub(r"^\([^)]*\)-?", "", code)
    core = re.sub(r"[^A-Za-z0-9]", "", core)
    if not core:
        return []
    esc = re.escape(core)
    code_pat = rf"(?:\([^)]{{1,12}}\)\s*-?\s*)?{esc}"
    patterns = [
        (rf"{code_pat}\s*[\(\[]\s*([A-Za-z0-9][^\[\]]{{4,180}})\s*[\)\]]", "paren_after"),
        (rf"([A-Za-z0-9][^\[\];]{{4,180}}?)\s*\(\s*(?:compound\s*)?{code_pat}\s*\)", "paren_before"),
        (rf"(?:compound|analogue|derivative)\s*{code_pat}\s*[:：\-]\s*([A-Za-z0-9][^\n;]{{4,140}})", "colon"),
        (rf"(?<![A-Za-z0-9]){code_pat}\s*[:：]\s*([A-Za-z0-9][^\n;]{{4,140}})", "code_colon"),
        (rf"(?:compound|analogue|derivative)\s*{code_pat}\s*(?:,|is|was)?\s*"
         rf"(?:namely|named|called)\s*([^.;]{{4,140}})", "namely"),
        (rf"([A-Za-z0-9][A-Za-z0-9,\-()\[\]\s]{{8,140}}?)\s+(?:compound\s*)?{code_pat}"
         rf"(?![A-Za-z0-9])", "adjacent"),
    ]
    out = []
    flat = re.sub(r"\s+", " ", text)
    for blob in (text, flat):
        for pat, via in patterns:
            if len(core) == 1 and via == "adjacent":
                continue
            for m in re.finditer(pat, blob, re.I):
                cand = clean(m.group(1))
                if via == "adjacent":
                    if len(cand.split()) > 8 or SENT.search(cand) or re.search(r"[.;:!?]", cand):
                        continue
                if valid_name(cand):
                    out.append({"name": cand, "via": via, "source": source})
    if len(core) == 1:
        seen, uniq = set(), []
        for c in out:
            if c["name"].lower() not in seen:
                seen.add(c["name"].lower())
                uniq.append(c)
        return uniq
    # Neighbouring lines: "Compound 5a" heading followed/preceded by a name.
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if len(line) > 200 or not re.search(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", line, re.I):
            continue
        for j in (i - 1, i + 1, i + 2):
            if not (0 <= j < len(lines)):
                continue
            cand = clean(lines[j])
            if not (8 <= len(cand) <= 240) or SENT.search(cand):
                continue
            if re.search(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", cand, re.I):
                continue
            if valid_name(cand):
                out.append({"name": cand, "via": "neighbor_line", "source": source})
                # names often wrap onto the following line
                if j == i + 1 and i + 2 < len(lines):
                    joined = clean(cand + " " + lines[i + 2])
                    if len(joined) <= 280 and valid_name(joined):
                        out.append({"name": joined, "via": "neighbor_wrap", "source": source})
            # ... or the previous line is continued at the start of this one
            if j == i - 1:
                m = re.match(rf"^(.*?)\s*\(\s*(?:compound\s*)?{esc}\s*\)", line, re.I)
                if m and len(m.group(1)) < 200:
                    joined = clean(cand + m.group(1))
                    if len(joined) <= 280 and valid_name(joined):
                        out.append({"name": joined, "via": "neighbor_wrap", "source": source})

    for line in text.splitlines():
        if len(line) > 400 or code.lower() not in line.lower():
            continue
        parts = re.split(r"[\t;|]", line)
        if len(parts) < 2 or len(parts) > 8:
            continue
        for part in parts:
            if re.search(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", part, re.I):
                continue
            cand = clean(part)
            if 8 <= len(cand) <= 240 and valid_name(cand) and not SENT.search(cand):
                out.append({"name": cand, "via": "table_line", "source": source})
    seen, uniq = set(), []
    for c in out:
        key = c["name"].lower()
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    return uniq


def main() -> None:
    index: dict = {}
    for ip in [CACHE / "index.json", *sorted(CACHE.glob("index.s*.json"))]:
        if ip.exists():
            for d, rec in json.loads(ip.read_text(encoding="utf-8")).items():
                if rec.get("files") or d not in index:
                    index[d] = rec

    lit = json.loads((DATA / "litcode_resolution.json").read_text(encoding="utf-8"))["codes"]
    code_dois = defaultdict(set)
    for code, rec in lit.items():
        for p in rec.get("papers") or []:
            if p.get("doi"):
                code_dois[code].add(p["doi"].lower())

    session = requests.Session()
    pcache_path = CACHE / "pubchem.json"
    pcache = json.loads(pcache_path.read_text(encoding="utf-8")) if pcache_path.exists() else {}

    per_code: dict[str, dict] = {}
    dois_with_files = 0
    TEXT_CACHE = CACHE / "_text"
    TEXT_CACHE.mkdir(parents=True, exist_ok=True)
    for doi, rec in index.items():
        if not rec.get("files"):
            continue
        dois_with_files += 1
        sig = [f"{f['path']}|{f['size']}" for f in rec["files"]]
        cache_path = TEXT_CACHE / (slugify(doi) + ".json")
        texts: list[tuple[str, str]] = []
        if cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if cached.get("sig") == sig:
                    texts = [tuple(x) for x in cached.get("texts", [])]
            except Exception:
                texts = []
        if not texts:
            for f in rec["files"]:
                p = ROOT / f["path"]
                text, kind = extract_text(p)
                if kind == "zip":
                    for member in extract_zip(p, EXTRACT / p.parent.name / p.stem):
                        t2, _ = extract_text(member)
                        if t2.strip():
                            texts.append((f"{p.name}:{member.name}", t2))
                elif text.strip():
                    texts.append((p.name, text))
            cache_path.write_text(json.dumps({"sig": sig, "texts": texts},
                                             ensure_ascii=False), encoding="utf-8")
        codes_here = [c for c, ds in code_dois.items() if doi in ds]
        # Pre-index code occurrences once per DOI, then mine small windows.
        mapping: dict[str, list[str]] = {}
        for c in codes_here:
            core = re.sub(r"[^A-Za-z0-9]", "", re.sub(r"^\([^)]*\)-?", "", c)).lower()
            if len(core) >= 2:
                mapping.setdefault(core, []).append(c)
        windows: dict[str, list[tuple[str, str]]] = defaultdict(list)
        if mapping:
            rx = re.compile(r"(?<![A-Za-z0-9])(?:" +
                            "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True)) +
                            r")(?![A-Za-z0-9])", re.I)
            for src, text in texts:
                for m in rx.finditer(text):
                    for c in mapping.get(m.group(0).lower(), ()):
                        windows[c].append((src, text[max(0, m.start() - 500): m.end() + 500]))
        for code in codes_here:
            entry = per_code.setdefault(code, {"candidates": [], "files": []})
            entry["files"].append({"doi": doi,
                                   "files": [{"name": s, "chars": len(t)} for s, t in texts]})
            core = re.sub(r"[^A-Za-z0-9]", "", re.sub(r"^\([^)]*\)-?", "", code))
            blobs = texts if len(core) == 1 else windows.get(code, [])
            for src, text in blobs:
                for c in candidates_for(code, text, src):
                    c["doi"] = doi
                    entry["candidates"].append(c)

    for code, entry in per_code.items():
        seen, uniq = set(), []
        for c in entry["candidates"]:
            k = c["name"].lower()
            if k in seen:
                continue
            seen.add(k)
            uniq.append(c)
        # confidence first (wrapped/adjacent names), then completeness
        PRIORITY = {"neighbor_wrap": 0, "adjacent": 1, "paren_after": 1,
                    "paren_before": 1, "colon": 2, "code_colon": 2,
                    "neighbor_line": 3, "table_line": 4}
        uniq.sort(key=lambda c: (PRIORITY.get(c.get("via"), 5), -len(c["name"])))
        entry["candidates"] = uniq
        for c in uniq[:6]:
            key = c["name"].lower()
            if key in pcache:
                hit = pcache[key]
            else:
                hit = pubchem_lookup(c["name"], session)
                pcache[key] = hit
            if not (hit and hit.get("smiles")) and c.get("via") in (
                    "paren_after", "paren_before", "colon", "code_colon", "neighbor_line",
                    "neighbor_wrap", "adjacent"):
                hit = opsin_lookup(c["name"])
            if hit and hit.get("smiles"):
                merged = {**c, **hit}
                if hit.get("source") == "opsin" and hit.get("title"):
                    merged["name"] = hit["title"]
                entry["resolved"] = merged
                break

    stats = {"codes_seen": len(per_code),
             "codes_resolved": sum(1 for v in per_code.values() if v.get("resolved")),
             "candidates": sum(len(v["candidates"]) for v in per_code.values()),
             "dois_with_files": dois_with_files}
    out = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "method": ("Downloaded paper/SI text parsing: parenthetical code-name patterns, "
                      "code:name lines, table-like rows; PubChem name resolution with token guard."),
           "stats": stats, "codes": per_code}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    ov = json.loads(OVERLAY.read_text(encoding="utf-8")) if OVERLAY.exists() else {"compounds": {}}
    ov.setdefault("compounds", {})
    for code, v in per_code.items():
        r = v.get("resolved")
        if not r:
            continue
        ov["compounds"][code] = {
            "smiles": r["smiles"], "pubchem_cid": r.get("pubchem_cid"),
            "formula": r.get("formula"), "mw": r.get("mw"), "name": r.get("name"),
            "source": "literature_si",
            "source_id": f"{r.get('doi') or ''} {r.get('source') or ''}".strip()}
    ov["generated"] = out["generated"]
    ov["stats"] = {"resolved": len(ov["compounds"])}
    OVERLAY.write_text(json.dumps(ov, ensure_ascii=False, indent=1), encoding="utf-8")
    pcache_path.write_text(json.dumps(pcache, ensure_ascii=False), encoding="utf-8")

    lines = ["code\tstatus\tchemical_name\tpubchem_cid\tsmiles\tdoi\tvia\tsource_file"]
    for code, v in per_code.items():
        r = v.get("resolved") or {}
        lines.append("\t".join(str(x or "").replace("\t", " ") for x in [
            code, "resolved" if r else "unresolved", r.get("name"), r.get("pubchem_cid"),
            r.get("smiles"), r.get("doi"), r.get("via"), r.get("source")]))
    REVIEW.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("stats", stats)


if __name__ == "__main__":
    main()

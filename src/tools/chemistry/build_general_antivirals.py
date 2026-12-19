#!/usr/bin/env python
"""Build the general antiviral compound layer from three sources.

Sources
-------
1. PVDCDB general antiviral background (24,595 molecules): already mirrored in
   data/site/pvdcdb_molecules.json + data/site/pvdcdb_mol_detail/.  This script
   reads those files; it does not re-download PVDCDB.
2. avMpNp (Antiviral Medicinal Plants and Natural Products DB, UFMG):
   https://avmpnp.luar.dcc.ufmg.br/
   217 curated records -> 209 unique molecules (InChIKey), all with SMILES.
   Downloaded from /downloads/avmpnp-db.csv (cached).
3. AVPCD (Antiviral Phytochemical Database):
   https://avpcd.habdsk.org/plant/
   323 plant records; the site lists compound names only (no structures).
   Names are cleaned, resolved through PubChem PUG-REST (cached), and only
   records with a structure + title check are admitted as compounds.  The raw
   plant/disease associations are kept as provenance refs.

Output
------
data/site/general_antivirals.json             index (~25k rows, array schema)
data/site/general_antivirals_meta.json        stats / codes / source notes
data/site/general_antiviral_detail/NN.json    32 shards: SMILES, InChIKey,
                                              descriptors, refs (plants, viruses,
                                              AVPCD disease categories)
src/tools/chemistry/data/general_antiviral_overlap.tsv
                                              overlap audit (new / duplicate)
src/tools/chemistry/data/avpcd_unresolved.tsv         AVPCD names PubChem could not confirm

Usage
-----
    python src/tools/chemistry/build_general_antivirals.py
    python src/tools/chemistry/build_general_antivirals.py --refresh-avmpnp --refresh-avpcd
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote

import requests

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
CACHE = ROOT / "src/tools/chemistry" / "data"
AVMPNP_CSV = CACHE / "avmpnp_db.csv"
AVPCD_RAW = CACHE / "avpcd_plants_raw.json"
AVPCD_CID_MAP = CACHE / "avpcd_cid_map.json"
AVPCD_CID_PROPS = CACHE / "avpcd_pubchem_cid_cache.json"
AVPCD_PUBCHEM = CACHE / "avpcd_pubchem_cache.json"
OUT_INDEX = DATA / "general_antivirals.json"
OUT_META = DATA / "general_antivirals_meta.json"
OUT_DETAIL = DATA / "general_antiviral_detail"
OUT_OVERLAP = CACHE / "general_antiviral_overlap.tsv"
OUT_UNRESOLVED = CACHE / "avpcd_unresolved.tsv"
N_SHARDS = 32

UA = {"User-Agent": "Mozilla/5.0 (compatible; PlantVirusDB importer)"}
TIMEOUT = 45
AVMPNP_CSV_URL = "https://avmpnp.luar.dcc.ufmg.br/downloads/avmpnp-db.csv"
AVPCD_BASE = "https://avpcd.habdsk.org/plant"
AVPCD_CATEGORIES = [
    ("anti cancer", "fetchBrowse"),
    ("Anti HIV", "fetchBrowse"),
    ("Anti Covid", "fetchBrowse"),
    ("antimalarial", "fetchBrowse"),
    ("antiviral", "fetchBrowse"),
    ("Others", "fetchOtherCompound"),
]

# Generic class words are not compounds; they are reported separately, not imported.
GENERIC_TERMS = {
    "flavonoids", "flavonoid", "flavanoids", "flavones", "flavonols", "flavanones",
    "flavan-3-ols", "flavonol glycosides", "isoflavonoids", "tannins", "tannin",
    "condensed tannins", "ellagitannins", "phenols", "phenolic", "phenolic compounds",
    "polyphenols", "alkaloids", "alkaloid", "quinoline alkaloids", "spermidine alkaloids",
    "spermine alkaloids", "terpenes", "terpenoids", "sesquiterpenes", "diterpenes",
    "triterpenes", "triterpenoid", "pentacyclic", "saponins", "saponosides",
    "steroidal sapogenins", "steroids", "sterols", "glycosides", "glycoside",
    "phenylpropanoid glycosides", "coumarins", "lignans", "neolignans", "quinones",
    "quinone", "naphthoquinones", "anthraquinones", "phenanthraquinones",
    "benzoquinones", "essential oils", "polysaccharides", "proteins", "peptides",
    "amino acids", "fatty acids", "lectins", "cardiac", "chalcones", "cucurbitacins",
    "anthocyanins", "anthocyanidin", "cardenolides", "butenolides", "amides",
    "benzylisoquinoline alkaloids", "bisbenzylisoquinoline alkaloids",
    "quinoid cpds", "quinoline compounds", "flavonoids mainly 3", "derivatives",
    "not specified", "e.g", "dimeric", "diterpene acid", "dihydroflavonone",
    "dihydroisocoumarin", "dihydrophenanthrene", "acetate", "aldehyde", "amine",
    "lignan", "sesquiterpene", "triterpene", "methyl", "b-carboline",
    "pyranon", "abietane", "cycloartane", "chinensin", "corylifol",
    "fatty acid", "anacardic acids", "polyacetylenes", "saponin",
    # non-specific / solvent / class fragments seen in AVPCD
    "isopropyl", "propanol", "octadecane", "decylene", "polyethylene", "mainly",
    "including", "volatile oils", "n-alkanes", "phytosterols", "glucosides",
    "sesquiterpene lactones", "lactones", "phenolics", "phenolic acids",
    "hydrolyzable", "m-benzo", "triphenol", "saponosides", "glycosides",
    "steroidal sapogenins", "quinoid cpds", "condensed tannins",
}
BAD_PREFIX = re.compile(r"^(?:acetate|derivatives|dimeric|e\.g|not specified)\b", re.I)


# --------------------------------------------------------------------- helpers
def norm_name(raw: str) -> str:
    s = (raw or "").lower().replace("’", "'")
    s = (s.replace("β", "beta").replace("α", "alpha").replace("γ", "gamma")
          .replace("δ", "delta").replace("κ", "kappa"))
    s = s.replace("ã", "beta").replace("ã¼", "u").replace("ã©", "e")
    s = re.sub(r"^\((?:[+\-±/rRsSdlDL0-9,\s]+)\)\s*[- ]?", "", s)
    s = re.sub(r"^(?:dl|l|d)[-\s](?=[a-z])", "", s)
    s = re.sub(r"^([ab])[- ](?=[a-z])", lambda m: ("alpha-" if m.group(1) == "a" else "beta-"), s)
    s = re.sub(r"[^a-z0-9']+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def rdkit_inchikey(smiles: str) -> str | None:
    if not smiles:
        return None
    try:
        from rdkit import Chem, RDLogger
        from rdkit.Chem import inchi
        RDLogger.DisableLog("rdApp.*")
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            return None
        return inchi.MolToInchiKey(mol)
    except Exception:
        return None


def repair_mojibake(s: str) -> str:
    return (s.replace("Ã\x9f", "β").replace("ÃŸ", "β")
            .replace("Ã¼", "ü").replace("Ã©", "é")
            .replace("Ã¤", "ä").replace("Ã¶", "ö").replace("Ã±", "ñ"))


def clean_candidate(p: str) -> str | None:
    p = repair_mojibake((p or "").strip(" .;"))
    low = p.lower().strip()
    if len(low) < 4 or not re.search(r"[a-z]", low):
        return None
    if low in GENERIC_TERMS or BAD_PREFIX.search(low):
        return None
    if re.fullmatch(r"[\d\W]+", low):
        return None
    if low.endswith("-") or low.startswith("-") or low.count(" ") > 7:
        return None
    return p


def clean_avpcd_names(text: str) -> list[str]:
    """Split an AVPCD 'Compounds' cell without breaking locants such as 2,4-."""
    parts = [p.strip(" .;") for p in re.split(r"[;]|,\s+", text or "") if p.strip(" .;")]
    out = []
    for p in parts:
        c = clean_candidate(p)
        if c:
            out.append(c)
    return out


# ------------------------------------------------------------------- AVMPNP
def fetch_avmpnp(refresh: bool) -> list[dict]:
    if AVMPNP_CSV.exists() and not refresh:
        text = AVMPNP_CSV.read_text(encoding="utf-8-sig")
    else:
        r = requests.get(AVMPNP_CSV_URL, headers=UA, timeout=TIMEOUT)
        r.raise_for_status()
        text = r.content.decode("utf-8-sig")
        AVMPNP_CSV.parent.mkdir(parents=True, exist_ok=True)
        AVMPNP_CSV.write_text(text, encoding="utf-8")
    return list(csv.DictReader(text.splitlines()))


def avmpnp_groups(records: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for r in records:
        key = (rdkit_inchikey(r.get("canonical_smiles_rdkit"))
               or (r.get("inchikey") or "").strip())
        if not key:
            key = "name:" + norm_name(r.get("compound"))
        groups.setdefault(key, []).append(r)
    out = []
    for key, rows in groups.items():
        first = rows[0]
        out.append({
            "key": key,
            "name": first["compound"].strip(),
            "smiles": first.get("canonical_smiles_rdkit") or first.get("smiles"),
            "inchikey": key if not key.startswith("name:") else None,
            "formula": first.get("molecular_formula") or None,
            "mw": _num(first.get("molar_mass_curated") or first.get("mw_rdkit")),
            "cas": first.get("cas") or None,
            "np_pathway": first.get("np_pathway") or None,
            "np_superclass": first.get("np_superclass") or None,
            "np_class": first.get("np_class") or None,
            "records": rows,
        })
    return out


# --------------------------------------------------------------------- AVPCD
def fetch_avpcd(refresh: bool) -> list[dict]:
    if AVPCD_RAW.exists() and not refresh:
        return json.loads(AVPCD_RAW.read_text(encoding="utf-8"))
    from bs4 import BeautifulSoup
    session = requests.Session()
    session.headers.update(UA)
    merged: dict[int, dict] = {}
    for cat, ep in AVPCD_CATEGORIES:
        payload = ({"column_name": "disease", "query": cat}
                   if ep == "fetchBrowse" else {})
        r = session.post(f"{AVPCD_BASE}/{ep}", data=payload, timeout=TIMEOUT)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        n = 0
        for tr in soup.find_all("tr"):
            tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(tds) < 5:
                continue
            m = re.search(r"AVPCD_ID_(\d+)", tds[0])
            if not m:
                continue
            rid = int(m.group(1))
            rec = merged.setdefault(rid, {
                "id": rid, "plant": tds[1], "family": tds[2], "local": tds[3],
                "compound_text": tds[4], "diseases": set(),
                "url": f"{AVPCD_BASE}/browsing/{rid}",
            })
            rec["diseases"].add(cat)
            n += 1
        print(f"  AVPCD {cat}: {n} plant rows (total {len(merged)})", flush=True)
        time.sleep(0.3)
    # Detail pages carry the site's own compound -> PubChem CID anchors:
    #   <a class="compound" data-cname="quercetin" data-cid="5280343">
    from html import unescape
    print(f"  AVPCD detail pages: {len(merged)} to fetch", flush=True)
    for i, (rid, rec) in enumerate(merged.items(), 1):
        try:
            d = session.get(f"{AVPCD_BASE}/browsing/{rid}", timeout=TIMEOUT)
            items = []
            for name, cid in re.findall(r'data-cname="([^"]*)"\s+data-cid="([^"]*)"', d.text):
                nm = repair_mojibake(unescape(name)).strip()
                if nm and cid and {"name": nm, "cid": cid} not in items:
                    items.append({"name": nm, "cid": cid})
            rec["compound_items"] = items
        except Exception:
            rec["compound_items"] = []
        if i % 25 == 0:
            print(f"  AVPCD detail {i}/{len(merged)}", flush=True)
        time.sleep(0.15)
    rows = [{**r, "diseases": sorted(r["diseases"])} for r in merged.values()]
    AVPCD_RAW.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def pubchem_lookup(name: str, session: requests.Session) -> dict | None:
    cleaned = norm_name(name)
    if len(cleaned) < 4:
        return None
    probes = [cleaned]
    if " " in cleaned:
        probes.append(cleaned.replace(" ", "-"))
    for probe in probes:
        url = ("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/"
               f"{quote(probe, safe='')}/property/Title,SMILES,ConnectivitySMILES,"
               "MolecularFormula,MolecularWeight,InChIKey/JSON")
        hit = _pubchem_probe(url, cleaned, session)
        if hit is not None:
            return hit
    return None


def _pubchem_probe(url: str, cleaned: str, session: requests.Session) -> dict | None:
    for attempt in range(3):
        try:
            r = session.get(url, headers=UA, timeout=25)
            if r.status_code in (429, 502, 503, 504):
                time.sleep(2.0 * (attempt + 1))
                continue
            if r.status_code != 200:
                return None
            props = (r.json().get("PropertyTable") or {}).get("Properties") or []
            if not props:
                return None
            p = props[0]
            title = str(p.get("Title") or "")
            a, b = set(cleaned.split()), set(norm_name(title).split())
            # Single-token names are a direct PubChem synonym lookup; PubChem often
            # returns a different preferred title (aromadendrin -> Dihydrokaempferol),
            # so only multi-token names need the token guard.
            if " " in cleaned and not (a & b or cleaned in norm_name(title)
                                       or norm_name(title) in cleaned):
                return None
            smiles = p.get("SMILES") or p.get("ConnectivitySMILES")
            return {
                "title": title,
                "smiles": smiles,
                "inchikey": p.get("InChIKey") or rdkit_inchikey(smiles),
                "pubchem_cid": str(p.get("CID") or "") or None,
                "formula": p.get("MolecularFormula"),
                "mw": _num(p.get("MolecularWeight")),
            }
        except Exception:
            time.sleep(1.0 * (attempt + 1))
    return None


def fetch_avpcd_cid_map(names: list[str], refresh: bool = False) -> dict:
    """AVPCD search-result links carry a PubChem CID: /plant/find/<plant>/<name>/<cid>.
    AVPCD itself stores no SMILES/structure image; the CID is the structure hop."""
    data = ({} if refresh or not AVPCD_CID_MAP.exists()
            else json.loads(AVPCD_CID_MAP.read_text(encoding="utf-8")))
    todo = [n for n in names if n.lower() not in data]
    print(f"  AVPCD CID map cached={len(names) - len(todo)} to-fetch={len(todo)}", flush=True)
    if not todo:
        return data
    session = requests.Session()
    session.headers.update(UA)
    for i, name in enumerate(todo, 1):
        cids: list[str] = []
        try:
            r = session.post(f"{AVPCD_BASE}/fetchData",
                             data={"column_name": "compound_name", "query": name,
                                   "compound": "true"},
                             timeout=TIMEOUT)
            for seg, cid in re.findall(r"/plant/find/\d+/([^/\"]+)/(\d+)", r.text):
                if norm_name(unquote(seg)) == norm_name(name) and cid not in cids:
                    cids.append(cid)
        except Exception:
            pass
        data[name.lower()] = {"name": name, "cids": cids}
        if i % 25 == 0:
            AVPCD_CID_MAP.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            print(f"  AVPCD cid {i}/{len(todo)}", flush=True)
        time.sleep(0.22)
    AVPCD_CID_MAP.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def pubchem_by_cid(cid: str, cache: dict, session: requests.Session) -> dict | None:
    if cid in cache:
        return cache[cid]
    url = ("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/"
           f"{quote(str(cid), safe='')}/property/Title,SMILES,ConnectivitySMILES,"
           "MolecularFormula,MolecularWeight,InChIKey/JSON")
    hit = _pubchem_probe(url, "", session)  # CID is authoritative: no name-token guard
    cache[cid] = hit
    time.sleep(0.30)
    return hit


def resolve_avpcd(rows: list[dict], refresh_cid: bool = False) -> tuple[dict, dict]:
    # group cleaned names -> plant records
    by_name: dict[str, dict] = {}
    for r in rows:
        for name in clean_avpcd_names(r.get("compound_text")):
            key = name.lower()
            entry = by_name.setdefault(key, {"name": name, "records": []})
            entry["records"].append(r)
    print(f"AVPCD cleaned name candidates: {len(by_name)}", flush=True)

    # Site-authored name -> CID anchors from the plant detail pages (authoritative).
    anchor_cids: dict[str, list[str]] = {}
    for r in rows:
        for it in r.get("compound_items") or []:
            cname = clean_candidate(it.get("name"))
            cid = str(it.get("cid") or "").strip()
            if not cname or not cid:
                continue
            bucket = anchor_cids.setdefault(norm_name(cname), [])
            if cid not in bucket:
                bucket.append(cid)
    anchor_names = {k for k in anchor_cids if k in {norm_name(e["name"]) for e in by_name.values()}}
    print(f"  AVPCD detail-page CID anchors: {len(anchor_cids)} names "
          f"({len(anchor_names)} match cleaned candidates)", flush=True)

    cid_map = fetch_avpcd_cid_map([e["name"] for e in by_name.values()], refresh=refresh_cid)
    cid_hits = sum(1 for v in cid_map.values() if v.get("cids"))
    print(f"  AVPCD names with a PubChem CID: {cid_hits}/{len(by_name)}", flush=True)

    props = (json.loads(AVPCD_CID_PROPS.read_text(encoding="utf-8"))
             if AVPCD_CID_PROPS.exists() else {})
    wanted = sorted({c for v in cid_map.values() for c in v.get("cids") or []}
                    | {c for v in anchor_cids.values() for c in v})
    todo_cids = [c for c in wanted if c not in props]
    print(f"  CID properties cached={len(wanted) - len(todo_cids)} to-fetch={len(todo_cids)}",
          flush=True)
    session = requests.Session()
    session.headers.update(UA)
    for i, cid in enumerate(todo_cids, 1):
        pubchem_by_cid(cid, props, session)
        if i % 25 == 0:
            AVPCD_CID_PROPS.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
            print(f"  cid {i}/{len(todo_cids)}", flush=True)
    if todo_cids:
        AVPCD_CID_PROPS.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")

    # name-lookup fallback cache (only for names without a usable CID)
    name_cache = (json.loads(AVPCD_PUBCHEM.read_text(encoding="utf-8"))
                  if AVPCD_PUBCHEM.exists() else {})
    resolved: dict[str, dict] = {}
    unresolved: list[dict] = []
    via_cid = via_name = 0
    for key, entry in by_name.items():
        hit = None
        method = None
        cids = list(anchor_cids.get(norm_name(entry["name"]), []))
        for c in cid_map.get(key, {}).get("cids") or []:
            if c not in cids:
                cids.append(c)
        for cid in cids:
            p = props.get(cid)
            if p and p.get("smiles"):
                hit = p
                method = "avpcd_cid"
                break
        if not hit:
            cached = name_cache.get(key)
            if cached is None:
                cached = pubchem_lookup(entry["name"], session)
                name_cache[key] = cached
                time.sleep(0.34)
            if cached and cached.get("smiles"):
                hit = cached
                method = "name_lookup"
        if not hit:
            unresolved.append({
                "name": entry["name"],
                "plants": len({r["id"] for r in entry["records"]}),
                "records": ";".join(r.get("compound_text", "")[:160] for r in entry["records"][:3]),
            })
            continue
        if method == "avpcd_cid":
            via_cid += 1
        else:
            via_name += 1
        ik = hit.get("inchikey") or rdkit_inchikey(hit["smiles"])
        gkey = ik or f"cid:{hit.get('pubchem_cid')}"
        g = resolved.setdefault(gkey, {
            "name": hit.get("title") or entry["name"],
            "smiles": hit["smiles"],
            "inchikey": ik,
            "pubchem_cid": hit.get("pubchem_cid"),
            "formula": hit.get("formula"),
            "mw": hit.get("mw"),
            "source_names": set(),
            "records": [],
        })
        g["source_names"].add(entry["name"])
        g["records"].extend(entry["records"])
    if name_cache:
        AVPCD_PUBCHEM.write_text(json.dumps(name_cache, ensure_ascii=False), encoding="utf-8")
    return resolved, {
        "candidates": len(by_name),
        "anchor_cid_names": len(anchor_cids),
        "anchor_matched_candidates": len(anchor_names),
        "cid_coverage": cid_hits,
        "via_avpcd_cid": via_cid,
        "via_name_lookup": via_name,
        "resolved": len(resolved),
        "unresolved": unresolved,
    }


# ---------------------------------------------------------------- PVDCDB read
def load_pvdcdb_general() -> tuple[list[dict], dict]:
    idx = json.loads((DATA / "pvdcdb_molecules.json").read_text(encoding="utf-8"))
    fields = idx["fields"]
    details = {}
    for i in range(N_SHARDS):
        shard = json.loads((DATA / "pvdcdb_mol_detail" / f"{i:02d}.json").read_text(encoding="utf-8"))
        details.update(shard)
    rows = []
    for r in idx["molecules"]:
        o = dict(zip(fields, r))
        if o["scope"] != "G":
            continue
        d = details.get(o["id"]) or {}
        o["detail"] = d
        ik = d.get("inchikey") or rdkit_inchikey(d.get("smiles"))
        o["_ik"] = ik
        rows.append(o)
    return rows, idx


# ----------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh-avmpnp", action="store_true")
    ap.add_argument("--refresh-avpcd", action="store_true")
    args = ap.parse_args()

    print("== PVDCDB general background ==")
    pvd, pvd_doc = load_pvdcdb_general()
    print(f"  {len(pvd)} rows")

    print("== avMpNp ==")
    avmpnp_records = fetch_avmpnp(args.refresh_avmpnp)
    avmpnp = avmpnp_groups(avmpnp_records)
    print(f"  {len(avmpnp_records)} records -> {len(avmpnp)} unique molecules")

    print("== AVPCD ==")
    avpcd_plants = fetch_avpcd(args.refresh_avpcd)
    avpcd, avpcd_stats = resolve_avpcd(avpcd_plants, refresh_cid=args.refresh_avpcd)
    print(f"  {len(avpcd_plants)} plant records -> {avpcd_stats['candidates']} names -> "
          f"{len(avpcd)} resolved molecules ({len(avpcd_stats['unresolved'])} unresolved)")

    # ---------------------------------------------------------------- merge
    by_ik: dict[str, dict] = {}
    by_cid: dict[str, dict] = {}
    by_name: dict[str, dict] = {}
    records: list[dict] = []
    overlap_rows: list[list] = []

    def add_index(rec):
        if rec.get("inchikey"):
            by_ik.setdefault(rec["inchikey"], rec)
        if rec.get("pubchem_cid"):
            by_cid.setdefault(str(rec["pubchem_cid"]), rec)
        by_name.setdefault(norm_name(rec["name"]), rec)

    for o in pvd:
        d = o["detail"]
        rec = {
            "id": o["id"], "name": o["name"], "sources": {"pvd"},
            "formula": o["formula"], "mw": o["mw"],
            "pubchem_cid": o["pubchem_cid"], "chembl_id": o["chembl_id"],
            "virus_count": o["virus_count"], "activity_rows": o["activity_rows"],
            "active_rows": o["active_rows"], "target_count": o["target_count"],
            "has_structure": bool(d.get("smiles")),
            "inchikey": o["_ik"], "smiles": d.get("smiles"),
            "cas": d.get("cas"), "natural_product": d.get("natural_product"),
            "molecule_class": d.get("molecule_class"),
            "descriptors": d.get("descriptors") or {},
            "targets": d.get("target_names") or [],
            "organisms": d.get("target_organisms") or [],
            "external_url": d.get("external_url"),
            "structure_download_url": d.get("structure_download_url"),
            "refs": [], "pvd_public_id": o["pvdcdb_public_id"],
        }
        records.append(rec)
        add_index(rec)

    def find(ik=None, cid=None, name=None):
        """Structure-first dedupe. Name fallback only targets rows with no InChIKey,
        so stereoisomers that share a name are not merged."""
        if ik and ik in by_ik:
            return by_ik[ik], "inchikey"
        if not ik:
            if cid and str(cid) in by_cid:
                return by_cid[str(cid)], "pubchem_cid"
            if name and norm_name(name) in by_name:
                rec = by_name[norm_name(name)]
                if not rec.get("inchikey"):
                    return rec, "name"
        return None, None

    avmpnp_overlap = 0
    for g in avmpnp:
        hit, how = find(ik=g["inchikey"], name=g["name"])
        refs = [{
            "source": "avMpNp",
            "record_id": str(r.get("record_id") or ""),
            "url": r.get("url"),
            "plant": r.get("plant_species") or None,
            "virus": r.get("virus") or None,
            "virus_family": r.get("virus_family") or None,
            "target": r.get("insilico_target_normalized") or r.get("insilico_target") or None,
            "binding_energy": r.get("binding_energy_kcal_mol") or None,
            "in_vitro": r.get("invitro_technique") or None,
            "in_vitro_concentration": r.get("invitro_concentration") or None,
        } for r in g["records"]]
        if hit:
            avmpnp_overlap += 1
            hit["sources"].add("avmpnp")
            hit["refs"].extend(refs)
            overlap_rows.append(["avMpNp", ",".join(sorted({r["record_id"] for r in refs})),
                                 g["name"], "duplicate", how, hit["id"], hit["name"]])
        else:
            rec = {
                "id": f"AVMPNP-{g['records'][0].get('record_id')}",
                "name": g["name"], "sources": {"avmpnp"},
                "formula": g["formula"], "mw": g["mw"],
                "pubchem_cid": None, "chembl_id": None,
                "virus_count": 0, "activity_rows": 0, "active_rows": 0,
                "target_count": 0, "has_structure": bool(g["smiles"]),
                "inchikey": g["inchikey"], "smiles": g["smiles"],
                "cas": g["cas"], "natural_product": "1",
                "descriptors": {"alogp": None, "tpsa": None, "hbd": None, "hba": None,
                                "rotb": None, "aromatic_rings": None, "heavy_atoms": None,
                                "qed": None, "np_likeness": None, "ro5_violations": None},
                "targets": sorted({r.get("insilico_target_normalized") or r.get("insilico_target")
                                   for r in g["records"] if r.get("insilico_target_normalized") or r.get("insilico_target")}),
                "organisms": sorted({r.get("virus_family") or r.get("virus")
                                     for r in g["records"] if r.get("virus_family") or r.get("virus")}),
                "external_url": None, "structure_download_url": None,
                "refs": refs, "pvd_public_id": None,
                "np_pathway": g["np_pathway"], "np_superclass": g["np_superclass"],
                "np_class": g["np_class"],
            }
            records.append(rec)
            add_index(rec)
            overlap_rows.append(["avMpNp", ",".join(sorted({r["record_id"] for r in refs})),
                                 g["name"], "new", "", "", ""])

    avpcd_overlap = 0
    for key, g in avpcd.items():
        hit, how = find(ik=g["inchikey"], cid=g.get("pubchem_cid"), name=g["name"])
        refs = [{
            "source": "AVPCD",
            "record_id": f"AVPCD_ID_{r['id']}",
            "url": r.get("url"),
            "plant": r.get("plant"),
            "family": r.get("family"),
            "local": r.get("local"),
            "diseases": r.get("diseases"),
            "source_name": next((n for n in g["source_names"] if n.lower() in (r.get("compound_text") or "").lower()), None),
        } for r in g["records"]]
        # merge duplicate plant refs
        uniq = {r["record_id"]: r for r in refs}
        refs = list(uniq.values())
        if hit:
            avpcd_overlap += 1
            hit["sources"].add("avpcd")
            hit["refs"].extend(refs)
            overlap_rows.append(["AVPCD", ",".join(sorted({r["record_id"] for r in refs})),
                                 g["name"], "duplicate", how, hit["id"], hit["name"]])
        else:
            rec = {
                "id": None,
                "name": g["name"], "sources": {"avpcd"},
                "formula": g["formula"], "mw": g["mw"],
                "pubchem_cid": g.get("pubchem_cid"), "chembl_id": None,
                "virus_count": 0, "activity_rows": 0, "active_rows": 0,
                "target_count": 0, "has_structure": bool(g["smiles"]),
                "inchikey": g["inchikey"], "smiles": g["smiles"],
                "cas": None, "natural_product": "1",
                "descriptors": {"alogp": None, "tpsa": None, "hbd": None, "hba": None,
                                "rotb": None, "aromatic_rings": None, "heavy_atoms": None,
                                "qed": None, "np_likeness": None, "ro5_violations": None},
                "targets": [], "organisms": [],
                "external_url": None, "structure_download_url": None,
                "refs": refs, "pvd_public_id": None,
            }
            records.append(rec)
            add_index(rec)
            overlap_rows.append(["AVPCD", ",".join(sorted({r["record_id"] for r in refs})),
                                 g["name"], "new", "", "", ""])

    # stable IDs for AVPCD-only rows
    avpcd_new = sorted([r for r in records if r["id"] is None],
                       key=lambda r: (r["name"] or "").lower())
    for i, rec in enumerate(avpcd_new, 1):
        rec["id"] = f"AVPCD-C{i:05d}"
    seen_ids = set()
    for i, rec in enumerate(records):
        if rec["id"] in seen_ids:
            rec["id"] = f"{rec['id']}-{i}"
        seen_ids.add(rec["id"])

    records.sort(key=lambda r: (0 if "pvd" in r["sources"] else 1, r["name"].lower()))
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    src_presence = Counter()
    by_primary = Counter()
    for r in records:
        for s in r["sources"]:
            src_presence[s] += 1
        by_primary["pvd" if "pvd" in r["sources"] else
                   "avmpnp" if "avmpnp" in r["sources"] else "avpcd"] += 1

    stats = {
        "total": len(records),
        "by_source": dict(src_presence),
        "primary_source": dict(by_primary),
        "with_structure": sum(1 for r in records if r["has_structure"]),
        "with_pubchem_cid": sum(1 for r in records if r["pubchem_cid"]),
        "with_chembl_id": sum(1 for r in records if r["chembl_id"]),
        "activity_rows_total": sum(r["activity_rows"] for r in records),
        "active_rows_total": sum(r["active_rows"] for r in records),
        "avmpnp": {"records": len(avmpnp_records), "unique": len(avmpnp),
                   "overlap": avmpnp_overlap, "new": len(avmpnp) - avmpnp_overlap},
        "avpcd": {"plant_records": len(avpcd_plants), **{k: v for k, v in avpcd_stats.items()
                                                          if k != "unresolved"},
                  "unresolved_count": len(avpcd_stats["unresolved"]),
                  "unique_resolved": len(avpcd), "overlap": avpcd_overlap,
                  "new": len(avpcd) - avpcd_overlap},
        "sources": {
            "pvd": "PVDCDB general antiviral background (24,595)",
            "avmpnp": "avMpNp — Antiviral Medicinal Plants and Natural Products DB (UFMG)",
            "avpcd": "AVPCD — Antiviral Phytochemical Database (name-resolved via PubChem)",
        },
    }

    # ------------------------------------------------------------- write
    fields = ["id", "name", "sources", "formula", "mw", "pubchem_cid", "chembl_id",
              "virus_count", "activity_rows", "active_rows", "target_count",
              "has_structure", "ref"]
    rows_out = []
    shards: dict[int, dict] = {i: {} for i in range(N_SHARDS)}
    for r in records:
        rows_out.append([
            r["id"], r["name"], ",".join(sorted(r["sources"])), r["formula"], r["mw"],
            r["pubchem_cid"], r["chembl_id"], r["virus_count"], r["activity_rows"],
            r["active_rows"], r["target_count"], 1 if r["has_structure"] else 0,
            r.get("pvd_public_id") or (r["refs"][0]["record_id"] if r["refs"] else None),
        ])
        n = int(re.sub(r"\D", "", r["id"]) or 0) % N_SHARDS
        shards[n][r["id"]] = {
            "smiles": r["smiles"], "inchikey": r["inchikey"], "cas": r["cas"],
            "natural_product": r["natural_product"],
            "molecule_class": r.get("molecule_class"),
            "np_pathway": r.get("np_pathway"),
            "np_superclass": r.get("np_superclass"),
            "np_class": r.get("np_class"),
            "descriptors": r["descriptors"], "targets": r["targets"],
            "organisms": r["organisms"], "external_url": r["external_url"],
            "structure_download_url": r["structure_download_url"],
            "refs": r["refs"],
        }

    doc = {
        "generated": generated,
        "source": {
            "name": "General antiviral compound layer (PVDCDB background + avMpNp + AVPCD)",
            "urls": [
                "https://dpai.ccnu.edu.cn/PVDCDB/#/small-molecules?type=molecule",
                "https://avmpnp.luar.dcc.ufmg.br/",
                "https://avpcd.habdsk.org/plant/",
            ],
            "note": ("Aggregated general antiviral chemistry. PVDCDB rows are the "
                     "general_antiviral_background subset (not plant-virus specific). "
                     "avMpNp contributes 209 InChIKey-unique molecules (217 records). "
                     "AVPCD contributes name-resolved phytochemicals from 323 plant "
                     "records, resolved through PubChem. Duplicates are merged by "
                     "InChIKey / PubChem CID / normalized name and kept as refs."),
        },
        "stats": stats,
        "fields": fields,
        "codes": {
            "sources": {"pvd": "PVDCDB general background", "avmpnp": "avMpNp",
                        "avpcd": "AVPCD"},
        },
        "detail_layout": {"dir": "general_antiviral_detail", "shards": N_SHARDS,
                          "key": "compound id numeric suffix % shards"},
        "compounds": rows_out,
    }
    DATA.mkdir(parents=True, exist_ok=True)
    OUT_INDEX.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    OUT_META.write_text(json.dumps({k: v for k, v in doc.items() if k != "compounds"},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    OUT_DETAIL.mkdir(parents=True, exist_ok=True)
    for i, bucket in shards.items():
        (OUT_DETAIL / f"{i:02d}.json").write_text(json.dumps(bucket, ensure_ascii=False),
                                                  encoding="utf-8")

    with OUT_OVERLAP.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["source", "source_ids", "source_name", "status", "match_type",
                    "matched_id", "matched_name"])
        w.writerows(overlap_rows)
    with OUT_UNRESOLVED.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["avpcd_name", "plant_records", "raw_context"])
        for u in sorted(avpcd_stats["unresolved"], key=lambda x: x["name"].lower()):
            w.writerow([u["name"], u["plants"], u["records"]])

    print(f"\nwrote {OUT_INDEX} ({len(records)} compounds, "
          f"{OUT_INDEX.stat().st_size / 1e6:.1f} MB)")
    print(f"wrote {OUT_DETAIL} ({N_SHARDS} shards)")
    print(f"wrote {OUT_OVERLAP} / {OUT_UNRESOLVED}")
    try:
        print(json.dumps(stats, ensure_ascii=False, indent=1))
    except UnicodeEncodeError:
        print(json.dumps(stats, ensure_ascii=True, indent=1))


if __name__ == "__main__":
    main()

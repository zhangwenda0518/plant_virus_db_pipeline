# -*- coding: utf-8 -*-
"""Build a de-duplicated "best model per protein" index for the 3D structure browser.

Input : src/tools/rvpsd_structures/webapp/data/structures_index.json  (merged 53,240 entries)
Output: src/tools/rvpsd_structures/webapp/data/structures_best.json
        src/tools/rvpsd_structures/webapp/data/best_selection_audit.tsv
        src/tools/rvpsd_structures/webapp/data/plddt_cache.json   (incremental cache)

Selection rules
---------------
1. Resolve every entry to a real local model file (RVPSD / VAD / AF3 / ESMFold2 /
   Modeller / AFDB / PDB).  Entries whose model file is absent are dropped.
2. Group entries by virus species + protein family (CP / RdRp / TGB1-3 / MP / Rep /
   polyprotein / ...).  Generic products ("hypothetical protein", in-house folds)
   stay one group per accession so unrelated ORFs are never merged.
3. Inside a group prefer full-length over domain slices, then rank by
   mean pLDDT + source reliability.  The best entry becomes the representative;
   all other entries stay in `variants` for traceability.
4. Emit the same schema as structures_index.json so the existing viewer keeps
   working, plus `variants`, `n_variants`, `src`, `url`, `fmt`, `full`, `coverage`.

Run:  python -I src/tools/rvpsd_structures/scripts/build_best_index.py
"""
from __future__ import annotations

import difflib
import hashlib
import json
import math
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

import gemmi

HERE = Path(__file__).resolve().parent
MOD = HERE.parent
WEB = MOD / "webapp"
DATA = WEB / "data"
ROOT = MOD.parent.parent.parent
SEL = ROOT / "src/tools/uniprot_structures"

INDEX_IN = DATA / "structures_index.json"
FULLATOM_MAP = DATA / "fullatom_map.json"
BEST_OUT = DATA / "structures_best.json"
AUDIT_OUT = DATA / "best_selection_audit.tsv"
CACHE_OUT = DATA / "plddt_cache.json"
SEQ_CACHE_OUT = DATA / "seq_cache.json"
FAA = ROOT / "data" / "site" / "Plant_Virus_proteins.faa"

# source reliability bonus (pLDDT is still the main term)
SOURCE_BONUS = {
    "PDB": 15.0,
    "AF3": 5.0,
    "VAD": 3.0,
    "RVPSD": 2.0,
    "AFDB": 2.0,
    "ESMFold2": -2.0,
    "Modeller": -20.0,
}
DEFAULT_PLDDT = {
    "PDB": 95.0,       # experimental, no pLDDT
    "Modeller": 45.0,  # homology, DOPE not comparable
    "AF3": 78.0,
    "VAD": 72.0,
    "RVPSD": 72.0,
    "AFDB": 78.0,
    "ESMFold2": 72.0,
}

GENERIC_PRODUCTS = {
    "", "hypothetical protein", "unknown protein", "unknown", "unnamed",
    "in house af3 self fold", "in-house af3 self-fold", "pdb experimental structure",
    "protein", "putative protein", "uncharacterized protein",
}

FAMILY_RULES = [
    ("TGB3", (r"triple gene block.*3", r"\btgb\s?3\b", r"\btgbp\s?3\b")),
    ("TGB2", (r"triple gene block.*2", r"\btgb\s?2\b", r"\btgbp\s?2\b")),
    ("TGB1", (r"triple gene block.*1", r"\btgb\s?1\b", r"\btgbp\s?1\b")),
    ("CP", (r"\bcoat protein\b", r"\bcapsid protein\b", r"\bmajor coat protein\b",
            r"\bcp\b", r"\bav1\b")),
    ("RdRp", (r"rna.?dependent rna polymerase", r"\brdrp\b", r"\bpolymerase\b",
              r"\breplicase\b", r"\bnib\b")),
    ("MP", (r"\bmovement protein\b", r"cell.to.cell movement", r"\bmp\b",
            r"\bbc1\b")),
    ("Rep", (r"replication.?associated protein", r"replication initiator",
             r"\brep\b", r"\bac1\b")),
    ("AC2", (r"\bac2\b", r"transcriptional activator", r"\btrap\b")),
    ("AC3", (r"\bac3\b", r"replication enhancer", r"\bren\b")),
    ("AC4", (r"\bac4\b",)),
    ("AV2", (r"\bav2\b",)),
    ("BV1", (r"\bbv1\b",)),
    ("polyprotein", (r"\bpolyprotein\b",)),
]
# families where one protein per species is expected -> ignore strain length drift
FAMILY_NO_LENGTH = {"CP", "RdRp", "TGB1", "TGB2", "TGB3", "MP", "Rep",
                    "AC2", "AC3", "AC4", "AV2", "BV1"}


def norm_product(s) -> str:
    s = str(s or "").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\b(putative|probable|hypothetical|the|viral)\b", " ", s)
    return " ".join(s.split())


def product_family(s) -> str | None:
    raw = str(s or "").lower()
    n = norm_product(s)
    for fam, pats in FAMILY_RULES:
        for pat in pats:
            if re.search(pat, raw) or re.search(pat, n):
                return fam
    return None


def canonical_product(s) -> str:
    """Collapse common synonyms of the same gene (p20 / 20-kDa protein / Hsp70h ...)."""
    raw = str(s or "").lower()
    n = norm_product(s)
    if "pipo" in n:
        return "pipo"
    if "heat shock protein 70" in n or "hsp 70" in n or "hsp70" in n:
        return "hsp70"
    if re.search(r"hc.?pro|helper component", n):
        return "hc-pro"
    if re.search(r"\b6k\s?1\b", n):
        return "6k1"
    if re.search(r"\b6k\s?2\b", n):
        return "6k2"
    if re.search(r"\bvpg\b", n):
        return "vpg"
    if re.search(r"\bnia\b|nuclear inclusion a", n):
        return "nia"
    if re.search(r"\bnib\b|nuclear inclusion b", n) or (
            "nuclear inclusion" in n and "core replicase" in n):
        return "nib"
    if "cylindrical inclusion" in n or "cilindrical inclusion" in n:
        return "ci"
    # p-number before generic "silencing suppressor": p20/p23 are distinct genes
    m = re.search(r"\bp\s?(\d{1,4})\b", n) or re.search(r"\b(\d{1,4})\s*(?:kda|kd)\b", n)
    if m:
        return f"p{int(m.group(1))}"
    if "silencing suppressor" in n or "silencing supressor" in n:
        return "rss"
    return n


def norm_species(name: str) -> str:
    """Merge strain/isolate/abbrev-qualified species names: 'X (isolate T36) (CTV)' -> 'X'."""
    s = re.sub(r"\s*\([^)]*\)", "", str(name or ""))
    return re.sub(r"\s+", " ", s).strip()


def is_slice(fas: str) -> bool:
    return ("_CDD_" in fas) or re.search(r"_map\d+", fas) is not None


def parse_rvpsd_len(fas: str):
    """Return (protein_len, start, end). Slices carry ..._<plen>_CDD_<id>_<s>_<e>."""
    m = re.search(r"_(\d+)_CDD_\d+_(\d+)_(\d+)$", fas)
    if m:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    m = re.search(r"_(\d+)$", fas)
    if m:
        return int(m.group(1)), None, None
    return None, None, None


def clean_url(path: str) -> str:
    return quote(path.replace("\\", "/"), safe="/._-")


def mean_ca_bfactor(path: Path):
    """Return (mean CA B-factor as 0-100 pLDDT, residue count)."""
    try:
        st = gemmi.read_structure(str(path))
        vals = []
        for model in st:
            for chain in model:
                for res in chain:
                    a = res.find_atom("CA", "*")
                    if a is not None:
                        vals.append(float(a.b_iso))
            break
        if not vals:
            return None, None
        v = sum(vals) / len(vals)
        if v <= 1.5:  # ESMFold stores pLDDT on 0-1 scale
            v *= 100.0
        return round(v, 1), len(vals)
    except Exception:
        return None, None


class PlddtCache:
    def __init__(self):
        self.data = {}
        if CACHE_OUT.exists():
            try:
                self.data = json.loads(CACHE_OUT.read_text(encoding="utf-8"))
            except Exception:
                self.data = {}
        self.dirty = False

    def get(self, path: Path):
        """Return (mean pLDDT, residue count)."""
        key = str(path)
        try:
            st = path.stat()
            sig = f"{st.st_size}:{int(st.st_mtime)}"
        except OSError:
            return None, None
        hit = self.data.get(key)
        if hit and hit.get("sig") == sig and hit.get("n") is not None:
            return hit.get("plddt"), hit.get("n")
        val, n = mean_ca_bfactor(path)
        self.data[key] = {"sig": sig, "plddt": val, "n": n}
        self.dirty = True
        return val, n

    def save(self):
        if self.dirty:
            CACHE_OUT.write_text(json.dumps(self.data, ensure_ascii=False),
                                 encoding="utf-8")


def load_fasta_seqs() -> dict:
    """protein_id / full lcl id -> sequence (29k CDS corpus)."""
    out = {}
    cur = None
    buf = []
    for line in open(FAA, encoding="utf-8"):
        if line.startswith(">"):
            if cur:
                out[cur] = "".join(buf)
            h = line[1:].strip()
            full = h.split()[0].replace("lcl|", "")
            m = re.search(r"protein_id=([^\]\s]+)", h)
            cur = m.group(1) if m else full
            out.setdefault(full, "")
            buf = []
        else:
            buf.append(line.strip())
    if cur:
        out[cur] = "".join(buf)
    return out


class SeqCache:
    """URL -> model sequence, cached by file size/mtime."""
    def __init__(self):
        self.data = {}
        if SEQ_CACHE_OUT.exists():
            try:
                self.data = json.loads(SEQ_CACHE_OUT.read_text(encoding="utf-8"))
            except Exception:
                self.data = {}
        self.dirty = False

    def get(self, path: Path):
        key = str(path)
        try:
            st = path.stat()
            sig = f"{st.st_size}:{int(st.st_mtime)}"
        except OSError:
            return ""
        hit = self.data.get(key)
        if hit and hit.get("sig") == sig:
            return hit.get("seq", "")
        try:
            stt = gemmi.read_structure(str(path))
            best = max(stt[0], key=lambda ch: sum(1 for r in ch if r.find_atom("CA", "*")))
            names = [r.name for r in best if r.find_atom("CA", "*")]
            seq = gemmi.one_letter_code(names) if names else ""
        except Exception:
            seq = ""
        self.data[key] = {"sig": sig, "seq": seq}
        self.dirty = True
        return seq

    def save(self):
        if self.dirty:
            SEQ_CACHE_OUT.write_text(json.dumps(self.data, ensure_ascii=False),
                                     encoding="utf-8")


def resolve(p: dict, cache: PlddtCache, fm: dict):
    """Resolve one JSON entry to a concrete model file + web URL. None if missing."""
    src = p.get("src") or "RVPSD"
    fas = str(p.get("fas") or "")
    acc = str(p.get("acc") or "")
    url = str(p.get("url") or "")
    # pipeline SELF/AF3 records often carry only the numeric CDS index as acc;
    # use the genome_prot_<id> form from fas for display / deep links
    if src in ("AF3", "SELF", "Modeller") and re.fullmatch(r"\d+", acc):
        acc = re.sub(r"^u_|_self$", "", fas) or acc

    def out(real_src, path: Path, web_url: str, fmt: str, full: bool,
            plen=None, coverage=None, plddt=None, parse_plddt=True):
        if not path.exists():
            return None
        nres = None
        if parse_plddt and (plddt is None or plen is None):
            parsed_plddt, nres = cache.get(path)
            if plddt is None:
                plddt = parsed_plddt
        return {
            "src": real_src, "path": str(path), "url": clean_url(web_url),
            "fmt": fmt, "full": full, "plen": plen or nres,
            "coverage": coverage, "plddt": plddt, "nres": nres,
            "fas": fas, "acc": acc,
            "product": p.get("product"), "host": p.get("host"),
        }

    if src == "RVPSD":
        plen, start, end = parse_rvpsd_len(fas)
        sl = is_slice(fas)
        coverage = 1.0
        if sl and plen and start and end:
            coverage = max(0.0, min(1.0, (end - start + 1) / plen))
        d = fm.get(fas)
        if d:
            path = WEB / d / f"{fas}.pdb"
            r = out("RVPSD", path, f"{d}/{fas}.pdb", "pdb", not sl,
                    plen, coverage, p.get("plddt"))
            if r:
                return r
        path = WEB / "structures" / f"{fas}.pdb"
        return out("RVPSD", path, f"structures/{fas}.pdb", "pdb", not sl,
                   plen, coverage, p.get("plddt"))

    if src == "VAD":
        path = WEB / "structures_vad" / f"{acc}.pdb"
        return out("VAD", path, f"structures_vad/{acc}.pdb", "pdb", True,
                   p.get("plen"), 1.0, p.get("plddt"))

    if src == "Modeller":
        # Modeller B-factors are NOT pLDDT; never parse them as confidence.
        path = SEL / "structures_homology" / f"{fas}.pdb"
        return out("Modeller", path, f"structures_homology/{fas}.pdb", "pdb",
                   True, p.get("plen"), 1.0, None, parse_plddt=False)

    if src == "AF3":
        p1 = SEL / "structures_selffold" / f"{fas}__{fas}_model.cif"
        if p1.exists():
            return out("AF3", p1, f"structures_selffold/{fas}__{fas}_model.cif",
                       "cif", True, p.get("plen"), 1.0, None)
        p2 = SEL / "structures_esmfold2" / f"{fas}.pdb"
        return out("ESMFold2", p2, f"structures_esmfold2/{fas}.pdb", "pdb",
                   True, p.get("plen"), 1.0, None)

    if src == "SELF":
        b = os.path.basename(url)
        path = SEL / "structures_selffold" / b
        return out("AF3", path, f"structures_selffold/{b}", "cif", True,
                   p.get("plen"), 1.0, None)

    if src == "AFDB":
        b = os.path.basename(url)
        path = SEL / "structures_alphafold" / b
        return out("AFDB", path, f"structures_alphafold/{b}", "cif", True,
                   p.get("plen"), 1.0, None)

    if src == "PDB":
        b = os.path.basename(url)
        path = SEL / "structures_pdb" / b
        return out("PDB", path, f"structures_pdb/{b}", "cif", True,
                   None, 1.0, None, parse_plddt=False)
    return None


def norm_acc(acc: str) -> str:
    """NP_042870.1_10 -> NP_042870.1 ; WP_036059437.1_2536 -> WP_036059437.1."""
    m = re.match(r"^(.+\.\d+)_\d+$", str(acc or ""))
    return m.group(1) if m else str(acc or "")


def pid_of(s: str) -> str:
    s = str(s or "")
    if "_prot_" in s:
        return re.sub(r"_\d+$", "", s.split("_prot_", 1)[1])
    return norm_acc(s)


def merge_groups_by_acc(groups: dict) -> dict:
    """Merge groups that share the same protein accession (same CDS annotated twice)."""
    parent = {k: k for k in groups}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    acc_to_group = defaultdict(list)
    for k, items in groups.items():
        for e in items:
            acc_to_group[(e["species"], norm_acc(e["acc"]))].append(k)
    for ks in acc_to_group.values():
        if len(ks) > 1:
            first = ks[0]
            for k in ks[1:]:
                union(first, k)

    merged = defaultdict(list)
    for k, items in groups.items():
        merged[find(k)].extend(items)
    return dict(merged)


def score_entry(e: dict) -> float:
    plddt = e["plddt"] if e["plddt"] is not None else DEFAULT_PLDDT.get(e["src"], 60.0)
    bonus = SOURCE_BONUS.get(e["src"], 0.0)
    cov = e["coverage"] if e["coverage"] is not None else (1.0 if e["full"] else 0.5)
    # full-length models are strongly preferred; a high-pLDDT slice is still a slice
    return plddt + bonus + (10.0 if e["full"] else 10.0 * cov)


def group_key(e: dict):
    species = e["species"]
    product = e.get("product")
    fam = product_family(product)
    plen = e.get("plen")
    if fam:
        if fam in FAMILY_NO_LENGTH:
            return (species, fam)
        bucket = int(round(plen / 50.0) * 50) if plen else None
        return (species, fam, bucket)
    n = norm_product(product)
    if n in GENERIC_PRODUCTS or not n:
        # placeholder "self-fold" entries have no product name; group by length
        # so strain copies of the same protein collapse instead of 1 group per acc
        if "self fold" in n and plen:
            return (species, "SELF_LEN", int(round(plen / 50.0) * 50))
        # never merge unrelated generic ORFs; keep one group per accession
        return (species, "ACC", e["acc"])
    canon = canonical_product(product)
    if canon:
        # canonical gene names (p20 / p65 / hsp70 / pipo ...) are one protein per species
        return (species, canon)
    bucket = int(round(plen / 50.0) * 50) if plen else None
    return (species, n, bucket)


def seq_hash(seq: str) -> str:
    return hashlib.sha1(seq.encode("ascii", "ignore")).hexdigest()[:16]


def _kmers(s: str, k: int = 5):
    return {s[i:i + k] for i in range(0, max(0, len(s) - k + 1))}


def _ident(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def assign_clusters90(groups: list) -> None:
    """Assign a 90%-identity cluster id within (species, family)."""
    by = defaultdict(list)
    for g in groups:
        by[(g["species"], g["family"])].append(g)
    for (_, fam), gs in by.items():
        seqs = [g for g in gs if g.get("seq")]
        reps = []
        repkm = []
        for g in sorted(seqs, key=lambda x: len(x["seq"]), reverse=True):
            s = g["seq"]
            ks = _kmers(s)
            hit = None
            for i, r in enumerate(reps):
                rs = r["seq"]
                if min(len(s), len(rs)) / max(len(s), len(rs)) < 0.85:
                    continue
                j = len(ks & repkm[i]) / max(1, len(ks | repkm[i]))
                if j < 0.45:
                    continue
                if _ident(s, rs) >= 0.90:
                    hit = r
                    break
            if hit is None:
                reps.append(g)
                repkm.append(ks)
                g["cluster90"] = f"{fam or 'NA'}:{len(reps)}"
            else:
                g["cluster90"] = hit["cluster90"]
        for g in gs:
            if not g.get("seq"):
                g["cluster90"] = f"ACC:{g['acc']}"


def main() -> int:
    t0 = time.time()
    idx = json.loads(INDEX_IN.read_text(encoding="utf-8"))
    fm = json.loads(FULLATOM_MAP.read_text(encoding="utf-8"))
    cache = PlddtCache()
    seq_cache = SeqCache()
    faa = load_fasta_seqs()

    entries = []
    dropped = Counter()
    dropped_species = defaultdict(lambda: {"n": 0, "src": Counter(), "family": ""})
    for si, sp in enumerate(idx["species"]):
        raw_species = sp.get("name") or ""
        species = norm_species(raw_species) or raw_species
        family = sp.get("family") or ""
        abbrev = sp.get("abbrev") or ""
        for p in sp.get("proteins", []):
            e = resolve(p, cache, fm)
            if e is None:
                src = p.get("src") or "RVPSD"
                dropped[src] += 1
                ds = dropped_species[species]
                ds["n"] += 1
                ds["src"][src] += 1
                ds["family"] = family or ds["family"]
                continue
            e.update(species=species, species_raw=raw_species,
                     species_order=si, family=family, abbrev=abbrev,
                     original_src=p.get("src") or "RVPSD")
            # sequence: FASTA first (pipeline CDS), model file only as fallback
            e["seq"] = ""
            if e["full"] and not is_slice(e["fas"]):
                s = (faa.get(norm_acc(e["acc"]))
                     or faa.get(e["fas"])
                     or faa.get(pid_of(e["fas"]))
                     or "")
                if len(s) < 3:
                    s = seq_cache.get(Path(e["path"]))
                e["seq"] = s
            entries.append(e)

    groups = defaultdict(list)
    for e in entries:
        groups[group_key(e)].append(e)
    groups = merge_groups_by_acc(groups)

    species_out = {}
    audit_rows = []
    n_partial = 0
    n_variants_total = 0
    for key, items in groups.items():
        species = key[0]
        # sort candidates: score desc, full-length first, then pLDDT
        items.sort(key=lambda e: (score_entry(e), e["full"], e["plddt"] or 0), reverse=True)
        best = items[0]
        if not best["full"]:
            n_partial += 1
        n_variants_total += len(items)
        # representative product: most common product among full-length entries
        full_products = [str(e.get("product") or "") for e in items if e["full"]]
        rep_product = Counter(full_products).most_common(1)[0][0] if full_products else str(best.get("product") or "")
        # representative length: prefer best plen, else median
        plens = [e["plen"] for e in items if e.get("plen")]
        rep_plen = best.get("plen") or (sorted(plens)[len(plens) // 2] if plens else None)

        variants = []
        seen = set()
        for e in items:
            k = (e["acc"], e["src"], e["url"])
            if k in seen:
                continue
            seen.add(k)
            variants.append({
                "acc": e["acc"], "src": e["src"], "plddt": e["plddt"],
                "url": e["url"], "fmt": e["fmt"], "full": e["full"],
                "coverage": round(e["coverage"], 3) if e["coverage"] is not None else None,
            })

        prot = {
            "fas": best["fas"], "acc": best["acc"], "product": rep_product,
            "plddt": best["plddt"], "host": best.get("host") or "",
            "src": best["src"], "url": best["url"], "fmt": best["fmt"],
            "plen": rep_plen, "full": best["full"],
            "coverage": round(best["coverage"], 3) if best["coverage"] is not None else None,
            "n_variants": len(variants), "variants": variants,
        }
        # keep the RVPSD-style fields the old viewer expects
        if best["src"] == "RVPSD":
            prot["plddt"] = best["plddt"]
        bucket = species_out.setdefault(species, {
            "name": species, "family": items[0]["family"],
            "abbrev": items[0]["abbrev"], "proteins": [], "_aliases": set(),
            "_families": Counter(), "_order": items[0].get("species_order", 10**9),
        })
        bucket["_order"] = min(bucket["_order"], items[0].get("species_order", 10**9))
        bucket["_aliases"].add(items[0].get("species_raw") or species)
        if items[0]["family"]:
            bucket["_families"][items[0]["family"]] += 1
        bucket["proteins"].append(prot)

        audit_rows.append({
            "species": species, "group": "|".join(str(x) for x in key[1:]),
            "product": rep_product, "plen": rep_plen,
            "n_variants": len(variants), "best_acc": best["acc"],
            "best_src": best["src"], "best_plddt": best["plddt"],
            "best_full": best["full"], "best_url": best["url"],
        })

    out_species = []
    for sp in species_out.values():
        sp["proteins"].sort(key=lambda p: (-(p["plddt"] or 0), p["product"]))
        sp["count"] = len(sp["proteins"])
        sp["aliases"] = sorted(sp.pop("_aliases"))
        fams = sp.pop("_families")
        if fams:
            sp["family"] = fams.most_common(1)[0][0]
        sp["_order"] = sp.pop("_order")
        out_species.append(sp)
    # keep the original plant-virus-first ordering instead of alphabetical
    out_species.sort(key=lambda s: (s["_order"], s["name"].lower()))
    for sp in out_species:
        sp.pop("_order", None)

    new_species_names = {s["name"] for s in out_species}
    dropped_rows = []
    for name, d in dropped_species.items():
        if name in new_species_names:
            continue
        dropped_rows.append({
            "species": name, "family": d["family"],
            "dropped_models": d["n"],
            "src": ",".join(f"{k}:{v}" for k, v in d["src"].most_common()),
        })
    dropped_rows.sort(key=lambda r: (-r["dropped_models"], r["species"]))
    with (DATA / "best_dropped_species.tsv").open("w", encoding="utf-8", newline="") as f:
        cols = ["species", "family", "dropped_models", "src"]
        f.write("\t".join(cols) + "\n")
        for r in dropped_rows:
            f.write("\t".join(str(r[c]) for c in cols) + "\n")

    out = {
        "source": idx.get("source", ""),
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "count_species": len(out_species),
        "count_proteins": sum(s["count"] for s in out_species),
        "count_entries": len(idx.get("proteins", [])) or sum(
            len(sp.get("proteins", [])) for sp in idx["species"]),
        "count_models": len(entries),
        "count_partial_groups": n_partial,
        "count_dropped": sum(dropped.values()),
        "count_dropped_species": len(dropped_rows),
        "dropped_by_src": dict(dropped),
        "selection": "full-length first, then mean pLDDT + source reliability; "
                     "domain slices only when no full-length model exists",
        "species": out_species,
    }
    BEST_OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")),
                        encoding="utf-8")
    with AUDIT_OUT.open("w", encoding="utf-8", newline="") as f:
        cols = ["species", "group", "product", "plen", "n_variants",
                "best_acc", "best_src", "best_plddt", "best_full", "best_url"]
        f.write("\t".join(cols) + "\n")
        for r in sorted(audit_rows, key=lambda x: (x["species"], x["group"])):
            f.write("\t".join(str(r[c]) for c in cols) + "\n")
    cache.save()

    print(f"entries resolved : {len(entries)} / {out['count_entries']}")
    print(f"dropped          : {out['count_dropped']} {out['dropped_by_src']}")
    print(f"groups (proteins): {out['count_proteins']}  species: {out['count_species']}")
    print(f"partial groups   : {n_partial}")
    print(f"best src counts  : {Counter(p['src'] for s in out_species for p in s['proteins']).most_common()}")
    print(f"elapsed          : {time.time()-t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

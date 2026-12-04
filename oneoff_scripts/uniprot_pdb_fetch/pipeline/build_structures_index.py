# -*- coding: utf-8 -*-
"""蛋白级结构总索引：UniProt 植物病毒蛋白 × {PDB 实验结构, AFDB 模型, RVPSD AF2 模型}。

桥接逻辑：RVPSD 文件名以 GenBank/ENA 蛋白 ID 开头（如 AZP55457.1_...），与 UniProt
accession 之间用 UniProt ID-mapping（UniProtKB_AC-ID -> EMBL-GenBank-DDBJ，即蛋白 ID）
建立映射，再与 14.rvpsd_structures 的 5 个 pull manifest 前缀匹配。

产出：MODULE/structures_index.tsv（每行一个蛋白，含三路结构可得性）
"""
import csv
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
from uniprot_structure_fetch import MODULE, log

RVPSD_WEBAPP = Path(__file__).resolve().parents[2] / "14.rvpsd_structures" / "webapp"
RVPSD_MANIFESTS = [
    ("fullatom", RVPSD_WEBAPP / "structures_fullatom" / "pull_manifest_fullatom.tsv"),
    ("candidates", RVPSD_WEBAPP / "structures_fullatom_candidates" / "pull_manifest_fullatom.tsv"),
    ("domains", RVPSD_WEBAPP / "structures_fullatom_domains" / "pull_manifest_fullatom.tsv"),
    ("vad", RVPSD_WEBAPP / "structures_vad" / "pull_manifest_vad.tsv"),
    ("vad_dimers", RVPSD_WEBAPP / "structures_vad_dimers" / "pull_manifest_vad.tsv"),
]
IDMAP_CACHE = MODULE / "_work_idmap_embl.tsv"


def http_post_form(url, fields, timeout=120):
    data = urlencode(fields).encode()
    req = Request(url, data=data, headers={
        "User-Agent": "plant_virus_db_pipeline/1.0",
        "Content-Type": "application/x-www-form-urlencoded"})
    with urlopen(req, timeout=timeout) as r:
        return r.headers, r.read(), r.geturl()


def uniprot_protein_ids(accs):
    """accession -> [EMBL ProteinId]。来源：UniProt REST JSON 流的 EMBL 交叉引用
    （properties key=ProteinId）。老条目（pre-1990）无 ProteinId，天然缺失。
    公开 idmapping 服务对 to=EMBL-GenBank-DDBJ 实际返回空，不可用（2026-10-01 实测）。"""
    if IDMAP_CACHE.exists():
        pairs = list(csv.reader(open(IDMAP_CACHE, encoding="utf-8"), delimiter="\t"))
        if pairs and pairs[0] == ["accession", "protein_id"]:
            log(f"idmap cache: {len(pairs)-1} pairs")
            return pairs[1:]
    url = ("https://rest.uniprot.org/uniprotkb/stream?query=%28taxonomy_id%3A10239%29"
           "%20AND%20virus_host_id%3A33090&format=json&fields=accession%2Cxref_embl")
    pairs = []
    with urlopen(Request(url, headers={"User-Agent": "plant_virus_db_pipeline/1.0"}), timeout=900) as r:
        data = json.load(r)
    for e in data.get("results", []):
        acc = e.get("primaryAccession", "")
        for x in e.get("uniProtKBCrossReferences", []):
            if x.get("database") == "EMBL":
                for p in x.get("properties", []):
                    if p.get("key") == "ProteinId" and p.get("value", "").strip("-"):
                        pairs.append([acc, p["value"]])
    with open(IDMAP_CACHE, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["accession", "protein_id"]); w.writerows(pairs)
    log(f"protein-id map: {len(pairs)} pairs from {len(set(a for a,_ in pairs))} accessions")
    return pairs


def load_rvpsd_files():
    """protein_id 前缀 -> (batch, 相对路径)。成功 = ok(...) / skip-exists；
    miss(...)/absent 视为未获取。"""
    out = {}
    for batch, mp in RVPSD_MANIFESTS:
        if not mp.exists():
            log(f"warn: missing manifest {mp}")
            continue
        n = 0
        for r in csv.DictReader(open(mp, encoding="utf-8"), delimiter="\t"):
            st = r.get("status", "").lower()
            if not (st.startswith("ok") or st == "skip-exists"):
                continue
            out[r["accession"]] = (batch, r["file"])
            n += 1
        log(f"rvpsd {batch}: {n} files")
    return out


def main():
    rows = list(csv.DictReader(open(MODULE / "plant_virus_uniprot_full.tsv", encoding="utf-8"), delimiter="\t"))
    accs = [r["Entry"] for r in rows]
    pairs = uniprot_protein_ids(accs)
    acc2pids = {}
    for a, p in pairs:
        acc2pids.setdefault(a, []).append(p)
    rvpsd = load_rvpsd_files()

    acc2pdb = {}
    for r in csv.DictReader(open(MODULE / "pdb_links.tsv", encoding="utf-8"), delimiter="\t"):
        acc2pdb.setdefault(r["accession"], set()).add(r["pdb_id"])
    n_sifts_only = set()
    for r in csv.DictReader(open(MODULE / "pdb_links_sifts.tsv", encoding="utf-8"), delimiter="\t"):
        got = acc2pdb.setdefault(r["accession"], set())
        if r["pdb"] not in got:
            got.add(r["pdb"]); n_sifts_only.add(r["accession"])

    af_hit = {}
    for r in csv.DictReader(open(MODULE / "structures_alphafold" / "pull_manifest_afdb.tsv",
                                 encoding="utf-8"), delimiter="\t"):
        if r["status"] == "hit":
            af_hit[r["accession"]] = f"AF-{r['accession']}-F1_model.cif"

    out = []
    for r in rows:
        a = r["Entry"]
        pids = acc2pids.get(a, [])
        rv = ""
        rv_batch = ""
        for pid in pids:
            if pid in rvpsd:
                rv_batch, rv = rvpsd[pid]
                break
            base = pid.split(".")[0]
            for k, v in rvpsd.items():
                if k.split(".")[0] == base:
                    rv_batch, rv = v
                    break
            if rv:
                break
        pdb_ids = ";".join(sorted(acc2pdb.get(a, ())))
        sources = []
        if pdb_ids: sources.append("PDB")
        if a in af_hit: sources.append("AFDB")
        if rv: sources.append("RVPSD")
        out.append({
            "accession": a, "entry": r["Entry Name"], "reviewed": r["Reviewed"],
            "organism": r["Organism"], "length": r["Length"],
            "protein_ids": ";".join(pids),
            "pdb_ids": pdb_ids, "afdb_model": af_hit.get(a, ""),
            "rvpsd_model": rv, "rvpsd_batch": rv_batch,
            "sources": ",".join(sources),
        })
    with open(MODULE / "structures_index.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]), delimiter="\t")
        w.writeheader(); w.writerows(out)

    import collections
    c = collections.Counter(o["sources"] for o in out)
    log(f"index written: {len(out)} proteins; coverage:")
    for k, v in c.most_common():
        log(f"  {k or 'NONE'}: {v}")
    log(f"proteins with >=1 structure: {sum(1 for o in out if o['sources'])}/{len(out)}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/build_assertions.py

从现有数据源抽取“候选断言”，输出统一的 TSV，供人工/LLM 复核后并入主库。

这不是直接改主库，而是生成 staging 层：
  out/assertions/assertions_host.tsv
  out/assertions/assertions_vector.tsv
  out/assertions/assertions_detection.tsv
  out/assertions/assertions_resistance.tsv
  out/assertions/assertions_management.tsv
  out/assertions/assertion_summary.json

数据源：
  data/site/species_crosswalk.tsv                 物种基表 + 别名
  data/site/Plant_Virus_Full.Info.tsv             序列记录里的 Host/Geo/Date
  data/site/host_analysis/virus_host_range.tsv    宿主范围聚合表（注意列名错位）
  data/site/primers/primer_reference.tsv          引物
  src/tools/plant_insect/virus_vector_merged.json         病毒-媒介-宿主
  src/knowledge/rag/databases/dpv_md/*.md           DPV 条目正文
  src/knowledge/literature_tracker/web/data/data.json         AI 结构化文献

用法：
  python src/tools/coverage_audit/supplement/build_assertions.py
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
DATA = ROOT / "data" / "site"
OUT = ROOT / "src/tools/coverage_audit" / "out" / "assertions"
OUT.mkdir(parents=True, exist_ok=True)

PAREN_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")
DETECTION_KEYWORDS = [
    ("ELISA", r"\b(?:DAS[- ]?)?ELISA\b"),
    ("RT-PCR", r"\bRT[- ]?PCR\b"),
    ("qPCR", r"\b(?:RT[- ]?)?qPCR\b|real[- ]time PCR|quantitative PCR"),
    ("multiplex PCR", r"\bmultiplex (?:RT[- ]?)?PCR\b"),
    ("RPA", r"\b(?:RT[- ]?)?RPA\b|recombinase polymerase amplification"),
    ("LAMP", r"\b(?:RT[- ]?)?LAMP\b|loop[- ]mediated isothermal amplification"),
    ("HTS", r"\bHTS\b|high[- ]throughput sequencing|next[- ]generation sequencing"),
    ("digital PCR", r"\bdigital PCR\b|ddPCR"),
    ("lateral flow", r"lateral flow|immunochromatograph"),
    ("CRISPR detection", r"\bDETECTR\b|\bSHERLOCK\b|CRISPR[- ]based detect"),
    ("dot blot", r"dot[- ]blot|tissue print"),
    ("hybridization", r"hybridi[sz]ation"),
    ("microarray", r"microarray"),
    ("immunocapture", r"immunocapture"),
    ("biological indexing", r"biological indexing|indicator plant"),
]


def norm_name(s: str) -> str:
    s = (s or "").strip()
    s = PAREN_RE.sub(" ", s)
    s = s.replace("’", "'").replace("–", "-").replace("—", "-")
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def split_multi(s: str) -> list[str]:
    out = []
    for part in re.split(r"[;；,，、/|]", s or ""):
        for token in re.split(r"\s+(?:and|&)\s+|和", part):
            token = token.strip()
            if token:
                out.append(token)
    return out


def read_tsv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def write_tsv(path: Path, cols: list[str], rows: list[dict]):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"[write] {path} ({len(rows)} rows)")


def build_aliases():
    species = {}
    for row in read_tsv(DATA / "species_crosswalk.tsv"):
        sp = (row.get("ictv_name") or "").strip()
        if not sp:
            continue
        species.setdefault(sp, {
            "taxids": set(), "names": set(), "family": "", "genus": "",
        })
        for t in split_multi(row.get("taxids", "")):
            if t:
                species[sp]["taxids"].add(t)
        for n in split_multi(row.get("ncbi_names", "")):
            if n:
                species[sp]["names"].add(n)

    alias = {}

    def add(name, ictv):
        n = norm_name(name)
        if n and ictv in species:
            alias.setdefault(n, ictv)

    for sp, d in species.items():
        add(sp, sp)
        for n in d["names"]:
            add(n, sp)

    nm = DATA / "name_mapping.tsv"
    if nm.exists():
        for row in read_tsv(nm):
            ictv = (row.get("ICTV_Name") or "").strip()
            if ictv not in species:
                continue
            for k in ("Lookup_Key", "Common_Name", "Abbreviation"):
                add(row.get(k, ""), ictv)

    return species, alias


def resolve(alias, name):
    return alias.get(norm_name(name), "")


def ref_sample(accessions, limit=3):
    out = []
    for a in accessions:
        if a and a not in out:
            out.append(a)
        if len(out) >= limit:
            break
    return ";".join(out)


def main():
    species, alias = build_aliases()
    print(f"[base] species={len(species)} aliases={len(alias)}")

    host_rows = []
    vector_rows = []
    detection_rows = []
    resistance_rows = []
    management_rows = []

    # ------------------------------------------------------------------
    # 1. host assertions from full sequence metadata
    # ------------------------------------------------------------------
    host_agg = defaultdict(lambda: {"n": 0, "accs": [], "countries": set()})
    for row in read_tsv(DATA / "Plant_Virus_Full.Info.tsv"):
        sp = resolve(alias, row.get("Species_ICTV", ""))
        if not sp:
            sp = resolve(alias, row.get("Species_NCBI", ""))
        if not sp:
            continue
        host = (row.get("Host") or "").strip()
        if not host:
            continue
        key = (sp, host)
        host_agg[key]["n"] += 1
        host_agg[key]["accs"].append(row.get("Accession", ""))
        geo = (row.get("Geo_Location") or "").strip()
        if geo:
            host_agg[key]["countries"].add(re.split(r"[:;,]", geo)[0].strip())

    for (sp, host), d in host_agg.items():
        host_rows.append({
            "species": sp,
            "host": host,
            "evidence_type": "sequence_record",
            "source": "GenBank",
            "reference": ref_sample(d["accs"]),
            "detail": f"n_records={d['n']}; countries={';'.join(sorted(d['countries']))[:120]}",
        })
    print(f"[host] sequence_record={len(host_rows)}")

    # ------------------------------------------------------------------
    # 2. host assertions from aggregated host range table
    #    note: current file has a shifted header:
    #    Host_Range = numeric count, Num_Hosts/Host_List = host list
    # ------------------------------------------------------------------
    n_host_range = 0
    for row in read_tsv(DATA / "host_analysis" / "virus_host_range.tsv"):
        sp = resolve(alias, row.get("Species", ""))
        if not sp:
            continue
        hosts = split_multi(row.get("Host_List") or row.get("Num_Hosts") or "")
        for host in hosts:
            host_rows.append({
                "species": sp,
                "host": host,
                "evidence_type": "aggregated_metadata",
                "source": "virus_host_range.tsv",
                "reference": "",
                "detail": f"host_range_count={row.get('Host_Range', '')}",
            })
            n_host_range += 1
    print(f"[host] aggregated_metadata={n_host_range}")

    # ------------------------------------------------------------------
    # 3. DPV full-text sections as review_text assertions
    # ------------------------------------------------------------------
    dpv_dir = ROOT / "src/knowledge/rag" / "databases" / "dpv_md"

    def parse_sections(text):
        secs = {}
        cur = ""
        for line in text.splitlines():
            m = re.match(r"^#{2,6}\s+(.*)$", line)
            if m:
                cur = m.group(1).strip()
                secs[cur] = []
            elif cur:
                secs[cur].append(line)
        return {k: "\n".join(v).strip() for k, v in secs.items()}

    n_dpv = 0
    if dpv_dir.is_dir():
        for path in sorted(dpv_dir.glob("*.md")):
            text = path.read_text(encoding="utf-8", errors="replace")
            m_species = re.search(r"Species:\s*([^|\n]+)", text[:12000])
            common = (m_species.group(1).strip() if m_species else path.stem.replace("_", " "))
            sp = resolve(alias, common)
            if not sp:
                continue
            secs = parse_sections(text)
            for sec_name, content in secs.items():
                low = sec_name.lower()
                if not content:
                    continue
                if "host" in low and ("symptom" in low or "range" in low):
                    host_rows.append({
                        "species": sp,
                        "host": "",  # free text; needs curation
                        "evidence_type": "review_text",
                        "source": "DPV",
                        "reference": path.name,
                        "detail": content[:2000],
                    })
                    n_dpv += 1
                elif "transmission" in low and "vector" in low:
                    vector_rows.append({
                        "species": sp,
                        "vector": "",
                        "host": "",
                        "transmission_mode": "",
                        "evidence_type": "review_text",
                        "source": "DPV",
                        "reference": path.name,
                        "detail": content[:2000],
                    })
                    n_dpv += 1
                elif "serolog" in low or "detection" in low:
                    detection_rows.append({
                        "species": sp,
                        "method": "",
                        "target": "",
                        "evidence_type": "review_text",
                        "source": "DPV",
                        "reference": path.name,
                        "detail": content[:1500],
                    })
                    n_dpv += 1
    print(f"[DPV] review_text rows={n_dpv}")

    # ------------------------------------------------------------------
    # 4. vector assertions from merged vector DB
    # ------------------------------------------------------------------
    n_vec = 0
    vpath = ROOT / "src/tools/plant_insect" / "virus_vector_merged.json"
    if vpath.exists():
        vdoc = json.loads(vpath.read_text(encoding="utf-8"))
        for v in vdoc.get("viruses", []):
            sp = resolve(alias, v.get("ictv_name", ""))
            if not sp:
                sp = resolve(alias, v.get("canonical_name", ""))
            if not sp:
                continue
            for rel in v.get("relationships") or []:
                vector_rows.append({
                    "species": sp,
                    "vector": rel.get("vector", ""),
                    "host": rel.get("host", ""),
                    "transmission_mode": rel.get("transmission_mode", ""),
                    "evidence_type": "curated_relationship",
                    "source": "VH/WUR merged",
                    "reference": ";".join(x for x in [
                        rel.get("doi_insect", ""), rel.get("doi_transmission", "")
                    ] if x),
                    "detail": rel.get("transmission_category", ""),
                })
                n_vec += 1
            wur = v.get("wur") or {}
            if wur and not v.get("relationships"):
                vector_rows.append({
                    "species": sp,
                    "vector": "",
                    "host": "",
                    "transmission_mode": "",
                    "evidence_type": "review_record",
                    "source": "WUR",
                    "reference": "",
                    "detail": (
                        f"vector_categories={';'.join(v.get('vector_categories') or [])}; "
                        f"notes={wur.get('transmission_notes', '')[:800]}"
                    ),
                })
                n_vec += 1
    print(f"[vector] rows={n_vec}")

    # ------------------------------------------------------------------
    # 5. literature assertions: host, vector, detection, resistance, management
    # ------------------------------------------------------------------
    lit_path = ROOT / "src/knowledge/literature_tracker" / "web" / "data" / "data.json"
    n_lit = 0
    if lit_path.exists():
        papers = json.loads(lit_path.read_text(encoding="utf-8"))
        for p in papers:
            if not isinstance(p, dict):
                continue
            raw = p.get("virus_name") or ""
            matched = set()
            for token in split_multi(raw):
                sp = resolve(alias, token)
                if sp:
                    matched.add(sp)
            if not matched:
                sp = resolve(alias, raw)
                if sp:
                    matched.add(sp)
            if not matched:
                continue
            pmid = str(p.get("pmid") or "")
            doi = str(p.get("doi") or "")
            ref = pmid or doi
            title = (p.get("title") or "")[:200]
            text = " ".join(str(p.get(k) or "") for k in
                            ("title", "abstract", "methods", "results"))
            for sp in matched:
                # host
                for host in split_multi(p.get("host_plant") or ""):
                    host_rows.append({
                        "species": sp, "host": host,
                        "evidence_type": "literature",
                        "source": "literature_tracker",
                        "reference": ref,
                        "detail": title,
                    })
                # vector
                for vec in split_multi(p.get("vector") or ""):
                    vector_rows.append({
                        "species": sp, "vector": vec, "host": "",
                        "transmission_mode": str(p.get("transmission_mode") or ""),
                        "evidence_type": "literature",
                        "source": "literature_tracker",
                        "reference": ref,
                        "detail": title,
                    })
                # detection
                seen = set()
                for method, pat in DETECTION_KEYWORDS:
                    if re.search(pat, text, flags=re.I) and method not in seen:
                        seen.add(method)
                        detection_rows.append({
                            "species": sp, "method": method, "target": "",
                            "evidence_type": "literature_text",
                            "source": "literature_tracker",
                            "reference": ref,
                            "detail": title,
                        })
                # resistance
                for gene in split_multi(p.get("resistance_gene") or ""):
                    resistance_rows.append({
                        "species": sp, "gene": gene,
                        "mechanism": str(p.get("resistance_mechanism") or ""),
                        "evidence_type": "literature",
                        "source": "literature_tracker",
                        "reference": ref,
                        "detail": title,
                    })
                # management
                for strategy in split_multi(p.get("control_strategy") or ""):
                    management_rows.append({
                        "species": sp, "strategy": strategy,
                        "detail": str(p.get("application_advantage") or "")[:400],
                        "evidence_type": "literature",
                        "source": "literature_tracker",
                        "reference": ref,
                    })
                n_lit += 1
    print(f"[literature] species-paper links={n_lit}")

    # ------------------------------------------------------------------
    # 6. primer / assay assertions
    # ------------------------------------------------------------------
    n_prim = 0
    for row in read_tsv(DATA / "primers" / "primer_reference.tsv"):
        sp = resolve(alias, row.get("Species", ""))
        if not sp:
            continue
        detection_rows.append({
            "species": sp,
            "method": (row.get("Type") or "").strip(),
            "target": (row.get("Segment") or "").strip(),
            "evidence_type": "in_silico_design",
            "source": "primer_reference.tsv",
            "reference": (row.get("Pair_ID") or "").strip(),
            "detail": (
                f"product={row.get('Product', '')}; "
                f"fwd={row.get('Fwd_Seq', '')}; rev={row.get('Rev_Seq', '')}; "
                f"probe={row.get('Probe_Seq', '')}"
            ),
        })
        n_prim += 1
    print(f"[detection] primers={n_prim}")

    # ------------------------------------------------------------------
    # 7. write outputs
    # ------------------------------------------------------------------
    write_tsv(OUT / "assertions_host.tsv",
              ["species", "host", "evidence_type", "source", "reference", "detail"],
              host_rows)
    write_tsv(OUT / "assertions_vector.tsv",
              ["species", "vector", "host", "transmission_mode", "evidence_type",
               "source", "reference", "detail"],
              vector_rows)
    write_tsv(OUT / "assertions_detection.tsv",
              ["species", "method", "target", "evidence_type", "source",
               "reference", "detail"],
              detection_rows)
    write_tsv(OUT / "assertions_resistance.tsv",
              ["species", "gene", "mechanism", "evidence_type", "source",
               "reference", "detail"],
              resistance_rows)
    write_tsv(OUT / "assertions_management.tsv",
              ["species", "strategy", "detail", "evidence_type", "source", "reference"],
              management_rows)

    # summary
    def by_source(rows):
        c = Counter((r["source"], r["evidence_type"]) for r in rows)
        return [{"source": k[0], "evidence_type": k[1], "rows": v}
                for k, v in c.most_common()]

    summary = {
        "species_base": len(species),
        "host": {"rows": len(host_rows), "by_source": by_source(host_rows),
                 "species": len({r["species"] for r in host_rows})},
        "vector": {"rows": len(vector_rows), "by_source": by_source(vector_rows),
                   "species": len({r["species"] for r in vector_rows})},
        "detection": {"rows": len(detection_rows), "by_source": by_source(detection_rows),
                      "species": len({r["species"] for r in detection_rows})},
        "resistance": {"rows": len(resistance_rows), "by_source": by_source(resistance_rows),
                       "species": len({r["species"] for r in resistance_rows})},
        "management": {"rows": len(management_rows), "by_source": by_source(management_rows),
                       "species": len({r["species"] for r in management_rows})},
    }
    (OUT / "assertion_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[write] {OUT / 'assertion_summary.json'}")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

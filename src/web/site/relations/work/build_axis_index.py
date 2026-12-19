# -*- coding: utf-8 -*-
"""Compact four-axis index for the Relations browser.

GenBank is primary for virus and host; the merged literature index
(relation_evidence.json) is the supplement.  Vectors and transmission modes
exist only in the literature, so their counts come entirely from the merged
index.

Output: data/site/relation_axis_index.json
  viruses [[name, family, genbank_hosts, genbank_seqs, lit_records, lit_hosts, lit_vectors, lit_dois]]
  hosts   [[name, family, group, genbank_viruses, genbank_seqs, lit_records, lit_viruses, lit_vectors, lit_dois]]
  vectors [[name, order, family, records, viruses, hosts, dois, persistence|mechanism|route]]
  modes   {persistence: [[label, records, viruses, vectors, hosts, dois]], ...}
"""
from __future__ import annotations

import datetime as _dt
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3].parent.parent
PAIRS = ROOT / "src/web/site" / "association" / "associations.json"
FULL = ROOT / "data" / "site" / "virus_host_full.json"
HOST_TREE = ROOT / "data" / "site" / "host_tree.json"
EVIDENCE = ROOT / "data" / "site" / "relation_evidence.json"
PROFILE = ROOT / "data" / "site" / "virus_profile_compact.json"
DASH = ROOT / "data" / "site" / "dashboard_stats.json"
OUT = ROOT / "data" / "site" / "relation_axis_index.json"


def main() -> None:
    assoc = json.loads(PAIRS.read_text(encoding="utf-8"))
    # Layer size, not the host-resolved subset: associations.json counts only
    # rows that produced a pair, which reads as a data loss next to the 213k
    # headline elsewhere on the site.
    try:
        LAYER_SEQS = json.loads(DASH.read_text(encoding="utf-8"))["full"]["kpis"]["sequences"]
    except Exception:
        LAYER_SEQS = assoc.get("meta", {}).get("stats", {}).get("sequences", 0)
    full = json.loads(FULL.read_text(encoding="utf-8"))
    tree = json.loads(HOST_TREE.read_text(encoding="utf-8"))
    ev = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    vp = json.loads(PROFILE.read_text(encoding="utf-8"))

    # GenBank host layer = the plant-host pairs used by the host tree
    # (15,657 links incl. the curated host-range supplement; 14,559 are pure
    # GenBank).  Using the full layer keeps this page's counts identical to
    # /relations/hosts/ instead of introducing a second "GenBank" number.
    htax = full.get("htax") or {}
    v_gh = defaultdict(set)
    v_gs = defaultdict(int)
    h_gv = defaultdict(set)
    h_gs = defaultdict(int)
    plant_pairs = 0
    plant_seqs = 0
    for virus, host, seqs, _flag in full.get("pairs") or []:
        if (htax.get(host) or [""])[0] != "Plant":
            continue
        plant_pairs += 1
        plant_seqs += int(seqs or 0)
        v_gh[virus].add(host)
        v_gs[virus] += int(seqs or 0)
        h_gv[host].add(virus)
        h_gs[host] += int(seqs or 0)

    host_meta = {}
    for group in tree.get("groups") or []:
        gname = group.get("name") or ""
        for child in group.get("children") or []:
            cname = child.get("name") or ""
            if child.get("children"):
                for fam in child["children"]:
                    for h in fam.get("hosts") or []:
                        host_meta[h.get("name")] = {
                            "fam": h.get("family") or "",
                            "grp": gname + (" · " + cname if cname else ""),
                            "cat": cname,
                            "order": h.get("order") or "",
                            "genus": h.get("genus") or "",
                        }
            else:
                for h in child.get("hosts") or []:
                    host_meta[h.get("name")] = {
                        "fam": h.get("family") or "",
                        "grp": gname,
                        "cat": "",
                        "order": h.get("order") or "",
                        "genus": h.get("genus") or "",
                    }

    ev_v = ev.get("viruses") or {}
    ev_h = ev.get("hosts") or {}
    vp_v = vp.get("v") or {}

    viruses = []
    for name, hosts in v_gh.items():
        e = ev_v.get(name) or {}
        prof = vp_v.get(name) or {}
        fam = prof.get("f") or ""
        genus = prof.get("g") or ""
        viruses.append([name, fam, genus, len(hosts), v_gs[name],
                        e.get("n", 0), e.get("nh", 0), e.get("nvec", 0), e.get("nd", 0)])
    viruses.sort(key=lambda x: (-x[4], x[0]))

    hosts = []
    for name in h_gv:
        e = ev_h.get(name) or {}
        m = host_meta.get(name) or {}
        grp = m.get("grp") or ""
        hosts.append([name, m.get("fam") or "", grp, len(h_gv[name]), h_gs[name],
                      e.get("n", 0), e.get("nv", 0), e.get("nvec", 0), e.get("nd", 0),
                      m.get("order") or "", m.get("genus") or ""])
    hosts.sort(key=lambda x: (-x[4], x[0]))

    vectors = []
    for name, node in (ev.get("vectors") or {}).items():
        modes = []
        modes += ["p:" + k for k in (node.get("p") or {})]
        modes += ["m:" + k for k in (node.get("m") or {})]
        modes += ["r:" + k for k in (node.get("r") or {})]
        vectors.append([name, node.get("order") or "", node.get("family") or "",
                        node.get("n", 0), node.get("nv", 0), node.get("nh", 0),
                        node.get("nd", 0), "|".join(modes)])
    vectors.sort(key=lambda x: (-x[3], x[0]))

    modes = {}
    for layer, bucket in (ev.get("modes") or {}).items():
        rows = []
        for label, node in bucket.items():
            rows.append([label, node.get("n", 0), node.get("nv", 0), node.get("nvec", 0),
                         node.get("nh", 0), node.get("nd", 0)])
        rows.sort(key=lambda x: -x[1])
        modes[layer] = rows

    out = {
        "generated": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "snapshot": ev.get("snapshot") or "",
        "counts": {
            "genbank_accessions": LAYER_SEQS,
            "genbank_pairs": plant_pairs,
            "genbank_sequences": plant_seqs,
            "genbank_viruses": len(viruses),
            "genbank_hosts": len(hosts),
            "lit_claims": ev.get("counts", {}).get("claims_merged", 0),
            "lit_triplets": ev.get("counts", {}).get("triplets", 0),
            "lit_virus_vector": ev.get("counts", {}).get("virus_vector", 0),
            "lit_virus_level": ev.get("counts", {}).get("virus_level", 0),
            "vectors": len(vectors),
            "mode_labels": sum(len(v) for v in modes.values()),
            "extra_virus_host_pairs": ev.get("counts", {}).get("extra_virus_host_pairs", 0),
            "triplet_rows": len(ev.get("triplets") or []),
            "triplet_rows_genbank": sum(1 for t in (ev.get("triplets") or []) if t[5]),
            "triplet_rows_host_unmapped": sum(1 for t in (ev.get("triplets") or []) if not t[6]),
        },
        "viruses": viruses,
        "hosts": hosts,
        "vectors": vectors,
        "modes": modes,
        "triplets": ev.get("triplets") or [],
        "definitions": ev.get("definitions") or {},
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT}  {OUT.stat().st_size/1024:.0f} KB")
    print(json.dumps(out["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()

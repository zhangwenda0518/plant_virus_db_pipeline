# -*- coding: utf-8 -*-
"""Build the unified relations evidence index (curated triplets + audited pool).

The old model exposed two literature layers separately:
  ② 2,092 curated triplets (virus_vector_host.tsv)
  ③ 4,283 audited evidence records (relations_assertions.json, visible pool)
They overlap heavily (1,535 of 1,767 unique curated triplets are also in ③) but
neither contains the other: 232 curated triplets are ②-only, 27 are ③-only.
This builder merges them into ONE evidence set, deduplicated by claim key:

  triplet      (virus, vector, host)
  virus–vector (virus, vector)
  virus-level  (virus, persistence, mechanisms, routes)

DOIs are unioned per claim, so a claim backed by two papers counts once but
keeps both references.  Output feeds the four-axis browser
(virus / host / vector / transmission) and the host-tree/network overlays.

Output: data/site/relation_evidence.json
  hosts   {host: {n,nv,nvec,items,byVirus,extra}}
  viruses {vtax: {n,nh,nvec,items}}
  vectors {vector: {n,nv,nh,nvec,nd,dois,order,family,p,m,r,top_v,top_h}}
  modes   {persistence|mechanism|route: {label: {n,nv,nvec,nh,nd,dois}}}
  naming  {...}
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3].parent.parent
sys.path.insert(0, str(ROOT / "src/tools/plant_insect"))

from query_api import (  # noqa: E402
    TX_MECHANISM,
    TX_PERSISTENCE,
    TX_ROUTE,
    classification_labels,
)

ASSERTIONS = ROOT / "src/web/site" / "relations" / "data" / "relations_assertions.json"
CURATED = ROOT / "src/tools/plant_insect" / "virus_vector_host.tsv"
HOST_TREE = ROOT / "data" / "site" / "host_tree.json"
HOST_BRIDGE = ROOT / "data" / "site" / "host_analysis" / "host_name_bridge.tsv"
ALIASES = ROOT / "data" / "site" / "virus_aliases.json"
NETWORK = ROOT / "src/web/site" / "association" / "associations.json"
OUT = ROOT / "data" / "site" / "relation_evidence.json"

PERSISTENCE = [x[0] for x in TX_PERSISTENCE]
MECHANISM = [x[0] for x in TX_MECHANISM]
ROUTE = [x[0] for x in TX_ROUTE]


def norm(value) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).lower()


def infraspecific_base(name: str) -> str:
    return re.split(r"\s+(?:subsp\.|ssp\.|var\.|f\.)\s+", name, maxsplit=1)[0].strip()


def load_tree() -> tuple[dict[str, str], dict[str, dict[str, str]], dict[str, str]]:
    data = json.loads(HOST_TREE.read_text(encoding="utf-8"))
    hosts: dict[str, str] = {}
    host_vir: dict[str, dict[str, str]] = {}
    gvirus: dict[str, str] = {}

    def walk(node):
        if isinstance(node, dict):
            if node.get("viruses") and node.get("name"):
                key = norm(node["name"])
                hosts[key] = node["name"]
                vs = {}
                for v in node["viruses"]:
                    vk = norm(v)
                    if vk and vk not in vs:
                        vs[vk] = v
                    gvirus.setdefault(vk, v)
                host_vir[key] = vs
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data.get("groups") or [])
    return hosts, host_vir, gvirus


def load_bridge() -> dict[str, str]:
    out = {}
    with HOST_BRIDGE.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            raw, resolved = norm(row.get("target_raw")), norm(row.get("resolved_host"))
            if raw and resolved:
                out[raw] = resolved
    return out


def load_alias() -> tuple[list[str], dict]:
    data = json.loads(ALIASES.read_text(encoding="utf-8"))
    return data.get("canon") or [], data.get("alias") or {}


def load_vtax() -> dict[str, str]:
    data = json.loads(NETWORK.read_text(encoding="utf-8"))
    return {norm(name): name for name in (data.get("vtax") or {})}


def alias_candidates(raw: str, canon: list[str], alias: dict) -> list[str]:
    key = norm(raw)
    out = [key]
    idx = alias.get(key)
    if isinstance(idx, int):
        out.append(norm(canon[idx]))
    elif isinstance(idx, list):
        out.extend(norm(canon[i]) for i in idx if isinstance(i, int))
    return [x for x in dict.fromkeys(out) if x]


def canon_host(raw: str, tree: dict[str, str], bridge: dict[str, str]) -> str | None:
    key = norm(raw)
    if not key:
        return None
    if key in tree:
        return tree[key]
    if key in bridge and bridge[key] in tree:
        return tree[bridge[key]]
    base = infraspecific_base(key)
    if base in tree:
        return tree[base]
    if base in bridge and bridge[base] in tree:
        return tree[bridge[base]]
    return None


def canon_virus(raw: str, canon: list[str], alias: dict,
                gvirus: dict[str, str]) -> str | None:
    for cand in alias_candidates(raw, canon, alias):
        if cand in gvirus:
            return gvirus[cand]
    return None


def labels_from_mode(mode: str) -> tuple[str, list[str], list[str]]:
    labels = classification_labels([mode] if mode else [])
    p = next((x for x in PERSISTENCE if x in labels), "")
    m = [x for x in MECHANISM if x in labels]
    r = [x for x in ROUTE if x in labels]
    return p, m, r


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()

    assertions = json.loads(ASSERTIONS.read_text(encoding="utf-8"))
    meta = assertions.get("meta") or {}
    crows = [r for r in (assertions.get("rows") or []) if r.get("source") != "LIT"]
    tree, host_vir, gvirus = load_tree()
    bridge = load_bridge()
    canon, alias = load_alias()
    vtax = load_vtax()

    # ── normalise both sources into one record shape ────────────────────
    claims: dict[tuple, dict] = {}

    def add(rec: dict) -> None:
        virus = str(rec.get("virus") or "").strip()
        vector = str(rec.get("vector") or "").strip()
        host = str(rec.get("host") or "").strip()
        if not virus and not host:
            return
        vc = canon_virus(virus, canon, alias, gvirus) if virus else None
        hc = canon_host(host, tree, bridge) if host else None
        p = str(rec.get("persistence") or "")
        mech = sorted(set(rec.get("mechanisms") or []), key=MECHANISM.index)
        routes = sorted(set(rec.get("routes") or []), key=ROUTE.index)
        if vector and host:
            key = ("t", norm(vc or virus), norm(vector), norm(hc or host))
        elif vector:
            key = ("v", norm(vc or virus), norm(vector))
        else:
            key = ("w", norm(vc or virus), p, tuple(mech), tuple(routes))
        cur = claims.get(key)
        dois = [d for d in (rec.get("dois") or []) if d]
        if cur is None:
            claims[key] = {
                "virus": vc or virus, "raw_virus": virus, "vector": vector,
                "host": hc or host, "raw_host": host,
                "persistence": p, "mechanisms": mech, "routes": routes,
                "dois": set(dois), "vc": bool(vc), "hc": bool(hc),
                "title": rec.get("title") or "", "year": str(rec.get("year") or ""),
                "source": rec.get("source") or "",
            }
        else:
            cur["dois"].update(dois)
            if not cur["persistence"] and p:
                cur["persistence"] = p
            cur["mechanisms"] = sorted(set(cur["mechanisms"]) | set(mech), key=MECHANISM.index)
            cur["routes"] = sorted(set(cur["routes"]) | set(routes), key=ROUTE.index)

    for row in crows:
        add(row)

    vector_meta: dict[str, dict] = {}
    with CURATED.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            vector = (row.get("Vector") or "").strip()
            if vector:
                vector_meta.setdefault(vector, {
                    "order": (row.get("Vector Order") or "").strip(),
                    "family": (row.get("Vector Family") or "").strip(),
                })
            p, mech, routes = labels_from_mode((row.get("Virus Transmission Mode") or "").strip())
            add({
                "virus": (row.get("Virus Name") or "").strip(),
                "vector": vector,
                "host": (row.get("Virus Host") or "").strip(),
                "persistence": p, "mechanisms": mech, "routes": routes,
                "dois": [row.get("DOI for Validation Virus-Insect Relationships") or "",
                         row.get("DOI for Validation Virus Transmission Mode") or ""],
                "source": "CURATED",
            })

    records = list(claims.values())
    for rec in records:
        rec["dois"] = sorted(rec["dois"])

    # ── flat triplet axis (virus × vector × host) ──────────────────────
    # All triplet claims are listed; `hm` marks hosts that reached the GenBank
    # host tree, and `gb` marks pairs already present in the GenBank layer.
    triplets = []
    for rec in records:
        if not (rec["vector"] and rec["host"]):
            continue
        hv = host_vir.get(norm(rec["host"])) if rec["hc"] else None
        gb = 1 if hv and norm(rec["virus"]) in hv else 0
        modes = ([("p:" + rec["persistence"])] if rec["persistence"] else []) + \
                [("m:" + x) for x in rec["mechanisms"]] + \
                [("r:" + x) for x in rec["routes"]]
        triplets.append([rec["virus"], rec["vector"], rec["host"],
                         "|".join(modes), rec["dois"], gb, 1 if rec["hc"] else 0])
    triplets.sort(key=lambda x: (x[0], x[1], x[2]))

    # ── aggregate by axis ───────────────────────────────────────────────
    hosts: dict[str, dict] = {}
    viruses: dict[str, dict] = {}
    vectors: dict[str, dict] = {}
    modes = {"persistence": {}, "mechanism": {}, "route": {}}
    host_miss = Counter()
    virus_miss = Counter()

    for rec in records:
        virus, vector, host = rec["virus"], rec["vector"], rec["host"]
        dois = rec.get("dois") or []
        mode_items = ([("persistence", rec["persistence"])] if rec["persistence"] else []) + \
                     [("mechanism", x) for x in rec["mechanisms"]] + \
                     [("route", x) for x in rec["routes"]]

        if host and rec["hc"]:
            h = hosts.setdefault(host, {"n": 0, "viruses": set(), "vectors": set(),
                                        "dois": set(), "byVirus": {}, "items": []})
            h["n"] += 1
            h["viruses"].add(virus)
            if vector:
                h["vectors"].add(vector)
            h["dois"].update(dois)
            bv = h["byVirus"].setdefault(virus, {"n": 0, "dois": set(), "vecs": set(),
                                                 "litOnly": not rec["vc"]})
            bv["n"] += 1
            bv["dois"].update(dois)
            if vector:
                bv["vecs"].add(vector)
            h["items"].append({"v": rec["raw_virus"] or virus, "vc": virus if rec["vc"] else "",
                               "vec": vector, "dois": dois, "t": rec["title"], "y": rec["year"],
                               "src": rec["source"]})
        elif host:
            host_miss[rec["raw_host"] or host] += 1

        if virus:
            v = viruses.setdefault(virus, {"n": 0, "hosts": set(), "vectors": set(),
                                           "dois": set(), "items": []})
            v["n"] += 1
            if host:
                v["hosts"].add(host)
            if vector:
                v["vectors"].add(vector)
            v["dois"].update(dois)
            v["items"].append({"h": host, "vec": vector, "dois": dois,
                               "t": rec["title"], "y": rec["year"], "src": rec["source"]})
            if not rec["vc"]:
                virus_miss[rec["raw_virus"] or virus] += 1

        if vector:
            vv = vectors.setdefault(vector, {"n": 0, "viruses": set(), "hosts": set(),
                                             "dois": set(), "p": Counter(), "m": Counter(),
                                             "r": Counter()})
            vv["n"] += 1
            vv["viruses"].add(virus)
            if host:
                vv["hosts"].add(host)
            vv["dois"].update(dois)
            if rec["persistence"]:
                vv["p"][rec["persistence"]] += 1
            for x in rec["mechanisms"]:
                vv["m"][x] += 1
            for x in rec["routes"]:
                vv["r"][x] += 1

        for layer, label in mode_items:
            mm = modes[layer].setdefault(label, {"n": 0, "viruses": set(), "vectors": set(),
                                                 "hosts": set(), "dois": set()})
            mm["n"] += 1
            if virus:
                mm["viruses"].add(virus)
            if vector:
                mm["vectors"].add(vector)
            if host:
                mm["hosts"].add(host)
            mm["dois"].update(dois)

    # ── finish host nodes (GenBank extras) ──────────────────────────────
    tree_display = {norm(v): v for v in tree.values()}
    for hkey, node in hosts.items():
        gb = host_vir.get(norm(hkey), {})
        node["nv"] = len(node["viruses"])
        node["nvec"] = len(node["vectors"])
        node["nd"] = len(node["dois"])
        node["extra"] = sorted(v for v in node["viruses"]
                               if not any(v.casefold() == g.casefold() for g in gb.values()))
        for name, bv in node["byVirus"].items():
            bv["nvec"] = len(bv.pop("vecs"))
            bv["dois"] = sorted(bv["dois"])
        node["viruses"] = sorted(node["viruses"])
        node["vectors"] = sorted(node["vectors"])
        node["dois"] = sorted(node["dois"])
    for vkey, node in viruses.items():
        node["nh"] = len(node["hosts"])
        node["nvec"] = len(node["vectors"])
        node["nd"] = len(node["dois"])
        node["hosts"] = sorted(node["hosts"])
        node["vectors"] = sorted(node["vectors"])
        node["dois"] = sorted(node["dois"])
    for vkey, node in vectors.items():
        node["nv"] = len(node["viruses"])
        node["nh"] = len(node["hosts"])
        node["nd"] = len(node["dois"])
        node["viruses"] = sorted(node["viruses"])
        node["hosts"] = sorted(node["hosts"])
        node["dois"] = sorted(node["dois"])
        node["p"] = dict(node["p"].most_common())
        node["m"] = dict(node["m"].most_common())
        node["r"] = dict(node["r"].most_common())
        meta_v = vector_meta.get(vkey) or {}
        node["order"] = meta_v.get("order") or ""
        node["family"] = meta_v.get("family") or ""
    for layer, bucket in modes.items():
        for label, node in bucket.items():
            node["nv"] = len(node["viruses"])
            node["nvec"] = len(node["vectors"])
            node["nh"] = len(node["hosts"])
            node["nd"] = len(node["dois"])
            node["viruses"] = sorted(node["viruses"])
            node["vectors"] = sorted(node["vectors"])
            node["hosts"] = sorted(node["hosts"])
            node["dois"] = sorted(node["dois"])

    out = {
        "generated": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "snapshot": meta.get("data_version") or "",
        "sources": {"curated": str(CURATED.name), "audited": str(ASSERTIONS.name)},
        "naming": {
            "virus": "record name -> virus_aliases -> GenBank host layer (ICTV-style)",
            "host": "record name -> host_name_bridge -> infraspecific-stripped Latin name",
            "vector": "record spelling (curated table + audited pool)",
        },
        "counts": {
            "claims_merged": len(records),
            "triplets": sum(1 for k in claims if k[0] == "t"),
            "virus_vector": sum(1 for k in claims if k[0] == "v"),
            "virus_level": sum(1 for k in claims if k[0] == "w"),
            "curated_rows": sum(1 for _ in CURATED.open(encoding="utf-8")) - 1,
            "audited_rows": len(crows),
            "host_keys": len(hosts),
            "virus_keys": len(viruses),
            "vector_keys": len(vectors),
            "extra_virus_host_pairs": sum(len(h["extra"]) for h in hosts.values()),
            "lit_only_virus_names": len(virus_miss),
            "triplet_rows_mapped": len(triplets),
            "triplet_rows_genbank_pair": sum(1 for t in triplets if t[5]),
            "triplet_rows_host_unmapped": sum(1 for t in triplets if not t[6]),
        },
        "hosts": hosts,
        "viruses": viruses,
        "vectors": vectors,
        "modes": modes,
        "definitions": meta.get("definitions") or {},
        "triplets": triplets,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {args.out}  {args.out.stat().st_size/1024:.0f} KB")
    print(json.dumps(out["counts"], ensure_ascii=False))
    print(f"unmapped hosts {len(host_miss)} / {sum(host_miss.values())} claims; "
          f"unmapped viruses {len(virus_miss)} / {sum(virus_miss.values())} claims")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""Sequence features layer - unified schema builder.

Merges residue-level feature tracks from multiple sources into one schema:
  - UniProt reviewed annotations (reference layer, real data)
  - ViralMap (VMAP) residue-level predictions (prediction layer; adapter
    ready, inference runs on the GPU host)

Unified track schema: {type, start, end, label, prob, evidence_class}
Entities are proteins (key = UniProt accession; later: ORF ids, RNA segments).
"""
import csv, glob, hashlib, io, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT = os.path.join(ROOT, "data", "site", "sequence_features.json")
REF = os.path.join(HERE, "data", "uniprot_reference_features.json")

TYPE_MAP = {
    "Signal": "signal_peptide",
    "Transmembrane": "transmembrane",
    "Chain": "chain",
    "Glycosylation": "n_glycosylation",
    "Disulfide bond": "disulfide",
    "Topological domain": "topo_domain",
    "Region": "region",
    "Compositionally biased region": "comp_bias",
    "Disordered region": "disorder",
    "Coiled coil": "coiled_coil",
}
# 10 VMAP classes -> unified types (probabilities + binary decoding)
VMAP_COLS = {
    "SP": "signal_peptide", "TM": "transmembrane", "CY": "cytoplasmic",
    "EX": "extracellular", "CC": "coiled_coil", "DR": "disorder",
    "NG": "n_glycosylation", "FR": "furin_cleavage", "CH": "chain_cleavage",
    "DB": "disulfide",
}

def load_ref():
    d = json.load(io.open(REF, encoding="utf-8"))
    return d

def ref_tracks(feat_list):
    tracks = []
    for f in feat_list:
        t = TYPE_MAP.get(f["type"])
        if not t:
            continue
        tracks.append({
            "type": t,
            "start": int(f["start"] or 1),
            "end": int(f["end"] or 1),
            "label": f.get("description") or t,
            "prob": None,
            "evidence_class": "curated_reference",
        })
    tracks.sort(key=lambda x: (x["start"], x["end"]))
    return tracks

def parse_vmap_preds(path, accession):
    """Adapter: one VMAP *_vmap_preds.csv -> unified tracks.

    HMM-decoded columns (SP/TM/CY/EX/CC/DR) become interval tracks;
    threshold columns (NG/FR/CH/DB) become single-residue site tracks.
    """
    rows = []
    with io.open(path, encoding="utf-8") as f:
        rd = csv.DictReader(f)
        for r in rd:
            rows.append(r)
    if not rows:
        return []
    interval_cols = {"SP", "TM", "CY", "EX", "CC", "DR"}
    site_cols = {"NG", "FR", "CH", "DB"}
    tracks = []
    for col in sorted(interval_cols):
        key = col
        runs = []
        cur = None
        for r in rows:
            v = str(r.get(key, "")).strip().upper()
            pos = int(float(r.get("Residue", 0)))
            if v == "1":
                if cur is None:
                    cur = [pos, pos]
                else:
                    cur[1] = pos
            else:
                if cur is not None:
                    runs.append(tuple(cur)); cur = None
        if cur is not None:
            runs.append(tuple(cur))
        for st, en in runs:
            tracks.append({"type": VMAP_COLS[key], "start": st, "end": en,
                           "label": VMAP_COLS[key], "prob": None,
                           "evidence_class": "vmap_hmm_decode"})
    for col in sorted(site_cols):
        for r in rows:
            v = str(r.get(col, "")).strip().upper()
            if v == "1":
                pos = int(float(r.get("Residue", 0)))
                tracks.append({"type": VMAP_COLS[col], "start": pos, "end": pos,
                               "label": VMAP_COLS[col], "prob": None,
                               "evidence_class": "vmap_threshold"})
    return tracks

def export_fasta(ref):
    lines = []
    for acc, e in ref.items():
        seq = e.get("_seq") or ""
        if not seq:
            continue
        lines.append(f">{acc} {e['name']} {e['organism']}")
        lines.append(seq)
    return "\n".join(lines)

def main():
    ref = load_ref()
    entities = []
    for acc, e in ref.items():
        import glob as _glob
        _cands = _glob.glob(os.path.join(HERE, "data", "vmap_runs", f"{acc}*_vmap_preds.csv"))
        vmap_csv = _cands[0] if _cands else os.path.join(HERE, "data", "vmap_runs", f"{acc}_vmap_preds.csv")
        vmap_tracks = []
        vmap_status = "pending_inference"
        if os.path.exists(vmap_csv):
            vmap_tracks = parse_vmap_preds(vmap_csv, acc)
            vmap_status = "ok" if vmap_tracks else "empty"
        entities.append({
            "entity_id": acc,
            "entity_type": "protein",
            "name": e.get("name"),
            "protein_name": e.get("protein_name"),
            "organism": e.get("organism"),
            "length": e.get("length"),
            "segments": [
                {"source_tool": "uniprot", "source_kind": "reference",
                 "source_version": e.get("source"),
                 "tracks": ref_tracks(e.get("features", []))},
                {"source_tool": "vmap", "source_kind": "prediction",
                 "status": vmap_status,
                 "tracks": vmap_tracks},
            ],
        })
    doc = {
        "generated": "2026-11-16",
        "schema_version": "1.0",
        "note": ("Unified residue-level feature layer. reference = UniProt reviewed; "
                 "prediction = ViralMap (ESM-2 multi-label, MIT). Predictions are "
                 "computational and pending GPU inference; reference layer is curated."),
        "feature_types_catalog": {v: k for k, v in TYPE_MAP.items()},
        "entities": entities,
        "stats": {
            "entities": len(entities),
            "reference_tracks": sum(len(x["segments"][0]["tracks"]) for x in entities),
            "vmap_tracks": sum(len(x["segments"][1]["tracks"]) for x in entities),
        },
    }
    io.open(OUT, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1))
    print("wrote", OUT)
    print("stats:", doc["stats"])
    if "--export-fasta" in sys.argv:
        fa = os.path.join(HERE, "data", "targets.fasta")
        io.open(fa, "w", encoding="utf-8").write(export_fasta(ref))
        print("fasta export skipped (sequences not cached locally); use fetch_fastas first")

def fetch_fastas():
    import urllib.request, hashlib
    ref = load_ref()
    for acc, e in ref.items():
        with urllib.request.urlopen(f"https://rest.uniprot.org/uniprotkb/{acc}.fasta", timeout=40) as r:
            txt = r.read().decode()
        seq = "".join(txt.split("\n")[1:])
        e["_seq"] = seq
        e["sequence_sha1"] = hashlib.sha1(seq.encode()).hexdigest()[:12]
    io.open(REF, "w", encoding="utf-8").write(json.dumps(ref, ensure_ascii=False, indent=1))
    io.open(os.path.join(HERE, "data", "targets.fasta"), "w", encoding="utf-8").write(export_fasta(ref))
    print("sequences fetched + targets.fasta written")

if __name__ == "__main__":
    if "--fetch-fastas" in sys.argv:
        fetch_fastas()
    main()

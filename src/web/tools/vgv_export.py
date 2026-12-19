#!/usr/bin/env python3
"""Export PlantVirusDB annotations to the VGV track JSON schema.

VGV (https://github.com/weiyanle/VGV) expects one directory per accession:

    track/<accession>/info.json
    track/<accession>/seq.json
    track/<accession>/refseq.json
    track/<accession>/proseq.json
    track/<accession>/prodomain.json

This script builds those files from the local reference FASTA, the reference
metadata TSV, and the ORF/CDS annotation table. It does not copy or modify VGV
code; it only writes the data contract.

Example:
    python tools/vgv_export.py --accession NC_038448.1 --out track/
    python tools/vgv_export.py --genus Begomovirus --limit 20 --out track/
    python tools/vgv_export.py --index --out track/tracks.txt
"""

import argparse
import csv
import json
import os
import re
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
FASTA = os.path.join(ROOT, "data", "site", "Plant_Virus.complete_ref.fasta")
INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")
CDS = os.path.join(ROOT, "src/db_builder/orf_annotation", "static_data", "reference_cds.tsv")

CODON = {
    "TTT": "F", "TTC": "F", "TTA": "L", "TTG": "L", "TCT": "S", "TCC": "S", "TCA": "S", "TCG": "S",
    "TAT": "Y", "TAC": "Y", "TAA": "*", "TAG": "*", "TGT": "C", "TGC": "C", "TGA": "*", "TGG": "W",
    "CTT": "L", "CTC": "L", "CTA": "L", "CTG": "L", "CCT": "P", "CCC": "P", "CCA": "P", "CCG": "P",
    "CAT": "H", "CAC": "H", "CAA": "Q", "CAG": "Q", "CGT": "R", "CGC": "R", "CGA": "R", "CGG": "R",
    "ATT": "I", "ATC": "I", "ATA": "I", "ATG": "M", "ACT": "T", "ACC": "T", "ACA": "T", "ACG": "T",
    "AAT": "N", "AAC": "N", "AAA": "K", "AAG": "K", "AGT": "S", "AGC": "S", "AGA": "R", "AGG": "R",
    "GTT": "V", "GTC": "V", "GTA": "V", "GTG": "V", "GCT": "A", "GCC": "A", "GCA": "A", "GCG": "A",
    "GAT": "D", "GAC": "D", "GAA": "E", "GAG": "E", "GGT": "G", "GGC": "G", "GGA": "G", "GGG": "G",
}
COMP = str.maketrans("ACGTNacgtn", "TGCANtgcan")


def read_fasta(path):
    seqs, name, buf = {}, None, []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line.startswith(">"):
            if name:
                seqs[name] = "".join(buf).upper()
            name = line[1:].split()[0]
            buf = []
        elif line:
            buf.append(line)
    if name:
        seqs[name] = "".join(buf).upper()
    return seqs


def read_info(path):
    return {r["Accession"]: r for r in csv.DictReader(open(path, encoding="utf-8"), delimiter="\t")}


def read_cds(path, accession):
    rows = []
    for r in csv.DictReader(open(path, encoding="utf-8"), delimiter="\t"):
        if r.get("genome") == accession:
            rows.append(r)
    return rows


def revcomp(s):
    return s.translate(COMP)[::-1]


def translate(nt):
    aa = []
    for i in range(0, len(nt) - 2, 3):
        aa.append(CODON.get(nt[i:i + 3], "X"))
    return "".join(aa)


def extract_cds(seq, start, end, strand, length=None):
    """1-based inclusive; supports origin-spanning features on circular genomes."""
    n = len(seq)
    if start <= end:
        nt = seq[start - 1:end]
    else:
        nt = seq[start - 1:] + seq[:end]
    if strand == "-":
        nt = revcomp(nt)
    if length and int(length) != len(nt):
        # Keep the annotated CDS length when the table says so (e.g. trimmed stops).
        nt = nt[:int(length)]
    return nt


def anno(seqname, feature, start, end, strand, attrs, source="PlantVirusDB"):
    return OrderedDict([
        ("seqname", seqname), ("source", source), ("feature", feature),
        ("start", str(start)), ("end", str(end)), ("score", "."),
        ("strand", strand if strand in ("+", "-") else "."), ("frame", "."),
        ("attributes", attrs),
    ])


def load_pfam(path, evalue=1e-5):
    """Parse a HMMER domtblout (Pfam) into {protein_id: [hits]}.

    Query names in the B1 table look like
    ``lcl|NC_038448.1_prot_YP_009506415.1_3``; the protein id is extracted
    after ``_prot_``. Coordinates are 1-based amino acids.
    """
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            parts = line.split(None, 22)
            if len(parts) < 23:
                continue
            q = parts[3]
            m = re.search(r"_prot_(.+?)_\d+$", q)
            pid = m.group(1) if m else q.split("|")[-1]
            try:
                ie = float(parts[12])
            except ValueError:
                continue
            if ie > evalue:
                continue
            out.setdefault(pid, []).append({
                "pfam": parts[1].split(".")[0],
                "name": parts[0],
                "ali_from": int(parts[17]),
                "ali_to": int(parts[18]),
                "evalue": ie,
                "description": parts[22].strip(),
            })
    return out


def export_one(accession, out_root, seqs, info, cds_rows, gff3=False, pfam=None, pfam_evalue=1e-5):
    if accession not in seqs:
        raise SystemExit("accession %s not in %s" % (accession, FASTA))
    seq = seqs[accession]
    meta = info.get(accession, {})
    title = meta.get("GenBank_Title") or meta.get("Species_ICTV") or accession
    out = os.path.join(out_root, accession)
    os.makedirs(out, exist_ok=True)

    info_obj = OrderedDict([("nc", accession), ("info", title), ("seq_len", str(len(seq)))])
    json.dump(info_obj, open(os.path.join(out, "info.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(OrderedDict([("nc", accession), ("info", title), ("seq_len", str(len(seq))), ("seq", seq)]),
              open(os.path.join(out, "seq.json"), "w", encoding="utf-8"), ensure_ascii=False)

    annos = [anno(accession, "region", 1, len(seq), "+",
                  OrderedDict([("ID", accession), ("Name", title), ("gbkey", "Src"),
                               ("mol_type", meta.get("Molecule_type", "")),
                               ("topology", meta.get("Topology", ""))]))]
    pros = []
    for i, r in enumerate(cds_rows):
        start, end = int(r["start"]), int(r["end"])
        strand = r["strand"] if r["strand"] in ("+", "-") else "+"
        product = r.get("canonical_function") or r.get("verbatim") or r.get("orf_id") or ("CDS%d" % (i + 1))
        pid = r.get("protein_id") or r.get("orf_id", "").split("|")[-1] or ("CDS%d" % (i + 1))
        attrs = OrderedDict([("ID", r.get("orf_id") or pid), ("Name", product),
                             ("gbkey", "Gene"), ("gene", product), ("product", product),
                             ("protein_id", pid)])
        annos.append(anno(accession, "gene", start, end, strand, attrs))
        annos.append(anno(accession, "CDS", start, end, strand, attrs))
        nt = extract_cds(seq, start, end, strand, r.get("length"))
        aa = translate(nt)
        # VGV draws the protein sequence without the terminal stop.
        aa_clean = aa[:-1] if aa.endswith("*") else aa
        pros.append(OrderedDict([
            ("name", product), ("entry", pid), ("entry_name", r.get("orf_id") or pid),
            ("status", "derived"), ("protein_names", product), ("gene_names", product),
            ("length", str(len(aa_clean))), ("start", str(start)), ("end", str(end)),
            ("seq", aa_clean),
        ]))
    json.dump(OrderedDict([("annos", annos)]), open(os.path.join(out, "refseq.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    json.dump(OrderedDict([("pros", pros)]), open(os.path.join(out, "proseq.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    # Pfam domain coordinates (genome-nt) for VGV's "Pfam Domains" track.
    dom_annos = []
    for i, r in enumerate(cds_rows):
        pid = r.get("protein_id") or ""
        start, end = int(r["start"]), int(r["end"])
        strand = r["strand"] if r["strand"] in ("+", "-") else "+"
        for h in (pfam or {}).get(pid, []):
            a, b = h["ali_from"], h["ali_to"]
            if a > b:
                a, b = b, a
            if strand == "+":
                ns = start + (a - 1) * 3
                ne = start + (b - 1) * 3 + 2
            else:
                ns = end - (b - 1) * 3 - 2
                ne = end - (a - 1) * 3
            ns = max(start, min(ns, end))
            ne = max(start, min(ne, end))
            if ns > ne:
                ns, ne = ne, ns
            dom_annos.append(anno(pid, "Domain", ns, ne, strand,
                                  OrderedDict([("ID", h["pfam"]), ("Name", h["name"]),
                                               ("E-value", "%.3g" % h["evalue"]),
                                               ("description", h["description"])]),
                                  source="Pfam"))
    json.dump(OrderedDict([("annos", dom_annos)]), open(os.path.join(out, "prodomain.json"), "w", encoding="utf-8"),
              ensure_ascii=False)

    if gff3:
        nl = chr(10)
        tab = chr(9)
        with open(os.path.join(out, "sequence.fa"), "w", encoding="utf-8") as fh:
            fh.write(">" + accession + nl)
            for i in range(0, len(seq), 70):
                fh.write(seq[i:i + 70] + nl)
        with open(os.path.join(out, "annotations.gff3"), "w", encoding="utf-8") as fh:
            fh.write("##gff-version 3" + nl)
            print(tab.join([accession, "PlantVirusDB", "region", "1", str(len(seq)), ".", "+", ".",
                            "ID=%s;Name=%s" % (accession, title.replace(";", " "))]), file=fh)
            for i, r in enumerate(cds_rows):
                astart, aend = int(r["start"]), int(r["end"])
                strand = r["strand"] if r["strand"] in ("+", "-") else "+"
                product = r.get("canonical_function") or r.get("verbatim") or ("CDS%d" % (i + 1))
                pid = r.get("protein_id") or ("CDS%d" % (i + 1))
                gid = "gene-" + pid
                print(tab.join([accession, "PlantVirusDB", "gene", str(astart), str(aend), ".", strand, ".",
                                "ID=%s;Name=%s" % (gid, product.replace(";", " "))]), file=fh)
                print(tab.join([accession, "PlantVirusDB", "CDS", str(astart), str(aend), ".", strand, "0",
                                "ID=cds-%s;Parent=%s;product=%s" % (pid, gid, product.replace(";", " "))]), file=fh)
        with open(os.path.join(out, "domains.gff3"), "w", encoding="utf-8") as fh:
            fh.write("##gff-version 3" + nl)
            for d in dom_annos:
                attrs = d["attributes"]
                desc = str(attrs.get("description", "")).replace(";", " ").replace("=", " ")
                print(tab.join([accession, "Pfam", "protein_match", str(d["start"]), str(d["end"]),
                                ".", d["strand"], ".", "ID=%s;Name=%s;E-value=%s;description=%s" % (
                                    attrs.get("ID", ""), attrs.get("Name", ""),
                                    attrs.get("E-value", ""), desc)]), file=fh)

    return {"accession": accession, "species": meta.get("Species_ICTV", ""),
            "genus": meta.get("VMR_Genus", ""), "length": len(seq),
            "topology": meta.get("Topology", ""), "segment": meta.get("Segment", ""),
            "title": title, "cds": len(cds_rows), "proteins": len(pros),
            "domains": len(dom_annos)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--accession", help="one accession")
    ap.add_argument("--genus", help="export all accessions of a genus (with CDS)")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--out", required=True, help="track root, or tracks.txt when --index")
    ap.add_argument("--index", action="store_true", help="write tracks.txt for the selected set")
    ap.add_argument("--scan-index", action="store_true", help="scan --out for existing track dirs and rebuild the index")
    ap.add_argument("--gff3", action="store_true", help="also write sequence.fa + annotations.gff3 (igv.js/JBrowse)")
    ap.add_argument("--pfam-domtbl", default=os.path.join(ROOT, "analysis", "hyp_protein", "B1_pfam.domtbl"),
                    help="HMMER domtblout for Pfam domain coordinates")
    ap.add_argument("--pfam-evalue", type=float, default=1e-5, help="Pfam i-Evalue cutoff")
    args = ap.parse_args()

    seqs = read_fasta(FASTA)
    info = read_info(INFO)

    if args.scan_index:
        rows = []
        for acc in sorted(os.listdir(args.out)):
            d = os.path.join(args.out, acc)
            ip = os.path.join(d, "info.json")
            if not os.path.isdir(d) or not os.path.exists(ip):
                continue
            meta = info.get(acc, {})
            try:
                seq_len = int(json.load(open(ip, encoding="utf-8")).get("seq_len", 0))
            except Exception:
                seq_len = 0
            rows.append({"accession": acc, "species": meta.get("Species_ICTV", acc),
                         "genus": meta.get("VMR_Genus", ""), "length": seq_len,
                         "topology": meta.get("Topology", ""), "segment": meta.get("Segment", ""),
                         "title": meta.get("GenBank_Title", "")})
        path = os.path.join(args.out, "tracks.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("#Species" + chr(9) + "Taxonomy ID" + chr(9) + "RefSeq" + chr(9) + "Length" + chr(10))
            for r in rows:
                meta = info.get(r["accession"], {})
                print(chr(9).join([r["species"], str(meta.get("Taxid", "")), r["accession"], str(r["length"])]), file=fh)
        json.dump([{"acc": r["accession"], "species": r["species"], "genus": r["genus"],
                    "length": r["length"], "topology": r["topology"], "segment": r["segment"],
                    "title": r["title"]} for r in rows],
                  open(os.path.join(args.out, "index.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("scanned", len(rows), "tracks ->", path)
        return

    pfam = load_pfam(args.pfam_domtbl, args.pfam_evalue)
    cds_all = {}
    for r in csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"):
        cds_all.setdefault(r["genome"], []).append(r)

    accessions = []
    if args.accession:
        accessions = [args.accession]
    elif args.genus:
        accessions = [a for a, m in info.items()
                      if m.get("VMR_Genus") == args.genus and a in seqs and a in cds_all]
        accessions = accessions[:args.limit]
    else:
        raise SystemExit("use --accession or --genus")

    rows = []
    for acc in accessions:
        meta = info.get(acc, {})
        if not meta:
            continue
        rows.append(export_one(acc, args.out, seqs, info, cds_all.get(acc, []),
                               gff3=args.gff3, pfam=pfam, pfam_evalue=args.pfam_evalue))
        print("wrote", acc, rows[-1]["cds"], "CDS")

    if args.index:
        path = args.out if args.out.endswith(".txt") else os.path.join(args.out, "tracks.txt")
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("#Species" + chr(9) + "Taxonomy ID" + chr(9) + "RefSeq" + chr(9) + "Length" + chr(10))
            for r in rows:
                meta = info.get(r["accession"], {})
                print(chr(9).join([r["species"], str(meta.get("Taxid", "")), r["accession"], str(r["length"])]), file=fh)
        json_path = os.path.join(os.path.dirname(path) or ".", "index.json")
        json.dump([{"acc": r["accession"], "species": r["species"], "genus": r["genus"],
                    "length": r["length"], "topology": r["topology"], "segment": r["segment"],
                    "title": r["title"]} for r in rows],
                  open(json_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("index", path, json_path, len(rows))


if __name__ == "__main__":
    main()

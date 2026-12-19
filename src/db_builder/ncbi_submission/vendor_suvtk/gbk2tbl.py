# -*- coding: utf-8 -*-
# ---------------------------------------------------------------------------
# vendored from suvtk 0.2.0 -- https://github.com/LanderDC/suvtk
# upstream file: suvtk/gbk2tbl.py (186 lines at commit d8ef68f)
# extracted: 2026-11-02 by src/db_builder/ncbi_submission (ncbisub)
# license: GNU General Public License v3 (see vendor_suvtk/LICENSE)
#
# This file is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 3 of the License, or (at your option)
# any later version. It is distributed WITHOUT ANY WARRANTY; without even
# the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
# See the GNU General Public License (LICENSE) for more details.
#
# Modifications are marked with "# [ncbisub-vendor]" and listed in
# vendor_suvtk/PATCHES.md. This copy is NOT the upstream distribution.
# ---------------------------------------------------------------------------
# adapted from https://github.com/wanyuac/BINF_toolkit/blob/master/gbk2tbl.py
# TODO: generally improve script
# TODO: add option to keep locus_tag as allowed qualifier + fix spaces breaking up names because they are too long
r"""
This script converts a GenBank file (.gbk or .gb) into a Sequin feature table (.tbl), which is an input file of table2asn used for creating an ASN.1 file (.sqn).

Package requirement: BioPython and click

Examples
--------
Simple command:
    python gbk2tbl.py --mincontigsize 200 --prefix any_prefix --input annotation.gbk


Inputs
------
GenBank file
    Passed to the script through input.

Outputs
-------
any_prefix.tbl : str
    The Sequin feature table.
any_prefix.fsa : str
    The corresponding FASTA file.

Arguments
---------
--mincontigsize : int, optional
    The minimum contig size, default = 0.
--prefix : str, optional
    The prefix of output filenames, default = 'seq'.

Notes
-----
    These files are inputs for table2asn which generates ASN.1 files (*.sqn).

Development notes
-----------------
    This script is derived from the one developed by SEQanswers users nickloman (https://gist.github.com/nickloman/2660685/genbank_to_tbl.py) and ErinL who modified nickloman's script and put it on the forum post (http://seqanswers.com/forums/showthread.php?t=19975).

    Author of this version: Yu Wan (wanyuac@gmail.com, github.com/wanyuac)
    Creation: 20 June 2015 - 11 July 2015; the latest edition: 21 October 2019

    Dependency: Python versions 2 and 3 compatible.

    Licence: GNU GPL 2.1
"""

from __future__ import print_function

import os
import sys

from Bio import SeqIO


# [ncbisub-vendor] upstream was a @click.command; now a plain function.
# Returns a stats dict used by the /api/gbk2tbl summary header.
def gbk2tbl(input, mincontigsize=0, prefix="seq"):
    """
    This script converts a GenBank file (.gbk or .gb) into a Sequin feature table (.tbl), which is an input file of table2asn used for creating an ASN.1 file (.sqn).

    Parameters
    ----------
    input : str
        Input GenBank flatfile.
    mincontigsize : int
        Contigs with ``len(rec) <= mincontigsize`` are skipped (default 0).
    prefix : str
        Output filename prefix; writes ``<prefix>.tbl`` and ``<prefix>.fsa``.

    Returns
    -------
    dict
        Summary statistics (records, written/skipped contigs, feature and
        CDS counts, output paths and sizes).
    """
    # [ncbisub-vendor] tolerate string values (form input / CLI edge cases).
    mincontigsize = int(mincontigsize or 0)
    allowed_qualifiers = [
        "gene",
        "product",
        "function",
        "pseudo",
        "protein_id",
        "gene_desc",
        "note",
        "inference",
        "organism",
        "mol_type",
        "strain",
        "sub_species",
        "isolation_source",
        "country",
        "collection_date",
        "transl_table",
        "codon_start",
        "source",
        "anticodon",
        "rpt_type",
        "rpt_family",
        "rpt_unit_seq",
        "rpt_unit_range",
    ]
    """
	These are selected qualifiers because we do not want to see qualifiers such as 'translation' in the feature table.
	Qualifiers 'organism', 'mol_type', 'strain', 'sub_species', 'isolation-source', 'country' belong to the feature 'source'.
	"""

    contig_num = 0
    # [ncbisub-vendor] stats for the HTTP summary header / tests.
    stats = {
        "input": os.path.abspath(input),
        "mincontigsize": mincontigsize,
        "records_total": 0,
        "contigs_written": 0,
        "contigs_skipped": 0,
        "feature_counts": {},
        "cds": 0,
        "tbl_path": prefix + ".tbl",
        "fsa_path": prefix + ".fsa",
    }
    fasta_fh = open(prefix + ".fsa", "w")  # the file handle for the fasta file
    feature_fh = open(prefix + ".tbl", "w")  # the file handle for the feature table
    records = list(
        SeqIO.parse(input, "genbank")
    )  # read a GenBank file from the standard input and convert it into a list of SeqRecord objects
    stats["records_total"] = len(records)

    for rec in records:  # for every SeqRecord object in the list 'records'
        if len(rec) <= mincontigsize:  # filter out small contigs
            print("skipping small contig %s" % (rec.id), file=sys.stderr)
            stats["contigs_skipped"] += 1
            continue  # start a new 'for' loop
        contig_num += 1
        print(rec.name)  # print the contig name to STDOUT
        sequence_length = len(rec.seq)

        # write the fasta file
        SeqIO.write(
            [rec], fasta_fh, "fasta"
        )  # Prints this contig's sequence to the fasta file. The sequence header will be rec.description.

        # write the feature table
        print(
            ">Feature %s" % (rec.name), file=feature_fh
        )  # write the first line of this record in the feature table: the LOCUS name
        for f in rec.features:
            # [ncbisub-vendor] count features/CDS actually written.
            stats["feature_counts"][f.type] = (
                stats["feature_counts"].get(f.type, 0) + 1)
            if f.type == "CDS":
                stats["cds"] += 1

            if f.location.strand == 1:
                start = str(f.location.start + 1)
                stop = str(f.location.end)
            else:
                start = str(f.location.end)
                stop = str(f.location.start + 1)

            if "partial" in f.qualifiers:
                if f.location.strand == 1 and f.qualifiers["partial"] == ["10"]:
                    start = "<1"
                elif f.location.strand == 1 and f.qualifiers["partial"] == ["01"]:
                    stop = ">" + stop
                elif f.location.strand == -1 and f.qualifiers["partial"] == ["01"]:
                    start = "<" + str(sequence_length)
                elif f.location.strand == -1 and f.qualifiers["partial"] == ["10"]:
                    stop = ">" + stop

            # print the coordinates
            print(
                "%s\t%s\t%s" % (start, stop, f.type),
                file=feature_fh,
            )

            if (f.type == "CDS") and ("product" not in f.qualifiers):
                f.qualifiers["product"] = "hypothetical protein"

            # print qualifiers (keys and values)
            for key, values in f.qualifiers.items():
                """
                Apply the iteritems() method of the dictionary f.qualifiers for (key, values) pairs
                iteritems() is a generator that yields 2-tuples for a dictionary. It saves time and memory but is slower than the items() method.
                """
                if key not in allowed_qualifiers:
                    continue  # start a new 'for' loop of f, skipping the following 'for' statement of v
                for (
                    v
                ) in values:  # else, write all values under this key (qualifier's name)
                    print("\t\t\t%s\t%s" % (key, v), file=feature_fh)
    fasta_fh.close()  # finish the generation of the FASTA file
    feature_fh.close()  # finish the generation of the feature table
    print(str(contig_num) + " records have been converted.")

    # [ncbisub-vendor] finish the summary dict.
    stats["contigs_written"] = contig_num
    for key in ("tbl_path", "fsa_path"):
        path = stats[key]
        stats[key + "_bytes"] = os.path.getsize(path) if os.path.isfile(path) else 0
    return stats


# [ncbisub-vendor] argparse entry point for direct debugging:
#   python -m vendor_suvtk.gbk2tbl -i annotation.gbk -p out_prefix
def _build_parser():
    import argparse

    parser = argparse.ArgumentParser(
        description="Convert a GenBank flatfile into a feature table (.tbl).")
    parser.add_argument("-i", "--input", required=True,
                        help="Input genbank file")
    parser.add_argument("-m", "--mincontigsize", type=int, default=0,
                        help="The minimum contig length")
    parser.add_argument("-p", "--prefix", type=str, default="seq",
                        help="The prefix of output filenames")
    return parser


def _cli(argv=None):
    args = _build_parser().parse_args(argv)
    if not os.path.isfile(args.input):
        raise SystemExit("input file not found: %s" % args.input)
    stats = gbk2tbl(args.input, args.mincontigsize, args.prefix)
    print("tbl=%s fsa=%s records=%s contigs=%s cds=%s"
          % (stats["tbl_path"], stats["fsa_path"], stats["records_total"],
             stats["contigs_written"], stats["cds"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())

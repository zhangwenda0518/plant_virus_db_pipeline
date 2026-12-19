# -*- coding: utf-8 -*-
# ---------------------------------------------------------------------------
# vendored from suvtk 0.2.0 -- https://github.com/LanderDC/suvtk
# upstream file: suvtk/table2asn.py (228 lines at commit d8ef68f)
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
"""
table2asn.py
============

This script generates a .sqn submission file for GenBank. It processes source
and comments files, validates data, and prepares the submission package.

Functions
---------
process_comments(src_file, comments_file)
    Update the comments file based on the source file.

table2asn(input, output, src_file, features, template, comments)
    Main command to generate a .sqn file for GenBank submission.
"""

# TODO: add date correction option
# TODO: check/display stats file for errors (https://www.ncbi.nlm.nih.gov/genbank/validation/#BioSourceMissing) -> OKish
# TODO: add missing required miuvig params from src file? -> comments.py?:  env_broad_scale, env_local_scale, env_medium, investigation_type, project_name, seq_meth
# TODO: add option to make genbank file -> made by default
# TODO: add check for required columns (src, comments)
import os
import shutil
import subprocess
import tempfile

# [ncbisub-vendor] upstream 0.2.0 forgot this import, yet process_comments()
# and table2asn() call pd.read_csv. Added so the vendored copy actually runs.
import pandas as pd

# [ncbisub-vendor] upstream: from suvtk import utils
if __package__:  # imported as vendor_suvtk.table2asn (python -m / engine)
    from . import utils
else:  # pragma: no cover - direct script debugging: python vendor_suvtk/table2asn.py
    import sys as _sys

    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from vendor_suvtk import utils


def process_comments(src_file, comments_file):
    """
    Processes comments by updating the comments file based on the source file.

    For each group of isolates, it updates the comments file with:
    - Extra data: `collection_date`, `geo_loc_name`, and `lat_lon` (copied from `Collection_date`,
      `geo_loc_name`, and `Lat_Lon` in the source file).
    - If duplicates exist, it updates:
        - The count of isolates.
        - The majority predicted genome type (taken from the comments file).
        - Sets the predicted genome structure to "segmented".

    Parameters
    ----------
    src_file : str
        The file path to the source file in tab-separated format.
    comments_file : str
        The file path to the comments file in tab-separated format.

    Returns
    -------
    None
    """
    # [ncbisub-vendor] click.echo -> print (no rich_click dependency)
    print("Reading source and comments files...")
    src_df = pd.read_csv(src_file, sep="\t")
    comments_df = pd.read_csv(comments_file, sep="\t")

    # Insert extra columns into comments_df after the first column 'StructuredCommentPrefix'
    prefix_col = "StructuredCommentPrefix"
    if prefix_col in comments_df.columns:
        # Find the first occurrence of the prefix column
        first_index = list(comments_df.columns).index(prefix_col)
        cols_to_add = ["collection_date", "geo_loc_name", "lat_lon"]
        for col in cols_to_add:
            if col not in comments_df.columns:
                first_index += 1
                comments_df.insert(first_index, col, "")
                print(f"Inserted column '{col}' after the first '{prefix_col}'.")
    else:
        print(
            f"Warning: '{prefix_col}' not found in comments file. Extra columns will be appended."
        )
        for col in ["collection_date", "geo_loc_name", "lat_lon"]:
            if col not in comments_df.columns:
                comments_df[col] = ""

    print("Grouping source file by 'Isolate'...")
    isolate_groups = src_df.groupby("Isolate")
    total_groups = len(isolate_groups)
    processed_groups = 0

    for isolate, group in isolate_groups:
        processed_groups += 1

        # Get extra data from the first row of the group
        collection_date = group.iloc[0]["Collection_date"]
        geo_loc_name = group.iloc[0]["geo_loc_name"]
        lat_lon = group.iloc[0]["Lat_Lon"]

        # Get the list of Sequence_IDs for the group
        seqids = group["Sequence_ID"].tolist()

        # Update extra fields for each Sequence_ID in this group
        for seqid in seqids:
            comments_df.loc[comments_df["Sequence_ID"] == seqid, "collection_date"] = (
                collection_date
            )
            comments_df.loc[comments_df["Sequence_ID"] == seqid, "geo_loc_name"] = (
                geo_loc_name
            )
            comments_df.loc[comments_df["Sequence_ID"] == seqid, "lat_lon"] = lat_lon

        # If more than one entry exists for this isolate, update duplicate-related fields
        if len(group) > 1:
            isolate_count = len(group)
            print(f"  Found {isolate_count} entries for isolate '{isolate}'.")

            # Compute the majority pred_genome_type from the corresponding rows in comments_df
            subset_comments = comments_df[comments_df["Sequence_ID"].isin(seqids)]
            if (
                not subset_comments.empty
                and "pred_genome_type" in subset_comments.columns
            ):
                majority_genome_type = subset_comments["pred_genome_type"].mode()[0]
                print(
                    f"  Majority 'pred_genome_type' for isolate '{isolate}' is '{majority_genome_type}'."
                )
            else:
                majority_genome_type = "uncharacterized"
                print(
                    f"  No 'pred_genome_type' found for isolate '{isolate}' in comments."
                )

            # Update additional fields for each Sequence_ID in this group
            for seqid in seqids:
                comments_df.loc[
                    comments_df["Sequence_ID"] == seqid, "number_contig"
                ] = isolate_count
                comments_df.loc[
                    comments_df["Sequence_ID"] == seqid, "pred_genome_type"
                ] = majority_genome_type
                comments_df.loc[
                    comments_df["Sequence_ID"] == seqid, "pred_genome_struc"
                ] = "segmented"
        else:
            isolate_count = len(group)
            for seqid in seqids:
                comments_df.loc[
                    comments_df["Sequence_ID"] == seqid, "number_contig"
                ] = isolate_count

    # Rename the duplicate StructuredCommentPrefix column if needed
    comments_df.rename(
        columns={
            "StructuredCommentPrefix.1": "StructuredCommentPrefix",
        },
        inplace=True,
    )
    comments_df.to_csv(comments_file, sep="\t", index=False)
    print("Comments file updated and saved.")


# [ncbisub-vendor] new helper: resolve the table2asn executable.
# Precedence: explicit argument -> TABLE2ASN_BIN env -> PATH lookup.
def resolve_table2asn(table2asn_bin=None):
    """Return the table2asn executable path.

    Parameters
    ----------
    table2asn_bin : str or None
        Explicit executable or directory. If given, it must exist.

    Returns
    -------
    str
        Absolute-ish path to the executable.

    Raises
    ------
    RuntimeError
        If the explicit path is invalid or no executable can be found.
    """
    explicit = str(table2asn_bin or "").strip().strip('"')
    if explicit:
        if os.path.isdir(explicit):
            for name in ("table2asn.exe", "table2asn",
                         "linux64.table2asn", "mac.table2asn"):
                cand = os.path.join(explicit, name)
                if os.path.isfile(cand):
                    return cand
            raise RuntimeError("table2asn not found in directory: %s" % explicit)
        if os.path.isfile(explicit):
            return explicit
        raise RuntimeError("table2asn not found: %s" % explicit)

    env_value = str(os.environ.get("TABLE2ASN_BIN", "")).strip().strip('"')
    if env_value:
        if os.path.isdir(env_value):
            for name in ("table2asn.exe", "table2asn",
                         "linux64.table2asn", "mac.table2asn"):
                cand = os.path.join(env_value, name)
                if os.path.isfile(cand):
                    return cand
        elif os.path.isfile(env_value):
            return env_value

    found = shutil.which("table2asn")
    if found:
        return found
    raise RuntimeError(
        "table2asn executable not found (set TABLE2ASN_BIN or put it on PATH)")


def _is_ascii_path(path):
    try:
        return str(path).isascii()
    except Exception:  # pragma: no cover - 防御
        return False


def _ascii_stage_dir(prefix="ncbisub_vendor_t2a_"):
    """Create a temporary directory whose absolute path is ASCII-only.

    The reference Windows table2asn returns rc=3 for any CJK/Unicode path
    argument, so inputs/outputs under packages/<中文> must be staged first.
    """
    candidates = [
        tempfile.gettempdir(),
        os.environ.get("TEMP"),
        os.environ.get("TMP"),
        "/tmp",
        os.path.join(os.environ.get("SystemDrive", "C:") + os.sep, "Temp"),
        os.path.join(os.environ.get("SystemDrive", "C:") + os.sep,
                     "Windows", "Temp"),
    ]
    seen = set()
    for raw in candidates:
        if not raw or not _is_ascii_path(raw):
            continue
        base = os.path.abspath(raw)
        if base in seen:
            continue
        seen.add(base)
        if not os.path.isdir(base):
            continue
        try:
            stage = tempfile.mkdtemp(prefix=prefix, dir=base)
        except OSError:
            continue
        if _is_ascii_path(stage):
            return stage
        shutil.rmtree(stage, ignore_errors=True)
    raise RuntimeError(
        "no ASCII-only temporary directory available for table2asn")


def _atomic_copy_file(src, dst):
    parent = os.path.dirname(os.path.abspath(dst))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".t2a_copy_", dir=parent)
    os.close(fd)
    try:
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


# [ncbisub-vendor] upstream was a @click.command; now a plain function.
# Signature adds ``table2asn_bin`` so callers can point at a specific build.
def table2asn(input, output, src_file, features, template, comments,
              table2asn_bin=None):
    """This command generates a .sqn file that you can send to gb-sub@ncbi.nlm.nih.gov.

    Parameters match the upstream CLI options. ``output`` is a prefix; the
    function writes ``output + ".sqn"`` and ``output + ".val"``.

    Returns
    -------
    dict
        ``{rc, cmd, stdout, stderr, sqn, val, unexpected, ok}``.
    """
    # Process the comments file based on the src_file
    process_comments(src_file, comments)

    # [ncbisub-vendor] resolve the binary and prepend its directory to PATH
    # (the Windows build needs sibling DLLs; upstream relied on PATH).
    t2a_bin = resolve_table2asn(table2asn_bin)
    bindir = os.path.dirname(os.path.abspath(t2a_bin))
    env = os.environ.copy()
    env["PATH"] = bindir + os.pathsep + env.get("PATH", "")

    # [ncbisub-vendor] table2asn.exe returns rc=3 when any path argument
    # contains non-ASCII characters (e.g. the workspace path D:/桌面/...).
    # Stage inputs/outputs in an ASCII-only temp dir, run, then copy results
    # back atomically so package contents and filenames stay unchanged.
    stage_dir = None
    run_input, run_src_file, run_features = input, src_file, features
    run_template, run_comments, run_output = template, comments, output
    out_base = os.path.basename(str(output).rstrip("/\\")) or "submission"
    needs_stage = not all(
        _is_ascii_path(os.path.abspath(p))
        for p in (input, output, src_file, features, template, comments))
    if needs_stage:
        stage_dir = _ascii_stage_dir()
        try:
            def _stage(src, name):
                dst = os.path.join(stage_dir, name)
                shutil.copyfile(src, dst)
                return dst

            run_input = _stage(input, "sequences.fsa")
            run_src_file = _stage(src_file, "source.src")
            run_features = _stage(features, "featuretable.tbl")
            run_template = _stage(template, "template.sbt")
            run_comments = _stage(comments, "comments.cmt")
            out_base = "submission" if not _is_ascii_path(out_base) else out_base
            run_output = os.path.join(stage_dir, out_base)
        except Exception:
            shutil.rmtree(stage_dir, ignore_errors=True)
            raise

    # [ncbisub-vendor] build an argv list instead of the upstream shell string
    # so paths containing spaces (e.g. D:/桌面/...) survive on Windows.
    cmd = [
        t2a_bin,
        "-i", run_input,
        "-o", run_output + ".sqn",
        "-t", run_template,
        "-f", run_features,
        "-src-file", run_src_file,
        "-w", run_comments,
        "-V", "vb",   # Check for errors
        "-a", "s",    # allow multifasta file
    ]

    try:
        try:
            proc = subprocess.run(
                cmd, cwd=bindir, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace",
                check=False,
            )
        except OSError as exc:
            raise RuntimeError("failed to start table2asn (%s): %s"
                               % (t2a_bin, exc))

        if stage_dir is not None:
            for name in os.listdir(stage_dir):
                if not name.startswith(out_base + "."):
                    continue
                srcf = os.path.join(stage_dir, name)
                if not os.path.isfile(srcf):
                    continue
                dst = output + name[len(out_base):]
                _atomic_copy_file(srcf, dst)
    finally:
        if stage_dir is not None:
            shutil.rmtree(stage_dir, ignore_errors=True)

    sqn_path = output + ".sqn"
    val_path = output + ".val"
    unexpected = []
    # [ncbisub-vendor] ignore blank lines; upstream flagged them as errors.
    if os.path.isfile(val_path):
        with open(val_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f.readlines():
                if not line.strip():
                    continue
                if line.startswith("Warning") or line.startswith("Info"):
                    # print(f"{line}")
                    continue
                unexpected.append(line.rstrip("\n"))
                print("UNEXPECTED ERROR -- %s" % line.rstrip("\n"))

    sqn_ok = os.path.isfile(sqn_path) and os.path.getsize(sqn_path) > 0
    if not unexpected and proc.returncode == 0 and sqn_ok:
        print("No major errors reported for Genbank submission")

    return {
        "rc": proc.returncode,
        "cmd": cmd,
        "stdout": proc.stdout or "",
        "stderr": proc.stderr or "",
        "sqn": sqn_path if sqn_ok else None,
        "val": val_path if os.path.isfile(val_path) else None,
        "unexpected": unexpected,
        "ok": proc.returncode == 0 and sqn_ok,
    }


# [ncbisub-vendor] argparse entry point for direct debugging:
#   python -m vendor_suvtk.table2asn -i in.fsa -o out_prefix -s x.src \
#       -f x.tbl -t x.sbt -c x.cmt
def _build_parser():
    import argparse

    parser = argparse.ArgumentParser(
        description="Generate .sqn submission for Genbank.")
    parser.add_argument("-i", "--input", required=True,
                        help="Input fasta file")
    parser.add_argument("-o", "--output", required=True,
                        help="Output prefix")
    parser.add_argument("-s", "--src-file", required=True,
                        help="File with Source modifiers (.src).")
    parser.add_argument("-f", "--features", required=True,
                        help="Feature table file (.tbl).")
    parser.add_argument("-t", "--template", required=True,
                        help="Template file with author information (.sbt).")
    parser.add_argument("-c", "--comments", required=True,
                        help="Structured comment file (.cmt) with MIUVIG information.")
    parser.add_argument("--table2asn-bin", default=None,
                        help="table2asn executable (default: TABLE2ASN_BIN or PATH).")
    return parser


def _cli(argv=None):
    args = _build_parser().parse_args(argv)
    result = table2asn(
        input=args.input, output=args.output, src_file=args.src_file,
        features=args.features, template=args.template, comments=args.comments,
        table2asn_bin=args.table2asn_bin)
    print("rc=%s sqn=%s val=%s" % (result["rc"], result["sqn"], result["val"]))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_cli())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end check for the NCBI export route (src/db_builder/orf_annotation).

Run from the module directory:

    python -I tests/test_ncbi_export.py

It builds a throw-away ORFANN_JOBS directory (no writes to src/db_builder/orf_annotation/jobs),
imports app.py, and exercises GET /ncbi_export/<job_id> through Flask's test
client.  Prints the real zip members / .tbl / check table it got back.
"""

import csv
import io
import json
import os
import shutil
import sys
import tempfile
import zipfile

MODULE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOBS = tempfile.mkdtemp(prefix="orfann_jobs_test_")
os.environ["ORFANN_JOBS"] = JOBS
os.environ["ORFANN_NO_SWEEP"] = "1"
sys.path.insert(0, MODULE_DIR)

import app  # noqa: E402
import ncbi_product_check  # noqa: E402

HEADER = app.ORF_COLS + ["is_gene_call", "call_reason"]
LONG = "A" * 245


def row(orf_id, genome, strand, start, end, product):
    rec = {c: "" for c in HEADER}
    rec.update({
        "orf_id": orf_id, "genome": genome, "strand": strand,
        "start": str(start), "end": str(end), "length": str(end - start + 1),
        "verbatim": "", "canonical_function": product, "tier": "E0_unannotated",
        "is_gene_call": "0", "call_reason": "no_evidence",
    })
    return rec


ROWS = [
    row("G1_1+_10_60", "G1", "+", 10, 60, "putative replicase"),
    row("G1_1-_100_150", "G1", "-", 100, 150, "putative coat protein"),
    row("G1_1+_160_210", "G1", "+", 160, 210, "ORF7"),
    row("G1_1+_220_270", "G1", "+", 220, 270, "  bad%name"),
    row("G1_1+_280_300", "G1", "+", 280, 300, "\u03b1-protein"),
    row("G2_1+_10_60", "G2", "+", 10, 60, LONG),
    row("G2_1+_70_120", "G2", "+", 70, 120, ""),
    row("G2_1+_130_180", "G2", "+", 130, 180, "double  space protein"),
    row("G2_1+_190_240", "G2", "+", 190, 240, "a;b"),
]

FASTA = (
    ">G1 synthetic_segment_1\n" + ("ACGT" * 75) + "\n"
    ">G2 synthetic_segment_2\n" + ("TTGA" * 75) + "\n"
)


def make_job(job_id, rows):
    d = os.path.join(JOBS, job_id)
    os.makedirs(d)
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump({"job": job_id, "title": "test job", "created": "2026-11-02 00:00:00",
                   "genomes": [{"id": "G1", "length": 300}], "n_orfs": len(rows)}, fh)
    with open(os.path.join(d, "orfs_annotated.tsv"), "w", encoding="utf-8",
              newline="\n") as fh:
        fh.write("\t".join(HEADER) + "\n")
        for r in rows:
            fh.write("\t".join(r.get(c, "") for c in HEADER) + "\n")
    if rows:
        with open(os.path.join(d, "genomes.fna"), "w", encoding="utf-8",
                  newline="\n") as fh:
            fh.write(FASTA)
    return d


def main():
    checks = 0
    make_job("jtestncbi0001", ROWS)
    make_job("jtestempty0002", [])
    client = app.app.test_client()

    # 1) export route -> zip
    resp = client.get("/ncbi_export/jtestncbi0001")
    assert resp.status_code == 200, resp.status_code
    assert resp.mimetype == "application/zip", resp.mimetype
    cd = resp.headers.get("Content-Disposition", "")
    assert "jtestncbi0001_ncbi_submission.zip" in cd, cd
    zf = zipfile.ZipFile(io.BytesIO(resp.data))
    names = zf.namelist()
    assert names == ["submit.fsa", "submit.tbl", "ncbi_product_check.tsv",
                     "README.txt"], names
    checks += 1
    print("PASS zip members:", names)
    print("PASS Content-Disposition:", cd)

    fsa = zf.read("submit.fsa").decode("utf-8")
    tbl = zf.read("submit.tbl").decode("utf-8")
    chk = zf.read("ncbi_product_check.tsv").decode("utf-8")
    readme = zf.read("README.txt").decode("utf-8")

    fsa_lines = fsa.splitlines()
    assert fsa_lines[0] == ">G1" and ">G2" in fsa_lines, fsa_lines[:3]
    checks += 1
    print("PASS submit.fsa records:",
          [line for line in fsa_lines if line.startswith(">")])

    assert ">Feature G1" in tbl and ">Feature G2" in tbl
    assert "150\t100\tCDS" in tbl, "minus strand must be start>end"
    assert "product\tputative coat protein" in tbl
    assert "transl_table\t11" in tbl
    checks += 1
    print("PASS submit.tbl minus-strand line present: '150\\t100\\tCDS'")
    print("--- submit.tbl (first 12 lines) ---")
    print("\n".join(tbl.splitlines()[:12]))

    report = list(csv.DictReader(io.StringIO(chk), delimiter="\t"))
    by_id = {r["orf_id"]: r for r in report}
    assert list(report[0].keys()) == ["orf_id", "genome", "product",
                                      "warning_codes", "warning_messages"]
    assert "putative_mixed" in by_id["G1_1+_10_60"]["warning_codes"]
    assert by_id["G1_1-_100_150"]["warning_codes"] == ""
    assert "bare_orf" in by_id["G1_1+_160_210"]["warning_codes"]
    codes4 = by_id["G1_1+_220_270"]["warning_codes"]
    assert all(c in codes4 for c in ("forbidden_char", "outer_space",
                                     "double_space")), codes4
    assert "non_ascii" in by_id["G1_1+_280_300"]["warning_codes"]
    assert "too_long" in by_id["G2_1+_10_60"]["warning_codes"]
    assert by_id["G2_1+_70_120"]["warning_codes"] == ""      # empty product: no warning
    assert "double_space" in by_id["G2_1+_130_180"]["warning_codes"]
    assert "forbidden_char" in by_id["G2_1+_190_240"]["warning_codes"]
    checks += 1
    print("PASS ncbi_product_check.tsv codes:", {
        k: v["warning_codes"] for k, v in by_id.items()})
    print("--- ncbi_product_check.tsv (first 5 lines) ---")
    print("\n".join(chk.splitlines()[:5]))

    assert len(readme.splitlines()) == 2, readme
    assert readme.startswith("Generated: ") and "table2asn" in readme
    checks += 1
    print("PASS README.txt:\n" + readme)

    # 2) job page renders the u() link to the new route
    page = client.get("/genome/jtestncbi0001")
    assert page.status_code == 200, page.status_code
    body = page.get_data(as_text=True)
    assert 'href="/ncbi_export/jtestncbi0001"' in body, "link missing on job page"
    assert "NCBI 提交导出" in body
    checks += 1
    print("PASS job page link: href=\"/ncbi_export/jtestncbi0001\" + label present")

    # 2b) nginx-style prefix must flow through u() into the link
    pref = client.get("/genome/jtestncbi0001",
                      headers={"X-Forwarded-Prefix": "/orfann"})
    assert pref.status_code == 200, pref.status_code
    assert 'href="/orfann/ncbi_export/jtestncbi0001"' in pref.get_data(as_text=True)
    checks += 1
    print("PASS prefixed link: href=\"/orfann/ncbi_export/jtestncbi0001\"")

    # 2c) real 334-row fixture (tests/demo3/run2) through the same route
    demo_job = os.path.join(JOBS, "jtestdemo0003")
    os.makedirs(demo_job)
    src = os.path.join(MODULE_DIR, "tests", "demo3")
    shutil.copy(os.path.join(src, "run2", "orfs_annotated.tsv"), demo_job)
    shutil.copy(os.path.join(src, "genomes.fna"), demo_job)
    with open(os.path.join(demo_job, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump({"job": "jtestdemo0003", "title": "demo3", "created": "x"}, fh)
    resp = client.get("/ncbi_export/jtestdemo0003")
    assert resp.status_code == 200, resp.status_code
    dz = zipfile.ZipFile(io.BytesIO(resp.data))
    dtbl = dz.read("submit.tbl").decode("utf-8")
    dfsa = dz.read("submit.fsa").decode("utf-8")
    dchk = dz.read("ncbi_product_check.tsv").decode("utf-8")
    n_rows = len(dchk.splitlines()) - 1
    n_feat = sum(1 for line in dtbl.splitlines() if line.endswith("\tCDS"))
    n_gen = sum(1 for line in dfsa.splitlines() if line.startswith(">"))
    assert n_rows == 334, n_rows
    assert n_feat == 334, n_feat
    assert n_gen == 3, n_gen
    checks += 1
    print("PASS demo3 fixture: %d rows -> %d CDS features / %d genomes"
          % (n_rows, n_feat, n_gen))

    # 3) unknown job -> 404 JSON
    resp = client.get("/ncbi_export/jdoesnotexist")
    assert resp.status_code == 404, resp.status_code
    assert resp.get_json()["error"] == "unknown job", resp.get_json()
    checks += 1
    print("PASS unknown job -> 404", resp.get_json())

    # 4) job with header-only tsv -> 400 JSON
    resp = client.get("/ncbi_export/jtestempty0002")
    assert resp.status_code == 400, resp.status_code
    assert "no ORF rows" in resp.get_json()["error"], resp.get_json()
    checks += 1
    print("PASS empty job -> 400", resp.get_json())

    # 5) checker unit probe: accepted hedge phrasing is not flagged
    assert ncbi_product_check.check_product("putative coat protein") == []
    assert ncbi_product_check.check_product("replicase-like protein") == []
    assert [w["code"] for w in
            ncbi_product_check.check_product("putative helicase")] == ["putative_mixed"]
    checks += 1
    print("PASS checker phrasing probe (accepted vs putative_mixed)")

    print("\nALL %d CHECKS PASSED" % checks)


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(JOBS, ignore_errors=True)

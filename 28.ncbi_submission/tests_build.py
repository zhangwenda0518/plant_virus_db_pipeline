#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests_build.py -- 28.ncbi_submission 的真实执行测试。

覆盖：
  * sanitize / metadata 校验（缺列、缺 organism 带行号）
  * write_fsa / write_tbl（5 列、负链 start>end、multi-span warning、
    defline [gcode=N] + Bioproject/Biosample/SRA/isolation_source/topology）
  * write_sbt / write_cmt（isolate Genome-Assembly-Data ↔ metagenome MIUVIG
    双向分型）/ make_bankit_table
  * parse_val
  * build_package 全流程（未配置 table2asn + 真实 table2asn）
  * Flask test_client：上传路径 /api/build → /package/<id> → /zip → 下载
  * job 路径：本地假 orfann + metabuli HTTP 服务，验证 seqid 对齐、降级与
    未分类 contig 的确定性占位种名（{genus} sp. ctXXXX）
  * vendor_suvtk：导入独立性（卸载 suvtk 后仍可用）、engine=suvtk-vendor
    全链（comments → table2asn → .sqn/.val）、ImportError 回落
  * /api/gbk2tbl：table2asn 产物 .gbf → .tbl 下载 + X-Gbk2tbl-Stats 摘要

运行::

    python tests_build.py

TABLE2ASN_BIN 未设置时自动尝试本机参考 exe：
D:/桌面/植物病毒分析平台/3rd/tools/table2asn/table2asn.exe
找不到就明确打印“未验证 .sqn”。
"""

from __future__ import annotations

import hashlib
import io
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")
REF_T2A = r"D:/桌面/植物病毒分析平台/3rd/tools/table2asn/table2asn.exe"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover
    pass

if HERE not in sys.path:
    sys.path.insert(0, HERE)

import build_submission as bs  # noqa: E402

PASSED = []
FAILED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("[PASS] %s" % name)
    else:
        FAILED.append(name)
        print("[FAIL] %s%s" % (name, ("  <<< " + str(detail)) if detail else ""))


def section(title):
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def read(path, mode="r"):
    with open(path, mode, **({} if "b" in mode else
                             {"encoding": "utf-8", "errors": "replace"})) as fh:
        return fh.read()


#: main() 会先 pop TABLE2ASN_BIN 再取 t2a；在导入时先记住命令行传入的值，
#: 否则服务器上用 `TABLE2ASN_BIN=... python tests_build.py` 会丢掉路径，
#: 导致 section 18/19/21 退化成 not_configured / SKIP。
_INITIAL_T2A = os.environ.get("TABLE2ASN_BIN", "").strip()


def t2a_path():
    p = os.environ.get("TABLE2ASN_BIN", "").strip() or _INITIAL_T2A
    if p and os.path.isfile(p):
        return p
    if os.path.isfile(REF_T2A):
        return REF_T2A
    return None


def val_text(pkg_dir, pkg_id):
    path = os.path.join(pkg_dir, pkg_id + ".val")
    return read(path) if os.path.isfile(path) else ""


def main():
    # 测试里不启动 TTL 守护线程；suvtk/table2asn 由各测试显式开关。
    os.environ["NCBISUB_NO_SWEEP"] = "1"
    os.environ.pop("SUVTK_BIN", None)
    os.environ.pop("TABLE2ASN_BIN", None)

    section("0. fixtures")
    proc = subprocess.run([sys.executable, "-I",
                           os.path.join(FIX, "make_fixture.py")],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    print(proc.stdout.strip())
    if proc.returncode != 0:
        print(proc.stderr)
    check("make_fixture.py rc=0", proc.returncode == 0, proc.stderr[-800:])

    fasta_text = read(os.path.join(FIX, "fixture_genomes.fna"))
    genomes = {bs.sanitize_seqid(n): s
               for n, _d, s in bs.parse_fasta(fasta_text, "fixture_genomes.fna")}
    check("fixture genomes = 2", len(genomes) == 2, list(genomes))
    check("fixture genome length ~3kb",
          all(2800 <= len(s) <= 3200 for s in genomes.values()),
          {k: len(v) for k, v in genomes.items()})

    meta_rows, meta_w = bs.load_metadata_tsv(
        os.path.join(FIX, "fixture_metadata.tsv"))
    check("metadata rows = 2", len(meta_rows) == 2, meta_w)
    _h, orf_rows = bs.parse_tsv_text(
        read(os.path.join(FIX, "fixture_orfs.tsv")), "fixture_orfs.tsv")
    cds_rows, cds_w = bs.orfs_to_cds_rows(orf_rows, "fixture_orfs.tsv")
    check("ORF rows = 6 (2 genomes x 3 CDS)", len(cds_rows) == 6, cds_w)
    check("negative-strand CDS present",
          sum(1 for r in cds_rows if r["strand"] == "-") == 2)

    section("1. sanitize_seqid")
    check("spaces/pipe/slash/backslash -> _",
          bs.sanitize_seqid("a b|c/d\\e") == "a_b_c_d_e",
          bs.sanitize_seqid("a b|c/d\\e"))
    check("dots/dashes kept", bs.sanitize_seqid("NC_001841.1") == "NC_001841.1")
    check("empty -> genome", bs.sanitize_seqid("///") == "genome",
          bs.sanitize_seqid("///"))

    section("2. metadata validation (line numbers)")
    tmp = tempfile.mkdtemp(prefix="ncbisub_test_")
    try:
        bad_cols = os.path.join(tmp, "bad_cols.tsv")
        write_text = "sequence_name\tnote\nx\ty\n"
        with open(bad_cols, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(write_text)
        try:
            bs.load_metadata_tsv(bad_cols)
            err1 = None
        except bs.BuildError as exc:
            err1 = str(exc)
        check("missing required column raises with column name",
              bool(err1) and "organism" in err1 and "第 1 行" in err1, err1)
        print("       message:", err1)

        bad_row = os.path.join(tmp, "bad_row.tsv")
        with open(bad_row, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("sequence_name\torganism\nx\t\n")
        try:
            bs.load_metadata_tsv(bad_row)
            err2 = None
        except bs.BuildError as exc:
            err2 = str(exc)
        check("missing organism raises with line number",
              bool(err2) and "第 2 行" in err2, err2)
        print("       message:", err2)

        section("3. write_fsa")
        fsa_text, fsa_w = bs.write_fsa(genomes, meta_rows, "RNA")
        first_line = fsa_text.splitlines()[0]
        expect = (">TSWV_fixture_seg1 [organism=Tomato spotted wilt virus] "
                  "[gcode=11] [isolate=FIX1] [strain=L] [mol_type=genomic RNA] "
                  "[host=Solanum lycopersicum] [country=China] "
                  "[collection_date=2026-05-10] [Bioproject=PRJNA123456] "
                  "[Biosample=SAMN123456] [SRA=SRR1234567] "
                  "[isolation_source=leaf] [topology=linear] "
                  "[note=synthetic fixture]")
        check("defline carries [organism=..] + [gcode=11] + all qualifiers",
              first_line == expect, first_line)
        check("[gcode=N] sits right after organism",
              "[organism=Tomato spotted wilt virus] [gcode=11]" in first_line,
              first_line)
        check("defline line 2 has [organism=..]",
              fsa_text.splitlines()[0].find("[organism=") >= 0)
        second_line = [ln for ln in fsa_text.splitlines()
                       if ln.startswith(">CMV")][0]
        check("empty new qualifiers are not written (SRA/isolation_source)",
              "[SRA=" not in second_line
              and "[isolation_source=" not in second_line
              and "[Bioproject=PRJNA123456]" in second_line
              and "[Biosample=SAMN123457]" in second_line
              and "[topology=linear]" in second_line, second_line)
        fsa_g4, _w4 = bs.write_fsa(genomes, meta_rows, "RNA", transl_table=4)
        check("write_fsa transl_table overrides [gcode=4]",
              "[gcode=4]" in fsa_g4.splitlines()[0], fsa_g4.splitlines()[0])
        seq_blocks, cur = {}, None
        for ln in fsa_text.splitlines():
            if ln.startswith(">"):
                cur = ln[1:].split()[0]
                seq_blocks[cur] = []
            elif cur:
                seq_blocks[cur].append(ln)
        check("sequence wrapped at 70 columns",
              all(len(ln) <= 70 for lines in seq_blocks.values()
                  for ln in lines)
              and all(len(ln) == 70 for lines in seq_blocks.values()
                      for ln in lines[:-1]),
              {k: sorted({len(x) for x in v}) for k, v in seq_blocks.items()})
        check("fsa sequences round-trip to genomes",
              all("".join(lines) == genomes[name]
                  for name, lines in seq_blocks.items()))

        section("4. write_tbl (5-column contract)")
        tbl_text, tbl_w = bs.write_tbl(cds_rows)
        feats = [ln for ln in tbl_text.splitlines()
                 if ln and not ln.startswith(">") and not ln.startswith("\t")]
        check("all feature lines are 3-column CDS",
              bool(feats) and all(len(ln.split("\t")) == 3 and
                                  ln.split("\t")[2] == "CDS" for ln in feats),
              feats[:3])
        check("3 features per genome (6 total)", len(feats) == 6, len(feats))
        neg = [r for r in cds_rows if r["strand"] == "-"][0]
        neg_line = "%d\t%d\tCDS" % (neg["end"], neg["start"])
        check("minus strand written as start>end", neg_line in tbl_text,
              neg_line)
        check("qualifier lines use 3 leading tabs",
              all(ln.startswith("\t\t\t") for ln in tbl_text.splitlines()
                  if ln.startswith("\t")))
        check("product qualifier present", "product\t" in tbl_text)
        check("transl_table\t11 present", "\t\t\ttransl_table\t11" in tbl_text)

        multi_rows = [{"seqid": "multi", "start": 1, "end": 10, "strand": "+",
                       "product": "x", "protein_id": "p1",
                       "spans": [(1, 10), (20, 30)]}]
        multi_text, multi_w = bs.write_tbl(multi_rows)
        check("multi-span falls back to single span + warning",
              "1\t30\tCDS" in multi_text and
              any("multi-span" in w for w in multi_w), multi_w)
        print("       warning:", multi_w[0] if multi_w else "(none)")

        section("5. write_sbt")
        sbt_text, sbt_w = bs.write_sbt({
            "project_name": "Fixture project",
            "submitter_name": "Doe, Jane",
            "submitter_email": "jane.doe@example.org",
            "affiliation": "Example Institute",
            "authors": "Doe, Jane, 张三",
        })
        check("sbt braces balanced",
              sbt_text.count("{") == sbt_text.count("}"))
        check("sbt keeps ASCII authors and drops non-ASCII",
              "jane.doe@example.org" in sbt_text and "Doe" in sbt_text
              and "张三" not in sbt_text and
              any("非 ASCII" in w for w in sbt_w), sbt_w)
        check("sbt has ASN.1 '--' revise comment",
              sbt_text.startswith("--") and "REVISE BEFORE SUBMISSION"
              in sbt_text)
        sbt_default, sbt_dw = bs.write_sbt({})
        check("sbt default placeholders produce warnings",
              len(sbt_dw) >= 4 and "submitter@example.org" in sbt_default,
              sbt_dw)

        section("6. write_cmt: source_kind dispatch (isolate default / metagenome)")
        # (a) 默认 isolate -> Genome-Assembly-Data + Genome-Annotation-Data
        gad_text, gad_w = bs.write_cmt(meta_rows, {
            "genome_type": "RNA",
            "sequencing_technology": "Illumina NovaSeq 6000",
            "assembly_method": "SPAdes",
            "assembly_version": "4.3.0",
            "project_name": "Fixture project",
        })
        gad_lines = [ln.split("\t") for ln in gad_text.splitlines()]
        gad_kv = {row[0]: row[1] for row in gad_lines if len(row) == 2}
        check("isolate cmt uses ##Genome-Assembly-Data-START## prefix",
              gad_lines[0] == ["StructuredCommentPrefix",
                               "##Genome-Assembly-Data-START##"], gad_lines[0])
        check("isolate cmt has END + Genome-Annotation-Data block",
              gad_kv.get("StructuredCommentSuffix") ==
              "##Genome-Annotation-Data-END##"
              and sum(1 for r in gad_lines
                      if r[0] == "StructuredCommentPrefix") == 2
              and any(r[1] == "##Genome-Assembly-Data-END##"
                      for r in gad_lines if len(r) == 2), gad_lines)
        check("isolate cmt Assembly Method formatted 'name v. version'",
              gad_kv.get("Assembly Method") == "SPAdes v. 4.3.0",
              gad_kv.get("Assembly Method"))
        check("isolate cmt Sequencing Technology + Annotation Software",
              gad_kv.get("Sequencing Technology") == "Illumina NovaSeq 6000"
              and gad_kv.get("Annotation Provider") == "plant_virus_db_pipeline"
              and gad_kv.get("Annotation Software", "").startswith(
                  "plant_virus_db_pipeline orfann;")
              and gad_kv.get("Annotation Software", "").count(";") == 2,
              gad_kv)
        check("isolate cmt omits Genome Coverage when not provided",
              "Genome Coverage" not in gad_kv
              and any("Annotation Software" in w for w in gad_w), gad_w)
        print("       isolate cmt warnings:", gad_w)
        gad_cov, _cov_w = bs.write_cmt(meta_rows, {
            "assembly_method": "SPAdes", "assembly_version": "4.3.0",
            "genome_coverage": "45.2"})
        check("isolate cmt writes Genome Coverage as '45.2x'",
              "Genome Coverage\t45.2x" in gad_cov, gad_cov)
        try:
            bs.write_cmt(meta_rows, {"source_kind": "bogus"})
            bad_kind = None
        except bs.BuildError as exc:
            bad_kind = str(exc)
        check("invalid source_kind raises BuildError",
              bool(bad_kind) and "source_kind" in bad_kind, bad_kind)

        # (b) metagenome -> MIUVIG:5.0-Data 表格（旧行为不变）
        cmt_text, cmt_w = bs.write_cmt(meta_rows, {
            "genome_type": "RNA",
            "source_kind": "metagenome",
            "sequencing_technology": "Illumina NovaSeq 6000",
            "assembly_method": "SPAdes",
            "assembly_version": "4.3.0",
            "assembly_parameters": "rnaviral",
            "project_name": "Fixture project",
        })
        cmt_lines = [ln.split("\t") for ln in cmt_text.splitlines()]
        header = cmt_lines[0]
        check("cmt header starts Sequence_ID + StructuredCommentPrefix",
              header[:2] == ["Sequence_ID", "StructuredCommentPrefix"], header[:2])
        check("cmt uses registered MIUVIG:5.0-Data prefix",
              all(row[1] == "MIUVIG:5.0-Data" for row in cmt_lines[1:]),
              cmt_lines[1][1] if len(cmt_lines) > 1 else None)
        idx = {name: i for i, name in enumerate(header)}
        row0 = cmt_lines[1]
        check("row-level collection_date/geo_loc_name/lat_lon present",
              row0[idx["collection_date"]] == "2026-05-10"
              and row0[idx["geo_loc_name"]] == "China: Beijing"
              and row0[idx["lat_lon"]] == "39.9 N 116.4 E", row0[-4:])
        asm = row0[idx["assembly_software"]]
        check("assembly_software is software;version;parameters",
              asm.count(";") == 2 and asm.startswith("SPAdes;4.3.0;"),
              asm)
        check("investigation_type present",
              idx.get("investigation_type") is not None
              and row0[idx["investigation_type"]] == "miuvig")
        cmt_alt, _alt_w = bs.write_cmt(meta_rows, {
            "source_kind": "metagenome",
            "structured_comment_prefix": "MIUVIG-1.0-Data"})
        check("structured_comment_prefix override works",
              cmt_alt.splitlines()[1].split("\t")[1] == "MIUVIG-1.0-Data")

        section("7. bankit_metadata.tsv")
        stats = bs.tbl_stats(tbl_text)
        bankit = bs.make_bankit_table(meta_rows, stats).splitlines()
        expect_cols = ["Sequence ID", "Organism", "Molecule", "Isolate",
                       "Strain", "Host", "Collection Date", "Country",
                       "Geo Location", "Lat-Lon", "BioProject", "BioSample",
                       "SRA", "Isolation Source", "Topology", "Note",
                       "CDS Count", "Total CDS Length"]
        check("bankit header exact (new cols before Note)",
              bankit[0].split("\t") == expect_cols, bankit[0])
        b0 = bankit[1].split("\t")
        check("bankit CDS count = 3 and length > 0",
              b0[16] == "3" and int(b0[17]) > 0, b0[16:])
        check("bankit new metadata columns carry values",
              b0[10] == "PRJNA123456" and b0[11] == "SAMN123456"
              and b0[12] == "SRR1234567" and b0[13] == "leaf"
              and b0[14] == "linear", b0[10:15])

        section("8. parse_val")
        val_file = os.path.join(tmp, "sample.val")
        with open(val_file, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("Info: valid [X] note\n"
                     "Warning: valid [W] something\n"
                     "Error: valid [E] something bad\n"
                     "Critical: valid [C] very bad\n")
        parsed = bs.parse_val(val_file)
        check("parse_val collects 2 errors / 1 warning",
              len(parsed["errors"]) == 2 and len(parsed["warnings"]) == 1,
              parsed)

        section("9. build_package without table2asn")
        out_root = os.path.join(tmp, "packages")
        base_inputs = {
            "genomes": genomes,
            "meta_rows": meta_rows,
            "cds_rows": cds_rows,
            "genome_type": "RNA",
            "project_name": "Fixture project",
            "submitter_name": "Doe, Jane",
            "submitter_email": "jane.doe@example.org",
            "affiliation": "Example Institute",
            "authors": ["Doe, Jane", "张三"],
            "file_level": {"sequencing_technology": "Illumina NovaSeq 6000",
                           "assembly_method": "SPAdes",
                           "assembly_version": "4.3.0"},
            "out_root": out_root,
            "t2a_bin": None,
        }
        pkg = bs.build_package(base_inputs)
        pkg_dir = pkg["package_dir"]
        names = {f["name"] for f in pkg["files"]}
        expected = {"sequences.fsa", "featuretable.tbl", "template.sbt",
                    "source.src", "comments.cmt", "bankit_metadata.tsv",
                    "README.txt"}
        check("package has all base artifacts",
              expected.issubset(names), sorted(names))
        check("table2asn status = not_configured",
              pkg["table2asn"] == "not_configured", pkg["table2asn"])
        check("package.json exists", os.path.isfile(
            os.path.join(pkg_dir, "package.json")))
        check("default source_kind = isolate + cmt_type Genome-Assembly-Data",
              pkg["source_kind"] == "isolate"
              and pkg["cmt_type"] == "Genome-Assembly-Data", pkg["cmt_type"])
        check("manifest records transl_table=11",
              pkg["transl_table"] == 11, pkg.get("transl_table"))

        section("10. real table2asn (.sqn + .val)")
        t2a = t2a_path()
        if not t2a:
            print("[SKIP] 未找到 table2asn；.sqn 生成未验证"
                  "（设置 TABLE2ASN_BIN 后重跑）")
        else:
            print("table2asn:", t2a)
            real_inputs = dict(base_inputs)
            real_inputs["t2a_bin"] = t2a
            real_inputs["date_str"] = time.strftime("%m-%d-%Y")
            real_pkg = bs.build_package(real_inputs)
            rdir, rpid = real_pkg["package_dir"], real_pkg["package_id"]
            sqn = os.path.join(rdir, rpid + ".sqn")
            check("real table2asn produced .sqn",
                  os.path.isfile(sqn) and os.path.getsize(sqn) > 0,
                  sqn)
            check("table2asn status = ok", real_pkg["table2asn"] == "ok",
                  real_pkg["table2asn"])
            check("val has 0 ERROR", not real_pkg["val"]["errors"],
                  real_pkg["val"]["errors"])
            real_val = val_text(rdir, rpid)
            check("isolate build: .val 0 ERROR and no GenCodeMismatch",
                  "Error:" not in real_val
                  and "GenCodeMismatch" not in real_val,
                  real_val[:300])
            check("isolate comments.cmt is Genome-Assembly-Data (not MIUVIG)",
                  "##Genome-Assembly-Data-START##" in read(
                      os.path.join(rdir, "comments.cmt"))
                  and "MIUVIG" not in read(
                      os.path.join(rdir, "comments.cmt")))
            check("isolate defline carries [gcode=11]",
                  "[gcode=11]" in read(os.path.join(rdir, "sequences.fsa")))
            print("\n--- table2asn stdout/stderr tail (real) ---")
            print(real_pkg["table2asn_output_tail"])
            print("--- %s.val (real) ---" % rpid)
            print(real_val.strip() or "(no .val: 0 messages)")
            print("--- end val ---\n")

            # 额外验证 comments.cmt 能被 table2asn 接受（-w），不进入交付包。
            cmt_sqn = os.path.join(rdir, "cmt_probe.sqn")
            probe = subprocess.run(
                [t2a, "-t", os.path.join(rdir, "template.sbt"),
                 "-i", os.path.join(rdir, "sequences.fsa"),
                 "-f", os.path.join(rdir, "featuretable.tbl"),
                 "-o", cmt_sqn, "-V", "v",
                 "-w", os.path.join(rdir, "comments.cmt")],
                cwd=os.path.dirname(os.path.abspath(t2a)),
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=600)
            probe_val = bs.parse_val(os.path.join(rdir, "cmt_probe.val"))
            check("comments.cmt accepted by table2asn -w",
                  os.path.isfile(cmt_sqn) and not probe_val["errors"],
                  probe_val["errors"])
            print("--- comments.cmt probe val (real) ---")
            print(read(os.path.join(rdir, "cmt_probe.val")).strip()
                  if os.path.isfile(os.path.join(rdir, "cmt_probe.val"))
                  else "(no val)")
            print("--- end probe val ---\n")

        section("11. Flask API: upload path + package page + zip + download")
        os.environ["NCBISUB_PACKAGES_DIR"] = os.path.join(tmp, "api_packages")
        os.environ.pop("TABLE2ASN_BIN", None)
        os.environ["NCBISUB_PREFIX"] = ""
        import ncbisub_api as api
        api.app.config["TESTING"] = True
        client = api.app.test_client()

        r = client.get("/healthz")
        check("GET /healthz -> 200 ok",
              r.status_code == 200 and r.get_json().get("status") == "ok",
              (r.status_code, r.data[:120]))

        r = client.get("/")
        check("GET / -> 200 form page",
              r.status_code == 200 and b"/api/build" in r.data, r.status_code)
        r = client.get("/", headers={"X-Forwarded-Prefix": "/ncbisub"})
        check("X-Forwarded-Prefix /ncbisub rewrites form action",
              r.status_code == 200 and b"/ncbisub/api/build" in r.data,
              r.status_code)

        data = {
            "genome_type": "RNA",
            "project_name": "API fixture",
            "submitter_name": "Doe, Jane",
            "submitter_email": "jane.doe@example.org",
            "affiliation": "Example Institute",
            "authors": "Doe, Jane, 张三",
            "fasta_upload": (io.BytesIO(read(
                os.path.join(FIX, "fixture_genomes.fna"), "rb")),
                "fixture_genomes.fna"),
            "orfs_tsv_upload": (io.BytesIO(read(
                os.path.join(FIX, "fixture_orfs.tsv"), "rb")),
                "fixture_orfs.tsv"),
            "metadata_tsv_upload": (io.BytesIO(read(
                os.path.join(FIX, "fixture_metadata.tsv"), "rb")),
                "fixture_metadata.tsv"),
        }
        r = client.post("/api/build", data=data,
                        content_type="multipart/form-data")
        j = r.get_json() or {}
        check("POST /api/build (multipart) -> 200", r.status_code == 200,
              (r.status_code, j.get("error")))
        pid = j.get("package_id", "")
        check("response has package_id/files/val/table2asn/warnings",
              bool(pid) and "files" in j and "val" in j
              and "table2asn" in j and "warnings" in j, list(j))
        check("API default source_kind=isolate / cmt_type recorded",
              j.get("source_kind") == "isolate"
              and j.get("cmt_type") == "Genome-Assembly-Data",
              (j.get("source_kind"), j.get("cmt_type")))
        check("upload build val clean", not (j.get("val") or {}).get("errors"),
              j.get("val"))

        r = client.get("/package/%s" % pid)
        check("GET /package/<id> -> 200 and lists files",
              r.status_code == 200 and b"sequences.fsa" in r.data
              and b"bankit_metadata.tsv" in r.data,
              (r.status_code, r.data[:200]))
        check("package page shows cmt type badge (source_kind)",
              b"Genome-Assembly-Data" in r.data
              and b"source_kind=isolate" in r.data, r.data[:200])

        r = client.get("/package/%s/zip" % pid)
        zip_ok = False
        members = []
        if r.status_code == 200:
            try:
                zf = zipfile.ZipFile(io.BytesIO(r.data))
                members = zf.namelist()
                zip_ok = "sequences.fsa" in members and "featuretable.tbl" in members
            except zipfile.BadZipFile:
                zip_ok = False
        check("GET /package/<id>/zip -> valid zip with fsa+tbl",
              r.status_code == 200 and zip_ok, (r.status_code, members))

        r = client.get("/package/%s/download/sequences.fsa" % pid)
        check("download sequences.fsa -> 200 FASTA",
              r.status_code == 200 and r.data.startswith(b">"),
              (r.status_code, r.data[:40]))
        r = client.get("/package/%s/download/README.txt" % pid)
        check("download README.txt -> 200", r.status_code == 200)
        r = client.get("/package/%s/download/..%%2Fpackage.json" % pid)
        check("download traversal rejected", r.status_code in (400, 404),
              r.status_code)
        r = client.get("/package/%s/download/nope.txt" % pid)
        check("missing file -> 404", r.status_code == 404, r.status_code)

        r = client.post("/api/build", json={})
        check("empty JSON build -> 400 with error",
              r.status_code == 400 and (r.get_json() or {}).get("error"),
              (r.status_code, r.data[:120]))

        if t2a:
            os.environ["TABLE2ASN_BIN"] = t2a
            data2 = {k: v for k, v in data.items()
                     if not k.endswith("_upload")}
            data2["project_name"] = "API with table2asn"
            for field, name in (("fasta_upload", "fixture_genomes.fna"),
                                ("orfs_tsv_upload", "fixture_orfs.tsv"),
                                ("metadata_tsv_upload",
                                 "fixture_metadata.tsv")):
                data2[field] = (io.BytesIO(read(os.path.join(FIX, name),
                                                "rb")), name)
            r = client.post("/api/build", data=data2,
                            content_type="multipart/form-data")
            j2 = r.get_json() or {}
            check("API honours TABLE2ASN_BIN -> table2asn ok",
                  r.status_code == 200 and j2.get("table2asn") == "ok",
                  (r.status_code, j2.get("table2asn"), j2.get("error")))
            check("API .sqn present in files",
                  any(name.endswith(".sqn") for name in j2.get("files", [])),
                  j2.get("files"))
            os.environ.pop("TABLE2ASN_BIN", None)

        section("12. Flask API: orfann job + metabuli alignment + degradation")
        zip_path = os.path.join(FIX, "fixture_orfann_export.zip")
        json_path = os.path.join(FIX, "fixture_metabuli_export.json")

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_GET(self):
                if self.path == "/ncbi_export/fixture_job":
                    body = read(zip_path, "rb")
                    ctype = "application/zip"
                elif self.path.startswith(
                        "/metabuli/submission_export/fixture_meta"):
                    body = read(json_path, "rb")
                    ctype = "application/json"
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        old_orfann = os.environ.get("ORFANN_BASE")
        old_meta = os.environ.get("METABULI_BASE")
        try:
            os.environ["ORFANN_BASE"] = base
            os.environ["METABULI_BASE"] = base
            r = client.post("/api/build", json={
                "orfann_job": "fixture_job",
                "metabuli_job": "fixture_meta",
                "genome_type": "RNA",
                "project_name": "Job fixture",
                "submitter_name": "Doe, Jane",
                "submitter_email": "jane.doe@example.org",
            })
            j = r.get_json() or {}
            check("job build -> 200", r.status_code == 200,
                  (r.status_code, j.get("error")))
            jpid = j.get("package_id", "")
            fsa = read(os.path.join(tmp, "api_packages", jpid,
                                    "sequences.fsa")) if jpid else ""
            check("job fsa organism comes from metabuli",
                  "[organism=Tomato spotted wilt virus]" in fsa
                  and "[organism=Cucumber mosaic virus]" in fsa, fsa[:220])
            tbl = read(os.path.join(tmp, "api_packages", jpid,
                                    "featuretable.tbl")) if jpid else ""
            check("job tbl kept verbatim from orfann",
                  tbl == read(os.path.join(FIX, "fixture_submit.tbl")),
                  len(tbl))

            r = client.post("/api/build", json={"orfann_job": "missing_job"})
            jm = r.get_json() or {}
            check("orfann 404 -> 400 with clear error",
                  r.status_code == 400 and "orfann" in (jm.get("error") or ""),
                  (r.status_code, jm.get("error")))
            r = client.post("/api/build", json={"orfann_job": "../etc"})
            check("illegal orfann job id -> 400",
                  r.status_code == 400
                  and "非法" in ((r.get_json() or {}).get("error") or ""),
                  (r.status_code, r.data[:120]))

            # 关闭 metabuli：连接拒绝 -> 降级但仍成功
            os.environ["METABULI_BASE"] = "http://127.0.0.1:%d" % _closed_port()
            r = client.post("/api/build", json={
                "orfann_job": "fixture_job",
                "metabuli_job": "fixture_meta",
                "project_name": "Degraded",
            })
            j = r.get_json() or {}
            check("metabuli down -> build still 200",
                  r.status_code == 200, (r.status_code, j.get("error")))
            check("metabuli down -> warning recorded",
                  any("metabuli" in w for w in j.get("warnings", [])),
                  j.get("warnings"))
        finally:
            srv.shutdown()
            srv.server_close()
            if old_orfann is None:
                os.environ.pop("ORFANN_BASE", None)
            else:
                os.environ["ORFANN_BASE"] = old_orfann
            if old_meta is None:
                os.environ.pop("METABULI_BASE", None)
            else:
                os.environ["METABULI_BASE"] = old_meta

        section("13. parse fsa deflines / source.src / rows_from_package")
        deflines = bs.parse_fsa_deflines(os.path.join(pkg_dir, "sequences.fsa"))
        check("parse_fsa_deflines returns per-seqid qualifier dict",
              len(deflines) == 2
              and deflines["TSWV_fixture_seg1"]["organism"]
              == "Tomato spotted wilt virus"
              and deflines["TSWV_fixture_seg1"]["note"] == "synthetic fixture",
              deflines)
        check("defline parser keeps values with spaces",
              deflines["CMV_fixture_seg2"]["host"] == "Cucumis sativus",
              deflines.get("CMV_fixture_seg2"))
        check("parse_fsa_deflines keeps [gcode] + new qualifiers",
              deflines["TSWV_fixture_seg1"].get("gcode") == "11"
              and deflines["TSWV_fixture_seg1"].get("Bioproject")
              == "PRJNA123456"
              and deflines["TSWV_fixture_seg1"].get("Biosample")
              == "SAMN123456"
              and deflines["TSWV_fixture_seg1"].get("SRA") == "SRR1234567"
              and deflines["TSWV_fixture_seg1"].get("isolation_source")
              == "leaf"
              and deflines["TSWV_fixture_seg1"].get("topology") == "linear",
              deflines.get("TSWV_fixture_seg1"))
        src_rows = bs.parse_source_src(os.path.join(pkg_dir, "source.src"))
        check("parse_source_src -> 2 row dicts with Sequence_ID",
              len(src_rows) == 2
              and src_rows[0]["Sequence_ID"] == "TSWV_fixture_seg1",
              src_rows[:1])
        rt_rows = bs.rows_from_package(pkg_dir)
        check("rows_from_package restores defline + package.json fields",
              len(rt_rows) == 2
              and rt_rows[0]["organism"] == "Tomato spotted wilt virus"
              and rt_rows[0]["geo_loc_name"] == "China: Beijing"
              and rt_rows[0]["isolate"] == "FIX1", rt_rows[:1])
        check("rows_from_package round-trips new qualifiers to row fields",
              rt_rows[0].get("bio_project") == "PRJNA123456"
              and rt_rows[0].get("bio_sample") == "SAMN123456"
              and rt_rows[0].get("sra") == "SRR1234567"
              and rt_rows[0].get("isolation_source") == "leaf"
              and rt_rows[0].get("topology") == "linear",
              rt_rows[0])
        level = bs.package_file_level(pkg_dir)
        check("package_file_level merges submission + cmt (behavior change: GAD)",
              level.get("project_name") == "Fixture project"
              and level.get("seq_meth") == "Illumina NovaSeq 6000"
              and level.get("submitter_email") == "jane.doe@example.org",
              level)

        section("14. CSV full replacement -> rebuild -> new defline/val")
        pdir = os.path.join(tmp, "api_packages", pid)
        # 重新分级用真实 table2asn（若有）
        if t2a:
            os.environ["TABLE2ASN_BIN"] = t2a
        else:
            os.environ.pop("TABLE2ASN_BIN", None)
        os.environ.pop("SUVTK_BIN", None)
        edit_rows = bs.rows_from_package(pdir)
        for row in edit_rows:
            if row["seqid"].startswith("TSWV"):
                row["organism"] = "Edited tomato virus"
            row["host"] = "Edited host"
            row["bio_project"] = "PRJNA123456"
            row["bio_sample"] = "SAMN123456"
            row["isolation_source"] = "root"
            row["topology"] = "linear"
        cols = ("sequence_name", "organism", "isolate", "strain", "mol_type",
                "host", "collection_date", "country", "geo_loc_name", "lat_lon",
                "note", "bio_project", "bio_sample", "sra",
                "isolation_source", "topology")
        csv_lines = [",".join(cols)]
        for row in edit_rows:
            csv_lines.append(",".join(row.get(c, "") for c in cols))
        csv_text = "\n".join(csv_lines) + "\n"
        r = client.post(
            "/package/%s/rebuild" % pid,
            data={"metadata_file": (io.BytesIO(csv_text.encode("utf-8")),
                                    "edited.csv"),
                  "project_name": "Edited project",
                  "submitter_name": "Doe, Jane",
                  "submitter_email": "jane.doe@example.org",
                  "affiliation": "Example Institute",
                  "authors": "Doe, Jane"},
            content_type="multipart/form-data")
        check("POST /package/<id>/rebuild (CSV) -> 200", r.status_code == 200,
              (r.status_code, r.data[:200]))
        check("rebuild response renders new revision",
              b"Rebuild #1" in r.data, r.data[:300])
        new_fsa = read(os.path.join(pdir, "sequences.fsa"))
        check("rebuild rewrites defline organism/host",
              "[organism=Edited tomato virus]" in new_fsa
              and "[host=Edited host]" in new_fsa, new_fsa[:300])
        check("rebuild keeps [gcode] + new qualifiers (round-trip)",
              "[gcode=11]" in new_fsa
              and "[Bioproject=PRJNA123456]" in new_fsa
              and "[Biosample=SAMN123456]" in new_fsa
              and "[isolation_source=root]" in new_fsa
              and "[topology=linear]" in new_fsa, new_fsa[:400])
        check("rebuild keeps comments.cmt type (Genome-Assembly-Data)",
              "##Genome-Assembly-Data-START##" in read(
                  os.path.join(pdir, "comments.cmt"))
              and "MIUVIG" not in read(os.path.join(pdir, "comments.cmt")))
        rebuilt = json.loads(read(os.path.join(pdir, "package.json")))
        check("package.json revisions=1 + revision_log entry",
              rebuilt.get("revisions") == 1
              and len(rebuilt.get("revision_log") or []) == 1
              and rebuilt["revision_log"][0]["mode"] == "csv",
              rebuilt.get("revision_log"))
        check("rebuild keeps tbl untouched and counts CDS",
              read(os.path.join(pdir, "featuretable.tbl"))
              == read(os.path.join(FIX, "fixture_submit.tbl"))
              or rebuilt["counts"]["cds"] == 6,
              rebuilt.get("counts"))
        if t2a:
            check("rebuild re-grades val via table2asn",
                  rebuilt.get("table2asn") == "ok"
                  and not (rebuilt.get("val") or {}).get("errors"),
                  (rebuilt.get("table2asn"), rebuilt.get("val")))
        else:
            check("rebuild without table2asn -> not_run grade",
                  rebuilt.get("table2asn") == "not_configured",
                  rebuilt.get("table2asn"))
        r = client.get("/package/%s/edit" % pid)
        check("GET /package/<id>/edit -> 200 form with rows",
              r.status_code == 200 and b"row_0_organism" in r.data
              and b"row_count" in r.data and b"Save" in r.data,
              r.status_code)

        # 部分编辑：只给 sequence_name + host，其他字段应保留现包值
        partial_rows = [{"sequence_name": row["sequence_name"],
                         "host": "Partial host"} for row in edit_rows]
        r = client.post("/package/%s/rebuild" % pid,
                        json={"rows": partial_rows})
        jp = r.get_json() or {}
        partial_fsa = read(os.path.join(pdir, "sequences.fsa"))
        check("partial JSON edit -> 200, revision 2",
              r.status_code == 200 and jp.get("revisions") == 2,
              (r.status_code, jp.get("revisions"), jp.get("error")))
        check("partial edit keeps unspecified fields",
              "[host=Partial host]" in partial_fsa
              and "[organism=Edited tomato virus]" in partial_fsa,
              partial_fsa[:300])

        section("15. sequence_name set mismatch -> 400 + diff")
        one_row_csv = ",".join(cols) + "\n" + ",".join(
            edit_rows[0].get(c, "") for c in cols) + "\n"
        r = client.post(
            "/package/%s/rebuild" % pid,
            data={"metadata_file": (io.BytesIO(one_row_csv.encode("utf-8")),
                                    "missing.csv")},
            content_type="multipart/form-data")
        body = r.get_data(as_text=True)
        check("subset CSV -> 400", r.status_code == 400, r.status_code)
        check("400 body contains missing IDs diff",
              "缺失" in body and "CMV_fixture_seg2" in body, body[:300])
        # JSON 模式同样 400 + error
        r = client.post("/package/%s/rebuild" % pid,
                        json={"rows": [bs.rows_from_package(pdir)[0]]})
        jm = r.get_json() or {}
        check("JSON subset -> 400 + error message",
              r.status_code == 400 and "缺失" in (jm.get("error") or ""),
              (r.status_code, jm.get("error")))

        section("16. pre_submit_checklist statuses")
        clean_items = {i["key"]: i for i in bs.pre_submit_checklist(pkg_dir)}
        check("clean package: organism/isolate/date ok",
              clean_items["organism"]["status"] == "ok"
              and clean_items["isolate"]["status"] == "ok"
              and clean_items["collection_date"]["status"] == "ok",
              clean_items)
        check("clean package: no table2asn -> val warn",
              clean_items["val"]["status"] == "warn",
              clean_items["val"])
        check("clean package: bio_project/bio_sample ok "
              "(behavior change: fixture now carries BioProject)",
              clean_items["bio_project_bio_sample"]["status"] == "ok",
              clean_items["bio_project_bio_sample"])
        check("clean package: placeholders ok",
              clean_items["placeholders"]["status"] == "ok",
              clean_items["placeholders"])

        bad_genomes = {
            "bad_a": genomes["TSWV_fixture_seg1"],
            "bad_b": genomes["CMV_fixture_seg2"],
            "bad_c": genomes["TSWV_fixture_seg1"],
        }
        bad_meta = [
            {"sequence_name": "bad_a", "organism": "unclassified virus",
             "isolate": "I1", "collection_date": ""},
            {"sequence_name": "bad_b", "organism": "Same virus",
             "isolate": "I2", "collection_date": ""},
            {"sequence_name": "bad_c", "organism": "Same virus",
             "isolate": "I3", "collection_date": ""},
        ]
        bad_pkg = bs.build_package({
            "genomes": bad_genomes, "meta_rows": bad_meta,
            "genome_type": "RNA", "project_name": "", "submitter_name": "",
            "submitter_email": "", "affiliation": "", "authors": "",
            "out_root": os.path.join(tmp, "bad_packages"), "t2a_bin": None,
            "suvtk_bin": None,
        })
        bad_items = {i["key"]: i for i in bs.pre_submit_checklist(
            bad_pkg["package_dir"])}
        check("bad package: placeholders fail",
              bad_items["placeholders"]["status"] == "fail",
              bad_items["placeholders"])
        check("bad package: unclassified organism fail",
              bad_items["organism"]["status"] == "fail",
              bad_items["organism"])
        check("bad package: conflicting isolates fail",
              bad_items["isolate"]["status"] == "fail",
              bad_items["isolate"])
        check("bad package: missing dates warn",
              bad_items["collection_date"]["status"] == "warn",
              bad_items["collection_date"])
        check("bad package: no BioProject/BioSample -> warn",
              bad_items["bio_project_bio_sample"]["status"] == "warn",
              bad_items["bio_project_bio_sample"])

        section("17. package TTL sweeper")
        old_ttl = os.environ.get("PACKAGE_TTL_HOURS")
        old_pkgs = os.environ.get("NCBISUB_PACKAGES_DIR")
        ttl_root = os.path.join(tmp, "ttl_packages")
        os.makedirs(ttl_root, exist_ok=True)
        os.environ["NCBISUB_PACKAGES_DIR"] = ttl_root
        os.environ["PACKAGE_TTL_HOURS"] = "0.001"    # 3.6 s
        old_dir = os.path.join(ttl_root, "pkg_ttl_old")
        os.makedirs(old_dir)
        with open(os.path.join(old_dir, "package.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{}")
        stale = time.time() - 10
        os.utime(old_dir, (stale, stale))
        fresh_dir = os.path.join(ttl_root, "pkg_ttl_fresh")
        os.makedirs(fresh_dir)
        with open(os.path.join(fresh_dir, "package.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{}")
        removed = api._sweep_expired_packages(force=True)
        check("TTL sweep removes expired package dir",
              "pkg_ttl_old" in removed and not os.path.isdir(old_dir), removed)
        check("TTL sweep keeps fresh package dir", os.path.isdir(fresh_dir))
        if old_ttl is None:
            os.environ.pop("PACKAGE_TTL_HOURS", None)
        else:
            os.environ["PACKAGE_TTL_HOURS"] = old_ttl
        if old_pkgs is None:
            os.environ.pop("NCBISUB_PACKAGES_DIR", None)
        else:
            os.environ["NCBISUB_PACKAGES_DIR"] = old_pkgs

        section("18. engine selection: metagenome -> vendor / SUVTK_BIN ignored / import fallback")
        old_suvtk = os.environ.get("SUVTK_BIN")
        old_t2a_env = os.environ.get("TABLE2ASN_BIN")
        os.environ["SUVTK_BIN"] = os.path.join(tmp, "no_such_suvtk_bin")
        if t2a:
            os.environ["TABLE2ASN_BIN"] = t2a
        else:
            os.environ.pop("TABLE2ASN_BIN", None)
        def make_data3():
            # 每次请求都要新建 BytesIO：Werkzeug 会消费并关闭上传流。
            # behavior change: 默认 source_kind 已改为 isolate（直连
            # table2asn），本段验证 vendor 全链，因此显式传 metagenome。
            return {
                "genome_type": "RNA", "source_kind": "metagenome",
                "project_name": "Fallback fixture",
                "submitter_name": "Doe, Jane",
                "submitter_email": "jane.doe@example.org",
                "affiliation": "Example Institute", "authors": "Doe, Jane",
                "fasta_upload": (io.BytesIO(read(
                    os.path.join(FIX, "fixture_genomes.fna"), "rb")),
                    "fixture_genomes.fna"),
                "orfs_tsv_upload": (io.BytesIO(read(
                    os.path.join(FIX, "fixture_orfs.tsv"), "rb")),
                    "fixture_orfs.tsv"),
                "metadata_tsv_upload": (io.BytesIO(read(
                    os.path.join(FIX, "fixture_metadata.tsv"), "rb")),
                    "fixture_metadata.tsv"),
            }

        data3 = make_data3()
        r = client.post("/api/build", data=data3,
                        content_type="multipart/form-data")
        j3 = r.get_json() or {}
        check("bogus SUVTK_BIN -> build still 200",
              r.status_code == 200, (r.status_code, j3.get("error")))
        check("explicit source_kind=metagenome echoed in response",
              j3.get("source_kind") == "metagenome"
              and j3.get("cmt_type") == "MIUVIG:5.0-Data",
              (j3.get("source_kind"), j3.get("cmt_type")))
        if t2a:
            check("SUVTK_BIN env ignored -> engine=suvtk-vendor",
                  j3.get("engine") == "suvtk-vendor"
                  and j3.get("suvtk_status") == "ok",
                  (j3.get("engine"), j3.get("suvtk_status"),
                   j3.get("warnings")))
            vd_dir = os.path.join(tmp, "api_packages",
                                  j3.get("package_id", ""))
            vd_manifest = json.loads(read(
                os.path.join(vd_dir, "package.json"))) \
                if j3.get("package_id") else {}
            check("manifest records engine=suvtk-vendor / suvtk_status=ok",
                  vd_manifest.get("engine") == "suvtk-vendor"
                  and vd_manifest.get("suvtk_status") == "ok",
                  (vd_manifest.get("engine"),
                   vd_manifest.get("suvtk_status")))
            r_page = client.get("/package/%s" % j3.get("package_id", ""))
            check("metagenome package page shows MIUVIG badge",
                  r_page.status_code == 200
                  and b"MIUVIG:5.0-Data" in r_page.data
                  and b"source_kind=metagenome" in r_page.data,
                  r_page.status_code)
        else:
            check("no table2asn -> engine=table2asn / not_configured",
                  j3.get("engine") == "table2asn"
                  and j3.get("suvtk_status") == "not_configured",
                  (j3.get("engine"), j3.get("suvtk_status"),
                   j3.get("warnings")))

        # 强制 vendor 导入失败：sys.modules['vendor_suvtk'] = None 会令
        # `from vendor_suvtk import ...` 抛 ImportError，验证回落路径。
        saved_vendor = {k: v for k, v in sys.modules.items()
                        if k == "vendor_suvtk" or k.startswith("vendor_suvtk.")}
        for key in list(saved_vendor):
            del sys.modules[key]
        sys.modules["vendor_suvtk"] = None
        try:
            r = client.post("/api/build", data=make_data3(),
                            content_type="multipart/form-data")
            jf = r.get_json() or {}
            fd_dir = os.path.join(tmp, "api_packages",
                                  jf.get("package_id", ""))
            fd_manifest = json.loads(read(
                os.path.join(fd_dir, "package.json"))) \
                if jf.get("package_id") else {}
            check("vendor ImportError -> build still 200",
                  r.status_code == 200, (r.status_code, jf.get("error")))
            check("vendor ImportError -> engine=table2asn",
                  jf.get("engine") == "table2asn",
                  (jf.get("engine"), jf.get("warnings")))
            check("ImportError recorded as vendored_import_failed:<err>",
                  str(fd_manifest.get("suvtk_status") or "")
                  .startswith("vendored_import_failed:"),
                  fd_manifest.get("suvtk_status"))
            if t2a:
                check("ImportError fallback still runs direct table2asn",
                      jf.get("table2asn") == "ok", jf.get("table2asn"))
        finally:
            sys.modules.pop("vendor_suvtk", None)
            sys.modules.update(saved_vendor)
        if old_suvtk is None:
            os.environ.pop("SUVTK_BIN", None)
        else:
            os.environ["SUVTK_BIN"] = old_suvtk
        if old_t2a_env is None:
            os.environ.pop("TABLE2ASN_BIN", None)
        else:
            os.environ["TABLE2ASN_BIN"] = old_t2a_env

        section("19. real vendor_suvtk comments + table2asn chain")
        vendor_gbf = ""
        if not t2a:
            print("[SKIP] table2asn 不可用；跳过 vendor 全链"
                  "（section 18 已覆盖回落路径）")
        else:
            print("table2asn:", t2a)
            meta19 = [dict(r) for r in meta_rows]
            for row in meta19:
                row["bio_project"] = "PRJNA123456"
                row["bio_sample"] = "SAMN123456"
                row["sra"] = "SRR1234567"
            pkg19 = bs.build_package({
                "genomes": genomes, "meta_rows": meta19, "cds_rows": cds_rows,
                "genome_type": "RNA", "project_name": "Vendor fixture",
                "submitter_name": "Doe, Jane",
                "submitter_email": "jane.doe@example.org",
                "affiliation": "Example Institute",
                "authors": ["Doe, Jane"],
                "file_level": {"source_kind": "metagenome",
                               "sequencing_technology": "Illumina NovaSeq 6000",
                               "assembly_method": "MEGADETH",
                               "assembly_version": "1.2.9",
                               "vir_ident_software":
                               "Genomad;1.7.0;default parameters"},
                "out_root": os.path.join(tmp, "vendor_packages"),
                "t2a_bin": t2a,
            })
            p19 = pkg19["package_dir"]
            check("vendor path -> engine=suvtk-vendor / suvtk_status=ok",
                  pkg19.get("engine") == "suvtk-vendor"
                  and pkg19.get("suvtk_status") == "ok",
                  (pkg19.get("engine"), pkg19.get("suvtk_status"),
                   pkg19.get("warnings")))
            p19_sqn = os.path.join(p19, pkg19["package_id"] + ".sqn")
            p19_val_path = os.path.join(p19, pkg19["package_id"] + ".val")
            # behavior change: gcode 修好后 table2asn 无消息时不再写 .val，
            # 所以这里只要求 .sqn 存在 + 解析出的 val 0 ERROR。
            check("vendor path -> .sqn present, val 0 ERROR",
                  os.path.isfile(p19_sqn) and os.path.getsize(p19_sqn) > 0
                  and not pkg19["val"]["errors"],
                  (p19_sqn, pkg19["val"]))
            p19_val = (read(p19_val_path)
                       if os.path.isfile(p19_val_path) else "")
            check("metagenome fixture .val clears GenCodeMismatch (was 6)",
                  "GenCodeMismatch" not in p19_val,
                  p19_val[:300] or "(no .val: 0 messages)")
            print("--- metagenome .val (real) ---")
            print(p19_val.strip() or "(no .val: 0 messages)")
            print("--- end metagenome val ---\n")
            check("metagenome defline carries [gcode=11]",
                  "[gcode=11]" in read(os.path.join(p19, "sequences.fsa")))
            check("metagenome comments.cmt stays MIUVIG:5.0-Data",
                  "MIUVIG:5.0-Data" in read(
                      os.path.join(p19, "comments.cmt")))
            check("vendor staging inputs generated",
                  all(os.path.isfile(os.path.join(p19, "suvtk_input", n))
                      for n in ("source.src", "miuvig.tsv", "assembly.tsv",
                                "miuvig_features.tsv", "taxonomy.tsv")),
                  sorted(os.listdir(os.path.join(p19, "suvtk_input"))))
            gbfs = [n for n in os.listdir(p19) if n.endswith(".gbf")]
            vendor_gbf = os.path.join(p19, gbfs[0]) if gbfs else ""
            check("vendor table2asn produced .gbf (gbk2tbl fixture)",
                  bool(vendor_gbf) and os.path.getsize(vendor_gbf) > 0,
                  gbfs)
            print("\n--- vendor chain output tail (real) ---")
            print(pkg19["table2asn_output_tail"][-1200:])
            print("--- end vendor tail ---\n")

            # apply_edits 只依赖 TABLE2ASN_BIN（SUVTK_BIN 已弃用）
            os.environ["TABLE2ASN_BIN"] = t2a
            rows19 = bs.rows_from_package(p19)
            rows19[0]["host"] = "Vendor edited host"
            res19 = bs.apply_edits(
                p19, rows19, {"project_name": "Vendor edited project"})
            check("apply_edits with TABLE2ASN_BIN -> engine=suvtk-vendor, rev 1",
                  res19.get("engine") == "suvtk-vendor"
                  and res19.get("revisions") == 1,
                  (res19.get("engine"), res19.get("revisions"),
                   res19.get("warnings")))
            check("vendor rebuild rewrites defline + val ok",
                  "[host=Vendor edited host]" in read(
                      os.path.join(p19, "sequences.fsa"))
                  and res19.get("grade") == "ok",
                  (res19.get("grade"), res19.get("val")))
            os.environ.pop("TABLE2ASN_BIN", None)

        section("20. vendor import independence (no site-packages suvtk)")
        import vendor_suvtk as vpkg
        vendor_root = os.path.join(HERE, "vendor_suvtk")
        check("vendor_suvtk imports from repo, not site-packages",
              os.path.abspath(vpkg.__file__).startswith(
                  os.path.abspath(vendor_root)),
              vpkg.__file__)
        check("vendor exposes comments/table2asn/gbk2tbl core functions",
              callable(vpkg.comments.comments)
              and callable(vpkg.table2asn.table2asn)
              and callable(vpkg.gbk2tbl.gbk2tbl),
              (vpkg.comments.__file__, vpkg.table2asn.__file__))
        suvtk_modules = [m for m in sys.modules
                         if m == "suvtk" or m.startswith("suvtk.")]
        check("no module named suvtk* in sys.modules",
              not suvtk_modules, suvtk_modules)
        check("importlib.util.find_spec('suvtk') is None",
              importlib.util.find_spec("suvtk") is None,
              importlib.util.find_spec("suvtk"))
        proc = subprocess.run(
            [sys.executable, "-I", "-c", "import suvtk"], cwd=HERE,
            capture_output=True, text=True, encoding="utf-8",
            errors="replace")
        check("python -I -c 'import suvtk' fails (uninstalled)",
              proc.returncode != 0,
              (proc.returncode, (proc.stderr or "")[-300:]))

        section("21. gbk2tbl API closed loop (.gbf -> .tbl)")
        if not vendor_gbf:
            print("[SKIP] 没有 table2asn 生成的 .gbf；gbk2tbl 闭环未验证")
        else:
            with open(vendor_gbf, "rb") as fh:
                gbf_bytes = fh.read()
            try:
                from Bio import SeqIO
                gbf_cds = sum(
                    1 for rec in SeqIO.parse(vendor_gbf, "genbank")
                    for feat in rec.features if feat.type == "CDS")
            except Exception as exc:  # pragma: no cover - 依赖缺失时显式失败
                gbf_cds = -1
                print("Bio.SeqIO 解析 .gbf 失败:", exc)
            r = client.post(
                "/api/gbk2tbl",
                data={"gbk_upload": (io.BytesIO(gbf_bytes),
                                     os.path.basename(vendor_gbf)),
                      "mincontigsize": "0"},
                content_type="multipart/form-data")
            stats = {}
            try:
                stats = json.loads(r.headers.get("X-Gbk2tbl-Stats") or "{}")
            except ValueError:
                stats = {}
            tbl_text = r.get_data(as_text=True)
            tbl_cds = sum(1 for ln in tbl_text.splitlines()
                          if ln.endswith("\tCDS"))
            disposition = r.headers.get("Content-Disposition") or ""
            check("POST /api/gbk2tbl -> 200 .tbl attachment",
                  r.status_code == 200 and disposition.endswith(".tbl"),
                  (r.status_code, disposition, tbl_text[:120]))
            check("X-Gbk2tbl-Stats parses and matches .gbf",
                  stats.get("records_total") == 2
                  and stats.get("contigs_written") == 2
                  and stats.get("cds") == gbf_cds,
                  (stats, gbf_cds))
            check("returned .tbl parses; CDS count matches .gbf",
                  tbl_text.startswith(">Feature ") and tbl_cds == gbf_cds,
                  (tbl_cds, gbf_cds, tbl_text[:80]))
            feat_lines = [ln for ln in tbl_text.splitlines()
                          if ln and not ln.startswith(">")
                          and not ln.startswith("\t")]
            check("returned .tbl feature rows are 3-column",
                  bool(feat_lines)
                  and all(len(ln.split("\t")) == 3 for ln in feat_lines),
                  feat_lines[:3])
            r = client.post(
                "/api/gbk2tbl",
                data={"gbk_upload": (io.BytesIO(gbf_bytes), "x.gbf"),
                      "mincontigsize": "5000"},
                content_type="multipart/form-data")
            check("mincontigsize filters all contigs -> 400",
                  r.status_code == 400
                  and "mincontigsize" in ((r.get_json() or {}).get("error")
                                          or ""),
                  (r.status_code, r.get_json()))
            r = client.post(
                "/api/gbk2tbl",
                data={"gbk_upload": (io.BytesIO(b"LOCUS x"), "x.txt")},
                content_type="multipart/form-data")
            check("unsupported extension -> 400",
                  r.status_code == 400, (r.status_code, r.get_json()))
            if t2a:
                probe_dir = os.path.join(tmp, "tbl_reparse")
                os.makedirs(probe_dir, exist_ok=True)
                tbl_file = os.path.join(probe_dir, "from_gbk2tbl.tbl")
                with open(tbl_file, "wb") as fh:
                    fh.write(tbl_text.encode("utf-8"))
                probe_sqn = os.path.join(probe_dir, "probe.sqn")
                proc = subprocess.run(
                    [t2a, "-i", os.path.join(p19, "sequences.fsa"),
                     "-f", tbl_file, "-t", os.path.join(p19, "template.sbt"),
                     "-o", probe_sqn, "-V", "v", "-a", "s"],
                    cwd=os.path.dirname(os.path.abspath(t2a)),
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=600)
                probe_val = bs.parse_val(os.path.join(probe_dir, "probe.val"))
                check("returned .tbl accepted by table2asn (0 ERROR)",
                      os.path.isfile(probe_sqn) and not probe_val["errors"],
                      (proc.returncode, probe_val["errors"]))

        section("22. metabuli placeholder organism (deterministic 'Genus sp. ctXXXX')")
        import re as _re
        ph_meta = {
            "summary": {"total": 2},
            "contigs": [
                # organism 全空，但有 genus -> 生成确定性占位种名
                {"contig": "TSWV_fixture_seg1", "genus": "Tsukamurella"},
                # 连 genus 都没有 -> 维持 "unclassified virus"
                {"contig": "CMV_fixture_seg2"},
            ],
        }
        ph_json = os.path.join(tmp, "placeholder_metabuli.json")
        with open(ph_json, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(ph_meta, fh, ensure_ascii=False)

        class PhHandler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_GET(self):
                if self.path == "/ncbi_export/fixture_job":
                    body, ctype = read(zip_path, "rb"), "application/zip"
                elif self.path.startswith(
                        "/metabuli/submission_export/phjob"):
                    body, ctype = read(ph_json, "rb"), "application/json"
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        ph_srv = ThreadingHTTPServer(("127.0.0.1", 0), PhHandler)
        ph_base = "http://127.0.0.1:%d" % ph_srv.server_address[1]
        threading.Thread(target=ph_srv.serve_forever, daemon=True).start()
        ph_old_orfann = os.environ.get("ORFANN_BASE")
        ph_old_meta = os.environ.get("METABULI_BASE")
        try:
            os.environ["ORFANN_BASE"] = ph_base
            os.environ["METABULI_BASE"] = ph_base
            builds, ph_warns = [], []
            for _i in range(2):
                r = client.post("/api/build", json={
                    "orfann_job": "fixture_job",
                    "metabuli_job": "phjob",
                    "project_name": "Placeholder fixture",
                })
                j = r.get_json() or {}
                ph_dir = os.path.join(tmp, "api_packages",
                                      j.get("package_id", ""))
                fsa = (read(os.path.join(ph_dir, "sequences.fsa"))
                       if j.get("package_id") else "")
                org = {}
                for ln in fsa.splitlines():
                    if not ln.startswith(">"):
                        continue
                    m = _re.search(r"\[organism=([^\]]*)\]", ln)
                    org[ln[1:].split()[0]] = m.group(1) if m else ""
                builds.append(org)
                ph_warns += j.get("warnings") or []
            check("placeholder build x2 -> 200 with 2 sequences",
                  len(builds) == 2
                  and all(len(b) == 2 for b in builds), builds)
            tswv = [b.get("TSWV_fixture_seg1", "") for b in builds]
            check("missing organism + genus -> 'Tsukamurella sp. ct' prefix",
                  all(v.startswith("Tsukamurella sp. ct") for v in tswv), tswv)
            check("placeholder hash is deterministic across builds",
                  tswv[0] == tswv[1]
                  and len(tswv[0]) == len("Tsukamurella sp. ct") + 4, tswv)
            expect_ph = "Tsukamurella sp. ct%s" % hashlib.md5(
                b"TSWV_fixture_seg1").hexdigest()[:4]
            check("placeholder = '{genus} sp. ct' + md5(seqid)[:4]",
                  tswv[0] == expect_ph, (tswv[0], expect_ph))
            check("missing genus -> keeps 'unclassified virus'",
                  all(b.get("CMV_fixture_seg2") == "unclassified virus"
                      for b in builds), builds)
            check("placeholder warnings say 'replace before submission'",
                  any("占位种名已生成" in w for w in ph_warns)
                  and any("没有 genus" in w for w in ph_warns), ph_warns[:4])
        finally:
            ph_srv.shutdown()
            ph_srv.server_close()
            if ph_old_orfann is None:
                os.environ.pop("ORFANN_BASE", None)
            else:
                os.environ["ORFANN_BASE"] = ph_old_orfann
            if ph_old_meta is None:
                os.environ.pop("METABULI_BASE", None)
            else:
                os.environ["METABULI_BASE"] = ph_old_meta

        section("23. authors required: explicit warning + checklist fail")
        if not t2a:
            print("[SKIP] 未找到 table2asn；authors -> .val ERROR 未验证")
        else:
            noauth_inputs = dict(base_inputs)
            noauth_inputs.update({
                "authors": "", "submitter_name": "", "submitter_email": "",
                "affiliation": "",
                "out_root": os.path.join(tmp, "authors_packages"),
                "t2a_bin": t2a,
            })
            noauth_pkg = bs.build_package(noauth_inputs)
            noauth_warns = noauth_pkg["warnings"]
            check("no authors -> warning names BadSubmissionAuthorName + rebuild",
                  any("authors 未提供" in w and "BadSubmissionAuthorName" in w
                      and "rebuild" in w for w in noauth_warns),
                  noauth_warns[:6])
            noauth_items = {i["key"]: i for i in bs.pre_submit_checklist(
                noauth_pkg["package_dir"])}
            check("no authors -> checklist 'authors' item fails",
                  noauth_items.get("authors", {}).get("status") == "fail",
                  noauth_items.get("authors"))
            noauth_errs = (noauth_pkg.get("val") or {}).get("errors") or []
            check("no authors -> .val ERRORs are all BadSubmissionAuthorName",
                  bool(noauth_errs)
                  and all("BadSubmissionAuthorName" in e
                          for e in noauth_errs), noauth_errs)

            # API 响应同样要带 warning（本地 Flask test_client）
            old_t2a_env = os.environ.get("TABLE2ASN_BIN")
            os.environ["TABLE2ASN_BIN"] = t2a
            try:
                api_data = {
                    "genome_type": "RNA",
                    "fasta_upload": (io.BytesIO(read(
                        os.path.join(FIX, "fixture_genomes.fna"), "rb")),
                        "fixture_genomes.fna"),
                    "orfs_tsv_upload": (io.BytesIO(read(
                        os.path.join(FIX, "fixture_orfs.tsv"), "rb")),
                        "fixture_orfs.tsv"),
                    "metadata_tsv_upload": (io.BytesIO(read(
                        os.path.join(FIX, "fixture_metadata.tsv"), "rb")),
                        "fixture_metadata.tsv"),
                }
                r_noauth = client.post("/api/build", data=api_data,
                                       content_type="multipart/form-data")
                j_noauth = r_noauth.get_json() or {}
                check("API no-authors response carries the warning",
                      r_noauth.status_code == 200
                      and any("authors 未提供" in w
                              and "BadSubmissionAuthorName" in w
                              for w in (j_noauth.get("warnings") or [])),
                      (r_noauth.status_code,
                       (j_noauth.get("warnings") or [])[:5]))
            finally:
                if old_t2a_env is None:
                    os.environ.pop("TABLE2ASN_BIN", None)
                else:
                    os.environ["TABLE2ASN_BIN"] = old_t2a_env

            auth_inputs = dict(base_inputs)
            auth_inputs.update({
                "authors": ["Doe, Jane"], "submitter_name": "Doe, Jane",
                "submitter_email": "jane.doe@example.org",
                "affiliation": "Example Institute",
                "out_root": os.path.join(tmp, "authors_packages"),
                "t2a_bin": t2a,
            })
            auth_pkg = bs.build_package(auth_inputs)
            check("real authors -> val.errors=[]",
                  not (auth_pkg.get("val") or {}).get("errors"),
                  auth_pkg.get("val"))
            auth_items = {i["key"]: i for i in bs.pre_submit_checklist(
                auth_pkg["package_dir"])}
            check("real authors -> checklist 'authors' item ok",
                  auth_items.get("authors", {}).get("status") == "ok",
                  auth_items.get("authors"))

        section("24. Citations / HoldUntilDate / phone / metagenome reads")
        citation_root = os.path.join(tmp, "citation_packages")
        citation_level_base = dict(base_inputs.get("file_level") or {})
        citation_pkgs = {}
        if not t2a:
            print("[SKIP] 未找到 table2asn；Citations/HoldUntilDate 真实验证跳过")
        else:
            for status in ("unpublished", "in_press", "published"):
                level = dict(citation_level_base)
                level.update({
                    "pub_status": status,
                    "ref_title": "A new plant virus",
                    "ref_journal": "Journal of Virology",
                    "ref_year": "2025",
                    "doi": "10.1128/JVI.00123-25",
                    "submitter_phone": "13800138000",
                    "hold_until": "2028-01-01",
                })
                c_inputs = dict(base_inputs)
                c_inputs.update({
                    "file_level": level,
                    "out_root": citation_root,
                    "t2a_bin": t2a,
                })
                citation_pkgs[status] = bs.build_package(c_inputs)
                cpkg = citation_pkgs[status]
                cdir = cpkg["package_dir"]
                csbt = read(os.path.join(cdir, "template.sbt"))
                check("Citations %s: real table2asn 0 ERROR" % status,
                      cpkg.get("table2asn") == "ok"
                      and not (cpkg.get("val") or {}).get("errors"),
                      (cpkg.get("table2asn"),
                       (cpkg.get("val") or {}).get("errors")))
                check("Citations %s: phone + reldate in sbt" % status,
                      'phone "13800138000"' in csbt
                      and 'reldate str "2028-01-01"' in csbt, csbt[:400])
                if status == "unpublished":
                    check("Citations unpublished: cit \"unpublished\" + no journal",
                          'cit "unpublished"' in csbt
                          and "\n      journal {" not in csbt, csbt)
                else:
                    marker = ("In press" if status == "in_press"
                              else "Published")
                    check("Citations %s: structured journal/date/title + marker"
                          % status,
                          'journal {\n        name "Journal of Virology"'
                          in csbt
                          and "date std {\n        year 2025" in csbt
                          and 'Citation Status:%s' % marker in csbt
                          and 'cit "unpublished"' not in csbt, csbt)
                    check("Citations %s: DOI carried in title" % status,
                          "A new plant virus. doi:10.1128/JVI.00123-25"
                          in csbt, csbt)
                check("Citations %s: citation_line" % status,
                      (cpkg.get("citation_line") or "").startswith(
                          {"unpublished": "Unpublished",
                           "in_press": "In press",
                           "published": "Doe, Jane"}[status]),
                      cpkg.get("citation_line"))

            # sbt round-trip（不依赖 package.json 的新字段）
            pub_pkg = citation_pkgs["published"]
            pub_dir, pub_id = pub_pkg["package_dir"], pub_pkg["package_id"]
            parsed = bs._parse_sbt_file(os.path.join(pub_dir, "template.sbt"))
            check("sbt round-trip: pub_status/ref/doi/phone/hold",
                  parsed.get("pub_status") == "published"
                  and parsed.get("ref_title") == "A new plant virus"
                  and parsed.get("ref_journal") == "Journal of Virology"
                  and parsed.get("ref_year") == "2025"
                  and parsed.get("doi") == "10.1128/JVI.00123-25"
                  and parsed.get("submitter_phone") == "13800138000"
                  and parsed.get("hold_until") == "2028-01-01", parsed)
            rt_dir = os.path.join(tmp, "roundtrip_pkg")
            shutil.copytree(pub_dir, rt_dir)
            rt_json = os.path.join(rt_dir, "package.json")
            rt_manifest = json.loads(read(rt_json))
            extra_keys = set(bs.CITATION_FILE_KEYS) | set(
                bs.SUBMISSION_EXTRA_KEYS)
            for key in extra_keys | {"citation_line"}:
                rt_manifest.pop(key, None)
            sub = dict(rt_manifest.get("submission_fields") or {})
            for key in extra_keys:
                sub.pop(key, None)
            rt_manifest["submission_fields"] = sub
            with open(rt_json, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(rt_manifest, fh, ensure_ascii=False, indent=2)
            rt_level = bs.package_file_level(rt_dir)
            check("package_file_level falls back to sbt when manifest lacks keys",
                  rt_level.get("pub_status") == "published"
                  and rt_level.get("ref_title") == "A new plant virus"
                  and rt_level.get("ref_journal") == "Journal of Virology"
                  and rt_level.get("ref_year") == "2025"
                  and rt_level.get("doi") == "10.1128/JVI.00123-25"
                  and rt_level.get("submitter_phone") == "13800138000"
                  and rt_level.get("hold_until") == "2028-01-01", rt_level)

        # HoldUntilDate 校验（纯函数，不依赖 table2asn）
        try:
            bs.write_sbt({"submitter_name": "Doe, Jane",
                          "hold_until": "2099-01-01"})
            over_limit = None
        except bs.BuildError as exc:
            over_limit = str(exc)
        check("hold_until > 4 years -> BuildError",
              bool(over_limit) and "NCBI 上限" in over_limit, over_limit)
        try:
            bs.write_sbt({"hold_until": "2028/01/01"})
            bad_hold = None
        except bs.BuildError as exc:
            bad_hold = str(exc)
        check("hold_until non-ISO -> BuildError",
              bool(bad_hold) and "YYYY-MM-DD" in bad_hold, bad_hold)
        fixed_today = datetime.date(2026, 11, 3)
        check("hold_until boundary exactly 4 years accepted",
              bs.normalise_hold_until("2030-11-03", today=fixed_today)
              == "2030-11-03")
        try:
            bs.normalise_hold_until("2030-11-04", today=fixed_today)
            over_boundary = None
        except bs.BuildError as exc:
            over_boundary = str(exc)
        check("hold_until 4 years + 1 day rejected",
              bool(over_boundary) and "2030-11-03" in over_boundary,
              over_boundary)
        check("hold_until 2028-1-1 normalises to 2028-01-01",
              bs.normalise_hold_until("2028-1-1", today=fixed_today)
              == "2028-01-01")
        check("write_sbt always emits Contact phone (empty when absent)",
              'phone ""' in bs.write_sbt({})[0])

        # metagenome reads 强校验
        meta_missing = [dict(r) for r in meta_rows]
        mg_inputs = dict(base_inputs)
        mg_inputs.update({
            "meta_rows": meta_missing,
            "source_kind": "metagenome",
            "file_level": dict(citation_level_base,
                               source_kind="metagenome"),
            "out_root": os.path.join(tmp, "mg_packages"),
            "t2a_bin": None,
        })
        mg_pkg = bs.build_package(mg_inputs)
        mg_items = {i["key"]: i for i in bs.pre_submit_checklist(
            mg_pkg["package_dir"])}
        mg_item = mg_items.get("metagenome_reads") or {}
        check("metagenome missing SRA -> checklist fail",
              mg_item.get("status") == "fail"
              and "NCBI 对宏基因组组装的 UViG 要求 reads 存入 SRA 并关联 "
                  "BioProject/BioSample" in (mg_item.get("detail") or "")
              and "CMV_fixture_seg2" in (mg_item.get("detail") or ""),
              mg_item)
        iso_item = {i["key"]: i for i in bs.pre_submit_checklist(
            pkg_dir)}.get("metagenome_reads") or {}
        check("isolate mode does not enforce metagenome reads",
              iso_item.get("status") == "ok"
              and "isolate" in (iso_item.get("detail") or ""), iso_item)
        meta_full = [dict(r) for r in meta_rows]
        for row in meta_full:
            row["sra"] = row.get("sra") or "SRR7654321"
        mg_full_inputs = dict(mg_inputs)
        mg_full_inputs.update({
            "meta_rows": meta_full,
            "out_root": os.path.join(tmp, "mg_full_packages"),
        })
        mg_full = bs.build_package(mg_full_inputs)
        mg_full_item = {i["key"]: i for i in bs.pre_submit_checklist(
            mg_full["package_dir"])}.get("metagenome_reads") or {}
        check("metagenome with SRA+BioProject+BioSample -> ok",
              mg_full_item.get("status") == "ok", mg_full_item)

        # needs_new_species 指引
        ns_rows = [dict(r) for r in meta_rows]
        ns_rows[0]["organism"] = "Tsukamurella sp. ct1234"
        ns_inputs = dict(base_inputs)
        ns_inputs.update({
            "meta_rows": ns_rows,
            "out_root": os.path.join(tmp, "needs_species_packages"),
            "t2a_bin": None,
        })
        ns_pkg = bs.build_package(ns_inputs)
        ns_item = {i["key"]: i for i in bs.pre_submit_checklist(
            ns_pkg["package_dir"])}.get("needs_new_species") or {}
        ns_detail = ns_item.get("detail") or ""
        check("needs_new_species detail has BankIt new-taxon guidance",
              ns_item.get("status") == "warn"
              and "BankIt 提交时 organism 选不在分类库" in ns_detail
              and "走新分类元提案表单" in ns_detail
              and "占位种名 {genus} sp. ctXXXX" in ns_detail
              and "提案名" in ns_detail, ns_item)
        clean_ns = {i["key"]: i for i in bs.pre_submit_checklist(
            pkg_dir)}.get("needs_new_species") or {}
        check("clean package needs_new_species ok",
              clean_ns.get("status") == "ok", clean_ns)

        # README 按 BankIt 实际步骤重写
        if citation_pkgs:
            readme = read(os.path.join(
                citation_pkgs["published"]["package_dir"], "README.txt"))
            check("README: viral genomes -> SP-GenBank/BankIt + WGS exclusion",
                  "Viral genomes MUST use SP-GenBank / BankIt" in readme
                  and "Not for viral, phage, or single locus sequences"
                  in readme
                  and "Submit those to SP-GenBank" in readme, readme[:800])
            check("README: BankIt steps 1-8 present",
                  all(("\n%d. " % i) in readme for i in range(1, 9))
                  and "new-taxon proposal form" in readme,
                  readme[:1600])
            check("README: hold_until + citation line shown",
                  "hold until 2028-01-01" in readme
                  and "10.1128/JVI.00123-25" in readme, readme[:800])

        # API 表单字段 + package 页显示 + rebuild 更新
        if citation_pkgs:
            fl = api._form_file_level({
                "pub_status": "in_press", "ref_title": "T",
                "ref_journal": "J", "ref_year": "2025", "doi": "10.1/x",
                "submitter_phone": "13800138000",
                "hold_until": "2028-01-01",
            })
            check("_form_file_level collects new citation fields",
                  all(fl.get(k) for k in ("pub_status", "ref_title",
                                          "ref_journal", "ref_year", "doi",
                                          "submitter_phone", "hold_until")),
                  fl)
            api_dir = os.path.join(tmp, "api_packages", pub_id)
            if os.path.isdir(api_dir):
                shutil.rmtree(api_dir)
            shutil.copytree(pub_dir, api_dir)
            r = client.get("/package/%s" % pub_id)
            body = r.get_data(as_text=True)
            check("package page shows Published + hold_until",
                  r.status_code == 200 and "Published" in body
                  and "hold 到 2028-01-01" in body
                  and "10.1128/JVI.00123-25" in body, body[:600])
            rows_for_rebuild = bs.rows_from_package(api_dir)
            r = client.post(
                "/package/%s/rebuild" % pub_id,
                json={"rows": rows_for_rebuild,
                      "file_level": {
                          "pub_status": "in_press",
                          "ref_title": "Changed title",
                          "ref_journal": "Journal of Virology",
                          "ref_year": "2026",
                          "doi": "10.1128/JVI.99999-26",
                          "submitter_phone": "13900139000",
                          "hold_until": "2029-01-01",
                      }})
            jr = r.get_json() or {}
            rebuilt_sbt = read(os.path.join(api_dir, "template.sbt"))
            check("API rebuild applies pub_status/hold/phone to sbt",
                  r.status_code == 200
                  and "Citation Status:In press" in rebuilt_sbt
                  and 'reldate str "2029-01-01"' in rebuilt_sbt
                  and 'phone "13900139000"' in rebuilt_sbt
                  and "Changed title. doi:10.1128/JVI.99999-26"
                  in rebuilt_sbt, (r.status_code, jr, rebuilt_sbt[:500]))
            r = client.get("/package/%s" % pub_id)
            body = r.get_data(as_text=True)
            check("package page after rebuild shows In press + new hold",
                  r.status_code == 200 and "In press" in body
                  and "hold 到 2029-01-01" in body
                  and "Changed title" in body, body[:600])

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 78)
    print("RESULT: %d passed, %d failed" % (len(PASSED), len(FAILED)))
    if FAILED:
        print("FAILED:")
        for name in FAILED:
            print("  -", name)
    print("=" * 78)
    return 0 if not FAILED else 1


def _closed_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


if __name__ == "__main__":
    sys.exit(main())

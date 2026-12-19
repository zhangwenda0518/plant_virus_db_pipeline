#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests_build.py -- src/db_builder/ncbi_submission 的真实执行测试。

覆盖：
  * sanitize / metadata 校验（缺列、缺 organism 带行号）
  * write_fsa / write_tbl（5 列、负链 start>end、multi-span warning、
    defline [gcode=N] + Bioproject/Biosample/SRA/isolation_source/topology）
  * write_sbt / write_cmt（isolate Genome-Assembly-Data ↔ metagenome MIUVIG
    双向分型）/ make_bankit_table
  * parse_val
  * build_package 全流程（未配置 table2asn + 真实 table2asn）
  * Flask test_client：上传路径 /api/build → /package/<id> → /zip → 下载
  * job 路径：本地假 orfann + identify HTTP 服务，验证 seqid 对齐、降级与
    未分类 contig 的确定性占位种名（{genus} sp. ctXXXX）
  * vendor_suvtk：导入独立性（卸载 suvtk 后仍可用）、engine=suvtk-vendor
    全链（comments → table2asn → .sqn/.val）、ImportError 回落
  * /api/gbk2tbl：table2asn 产物 .gbf → .tbl 下载 + X-Gbk2tbl-Stats 摘要
  * 一键全链 /api/pipeline：本地假 orfann（POST /api/submit → 201）+ 假
    identify（classify → status running→done → submission_export）全链成功、
    步骤时序/耗时、organism 来自 identify、进度页轮询与 JSON API
  * 管道降级：identify 404 / 连接拒绝 → 包仍出（占位 + warning）；
    orfann 400 → 管道 fail 且保留上游错误原文
  * 提交台账 /ledger：build 自动写 JSONL、rebuild 更新 revisions、
    POST 补写 BankIt 编号/状态、页面/CSV、包过期标注、TTL 不删台账
  * NCBI accession 导入（波 2 · B）：本地 mock E-utilities + 内嵌
    BioSample/SRA XML 与 GenBank flatfile，BioSample 属性映射、
    SRA→BioSample 链、nuccore 解析、坏 acc 进 errors、无 key 限速 sleep、
    metadata_tsv 被 parse_metadata_text 回读、参考底稿 .gbf→.tbl
  * 批量出包（波 2 · C）：isolate/organism 分组、子包 genome/CDS 子集、
    无匹配 genome 的组 skipped/warnings、全组失败 400、batch 页与
    zip-of-zips 结构、子包台账 batch_id/group_key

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
import urllib.parse
import zipfile
import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
FIX = os.path.join(HERE, "fixtures")
REF_T2A = r"D:/桌面/植物病毒分析平台/3rd/tools/table2asn/table2asn.exe"
#: table2asn 候选：env > 参考 exe > 仓库 vendor/bin（若存在）
T2A_CANDIDATES = (
    REF_T2A,
    os.path.join(REPO_ROOT, "vendor", "bin", "table2asn.exe"),
    os.path.join(REPO_ROOT, "vendor", "bin", "table2asn"),
    os.path.join(REPO_ROOT, "vendor", "bin", "linux64.table2asn"),
)

#: 测试自包含：让 ncbisub_api 能 import 仓库 tools/pvdb_sso（无需手工 PYTHONPATH）
TOOLS_DIR = os.path.join(REPO_ROOT, "src/web/tools")
if os.path.isdir(TOOLS_DIR) and TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

#: 波 2 · B：本地 mock E-utilities 的内嵌 fixture
MOCK_BIOSAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<BioSampleSet>
 <BioSample accession="SAMN000001" id="1">
  <Description>
   <Title>Test plant sample</Title>
   <Organism taxonomy_name="Tomato spotted wilt virus">
    <OrganismName>Tomato spotted wilt virus</OrganismName>
   </Organism>
  </Description>
  <Attributes>
   <Attribute attribute_name="collection date">2025-05-01</Attribute>
   <Attribute attribute_name="geographic location">China: Beijing</Attribute>
   <Attribute attribute_name="host">Nicotiana benthamiana</Attribute>
   <Attribute attribute_name="isolate">B1</Attribute>
   <Attribute attribute_name="strain">S1</Attribute>
   <Attribute attribute_name="isolation source">leaf</Attribute>
   <Attribute attribute_name="lat lon">39.9 N 116.4 E</Attribute>
   <Attribute attribute_name="sample type">plant tissue</Attribute>
  </Attributes>
 </BioSample>
</BioSampleSet>
"""

MOCK_SRA_XML = """<?xml version="1.0" encoding="UTF-8"?>
<EXPERIMENT_PACKAGE_SET>
 <EXPERIMENT_PACKAGE>
  <SAMPLE>
   <IDENTIFIERS>
    <EXTERNAL_ID namespace="BioSample">SAMN000001</EXTERNAL_ID>
   </IDENTIFIERS>
   <SAMPLE_NAME>
    <SCIENTIFIC_NAME>Tomato spotted wilt virus</SCIENTIFIC_NAME>
   </SAMPLE_NAME>
  </SAMPLE>
  <RUN_SET>
   <RUN accession="SRR000001"/>
  </RUN_SET>
 </EXPERIMENT_PACKAGE>
</EXPERIMENT_PACKAGE_SET>
"""

MOCK_GB_TEXT = """LOCUS       NC_000001                  60 bp    RNA     linear   VRL 01-JAN-2026
DEFINITION  Test virus isolate B1 complete genome.
ACCESSION   NC_000001
VERSION     NC_000001.1
KEYWORDS    .
SOURCE      Test virus
  ORGANISM  Test virus
            Viruses; Riboviria; Orthornavirae.
FEATURES             Location/Qualifiers
     source          1..60
                     /organism="Test virus"
                     /mol_type="genomic RNA"
                     /isolate="B1"
                     /host="Nicotiana benthamiana"
                     /country="China: Beijing"
                     /collection_date="2025-05-01"
                     /lat_lon="39.9 N 116.4 E"
     CDS             1..30
                     /product="movement protein"
                     /protein_id="QAB00001.1"
                     /transl_table=11
ORIGIN
        1 atggccattg taatgggccg ctgctaacaa agcccgaaag gaagctgagt tggctgctgc
//
"""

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


def _exe_from(path):
    p = str(path or "").strip().strip('"')
    if not p:
        return None
    if os.path.isdir(p):
        for name in ("table2asn.exe", "table2asn", "linux64.table2asn"):
            cand = os.path.join(p, name)
            if os.path.isfile(cand):
                return cand
        return None
    return p if os.path.isfile(p) else None


def t2a_path():
    p = os.environ.get("TABLE2ASN_BIN", "").strip() or _INITIAL_T2A
    found = _exe_from(p)
    if found:
        return found
    for cand in T2A_CANDIDATES:
        if os.path.isfile(cand):
            return cand
    return None


def val_text(pkg_dir, pkg_id):
    path = os.path.join(pkg_dir, pkg_id + ".val")
    return read(path) if os.path.isfile(path) else ""


def find_package_dir(root, pkg_id):
    """Resolve a package dir under per-owner (<root>/<owner>/<pkg_id>) or
    legacy flat (<root>/<pkg_id>) layout using actual on-disk layout."""
    if not pkg_id:
        return ""
    direct = os.path.join(root, pkg_id)
    if os.path.isfile(os.path.join(direct, "package.json")):
        return direct
    try:
        names = os.listdir(root)
    except OSError:
        return ""
    for name in names:
        nested = os.path.join(root, name, pkg_id)
        if os.path.isfile(os.path.join(nested, "package.json")):
            return nested
    return ""


def api_owner_dir(root, client, api):
    """Expected per-owner package root for the test client's guest cookie."""
    cookie = client.get_cookie(api.pvdb_sso.GUEST_COOKIE)
    owner = cookie.value if cookie is not None else ""
    if not owner:
        return root
    return os.path.join(root, api.pvdb_sso.owner_dir_name(owner))


def main():
    # 测试自包含：匿名构建需要显式 bypass（生产要求登录）；不覆盖外部显式值
    os.environ.setdefault("NCBISUB_ALLOW_ANON", "1")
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
    # 管道状态 / 提交台账也写进 tmp：测试期间不在仓库里落状态文件
    os.environ["NCBISUB_PIPELINES_DIR"] = os.path.join(tmp, "pipelines")
    os.environ["NCBISUB_LEDGER_DIR"] = os.path.join(tmp, "ledger")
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
        import ncbisub_ledger as ledger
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

        # 回归：API 包按 per-owner 布局落盘 <root>/<owner>/<pkg_id>；
        # 不同 guest 的包互不混放，_resolve_package_dir 仍能定位。
        api_root = os.path.join(tmp, "api_packages")
        guest_cookie = client.get_cookie(api.pvdb_sso.GUEST_COOKIE)
        guest_id = guest_cookie.value if guest_cookie is not None else ""
        owner_dir = api_owner_dir(api_root, client, api)
        pid_dir = find_package_dir(api_root, pid)
        check("API per-owner layout: <root>/<guest>/<pkg_id> (no flat dir)",
              bool(guest_id) and os.path.isfile(
                  os.path.join(owner_dir, pid, "package.json"))
              and not os.path.exists(os.path.join(api_root, pid))
              and os.path.abspath(pid_dir)
              == os.path.abspath(os.path.join(owner_dir, pid)),
              (guest_id, pid_dir,
               os.listdir(api_root) if os.path.isdir(api_root) else []))
        if pid_dir:
            pid_manifest = json.loads(read(os.path.join(pid_dir,
                                                        "package.json")))
            check("manifest owner matches guest cookie",
                  pid_manifest.get("owner") == guest_id,
                  (pid_manifest.get("owner"), guest_id))
        check("_resolve_package_dir resolves nested owner package",
              os.path.abspath(api._resolve_package_dir(pid))
              == os.path.abspath(os.path.join(owner_dir, pid)))

        other = api.app.test_client()
        other.get("/")
        other_cookie = other.get_cookie(api.pvdb_sso.GUEST_COOKIE)
        other_guest = other_cookie.value if other_cookie is not None else ""
        r_other = other.post("/api/build", json={
            "fasta_text": ">isolation_seq\n" + "ACGT" * 30 + "\n",
            "organism": "Isolation test virus",
            "project_name": "Isolation fixture",
        })
        jo = r_other.get_json() or {}
        other_pid = jo.get("package_id", "")
        other_dir = find_package_dir(api_root, other_pid)
        other_owner_dir = os.path.join(
            api_root, api.pvdb_sso.owner_dir_name(other_guest))
        check("separate guest -> separate owner dir (isolation preserved)",
              r_other.status_code == 200 and bool(other_pid)
              and bool(other_guest) and other_guest != guest_id
              and other_dir
              and os.path.abspath(other_dir)
              == os.path.abspath(os.path.join(other_owner_dir, other_pid))
              and os.path.dirname(os.path.abspath(other_dir))
              != os.path.dirname(os.path.abspath(pid_dir)),
              (r_other.status_code, jo.get("error"), other_guest,
               other_dir, pid_dir))
        check("each owner package still resolves uniquely",
              os.path.abspath(api._resolve_package_dir(pid))
              == os.path.abspath(pid_dir)
              and os.path.abspath(api._resolve_package_dir(other_pid))
              == os.path.abspath(other_dir),
              (pid_dir, other_dir))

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

        section("12. Flask API: orfann job + identify alignment + degradation")
        zip_path = os.path.join(FIX, "fixture_orfann_export.zip")
        json_path = os.path.join(FIX, "fixture_identify_export.json")

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_GET(self):
                if self.path == "/ncbi_export/fixture_job":
                    body = read(zip_path, "rb")
                    ctype = "application/zip"
                elif self.path.startswith(
                        "/identify/submission_export/fixture_meta"):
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
        old_meta = os.environ.get("IDENTIFY_BASE")
        try:
            os.environ["ORFANN_BASE"] = base
            os.environ["IDENTIFY_BASE"] = base
            r = client.post("/api/build", json={
                "orfann_job": "fixture_job",
                "identify_job": "fixture_meta",
                "genome_type": "RNA",
                "project_name": "Job fixture",
                "submitter_name": "Doe, Jane",
                "submitter_email": "jane.doe@example.org",
            })
            j = r.get_json() or {}
            check("job build -> 200", r.status_code == 200,
                  (r.status_code, j.get("error")))
            jpid = j.get("package_id", "")
            jpdir = find_package_dir(api_root, jpid) if jpid else ""
            fsa = (read(os.path.join(jpdir, "sequences.fsa"))
                   if jpdir else "")
            check("job fsa organism comes from identify",
                  "[organism=Tomato spotted wilt virus]" in fsa
                  and "[organism=Cucumber mosaic virus]" in fsa, fsa[:220])
            tbl = (read(os.path.join(jpdir, "featuretable.tbl"))
                   if jpdir else "")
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

            # 关闭 identify：连接拒绝 -> 降级但仍成功
            os.environ["IDENTIFY_BASE"] = "http://127.0.0.1:%d" % _closed_port()
            r = client.post("/api/build", json={
                "orfann_job": "fixture_job",
                "identify_job": "fixture_meta",
                "project_name": "Degraded",
            })
            j = r.get_json() or {}
            check("identify down -> build still 200",
                  r.status_code == 200, (r.status_code, j.get("error")))
            check("identify down -> warning recorded",
                  any("identify" in w for w in j.get("warnings", [])),
                  j.get("warnings"))
        finally:
            srv.shutdown()
            srv.server_close()
            if old_orfann is None:
                os.environ.pop("ORFANN_BASE", None)
            else:
                os.environ["ORFANN_BASE"] = old_orfann
            if old_meta is None:
                os.environ.pop("IDENTIFY_BASE", None)
            else:
                os.environ["IDENTIFY_BASE"] = old_meta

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
        pdir = find_package_dir(os.path.join(tmp, "api_packages"), pid)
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
            vd_dir = find_package_dir(
                os.path.join(tmp, "api_packages"),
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
            fd_dir = find_package_dir(
                os.path.join(tmp, "api_packages"),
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

        section("22. identify placeholder organism (deterministic 'Genus sp. ctXXXX')")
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
        ph_json = os.path.join(tmp, "placeholder_identify.json")
        with open(ph_json, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(ph_meta, fh, ensure_ascii=False)

        class PhHandler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_GET(self):
                if self.path == "/ncbi_export/fixture_job":
                    body, ctype = read(zip_path, "rb"), "application/zip"
                elif self.path.startswith(
                        "/identify/submission_export/phjob"):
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
        ph_old_meta = os.environ.get("IDENTIFY_BASE")
        try:
            os.environ["ORFANN_BASE"] = ph_base
            os.environ["IDENTIFY_BASE"] = ph_base
            builds, ph_warns = [], []
            for _i in range(2):
                r = client.post("/api/build", json={
                    "orfann_job": "fixture_job",
                    "identify_job": "phjob",
                    "project_name": "Placeholder fixture",
                })
                j = r.get_json() or {}
                ph_dir = find_package_dir(
                    os.path.join(tmp, "api_packages"),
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
                os.environ.pop("IDENTIFY_BASE", None)
            else:
                os.environ["IDENTIFY_BASE"] = ph_old_meta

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
            api_dir = os.path.join(
                api_owner_dir(os.path.join(tmp, "api_packages"), client, api),
                pub_id)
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

        # ------------------------------------------------------------------
        # 特性 A：一键全链（POST /api/pipeline）
        # ------------------------------------------------------------------
        section("25. pipeline: FASTA -> orfann + identify -> package (async)")
        pl_zip = os.path.join(FIX, "fixture_orfann_export.zip")
        pl_meta_json = os.path.join(FIX, "fixture_identify_export.json")
        pl_calls = {"submit": 0, "classify": 0, "status": 0}

        class PlHandler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def _send(self, code, body, ctype):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                if self.path == "/api/submit":
                    pl_calls["submit"] += 1
                    try:
                        payload = json.loads(body.decode("utf-8") or "{}")
                    except ValueError:
                        payload = {}
                    pl_calls["fasta_bytes"] = len(payload.get("fasta") or "")
                    pl_calls["filename"] = payload.get("filename") or ""
                    pl_calls["mode"] = payload.get("mode") or ""
                    self._send(201, json.dumps({
                        "ok": True, "job": "pl_job", "genomes": ["g1", "g2"],
                        "n_orfs": 6}).encode("utf-8"), "application/json")
                elif self.path == "/identify/classify":
                    pl_calls["classify"] += 1
                    pl_calls["classify_ctype"] = self.headers.get(
                        "Content-Type", "")
                    self._send(200, json.dumps({"job_id": "pl_meta",
                                                "status": "queued"}).encode(),
                               "application/json")
                else:
                    self._send(404, b'{"error":"nope"}', "application/json")

            def do_GET(self):
                if self.path == "/ncbi_export/pl_job":
                    self._send(200, read(pl_zip, "rb"), "application/zip")
                elif self.path == "/identify/status/pl_meta":
                    pl_calls["status"] += 1
                    # 第一次 running：验证真实轮询 + 进度页 meta refresh
                    st = "running" if pl_calls["status"] == 1 else "done"
                    self._send(200, json.dumps({"id": "pl_meta",
                                                "status": st}).encode(),
                               "application/json")
                elif self.path == "/identify/submission_export/pl_meta":
                    self._send(200, read(pl_meta_json, "rb"), "application/json")
                else:
                    self._send(404, b'{"error":"nope"}', "application/json")

        pl_srv = ThreadingHTTPServer(("127.0.0.1", 0), PlHandler)
        pl_base = "http://127.0.0.1:%d" % pl_srv.server_address[1]
        threading.Thread(target=pl_srv.serve_forever, daemon=True).start()
        pl_old_orfann = os.environ.get("ORFANN_BASE")
        pl_old_meta = os.environ.get("IDENTIFY_BASE")
        try:
            os.environ["ORFANN_BASE"] = pl_base
            os.environ["IDENTIFY_BASE"] = pl_base
            r = client.post(
                "/api/pipeline",
                data={
                    "genome_type": "RNA",
                    "project_name": "Pipeline fixture",
                    "submitter_name": "Doe, Jane",
                    "submitter_email": "jane.doe@example.org",
                    "authors": "Doe, Jane",
                    "fasta_upload": (io.BytesIO(read(
                        os.path.join(FIX, "fixture_genomes.fna"), "rb")),
                        "fixture_genomes.fna"),
                },
                content_type="multipart/form-data")
            pj = r.get_json() or {}
            pl_id = pj.get("pipeline_id", "")
            check("POST /api/pipeline -> 200 queued + pipeline_id/status_url",
                  r.status_code == 200 and pj.get("status") == "queued"
                  and pl_id.startswith("pl")
                  and pj.get("status_url", "").endswith("/pipeline/" + pl_id),
                  (r.status_code, pj))

            page = client.get("/pipeline/%s" % pl_id)
            check("pipeline page 200 while running + meta refresh",
                  page.status_code == 200
                  and b'http-equiv="refresh"' in page.data,
                  (page.status_code, page.data[:300]))

            st = _wait_pipeline(client, pl_id)
            steps = st.get("steps") or {}
            check("pipeline finished done",
                  st.get("status") == "done", (st.get("status"), st.get("error")))
            check("pipeline ran all 4 steps to done",
                  all((steps.get(n) or {}).get("status") == "done"
                      for n in api.pipeline.STEPS),
                  {n: (steps.get(n) or {}).get("status")
                   for n in api.pipeline.STEPS})
            check("pipeline step order orfann -> merge -> build",
                  steps["orfann_submit"]["finished"]
                  <= steps["merge"]["started"]
                  and steps["merge"]["finished"]
                  <= steps["build"]["started"],
                  {n: (steps[n]["started"], steps[n]["finished"])
                   for n in api.pipeline.STEPS})
            check("pipeline step timings recorded (elapsed_s floats)",
                  all(isinstance(steps[n].get("elapsed_s"), (int, float))
                      for n in api.pipeline.STEPS)
                  and st.get("elapsed_s", -1) >= 0,
                  {n: steps[n].get("elapsed_s") for n in api.pipeline.STEPS})
            check("pipeline records orfann/identify job ids",
                  st.get("orfann_job") == "pl_job"
                  and st.get("identify_job") == "pl_meta"
                  and steps["orfann_submit"].get("job_id") == "pl_job"
                  and steps["identify_classify"].get("job_id") == "pl_meta",
                  (st.get("orfann_job"), st.get("identify_job")))
            check("identify was actually polled (running -> done)",
                  pl_calls["status"] >= 2, pl_calls)
            check("orfann got FASTA text + fast mode + legit filename",
                  pl_calls["submit"] == 1
                  and pl_calls.get("fasta_bytes", 0) > 0
                  and pl_calls.get("mode") == "fast"
                  and pl_calls.get("filename", "").endswith(
                      (".fna", ".fa", ".fasta")),
                  pl_calls)
            check("identify classify received multipart file upload",
                  pl_calls["classify"] == 1
                  and "multipart/form-data" in pl_calls.get(
                      "classify_ctype", ""), pl_calls)

            pl_pid = st.get("package_id", "")
            pl_dir = (find_package_dir(os.path.join(tmp, "api_packages"),
                                       pl_pid) if pl_pid else "")
            pl_fsa = (read(os.path.join(pl_dir, "sequences.fsa"))
                      if pl_dir and os.path.isdir(pl_dir) else "")
            check("pipeline package exists under packages/",
                  bool(pl_pid) and os.path.isfile(
                      os.path.join(pl_dir, "package.json")), (pl_pid, pl_dir))
            check("pipeline fsa organism comes from identify",
                  "[organism=Tomato spotted wilt virus]" in pl_fsa
                  and "[organism=Cucumber mosaic virus]" in pl_fsa,
                  pl_fsa[:220])
            check("pipeline tbl comes from orfann zip",
                  read(os.path.join(pl_dir, "featuretable.tbl"))
                  == read(os.path.join(FIX, "fixture_submit.tbl"))
                  if pl_dir and os.path.isdir(pl_dir) else False)

            page = client.get("/pipeline/%s" % pl_id)
            check("pipeline page after done -> 200 + package link",
                  page.status_code == 200 and pl_pid.encode() in page.data,
                  (page.status_code, page.data[:200]))
            check("pipeline page after done has no meta refresh",
                  b'http-equiv="refresh"' not in page.data)
            r = client.get("/api/pipeline/%s" % pl_id)
            jj = r.get_json() or {}
            check("GET /api/pipeline/<id> JSON done + package_url",
                  r.status_code == 200 and jj.get("status") == "done"
                  and jj.get("package_id") == pl_pid
                  and jj.get("package_url", "").endswith("/package/" + pl_pid),
                  (r.status_code, jj.get("status")))
            check("unknown pipeline -> 404 (page + JSON)",
                  client.get("/pipeline/pl_nope").status_code == 404
                  and client.get("/api/pipeline/pl_nope").status_code == 404)
            check("pipeline package also landed in the ledger",
                  ledger.get(pl_pid) is not None
                  and len(ledger.get(pl_pid).get("organisms") or []) == 2,
                  ledger.get(pl_pid))
        finally:
            pl_srv.shutdown()
            pl_srv.server_close()
            if pl_old_orfann is None:
                os.environ.pop("ORFANN_BASE", None)
            else:
                os.environ["ORFANN_BASE"] = pl_old_orfann
            if pl_old_meta is None:
                os.environ.pop("IDENTIFY_BASE", None)
            else:
                os.environ["IDENTIFY_BASE"] = pl_old_meta

        # ------------------------------------------------------------------
        # 特性 A：降级路径
        # ------------------------------------------------------------------
        section("26. pipeline degradation: identify 404/down + orfann 400")

        class DegHandler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def _send(self, code, body, ctype):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                if self.path == "/api/submit":
                    self._send(201, json.dumps({
                        "job": "deg_job", "genomes": ["a", "b"],
                        "n_orfs": 3}).encode("utf-8"), "application/json")
                else:
                    # identify 全挂：classify 404
                    self._send(404, b'{"error":"identify offline"}',
                               "application/json")

            def do_GET(self):
                if self.path == "/ncbi_export/deg_job":
                    self._send(200, read(pl_zip, "rb"), "application/zip")
                else:
                    self._send(404, b'{"error":"nope"}', "application/json")

        deg_srv = ThreadingHTTPServer(("127.0.0.1", 0), DegHandler)
        deg_base = "http://127.0.0.1:%d" % deg_srv.server_address[1]
        threading.Thread(target=deg_srv.serve_forever, daemon=True).start()
        deg_old_orfann = os.environ.get("ORFANN_BASE")
        deg_old_meta = os.environ.get("IDENTIFY_BASE")
        try:
            os.environ["ORFANN_BASE"] = deg_base
            os.environ["IDENTIFY_BASE"] = deg_base
            r = client.post(
                "/api/pipeline",
                data={
                    "project_name": "Degraded pipeline",
                    "fasta_upload": (io.BytesIO(read(
                        os.path.join(FIX, "fixture_genomes.fna"), "rb")),
                        "fixture_genomes.fna"),
                },
                content_type="multipart/form-data")
            dj = r.get_json() or {}
            dst = _wait_pipeline(client, dj.get("pipeline_id", ""))
            dpid = dst.get("package_id", "")
            ddir = (find_package_dir(os.path.join(tmp, "api_packages"), dpid)
                    if dpid else "")
            dfsa = (read(os.path.join(ddir, "sequences.fsa"))
                    if ddir and os.path.isdir(ddir) else "")
            check("identify 404 -> pipeline still done with package",
                  r.status_code == 200 and dst.get("status") == "done"
                  and bool(dpid)
                  and os.path.isfile(os.path.join(ddir, "package.json")),
                  (r.status_code, dst.get("status"), dst.get("error")))
            check("identify 404 -> step degraded + warning",
                  dst["steps"]["identify_classify"]["status"] == "degraded"
                  and any("identify" in w for w in dst.get("warnings") or []),
                  (dst["steps"]["identify_classify"],
                   dst.get("warnings")))
            check("identify 404 -> placeholder organism in package",
                  "[organism=unclassified virus]" in dfsa, dfsa[:200])

            # identify 完全不可达（连接拒绝）
            os.environ["IDENTIFY_BASE"] = "http://127.0.0.1:%d" % _closed_port()
            r = client.post(
                "/api/pipeline",
                data={"fasta_upload": (io.BytesIO(read(
                    os.path.join(FIX, "fixture_genomes.fna"), "rb")),
                    "fixture_genomes.fna")},
                content_type="multipart/form-data")
            dst2 = _wait_pipeline(client, (r.get_json() or {}).get(
                "pipeline_id", ""))
            check("identify down -> pipeline still done + warning",
                  dst2.get("status") == "done"
                  and bool(dst2.get("package_id"))
                  and any("identify" in w for w in dst2.get("warnings") or []),
                  (dst2.get("status"), dst2.get("warnings")))

            # orfann 400：管道 fail，错误带上游原文
            class BadOrfann(BaseHTTPRequestHandler):
                def log_message(self, *_a):
                    pass

                def do_POST(self):
                    length = int(self.headers.get("Content-Length") or 0)
                    if length:
                        self.rfile.read(length)
                    body = b'{"error":"orfann rejected: bad fasta header"}'
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            bad_srv = ThreadingHTTPServer(("127.0.0.1", 0), BadOrfann)
            os.environ["ORFANN_BASE"] = "http://127.0.0.1:%d" % \
                bad_srv.server_address[1]
            threading.Thread(target=bad_srv.serve_forever, daemon=True).start()
            try:
                r = client.post(
                    "/api/pipeline",
                    data={"fasta_upload": (io.BytesIO(read(
                        os.path.join(FIX, "fixture_genomes.fna"), "rb")),
                        "fixture_genomes.fna")},
                    content_type="multipart/form-data")
                fj = _wait_pipeline(client, (r.get_json() or {}).get(
                    "pipeline_id", ""))
                check("orfann 400 -> pipeline failed",
                      fj.get("status") == "failed", fj.get("status"))
                check("orfann 400 -> upstream error text preserved",
                      "orfann" in (fj.get("error") or "")
                      and "bad fasta header" in (fj.get("error") or ""),
                      fj.get("error"))
                check("orfann 400 -> build step skipped, no package",
                      fj["steps"]["orfann_submit"]["status"] == "failed"
                      and fj["steps"]["build"]["status"] == "skipped"
                      and not fj.get("package_id"),
                      {n: fj["steps"][n]["status"]
                       for n in api.pipeline.STEPS})
            finally:
                bad_srv.shutdown()
                bad_srv.server_close()
        finally:
            deg_srv.shutdown()
            deg_srv.server_close()
            if deg_old_orfann is None:
                os.environ.pop("ORFANN_BASE", None)
            else:
                os.environ["ORFANN_BASE"] = deg_old_orfann
            if deg_old_meta is None:
                os.environ.pop("IDENTIFY_BASE", None)
            else:
                os.environ["IDENTIFY_BASE"] = deg_old_meta

        # ------------------------------------------------------------------
        # 特性 D：提交台账
        # ------------------------------------------------------------------
        section("27. ledger: auto-record, submission update, page, CSV, TTL-safe")
        led_root = os.path.join(tmp, "ledger_section27")
        os.environ["NCBISUB_LEDGER_DIR"] = led_root
        led_path = os.path.join(led_root, "ledger.jsonl")
        check("ledger dir created on demand",
              ledger.ledger_dir() == led_root and os.path.isdir(led_root))

        r = client.post("/api/build", data={
            "genome_type": "RNA",
            "project_name": "Ledger fixture",
            "submitter_name": "Doe, Jane",
            "submitter_email": "jane.doe@example.org",
            "authors": "Doe, Jane",
            "fasta_upload": (io.BytesIO(read(
                os.path.join(FIX, "fixture_genomes.fna"), "rb")),
                "fixture_genomes.fna"),
            "metadata_tsv_upload": (io.BytesIO(read(
                os.path.join(FIX, "fixture_metadata.tsv"), "rb")),
                "fixture_metadata.tsv"),
        }, content_type="multipart/form-data")
        bj = r.get_json() or {}
        lpid = bj.get("package_id", "")
        check("build ok for ledger test", r.status_code == 200 and bool(lpid),
              (r.status_code, bj.get("error")))
        led_lines = [ln for ln in read(led_path).splitlines() if ln.strip()]
        check("build -> ledger.jsonl has exactly one line",
              len(led_lines) == 1, led_lines)
        led_entry = json.loads(led_lines[0]) if led_lines else {}
        check("ledger row has pkg_id/created/project/source_kind/engine",
              led_entry.get("pkg_id") == lpid
              and led_entry.get("created")
              and led_entry.get("project_name") == "Ledger fixture"
              and led_entry.get("source_kind") == "isolate"
              and led_entry.get("engine"),
              led_entry)
        check("ledger row counts sequences/organisms/val_errors/revisions",
              led_entry.get("n_sequences") == 2
              and len(led_entry.get("organisms") or []) == 2
              and led_entry.get("val_errors") == 0
              and led_entry.get("revisions") == 0
              and led_entry.get("status") == "draft",
              led_entry)

        led_pdir = find_package_dir(os.path.join(tmp, "api_packages"), lpid)
        rows_for_ledger = bs.rows_from_package(led_pdir)
        r = client.post("/package/%s/rebuild" % lpid,
                        json={"rows": rows_for_ledger})
        check("rebuild ok for ledger test", r.status_code == 200,
              (r.status_code, r.data[:200]))
        led_lines = [ln for ln in read(led_path).splitlines() if ln.strip()]
        led_entry = json.loads(led_lines[-1]) if led_lines else {}
        check("rebuild -> ledger still one line, revisions=1",
              len(led_lines) == 1 and led_entry.get("revisions") == 1,
              (len(led_lines), led_entry.get("revisions")))

        r = client.post("/api/ledger/%s" % lpid, json={
            "bankit_submission_id": "SUB-123456",
            "status": "submitted",
            "notes": "queued at NCBI",
        })
        lj = r.get_json() or {}
        check("POST /api/ledger/<pkg> -> 200 + updated entry",
              r.status_code == 200
              and (lj.get("entry") or {}).get("bankit_submission_id")
              == "SUB-123456"
              and (lj.get("entry") or {}).get("status") == "submitted",
              (r.status_code, lj))
        led_entry = ledger.get(lpid) or {}
        check("ledger submission fields persisted to JSONL",
              led_entry.get("bankit_submission_id") == "SUB-123456"
              and led_entry.get("status") == "submitted"
              and led_entry.get("notes") == "queued at NCBI", led_entry)
        r = client.post("/api/ledger/%s" % lpid, json={"status": "bogus"})
        check("invalid ledger status -> 400", r.status_code == 400,
              (r.status_code, r.data[:120]))
        r = client.post("/api/ledger/pkg_missing_xyz", json={"notes": "x"})
        check("unknown pkg ledger update -> 404", r.status_code == 404,
              r.status_code)

        # rebuild 不能把已补写的 BankIt 编号/状态冲掉
        r = client.post("/package/%s/rebuild" % lpid,
                        json={"rows": rows_for_ledger})
        led_entry = ledger.get(lpid) or {}
        check("rebuild after update keeps bankit id/status, revisions=2",
              r.status_code == 200 and led_entry.get("revisions") == 2
              and led_entry.get("bankit_submission_id") == "SUB-123456"
              and led_entry.get("status") == "submitted"
              and led_entry.get("notes") == "queued at NCBI", led_entry)

        page = client.get("/ledger")
        body = page.get_data(as_text=True)
        check("GET /ledger -> 200 with row + submission info",
              page.status_code == 200 and lpid in body
              and "SUB-123456" in body and "queued at NCBI" in body,
              (page.status_code, body[:300]))
        check("ledger page links the live package",
              page.status_code == 200
              and ('href="/package/%s"' % lpid) in body,
              (page.status_code, body[:300]))

        csv_resp = client.get("/ledger.csv")
        csv_text = csv_resp.get_data(as_text=True).lstrip("\ufeff")
        check("GET /ledger.csv -> 200 with header + row",
              csv_resp.status_code == 200
              and csv_text.splitlines()[0].startswith("pkg_id,created,updated")
              and lpid in csv_text and "SUB-123456" in csv_text
              and "present" in csv_text, csv_text[:300])

        # 包过期（目录被删）-> 页面明确标注、链接置灰、CSV 标 expired
        shutil.rmtree(led_pdir)
        page = client.get("/ledger")
        body = page.get_data(as_text=True)
        check("deleted package -> ledger page says 包已过期 + grey link",
              page.status_code == 200 and "包已过期" in body
              and ('<span class="mono expired">%s</span>' % lpid) in body
              and ('href="/package/%s"' % lpid) not in body,
              body[:400])
        csv_text = client.get("/ledger.csv").get_data(as_text=True).lstrip(
            "\ufeff")
        check("deleted package -> CSV package_state=expired",
              "expired" in csv_text and lpid in csv_text, csv_text[:300])

        # TTL sweeper 只扫 packages/：构造过期假包，账本必须原样保留
        old_ttl27 = os.environ.get("PACKAGE_TTL_HOURS")
        os.environ["PACKAGE_TTL_HOURS"] = "0.001"
        fake = os.path.join(tmp, "api_packages", "pkg_ledger_expired")
        os.makedirs(fake, exist_ok=True)
        with open(os.path.join(fake, "package.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{}")
        stale27 = time.time() - 10
        os.utime(fake, (stale27, stale27))
        removed = api._sweep_expired_packages(force=True)
        if old_ttl27 is None:
            os.environ.pop("PACKAGE_TTL_HOURS", None)
        else:
            os.environ["PACKAGE_TTL_HOURS"] = old_ttl27
        check("TTL sweep removed the expired fake package",
              "pkg_ledger_expired" in removed and not os.path.isdir(fake),
              removed)
        check("TTL sweep does NOT delete ledger.jsonl",
              os.path.isfile(led_path)
              and (ledger.get(lpid) or {}).get("bankit_submission_id")
              == "SUB-123456")
        check("ledger survives sweep for an already-deleted package",
              ledger.get(lpid) is not None)

        section("28. NCBI fetch: biosample/sra/nuccore + metadata TSV + .tbl scaffold")
        import ncbi_fetch
        import ncbisub_batch as batch
        import ncbisub_common as common

        os.environ["NO_PROXY"] = "127.0.0.1,localhost"
        os.environ["no_proxy"] = "127.0.0.1,localhost"
        EU_REQ = []

        class EutilsHandler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def _send(self, body, code=200, ctype="text/xml"):
                if isinstance(body, str):
                    body = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                db = (qs.get("db") or [""])[0]
                ident = (qs.get("id") or [""])[0].upper()
                EU_REQ.append({"db": db, "id": ident, "query": qs})
                if db == "biosample" and ident == "SAMN000001":
                    self._send(MOCK_BIOSAMPLE_XML)
                elif db == "sra" and ident == "SRR000001":
                    self._send(MOCK_SRA_XML)
                elif db == "nuccore" and ident.startswith("NC_000001"):
                    self._send(MOCK_GB_TEXT, ctype="text/plain")
                elif db in ("biosample", "sra", "nuccore"):
                    self._send("")  # 空响应 -> FetchError
                else:
                    self._send("unknown db", code=404, ctype="text/plain")

        eu_srv = ThreadingHTTPServer(("127.0.0.1", 0), EutilsHandler)
        threading.Thread(target=eu_srv.serve_forever, daemon=True).start()
        eu_base = "http://127.0.0.1:%d/entrez/eutils/" % eu_srv.server_address[1]
        os.environ["NCBI_EUTILS_BASE"] = eu_base
        os.environ.pop("NCBI_API_KEY", None)
        try:
            check("NCBI_EUTILS_BASE env overrides eutils base",
                  ncbi_fetch.eutils_base() == eu_base,
                  ncbi_fetch.eutils_base())
            check("classify_accession covers biosample/sra/nuccore/unknown",
                  ncbi_fetch.classify_accession("SAMN000001") == "biosample"
                  and ncbi_fetch.classify_accession("SRR000001") == "sra"
                  and ncbi_fetch.classify_accession("NC_001616.1") == "nuccore"
                  and ncbi_fetch.classify_accession("BADACC") == "")

            bio = ncbi_fetch.fetch_biosample("SAMN000001")
            check("biosample attributes -> our metadata columns",
                  bio["sequence_name"] == "SAMN000001"
                  and bio["organism"] == "Tomato spotted wilt virus"
                  and bio["collection_date"] == "2025-05-01"
                  and bio["country"] == "China: Beijing"
                  and bio["host"] == "Nicotiana benthamiana"
                  and bio["isolate"] == "B1"
                  and bio["strain"] == "S1"
                  and bio["isolation_source"] == "leaf"
                  and bio["lat_lon"] == "39.9 N 116.4 E", bio)
            check("unmapped biosample attribute lands in note",
                  bio["note"].startswith("biosample attr:")
                  and "sample type=plant tissue" in bio["note"], bio["note"])

            sra = ncbi_fetch.fetch_sra_run("SRR000001")
            check("sra -> biosample chain fills run + BioSample",
                  sra["sequence_name"] == "SRR000001"
                  and sra["bio_sample"] == "SAMN000001"
                  and sra["organism"] == "Tomato spotted wilt virus"
                  and sra["host"] == "Nicotiana benthamiana", sra)
            dbs = [req["db"] for req in EU_REQ]
            check("sra chain issued sra then a second biosample request",
                  dbs.count("sra") == 1 and dbs.count("biosample") == 2, dbs)

            nc_row, gb_text = ncbi_fetch.fetch_nuccore("NC_000001")
            check("nuccore flatfile parsed (organism/isolate/host/country)",
                  nc_row["accession"] == "NC_000001.1"
                  and nc_row["organism"] == "Test virus"
                  and nc_row["isolate"] == "B1"
                  and nc_row["host"] == "Nicotiana benthamiana"
                  and nc_row["country"] == "China: Beijing"
                  and "complete genome" in nc_row["definition"]
                  and "LOCUS" in gb_text, (nc_row, gb_text[:120]))

            rows, warnings, errors = ncbi_fetch.fetch_rows(
                ["SAMN000001", "SRR000001", "NC_000001", "BADACC",
                 "NC_999999"])
            check("fetch_rows returns 3 rows + 2 errors (bad acc non-fatal)",
                  len(rows) == 3 and len(errors) == 2, (len(rows), errors))
            check("rows keep input order despite bad accessions",
                  [r["sequence_name"] for r in rows]
                  == ["SAMN000001", "SRR000001", "NC_000001.1"])
            check("unknown-prefix error names the accession",
                  any("BADACC" in e and "未知" in e for e in errors), errors)
            check("upstream empty response becomes error, not exception",
                  any("NC_999999" in e for e in errors), errors)
            check("failed accession adds a skip warning",
                  any("NC_999999" in w and "失败" in w for w in warnings),
                  warnings)

            tsv = ncbi_fetch.rows_to_metadata_tsv(rows)
            parsed, parse_w = bs.parse_metadata_text(
                tsv, "fetched_metadata.tsv")
            check("metadata_tsv feeds parse_metadata_text (3 rows)",
                  len(parsed) == 3 and not parse_w, parse_w)
            check("metadata_tsv keeps biosample/sra/nuccore values",
                  parsed[0]["organism"] == "Tomato spotted wilt virus"
                  and parsed[0]["country"] == "China: Beijing"
                  and parsed[1]["bio_sample"] == "SAMN000001"
                  and parsed[2]["host"] == "Nicotiana benthamiana",
                  parsed)

            orig_sleep = ncbi_fetch.time.sleep
            slept = []
            ncbi_fetch.time.sleep = lambda sec: slept.append(sec)
            try:
                ncbi_fetch.fetch_rows(["SAMN000001"])
            finally:
                ncbi_fetch.time.sleep = orig_sleep
            check("no NCBI_API_KEY -> time.sleep(0.34) before request",
                  len(slept) == 1 and abs(slept[0] - 0.34) < 1e-9, slept)

            os.environ["NCBI_API_KEY"] = "testkey"
            os.environ["NCBI_EMAIL"] = "lab@example.org"
            slept2 = []
            ncbi_fetch.time.sleep = lambda sec: slept2.append(sec)
            try:
                ncbi_fetch.fetch_rows(["SAMN000001"])
                key_query = EU_REQ[-1]["query"]
            finally:
                ncbi_fetch.time.sleep = orig_sleep
                os.environ.pop("NCBI_API_KEY", None)
                os.environ.pop("NCBI_EMAIL", None)
            check("NCBI_API_KEY -> no throttle sleep", not slept2, slept2)
            check("eutils query carries tool/email/api_key",
                  key_query.get("tool") == ["ncbisub"]
                  and key_query.get("email") == ["lab@example.org"]
                  and key_query.get("api_key") == ["testkey"], key_query)

            r = client.post("/api/fetch_metadata", json={
                "accessions": ["SAMN000001", "SRR000001", "NC_000001",
                               "BADACC", "NC_999999"]})
            fj = r.get_json() or {}
            check("POST /api/fetch_metadata -> 200 rows/warnings/errors/tsv",
                  r.status_code == 200 and len(fj.get("rows") or []) == 3
                  and len(fj.get("errors") or []) == 2
                  and fj.get("metadata_tsv", "").startswith(
                      "sequence_name\t"), (r.status_code, list(fj)))
            check("fetch_metadata TSV is parseable by build engine",
                  len(bs.parse_metadata_text(
                      fj.get("metadata_tsv") or "", "api_metadata.tsv")[0]) == 3)
            r = client.post("/api/fetch_metadata", json={"accessions": []})
            check("fetch_metadata with empty accessions -> 400",
                  r.status_code == 400, r.status_code)

            r = client.get("/api/reference_scaffold?acc=NC_000001")
            rj = r.get_json() or {}
            check("GET /api/reference_scaffold -> 200 tbl + stats + organism",
                  r.status_code == 200
                  and rj.get("tbl", "").startswith(">Feature NC_000001")
                  and (rj.get("stats") or {}).get("records_total") == 1
                  and (rj.get("stats") or {}).get("cds") == 1
                  and rj.get("organism") == "Test virus"
                  and str(rj.get("tbl_name", "")).endswith(".tbl"),
                  (r.status_code, rj.get("stats"), rj.get("organism")))
            check("reference .tbl has exactly one CDS on NC_000001",
                  bs.tbl_stats(rj.get("tbl") or "").get(
                      "NC_000001", [0, 0])[0] == 1,
                  bs.tbl_stats(rj.get("tbl") or ""))
            tbl_bytes, tstats = common.convert_gbk_to_tbl(
                gb_text, 0, ext=".gbf")
            check(".gbf text -> .tbl closed loop via shared gbk2tbl",
                  tbl_bytes.decode("utf-8").startswith(">Feature NC_000001")
                  and tstats.get("cds") == 1, tstats)
            check("reference_scaffold without acc -> 400",
                  client.get("/api/reference_scaffold").status_code == 400)
            check("reference_scaffold with non-nuccore acc -> 400",
                  client.get(
                      "/api/reference_scaffold?acc=BADACC").status_code == 400)
            r = client.get("/api/reference_scaffold?acc=NC_999999")
            check("reference_scaffold upstream miss -> 502",
                  r.status_code == 502, (r.status_code, r.get_json()))
        finally:
            eu_srv.shutdown()
            eu_srv.server_close()
            os.environ.pop("NCBI_EUTILS_BASE", None)
            os.environ.pop("NCBI_API_KEY", None)
            os.environ.pop("NCBI_EMAIL", None)

        section("29. batch build: grouping, subsets, zip, ledger, page")
        os.environ["NCBISUB_BATCHES_DIR"] = os.path.join(tmp, "batches")
        check("group_key_for: isolate > organism > unbatched",
              batch.group_key_for({"isolate": " A ", "organism": "B"}) == "A"
              and batch.group_key_for({"isolate": "", "organism": "B"}) == "B"
              and batch.group_key_for({}) == batch.UNBATCHED)
        groups, gw = batch.group_meta_rows(
            [{"sequence_name": "s1", "organism": "O"}],
            {"s1": "A", "s2": "B"})
        check("group_meta_rows puts metadata-less genomes in unbatched",
              [g["group_key"] for g in groups] == ["O", batch.UNBATCHED]
              and groups[0]["seqids"] == ["s1"]
              and groups[1]["seqids"] == ["s2"]
              and any("没有 metadata" in w for w in gw), (groups, gw))
        check("merge_bankit_texts keeps a single header",
              batch.merge_bankit_texts(["h\nx\n", "h\ny\n"]) == "h\nx\ny\n")
        check("new_batch_id matches BATCH_ID_RE",
              bool(batch.BATCH_ID_RE.match(batch.new_batch_id())))
        check("load_batch rejects path traversal id",
              batch.load_batch("../../etc/passwd") is None)

        try:
            batch.build_batch({"genomes": {}})
            missing_genome_err = None
        except bs.BuildError as exc:
            missing_genome_err = str(exc)
        check("build_batch without genomes -> BuildError",
              bool(missing_genome_err) and "genomes" in missing_genome_err,
              missing_genome_err)
        try:
            batch.build_batch({"genomes": {"s1": "ACGT"}, "meta_rows": []})
            missing_meta_err = None
        except bs.BuildError as exc:
            missing_meta_err = str(exc)
        check("build_batch without metadata -> BuildError",
              bool(missing_meta_err) and "metadata" in missing_meta_err,
              missing_meta_err)
        try:
            batch.build_batch({
                "genomes": {"s1": "ACGT"},
                "meta_rows": [{"sequence_name": "s1", "organism": "O"}],
                "tbl_text": "not a feature table",
                "out_root": os.path.join(tmp, "api_packages"),
                "t2a_bin": None,
            })
            all_fail_err = None
        except bs.BuildError as exc:
            all_fail_err = str(exc)
        check("every group failing -> BuildError (API maps 400)",
              bool(all_fail_err) and "没有生成任何包" in all_fail_err,
              all_fail_err)

        r = client.post("/api/build_batch", data={},
                        content_type="multipart/form-data")
        check("POST /api/build_batch without FASTA -> 400",
              r.status_code == 400
              and "fasta_upload" in ((r.get_json() or {}).get("error") or ""),
              (r.status_code, r.get_json()))
        r = client.post("/api/build_batch", data={
            "genome_type": "XYZ",
            "fasta_upload": (io.BytesIO(b">s1\nACGT\n"), "one.fna"),
            "metadata_tsv_upload": (io.BytesIO(
                b"sequence_name\torganism\ns1\tTest virus\n"),
                "one_meta.tsv"),
        }, content_type="multipart/form-data")
        check("all groups failing API -> 400 with error",
              r.status_code == 400
              and "没有生成任何包" in ((r.get_json() or {}).get("error") or ""),
              (r.status_code, r.get_json()))

        batch_genomes = {
            "B1_seg1": genomes["TSWV_fixture_seg1"],
            "B1_seg2": genomes["CMV_fixture_seg2"],
            "B2_seg1": genomes["TSWV_fixture_seg1"],
            "FB_seg1": genomes["CMV_fixture_seg2"],
        }
        batch_fasta = "".join(">%s\n%s\n" % (name, seq)
                              for name, seq in batch_genomes.items())
        _h_orf, orf_rows0 = bs.parse_tsv_text(
            read(os.path.join(FIX, "fixture_orfs.tsv")), "fixture_orfs.tsv")
        orf_lines = ["\t".join(_h_orf)]
        for dest, src in (("B1_seg1", "TSWV_fixture_seg1"),
                          ("B2_seg1", "TSWV_fixture_seg1"),
                          ("B1_seg2", "CMV_fixture_seg2"),
                          ("FB_seg1", "CMV_fixture_seg2")):
            idx = 0
            for row in orf_rows0:
                if row.get("genome") != src:
                    continue
                idx += 1
                values = []
                for col in _h_orf:
                    if col == "genome":
                        values.append(dest)
                    elif col == "orf_id":
                        values.append("%s_orf%02d" % (dest, idx))
                    else:
                        values.append(row.get(col, ""))
                orf_lines.append("\t".join(values))
        batch_orfs = "\n".join(orf_lines) + "\n"

        meta_header = ["sequence_name", "organism", "isolate", "strain",
                       "mol_type", "host", "collection_date", "country",
                       "geo_loc_name", "lat_lon", "bio_project", "bio_sample",
                       "sra", "isolation_source", "topology", "note"]

        def _batch_mrow(name, organism, isolate):
            return "\t".join([
                name, organism, isolate, "", "genomic RNA",
                "Nicotiana benthamiana", "2025-06-01", "China",
                "China: Beijing", "", "", "", "", "leaf", "linear",
                "batch fixture"])

        batch_meta = "\n".join(["\t".join(meta_header)] + [
            _batch_mrow("B1_seg1", "Tomato spotted wilt virus", "BATCH-A"),
            _batch_mrow("B1_seg2", "Cucumber mosaic virus", "BATCH-A"),
            _batch_mrow("B2_seg1", "Tomato spotted wilt virus", "BATCH-B"),
            _batch_mrow("FB_seg1", "Cucumber mosaic virus", ""),
            _batch_mrow("GHOST_seq", "Tomato spotted wilt virus",
                        "BATCH-GHOST"),
        ]) + "\n"

        r = client.post("/api/build_batch", data={
            "genome_type": "RNA",
            "source_kind": "isolate",
            "project_name": "Batch fixture",
            "submitter_name": "Doe, Jane",
            "submitter_email": "jane.doe@example.org",
            "affiliation": "Example Institute",
            "authors": "Doe, Jane",
            "fasta_upload": (io.BytesIO(batch_fasta.encode("utf-8")),
                             "batch.fna"),
            "metadata_tsv_upload": (io.BytesIO(batch_meta.encode("utf-8")),
                                    "batch_meta.tsv"),
            "orfs_tsv_upload": (io.BytesIO(batch_orfs.encode("utf-8")),
                                "batch_orfs.tsv"),
        }, content_type="multipart/form-data")
        bj = r.get_json() or {}
        check("POST /api/build_batch -> 200 batch_id + 3 packages",
              r.status_code == 200 and bool(bj.get("batch_id"))
              and len(bj.get("packages") or []) == 3,
              (r.status_code, bj.get("error"), bj.get("packages")))
        batch_id = bj.get("batch_id") or ""
        pkgs = dict((p.get("group_key"), p) for p in bj.get("packages") or [])
        expected = {
            "BATCH-A": {"B1_seg1", "B1_seg2"},
            "BATCH-B": {"B2_seg1"},
            "Cucumber mosaic virus": {"FB_seg1"},
        }
        check("groups keyed by isolate and organism fallback",
              set(pkgs) == set(expected), sorted(pkgs))
        check("no-matching-genome group skipped with warning",
              any("BATCH-GHOST" in w for w in (bj.get("warnings") or []))
              and any(s.get("group_key") == "BATCH-GHOST"
                      for s in (bj.get("skipped") or [])),
              (bj.get("warnings"), bj.get("skipped")))
        check("package summaries carry n_sequences/val_errors",
              all(p.get("n_sequences") == len(expected[p.get("group_key")])
                  and p.get("val_errors") == 0 for p in pkgs.values()),
              [(p.get("group_key"), p.get("n_sequences"),
                p.get("val_errors")) for p in pkgs.values()])

        ok_manifest = ok_fsa = ok_tbl = ok_ledger = True
        for key, want in expected.items():
            pkg_id = (pkgs.get(key) or {}).get("pkg_id") or ""
            pdir = find_package_dir(os.path.join(tmp, "api_packages"),
                                    pkg_id)
            try:
                manifest = json.loads(read(os.path.join(pdir,
                                                        "package.json")))
            except Exception:
                ok_manifest = ok_fsa = ok_tbl = ok_ledger = False
                continue
            counts = manifest.get("counts") or {}
            if (manifest.get("batch_id") != batch_id
                    or manifest.get("group_key") != key
                    or counts.get("sequences") != len(want)
                    or counts.get("cds") != 3 * len(want)):
                ok_manifest = False
            fsa_text = read(os.path.join(pdir, "sequences.fsa"))
            headers = set(ln[1:].split()[0] for ln in fsa_text.splitlines()
                          if ln.startswith(">"))
            if headers != want:
                ok_fsa = False
            tbl_text = read(os.path.join(pdir, "featuretable.tbl"))
            stats = bs.tbl_stats(tbl_text)
            if set(stats) != want or any(stats[k][0] != 3 for k in want):
                ok_tbl = False
            entry = ledger.get(pkg_id) or {}
            if (entry.get("batch_id") != batch_id
                    or entry.get("group_key") != key):
                ok_ledger = False
        check("subpackage manifests carry batch_id/group_key + subset counts",
              ok_manifest)
        check("subpackage sequences.fsa contains only its group seqids",
              ok_fsa)
        check("subpackage featuretable.tbl has 3 CDS per group seqid", ok_tbl)
        check("ledger rows for subpackages carry batch_id/group_key",
              ok_ledger)

        bdir = os.path.dirname(batch._batch_record_path(batch_id))
        check("batch record dir has batch.json/bankit/README",
              all(os.path.isfile(os.path.join(bdir, name))
                  for name in (batch.BATCH_RECORD, batch.BATCH_BANKIT,
                               batch.BATCH_README)))
        rec = batch.load_batch(batch_id) or {}
        check("batch.json records 3 packages + skipped group",
              rec.get("n_packages") == 3 and rec.get("batch_id") == batch_id
              and any(s.get("group_key") == "BATCH-GHOST"
                      for s in rec.get("skipped") or []), rec)
        bankit = batch.read_batch_text(batch_id, batch.BATCH_BANKIT)
        bankit_lines = [ln for ln in bankit.splitlines() if ln.strip()]
        check("merged batch bankit has one header + 4 data rows",
              sum(1 for ln in bankit_lines
                  if ln.startswith("Sequence ID\t")) == 1
              and len(bankit_lines) == 5, bankit_lines[:6])

        r = client.get("/batch/%s" % batch_id)
        body = r.get_data(as_text=True)
        check("GET /batch/<id> -> 200 with group keys + package links",
              r.status_code == 200 and "BATCH-A" in body
              and "BATCH-B" in body and "BATCH-GHOST" in body
              and ('href="/package/%s"'
                   % pkgs["BATCH-A"]["pkg_id"]) in body,
              (r.status_code, body[:300]))

        r = client.get("/batch/%s.zip" % batch_id)
        names = []
        inner_ok = False
        try:
            zf = zipfile.ZipFile(io.BytesIO(r.data))
            names = zf.namelist()
            inner_ok = True
            for key in expected:
                inner_name = pkgs[key]["pkg_id"] + ".zip"
                izf = zipfile.ZipFile(io.BytesIO(zf.read(inner_name)))
                inner = izf.namelist()
                if "sequences.fsa" not in inner or \
                        "featuretable.tbl" not in inner:
                    inner_ok = False
        except Exception as exc:
            inner_ok = False
            print("       zip parse failed:", exc)
        check("GET /batch/<id>.zip -> zip-of-zips + merged bankit + README",
              r.status_code == 200 and inner_ok
              and all((pkgs[k]["pkg_id"] + ".zip") in names
                      for k in expected)
              and batch.BATCH_BANKIT in names
              and batch.BATCH_README in names, (r.status_code, names))
        check("batch zip served as application/zip attachment",
              r.status_code == 200
              and r.headers.get("Content-Type", "").startswith(
                  "application/zip")
              and ".zip" in (r.headers.get("Content-Disposition") or ""),
              (r.headers.get("Content-Type"),
               r.headers.get("Content-Disposition")))
        check("unknown batch page/zip -> 404",
              client.get("/batch/batch_does_not_exist").status_code == 404
              and client.get(
                  "/batch/batch_does_not_exist.zip").status_code == 404)

        r = client.post("/api/build_batch", data={
            "fasta_upload": (io.BytesIO(b">solo\n" + b"ACGT" * 20 + b"\n"),
                             "solo.fna"),
            "organism": "Solo virus",
        }, content_type="multipart/form-data")
        sj = r.get_json() or {}
        check("batch without metadata falls back to one organism group",
              r.status_code == 200
              and len(sj.get("packages") or []) == 1
              and (sj.get("packages") or [{}])[0].get("group_key")
              == "Solo virus",
              (r.status_code, sj.get("error"), sj.get("packages")))

        section("30. partial CDS: edge-truncated ORF auto-annotation")
        edge_fasta = read(os.path.join(FIX, "fixture_edge_genomes.fna"))
        edge_genomes = {bs.sanitize_seqid(n): s for n, _d, s
                        in bs.parse_fasta(edge_fasta, "fixture_edge_genomes.fna")}
        edge_header, edge_rows = None, []
        for ln in read(os.path.join(FIX, "fixture_edge_cds.tsv")).splitlines():
            if not ln.strip():
                continue
            cells = ln.split("\t")
            if edge_header is None:
                edge_header = cells
                continue
            row = dict(zip(edge_header, cells))
            row["start"] = int(row["start"])
            row["end"] = int(row["end"])
            row["aa_len"] = int(row["aa_len"])
            edge_rows.append(row)

        def rows_for(seqid):
            return [r for r in edge_rows if r["sequence_name"] == seqid]

        # 30a. 正链 3' 贴边 -> >end；完整 CDS 不误标
        plus_tbl, _w = bs.write_tbl(rows_for("edge_plus"))
        plus_ann, plus_w, plus_rep = bs.annotate_partial_cds(
            plus_tbl, edge_genomes, 11, cds_rows=rows_for("edge_plus"))
        check("edge plus: 3' truncated CDS gets '>' marker",
              "826\t>1200\tCDS" in plus_ann, plus_ann)
        check("edge plus: complete CDS is not marked partial",
              "1\t300\tCDS" in plus_ann and ">300" not in plus_ann,
              plus_ann)
        check("edge plus: automatic partial warning names coordinates",
              any("CDS edge_plus:826..1200 无终止密码子（contig 末端截断），"
                  "已按 NCBI partial CDS 标注" in w for w in plus_w), plus_w)
        check("edge plus: aa_len*3 == span auxiliary evidence",
              bool(plus_rep["partial"])
              and plus_rep["partial"][0].get("aa_len_geometry") is True
              and plus_rep["partial"][0].get("aa_len") == 125,
              plus_rep["partial"])

        # 30b. 负链低坐标（3'）贴边 -> 高\t>低
        minus_tbl, _w = bs.write_tbl(rows_for("edge_minus"))
        minus_ann, minus_w, minus_rep = bs.annotate_partial_cds(
            minus_tbl, edge_genomes, 11, cds_rows=rows_for("edge_minus"))
        check("edge minus: 3' truncated CDS -> high\t>low",
              "375\t>1\tCDS" in minus_ann, minus_ann)
        check("edge minus: complete minus CDS untouched",
              "900\t601\tCDS" in minus_ann, minus_ann)
        check("edge minus: detected as 3' partial on minus strand",
              bool(minus_rep["partial"])
              and minus_rep["partial"][0]["strand"] == "-"
              and minus_rep["partial"][0]["start"] == 1
              and minus_rep["partial"][0]["end"] == 375,
              minus_rep["partial"])

        # 30c. 两端都贴边 -> <lo\t>hi
        both_tbl, _w = bs.write_tbl(rows_for("edge_both"))
        both_ann, _w, both_rep = bs.annotate_partial_cds(
            both_tbl, edge_genomes, 11, cds_rows=rows_for("edge_both"))
        check("edge both ends -> <1\t>1200\tCDS",
              "<1\t>1200\tCDS" in both_ann, both_ann)
        check("edge both ends: partial5 and partial3 both recorded",
              bool(both_rep["partial"])
              and both_rep["partial"][0]["partial5"] is True
              and both_rep["partial"][0]["partial3"] is True,
              both_rep["partial"])

        # 30d. 内部无 stop -> 不标 partial，进 internal 清单
        int_tbl, _w = bs.write_tbl(rows_for("edge_internal"))
        int_ann, int_w, int_rep = bs.annotate_partial_cds(
            int_tbl, edge_genomes, 11, cds_rows=rows_for("edge_internal"))
        check("internal no-stop: no partial marker added",
              "301\t675\tCDS" in int_ann and ">675" not in int_ann,
              int_ann)
        check("internal no-stop: reported as internal (not auto-fixable)",
              bool(int_rep["internal"])
              and int_rep["internal"][0]["start"] == 301
              and int_rep["internal"][0]["end"] == 675
              and not int_rep["partial"],
              int_rep)
        check("internal no-stop: warning asks for manual review",
              any("不贴 contig 边界" in w and "人工核查" in w
                  for w in int_w), int_w)

        # 30e. 完整 ORF 不误标
        complete_tbl, _w = bs.write_tbl(rows_for("edge_plus")[:1])
        complete_ann, complete_w, complete_rep = bs.annotate_partial_cds(
            complete_tbl, edge_genomes, 11)
        complete_coords = [ln for ln in complete_ann.splitlines()
                           if ln and not ln.startswith("\t")
                           and not ln.startswith(">")]
        check("complete ORF: no '<'/'>' and no partial event",
              all("<" not in ln and ">" not in ln
                  for ln in complete_coords)
              and not complete_rep["partial"]
              and not complete_rep["internal"], (complete_ann, complete_w))

        # 30f. job 模式现成 tbl_text 同样走检测
        job_tbl = (">Feature edge_plus\n826\t1200\tCDS\n"
                   "\t\t\tproduct\tpartial coat protein\n"
                   "\t\t\tprotein_id\tPJOB_0001\n"
                   "\t\t\ttransl_table\t11\n")
        job_ann, _w, job_rep = bs.annotate_partial_cds(
            job_tbl, edge_genomes, 11)
        check("job-mode tbl_text path also gets partial marker",
              "826\t>1200\tCDS" in job_ann
              and job_rep["applied"] == 1, job_ann)

        # 30g. 真实 table2asn：0 ERROR + .gbf 显示 partial location
        t2a = t2a_path()
        if not t2a:
            print("[SKIP] 未找到 table2asn；partial CDS 真实验证跳过"
                  "（设置 TABLE2ASN_BIN 后重跑）")
        else:
            partial_root = os.path.join(tmp, "partial_packages")
            partial_inputs = {
                "genomes": {k: edge_genomes[k]
                            for k in ("edge_plus", "edge_minus", "edge_both")},
                "meta_rows": [
                    {"sequence_name": "edge_plus",
                     "organism": "Edge plus test virus"},
                    {"sequence_name": "edge_minus",
                     "organism": "Edge minus test virus"},
                    {"sequence_name": "edge_both",
                     "organism": "Edge both test virus"},
                ],
                "cds_rows": [r for r in edge_rows
                             if r["sequence_name"] in
                             ("edge_plus", "edge_minus", "edge_both")],
                "genome_type": "RNA",
                "project_name": "Partial CDS fixture",
                "submitter_name": "Doe, Jane",
                "submitter_email": "jane.doe@example.org",
                "affiliation": "Example Institute",
                "authors": ["Doe, Jane"],
                "out_root": partial_root,
                "package_id": "partial_edge_pkg",
                "t2a_bin": t2a,
            }
            partial_pkg = bs.build_package(partial_inputs)
            pdir = partial_pkg["package_dir"]
            ptbl = read(os.path.join(pdir, "featuretable.tbl"))
            check("real table2asn: build val 0 ERROR with partial CDS",
                  not partial_pkg["val"]["errors"],
                  partial_pkg["val"]["errors"])
            check("real table2asn: package tbl carries all partial forms",
                  "826\t>1200\tCDS" in ptbl
                  and "375\t>1\tCDS" in ptbl
                  and "<1\t>1200\tCDS" in ptbl, ptbl)
            check("manifest records partial_cds events",
                  partial_pkg["partial_cds"]["applied"] >= 3
                  and len(partial_pkg["partial_cds"]["partial"]) >= 3,
                  partial_pkg["partial_cds"])

            probe_base = os.path.join(pdir, "partial_probe")
            subprocess.run(
                [t2a, "-t", os.path.join(pdir, "template.sbt"),
                 "-i", os.path.join(pdir, "sequences.fsa"),
                 "-f", os.path.join(pdir, "featuretable.tbl"),
                 "-o", probe_base + ".sqn", "-V", "vb", "-a", "s"],
                cwd=os.path.dirname(os.path.abspath(t2a)),
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=600)
            # table2asn 的 .val 按“输出目录 basename”命名，不跟 -o 前缀；
            # 这里读回包目录自己的 .val（probe 会覆盖成同一次校验结果）。
            probe_val = bs.parse_val(
                os.path.join(pdir, os.path.basename(pdir) + ".val"))
            probe_gbf = read(probe_base + ".gbf") if os.path.isfile(
                probe_base + ".gbf") else ""
            check("real table2asn: -V vb 0 ERROR with partial CDS",
                  not probe_val["errors"], probe_val["errors"])
            check("real table2asn: .gbf renders plus 3' partial 826..>1200",
                  "826..>1200" in probe_gbf, probe_gbf[:400])
            check("real table2asn: .gbf renders minus 3' partial "
                  "complement(<1..375)",
                  "complement(<1..375)" in probe_gbf, probe_gbf[:400])
            check("real table2asn: .gbf renders both-ends partial <1..>1200",
                  "<1..>1200" in probe_gbf, probe_gbf[:400])

            # 30h. rebuild（apply_edits）不改 tbl，partial 保持
            old_t2a = os.environ.get("TABLE2ASN_BIN")
            os.environ["TABLE2ASN_BIN"] = t2a
            try:
                rebuild_rows = bs.rows_from_package(pdir)
                rebuild = bs.apply_edits(
                    pdir, rebuild_rows,
                    file_level={"project_name": "Partial CDS fixture v2"},
                    mode="csv")
            finally:
                if old_t2a is None:
                    os.environ.pop("TABLE2ASN_BIN", None)
                else:
                    os.environ["TABLE2ASN_BIN"] = old_t2a
            rebuilt_tbl = read(os.path.join(pdir, "featuretable.tbl"))
            check("rebuild keeps featuretable.tbl partial markers",
                  "826\t>1200\tCDS" in rebuilt_tbl
                  and "375\t>1\tCDS" in rebuilt_tbl, rebuilt_tbl)
            check("rebuild re-runs table2asn with 0 ERROR",
                  rebuild.get("grade") == "ok"
                  and not (rebuild.get("val") or {}).get("errors"),
                  rebuild.get("val"))

        # 30i. checklist: 内部无 stop -> fail；完整/可标 -> ok/warn
        int_inputs = {
            "genomes": {"edge_internal": edge_genomes["edge_internal"]},
            "meta_rows": [{"sequence_name": "edge_internal",
                           "organism": "Edge internal test virus"}],
            "cds_rows": rows_for("edge_internal"),
            "genome_type": "RNA",
            "project_name": "Internal no-stop fixture",
            "submitter_name": "Doe, Jane",
            "submitter_email": "jane.doe@example.org",
            "affiliation": "Example Institute",
            "authors": ["Doe, Jane"],
            "out_root": os.path.join(tmp, "partial_packages"),
            "package_id": "internal_nostop_pkg",
            "t2a_bin": None,
        }
        int_pkg = bs.build_package(int_inputs)
        int_items = {it["key"]: it for it in
                     bs.pre_submit_checklist(int_pkg["package_dir"])}
        check("checklist no_stop fails for internal no-stop CDS",
              int_items.get("no_stop", {}).get("status") == "fail"
              and "301..675" in int_items["no_stop"]["detail"],
              int_items.get("no_stop"))

        complete_inputs = dict(int_inputs)
        complete_inputs["package_id"] = "complete_only_pkg"
        complete_inputs["cds_rows"] = rows_for("edge_internal")[:1]
        complete_pkg = bs.build_package(complete_inputs)
        complete_items = {it["key"]: it for it in
                          bs.pre_submit_checklist(
                              complete_pkg["package_dir"])}
        check("checklist no_stop ok when every CDS has a stop",
              complete_items.get("no_stop", {}).get("status") == "ok",
              complete_items.get("no_stop"))

        if t2a:
            partial_items = {it["key"]: it for it in
                             bs.pre_submit_checklist(pdir)}
            check("checklist no_stop warns for auto-marked edge CDS",
                  partial_items.get("no_stop", {}).get("status") == "warn"
                  and "已按 NCBI partial CDS 标注"
                  in partial_items["no_stop"]["detail"],
                  partial_items.get("no_stop"))

        # ========== 31. orfann stop merge：坐标不含 stop 的并入与延伸 ==========
        # 产线实证（potexvirus- 7313bp，双链验证）：orfann ORF 坐标不含终止
        # 密码子，stop 紧跟在 span 之后；NCBI 要求 CDS 坐标含 stop。
        section("31. orfann stop merge: coords exclude stop codon")

        stops31 = {"TAA", "TAG", "TGA"}
        _pool31 = [a + b + c for a in "ACGT" for b in "ACGT" for c in "ACGT"]
        _nonstop31 = [c for c in _pool31 if c not in stops31]

        _st31 = [311]

        def _rnd31():
            _st31[0] = (_st31[0] * 1103515245 + 12345) % 2147483647
            return _st31[0]

        def _orf31(n_codons, first="ATG", last="GAG"):
            return "".join(
                [first]
                + [_nonstop31[_rnd31() % len(_nonstop31)]
                   for _ in range(n_codons - 2)]
                + [last])

        def _splice31(seq, start, frag):
            return seq[:start - 1] + frag + seq[start - 1 + len(frag):]

        genome31 = "ACGT" * 375                       # 噪声底（无任何 stop 3-mer）
        genome31 = _splice31(genome31, 101, _orf31(100))   # A plus 101..400
        genome31 = _splice31(genome31, 401, "TAA")         # A 的 stop 紧随其后
        mrna_c31 = _orf31(100)                             # C minus 600..899
        genome31 = _splice31(genome31, 600,
                             bs._revcomp(mrna_c31))
        genome31 = _splice31(genome31, 597, "TCA")         # rc 后 = TGA
        genome31 = _splice31(genome31, 1101, _orf31(133))  # B plus edge 1101..1499

        # 31a. 单元：三种事件（merge ×2 / partial 延伸 ×1）
        merge_tbl31 = (
            ">Feature merge_virus\n"
            "101\t400\tCDS\n"
            "\t\t\tproduct\tcoat protein\n"
            "\t\t\tprotein_id\tMV_0001\n"
            "\t\t\ttransl_table\t11\n"
            "899\t600\tCDS\n"
            "\t\t\tproduct\tpolymerase\n"
            "\t\t\tprotein_id\tMV_0003\n"
            "\t\t\ttransl_table\t11\n"
            "1101\t1499\tCDS\n"
            "\t\t\tproduct\tedge protein\n"
            "\t\t\tprotein_id\tMV_0002\n"
            "\t\t\ttransl_table\t11\n")
        m_ann31, m_warn31, m_rep31 = bs.annotate_partial_cds(
            merge_tbl31, {"merge_virus": genome31}, 11)
        check("merge plus: span 后 TAA 并入 -> 101\t403\tCDS",
              "101\t403\tCDS" in m_ann31 and "101\t400\tCDS" not in m_ann31,
              m_ann31)
        check("merge minus: 前方 TGA 并入 -> 899\t597\tCDS",
              "899\t597\tCDS" in m_ann31, m_ann31)
        check("edge partial: 3' 延伸到 contig 末端 -> 1101\t>1500\tCDS",
              "1101\t>1500\tCDS" in m_ann31, m_ann31)
        check("merge report: merged=2 partial=1 applied=3",
              len(m_rep31["merged"]) == 2 and len(m_rep31["partial"]) == 1
              and m_rep31["applied"] == 3, m_rep31)
        check("merge warning 提及并入 stop",
              any("并入其后紧邻的 stop" in w for w in m_warn31), m_warn31)
        check("旧误报文本绝迹（无终止密码子且不贴 contig 边界）",
              not any("不贴 contig 边界" in w for w in m_warn31), m_warn31)

        # 31b. 真实 table2asn 全链：merge + edge 同包 0 ERROR
        t2a31 = t2a_path()
        if not t2a31:
            print("[SKIP] 未找到 table2asn；section 31 真实验证跳过")
        else:
            _h31, rows31 = bs.parse_tsv_text(
                "sequence_name\tstart\tend\tstrand\taa_len\tproduct\tprotein_id\n"
                "merge_virus\t101\t400\t+\t100\tcoat protein\tMV_0001\n"
                "merge_virus\t1101\t1499\t+\t133\tedge protein\tMV_0002\n"
                "merge_virus\t600\t899\t-\t100\tpolymerase\tMV_0003\n",
                "merge orfs")
            m_cds31, _ow31 = bs.orfs_to_cds_rows(rows31)
            m_root31 = os.path.join(tmp, "merge_packages")
            m_inputs31 = {
                "genomes": {"merge_virus": genome31},
                "meta_rows": [{"sequence_name": "merge_virus",
                               "organism": "Merge semantics test virus"}],
                "cds_rows": m_cds31,
                "genome_type": "RNA",
                "project_name": "Merge fixture",
                "submitter_name": "Doe, Jane",
                "submitter_email": "jane.doe@example.org",
                "affiliation": "Example Institute",
                "authors": ["Doe, Jane"],
                "out_root": m_root31,
                "package_id": "merge_semantics_pkg",
                "t2a_bin": t2a31,
            }
            m_pkg31 = bs.build_package(m_inputs31)
            mdir31 = m_pkg31["package_dir"]
            mtbl31 = read(os.path.join(mdir31, "featuretable.tbl"))
            check("real table2asn: merge build val 0 ERROR",
                  not m_pkg31["val"]["errors"], m_pkg31["val"]["errors"])
            check("real table2asn: tbl 合并/延伸坐标齐备",
                  "101\t403\tCDS" in mtbl31
                  and "899\t597\tCDS" in mtbl31
                  and "1101\t>1500\tCDS" in mtbl31, mtbl31)
            check("manifest merged 事件入档",
                  len(m_pkg31["partial_cds"].get("merged") or []) == 2,
                  m_pkg31["partial_cds"])

            probe31 = os.path.join(mdir31, "merge_probe")
            subprocess.run(
                [t2a31, "-t", os.path.join(mdir31, "template.sbt"),
                 "-i", os.path.join(mdir31, "sequences.fsa"),
                 "-f", os.path.join(mdir31, "featuretable.tbl"),
                 "-o", probe31 + ".sqn", "-V", "vb", "-a", "s"],
                cwd=os.path.dirname(os.path.abspath(t2a31)),
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=600)
            probe31_val = bs.parse_val(
                os.path.join(mdir31,
                             os.path.basename(mdir31) + ".val"))
            check("real table2asn: -V vb 0 ERROR（merge 场景）",
                  not probe31_val["errors"], probe31_val["errors"])
            check("无 PartialProblemNotSpliceConsensus3Prime 警告",
                  not any("NotSpliceConsensus" in w
                          for w in probe31_val["warnings"]),
                  probe31_val["warnings"])
            gbf31 = read(probe31 + ".gbf") if os.path.isfile(
                probe31 + ".gbf") else ""
            check("gbf: 101..403 渲染",
                  "101..403" in gbf31, gbf31[:300])
            check("gbf: complement(597..899) 渲染",
                  "complement(597..899)" in gbf31, gbf31[:300])
            check("gbf: 1101..>1500 渲染",
                  "1101..>1500" in gbf31, gbf31[:300])

            # 31c. checklist：仅 merge 场景 -> ok + detail 提及 orfann 口径
            om31 = dict(m_inputs31)
            om31["package_id"] = "merge_only_pkg"
            om31["cds_rows"] = [r for r in m_cds31
                                if r.get("protein_id") != "MV_0002"]
            om31["t2a_bin"] = None
            om_pkg31 = bs.build_package(om31)
            om_items31 = {it["key"]: it for it in
                          bs.pre_submit_checklist(om_pkg31["package_dir"])}
            check("checklist no_stop: 合并场景 ok 且 detail 提及 orfann 口径",
                  om_items31.get("no_stop", {}).get("status") == "ok"
                  and "orfann 坐标口径" in om_items31["no_stop"]["detail"],
                  om_items31.get("no_stop"))

        section("32. non-ASCII (Chinese) path build regression")
        t2a32 = t2a_path()
        if not t2a32:
            print("[SKIP] 未找到 table2asn；中文路径构建回归跳过")
        else:
            cn_root = os.path.join(tmp, "中文目录", "提交包")
            check("Chinese root path is non-ASCII", not cn_root.isascii(),
                  cn_root)

            # 32a. direct table2asn path (isolate default)
            cn_inputs = dict(base_inputs)
            cn_inputs.update({
                "out_root": cn_root,
                "package_id": "cn_path_pkg",
                "t2a_bin": t2a32,
            })
            cn_pkg = bs.build_package(cn_inputs)
            cn_dir = cn_pkg["package_dir"]
            check("Chinese path: package dir created under 中文 root",
                  os.path.isdir(cn_dir) and cn_dir.startswith(cn_root)
                  and not cn_dir.isascii(), cn_dir)
            check("Chinese path: direct table2asn status = ok",
                  cn_pkg.get("table2asn") == "ok"
                  and not (cn_pkg.get("val") or {}).get("errors"),
                  (cn_pkg.get("table2asn"), cn_pkg.get("val"),
                   (cn_pkg.get("table2asn_output_tail") or "")[-400:]))
            for ext in (".sqn", ".val", ".stats"):
                p = os.path.join(cn_dir, "cn_path_pkg" + ext)
                check("Chinese path: %s generated non-empty" % ext,
                      os.path.isfile(p) and os.path.getsize(p) > 0,
                      (p, os.path.getsize(p) if os.path.isfile(p) else None))
            cn_val = val_text(cn_dir, "cn_path_pkg")
            check("Chinese path: .val 0 ERROR",
                  bool(cn_val.strip()) and "Error:" not in cn_val
                  and "Critical:" not in cn_val, cn_val[:300])
            cn_names = {f["name"] for f in cn_pkg.get("files") or []}
            check("Chinese path: manifest lists sqn/val/stats + base files",
                  {"cn_path_pkg.sqn", "cn_path_pkg.val", "cn_path_pkg.stats",
                   "sequences.fsa", "featuretable.tbl", "template.sbt",
                   "comments.cmt", "source.src", "bankit_metadata.tsv",
                   "README.txt"}.issubset(cn_names), sorted(cn_names))
            cn_rows = bs.rows_from_package(cn_dir)
            check("Chinese path: package metadata/content round-trips",
                  len(cn_rows) == 2
                  and {r["organism"] for r in cn_rows} == {
                      "Tomato spotted wilt virus", "Cucumber mosaic virus"},
                  cn_rows[:1])

            # 32b. rebuild in place under Chinese directory
            old_t2a32 = os.environ.get("TABLE2ASN_BIN")
            os.environ["TABLE2ASN_BIN"] = t2a32
            try:
                cn_rebuilt = bs.apply_edits(
                    cn_dir, cn_rows,
                    {"project_name": "Chinese path rebuild"})
            finally:
                if old_t2a32 is None:
                    os.environ.pop("TABLE2ASN_BIN", None)
                else:
                    os.environ["TABLE2ASN_BIN"] = old_t2a32
            check("Chinese path: rebuild table2asn ok 0 ERROR",
                  cn_rebuilt.get("table2asn") == "ok"
                  and not (cn_rebuilt.get("val") or {}).get("errors"),
                  (cn_rebuilt.get("table2asn"), cn_rebuilt.get("val")))

            # 32c. vendor_suvtk path (metagenome) under Chinese directory
            cn_meta32 = [dict(r) for r in meta_rows]
            for row in cn_meta32:
                row["bio_project"] = "PRJNA123456"
                row["bio_sample"] = "SAMN123456"
                row["sra"] = "SRR1234567"
            cn_vendor_inputs = {
                "genomes": genomes, "meta_rows": cn_meta32,
                "cds_rows": cds_rows, "genome_type": "RNA",
                "project_name": "Chinese vendor fixture",
                "submitter_name": "Doe, Jane",
                "submitter_email": "jane.doe@example.org",
                "affiliation": "Example Institute",
                "authors": ["Doe, Jane"],
                "file_level": {
                    "source_kind": "metagenome",
                    "sequencing_technology": "Illumina NovaSeq 6000",
                    "assembly_method": "MEGADETH",
                    "assembly_version": "1.2.9",
                    "vir_ident_software": "Genomad;1.7.0;default parameters",
                },
                "out_root": cn_root,
                "package_id": "cn_vendor_pkg",
                "t2a_bin": t2a32,
            }
            cn_vpkg = bs.build_package(cn_vendor_inputs)
            cn_vdir = cn_vpkg["package_dir"]
            check("Chinese path vendor: engine=suvtk-vendor ok",
                  cn_vpkg.get("engine") == "suvtk-vendor"
                  and cn_vpkg.get("suvtk_status") == "ok",
                  (cn_vpkg.get("engine"), cn_vpkg.get("suvtk_status"),
                   cn_vpkg.get("warnings")))
            check("Chinese path vendor: table2asn ok 0 ERROR",
                  cn_vpkg.get("table2asn") == "ok"
                  and not (cn_vpkg.get("val") or {}).get("errors"),
                  (cn_vpkg.get("table2asn"), cn_vpkg.get("val"),
                   (cn_vpkg.get("table2asn_output_tail") or "")[-400:]))
            cn_vsqn = os.path.join(cn_vdir, "cn_vendor_pkg.sqn")
            # vendor 路径 -V vb 在 0 消息时只产出 .sqn/.gbf（无 .val/.stats）
            for ext in (".sqn", ".gbf"):
                p = os.path.join(cn_vdir, "cn_vendor_pkg" + ext)
                check("Chinese path vendor: %s generated" % ext,
                      os.path.isfile(p) and os.path.getsize(p) > 0, p)
            check("Chinese path vendor: staging inputs kept",
                  all(os.path.isfile(os.path.join(cn_vdir, "suvtk_input", n))
                      for n in ("source.src", "miuvig.tsv", "assembly.tsv",
                                "miuvig_features.tsv", "taxonomy.tsv")),
                  sorted(os.listdir(os.path.join(cn_vdir, "suvtk_input"))))
            check("Chinese path vendor: sqn non-empty",
                  os.path.isfile(cn_vsqn)
                  and os.path.getsize(cn_vsqn) > 0, cn_vsqn)

            # 32d. CLI build_submission.py into Chinese directory
            cli_root = os.path.join(tmp, "中文命令行输出")
            cli_env = dict(os.environ)
            cli_env["PYTHONIOENCODING"] = "utf-8"
            cli_proc = subprocess.run(
                [sys.executable, os.path.join(HERE, "build_submission.py"),
                 "--fasta", os.path.join(FIX, "fixture_genomes.fna"),
                 "--orfs", os.path.join(FIX, "fixture_orfs.tsv"),
                 "--metadata", os.path.join(FIX, "fixture_metadata.tsv"),
                 "--project-name", "中文路径 CLI 构建",
                 "--submitter-name", "Doe, Jane",
                 "--submitter-email", "jane.doe@example.org",
                 "--affiliation", "Example Institute",
                 "--authors", "Doe, Jane",
                 "--genome-type", "RNA",
                 "--out-root", cli_root,
                 "--table2asn", t2a32],
                cwd=REPO_ROOT, env=cli_env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=600)
            cli_j = {}
            try:
                cli_j = json.loads(cli_proc.stdout or "{}")
            except ValueError:
                cli_j = {}
            cli_dir = cli_j.get("package_dir") or ""
            cli_id = cli_j.get("package_id") or ""
            check("Chinese path CLI: rc=0 + JSON package_dir",
                  cli_proc.returncode == 0 and bool(cli_dir)
                  and os.path.isdir(cli_dir) and not cli_dir.isascii()
                  and cli_dir.startswith(cli_root),
                  (cli_proc.returncode, cli_proc.stderr[-300:], cli_j))
            check("Chinese path CLI: table2asn=ok val 0 ERROR",
                  cli_j.get("table2asn") == "ok"
                  and not (cli_j.get("val") or {}).get("errors"),
                  (cli_j.get("table2asn"), cli_j.get("val")))
            if cli_dir and cli_id:
                check("Chinese path CLI: sqn/val/stats files generated",
                      all(os.path.isfile(os.path.join(cli_dir, cli_id + ext))
                          and os.path.getsize(
                              os.path.join(cli_dir, cli_id + ext)) > 0
                          for ext in (".sqn", ".val", ".stats")),
                      sorted(os.listdir(cli_dir)))
                cli_val = val_text(cli_dir, cli_id)
                check("Chinese path CLI: .val has 0 ERROR",
                      bool(cli_val.strip()) and "Error:" not in cli_val,
                      cli_val[:300])

        os.environ["NCBISUB_LEDGER_DIR"] = os.path.join(tmp, "ledger")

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


def _wait_pipeline(client, pl_id, timeout=45.0, interval=0.1):
    """轮询 /api/pipeline/<id> 直到 done/failed（返回最后一次状态）。"""
    deadline = time.time() + timeout
    state = {}
    while time.time() < deadline:
        try:
            state = client.get("/api/pipeline/%s" % pl_id).get_json() or {}
        except Exception:  # pragma: no cover - 防御
            state = {}
        if state.get("status") in ("done", "failed"):
            return state
        time.sleep(interval)
    return state


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_submission.py -- NCBI GenBank submission package generator.

纯标准库（不依赖 Flask）。所有写出函数都是纯函数：输入数据结构，返回文本
（以及一组 warning 字符串），由 :func:`build_package` 负责落盘。

包内产物（packages/<pkg_id>/）::

    sequences.fsa         FASTA + defline source qualifiers（organism/gcode/mol_type/...）
    featuretable.tbl      5 列表格（>Feature seqid；负链 start>end）
    template.sbt          ASN.1 Submit-block 模板
    source.src            序列清单 + organism 摘要（给人看）
    comments.cmt          结构化注释：
                          * source_kind=isolate（默认）→ ##Genome-Assembly-Data##
                            + ##Genome-Annotation-Data##（两段 key/value）
                          * source_kind=metagenome → MIUVIG:5.0-Data（表格）
    bankit_metadata.tsv   BankIt 网页表单可粘贴的元数据表
    <prefix>.sqn          可选：table2asn 产出的 ASN.1
    <prefix>.val          可选：table2asn 校验输出
    package.json          清单（文件、val、warnings、状态）
    README.txt            提交指引

契约说明
--------
* 5 列 .tbl 规则与 ``src/db_builder/orf_annotation/cds_to_tbl.py`` 顶部 docstring 一致：
  负链用 ``start > end``（不是 ``complement(...)``）；multi-span 在 v1 里按
  单 span 写并记 warning（5 列 join 在 table2asn 的 5 列读取器里不可靠）。
* ``comments.cmt`` 的 StructuredCommentPrefix 使用 NCBI 实际注册的
  ``MIUVIG:5.0-Data``（真实 GenBank 记录 OP880254 与本地 table2asn 实测均
  接受；契约里写的 "##MIUVIG-1.0" 指同一个结构化注释块，但 1.0 不是 NCBI
  当前注册名，写成 5.0 才能被 GenBank 正常处理）。该格式只用于
  ``source_kind=metagenome``。
* ``source_kind=isolate``（默认）写 ``##Genome-Assembly-Data##`` 和
  ``##Genome-Annotation-Data##`` 两段 key/value 结构化注释（参考
  Cenote-Taker3 ``make_sequin_cmts.py`` 口径）。本机 table2asn 实测：
  ``Annotation Software`` 不是 Genome-Assembly-Data 的合法字段名（会报
  ``BadStrucCommInvalidFieldName`` ERROR），所以注释软件写进 NCBI 的
  ``Genome-Annotation-Data`` 块（该块必须带 ``Annotation Provider``）；
  ``Genome Coverage`` 必须排在 ``Sequencing Technology`` 之前，否则报
  ``BadStrucCommFieldOutOfOrder``；``Assembly Method`` 的合法格式是
  ``<name> v. <version>``。
* FASTA defline 追加 ``[gcode=<transl_table>]``（与 .tbl 的 transl_table
  同源，默认 11），消除 table2asn 的 ``SEQ_FEAT.GenCodeMismatch`` warning
  （CDS code 11 与 BioSource code 0 冲突）。
* table2asn 的 ``-l`` 在参考 Windows 构建里是 "linkage evidence"，不是日期。
  本模块**不再传 ``-l``**，也不做自动重试。
* 引擎默认进程内调用仓库内 ``vendor_suvtk``（comments → table2asn）；vendor
  导入失败或执行失败时回落直连 table2asn。实际使用的引擎记录在
  ``package.json`` 的 ``engine`` 字段（``suvtk-vendor`` / ``table2asn``）。
* ``SUVTK_BIN`` 已弃用（旧 suvtk CLI 子进程路径删除）；保留参数仅为兼容旧
  调用方，设置后会被忽略并记 warning。

用法（库）::

    import build_submission as bs
    result = bs.build_package({
        "genomes": {"contig1": "ACGT..."},
        "meta_rows": [{"sequence_name": "contig1", "organism": "Tomato ..."}],
        "cds_rows": [{"genome": "contig1", "start": 1, "end": 300,
                       "strand": "+", "product": "coat protein"}],
        "genome_type": "RNA",
        "project_name": "My virome",
        "t2a_bin": "D:/.../table2asn.exe",
    })
"""

from __future__ import annotations

import csv
import datetime
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import unicodedata

__all__ = [
    "BuildError",
    "sanitize_seqid",
    "parse_fasta",
    "parse_tsv_text",
    "load_metadata_tsv",
    "parse_metadata_text",
    "orfs_to_cds_rows",
    "tbl_stats",
    "tbl_transl_table",
    "normalise_source_kind",
    "is_placeholder_organism",
    "placeholder_organism_name",
    "author_is_placeholder",
    "write_fsa",
    "write_tbl",
    "inspect_cds_stops",
    "annotate_partial_cds",
    "write_sbt",
    "write_cmt",
    "make_bankit_table",
    "write_source_src",
    "run_table2asn",
    "parse_val",
    "build_package",
    "parse_fsa_deflines",
    "parse_source_src",
    "parse_edit_table",
    "rows_from_package",
    "package_file_level",
    "check_edits_completeness",
    "apply_edits",
    "pre_submit_checklist",
    "run_generation_engine",
    "MIUVIG_PACKAGE",
    "GAD_CMT_TYPE",
    "UNCLASSIFIED_ORGANISM",
]

#: NCBI 当前注册的 MIUVIG 结构化注释包名（真实记录 OP880254 实测）。
MIUVIG_PACKAGE = "MIUVIG:5.0-Data"

#: isolate（默认）包 comments.cmt 的结构化注释类型
GAD_CMT_TYPE = "Genome-Assembly-Data"

#: 结构化注释块的 START/END 标记（table2asn 展开后写入 GenBank COMMENT）
GAD_PREFIX = "##Genome-Assembly-Data-START##"
GAD_SUFFIX = "##Genome-Assembly-Data-END##"
GAD_ANNOTATION_PREFIX = "##Genome-Annotation-Data-START##"
GAD_ANNOTATION_SUFFIX = "##Genome-Annotation-Data-END##"

#: Genome-Assembly-Data 必填字段缺省值（table2asn 校验要求 " v. " 格式）
GAD_ASSEMBLY_PLACEHOLDER = "unknown v. unknown"
GAD_SEQ_TECH_PLACEHOLDER = "not_provided"
GAD_ANNOTATION_PROVIDER_DEFAULT = "plant_virus_db_pipeline"

#: 未分类序列的占位 organism
UNCLASSIFIED_ORGANISM = "unclassified virus"

#: source_kind 允许值；isolate 是新默认（Genome-Assembly-Data）
SOURCE_KINDS = ("isolate", "metagenome")
DEFAULT_SOURCE_KIND = "isolate"

#: 发表状态（BankIt Reference 页的三种口径）
PUB_STATUSES = ("unpublished", "in_press", "published")
DEFAULT_PUB_STATUS = "unpublished"
PUB_STATUS_LABELS = {
    "unpublished": "Unpublished",
    "in_press": "In press",
    "published": "Published",
}

#: 发表/引用相关 file-level 字段（写 template.sbt 的 pub 块）
CITATION_FILE_KEYS = (
    "pub_status", "ref_title", "ref_journal", "ref_year", "doi",
)

#: 其他 submission 级 file-level 字段（不进 comments.cmt）
SUBMISSION_EXTRA_KEYS = ("submitter_phone", "hold_until")

#: NCBI 延迟公开（hold until）上限：提交日起 4 年
HOLD_UNTIL_MAX_YEARS = 4

DEFAULT_TRANSL_TABLE = 11
DEFAULT_GENOME_TYPE = "RNA"

#: genome_type -> GenBank mol_type
MOL_TYPE = {"RNA": "genomic RNA", "DNA": "genomic DNA"}

REQUIRED_META_COLS = ("sequence_name", "organism")
OPTIONAL_META_COLS = (
    "isolate", "strain", "mol_type", "host", "collection_date", "country",
    "geo_loc_name", "lat_lon", "note",
    # 提交加分项 / suvtk source.src 需要的列（缺省为空）
    "bio_project", "bio_sample", "sra", "isolation_source", "topology",
    "segment", "metagenomic", "metagenome_source",
)

#: 编辑/回读时保留的逐序列字段（顺序即编辑页列顺序）
SEQUENCE_FIELDS = (
    "sequence_name", "organism", "isolate", "strain", "mol_type", "host",
    "collection_date", "country", "geo_loc_name", "lat_lon", "note",
    "bio_project", "bio_sample", "sra", "isolation_source", "topology",
    "segment", "metagenomic", "metagenome_source",
)

#: suvtk table2asn 需要的 source.src 列（与 MMPV-RNA 模板一致）
SUVTK_SRC_COLUMNS = (
    "Sequence_ID", "Organism", "Isolate", "Collection_date", "geo_loc_name",
    "Lat_Lon", "Bioproject", "Biosample", "SRA", "Segment", "Metagenomic",
    "Metagenome_source", "Host",
)

#: 提交前核对：明确的占位符（大小写不敏感）
PLACEHOLDER_RE = re.compile(
    r"(?i)(?:\bplaceholder\b|\btodo\b|占位|xxxx|"
    r"submitter\s+name|submitter@example\.org|"
    r"institute\s*/\s*university|plant\s+virus\s+genome\s+submission)")

#: MIUVIG 文件级字段（顺序即 comments.cmt 列顺序；StructuredCommentPrefix 除外）
CMT_FILE_FIELDS = (
    "source_uvig", "assembly_software", "vir_ident_software",
    "pred_genome_type", "pred_genome_struc", "detec_type", "assembly_qual",
    "number_contig", "compl_score", "compl_software", "feat_pred", "ref_db",
    "sim_search_meth", "size_frac", "virus_enrich_appr", "nucl_acid_ext",
    "wga_amp_appr", "env_broad_scale", "env_local_scale", "env_medium",
    "investigation_type", "project_name", "seq_meth", "samp_taxon_id",
)
CMT_ROW_FIELDS = ("collection_date", "geo_loc_name", "lat_lon")
#: 需要 `软件;版本;参数` 三段格式的字段
CMT_TRIPLET_FIELDS = (
    "assembly_software", "vir_ident_software", "feat_pred", "sim_search_meth",
)

CMT_DEFAULTS = {
    "source_uvig": "metatranscriptome (not viral targeted)",
    "assembly_software": "not_provided;not_provided;not_provided",
    "vir_ident_software": "not_provided;not_provided;not_provided",
    "pred_genome_struc": "non-segmented",
    "detec_type": "independent sequence (UViG)",
    "assembly_qual": "Genome fragment(s)",
    "number_contig": "1",
    "compl_score": "",
    "compl_software": "",
    "feat_pred": "orf_finder;not_provided;default parameters",
    "ref_db": "RefSeq viral",
    "sim_search_meth": "DIAMOND;not_provided;default parameters",
    "size_frac": "",
    "virus_enrich_appr": "none",
    "nucl_acid_ext": "none",
    "wga_amp_appr": "none",
    "env_broad_scale": "host-associated",
    "env_local_scale": "plant tissue",
    "env_medium": "plant tissue",
    "investigation_type": "miuvig",
    "project_name": "plant virus genome submission",
    "seq_meth": "not_provided",
    "samp_taxon_id": "plant metagenome [NCBITaxon:1297885]",
}


class BuildError(Exception):
    """用户输入/上游接口错误（API 映射为 HTTP 400）。"""


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def sanitize_seqid(name: str) -> str:
    """与 src/db_builder/orf_annotation/cds_to_tbl.py::sanitize() 完全一致。

    ``| / \\`` 与空白 -> ``_``；只保留 ``A-Za-z0-9._-``；连续下划线合并；
    首尾下划线去掉；空名回退 ``genome``。
    """
    s = re.sub(r"[|/\\\s]+", "_", str(name or "").strip().lstrip(">"))
    s = re.sub(r"[^A-Za-z0-9._-]", "_", s)
    return re.sub(r"_+", "_", s).strip("_") or "genome"


def _clean(value) -> str:
    """单行文本：去 tab/换行，压空白，去首尾。"""
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _qual(value) -> str:
    """FASTA defline qualifier 值：不允许 ``]`` / 换行。"""
    return _clean(value).replace("[", "(").replace("]", ")")


def _ascii(value) -> str:
    """ASN.1 / 结构化注释用：去掉非 ASCII（NCBI 解析器会 reject）。

    中文姓名/单位无法可靠转写，调用方应给警告并提示改用拼音/英文。
    """
    s = _clean(value)
    if not s:
        return ""
    out = unicodedata.normalize("NFKD", s).encode("ascii", "ignore")
    return _clean(out.decode("ascii", "ignore"))


def _uniq(items) -> list:
    seen, out = set(), []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _normalise_genome_type(value) -> str:
    v = _clean(value).upper() or DEFAULT_GENOME_TYPE
    if v not in MOL_TYPE:
        raise BuildError("genome_type 必须是 RNA 或 DNA，收到: %r" % value)
    return v


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value if _clean(v)]
    return [_clean(v) for v in re.split(r"[\n;]+", str(value)) if _clean(v)]


def normalise_source_kind(value) -> str:
    """``source_kind`` -> ``isolate`` / ``metagenome``；缺省 isolate。

    非法值抛 :class:`BuildError`（API 映射为 HTTP 400）。
    """
    v = _clean(value).lower() or DEFAULT_SOURCE_KIND
    if v not in SOURCE_KINDS:
        raise BuildError("source_kind 必须是 isolate 或 metagenome，收到: %r"
                         % value)
    return v


def normalise_pub_status(value) -> str:
    """``pub_status`` -> ``unpublished`` / ``in_press`` / ``published``。

    接受 BankIt 表单里的 ``in press`` / ``in-press`` 写法（统一成
    ``in_press``）；缺省 unpublished，非法值抛 :class:`BuildError`。
    """
    v = _clean(value).lower().replace("-", "_").replace(" ", "_")
    aliases = {"inpress": "in_press", "pub": "published", "unpub": "unpublished"}
    v = aliases.get(v, v)
    if not v:
        return DEFAULT_PUB_STATUS
    if v not in PUB_STATUSES:
        raise BuildError("pub_status 必须是 unpublished/in_press/published，"
                         "收到: %r" % value)
    return v


def _four_year_limit(today=None) -> datetime.date:
    """提交日 + 4 年（2 月 29 日回退到 2 月 28 日）。"""
    today = today or datetime.date.today()
    try:
        return today.replace(year=today.year + HOLD_UNTIL_MAX_YEARS)
    except ValueError:  # pragma: no cover - 仅闰日提交会走到
        return today.replace(year=today.year + HOLD_UNTIL_MAX_YEARS, day=28)


def normalise_hold_until(value, today=None) -> str:
    """``hold_until`` -> ``YYYY-MM-DD``；空串保持空。

    非日期格式、超过提交日起 4 年（NCBI 上限）都抛 :class:`BuildError`。
    """
    raw = _clean(value)
    if not raw:
        return ""
    try:
        day = datetime.datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        raise BuildError("hold_until 必须是 YYYY-MM-DD 日期，收到: %r" % value)
    # strptime 会接受 2026-1-1；统一补零，写进 sbt 的格式必须固定。
    day = datetime.date(day.year, day.month, day.day)
    limit = _four_year_limit(today)
    if day > limit:
        raise BuildError(
            "hold_until %s 超过 NCBI 上限（提交日起 %d 年，最晚 %s）"
            % (day.isoformat(), HOLD_UNTIL_MAX_YEARS, limit.isoformat()))
    return day.isoformat()


def citation_line(fields: dict) -> str:
    """发表状态对应的可读引用行（package 页 / README 用）。

    这是给人看的拼接口径，不直接进 ASN.1：本机 table2asn 实测
    ``Cit-gen.cit`` 只接受 ``unpublished`` / ``submitted`` 这类未发表文本，
    写成 ``In press`` / ``published`` 会报 ``GENERIC.MissingPubRequirement``。
    实际 sbt 用 Cit-gen 的结构化字段（journal/date/title）表达。
    """
    fields = dict(fields or {})
    status = normalise_pub_status(fields.get("pub_status"))
    title = _clean(fields.get("ref_title"))
    journal = _clean(fields.get("ref_journal"))
    year = _clean(fields.get("ref_year"))
    doi = _clean(fields.get("doi"))
    if status == "unpublished":
        return "Unpublished"
    bits = []
    if status == "in_press":
        bits.append("In press")
        if title:
            bits.append(title)
        if journal:
            bits.append(journal + (" (%s)" % year if year else ""))
        elif year:
            bits.append("(%s)" % year)
    else:
        authors = _authors_list(fields.get("authors"))
        if not authors:
            authors = [_clean(fields.get("submitter_name")) or "Authors"]
        head = ", ".join(authors)
        bits.append("%s (%s)" % (head, year or "n.d."))
        if title:
            bits.append(title)
        if journal:
            bits.append(journal)
    if doi:
        bits.append("doi:%s" % doi)
    return ". ".join(bit for bit in bits if bit)


def is_placeholder_organism(value) -> bool:
    """organism 是否缺失/占位（空、NA、unclassified virus…）。"""
    org = _clean(value)
    return (not org or org.upper() == "NA"
            or bool(re.match(r"(?i)^unclassified\s+(?:plant\s+)?vir(?:us|uses)",
                             org)))


def placeholder_organism_name(seqid: str, genus=None) -> tuple:
    """未分类 contig 的占位种名 -> ``(organism, warning)``。

    * 有 genus -> ``{genus} sp. ct{md5(seqid) 前 4 位}``（确定性，rebuild
      不变；Cenote-Taker3 ``make_sequin_fsas.py`` 的 ``sp. ct`` 命名口径）
    * 无 genus -> 维持 ``unclassified virus``

    返回的第二项永远是一条 warning（提交前需替换为新种提案名）。
    """
    seqid = _clean(seqid)
    genus = _clean(genus)
    if genus.upper() in ("NA", "N/A", "NONE", "UNKNOWN", "UNCLASSIFIED"):
        genus = ""
    if not genus:
        return UNCLASSIFIED_ORGANISM, (
            "序列 %s 没有 genus，organism 维持占位 %r，提交前必须替换"
            % (seqid, UNCLASSIFIED_ORGANISM))
    digest = hashlib.md5(seqid.encode("utf-8")).hexdigest()[:4]
    name = "%s sp. ct%s" % (genus, digest)
    return name, (
        "序列 %s organism 缺失：占位种名已生成 %r，提交前可替换为新种提案名"
        % (seqid, name))


def tbl_transl_table(tbl_text: str, default: int = DEFAULT_TRANSL_TABLE) -> int:
    """从 5 列 .tbl 里取第一个 ``transl_table``；没有则用默认值。

    defline 的 ``[gcode=N]`` 与 .tbl 的 transl_table 保持同源，避免
    table2asn 的 ``SEQ_FEAT.GenCodeMismatch``。
    """
    m = re.search(r"^\t\t\ttransl_table\t(\d+)\s*$", str(tbl_text or ""),
                  re.MULTILINE)
    if not m:
        return int(default)
    try:
        return int(m.group(1))
    except (TypeError, ValueError):  # pragma: no cover - 正则已限数字
        return int(default)


def parse_fasta(text: str, source: str = "<text>") -> list:
    """FASTA 文本 -> [(name, desc, seq), ...]；name 是首个空白前的 token。

    序列只保留字母并转大写。标题前出现序列、空标题、重复标题都会报
    :class:`BuildError`（带行号）。
    """
    records = []
    name, desc, chunks, header_line = None, "", [], 0
    seen = {}
    for lineno, raw in enumerate(str(text or "").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith(">"):
            if name is not None:
                records.append((name, desc, "".join(chunks)))
            header = line[1:].strip()
            parts = header.split(None, 1)
            name = parts[0] if parts else ""
            desc = parts[1] if len(parts) > 1 else ""
            header_line = lineno
            if not name:
                raise BuildError("%s: FASTA 第 %d 行标题为空" % (source, lineno))
            seen[name] = seen.get(name, 0) + 1
            chunks = []
        else:
            if name is None:
                raise BuildError(
                    "%s: FASTA 第 %d 行序列出现在首个 '>' 标题之前"
                    % (source, lineno))
            seq = re.sub(r"[^A-Za-z]", "", line).upper()
            if seq:
                chunks.append(seq)
    if name is not None:
        records.append((name, desc, "".join(chunks)))
    if not records:
        raise BuildError("%s: FASTA 没有任何序列" % source)
    dups = [n for n, c in seen.items() if c > 1]
    if dups:
        raise BuildError("%s: FASTA 标题重复（sanitize 前）: %s"
                         % (source, ", ".join(dups)))
    for n, _d, s in records:
        if not s:
            raise BuildError("%s: 序列 %s 为空" % (source, n))
    return records


def parse_tsv_text(text: str, source: str = "<tsv>"):
    """TSV 文本 -> (header, rows)。短行补空；空行跳过；行号记录在 ``_line``。"""
    lines = str(text or "").splitlines()
    if not lines:
        raise BuildError("%s: 空文件" % source)
    header = lines[0].lstrip("\ufeff").split("\t")
    header = [_clean(h) for h in header]
    if not any(header):
        raise BuildError("%s: 表头为空（第 1 行）" % source)
    rows = []
    for lineno, line in enumerate(lines[1:], 2):
        if not line.strip():
            continue
        fields = line.split("\t")
        if len(fields) < len(header):
            fields += [""] * (len(header) - len(fields))
        row = dict(zip(header, fields))
        row["_line"] = lineno
        rows.append(row)
    return header, rows


def parse_metadata_text(text: str, source: str = "<metadata>") -> tuple:
    """metadata TSV -> (rows, warnings)。

    必需列 ``sequence_name`` / ``organism``。缺列或某行缺 organism 时抛
    :class:`BuildError`，消息带文件名与行号。每个 row 追加 ``seqid``。
    """
    header, raw_rows = parse_tsv_text(text, source)
    missing = [c for c in REQUIRED_META_COLS if c not in header]
    if missing:
        raise BuildError(
            "%s: metadata 缺少必需列 %s（表头第 1 行；必需列: %s）"
            % (source, ", ".join(missing), ", ".join(REQUIRED_META_COLS)))

    warnings = []
    known = set(REQUIRED_META_COLS) | set(OPTIONAL_META_COLS)
    ignored = [c for c in header if c and c not in known]
    if ignored:
        warnings.append("%s: 忽略未知列: %s" % (source, ", ".join(ignored)))

    rows, seen = [], {}
    for row in raw_rows:
        lineno = row["_line"]
        seq_name = _clean(row.get("sequence_name"))
        organism = _clean(row.get("organism"))
        if not seq_name:
            warnings.append("%s: 第 %d 行 sequence_name 为空，已跳过"
                            % (source, lineno))
            continue
        if not organism:
            raise BuildError(
                "%s: 第 %d 行缺少 organism（sequence_name=%r）"
                % (source, lineno, seq_name))
        seqid = sanitize_seqid(seq_name)
        if seqid != seq_name:
            warnings.append("%s: 第 %d 行 sequence_name %r sanitize 为 %r"
                            % (source, lineno, seq_name, seqid))
        if seqid in seen:
            warnings.append("%s: 第 %d 行 sequence_name %r 重复（第 %d 行已用），"
                            "保留首行" % (source, lineno, seq_name, seen[seqid]))
            continue
        seen[seqid] = lineno
        out = {"sequence_name": seq_name, "organism": organism, "seqid": seqid,
               "line_no": lineno}
        for col in OPTIONAL_META_COLS:
            out[col] = _clean(row.get(col))
        rows.append(out)
    if not rows:
        raise BuildError("%s: metadata 没有有效数据行" % source)
    return rows, warnings


def load_metadata_tsv(path: str) -> tuple:
    """读取 metadata TSV；返回 (rows, warnings)。错误消息带文件名与行号。"""
    p = str(path)
    try:
        with open(p, "r", encoding="utf-8-sig", errors="replace") as fh:
            text = fh.read()
    except OSError as exc:
        raise BuildError("无法读取 metadata 文件 %s: %s" % (p, exc)) from exc
    return parse_metadata_text(text, source=os.path.basename(p) or p)


def orfs_to_cds_rows(rows, source: str = "<orfs>") -> tuple:
    """ORF 表行（19 列契约）-> write_tbl 需要的 CDS 行 + warnings。

    认 ``genome`` / ``seqid`` / ``sequence_name`` 任一作为序列名；
    product 取 ``canonical_function`` > ``product`` > ``verbatim``。
    """
    cds_rows, warnings = [], []
    for i, row in enumerate(rows or [], start=2):
        lineno = row.get("_line", i)
        genome = (row.get("genome") or row.get("seqid")
                  or row.get("sequence_name") or "")
        seqid = sanitize_seqid(genome)
        if not _clean(genome):
            warnings.append("%s: 第 %s 行缺少 genome，已跳过" % (source, lineno))
            continue
        try:
            start = int(str(row.get("start", "")).strip())
            end = int(str(row.get("end", "")).strip())
        except (TypeError, ValueError):
            warnings.append("%s: 第 %s 行 start/end 不是整数，已跳过"
                            % (source, lineno))
            continue
        if start == 0 or end == 0:
            warnings.append("%s: 第 %s 行 start/end 为 0，已跳过"
                            % (source, lineno))
            continue
        lo, hi = min(start, end), max(start, end)
        strand_raw = _clean(row.get("strand", "+")).lower()
        strand = "-" if (strand_raw.startswith("-") or "complement" in strand_raw
                         or "minus" in strand_raw) else "+"
        product = (row.get("canonical_function") or row.get("product")
                   or row.get("verbatim") or "")
        protein_id = _clean(row.get("protein_id") or row.get("orf_id") or "")
        cds_rows.append({
            "seqid": seqid,
            "start": lo,
            "end": hi,
            "strand": strand,
            "product": product,
            "protein_id": protein_id,
            "aa_len": row.get("aa_len") or row.get("length") or "",
            "_line": lineno,
        })
    return cds_rows, warnings


def tbl_stats(tbl_text: str) -> dict:
    """5 列 .tbl -> {seqid: [n_cds, total_cds_len]}。

    每个 CDS location 行计一个 feature；multi-span 的每个 span 分别计数
    （与 cds_to_tbl --split-joins 的产物一致）。
    """
    stats = {}
    seqid = None
    for line in str(tbl_text or "").splitlines():
        if line.startswith(">Feature "):
            seqid = _clean(line[len(">Feature "):])
            stats.setdefault(seqid, [0, 0])
            continue
        if seqid is None or not line or line.startswith("\t"):
            continue
        fields = line.split("\t")
        if len(fields) < 3 or _clean(fields[2]).upper() != "CDS":
            continue
        try:
            a = int(re.sub(r"[^0-9]", "", fields[0]) or 0)
            b = int(re.sub(r"[^0-9]", "", fields[1]) or 0)
        except ValueError:
            continue
        if a and b:
            stats[seqid][0] += 1
            stats[seqid][1] += abs(b - a) + 1
    return stats


def _mol_type(row: dict, genome_type: str) -> str:
    raw = _clean(row.get("mol_type"))
    low = raw.lower()
    if low in ("rna", "viral rna", "genomic rna"):
        return "genomic RNA"
    if low in ("dna", "viral dna", "genomic dna"):
        return "genomic DNA"
    if raw:
        return raw
    return MOL_TYPE[genome_type]


# ---------------------------------------------------------------------------
# 写出函数（纯函数）
# ---------------------------------------------------------------------------
def write_fsa(genomes: dict, meta_rows: list,
              genome_type: str = DEFAULT_GENOME_TYPE,
              transl_table: int = DEFAULT_TRANSL_TABLE) -> tuple:
    """FASTA 文本 + warnings。

    defline::

        >seqid [organism=..] [gcode=<transl_table>] [isolate=..] [strain=..]
               [mol_type=genomic RNA] [host=..] [country=..]
               [collection_date=..] [Bioproject=..] [Biosample=..] [SRA=..]
               [isolation_source=..] [topology=..] [note=..]

    空值 qualifier 不写（``gcode`` 例外：总是写，与 .tbl 的 transl_table
    同源，默认 11，消除 table2asn 的 GenCodeMismatch warning）。大小写
    照抄 Cenote-Taker3 实证写法（``Bioproject``/``Biosample``/``SRA``/
    ``isolation_source``/``topology``）。序列 70 列换行。metadata 按
    sanitize(sequence_name) 与 genomes 的 key 对齐。
    """
    genome_type = _normalise_genome_type(genome_type)
    try:
        gcode = int(transl_table)
    except (TypeError, ValueError):
        gcode = DEFAULT_TRANSL_TABLE
    meta_by = {}
    for row in meta_rows or []:
        key = sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        if key and key not in meta_by:
            meta_by[key] = row
    warnings = []
    blocks = []
    for raw_name, seq in (genomes or {}).items():
        seqid = sanitize_seqid(raw_name)
        row = meta_by.get(seqid, {})
        organism = _qual(row.get("organism"))
        if not organism:
            organism = UNCLASSIFIED_ORGANISM
            warnings.append("序列 %s 没有 organism，defline 使用占位 %r"
                            % (seqid, UNCLASSIFIED_ORGANISM))
        quals = [("organism", organism), ("gcode", str(gcode))]
        for col in ("isolate", "strain"):
            val = _qual(row.get(col))
            if val:
                quals.append((col, val))
        quals.append(("mol_type", _qual(_mol_type(row, genome_type))))
        for col in ("host", "country", "collection_date"):
            raw = row.get(col)
            if col == "country" and not _clean(raw):
                raw = row.get("geo_loc_name")  # GenBank 用 country 承载地点
            val = _qual(raw)
            if val:
                quals.append((col, val))
        # 新元数据列：defline qualifier 大小写照抄 Cenote-Taker3
        for qual, col in (("Bioproject", "bio_project"),
                          ("Biosample", "bio_sample"),
                          ("SRA", "sra"),
                          ("isolation_source", "isolation_source"),
                          ("topology", "topology")):
            val = _qual(row.get(col))
            if val:
                quals.append((qual, val))
        val = _qual(row.get("note"))
        if val:
            quals.append(("note", val))
        defline = ">" + seqid + "".join(" [%s=%s]" % (k, v) for k, v in quals)
        body = (seq or "").strip().upper()
        if not body:
            warnings.append("序列 %s 为空，已跳过" % seqid)
            continue
        lines = [defline]
        lines.extend(body[i:i + 70] for i in range(0, len(body), 70))
        blocks.append("\n".join(lines))
    return "\n".join(blocks) + "\n", warnings


def write_tbl(cds_rows: list, transl_table: int = DEFAULT_TRANSL_TABLE) -> tuple:
    """5 列 feature table 文本 + warnings。

    规则（cds_to_tbl.py docstring）::

        >Feature seqid
        <start>\\t<end>\\tCDS
        \\t\\t\\tproduct\\t<name>
        \\t\\t\\tprotein_id\\t<id>
        \\t\\t\\ttransl_table\\t<11>

    负链写 ``start > end``。v1 只支持单 span：若行里带多段 ``spans``，按
    min..max 单段写出并记 warning。
    """
    warnings = []
    groups, order = {}, []
    for row in cds_rows or []:
        seqid = sanitize_seqid(row.get("seqid") or row.get("genome")
                               or row.get("sequence_name"))
        if seqid not in groups:
            groups[seqid] = []
            order.append(seqid)
        groups[seqid].append(row)

    used_pids = set()
    out = []
    for seqid in order:
        # 没有有效 feature 的序列不写 >Feature 头
        rows = groups[seqid]
        written = 0
        header_written = False
        for row in rows:
            try:
                start = int(row.get("start"))
                end = int(row.get("end"))
            except (TypeError, ValueError):
                warnings.append("序列 %s: 跳过非法坐标 start=%r end=%r"
                                % (seqid, row.get("start"), row.get("end")))
                continue
            span_list = row.get("spans") or []
            if isinstance(span_list, (list, tuple)) and len(span_list) > 1:
                nums = []
                for span in span_list:
                    if isinstance(span, (list, tuple)) and len(span) >= 2:
                        nums.extend([int(span[0]), int(span[1])])
                if nums:
                    start, end = min(nums), max(nums)
                warnings.append(
                    "序列 %s: multi-span CDS %s 在 v1 按单 span %d..%d 写出"
                    % (seqid, row.get("protein_id") or row.get("product") or "",
                       start, end))
            lo, hi = min(start, end), max(start, end)
            if lo <= 0:
                warnings.append("序列 %s: 坐标 %d..%d 非法（1-based），已跳过"
                                % (seqid, start, end))
                continue
            if not header_written:
                out.append(">Feature %s" % seqid)
                header_written = True
            strand = _clean(row.get("strand", "+"))
            minus = strand.startswith("-") or "complement" in strand.lower()
            out.append("%d\t%d\tCDS" % ((hi, lo) if minus else (lo, hi)))
            product = _clean(row.get("product") or
                             row.get("canonical_function") or
                             "hypothetical protein")
            product = product.replace("\t", " ")[:240] or "hypothetical protein"
            out.append("\t\t\tproduct\t%s" % product)
            pid = re.sub(r"[^A-Za-z0-9._-]", "_",
                         _clean(row.get("protein_id") or ""))
            if pid:
                base, n = pid, 2
                while pid in used_pids:
                    pid = "%s_%d" % (base, n)
                    n += 1
                used_pids.add(pid)
                out.append("\t\t\tprotein_id\t%s" % pid)
            out.append("\t\t\ttransl_table\t%d" % int(transl_table))
            written += 1
    return "\n".join(out) + ("\n" if out else ""), _uniq(warnings)


# ---------------------------------------------------------------------------
# partial CDS：contig 边缘截断 ORF（末端无终止密码子）
# ---------------------------------------------------------------------------
#: 遗传密码表 11 的终止密码子（默认；少数常用表见下表）
STOP_CODONS = frozenset(("TAA", "TAG", "TGA"))
_STOP_CODONS_BY_TABLE = {
    1: STOP_CODONS,
    2: frozenset(("TAA", "TAG", "AGA", "AGG")),
    4: frozenset(("TAA", "TAG")),
    11: STOP_CODONS,
    25: STOP_CODONS,
}
#: IUPAC 互补（含 U/N/简并碱基；非 ACGT 的密码子不会被判成 stop）
_COMPLEMENT = str.maketrans("ACGTUNRYKMSWBDHV", "TGCAANYRMKSWVHDB")
#: 判定“贴 contig 边界”：正链 end >= len-2；负链 start <= 3
_EDGE_WINDOW = 2


def _revcomp(seq: str) -> str:
    return str(seq or "").upper().translate(_COMPLEMENT)[::-1]


def _stop_codons_for(transl_table) -> frozenset:
    try:
        return _STOP_CODONS_BY_TABLE.get(int(transl_table), STOP_CODONS)
    except (TypeError, ValueError):
        return STOP_CODONS


def _coord_token(token) -> tuple:
    """``">7312"`` -> ``(">", 7312)``；非法返回 ``None``。"""
    m = re.fullmatch(r"\s*([<>]?)(\d+)\s*", str(token or ""))
    if not m:
        return None
    return m.group(1), int(m.group(2))


def _tbl_cds_records(tbl_text: str) -> list:
    """5 列 .tbl -> CDS 记录（保留行号、原始坐标 token 与 qualifier）。"""
    lines = str(tbl_text or "").splitlines()
    records, seqid = [], None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith(">"):
            m = re.match(r"^>Feature\s+(\S+)", line)
            seqid = sanitize_seqid(m.group(1)) if m else None
            i += 1
            continue
        if seqid and line and not line.startswith("\t"):
            fields = line.split("\t")
            if len(fields) >= 3 and _clean(fields[2]).upper() == "CDS":
                first, second = _coord_token(fields[0]), _coord_token(fields[1])
                if first and second:
                    quals = {}
                    j = i + 1
                    while j < len(lines) and lines[j].startswith("\t"):
                        parts = lines[j].split("\t")
                        if len(parts) >= 5 and _clean(parts[3]):
                            quals.setdefault(_clean(parts[3]), _clean(parts[4]))
                        j += 1
                    a, b = first[1], second[1]
                    records.append({
                        "line_index": i,
                        "seqid": seqid,
                        "lo": min(a, b),
                        "hi": max(a, b),
                        "minus": a > b,
                        "first": first,
                        "second": second,
                        "product": quals.get("product", ""),
                        "protein_id": quals.get("protein_id", ""),
                    })
                    i = j
                    continue
        i += 1
    return records


def _classify_cds_records(records, genomes: dict, transl_table) -> list:
    """对 CDS 记录做 stop 判定，返回事件列表（不改写文本）。

    坐标口径（2026-11-05 产线实证，potexvirus- 7313bp 双链验证）：orfann
    报告的 ORF 坐标**不含**终止密码子，stop 紧跟在 span 之后（链感知）。
    NCBI 要求 CDS 坐标必须包含终止密码子，因此判定顺序：

    * span 内末位密码子是 stop -> 完整，无事件
    * span 后紧邻 3nt（链感知）是 stop -> ``kind=merge``：把 stop 并入坐标
    * 后方无 stop 且 3' 贴 contig 边界 -> ``kind=partial``：3' 坐标延伸到
      contig 末端并加 ``>``（吸收残余碱基，避免 NotSpliceConsensus 3' 警告）
    * 后方无 stop 且不贴边 -> ``kind=internal``（frameshift/注释错误，人工核查）
    """
    stops = _stop_codons_for(transl_table)
    lookup = {sanitize_seqid(k): (v or "") for k, v in (genomes or {}).items()}
    events = []
    for rec in records or []:
        seq = lookup.get(rec["seqid"])
        if not seq:
            continue
        seq = str(seq).upper().replace("U", "T")
        n = len(seq)
        lo, hi = rec["lo"], rec["hi"]
        nuc = seq[lo - 1:hi]
        if rec["minus"]:
            nuc = _revcomp(nuc)
        usable = len(nuc) - (len(nuc) % 3)
        last = nuc[usable - 3:usable] if usable >= 3 else ""
        if not last:
            continue
        if last in stops:
            continue
        # orfann 口径：stop 应紧跟在 span 之后（链感知）
        if rec["minus"]:
            after = (_revcomp(seq[lo - 4:lo - 1])
                     if lo - 3 >= 1 else "")
        else:
            after = seq[hi:hi + 3] if hi + 3 <= n else ""
        if after in stops:
            events.append({
                "kind": "merge",
                "seqid": rec["seqid"],
                "start": lo,
                "end": hi,
                "strand": "-" if rec["minus"] else "+",
                "stop_codon": after,
                "new_lo": lo - 3 if rec["minus"] else lo,
                "new_hi": hi + 3 if not rec["minus"] else hi,
                "product": rec.get("product", ""),
                "protein_id": rec.get("protein_id", ""),
                "line_index": rec["line_index"],
            })
            continue
        # 真无 stop：边缘 -> partial（3' 延伸到 contig 末端）；内部 -> internal
        if rec["minus"]:
            edge3 = lo <= 1 + _EDGE_WINDOW      # 负链 3' 端在低坐标
            edge5 = hi >= n - _EDGE_WINDOW      # 负链 5' 端在高坐标
        else:
            edge3 = hi >= n - _EDGE_WINDOW      # 正链 3' 端在高坐标
            edge5 = lo <= 1 + _EDGE_WINDOW      # 正链 5' 端在低坐标
        events.append({
            "kind": "partial" if edge3 else "internal",
            "seqid": rec["seqid"],
            "start": lo,
            "end": hi,
            "strand": "-" if rec["minus"] else "+",
            "product": rec.get("product", ""),
            "protein_id": rec.get("protein_id", ""),
            "last_codon": last,
            "seq_len": n,
            "edge3": bool(edge3),
            "edge5": bool(edge5),
            "partial3": bool(edge3),
            "partial5": bool(edge3 and edge5),
            "internal": not edge3,
            "marked5": rec["first"][0] == "<",
            "marked3": rec["second"][0] == ">",
            "line_index": rec["line_index"],
        })
    return events


def _aa_len_map(cds_rows) -> dict:
    """``(seqid, lo, hi) -> aa_len``，用于 span == aa_len*3 几何辅助证据。"""
    out = {}
    for row in cds_rows or []:
        try:
            a, b = int(row.get("start")), int(row.get("end"))
            aa = int(str(row.get("aa_len") or row.get("length") or "").strip())
        except (TypeError, ValueError):
            continue
        seqid = sanitize_seqid(row.get("seqid") or row.get("genome")
                               or row.get("sequence_name"))
        out[(seqid, min(a, b), max(a, b))] = aa
    return out


def inspect_cds_stops(tbl_text: str, genomes: dict,
                      transl_table: int = DEFAULT_TRANSL_TABLE) -> dict:
    """检查 .tbl 里每个 CDS 的 stop 情况（只读，不改写）。

    返回 ``{"checked": n, "partial": [...], "internal": [...],
    "merged": [...]}``：

    * ``merged``：orfann 口径（坐标不含 stop），span 后紧邻 stop 已可并入
    * ``partial``：真无 stop 且 3' 端贴 contig 边界（partial CDS 标注）
    * ``internal``：无 stop 且不贴边（frameshift/注释错误，无法自动修）
    """
    records = _tbl_cds_records(tbl_text)
    events = _classify_cds_records(records, genomes, transl_table)
    return {
        "checked": len(records),
        "partial": [e for e in events if e.get("kind") == "partial"],
        "internal": [e for e in events if e.get("kind") == "internal"],
        "merged": [e for e in events if e.get("kind") == "merge"],
    }


def annotate_partial_cds(tbl_text: str, genomes: dict,
                         transl_table: int = DEFAULT_TRANSL_TABLE,
                         cds_rows=None) -> tuple:
    """给边缘截断 CDS 自动补 ``<`` / ``>`` partial 标记。

    5 列语法（本机 table2asn 1.29.324 实测）：

    * 正链 3' 截断：``6938\t>7312\tCDS`` -> ``6938..>7312``
    * 正链 5' 截断：``<1\t1200\tCDS`` -> ``<1..1200``
    * 负链行是 ``高\t低``：5'（高坐标）截断写 ``<高\t低``；3'（低坐标）
      截断写 ``高\t>低`` -> ``complement(<低..高)``
    * 两端都贴边：正链 ``<lo\t>hi``，负链 ``<hi\t>lo``

    返回 ``(新文本, warnings, report)``；``report`` 与
    :func:`inspect_cds_stops` 同构，另带 ``applied``（实际改写行数）。
    """
    txt = str(tbl_text or "")
    records = _tbl_cds_records(txt)
    events = _classify_cds_records(records, genomes, transl_table)
    by_line = {rec["line_index"]: rec for rec in records}
    aa_map = _aa_len_map(cds_rows)
    lines = txt.splitlines()
    warnings, partial, internal, merged = [], [], [], []
    applied = 0
    for ev in events:
        key = (ev["seqid"], ev["start"], ev["end"])
        aa = aa_map.get(key)
        if aa and aa > 0:
            ev["aa_len"] = aa
            ev["span"] = ev["end"] - ev["start"] + 1
            ev["aa_len_geometry"] = (aa * 3 == ev["span"])
        if ev["kind"] == "merge":
            rec = by_line.get(ev["line_index"])
            if rec is None:
                continue
            fields = lines[rec["line_index"]].split("\t")
            if len(fields) < 3:
                continue
            # plus: lo..hi+3；minus 行格式为 高\t低 -> hi\t(lo-3)
            if ev["strand"] == "-":
                fields[0] = str(ev["new_hi"])
                fields[1] = str(ev["new_lo"])
            else:
                fields[0] = str(ev["new_lo"])
                fields[1] = str(ev["new_hi"])
            lines[rec["line_index"]] = "\t".join(fields)
            applied += 1
            merged.append(ev)
            warnings.append(
                "CDS %s:%d..%d 坐标不含终止密码子（orfann ORF 口径），"
                "已并入其后紧邻的 stop %s -> 新坐标 %d..%d"
                % (ev["seqid"], ev["start"], ev["end"], ev["stop_codon"],
                   ev["new_lo"], ev["new_hi"]))
            continue
        if ev["internal"]:
            internal.append(ev)
            warnings.append(
                "CDS %s:%d..%d 无终止密码子且不贴 contig 边界"
                "（疑似 frameshift/注释错误），未标 partial，请人工核查"
                % (ev["seqid"], ev["start"], ev["end"]))
            continue
        partial.append(ev)
        seq_len = ev.get("seq_len") or 0
        msg = ("CDS %s:%d..%d 无终止密码子（contig 末端截断），已按 NCBI "
               "partial CDS 标注并把 3' 坐标延伸到 contig 末端（>%d）"
               % (ev["seqid"], ev["start"], ev["end"],
                  seq_len if ev["strand"] == "+" else 1))
        if ev.get("aa_len_geometry"):
            msg += "（aa_len×3 = span，未给 stop 留位）"
        warnings.append(msg)
        rec = by_line.get(ev["line_index"])
        if rec is None:
            continue
        fields = lines[rec["line_index"]].split("\t")
        if len(fields) < 3:
            continue
        if ev["strand"] == "-":
            new_first = "<" + str(ev["end"]) if ev["partial5"] else str(ev["end"])
            new_second = ">1"
        else:
            new_first = "<" + str(ev["start"]) if ev["partial5"] else str(ev["start"])
            new_second = ">" + str(seq_len)
        if fields[0] != new_first or fields[1] != new_second:
            fields[0], fields[1] = new_first, new_second
            lines[rec["line_index"]] = "\t".join(fields)
            applied += 1
    new_text = "\n".join(lines)
    if txt.endswith("\n"):
        new_text += "\n"
    report = {
        "checked": len(records),
        "partial": partial,
        "internal": internal,
        "merged": merged,
        "applied": applied,
    }
    return new_text, _uniq(warnings), report


def _partial_manifest(report: dict) -> dict:
    """package.json 里的 partial CDS 摘要（去掉内部行号）。"""
    report = report or {}
    return {
        "checked": int(report.get("checked") or 0),
        "applied": int(report.get("applied") or 0),
        "partial": [{k: v for k, v in e.items() if k != "line_index"}
                    for e in report.get("partial") or []],
        "internal": [{k: v for k, v in e.items() if k != "line_index"}
                     for e in report.get("internal") or []],
        "merged": [{k: v for k, v in e.items() if k != "line_index"}
                   for e in report.get("merged") or []],
    }


def _author_placeholder(i: int) -> str:
    """纯字母作者占位（NCBI 不接受数字/中文作为姓氏字符）。"""
    letters, n = "", max(1, int(i))
    while n > 0:
        n, r = divmod(n - 1, 26)
        letters = chr(65 + r) + letters
    return "Author" + letters


def _person(name: str) -> tuple:
    """'Doe, Jane A' / 'Jane A Doe' / '张三' -> (last, first, middle)。"""
    name = _clean(name)
    if not name:
        return "", "", ""
    if "," in name:
        last, rest = name.split(",", 1)
        toks = rest.split()
        return last.strip(), (toks[0] if toks else ""), " ".join(toks[1:])
    toks = name.split()
    if len(toks) >= 2:
        return toks[-1], toks[0], " ".join(toks[1:-1])
    return name, "", ""


def _authors_list(value) -> list:
    """逗号/换行/分号分隔的作者列表。"""
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value if _clean(v)]
    text = str(value or "")
    parts = [p for p in re.split(r"[\n;]+", text) if _clean(p)]
    if len(parts) <= 1:
        parts = [p for p in text.split(",") if _clean(p)]
    return [_clean(p) for p in parts]


#: 占位作者名 token；命中会让 table2asn 报 BadSubmissionAuthorName
AUTHOR_PLACEHOLDER_TOKENS = frozenset(
    ("name", "names", "placeholder", "todo", "占位"))


def author_is_placeholder(author) -> bool:
    """作者名是否是占位（first/last/middle 命中 Name/Placeholder/TODO/占位）。

    ``Submitter Name`` / ``TODO`` / ``占位`` 这类会让 table2asn 报
    ``[GENERIC.BadSubmissionAuthorName] Bad last name 'Name'`` 等 ERROR。
    """
    text = _clean(author)
    if not text:
        return True
    if PLACEHOLDER_RE.search(text):
        return True
    last, first, middle = _person(text)
    for chunk in (last, first, middle):
        for token in chunk.split():
            if token.strip(".,;:").lower() in AUTHOR_PLACEHOLDER_TOKENS:
                return True
    return False


def write_sbt(fields: dict) -> tuple:
    """template.sbt（ASN.1 Submit-block）+ warnings。

    ``fields``: project_name, submitter_name, submitter_email, affiliation,
    authors（list 或逗号/换行分隔字符串）。缺省值用中性占位并在文件头
    用 ASN.1 ``--`` 注释提醒替换（table2asn 实测接受 ``--`` 注释）。
    """
    fields = dict(fields or {})
    warnings = []
    # NCBI 的 ASN.1 文本解析器只接受 ASCII；中文姓名/单位必须转写或替换。
    for key in ("submitter_name", "submitter_email", "affiliation",
                "project_name"):
        raw = _clean(fields.get(key))
        ascii_val = _ascii(raw)
        if raw and ascii_val != raw:
            warnings.append(
                "template.sbt 的 %s 含非 ASCII 字符，已按 NCBI ASN.1 要求移除: "
                "%r -> %r（请改成拼音/英文）" % (key, raw, ascii_val))
        fields[key] = ascii_val
    authors = []
    for i, raw_author in enumerate(_authors_list(fields.get("authors")), 1):
        ascii_author = _ascii(raw_author)
        if raw_author and ascii_author != raw_author:
            warnings.append(
                "template.sbt 作者 %r 含非 ASCII 字符，已处理为 %r"
                % (raw_author, ascii_author))
        if not ascii_author:
            ascii_author = _author_placeholder(i)
            warnings.append("template.sbt 作者 %r 没有可用 ASCII 形式，"
                            "已替换为 %r" % (raw_author, ascii_author))
        authors.append(ascii_author)

    placeholder = {
        "submitter_name": "Submitter Name",
        "submitter_email": "submitter@example.org",
        "affiliation": "Institute / University",
        "project_name": "Plant virus genome submission",
    }
    for key, default in placeholder.items():
        if not _clean(fields.get(key)):
            fields[key] = default
            warnings.append("template.sbt 的 %s 使用了中性占位 %r，提交前必须替换"
                            % (key, default))
    if not authors:
        authors = [_clean(fields["submitter_name"])]
        warnings.append("template.sbt 未提供 authors，使用 submitter_name 作为作者")

    # 发表/引用、电话、延迟公开：都是 ASCII-only 的 file-level 字段。
    extra = {}
    for key in CITATION_FILE_KEYS + SUBMISSION_EXTRA_KEYS:
        raw = _clean(fields.get(key))
        ascii_val = _ascii(raw)
        if raw and ascii_val != raw:
            warnings.append(
                "template.sbt 的 %s 含非 ASCII 字符，已按 NCBI ASN.1 要求移除: "
                "%r -> %r（请改成拼音/英文）" % (key, raw, ascii_val))
        extra[key] = ascii_val
    pub_status = normalise_pub_status(extra.get("pub_status"))
    hold_until = normalise_hold_until(extra.get("hold_until"))
    if hold_until and hold_until < datetime.date.today().isoformat():
        warnings.append(
            "hold_until %s 早于今天，NCBI 会按立即公开处理" % hold_until)
    ref_year = extra.get("ref_year")
    if ref_year and not re.fullmatch(r"\d{4}", ref_year):
        raise BuildError("ref_year 必须是 4 位年份（如 2025），收到: %r"
                         % fields.get("ref_year"))
    if pub_status == "unpublished" and any(
            extra.get(key) for key in ("ref_journal", "ref_year", "doi")):
        warnings.append(
            "pub_status=unpublished 时 ref_journal/ref_year/doi 不写入 "
            "Citations 块；如需发表引用请把 pub_status 改成 in_press/published")

    def esc(s):
        return _clean(s).replace('"', "'")

    def nm_fields(a, d):
        last, first, middle = _person(a)
        return (
            '%slast "%s",\n' % (d, esc(last)) +
            '%sfirst "%s",\n' % (d, esc(first)) +
            '%smiddle "%s",\n' % (d, esc(middle)) +
            '%sinitials "",\n' % d +
            '%ssuffix "",\n' % d +
            '%stitle ""' % d)

    def entry(a, indent):
        inner = indent + "  "
        return (indent + "{\n" + inner + "name name {\n"
                + nm_fields(a, inner + "  ") + "\n" + inner + "}\n"
                + indent + "}")

    def pub_gen_lines():
        """Citations 块（Cit-gen）。

        本机 table2asn 实测（1.29.324）：
        * ``Cit-gen.cit`` 是 VisibleString，但 GenBank 校验只接受
          ``unpublished`` / ``submitted`` 这类未发表文本；写 ``In press`` /
          ``published`` 会报 ``GENERIC.MissingPubRequirement``。
        * 因此 in_press / published 用结构化字段表达：``journal { name }`` +
          ``date std { year }`` + ``title``；DOI 只能拼进 title（Cit-gen 无
          doi 字段）。字段顺序必须是 cit→authors→journal→date→title。
        """
        lines = []
        if pub_status == "unpublished":
            lines.append('      cit "unpublished"')
        lines.append(
            "      authors {\n        names std {\n"
            + ",\n".join(entry(a, "        ") for a in authors)
            + "\n        }\n      }")
        if pub_status in ("in_press", "published"):
            if extra.get("ref_journal"):
                lines.append('      journal {\n        name "%s"\n      }'
                             % esc(extra["ref_journal"]))
            if ref_year:
                # Date 是 CHOICE；Date-std 的文本写法是 date std { year N }
                lines.append('      date std {\n        year %s\n      }'
                             % ref_year)
        title_text = extra.get("ref_title") or fields["project_name"]
        doi = extra.get("doi")
        if doi and pub_status in ("in_press", "published"):
            title_text = ("%s. doi:%s" % (title_text, doi) if title_text
                          else "doi:%s" % doi)
        if title_text:
            lines.append('      title "%s"' % esc(title_text))
        return ",\n".join(lines)

    contact = authors[0]
    affil = (
        "      affil std {\n"
        '        affil "%s",\n'
        '        div "",\n'
        '        city "",\n'
        '        sub "",\n'
        '        country "Unknown",\n'
        '        street "",\n'
        '        email "%s",\n'
        '        postal-code ""\n'
        "      }" % (esc(fields["affiliation"]), esc(fields["submitter_email"])))
    title = esc(fields["project_name"])

    template = (
        "-- Generated by ncbisub (src/db_builder/ncbi_submission).\n"
        "-- REVISE BEFORE SUBMISSION: replace placeholder name/email/affiliation/authors.\n"
        "-- Citations: table2asn accepts structured Cit-gen fields; Cit-gen.cit\n"
        "-- only takes unpublished text, so in-press/published use journal/date/title.\n"
        "Submit-block ::= {\n"
        "  contact {\n"
        '    phone "%s",\n' % esc(extra.get("submitter_phone")) +
        "    contact {\n"
        "      name name {\n"
        + nm_fields(contact, "        ") + "\n"
        "      },\n"
        + affil + "\n"
        "    }\n"
        "  },\n"
        "  cit {\n"
        "    authors {\n"
        "      names std {\n"
        + ",\n".join(entry(a, "        ") for a in authors) + "\n"
        "      },\n"
        + affil + "\n"
        "    }\n"
        "  },\n"
        + ('  reldate str "%s",\n' % hold_until if hold_until else "") +
        "  subtype new\n"
        "}\n"
        "Seqdesc ::= pub {\n"
        "  pub {\n"
        "    gen {\n"
        + pub_gen_lines() + "\n"
        "    }\n"
        "  }\n"
        "}\n"
        "Seqdesc ::= user {\n"
        '  type str "Submission",\n'
        "  data {\n"
        "    {\n"
        '      label str "AdditionalComment",\n'
        '      data str "ALT EMAIL:%s"\n' % esc(fields["submitter_email"]) +
        "    }\n"
        "  }\n"
        "}\n"
        "Seqdesc ::= user {\n"
        '  type str "Submission",\n'
        "  data {\n"
        "    {\n"
        '      label str "AdditionalComment",\n'
        '      data str "Submission Title:%s"\n' % title +
        "    }\n"
        "  }\n"
        "}\n"
        "Seqdesc ::= user {\n"
        '  type str "Submission",\n'
        "  data {\n"
        "    {\n"
        '      label str "AdditionalComment",\n'
        '      data str "Citation Status:%s"\n'
        % PUB_STATUS_LABELS[pub_status] +
        "    }\n"
        "  }\n"
        "}\n")
    if template.count("{") != template.count("}"):
        raise BuildError("template.sbt 括号不配平（内部错误）")
    return template, _uniq(warnings)


def _triplet(value, default_version="not_provided",
             default_params="default parameters") -> str:
    """把 ``软件;版本;参数`` 补成恰好三段（多余分号折叠进参数）。"""
    parts = [p.strip() for p in str(value or "").split(";")]
    if len(parts) == 1:
        parts = [parts[0], default_version, default_params]
    elif len(parts) == 2:
        parts.append(default_params)
    elif len(parts) > 3:
        parts = [parts[0], parts[1], ";".join(parts[2:])]
    return ";".join(p if p else "not_provided" for p in parts[:3])


def _cmt_values(file_level: dict = None) -> tuple:
    """把 file_level 归一到 MIUVIG 字段字典；返回 (values, warnings)。"""
    file_level = dict(file_level or {})
    warnings = []

    values = dict(CMT_DEFAULTS)
    # 便捷键 -> MIUVIG 字段
    seq_meth = (file_level.get("seq_meth")
                or file_level.get("sequencing_technology"))
    if seq_meth:
        values["seq_meth"] = _clean(seq_meth)
    else:
        warnings.append("comments.cmt 的 seq_meth 未提供，使用占位 'not_provided'")
    if file_level.get("assembly_software"):
        values["assembly_software"] = _clean(file_level["assembly_software"])
    elif file_level.get("assembly_method"):
        method = _clean(file_level["assembly_method"])
        version = _clean(file_level.get("assembly_version"))
        params = _clean(file_level.get("assembly_parameters")
                        or file_level.get("assembly_params"))
        values["assembly_software"] = _triplet(
            ";".join([method, version or "not_provided",
                      params or "default parameters"]))
    if file_level.get("vir_ident_software"):
        values["vir_ident_software"] = _clean(file_level["vir_ident_software"])
    if file_level.get("feat_pred"):
        values["feat_pred"] = _clean(file_level["feat_pred"])
    if file_level.get("sim_search_meth"):
        values["sim_search_meth"] = _clean(file_level["sim_search_meth"])
    if file_level.get("ref_db"):
        values["ref_db"] = _clean(file_level["ref_db"])
    if file_level.get("project_name"):
        values["project_name"] = _clean(file_level["project_name"])
    else:
        warnings.append("comments.cmt 的 project_name 未提供，使用占位")
    if file_level.get("samp_taxon_id"):
        values["samp_taxon_id"] = _clean(file_level["samp_taxon_id"])
    if file_level.get("investigation_type"):
        values["investigation_type"] = _clean(file_level["investigation_type"])
    for key in CMT_FILE_FIELDS:
        if key in file_level and _clean(file_level.get(key)):
            values[key] = _clean(file_level[key])

    genome_type = _normalise_genome_type(
        file_level.get("genome_type") or DEFAULT_GENOME_TYPE)
    if not file_level.get("pred_genome_type"):
        values["pred_genome_type"] = genome_type
    else:
        values["pred_genome_type"] = _clean(file_level["pred_genome_type"])

    for key in CMT_TRIPLET_FIELDS:
        raw = values.get(key, "")
        fixed = _triplet(raw)
        if fixed != raw:
            warnings.append("comments.cmt 的 %s 补齐为三段格式: %s"
                            % (key, fixed))
        values[key] = fixed
    return values, warnings


def cmt_type_for(source_kind) -> str:
    """source_kind -> comments.cmt 的结构化注释类型（写进 manifest）。"""
    kind = normalise_source_kind(source_kind)
    return MIUVIG_PACKAGE if kind == "metagenome" else GAD_CMT_TYPE


#: Genome-Assembly-Data 注释能识别的 file_level 键（其余只警告）
GAD_FILE_KEYS = (
    "source_kind", "assembly_method", "assembly_version", "assembly_parameters",
    "assembly_params", "assembly_software", "seq_meth",
    "sequencing_technology", "annotation_provider", "annotation_software",
    "annotation_software_name", "annotation_software_version",
    "annotation_version", "annotation_software_parameters",
    "annotation_parameters", "genome_coverage",
    # 通用键：apply_edits / build_package 会带进来，不属于 cmt 字段
    "genome_type", "project_name", "structured_comment_prefix",
    # submission 级字段（写 template.sbt，不进 comments.cmt）
    "pub_status", "ref_title", "ref_journal", "ref_year", "doi",
    "submitter_phone", "hold_until",
)


def _gad_values(file_level: dict = None) -> tuple:
    """Genome-Assembly-Data 字段值 -> (dict, warnings)。

    字段口径参考 Cenote-Taker3 ``make_sequin_cmts.py``；值的格式以本机
    table2asn 校验规则为准（模块 docstring 有实测结论）。
    """
    file_level = dict(file_level or {})
    warnings = []

    # Assembly Method：table2asn 只接受 "<name> v. <version>[ 参数]"
    method = _clean(file_level.get("assembly_method"))
    version = _clean(file_level.get("assembly_version"))
    params = _clean(file_level.get("assembly_parameters")
                    or file_level.get("assembly_params"))
    triplet = _clean(file_level.get("assembly_software"))
    if not method and triplet:
        parts = [p.strip() for p in triplet.split(";")]
        method = parts[0] if parts else ""
        if len(parts) > 1 and not version:
            version = parts[1]
        if len(parts) > 2 and not params:
            params = parts[2]
    if not method:
        assembly_method = GAD_ASSEMBLY_PLACEHOLDER
        warnings.append("comments.cmt 的 Assembly Method 未提供，使用占位 %r"
                        "（提交前替换）" % GAD_ASSEMBLY_PLACEHOLDER)
    elif " v. " in method:
        assembly_method = method  # rebuild 回读值：已是格式化结果，原样保留
    else:
        if not version or version == "not_provided":
            warnings.append("comments.cmt 的 Assembly Method 版本未知，写成 "
                            "'%s v. unknown'（提交前替换）" % method)
            version = "unknown"
        assembly_method = "%s v. %s" % (method, version)
    if params and params not in ("default parameters", "not_provided"):
        assembly_method = "%s %s" % (assembly_method, params)

    seq_tech = _clean(file_level.get("seq_meth")
                      or file_level.get("sequencing_technology"))
    if not seq_tech:
        seq_tech = GAD_SEQ_TECH_PLACEHOLDER
        warnings.append("comments.cmt 的 Sequencing Technology 未提供，使用占位"
                        " %r" % GAD_SEQ_TECH_PLACEHOLDER)

    provider = (_clean(file_level.get("annotation_provider"))
                or GAD_ANNOTATION_PROVIDER_DEFAULT)
    software = _clean(file_level.get("annotation_software"))
    if not software:
        name = (_clean(file_level.get("annotation_software_name"))
                or "plant_virus_db_pipeline orfann")
        ann_version = (_clean(file_level.get("annotation_software_version"))
                       or _clean(file_level.get("annotation_version"))
                       or "not_provided")
        ann_params = (_clean(file_level.get("annotation_software_parameters"))
                      or _clean(file_level.get("annotation_parameters"))
                      or "default parameters")
        software = "%s;%s;%s" % (name, ann_version, ann_params)
        if ann_version == "not_provided":
            warnings.append("comments.cmt 的 Annotation Software 版本为占位 "
                            "not_provided（提交前替换）")

    coverage = _clean(file_level.get("genome_coverage"))
    if coverage and re.fullmatch(r"\d+(?:\.\d+)?", coverage):
        coverage += "x"  # Cenote-Taker3 的 "45.2x" 口径

    return {
        "source_kind": DEFAULT_SOURCE_KIND,
        "assembly_method": assembly_method,
        "sequencing_technology": seq_tech,
        "annotation_provider": provider,
        "annotation_software": software,
        "genome_coverage": coverage,
    }, warnings


def _write_gad_cmt(file_level: dict = None) -> tuple:
    """Genome-Assembly-Data + Genome-Annotation-Data 的 key/value cmt。

    本机 table2asn 实测（见模块 docstring）：
    ``Annotation Software`` 不能放进 Genome-Assembly-Data，必须放到
    Genome-Annotation-Data（该块要求 ``Annotation Provider``）。
    """
    file_level = dict(file_level or {})
    values, warnings = _gad_values(file_level)
    rows = [("StructuredCommentPrefix", GAD_PREFIX),
            ("Assembly Method", values["assembly_method"])]
    if values["genome_coverage"]:
        rows.append(("Genome Coverage", values["genome_coverage"]))
    rows += [("Sequencing Technology", values["sequencing_technology"]),
             ("StructuredCommentSuffix", GAD_SUFFIX),
             ("StructuredCommentPrefix", GAD_ANNOTATION_PREFIX),
             ("Annotation Provider", values["annotation_provider"]),
             ("Annotation Software", values["annotation_software"]),
             ("StructuredCommentSuffix", GAD_ANNOTATION_SUFFIX)]
    lines, dropped = [], []
    for key, value in rows:
        raw = _clean(value)
        val = _ascii(raw)
        if raw != val:
            dropped.append("%s=%r" % (key, raw))
        lines.append("%s\t%s" % (key, val))
    if dropped:
        warnings.append("comments.cmt 含非 ASCII 字符（table2asn 只接受 ASCII），"
                        "已移除: %s" % "; ".join(sorted(set(dropped))))
    ignored = [k for k in file_level if k not in GAD_FILE_KEYS]
    if ignored:
        warnings.append("comments.cmt（Genome-Assembly-Data）忽略未映射的 "
                        "file_level 键: %s" % ", ".join(sorted(ignored)))
    return "\n".join(lines) + "\n", _uniq(warnings)


def write_cmt(meta_rows: list, file_level: dict = None) -> tuple:
    """comments.cmt + warnings；按 ``source_kind`` 分型。

    * ``source_kind=isolate``（默认）→ Genome-Assembly-Data +
      Genome-Annotation-Data（两段 key/value）
    * ``source_kind=metagenome`` → MIUVIG:5.0-Data 表格（旧行为不变）
    """
    file_level = dict(file_level or {})
    if normalise_source_kind(file_level.get("source_kind")) == "metagenome":
        return _write_miuvig_cmt(meta_rows, file_level)
    return _write_gad_cmt(file_level)


def _file_level_snapshot(file_level: dict = None) -> dict:
    """写进 ``package.json`` 的 file_level 快照（rebuild 用它打底）。"""
    level = dict(file_level or {})
    if normalise_source_kind(level.get("source_kind")) == "metagenome":
        return _cmt_values(level)[0]
    values, _w = _gad_values(level)
    return {
        "source_kind": DEFAULT_SOURCE_KIND,
        "assembly_method": values["assembly_method"],
        "seq_meth": values["sequencing_technology"],
        "annotation_provider": values["annotation_provider"],
        "annotation_software": values["annotation_software"],
        "genome_coverage": values["genome_coverage"],
    }


def _write_miuvig_cmt(meta_rows: list, file_level: dict = None) -> tuple:
    """comments.cmt（MIUVIG 结构化注释）+ warnings。

    行级字段: collection_date / geo_loc_name / lat_lon；
    文件级软件字段统一为 ``软件;版本;参数`` 三段。
    ``file_level`` 可直接给 MIUVIG 字段，也可给
    ``sequencing_technology`` / ``assembly_method`` / ``assembly_version`` /
    ``assembly_parameters`` 这类便捷键。
    """
    file_level = dict(file_level or {})
    values, warnings = _cmt_values(file_level)
    prefix = (_clean(file_level.get("structured_comment_prefix"))
              or MIUVIG_PACKAGE)
    columns = ["Sequence_ID", "StructuredCommentPrefix"]
    columns += list(CMT_FILE_FIELDS) + list(CMT_ROW_FIELDS)
    lines = ["\t".join(columns)]
    known = set(CMT_FILE_FIELDS) | set(CMT_ROW_FIELDS)
    dropped = []
    for row in meta_rows or []:
        seqid = sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        cells = [seqid, prefix]
        for key in CMT_FILE_FIELDS:
            raw = _clean(values.get(key))
            val = _ascii(raw)
            if raw != val:
                dropped.append("%s=%r" % (key, raw))
            cells.append(val)
        for key in CMT_ROW_FIELDS:
            raw = _clean(row.get(key))
            val = _ascii(raw)
            if raw != val:
                dropped.append("%s=%r" % (key, raw))
            cells.append(val)
        lines.append("\t".join(cells))
    if dropped:
        warnings.append("comments.cmt 含非 ASCII 字符（table2asn 只接受 ASCII），"
                        "已移除: %s" % "; ".join(sorted(set(dropped))))
    ignored = [k for k in file_level if k not in known and k not in (
        "sequencing_technology", "assembly_method", "assembly_version",
        "assembly_parameters", "assembly_params", "genome_type",
        "structured_comment_prefix", "source_kind")]
    if ignored:
        warnings.append("comments.cmt 忽略未映射的 file_level 键: %s"
                        % ", ".join(sorted(ignored)))
    return "\n".join(lines) + "\n", _uniq(warnings)


def make_bankit_table(meta_rows: list, cds_stats: dict) -> str:
    """BankIt 元数据表（列名固定）。

    新增 BioProject / BioSample / SRA / Isolation Source / Topology（插在
    Note 前，旧列顺序不动）。
    """
    cds_stats = cds_stats or {}
    header = ["Sequence ID", "Organism", "Molecule", "Isolate", "Strain",
              "Host", "Collection Date", "Country", "Geo Location",
              "Lat-Lon", "BioProject", "BioSample", "SRA", "Isolation Source",
              "Topology", "Note", "CDS Count", "Total CDS Length"]
    lines = ["\t".join(header)]
    for row in meta_rows or []:
        seqid = sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        n_cds, total = cds_stats.get(seqid, (0, 0))
        lines.append("\t".join([
            _clean(seqid), _clean(row.get("organism")),
            _clean(row.get("mol_type")), _clean(row.get("isolate")),
            _clean(row.get("strain")), _clean(row.get("host")),
            _clean(row.get("collection_date")), _clean(row.get("country")),
            _clean(row.get("geo_loc_name")), _clean(row.get("lat_lon")),
            _clean(row.get("bio_project")), _clean(row.get("bio_sample")),
            _clean(row.get("sra")), _clean(row.get("isolation_source")),
            _clean(row.get("topology")),
            _clean(row.get("note")), str(n_cds), str(total),
        ]))
    return "\n".join(lines) + "\n"


def write_source_src(meta_rows: list, genomes: dict) -> str:
    """source.src：序列清单 + organism 摘要（给人看，不是 NCBI 输入）。"""
    header = ["Sequence_ID", "Organism", "Isolate", "Strain", "Length_nt",
              "Mol_type", "Collection_date", "Country", "geo_loc_name",
              "Lat_Lon", "Host", "Note"]
    lines = ["\t".join(header)]
    lengths = {sanitize_seqid(k): len(v or "") for k, v in (genomes or {}).items()}
    for row in meta_rows or []:
        seqid = sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        lines.append("\t".join([
            _clean(seqid), _clean(row.get("organism")),
            _clean(row.get("isolate")), _clean(row.get("strain")),
            str(lengths.get(seqid, 0)), _clean(row.get("mol_type")),
            _clean(row.get("collection_date")), _clean(row.get("country")),
            _clean(row.get("geo_loc_name")), _clean(row.get("lat_lon")),
            _clean(row.get("host")), _clean(row.get("note")),
        ]))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# table2asn
# ---------------------------------------------------------------------------
def _resolve_t2a(t2a_bin) -> tuple:
    """返回 (可执行文件, 目录) 或 (None, None)。"""
    if not t2a_bin:
        return None, None
    p = str(t2a_bin).strip().strip('"')
    if os.path.isdir(p):
        for name in ("table2asn.exe", "table2asn", "linux64.table2asn"):
            cand = os.path.join(p, name)
            if os.path.isfile(cand):
                return cand, os.path.dirname(os.path.abspath(cand))
        return None, None
    if os.path.isfile(p):
        return p, os.path.dirname(os.path.abspath(p))
    return None, None


def _path_is_ascii(path) -> bool:
    """True when *path* can be passed safely to table2asn (ASCII only).

    参考 Windows 构建的 table2asn 在输入/输出路径含中文（非 ASCII）时会直接
    以 rc=3 退出且不产出 .sqn/.val；因此非 ASCII 包目录需要先落到 ASCII
    临时目录执行，再原子拷回包目录。
    """
    try:
        return str(path).isascii()
    except Exception:  # pragma: no cover - 防御
        return False


def _make_ascii_stage_dir(prefix: str = "ncbisub_t2a_") -> str:
    """Create a temporary directory whose absolute path is ASCII-only."""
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
        if not raw or not _path_is_ascii(raw):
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
        if _path_is_ascii(stage):
            return stage
        shutil.rmtree(stage, ignore_errors=True)
    raise BuildError(
        "找不到纯 ASCII 的临时目录，无法在非 ASCII 路径下调用 table2asn")


def _atomic_copy_file(src: str, dst: str) -> None:
    """Copy *src* onto *dst* via a same-directory temp file + os.replace."""
    parent = os.path.dirname(os.path.abspath(dst))
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, ".t2a_copy_%s.tmp" % secrets.token_hex(4))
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


def run_table2asn(pkg_dir: str, t2a_bin: str, date_str: str = None) -> tuple:
    """在 pkg_dir 上跑 table2asn（直连，不传 ``-l``）。

    cwd 固定为 table2asn 所在目录（Windows 构建依赖同目录 DLL）。
    ``date_str`` 仅为向后兼容保留，不再使用：参考构建的 ``-l`` 是 linkage
    evidence 而不是日期，本模块直接不传该参数、也不自动重试。
    存在 ``comments.cmt`` 时用 ``-w`` 一并提交（MIUVIG 结构化注释）。
    返回 (rc, 输出尾部, val 路径或 None)。
    """
    t2a, bindir = _resolve_t2a(t2a_bin)
    if not t2a:
        raise BuildError("table2asn 不存在: %r" % (t2a_bin,))
    pkg_dir = os.path.abspath(pkg_dir)
    prefix = os.path.basename(pkg_dir.rstrip("\\/")) or "submission"
    sqn = os.path.join(pkg_dir, prefix + ".sqn")
    val = os.path.join(pkg_dir, prefix + ".val")
    for stale in (sqn, val):
        try:
            if os.path.isfile(stale):
                os.remove(stale)
        except OSError:
            pass

    notes = []
    # 多条序列的 FASTA 必须显式 -a s（FASTA set）；否则该 table2asn 返回 rc=2
    # 并输出 "contains multiple sequences"，但 .sqn 仍会生成。
    seq_count = 0
    try:
        with open(os.path.join(pkg_dir, "sequences.fsa"), "r",
                  encoding="utf-8", errors="replace") as fh:
            seq_count = sum(1 for line in fh if line.startswith(">"))
    except OSError:
        seq_count = 0
    multi_flag = ["-a", "s"] if seq_count > 1 else []
    if multi_flag:
        notes.append("[ncbisub] sequences.fsa 有 %d 条序列，已加 '-a s'"
                     "（FASTA set）；该 table2asn 对多条 FASTA 不加此参数"
                     "会返回 rc=2。" % seq_count)

    # table2asn 对含非 ASCII（中文）的手工路径返回 rc=3 且不产出结果：
    # 在纯 ASCII 临时目录里用相同文件名执行，再把产物原子拷回包目录。
    stage_dir = None
    run_dir = pkg_dir
    run_prefix = prefix
    if not _path_is_ascii(pkg_dir):
        try:
            stage_dir = _make_ascii_stage_dir()
            for name in ("template.sbt", "sequences.fsa", "featuretable.tbl"):
                src = os.path.join(pkg_dir, name)
                if not os.path.isfile(src):
                    raise BuildError("缺少必需输入: %s" % src)
                shutil.copyfile(src, os.path.join(stage_dir, name))
            cmt_src = os.path.join(pkg_dir, "comments.cmt")
            if os.path.isfile(cmt_src):
                shutil.copyfile(cmt_src, os.path.join(stage_dir, "comments.cmt"))
            run_dir = stage_dir
            if not _path_is_ascii(prefix):
                run_prefix = "submission"
        except Exception as exc:
            if stage_dir:
                shutil.rmtree(stage_dir, ignore_errors=True)
            return 1, "table2asn 准备 ASCII 临时目录失败: %s" % exc, None

    try:
        base_cmd = [
            t2a,
            "-t", os.path.join(run_dir, "template.sbt"),
            "-i", os.path.join(run_dir, "sequences.fsa"),
            "-f", os.path.join(run_dir, "featuretable.tbl"),
            "-o", os.path.join(run_dir, run_prefix + ".sqn"),
            "-V", "v",
        ]
        cmt = os.path.join(run_dir, "comments.cmt")
        if os.path.isfile(cmt):
            base_cmd += ["-w", cmt]
        cmd = base_cmd + multi_flag
        try:
            proc = subprocess.run(cmd, cwd=bindir, capture_output=True,
                                  text=True, encoding="utf-8",
                                  errors="replace", timeout=600)
            out = (proc.stdout or "") + (proc.stderr or "")
            rc = proc.returncode
        except (OSError, subprocess.SubprocessError) as exc:
            return 1, "table2asn 启动失败: %s" % exc, None

        if stage_dir is not None:
            try:
                for name in os.listdir(stage_dir):
                    if not name.startswith(run_prefix + "."):
                        continue
                    srcf = os.path.join(stage_dir, name)
                    if not os.path.isfile(srcf):
                        continue
                    dst_name = prefix + name[len(run_prefix):]
                    _atomic_copy_file(srcf, os.path.join(pkg_dir, dst_name))
            except OSError as exc:
                return 1, "table2asn 产物拷回包目录失败: %s" % exc, None
    finally:
        if stage_dir is not None:
            shutil.rmtree(stage_dir, ignore_errors=True)

    tail = ("\n".join(notes) + "\n" + out).strip()
    if len(tail) > 6000:
        tail = tail[-6000:]
    val_path = val if os.path.isfile(val) else None
    return rc, tail, val_path


def parse_val(val_path: str) -> dict:
    """收集 .val 里的 ERROR / WARNING 行。"""
    if not val_path or not os.path.isfile(val_path):
        return {"errors": [], "warnings": []}
    errors, warns = [], []
    try:
        with open(val_path, "r", encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                m = re.match(r"^(Error|ERROR|Critical|CRITICAL|Fatal|FATAL)\b",
                             line)
                if m:
                    errors.append(line)
                    continue
                if re.match(r"^(Warning|WARNING)\b", line):
                    warns.append(line)
    except OSError as exc:
        return {"errors": ["无法读取 %s: %s" % (val_path, exc)], "warnings": []}
    return {"errors": errors, "warnings": warns}


# ---------------------------------------------------------------------------
# 包回读 / 编辑 / 重建（特性 2）
# ---------------------------------------------------------------------------
_FSA_QUAL_RE = re.compile(r"\[([A-Za-z_][A-Za-z0-9_.-]*)=([^\]]*)\]")

#: 包内逐序列字段在 defline 里的映射：(qualifier 写法, row 字段)
#: 大小写照抄 Cenote-Taker3 的实证写法；``gcode`` 是文件级的
#: transl_table，回读时不落进 row（由 manifest 的 transl_table 承载）。
_DEFLINE_QUALIFIERS = (
    ("organism", "organism"),
    ("isolate", "isolate"),
    ("strain", "strain"),
    ("mol_type", "mol_type"),
    ("host", "host"),
    ("country", "country"),
    ("collection_date", "collection_date"),
    ("Bioproject", "bio_project"),
    ("Biosample", "bio_sample"),
    ("SRA", "sra"),
    ("isolation_source", "isolation_source"),
    ("topology", "topology"),
    ("note", "note"),
)


def _read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        return fh.read()


def parse_fsa_deflines(path: str) -> dict:
    """FASTA defline -> ``{seqid: {qualifier: value}}``。

    解析 ``>seqid [k=v] [k=v]`` 语法；值可以包含空格（直到下一个 ``]``）。
    无 qualifier 的序列返回空 dict。重复 seqid 保留最后一条。
    """
    out = {}
    for line in _read_text(path).splitlines():
        if not line.startswith(">"):
            continue
        header = line[1:].strip()
        if not header:
            continue
        parts = header.split(None, 1)
        seqid = parts[0]
        desc = parts[1] if len(parts) > 1 else ""
        quals = {}
        for m in _FSA_QUAL_RE.finditer(desc):
            quals[m.group(1)] = m.group(2).strip()
        out[seqid] = quals
    return out


def parse_source_src(path: str) -> list:
    """source.src（TSV）-> 行 dict 列表；短行补空，保留 ``_line``。"""
    header, rows = parse_tsv_text(_read_text(path),
                                   os.path.basename(str(path)) or str(path))
    return rows


def parse_edit_table(text: str, source: str = "<csv>") -> tuple:
    """编辑上传的 CSV/TSV -> (rows, warnings)。

    自动按首行是否含 tab 选择分隔符；表头兼容 metadata TSV 与 BankIt 列名
    （``Sequence ID`` / ``Collection Date`` / ``Geo Location`` / ``Lat-Lon`` /
    ``Molecule`` / ``Bioproject`` / ``Biosample`` 等）。
    必需列 ``sequence_name``（或等价别名）。
    """
    lines = [ln for ln in str(text or "").splitlines() if ln.strip()]
    if not lines:
        raise BuildError("%s: 空文件" % source)
    first = lines[0].lstrip("\ufeff")
    delim = "\t" if "\t" in first else ","
    reader = csv.reader(lines, delimiter=delim)
    try:
        header = next(reader)
    except StopIteration:  # pragma: no cover - 上面已判空
        raise BuildError("%s: 表头为空" % source)
    header = [_clean(h) for h in header]
    aliases = {
        "sequence_name": "sequence_name", "sequence_id": "sequence_name",
        "seqid": "sequence_name", "sequence": "sequence_name",
        "organism": "organism", "isolate": "isolate", "strain": "strain",
        "mol_type": "mol_type", "molecule": "mol_type",
        "host": "host", "collection_date": "collection_date",
        "collectiondate": "collection_date", "country": "country",
        "geo_loc_name": "geo_loc_name", "geolocation": "geo_loc_name",
        "geo_location": "geo_loc_name", "lat_lon": "lat_lon",
        "latlon": "lat_lon", "note": "note",
        "bio_project": "bio_project", "bioproject": "bio_project",
        "bio_sample": "bio_sample", "biosample": "bio_sample",
        "sra": "sra", "segment": "segment",
        "isolation_source": "isolation_source", "topology": "topology",
        "metagenomic": "metagenomic",
        "metagenome_source": "metagenome_source",
    }
    colmap = {}
    for idx, name in enumerate(header):
        key = re.sub(r"[\s\-]+", "_", name.strip().lower())
        canon = aliases.get(key)
        if canon and canon not in colmap:
            colmap[canon] = idx
    if "sequence_name" not in colmap:
        raise BuildError(
            "%s: 表头缺少 sequence_name / Sequence ID（实际表头: %s）"
            % (source, ", ".join(h for h in header if h) or "(空)"))
    warnings = []
    unknown = [h for i, h in enumerate(header)
               if h and i not in set(colmap.values())]
    if unknown:
        warnings.append("%s: 忽略未知列: %s" % (source, ", ".join(unknown)))

    rows = []
    for lineno, fields in enumerate(reader, 2):
        if not any(_clean(f) for f in fields):
            continue
        row = {}
        for canon, idx in colmap.items():
            row[canon] = _clean(fields[idx]) if idx < len(fields) else ""
        row["_line"] = lineno
        rows.append(row)
    if not rows:
        raise BuildError("%s: 没有数据行" % source)
    return rows, warnings


def _load_manifest(pkg_dir: str) -> dict:
    path = os.path.join(str(pkg_dir), "package.json")
    if not os.path.isfile(path):
        raise BuildError("包里没有 package.json: %s" % path)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise BuildError("无法读取 package.json: %s" % exc) from exc
    if not isinstance(data, dict):
        raise BuildError("package.json 结构不是对象: %s" % path)
    return data


def _parse_cmt_file_level(path: str) -> dict:
    """comments.cmt 的文件级字段；缺文件返回空 dict。

    两种格式都能读：

    * MIUVIG 表格（首列 ``Sequence_ID``）→ :data:`CMT_FILE_FIELDS`
    * Genome-Assembly-Data / Genome-Annotation-Data 的 key/value → 还原成
      ``assembly_method`` / ``seq_meth`` / ``annotation_software`` 等
      file_level 键（rebuild 打底用）。
    """
    if not path or not os.path.isfile(path):
        return {}
    lines = [ln for ln in _read_text(path).splitlines() if ln.strip()]
    if len(lines) < 2:
        return {}
    header = lines[0].split("\t")
    if header and _clean(header[0]) == "Sequence_ID":
        cells = lines[1].split("\t")
        row = dict(zip(header, cells))
        return {key: _clean(row.get(key)) for key in CMT_FILE_FIELDS
                if _clean(row.get(key))}

    kv = {}
    for line in lines:
        parts = line.split("\t", 1)
        if len(parts) == 2:
            kv[_clean(parts[0])] = _clean(parts[1])
    out = {}
    asm = kv.get("Assembly Method")
    if asm:
        out["assembly_method"] = asm
        m = re.search(r"\bv\.\s*(\S+)", asm)
        if m and m.group(1) != "unknown":
            out["assembly_version"] = m.group(1)
    for qual, key in (("Sequencing Technology", "seq_meth"),
                      ("Annotation Provider", "annotation_provider"),
                      ("Annotation Software", "annotation_software"),
                      ("Genome Coverage", "genome_coverage")):
        if kv.get(qual):
            out[key] = kv[qual]
    return out


def _cmt_source_kind(pkg_dir: str):
    """从现包 comments.cmt 猜 source_kind（旧包 manifest 没有该字段时用）。"""
    path = os.path.join(str(pkg_dir), "comments.cmt")
    if not os.path.isfile(path):
        return None
    for line in _read_text(path).splitlines():
        if not line.strip():
            continue
        if line.split("\t", 1)[0].strip() == "Sequence_ID":
            return "metagenome"
        if "Genome-Assembly-Data-START" in line:
            return "isolate"
        break
    return None


def _parse_sbt_file(path: str) -> dict:
    """从 template.sbt 尽量还原联系人与标题（旧包没有 submission_fields 时）。

    同时回读 4 个新 file-level 字段：
    * ``submitter_phone``：Contact-info 的 ``phone "..."``
    * ``hold_until``：``reldate str "YYYY-MM-DD"``（或 ``reldate std { ... }``）
    * ``pub_status``：``Citation Status:...`` 标记（旧包按 pub 块推断）
    * ``ref_title`` / ``ref_journal`` / ``ref_year`` / ``doi``：pub/gen 块

    ``package_file_level`` 优先用 package.json，旧包才回落到这里。
    """
    if not path or not os.path.isfile(path):
        return {}
    text = _read_text(path)
    out = {}
    emails = re.findall(r'email\s+"([^"]*)"', text)
    if emails:
        out["submitter_email"] = _clean(emails[0])
    titles = re.findall(r'\btitle\s+"([^"]*)"', text)
    if titles:
        out["project_name"] = _clean(titles[-1])
    affils = re.findall(r'\baffil\s+"([^"]*)"', text)
    if affils:
        out["affiliation"] = _clean(affils[0])
    block = re.search(r"name\s+name\s*\{(.*?)\}", text, re.S)
    if block:
        last = re.search(r'last\s+"([^"]*)"', block.group(1))
        first = re.search(r'first\s+"([^"]*)"', block.group(1))
        if last:
            name = last.group(1).strip()
            if first and first.group(1).strip():
                name = "%s, %s" % (name, first.group(1).strip())
            out["submitter_name"] = _clean(name)

    # Contact-info.phone（外层 contact 块；作者块里也可能有 phone 字段，
    # 取第一个即可，本模块只写外层）。
    phones = re.findall(r'^\s*phone\s+"([^"]*)"', text, re.M)
    if phones:
        out["submitter_phone"] = _clean(phones[0])

    # reldate：str 或 std 两种 Date 文本写法
    hold = re.search(r'\breldate\s+str\s+"([^"]+)"', text)
    if hold:
        out["hold_until"] = _clean(hold.group(1))
    else:
        std = re.search(
            r"\breldate\s+std\s*\{\s*year\s+(\d{4})"
            r"(?:,\s*month\s+(\d{1,2}))?(?:,\s*day\s+(\d{1,2}))?",
            text, re.S)
        if std:
            out["hold_until"] = "%04d-%02d-%02d" % (
                int(std.group(1)), int(std.group(2) or 1),
                int(std.group(3) or 1))

    # Citation Status 标记（本模块写死；旧包没有）
    marker = re.search(r'data\s+str\s+"Citation Status:([^"]*)"', text)
    if marker:
        label = _clean(marker.group(1)).lower()
        for key, value in PUB_STATUS_LABELS.items():
            if label == value.lower():
                out["pub_status"] = key
                break
        else:
            if label.replace("-", "_").replace(" ", "_") in PUB_STATUSES:
                out["pub_status"] = label.replace("-", "_").replace(" ", "_")

    # pub/gen 块：只取 Seqdesc ::= pub 到下一个 Seqdesc 之间，避免作者 name
    # 里的 title "" 干扰。
    pub = re.search(r"Seqdesc\s*::=\s*pub\s*\{(.*?)(?=\nSeqdesc\s*::=|\Z)",
                    text, re.S)
    if pub:
        body = pub.group(1)
        cit = re.search(r'^\s*cit\s+"([^"]*)"', body, re.M)
        if "pub_status" not in out:
            out["pub_status"] = (
                "unpublished" if cit and _clean(cit.group(1)).lower()
                == "unpublished" else "published")
        journal = re.search(r'journal\s*\{\s*name\s+"([^"]*)"', body, re.S)
        if journal:
            out["ref_journal"] = _clean(journal.group(1))
        year = re.search(r"date\s+std\s*\{\s*year\s+(\d{4})", body, re.S)
        if not year:
            year = re.search(r'date\s+str\s+"(\d{4})', body)
        if year:
            out["ref_year"] = year.group(1)
        # pub/gen 的 title 缩进 6 空格；作者 name 的 title 缩进更深。
        pub_titles = re.findall(r'^\s{6}title\s+"([^"]*)"', body, re.M)
        if pub_titles:
            value = _clean(pub_titles[-1])
            doi = re.search(r"\.\s*doi:\s*(\S+)\s*$", value, re.I)
            if doi:
                out["doi"] = _clean(doi.group(1))
                value = value[:doi.start()].strip()
            if value:
                out["ref_title"] = value
    return out


def package_file_level(pkg_dir: str) -> dict:
    """当前包的文件级字段：submission（姓名/邮箱/单位/作者/项目）+ MIUVIG。

    优先 package.json 的 ``submission_fields``；旧包回退解析 template.sbt。
    返回扁平 dict，可直接交给 :func:`apply_edits`。
    """
    manifest = _load_manifest(pkg_dir)
    sub = manifest.get("submission_fields") or {}
    out = {}
    out.update(_parse_cmt_file_level(
        os.path.join(str(pkg_dir), "comments.cmt")))
    sbt = _parse_sbt_file(os.path.join(str(pkg_dir), "template.sbt"))
    for key in ("project_name", "submitter_name", "submitter_email",
                "affiliation"):
        val = _clean(sub.get(key) or manifest.get(key) or sbt.get(key))
        if val:
            out[key] = val
    for key in CITATION_FILE_KEYS + SUBMISSION_EXTRA_KEYS:
        val = _clean(sub.get(key) or manifest.get(key) or sbt.get(key))
        if val:
            out[key] = val
    out.setdefault("pub_status", DEFAULT_PUB_STATUS)
    authors = sub.get("authors")
    if authors is None:
        authors = manifest.get("authors")
    if authors is None and sbt.get("submitter_name"):
        authors = [sbt["submitter_name"]]
    out["authors"] = _authors_list(authors or [])
    out.setdefault("genome_type", manifest.get("genome_type") or "RNA")
    out.setdefault("source_kind",
                   manifest.get("source_kind")
                   or _cmt_source_kind(pkg_dir) or DEFAULT_SOURCE_KIND)
    return out


def rows_from_package(pkg_dir: str) -> list:
    """从 sequences.fsa defline + package.json 还原元数据行（按 fsa 顺序）。"""
    pkg_dir = os.path.abspath(str(pkg_dir))
    fsa = os.path.join(pkg_dir, "sequences.fsa")
    if not os.path.isfile(fsa):
        raise BuildError("包里没有 sequences.fsa: %s" % fsa)
    manifest = _load_manifest(pkg_dir)
    meta_by = {}
    for row in manifest.get("metadata") or []:
        seqid = sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        if seqid and seqid not in meta_by:
            meta_by[seqid] = row
    quals = parse_fsa_deflines(fsa)
    records = parse_fasta(_read_text(fsa), os.path.basename(fsa))
    rows = []
    for name, _desc, _seq in records:
        seqid = sanitize_seqid(name)
        base = meta_by.get(seqid) or {}
        row = {"seqid": seqid}
        for field in SEQUENCE_FIELDS:
            row[field] = _clean(base.get(field))
        row["sequence_name"] = _clean(base.get("sequence_name")) or name
        q = quals.get(name) or {}
        for qual, field in _DEFLINE_QUALIFIERS:
            if q.get(qual):
                row[field] = q[qual]
        rows.append(row)
    if not rows:
        raise BuildError("sequences.fsa 没有序列: %s" % fsa)
    return rows


def _normalise_edit_rows(rows, genome_type: str) -> tuple:
    """校验编辑行：sequence_name 必需且唯一；补齐 seqid / mol_type。"""
    genome_type = _normalise_genome_type(genome_type)
    warnings, out, seen = [], [], {}
    for i, raw in enumerate(rows or [], 1):
        row = dict(raw or {})
        name = _clean(row.get("sequence_name") or row.get("seqid"))
        seqid = sanitize_seqid(row.get("seqid") or name)
        if not name and not seqid:
            raise BuildError("编辑行 %d 缺少 sequence_name" % i)
        if seqid in seen:
            raise BuildError(
                "编辑行 %d 的 sequence_name %r 与第 %d 行重复（sanitize 后 %r）"
                % (i, name or seqid, seen[seqid], seqid))
        seen[seqid] = i
        out_row = {"seqid": seqid, "sequence_name": name or seqid}
        for field in SEQUENCE_FIELDS:
            if field == "sequence_name":
                continue
            out_row[field] = _clean(row.get(field))
        if not out_row["organism"]:
            warnings.append("序列 %s 的 organism 为空" % seqid)
        if not out_row["mol_type"]:
            out_row["mol_type"] = MOL_TYPE[genome_type]
        out.append(out_row)
    if not out:
        raise BuildError("编辑后没有任何数据行")
    return out, warnings


def _fmt_names(names, limit: int = 8) -> str:
    names = list(names)
    shown = ", ".join(names[:limit]) or "(无)"
    if len(names) > limit:
        shown += " ...(+%d)" % (len(names) - limit)
    return shown


def check_edits_completeness(pkg_dir: str, new_rows) -> set:
    """编辑后的 sequence_name 集合必须与现包完全一致（sync_sqn_from_csv 口径）。

    不一致时抛 :class:`BuildError`，消息里带缺失/多余的具体 ID。
    """
    pkg_dir = os.path.abspath(str(pkg_dir))
    existing = set(parse_fsa_deflines(
        os.path.join(pkg_dir, "sequences.fsa")).keys())
    if not existing:
        raise BuildError("现包 sequences.fsa 没有可识别的 defline")
    new = set()
    dups = []
    for row in list(new_rows or []):
        if not isinstance(row, dict):
            raise BuildError("编辑行必须是对象（收到 %r）" % type(row).__name__)
        seqid = sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        if not seqid:
            raise BuildError("编辑行缺少 sequence_name")
        if seqid in new:
            dups.append(seqid)
        new.add(seqid)
    if dups:
        raise BuildError("编辑后的 sequence_name 重复: %s"
                         % _fmt_names(sorted(set(dups))))
    missing = sorted(existing - new)
    extra = sorted(new - existing)
    if missing or extra:
        raise BuildError(
            "编辑后的 sequence_name 集合与现包不一致：缺失 %d 条 [%s]；"
            "多余 %d 条 [%s]（现包 %d 条）"
            % (len(missing), _fmt_names(missing), len(extra),
               _fmt_names(extra), len(existing)))
    return existing


def _changed_row_count(old_rows, new_rows) -> int:
    old = {sanitize_seqid(r.get("seqid") or r.get("sequence_name")): r
           for r in old_rows or []}
    changed = 0
    for row in new_rows or []:
        seqid = sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        prev = old.get(seqid) or {}
        if any(_clean(prev.get(f)) != _clean(row.get(f))
               for f in SEQUENCE_FIELDS):
            changed += 1
    return changed


def apply_edits(pkg_dir: str, rows, file_level: dict = None,
                mode: str = "form") -> dict:
    """用编辑后的 rows/file_level 重写包并重跑生成引擎（featuretable.tbl 不动）。

    重写：sequences.fsa（defline qualifiers）、source.src、
    bankit_metadata.tsv、template.sbt（姓名/单位/作者/项目）、comments.cmt；
    ``featuretable.tbl`` 保持不变（CDS 无变化），因此 CDS 统计也复用原表。
    返回新 val 分级、revision 计数与 warning。
    """
    pkg_dir = os.path.abspath(str(pkg_dir))
    manifest = _load_manifest(pkg_dir)
    rows = list(rows or [])
    check_edits_completeness(pkg_dir, rows)
    genome_type = _normalise_genome_type(
        (file_level or {}).get("genome_type") or manifest.get("genome_type")
        or DEFAULT_GENOME_TYPE)
    # source_kind 默认沿用现包（revision 不改变 cmt 类型）；旧包没有该字段时
    # 从 comments.cmt 的格式反推。
    source_kind = normalise_source_kind(
        (file_level or {}).get("source_kind")
        or manifest.get("source_kind")
        or _cmt_source_kind(pkg_dir)
        or DEFAULT_SOURCE_KIND)
    try:
        transl_table = int(manifest.get("transl_table")
                           or DEFAULT_TRANSL_TABLE)
    except (TypeError, ValueError):
        transl_table = DEFAULT_TRANSL_TABLE

    old_rows = rows_from_package(pkg_dir)
    # 部分编辑：行里没出现的字段沿用现包值；显式给空串才会清空。
    old_by = {sanitize_seqid(r.get("seqid") or r.get("sequence_name")): r
              for r in old_rows}
    merged_rows = []
    for raw in rows:
        seqid = sanitize_seqid(raw.get("seqid") or raw.get("sequence_name"))
        base = old_by.get(seqid)
        if base is None:
            merged_rows.append(raw)
            continue
        merged = dict(base)
        for field in SEQUENCE_FIELDS:
            if field in raw:
                merged[field] = raw[field]
        merged["seqid"] = seqid
        merged_rows.append(merged)
    new_rows, warnings = _normalise_edit_rows(merged_rows, genome_type)

    fsa_path = os.path.join(pkg_dir, "sequences.fsa")
    records = parse_fasta(_read_text(fsa_path), "sequences.fsa")
    genomes = {}
    for name, _desc, seq in records:
        genomes[name] = seq

    # 1. sequences.fsa（只换 defline，序列不变）
    fsa_text, w = write_fsa(genomes, new_rows, genome_type,
                            transl_table=transl_table)
    _write(fsa_path, fsa_text)
    warnings += w

    # 2. featuretable.tbl 不动；CDS 统计从现表重算
    tbl_path = os.path.join(pkg_dir, "featuretable.tbl")
    tbl_text = _read_text(tbl_path) if os.path.isfile(tbl_path) else ""
    cds_stats = tbl_stats(tbl_text) if tbl_text else {}

    # 3. source.src / bankit_metadata.tsv
    _write(os.path.join(pkg_dir, "source.src"),
           write_source_src(new_rows, genomes))
    _write(os.path.join(pkg_dir, "bankit_metadata.tsv"),
           make_bankit_table(new_rows, cds_stats))

    # 4. comments.cmt：旧文件级字段打底，编辑值覆盖（cmt 类型只看 source_kind）
    existing_level = _parse_cmt_file_level(
        os.path.join(pkg_dir, "comments.cmt"))
    incoming = dict(file_level or {})
    submission_keys = ("project_name", "submitter_name", "submitter_email",
                       "affiliation", "authors") + CITATION_FILE_KEYS + \
                      SUBMISSION_EXTRA_KEYS
    cmt_level = {k: v for k, v in incoming.items()
                 if k not in submission_keys and _clean(v)}
    merged_level = dict(existing_level)
    merged_level.update(cmt_level)
    merged_level["source_kind"] = source_kind
    if source_kind == "isolate" and _clean(incoming.get("assembly_software")):
        # 显式改 assembly_software 时，丢掉旧的 Assembly Method 回读值，
        # 否则 _gad_values 会优先用旧的 assembly_method。
        merged_level.pop("assembly_method", None)
        merged_level.pop("assembly_version", None)
    merged_level.setdefault("genome_type", genome_type)
    if _clean(incoming.get("project_name")):
        merged_level["project_name"] = _clean(incoming["project_name"])
    cmt_text, w = write_cmt(new_rows, merged_level)
    _write(os.path.join(pkg_dir, "comments.cmt"), cmt_text)
    warnings += w

    # 5. template.sbt
    current = package_file_level(pkg_dir)
    sbt_fields = {
        "project_name": _clean(incoming.get("project_name"))
        or current.get("project_name"),
        "submitter_name": _clean(incoming.get("submitter_name"))
        or current.get("submitter_name"),
        "submitter_email": _clean(incoming.get("submitter_email"))
        or current.get("submitter_email"),
        "affiliation": _clean(incoming.get("affiliation"))
        or current.get("affiliation"),
        "authors": _authors_list(incoming.get("authors"))
        or current.get("authors"),
    }
    for key in CITATION_FILE_KEYS + SUBMISSION_EXTRA_KEYS:
        sbt_fields[key] = (_clean(incoming.get(key)) or current.get(key) or "")
    sbt_text, w = write_sbt(sbt_fields)
    _write(os.path.join(pkg_dir, "template.sbt"), sbt_text)
    warnings += w

    # 6. 重跑生成引擎（isolate 直连 table2asn；metagenome 走 vendor_suvtk）
    prefix = os.path.basename(pkg_dir.rstrip("\\/")) or "submission"
    engine_result = run_generation_engine(
        pkg_dir, prefix,
        t2a_bin=os.environ.get("TABLE2ASN_BIN", "").strip() or None,
        rows=new_rows, file_level=merged_level, source_kind=source_kind)
    warnings += engine_result.get("warnings") or []

    revisions = int(manifest.get("revisions") or 0) + 1
    revision_log = list(manifest.get("revision_log") or [])
    entry = {
        "n": revisions,
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": _clean(mode) or "form",
        "rows": len(new_rows),
        "changed_rows": _changed_row_count(old_rows, new_rows),
        "engine": engine_result.get("engine"),
        "table2asn": engine_result.get("table2asn"),
        "val_errors": len((engine_result.get("val") or {}).get("errors") or []),
        "val_warnings": len(
            (engine_result.get("val") or {}).get("warnings") or []),
    }
    revision_log.append(entry)

    counts = {
        "sequences": len(genomes),
        "cds": sum(v[0] for v in cds_stats.values()),
        "cds_bases": sum(v[1] for v in cds_stats.values()),
        "metadata_rows": len(new_rows),
    }
    manifest.update({
        "genome_type": genome_type,
        "source_kind": source_kind,
        "cmt_type": cmt_type_for(source_kind),
        "transl_table": int(transl_table),
        "project_name": _clean(sbt_fields["project_name"]),
        "submitter_name": _clean(sbt_fields["submitter_name"]),
        "submitter_email": _clean(sbt_fields["submitter_email"]),
        "affiliation": _clean(sbt_fields["affiliation"]),
        "authors": _authors_list(sbt_fields["authors"]),
        "pub_status": normalise_pub_status(sbt_fields.get("pub_status")),
        "ref_title": _clean(sbt_fields.get("ref_title")),
        "ref_journal": _clean(sbt_fields.get("ref_journal")),
        "ref_year": _clean(sbt_fields.get("ref_year")),
        "doi": _clean(sbt_fields.get("doi")),
        "submitter_phone": _clean(sbt_fields.get("submitter_phone")),
        "hold_until": normalise_hold_until(sbt_fields.get("hold_until")),
        "citation_line": citation_line(sbt_fields),
        "submission_fields": {
            "project_name": _clean(sbt_fields["project_name"]),
            "submitter_name": _clean(sbt_fields["submitter_name"]),
            "submitter_email": _clean(sbt_fields["submitter_email"]),
            "affiliation": _clean(sbt_fields["affiliation"]),
            "authors": _authors_list(sbt_fields["authors"]),
            "pub_status": normalise_pub_status(sbt_fields.get("pub_status")),
            "ref_title": _clean(sbt_fields.get("ref_title")),
            "ref_journal": _clean(sbt_fields.get("ref_journal")),
            "ref_year": _clean(sbt_fields.get("ref_year")),
            "doi": _clean(sbt_fields.get("doi")),
            "submitter_phone": _clean(sbt_fields.get("submitter_phone")),
            "hold_until": normalise_hold_until(sbt_fields.get("hold_until")),
        },
        "file_level": _file_level_snapshot(merged_level),
        "counts": counts,
        "table2asn": engine_result.get("table2asn"),
        "engine": engine_result.get("engine"),
        "suvtk_status": engine_result.get("suvtk_status"),
        "val": engine_result.get("val") or {"errors": [], "warnings": []},
        "table2asn_output_tail": engine_result.get("tail") or "",
        "warnings": _uniq(warnings),
        "metadata": [{k: v for k, v in row.items() if k != "line_no"}
                     for row in new_rows],
        "updated": entry["at"],
        "revisions": revisions,
        "revision_log": revision_log,
    })
    manifest["files"] = _collect_files(pkg_dir)
    _write(os.path.join(pkg_dir, "README.txt"), _readme_text(manifest))
    manifest["files"] = _collect_files(pkg_dir)
    _write(os.path.join(pkg_dir, "package.json"),
           json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    val = engine_result.get("val") or {"errors": [], "warnings": []}
    if engine_result.get("table2asn") == "not_configured":
        grade = "not_run"
    else:
        grade = "errors" if val.get("errors") else "ok"
    return {
        "package_id": manifest.get("package_id") or prefix,
        "package_dir": pkg_dir,
        "revisions": revisions,
        "revision": entry,
        "revision_log": revision_log,
        "engine": engine_result.get("engine"),
        "suvtk_status": engine_result.get("suvtk_status"),
        "table2asn": engine_result.get("table2asn"),
        "val": val,
        "grade": grade,
        "source_kind": manifest.get("source_kind"),
        "cmt_type": manifest.get("cmt_type"),
        "warnings": _uniq(warnings),
        "counts": counts,
        "files": manifest["files"],
    }


def pre_submit_checklist(pkg_dir: str) -> list:
    """提交前核对清单 -> ``[{key, item, status, detail}]``。

    status: ``ok`` / ``warn`` / ``fail``。核对项参考 METHODS.md §6 与
    MMPV-RNA ``fix_sqn.py``：val 0 ERROR、占位符、organism、isolate 一致性、
    collection_date、BioProject/BioSample。
    """
    pkg_dir = os.path.abspath(str(pkg_dir))
    manifest = _load_manifest(pkg_dir)
    rows = rows_from_package(pkg_dir)
    level = package_file_level(pkg_dir)
    items = []

    # 1. val 0 ERROR
    val = manifest.get("val") or {"errors": [], "warnings": []}
    if manifest.get("table2asn") == "not_configured":
        items.append({"key": "val", "item": "table2asn val 0 ERROR",
                      "status": "warn",
                      "detail": "table2asn 未配置/未运行，没有 .val 可核对"})
    elif val.get("errors"):
        items.append({"key": "val", "item": "table2asn val 0 ERROR",
                      "status": "fail",
                      "detail": "%d 条 ERROR: %s" % (
                          len(val["errors"]),
                          _fmt_names(val["errors"][:3], 3))})
    elif manifest.get("table2asn") != "ok":
        items.append({"key": "val", "item": "table2asn val 0 ERROR",
                      "status": "warn",
                      "detail": "table2asn 状态 %s，没有可确认的 .val"
                                % manifest.get("table2asn")})
    else:
        items.append({"key": "val", "item": "table2asn val 0 ERROR",
                      "status": "ok",
                      "detail": "0 ERROR，%d warning"
                                % len(val.get("warnings") or [])})

    # 1b. CDS 终止密码子 / partial CDS（contig 边缘截断）
    tbl_path = os.path.join(pkg_dir, "featuretable.tbl")
    fsa_path = os.path.join(pkg_dir, "sequences.fsa")
    if not os.path.isfile(tbl_path) or not os.path.isfile(fsa_path):
        items.append({
            "key": "no_stop",
            "item": "CDS 终止密码子（无 stop 的边缘 CDS 需 partial）",
            "status": "ok",
            "detail": "包内无 featuretable.tbl/sequences.fsa，跳过",
        })
    else:
        try:
            ttable = int(manifest.get("transl_table")
                         or DEFAULT_TRANSL_TABLE)
        except (TypeError, ValueError):
            ttable = DEFAULT_TRANSL_TABLE
        stop_genomes = {sanitize_seqid(name): seq
                        for name, _desc, seq in
                        parse_fasta(_read_text(fsa_path), "sequences.fsa")}
        stop_report = inspect_cds_stops(_read_text(tbl_path), stop_genomes,
                                        ttable)
        internal_stop = stop_report["internal"]
        partial_stop = stop_report["partial"]
        # 最终 tbl 里 merge 已应用（stop 已在 span 内），inspect 不再报 merged；
        # 回退到 manifest 里 build 时记录的 merge 事件
        merged_stop = (stop_report.get("merged")
                       or (manifest.get("partial_cds") or {}).get("merged")
                       or [])
        unmarked = [e for e in partial_stop
                    if (e["partial5"] and not e["marked5"])
                    or (e["partial3"] and not e["marked3"])]

        def _stop_coord(ev):
            return "%s:%d..%d" % (ev["seqid"], ev["start"], ev["end"])

        if internal_stop:
            stop_status = "fail"
            stop_detail = (
                "%d 个 CDS 无终止密码子且不贴 contig 边界（frameshift/"
                "注释错误，无法自动标 partial）: %s"
                % (len(internal_stop),
                   _fmt_names([_stop_coord(e) for e in internal_stop])))
        elif unmarked:
            stop_status = "fail"
            stop_detail = (
                "%d 个边缘截断 CDS 尚未标 partial（table2asn 会报 "
                "SEQ_FEAT.NoStop）: %s"
                % (len(unmarked),
                   _fmt_names([_stop_coord(e) for e in unmarked])))
        elif partial_stop:
            stop_status = "warn"
            stop_detail = (
                "%d 个 CDS 无终止密码子但位于 contig 末端，已按 NCBI "
                "partial CDS 标注（3' 延伸到 contig 末端）: %s"
                % (len(partial_stop),
                   _fmt_names([_stop_coord(e) for e in partial_stop])))
        else:
            stop_status = "ok"
            if merged_stop:
                stop_detail = (
                    "%d 个 CDS 均含终止密码子（其中 %d 个为 orfann 坐标口径，"
                    "stop 已并入坐标）"
                    % (stop_report["checked"], len(merged_stop)))
            else:
                stop_detail = ("%d 个 CDS 均以终止密码子结束"
                               % stop_report["checked"])
        items.append({
            "key": "no_stop",
            "item": "CDS 终止密码子（无 stop 的边缘 CDS 需 partial）",
            "status": stop_status, "detail": stop_detail,
        })

    # 2. 占位符
    bad = []
    for key in ("submitter_name", "submitter_email", "affiliation",
                "project_name"):
        value = _clean(level.get(key))
        if not value:
            bad.append("%s 为空" % key)
        elif PLACEHOLDER_RE.search(value):
            bad.append("%s=%r" % (key, value))
    authors = _authors_list(level.get("authors"))
    if not authors:
        bad.append("authors 为空")
    for author in authors:
        if PLACEHOLDER_RE.search(author):
            bad.append("author=%r" % author)
    items.append({
        "key": "placeholders", "item": "占位符已替换（姓名/邮箱/单位/项目/作者）",
        "status": "fail" if bad else "ok",
        "detail": "; ".join(bad) if bad else "未发现 placeholder/TODO/占位",
    })

    # 2b. 真实作者（独立条目：NCBI 以 BadSubmissionAuthorName 拒绝占位名）
    authors = _authors_list(level.get("authors"))
    if not authors:
        author_status, author_detail = "fail", "authors 为空"
    else:
        bad_authors = [a for a in authors if author_is_placeholder(a)]
        if bad_authors:
            author_status = "fail"
            author_detail = "占位作者: %s" % ", ".join(
                repr(a) for a in bad_authors)
        else:
            author_status = "ok"
            author_detail = "%d 位作者均非占位" % len(authors)
    items.append({
        "key": "authors", "item": "真实作者（不能为空/占位：Name/Placeholder/TODO/占位）",
        "status": author_status, "detail": author_detail,
    })

    # 3. organism
    bad_org = []
    for row in rows:
        org = _clean(row.get("organism"))
        if is_placeholder_organism(org):
            bad_org.append("%s=%r" % (row["seqid"], org))
    items.append({
        "key": "organism", "item": "每序列 organism 存在且不是占位",
        "status": "fail" if bad_org else "ok",
        "detail": ("; ".join(bad_org) if bad_org
                   else "%d 条序列 organism 均有效" % len(rows)),
    })

    # 4. isolate 一致性（同 organism 的多条序列）
    groups = {}
    for row in rows:
        key = _clean(row.get("organism")).lower()
        if key:
            groups.setdefault(key, []).append(row)
    isolate_bad, isolate_warn = [], []
    for org, group in groups.items():
        if len(group) < 2:
            continue
        values = [_clean(r.get("isolate")) for r in group]
        nonempty = sorted({v for v in values if v})
        if len(nonempty) > 1:
            isolate_bad.append("%s: %s" % (org, ", ".join(nonempty)))
        elif len(nonempty) == 1 and any(not v for v in values):
            isolate_warn.append("%s: 部分序列 isolate 为空（%s）"
                                % (org, nonempty[0]))
        elif not nonempty:
            isolate_warn.append("%s: 多条序列均未填 isolate" % org)
    if isolate_bad:
        status, detail = "fail", "; ".join(isolate_bad)
    elif isolate_warn:
        status, detail = "warn", "; ".join(isolate_warn)
    else:
        status, detail = "ok", "同 organism 的 isolate 一致"
    items.append({"key": "isolate", "item": "同 organism 的 isolate 一致",
                  "status": status, "detail": detail})

    # 5. collection_date
    missing = [r["seqid"] for r in rows if not _clean(r.get("collection_date"))]
    items.append({
        "key": "collection_date", "item": "collection_date 已填写",
        "status": "warn" if missing else "ok",
        "detail": ("%d/%d 条缺失（推荐填写，NCBI 会追问）: %s"
                   % (len(missing), len(rows), _fmt_names(missing))
                   if missing else "全部已填写"),
    })

    # 6. BioProject / BioSample
    with_ids = [r["seqid"] for r in rows
                if _clean(r.get("bio_project")) or _clean(r.get("bio_sample"))]
    items.append({
        "key": "bio_project_bio_sample", "item": "BioProject / BioSample",
        "status": "ok" if with_ids else "warn",
        "detail": ("%d/%d 条有 BioProject/BioSample" % (len(with_ids), len(rows))
                   if with_ids else "均未填写（可选；有值可加速审核）"),
    })

    # 7. metagenome（UViG）reads 强校验：SRA + BioProject + BioSample 缺一不可
    kind = normalise_source_kind(level.get("source_kind"))
    missing_reads = []
    for row in rows:
        missing = [key for key in ("bio_project", "bio_sample", "sra")
                   if not _clean(row.get(key))]
        if missing:
            missing_reads.append("%s 缺 %s"
                                 % (row["seqid"], "/".join(missing)))
    if kind != "metagenome":
        reads_status = "ok"
        reads_detail = "isolate 模式不强制 reads 关联 SRA（可选加分项）"
    elif missing_reads:
        reads_status = "fail"
        reads_detail = (
            "NCBI 对宏基因组组装的 UViG 要求 reads 存入 SRA 并关联 "
            "BioProject/BioSample；缺失: " + "; ".join(missing_reads))
    else:
        reads_status = "ok"
        reads_detail = ("%d 条序列均关联 BioProject/BioSample/SRA"
                        % len(rows))
    items.append({
        "key": "metagenome_reads",
        "item": "宏基因组 reads 关联 SRA/BioProject/BioSample",
        "status": reads_status, "detail": reads_detail,
    })

    # 8. 新分类元提案指引（占位种名 / 未分类 organism）
    new_species = []
    for row in rows:
        org = _clean(row.get("organism"))
        if (is_placeholder_organism(org)
                or re.search(r"(?i)\bsp\.\s*ct[0-9a-f]{4}\b", org)):
            new_species.append("%s=%r" % (row["seqid"], org))
    if new_species:
        ns_status = "warn"
        ns_detail = (
            "检测到占位/未分类 organism: %s。BankIt 提交时 organism 选不在"
            "分类库 → 走新分类元提案表单，占位种名 {genus} sp. ctXXXX 可替换"
            "为提案名" % "; ".join(new_species))
    else:
        ns_status = "ok"
        ns_detail = "未发现需要新分类元提案的 organism"
    items.append({
        "key": "needs_new_species",
        "item": "新分类元提案（organism 不在 NCBI Taxonomy 时）",
        "status": ns_status, "detail": ns_detail,
    })
    return items


# ---------------------------------------------------------------------------
# 生成引擎：vendor_suvtk（comments + table2asn，进程内）或直连 table2asn
# ---------------------------------------------------------------------------
SUVTK_VENDOR_ENGINE = "suvtk-vendor"


def _one_line(value, limit: int = 300) -> str:
    """异常/日志压成单行，便于写进 manifest 的 suvtk_status。"""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


def _suvtk_cmt_values(rows, file_level: dict, genome_type: str):
    """suvtk comments 需要的 miuvig/assembly/features/taxonomy 值。"""
    level = dict(file_level or {})
    level.setdefault("genome_type", genome_type)
    values, warnings = _cmt_values(level)
    pred_type = _clean(values.get("pred_genome_type")) or genome_type
    pred_type = {"genomic RNA": "RNA", "genomic DNA": "DNA",
                 "viral RNA": "RNA", "viral DNA": "DNA"}.get(pred_type, pred_type)
    if pred_type not in ("DNA", "dsDNA", "ssDNA", "RNA", "dsRNA", "ssRNA",
                         "ssRNA(+)", "ssRNA(-)", "mixed", "uncharacterized"):
        warnings.append("suvtk: pred_genome_type %r 不是允许值，按 genome_type %r"
                        % (pred_type, genome_type))
        pred_type = genome_type if genome_type in ("RNA", "DNA") else "uncharacterized"
    pred_struc = _clean(values.get("pred_genome_struc")) or "non-segmented"
    if pred_struc not in ("segmented", "non-segmented", "undetermined"):
        warnings.append("suvtk: pred_genome_struc %r 不是允许值，按 non-segmented"
                        % pred_struc)
        pred_struc = "non-segmented"
    return values, pred_type, pred_struc, warnings


def _write_suvtk_inputs(pkg_dir: str, rows, file_level: dict,
                        genome_type: str) -> tuple:
    """按 vendor_suvtk（上游 suvtk 0.2.0）的输入契约生成 staging 文件。

    - source.src: 13 列（suvtk table2asn 用）
    - miuvig.tsv / miuvig_features.tsv / assembly.tsv: key-value
    - taxonomy.tsv: contig + pred_genome_type + pred_genome_struc
    返回 (staging_dir, warnings)。
    """
    values, pred_type, pred_struc, warnings = _suvtk_cmt_values(
        rows, file_level, genome_type)
    staging = os.path.join(os.path.abspath(pkg_dir), "suvtk_input")
    os.makedirs(staging, exist_ok=True)

    # source.src（13 列；Isolate 为空时用 seqid 兜底，避免 suvtk 把全部序列
    # 当成同一个 isolate 组）
    src_lines = ["\t".join(SUVTK_SRC_COLUMNS)]
    for row in rows or []:
        seqid = sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        isolate = _clean(row.get("isolate"))
        if not isolate:
            isolate = seqid
            warnings.append("suvtk source.src: %s 没有 isolate，暂用 seqid 兜底"
                            % seqid)
        src_lines.append("\t".join([
            seqid, _clean(row.get("organism")), isolate,
            _clean(row.get("collection_date")),
            _clean(row.get("geo_loc_name")),
            _clean(row.get("lat_lon")),
            _clean(row.get("bio_project")),
            _clean(row.get("bio_sample")),
            _clean(row.get("sra")),
            _clean(row.get("segment")),
            _clean(row.get("metagenomic")),
            _clean(row.get("metagenome_source")),
            _clean(row.get("host")),
        ]))
    _write(os.path.join(staging, "source.src"),
           "\n".join(src_lines) + "\n")

    # miuvig.tsv：除 pred_genome_* 外的文件级字段（pred 走 taxonomy 逐行）
    miuvig_rows = [("source_uvig", values.get("source_uvig")),
                   ("assembly_software", values.get("assembly_software")),
                   ("vir_ident_software", values.get("vir_ident_software"))]
    for key in CMT_FILE_FIELDS:
        if key in ("pred_genome_type", "pred_genome_struc"):
            continue
        if key not in ("source_uvig", "assembly_software",
                       "vir_ident_software"):
            miuvig_rows.append((key, values.get(key)))
    lines = ["MIUVIG_parameter\tvalue"]
    for key, value in miuvig_rows:
        value = _ascii(value)
        if value:
            lines.append("%s\t%s" % (key, value))
    _write(os.path.join(staging, "miuvig.tsv"), "\n".join(lines) + "\n")

    # features：suvtk comments 要求至少一行 MIUVIG_parameter/value
    feat = [("feat_pred", values.get("feat_pred")),
            ("sim_search_meth", values.get("sim_search_meth")),
            ("ref_db", values.get("ref_db"))]
    lines = ["MIUVIG_parameter\tvalue"]
    for key, value in feat:
        value = _ascii(value)
        if value:
            lines.append("%s\t%s" % (key, value))
    if len(lines) == 1:
        lines.append("feat_pred\tnot_provided;not_provided;not_provided")
    _write(os.path.join(staging, "miuvig_features.tsv"),
           "\n".join(lines) + "\n")

    # assembly.tsv（suvtk 模板列名）
    asm = [
        ("StructuredCommentPrefix", "Assembly-Data"),
        ("Assembly Method", values.get("assembly_software")
         or "not_provided;not_provided;not_provided"),
        ("Sequencing Technology", values.get("seq_meth") or "not_provided"),
    ]
    lines = ["Assembly_parameter\tvalue"]
    lines += ["%s\t%s" % (k, _ascii(v)) for k, v in asm]
    _write(os.path.join(staging, "assembly.tsv"), "\n".join(lines) + "\n")

    # taxonomy.tsv：逐条 contig 的 pred_genome_type/pred_genome_struc
    tax_lines = ["contig\tpred_genome_type\tpred_genome_struc"]
    for row in rows or []:
        seqid = sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        tax_lines.append("%s\t%s\t%s" % (seqid, pred_type, pred_struc))
    _write(os.path.join(staging, "taxonomy.tsv"),
           "\n".join(tax_lines) + "\n")
    return staging, _uniq(warnings)


def _tail(text: str, limit: int = 6000) -> str:
    text = str(text or "")
    return text[-limit:] if len(text) > limit else text


def _run_vendored_pipeline(pkg_dir: str, prefix: str, t2a_bin,
                           rows, file_level: dict, genome_type: str,
                           v_comments, v_table2asn) -> dict:
    """进程内调用 ``vendor_suvtk.comments`` → ``vendor_suvtk.table2asn``。

    vendor 版直接接收文件路径/参数（不再拼 CLI 参数名）；table2asn 二进制
    由 vendor ``table2asn`` 的 ``table2asn_bin`` 参数解析。失败返回 ok=False。
    """
    staging, warnings = _write_suvtk_inputs(
        pkg_dir, rows, file_level, genome_type)
    fsa = os.path.join(pkg_dir, "sequences.fsa")
    tbl = os.path.join(pkg_dir, "featuretable.tbl")
    sbt = os.path.join(pkg_dir, "template.sbt")
    src = os.path.join(staging, "source.src")
    miuvig = os.path.join(staging, "miuvig.tsv")
    feats = os.path.join(staging, "miuvig_features.tsv")
    asm = os.path.join(staging, "assembly.tsv")
    tax = os.path.join(staging, "taxonomy.tsv")
    cmt_prefix = os.path.join(staging, "comments")
    cmt = cmt_prefix + ".cmt"
    sqn = os.path.join(pkg_dir, prefix + ".sqn")
    val = os.path.join(pkg_dir, prefix + ".val")
    for stale in (cmt, sqn, val):
        try:
            if os.path.isfile(stale):
                os.remove(stale)
        except OSError:
            pass

    try:
        out_cmt = v_comments.comments(
            taxonomy=tax, features=feats, miuvig=miuvig, assembly=asm,
            checkv=None, output=cmt_prefix)
    except Exception as exc:
        return {"ok": False, "stage": "comments", "rc": 1,
                "tail": "vendor_suvtk.comments 失败: %s" % exc,
                "val": {"errors": [], "warnings": []}, "warnings": warnings}
    if not os.path.isfile(cmt):
        return {"ok": False, "stage": "comments", "rc": 1,
                "tail": "vendor_suvtk.comments 未生成 %s（返回 %r）"
                        % (cmt, out_cmt),
                "val": {"errors": [], "warnings": []}, "warnings": warnings}

    try:
        result = v_table2asn.table2asn(
            input=fsa, output=os.path.join(pkg_dir, prefix),
            src_file=src, features=tbl, template=sbt, comments=cmt,
            table2asn_bin=t2a_bin)
    except Exception as exc:
        return {"ok": False, "stage": "table2asn", "rc": 1,
                "tail": "vendor_suvtk.table2asn 失败: %s" % exc,
                "val": {"errors": [], "warnings": []}, "warnings": warnings}

    out = ((result.get("stdout") or "") + (result.get("stderr") or "")).strip()
    val_path = result.get("val")
    if val_path and not os.path.isfile(val_path):
        val_path = None
    if not val_path and os.path.isfile(val):
        val_path = val
    parsed = parse_val(val_path) if val_path else {"errors": [],
                                                   "warnings": []}
    unexpected = result.get("unexpected") or []
    if unexpected:
        warnings.append("vendor table2asn 有 %d 行非 Warning/Info 输出，"
                        "详见 tail" % len(unexpected))
    fmt = ("[vendor_suvtk comments] %s\n[vendor_suvtk table2asn] rc=%s\n%s"
           % (out_cmt, result.get("rc"), out)).strip()
    sqn_ok = os.path.isfile(sqn) and os.path.getsize(sqn) > 0
    if result.get("rc") != 0 or not sqn_ok:
        return {"ok": False, "stage": "table2asn", "rc": result.get("rc"),
                "tail": _tail(fmt), "val": parsed, "val_path": val_path,
                "warnings": warnings}
    return {"ok": True, "stage": "done", "rc": 0, "tail": _tail(fmt),
            "val": parsed, "val_path": val_path, "warnings": warnings,
            "sqn": sqn}


def run_generation_engine(pkg_dir: str, prefix: str = None,
                          t2a_bin=None, suvtk_bin=None,
                          rows=None, file_level: dict = None,
                          source_kind=None) -> dict:
    """选择引擎并生成 ``<prefix>.sqn`` / ``.val``。

    ``source_kind=metagenome`` 时走 ``vendor_suvtk``（comments → table2asn，
    进程内）；vendor 导入或执行失败、未配置 table2asn、缺少 feature table /
    元数据时回落直连 table2asn。
    ``source_kind=isolate``（默认）的 comments.cmt 是 Genome-Assembly-Data
    两段式 key/value，vendor 的 ``process_comments`` 只认 MIUVIG 表格，会
    改坏文件，所以 isolate 直接走直连 table2asn（``-w`` 提交该 cmt）。
    失败不阻断构建。
    返回 ``{engine, table2asn, val, val_path, tail, warnings, suvtk_status}``。
    """
    pkg_dir = os.path.abspath(str(pkg_dir))
    prefix = prefix or (os.path.basename(pkg_dir.rstrip("\\/"))
                        or "submission")
    kind = normalise_source_kind(
        source_kind or (file_level or {}).get("source_kind"))
    warnings = []
    tbl = os.path.join(pkg_dir, "featuretable.tbl")
    has_tbl = os.path.isfile(tbl)

    t2a_requested = str(t2a_bin or "").strip()
    t2a, _t2a_dir = _resolve_t2a(t2a_requested)
    # [ncbisub-vendor] SUVTK_BIN 子进程路径已删除；旧参数只做弃用提示。
    if str(suvtk_bin or "").strip():
        warnings.append("SUVTK_BIN 已弃用：引擎改为仓库内 vendor_suvtk "
                        "进程内调用，该设置已忽略")

    suvtk_skip = ""
    vendor_ready = True
    if kind != "metagenome":
        suvtk_skip = "not_applicable:source_kind=%s" % kind
        vendor_ready = False
    elif not has_tbl:
        warnings.append("没有 featuretable.tbl，跳过 vendor_suvtk")
        suvtk_skip = "skipped:no_feature_table"
        vendor_ready = False
    elif not rows:
        warnings.append("缺少元数据行，跳过 vendor_suvtk")
        suvtk_skip = "skipped:no_rows"
        vendor_ready = False
    elif not t2a_requested:
        suvtk_skip = "not_configured"
        vendor_ready = False
    elif not t2a:
        suvtk_skip = "binary_not_found"
        vendor_ready = False

    suvtk_status = suvtk_skip
    suvtk_tail = ""
    if vendor_ready:
        try:
            # [ncbisub-vendor] lazy import：ImportError 时回落到直连 table2asn。
            from vendor_suvtk import comments as v_comments
            from vendor_suvtk import table2asn as v_table2asn
        except Exception as exc:
            suvtk_status = "vendored_import_failed:%s" % _one_line(exc)
            warnings.append("vendor_suvtk 导入失败（%s），回落直连 table2asn"
                            % _one_line(exc))
        else:
            genome_type = _clean((file_level or {}).get("genome_type")) or "RNA"
            result = _run_vendored_pipeline(
                pkg_dir, prefix, t2a, rows, file_level, genome_type,
                v_comments, v_table2asn)
            if result.get("ok"):
                warnings += result.get("warnings") or []
                return {
                    "engine": SUVTK_VENDOR_ENGINE,
                    "table2asn": ("failed:validation_errors"
                                  if (result.get("val") or {}).get("errors")
                                  else "ok"),
                    "val": result.get("val") or {"errors": [], "warnings": []},
                    "val_path": result.get("val_path"),
                    "tail": result.get("tail") or "",
                    "warnings": _uniq(warnings),
                    "suvtk_status": "ok",
                }
            warnings += result.get("warnings") or []
            warnings.append(
                "vendor_suvtk 执行失败（%s rc=%s），回落直连 table2asn"
                % (result.get("stage"), result.get("rc")))
            suvtk_status = "failed:%s" % result.get("stage")
            suvtk_tail = result.get("tail") or ""

    # ---- 直连 table2asn ----
    if not has_tbl:
        if t2a_requested:
            warnings.append("没有 featuretable.tbl，跳过 table2asn")
            status = "failed:no_feature_table"
        else:
            status = "not_configured"
        return {"engine": "table2asn", "table2asn": status,
                "val": {"errors": [], "warnings": []}, "val_path": None,
                "tail": _tail(suvtk_tail), "warnings": _uniq(warnings),
                "suvtk_status": suvtk_status}
    if not t2a_requested:
        return {"engine": "table2asn", "table2asn": "not_configured",
                "val": {"errors": [], "warnings": []}, "val_path": None,
                "tail": _tail(suvtk_tail), "warnings": _uniq(warnings),
                "suvtk_status": suvtk_status}
    if not t2a:
        warnings.append("TABLE2ASN_BIN 指向的文件不存在: %r" % t2a_requested)
        return {"engine": "table2asn", "table2asn": "failed:binary_not_found",
                "val": {"errors": [], "warnings": []}, "val_path": None,
                "tail": _tail(suvtk_tail), "warnings": _uniq(warnings),
                "suvtk_status": suvtk_status}

    rc, tail, val_path = run_table2asn(pkg_dir, t2a)
    parsed = parse_val(val_path) if val_path else {"errors": [],
                                                   "warnings": []}
    sqn = os.path.join(pkg_dir, prefix + ".sqn")
    if rc == 0 and os.path.isfile(sqn) and os.path.getsize(sqn):
        status = ("failed:validation_errors" if parsed["errors"] else "ok")
    else:
        status = "failed:rc_%s" % rc
    combined = ((suvtk_tail + "\n") if suvtk_tail else "") + (tail or "")
    return {"engine": "table2asn", "table2asn": status, "val": parsed,
            "val_path": val_path, "tail": _tail(combined),
            "warnings": _uniq(warnings), "suvtk_status": suvtk_status}


# ---------------------------------------------------------------------------
# 编排
# ---------------------------------------------------------------------------
def _make_package_id() -> str:
    return "pkg_%s_%s" % (time.strftime("%Y%m%d_%H%M%S"),
                          secrets.token_hex(3))


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text if text is not None else "")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _collect_files(pkg_dir: str) -> list:
    """包内顶层文件清单（name/size/sha256，不含 package.json）。"""
    files = []
    for name in sorted(os.listdir(pkg_dir)):
        path = os.path.join(pkg_dir, name)
        if os.path.isfile(path) and name != "package.json":
            files.append({"name": name, "size": os.path.getsize(path),
                          "sha256": _sha256(path)})
    return files


def _normalise_meta_rows(meta_rows, genomes, genome_type, warnings) -> list:
    """补齐 seqid / mol_type；没有 metadata 的序列生成占位行。"""
    rows = []
    seen = set()
    for row in meta_rows or []:
        out = dict(row)
        out["seqid"] = sanitize_seqid(out.get("seqid") or out.get("sequence_name"))
        out["sequence_name"] = out.get("sequence_name") or out["seqid"]
        out["organism"] = _clean(out.get("organism"))
        if not out["organism"]:
            out["organism"] = UNCLASSIFIED_ORGANISM
            warnings.append("metadata 行 %s 缺少 organism，使用占位 %r"
                            % (out["seqid"], UNCLASSIFIED_ORGANISM))
        out["mol_type"] = _mol_type(out, genome_type)
        if out["seqid"] not in seen:
            rows.append(out)
            seen.add(out["seqid"])
    for raw_name in (genomes or {}):
        seqid = sanitize_seqid(raw_name)
        if seqid not in seen:
            warnings.append("序列 %s 没有 metadata 行，已生成占位 metadata"
                            % seqid)
            rows.append({
                "sequence_name": seqid, "seqid": seqid,
                "organism": UNCLASSIFIED_ORGANISM,
                "mol_type": MOL_TYPE[genome_type],
            })
            seen.add(seqid)
    return rows


def _readme_text(manifest: dict) -> str:
    lines = [
        "NCBI GenBank submission package / NCBI GenBank 提交包",
        "=" * 60,
        "Package ID   : %s" % manifest["package_id"],
        "Created      : %s" % manifest["created"],
        "Input mode   : %s" % manifest["input_mode"],
        "Genome type  : %s" % manifest["genome_type"],
        "Source kind  : %s" % (manifest.get("source_kind") or "isolate"),
        "comments.cmt : %s" % (manifest.get("cmt_type")
                               or manifest.get("miuvig_package")),
        "transl_table : %s (defline [gcode=N])"
        % (manifest.get("transl_table") or DEFAULT_TRANSL_TABLE),
        "Sequences    : %d" % manifest["counts"]["sequences"],
        "CDS features : %d" % manifest["counts"]["cds"],
        "Engine       : %s" % (manifest.get("engine") or "table2asn"),
        "table2asn    : %s" % manifest["table2asn"],
        "Revisions    : %s" % (manifest.get("revisions") or 0),
        "Publication  : %s (%s)"
        % (manifest.get("pub_status") or DEFAULT_PUB_STATUS,
           PUB_STATUS_LABELS.get(manifest.get("pub_status")
                                 or DEFAULT_PUB_STATUS, "")),
        "Citation     : %s" % (manifest.get("citation_line")
                               or citation_line(manifest)),
        "Reference    : title=%r journal=%r year=%r doi=%r"
        % (manifest.get("ref_title") or "",
           manifest.get("ref_journal") or "",
           manifest.get("ref_year") or "",
           manifest.get("doi") or ""),
        "Phone        : %s" % (manifest.get("submitter_phone") or "(not set)"),
        "Release      : %s"
        % ("hold until %s" % manifest["hold_until"]
           if manifest.get("hold_until") else
           "immediate public release (no hold date)"),
        "",
        "Files / 文件",
        "------------",
        "sequences.fsa        FASTA + defline source qualifiers ([organism] [gcode] ...)",
        "featuretable.tbl     5-column feature table (5 列 feature table)",
        "template.sbt         ASN.1 submit-block template (replace placeholders)",
        "source.src           sequence list + organism summary (human readable)",
        "comments.cmt         structured comments (%s)"
        % (manifest.get("cmt_type") or MIUVIG_PACKAGE),
        "bankit_metadata.tsv  metadata table for the BankIt web form",
        "<prefix>.sqn         optional ASN.1 from table2asn",
        "<prefix>.val         optional table2asn validation report",
        "",
        "How to submit / 如何提交（BankIt / SP-GenBank）",
        "------------------------------------------------",
        "Viral genomes MUST use SP-GenBank / BankIt. The Genome (prokaryotic",
        "and eukaryotic) submission tool does NOT accept viruses. Official",
        "wording (https://submit.ncbi.nlm.nih.gov/about/genome/):",
        '  "Not for viral, phage, or single locus sequences (for example:',
        '   16S rRNA). Submit those to SP-GenBank."',
        "",
        "1. Submitter  (https://submit.ncbi.nlm.nih.gov/genbank/): log in,",
        "   choose GenBank -> BankIt (SP-GenBank), fill contact name/e-mail/",
        "   phone/affiliation and the author list.",
        "2. Reference: choose Unpublished / In press / Published.",
        "   This package: %s. %s"
        % (PUB_STATUS_LABELS.get(manifest.get("pub_status")
                                 or DEFAULT_PUB_STATUS, ""),
           manifest.get("citation_line") or citation_line(manifest)),
        "3. Project: enter the BioProject and BioSample accessions",
        "   (bankit_metadata.tsv columns BioProject/BioSample/SRA).",
        "4. Organism: paste each organism from bankit_metadata.tsv. If the",
        "   organism is not in the NCBI Taxonomy database, BankIt offers the",
        "   new-taxon proposal form; the placeholder name",
        "   '{genus} sp. ctXXXX' may be replaced with the proposed name.",
        "5. Molecule: genomic RNA / genomic DNA, topology linear (or as",
        "   recorded in sequences.fsa).",
        "6. Sequences: upload sequences.fsa + featuretable.tbl (BankIt accepts",
        "   FASTA plus a 5-column feature table), and paste the matching rows",
        "   from bankit_metadata.tsv. .sqn is NOT needed for BankIt.",
        "7. Release date: %s"
        % ("hold until %s (NCBI maximum is 4 years from submission)"
           % manifest["hold_until"] if manifest.get("hold_until") else
           "immediate public release (no hold date requested)"),
        "8. Submit: review the error report, fix any ERROR, then submit.",
        "",
        "Alternative direct submission: e-mail the table2asn .sqn to",
        "  gb-sub@ncbi.nlm.nih.gov, using template.sbt as the submission",
        "  template. BankIt/SP-GenBank is the required route for viral genomes.",
        "",
        "IMPORTANT / 必须人工核对",
        "------------------------",
        "* template.sbt uses neutral placeholders for name / e-mail /",
        "  affiliation / authors. Replace them with real values before",
        "  submission (line comments at the top of the file mark this).",
        "* Organism names starting with 'unclassified virus' are placeholders",
        "  (no identify metadata was available). Replace them.",
        "* 'Genus sp. ctXXXX' organism names are deterministic placeholders",
        "  (hash of the seqid). Replace them with a new-species proposal name",
        "  before submission.",
        "* Genome-Assembly-Data fields such as Assembly Method / Sequencing",
        "  Technology / Annotation Software are defaults when the caller did",
        "  not provide them. Check comments.cmt.",
        "* Citation status: unpublished uses cit \"unpublished\"; in-press /",
        "  published use structured journal/date/title fields and a",
        "  'Citation Status' submission comment (table2asn rejects arbitrary",
        "  cit text). DOI is appended to the title; Cit-gen has no DOI field.",
        "* hold_until is written as sbt 'reldate' (not 'HoldUntilDate').",
        "  NCBI accepts at most 4 years from the submission date.",
    ]
    if manifest.get("batch_id"):
        lines[3:3] = [
            "Batch ID     : %s" % manifest["batch_id"],
            "Group key    : %s" % (manifest.get("group_key") or "-"),
            "Batch note   : this package is one group of a batch; the other",
            "               packages are listed on the batch status page.",
        ]
    if (manifest.get("source_kind") or "isolate") == "metagenome":
        lines += [
            "* comments.cmt uses StructuredCommentPrefix %s (NCBI's"
            % MIUVIG_PACKAGE,
            "  registered package name; the '##MIUVIG-1.0' block in the spec is",
            "  the same structured comment with the current NCBI version tag).",
        ]
    lines += [
        "",
        "Warnings / 警告 (%d)" % len(manifest.get("warnings") or []),
        "-------------------",
    ]
    warns = manifest.get("warnings") or []
    if warns:
        lines.extend("- " + w for w in warns)
    else:
        lines.append("- none")
    lines.append("")
    return "\n".join(lines)


def build_package(inputs: dict) -> dict:
    """总编排：校验 -> 写包 -> 可选 table2asn -> manifest/README。

    ``inputs`` 关键字段::

        genomes      {name: sequence}（必需）
        meta_rows    metadata 行（可为空；空则生成占位）
        cds_rows     CDS 行（与 tbl_text 二选一）
        tbl_text     现成 5 列 .tbl（job 模式直接用 orfann 的产物）
        genome_type  RNA | DNA
        source_kind  isolate（默认，Genome-Assembly-Data）| metagenome（MIUVIG）
        transl_table CDS 遗传密码表（默认 11；给了 tbl_text 时从表里取）
        project_name/submitter_name/submitter_email/affiliation/authors
        file_level   comments.cmt 文件级字段
        out_root     输出根目录（默认 模块目录/packages）
        package_id   可选
        t2a_bin      可选 table2asn 可执行文件
        date_str     可选 MM-DD-YYYY
        warnings     上游传入的 warning
        input_mode   upload | orfann_job
    """
    inputs = dict(inputs or {})
    genomes = dict(inputs.get("genomes") or {})
    if not genomes:
        raise BuildError("没有基因组序列（genomes 为空）")
    genome_type = _normalise_genome_type(
        inputs.get("genome_type") or DEFAULT_GENOME_TYPE)
    file_level = dict(inputs.get("file_level") or {})
    source_kind = normalise_source_kind(
        inputs.get("source_kind") or file_level.get("source_kind"))
    file_level["source_kind"] = source_kind
    # 发表/引用、电话、延迟公开：顶层入参优先，其次 file_level。
    for key in CITATION_FILE_KEYS + SUBMISSION_EXTRA_KEYS:
        val = _clean(inputs.get(key)) or _clean(file_level.get(key))
        if val:
            file_level[key] = val
    pub_status = normalise_pub_status(file_level.get("pub_status"))
    hold_until = normalise_hold_until(file_level.get("hold_until"))
    file_level["pub_status"] = pub_status
    if hold_until:
        file_level["hold_until"] = hold_until
    else:
        file_level.pop("hold_until", None)

    warnings = list(inputs.get("warnings") or [])
    meta_rows = _normalise_meta_rows(inputs.get("meta_rows"), genomes,
                                     genome_type, warnings)
    for row in meta_rows:
        if row["seqid"] not in {sanitize_seqid(k) for k in genomes}:
            warnings.append("metadata 行 %s 没有对应序列" % row["seqid"])

    # transl_table 与 defline 的 [gcode=N] 同源：显式入参 > .tbl 里的值 > 11
    tbl_text = inputs.get("tbl_text")
    if inputs.get("transl_table") is not None:
        try:
            transl_table = int(inputs.get("transl_table"))
        except (TypeError, ValueError):
            raise BuildError("transl_table 必须是整数，收到: %r"
                             % (inputs.get("transl_table"),))
    else:
        transl_table = (tbl_transl_table(tbl_text) if tbl_text
                        else DEFAULT_TRANSL_TABLE)

    fsa_text, w = write_fsa(genomes, meta_rows, genome_type,
                            transl_table=transl_table)
    warnings += w

    if tbl_text:
        tbl_text = str(tbl_text)
        if ">Feature" not in tbl_text:
            raise BuildError("tbl_text 不含 '>Feature' 头，不是 5 列 feature table")
    elif inputs.get("cds_rows"):
        tbl_text, w = write_tbl(inputs["cds_rows"], transl_table)
        warnings += w
    else:
        tbl_text = ""
        warnings.append("没有 CDS 行/feature table：包内不含 featuretable.tbl")

    # 出包前统一做 partial CDS 检测：cds_rows 与现成 tbl_text 两条路径
    # 都走同一个 annotate_partial_cds（rebuild 时 tbl 不动，标记自然保留）。
    partial_report = {"checked": 0, "partial": [], "internal": [], "applied": 0}
    if tbl_text:
        tbl_text, w, partial_report = annotate_partial_cds(
            tbl_text, genomes, transl_table, cds_rows=inputs.get("cds_rows"))
        warnings += w
        cds_stats = tbl_stats(tbl_text)
    else:
        cds_stats = {}

    fields = {
        "project_name": inputs.get("project_name"),
        "submitter_name": inputs.get("submitter_name"),
        "submitter_email": inputs.get("submitter_email"),
        "affiliation": inputs.get("affiliation"),
        "authors": inputs.get("authors"),
        "pub_status": pub_status,
        "ref_title": file_level.get("ref_title"),
        "ref_journal": file_level.get("ref_journal"),
        "ref_year": file_level.get("ref_year"),
        "doi": file_level.get("doi"),
        "submitter_phone": file_level.get("submitter_phone"),
        "hold_until": hold_until,
    }
    sbt_text, w = write_sbt(fields)
    warnings += w
    if not _authors_list(fields.get("authors")):
        # table2asn 必须吃 template.sbt，没有作者只能写占位；NCBI 会拒绝
        # 占位 last name，这里显式前置提示，避免把 ERROR 当成构建失败。
        warnings.append(
            "authors 未提供：.val 将含 BadSubmissionAuthorName ERROR；"
            "请在 edit 页填写真实作者后 rebuild")

    file_level.setdefault("genome_type", genome_type)
    file_level.setdefault("project_name", _clean(inputs.get("project_name")))
    cmt_text, w = write_cmt(meta_rows, file_level)
    warnings += w

    bankit_text = make_bankit_table(meta_rows, cds_stats)
    src_text = write_source_src(meta_rows, genomes)

    out_root = os.path.abspath(inputs.get("out_root")
                               or os.path.join(os.path.dirname(
                                   os.path.abspath(__file__)), "packages"))
    pkg_id = inputs.get("package_id") or _make_package_id()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}", pkg_id):
        raise BuildError("非法 package_id: %r" % pkg_id)
    pkg_dir = os.path.join(out_root, pkg_id)
    if os.path.isdir(pkg_dir):
        # 同一 id 重跑：目录内只允许本函数生成的已知文件，直接覆盖。
        pass
    os.makedirs(pkg_dir, exist_ok=True)

    _write(os.path.join(pkg_dir, "sequences.fsa"), fsa_text)
    if tbl_text:
        _write(os.path.join(pkg_dir, "featuretable.tbl"), tbl_text)
    _write(os.path.join(pkg_dir, "template.sbt"), sbt_text)
    _write(os.path.join(pkg_dir, "source.src"), src_text)
    _write(os.path.join(pkg_dir, "comments.cmt"), cmt_text)
    _write(os.path.join(pkg_dir, "bankit_metadata.tsv"), bankit_text)

    # t2a_bin：显式传入（哪怕 None）优先；未给该键时才看 env。
    # suvtk_bin：已弃用（vendor 化），不再读 SUVTK_BIN env；显式传入仅触发提示。
    t2a_bin = inputs.get("t2a_bin")
    if "t2a_bin" not in inputs:
        t2a_bin = os.environ.get("TABLE2ASN_BIN", "").strip() or None
    suvtk_bin = inputs.get("suvtk_bin")
    engine_result = run_generation_engine(
        pkg_dir, pkg_id, t2a_bin=t2a_bin, suvtk_bin=suvtk_bin,
        rows=meta_rows, file_level=file_level, source_kind=source_kind)
    warnings += engine_result.get("warnings") or []
    table2asn_status = engine_result.get("table2asn")
    val = engine_result.get("val") or {"errors": [], "warnings": []}
    t2a_tail = engine_result.get("tail") or ""

    counts = {
        "sequences": len(genomes),
        "cds": sum(v[0] for v in cds_stats.values()),
        "cds_bases": sum(v[1] for v in cds_stats.values()),
        "metadata_rows": len(meta_rows),
    }
    submission_fields = {
        "project_name": _clean(inputs.get("project_name")),
        "submitter_name": _clean(inputs.get("submitter_name")),
        "submitter_email": _clean(inputs.get("submitter_email")),
        "affiliation": _clean(inputs.get("affiliation")),
        "authors": _authors_list(inputs.get("authors")),
        "pub_status": pub_status,
        "ref_title": _clean(file_level.get("ref_title")),
        "ref_journal": _clean(file_level.get("ref_journal")),
        "ref_year": _clean(file_level.get("ref_year")),
        "doi": _clean(file_level.get("doi")),
        "submitter_phone": _clean(file_level.get("submitter_phone")),
        "hold_until": hold_until,
    }
    manifest = {
        "package_id": pkg_id,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "user_id": _clean(inputs.get("user_id")),
        "owner": _clean(inputs.get("owner")),
        "input_mode": inputs.get("input_mode") or "upload",
        "genome_type": genome_type,
        "source_kind": source_kind,
        "cmt_type": cmt_type_for(source_kind),
        "transl_table": int(transl_table),
        "project_name": submission_fields["project_name"],
        "submitter_name": submission_fields["submitter_name"],
        "submitter_email": submission_fields["submitter_email"],
        "affiliation": submission_fields["affiliation"],
        "authors": submission_fields["authors"],
        "pub_status": pub_status,
        "ref_title": submission_fields["ref_title"],
        "ref_journal": submission_fields["ref_journal"],
        "ref_year": submission_fields["ref_year"],
        "doi": submission_fields["doi"],
        "submitter_phone": submission_fields["submitter_phone"],
        "hold_until": hold_until,
        "citation_line": citation_line(submission_fields),
        "submission_fields": submission_fields,
        "file_level": _file_level_snapshot(file_level),
        "counts": counts,
        "files": _collect_files(pkg_dir),
        "engine": engine_result.get("engine") or "table2asn",
        "suvtk_status": engine_result.get("suvtk_status") or "not_configured",
        "table2asn": table2asn_status,
        "val": val,
        "warnings": _uniq(warnings),
        "table2asn_output_tail": t2a_tail,
        "partial_cds": _partial_manifest(partial_report),
        "metadata": [{k: v for k, v in row.items() if k != "line_no"}
                     for row in meta_rows],
        "miuvig_package": MIUVIG_PACKAGE,
        "revisions": 0,
        "revision_log": [],
    }
    # 批量出包（波 2 · C）：只追加新键，绝不覆盖核心 manifest 字段。
    for key, value in (inputs.get("manifest_extra") or {}).items():
        if _clean(key) and key not in manifest:
            manifest[key] = value
    _write(os.path.join(pkg_dir, "README.txt"), _readme_text(manifest))
    manifest["files"] = _collect_files(pkg_dir)
    _write(os.path.join(pkg_dir, "package.json"),
           json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    manifest["package_dir"] = pkg_dir
    return manifest


if __name__ == "__main__":  # pragma: no cover - 手动冒烟入口
    import argparse

    ap = argparse.ArgumentParser(description="Build an NCBI submission package")
    ap.add_argument("--fasta", required=True)
    ap.add_argument("--orfs", default="")
    ap.add_argument("--metadata", default="")
    ap.add_argument("--genome-type", default="RNA", choices=("RNA", "DNA"))
    ap.add_argument("--source-kind", default=DEFAULT_SOURCE_KIND,
                    choices=SOURCE_KINDS,
                    help="isolate=Genome-Assembly-Data（默认）; "
                         "metagenome=MIUVIG:5.0-Data")
    ap.add_argument("--project-name", default="")
    ap.add_argument("--submitter-name", default="")
    ap.add_argument("--submitter-email", default="")
    ap.add_argument("--affiliation", default="")
    ap.add_argument("--authors", default="")
    ap.add_argument("--out-root", default="")
    ap.add_argument("--table2asn", default=os.environ.get("TABLE2ASN_BIN", ""))
    args = ap.parse_args()

    with open(args.fasta, "r", encoding="utf-8-sig", errors="replace") as fh:
        fasta_text = fh.read()
    genomes = {sanitize_seqid(n): s for n, _d, s in parse_fasta(fasta_text,
                                                               args.fasta)}
    meta_rows = []
    if args.metadata:
        meta_rows, _w = load_metadata_tsv(args.metadata)
    cds_rows = []
    if args.orfs:
        with open(args.orfs, "r", encoding="utf-8-sig", errors="replace") as fh:
            _h, rows = parse_tsv_text(fh.read(), args.orfs)
        cds_rows, _w = orfs_to_cds_rows(rows, args.orfs)
    result = build_package({
        "genomes": genomes, "meta_rows": meta_rows, "cds_rows": cds_rows,
        "genome_type": args.genome_type, "source_kind": args.source_kind,
        "project_name": args.project_name,
        "submitter_name": args.submitter_name,
        "submitter_email": args.submitter_email,
        "affiliation": args.affiliation, "authors": args.authors,
        "out_root": args.out_root or None, "t2a_bin": args.table2asn or None,
    })
    print(json.dumps({k: result[k] for k in
                      ("package_id", "package_dir", "table2asn", "val",
                       "counts")}, ensure_ascii=False, indent=2))

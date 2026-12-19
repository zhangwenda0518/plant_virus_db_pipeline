#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ncbi_fetch.py -- NCBI accession 元数据回填 + 参考底稿（波 2 · B）。

只用标准库（``urllib.request`` + ``xml.etree.ElementTree``），不依赖
requests / biopython。服务端 Python 3.8；不要用 3.9+ 语法。

E-utilities 约定
----------------
* 基座 ``https://eutils.ncbi.nlm.nih.gov/entrez/eutils/``；测试/离线可用
  环境变量 ``NCBI_EUTILS_BASE`` 指向本地 mock server。
* 公共查询参数：``tool=ncbisub``；``email`` 取 ``NCBI_EMAIL``（缺省不传）；
  ``api_key`` 取 ``NCBI_API_KEY``（缺省不传）。
* 无 ``NCBI_API_KEY`` 时每次请求前 ``time.sleep(0.34)``（NCBI 允许
  3 请求/秒）；有 key 不 sleep。
* 单次 HTTP 超时 20 秒；网络不可达/超时/解析失败抛 :class:`FetchError`，
  由 :func:`fetch_rows` 收进 ``errors``，不影响其它 accession，也不会
  让 HTTP 服务失败。

支持三类 accession
--------------------
* ``SAMN…`` / ``SAME…``  -> efetch ``db=biosample``
* ``SRR…`` / ``ERR…`` / ``DRR…`` -> efetch ``db=sra``（再链到 BioSample）
* GenBank / RefSeq（如 ``NC_001616.1``、``MN908947.3``）-> efetch
  ``db=nuccore`` ``rettype=gb`` ``retmode=text``

BioSample 属性映射
------------------
``collection date`` -> collection_date、``geographic location`` -> country、
``geo_loc_name`` -> geo_loc_name、``host`` / ``isolate`` / ``strain`` /
``isolation source`` / ``lat lon`` 按同名转我们列；映射不到的属性原样
收进 ``note``，前缀 ``biosample attr:``，总长截断 200 字。
"""

from __future__ import annotations

import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import build_submission as bs

#: 官方 eutils 基座（含结尾斜杠）
DEFAULT_EUTILS_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"

#: 单次 HTTP 读超时（秒）
HTTP_TIMEOUT = 20

#: eutils 公共 tool 名
EUTILS_TOOL = "ncbisub"

#: 无 api_key 时的请求间隔（NCBI 上限 3 req/s）
NO_KEY_SLEEP_SEC = 0.34

#: BioSample 未映射属性写进 note 的最大长度
NOTE_LIMIT = 200

BIOSAMPLE_PREFIXES = ("SAMN", "SAME")
SRA_PREFIXES = ("SRR", "ERR", "DRR")

#: nuccore accession：1-6 个字母 + 可选下划线 + >=5 位数字 + 可选 .版本
NUCCORE_RE = re.compile(r"^[A-Z]{1,6}_?\d{5,}(?:\.[0-9]+)?$")

#: BioSample 属性名（规范化后）-> 我们 metadata 列
BIOSAMPLE_ATTR_MAP = {
    "collection date": "collection_date",
    "geographic location": "country",
    "geo loc name": "geo_loc_name",
    "country": "country",
    "host": "host",
    "isolate": "isolate",
    "strain": "strain",
    "isolation source": "isolation_source",
    "lat lon": "lat_lon",
}


class FetchError(Exception):
    """单个 accession 的拉取/解析失败（fetch_rows 会收集，不向外抛）。"""


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def eutils_base() -> str:
    """当前 eutils 基座（env 覆盖用于本地 mock / 离线测试）。"""
    raw = (os.environ.get("NCBI_EUTILS_BASE", "").strip()
           or DEFAULT_EUTILS_BASE)
    return raw.rstrip("/") + "/"


def _clean(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _api_key() -> str:
    return os.environ.get("NCBI_API_KEY", "").strip()


def _throttle() -> None:
    """无 api_key 时请求前 sleep；测试 monkeypatch ``time.sleep`` 断言。"""
    if _api_key():
        return
    time.sleep(NO_KEY_SLEEP_SEC)


def _params(db: str, **extra) -> dict:
    params = {"db": db, "tool": EUTILS_TOOL}
    email = os.environ.get("NCBI_EMAIL", "").strip()
    if email:
        params["email"] = email
    key = _api_key()
    if key:
        params["api_key"] = key
    params.update(extra)
    return params


def _get(endpoint: str, params: dict, label: str) -> bytes:
    """GET eutils；失败抛 :class:`FetchError`（错误文本不含 api_key）。"""
    url = eutils_base() + endpoint + "?" + urllib.parse.urlencode(params)
    _throttle()
    try:
        with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT) as resp:
            status = int(getattr(resp, "status", 200))
            data = resp.read()
    except urllib.error.HTTPError as exc:
        raise FetchError("NCBI %s 返回 HTTP %s" % (label, exc.code)) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise FetchError("NCBI %s 网络不可达/超时（%ss）: %s"
                         % (label, HTTP_TIMEOUT, exc)) from exc
    if status != 200:
        raise FetchError("NCBI %s 返回 HTTP %s" % (label, status))
    if not data or not data.strip():
        raise FetchError("NCBI %s 返回空响应" % label)
    return data


# ---------------------------------------------------------------------------
# XML helpers
# ---------------------------------------------------------------------------
def _local(tag) -> str:
    return str(tag or "").rsplit("}", 1)[-1]


def _iter_named(root, name: str):
    return [el for el in root.iter() if _local(el.tag) == name]


def _first_named(root, name: str):
    for el in root.iter():
        if _local(el.tag) == name:
            return el
    return None


def _element_text(el) -> str:
    if el is None:
        return ""
    return _clean("".join(el.itertext()))


def _parse_xml(data: bytes, label: str):
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise FetchError("NCBI %s XML 解析失败: %s" % (label, exc)) from exc


def _blank_row(sequence_name: str) -> dict:
    row = dict((field, "") for field in bs.SEQUENCE_FIELDS)
    row["sequence_name"] = sequence_name
    return row


def _normalise_attr_name(value: str) -> str:
    return re.sub(r"[\s_]+", " ", _clean(value).lower()).strip()


# ---------------------------------------------------------------------------
# BioSample
# ---------------------------------------------------------------------------
def _biosample_organism(sample) -> str:
    for el in sample.iter():
        if _local(el.tag) != "Organism":
            continue
        name = _clean(el.get("taxonomy_name"))
        if not name:
            name = _element_text(_first_named(el, "OrganismName"))
        if not name:
            name = _element_text(el)
        if name:
            return name
    # 极少数 XML 只用 Description/OrganismName
    for el in sample.iter():
        if _local(el.tag) == "OrganismName":
            name = _element_text(el)
            if name:
                return name
    return ""


def parse_biosample_xml(data: bytes, accession: str = "",
                        warnings: list = None) -> dict:
    """BioSample efetch XML -> metadata row（字段同 SEQUENCE_FIELDS）。"""
    root = _parse_xml(data, "biosample %s" % accession)
    samples = _iter_named(root, "BioSample")
    if not samples:
        raise FetchError("BioSample %s 响应中没有 <BioSample> 节点" % accession)
    sample = samples[0]
    acc = (_clean(sample.get("accession")) or _clean(accession)).upper()
    row = _blank_row(acc)
    row["organism"] = _biosample_organism(sample)

    note_bits, note_len = [], 0
    for el in sample.iter():
        if _local(el.tag) != "Attribute":
            continue
        raw_name = (el.get("attribute_name") or el.get("display_name")
                    or el.get("harmonized_name") or "")
        value = _element_text(el)
        if not _clean(raw_name) or not value:
            continue
        field = BIOSAMPLE_ATTR_MAP.get(_normalise_attr_name(raw_name))
        if field:
            if row.get(field):
                row[field] = row[field] + "; " + value
            else:
                row[field] = value
            continue
        # 未映射属性 -> note（原样，截断）
        if note_len >= NOTE_LIMIT:
            continue
        bit = "%s=%s" % (_clean(raw_name), value)
        if note_len + len(bit) + 2 > NOTE_LIMIT:
            bit = bit[:max(0, NOTE_LIMIT - note_len - 2)]
        if bit:
            note_bits.append(bit)
            note_len += len(bit) + 2
    if note_bits:
        row["note"] = ("biosample attr: " + "; ".join(note_bits))[:NOTE_LIMIT]

    if not row["organism"]:
        row["organism"] = bs.UNCLASSIFIED_ORGANISM
        if warnings is not None:
            warnings.append("BioSample %s 未提供 organism，使用占位 %r"
                            % (acc, bs.UNCLASSIFIED_ORGANISM))
    return row


def fetch_biosample(acc: str, warnings: list = None) -> dict:
    """efetch db=biosample -> 单行 metadata（失败抛 FetchError）。"""
    acc = _clean(acc).upper()
    params = _params("biosample", id=acc, retmode="xml")
    data = _get("efetch.fcgi", params, "biosample %s" % acc)
    return parse_biosample_xml(data, acc, warnings)


# ---------------------------------------------------------------------------
# SRA run -> BioSample 链
# ---------------------------------------------------------------------------
def parse_sra_xml(data: bytes, accession: str = "",
                  warnings: list = None) -> tuple:
    """SRA efetch XML -> (run_acc, biosample_acc, organism)。

    只取 EXPERIMENT_PACKAGE / SAMPLE 里的信息，不解析 reads。
    """
    root = _parse_xml(data, "sra %s" % accession)
    biosample_acc, organism, run_acc = "", "", ""
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "EXTERNAL_ID" and not biosample_acc:
            text = _element_text(el).upper()
            namespace = _clean(el.get("namespace")).lower()
            if text.startswith(BIOSAMPLE_PREFIXES) and (
                    not namespace or namespace == "biosample"):
                biosample_acc = text
        elif tag == "SCIENTIFIC_NAME" and not organism:
            organism = _element_text(el)
        elif tag == "RUN" and not run_acc:
            run_acc = _clean(el.get("accession")).upper()
    if not biosample_acc:
        # 兜底：任何形如 SAM[NED]\d+ 的文本
        for el in root.iter():
            text = _clean("".join(el.itertext())).upper()
            if re.match(r"^SAM[NED][0-9]+$", text):
                biosample_acc = text
                break
    if not run_acc:
        run_acc = _clean(accession).upper()
    if not (organism or biosample_acc):
        raise FetchError("SRA %s 响应中没有 SAMPLE/EXPERIMENT 信息"
                         % accession)
    return run_acc, biosample_acc, organism


def fetch_sra_run(acc: str, warnings: list = None) -> dict:
    """efetch db=sra -> row（sequence_name=SRR 号），再链 fetch_biosample。"""
    acc = _clean(acc).upper()
    params = _params("sra", id=acc, retmode="xml")
    data = _get("efetch.fcgi", params, "sra %s" % acc)
    run_acc, biosample_acc, organism = parse_sra_xml(data, acc, warnings)

    row = _blank_row(run_acc or acc)
    if organism:
        row["organism"] = organism
    if biosample_acc:
        try:
            bio = fetch_biosample(biosample_acc, warnings)
        except FetchError as exc:
            if warnings is not None:
                warnings.append("SRA %s 链到 BioSample %s 失败: %s"
                                % (row["sequence_name"], biosample_acc, exc))
        else:
            for field in bs.SEQUENCE_FIELDS:
                if field in ("sequence_name", "organism"):
                    continue
                if bio.get(field) and not row.get(field):
                    row[field] = bio[field]
            if not row["organism"]:
                row["organism"] = bio.get("organism") or ""
            row["bio_sample"] = bio.get("bio_sample") or biosample_acc
    elif warnings is not None:
        warnings.append("SRA %s 未找到 BioSample accession，仅使用 run 自带 "
                        "organism" % (run_acc or acc))
    if not row.get("bio_sample"):
        row["bio_sample"] = biosample_acc
    if not row["organism"]:
        row["organism"] = bs.UNCLASSIFIED_ORGANISM
        if warnings is not None:
            warnings.append("SRA %s 没有 organism，使用占位 %r"
                            % (row["sequence_name"], bs.UNCLASSIFIED_ORGANISM))
    return row


# ---------------------------------------------------------------------------
# nuccore (GenBank flatfile)
# ---------------------------------------------------------------------------
_GB_TOP_RE = re.compile(r"^([A-Z][A-Z ]+?)\s{2,}(.*)$")
_GB_SOURCE_QUAL_RE = re.compile(r"^\s{15,}/([A-Za-z0-9_]+)=(.*)$")
_GB_FEATURE_RE = re.compile(r"^\s{5}(\S+)\s")


def _gb_definition(text: str) -> str:
    m = re.search(r"^DEFINITION\s+(.*?)^(?=\S)", text + "\n", re.MULTILINE
                  | re.DOTALL)
    if not m:
        return ""
    return _clean(m.group(1))


def _gb_source_qualifiers(text: str) -> dict:
    """FEATURES 里第一个 source feature 的 qualifiers -> dict。

    多行引号值（rare）按续行拼接；重复 key 保留首个（note 例外：拼接）。
    """
    lines = str(text or "").splitlines()
    try:
        start = next(i for i, ln in enumerate(lines)
                     if ln.startswith("FEATURES"))
    except StopIteration:
        return {}
    current, in_source = "", False
    quals = {}
    i = start + 1
    while i < len(lines):
        line = lines[i]
        if line.startswith("ORIGIN") or line.startswith("//"):
            break
        feats = _GB_FEATURE_RE.match(line)
        if feats:
            current = feats.group(1)
            in_source = (current == "source")
            i += 1
            continue
        if in_source:
            q = _GB_SOURCE_QUAL_RE.match(line)
            if q:
                key, value = q.group(1), q.group(2).strip()
                if len(value) >= 2 and value.startswith('"') and \
                        not value.endswith('"'):
                    # 多行引号值
                    parts = [value[1:]]
                    i += 1
                    while i < len(lines):
                        nxt = lines[i]
                        if not nxt.startswith(" "):
                            break
                        seg = nxt.strip()
                        if seg.endswith('"'):
                            parts.append(seg[:-1])
                            break
                        parts.append(seg)
                        i += 1
                    value = _clean(" ".join(parts))
                elif len(value) >= 2 and value.startswith('"') and \
                        value.endswith('"'):
                    value = _clean(value[1:-1])
                else:
                    value = _clean(value)
                if value:
                    if key in quals:
                        if key == "note":
                            quals[key] = quals[key] + "; " + value
                    else:
                        quals[key] = value
        i += 1
    return quals


def parse_nuccore_text(text: str, accession: str = "") -> dict:
    """GenBank flatfile 文本 -> metadata row（额外带 accession/definition）。"""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if "LOCUS" not in text[:4000]:
        head = _clean(text[:200]) or "(空)"
        raise FetchError("NCBI 未返回 GenBank 记录（accession 不存在？）: %s"
                         % head)
    locus = ""
    m = re.search(r"^LOCUS\s+(\S+)", text, re.MULTILINE)
    if m:
        locus = m.group(1)
    version = ""
    m = re.search(r"^VERSION\s+(\S+)", text, re.MULTILINE)
    if m:
        version = m.group(1)
    definition = _gb_definition(text)
    quals = _gb_source_qualifiers(text)

    name = version or locus or _clean(accession)
    row = _blank_row(name)
    row["accession"] = name
    row["locus"] = locus
    row["definition"] = definition
    row["organism"] = quals.get("organism", "")
    row["isolate"] = quals.get("isolate", "")
    row["strain"] = quals.get("strain", "")
    row["mol_type"] = quals.get("mol_type", "")
    row["host"] = quals.get("host", "")
    row["collection_date"] = quals.get("collection_date", "")
    row["country"] = quals.get("country", "")
    row["geo_loc_name"] = quals.get("geo_loc_name", "")
    row["lat_lon"] = quals.get("lat_lon", "")
    row["isolation_source"] = quals.get("isolation_source", "")
    row["note"] = quals.get("note", "")
    if not row["organism"]:
        row["organism"] = bs.UNCLASSIFIED_ORGANISM
    return row


def fetch_nuccore(acc: str):
    """efetch db=nuccore rettype=gb retmode=text -> (row, GenBank 全文)。"""
    acc = _clean(acc).upper()
    params = _params("nuccore", id=acc, rettype="gb", retmode="text")
    data = _get("efetch.fcgi", params, "nuccore %s" % acc)
    text = data.decode("utf-8", "replace")
    return parse_nuccore_text(text, acc), text


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------
def classify_accession(acc: str) -> str:
    """-> ``biosample`` / ``sra`` / ``nuccore`` / ``""``（未知前缀）。"""
    value = _clean(acc).upper()
    if value.startswith(BIOSAMPLE_PREFIXES):
        return "biosample"
    if value.startswith(SRA_PREFIXES):
        return "sra"
    if NUCCORE_RE.match(value):
        return "nuccore"
    return ""


def fetch_rows(accessions) -> tuple:
    """批量拉取 -> ``(rows, warnings, errors)``。

    * rows: metadata 行（dict，字段同 ``bs.SEQUENCE_FIELDS``）
    * warnings: 非致命降级（BioSample 缺 organism、SRA 链失败等）
    * errors: 单条 accession 失败 / 未知前缀（不抛异常，调用方继续）

    返回的 rows 顺序与输入顺序一致（重复 accession 只取首次）。
    """
    rows, warnings, errors = [], [], []
    accs = []
    for raw in accessions or []:
        value = _clean(raw)
        if value and value not in accs:
            accs.append(value)
        elif value:
            warnings.append("accession %s 重复，已跳过" % value)
    if not accs:
        errors.append("没有提供 accession")
        return rows, warnings, errors

    for acc in accs:
        kind = classify_accession(acc)
        if not kind:
            errors.append("%s: 未知 accession 前缀（支持 SAMN/SAME、"
                          "SRR/ERR/DRR、GenBank/RefSeq）" % acc)
            continue
        try:
            if kind == "biosample":
                row = fetch_biosample(acc, warnings)
            elif kind == "sra":
                row = fetch_sra_run(acc, warnings)
            else:
                row, _gb = fetch_nuccore(acc)
        except FetchError as exc:
            errors.append("%s: %s" % (acc, exc))
            warnings.append("accession %s 拉取失败，已跳过（见 errors）" % acc)
            continue
        rows.append(row)
    return rows, warnings, errors


def rows_to_metadata_tsv(rows) -> str:
    """rows -> metadata TSV 文本（列顺序 = ``bs.SEQUENCE_FIELDS``）。

    生成的文本可直接作为 ``/api/build`` / ``/api/pipeline`` 的
    ``metadata_tsv_upload``。
    """
    header = list(bs.SEQUENCE_FIELDS)
    lines = ["\t".join(header)]
    for row in rows or []:
        values = []
        for field in header:
            if field == "sequence_name":
                value = _clean(row.get("sequence_name") or row.get("seqid")
                               or row.get("accession"))
            else:
                value = _clean(row.get(field))
            values.append(value.replace("\t", " ").replace("\n", " "))
        if not values[0]:
            continue
        lines.append("\t".join(values))
    return "\n".join(lines) + "\n"

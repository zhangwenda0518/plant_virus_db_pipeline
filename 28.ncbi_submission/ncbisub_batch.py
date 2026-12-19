#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ncbisub_batch.py -- 批量出包（波 2 · C）。

按 metadata 的分组键把一份 FASTA + metadata 拆成多个独立提交包：

* 分组键 ``isolate``，缺省回退 ``organism``，两者都空 -> ``unbatched``；
* 每条分组只保留 ``sequence_name`` 匹配的 genome / CDS 子集，复用
  :func:`build_submission.build_package` 出独立包；
* 子包 manifest 增加 ``batch_id`` / ``group_key``（台账据此记录批次）；
* 没有匹配 genome 的分组只记 warning 并跳过；全部组失败抛
  :class:`build_submission.BuildError`（API 映射 400）。

批次记录落盘在 ``NCBISUB_BATCHES_DIR``（默认模块目录 ``batches/``，不在
``packages/`` 下，不受 2 小时 TTL 清理）：

    <batch_id>/batch.json
    <batch_id>/batch_bankit_metadata.tsv
    <batch_id>/README.txt

服务端 Python 3.8；不要用 3.9+ 语法。
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import tempfile
import time

import build_submission as bs
import ncbisub_common as common

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))

#: 批次目录下的文件
BATCH_RECORD = "batch.json"
BATCH_BANKIT = "batch_bankit_metadata.tsv"
BATCH_README = "README.txt"

#: 没有 isolate/organism 时的分组名
UNBATCHED = "unbatched"

BATCH_ID_RE = re.compile(r"^batch_[A-Za-z0-9][A-Za-z0-9._-]{0,70}$")


def _clean(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def batches_dir() -> str:
    raw = (os.environ.get("NCBISUB_BATCHES_DIR", "").strip()
           or os.path.join(MODULE_DIR, "batches"))
    os.makedirs(raw, exist_ok=True)
    return raw


def new_batch_id() -> str:
    return "batch_%s_%s" % (time.strftime("%Y%m%d_%H%M%S"),
                            secrets.token_hex(3))


def _owner_component(owner: str) -> str:
    try:
        import pvdb_sso
        return pvdb_sso.owner_dir_name(owner)
    except Exception:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", (owner or "").strip())
        return safe or "_anonymous"


def _batch_dir(batch_id: str, owner: str = "") -> str:
    """Per-user layout: batches/<owner>/<batch_id> (legacy flat fallback)."""
    if owner:
        return os.path.join(batches_dir(), _owner_component(owner), _clean(batch_id))
    return os.path.join(batches_dir(), _clean(batch_id))


def _resolve_batch_dir(batch_id: str) -> str:
    legacy = _batch_dir(batch_id)
    if os.path.isfile(os.path.join(legacy, BATCH_RECORD)):
        return legacy
    root = batches_dir()
    try:
        for name in os.listdir(root):
            nested = os.path.join(root, name, _clean(batch_id))
            if os.path.isfile(os.path.join(nested, BATCH_RECORD)):
                return nested
    except OSError:
        pass
    return legacy


def _batch_record_path(batch_id: str) -> str:
    if not BATCH_ID_RE.match(_clean(batch_id)):
        raise bs.BuildError("非法 batch_id: %r" % (batch_id,))
    return os.path.join(_resolve_batch_dir(batch_id), BATCH_RECORD)


def _atomic_write(path: str, text: str) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".batch_", dir=directory)
    os.close(fd)
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text if text is not None else "")
        common.replace_with_retry(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# 分组
# ---------------------------------------------------------------------------
def group_key_for(row: dict) -> str:
    """分组键：isolate > organism > ``unbatched``。"""
    row = row or {}
    return (_clean(row.get("isolate")) or _clean(row.get("organism"))
            or UNBATCHED)


def group_meta_rows(meta_rows, genomes) -> tuple:
    """metadata 行 + genomes -> ``(groups, warnings)``。

    groups 保持首次出现顺序，每项::

        {"group_key": str, "rows": [...], "seqids": [...]}

    没有任何 metadata 行的序列单独归入 ``unbatched`` 组（占位 organism），
    避免静默丢序列。
    """
    groups, index, warnings = [], {}, []
    genome_ids = [bs.sanitize_seqid(name) for name in (genomes or {})]
    genome_set = set(genome_ids)
    used = set()
    for row in meta_rows or []:
        seqid = bs.sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        key = group_key_for(row)
        group = index.get(key)
        if group is None:
            group = {"group_key": key, "rows": [], "seqids": []}
            index[key] = group
            groups.append(group)
        group["rows"].append(row)
        if seqid in genome_set:
            if seqid not in group["seqids"]:
                group["seqids"].append(seqid)
            used.add(seqid)
        else:
            warnings.append("分组 %r 的 metadata 行 %s 没有匹配的序列，"
                            "已忽略该行" % (key, seqid))

    leftover = [seqid for seqid in genome_ids if seqid not in used]
    if leftover:
        group = index.get(UNBATCHED)
        if group is None:
            group = {"group_key": UNBATCHED, "rows": [], "seqids": []}
            index[UNBATCHED] = group
            groups.append(group)
        for seqid in leftover:
            group["rows"].append({
                "sequence_name": seqid, "seqid": seqid,
                "organism": bs.UNCLASSIFIED_ORGANISM,
            })
            group["seqids"].append(seqid)
        warnings.append("有 %d 条序列没有 metadata 行，已归入 %r 组"
                        % (len(leftover), UNBATCHED))
    return groups, warnings


# ---------------------------------------------------------------------------
# bankit / README
# ---------------------------------------------------------------------------
def merge_bankit_texts(texts) -> str:
    """各组 bankit_metadata.tsv 文本 -> 合并文本（唯一表头 + 全部行）。

    ``build_package`` 为每个子包各写一份带表头的 bankit TSV；合并时必须
    逐份跳过表头，只保留第一份的表头（wave 2 审读发现的实现偏差）。
    """
    header, rows = None, []
    for text in texts or []:
        lines = [line for line in str(text or "").splitlines()
                 if line.strip()]
        if not lines:
            continue
        if header is None:
            header = lines[0]
        rows.extend(lines[1:])
    if header is None:
        return ""
    return "\n".join([header] + rows) + "\n"


def _batch_readme(record: dict) -> str:
    lines = [
        "NCBI submission batch / NCBI 批量提交包",
        "=" * 60,
        "Batch ID   : %s" % record.get("batch_id", ""),
        "Created    : %s" % record.get("created", ""),
        "Packages   : %d" % len(record.get("packages") or []),
        "Skipped    : %d" % len(record.get("skipped") or []),
        "",
        "分组规则 / Grouping",
        "-------------------",
        "metadata 行按 isolate 分组；isolate 为空时回退 organism；都为空的",
        "序列归入 'unbatched'。每组生成一个独立提交包。",
        "",
        "子包 / Packages",
        "---------------",
    ]
    for pkg in record.get("packages") or []:
        lines.append("- %s  group_key=%r  sequences=%s  val_errors=%s"
                     % (pkg.get("pkg_id", ""), pkg.get("group_key", ""),
                        pkg.get("n_sequences", 0),
                        pkg.get("val_errors", 0)))
    if not record.get("packages"):
        lines.append("- (none)")
    skipped = record.get("skipped") or []
    if skipped:
        lines += ["", "跳过的分组 / Skipped groups", "-----------------------"]
        for item in skipped:
            lines.append("- %r: %s" % (item.get("group_key", ""),
                                       item.get("reason", "")))
    lines += [
        "",
        "batch_bankit_metadata.tsv 是各组 bankit_metadata.tsv 的合并表",
        "（唯一表头 + 全部数据行），可直接按 Sequence ID 过滤。",
        "",
        "Warnings / 警告 (%d)" % len(record.get("warnings") or []),
        "-------------------",
    ]
    warns = record.get("warnings") or []
    lines.extend(("- " + w for w in warns) if warns else ["- none"])
    lines.append("")
    return "\n".join(lines)


def _save_batch(record: dict, bankit_text: str) -> None:
    batch_id = record["batch_id"]
    directory = _batch_dir(batch_id, record.get("owner") or "")
    os.makedirs(directory, exist_ok=True)
    _atomic_write(os.path.join(directory, BATCH_BANKIT), bankit_text)
    _atomic_write(os.path.join(directory, BATCH_README), _batch_readme(record))
    _atomic_write(os.path.join(directory, BATCH_RECORD),
                  json.dumps(record, ensure_ascii=False, indent=2) + "\n")


def load_batch(batch_id: str):
    """读批次记录；不存在/非法 id 返回 None。"""
    try:
        path = _batch_record_path(batch_id)
    except bs.BuildError:
        return None
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            record = json.load(fh)
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def read_batch_text(batch_id: str, name: str) -> str:
    """读批次目录下的文本文件（name 只允许白名单）。"""
    if name not in (BATCH_BANKIT, BATCH_README):
        return ""
    try:
        path = os.path.join(os.path.dirname(_batch_record_path(batch_id)), name)
    except bs.BuildError:
        return ""
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


# ---------------------------------------------------------------------------
# 批量构建
# ---------------------------------------------------------------------------
def build_batch(inputs: dict) -> dict:
    """把一份上传输入拆组并逐组调用 :func:`bs.build_package`。

    返回::

        {
          "batch_id": str,
          "packages": [{pkg_id, group_key, n_sequences, val_errors}],
          "batch_bankit_rows": str,   # 合并后的 bankit TSV 文本
          "warnings": [...],
          "skipped": [{group_key, reason}],
          "manifests": [...],         # API 记台账用（不落 batch.json）
        }
    """
    inputs = dict(inputs or {})
    genomes = dict(inputs.get("genomes") or {})
    if not genomes:
        raise bs.BuildError("没有基因组序列（genomes 为空）")
    meta_rows = list(inputs.get("meta_rows") or [])
    if not meta_rows:
        raise bs.BuildError("批量构建需要 metadata（按 isolate/organism 分组）")
    cds_rows = list(inputs.get("cds_rows") or [])

    batch_id = inputs.get("batch_id") or new_batch_id()
    if not BATCH_ID_RE.match(batch_id):
        raise bs.BuildError("非法 batch_id: %r" % (batch_id,))

    groups, warnings = group_meta_rows(meta_rows, genomes)
    warnings = list(inputs.get("warnings") or []) + warnings
    packages, manifests, bankit_texts = [], [], []
    skipped = []

    for group in groups:
        key = group["group_key"]
        seqids = [seqid for seqid in group["seqids"] if seqid in genomes]
        if not seqids:
            warnings.append("分组 %r 的 metadata 没有匹配任何序列，已跳过"
                            % key)
            skipped.append({"group_key": key, "reason": "no matching genome"})
            continue
        sub_genomes = dict((seqid, genomes[seqid]) for seqid in seqids)
        sub_rows = [row for row in group["rows"]
                    if bs.sanitize_seqid(row.get("seqid")
                                         or row.get("sequence_name"))
                    in sub_genomes]
        sub_cds = [row for row in cds_rows
                   if bs.sanitize_seqid(row.get("seqid")) in sub_genomes]
        sub_inputs = dict(inputs)
        sub_inputs.pop("batch_id", None)
        sub_inputs.update({
            "genomes": sub_genomes,
            "meta_rows": sub_rows,
            "cds_rows": sub_cds,
            "warnings": ["批次 %s · 分组 %r" % (batch_id, key)],
            "manifest_extra": {"batch_id": batch_id, "group_key": key},
        })
        try:
            manifest = bs.build_package(sub_inputs)
        except bs.BuildError as exc:
            warnings.append("分组 %r 构建失败，已跳过: %s" % (key, exc))
            skipped.append({"group_key": key, "reason": str(exc)})
            continue
        for warn in manifest.get("warnings") or []:
            warnings.append("[%s] %s" % (key, warn))
        manifests.append(manifest)
        packages.append({
            "pkg_id": manifest["package_id"],
            "group_key": key,
            "n_sequences": int((manifest.get("counts") or {})
                               .get("sequences") or 0),
            "val_errors": len((manifest.get("val") or {}).get("errors") or []),
        })
        pdir = manifest.get("package_dir") or os.path.join(
            inputs.get("out_root") or "", manifest["package_id"])
        bankit_path = os.path.join(pdir, "bankit_metadata.tsv")
        if os.path.isfile(bankit_path):
            try:
                with open(bankit_path, "r", encoding="utf-8",
                          errors="replace") as fh:
                    bankit_texts.append(fh.read())
            except OSError:
                pass

    if not packages:
        reasons = "; ".join("%r: %s" % (item.get("group_key"),
                                        item.get("reason"))
                            for item in skipped) or "所有分组均无匹配序列"
        raise bs.BuildError("批量构建没有生成任何包（%s）" % reasons)

    bankit_text = merge_bankit_texts(bankit_texts)
    record = {
        "batch_id": batch_id,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "user_id": inputs.get("user_id") or "",
        "owner": inputs.get("owner") or "",
        "packages": packages,
        "skipped": skipped,
        "warnings": bs._uniq(warnings),
        "n_packages": len(packages),
    }
    _save_batch(record, bankit_text)
    return {
        "batch_id": batch_id,
        "packages": packages,
        "batch_bankit_rows": bankit_text,
        "warnings": record["warnings"],
        "skipped": skipped,
        "manifests": manifests,
        "record": record,
    }

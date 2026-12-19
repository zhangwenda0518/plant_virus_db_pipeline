#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ncbisub_ledger.py -- 提交台账（JSONL，突破 packages 的 2 小时 TTL）。

设计要点
--------
* 账本落盘在 ``ledger/ledger.jsonl``（一行一条 JSON），默认目录
  ``NCBISUB_LEDGER_DIR`` 或模块目录下 ``ledger/``。
* TTL 清理线程只扫 ``packages/``（见 ncbisub_api._sweep_expired_packages），
  账本目录不在其中，所以包过期删掉后台账仍然保留。
* 同一次构建的多次 rebuild 只保留一行：按 pkg_id 定位最后一行改写
  （``upsert``）；新包则追加一行。
* 并发：模块级 ``threading.Lock``；追加是单行 write，改写走临时文件 +
  ``os.replace``（原子）。
* 提交信息（bankit_submission_id / status / notes）由
  :func:`update_submission` 后续补写。

服务端 Python 3.8；不要用 3.9+ 语法。
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import tempfile
import threading
import time

import ncbisub_common as common

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))

LEDGER_FILENAME = "ledger.jsonl"

#: 提交状态白名单
SUBMISSION_STATUSES = ("draft", "submitted", "accepted", "rejected")
DEFAULT_SUBMISSION_STATUS = "draft"

#: update_submission 允许补写的字段
UPDATABLE_FIELDS = ("bankit_submission_id", "status", "notes", "accessions", "sequence_sha256")

LOCK = threading.Lock()

CSV_COLUMNS = (
    "pkg_id", "created", "updated", "project_name", "source_kind", "engine",
    "n_sequences", "organisms", "val_errors", "revisions",
    "bankit_submission_id", "status", "notes", "package_state",
)


def _clean(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def ledger_dir() -> str:
    p = (os.environ.get("NCBISUB_LEDGER_DIR", "").strip()
         or os.path.join(MODULE_DIR, "ledger"))
    os.makedirs(p, exist_ok=True)
    return p


def ledger_path() -> str:
    return os.path.join(ledger_dir(), LEDGER_FILENAME)


# ---------------------------------------------------------------------------
# 读写
# ---------------------------------------------------------------------------
def read_all() -> list:
    """读取全部条目（坏行跳过）。文件不存在返回 []。"""
    path = ledger_path()
    if not os.path.isfile(path):
        return []
    entries = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict) and item.get("pkg_id"):
                    entries.append(item)
    except OSError:
        return []
    return entries


def get(pkg_id: str):
    """按 pkg_id 取最后一条；没有则 None。"""
    pkg_id = _clean(pkg_id)
    if not pkg_id:
        return None
    found = None
    for entry in read_all():
        if entry.get("pkg_id") == pkg_id:
            found = entry
    return found


def _index_of(entries, pkg_id):
    idx = None
    for i, entry in enumerate(entries):
        if entry.get("pkg_id") == pkg_id:
            idx = i
    return idx


def _append_line(entry: dict) -> None:
    """单行 append（调用方必须持有 LOCK）。"""
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    with open(ledger_path(), "a", encoding="utf-8", newline="\n") as fh:
        fh.write(line)          # 一次 write，锁内不会出现半行


def _rewrite(entries) -> None:
    """整表原子改写（调用方必须持有 LOCK）。"""
    directory = ledger_dir()
    fd, tmp = tempfile.mkstemp(prefix=".ledger_", dir=directory)
    os.close(fd)
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            for entry in entries:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        common.replace_with_retry(tmp, ledger_path())
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def upsert(entry: dict) -> dict:
    """按 pkg_id 更新最后一行；不存在则追加。返回落盘后的条目。"""
    pkg_id = _clean(entry.get("pkg_id"))
    if not pkg_id:
        raise ValueError("ledger entry 缺少 pkg_id")
    with LOCK:
        entries = read_all()
        idx = _index_of(entries, pkg_id)
        if idx is None:
            merged = dict(entry)
            _append_line(merged)
            return merged
        merged = dict(entries[idx])
        for key, value in entry.items():
            if key in ("bankit_submission_id", "status", "notes") and \
                    not _clean(value):
                # 提交信息不因 rebuild 被空值冲掉
                continue
            merged[key] = value
        entries[idx] = merged
        _rewrite(entries)
        return merged


def update_submission(pkg_id: str, values: dict):
    """补写提交信息 -> 更新后的条目；pkg_id 不在台账里返回 None。"""
    pkg_id = _clean(pkg_id)
    if not pkg_id:
        return None
    values = dict(values or {})
    if "status" in values:
        status = _clean(values.get("status")).lower()
        if not status:
            values.pop("status")
        elif status not in SUBMISSION_STATUSES:
            raise ValueError("status 必须是 %s 之一，收到 %r"
                             % ("/".join(SUBMISSION_STATUSES), values.get("status")))
        else:
            values["status"] = status
    with LOCK:
        entries = read_all()
        idx = _index_of(entries, pkg_id)
        if idx is None:
            return None
        merged = dict(entries[idx])
        for field in UPDATABLE_FIELDS:
            if field not in values:
                continue
            if field in ("accessions", "sequence_sha256"):
                val = values.get(field)
                if val not in (None, "", [], {}):
                    merged[field] = val
            else:
                merged[field] = _clean(values.get(field))
        merged["updated"] = _now()
        entries[idx] = merged
        _rewrite(entries)
        return merged


# ---------------------------------------------------------------------------
# 从 manifest 生成条目
# ---------------------------------------------------------------------------
def entry_from_manifest(manifest: dict, previous: dict = None) -> dict:
    """build/rebuild 后的 manifest -> 台账条目（保留提交信息）。"""
    manifest = dict(manifest or {})
    counts = manifest.get("counts") or {}
    organisms = []
    for row in manifest.get("metadata") or []:
        org = _clean((row or {}).get("organism"))
        if org and org not in organisms:
            organisms.append(org)
    val = manifest.get("val") or {}
    try:
        n_seq = int(counts.get("sequences") or 0)
    except (TypeError, ValueError):
        n_seq = 0
    try:
        revisions = int(manifest.get("revisions") or 0)
    except (TypeError, ValueError):
        revisions = 0
    entry = {
        "pkg_id": _clean(manifest.get("package_id")),
        "created": _clean(manifest.get("created")) or _now(),
        "updated": _clean(manifest.get("updated")) or _now(),
        "user_id": _clean(manifest.get("user_id")),
        "project_name": _clean(manifest.get("project_name")),
        "source_kind": _clean(manifest.get("source_kind")),
        "engine": _clean(manifest.get("engine")),
        "n_sequences": n_seq,
        "organisms": organisms,
        "val_errors": len(val.get("errors") or []),
        "revisions": revisions,
        # 批量出包（波 2 · C）：子包记录所属批次与分组键（单包为空）
        "batch_id": _clean(manifest.get("batch_id")),
        "group_key": _clean(manifest.get("group_key")),
        "bankit_submission_id": "",
        "status": DEFAULT_SUBMISSION_STATUS,
        "notes": "",
    }
    if previous:
        for field in UPDATABLE_FIELDS:
            if previous.get(field):
                entry[field] = previous.get(field)
    return entry


def record(manifest: dict) -> dict:
    """build/rebuild 成功后自动调用：upsert 一行台账。"""
    pkg_id = _clean((manifest or {}).get("package_id"))
    if not pkg_id:
        return {}
    previous = get(pkg_id) or {}
    return upsert(entry_from_manifest(manifest, previous))


# ---------------------------------------------------------------------------
# 展示 / 导出
# ---------------------------------------------------------------------------
def sorted_entries() -> list:
    """时间倒序（updated > created）。"""
    entries = read_all()
    entries.sort(key=lambda e: (_clean(e.get("updated"))
                                or _clean(e.get("created"))), reverse=True)
    return entries


def status_badge(entry: dict) -> str:
    status = _clean((entry or {}).get("status")).lower()
    return status if status in SUBMISSION_STATUSES else DEFAULT_SUBMISSION_STATUS


def csv_text(entries, exists_fn=None) -> str:
    """条目 -> CSV 文本（UTF-8，无 BOM；调用方决定是否加 BOM）。"""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for entry in entries or []:
        pkg_id = _clean(entry.get("pkg_id"))
        exists = ""
        if exists_fn is not None:
            try:
                exists = "present" if exists_fn(pkg_id) else "expired"
            except Exception:  # pragma: no cover - 防御
                exists = ""
        writer.writerow([
            pkg_id,
            _clean(entry.get("created")),
            _clean(entry.get("updated")),
            _clean(entry.get("project_name")),
            _clean(entry.get("source_kind")),
            _clean(entry.get("engine")),
            entry.get("n_sequences", 0),
            "; ".join(_clean(o) for o in (entry.get("organisms") or [])),
            entry.get("val_errors", 0),
            entry.get("revisions", 0),
            _clean(entry.get("bankit_submission_id")),
            status_badge(entry),
            _clean(entry.get("notes")),
            exists,
        ])
    return buf.getvalue()

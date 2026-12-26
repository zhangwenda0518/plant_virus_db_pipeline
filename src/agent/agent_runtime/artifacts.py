# -*- coding: utf-8 -*-
"""Owner-scoped artifact store for large tool results and transcripts.

Compaction replaces oversized tool-result bodies with a short marker pointing
at an artifact ref; ``read_persisted_result`` can page the full text back.
Artifacts are content-addressed (sha256 prefix) and owner-scoped: one token /
owner cannot read another owner's artifacts.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Union

REF_RE = re.compile(r"^art_[0-9a-f]{16,32}$")
MAX_READ_CHARS = 50_000


def default_root() -> Path:
    env = os.environ.get("PVDB_AGENT_ARTIFACT_DIR", "").strip()
    if env:
        return Path(env)
    state = Path("/var/lib/pvdb-agent")
    if state.is_dir():
        return state / "agent_artifacts"
    return Path(tempfile.gettempdir()) / "pvdb_agent_artifacts"


def owner_key(token_id: Optional[str]) -> str:
    raw = str(token_id or "anonymous")
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:32]


class ArtifactStore:
    def __init__(self, root: Optional[Union[str, Path]] = None):
        self.root = Path(root) if root else default_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _paths(self, ref: str):
        return self.root / (ref + ".txt"), self.root / (ref + ".json")

    def put(self, text: str, *, owner: Optional[str] = None,
            label: str = "tool_result") -> Dict[str, Any]:
        body = str(text or "")
        digest = hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()
        ref = "art_" + digest[:24]
        text_path, meta_path = self._paths(ref)
        record = {
            "ref": ref, "chars": len(body), "sha256": digest, "label": str(label)[:80],
            "owner": owner_key(owner), "created_at": time.time(),
        }
        with self._lock:
            if not text_path.exists():
                tmp = text_path.with_suffix(".tmp")
                tmp.write_text(body, encoding="utf-8")
                tmp.replace(text_path)
            tmp_meta = meta_path.with_suffix(".tmp")
            tmp_meta.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            tmp_meta.replace(meta_path)
        return {"ref": ref, "path": str(text_path), "chars": len(body), "sha256": digest}

    def read(self, ref: str, *, owner: Optional[str] = None, offset: int = 0,
             limit: int = 12_000) -> Optional[Dict[str, Any]]:
        ref = str(ref or "").strip()
        if not REF_RE.fullmatch(ref):
            return None
        text_path, meta_path = self._paths(ref)
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if meta.get("owner") != owner_key(owner):
            return None
        try:
            body = text_path.read_text(encoding="utf-8")
        except OSError:
            return None
        offset = max(0, int(offset or 0))
        limit = max(1, min(MAX_READ_CHARS, int(limit or 12_000)))
        chunk = body[offset:offset + limit]
        next_offset = offset + len(chunk)
        return {
            "ref": ref, "label": meta.get("label") or "artifact",
            "chars": len(body), "offset": offset, "limit": limit,
            "text": chunk, "truncated": next_offset < len(body),
            "next_offset": next_offset if next_offset < len(body) else None,
        }

    def prune(self, *, max_age_days: float = 14.0, max_files: int = 5000) -> int:
        """Best-effort retention sweep (older than max_age_days or above max_files)."""
        cutoff = time.time() - max(1.0, float(max_age_days)) * 86400
        removed = 0
        try:
            metas = sorted(self.root.glob("art_*.json"), key=lambda p: p.stat().st_mtime)
        except OSError:
            return 0
        overflow = max(0, len(metas) - max(1, int(max_files)))
        for idx, meta_path in enumerate(metas):
            try:
                old = idx < overflow or meta_path.stat().st_mtime < cutoff
            except OSError:
                continue
            if not old:
                continue
            ref = meta_path.stem
            for path in (meta_path, self.root / (ref + ".txt")):
                try:
                    path.unlink()
                except OSError:
                    pass
            removed += 1
        return removed


def read_artifact_for_owner(args: Dict[str, Any], token_id: Optional[str]) -> Dict[str, Any]:
    """Handler helper shared by the read_persisted_result tool and tests."""
    ref = str(args.get("ref") or "").strip()
    try:
        offset = int(args.get("offset", 0) or 0)
        limit = int(args.get("limit", 12_000) or 12_000)
    except (TypeError, ValueError):
        raise ValueError("offset and limit must be integers")
    if offset < 0:
        raise ValueError("offset must be >= 0")
    if limit < 1 or limit > MAX_READ_CHARS:
        raise ValueError("limit must be 1..%d" % MAX_READ_CHARS)
    out = ArtifactStore().read(ref, owner=token_id, offset=offset, limit=limit)
    if out is None:
        raise LookupError("artifact %r not found for this owner or was pruned" % ref)
    return out

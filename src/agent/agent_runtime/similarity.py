# -*- coding: utf-8 -*-
"""Async sequence similarity search over the platform's reference (TaxaBLAST).

Implements the PhageAgent-style ``similarity_search`` / ``get_similarity_result``
pair on top of the existing ``src/tools/taxablast`` job API:

* submit 1-50 nucleotide (or protein, with ``task=blastp``) sequences; returns a
  ``search_id`` (``sim_<32 hex>``) immediately unless ``wait_seconds`` lets it
  finish inline;
* ``status`` ∈ queued | running | done | failed; ``outcome`` ∈ pending | hits |
  no_hits | failed; ``count`` is ``None`` until status=done;
* hits are paged (``page`` / ``page_size`` ≤ 200) and carry query, subject,
  pident, evalue, bitscore, alignment length, query coordinates, lineage,
  segment and isolate exemplar;
* results are kept 7 days.
"""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from .envelope import ToolError

MAX_SEQUENCES = 50
MAX_TOTAL_AA = 50_000
MAX_HITS_STORE = 2000
RETENTION_DAYS = 7
TASKS = ("blastn", "megablast", "dc-megablast", "blastp")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: Optional[datetime] = None) -> str:
    return (dt or _now()).strftime("%Y-%m-%dT%H:%M:%SZ")


class SimilarityService:
    def __init__(self, db_path: str, api: Any, *, taxablast_url: str,
                 public_base: str = ""):
        self.db_path = str(db_path)
        self.api = api
        self.taxablast_url = taxablast_url.rstrip("/")
        self.public_base = (public_base or "").rstrip("/")
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init()

    @contextmanager
    def _session(self):
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init(self) -> None:
        with self._session() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_similarity (
                    search_id TEXT PRIMARY KEY,
                    token_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    provider_job_id TEXT NOT NULL DEFAULT '',
                    request_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    created_ts REAL NOT NULL
                )
                """
            )
            # Documented 7-day retention applies to every status (done/failed too).
            conn.execute(
                "DELETE FROM agent_similarity WHERE created_ts < ?",
                (time.time() - RETENTION_DAYS * 86400.0,),
            )

    # -- input validation ------------------------------------------------
    @staticmethod
    def _parse_sequences(sequences: Any) -> Tuple[str, int]:
        items: List[Tuple[str, str]] = []
        if isinstance(sequences, str):
            text = sequences.strip()
            if not text:
                raise ToolError("invalid_arguments", "sequences must not be empty")
            if len(text) > 120_000:
                raise ToolError("invalid_arguments", "sequences FASTA text is too long (max 120000 chars)")
            name, buf = None, []
            for line in text.splitlines():
                line = line.strip()
                if line.startswith(">"):
                    if name is not None:
                        items.append((name, "".join(buf)))
                    name = line[1:].split()[0] if line[1:].strip() else ("q%d" % (len(items) + 1))
                    buf = []
                elif line:
                    buf.append(line.replace(" ", "").upper())
            if name is not None:
                items.append((name, "".join(buf)))
        elif isinstance(sequences, list):
            if not 1 <= len(sequences) <= MAX_SEQUENCES:
                raise ToolError("invalid_arguments", "sequences list must have 1-50 items")
            for i, item in enumerate(sequences):
                if not isinstance(item, dict) or not isinstance(item.get("sequence"), str):
                    raise ToolError("invalid_arguments", "each sequence item needs {id?, sequence}")
                sid = str(item.get("id") or ("q%d" % (i + 1))).strip()[:64]
                seq = re.sub(r"\s+", "", item["sequence"]).upper()
                if not seq:
                    raise ToolError("invalid_arguments", "sequence %d is empty" % (i + 1))
                items.append((sid or ("q%d" % (i + 1)), seq))
        else:
            raise ToolError("invalid_arguments", "sequences must be FASTA text or a list of {id, sequence}")
        if not items:
            raise ToolError("invalid_arguments", "no FASTA records found in sequences")
        if len(items) > MAX_SEQUENCES:
            raise ToolError("invalid_arguments", "at most 50 sequences per search")
        total = 0
        for sid, seq in items:
            if len(seq) < 10:
                raise ToolError("invalid_arguments", "sequence %r is shorter than 10 residues/bases" % sid)
            if len(seq) > 20_000:
                raise ToolError("invalid_arguments", "sequence %r is longer than 20000 residues/bases" % sid)
            total += len(seq)
        if total > MAX_TOTAL_AA:
            raise ToolError("invalid_arguments", "total sequence length exceeds %d" % MAX_TOTAL_AA)
        seen: Dict[str, int] = {}
        lines = []
        for sid, seq in items:
            clean = re.sub(r"[^A-Za-z0-9_.:-]", "_", sid) or "q"
            if clean in seen:
                seen[clean] += 1
                clean = "%s_%d" % (clean, seen[clean])
            else:
                seen[clean] = 0
            lines.append(">" + clean)
            lines.extend(seq[i:i + 70] for i in range(0, len(seq), 70))
        return "\n".join(lines) + "\n", len(items)

    # -- provider helpers -----------------------------------------------
    def _provider_get_json(self, url: str, params: Optional[Dict[str, Any]] = None) -> Any:
        fn = getattr(self.api, "get_json_url", None)
        if fn is not None:
            return fn(url, params)
        return self.api.get_json(url, params)

    @staticmethod
    def _is_expired(row: sqlite3.Row) -> bool:
        try:
            created_ts = float(row["created_ts"])
        except (TypeError, ValueError, KeyError, IndexError):
            return False
        return time.time() > created_ts + RETENTION_DAYS * 86400.0

    def _purge_expired(self) -> int:
        with self._session() as conn:
            cur = conn.execute(
                "DELETE FROM agent_similarity WHERE created_ts < ?",
                (time.time() - RETENTION_DAYS * 86400.0,),
            )
            return max(0, cur.rowcount)

    def _get_row(self, token_id: str, search_id: str) -> sqlite3.Row:
        with self._session() as conn:
            row = conn.execute("SELECT * FROM agent_similarity WHERE search_id=?",
                               (search_id,)).fetchone()
        if row is None or row["token_id"] != token_id:
            raise ToolError("not_found", "search_id %r not found for this token" % search_id)
        if self._is_expired(row):
            with self._session() as conn:
                conn.execute("DELETE FROM agent_similarity WHERE search_id=?", (search_id,))
            raise ToolError("not_found", "search result expired (kept 7 days)")
        return row

    def _update(self, search_id: str, **fields: Any) -> None:
        sets, vals = [], []
        for k, v in fields.items():
            sets.append("%s=?" % k)
            vals.append(v)
        sets.append("updated_at=?")
        vals.append(_iso())
        vals.append(search_id)
        with self._session() as conn:
            conn.execute("UPDATE agent_similarity SET %s WHERE search_id=?" % ", ".join(sets), vals)

    @staticmethod
    def _parse_hits(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
        hits: List[Dict[str, Any]] = []
        for f in payload.get("files") or []:
            for s in (f or {}).get("sequences") or []:
                query = s.get("qseqid") or s.get("query")
                raw = s.get("hits") or []
                if not raw and s.get("top_hit"):
                    raw = [s["top_hit"]]
                for h in raw:
                    ictv = h.get("sseq_ictv") or {}
                    hits.append({
                        "query": query,
                        "subject": h.get("sseqid"),
                        "pident": h.get("pident"),
                        "evalue": h.get("evalue"),
                        "bitscore": h.get("bitscore"),
                        "alignment_length": h.get("length"),
                        "qstart": h.get("qstart"),
                        "qend": h.get("qend"),
                        "lineage": ictv.get("lineage"),
                        "segment_name": ictv.get("segment_name"),
                        "isolate_exemplar": ictv.get("isolate_exemplar"),
                    })
        return hits

    def _refresh(self, search_id: str, wait_seconds: float = 0.0,
                 request_json: Optional[Dict[str, Any]] = None) -> sqlite3.Row:
        deadline = time.time() + max(0.0, min(30.0, float(wait_seconds or 0)))
        while True:
            row = self._get_row_by_id(search_id)
            if row is None:
                raise ToolError("not_found", "search %r not found" % search_id)
            if row["status"] in ("done", "failed") or not row["provider_job_id"]:
                return row
            job_id = row["provider_job_id"]
            try:
                payload = self._provider_get_json(self.taxablast_url + "/api/jobs/" + quote(job_id, safe=""))
            except ToolError as exc:
                self._update(search_id, error=exc.message)
                return self._get_row_by_id(search_id)
            job = payload.get("job") or payload
            remote = str(job.get("status") or "").lower()
            if remote in ("queued", "pending"):
                self._update(search_id, status="queued")
            elif remote in ("running", "working"):
                self._update(search_id, status="running")
            elif remote in ("complete", "completed"):
                try:
                    full = self._provider_get_json(
                        self.taxablast_url + "/api/jobs/" + quote(job_id, safe="") + "/result.json")
                except ToolError:
                    full = payload.get("summary") or payload
                hits = self._parse_hits(full)[:MAX_HITS_STORE]
                timings = self._timings(job, row["created_ts"])
                self._update(search_id, status="done",
                             result_json=json.dumps({"hits": hits, "timings": timings},
                                                    ensure_ascii=False),
                             error="")
                return self._get_row_by_id(search_id)
            elif remote in ("error", "failed", "cancelled"):
                self._update(search_id, status="failed",
                             error=str(job.get("message") or remote))
                return self._get_row_by_id(search_id)
            if time.time() >= deadline:
                return self._get_row_by_id(search_id)
            time.sleep(0.4)

    def _get_row_by_id(self, search_id: str) -> Optional[sqlite3.Row]:
        with self._session() as conn:
            return conn.execute("SELECT * FROM agent_similarity WHERE search_id=?",
                                (search_id,)).fetchone()

    @staticmethod
    def _timings(job: Dict[str, Any], created_ts: float) -> Dict[str, Any]:
        now = time.time()
        duration = job.get("duration")
        if duration is None and job.get("updated"):
            duration = max(0.0, float(job["updated"]) - float(job.get("created") or created_ts))
        if duration is None:
            duration = max(0.0, now - created_ts)
        return {"queued_seconds": 0.0, "run_seconds": round(float(duration), 2)}

    def _view(self, row: sqlite3.Row, page: int = 1, page_size: int = 50) -> Dict[str, Any]:
        page = max(1, int(page))
        page_size = max(1, min(200, int(page_size)))
        status = row["status"]
        stored: Dict[str, Any] = {}
        if row["result_json"]:
            try:
                stored = json.loads(row["result_json"])
            except ValueError:
                stored = {}
        hits: List[Dict[str, Any]] = stored.get("hits") or []
        count: Optional[int] = None
        outcome = "pending"
        if status == "done":
            count = len(hits)
            outcome = "hits" if hits else "no_hits"
        elif status == "failed":
            outcome = "failed"
        start = (page - 1) * page_size
        page_hits = hits[start:start + page_size]
        created = _parse_iso(row["created_at"])
        expires = created + timedelta(days=RETENTION_DAYS)
        out = {
            "search_id": row["search_id"],
            "status": status,
            "outcome": outcome,
            "count": count,
            "page": page,
            "page_size": page_size,
            "pages": (-(-count // page_size) if count is not None else None),
            "hits": page_hits,
            "timings": stored.get("timings") or {},
            "expires_at": _iso(expires),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        if row["provider_job_id"]:
            job_id = row["provider_job_id"]
            out["job_id"] = job_id
            out["result_url"] = "%s/taxablast/api/jobs/%s/result.json" % (self.public_base, job_id)
            out["download_url"] = "%s/taxablast/api/jobs/%s/download.zip" % (self.public_base, job_id)
            out["result_page"] = "%s/taxablast/?job=%s" % (self.public_base, job_id)
        if row["error"]:
            out["error"] = row["error"]
        return out

    # -- public API ------------------------------------------------------
    def submit(self, token_id: str, *, sequences: Any, task: str = "blastn",
               max_hits: int = 50, max_hsps: int = 25, wait_seconds: float = 0.0,
               page: int = 1, page_size: int = 50) -> Dict[str, Any]:
        if task not in TASKS:
            raise ToolError("invalid_arguments", "task must be one of: %s" % ", ".join(TASKS))
        try:
            max_hits = int(max_hits)
            max_hsps = int(max_hsps)
        except (TypeError, ValueError):
            raise ToolError("invalid_arguments", "max_hits / max_hsps must be integers")
        if not 1 <= max_hits <= 500:
            raise ToolError("invalid_arguments", "max_hits must be 1..500")
        if not 1 <= max_hsps <= 100:
            raise ToolError("invalid_arguments", "max_hsps must be 1..100")
        fasta, n_queries = self._parse_sequences(sequences)
        search_id = "sim_" + secrets.token_hex(16)
        created = _iso()
        now_ts = time.time()
        request = {"task": task, "max_hits": max_hits, "max_hsps": max_hsps,
                   "n_queries": n_queries}
        with self._session() as conn:
            conn.execute(
                "INSERT INTO agent_similarity (search_id, token_id, status, provider_job_id, "
                "request_json, created_at, updated_at, created_ts) VALUES (?,?,?,?,?,?,?,?)",
                (search_id, token_id, "queued", "", json.dumps(request, ensure_ascii=False),
                 created, created, now_ts),
            )
        try:
            resp = self.api.post_form(
                self.taxablast_url + "/api/jobs",
                data={"task": task, "max_target_seqs": str(max_hits),
                      "max_hsps": str(max_hsps), "name": "agent similarity %s" % search_id[:12]},
                files=[("files", ("queries.fasta", fasta.encode("utf-8"), "text/plain"))])
        except ToolError as exc:
            self._update(search_id, status="failed", error=exc.message)
            raise ToolError(exc.code, "similarity service rejected the search: " + exc.message) from exc
        job = (resp or {}).get("job") if isinstance(resp, dict) else None
        job_id = str((job or {}).get("id") or (resp or {}).get("job_id") or "")
        if not job_id:
            self._update(search_id, status="failed", error="service returned no job id")
            raise ToolError("upstream_error", "TaxaBLAST service returned no job id")
        self._update(search_id, provider_job_id=job_id)
        row = self._refresh(search_id, wait_seconds=wait_seconds)
        return self._view(row, page=page, page_size=page_size)

    def get(self, token_id: str, search_id: str, *, page: int = 1,
            page_size: int = 50, wait_seconds: float = 0.0) -> Dict[str, Any]:
        row = self._get_row(token_id, search_id)
        if row["status"] not in ("done", "failed") and row["provider_job_id"]:
            row = self._refresh(search_id, wait_seconds=wait_seconds)
            if self._is_expired(row):
                with self._session() as conn:
                    conn.execute("DELETE FROM agent_similarity WHERE search_id=?", (search_id,))
                raise ToolError("not_found", "search result expired (kept 7 days)")
        return self._view(row, page=page, page_size=page_size)


def _parse_iso(value: str) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return _now()

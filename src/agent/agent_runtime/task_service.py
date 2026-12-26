# -*- coding: utf-8 -*-
"""Multi-provider task service for the PVDB agent runtime.

Wraps the platform's existing asynchronous job APIs behind one task lifecycle:

* ``analyze``   -> ``tools/analyze_jobs`` (``/analyze/api/jobs``, :8073)
* ``taxablast`` -> ``src/tools/taxablast`` (``/taxablast/api/jobs``, :5031)
* ``evolution`` -> ``tools/vgv_jobs`` (``/tools/evolution/api/submit``, :8072)
* ``fold``      -> ``src/tools/fold_web`` (``/api/job/new`` / ``/api/job/upload_fasta``, :8800)

Every task gets a ``task_id``, an optional ``idempotency_key``, status
``queued|working|completed|failed|cancelled``, progress/stage/message, a
cached result (summary/manifest/deliverables) and ``reply_analysis`` support
(re-run the same stored input with a new instruction as the job title — PVDB
jobs are stateless, so this is documented rather than pretending to be chat
memory).

Provider statuses are normalized; provider errors stay visible; no user-supplied
URLs or shell commands are ever used.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from .envelope import ToolError, snapshot_date
from .export import export_report
from .recovery import next_steps_for
from .tasks import TaskStore

NEXT_ACTIONS = {
    "queued": ["get_analysis_status", "wait_for_analysis", "cancel_analysis",
               "get_analysis_events"],
    "working": ["get_analysis_status", "wait_for_analysis", "cancel_analysis",
                "get_analysis_events"],
    "completed": ["get_analysis_result", "export_task_result", "reply_analysis"],
    "failed": ["get_analysis_events", "retry_analysis", "cancel_analysis"],
    "cancelled": ["retry_analysis", "submit_analysis"],
    "blocked": ["get_analysis_status", "get_analysis_events", "cancel_analysis"],
}

DEFAULT_ANALYZE_URL = "http://127.0.0.1:8073"
DEFAULT_TAXABLAST_URL = "http://127.0.0.1:5031"
DEFAULT_EVOLUTION_URL = "http://127.0.0.1:8072"
DEFAULT_FOLD_URL = "http://127.0.0.1:8800"
MAX_FASTA_BYTES = 2_000_000
TAXABLAST_TASKS = ("blastn", "megablast", "dc-megablast", "blastp")
EVOLUTION_PARAM_KEYS = {"treetime", "trait", "metadata_tsv", "overrides", "aligner", "tree_method"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now_ts() -> float:
    return time.time()


class TaskService:
    def __init__(self, store: TaskStore, api: Any, *,
                 analyze_url: Optional[str] = None,
                 taxablast_url: Optional[str] = None,
                 evolution_url: Optional[str] = None,
                 fold_url: Optional[str] = None,
                 public_base: str = "",
                 inputs_dir: Optional[str] = None):
        self.store = store
        self.api = api
        self.analyze_url = (analyze_url or os.environ.get("PVDB_ANALYZE_URL") or DEFAULT_ANALYZE_URL).rstrip("/")
        self.taxablast_url = (taxablast_url or os.environ.get("PVDB_TAXABLAST_URL") or DEFAULT_TAXABLAST_URL).rstrip("/")
        self.evolution_url = (evolution_url or os.environ.get("PVDB_EVOLUTION_URL") or DEFAULT_EVOLUTION_URL).rstrip("/")
        self.fold_url = (fold_url or os.environ.get("PVDB_FOLD_URL") or DEFAULT_FOLD_URL).rstrip("/")
        self.public_base = (public_base or "").rstrip("/")
        self.inputs_dir = Path(inputs_dir) if inputs_dir else (
            Path(store.db_path).parent / "agent_task_inputs")
        try:
            self.inputs_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    # -- helpers ---------------------------------------------------------
    def _get(self, token_id: str, task_id: str) -> Dict[str, Any]:
        task = self.store.get(token_id, task_id)
        if task is None:
            raise ToolError("not_found", "task %r not found for this token" % task_id)
        return task

    def _provider_get_json(self, url: str, params: Optional[Dict[str, Any]] = None) -> Any:
        """GET JSON from a server-configured provider URL (absolute)."""
        fn = getattr(self.api, "get_json_url", None)
        if fn is not None:
            return fn(url, params)
        return self.api.get_json(url, params)

    def _persist_fasta(self, task_id: str, fasta: str) -> str:
        path = self.inputs_dir / ("%s.fasta" % task_id)
        try:
            tmp = path.with_name(path.name + ".tmp")
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(fasta)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, path)
            return str(path)
        except OSError:
            return ""

    @staticmethod
    def _fasta_from_path(path: str) -> str:
        try:
            return Path(path).read_text(encoding="utf-8")
        except OSError:
            return ""

    @staticmethod
    def _sha256_text(text: str) -> str:
        return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()

    @staticmethod
    def _check_idempotent(task: Dict[str, Any], expected: Dict[str, Any]) -> None:
        stored = task.get("input") or {}
        for key, value in expected.items():
            if stored.get(key) != value:
                raise ToolError(
                    "idempotency_conflict",
                    "idempotency_key was already used with different input; "
                    "use a new key or send the original request unchanged")

    def _fail_task(self, token_id: str, task_id: str, message: str) -> None:
        self.store.update(token_id, task_id, status="failed", error=message[:500],
                          finished_at=_now_iso())
        self.store.add_event(task_id, "failed", message[:500])

    @staticmethod
    def _validate_fasta(fasta: str, max_sequences: int = 50, min_sequences: int = 1) -> int:
        from .pvdb_tools import _validate_fasta_text
        info = _validate_fasta_text(fasta, max_sequences=max_sequences)
        if info["records"] < min_sequences:
            raise ToolError("invalid_arguments", "fasta needs at least %d records" % min_sequences)
        return info["records"]

    # -- submission: analyze --------------------------------------------
    def submit(self, token_id: str, *, tool: str, fasta: str, params: Dict[str, Any],
               title: str = "", idempotency_key: Optional[str] = None,
               schema: Optional[Dict[str, Any]] = None,
               depends_on: Optional[List[str]] = None) -> Dict[str, Any]:
        from .pvdb_tools import (load_analysis_schema, validate_analysis_params,
                                 _tools_by_id, _validate_fasta_text)
        schema = schema or load_analysis_schema()
        tools = _tools_by_id(schema)
        spec = tools.get(tool)
        if not spec:
            raise ToolError("invalid_arguments", "unknown analysis tool %r; call list_analysis_tools()" % tool)
        clean = validate_analysis_params(spec, params or {})
        title = str(title or "").strip()[:200]
        max_seq = clean.get("max_sequences", 20)
        info = _validate_fasta_text(fasta, max_sequences=int(max_seq) if isinstance(max_seq, (int, float)) else 20)
        instructions = "%s: %s" % (spec.get("name") or tool, title or ("%d FASTA record(s)" % info["records"]))
        fasta_sha = self._sha256_text(fasta)
        expected = {"tool": tool, "params": clean, "title": title, "fasta_sha256": fasta_sha}
        task, created = self.store.submit(
            token_id, instructions, kind="analyze",
            input={"tool": tool, "params": clean, "title": title,
                   "fasta_records": info["records"], "fasta_sha256": fasta_sha},
            idempotency_key=idempotency_key, depends_on=depends_on,
        )
        if not created:
            self._check_idempotent(task, expected)
            return task
        path = self._persist_fasta(task["task_id"], fasta)
        if path:
            self.store.update(token_id, task["task_id"],
                              input={**task["input"], "fasta_path": path})
        try:
            resp = self.api.post_json(self.analyze_url + "/jobs", {
                "fasta": fasta, "params": clean, "title": title,
            })
        except ToolError as exc:
            self._fail_task(token_id, task["task_id"], exc.message)
            raise ToolError(exc.code, "analyze service rejected the job: " + exc.message) from exc
        job_id = str(resp.get("job_id") or "")
        if not job_id:
            self._fail_task(token_id, task["task_id"], "analyze service returned no job_id")
            raise ToolError("upstream_error", "analyze service returned no job_id")
        task = self.store.update(
            token_id, task["task_id"], provider_job_id=job_id, status="queued",
            stage="queued", message="Queued in analyze service",
        ) or task
        self.store.add_event(task["task_id"], "submitted", "analyze job %s" % job_id)
        return task

    # -- submission: taxablast ------------------------------------------
    def submit_taxablast(self, token_id: str, *, fasta: str,
                         task: str = "blastn", max_target_seqs: int = 25,
                         max_hsps: int = 25, title: str = "",
                         idempotency_key: Optional[str] = None,
                         depends_on: Optional[List[str]] = None) -> Dict[str, Any]:
        if task not in TAXABLAST_TASKS:
            raise ToolError("invalid_arguments", "task must be one of: %s" % ", ".join(TAXABLAST_TASKS))
        try:
            max_target_seqs = int(max_target_seqs)
            max_hsps = int(max_hsps)
        except (TypeError, ValueError):
            raise ToolError("invalid_arguments", "max_target_seqs / max_hsps must be integers")
        if not 1 <= max_target_seqs <= 500:
            raise ToolError("invalid_arguments", "max_target_seqs must be 1..500")
        if not 1 <= max_hsps <= 100:
            raise ToolError("invalid_arguments", "max_hsps must be 1..100")
        n_records = self._validate_fasta(fasta, max_sequences=50, min_sequences=1)
        title = str(title or "").strip()[:200]
        instructions = "TaxaBLAST %s: %s" % (task, title or ("%d FASTA record(s)" % n_records))
        fasta_sha = self._sha256_text(fasta)
        expected = {"task": task, "max_target_seqs": max_target_seqs, "max_hsps": max_hsps,
                    "title": title, "fasta_sha256": fasta_sha}
        task_row, created = self.store.submit(
            token_id, instructions, kind="taxablast",
            input={"task": task, "max_target_seqs": max_target_seqs, "max_hsps": max_hsps,
                   "title": title, "fasta_records": n_records, "fasta_sha256": fasta_sha},
            idempotency_key=idempotency_key, depends_on=depends_on,
        )
        if not created:
            self._check_idempotent(task_row, expected)
            return task_row
        path = self._persist_fasta(task_row["task_id"], fasta)
        if path:
            self.store.update(token_id, task_row["task_id"],
                              input={**task_row["input"], "fasta_path": path})
        try:
            resp = self.api.post_form(
                self.taxablast_url + "/api/jobs",
                data={"task": task, "max_target_seqs": str(max_target_seqs),
                      "max_hsps": str(max_hsps), "name": title},
                files=[("files", ("input.fasta", fasta.encode("utf-8"), "text/plain"))])
        except ToolError as exc:
            self._fail_task(token_id, task_row["task_id"], exc.message)
            raise ToolError(exc.code, "taxablast service rejected the job: " + exc.message) from exc
        job = (resp or {}).get("job") if isinstance(resp, dict) else None
        job_id = str((job or {}).get("id") or (resp or {}).get("job_id") or "")
        if not job_id:
            self._fail_task(token_id, task_row["task_id"], "taxablast service returned no job id")
            raise ToolError("upstream_error", "taxablast service returned no job id")
        task_row = self.store.update(
            token_id, task_row["task_id"], provider_job_id=job_id, status="queued",
            stage="queued", message="Queued in TaxaBLAST service",
        ) or task_row
        self.store.add_event(task_row["task_id"], "submitted", "taxablast job %s" % job_id)
        return task_row

    # -- submission: evolution ------------------------------------------
    def submit_evolution(self, token_id: str, *, fasta: Optional[str] = None,
                         accessions: Optional[Any] = None, params: Optional[Dict[str, Any]] = None,
                         title: str = "", idempotency_key: Optional[str] = None,
                         depends_on: Optional[List[str]] = None) -> Dict[str, Any]:
        params = params or {}
        if not isinstance(params, dict):
            raise ToolError("invalid_arguments", "params must be an object")
        unknown = sorted(set(params) - EVOLUTION_PARAM_KEYS)
        if unknown:
            raise ToolError("invalid_arguments", "unknown evolution parameter(s): %s" % ", ".join(unknown))
        payload: Dict[str, Any] = {}
        title = str(title or "").strip()[:200]
        if title:
            payload["title"] = title
        if fasta:
            n_records = self._validate_fasta(fasta, max_sequences=500, min_sequences=3)
            payload["fasta"] = fasta
        else:
            if isinstance(accessions, str):
                accs = [a.strip() for a in re.split(r"[\s,;]+", accessions) if a.strip()]
            elif isinstance(accessions, list):
                accs = [str(a).strip() for a in accessions if str(a).strip()]
            else:
                accs = []
            if len(accs) < 3:
                raise ToolError("invalid_arguments", "provide fasta (>=3 records) or accessions (>=3)")
            if len(accs) > 500:
                raise ToolError("invalid_arguments", "at most 500 accessions")
            accs = list(dict.fromkeys(accs))
            payload["accessions"] = accs
            n_records = len(accs)
        for k, v in params.items():
            payload[k] = v
        instructions = "Evolution: %s" % (title or ("%d sequence(s)" % n_records))
        fasta_sha = self._sha256_text(fasta) if fasta else ""
        input_public = {"title": title, "params": params, "n_records": n_records,
                        "accessions": payload.get("accessions"), "fasta_sha256": fasta_sha}
        expected = {"title": title, "params": params,
                    "accessions": payload.get("accessions"), "fasta_sha256": fasta_sha}
        task_row, created = self.store.submit(
            token_id, instructions, kind="evolution", input=input_public,
            idempotency_key=idempotency_key, depends_on=depends_on,
        )
        if not created:
            self._check_idempotent(task_row, expected)
            return task_row
        if fasta:
            path = self._persist_fasta(task_row["task_id"], fasta)
            if path:
                self.store.update(token_id, task_row["task_id"],
                                  input={**task_row["input"], "fasta_path": path})
        try:
            resp = self.api.post_json(self.evolution_url + "/submit", payload)
        except ToolError as exc:
            self._fail_task(token_id, task_row["task_id"], exc.message)
            raise ToolError(exc.code, "evolution service rejected the job: " + exc.message) from exc
        job_id = str((resp or {}).get("job_id") or "")
        if not job_id:
            self._fail_task(token_id, task_row["task_id"], "evolution service returned no job_id")
            raise ToolError("upstream_error", "evolution service returned no job_id")
        task_row = self.store.update(
            token_id, task_row["task_id"], provider_job_id=job_id, status="queued",
            stage="queued", message="Queued in Evolution service",
        ) or task_row
        self.store.add_event(task_row["task_id"], "submitted", "evolution job %s" % job_id)
        return task_row

    # -- submission: fold ----------------------------------------------
    def submit_fold(self, token_id: str, *, fasta: Optional[str] = None,
                    accessions: Optional[Any] = None, title: str = "",
                    idempotency_key: Optional[str] = None,
                    depends_on: Optional[List[str]] = None) -> Dict[str, Any]:
        title = str(title or "").strip()[:200]
        fasta_sha = self._sha256_text(fasta) if fasta else ""
        if fasta:
            n_records = self._validate_fasta(fasta, max_sequences=500, min_sequences=1)
            input_public = {"title": title, "fasta_records": n_records,
                            "fasta_sha256": fasta_sha}
        else:
            if isinstance(accessions, str):
                accs = [a.strip().upper() for a in re.split(r"[\s,;]+", accessions) if a.strip()]
            elif isinstance(accessions, list):
                accs = [str(a).strip().upper() for a in accessions if str(a).strip()]
            else:
                accs = []
            if not accs:
                raise ToolError("invalid_arguments", "provide fasta or UniProt accessions")
            if len(accs) > 20000:
                raise ToolError("invalid_arguments", "at most 20,000 accessions per fold job")
            bad = [a for a in accs if not re.fullmatch(r"[A-Z0-9_-]{3,32}", a)]
            if bad:
                raise ToolError("invalid_arguments", "invalid UniProt accession format: %s" % ", ".join(bad[:5]))
            accs = list(dict.fromkeys(accs))
            input_public = {"title": title, "accessions": accs, "n_records": len(accs),
                            "fasta_sha256": ""}
        instructions = "Fold prediction: %s" % (
            title or ("%d sequence(s)" % n_records))
        expected = {"title": title, "accessions": input_public.get("accessions"),
                    "fasta_sha256": fasta_sha}
        task_row, created = self.store.submit(
            token_id, instructions, kind="fold", input=input_public,
            idempotency_key=idempotency_key, depends_on=depends_on,
        )
        if not created:
            self._check_idempotent(task_row, expected)
            return task_row
        if fasta:
            path = self._persist_fasta(task_row["task_id"], fasta)
            if path:
                self.store.update(token_id, task_row["task_id"],
                                  input={**task_row["input"], "fasta_path": path})
            try:
                resp = self.api.post_form(
                    self.fold_url + "/api/job/upload_fasta", data={},
                    files=[("file", ("input.fasta", fasta.encode("utf-8"), "text/plain"))])
            except ToolError as exc:
                self._fail_task(token_id, task_row["task_id"], exc.message)
                raise ToolError(exc.code, "fold service rejected the job: " + exc.message) from exc
        else:
            try:
                resp = self.api.post_json(self.fold_url + "/api/job/new",
                                          {"accessions": input_public["accessions"]})
            except ToolError as exc:
                self._fail_task(token_id, task_row["task_id"], exc.message)
                raise ToolError(exc.code, "fold service rejected the job: " + exc.message) from exc
        job_id = str((resp or {}).get("job_id") or "")
        if not job_id:
            self._fail_task(token_id, task_row["task_id"], "fold service returned no job_id")
            raise ToolError("upstream_error", "fold service returned no job_id")
        task_row = self.store.update(
            token_id, task_row["task_id"], provider_job_id=job_id, status="queued",
            stage="queued", message="Queued in folding service",
        ) or task_row
        self.store.add_event(task_row["task_id"], "submitted", "fold job %s" % job_id)
        return task_row

    def submit_task(self, token_id: str, *, kind: str, **kwargs: Any) -> Dict[str, Any]:
        kind = str(kind or "").strip().lower()
        if kind == "analyze":
            return self.submit(token_id, **kwargs)
        if kind == "taxablast":
            return self.submit_taxablast(token_id, **kwargs)
        if kind == "evolution":
            return self.submit_evolution(token_id, **kwargs)
        if kind == "fold":
            return self.submit_fold(token_id, **kwargs)
        raise ToolError("invalid_arguments", "kind must be one of analyze, taxablast, evolution, fold")

    # -- status normalization -------------------------------------------
    def _provider_status(self, task: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Fetch provider state; returns normalized {status, progress, stage, message, error}."""
        job_id = task.get("provider_job_id")
        if not job_id:
            return None
        kind = task["kind"]
        if kind == "analyze":
            payload = self._provider_get_json(self.analyze_url + "/jobs/" + quote(job_id, safe=""))
            remote = str(payload.get("status") or "").lower()
            status = {"queued": "queued", "pending": "queued", "running": "working",
                      "working": "working", "complete": "completed", "completed": "completed",
                      "error": "failed", "failed": "failed"}.get(remote, task["status"])
            message = str(payload.get("message") or "")
            error_msg = str(payload.get("error") or message or "")
            return {"status": status, "progress": int(payload.get("progress") or 0),
                    "stage": str(payload.get("stage") or ""), "message": message,
                    "error": error_msg if status == "failed" else ""}
        if kind == "taxablast":
            payload = self._provider_get_json(self.taxablast_url + "/api/jobs/" + quote(job_id, safe=""))
            job = payload.get("job") or payload
            remote = str(job.get("status") or "").lower()
            status = {"queued": "queued", "pending": "queued", "running": "working",
                      "working": "working", "complete": "completed", "completed": "completed",
                      "error": "failed", "failed": "failed", "cancelled": "cancelled"}.get(
                          remote, task["status"])
            return {"status": status, "progress": 100 if status == "completed" else 0,
                    "stage": remote, "message": str(job.get("message") or ""),
                    "error": str(job.get("message") or "") if status == "failed" else ""}
        if kind == "evolution":
            payload = self._provider_get_json(self.evolution_url + "/jobs/" + quote(job_id, safe=""))
            remote = str(payload.get("state") or payload.get("status") or "").lower()
            message = str(payload.get("message") or "")
            if remote == "done" and "failed" in message.lower():
                status = "failed"
            else:
                status = {"queued": "queued", "pending": "queued", "running": "working",
                          "working": "working", "done": "completed", "complete": "completed",
                          "completed": "completed", "error": "failed", "failed": "failed"}.get(
                              remote, task["status"])
            return {"status": status, "progress": 100 if status == "completed" else 0,
                    "stage": str(payload.get("stage") or remote),
                    "message": message, "error": message if status == "failed" else ""}
        if kind == "fold":
            rows = self._provider_get_json(self.fold_url + "/api/jobs", {"limit": 500})
            if isinstance(rows, dict):
                rows = rows.get("jobs") or rows.get("data") or []
            job = next((r for r in rows if str(r.get("id")) == str(job_id)), None)
            if job is None:
                return None
            remote = str(job.get("status") or "").lower()
            status = {"queued": "queued", "collecting": "working", "running": "working",
                      "ingesting": "working", "done": "completed", "complete": "completed",
                      "error": "failed", "failed": "failed"}.get(remote, task["status"])
            total = int(job.get("total") or 0)
            progress = int(job.get("progress") or 0)
            if total > 0 and status == "working":
                progress = max(0, min(99, int(100 * progress / total)))
            elif status == "completed":
                progress = 100
            msg = str(job.get("message") or "")
            return {"status": status, "progress": progress, "stage": remote,
                    "message": msg, "error": msg if status == "failed" else ""}
        return None

    def _refresh(self, token_id: str, task_id: str) -> Dict[str, Any]:
        task = self._get(token_id, task_id)
        if task["status"] in ("completed", "failed", "cancelled"):
            return task
        if not task.get("provider_job_id"):
            return task
        try:
            norm = self._provider_status(task)
        except ToolError:
            return task
        if not norm:
            return task
        status = norm["status"]
        fields: Dict[str, Any] = {
            "status": status, "progress": norm.get("progress", task["progress"]),
            "stage": norm.get("stage", task["stage"]),
            "message": norm.get("message") or task["message"],
        }
        if status in ("completed", "failed", "cancelled"):
            fields["finished_at"] = task.get("finished_at") or _now_iso()
            if status == "failed":
                fields["error"] = norm.get("error") or "job failed"
        task = self.store.update(token_id, task_id, **fields) or task
        if status in ("completed", "failed", "cancelled"):
            self.store.add_event(task_id, status, (norm.get("message") or status)[:500])
        return task

    # -- status view -----------------------------------------------------
    def _links(self, task: Dict[str, Any]) -> Dict[str, str]:
        job_id = task.get("provider_job_id") or ""
        kind = task["kind"]
        base = self.public_base
        if not job_id:
            return {}
        if kind == "analyze":
            return {
                "result_url": "%s/analyze/api/jobs/%s/result" % (base, job_id),
                "download_url": "%s/analyze/api/jobs/%s/download.zip" % (base, job_id),
                "result_page": "%s/analyze/?jobID=%s" % (base, job_id),
            }
        if kind == "taxablast":
            return {
                "result_url": "%s/taxablast/api/jobs/%s/result.json" % (base, job_id),
                "download_url": "%s/taxablast/api/jobs/%s/download.zip" % (base, job_id),
                "result_page": "%s/taxablast/?job=%s" % (base, job_id),
            }
        if kind == "evolution":
            return {
                "result_url": "%s/tools/evolution/api/jobs/%s" % (base, job_id),
                "result_page": "%s/tools/evolution/?jobID=%s" % (base, job_id),
            }
        if kind == "fold":
            return {"result_page": "%s/foldweb/" % base, "result_url": "%s/foldweb/" % base}
        return {}

    def status(self, token_id: str, task_id: str) -> Dict[str, Any]:
        task = self._refresh(token_id, task_id)
        out = {
            "task_id": task["task_id"],
            "bg_id": task.get("bg_id") or ("bg_" + str(task["task_id"]).split("_", 1)[-1][:16]),
            "kind": task["kind"],
            "status": task["status"],
            "progress": task["progress"],
            "stage": task["stage"],
            "message": task["message"],
            "created_at": task["created_at"],
            "updated_at": task["updated_at"],
            "finished_at": task["finished_at"],
            "depends_on": list(task.get("depends_on") or []),
            "claimed_by": task.get("claimed_by") or "",
            "claimed_at": task.get("claimed_at") or None,
        }
        if task.get("depends_on"):
            try:
                out["blocked_by"] = self.store.blocked_by(token_id, task)
            except Exception:
                out["blocked_by"] = []
            if task.get("provider_job_id"):
                out["job_id"] = str(task["provider_job_id"])
        job_id = task.get("provider_job_id") or ""
        if job_id:
            out["job_id"] = job_id
            out.update(self._links(task))
        status = task["status"]
        out["next_actions"] = list(NEXT_ACTIONS.get(status, []))
        out["recoverable"] = status in ("failed", "cancelled")
        if status in ("queued", "working"):
            out["retry_in_seconds"] = 5
        if task["error"]:
            out["error"] = task["error"]
        if status in ("failed", "cancelled"):
            out["next_steps"] = next_steps_for(
                "task_failed" if status == "failed" else "cancelled", tool="analysis task")
        if status == "blocked":
            out["next_steps"] = ["Wait for blocked_by task(s) to complete; they release this task "
                                 "automatically when queued/completed."]
        if status not in ("failed", "cancelled"):
            out["recoverable"] = False
        return out

    # -- result ----------------------------------------------------------
    def _fetch_result(self, task: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, str]], str]:
        """Return (cached_result, deliverables, service_name)."""
        job_id = task.get("provider_job_id") or ""
        kind = task["kind"]
        base = self.public_base
        if kind == "analyze":
            payload = self._provider_get_json(self.analyze_url + "/jobs/" + quote(job_id, safe="") + "/result")
            cached = {
                "summary": payload.get("summary"),
                "manifest": payload.get("manifest"),
                "primary_query_id": payload.get("primary_query_id"),
                "sources": payload.get("sources"),
                "data_version": payload.get("data_version"),
                "engine_version": payload.get("engine_version"),
            }
            deliverables = [
                {"name": "result.json", "url": "%s/analyze/api/jobs/%s/result" % (base, job_id)},
                {"name": "download.zip", "url": "%s/analyze/api/jobs/%s/download.zip" % (base, job_id)},
                {"name": "result page", "url": "%s/analyze/?jobID=%s" % (base, job_id)},
            ]
            return cached, deliverables, "pvdb-analyze"
        if kind == "taxablast":
            payload = self._provider_get_json(self.taxablast_url + "/api/jobs/" + quote(job_id, safe=""))
            cached = {"summary": payload.get("summary"), "job": payload.get("job")}
            deliverables = [
                {"name": "result.json", "url": "%s/taxablast/api/jobs/%s/result.json" % (base, job_id)},
                {"name": "download.zip", "url": "%s/taxablast/api/jobs/%s/download.zip" % (base, job_id)},
                {"name": "result page", "url": "%s/taxablast/?job=%s" % (base, job_id)},
            ]
            return cached, deliverables, "pvdb-taxablast"
        if kind == "evolution":
            payload = self._provider_get_json(self.evolution_url + "/jobs/" + quote(job_id, safe=""))
            cached = {"job": payload}
            artifacts = payload.get("artifacts") or {}
            endpoints = [(name, "/tools/evolution/api/jobs/%s/%s" % (job_id, name))
                         for name in ("alignment", "metadata", "reference", "mutation",
                                      "windows", "bundle", "cds")
                         if artifacts.get(name)]
            deliverables = [{"name": name, "url": base + path} for name, path in endpoints]
            deliverables.append({"name": "result page",
                                 "url": "%s/tools/evolution/?jobID=%s" % (base, job_id)})
            return cached, deliverables, "pvdb-evolution"
        if kind == "fold":
            rows = self._provider_get_json(self.fold_url + "/api/jobs", {"limit": 500})
            if isinstance(rows, dict):
                rows = rows.get("jobs") or rows.get("data") or []
            job = next((r for r in rows if str(r.get("id")) == str(job_id)), None)
            cached = {"job": job}
            deliverables = [{"name": "fold queue page", "url": "%s/foldweb/" % base}]
            return cached, deliverables, "pvdb-fold"
        return {}, [], "pvdb"

    def result(self, token_id: str, task_id: str) -> Dict[str, Any]:
        task = self._refresh(token_id, task_id)
        if task["status"] in ("queued", "working"):
            raise ToolError("not_ready", "task is %s; poll get_analysis_status() first" % task["status"])
        if task["status"] == "cancelled":
            raise ToolError("cancelled", "task was cancelled")
        if task["status"] == "failed":
            raise ToolError("task_failed", task.get("error") or "task failed")
        job_id = task.get("provider_job_id") or ""
        cached: Dict[str, Any] = {}
        if task.get("result"):
            try:
                cached = json.loads(task["result"])
            except ValueError:
                cached = {}
        service = "pvdb-" + task["kind"]
        deliverables: List[Dict[str, str]] = []
        if not cached:
            cached, deliverables, service = self._fetch_result(task)
            self.store.update(token_id, task_id, result=json.dumps(cached, ensure_ascii=False))
        else:
            links = self._links(task)
            if task["kind"] == "analyze":
                deliverables = [
                    {"name": "result.json", "url": "%s/analyze/api/jobs/%s/result" % (self.public_base, job_id)},
                    {"name": "download.zip", "url": "%s/analyze/api/jobs/%s/download.zip" % (self.public_base, job_id)},
                    {"name": "result page", "url": "%s/analyze/?jobID=%s" % (self.public_base, job_id)},
                ]
            elif task["kind"] == "taxablast":
                deliverables = [
                    {"name": "result.json", "url": "%s/taxablast/api/jobs/%s/result.json" % (self.public_base, job_id)},
                    {"name": "download.zip", "url": "%s/taxablast/api/jobs/%s/download.zip" % (self.public_base, job_id)},
                    {"name": "result page", "url": "%s/taxablast/?job=%s" % (self.public_base, job_id)},
                ]
            elif task["kind"] == "evolution":
                job_doc = cached.get("job") or {}
                artifacts = job_doc.get("artifacts") or {}
                endpoints = [(name, "%s/tools/evolution/api/jobs/%s/%s" % (self.public_base, job_id, name))
                             for name in ("alignment", "metadata", "reference", "mutation",
                                          "windows", "bundle", "cds")
                             if artifacts.get(name)]
                deliverables = [{"name": name, "url": url} for name, url in endpoints]
                deliverables.append({"name": "result page",
                                     "url": "%s/tools/evolution/?jobID=%s" % (self.public_base, job_id)})
            elif task["kind"] == "fold":
                deliverables = [{"name": "fold queue page", "url": "%s/foldweb/" % self.public_base}]
        provenance = {
            "service": service,
            "data_version": cached.get("data_version") or snapshot_date(),
            "engine_version": cached.get("engine_version"),
            "retrieved_at": _now_iso(),
        }
        return {
            "task_id": task_id,
            "kind": task["kind"],
            "status": "completed",
            "job_id": job_id,
            "result": cached,
            "deliverables": deliverables,
            "provenance": provenance,
        }

    # -- export ----------------------------------------------------------
    def export(self, token_id: str, task_id: str, fmt: str = "markdown",
               max_rows: int = 20) -> Dict[str, Any]:
        task = self._refresh(token_id, task_id)
        if task["status"] in ("queued", "working"):
            raise ToolError("not_ready", "task is %s; poll get_analysis_status() first" % task["status"])
        if task["status"] == "cancelled":
            raise ToolError("cancelled", "task was cancelled")
        if task["status"] == "failed":
            raise ToolError("task_failed", task.get("error") or "task failed")
        job_id = task.get("provider_job_id") or ""
        if task["kind"] == "analyze" and job_id:
            payload = self._provider_get_json(
                self.analyze_url + "/jobs/" + quote(job_id, safe="") + "/result")
        else:
            res = self.result(token_id, task_id)
            payload = {
                "title": task.get("instructions") or task_id,
                "task_id": task_id,
                "kind": task["kind"],
                "generated": _now_iso(),
                "data_version": (res.get("provenance") or {}).get("data_version"),
                "result": res.get("result"),
                "deliverables": res.get("deliverables") or [],
            }
        task_meta = {
            "task_id": task_id,
            "kind": task["kind"],
            "status": task["status"],
            "title": (task.get("input") or {}).get("title") or task.get("instructions") or task_id,
            "instructions": task.get("instructions") or "",
            "job_id": job_id,
            "created_at": task.get("created_at"),
            "finished_at": task.get("finished_at"),
        }
        try:
            max_rows = max(1, min(100, int(max_rows)))
            out = export_report(payload, fmt, task=task_meta, max_rows=max_rows,
                                filename_stem=task_id)
        except ValueError as exc:
            raise ToolError("invalid_arguments", str(exc)) from exc
        out.update({"task_id": task_id, "kind": task["kind"],
                    "status": task["status"], "job_id": job_id})
        return out

    # -- cancel / reply / list ------------------------------------------
    def cancel(self, token_id: str, task_id: str) -> Dict[str, Any]:
        task = self._get(token_id, task_id)
        job_id = task.get("provider_job_id") or ""
        note = ""
        if task["status"] in ("queued", "working") and job_id:
            if task["kind"] == "fold":
                try:
                    self.api.delete(self.fold_url + "/api/job/" + quote(job_id, safe=""))
                    note = "Fold job delete requested; only completed/failed fold jobs can be deleted."
                except ToolError as exc:
                    note = "Fold delete was not accepted (%s); the job may still finish." % exc.message
            else:
                note = ("The remote %s job has no cancel endpoint; it may still finish on the server."
                        % task["kind"])
        cancelled = self.store.cancel(token_id, task_id)
        if cancelled is None:
            raise ToolError("not_found", "task %r not found for this token" % task_id)
        return {
            "task_id": cancelled["task_id"], "kind": cancelled["kind"],
            "status": cancelled["status"], "job_id": job_id,
            "message": cancelled["message"], "note": note,
            "next_actions": ["retry_analysis", "submit_analysis"],
            "next_steps": next_steps_for("cancelled", tool="analysis task"),
        }

    def reply(self, token_id: str, task_id: str, message: str,
              idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        message = str(message or "").strip()
        if not message:
            raise ToolError("invalid_arguments", "message is required")
        if len(message) > 8000:
            raise ToolError("invalid_arguments", "message too long (max 8000 chars)")
        task = self._refresh(token_id, task_id)
        if task["status"] in ("queued", "working"):
            raise ToolError("invalid_arguments", "task is still %s; cancel it or wait first" % task["status"])
        inp = task.get("input") or {}
        title = message[:200]
        fasta = self._fasta_from_path(str(inp.get("fasta_path") or ""))
        if task["kind"] == "analyze":
            if not fasta:
                raise ToolError("invalid_arguments", "task has no stored FASTA to replay")
            new_task = self.submit(token_id, tool=str(inp.get("tool") or "end_to_end"), fasta=fasta,
                                   params=inp.get("params") or {}, title=title,
                                   idempotency_key=idempotency_key)
        elif task["kind"] == "taxablast":
            if not fasta:
                raise ToolError("invalid_arguments", "task has no stored FASTA to replay")
            new_task = self.submit_taxablast(
                token_id, fasta=fasta, task=str(inp.get("task") or "blastn"),
                max_target_seqs=int(inp.get("max_target_seqs") or 25),
                max_hsps=int(inp.get("max_hsps") or 25), title=title,
                idempotency_key=idempotency_key)
        elif task["kind"] == "evolution":
            new_task = self.submit_evolution(
                token_id, fasta=fasta or None, accessions=inp.get("accessions"),
                params=inp.get("params") or {}, title=title,
                idempotency_key=idempotency_key)
        elif task["kind"] == "fold":
            new_task = self.submit_fold(
                token_id, fasta=fasta or None, accessions=inp.get("accessions"),
                title=title, idempotency_key=idempotency_key)
        else:
            raise ToolError("invalid_arguments", "unsupported task kind %r" % task["kind"])
        self.store.add_event(task_id, "reply", message[:500])
        out = dict(new_task)
        out["parent_task_id"] = task_id
        out["next_actions"] = ["get_analysis_status", "wait_for_analysis", "cancel_analysis"]
        out["note"] = ("PVDB jobs are stateless: this starts a follow-up run on the same "
                       "stored input with the message as the job title.")
        return out

    def retry(self, token_id: str, task_id: str,
              idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        """Resume or retry a task without losing the stored input.

        * ``completed`` → not re-run; returns ``reused=true`` with pointers to results.
        * ``failed``/``cancelled`` with a live provider job → re-attach and continue.
        * otherwise → resubmit the stored input as a new linked task.
        """
        task = self._refresh(token_id, task_id)
        status = task["status"]
        if status in ("queued", "working"):
            raise ToolError(
                "invalid_arguments",
                "task is still %s; poll get_analysis_status() or cancel_analysis() first" % status)
        if status == "completed":
            out: Dict[str, Any] = {
                "task_id": task_id, "kind": task["kind"], "status": "completed",
                "reused": True, "resumed": False, "parent_task_id": None,
                "message": "Task already completed; reuse its results instead of re-running.",
                "next_actions": ["get_analysis_result", "export_task_result", "reply_analysis"],
            }
            out.update(self._links(task))
            return out
        # A failed/cancelled local record may still have a live or finished provider job.
        if task.get("provider_job_id"):
            try:
                norm = self._provider_status(task)
            except ToolError:
                norm = None
            if norm and norm.get("status") in ("queued", "working", "completed"):
                updated = self.store.update(
                    token_id, task_id, status=norm["status"],
                    progress=norm.get("progress", task["progress"]),
                    stage=norm.get("stage", task["stage"]),
                    message=norm.get("message") or task["message"],
                    error="", finished_at="") or task
                self.store.add_event(task_id, "retry_attach",
                                     "re-attached to provider job %s" % task.get("provider_job_id"))
                out = {
                    "task_id": task_id, "kind": task["kind"], "status": updated["status"],
                    "reused": False, "resumed": True, "parent_task_id": None,
                    "job_id": task.get("provider_job_id") or "",
                    "progress": updated.get("progress"),
                    "message": "Re-attached to the existing provider job; poll get_analysis_status().",
                    "next_actions": list(NEXT_ACTIONS.get(updated["status"], [])),
                }
                out.update(self._links(updated))
                return out
        inp = task.get("input") or {}
        title = ("Retry: " + str(inp.get("title") or task.get("instructions") or task_id))[:200]
        fasta = self._fasta_from_path(str(inp.get("fasta_path") or ""))
        if task["kind"] == "analyze":
            if not fasta:
                raise ToolError("invalid_arguments", "task has no stored FASTA to retry")
            new_task = self.submit(token_id, tool=str(inp.get("tool") or "end_to_end"),
                                   fasta=fasta, params=inp.get("params") or {}, title=title,
                                   idempotency_key=idempotency_key)
        elif task["kind"] == "taxablast":
            if not fasta:
                raise ToolError("invalid_arguments", "task has no stored FASTA to retry")
            new_task = self.submit_taxablast(
                token_id, fasta=fasta, task=str(inp.get("task") or "blastn"),
                max_target_seqs=int(inp.get("max_target_seqs") or 25),
                max_hsps=int(inp.get("max_hsps") or 25), title=title,
                idempotency_key=idempotency_key)
        elif task["kind"] == "evolution":
            new_task = self.submit_evolution(
                token_id, fasta=fasta or None, accessions=inp.get("accessions"),
                params=inp.get("params") or {}, title=title,
                idempotency_key=idempotency_key)
        elif task["kind"] == "fold":
            new_task = self.submit_fold(
                token_id, fasta=fasta or None, accessions=inp.get("accessions"),
                title=title, idempotency_key=idempotency_key)
        else:
            raise ToolError("invalid_arguments", "unsupported task kind %r" % task["kind"])
        self.store.add_event(task_id, "retry", title[:500])
        out = dict(new_task)
        out["parent_task_id"] = task_id
        out["resumed"] = False
        out["reused"] = False
        out["next_actions"] = ["get_analysis_status", "wait_for_analysis", "cancel_analysis",
                               "get_analysis_events"]
        out["note"] = "Retry started from the stored input; a new task_id is linked via parent_task_id."
        return out

    def list(self, token_id: str, limit: int = 20, status: Optional[str] = None) -> Dict[str, Any]:
        try:
            tasks = self.store.list(token_id, limit=limit, status=status)
        except ValueError as exc:
            raise ToolError("invalid_arguments", str(exc)) from exc
        return {"tasks": [{
            "task_id": t["task_id"], "kind": t["kind"], "status": t["status"],
            "progress": t["progress"], "message": t["message"],
            "provider_job_id": t.get("provider_job_id") or "",
            "created_at": t["created_at"], "updated_at": t["updated_at"],
        } for t in tasks], "count": len(tasks)}

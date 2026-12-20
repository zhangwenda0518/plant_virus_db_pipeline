# -*- coding: utf-8 -*-
"""Deterministic workflow recipes with bounded Agent steps.

A workflow recipe is a small server-owned JSON contract:

    {"key": "...", "inputs": [...],
     "steps": [{"id": "stats", "type": "tool", "tool": "sequence_stats",
                "args": {"sequences": "{{input.fasta}}"}},
               {"id": "summary", "type": "agent", "prompt": "...",
                "allowed_tools": []}]}

Tool steps execute registered tools directly (with the normal mutating-tool
confirmation gate); Agent steps run the existing bounded AgentLoop with a
recipe-owned tool whitelist.  Runs are stored per owner in SQLite so every
step, tool, error and confirmation is auditable and resumable.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from flask import jsonify, request

_MODULE_DIR = Path(__file__).resolve().parent
_TOOLS_DIR = _MODULE_DIR.parent.parent.parent / "src/web/tools"
if _TOOLS_DIR.is_dir() and str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from agent_runtime.agent_loop import AgentLoop, LLMError  # noqa: E402
from agent_runtime.registry import CallContext  # noqa: E402

try:
    import pvdb_sso as _pvdb_sso  # type: ignore
except Exception:  # pragma: no cover
    _pvdb_sso = None

MAX_INPUT_CHARS = 2000000
MAX_STEPS = 12
TOKEN_RE = re.compile(r"\{\{([A-Za-z0-9_.\-]+)\}\}")

WORKFLOWS = {
    "sequence_stats_report": {
        "key": "sequence_stats_report",
        "title": "Sequence statistics report",
        "title_zh": "序列统计报告",
        "description": "Deterministic FASTA statistics followed by an Agent-written interpretation.",
        "inputs": [{"key": "fasta", "label": "FASTA", "type": "textarea", "required": True,
                    "max_chars": 400000}],
        "steps": [
            {"id": "stats", "type": "tool", "tool": "sequence_stats",
             "args": {"sequences": "{{input.fasta}}"}},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Write a concise interpretation of the sequence statistics in the "
                        "previous step. Mention record count, length range, GC range, ambiguous "
                        "bases and ORFs; state that statistics are not a taxonomic diagnosis.")},
        ],
    },
    "sequence_to_primers": {
        "key": "sequence_to_primers",
        "title": "Sequence → statistics → primer design",
        "title_zh": "序列 → 统计 → 引物设计",
        "description": "Run deterministic statistics, submit a confirmed primer design job, then summarize it.",
        "inputs": [
            {"key": "fasta", "label": "FASTA", "type": "textarea", "required": True,
             "max_chars": 400000},
            {"key": "species", "label": "Species (optional)", "type": "text", "required": False,
             "max_chars": 80},
        ],
        "steps": [
            {"id": "stats", "type": "tool", "tool": "sequence_stats",
             "args": {"sequences": "{{input.fasta}}"}},
            {"id": "design", "type": "tool", "tool": "design_primers",
             "args": {"fasta": "{{input.fasta}}", "species": "{{input.species}}",
                      "mode": "PCR", "num_pairs": 5}},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Summarize the statistics and the primer-design submission result. "
                        "Keep the job ID/status/result links, and remind the user that designs "
                        "are computational and require wet-lab validation.")},
        ],
    },
    "sequence_similarity_report": {
        "key": "sequence_similarity_report",
        "title": "Sequence similarity report",
        "title_zh": "序列相似性报告",
        "description": "Run deterministic statistics and a similarity search, then interpret the evidence.",
        "inputs": [{"key": "fasta", "label": "FASTA", "type": "textarea", "required": True,
                    "max_chars": 400000}],
        "steps": [
            {"id": "stats", "type": "tool", "tool": "sequence_stats",
             "args": {"sequences": "{{input.fasta}}"}},
            {"id": "similarity", "type": "tool", "tool": "similarity_search",
             "args": {"sequences": "{{input.fasta}}", "task": "blastn", "max_hits": 25}},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Explain the statistics and similarity result. If the search is still "
                        "pending, report its search_id and status and do not invent hits.")},
        ],
    },
    "virus_brief": {
        "key": "virus_brief",
        "title": "Evidence-tiered virus brief",
        "title_zh": "证据分级病毒简报",
        "description": "Resolve a virus profile and knowledge evidence, then write a cited brief.",
        "inputs": [{"key": "virus", "label": "Virus name", "type": "text", "required": True,
                    "max_chars": 200}],
        "steps": [
            {"id": "profile", "type": "tool", "tool": "virus_profile",
             "args": {"name": "{{input.virus}}"}},
            {"id": "knowledge", "type": "tool", "tool": "knowledge_query",
             "args": {"query": "Provide evidence and literature context for {{input.virus}}",
                      "deep": False}},
            {"id": "brief", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Write an evidence-tiered brief from the profile and knowledge results. "
                        "Separate curated records, GenBank records, literature mentions and "
                        "predictions; cite snapshot/provenance and state coverage limits.")},
        ],
    },
}


def list_workflows():
    return [json.loads(json.dumps(v)) for v in WORKFLOWS.values()]


def get_workflow(key):
    return WORKFLOWS.get(str(key or "").strip().lower())


def _owner_key(owner):
    return hashlib.sha256(str(owner or "web_anonymous").encode("utf-8", "replace")).hexdigest()[:32]


class WorkflowError(Exception):
    def __init__(self, message, status=400, code="invalid_request"):
        super().__init__(message)
        self.message = message
        self.status = int(status)
        self.code = code


class RunStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_workflow_runs ("
                "run_id TEXT PRIMARY KEY, owner_key TEXT NOT NULL, project_id TEXT, "
                "workflow_key TEXT NOT NULL, status TEXT NOT NULL, inputs_json TEXT NOT NULL, "
                "steps_json TEXT NOT NULL, pending_step INTEGER, created_at REAL NOT NULL, "
                "updated_at REAL NOT NULL, error TEXT)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_workflow_owner "
                         "ON agent_workflow_runs(owner_key, updated_at)")
            cols = {r[1] for r in conn.execute("PRAGMA table_info(agent_workflow_runs)")}
            if "conversation_id" not in cols:
                conn.execute("ALTER TABLE agent_workflow_runs ADD COLUMN conversation_id TEXT NOT NULL DEFAULT ''")
            if "saved_at" not in cols:
                conn.execute("ALTER TABLE agent_workflow_runs ADD COLUMN saved_at REAL")

    def _connect(self):
        conn = sqlite3.connect(str(self.path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000")
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        return conn

    def create(self, owner, project_id, workflow_key, inputs, conversation_id=""):
        run_id = "wfr_" + uuid.uuid4().hex
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO agent_workflow_runs(run_id,owner_key,project_id,workflow_key,status,"
                "inputs_json,steps_json,pending_step,created_at,updated_at,error,conversation_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, _owner_key(owner), project_id or "", workflow_key, "running",
                 json.dumps(inputs, ensure_ascii=False), "[]", None, now, now, "",
                 str(conversation_id or "")))
        return run_id

    def mark_saved(self, owner, run_id):
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE agent_workflow_runs SET saved_at=? WHERE run_id=? AND owner_key=?",
                (time.time(), str(run_id), _owner_key(owner)))

    def list(self, owner, project_id=None, limit=20):
        key = _owner_key(owner)
        limit = max(1, min(100, int(limit or 20)))
        sql = "SELECT * FROM agent_workflow_runs WHERE owner_key=?"
        params = [key]
        if project_id:
            sql += " AND project_id=?"
            params.append(str(project_id))
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self.row_payload(r) for r in rows]

    def get(self, owner, run_id):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_workflow_runs WHERE run_id=? AND owner_key=?",
                (str(run_id), _owner_key(owner))).fetchone()
        if row is None:
            raise WorkflowError("workflow run not found", 404, "not_found")
        return row

    def update(self, owner, run_id, status, steps, pending_step=None, error=""):
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE agent_workflow_runs SET status=?, steps_json=?, pending_step=?, "
                "updated_at=?, error=? WHERE run_id=? AND owner_key=?",
                (status, json.dumps(steps, ensure_ascii=False), pending_step, time.time(),
                 str(error or "")[:500], str(run_id), _owner_key(owner)))

    @staticmethod
    def row_payload(row):
        try:
            inputs = json.loads(row["inputs_json"] or "{}")
        except ValueError:
            inputs = {}
        try:
            steps = json.loads(row["steps_json"] or "[]")
        except ValueError:
            steps = []
        keys = set(row.keys())
        return {"run_id": row["run_id"], "project_id": row["project_id"] or "",
                "conversation_id": (row["conversation_id"] if "conversation_id" in keys else "") or "",
                "workflow_key": row["workflow_key"], "status": row["status"],
                "inputs": inputs, "steps": steps, "pending_step": row["pending_step"],
                "created_at": float(row["created_at"] or 0),
                "updated_at": float(row["updated_at"] or 0), "error": row["error"] or "",
                "saved_to_conversation": bool(row["saved_at"] if "saved_at" in keys else None)}


def _lookup(path, inputs, steps):
    parts = str(path or "").split(".")
    value = {"input": inputs, "steps": steps}
    for part in parts:
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def _resolve(value, inputs, steps):
    if isinstance(value, dict):
        return {k: _resolve(v, inputs, steps) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v, inputs, steps) for v in value]
    if not isinstance(value, str):
        return value
    exact = TOKEN_RE.fullmatch(value.strip())
    if exact:
        return _lookup(exact.group(1), inputs, steps)

    def repl(match):
        found = _lookup(match.group(1), inputs, steps)
        if found is None:
            return ""
        if isinstance(found, (dict, list)):
            return json.dumps(found, ensure_ascii=False)
        return str(found)
    return TOKEN_RE.sub(repl, value)


def _clean_inputs(workflow, raw):
    if not isinstance(raw, dict):
        raise WorkflowError("inputs must be an object")
    out = {}
    for spec in workflow.get("inputs") or []:
        key = spec.get("key")
        value = raw.get(key)
        if value is None:
            value = ""
        if not isinstance(value, str):
            value = str(value)
        if len(value) > int(spec.get("max_chars") or MAX_INPUT_CHARS):
            raise WorkflowError("input %s is too long" % key)
        if spec.get("required") and not value.strip():
            raise WorkflowError("input %s is required" % key)
        out[key] = value
    return out


def _step_preview(text, limit=600):
    try:
        payload = json.loads(text)
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, dict) and "task_id" in data:
                return json.dumps({"task_id": data.get("task_id"), "status": data.get("status"),
                                   "job_id": data.get("job_id"),
                                   "result_url": data.get("result_url")}, ensure_ascii=False)[:limit]
    except (TypeError, ValueError):
        pass
    return str(text or "")[:limit]


def register_agent_workflow_routes(app, *, config=None, make_registry=None,
                                   make_llm=None, workspace_store=None) -> None:
    cfg = dict(config or {})
    state_dir = Path("/var/lib/pvdb-agent") if Path("/var/lib/pvdb-agent").is_dir() else (
        _MODULE_DIR.parent.parent.parent / "src/web/api_gateway" / "agent_runtime")
    tasks_db = str(cfg.get("PVDB_AGENT_TASKS_DB") or os.environ.get("PVDB_AGENT_TASKS_DB")
                   or (state_dir / "agent_chat_tasks.db"))
    runs_db = Path(str(cfg.get("PVDB_AGENT_WORKFLOW_DB") or
                       (Path(tasks_db).parent / "agent_workflow_runs.db")))
    store = RunStore(runs_db)

    from agent_identity import install_privacy, private_identity
    install_privacy(app)

    def _identity():
        owner, _user, new_guest = private_identity(_pvdb_sso)
        return owner, new_guest

    def _attach(resp, guest):
        if guest and _pvdb_sso is not None:
            try:
                _pvdb_sso.set_guest_cookie(resp, guest)
            except Exception:
                pass
        return resp

    def _err(message, status=400, code="invalid_request"):
        return jsonify({"ok": False, "error": message, "code": code}), status

    def _project_policy(owner, project_id):
        if not project_id or workspace_store is None:
            return None, None
        try:
            project = workspace_store.get_project(owner, project_id)
        except Exception as exc:  # WorkspaceError from the project store
            status = getattr(exc, "status", 404)
            code = getattr(exc, "code", "not_found")
            raise WorkflowError(getattr(exc, "message", "project not found"), status, code)
        return project, project.get("allowed_tools")

    def _save_workflow_to_conversation(owner, row, workflow, steps, status, error=""):
        if workspace_store is None:
            return
        keys = set(row.keys())
        cid = (row["conversation_id"] if "conversation_id" in keys else "") or ""
        if not cid or (row["saved_at"] if "saved_at" in keys else None):
            return
        try:
            workspace_store.get_conversation(owner, cid)
            try:
                inputs = json.loads(row["inputs_json"] or "{}")
            except ValueError:
                inputs = {}
            preview = "; ".join("%s=%s" % (k, str(v).replace(chr(10), " ")[:120])
                                for k, v in sorted(inputs.items()))[:400]
            user_text = "Run workflow: %s%s" % (workflow.get("title") or workflow.get("key"),
                                               ("\nInputs: " + preview) if preview else "")
            parts = []
            compact_steps = []
            for step in steps:
                if not isinstance(step, dict):
                    continue
                compact_steps.append({
                    "index": step.get("index"), "id": step.get("id"), "type": step.get("type"),
                    "tool": step.get("tool"), "status": step.get("status"),
                    "is_error": bool(step.get("is_error")), "elapsed_ms": step.get("elapsed_ms"),
                    "result_preview": str(step.get("result_preview") or "")[:400],
                    "answer": str(step.get("answer") or "")[:2000],
                })
                label = step.get("tool") or step.get("id") or step.get("type") or "step"
                if step.get("answer"):
                    parts.append("### %s\n%s" % (label, step.get("answer")))
                elif step.get("status") == "failed":
                    parts.append("- %s: failed (%s)" % (
                        label, (step.get("error") or {}).get("message") if isinstance(step.get("error"), dict) else error))
                elif step.get("result_preview"):
                    parts.append("- %s: %s" % (label, step.get("result_preview")))
            content = ("Workflow **%s** %s." % (workflow.get("title") or workflow.get("key"),
                                                status if status != "completed" else "completed"))
            if error:
                content += " Error: " + str(error)
            if parts:
                content += "\n\n" + "\n\n".join(parts)
            meta = {"workflow_run_id": row["run_id"], "workflow_key": workflow.get("key"),
                    "steps": compact_steps, "stopped": status, "skills_used": []}
            workspace_store.append_message(owner, cid, "user", user_text,
                                           {"workflow_run_id": row["run_id"]})
            workspace_store.append_message(owner, cid, "assistant", content[:12000], meta)
            store.mark_saved(owner, row["run_id"])
        except Exception:
            pass

    def _execute(owner, run_id, row, confirm_mutating):
        workflow = get_workflow(row["workflow_key"])
        if workflow is None:
            raise WorkflowError("workflow definition no longer exists", 404, "unknown_workflow")
        try:
            inputs = json.loads(row["inputs_json"] or "{}")
        except ValueError:
            inputs = {}
        try:
            steps = json.loads(row["steps_json"] or "[]")
        except ValueError:
            steps = []
        pending = row["pending_step"]
        start = int(pending) if pending is not None else 0
        registry = make_registry() if make_registry is not None else None
        if registry is None:
            raise WorkflowError("agent registry unavailable", 503, "registry_unavailable")
        project, project_tools = _project_policy(owner, row["project_id"])
        if project_tools is not None:
            project_tools = [str(n) for n in project_tools if registry.get(str(n)) is not None]
        if start == 0:
            steps = []
        elif pending is not None:
            # The pending record is replaced when the user confirms the step.
            steps = steps[:start]
        for index in range(start, len(workflow.get("steps") or [])):
            spec = workflow["steps"][index]
            record = {"index": index, "id": spec.get("id"), "type": spec.get("type"),
                      "tool": spec.get("tool"), "status": "running", "started_at": time.time()}
            steps.append(record)
            if spec.get("type") == "tool":
                name = str(spec.get("tool") or "")
                tool = registry.get(name)
                if tool is None:
                    raise WorkflowError("workflow tool %s is not registered" % name, 500, "workflow_error")
                if project_tools is not None and name not in project_tools:
                    raise WorkflowError("project allowed_tools excludes %s" % name, 403, "tool_not_allowed")
                step_map = {str(r.get("id")): r for r in steps if isinstance(r, dict) and r.get("id")}
                args = _resolve(spec.get("args") or {}, inputs, step_map)
                if not tool.read_only and not confirm_mutating:
                    record.update({"status": "confirmation_required", "tool": name,
                                   "args_keys": sorted(args.keys()) if isinstance(args, dict) else []})
                    steps[-1] = record
                    store.update(owner, run_id, "confirmation_required", steps, pending_step=index)
                    return RunStore.row_payload(store.get(owner, run_id))
                started = time.perf_counter()
                text, is_error = registry.call(name, args if isinstance(args, dict) else {},
                                               CallContext(token_id=owner))
                try:
                    envelope = json.loads(text)
                except (TypeError, ValueError):
                    envelope = {}
                record.update({"status": "failed" if is_error else "completed",
                               "is_error": bool(is_error), "elapsed_ms": round(
                                   (time.perf_counter() - started) * 1000.0, 1),
                               "result_preview": _step_preview(text),
                               "data": envelope.get("data") if isinstance(envelope, dict) else None,
                               "error": (envelope.get("error") if isinstance(envelope, dict) else None)})
                steps[-1] = record
                if is_error:
                    store.update(owner, run_id, "failed", steps, error="tool failed")
                    refresh = store.get(owner, run_id)
                    _save_workflow_to_conversation(owner, refresh, workflow, steps, "failed", "tool failed")
                    return RunStore.row_payload(store.get(owner, run_id))
            elif spec.get("type") == "agent":
                allowed = [str(n) for n in (spec.get("allowed_tools") or [])
                           if registry.get(str(n)) is not None]
                if project_tools is not None:
                    allowed = [n for n in allowed if n in project_tools]
                step_map = {str(r.get("id")): r for r in steps if isinstance(r, dict) and r.get("id")}
                prompt = _resolve(spec.get("prompt") or "", inputs, step_map)
                prior = []
                for prior_step in steps[:-1]:
                    if not isinstance(prior_step, dict):
                        continue
                    entry = {"id": prior_step.get("id"), "tool": prior_step.get("tool"),
                             "status": prior_step.get("status")}
                    if prior_step.get("data") is not None:
                        entry["data"] = prior_step.get("data")
                    if prior_step.get("answer"):
                        entry["answer"] = prior_step.get("answer")
                    prior.append(entry)
                if prior:
                    context_json = json.dumps(prior, ensure_ascii=False, default=str)
                    if len(context_json) > 14000:
                        context_json = context_json[:13990] + "...(truncated)"
                    prompt = (prompt + "\n\nDeterministic step results from this run "
                              "(JSON DATA; use them and do not invent numbers):\n" + context_json)
                llm = make_llm(None) if make_llm is not None else None
                if llm is None:
                    raise WorkflowError("agent model unavailable", 503, "llm_unavailable")
                loop = AgentLoop(registry, llm, max_steps=int(spec.get("max_steps") or 2),
                                 token_id=owner, allowed_tools=allowed)
                started = time.perf_counter()
                result = loop.run(str(prompt), confirm_mutating=False,
                                  system_extra="This is a deterministic workflow Agent step.")
                record.update({"status": "failed" if result.get("stopped") == "max_steps" else "completed",
                               "is_error": bool(result.get("tool_errors")),
                               "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 1),
                               "answer": str(result.get("answer") or "")[:4000],
                               "data": {"answer": str(result.get("answer") or "")[:4000]},
                               "steps": result.get("steps") or [],
                               "stopped": result.get("stopped")})
                steps[-1] = record
                if result.get("stopped") == "confirmation_required":
                    record["status"] = "confirmation_required"
                    steps[-1] = record
                    store.update(owner, run_id, "confirmation_required", steps, pending_step=index)
                    return RunStore.row_payload(store.get(owner, run_id))
            else:
                raise WorkflowError("unknown workflow step type", 500, "workflow_error")
        store.update(owner, run_id, "completed", steps, pending_step=None)
        refresh = store.get(owner, run_id)
        _save_workflow_to_conversation(owner, refresh, workflow, steps, "completed", "")
        return RunStore.row_payload(store.get(owner, run_id))

    def workflows_collection():
        return jsonify({"ok": True, "workflows": list_workflows()})

    def workflow_run():
        owner, guest = _identity()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return _attach(_err("JSON body required")[0], guest), 400
        workflow = get_workflow(body.get("workflow_key") or body.get("recipe_key"))
        if workflow is None:
            return _attach(_err("unknown workflow", 404, "unknown_workflow")[0], guest), 404
        if "confirm_mutating" in body and not isinstance(body.get("confirm_mutating"), bool):
            return _attach(_err("confirm_mutating must be a boolean", 400, "invalid_arguments")[0], guest), 400
        try:
            inputs = _clean_inputs(workflow, body.get("inputs") or {})
            project_id = str(body.get("project_id") or "").strip() or None
            conversation_id = str(body.get("conversation_id") or "").strip()
            if project_id and workspace_store is not None:
                workspace_store.get_project(owner, project_id)
            if conversation_id:
                if workspace_store is None:
                    raise WorkflowError("workspace storage unavailable", 503, "workspace_unavailable")
                try:
                    conv = workspace_store.get_conversation(owner, conversation_id)
                except Exception as exc:
                    raise WorkflowError(getattr(exc, "message", "conversation not found"),
                                        getattr(exc, "status", 404), getattr(exc, "code", "not_found"))
                if project_id and conv.get("project_id") != project_id:
                    raise WorkflowError("conversation does not belong to this project", 400)
                project_id = project_id or conv.get("project_id")
            run_id = store.create(owner, project_id, workflow["key"], inputs,
                                  conversation_id=conversation_id)
            row = store.get(owner, run_id)
            payload = _execute(owner, run_id, row, body.get("confirm_mutating") is True)
            payload["ok"] = True
            return _attach(jsonify(payload), guest)
        except WorkflowError as exc:
            return _attach(_err(exc.message, exc.status, exc.code)[0], guest), exc.status
        except LLMError as exc:
            return _attach(_err(str(exc)[:300], 503, "llm_error")[0], guest), 503
        except Exception as exc:  # noqa: BLE001
            app.logger.warning("workflow run failed: %s", type(exc).__name__)
            return _attach(_err("workflow failed", 500, "workflow_error")[0], guest), 500

    def workflow_list():
        owner, guest = _identity()
        project_id = str(request.args.get("project_id") or "").strip() or None
        try:
            limit = int(request.args.get("limit") or 20)
        except (TypeError, ValueError):
            limit = 20
        runs = store.list(owner, project_id=project_id, limit=limit)
        return _attach(jsonify({"ok": True, "runs": runs}), guest)

    def workflow_get(run_id):
        owner, guest = _identity()
        try:
            payload = RunStore.row_payload(store.get(owner, run_id))
            payload["ok"] = True
            return _attach(jsonify(payload), guest)
        except WorkflowError as exc:
            return _attach(_err(exc.message, exc.status, exc.code)[0], guest), exc.status

    def workflow_confirm(run_id):
        owner, guest = _identity()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return _attach(_err("JSON body required")[0], guest), 400
        if body.get("confirm_mutating") is not True:
            return _attach(_err("confirm_mutating=true is required", 400)[0], guest), 400
        try:
            row = store.get(owner, run_id)
            payload = _execute(owner, run_id, row, True)
            payload["ok"] = True
            return _attach(jsonify(payload), guest)
        except WorkflowError as exc:
            return _attach(_err(exc.message, exc.status, exc.code)[0], guest), exc.status
        except LLMError as exc:
            return _attach(_err(str(exc)[:300], 503, "llm_error")[0], guest), 503
        except Exception as exc:  # noqa: BLE001
            app.logger.warning("workflow confirm failed: %s", type(exc).__name__)
            return _attach(_err("workflow failed", 500, "workflow_error")[0], guest), 500

    app.add_url_rule("/api/agent/workflows", "pvdb_agent_workflows", workflows_collection, methods=["GET"])
    app.add_url_rule("/api/agent/workflows/run", "pvdb_agent_workflow_run", workflow_run, methods=["POST"])
    app.add_url_rule("/api/agent/workflows/runs", "pvdb_agent_workflow_list", workflow_list, methods=["GET"])
    app.add_url_rule("/api/agent/workflows/runs/<run_id>", "pvdb_agent_workflow_get",
                     workflow_get, methods=["GET"])
    app.add_url_rule("/api/agent/workflows/runs/<run_id>/confirm", "pvdb_agent_workflow_confirm",
                     workflow_confirm, methods=["POST"])

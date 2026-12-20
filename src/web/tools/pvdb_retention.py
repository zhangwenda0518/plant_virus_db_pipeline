#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Platform-wide job-result retention sweeper (default: 3 days).

The Task Center registry (`pvdb_jobs`) only stores metadata; every tool keeps
its result files in its own directory.  The tools' in-process cleanup loops are
not enough: Metabuli only schedules an in-memory timer, Primer/Fold had no
sweeper at all, and Docking's disk trim is tied to its in-memory queue.  A
restart therefore leaves old result directories behind forever.

This script is the out-of-process backstop.  It is safe to run from cron or a
systemd timer as root:

    python3 /opt/plant_virus_db/tools/pvdb_retention.py --days 3

Safety rules:
  * only deletes terminal/old jobs (queued/running rows are never removed);
  * only deletes job dirs directly under a configured root or one owner level
    below it (no "..", no symlink following);
  * `--dry-run` prints every action without touching the filesystem;
  * failures are logged and do not stop the remaining cleaners.

No third-party dependencies; Python 3.8 compatible (the deployed Cron uses
/usr/bin/python3.8).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone

DEFAULT_CONFIG = {
    "days": 3,
    "registry": "/opt/plant_virus_db/job_registry/jobs.sqlite",
    "taxablast": {
        "jobs": "/opt/plant_virus_db/taxablast_data/jobs",
        "db": "/opt/plant_virus_db/taxablast_data/taxablast.db",
    },
    "evolution": {
        "root": "/opt/plant_virus_db/evolution",
        "legacy": "/opt/plant_virus_db/plant_virus_db_pipeline/vgv_jobs_work",
    },
    "identify": {
        "jobs": "/opt/plant_virus_db/identify_jobs",
        "protect": ["primer_design"],
    },
    "orf": {"jobs": "/opt/plant_virus_db/cache/orfann_jobs"},
    "primer": {
        "jobs": [
            "/opt/plant_virus_db/primer_design_server/design_jobs",
            "/opt/plant_virus_db/identify_jobs/primer_design",
        ],
    },
    "fold": {
        "jobs": "/opt/plant_virus_db/plant_virus_db_pipeline/src/tools/uniprot_structures/colabfold_input/jobs",
        "db": "/opt/plant_virus_db/plant_virus_db_pipeline/src/tools/uniprot_structures/colabfold_input/fold_jobs.db",
    },
    "docking": {"jobs": "/opt/docking/jobs"},
    "ncbi": {
        "packages": "/opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/ncbi_submission/packages",
        "pipelines": "/opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/ncbi_submission/pipelines",
        "batches": "/opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/ncbi_submission/batches",
    },
    "analyze": {"jobs": "/opt/plant_virus_db/analyze_jobs/jobs"},
    "structure": {"jobs": "/opt/structure/jobs"},
    "agent": {
        "tasks_db": "/var/lib/pvdb-agent/agent_tasks.db",
        "similarity_db": "/var/lib/pvdb-agent/agent_similarity.db",
        "inputs": "/var/lib/pvdb-agent/agent_task_inputs",
        "similarity_days": 7,
        # Standalone /agent/ workspace (projects/conversations/messages) and
        # the UI copilot confirmation table (kept short-lived).
        "workspace_db": "/var/lib/pvdb-agent/agent_workspace.db",
        "workspace_days": 30,
        "workflow_db": "/var/lib/pvdb-agent/agent_workflow_runs.db",
        "workflow_days": 30,
        "confirm_db": "/var/lib/pvdb-agent/ui_copilot_confirm.db",
    },
}

TERMINAL = {"complete", "completed", "done", "error", "failed", "cancelled",
            "canceled", "no_result", "degraded", "skipped"}
ACTIVE = {"queued", "running", "working", "pending", "collecting", "ingesting",
          "submitted"}


def owner_component(owner):
    """Keep in sync with pvdb_sso.owner_dir_name (stdlib-only deploy copy)."""
    raw = (owner or "").strip()
    if not raw or raw == "_anonymous":
        return "_anonymous"
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", raw).strip("._-")
    if not safe:
        safe = "_anonymous"
    if safe != raw or len(safe) > 64:
        safe = (safe[:48] or "owner") + "-" + hashlib.sha1(
            raw.encode("utf-8")).hexdigest()[:12]
    return safe


def _merge(base, override):
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path=None, days=None):
    cfg = dict(DEFAULT_CONFIG)
    path = path or os.environ.get("PVDB_RETENTION_CONFIG")
    if path:
        with open(path, "r", encoding="utf-8") as fh:
            cfg = _merge(cfg, json.load(fh))
    if "metabuli" in cfg and "identify" not in cfg:
        cfg["identify"] = cfg["metabuli"]
    if days is not None:
        cfg["days"] = days
    try:
        cfg["days"] = float(cfg.get("days") or 3)
    except (TypeError, ValueError):
        cfg["days"] = 3.0
    return cfg


class Sweeper:
    def __init__(self, cfg, now=None, dry_run=False, verbose=False):
        self.cfg = cfg
        self.now = float(now if now is not None else time.time())
        self.dry_run = bool(dry_run)
        self.verbose = bool(verbose)
        self.cutoff = self.now - float(cfg.get("days", 3)) * 86400.0
        self.summary = {
            "deleted_dirs": 0, "deleted_files": 0, "deleted_rows": 0,
            "skipped_active": 0, "errors": 0, "actions": [],
        }

    # ------------------------------------------------------------------ utils
    def log(self, msg):
        if self.verbose:
            print(msg, flush=True)

    def action(self, msg):
        self.summary["actions"].append(msg)
        self.log(("[dry-run] " if self.dry_run else "") + msg)

    def within(self, root, path):
        """True when path is a direct/nested child of root (no traversal)."""
        try:
            root_abs = os.path.abspath(root)
            path_abs = os.path.abspath(path)
            return os.path.commonpath([root_abs, path_abs]) == root_abs and path_abs != root_abs
        except (ValueError, OSError):
            return False

    def rmtree(self, path, reason=""):
        if not os.path.isdir(path) or os.path.islink(path):
            return False
        if self.dry_run:
            self.action("delete dir %s (%s)" % (path, reason))
            self.summary["deleted_dirs"] += 1
            return True
        try:
            shutil.rmtree(path)
            self.action("deleted dir %s (%s)" % (path, reason))
            self.summary["deleted_dirs"] += 1
            return True
        except OSError as exc:
            self.summary["errors"] += 1
            print("ERROR: rmtree %s: %s" % (path, exc), file=sys.stderr, flush=True)
            return False

    def unlink(self, path, reason=""):
        if not os.path.isfile(path) or os.path.islink(path):
            return False
        if self.dry_run:
            self.action("delete file %s (%s)" % (path, reason))
            self.summary["deleted_files"] += 1
            return True
        try:
            os.remove(path)
            self.action("deleted file %s (%s)" % (path, reason))
            self.summary["deleted_files"] += 1
            return True
        except OSError as exc:
            self.summary["errors"] += 1
            print("ERROR: unlink %s: %s" % (path, exc), file=sys.stderr, flush=True)
            return False

    def mtime(self, path):
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0.0

    def age(self, path):
        return self.now - self.mtime(path)

    def unregister(self, service, job_id):
        path = self.cfg.get("registry")
        if not path or not os.path.isfile(path):
            return
        if self.dry_run:
            self.action("unregister registry row %s/%s" % (service, job_id))
            return
        try:
            conn = sqlite3.connect(path, timeout=20)
            try:
                conn.execute("DELETE FROM jobs WHERE service=? AND job_id=?",
                             (service, job_id))
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error as exc:
            self.summary["errors"] += 1
            print("ERROR: registry unregister %s/%s: %s" % (service, job_id, exc),
                  file=sys.stderr, flush=True)

    # --------------------------------------------------------------- cleaners
    def sweep_generic_dir(self, root, service="", protect=None):
        """Delete direct child directories older than the cutoff."""
        protect = set(protect or [])
        root = os.path.abspath(root or "")
        if not root or not os.path.isdir(root):
            return
        try:
            names = sorted(os.listdir(root))
        except OSError as exc:
            self.summary["errors"] += 1
            print("ERROR: listdir %s: %s" % (root, exc), file=sys.stderr, flush=True)
            return
        for name in names:
            if name in protect or name.startswith("."):
                continue
            path = os.path.join(root, name)
            if not self.within(root, path):
                continue
            if not os.path.isdir(path) or os.path.islink(path):
                continue
            if self.age(path) > float(self.cfg.get("days", 3)) * 86400.0:
                if self.rmtree(path, "older than %g days" % self.cfg.get("days", 3)):
                    if service:
                        self.unregister(service, name)

    def _iter_job_dirs(self, root, is_job, skip_top=()):
        """Yield flat and owner-scoped job dirs: root/<id> and root/<owner>/<id>."""
        root = os.path.abspath(root or "")
        if not root or not os.path.isdir(root):
            return
        skip_top = set(skip_top or [])
        try:
            entries = list(os.scandir(root))
        except OSError as exc:
            self.summary["errors"] += 1
            print("ERROR: scandir %s: %s" % (root, exc), file=sys.stderr, flush=True)
            return
        for entry in entries:
            if (not entry.is_dir(follow_symlinks=False)
                    or entry.name.startswith(".") or entry.name in skip_top):
                continue
            if is_job(entry.name, entry.path):
                yield entry.path
                continue
            try:
                children = list(os.scandir(entry.path))
            except OSError:
                continue
            for child in children:
                if (child.is_dir(follow_symlinks=False)
                        and not child.name.startswith(".")
                        and is_job(child.name, child.path)):
                    yield child.path

    def _drop_empty_parent(self, path, root):
        parent = os.path.dirname(path)
        if os.path.abspath(parent) == os.path.abspath(root):
            return
        try:
            if not os.listdir(parent):
                os.rmdir(parent)
        except OSError:
            pass

    def sweep_taxablast(self):
        cfg = self.cfg.get("taxablast") or {}
        db_path, jobs = cfg.get("db"), cfg.get("jobs")
        keep = set()
        if db_path and os.path.isfile(db_path):
            try:
                conn = sqlite3.connect(db_path, timeout=20)
                conn.row_factory = sqlite3.Row
                try:
                    cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
                    time_expr = "COALESCE(updated, created)" if "updated" in cols else "created"
                    rows = conn.execute(
                        "SELECT id,owner,status,%s AS stale_ts FROM jobs WHERE %s < ?"
                        % (time_expr, time_expr),
                        (self.cutoff,)).fetchall()
                    stale = [r for r in rows if (r["status"] or "").lower() in TERMINAL]
                    for row in stale:
                        jid, owner = row["id"], row["owner"] or ""
                        candidates = []
                        if jobs and owner:
                            candidates.append(os.path.join(
                                jobs, owner_component(owner), jid))
                        if jobs:
                            candidates.append(os.path.join(jobs, jid))
                        for job_dir in candidates:
                            if os.path.isdir(job_dir):
                                self.rmtree(job_dir, "taxablast terminal job")
                                self._drop_empty_parent(job_dir, jobs)
                        if not self.dry_run:
                            conn.execute("DELETE FROM jobs WHERE id=?", (jid,))
                        else:
                            self.action("delete taxablast db row %s" % jid)
                        self.unregister("taxablast", jid)
                        self.summary["deleted_rows"] += 1
                    if not self.dry_run:
                        conn.commit()
                    # Never let the orphan sweep remove a queued/running job.
                    keep = {r["id"] for r in conn.execute("SELECT id FROM jobs")}
                    if self.dry_run:
                        keep.update(r["id"] for r in stale)
                finally:
                    conn.close()
            except sqlite3.Error as exc:
                self.summary["errors"] += 1
                print("ERROR: taxablast db: %s" % exc, file=sys.stderr, flush=True)
        if jobs:
            for path in list(self._iter_job_dirs(
                    jobs, lambda name, p: bool(re.fullmatch(r"[0-9a-f]{32}", name)))):
                if os.path.basename(path) in keep:
                    continue
                if self.age(path) > float(self.cfg.get("days", 3)) * 86400.0:
                    if self.rmtree(path, "taxablast orphan job"):
                        self._drop_empty_parent(path, jobs)
                        self.unregister("taxablast", os.path.basename(path))

    def sweep_evolution(self):
        cfg = self.cfg.get("evolution") or {}
        root, legacy = cfg.get("root"), cfg.get("legacy")
        jobs_root = os.path.join(root or "", "jobs")
        out_root = os.path.join(root or "", "public", "mul")
        db_path = os.path.join(root or "", "db", "evolution.sqlite")
        keep = set()
        if os.path.isfile(db_path):
            try:
                conn = sqlite3.connect(db_path, timeout=20)
                conn.row_factory = sqlite3.Row
                try:
                    cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
                    time_expr = "COALESCE(finished, created)" if "finished" in cols else "created"
                    rows = conn.execute(
                        "SELECT id,owner,state,created,%s AS stale_ts FROM jobs WHERE %s < ?"
                        % (time_expr, time_expr),
                        (self.cutoff,)).fetchall()
                    for row in rows:
                        if (row["state"] or "").lower() not in TERMINAL:
                            self.summary["skipped_active"] += 1
                            continue
                        jid = row["id"]
                        owner = row["owner"] or "_unknown"
                        job_dir = os.path.join(jobs_root, owner, jid)
                        if os.path.isdir(job_dir):
                            self.rmtree(job_dir, "evolution terminal job")
                        if legacy:
                            old_dir = os.path.join(legacy, jid)
                            if os.path.isdir(old_dir):
                                self.rmtree(old_dir, "evolution legacy job")
                        for path in self._glob(out_root, jid):
                            if os.path.isdir(path):
                                self.rmtree(path, "evolution public output")
                            else:
                                self.unlink(path, "evolution public output")
                        if not self.dry_run:
                            conn.execute("DELETE FROM jobs WHERE id=?", (jid,))
                        else:
                            self.action("delete evolution db row %s" % jid)
                        self.unregister("evolution", jid)
                        self.summary["deleted_rows"] += 1
                    if not self.dry_run:
                        conn.commit()
                    keep = {r["id"] for r in conn.execute("SELECT id FROM jobs")}
                finally:
                    conn.close()
            except sqlite3.Error as exc:
                self.summary["errors"] += 1
                print("ERROR: evolution db: %s" % exc, file=sys.stderr, flush=True)
        # Owner/job directories that no longer have a DB row (crash leftovers).
        if os.path.isdir(jobs_root):
            for owner in sorted(os.listdir(jobs_root)):
                owner_dir = os.path.join(jobs_root, owner)
                if not os.path.isdir(owner_dir) or os.path.islink(owner_dir):
                    continue
                if self.within(jobs_root, owner_dir):
                    self.sweep_generic_dir(owner_dir, service="evolution", protect=keep)
                    try:
                        if not os.listdir(owner_dir) and self.age(owner_dir) > self.cfg["days"] * 86400:
                            if not self.dry_run:
                                os.rmdir(owner_dir)
                            else:
                                self.action("delete empty owner dir %s" % owner_dir)
                    except OSError:
                        pass

    @staticmethod
    def _glob(root, job_id):
        """Public outputs are <job_id>* (and the legacy jobID=<id> path)."""
        import glob
        if not root:
            return []
        out = list(glob.glob(os.path.join(root, str(job_id) + "*")))
        legacy = os.path.join(root, "jobID=" + str(job_id))
        if os.path.exists(legacy):
            out.append(legacy)
        return out

    @staticmethod
    def _parse_time(value):
        """Accept epoch seconds or the DB/JSON timestamps used by the tools."""
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value or "").strip()
        if not text:
            return 0.0
        if text.endswith("Z"):
            try:
                return datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S").replace(
                    tzinfo=timezone.utc).timestamp()
            except ValueError:
                pass
        for fmt, length in (("%Y-%m-%dT%H:%M:%S", 19),
                            ("%Y-%m-%d %H:%M:%S", 19),
                            ("%Y-%m-%dT%H:%M", 16),
                            ("%Y-%m-%d", 10)):
            try:
                return datetime.strptime(text[:length], fmt).timestamp()
            except ValueError:
                continue
        try:
            return float(text)
        except ValueError:
            return 0.0

    @staticmethod
    def _identify_active_ids(root):
        """Job ids whose latest task_history event is submit/start and still active."""
        active = set()
        hist = os.path.join(root or "", "task_history.jsonl")
        if not os.path.isfile(hist):
            return active
        last = {}
        try:
            with open(hist, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    jid = str(rec.get("id") or "").strip()
                    if jid:
                        last[jid] = rec
        except OSError:
            return active
        for jid, rec in last.items():
            event = str(rec.get("event") or "").lower()
            status = str(rec.get("status") or "").lower()
            if event in ("submit", "start"):
                if not status or status in ACTIVE or status in ("pending", "running", "queued"):
                    active.add(jid)
        return active

    def sweep_identify(self):
        cfg = self.cfg.get("identify") or {}
        root = cfg.get("jobs")
        protect = cfg.get("protect") or []
        if root:
            is_job = lambda name, path: bool(re.fullmatch(r"[0-9a-f]{12}", name))
            active_ids = self._identify_active_ids(root)
            for path in list(self._iter_job_dirs(root, is_job, skip_top=protect)):
                name = os.path.basename(path)
                if name in active_ids:
                    self.summary["skipped_active"] += 1
                    continue
                if self.age(path) > float(self.cfg.get("days", 3)) * 86400.0:
                    if self.rmtree(path, "identify job older than %g days"
                                   % self.cfg.get("days", 3)):
                        self._drop_empty_parent(path, root)
                        self.unregister("identify", name)
                        self.unregister("metabuli", name)
        # task_history.jsonl: keep only entries newer than the cutoff.
        hist = os.path.join(root or "", "task_history.jsonl")
        if os.path.isfile(hist):
            self._trim_jsonl(hist)

    def _trim_jsonl(self, path):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()
        except OSError as exc:
            self.summary["errors"] += 1
            print("ERROR: read %s: %s" % (path, exc), file=sys.stderr, flush=True)
            return
        kept = []
        dropped = 0
        for line in lines:
            try:
                rec = json.loads(line)
                ts = rec.get("ts") or rec.get("time")
                if isinstance(ts, (int, float)):
                    when = float(ts)
                elif isinstance(ts, str):
                    when = self._parse_time(ts)
                else:
                    when = 0.0
            except (ValueError, TypeError, json.JSONDecodeError):
                kept.append(line)
                continue
            if when and when < self.cutoff:
                dropped += 1
            else:
                kept.append(line)
        if dropped:
            if self.dry_run:
                self.action("trim %d old lines from %s" % (dropped, path))
            else:
                try:
                    tmp = path + ".tmp"
                    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                        fh.writelines(kept)
                    os.replace(tmp, path)
                    self.action("trimmed %d old lines from %s" % (dropped, path))
                except OSError as exc:
                    self.summary["errors"] += 1
                    print("ERROR: trim %s: %s" % (path, exc), file=sys.stderr, flush=True)

    def sweep_orf(self):
        root = (self.cfg.get("orf") or {}).get("jobs")
        if not root:
            return
        is_job = lambda name, path: os.path.isfile(os.path.join(path, "meta.json"))
        for path in list(self._iter_job_dirs(root, is_job)):
            if self.age(path) > float(self.cfg.get("days", 3)) * 86400.0:
                name = os.path.basename(path)
                if self.rmtree(path, "orf job older than %g days"
                               % self.cfg.get("days", 3)):
                    self._drop_empty_parent(path, root)
                    self.unregister("orf", name)

    def sweep_primer(self):
        cfg = self.cfg.get("primer") or {}
        roots = cfg.get("jobs")
        if isinstance(roots, str):
            roots = [roots]
        for root in roots or []:
            if not root or not os.path.isdir(root):
                continue
            is_job = lambda name, path: os.path.isfile(os.path.join(path, "job.json"))
            for path in list(self._iter_job_dirs(root, is_job)):
                status = self._primer_status(path)
                if status and status not in TERMINAL:
                    self.summary["skipped_active"] += 1
                    continue
                if self.age(path) > float(self.cfg.get("days", 3)) * 86400.0:
                    name = os.path.basename(path)
                    if self.rmtree(path, "primer terminal job"):
                        self._drop_empty_parent(path, root)
                        self.unregister("primer", name)

    @staticmethod
    def _primer_status(path):
        job_file = os.path.join(path, "job.json")
        if not os.path.isfile(job_file):
            return ""
        try:
            with open(job_file, "r", encoding="utf-8") as fh:
                return str((json.load(fh) or {}).get("status") or "").lower()
        except (OSError, ValueError):
            return ""

    def sweep_fold(self):
        cfg = self.cfg.get("fold") or {}
        db_path, jobs = cfg.get("db"), cfg.get("jobs")
        keep = set()
        if db_path and os.path.isfile(db_path):
            try:
                conn = sqlite3.connect(db_path, timeout=20)
                conn.row_factory = sqlite3.Row
                try:
                    cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
                    has_finished = "finished" in cols
                    fields = "id,status,created,workdir,owner" + (
                        ",finished" if has_finished else "")
                    rows = conn.execute("SELECT %s FROM jobs" % fields).fetchall()
                    for row in rows:
                        status = (row["status"] or "").lower()
                        if status not in TERMINAL:
                            self.summary["skipped_active"] += 1
                            continue
                        # Fold stores created/finished as ISO strings, not epochs.
                        created = self._parse_time(row["created"])
                        finished = (self._parse_time(row["finished"])
                                    if has_finished and row["finished"] else 0.0)
                        when = finished or created
                        if when and when >= self.cutoff:
                            continue
                        jid, workdir = row["id"], row["workdir"] or ""
                        owner = row["owner"] or ""
                        if workdir and jobs and self.within(jobs, workdir) and os.path.isdir(workdir):
                            self.rmtree(workdir, "fold terminal job")
                        if jobs:
                            guesses = []
                            try:
                                leaf = "job%04d" % int(jid)
                                if owner:
                                    guesses.append(os.path.join(
                                        jobs, owner_component(owner), leaf))
                                guesses.append(os.path.join(jobs, leaf))
                            except (TypeError, ValueError):
                                guesses = []
                            for guess in guesses:
                                if os.path.isdir(guess):
                                    self.rmtree(guess, "fold terminal job")
                                    self._drop_empty_parent(guess, jobs)
                        if not self.dry_run:
                            conn.execute("DELETE FROM jobs WHERE id=?", (jid,))
                        else:
                            self.action("delete fold db row %s" % jid)
                        self.unregister("fold", str(jid))
                        self.summary["deleted_rows"] += 1
                    if not self.dry_run:
                        conn.commit()
                    keep = {"job%04d" % int(r["id"])
                            for r in conn.execute("SELECT id FROM jobs")
                            if str(r["id"]).isdigit()}
                finally:
                    conn.close()
            except (sqlite3.Error, ValueError) as exc:
                self.summary["errors"] += 1
                print("ERROR: fold db: %s" % exc, file=sys.stderr, flush=True)
        if jobs:
            is_job = lambda name, path: bool(re.fullmatch(r"job\d{4,}", name))
            for path in list(self._iter_job_dirs(jobs, is_job)):
                name = os.path.basename(path)
                if name in keep:
                    continue
                if self.age(path) > float(self.cfg.get("days", 3)) * 86400.0:
                    if self.rmtree(path, "fold orphan job"):
                        self._drop_empty_parent(path, jobs)
                        if name[3:].isdigit():
                            self.unregister("fold", str(int(name[3:])))

    def sweep_docking(self):
        cfg = self.cfg.get("docking") or {}
        root = cfg.get("jobs")
        if not root or not os.path.isdir(root):
            return
        def is_job(name, path):
            return (os.path.isfile(os.path.join(path, "result.json"))
                    or bool(re.fullmatch(r"[0-9a-f]{10}", name)))
        for path in list(self._iter_job_dirs(root, is_job)):
            status, finished = self._docking_status(path)
            if status and status not in TERMINAL:
                self.summary["skipped_active"] += 1
                continue
            when = finished or self.mtime(path)
            if self.now - when > float(self.cfg.get("days", 3)) * 86400.0:
                name = os.path.basename(path)
                if self.rmtree(path, "docking terminal job"):
                    self._drop_empty_parent(path, root)
                    self.unregister("docking", name)

    @staticmethod
    def _docking_status(path):
        result = os.path.join(path, "result.json")
        if not os.path.isfile(result):
            return "", 0.0
        try:
            with open(result, "r", encoding="utf-8") as fh:
                data = json.load(fh) or {}
            status = str(data.get("status") or "").lower()
            when = data.get("finished") or data.get("created") or 0.0
            if isinstance(when, str):
                try:
                    when = float(when)
                except ValueError:
                    when = Sweeper._parse_time(when)
            return status, float(when or 0.0)
        except (OSError, ValueError, TypeError):
            return "", 0.0

    def sweep_ncbi(self):
        cfg = self.cfg.get("ncbi") or {}
        for key, marker in (("packages", "package.json"),
                            ("batches", "batch.json")):
            root = cfg.get(key)
            if not root:
                continue
            is_job = lambda name, path, marker=marker: os.path.isfile(
                os.path.join(path, marker))
            for path in list(self._iter_job_dirs(root, is_job)):
                name = os.path.basename(path)
                if self.age(path) > float(self.cfg.get("days", 3)) * 86400.0:
                    if self.rmtree(path, "ncbi terminal %s" % key.rstrip("s")):
                        self._drop_empty_parent(path, root)
                        self.unregister("ncbi", name)
        root = cfg.get("pipelines")
        if not root or not os.path.isdir(root):
            return
        files = []
        try:
            entries = list(os.scandir(root))
        except OSError:
            return
        for entry in entries:
            if entry.is_file(follow_symlinks=False) and entry.name.endswith(".json"):
                files.append(entry.path)
            elif entry.is_dir(follow_symlinks=False):
                try:
                    children = list(os.scandir(entry.path))
                except OSError:
                    continue
                for child in children:
                    if child.is_file(follow_symlinks=False) and child.name.endswith(".json"):
                        files.append(child.path)
        for path in files:
            name = os.path.basename(path)
            status, when = self._pipeline_status(path)
            if status and status not in TERMINAL:
                self.summary["skipped_active"] += 1
                continue
            when = when or self.mtime(path)
            if self.now - when > float(self.cfg.get("days", 3)) * 86400.0:
                if self.unlink(path, "ncbi terminal pipeline"):
                    self._drop_empty_parent(path, root)
                    self.unregister("ncbi", name[:-5])

    @staticmethod
    def _pipeline_status(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh) or {}
            status = str(data.get("status") or "").lower()
            when = data.get("updated") or data.get("finished") or data.get("created") or 0.0
            if isinstance(when, str):
                try:
                    when = float(when)
                except ValueError:
                    when = Sweeper._parse_time(when)
            return status, float(when or 0.0)
        except (OSError, ValueError, TypeError):
            return "", 0.0

    @staticmethod
    def _read_json(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh) or {}
        except (OSError, ValueError):
            return {}

    def sweep_analyze(self):
        root = (self.cfg.get("analyze") or {}).get("jobs")
        if not root or not os.path.isdir(root):
            return
        job_re = re.compile(r"^anl_\d{8}_\d{6}_[0-9a-f]{8}$")
        is_job = lambda name, path: os.path.isfile(os.path.join(path, "state.json")) or bool(job_re.match(name))
        for path in list(self._iter_job_dirs(root, is_job)):
            state = self._read_json(os.path.join(path, "state.json"))
            status = str(state.get("status") or "").lower()
            if status and status not in TERMINAL:
                self.summary["skipped_active"] += 1
                continue
            when = (self._parse_time(state.get("finished") or "")
                    or self._parse_time(state.get("created") or "")
                    or self.mtime(path))
            if self.now - when <= float(self.cfg.get("days", 3)) * 86400.0:
                continue
            name = os.path.basename(path)
            if self.rmtree(path, "analyze terminal job"):
                self._drop_empty_parent(path, root)
                self.unregister("analyze", name)

    def sweep_structure(self):
        root = (self.cfg.get("structure") or {}).get("jobs")
        if not root or not os.path.isdir(root):
            return
        is_job = lambda name, path: (os.path.isfile(os.path.join(path, "result.json"))
                                     or bool(re.fullmatch(r"[0-9a-f]{10}", name)))
        for path in list(self._iter_job_dirs(root, is_job)):
            result = self._read_json(os.path.join(path, "result.json"))
            status = str(result.get("status") or "").lower()
            if status and status not in TERMINAL:
                self.summary["skipped_active"] += 1
                continue
            when = (self._parse_time(result.get("finished") or "")
                    or self._parse_time(result.get("created") or "")
                    or self.mtime(path))
            if self.now - when <= float(self.cfg.get("days", 3)) * 86400.0:
                continue
            name = os.path.basename(path)
            if self.rmtree(path, "structure terminal job"):
                self._drop_empty_parent(path, root)
                self.unregister("structure", name)

    def sweep_agent(self):
        """Retain agent-runtime tasks/inputs for ``days`` and similarity rows 7 days."""
        cfg = self.cfg.get("agent") or {}
        days = float(self.cfg.get("days", 3))
        cutoff = self.now - days * 86400.0
        expired_tasks = set()
        live_tasks = None
        # 1) tasks + events
        tasks_db = cfg.get("tasks_db")
        if tasks_db and os.path.isfile(tasks_db):
            try:
                conn = sqlite3.connect(tasks_db, timeout=20)
                conn.row_factory = sqlite3.Row
                try:
                    tables = {r[0] for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'")}
                    if "agent_tasks" in tables:
                        rows = conn.execute(
                            "SELECT task_id,status,updated_at,finished_at FROM agent_tasks"
                        ).fetchall()
                        live_tasks = set()
                        for r in rows:
                            if str(r["status"] or "").lower() in ACTIVE:
                                self.summary["skipped_active"] += 1
                                live_tasks.add(r["task_id"])
                                continue
                            when = (self._parse_time(r["updated_at"])
                                    or self._parse_time(r["finished_at"]) or 0.0)
                            if when and when < cutoff:
                                expired_tasks.add(r["task_id"])
                            else:
                                live_tasks.add(r["task_id"])
                        for tid in sorted(expired_tasks):
                            if not self.dry_run:
                                conn.execute("DELETE FROM agent_tasks WHERE task_id=?", (tid,))
                                if "agent_task_events" in tables:
                                    conn.execute("DELETE FROM agent_task_events WHERE task_id=?", (tid,))
                            else:
                                self.action("delete agent task row %s" % tid)
                            self.summary["deleted_rows"] += 1
                        if "agent_task_events" in tables:
                            if self.dry_run:
                                orphan_events = conn.execute(
                                    "SELECT COUNT(*) FROM agent_task_events "
                                    "WHERE task_id NOT IN (SELECT task_id FROM agent_tasks)"
                                ).fetchone()[0]
                                if orphan_events:
                                    self.action("delete %d orphan agent event row(s)" % orphan_events)
                            else:
                                cur = conn.execute(
                                    "DELETE FROM agent_task_events "
                                    "WHERE task_id NOT IN (SELECT task_id FROM agent_tasks)")
                                self.summary["deleted_rows"] += max(0, cur.rowcount)
                        if not self.dry_run:
                            conn.commit()
                finally:
                    conn.close()
            except sqlite3.Error as exc:
                self.summary["errors"] += 1
                print("ERROR: agent tasks db: %s" % exc, file=sys.stderr, flush=True)
        # 2) stored input FASTA files (expired tasks + orphan uploads older than cutoff)
        inputs_dir = cfg.get("inputs")
        if inputs_dir and os.path.isdir(inputs_dir):
            try:
                names = sorted(os.listdir(inputs_dir))
            except OSError:
                names = []
            for name in names:
                if not name.endswith(".fasta"):
                    continue
                path = os.path.join(inputs_dir, name)
                if not os.path.isfile(path) or os.path.islink(path):
                    continue
                stem = name[:-6]
                if stem in expired_tasks:
                    self.unlink(path, "agent task input")
                elif live_tasks is not None:
                    if stem not in live_tasks and self.age(path) > days * 86400.0:
                        self.unlink(path, "agent orphan input")
                elif self.age(path) > days * 86400.0:
                    self.unlink(path, "agent orphan input")
        # 3) similarity search rows follow the documented 7-day retention
        sim_db = cfg.get("similarity_db")
        if sim_db and os.path.isfile(sim_db):
            try:
                sim_days = max(days, float(cfg.get("similarity_days", 7)))
            except (TypeError, ValueError):
                sim_days = 7.0
            sim_cutoff = self.now - sim_days * 86400.0
            try:
                conn = sqlite3.connect(sim_db, timeout=20)
                try:
                    tables = {r[0] for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'")}
                    if "agent_similarity" in tables:
                        cur = conn.execute(
                            "DELETE FROM agent_similarity WHERE created_ts < ?",
                            (sim_cutoff,))
                        if self.dry_run:
                            self.action("delete %d expired similarity row(s)" % cur.rowcount)
                            conn.rollback()
                        else:
                            conn.commit()
                        self.summary["deleted_rows"] += max(0, cur.rowcount)
                finally:
                    conn.close()
            except sqlite3.Error as exc:
                self.summary["errors"] += 1
                print("ERROR: agent similarity db: %s" % exc, file=sys.stderr, flush=True)

    def sweep_agent_workspace(self):
        """Clean up standalone /agent/ workspace history older than workspace_days.

        Conversations whose ``updated_at`` is older than the retention window
        are deleted together with their messages; empty projects older than the
        same window are removed; orphan messages are trimmed defensively.
        """
        cfg = self.cfg.get("agent") or {}
        db_path = cfg.get("workspace_db")
        if not db_path or not os.path.isfile(db_path):
            return
        try:
            days = float(cfg.get("workspace_days", 30))
        except (TypeError, ValueError):
            days = 30.0
        cutoff = self.now - max(1.0, days) * 86400.0
        try:
            conn = sqlite3.connect(db_path, timeout=20)
            try:
                tables = {r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                deleted_msgs = 0
                deleted_convs = 0
                deleted_projects = 0
                deleted_uploads = 0
                if "agent_conversations" in tables:
                    old_convs = [r[0] for r in conn.execute(
                        "SELECT id FROM agent_conversations WHERE updated_at < ?",
                        (cutoff,)).fetchall()]
                    for cid in old_convs:
                        if self.dry_run:
                            if "agent_messages" in tables:
                                n = conn.execute(
                                    "SELECT COUNT(*) FROM agent_messages WHERE conversation_id=?",
                                    (cid,)).fetchone()[0] or 0
                                deleted_msgs += int(n)
                            deleted_convs += 1
                            continue
                        # Re-check activity in the DELETE itself. A turn may refresh
                        # updated_at after the candidate query but before this loop.
                        cur = conn.execute(
                            "DELETE FROM agent_conversations WHERE id=? AND updated_at < ?",
                            (cid, cutoff))
                        if not cur.rowcount:
                            continue
                        deleted_convs += 1
                        if "agent_messages" in tables:
                            cur = conn.execute(
                                "DELETE FROM agent_messages WHERE conversation_id=?", (cid,))
                            deleted_msgs += max(0, cur.rowcount)
                if "agent_messages" in tables and "agent_conversations" in tables:
                    orphan_where = ("created_at < ? AND conversation_id NOT IN "
                                    "(SELECT id FROM agent_conversations)")
                    if self.dry_run:
                        deleted_msgs += int(conn.execute(
                            "SELECT COUNT(*) FROM agent_messages WHERE " + orphan_where,
                            (cutoff,)).fetchone()[0] or 0)
                    else:
                        cur = conn.execute(
                            "DELETE FROM agent_messages WHERE " + orphan_where, (cutoff,))
                        deleted_msgs += max(0, cur.rowcount)
                if "agent_projects" in tables:
                    old_projects = [r[0] for r in conn.execute(
                        "SELECT p.id FROM agent_projects p WHERE p.updated_at < ? AND NOT EXISTS "
                        "(SELECT 1 FROM agent_conversations c WHERE c.project_id=p.id AND c.owner_key=p.owner_key)",
                        (cutoff,)).fetchall()]
                    for pid in old_projects:
                        if self.dry_run:
                            deleted_projects += 1
                            continue
                        # A new conversation can attach between the candidate query
                        # and this DELETE. Re-check both conditions atomically.
                        cur = conn.execute(
                            "DELETE FROM agent_projects WHERE id=? AND updated_at < ? AND NOT EXISTS "
                            "(SELECT 1 FROM agent_conversations c WHERE c.project_id=agent_projects.id "
                            "AND c.owner_key=agent_projects.owner_key)",
                            (pid, cutoff))
                        if cur.rowcount:
                            deleted_projects += 1
                if "agent_uploads" in tables:
                    if self.dry_run:
                        deleted_uploads = int(conn.execute(
                            "SELECT COUNT(*) FROM agent_uploads WHERE created_at < ?",
                            (cutoff,)).fetchone()[0] or 0)
                    else:
                        cur = conn.execute(
                            "DELETE FROM agent_uploads WHERE created_at < ?", (cutoff,))
                        deleted_uploads = max(0, cur.rowcount)
                if self.dry_run:
                    conn.rollback()
                else:
                    conn.commit()
                self.summary["deleted_rows"] += (deleted_msgs + deleted_convs +
                                                 deleted_projects + deleted_uploads)
                if deleted_convs or deleted_msgs or deleted_projects or deleted_uploads:
                    self.action("agent workspace cleanup: %d conversation(s), %d message(s), %d project(s), %d upload(s)" % (
                        deleted_convs, deleted_msgs, deleted_projects, deleted_uploads))
            finally:
                conn.close()
        except sqlite3.Error as exc:
            self.summary["errors"] += 1
            print("ERROR: agent workspace db: %s" % exc, file=sys.stderr, flush=True)
        # Deterministic workflow run audit records follow the same retention window.
        wf_db = cfg.get("workflow_db")
        if wf_db and os.path.isfile(wf_db):
            try:
                wdays = float(cfg.get("workflow_days", days))
            except (TypeError, ValueError):
                wdays = days
            wcutoff = self.now - max(1.0, wdays) * 86400.0
            try:
                conn = sqlite3.connect(wf_db, timeout=20)
                try:
                    tables = {r[0] for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'")}
                    if "agent_workflow_runs" in tables:
                        if self.dry_run:
                            old_runs = conn.execute(
                                "SELECT COUNT(*) FROM agent_workflow_runs WHERE updated_at < ?",
                                (wcutoff,)).fetchone()[0] or 0
                            if old_runs:
                                self.action("delete %d old workflow run row(s)" % old_runs)
                            self.summary["deleted_rows"] += int(old_runs)
                            conn.rollback()
                        else:
                            cur = conn.execute(
                                "DELETE FROM agent_workflow_runs WHERE updated_at < ?",
                                (wcutoff,))
                            conn.commit()
                            self.summary["deleted_rows"] += max(0, cur.rowcount)
                finally:
                    conn.close()
            except sqlite3.Error as exc:
                self.summary["errors"] += 1
                print("ERROR: agent workflow db: %s" % exc, file=sys.stderr, flush=True)

    def sweep_registry(self):
        path = self.cfg.get("registry")
        if not path or not os.path.isfile(path):
            return
        try:
            conn = sqlite3.connect(path, timeout=20)
            try:
                active = sorted({str(x).lower() for x in ACTIVE} | {"queued", "running"})
                placeholders = ",".join("?" for _ in active)
                rows = conn.execute(
                    "SELECT service,job_id FROM jobs "
                    "WHERE COALESCE(updated, created) < ? "
                    "AND LOWER(status) NOT IN (%s)" % placeholders,
                    (self.cutoff,) + tuple(active),
                ).fetchall()
                for service, job_id in rows:
                    if self.dry_run:
                        self.action("delete registry row %s/%s" % (service, job_id))
                    else:
                        conn.execute(
                            "DELETE FROM jobs WHERE service=? AND job_id=?",
                            (service, job_id))
                    self.summary["deleted_rows"] += 1
                if not self.dry_run:
                    conn.commit()
            finally:
                conn.close()
        except sqlite3.Error as exc:
            self.summary["errors"] += 1
            print("ERROR: registry sweep: %s" % exc, file=sys.stderr, flush=True)

    def run(self):
        for name in ("taxablast", "evolution", "identify", "orf", "primer",
                     "fold", "docking", "ncbi", "analyze", "structure", "agent",
                     "agent_workspace"):
            fn = getattr(self, "sweep_" + name)
            try:
                fn()
            except Exception as exc:  # one broken tool must not stop the rest
                self.summary["errors"] += 1
                print("ERROR: %s cleaner: %s: %s" % (name, type(exc).__name__, exc),
                      file=sys.stderr, flush=True)
        self.sweep_registry()
        return self.summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="Delete job results older than N days")
    parser.add_argument("--days", type=float, default=None,
                        help="retention in days (default: 3, or config value)")
    parser.add_argument("--config", default=None, help="JSON config file")
    parser.add_argument("--dry-run", action="store_true", help="print actions only")
    parser.add_argument("--now", type=float, default=None,
                        help="override current epoch (tests)")
    parser.add_argument("--json", action="store_true", help="print a JSON summary")
    parser.add_argument("--quiet", action="store_true", help="only errors")
    args = parser.parse_args(argv)

    cfg = load_config(args.config, args.days)
    sweeper = Sweeper(cfg, now=args.now, dry_run=args.dry_run,
                      verbose=not args.quiet)
    summary = sweeper.run()
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    elif not args.quiet:
        print("retention: %s dirs, %s files, %s rows, %s active kept, %s errors (cutoff=%s)"
              % (summary["deleted_dirs"], summary["deleted_files"],
                 summary["deleted_rows"], summary["skipped_active"],
                 summary["errors"],
                 datetime.fromtimestamp(sweeper.cutoff).strftime("%Y-%m-%d %H:%M:%S")))
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())

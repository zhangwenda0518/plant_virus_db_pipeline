#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Archive a finished Virus-Evolution job as a permanent public example.

Run on the server as root (the job worker writes as ``pvdb-evo``)::

    python3 tools/evolution_example_archive.py vgv_20261213_185649_e36d0da2

What it does
------------
1. Moves the finished job directory into
   ``src/web/site/tools/evolution/examples/<job_id>/job``.
2. Moves every public result file (``<job_id>*`` and ``jobID=<job_id>``) into
   ``src/web/site/tools/evolution/examples/<job_id>/results``.
3. Symlinks ``evolution/jobs/_unknown/<job_id>`` at the archived job dir and
   each ``evolution/public/mul/<name>`` at the archived result file.
4. Deletes the job's row from the evolution SQLite database.

The result is an ordinary public job from the API's point of view (status,
alignment, mutation CSV/VCF, metadata, reference, bundle and CDS endpoints all
keep working), but the retention sweeper no longer sees a database row or a
real directory under ``jobs/``, so the bundle survives the 3-day TTL.

The example is therefore permanent until ``docs`` is replaced or the
``examples`` directory is removed.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import sqlite3
import sys

DEFAULT_ROOT = "/opt/plant_virus_db/plant_virus_db_pipeline"
DEFAULT_EVO = "/opt/plant_virus_db/evolution"


def fail(msg: str) -> None:
    print("ERROR: " + msg, file=sys.stderr)
    raise SystemExit(1)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job_id", help="finished job id (vgv_YYYYMMDD_HHMMSS_xxxxxxxx)")
    ap.add_argument("--root", default=os.environ.get("PVDB_ROOT", DEFAULT_ROOT),
                    help="pipeline root (default: %(default)s)")
    ap.add_argument("--evo", default=os.environ.get("VGV_EVO_ROOT", DEFAULT_EVO),
                    help="evolution runtime root (default: %(default)s)")
    ap.add_argument("--force", action="store_true", help="replace an existing archive")
    args = ap.parse_args()

    job = args.job_id
    from vgv_jobs.job_privacy import JOB_ID, approved
    if not JOB_ID.fullmatch(job):
        fail("not a vgv job id: " + job)

    jobs_root = os.path.join(args.evo, "jobs")
    out_root = os.path.join(args.evo, "public", "mul")
    db_path = os.path.join(args.evo, "db", "evolution.sqlite")
    ex_root = os.path.join(args.root, "src/web/site", "tools", "evolution", "examples")
    dest = os.path.join(ex_root, job)
    dest_job = os.path.join(dest, "job")
    dest_res = os.path.join(dest, "results")

    # Fail before touching any files. Legacy guest flags were never approval.
    if not os.path.isfile(db_path):
        fail("a reviewed publication record is required")
    with sqlite3.connect(db_path, timeout=10) as gate:
        gate.row_factory = sqlite3.Row
        row = gate.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
        if not row or not approved(dict(row)):
            fail("the task is not approved for public archiving")

    # Locate the source job directory: jobs/<owner>/<id> (current) or jobs/<id>.
    candidates = glob.glob(os.path.join(jobs_root, "*", job)) + [os.path.join(jobs_root, job)]
    src_job = next((p for p in candidates if os.path.isdir(p)), None)
    if not src_job:
        fail("job directory not found under " + jobs_root)

    status_path = os.path.join(src_job, "status.json")
    if not os.path.isfile(status_path):
        fail("missing status.json in " + src_job)
    try:
        status = json.load(open(status_path, encoding="utf-8"))
    except Exception as exc:
        fail("cannot read status.json: %s" % exc)
    if (status.get("state") or "") != "done":
        fail("job is %r, only finished jobs can be archived" % status.get("state"))

    if os.path.exists(dest):
        if not args.force:
            fail("archive already exists: %s (use --force to replace)" % dest)
        shutil.rmtree(dest)

    results = sorted(glob.glob(os.path.join(out_root, job + "*")))
    legacy = os.path.join(out_root, "jobID=" + job)
    if os.path.isfile(legacy):
        results.append(legacy)
    if not results:
        fail("no public result files found for " + job)

    os.makedirs(dest_res)
    print("archive -> " + dest)
    shutil.move(src_job, dest_job)
    moved = []
    for path in results:
        name = os.path.basename(path)
        target = os.path.join(dest_res, name)
        shutil.move(path, target)
        moved.append(name)
        print("  result " + name)

    # Make the archived status point at the human page instead of the old VGV view.
    status["url"] = "/tools/evolution/app/index.html?jobID=" + job
    status.pop("owner", None)
    with open(os.path.join(dest_job, "status.json"), "w", encoding="utf-8") as fh:
        json.dump(status, fh, ensure_ascii=False)

    # Wire the API back to the archived files with symlinks.  The retention
    # sweeper skips symlinks, so these bundles are not TTL-collected.
    unknown = os.path.join(jobs_root, "_unknown")
    os.makedirs(unknown, exist_ok=True)
    link_job = os.path.join(unknown, job)
    if os.path.islink(link_job) or os.path.exists(link_job):
        os.remove(link_job)
    os.symlink(dest_job, link_job)
    print("  link " + link_job + " -> " + dest_job)

    for name in moved:
        link = os.path.join(out_root, name)
        if os.path.islink(link) or os.path.exists(link):
            os.remove(link)
        os.symlink(os.path.join(dest_res, name), link)
    print("  links %d public result file(s)" % len(moved))

    # Drop the database row: job_dir() then resolves through jobs/_unknown,
    # and retention has nothing to expire. Approval was checked before copying.
    if os.path.isfile(db_path):
        conn = sqlite3.connect(db_path, timeout=20)
        try:
            conn.execute("DELETE FROM jobs WHERE id=?", (job,))
            conn.commit()
        finally:
            conn.close()
        print("  removed database row")

    print("OK  open /tools/evolution/app/index.html?jobID=%s&step=result" % job)


if __name__ == "__main__":
    main()

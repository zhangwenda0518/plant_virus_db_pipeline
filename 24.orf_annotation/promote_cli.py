#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""promote_cli.py -- operator entry point for the monthly AUTO-INGEST job.

The web app collects and triages submissions; this CLI is what the monthly
rebuild calls from cron (or a human from a shell).  It does exactly four things,
all of them auditable in the TSVs:

    collect  --job <id>     quarantine one job's gene-call proteins
    triage                  apply the auto_triage policy to pending rows
    list                    show submissions (filter status / novelty)
    promote                 append accepted rows to submissions_promoted.tsv
    reject                  reject rows with a reason

`cds_annot.tsv` is never written here -- see INGEST.md for the hand-off.

Examples
--------
    # monthly, in order
    python3.8 promote_cli.py triage
    python3.8 promote_cli.py promote --novelty novel --status accepted
    python3.8 promote_cli.py promote --id s1a2b3c4d5e6f --id s9f8e7d6c5b4a

    # review
    python3.8 promote_cli.py list --status pending --novelty novel
    python3.8 promote_cli.py reject --id s1a2b3c4d5e6f --reason "host RDRP contaminant"

    # one-off collection of a job that was uploaded through the web app
    python3.8 promote_cli.py collect --job j20261101_120000_ab12cd

Run with `python -I` in cron so the module directory is not silently searched;
this file adds its own directory to sys.path explicitly.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ingest  # noqa: E402


def cmd_collect(args):
    res = ingest.collect_job(args.job, submitter_ip=args.ip,
                             commit=not args.dry_run)
    if not args.no_triage and not args.dry_run:
        res["triage"] = ingest.auto_triage()
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def cmd_triage(args):
    print(json.dumps(ingest.auto_triage(commit=not args.dry_run),
                     indent=2, ensure_ascii=False))
    return 0


def cmd_list(args):
    rows, total = ingest.list_submissions(status=args.status or None,
                                          novelty=args.novelty or None,
                                          job_id=args.job or None,
                                          limit=args.limit, offset=args.offset)
    cols = ["submission_id", "status", "novelty", "job_id", "genome", "orf_id",
            "aa_len", "canonical_function", "function_source",
            "function_confidence"]
    if args.json:
        print(json.dumps({"total": total, "rows": rows},
                         indent=2, ensure_ascii=False))
        return 0
    print("\t".join(cols))
    for r in rows:
        print("\t".join(str(r.get(c, "")) for c in cols))
    print("# %d shown / %d matched" % (len(rows), total))
    return 0


def cmd_promote(args):
    ids = list(args.id)
    if not ids:
        status = args.status
        rows, _ = ingest.list_submissions(status=status or None,
                                          novelty=args.novelty or None)
        if not status:
            # never bulk-promote rejected rows by accident
            rows = [r for r in rows if r.get("status") != ingest.STATUS_REJECTED]
        ids = [r["submission_id"] for r in rows]
    if not ids:
        print(json.dumps({"promoted": 0, "note": "nothing matched"},
                         indent=2))
        return 0
    if args.dry_run:
        print(json.dumps({"would_promote": ids, "n": len(ids)}, indent=2))
        return 0
    res = ingest.promote(ids, reviewed_by=args.reviewer, note=args.note,
                         allow_rejected=args.allow_rejected)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if not res.get("missing") else 2


def cmd_reject(args):
    res = ingest.reject(args.id, reason=args.reason, reviewed_by=args.reviewer)
    print(json.dumps(res, indent=2))
    return 0


def cmd_stats(args):
    print(json.dumps(ingest.status_summary(), indent=2, ensure_ascii=False))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(
        prog="promote_cli.py",
        description="AUTO-INGEST operator CLI (quarantine -> triage -> promote)")
    ap.add_argument("--dry-run", action="store_true",
                    help="read-only: print what would happen")
    # A subcommand also accepts --dry-run after its own name; SUPPRESS keeps the
    # subparser from clobbering a value given before the subcommand.
    dry = dict(action="store_true", default=argparse.SUPPRESS,
               help="read-only (same as --dry-run before the subcommand)")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("collect", help="collect one job's proteins")
    p.add_argument("--job", required=True, help="job id under ORFANN_JOBS")
    p.add_argument("--ip", default="", help="submitter IP to record")
    p.add_argument("--no-triage", action="store_true")
    p.add_argument("--dry-run", **dry)
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("triage", help="apply the auto_triage policy")
    p.add_argument("--dry-run", **dry)
    p.set_defaults(func=cmd_triage)

    p = sub.add_parser("list", help="list submissions")
    p.add_argument("--status", default="pending",
                   help="pending|accepted|rejected|promoted (comma separated, "
                        "'all' for everything)")
    p.add_argument("--novelty", default="", help="novel|divergent|known|unknown")
    p.add_argument("--job", default="", help="restrict to one job id")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("promote", help="promote to submissions_promoted.tsv")
    p.add_argument("--id", action="append", default=[],
                   help="submission id (repeatable); omit to select by class")
    p.add_argument("--novelty", default="", help="select rows of this novelty")
    p.add_argument("--status", default="accepted",
                   help="select rows of this status (default accepted)")
    p.add_argument("--reviewer", default="promote_cli")
    p.add_argument("--note", default="")
    p.add_argument("--allow-rejected", action="store_true",
                   help="promote a previously rejected row (recorded)")
    p.add_argument("--dry-run", **dry)
    p.set_defaults(func=cmd_promote)

    p = sub.add_parser("reject", help="reject submissions")
    p.add_argument("--id", action="append", required=True)
    p.add_argument("--reason", default="")
    p.add_argument("--reviewer", default="promote_cli")
    p.add_argument("--dry-run", **dry)
    p.set_defaults(func=cmd_reject)

    p = sub.add_parser("stats", help="counts by status / novelty")
    p.set_defaults(func=cmd_stats)
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.cmd == "list" and str(args.status).lower() == "all":
        args.status = ""
    if not getattr(args, "func", None):
        ap.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

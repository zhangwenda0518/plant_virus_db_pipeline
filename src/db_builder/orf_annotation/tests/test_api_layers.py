#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression test for POST /api/submit layers parsing (src/db_builder/orf_annotation).

Run from the repository root (or module directory):

    python src/db_builder/orf_annotation/tests/test_api_layers.py

Uses a throw-away ORFANN_JOBS directory and monkeypatches ``app.run_job`` so
the route is exercised through Flask's test client without running the real
annotation pipeline.
"""

import os
import shutil
import sys
import tempfile

MODULE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(MODULE_DIR)))
JOBS = tempfile.mkdtemp(prefix="orfann_layers_test_")
os.environ["ORFANN_JOBS"] = JOBS
os.environ["ORFANN_NO_SWEEP"] = "1"
os.environ["PVDB_LEASE_DB"] = os.path.join(JOBS, "lease.sqlite")
sys.path.insert(0, MODULE_DIR)
sys.path.insert(0, os.path.join(ROOT, "src/web/tools"))

import app  # noqa: E402

FASTA = ">synthetic\n" + ("ATG" * 40) + "\n"


def _post(client, layers, include=True):
    payload = {"fasta": FASTA}
    if include:
        payload["layers"] = layers
    return client.post("/api/submit", json=payload)


def main():
    checks = 0

    # 1) helper accepts string / list / tuple / None and filters invalid entries
    helper_cases = [
        ("seq", ["seq"]),
        (" HMM , cdd , bogus , SEQ ", ["hmm", "cdd", "seq"]),
        (["SEQ", "bfvd", "seq", "bad", 123, None], ["seq", "bfvd"]),
        (("hmm", "SEQ"), ["hmm", "seq"]),
        (["seq,bfvd"], ["seq", "bfvd"]),
        ("", ["seq"]),
        ("   ", ["seq"]),
        (None, ["seq"]),
        ([], ["seq"]),
        (["bogus", 42], ["seq"]),
        (123, ["seq"]),
        ({"layers": "seq"}, ["seq"]),
    ]
    for raw, expected in helper_cases:
        got = app._parse_layers(raw)
        assert got == expected, (raw, got, expected)
    checks += 1
    print("PASS _parse_layers accepts str/list/tuple/None and filters invalid")

    # 2) POST /api/submit with the original crash payload {"layers": "seq"}
    #    plus list / invalid / missing forms must all return 201 and pass the
    #    normalised layer list to run_job.
    api_cases = [
        ("string", "seq", True, ["seq"]),
        ("string mixed", " HMM , cdd , bogus , SEQ ", True,
         ["hmm", "cdd", "seq"]),
        ("list", ["SEQ", "bfvd", "seq", "bad", 123, None], True,
         ["seq", "bfvd"]),
        ("empty string", "", True, ["seq"]),
        ("whitespace", "   ", True, ["seq"]),
        ("null", None, True, ["seq"]),
        ("empty list", [], True, ["seq"]),
        ("invalid only", ["bogus", 42], True, ["seq"]),
        ("scalar int", 123, True, ["seq"]),
        ("object", {"x": 1}, True, ["seq"]),
        ("missing", None, False, ["seq"]),
    ]

    captured = []

    def fake_run_job(*args, **kwargs):
        captured.append(kwargs)
        return {"job": "jtestlayers0001", "genomes": 1, "n_orfs": 0,
                "annotation": {}}

    orig_run_job = app.run_job
    app.run_job = fake_run_job
    try:
        client = app.app.test_client()
        for name, raw, include, expected in api_cases:
            captured.clear()
            resp = _post(client, raw, include=include)
            assert resp.status_code == 201, (name, resp.status_code,
                                             resp.get_data(as_text=True)[:300])
            body = resp.get_json()
            assert body["job"] == "jtestlayers0001", (name, body)
            assert len(captured) == 1, (name, captured)
            got = captured[0].get("layers")
            assert got == expected, (name, raw, got, expected)
        checks += 1
        print("PASS POST /api/submit layers variants (%d cases)" % len(api_cases))
    finally:
        app.run_job = orig_run_job

    print("\nALL %d CHECKS PASSED" % checks)


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(JOBS, ignore_errors=True)

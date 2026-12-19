# -*- coding: utf-8 -*-
"""Regression test for the miRNA–target strand orientation fix.

Run from the repository root:
    python -I src/tools/pamirdb/scripts/test_alignment_orientation.py

The DP expects the target in 3'→5' alignment order internally, but the public
contract of ``align_mirna_to_target`` is a 5'→3' target sequence.  A perfect
21-bp duplex must score 21 × 5 = 105, receive a duplex MFE below the −20
filter, and report the target span on the original 5'→3' coordinates.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from alignment import align_mirna_to_target  # noqa: E402
from consensus import run_consensus_prediction  # noqa: E402

COMP = str.maketrans("ACGT", "TGCA")


def rc(seq: str) -> str:
    return seq.translate(COMP)[::-1]


def main() -> int:
    guide = "TCGACACCGTAACTGCCGTTC"
    site = rc(guide)
    flank5, flank3 = "AAAAA", "CCCCC"

    cases = [
        ("middle", flank5 + site + flank3, len(flank5)),
        ("start", site + flank3, 0),
        ("end", flank5 + site, len(flank5)),
        ("only_site", site, 0),
    ]
    for label, target, expected_start in cases:
        r = align_mirna_to_target("test", guide, "target", target)
        assert r is not None, label
        assert r.score == 105.0, (label, r.score)
        assert r.num_mismatches == 0 and r.num_gaps == 0, label
        assert r.seed_perfect, label
        assert r.target_start == expected_start, (label, r.target_start)
        assert r.target_end == expected_start + 21, (label, r.target_end)
        assert r.energy <= -20, (label, r.energy)
        assert r.passes_filters, (label, r.energy)
        print("PASS %-10s score=%.0f energy=%.1f span=%s-%s" % (
            label, r.score, r.energy, r.target_start, r.target_end))

    cr = run_consensus_prediction(
        "test", guide, "target", "test target", "", flank5 + site + flank3,
        fast_mode=True,
    )
    assert cr is not None, "consensus returned None"
    assert cr.passes_pamirdb_filter, "consensus filter failed"
    assert cr.miranda is not None and cr.miranda.score == 105.0
    assert cr.miranda.target_start == len(flank5)
    assert cr.miranda.target_end == len(flank5) + 21
    print("PASS consensus level=%s energy=%.1f" % (
        cr.consensus_level, cr.best_energy))

    # Negative control: no canonical 21-mer in a poly-A target.
    neg = align_mirna_to_target("neg", guide, "neg", "A" * 100)
    assert neg is None or not neg.passes_filters, "poly-A target passed filters"
    print("PASS negative control rejected")

    print("ALL ORIENTATION TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

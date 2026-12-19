"""Offline regression tests for the release CI preflight."""
import json
import unittest
from unittest.mock import patch

import check_platform_ci as gate


SHA = 'a' * 40


def completed():
    return [dict(path=p, head_sha=SHA, head_branch='main', id=i, run_attempt=1,
                 repository={'full_name': gate.REPO}, status='completed',
                 event='dynamic' if p.startswith('dynamic/') else 'push',
                 conclusion='success') for i, p in enumerate(gate.REQUIRED, 1)]


class GateTests(unittest.TestCase):
    def test_all_required(self):
        runs = completed()
        self.assertEqual(7, len(runs))
        self.assertEqual('PASS', gate.evaluate(SHA, runs)['ci'])
        for index in range(len(runs)):
            self.assertEqual('HOLD', gate.evaluate(SHA, runs[:index] + runs[index + 1:])['ci'])

    def test_unrelated_success_cannot_substitute(self):
        runs = completed()
        for change in [dict(head_sha='b' * 40), dict(head_branch='v1.0.0'),
                       dict(event='pull_request'), dict(event='workflow_dispatch'),
                       dict(repository={'full_name': 'other/repo'}),
                       dict(path='other.yml')]:
            altered = [dict(runs[0], **change)] + runs[1:]
            self.assertEqual('HOLD', gate.evaluate(SHA, altered)['ci'])

    def test_new_attempt_overrides_previous_result(self):
        runs = completed()
        for state in ['failure', 'cancelled', 'skipped', 'neutral', 'timed_out', None]:
            rerun = dict(runs[0], run_attempt=2, conclusion=state,
                         status='completed' if state else 'queued')
            self.assertEqual('HOLD', gate.evaluate(SHA, [rerun] + runs)['ci'])
            later = dict(runs[0], run_attempt=3)
            self.assertEqual('PASS', gate.evaluate(SHA, runs + [later, rerun])['ci'])
            newest = dict(rerun, id=40, run_attempt=1)
            self.assertEqual('HOLD', gate.evaluate(SHA, [newest, later] + runs)['ci'])

    @patch('check_platform_ci.subprocess.check_output')
    def test_paginated(self, gh):
        runs = completed()
        gh.return_value = json.dumps([dict(total_count=7, workflow_runs=items)
                                     for items in (runs[:4], runs[4:])])
        self.assertEqual(runs, gate.fetch(SHA))
        command = gh.call_args.args[0]
        for option in ('GET', '--paginate', '--slurp'):
            self.assertIn(option, command)
        self.assertIn('head_sha=' + SHA, command[-1])

    @patch('check_platform_ci.subprocess.check_output')
    def test_incomplete_or_duplicate_pages_rejected(self, gh):
        runs = completed()
        for pages in [[], [{'total_count': 8, 'workflow_runs': runs}],
                      [{'total_count': 8, 'workflow_runs': runs + [runs[0]]}]]:
            gh.return_value = json.dumps(pages)
            with self.assertRaises(ValueError):
                gate.fetch(SHA)

    @patch('check_platform_ci.subprocess.check_output')
    def test_ref_names_rejected(self, gh):
        for name in ('main', 'v1.0.0', SHA[:10], ''):
            with self.assertRaises(ValueError):
                gate.fetch(name)
        gh.assert_not_called()


if __name__ == '__main__':
    unittest.main()

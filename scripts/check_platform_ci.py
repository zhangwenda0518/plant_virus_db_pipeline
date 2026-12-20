"""Read-only GitHub Actions gate for one exact main commit. Not a release command."""
import argparse
import json
import re
import subprocess
import sys


REPO = 'zhangwenda0518/plant_virus_db_pipeline'
REQUIRED = {
    '.github/workflows/document-links.yml': 'Documentation links',
    '.github/workflows/reporting-package.yml': 'Reporting package',
    '.github/workflows/data-integrity.yml': 'data-integrity',
    '.github/workflows/entity-index-check.yml': 'entity-index-check',
    '.github/workflows/i18n-check.yml': 'i18n-check',
    '.github/workflows/python-package-conda.yml': 'Python Package using Conda',
    'dynamic/pages/pages-build-deployment': 'pages build and deployment',
}


def fetch(sha):
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('Expected a full lowercase commit SHA, not a tag or branch')
    endpoint = f'repos/{REPO}/actions/runs?head_sha={sha}&per_page=100'
    raw = subprocess.check_output(
        ['gh', 'api', '--hostname', 'github.com', '--method', 'GET',
         '--paginate', '--slurp', endpoint], timeout=120)
    pages = json.loads(raw)
    if not isinstance(pages, list) or not pages:
        raise ValueError('Missing GitHub response')
    runs = []
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get('workflow_runs'), list):
            raise ValueError('Malformed Actions response')
        runs.extend(page['workflow_runs'])
    if any(p['total_count'] != len(runs) for p in pages):
        raise ValueError('Incomplete or changing result set; retry')
    if len({r['id'] for r in runs}) != len(runs):
        raise ValueError('Duplicate runs across pages; retry')
    return runs


def evaluate(sha, runs):
    latest = {}
    for run in runs:
        path = run['path']
        if path not in REQUIRED or run['head_sha'] != sha or run['head_branch'] != 'main':
            continue
        if run['repository']['full_name'] != REPO:
            continue
        expected = 'dynamic' if path.startswith('dynamic/') else 'push'
        if run['event'] != expected:
            continue
        # A rerun keeps its run ID. New pushes get new IDs. Never select
        # the last *successful* run when a newer attempt is pending or red.
        key = run['id'], run['run_attempt']
        if any(type(n) is not int or n < 1 for n in key):
            raise ValueError('Invalid run identity')
        if path not in latest or key > latest[path][0]:
            latest[path] = key, run

    checks = {}
    for path, name in REQUIRED.items():
        if path not in latest:
            checks[name] = {'passed': False, 'status': 'missing'}
            continue
        (run_id, attempt), run = latest[path]
        checks[name] = {
            'passed': run['status'] == 'completed' and run['conclusion'] == 'success',
            'status': run['status'], 'conclusion': run['conclusion'],
            'url': f'https://github.com/{REPO}/actions/runs/{run_id}/attempts/{attempt}',
        }
    passed = all(c['passed'] for c in checks.values())
    return {'commit': sha, 'ci': 'PASS' if passed else 'HOLD', 'checks': checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sha', help='full 40-character commit SHA')
    sha = parser.parse_args().sha
    try:
        result = evaluate(sha, fetch(sha))
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps({'ci': 'ERROR', 'error': str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result['ci'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())

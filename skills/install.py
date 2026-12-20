#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Install PVDP agent skills into a Claude/ZCode/project skill root.

    python install.py --list
    python install.py --target claude          # ~/.claude/skills
    python install.py --target zcode           # ~/.agents/skills
    python install.py --target project          # <repo>/.claude/skills
    python install.py --dest /path/to/skills --force

Copies whole skill directories (SKILL.md + references/ + scripts/). Verifies
that each frontmatter `name` matches its directory before copying.
"""
import argparse
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = ['plant-virus-db', 'plant-virus-evidence', 'plant-virus-workflow',
          'wisp-literature-review', 'wisp-citation-check', 'wisp-citation-map',
          'wisp-evidence-audit', 'wisp-research-handoff',
          'wisp-pdf-explore',
          'wisp-figure-review',
          'wisp-journal-club',
          'wisp-paper-narrative',
          'wisp-integrity-review',
          'wisp-ontology-lookup',
          'wisp-analysis-plan', 'pvdp-result-audit']
DEFAULT_TARGETS = {
    'claude': Path.home() / '.claude' / 'skills',
    'zcode': Path.home() / '.agents' / 'skills',
    'project': HERE.parent / '.claude' / 'skills',
}


def frontmatter(path):
    text = path.read_text(encoding='utf-8')
    match = re.match(r'^---\n(.*?)\n---\n', text, re.S)
    if not match:
        raise ValueError('missing YAML frontmatter: %s' % path)
    block = match.group(1)
    name = re.search(r'^name:\s*(\S+)\s*$', block, re.M)
    desc = re.search(r'^description:\s*\S', block, re.M)
    if not name or not desc:
        raise ValueError('frontmatter needs name and description: %s' % path)
    return name.group(1)


def main(argv=None):
    ap = argparse.ArgumentParser(description='Install PVDP agent skills')
    ap.add_argument('--target', choices=sorted(DEFAULT_TARGETS),
                    default='claude', help='skill root preset (default: claude)')
    ap.add_argument('--dest', help='explicit destination directory (overrides --target)')
    ap.add_argument('--force', action='store_true', help='overwrite existing skill dirs')
    ap.add_argument('--list', action='store_true', help='show skills and target paths')
    args = ap.parse_args(argv)

    if args.list:
        print('skills:')
        for name in SKILLS:
            print('  -', name, '(%s)' % (HERE / name / 'SKILL.md'))
        print('targets:')
        for key, path in DEFAULT_TARGETS.items():
            print('  %-8s %s' % (key, path))
        return 0

    dest = Path(args.dest).expanduser() if args.dest else DEFAULT_TARGETS[args.target]
    dest.mkdir(parents=True, exist_ok=True)

    installed, skipped = [], []
    for name in SKILLS:
        src = HERE / name
        skill_md = src / 'SKILL.md'
        if not skill_md.exists():
            sys.stderr.write('missing %s\n' % skill_md)
            return 1
        declared = frontmatter(skill_md)
        if declared != name:
            sys.stderr.write('%s declares name=%r, expected %r\n'
                             % (skill_md, declared, name))
            return 1
        dst = dest / name
        if dst.exists() and not args.force:
            skipped.append(name)
            continue
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
        installed.append(name)

    print('destination: %s' % dest)
    if installed:
        print('installed:  %s' % ', '.join(installed))
    if skipped:
        print('skipped (exists): %s  (use --force to overwrite)' % ', '.join(skipped))
    if installed:
        print('\nVerify the MCP layer from the repository:')
        print('  python src/web/api_gateway/mcp_test.py https://plantvirusdb.top/api/v1')
    return 0


if __name__ == '__main__':
    sys.exit(main())

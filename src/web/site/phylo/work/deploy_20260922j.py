#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""部署 2026-09-22j 的 4 项修复到 39.106.101.94（备份 → 上传 → md5 校验）。

用 Python 而不是 bash：Git Bash 下 `while read` 管道不可靠（本项目踩过）。

用法：
    python src/web/site/phylo/work/deploy_20260922j.py            # 演练，只打印计划
    python src/web/site/phylo/work/deploy_20260922j.py --apply
"""
import hashlib
import os
import subprocess
import sys

HOST = 'root@39.106.101.94'
REMOTE = '/opt/plant_virus_db/plant_virus_db_pipeline/src/web/site'
TAG = 'bak_20260922j'
ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", '..', '..', '..'))

# (本地相对路径, 服务器相对路径, 备份后缀)
FILES = [
    ('src/web/site/index.html', 'index.html', 'merge'),
    ('src/web/site/README.md', 'README.md', 'counts'),
    ('src/web/site/phylo/README.md', 'phylo/README.md', 'counts'),
    ('src/web/site/phylo/molecular/index.html', 'phylo/molecular/index.html', 'bendorder'),
    ('src/web/site/phylo/molecular_trees.json', 'phylo/molecular_trees.json', 'noempty'),
    ('src/web/site/phylo/molecular/families/family_index.json',
     'phylo/molecular/families/family_index.json', 'noempty'),
]

SSH_OPTS = ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15']
NOISE = ('WARNING', 'post-quantum', 'store now', 'openssh.com', 'may need to be upgraded')


def run(cmd, timeout=120):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    out = '\n'.join(l for l in (p.stdout + p.stderr).splitlines()
                    if not any(n in l for n in NOISE))
    return p.returncode, out.strip()


def md5_local(path):
    return hashlib.md5(open(path, 'rb').read()).hexdigest()


def ssh(script, timeout=120):
    return run(['ssh'] + SSH_OPTS + [HOST, script], timeout)


def main():
    apply = '--apply' in sys.argv
    print('仓库根: %s' % ROOT)
    print('目标  : %s:%s\n' % (HOST, REMOTE))

    # ── 0. 本地文件先自检存在 ────────────────────────────────
    plan = []
    for rel, rem, tag in FILES:
        lp = os.path.join(ROOT, rel)
        if not os.path.exists(lp):
            raise SystemExit('[FATAL] 本地缺文件: %s' % lp)
        plan.append((rel, rem, tag, lp, md5_local(lp)))

    print('=== 计划部署 %d 个文件 ===' % len(plan))
    for rel, rem, tag, lp, h in plan:
        print('  %-46s %10d B  %s' % (rel, os.path.getsize(lp), h))
    if not apply:
        print('\n[演练] 加 --apply 执行。')
        return 0

    # ── 1. 服务器端备份 ─────────────────────────────────────
    print('\n=== 1. 服务器端备份（已存在则跳过，不覆盖旧备份）===')
    for rel, rem, tag, lp, h in plan:
        bak = '%s.%s.%s' % (rem, TAG, tag)
        script = ('cd %s && if [ -f "%s" ]; then '
                  'if [ -f "%s" ]; then echo "SKIP 备份已存在"; '
                  'else cp -p "%s" "%s" && echo "BAK"; fi; '
                  'else echo "NEW 服务器原本没有"; fi' % (REMOTE, rem, bak, rem, bak))
        rc, out = ssh(script)
        print('  %-46s %s' % (bak, out.replace('\n', ' | ')))

    # ── 2. 上传 ─────────────────────────────────────────────
    print('\n=== 2. 上传 ===')
    for rel, rem, tag, lp, h in plan:
        rc, out = run(['scp'] + SSH_OPTS + ['-q', lp, '%s:%s/%s' % (HOST, REMOTE, rem)])
        print('  %-46s %s' % (rel, 'OK' if rc == 0 else 'FAIL rc=%d %s' % (rc, out)))

    # ── 3. 服务器 md5 校验 ──────────────────────────────────
    print('\n=== 3. 服务器 md5 校验 ===')
    paths = ' '.join('"%s/%s"' % (REMOTE, rem) for _, rem, _, _, _ in plan)
    rc, out = ssh('md5sum %s' % paths, timeout=180)
    remote = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2:
            remote[parts[1].replace(REMOTE + '/', '')] = parts[0]

    allok = True
    for rel, rem, tag, lp, h in plan:
        rh = remote.get(rem)
        good = (rh == h)
        allok = allok and good
        print('  %-46s %s  %s' % (rem, 'MATCH' if good else '**MISMATCH**', h))
        if not good:
            print('      服务器=%s  本地=%s' % (rh, h))

    print('\n结果：%s' % ('PASS — 6/6 字节一致' if allok else 'FAIL'))
    return 0 if allok else 1


if __name__ == '__main__':
    sys.exit(main())

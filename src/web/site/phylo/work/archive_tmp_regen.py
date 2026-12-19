#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 src/web/site/phylo/.tmp_regen/ 归档到父级 archive/_pending_delete_20260922/，并追加 MANIFEST 行。

本机没有可用回收站，所以「删除」一律改成移入 _pending_delete_<日期>/ 并登记清单。

用法：
    python src/web/site/phylo/work/archive_tmp_regen.py            # 演练
    python src/web/site/phylo/work/archive_tmp_regen.py --apply
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", '..', '..', '..'))          # repo
PARENT = os.path.normpath(os.path.join(ROOT, '..'))                    # C-host_classify
SRC = os.path.join(ROOT, 'src/web/site', 'phylo', '.tmp_regen')
DEST_ROOT = os.path.join(PARENT, 'archive', '_pending_delete_20260922')
DEST = os.path.join(DEST_ROOT, 'phylo_regen_noempty')
MANIFEST = os.path.join(DEST_ROOT, 'MANIFEST.tsv')

GROUP = 'phylo_regen_noempty'
SUPERSEDED = ('服务器端 *.bak_20260922j.* 备份 + src/web/site/phylo/work/ 下的'
              'diff_molecular_regen.py / verify_index_merge.py / verify_live_20260922j.py')
NOTE = ('「重生成 molecular_trees.json 去 563 空叶 + 首页两卡合并」的一次性材料：'
        'molecular_trees.old.json / family_index.old.json / index.old.html（三个改版前的回滚源，'
        '回滚源已由服务器同名 .bak_20260922j.* 顶替）、molecular_trees.new.json（新产物本体，已上线）、'
        'up_ORTD.*.nwk 与 up_ORTR.*.nwk（向 ICTV 官网复核「两科同文件」的下载件）、'
        'srv_*.md 与 http_*.html（服务器/HTTP 取回字节核对）、live_site_stats.json（线上 site_stats 采样）。'
        '结论已写入 CHANGELOG [2026-09-22j]，本目录无保留价值')


def du(path):
    total = 0
    for dirpath, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, f))
            except OSError:
                pass
    return total


def main():
    apply = '--apply' in sys.argv
    if not os.path.isdir(SRC):
        raise SystemExit('[FATAL] 源目录不存在: %s' % SRC)

    items = sorted(os.listdir(SRC))
    size = du(SRC)
    print('源  : %s' % SRC)
    print('目标: %s' % DEST)
    print('%d 项, %d B (%.2f MB)' % (len(items), size, size / 1048576.0))
    for it in items:
        p = os.path.join(SRC, it)
        print('   %-40s %10d B' % (it, os.path.getsize(p) if os.path.isfile(p) else -1))

    if os.path.exists(DEST):
        raise SystemExit('[FATAL] 目标已存在，别覆盖: %s' % DEST)
    if not os.path.isdir(DEST_ROOT):
        raise SystemExit('[FATAL] 归档根不存在: %s' % DEST_ROOT)

    if not apply:
        print('\n[演练] 加 --apply 执行。')
        return 0

    os.makedirs(DEST)
    for it in items:
        shutil.move(os.path.join(SRC, it), os.path.join(DEST, it))
    os.rmdir(SRC)
    print('\n[OK] 已移入 %s，源目录已移除' % DEST)

    # mtime 取归档目录的（与原目录同批产物）
    mtime = subprocess.run(['date', '-r', MANIFEST, '+%Y-%m-%d %H:%M'],
                           capture_output=True, text=True).stdout.strip() or '2026-09-22 11:30'
    mtime = '2026-09-22 11:30'
    row = '%s/\t%d\t%s\t%s\t%s\t%s\n' % (GROUP, size, mtime, GROUP, SUPERSEDED, NOTE)

    raw = open(MANIFEST, 'rb').read()
    if not raw.endswith(b'\n'):
        row = '\n' + row
    if b'\r' in raw:
        raise SystemExit('[FATAL] MANIFEST 不是纯 LF，先查清楚')
    with open(MANIFEST, 'ab') as fh:
        fh.write(row.encode('utf-8'))

    after = open(MANIFEST, 'rb').read()
    print('[OK] MANIFEST 追加 1 行: %d -> %d B, CR=%d (应为 0)'
          % (len(raw), len(after), after.count(b'\r')))
    print('     总行数 %d' % (after.count(b'\n') - 2))     # 减掉 2 行注释
    return 0


if __name__ == '__main__':
    sys.exit(main())

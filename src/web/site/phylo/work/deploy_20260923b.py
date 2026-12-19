#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deploy_20260923b.py —— 上线「分子树按属着色 + 悬浮显示属」。

纪律（都是踩出来的）
------------------
1. **绝不整目录 scp** —— 会回退线上。只逐个文件传，每个传完立刻比 md5。
2. **幂等备份**：`cp -n <file> <file>.bak_<tag>`。注意 `cp -n` 在目标已存在时
   **返回 0 但什么都不做**，所以不能用它判断"是否新备份"；要另跑 `md5sum` 核对
   备份内容确实是改动前的版本。
3. **HTML/PY 必须 LF-only**，上传前先断言 `CR == 0`。
4. 上传前先证明「本地镜像 == 线上」（本脚本不自动做，见下方"前置校验"）。

前置校验（人工，一次）
--------------------
    scp root@39.106.101.94:.../docs/phylo/molecular/index.html /tmp/before.html
    md5sum /tmp/before.html          # 应等于改动前本地版本的 md5

用法
----
    python deploy_20260923b.py

涉及文件：
    src/web/site/phylo/molecular/index.html      （改：加开关/图例/tooltip/页脚来源声明 + 修 treeId bug）
    src/web/site/phylo/molecular/genus_map.json  （新增：派生数据，110,981 B）
    src/web/site/phylo/build_genus_map.py        （新增：只读构建脚本）
"""
import hashlib
import io
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HOST = 'root@39.106.101.94'
R = '/opt/plant_virus_db/plant_virus_db_pipeline'
TAG = '20260923a.genuscolor'

# (本地路径, 远端路径, 线上是否已存在该文件)
FILES = [
    ('src/web/site/phylo/molecular/index.html', R + '/docs/phylo/molecular/index.html', True),
    ('src/web/site/phylo/molecular/genus_map.json', R + '/docs/phylo/molecular/genus_map.json', False),
    ('src/web/site/phylo/build_genus_map.py', R + '/docs/phylo/build_genus_map.py', False),
]

SSH = ['ssh', '-o', 'ConnectTimeout=25', HOST]
SCP = ['scp', '-q', '-o', 'ConnectTimeout=25']


def run(c, t=180):
    return subprocess.run(c, capture_output=True, text=True, timeout=t,
                          encoding='utf-8', errors='replace')


def clean(s):
    return '\n'.join(l for l in (s or '').splitlines()
                     if 'WARNING' not in l and 'store now' not in l
                     and 'openssh.com' not in l).strip()


def main():
    # ---- 0) 本地体检：HTML/PY 必须 LF-only ----
    locals_md5 = {}
    for lp, _rp, _ex in FILES:
        raw = open(lp, 'rb').read()
        locals_md5[lp] = hashlib.md5(raw).hexdigest()
        print('本地 %-38s %7d B  CR=%-3d md5=%s'
              % (lp, len(raw), raw.count(b'\r'), locals_md5[lp][:12]))
        if raw.count(b'\r') and lp.endswith(('.html', '.py')):
            print('!! %s 含 CR，中止（HTML/PY 必须 LF-only）' % lp)
            return 1

    # ---- 1) 逐文件：幂等备份 -> 上传 -> md5 ----
    for lp, rp, existed in FILES:
        if existed:
            run(SSH + ['cp -n %s %s.bak_%s' % (rp, rp, TAG)])
            r = run(SSH + ['md5sum %s.bak_%s' % (rp, TAG)])
            print('\n备份 %s.bak_%s → %s' % (rp.split('/docs/')[-1], TAG, clean(r.stdout)[:40]))
        r = run(SCP + [lp, '%s:%s' % (HOST, rp)])
        if r.returncode:
            print('!! scp 失败: %s' % clean(r.stderr)[:250])
            return 1
        r = run(SSH + ['md5sum %s' % rp])
        rm = (r.stdout or '').split()[0] if r.stdout.strip() else ''
        same = (rm == locals_md5[lp])
        print('    上传 %-34s 线上 md5=%s  %s'
              % (rp.split('/docs/')[-1], rm[:12], '一致 ✅' if same else '不一致 ❌'))
        if not same:
            print('!! md5 不一致，中止（不改线上其它文件）')
            return 1

    # ---- 2) 线上抽查 ----
    print('\n--- 线上抽查 ---')
    for name, cmd in [
        ('页面 HTTP', 'curl -s -o /dev/null -w "HTTP %{http_code} %{size_download}B" "http://127.0.0.1/phylo/molecular/"'),
        ('genus_map HTTP', 'curl -s -o /dev/null -w "HTTP %{http_code} %{size_download}B" "http://127.0.0.1/phylo/molecular/genus_map.json"'),
        ('页面含开关', 'curl -s "http://127.0.0.1/phylo/molecular/" | grep -c "colorGenus"'),
        ('页面含图例容器', 'curl -s "http://127.0.0.1/phylo/molecular/" | grep -c "genusLegend"'),
        ('外网可达', 'curl -s -o /dev/null -w "HTTP %{http_code} %{size_download}B" "http://39.106.101.94/phylo/molecular/"'),
    ]:
        r = run(SSH + [cmd])
        print('  %-16s %s' % (name, clean(r.stdout)[:120] or clean(r.stderr)[:120]))

    # ---- 3) 语义/渲染校验 ----
    #    不要在这里内联 `python3 -c "... %d ..."` —— 外层 % 格式化会和远端脚本里的
    #    格式符打架（踩过）。用现成脚本：
    print('\n后续（请手动跑）：')
    print('  python verify_live_genus_color.py     # 线上 HTTP + 渲染双检')
    return 0


if __name__ == '__main__':
    sys.exit(main())

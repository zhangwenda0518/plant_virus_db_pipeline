#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把首页 Analysis Tools 里的两张 phylo 卡片合并成一张（方案 A）。

- `/phylo/` 与 `/phylo/molecular/` 合成一张卡，卡内放两个显式子链接。
- 外层由 <a class="card"> 改成 <div class="card">：**HTML 不允许 a 套 a**，
  否则浏览器会把内层 <a> 拆出来。已确认站内没有任何 JS 绑定 .card。
- 本文件是 **CRLF**，所以按 '\\r\\n' 切行、改完再拼回去，换行符不会被动到。

用法：
    python src/web/site/phylo/work/patch_index_merge_phylo.py            # 演练，只打印
    python src/web/site/phylo/work/patch_index_merge_phylo.py --apply    # 落盘
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.abspath(os.path.join(HERE, '..', '..'))
PATH = os.path.join(DOCS, 'index.html')

CARD_A = '<a class="card" href="/phylo/">'
CARD_B = '<a class="card" href="/phylo/molecular/">'
CSS_ANCHOR = '.card .go{margin-top:14px;font-size:12px;color:#2e86c1;font-weight:600}'

NEW_CSS = (
    '.card .go{margin-top:14px;font-size:12px;color:#2e86c1;font-weight:600}'
    '.card .sub{margin-top:14px;display:flex;flex-direction:column;gap:7px}'
    '.card .sub a{display:flex;align-items:center;gap:8px;padding:7px 11px;'
    'border-radius:9px;background:#f2f7fb;border:1px solid #dceaf3;color:#1a5276;'
    'text-decoration:none;font-size:12.5px;font-weight:600;transition:.15s}'
    '.card .sub a:hover{background:#e3f0f9;border-color:#bcd8e8;color:#2e86c1}'
    '.card .sub a span{margin-right:auto}'
    '.card .sub a em{font-style:normal;font-size:11px;font-weight:400;color:#8a99a8;white-space:nowrap}'
    '.card .sub a::after{content:"\\2192";font-size:12px;color:#2e86c1;flex:0 0 auto}'
)

NEW_CARD = (
    '    <div class="card"><div class="ic">&#127794;</div>'
    '<h3 data-i18n="Virus Phylogeny|病毒进化关系">Virus Phylogeny</h3>'
    '<div class="path">/phylo/ &middot; /phylo/molecular/</div>'
    '<p>Two complementary views of plant virus evolutionary relationships. '
    '<b>Taxonomy tree</b> &mdash; the ICTV MSL41 hierarchy (48 families, 214 genera, 2,684 species); '
    'a toggle overlays the grey backbone of realm/kingdom/phylum/class/order plus the 73 non-plant '
    'families that share an order with a plant virus. '
    '<b>Molecular trees</b> &mdash; 38 official ICTV maximum-likelihood phylogenies across 25 families '
    '(3,341 sequences), with real branch lengths and support values. '
    'The two use different conventions: the taxonomy tree shows set nesting, while the molecular trees '
    'are sequence-inferred and usually built from a single gene region, not the whole family.</p>'
    '<div class="sub">'
    '<a href="/phylo/"><span data-i18n="Taxonomy tree|分类学树">Taxonomy tree</span>'
    '<em>48 fam &middot; 2,684 spp</em></a>'
    '<a href="/phylo/molecular/"><span data-i18n="ICTV molecular trees|ICTV 分子树">ICTV molecular trees</span>'
    '<em>38 trees &middot; 3,341 seqs</em></a>'
    '</div></div>'
)


def main():
    apply = '--apply' in sys.argv
    raw = open(PATH, 'rb').read()
    cr0, lf0 = raw.count(b'\r'), raw.count(b'\n')
    text = raw.decode('utf-8')
    lines = text.split('\r\n')
    print('原文件: %d B, %d 行, CR=%d LF=%d' % (len(raw), len(lines), cr0, lf0))
    if cr0 != lf0:
        raise SystemExit('[FATAL] 原文件不是纯 CRLF（CR != LF），先查清楚再改')

    # ── 1. 两张卡片 ──────────────────────────────────────────
    ia = [i for i, l in enumerate(lines) if l.strip().startswith(CARD_A)]
    ib = [i for i, l in enumerate(lines) if l.strip().startswith(CARD_B)]
    if len(ia) != 1 or len(ib) != 1:
        raise SystemExit('[FATAL] 卡片定位失败: /phylo/ -> %s, /phylo/molecular/ -> %s' % (ia, ib))
    if ib[0] != ia[0] + 1:
        raise SystemExit('[FATAL] 两张卡片不相邻（%d, %d），不要贸然合并' % (ia[0], ib[0]))
    print('卡片在第 %d、%d 行（1-based %d、%d）' % (ia[0], ib[0], ia[0] + 1, ib[0] + 1))

    lines[ia[0]] = NEW_CARD
    del lines[ib[0]]

    # ── 2. CSS ──────────────────────────────────────────────
    ic = [i for i, l in enumerate(lines) if CSS_ANCHOR in l]
    if len(ic) != 1:
        raise SystemExit('[FATAL] CSS 锚点命中 %d 次，应为 1 次' % len(ic))
    lines[ic[0]] = NEW_CSS
    print('CSS 追加到第 %d 行' % (ic[0] + 1))

    out = '\r\n'.join(lines)

    # ── 3. 自检 ─────────────────────────────────────────────
    # 新卡在合并后是**单独一行**（沿用原文件「一卡一行」的写法），
    # 所以「无 a 套 a」要在这**一行之内**判，不能拿全文切窗口（会切进下一节的卡片）。
    card_lines = [l for l in lines if 'class="sub"' in l]
    inner = card_lines[0].split('<div class="sub">')[1].split('</div></div>')[0] if card_lines else ''
    checks = [
        ('/phylo/ 旧卡已消失', '<a class="card" href="/phylo/">' not in out),
        ('/phylo/molecular/ 旧卡已消失', '<a class="card" href="/phylo/molecular/">' not in out),
        ('新卡存在', '<div class="card"><div class="ic">&#127794;</div>' in out),
        ('子链接块唯一', out.count('<div class="sub">') == 1),
        ('无 a 套 a（卡内）', 'class="card"' not in inner and inner.count('<a ') == 2),
        ('CSS 已加', '.card .sub a::after{content:"\\2192"' in out),
        ('旧数字已清', '3,904' not in out),
        ('新数字在位', '3,341 sequences' in out and '3,341 seqs' in out),
        ('Analysis Tools 卡片 7 -> 6',
         out.split('&#128300; Analysis Tools')[1].split('<div class="sec">')[0].count('class="card"') == 6),
        ('i18n 标签在', 'data-i18n="Taxonomy tree|分类学树"' in out
         and 'data-i18n="ICTV molecular trees|ICTV 分子树"' in out),
    ]
    print()
    ok = True
    for name, good in checks:
        print('  %-30s %s' % (name, 'PASS' if good else '**FAIL**'))
        ok = ok and good

    ncr, nlf = out.count('\r'), out.count('\n')
    print('\n  换行符: CR=%d LF=%d %s' % (ncr, nlf, 'PASS' if ncr == nlf else '**FAIL**'))
    ok = ok and ncr == nlf
    print('  字节: %d -> %d' % (len(raw), len(out.encode('utf-8'))))

    if not ok:
        raise SystemExit('[FATAL] 自检未全过，未写盘')
    if not apply:
        print('\n[演练] 自检全过。加 --apply 落盘。')
        return 0

    with open(PATH, 'w', encoding='utf-8', newline='') as fh:
        fh.write(out)
    print('\n[OK] 已写入 %s' % PATH)
    return 0


if __name__ == '__main__':
    sys.exit(main())

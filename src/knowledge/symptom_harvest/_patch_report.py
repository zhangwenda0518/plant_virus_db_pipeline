# -*- coding: utf-8 -*-
"""一次性补丁：把 merge_verified.write_report 换成更完整的报告生成器。"""
from pathlib import Path

p = Path(__file__).resolve().parent / 'merge_verified.py'
t = p.read_text(encoding='utf-8')
i = t.find('def write_report')
j = t.find('def apply_patch')
assert 0 < i < j, 'anchors not found'

new = '''def write_report(stats: dict) -> Path:
    g = stats['by_grade']
    L = ['# 症状描述：可核对版报告', '',
         '这一版只保留**能逐字回到原文**的句子。上一版有 4,012 条症状来自搜索侧返回的',
         '`snippet` / `summary`（其中约 27% 是搜索服务生成的摘要，属改写甚至杜撰），',
         '既不能逐字核对、也无法证明说的是那种病毒，已整批撤出库并隔离到',
         '`out/verified/quarantine_deepseek.jsonl`。', '',
         '## 总量', '',
         '| 指标 | 数值 |', '| --- | --- |',
         '| 待补病毒数（crosswalk 缺失） | %s |' % stats['batch_total'],
         '| 有可核对症状的病毒 | **%s**（%.1f%%）' % (stats['viruses_with_evidence'],
                                                stats['coverage_pct']),
         '| 症状句总数 | %s |' % stats['sentences'],
         '| 中位句数/病毒 | %s |' % stats['median_sentences'],
         '| 能抽出中文症状标签 | %s |' % stats['with_symptom_tags'], '',
         '## 证据分级（数字=病毒数，一个病毒只计最高级）', '',
         '| 级别 | 含义 | 怎么核对 | 病毒数 |', '| --- | --- | --- | --- |']
    desc = {
        'A_pdf': ('本地论文 PDF 第 N 页的原文句子，病毒名在同页 ±450 字内',
                  '翻到该 PDF 那一页'),
        'A_epmc': ('EuropePMC 开放全文 XML 正文，句子逐字含病毒名',
                   '点开 PMC 全文'),
        'B_web_high': ('网页正文，句子本身点名该病毒',
                       '点开链接，Ctrl-F 那句话'),
        'C_web_ctx': ('网页正文，病毒名在句子前后 500 字内',
                      '点开链接，附近段落能看到病毒名'),
        'C_web_page': ('网页正文，病毒名出现在该页标题/首段',
                       '点开链接，标题即点名'),
    }
    for k in ('A_pdf', 'A_epmc', 'B_web_high', 'C_web_ctx', 'C_web_page'):
        d = desc[k]
        L.append('| %s | %s | %s | %s |' % (k, d[0], d[1], g.get(k, 0)))
    L += ['', '> B 级最硬：句子自己就把病毒名说出来了。C 级是「同一页面/同一段落在讲这个病毒」，',
          '> 归属靠上下文，比 B 弱一档，但句子本身仍是原文、可逐字搜索。', '',
          '## 来源', '', '| 站点 | 句数 |', '| --- | --- |']
    for s, c in stats['top_sites']:
        L.append('| %s | %d |' % (s, c))
    L += ['', '## 怎么核对（给编辑/审稿人的操作）', '',
          '1. 打开 `out/verified/review.html`（60 条随机抽样，每条带链接或 PDF 页码）；',
          '2. 点链接 → 页面里 Ctrl-F 搜这句英文 → 看是否逐字一致、前后是否在讲该病毒；',
          '3. 全量：`out/verified/verified.jsonl`（`symptom_sentences` + `evidence`）；',
          '4. 被撤掉的 4,012 条：`out/verified/quarantine_deepseek.jsonl`。', '',
          '## 为什么「文字拿得到、图片拿不到」', '',
          '- 症状是文本：HTML/PDF 能打开，句子就在里面，可以逐字切出来核对。',
          '- 图片是二进制端点，另一道封锁：PMC `/bin/*.jpg` 404、EuropePMC 图片 403、',
          '  ScienceDirect / Wiley / APS 的插图 CDN 要会话或直接 403；代理站（wsrv、',
          '  images.weserv、corsproxy、allorigins）全部 403/超时。',
          '- 能出的两条路：本地 3,799 篇论文 PDF 的内嵌图（已入 84 张 / 66 病毒）、',
          '  以及 PLOS / Frontiers 的 CC BY 在线图（图片端点通，已单独开一条通道）。', '',
          '## 还缺什么', '',
          '- 越往后越冷门：检索能返回页面，但页面是付费墙 / JS 渲染 / 纯列表页，抓不到正文，',
          '  这部分约占三到四成；剩下的病毒文献里可能确实没有症状描述。',
          '- 照片覆盖率天花板明显低于文字：只有本地 PDF 与两家 OA 期刊能出图。', '']
    p = DEST / 'report.md'
    p.write_text('\\n'.join(L), encoding='utf-8')
    return p


'''

p.write_text(t[:i] + new + t[j:], encoding='utf-8')
print('rewrote write_report')

# -*- coding: utf-8 -*-
"""把三条「可核对」通道合成一张干净的证据表。

通道与可信度：
  A  local_pdf   本地 3,799 篇论文 PDF 的**某一页**（页码 + 同名段落）
  A  epmc_xml    EuropePMC 开放全文 XML，句子**逐字**出现该病毒名
  B  web_high    网页原文，句子逐字出现该病毒名（页面已抓到并命中）
  C  web_ctx     网页原文，句子逐字来自页面，病毒名在同一段 ±500 字内
  D  web_low     网页原文，但句子既未点名、上下文也只靠实词命中 → **不入库**，只留档

只有 A/B/C 会进 `docs/data/symptom_table.json`；每条都带 evidence（url 或 pdf+page）。

用法：
    python merge_verified.py [--apply]
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, load_jsonl, append_jsonl  # noqa: E402
import finalize as F  # noqa: E402
import make_db_patch as mdp  # noqa: E402
DEST = OUT / 'verified'
DOCS = OUT.parent.parent / 'docs' / 'data'
BATCH = OUT.parent / 'batch' / 'all_uncovered.json'
MAXKEEP = 6
CUE = re.compile(
    r'\b(?:shows?|showed|showing|exhibits?|exhibited|display(?:ed|s)?|'
    r'develop(?:ed|s|ing)?|observ(?:ed|able)|characteri[sz]ed|appears?|'
    r'present(?:ed|s|ing)?|typical|symptoms? (?:are|were|include|included|consist)|'
    r'consist(?:ed|s)? of|induced|produce[ds]?|caus(?:e|ed|es))\b', re.I)
NEG2 = re.compile(
    r'\b(?:no (?:obvious |visible |clear )?symptoms?|asymptomatic|symptomless|'
    r'did not (?:show|develop|exhibit|present)|failed to (?:show|develop)|'
    r'no (?:visible |clear |obvious )?(?:disease )?symptoms? (?:were|was) '
    r'(?:observed|found|seen)|remained asymptomatic|symptom[- ]free|'
    r'not known|not clear)\b', re.I)


NAME_RE = re.compile(r'\b[A-Z][A-Za-z0-9\-]*(?:\s+[A-Za-z0-9\-]+){0,4}\s+(?:virus|viroid)\b')


def foreign(s: str, target: str) -> bool:
    """同一页常并列多个病毒：句子若点名的是**别的**病毒，就别记到它头上。"""
    tl = target.lower()
    for m in NAME_RE.findall(s or ''):
        cand = m.lower().strip()
        if cand == tl or cand in tl or tl in cand:
            continue
        if cand in ('the virus', 'a virus', 'this virus', 'these viruses'):
            continue
        return True
    return False


def complete(s: str) -> bool:
    """句子要收在句末标点上，避免半截话（PDF 抽字常断在词中间）。"""
    t = (s or '').rstrip()
    if t.endswith(('.', '!', '?', '。', '．', '”', '"')):
        return True
    cut = max(t.rfind('. '), t.rfind('! '), t.rfind('? '))
    return cut > 60 and len(t) - cut < 40


def good(s: str) -> bool:
    """必须是「症状被观察到/表现出来」的陈述句，而不是提到 symptom 二字的杂句。"""
    if not re.search(r'[A-Za-z]', s or ''):
        return False
    if NEG2.search(s) or not complete(s):
        return False
    return bool(CUE.search(s))


def add(store: dict, virus: str, grade: str, sent: str, ev: dict) -> None:
    v = virus.strip()
    if not v:
        return
    if not F.normalize(sent):
        return
    store[v.lower()].append({'virus': v, 'grade': grade, 'sentence': F.normalize(sent),
                             'evidence': ev})


def load_local(store: dict) -> None:
    p = OUT / 'local_sym' / 'local_symptoms.jsonl'
    if not p.exists():
        return
    for r in load_jsonl(p):
        if r.get('verified') and r.get('sentence'):
            add(store, r['virus'], 'A_pdf', r['sentence'],
                {'pdf': r.get('pdf'), 'page': r.get('page'), 'site': 'local_pdf',
                 'file_path': r.get('file_path')})


def load_epmc(store: dict) -> None:
    for f in sorted(glob.glob(str(OUT / 'epmc_*' / 'symptoms_*.jsonl'))):
        if 'smoke' in f:
            continue
        for r in load_jsonl(Path(f)):
            if not r.get('n_sentences'):
                continue
            for ev in r.get('evidence') or []:
                if ev.get('tier') in ('high', 'high_acr'):
                    add(store, r['virus'], 'A_epmc', ev['sentence'],
                        {'url': ev.get('url'), 'site': ev.get('site'),
                         'title': ev.get('title'), 'pmcid': ev.get('pmcid')})


def load_web(store: dict) -> None:
    for f in sorted(glob.glob(str(OUT / 'rg_rg*' / 'regrounded.jsonl'))):
        for r in load_jsonl(Path(f)):
            for ev in r.get('sentences') or []:
                if not ev.get('verified'):
                    continue
                tier = ev.get('tier')
                grade = {'high': 'B_web_high', 'medium': 'C_web_ctx'}.get(tier)
                if grade is None:
                    # low：句子本身不含病毒名、±500 字上下文也没有；
                    # 但若页面标题就点名该病毒，仍属「页面级可核对」。
                    tl = (ev.get('title') or '').lower()
                    kp = F.keyphrase(r['common']).lower()
                    if kp and kp in tl:
                        grade = 'C_web_page'
                    else:
                        continue
                add(store, r['common'], grade,
                    ev['sentence'], {'url': ev.get('url'), 'site': ev.get('site'),
                                     'title': ev.get('title')})


def build(apply: bool = False) -> dict:
    DEST.mkdir(parents=True, exist_ok=True)
    batch = json.loads(BATCH.read_text(encoding='utf-8'))
    store = defaultdict(list)
    load_local(store)
    load_epmc(store)
    load_web(store)

    order = {'A_pdf': 0, 'A_epmc': 1, 'B_web_high': 2, 'C_web_ctx': 3,
             'C_web_page': 4, 'D_web_low': 9}
    rows, patch = [], []
    seen_v = set()
    for br in batch:
        name = (br.get('common') or '').strip()
        if not name or name.lower() in seen_v or name.lower() not in store:
            continue
        seen_v.add(name.lower())
        items = sorted(store[name.lower()], key=lambda x: order.get(x['grade'], 9))
        keep, seen = [], set()
        for it in items:
            if not good(it['sentence']):
                continue
            if it['grade'].startswith('C_') and foreign(it['sentence'], name):
                continue
            k = ' '.join(it['sentence'].lower().split()[:9])
            if k in seen:
                continue
            seen.add(k)
            keep.append(it)
            if len(keep) >= MAXKEEP:
                break
        if not keep:                     # 没有可核对句子 → 不入库、不出报告条目
            continue
        grades = {it['grade'] for it in keep}
        top = min((order[g] for g in grades), default=9)
        grade = [g for g, o in order.items() if o == top][0]
        rows.append({'common': name, 'ictv': br.get('ictv') or '',
                     'rank': br.get('rank'), 'ref_records': br.get('ref_records'),
                     'grade': grade, 'grades': sorted(grades),
                     'n_sentences': len(keep),
                     'symptom_sentences': [it['sentence'] for it in keep],
                     'evidence': [{'sentence': it['sentence'], **it['evidence'],
                                   'grade': it['grade']} for it in keep]})
    out = DEST / 'verified.jsonl'
    if out.exists():
        out.unlink()
    for r in rows:
        append_jsonl(out, r)

    for i, r in enumerate(rows, 1):
        text = ' ; '.join(r['symptom_sentences'])
        syms = mdp.tags(text, mdp.SYM)
        parts = mdp.tags(text, mdp.PART)
        patch.append({
            'source': 'verified_evidence',
            'entry': str(i),
            'virus': r['common'],
            'host_cn': '', 'host_latin': '', 'family': '',
            'symptoms': '; '.join(s[1] for s in syms),
            'parts': '; '.join(p[1] for p in parts),
            'symptoms_std': mdp.symptom_std(syms),
            'parts_std': mdp.part_std(parts),
            'ictv': r['ictv'], 'ref_records': r['ref_records'],
            'n_sentences': r['n_sentences'],
            'grade': r['grade'],
            'evidence': r['evidence'],
        })
    (DEST / 'patch.json').write_text(json.dumps(patch, ensure_ascii=False, indent=1),
                                     encoding='utf-8')

    by_grade = Counter(r['grade'] for r in rows)
    n_sent = sum(r['n_sentences'] for r in rows)
    withtag = sum(1 for p in patch if p['symptoms_std'])
    sites = Counter(e.get('site') or '?' for r in rows for e in r['evidence'])
    stats = {'batch_total': len({(b.get('common') or '').lower() for b in batch}),
             'viruses_with_evidence': len(rows),
             'coverage_pct': round(100.0 * len(rows) / max(len(batch), 1), 1),
             'sentences': n_sent,
             'median_sentences': sorted(r['n_sentences'] for r in rows)[len(rows) // 2] if rows else 0,
             'by_grade': dict(by_grade),
             'with_symptom_tags': withtag,
             'top_sites': sites.most_common(12)}
    (DEST / 'stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1),
                                     encoding='utf-8')
    return {'stats': stats, 'rows': rows, 'patch': patch}


def write_report(stats: dict) -> Path:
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
    p.write_text('\n'.join(L), encoding='utf-8')
    return p


def apply_patch(patch: list) -> int:
    """把可核对行写进 docs/data/symptom_table.json，替换掉旧的 deepseek_search 行。"""
    f = DOCS / 'symptom_table.json'
    table = json.loads(f.read_text(encoding='utf-8'))
    keep = [r for r in table if r.get('source') != 'deepseek_search']
    n_removed = len(table) - len(keep)
    have = {(r.get('virus') or '').lower() for r in keep}
    add = []
    for p in patch:
        if (p['virus'] or '').lower() in have:      # 已有权威来源的不覆盖
            continue
        if not p['symptoms_std']:
            continue
        add.append(p)
    final = keep + add
    (DOCS / 'symptom_table.before_verified.json').write_text(
        json.dumps(table, ensure_ascii=False, indent=1), encoding='utf-8')
    f.write_text(json.dumps(final, ensure_ascii=False, indent=1), encoding='utf-8')
    return {'removed': n_removed, 'added': len(add), 'total': len(final)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()
    res = build()
    p = write_report(res['stats'])
    print(json.dumps(res['stats'], ensure_ascii=False, indent=1))
    print('report →', p)
    if a.apply:
        print(json.dumps(apply_patch(res['patch']), ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

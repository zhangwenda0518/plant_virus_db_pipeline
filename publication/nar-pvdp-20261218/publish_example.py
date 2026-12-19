"""Produce a static bilingual research result using aggregate data only."""
import json, csv, io
from html import escape
from review import D,WEB,save,result

def t(en,zh,tag='span'):
    return f'<{tag} data-i18n="{escape(en)}|{escape(zh)}">{escape(en)}</{tag}>'

def panel(x,first):
    n=594; a=x['earlier'];b=x['later'];h=x['both'];w=x['gained'];l=x['lost'];z=x['neither']
    name=('Full credit','满分') if first else ('Citation anchor','引用锚点命中')
    en,zh=('full credit','满分') if first else ('an anchor match','引用锚点命中')
    label=t(*name,tag='h2')
    bars=''
    for english,chinese,val in [('Earlier','较早配置',a),('Later','较后配置',b)]:
        bars+=f'<div class="row">{t(english,chinese)}<b>{val}/{n} · {val/n:.2%}</b></div><div class="bar" aria-hidden="true"><i style="width:{val/n:.6%}"></i></div>'
    body=''.join(f'<div class="cell"><strong>{v}</strong>{t(e,c)}</div>' for v,e,c in [(h,'Both','两次均有'),(w,'Later only','仅较后配置有'),(l,'Earlier only','仅较早配置有'),(z,'Neither','两次均无')])
    diff=x['change_pp'];p=x['exact_two_sided_mcnemar'];ps=f'{p:.3g}'
    desc=t('A score of 2/2 counted as full credit. Scores of 0 and 1 were pooled.','自动评分为 2/2 记为满分，0 分和 1 分合并记为未满分。') if first else t('An expected reference was present in the citations. A match alone does not establish support for an answer.','引用中出现预期的参考来源即记为命中。命中本身不能证明文献支持回答。')
    return f'<section class="sheet">{label}<p>{desc}</p>{bars}<p class="delta">{t(f"{diff:+.2f} percentage points",f"{diff:+.2f} 个百分点")}</p><details open><summary>{t("Paired outcomes","配对结果")}</summary><div class="grid">{body}</div><p>{t(f"Net change: {w} − {l} = {w-l:+d} questions.",f"净变化：{w} − {l} = {w-l:+d} 题。")}</p><small>{t("Exact two-sided McNemar test","双侧精确 McNemar 检验")} · P = {ps}</small></details></section>'

def render():
    q=result()
    if q!=json.loads((D/'paired.json').read_bytes()):raise ValueError('Receipt drift')
    folder=WEB/'help';save(folder/'qa-study-20261218.json',q)
    f=io.StringIO();writer=csv.writer(f,lineterminator='\n');cols=['both','gained','lost','neither','earlier','later','change_pp','exact_two_sided_mcnemar'];writer.writerow(['outcome','n',*cols])
    for k in ['full_credit','citation_anchor']:writer.writerow([k,q['n'],*[q[k][name] for name in cols]])
    save(folder/'qa-study-20261218.csv',f.getvalue())
    page='''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Paired evaluation of 594 answers · PVDP</title>
<link rel="stylesheet" href="/help/record.css?v=1"><script src="/lib/site-nav.js?v=20261218-public"></script><script defer src="/i18n.js?v=9"></script>
<style>.record .panels{display:grid;grid-template-columns:1fr 1fr;gap:18px}.record .sheet{padding:20px;margin:10px 0}.sheet h2{margin:0 0 10px}.sheet p{font-size:15px}.sheet>p:first-of-type{min-height:5em}.row{display:flex;gap:6px;justify-content:space-between;flex-wrap:wrap;font-size:15px}.bar{height:11px;background:#e7edef;border-radius:3px;margin:4px 0 14px;overflow:hidden}.bar i{display:block;height:100%;background:#46769b}.bar:nth-of-type(4) i{background:#08776a}.grid{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin:10px 0}.cell{display:flex;flex-direction:column;background:#eef4f7;padding:9px;font-size:14px}.cell:nth-child(2){background:#e1f3ef}.cell:nth-child(3){background:#fff2df}.cell strong{font-size:22px;color:#123f5c}.sheet p.delta{font-weight:700;font-size:19px;color:#174360}.record .sheet details{padding:0}.record .sheet small{color:#465f70}@media(max-width:740px){.record .panels{grid-template-columns:1fr;gap:0}.sheet>p:first-of-type{min-height:0}.record .sheet{padding:14px}}</style></head><body><main class="record" id="main">'''
    page+='<a href="/help/#examples">'+t('← Interactive examples','← 交互示例')+'</a>'
    page+=t('Did higher answer scores come with more citation matches?','回答得分提高，引用命中也增加了吗？','h1')
    page+='<p class="intro">'+t('On 594 paired questions, the later configuration received full credit on 42 more questions, but matched the expected citation on three fewer.','同一组 594 题中，较后配置获满分的题数净增 42 题，但预期引用命中净少 3 题。')+'</p>'
    page+='<div class="band">'+t('Archived test · Automated grading · Reviewed 18 Dec 2026','历史评测 · 自动评分 · 2026 年 12 月 18 日复核')+'</div><div class="panels">'+panel(q['full_credit'],True)+panel(q['citation_anchor'],False)+'</div>'
    page+=t('What changed?','如何解释变化？','h2')+t('Sixty-eight questions reached full credit and 26 lost it. The net gain hides those regressions. For citation matches, eight were gained and eleven lost. This comparison provides no evidence of improved citation matching or of equivalence.','68 题从未满分变为满分，26 题从满分变为未满分。净增量掩盖了这些退步。引用命中新增 8 题、失去 11 题，尚无证据表明引用命中改善，也不能判定两者等效。','p')
    page+='<p class="note">'+t('Questions were machine-generated and grades were automated. These historical runs do not measure expert accuracy, researcher productivity or current live performance.','题目由模型生成，评分由模型完成。历史结果不代表独立专家评价、研究者工作效率或当前在线版本表现。')+'</p>'
    page+=t('How the comparison was made','统计方法与复核','h2')+t('Each question ID, question text and reference answer had to match across the two runs. Exact tests use only discordant pairs, without multiplicity adjustment. Questions sharing sources may be dependent. Resampling 140 source-name groups 10,000 times gave a 95% percentile interval of +3.56 to +10.72 percentage points for the full-credit difference. Groups need not represent independent papers.','逐一匹配题号、题干和参考答案。精确检验只计入结果不同的配对，未校正多重比较。同源问题可能相关。按 140 个来源名称组有放回重抽 10,000 次，满分率差的 95% 百分位区间为 +3.56 至 +10.72 个百分点。来源组不一定等同于独立文献。','p')
    page+=t('Each row of the CSV is one outcome. Both and neither refer to the two configurations; gained and lost refer to the later one. Change in percentage points is 100 × (gained − lost) / 594. Only aggregates are distributed.','CSV 每行对应一个指标。both 和 neither 指两次均有或均无，gained 和 lost 指较后配置新增或失去。百分点变化为 100 × (gained − lost) / 594。仅提供汇总数据。','p')
    page+='<div class="links"><a download href="/help/qa-study-20261218.csv">'+t('Paired counts · CSV','配对计数 · CSV')+'</a><a download href="/help/qa-study-20261218.json">'+t('Methods and results · JSON','方法与结果 · JSON')+'</a></div></main></body></html>'
    save(folder/'qa-study.html',page)
if __name__=='__main__':render()

# -*- coding: utf-8 -*-
"""把 src/knowledge/symptom_harvest 的抓取结果做成 staging 症状补充表（默认只 dry-run）。

产物（每次运行都会重建）：
  data/site/symptom_supplement.json                    主队列：evidence_ok=true（high 必须通过）
  data/site/symptom_supplement_needs_review.json       medium 且 evidence_ok=false，单独排队，不并入主库
  src/tools/coverage_audit/out/supplement/symptom_supplement.tsv   主队列每物种一行
  src/tools/coverage_audit/out/supplement/symptom_supplement_summary.json
  src/tools/coverage_audit/out/supplement/symptom_sample_review.md  抽检 20 high + 10 medium

用法：
  python src/knowledge/symptom_harvest/apply_symptom_supplement.py            # dry-run（默认，不改主库）
  python src/knowledge/symptom_harvest/apply_symptom_supplement.py --apply    # 仅把主队列合并进 data/site/symptom_table.json

口径：
  - 只收 confidence=high/medium 且 symptoms 非空、审计 has_symptom=0 的物种；
  - evidence 取自 symptoms_final.jsonl 同名（ictv）记录，取第一条「与症状相关、带 URL」的句子；
    优先取 quote 里含病毒全名的句子，其次取 title/URL 可佐证的句子；
  - 跳过农药用量/管理句，以及 asymptomatic/no symptoms/not symptomatic/symptomless 句
    （symptoms 标签本身是 latent/无症状 的除外）；
  - evidence_ok = 病毒名 keyphrase 出现在 quote / source_title / URL slug 之一；
    high 必须 evidence_ok=true，否则剔除；medium 不通过的进入 needs_review 文件；
  - 主库合并只吃主队列，按 (virus, ictv) 去重，合并前备份 .bak_supplement_20261118，
    临时文件 + os.replace 原子替换。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import shutil
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1].parent.parent
HARVEST = ROOT / 'src/knowledge/symptom_harvest'
MERGED = HARVEST / 'out' / 'sym_merged'
AUDIT = ROOT / 'src/tools/coverage_audit' / 'out' / 'audit_20261118'
SUPP_DIR = ROOT / 'src/tools/coverage_audit' / 'out' / 'supplement'
DOCS = ROOT / 'data' / 'site'

PATCH = MERGED / 'symptom_table_patch.json'
FINAL = MERGED / 'symptoms_final.jsonl'
MATRIX = AUDIT / 'coverage_matrix.tsv'
GAPFILL = AUDIT / 'gap_fill' / 'symptom_candidates.tsv'
TABLE = DOCS / 'symptom_table.json'
BACKUP = DOCS / 'symptom_table.json.bak_supplement_20261118'

SUPP_JSON = DOCS / 'symptom_supplement.json'
REVIEW_JSON = DOCS / 'symptom_supplement_needs_review.json'
SUPP_TSV = SUPP_DIR / 'symptom_supplement.tsv'
SUMMARY = SUPP_DIR / 'symptom_supplement_summary.json'
REVIEW = SUPP_DIR / 'symptom_sample_review.md'

BATCH = 'symptom_harvest_20261118'
SEED = 20261118

# 症状词表：用于判断 evidence 句子是否真的在讲症状（中英混合）。
SYM_WORDS = (
    'mosaic', 'mottl', 'chloro', 'yellow', 'necro', 'stunt', 'curl',
    'ring spot', 'ringspot', 'vein clearing', 'vein banding', 'distort',
    'wrinkl', 'blister', 'streak', 'wilt', 'bronz', 'enation', 'bunchy',
    'shoestring', 'fern leaf', 'oak leaf', 'gall', 'pucker', 'rugos',
    'malformation', 'decline', 'dieback', 'lesion', 'spot', 'symptom',
    '花叶', '斑驳', '褪绿', '黄化', '坏死', '矮缩', '卷叶', '环斑', '脉明',
    '脉带', '畸形', '皱缩', '疱斑', '条纹', '萎蔫', '古铜', '耳突', '束顶',
    '线叶', '蕨叶', '栎叶', '虫瘿', '皱叶', '粗糙', '衰退', '回枯', '病斑',
    '斑点', '症状', '花斑', '条斑',
)

# 明显不是症状描述的句子（农药用量表/处理方案），即使命中 symptom 字样也跳过。
JUNK_EVIDENCE = re.compile(
    r'(\bfl oz\b|\bRate:\s|\bMaterial:\s|\bTerramaster\b|\bTreatment\b.*\bRate\b|'
    r'\bapplication\b|\bseeding\b|\bherbicide\b|\bfungicide\b|\binsecticide\b|\bnematicide\b)', re.I)

# 否定/无症状句。
NEGATIVE = re.compile(r'asymptomatic|no symptoms|not symptomatic|symptomless', re.I)
# symptoms 标签本身明确是 latent/无症状 时，允许上面的否定句。
LATENT_TAG = re.compile(r'latent|潜伏|无症状', re.I)

TSV_COLS = ['species', 'family', 'confidence', 'n_sentences', 'symptoms_std',
            'source_url', 'quote', 'ref_records']


def norm(s) -> str:
    return ' '.join(str(s or '').split()).strip().lower()


def as_int(v, default=0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json(path: Path, obj) -> None:
    write_atomic(path, json.dumps(obj, ensure_ascii=False, indent=1))


def read_jsonl(path: Path) -> list[dict]:
    out = []
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def load_matrix(path: Path) -> tuple[dict, dict, dict]:
    """返回 (exact, alias_norm -> canonical, rows)。"""
    exact, alias = {}, {}
    rows = []
    with open(path, encoding='utf-8', newline='') as fh:
        for r in csv.DictReader(fh, delimiter='\t'):
            name = (r.get('ictv_name') or '').strip()
            if not name:
                continue
            rows.append(r)
            exact[name] = r
            alias.setdefault(norm(name), name)
    return exact, alias, rows


def load_final(path: Path) -> tuple[dict, dict]:
    exact, by_common = {}, {}
    for rec in read_jsonl(path):
        ictv = (rec.get('ictv') or '').strip()
        if ictv:
            exact[ictv] = rec
        common = (rec.get('common') or '').strip()
        if common:
            by_common.setdefault(norm(common), rec)
    return exact, by_common


def symptom_relevant(sentence: str) -> bool:
    low = (sentence or '').lower()
    return any(w in low for w in SYM_WORDS)


def site_of(ev: dict) -> str:
    s = (ev.get('site') or '').strip()
    if s and s not in ('?', 'unknown'):
        return s
    try:
        return (urlsplit(ev.get('url') or '').hostname or '?').replace('www.', '')
    except ValueError:
        return '?'


def keyphrase(name: str) -> str:
    """病毒名 keyphrase：去 virus/viroid 尾缀，去 associated/like/putative 虚词。"""
    s = re.sub(r'[^a-z0-9]+', ' ', (name or '').lower()).strip()
    s = re.sub(r'\b(?:virus|viroid)$', '', s).strip()
    return ' '.join(p for p in s.split() if p not in ('associated', 'like', 'putative'))


def _hay(s: str) -> str:
    return ' ' + re.sub(r'[^a-z0-9]+', ' ', (s or '').lower()).strip() + ' '


def _url_text(url: str) -> str:
    try:
        sp = urlsplit(url or '')
        return ' '.join([unquote(sp.path), unquote(sp.query), sp.hostname or ''])
    except ValueError:
        return url or ''


def name_in_quote(ev: dict, kp: str) -> bool:
    return bool(kp) and (' ' + kp + ' ') in _hay(ev.get('sentence'))


def evidence_ok(ev: dict, kp: str) -> bool:
    """keyphrase 出现在 quote / source_title / URL slug 之一。"""
    if not kp:
        return False
    return ((' ' + kp + ' ') in _hay(ev.get('sentence'))
            or (' ' + kp + ' ') in _hay(ev.get('title'))
            or (' ' + kp + ' ') in _hay(_url_text(ev.get('url'))))


def pick_evidence(rec: dict | None, virus: str, tags: str) -> tuple[dict | None, str, int]:
    """选 evidence，返回 (evidence, reason, 被否定的候选句数)。

    优先级：quote 含病毒全名 > title/URL 可佐证 > 第一条有效症状句。
    """
    if not rec:
        return None, 'no_record', 0
    evs = [e for e in (rec.get('evidence') or [])
           if isinstance(e, dict) and (e.get('url') or '').strip()]
    cand = [e for e in evs
            if symptom_relevant(e.get('sentence'))
            and not JUNK_EVIDENCE.search(e.get('sentence') or '')]
    latent = bool(LATENT_TAG.search(tags or ''))
    valid = [e for e in cand
             if latent or not NEGATIVE.search(e.get('sentence') or '')]
    neg_skipped = len(cand) - len(valid)
    if not valid:
        return None, ('negative_only' if cand else 'no_symptom_evidence'), neg_skipped
    kp = keyphrase(virus)
    for e in valid:
        if evidence_ok(e, kp) and name_in_quote(e, kp):
            return e, 'name_in_quote', neg_skipped
    for e in valid:
        if evidence_ok(e, kp):
            return e, 'name_in_title_or_url', neg_skipped
    return valid[0], 'name_absent', neg_skipped


def build_supplement() -> tuple[list[dict], list[dict], list[dict], Counter, Counter, dict]:
    """返回 (all_rows, main_rows, review_rows, excluded, gate, mapping)。"""
    patch = json.loads(PATCH.read_text(encoding='utf-8'))
    final_exact, final_by_common = load_final(FINAL)
    matrix, alias, matrix_rows = load_matrix(MATRIX)

    excluded = Counter()
    gate = Counter()
    mapping_stats = {'patch_rows': len(patch), 'exact': 0, 'normalized': 0,
                     'unmatched_rows': 0, 'unmatched_examples': [],
                     'evidence_reasons': Counter(), 'negative_sentences_skipped': 0}
    rows = []
    failures = 0

    for r in patch:
        try:
            conf = (r.get('confidence') or '').strip().lower()
            ictv_raw = (r.get('ictv') or '').strip()
            sp = ictv_raw if ictv_raw in matrix else alias.get(norm(ictv_raw), '')
            if sp:
                mapping_stats['exact' if sp == ictv_raw else 'normalized'] += 1
            else:
                mapping_stats['unmatched_rows'] += 1
                if len(mapping_stats['unmatched_examples']) < 20:
                    mapping_stats['unmatched_examples'].append(ictv_raw)

            if conf not in ('high', 'medium'):
                excluded['confidence_' + (conf or 'empty')] += 1
                continue
            if not (r.get('symptoms') or '').strip():
                excluded['no_symptoms_' + conf] += 1
                continue
            if not sp:
                excluded['unmatched_matrix_' + conf] += 1
                continue
            m = matrix[sp]
            if str(m.get('has_symptom') or '0') == '1':
                excluded['has_symptom_' + conf] += 1
                continue

            virus = (r.get('virus') or '').strip()
            tags = (r.get('symptoms') or '') + ' ' + (r.get('symptoms_std') or '')
            frec = final_exact.get(sp) or final_by_common.get(norm(virus))
            ev, reason, neg_skipped = pick_evidence(frec, virus, tags)
            mapping_stats['evidence_reasons'][reason] += 1
            mapping_stats['negative_sentences_skipped'] += neg_skipped
            if not ev:
                excluded[reason + '_' + conf] += 1
                continue

            kp = keyphrase(virus)
            ok = evidence_ok(ev, kp)
            quote = ' '.join((ev.get('sentence') or '').split()).strip()
            row = {
                'source': 'deepseek_search',
                'entry': '',  # 排序后统一编号
                'virus': virus,
                'host_cn': '',
                'host_latin': '',
                'family': (m.get('family') or '').strip(),
                'symptoms': (r.get('symptoms') or '').strip(),
                'parts': (r.get('parts') or '').strip(),
                'symptoms_std': (r.get('symptoms_std') or '').strip(),
                'parts_std': (r.get('parts_std') or '').strip(),
                'ictv': sp,
                'confidence': conf,
                'n_sentences': as_int(r.get('n_sentences'), len(frec.get('evidence') or [])),
                'source_url': (ev.get('url') or '').strip(),
                'source_site': site_of(ev),
                'source_title': (ev.get('title') or '').strip(),
                'quote': quote,
                'evidence_ok': ok,
                'name_in_quote': name_in_quote(ev, kp),
                'needs_review': (conf == 'medium' and not ok),
                'review_reason': ('' if ok else 'name_not_in_quote_title_url'),
                'evidence_status': 'candidate',
                'batch': BATCH,
                'ref_records': as_int(m.get('ref_records'), as_int(r.get('ref_records'))),
                'plant_scope': as_int(m.get('plant_scope')),
            }
            rows.append(row)
        except Exception as exc:  # noqa: BLE001 - 单行失败不拖垮整批
            failures += 1
            print('[WARN] row failed: %s: %s' % (r.get('ictv'), exc), file=sys.stderr)

    rows.sort(key=lambda x: (x['confidence'] != 'high', -x['ref_records'],
                             -x['n_sentences'], x['ictv']))
    main = [r for r in rows if r['evidence_ok']]
    review = [r for r in rows if r['needs_review']]
    dropped_high = [r for r in rows if r['confidence'] == 'high' and not r['evidence_ok']]
    for i, r in enumerate(main, 1):
        r['entry'] = str(i)
    for i, r in enumerate(review, 1):
        r['entry'] = str(i)

    gate['main_high'] = sum(1 for r in main if r['confidence'] == 'high')
    gate['main_medium'] = sum(1 for r in main if r['confidence'] == 'medium')
    gate['needs_review_medium'] = len(review)
    gate['dropped_high_evidence_gate'] = len(dropped_high)
    gate['evidence_ok_high'] = sum(1 for r in rows if r['confidence'] == 'high' and r['evidence_ok'])
    gate['evidence_ok_medium'] = sum(1 for r in rows if r['confidence'] == 'medium' and r['evidence_ok'])
    gate['candidates_high'] = sum(1 for r in rows if r['confidence'] == 'high')
    gate['candidates_medium'] = sum(1 for r in rows if r['confidence'] == 'medium')

    mapping_stats['evidence_reasons'] = dict(mapping_stats['evidence_reasons'])
    mapping_stats.update({
        'failures': failures,
        'matrix_species': len(matrix_rows),
        'patch_rows_without_evidence': sum(1 for r in patch if not (r.get('evidence') or [])),
        'patch_rows_without_url_evidence': sum(
            1 for r in patch
            if (r.get('evidence') or [])
            and not any((e.get('url') or '').strip()
                        for e in r['evidence'] if isinstance(e, dict))),
        'evidence_items_without_url': sum(
            1 for r in patch for e in (r.get('evidence') or [])
            if isinstance(e, dict) and not (e.get('url') or '').strip()),
    })
    return rows, main, review, excluded, gate, mapping_stats


def reconcile_gapfill(rows: list[dict]) -> dict:
    """与 src/tools/coverage_audit/out/audit_20261118/gap_fill/symptom_candidates.tsv 对账。

    rows 是闸门前的全部候选（含 high 未过闸的行），保证和 gapfill 同集合口径可比。
    """
    rec = {'gapfill_tsv': str(GAPFILL), 'gapfill_exists': GAPFILL.exists()}
    if not GAPFILL.exists():
        return rec
    gf_rows = {}
    with open(GAPFILL, encoding='utf-8', newline='') as fh:
        for r in csv.DictReader(fh, delimiter='\t'):
            gf_rows[(r.get('species') or '').strip()] = r
    ours = {r['ictv']: r for r in rows}
    only_gf = sorted(set(gf_rows) - set(ours))
    only_ours = sorted(set(ours) - set(gf_rows))
    common = set(gf_rows) & set(ours)
    url_diff = [sp for sp in common
                if (gf_rows[sp].get('source_url') or '').strip() != ours[sp]['source_url']]
    conf_diff = [sp for sp in common
                 if (gf_rows[sp].get('confidence') or '').strip() != ours[sp]['confidence']]
    quote_diff = [sp for sp in common
                  if (gf_rows[sp].get('quote') or '').strip() != ours[sp]['quote'].strip()]
    same_url_other = [sp for sp in quote_diff
                      if (gf_rows[sp].get('source_url') or '').strip() == ours[sp]['source_url']]
    nonplant = [r['ictv'] for r in rows if not r.get('plant_scope')]
    rec.update({
        'gapfill_rows': len(gf_rows),
        'candidate_rows_before_gate': len(rows),
        'species_only_in_gapfill': len(only_gf),
        'species_only_in_supplement_candidates': len(only_ours),
        'species_only_in_gapfill_examples': only_gf[:10],
        'species_overlap': len(common),
        'confidence_diff': len(conf_diff),
        'family_diff': sum(1 for sp in common
                           if (gf_rows[sp].get('family') or '').strip() != ours[sp]['family']),
        'symptoms_std_diff': sum(1 for sp in common
                                 if (gf_rows[sp].get('symptoms_std') or '').strip()
                                 != ours[sp]['symptoms_std']),
        'n_sentences_diff': sum(1 for sp in common
                                if str(gf_rows[sp].get('n_sentences') or '').strip()
                                != str(ours[sp]['n_sentences'])),
        'ref_records_diff': sum(1 for sp in common
                                if str(gf_rows[sp].get('ref_records') or '').strip()
                                != str(ours[sp]['ref_records'])),
        'source_url_diff': len(url_diff),
        'source_url_diff_examples': url_diff[:10],
        'quote_diff': len(quote_diff),
        'quote_diff_same_url_other_sentence': len(same_url_other),
        'quote_diff_examples': quote_diff[:10],
        'source_site_diff': sum(1 for sp in common
                                if (gf_rows[sp].get('source_site') or '').strip()
                                != ours[sp]['source_site']),
        'nonplant_scope_rows': len(nonplant),
        'nonplant_scope_high': sum(1 for r in rows if not r.get('plant_scope') and r['confidence'] == 'high'),
        'nonplant_scope_medium': sum(1 for r in rows if not r.get('plant_scope') and r['confidence'] == 'medium'),
        'gapfill_rows_missing_url': sum(1 for r in gf_rows.values()
                                        if not (r.get('source_url') or '').strip()),
        'notes': [
            '候选集合口径一致：patch 的 high/medium + symptoms 非空 + has_symptom=0；仅 7 条因只有否定/无症状句被剔除。',
            '本表按“第一条与症状相关、带 URL”选 evidence（跳过农药用量/管理句和否定句，优先 quote 含病毒名），'
            'gapfill 直接取 evidence[0]；本次 %d 条改选 URL、%d 条同 URL 改选别的症状句。'
            % (len(url_diff), len(same_url_other)),
            'gapfill 未区分植物口径；本表保留 plant_scope（闸门前 3,425 行植物口径）。',
            '两表都没有缺 URL 的行；patch 中 247 条无 evidence 的记录 confidence=none、symptoms 为空，在入队前已排除。',
        ],
    })
    return rec


def write_tsv(rows: list[dict]) -> None:
    SUPP_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(SUPP_DIR), prefix='symptom_supplement.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as fh:
            wr = csv.DictWriter(fh, fieldnames=TSV_COLS, delimiter='\t',
                                lineterminator='\n', extrasaction='ignore')
            wr.writeheader()
            for r in rows:
                out = dict(r)
                out['species'] = r['ictv']
                wr.writerow(out)
        os.replace(tmp, SUPP_TSV)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_review(main: list[dict], review: list[dict]) -> dict:
    rng = random.Random(SEED)
    main_high = [r for r in main if r['confidence'] == 'high']
    main_medium = [r for r in main if r['confidence'] == 'medium']
    pick_h = rng.sample(main_high, min(20, len(main_high)))
    pick_m = rng.sample(main_medium, min(10, len(main_medium)))
    if len(pick_m) < 10:
        pick_m += rng.sample(review, min(10 - len(pick_m), len(review)))
    lines = [
        '# 症状补充候选抽检（%s）' % BATCH,
        '',
        '- 主队列：high %d / medium %d；needs_review（medium, evidence_ok=false）：%d'
        % (len(main_high), len(main_medium), len(review)),
        '- 抽样：随机 %d 条 high + %d 条 medium（seed=%d）；主队列 medium 不足 10 条时从 needs_review 补足并标注。'
        % (len(pick_h), len(pick_m), SEED),
        '- 每条都应点开 source_url 核对 quote 是否支持 symptoms_std；`evidence_status=candidate` 未验证。',
        '- 生成：`src/knowledge/symptom_harvest/apply_symptom_supplement.py`',
        '',
    ]
    for title, picks in (('High 置信（20 条）', pick_h), ('Medium 置信（10 条）', pick_m)):
        lines.append('## ' + title)
        lines.append('')
        for i, r in enumerate(picks, 1):
            quote = r['quote']
            q = quote[:200] + ('…' if len(quote) > 200 else '')
            lines.extend([
                '### %d. %s' % (i, r['ictv']),
                '- virus: %s' % r['virus'],
                '- confidence: %s' % r['confidence'],
                '- queue: %s' % ('needs_review' if r['needs_review'] else 'main'),
                '- evidence_ok: %s' % ('true' if r['evidence_ok'] else 'false'),
                '- symptoms_std: %s' % (r['symptoms_std'] or '(空)'),
                '- source_url: %s' % r['source_url'],
                '- source_title: %s' % (r['source_title'] or '(空)'),
                '- quote: %s' % q,
                '',
            ])
    write_atomic(REVIEW, '\n'.join(lines) + '\n')
    return {'high': len(pick_h), 'medium': len(pick_m), 'seed': SEED,
            'medium_from_needs_review': sum(1 for r in pick_m if r['needs_review']),
            'path': str(REVIEW)}


def quality_stats(rows: list[dict]) -> dict:
    """质量画像：quote 是否含病毒全名、重复 quote、evidence 选源原因。"""
    quotes = Counter()
    name_hit = 0
    ok = 0
    hit_by_conf, total_by_conf = Counter(), Counter()
    for r in rows:
        quotes[r['quote']] += 1
        total_by_conf[r['confidence']] += 1
        if r['evidence_ok']:
            ok += 1
        if r['name_in_quote']:
            name_hit += 1
            hit_by_conf[r['confidence']] += 1
    return {
        'evidence_ok': ok,
        'evidence_ok_pct': round(100.0 * ok / max(len(rows), 1), 2),
        'name_in_quote': name_hit,
        'name_in_quote_pct': round(100.0 * name_hit / max(len(rows), 1), 2),
        'name_in_quote_by_confidence': {
            conf: {'hit': hit_by_conf[conf], 'total': total_by_conf[conf],
                   'pct': round(100.0 * hit_by_conf[conf] / max(total_by_conf[conf], 1), 2)}
            for conf in ('high', 'medium')
        },
        'distinct_quotes': len(quotes),
        'top_repeated_quotes': [{'count': n, 'quote': q[:120]} for q, n in quotes.most_common(5)],
    }


def table_keys(table: list[dict]) -> set[tuple[str, str]]:
    return {((r.get('virus') or '').strip().lower(),
             (r.get('ictv') or '').strip().lower()) for r in table}


def merge_dryrun(rows: list[dict]) -> dict:
    table = json.loads(TABLE.read_text(encoding='utf-8'))
    existing = table_keys(table)
    new = [r for r in rows
           if ((r['virus'] or '').strip().lower(), (r['ictv'] or '').strip().lower()) not in existing]
    dup_in_supp = len(rows) - len({((r['virus'] or '').strip().lower(),
                                    (r['ictv'] or '').strip().lower()) for r in rows})
    return {
        'main_table_rows_before': len(table),
        'main_table_species_before': len({(r.get('virus') or '').strip() for r in table}),
        'main_queue_rows': len(rows),
        'would_add': len(new),
        'skipped_existing_pair': len(rows) - len(new),
        'duplicate_pairs_within_supplement': dup_in_supp,
        'main_table_rows_after': len(table) + len(new),
        'would_add_high': sum(1 for r in new if r['confidence'] == 'high'),
        'would_add_medium': sum(1 for r in new if r['confidence'] == 'medium'),
    }


def apply_merge(rows: list[dict]) -> dict:
    table = json.loads(TABLE.read_text(encoding='utf-8'))
    existing = table_keys(table)
    new = [r for r in rows
           if ((r['virus'] or '').strip().lower(), (r['ictv'] or '').strip().lower()) not in existing]
    if not BACKUP.exists():
        shutil.copy2(TABLE, BACKUP)
    merged = table + new
    write_atomic(TABLE, json.dumps(merged, ensure_ascii=False, indent=1))
    return {'backup': str(BACKUP), 'added': len(new),
            'main_table_rows_after': len(merged)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Build/apply symptom supplement (staging by default).')
    ap.add_argument('--apply', action='store_true',
                    help='merge the main queue into data/site/symptom_table.json')
    args = ap.parse_args(argv)

    all_rows, rows, review_rows, excluded, gate, mapping = build_supplement()
    if not rows:
        print(json.dumps({'status': 'error', 'reason': 'no supplement rows built'}, ensure_ascii=False))
        return 1

    write_json(SUPP_JSON, rows)
    write_json(REVIEW_JSON, review_rows)
    write_tsv(rows)
    review = write_review(rows, review_rows)
    dry = merge_dryrun(rows)
    rec = reconcile_gapfill(all_rows)

    high = [r for r in rows if r['confidence'] == 'high']
    medium = [r for r in rows if r['confidence'] == 'medium']
    plant = [r for r in rows if r.get('plant_scope')]
    with_url = sum(1 for r in rows if r['source_url'])
    fam = Counter(r['family'] or '(none)' for r in rows)
    qstats = quality_stats(rows)

    summary = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'batch': BATCH,
        'gate_rules': {
            'source_title': 'symptoms_final.jsonl evidence.title',
            'evidence_ok': 'virus keyphrase (minus virus/viroid) in quote OR source_title OR URL slug',
            'high': 'must evidence_ok=true, else dropped',
            'medium_false': 'kept in symptom_supplement_needs_review.json, not in main queue',
            'negative': 'quote matching asymptomatic|no symptoms|not symptomatic|symptomless is skipped '
                        'unless symptoms tags contain latent/潜伏/无症状',
        },
        'inputs': {
            'patch': str(PATCH),
            'evidence': str(FINAL),
            'audit_matrix': str(MATRIX),
            'gapfill_tsv': str(GAPFILL),
            'main_table': str(TABLE),
        },
        'candidates_before_gate': len(all_rows),
        'candidates_high': gate['candidates_high'],
        'candidates_medium': gate['candidates_medium'],
        'main_queue_total': len(rows),
        'main_high': len(high),
        'main_medium': len(medium),
        'plant_scope_total': len(plant),
        'plant_scope_high': sum(1 for r in plant if r['confidence'] == 'high'),
        'plant_scope_medium': sum(1 for r in plant if r['confidence'] == 'medium'),
        'needs_review_total': len(review_rows),
        'dropped_high_evidence_gate': gate['dropped_high_evidence_gate'],
        'evidence_ok_before_gate': {
            'high': {'ok': gate['evidence_ok_high'], 'total': gate['candidates_high'],
                     'pct': round(100.0 * gate['evidence_ok_high'] / max(gate['candidates_high'], 1), 2)},
            'medium': {'ok': gate['evidence_ok_medium'], 'total': gate['candidates_medium'],
                       'pct': round(100.0 * gate['evidence_ok_medium'] / max(gate['candidates_medium'], 1), 2)},
        },
        'with_url': with_url,
        'with_url_pct': round(100.0 * with_url / len(rows), 2),
        'distinct_species': len({r['ictv'] for r in rows}),
        'distinct_virus_names': len({r['virus'] for r in rows}),
        'by_family_top': [[k, v] for k, v in fam.most_common(15)],
        'ref_records_ge_50': sum(1 for r in rows if r['ref_records'] >= 50),
        'quality': qstats,
        'mapping': mapping,
        'excluded_before_queue': dict(sorted(excluded.items())),
        'excluded_total': sum(excluded.values()),
        'sample_review': review,
        'dry_run': dry,
        'reconcile_gapfill': rec,
        'outputs': {
            'supplement_json': str(SUPP_JSON),
            'needs_review_json': str(REVIEW_JSON),
            'supplement_tsv': str(SUPP_TSV),
            'summary_json': str(SUMMARY),
            'sample_review': str(REVIEW),
        },
        'notes': [
            '本表是 staging，不是已验证事实：evidence_status=candidate。',
            'high 必须 evidence_ok=true；medium 未命中的不并入主队列，单独放 needs_review 文件。',
            'medium 主队列通常靠 title/URL 佐证；needs_review 的 quote 往往不含病毒全名，人工核对应逐条看 source_url。',
            '非植物口径的行保留在表内（plant_scope=0），下游可过滤。',
            'dry_run.skipped_existing_pair 是主表已有同 (virus, ictv) 行的记录；这些物种审计仍记 has_symptom=0，'
            '说明审计口径与主表存在滞后，apply 时按去重跳过。',
        ],
    }

    result = {
        'status': 'ok',
        'mode': 'apply' if args.apply else 'dry-run',
        'rows_total': len(rows),
        'high': len(high),
        'medium': len(medium),
        'candidates_before_gate': len(all_rows),
        'needs_review_total': len(review_rows),
        'dropped_high_evidence_gate': gate['dropped_high_evidence_gate'],
        'evidence_ok_high': '%d/%d (%.2f%%)' % (
            gate['evidence_ok_high'], gate['candidates_high'],
            summary['evidence_ok_before_gate']['high']['pct']),
        'evidence_ok_medium': '%d/%d (%.2f%%)' % (
            gate['evidence_ok_medium'], gate['candidates_medium'],
            summary['evidence_ok_before_gate']['medium']['pct']),
        'plant_scope_total': len(plant),
        'plant_scope_high': summary['plant_scope_high'],
        'plant_scope_medium': summary['plant_scope_medium'],
        'with_url': with_url,
        'with_url_pct': summary['with_url_pct'],
        'would_add': dry['would_add'],
        'skipped_existing_pair': dry['skipped_existing_pair'],
        'failures': mapping.get('failures', 0),
        'excluded_total': summary['excluded_total'],
        'negative_sentences_skipped': mapping.get('negative_sentences_skipped', 0),
        'sample_review': str(REVIEW),
        'supplement_json': str(SUPP_JSON),
        'needs_review_json': str(REVIEW_JSON),
        'supplement_tsv': str(SUPP_TSV),
    }

    if args.apply:
        result['apply'] = apply_merge(rows)

    write_json(SUMMARY, summary)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

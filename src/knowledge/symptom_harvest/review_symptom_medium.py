# -*- coding: utf-8 -*-
"""A8: 复核 2,341 条 medium 症状候选（DeepSeek chat），产出可合并的 reviewed 队列。

输入  data/site/symptom_supplement_needs_review.json   (confidence=medium, evidence_ok=false)
输出  data/site/symptom_supplement_reviewed.json       accepted + review_* 字段
      data/site/symptom_supplement_review_rejected.json rejected/needs_manual + reason
      src/tools/coverage_audit/out/supplement/symptom_review_summary.json
      src/tools/coverage_audit/out/supplement/symptom_review_sample.md
      src/knowledge/symptom_harvest/out/symptom_review/raw/          原始模型输出（每批每次尝试）

保守规则：accept 必须同时满足
  (a) title/quote/URL 里出现病毒名或明确异名/缩写；
  (b) quote 描述症状（不是检测/测序/分类/产量/流行病学）；
  (c) 无 asymptomatic / no symptoms / not symptomatic / symptomless；
  (d) 不是在同一段里讲另一种病毒。
模型 flag 与 accept 冲突时一律按 reject 处理；解析失败/接口失败 → needs_manual，绝不默认 accept。

用法：
  python src/knowledge/symptom_harvest/review_symptom_medium.py --limit 16     # 冒烟（结果会缓存）
  python src/knowledge/symptom_harvest/review_symptom_medium.py                # 全量，可重复运行（断点续跑）
  python src/knowledge/symptom_harvest/review_symptom_medium.py --refresh      # 忽略缓存重跑
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

ROOT = Path(r'D:\桌面\C-host_classify\plant_virus_db_pipeline')
HERE = Path(__file__).resolve().parent
IN_FILE = ROOT / 'data/site/symptom_supplement_needs_review.json'
MAIN_QUEUE = ROOT / 'data/site/symptom_supplement.json'
OUT_DIR = HERE / 'out/symptom_review'
RAW_DIR = OUT_DIR / 'raw'
REVIEWED_JSON = ROOT / 'data/site/symptom_supplement_reviewed.json'
REJECTED_JSON = ROOT / 'data/site/symptom_supplement_review_rejected.json'
SUMMARY_JSON = ROOT / 'src/tools/coverage_audit/out/supplement/symptom_review_summary.json'
SAMPLE_MD = ROOT / 'src/tools/coverage_audit/out/supplement/symptom_review_sample.md'
KEY_FILE = HERE / 'harvest_symptoms.py'

CHAT_URL = 'https://api.deepseek.com/chat/completions'
MODEL = 'deepseek-chat'
BATCH_SIZE = 8
CONCURRENCY = 6
MAX_TOKENS = 900
SAMPLE_SEED = 20261118

# 假定单价（USD / 1M tokens，deepseek-chat 标准价），仅用于成本估算
PRICE_IN_MISS = 0.27
PRICE_IN_HIT = 0.07
PRICE_OUT = 1.10

NEG_RE = re.compile(
    r'\basymptomatic\b|\bno symptoms?\b|\bnot symptomatic\b|\bsymptomless\b'
    r'|\bwithout symptoms?\b|\bfree of symptoms?\b|\bno visible symptoms?\b'
    r'|\bdo(?:es)? not (?:show|develop|exhibit) symptoms?\b', re.I)

SYSTEM_PROMPT = """You are a strict evidence reviewer for a plant-virus symptom database.
Each input record proposes that a plant virus species causes the listed symptoms, based on an excerpt from a web page.
Decide for EACH record whether the excerpt really supports that claim.

Set accept=true ONLY if ALL four conditions hold:
(a) NAME: the virus species name, or an unmistakable synonym/abbreviation of it, appears in source_title, quote, or the URL slug. A bare genus name, a disease name (e.g. "bhendi yellow vein mosaic disease"), a helper virus, a different satellite/viroid, or a pronoun is NOT enough. For satellite records, the helper virus and other satellites do not count.
(b) SYMPTOM: the quote itself describes concrete symptoms/signs on a plant (e.g. mosaic, mottle, chlorosis, yellowing, necrosis, stunting, dwarfing, distortion, curling, vein clearing, streaking, spotting, lesions, wilting, blistering, enations). Detection, sequencing, taxonomy, yield loss, vector biology, epidemiology, a bare disease name, or a vague phrase such as "severe symptoms" is NOT a symptom description.
(c) NO NEGATION: no asymptomatic / no symptoms / not symptomatic / symptomless / without symptoms / free of symptoms applied to this virus or host.
(d) SAME VIRUS: the passage does not attribute the symptoms to a different virus (comparison, co-infection, mixed infection, or a neighbouring passage about another agent).

symptoms_std is only a candidate tag list produced by the pipeline; it is NOT evidence. Do not let it influence condition (b).
If any condition fails, or you are unsure, set accept=false. Be conservative.
Flags: species_supported = condition (a); symptom_supported = condition (b); negation = condition (c) triggered; wrong_virus = condition (d) violated.
reason: <=30 characters, in Chinese, concrete.

Return ONLY a JSON array, no markdown and no prose, one object per input record, in the same order:
[{"id": 1, "accept": true, "species_supported": true, "symptom_supported": true, "negation": false, "wrong_virus": false, "reason": "标题含缩写且引文述花叶"}]"""


# ---------------------------------------------------------------- io helpers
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


def read_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def as_int(v, default=0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- api key
def api_key() -> tuple[str, str]:
    """返回 (key, 来源)。只报告来源，绝不打印 key 本身。"""
    env = (os.environ.get('DEEPSEEK_API_KEY') or '').strip()
    if env:
        return env, 'env:DEEPSEEK_API_KEY'
    try:
        txt = KEY_FILE.read_text(encoding='utf-8')
    except OSError as e:
        raise SystemExit('cannot read DEFAULT_KEY source %s: %s' % (KEY_FILE, e))
    m = re.search(r"^DEFAULT_KEY\s*=\s*['\"]([^'\"]+)['\"]", txt, re.M)
    if not m:
        raise SystemExit('DEFAULT_KEY not found in %s; set DEEPSEEK_API_KEY' % KEY_FILE)
    return m.group(1), 'file:harvest_symptoms.py:DEFAULT_KEY'


def http_chat(messages: list[dict], key: str, timeout: int = 120, retries: int = 3) -> dict:
    payload = {
        'model': MODEL,
        'messages': messages,
        'temperature': 0,
        'max_tokens': MAX_TOKENS,
        'stream': False,
    }
    data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    last = ''
    for attempt in range(retries):
        req = urllib.request.Request(
            CHAT_URL, data=data, method='POST',
            headers={'Authorization': 'Bearer ' + key,
                     'Content-Type': 'application/json',
                     'User-Agent': 'plant-virus-symptom-review/1.0'})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode('utf-8', errors='replace'))
        except urllib.error.HTTPError as e:
            body = e.read().decode('utf-8', errors='replace')[:300]
            last = 'HTTP %s: %s' % (e.code, body)
            if e.code in (401, 402, 403):
                raise SystemExit('DeepSeek key/余额/权限问题（不打印 key）: ' + last)
            if e.code in (408, 429, 500, 502, 503, 504):
                time.sleep(2.0 * (attempt + 1) + 0.5 * attempt)
                continue
            raise RuntimeError(last)
        except Exception as e:  # noqa: BLE001
            last = '%s: %s' % (type(e).__name__, e)
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(last)


# ---------------------------------------------------------------- prompt / parse
def clip(s, n: int) -> str:
    s = ' '.join(str(s or '').split())
    return s[:n]


def batch_records(rows: list[dict]) -> list[dict]:
    recs = []
    for r in rows:
        rec = {
            'id': as_int(r.get('_rid')),
            'species': clip(r.get('virus'), 120),
            'source_title': clip(r.get('source_title'), 200),
            'quote': clip(r.get('quote'), 700),
            'symptoms_std': clip(r.get('symptoms_std'), 240),
            'source_url': clip(r.get('source_url'), 300),
        }
        ictv = clip(r.get('ictv'), 120)
        if ictv and ictv.lower() != (rec['species'] or '').lower():
            rec['ictv'] = ictv
        recs.append(rec)
    return recs


def parse_verdicts(text: str) -> list[dict]:
    t = (text or '').strip()
    t = re.sub(r'^```(?:json)?\s*', '', t, flags=re.I)
    t = re.sub(r'\s*```$', '', t)
    if not t:
        raise ValueError('empty content')
    try:
        doc = json.loads(t)
    except json.JSONDecodeError:
        i, j = t.find('['), t.rfind(']')
        if i < 0 or j <= i:
            raise
        doc = json.loads(t[i:j + 1])
    if isinstance(doc, dict):
        for k in ('results', 'verdicts', 'data', 'items'):
            if isinstance(doc.get(k), list):
                doc = doc[k]
                break
    if not isinstance(doc, list) or not doc:
        raise ValueError('not a non-empty JSON array')
    out = []
    for item in doc:
        if not isinstance(item, dict):
            continue
        try:
            rid = int(item.get('id'))
        except (TypeError, ValueError):
            continue
        out.append({
            'id': rid,
            'accept': bool(item.get('accept')),
            'species_supported': bool(item.get('species_supported')),
            'symptom_supported': bool(item.get('symptom_supported')),
            'negation': bool(item.get('negation')),
            'wrong_virus': bool(item.get('wrong_virus')),
            'reason': str(item.get('reason') or '')[:60],
        })
    if not out:
        raise ValueError('no usable verdict objects')
    return out


# ---------------------------------------------------------------- batch worker
def batch_path(bidx: int) -> Path:
    return OUT_DIR / ('b%04d.json' % bidx)


def process_batch(bidx: int, rows: list[dict], key: str, refresh: bool = False) -> dict:
    ids = [as_int(r['_rid']) for r in rows]
    records = batch_records(rows)
    fingerprint = hashlib.sha1(json.dumps(
        [[r['id'], r['species'], r['quote'], r['source_url']] for r in records],
        ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
    prompt_sha1 = hashlib.sha1(SYSTEM_PROMPT.encode('utf-8')).hexdigest()

    cached = batch_path(bidx)
    if cached.exists() and not refresh:
        try:
            doc = read_json(cached)
            if (doc.get('input_sha1') == fingerprint
                    and doc.get('prompt_sha1') == prompt_sha1
                    and doc.get('batches_ok')):
                doc['from_cache'] = True
                return doc
        except (OSError, ValueError):
            pass

    messages = [
        {'role': 'system', 'content': SYSTEM_PROMPT},
        {'role': 'user', 'content': 'Records:\n' + json.dumps(records, ensure_ascii=False)},
    ]
    usage = {'prompt_tokens': 0, 'completion_tokens': 0,
             'prompt_cache_hit_tokens': 0, 'prompt_cache_miss_tokens': 0}
    model_seen = MODEL
    error = ''
    verdicts = []
    ok = False

    for attempt in (1, 2):
        try:
            resp = http_chat(messages, key)
            content = (resp.get('choices') or [{}])[0].get('message', {}).get('content', '')
            model_seen = resp.get('model') or model_seen
            u = resp.get('usage') or {}
            usage['prompt_tokens'] += as_int(u.get('prompt_tokens'))
            usage['completion_tokens'] += as_int(u.get('completion_tokens'))
            usage['prompt_cache_hit_tokens'] += as_int(u.get('prompt_cache_hit_tokens'))
            usage['prompt_cache_miss_tokens'] += as_int(u.get('prompt_cache_miss_tokens'))
            write_atomic(RAW_DIR / ('b%04d_attempt%d.txt' % (bidx, attempt)), content)
            verdicts = parse_verdicts(content)
            have = {v['id'] for v in verdicts}
            missing = [i for i in ids if i not in have]
            if missing:
                raise ValueError('missing ids: %s' % missing[:8])
            ok = True
            error = ''
            break
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001
            error = '%s: %s' % (type(e).__name__, str(e)[:220])
            if attempt == 1:
                # 解析失败重试 1 次：把上一轮回复和纠正指令一起送回
                messages = messages + [
                    {'role': 'assistant', 'content': (locals().get('content') or '')[:1500]},
                    {'role': 'user', 'content': 'Your previous reply was not a valid JSON array '
                                                'covering every id. Reply again with ONLY the JSON '
                                                'array for the same records, no markdown.'},
                ]
                time.sleep(0.8)

    doc = {
        'batch': bidx,
        'input_sha1': fingerprint,
        'prompt_sha1': prompt_sha1,
        'ids': ids,
        'model_requested': MODEL,
        'model_returned': model_seen,
        'batches_ok': ok,
        'error': error,
        'usage': usage,
        'verdicts': verdicts,
        'reviewed_at': datetime.now().isoformat(timespec='seconds'),
    }
    write_json(cached, doc)
    doc['from_cache'] = False
    return doc


# ---------------------------------------------------------------- verdict -> row
def classify(row: dict, v: dict | None) -> tuple[str, str, dict]:
    """返回 (review_status, category, flags)。status ∈ accepted/rejected/needs_manual。"""
    flags = {'species_supported': None, 'symptom_supported': None,
             'negation': None, 'wrong_virus': None}
    if v is None:
        return 'needs_manual', 'model_verdict_missing', flags
    flags = {k: bool(v.get(k)) for k in flags}
    quote_neg = bool(NEG_RE.search(row.get('quote') or ''))

    if quote_neg and not flags['negation']:
        return 'rejected', 'negation_quote_local', flags

    if not flags['species_supported']:
        return 'rejected', 'species_not_supported', flags
    if not flags['symptom_supported']:
        return 'rejected', 'symptom_not_supported', flags
    if flags['negation']:
        return 'rejected', 'negation', flags
    if flags['wrong_virus']:
        return 'rejected', 'wrong_virus', flags
    if not v.get('accept'):
        return 'rejected', 'model_reject_other', flags
    return 'accepted', 'ok', flags


# ---------------------------------------------------------------- report helpers
def site_of(url: str) -> str:
    try:
        host = (url or '').split('://', 1)[-1].split('/', 1)[0].split('?')[0]
        host = host.split('@')[-1].split(':')[0].lower()
        return host[4:] if host.startswith('www.') else (host or '(none)')
    except Exception:  # noqa: BLE001
        return '(none)'


def norm_name(s) -> str:
    return ' '.join(str(s or '').split()).strip().lower()


def overlap_stats(accepted: list[dict]) -> dict:
    try:
        main = read_json(MAIN_QUEUE)
    except (OSError, ValueError):
        return {'error': 'main queue unreadable'}
    main_quotes = {norm_name(r.get('quote')) for r in main if (r.get('quote') or '').strip()}
    main_pairs = {(norm_name(r.get('virus')), norm_name(r.get('ictv'))) for r in main}
    main_virus = {norm_name(r.get('virus')) for r in main}
    q_hits = [r for r in accepted if norm_name(r.get('quote')) in main_quotes]
    p_hits = [r for r in accepted if (norm_name(r.get('virus')), norm_name(r.get('ictv'))) in main_pairs]
    v_hits = [r for r in accepted if norm_name(r.get('virus')) in main_virus]
    return {
        'main_queue_total': len(main),
        'accepted_exact_quote_in_main': len(q_hits),
        'accepted_virus_ictv_pair_in_main': len(p_hits),
        'accepted_virus_name_in_main': len(v_hits),
        'examples': [{'virus': r['virus'], 'quote': clip(r.get('quote'), 100)} for r in (q_hits or p_hits or v_hits)[:5]],
        'expected': '0 or very few',
    }


def write_sample_md(accepted: list[dict], rejected: list[dict], rng: random.Random) -> dict:
    n_acc = min(20, len(accepted))
    n_rej = min(10, len(rejected))
    acc = rng.sample(accepted, n_acc) if n_acc else []
    rej = rng.sample(rejected, n_rej) if n_rej else []

    def block(items, tag):
        lines = []
        for i, r in enumerate(items, 1):
            lines += [
                '### %s-%d. %s' % (tag, i, r.get('virus') or '(none)'),
                '',
                '- family: %s' % (r.get('family') or '(none)'),
                '- ictv: %s' % (r.get('ictv') or '(none)'),
                '- status: %s / %s' % (r.get('review_status'), r.get('review_reason') or ''),
                '- URL: %s' % (r.get('source_url') or '(none)'),
                '- title: %s' % clip(r.get('source_title'), 180),
                '- symptoms_std: %s' % (r.get('symptoms_std') or '(none)'),
                '- quote: %s' % clip(r.get('quote'), 500),
                '',
            ]
        return lines

    lines = [
        '# Medium 症状候选复核抽样',
        '',
        '- generated: %s' % datetime.now().isoformat(timespec='seconds'),
        '- model: %s' % MODEL,
        '- accepted: %d (sample %d)' % (len(accepted), n_acc),
        '- rejected/needs_manual: %d (sample %d)' % (len(rejected), n_rej),
        '- rules: 名称命中 + quote 述症状 + 无否定 + 非他病毒；模型 flag 冲突按 reject',
        '',
        '## Accepted',
        '',
    ] + block(acc, 'A') + [
        '## Rejected / needs_manual',
        '',
    ] + block(rej, 'R')
    write_atomic(SAMPLE_MD, '\n'.join(lines) + '\n')
    return {'accepted_sample_ids': [r['_rid'] for r in acc],
            'rejected_sample_ids': [r['_rid'] for r in rej],
            'accepted_sample': n_acc, 'rejected_sample': n_rej}


# ---------------------------------------------------------------- main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Review medium-confidence symptom candidates with DeepSeek chat.')
    ap.add_argument('--limit', type=int, default=0, help='only first N rows (smoke test; cached for full run)')
    ap.add_argument('--offset', type=int, default=0)
    ap.add_argument('--batch-size', type=int, default=BATCH_SIZE)
    ap.add_argument('--concurrency', type=int, default=CONCURRENCY)
    ap.add_argument('--refresh', action='store_true', help='ignore per-batch cache')
    ap.add_argument('--max-failure-rate', type=float, default=0.20)
    args = ap.parse_args(argv)

    t0 = time.time()
    rows_all = read_json(IN_FILE)
    if not isinstance(rows_all, list) or not rows_all:
        raise SystemExit('input empty/unreadable: %s' % IN_FILE)
    rows = rows_all[args.offset:]
    if args.limit:
        rows = rows[:args.limit]
    for i, r in enumerate(rows_all):
        r['_rid'] = i + 1
    rows = rows_all[args.offset:(args.offset + args.limit if args.limit else None)]

    key, key_source = api_key()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    print('[start] rows=%d batch=%d concurrency=%d model=%s key_source=%s'
          % (len(rows), args.batch_size, args.concurrency, MODEL, key_source), flush=True)

    batches = [rows[i:i + args.batch_size] for i in range(0, len(rows), args.batch_size)]
    stop = threading.Event()
    lock = threading.Lock()
    done = {'batches': 0, 'failed': 0, 'reused': 0}
    docs: dict[int, dict] = {}
    failures: list[dict] = []

    for start in range(0, len(batches), args.concurrency):
        chunk = list(enumerate(batches))[start:start + args.concurrency]
        if stop.is_set():
            break
        with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
            futs = {ex.submit(process_batch, bidx, brows, key, args.refresh): bidx
                    for bidx, brows in chunk}
            for fut in as_completed(futs):
                bidx = futs[fut]
                try:
                    doc = fut.result()
                except SystemExit:
                    stop.set()
                    raise
                except Exception as e:  # noqa: BLE001
                    doc = {'batch': bidx, 'batches_ok': False,
                           'error': '%s: %s' % (type(e).__name__, str(e)[:220]),
                           'verdicts': [], 'usage': {}, 'from_cache': False}
                docs[bidx] = doc
                with lock:
                    done['batches'] += 1
                    if doc.get('from_cache'):
                        done['reused'] += 1
                    if not doc.get('batches_ok'):
                        done['failed'] += 1
                        failures.append({'batch': bidx, 'error': (doc.get('error') or '')[:300]})
                    nb = done['batches']
                    if nb % 10 == 0 or nb == len(batches):
                        print('[progress] %d/%d batches, failed=%d, reused=%d, %.0fs'
                              % (nb, len(batches), done['failed'], done['reused'],
                                 time.time() - t0), flush=True)
                    if nb >= 10 and done['failed'] / max(nb, 1) > args.max_failure_rate:
                        stop.set()

        if stop.is_set():
            print('[stop] failure rate %.1f%% > %.0f%%; aborting remaining batches'
                  % (100.0 * done['failed'] / max(done['batches'], 1),
                     100.0 * args.max_failure_rate), flush=True)
            break

    # 展开 verdict -> row
    verdict_by_id: dict[int, dict] = {}
    batch_error_by_id: dict[int, str] = {}
    for bidx, doc in docs.items():
        if doc.get('batches_ok'):
            for v in doc.get('verdicts') or []:
                verdict_by_id[as_int(v.get('id'))] = v
        else:
            for rid in doc.get('ids') or []:
                batch_error_by_id[as_int(rid)] = (doc.get('error') or 'batch_failed')[:200]

    reviewed_at = datetime.now().isoformat(timespec='seconds')
    accepted, rejected, needs_manual = [], [], []
    categories = Counter()
    for r in rows:
        rid = r['_rid']
        v = verdict_by_id.get(rid)
        status, cat, flags = classify(r, v)
        if status == 'needs_manual':
            reason = batch_error_by_id.get(rid) or 'model_parse_failed_or_api_error'
            categories[cat] += 1
        else:
            reason = (v or {}).get('reason') or cat
            categories[cat] += 1
        out = dict(r)
        out['review_status'] = status
        out['review_reason'] = clip(reason, 30) if status == 'accepted' else reason[:200]
        out['review_model'] = MODEL
        out['reviewed_at'] = reviewed_at
        if status == 'accepted':
            accepted.append(out)
        elif status == 'rejected':
            rejected.append(out)
        else:
            needs_manual.append(out)

    # 输出 JSON（accepted 严格按 schema + review_*；rejected 附加原因）
    rng = random.Random(SAMPLE_SEED)
    sample = write_sample_md(accepted, rejected + needs_manual, rng)
    for lst in (accepted, rejected, needs_manual):
        for r in lst:
            r.pop('_rid', None)
    write_json(REVIEWED_JSON, accepted)
    write_json(REJECTED_JSON, rejected + needs_manual)

    # token / cost
    usage = Counter()
    for doc in docs.values():
        u = doc.get('usage') or {}
        for k in ('prompt_tokens', 'completion_tokens',
                  'prompt_cache_hit_tokens', 'prompt_cache_miss_tokens'):
            usage[k] += as_int(u.get(k))
    miss = usage['prompt_cache_miss_tokens'] or max(
        usage['prompt_tokens'] - usage['prompt_cache_hit_tokens'], 0)
    cost = (miss * PRICE_IN_MISS + usage['prompt_cache_hit_tokens'] * PRICE_IN_HIT
            + usage['completion_tokens'] * PRICE_OUT) / 1_000_000

    total = len(rows)
    fam_acc = Counter((r.get('family') or '(none)') for r in accepted)
    site_acc = Counter(site_of(r.get('source_url')) for r in accepted)
    with_url = sum(1 for r in accepted if (r.get('source_url') or '').strip())
    with_quote = sum(1 for r in accepted if (r.get('quote') or '').strip())

    failure_rate = round(100.0 * done['failed'] / max(done['batches'], 1), 2)
    status = 'ok'
    if failure_rate > 100.0 * args.max_failure_rate:
        status = 'partial_failure_rate_above_threshold'

    summary = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'batch': 'symptom_harvest_20261118',
        'model': MODEL,
        'model_returned_seen': sorted({d.get('model_returned') for d in docs.values() if d.get('model_returned')}),
        'rules': {
            'a_name': 'virus name or clear synonym/abbreviation in source_title/quote/URL slug',
            'b_symptom': 'quote itself describes plant symptoms, not detection/taxonomy/yield/epidemiology',
            'c_no_negation': 'asymptomatic|no symptoms|not symptomatic|symptomless|without symptoms|free of symptoms',
            'd_same_virus': 'passage must not attribute symptoms to another virus',
            'enforcement': 'accept requires model accept=true AND all four flags clean; conflicts -> reject; '
                           'local negation regex -> reject; parse/API failure -> needs_manual (never accept)',
        },
        'inputs': {'needs_review': str(IN_FILE), 'main_queue': str(MAIN_QUEUE)},
        'total_input': total,
        'batches_total': len(batches),
        'batches_done': done['batches'],
        'batches_failed': done['failed'],
        'batches_reused_from_cache': done['reused'],
        'failure_rate_pct': failure_rate,
        'accepted': len(accepted),
        'rejected': len(rejected),
        'needs_manual': len(needs_manual),
        'accept_rate_pct': round(100.0 * len(accepted) / max(total, 1), 2),
        'by_reason': dict(categories.most_common()),
        'by_family_top': [[k, v] for k, v in fam_acc.most_common(15)],
        'by_source_site_top': [[k, v] for k, v in site_acc.most_common(15)],
        'coverage': {
            'accepted_with_url': with_url,
            'accepted_with_url_pct': round(100.0 * with_url / max(len(accepted), 1), 2),
            'accepted_with_quote': with_quote,
            'accepted_with_quote_pct': round(100.0 * with_quote / max(len(accepted), 1), 2),
            'accepted_quote_len_avg': round(
                sum(len(r.get('quote') or '') for r in accepted) / max(len(accepted), 1), 1),
        },
        'overlap_with_main_queue': overlap_stats(accepted),
        'token_usage': dict(usage),
        'cost_estimate': {
            'assumed_usd_per_1m': {'input_cache_miss': PRICE_IN_MISS,
                                    'input_cache_hit': PRICE_IN_HIT,
                                    'output': PRICE_OUT},
            'usd': round(cost, 4),
        },
        'failures': failures[:50],
        'sample': sample,
        'outputs': {
            'reviewed_json': str(REVIEWED_JSON),
            'rejected_json': str(REJECTED_JSON),
            'summary_json': str(SUMMARY_JSON),
            'sample_md': str(SAMPLE_MD),
            'raw_dir': str(RAW_DIR),
        },
        'notes': [
            'reviewed 只含 accepted；rejected 文件同时含 rejected 和 needs_manual（review_status 可区分）。',
            'needs_manual 是模型/接口失败行，不默认 accept，合并脚本会跳过。',
            'accept_rate 的分母是本次输入行数。',
        ],
    }
    write_json(SUMMARY_JSON, summary)

    result = {
        'status': status,
        'input': total,
        'accepted': len(accepted),
        'rejected': len(rejected),
        'needs_manual': len(needs_manual),
        'accept_rate': summary['accept_rate_pct'],
        'would_add': None,  # 由 apply_reviewed_symptom.py 给出
        'by_reason': summary['by_reason'],
        'sample': {'md': str(SAMPLE_MD),
                   'accepted_sample': sample['accepted_sample'],
                   'rejected_sample': sample['rejected_sample']},
        'failures': {'batches_failed': done['failed'], 'failure_rate_pct': failure_rate,
                     'detail': failures[:10]},
        'cost_estimate': summary['cost_estimate'],
        'reuse': {'batches_reused_from_cache': done['reused']},
        'outputs': summary['outputs'],
        'runtime_s': round(time.time() - t0, 1),
    }
    print(json.dumps(result, ensure_ascii=False, indent=1), flush=True)
    return 0 if status == 'ok' else 2


if __name__ == '__main__':
    raise SystemExit(main())

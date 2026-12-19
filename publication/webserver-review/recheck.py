"""Audit archived editorial metrics only. No network requests or model inference."""
from collections import Counter
from hashlib import sha256
import json
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / 'src/knowledge/rag/eval'
hashes = {}


def read(path):
    raw = path.read_bytes()
    hashes[path.relative_to(ROOT).as_posix()] = sha256(raw).hexdigest()
    return raw.decode('utf-8-sig')


def index(name):
    rows = [json.loads(s) for s in read(EVAL / name).splitlines() if s.strip()]
    out = {r['id']: r for r in rows}
    if not out or len(out) != len(rows):
        raise ValueError('Missing records or duplicate IDs: ' + name)
    return out


base = index('e2e_rag_v1_fusion_prod_594.jsonl')
new = index('e2e_rag_v1_full594_prod.jsonl')
gold = index('eval_dataset_v1_clean.jsonl')
if not (base.keys() == new.keys() == gold.keys()):
    raise ValueError('Unpaired IDs')
counts = Counter()
for k, a in base.items():
    b, g = new[k], gold[k]
    if not (a['question'] == b['question'] == g['question'] and a['gold'] == b['gold'] == g['answer']):
        raise ValueError('Different question or reference answer for the same ID')
    if any(r['correctness'] not in [0, 1, 2] for r in [a, b]):
        raise ValueError('Invalid stored grade')
    counts[a['correctness'] == 2, b['correctness'] == 2] += 1
n = len(base)
wins, losses = counts[False, True], counts[True, False]
both = counts[True, True]
d = wins + losses
p = min(1, 2 * sum(comb(d, i) for i in range(min(wins, losses) + 1)) / (2 ** d))
retr = json.loads(read(EVAL / 'kb_eval_20261129.json'))['production']['overall']
e = json.loads(read(ROOT / 'data/site/evidence.json'))
if not e or len(e) != len({r['id'] for r in e}):
    raise ValueError('Missing or duplicate evidence IDs')
flagged = [r for r in e if r['review_flagged']]
high = [r for r in e if r['confidence'] == 'high']
overlap = [r for r in high if r['review_flagged']]
print(json.dumps({
    'paired_internal_llm_grades': dict(n=n, baseline_full=both+losses, later_full=both+wins,
        both_full=both, neither_full=counts[False,False], improved=wins, regressed=losses,
        change_percentage_points=100*(wins-losses)/n, mcnemar_two_sided_exact=p,
        question_generation_models=Counter(r['model'] for r in gold.values())),
    'retrieval_only_archived_not_rerun': retr,
    'evidence_metadata_only': dict(records=len(e), high=len(high), flagged=len(flagged),
        high_and_flagged=len(overlap), status_of_overlap=Counter(r['status'] for r in overlap),
        source_fields={k:sum(bool((r.get(k) or '').strip()) for r in e)
            for k in ('source_url','quote','doi','pmid')},
        distinct_nonempty_url_strings=len({r['source_url'] for r in e if r['source_url']})),
    'source_sha256':hashes
}, ensure_ascii=False, indent=2))

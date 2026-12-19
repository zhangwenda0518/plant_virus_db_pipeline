# -*- coding: utf-8 -*-
"""从本地 PDF 论文库抽「可核对症状句」——比回源抓网页更硬的一种证据。

我们手里就有 3,799 篇植物病毒论文（src/knowledge/literature_tracker/pubmed_records/scihub_pdfs），
本脚本逐页抽文本，做到：
  1. 用「…… virus/viroid」后缀 + 后缀短语查表，识别该页提到的病毒（4,688 个待补病毒的名单）；
  2. 在同一页里切出症状句（含具体症状词 + 器官词、无电泳/系统树等噪声）；
  3. 输出 {virus, pdf, page, sentence} —— 每句都能用 PDF 文件名 + 页码回原文核对。

用法：python index_local_symptoms.py [--workers 8] [--resume]
产出：out/local_sym/local_symptoms.jsonl + summary.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import traceback
from datetime import datetime
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, append_jsonl, load_jsonl, score_caption  # noqa: E402
import finalize as F  # noqa: E402
import harvest_symptoms as H  # noqa: E402

ROOT = Path(r'D:\桌面\C-host_classify\plant_virus_db_pipeline')
PDF_DIR = ROOT / 'src/knowledge/literature_tracker/pubmed_records/scihub_pdfs'
BATCH = Path(__file__).resolve().parent / 'batch/all_uncovered.json'
DEST = OUT / 'local_sym'
WS = re.compile(r'\s+')
SENT_SPLIT = re.compile(r'(?<=[.!?;])\s+(?=[A-Z(0-9"\'])|\n{2,}')
MIN_LEN, MAX_LEN = 45, 380
SPECIFIC_SYM = [w for w in __import__('common').SYMPTOM_WORDS if w != 'symptom']
CAP_WORD = re.compile(r"\b[A-Z][a-z]{2,}\b")
CITE = re.compile(r'\b(19|20)\d{2}[a-z]?\)|et al\.|\bdoi:|\bpp?\.\s*\d+|\bvol\.\s*\d+', re.I)
CITE_YEAR = re.compile(r'\((?:19|20)\d{2}[a-z]?\)')
FILLER = {'the', 'a', 'an', 'of', 'and', 'or', 'its', 'this', 'these', 'those', 'new',
          'novel', 'putative', 'tentative', 'associated', 'related', 'like', 'with', 'by'}
VIRUS_TAIL = re.compile(r'\b(?:virus|viroid|satellite)\b', re.I)
NAME_CTX = re.compile(r'([A-Za-z][A-Za-z\-\']{1,22}(?:\s+[a-z][A-Za-z\-\']{1,22}){0,5})\s+'
                      r'(?:virus|viroid)\b', re.I)


def build_dict() -> dict:
    """小写病毒名 → 标准名。"""
    d = {}
    for r in json.loads(BATCH.read_text(encoding='utf-8')):
        n = (r.get('common') or '').strip()
        if n:
            d[n.lower()] = n
    return d


def candidates(text: str, names: dict, limit_per_page: int = 6) -> list:
    """从 "… virus" 前的完整短语反查病毒名。

    关键收紧：**只认整短语匹配**，最多允许剥掉开头的 the/a/of/associated 这类虚词，
    否则 "Tomato yellow mosaic virus" 会被截成 "yellow mosaic virus" 命中另一个物种。
    """
    found = {}
    for m in NAME_CTX.finditer(text):
        words = m.group(1).strip().split()
        for drop in range(0, 3):
            ws = words[drop:]
            if not ws:
                break
            cand = ' '.join(ws).lower() + ' virus'
            hit = names.get(cand)
            if hit:
                found[hit] = found.get(hit, 0) + 1
                break
            if words[drop].lower() not in FILLER:      # 去掉的是实词就不再往下剥
                break
    for m in re.finditer(r'([A-Za-z][A-Za-z\-\']{1,22}(?:\s+[a-z][A-Za-z\-\']{1,22}){0,5})'
                         r'\s+(betasatellite|alphasatellite|deltasatellite)\b', text, re.I):
        cand = ' '.join(m.group(1).split()).lower() + ' ' + m.group(2).lower()
        hit = names.get(cand) or names.get(cand.replace(m.group(2).lower(), 'satellite'))
        if hit:
            found[hit] = found.get(hit, 0) + 1
    return [k for k, _c in sorted(found.items(), key=lambda x: -x[1])][:limit_per_page]


NEG_SENT = re.compile(
    r'\b(?:not known|not clear|unknown whether|no symptoms|no symptom|'
    r'failed to (?:develop|induce|show|produce)|did not (?:develop|show|induce|produce)|'
    r'without symptoms|asymptomatic|symptomless|neither|in the absence of symptom)\b', re.I)


def page_sentences(text: str, names: list, cap: int = 4) -> list:
    """只取「病毒名出现处 ±450 字」窗口里的句子——名字必须在同一上下文里。

    这是本地 PDF 通道的立身之本：句子的页码 + 同段点名，二者缺一不可。
    """
    text = WS.sub(' ', text)
    text = re.sub(r'(\w)-\s+(\w)', r'\1\2', text)      # PDF 行尾断词：mo- saic → mosaic
    out, seen, win = [], set(), []
    for nm in names:
        # 名字里的空格可能是连字符、换行、软连字符——一律放宽
        pat = r'\b' + r'[\s\-\u2010\u2011\u2013]+'.join(
            re.escape(w) for w in nm.split()) + r'\b'
        for m in re.finditer(pat, text, re.I):
            win.append((max(0, m.start() - 450), m.end() + 450))
    if not win:
        return []
    win.sort()
    merged = [list(win[0])]
    for a, b in win[1:]:
        if a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    for a, b in merged:
        seg = text[a:b]
        for raw in SENT_SPLIT.split(seg):
            s = WS.sub(' ', raw).strip()
            if not (MIN_LEN <= len(s) <= MAX_LEN):
                continue
            if F.JUNK.search(s) or '|' in s or '\t' in s or CITE.search(s):
                continue
            if len(CAP_WORD.findall(s)) >= 8:      # 参考文献/页眉
                continue
            if NEG_SENT.search(s):                 # 「未出现症状/未能诱发」类否定句
                continue
            core = H._strip_name(s, names).lower()
            if core.count('virus') >= 2:           # 罗列句
                continue
            if not any(w in core for w in SPECIFIC_SYM):
                continue
            if not re.search(r'virus|viroid|disease|infect|symptom|strain\b|isolate', core):
                continue
            sc = score_caption(core)
            if not (sc['part'] >= 1 and sc['hard_neg'] == 0 and sc['soft_neg'] <= 1):
                continue
            k = ' '.join(re.findall(r'[a-z0-9]+', s.lower())[:10])
            if k in seen:
                continue
            seen.add(k)
            out.append(s)
            if len(out) >= cap:
                break
    return out


def process(pdf: Path, names_file: str, max_per_virus: int = 6) -> list:
    """单篇 PDF：返回 [{virus, pdf, page, sentence}]。"""
    try:
        import fitz
    except Exception:
        return []
    try:
        names = json.loads(Path(names_file).read_text(encoding='utf-8'))
    except Exception:
        return []
    rows = []
    try:
        doc = fitz.open(pdf)
    except Exception:
        return []
    per_virus = {}
    for pno in range(min(doc.page_count, 60)):
        try:
            txt = doc[pno].get_text()
        except Exception:
            continue
        if len(txt) < 400:
            continue
        if len(CITE_YEAR.findall(txt)) >= 8:      # 参考文献页
            continue
        hits = candidates(txt, names)
        if not hits:
            continue
        for v in hits:
            if per_virus.get(v, 0) >= max_per_virus:
                continue
            # 同一页出现多个病毒时，句子必须点名目标病毒的实词，防止张冠李戴
            key_toks = [w for w in re.split(r'[^A-Za-z]+', v.lower())
                        if len(w) >= 5 and w not in (
                            'virus', 'viroid', 'satellite', 'mosaic', 'leaf', 'leaves',
                            'yellow', 'mottle', 'curl', 'necro', 'stunt', 'streak',
                            'associated', 'betasatellite', 'alphasatellite')]
            for s in page_sentences(txt, [v], cap=2):
                if len(hits) > 1 and key_toks and not any(k in s.lower() for k in key_toks):
                    continue
                rows.append({'virus': v, 'pdf': pdf.name, 'page': pno + 1,
                             'sentence': s, 'via': 'local_pdf',
                             'verified': True,
                             'file_path': str(pdf)})
                per_virus[v] = per_virus.get(v, 0) + 1
    doc.close()
    return rows


def _worker(args):
    pdf, names_file, max_per = args
    try:
        return process(Path(pdf), names_file, max_per)
    except Exception:
        return []


def run(workers: int = 8, resume: bool = False, limit: int = 0) -> dict:
    DEST.mkdir(parents=True, exist_ok=True)
    names_file = DEST / 'name_dict.json'
    names_file.write_text(json.dumps(build_dict(), ensure_ascii=False), encoding='utf-8')
    out = DEST / 'local_symptoms.jsonl'
    done = set()
    if resume and out.exists():
        for r in load_jsonl(out):
            if isinstance(r, dict) and r.get('pdf'):
                done.add(r['pdf'])
    pdfs = sorted(PDF_DIR.glob('*.pdf'))
    if limit:
        pdfs = pdfs[:limit]
    pdfs = [p for p in pdfs if p.name not in done]
    print('本地 PDF 症状抽取：待处理 %d 篇，workers=%d' % (len(pdfs), workers), flush=True)
    t0 = time.time()
    n_sent = 0
    vir = set()
    jobs = [(str(p), str(names_file), 6) for p in pdfs]
    if workers > 1:
        pool = Pool(workers)
        it = pool.imap(_worker, jobs, chunksize=8)
    else:
        it = map(_worker, jobs)
    for i, rows in enumerate(it, 1):
        for r in rows:
            append_jsonl(out, r)
            n_sent += 1
            vir.add(r['virus'])
        if i % 100 == 0:
            el = time.time() - t0
            print('  [%d/%d] 句=%d 病毒=%d %.0fs (%.2fs/篇)'
                  % (i, len(pdfs), n_sent, len(vir), el, el / i), flush=True)
    if workers > 1:
        pool.close()
        pool.join()
    st = {'pdfs': len(pdfs), 'sentences': n_sent, 'viruses': len(vir),
          'seconds': round(time.time() - t0, 1),
          'updated': datetime.now().isoformat(timespec='seconds')}
    (DEST / 'summary.json').write_text(json.dumps(st, ensure_ascii=False, indent=1),
                                       encoding='utf-8')
    print(json.dumps(st, ensure_ascii=False, indent=1))
    return st


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()
    run(a.workers, a.resume, a.limit)

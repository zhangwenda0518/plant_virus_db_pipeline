# External retrieval baselines (yun280, 2026-11-22/23)

Machine: yun280 (`iyun280`), 2× Intel Xeon E5-2696 v4, 88 logical cores, 503 GB RAM,
no GPU. Shared host; every Python process ran with `OMP_NUM_THREADS=16`.

Environment: `~/pvrag_venv`, Python 3.12, torch 2.15.0+cpu, sentence-transformers 3.4.1,
transformers 4.57.6, huggingface_hub 0.36.2, numpy 2.5.5.

Eval set: `eval_dataset_v1.jsonl`, 596 questions (184 CountryRegs / 128 DPV / 144 ICTV / 140 Papers).
Hit rule: `(source, title, section)` of a retrieved passage equals any anchor triple.
Metrics: R@10 (any anchor in top-10), MRR@10, per-source recall — identical to
`eval_hybrid.py`; the scoring helper was verified to reproduce
`retrieval_hybrid_k10.json`'s `bm25_raw` row exactly (0.8473 / 0.7382, identical details).

## Results

| system | R@10 | MRR | CountryRegs | DPV | ICTV | Papers |
|---|---|---|---|---|---|---|
| BM25 raw (existing reference) | 0.8473 | 0.7382 | 0.8315 | 0.7109 | 0.8611 | 0.9786 |
| BM25 + MiniLM rerank (existing reference) | 0.9060 | 0.7788 | 0.8043 | 0.9062 | 0.9583 | 0.9857 |
| **bge-m3 dense, doc-cap 2** | **0.9128** | **0.8100** | 0.9457 | 0.8906 | 0.8333 | 0.9714 |
| bge-m3 dense, raw top-10 | 0.9211 | 0.8120 | 0.9348 | 0.9141 | 0.8611 | 0.9714 |
| HyDE (DeepSeek → bge-m3), doc-cap 2 | 0.8356 | 0.6409 | 0.9130 | 0.8203 | 0.7361 | 0.8500 |
| HyDE, raw top-10 | 0.8406 | 0.6423 | 0.8750 | 0.8438 | 0.7847 | 0.8500 |
| **BM25 top-50 + bge-reranker-v2-m3** | **0.9346** | **0.8380** | 0.8859 | 0.9297 | 0.9722 | 0.9643 |

`doc-cap 2` = max 2 passages per (source, title), matching the existing
`dense_raw`/`bm25_raw` harness. The raw rows are un-capped cosine top-10.

Artifacts (same schema as `retrieval_hybrid_k10.json`):
`retrieval_bgem3_k10.json` (2 systems: `bgem3_dense`, `bgem3_dense_nocap`),
`retrieval_bgem3_rr_k10.json` (1 system: `bm25_bgem3_rr`),
`retrieval_hyde_k10.json` (2 systems: `hyde`, `hyde_nocap`).

## Corpus note (important)

The brief says 133,661 passages. That is `retriever.py`'s chunk count
(`PlantVirusKnowledgeBase().load_all()` -> 49,087 docs / 133,661 passages).
The sqlite `passages` table that the anchor `rowid`s point at has **130,454** rows.
The dense index was built over all 130,454 sqlite rows (same corpus/rowids as
`kb_vec.sqlite`); BM25/rerank use `retriever.py`'s 133,661 chunks, exactly as the
existing BM25/rerank evaluation does. Both are scored against the same anchors.

## Baseline 1 — bge-m3 dense

Model: `BAAI/bge-m3`, fp32, `pytorch_model.bin`
sha256 `b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38`
(this equals the HF LFS blob name, i.e. the ModelScope copy is byte-identical to HF).

Index build (`eval_bge_build_index.py`, new file; mirrors
`build_vector_index.py`: prefix `"{title} — {section}"` <=256 chars, text <=2000 chars,
mean-pooled normalized embeddings stored fp16 in sqlite):

```bash
# run twice, one process per shard (each OMP_NUM_THREADS=16); resume-safe
OMP_NUM_THREADS=16 ~/pvrag_venv/bin/python -u eval_bge_build_index.py \
  --model /tmp/pvrag_models/bge-m3 --batch 32 --shard 0 --shards 2
OMP_NUM_THREADS=16 ~/pvrag_venv/bin/python -u eval_bge_build_index.py \
  --model /tmp/pvrag_models/bge-m3 --batch 32 --shard 1 --shards 2
```

- Index: `~/pvrag_baselines/bgem3_vec.sqlite`, 130,454 vectors, dim 1024, fp16.
- `max_seq_length=1024`: sampled corpus token lengths p50=304, p95=515, p99=560, max=963,
  so 1024 covers 100%. Length-bucketed batches (sorted by token length) to remove padding waste.
- Wall time: first single-process phase 17:14–19:10 embedded 55,680 short passages;
  after switching to 2 shards, 19:11–02:32 embedded the remaining 74,774
  (encode timers 428.9 / 429.2 min each, plus ~10 min cold startup per shard).
  Total ≈ 9 h 20 min wall. Sustained ~570–600 tok/s per process
  (~1.2 k tok/s combined) on the long-text remainder; 16 threads/process.
- Naive attempt with `max_seq_length=4096` and batch 16 was killed after 2 min with
  0 commits (padding to 4 k tokens on Xeon E5 v4 is ~10× too slow).

Query scoring (`eval_bge_dense_eval.py`): 596 raw questions, no instruction prefix,
cosine top-100 then doc-cap 2 -> top-10. Query encode 36.3 s (model on local disk);
matrix load 0.53 GB fp32; SQLite scan is disk-bound on the shared volume.

```bash
OMP_NUM_THREADS=16 ~/pvrag_venv/bin/python -u eval_bge_dense_eval.py \
  --questions ../eval_dataset_v1.jsonl --model /tmp/pvrag_models/bge-m3 \
  --out ../out/retrieval_bgem3_k10.json
```

## Baseline 2 — bge-reranker-v2-m3

Model: `BAAI/bge-reranker-v2-m3`, `model.safetensors`
sha256 `d9e3e081faff1eefb84019509b2f5558fd74c1a05a2c7db22f74174fcedb5286`.

Candidates: `eval_bge_bm25_cands.py` caches
`PlantVirusKnowledgeBase().search(q, top_k=50, per_doc_limit=50)` for all 596 questions
(201.7 s). Sanity check on those 50-deep candidates: BM25 cap-2 top-10 = 0.8440 / 0.7317
(vs 0.8473 / 0.7382 in the reference, which used depth 100; the small delta is the
candidate-depth difference).

Rerank (`eval_bge_rerank_eval.py`): CrossEncoder, `max_length=512`, batch 32,
pairs length-sorted per query (padding reduction), 50 candidates -> top-10.
29,800 pairs; model load 14.3 s; inference 172 min (0.06 q/s, ~2.9 h).

```bash
OMP_NUM_THREADS=16 ~/pvrag_venv/bin/python -u eval_bge_bm25_cands.py \
  --questions ../eval_dataset_v1.jsonl --out ../cands/bm25_top50.jsonl

OMP_NUM_THREADS=16 ~/pvrag_venv/bin/python -u eval_bge_rerank_eval.py \
  --cands ../cands/bm25_top50.jsonl --model /tmp/pvrag_models/bge-reranker-v2-m3 \
  --max-length 512 --batch 32 --out ../out/retrieval_bgem3_rr_k10.json
```

## Baseline 3 — HyDE (optional; negative result)

`eval_bge_hyde.py`: DeepSeek (`deepseek-chat`, `AI_API_URL` from
`6.knowledge_rag/.env`) writes one 3–6 sentence hypothetical reference passage per
question, temperature 0, 8 workers. 596/596 succeeded in 194 s (3.0 q/s), 0 errors.
The hypothetical answer replaces the query for bge-m3 dense retrieval (same index,
same top-100 -> doc-cap 2 -> top-10). Query encode 165.4 s (HyDE texts are longer).

```bash
OMP_NUM_THREADS=16 ~/pvrag_venv/bin/python -u eval_bge_hyde.py \
  --questions ../eval_dataset_v1.jsonl --out ../hyde_questions.jsonl

OMP_NUM_THREADS=16 ~/pvrag_venv/bin/python -u eval_bge_dense_eval.py \
  --questions ../hyde_questions.jsonl --model /tmp/pvrag_models/bge-m3 \
  --tag hyde --out ../out/retrieval_hyde_k10.json
```

HyDE is clearly worse than the raw question here (0.8356 vs 0.9128): DeepSeek's
generic passages drift away from the terse source passages (especially ICTV, 0.736
vs 0.833), so the generated text is not a good query surrogate for this corpus.

## Pitfalls / deviations

1. **133,661 vs 130,454** — see corpus note. Dense uses sqlite (anchor rowids), BM25/rerank use retriever chunks.
2. **hf-mirror streaming stalls** — `huggingface_hub.snapshot_download` for bge-m3
   froze at 67 MB (twice, ~25 KB/s). Direct `curl -C -` from
   `hf-mirror.com` also stalled on bge-m3 weights (~160 KB/s). ModelScope
   (`modelscope.cn`) served the same files at 14–17 MB/s. The downloaded bge-m3
   sha256 equals HF's LFS oid, so the weights are identical.
3. **Shared-volume I/O collapse** — under other tenants' load
   `/media/desk16` dropped to 56–160 KB/s per process (iostat: 100% util,
   ~150 ms await), making a 2.3 GB model load take hours. Models were staged to
   the local `/tmp` disk (`/dev/sda2`, 780 GB free, 427 MB/s write) for the
   inference runs and deleted afterwards. Nothing large is left in `/tmp`.
4. **Index sharding** — two processes × 16 threads, disjoint `rowid % 2` shards,
   same SQLite sidecar (`WAL`, `busy_timeout=180s`). No lock errors. Each shard
   re-reads the 189 MB KB sqlite at start (I/O-bound, ~3 min under contention).
5. **Model reload cost** — every fresh Python process re-reads torch/transformers
   from the venv on the slow volume; startup ranged from seconds (cached) to
   ~10 min. Long runs were launched under `tmux` to survive SSH timeouts.
6. New files only: scripts are all `eval_bge_*` under `6.knowledge_rag/eval/`;
   no existing repository file was modified. Remote workdir:
   `~/pvrag_baselines/{scripts,cands,out,logs,models}`, index `bgem3_vec.sqlite`.

## Reproduction key files

- `eval_bge_build_index.py` — fp16 index, resumable, `--shard/--shards`, length bucketing
- `eval_bge_dense_eval.py` — cosine top-10 scoring (`--tag`, `--limit`, `--model`)
- `eval_bge_bm25_cands.py` — BM25 top-50 cache
- `eval_bge_rerank_eval.py` — CrossEncoder rerank
- `eval_bge_hyde.py` — DeepSeek hypothetical answers
- `eval_bge_common.py` — hit rule / doc-cap / summary writer (verified against the reference)
- `eval_bge_fetch_modelscope.sh`, `eval_bge_download_model.sh`, `eval_bge_prefetch.py` — model staging
- `eval_bge_token_stats.py`, `eval_bge_bench_batch.py` — token-length/throughput diagnostics

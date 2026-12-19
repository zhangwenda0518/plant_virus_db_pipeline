# 参考 Agentic_RAG 的知识库改进（2026-10-24）

参考对象：<https://github.com/Anorlx/Agentic_RAG>（SuperAgentic_RAG，水稻农业多源证据
Agentic RAG）。本轮不照搬其技术栈（LangGraph / Milvus / BGE-M3），只提取**机制**，
落到本项目现有的两条检索链路上：

- **系统一（线上，:5002）** `api_server.py` + `retriever.py`：纯内存 BM25 段落检索，
  ICTV + DPV + ViroidDB + 文献摘要 + 抗病毒化合物。
- **系统二（全栈，pv_rag/）** Qdrant + PostgreSQL + BM25S + Qwen3 embedding/reranker，
  已具备 dense+sparse+RRF+rerank，与参考项目同级。

---

## 1. 结论

参考项目真正值得抄的不是它的模型或向量库，而是四件事：

1. **先判路由再检索**（direct / KB / web / 双源）；
2. **先评证据再生成**，并且只允许**一次**有界纠错（Step-back / HyDE），证据不够就拒答；
3. **父子块上下文补全**，检索命中的小块能拿到所属章节；
4. **路由准确率、Recall@K、MRR、nDCG、引用忠实度、拒答准确率**作为一等指标。

前三条我们在改前都没有（或只有形同虚设的实现），第四条我们只有后半段。
本轮把 1、2、4 全部落地，第 3 条在线上系统用「章节标题随段落入库」的零成本方案实现；
真正的 L1/L2/L3 父子块需要重建 19 万条 chunk 的索引，列在路线图里。

---

## 2. 差距对照

| 能力 | Agentic_RAG | 我们（改前） | 我们（改后） |
|---|---|---|---|
| 路由 | Supervisor 四路（direct/KB/web/双源） | 分类器只用来**打标签**，`/query` 仍走完整检索+生成；PLANNING prompt 永不生效 | `/query` 走 `PvRouter`：META 零检索零 LLM，PLANNING prompt 生效，响应回传 `route` |
| 证据评分 | 结构化 grader：relevance / answerability / ambiguity / missing / next_action | 无。只有生成**之后**的 gap detector（多一次生成） | 生成**前**评分，输出 answer / rewrite / refuse |
| 纠错 | 有界一次 Step-back 或 HyDE，再不足则澄清/拒答 | 无（multi-hop 在生成后补救） | `EvidenceLoop`：至多一次重写，重检后复评，仍不足则空片段→结构化拒答 |
| 父子块 | L3 召回 + 父块/根块补全 | 平铺 1500/300 chunk；线上平铺 ~1100 字符段落 | 线上：段落携带 `Section:`；pv_rag：L1/L2 父子块 + auto-merging（代码就绪，待重建索引） |
| 排序融合 | dense+sparse+RRF+rerank | ✅ 已有（Qwen3 + bm25s + RRF + reranker） | 同上，另修了结构化记录被错误合并的缺陷 |
| 拒答 | 一等公民 | prompt 里有，但结构化记录/弱证据时会硬答 | 证据评分 + 覆盖率闸门 + 空片段构造性拒答 |
| 指标 | 路由准确率、Recall@K、MRR、nDCG、引用忠实度、拒答准确率 | 只有结构性指标 + judge；无检索/路由指标 | 新增 `retrieval_metrics.py`，eval 报告新增 routing/retrieval 两段 |
| 多源工具 | 网页（Tavily）补充时效信息 | 无 | `structured` 路由：宿主/介体/科属精确查询走 `pv_records`，结果交给同一 generator |

---

## 3. 本轮已落地

### 3.1 P0：结构化记录在检索/引用里全部塌缩成同一个 `doc_id=-1`

`pv_records` 的 payload 只有 `record_id`、没有 `doc_id`，而检索器统一读
`payload.get("doc_id", -1)`。后果是三重的：

- `_cap_per_doc` 把**全部 ~2.9K 条结构化记录当成同一篇文档**，整个语料最多只放行 3 个
  记录片段进候选池；
- `_enrich_citations` 按 `doc_id` 去重，**所有记录只剩 1 条引用**；
- 用 `-1` 去查 `pv_documents` 查不到任何东西，结构化引用没有标题、没有来源。

修法：记录走独立的负数命名空间 `doc_id = -record_id`（`pv_documents.id` 恒为正，不冲突），
并把真实 `record_id` 一并带到 `RetrievedChunk` / `Citation`，引用富化时分别查
`pv_documents` 与 `pv_records`。

- `pv_rag/src/neblab_rag/rag/retriever.py:56` `_group_key`
- `pv_rag/src/neblab_rag/rag/retriever.py:231` `_to_retrieved_chunk`
- `pv_rag/src/plant_virus_rag/api/routes/query.py` `_enrich_citations`
- 回归测试：`tests/unit/rag/test_record_identity.py`（5 条）

### 3.2 路由真正接进 API

改前 `api/routes/query.py` 里 `classify()` 的结果只写进响应的 `task_type` 字段：
META 问题照样检索 + 生成，PLANNING 永远走 QA prompt（generator 的 task type 从未被设置）。

现在 `/query` 与 `/query/stream` 都经过 `PvRouter`：

- META → 系统信息模板，**0 次检索、0 次 LLM**；
- QA / PLANNING → 设置 generator 的任务类型后再走管线；
- 响应新增 `route` 与 `rewritten_query`，便于前端/评测区分实际路径。

- `pv_rag/src/plant_virus_rag/rag/router.py:72` `answer_detailed`
- `pv_rag/src/plant_virus_rag/api/routes/query.py:224` `POST /query`
- 测试：`tests/unit/pv_rag/test_pv_query_route.py`（含 META 短路用例）

### 3.3 证据评分 + 有界纠错环（参考项目的核心）

新链路：

```
retrieve → grade_evidence → answer
                          ↘ rewrite(step_back | hyde) → retrieve → merge → grade → answer/refuse
```

- grader 输出结构化 JSON：`relevance / answerability / ambiguity / missing /
  next_action / rewrite_strategy / rewritten_query / reason`；
- 最多 **1 次**重写，只有「有相关信号但证据不足」才重写；
- 最终判定 refuse 时返回**空片段**，由 generator 已有的空上下文分支输出拒答模板 ——
  拒答是结构性保证，不靠 prompt 自觉；
- grader 自身失败时返回 `None`，管线退回旧行为（不能因为校验器挂了就把服务变成拒答机器）。

**默认关闭**：`PV_EVIDENCE_LOOP=1` 或评测时 `--evidence-loop`。开启后每次问答多 1~2 次
LLM 调用（DeepSeek 推理模型下 p50 会明显变长），必须在评测集上确认
`expected_no_refused` 与 `citation_supported_rate` 有净收益后再上生产。

- `pv_rag/src/neblab_rag/rag/evidence_grader.py`
- `pv_rag/src/neblab_rag/rag/correction.py`
- `pv_rag/src/plant_virus_rag/rag/pipeline.py:33` 开关
- 测试：`tests/unit/rag/test_correction.py`（7 条，含拒答/重写/降级）

### 3.4 检索与路由指标

新增纯函数指标，并接入 eval 报告：

- `recall_at_k` / `mrr` / `ndcg_at_k` / `route_accuracy` / `retrieval_summary`
  （`neblab_rag/eval/retrieval_metrics.py`）；
- `EvalCase` 新增可选标签 `relevant_doc_ids`（论文为正 id，结构化记录为 `-record_id`）
  与 `expected_task_type`；
- `CaseResult` 记录 `route`、`retrieved_doc_ids`，`AggregateMetrics` 汇总 `route_accuracy`、
  `recall_at_k`、`mrr`、`ndcg_at_k`；
- **未标注 ≠ 0 分**：`n_routed == 0` / `n_retrieval_labelled == 0` 时报告打印
  “not measured”，不会把 0.0 当成绩。

用法：给题集补上两类标签，然后

```bash
cd src/knowledge/rag/pv_rag
python -m plant_virus_rag.eval --questions evals/questions.json \
  --label agentic-a --judge --evidence-loop
```

### 3.5 线上系统：META 路由（0 LLM）

`数据库有多少病毒`、`How many virus species are in the database?`、`你是谁` 这类问题
改前会检索 + 生成 —— 生成模型数不了语料，只能编。

现在 `classify_meta_query()` 命中后直接用 `kb.stats()` 的实时统计回答，并返回
`route: "meta"`。统计结果缓存在 KB 对象上，`/stats` 也不再每次遍历上万篇文档。

判定刻意收紧：单独的「多少」不够，必须同时出现语料/系统名词或可数名词
（病毒/文献/论文/记录/条目/物种/科/属），避免把「TMV 基因组有多少个 ORF」这类内容问题
误判成统计问题。

- `retriever.py:131` `classify_meta_query`
- `retriever.py:160` `format_kb_stats`
- `api_server.py:173` META 分支

### 3.6 线上系统：段落携带章节标题（父子块的低成本替身）

ICTV/DPV 报告有清晰的 markdown 标题（`## Host Range`、`### Transmission by Vectors`）。
改前段落切分完全丢弃标题，LLM 看到的是 8 段无出处的 1100 字符文本 ——
“Transmitted by Bemisia tabaci” 出自 *Host Range* 还是 *Ecology and Control*，无法判断。

现在 `_split_passages_with_sections()` 让**每个标题强制开新段**，段落保留 `section`；
片段头变成 `[2] [DPV] Tomato yellow leaf curl virus — Section: Transmission by Vectors`，
`/search` 响应也带 `section`。

实测真实语料（本地无文献库，10,245 docs）：60,651 passages，加载 10.1s，峰值 373MB，
单次检索 0.23s —— 相比改前段落数约 +20%，在服务器可接受范围内。

- `retriever.py:230` `_split_passages_with_sections`
- `api_server.py` `_frag_header`

### 3.7 线上系统：证据覆盖率闸门 + 引用校验

- `evidence_strength()` 计算查询实词在 top-5 片段中的覆盖率（`coverage`）；低于 0.34
  视为 `weak`。weak **不阻断**生成，而是往 system prompt 注入一条明确的拒答指令，
  同时在响应里返回 `evidence`，供前端/网关判断可信度。
- 英文/中文拒答模板都写明，避免模型在弱证据下用相邻事实硬答。
- 回答生成后校验 `[N]` 是否落在实际片段范围内：`citation_valid` / `invalid_citations`。

纯 CJK 且无 zh→en 映射的查询无法计算覆盖率，返回 `coverage: null`（未知 ≠ 弱证据）。

- `retriever.py:185` `evidence_strength`
- `api_server.py:205`、`api_server.py:279`

### 3.9 L1/L2 父子块 + auto-merging（代码已就绪，需迁移 + 重建索引）

补齐参考项目的层级检索：L2 子块是检索单元（1500/300），L1 父块是**按 markdown 标题
边界**切出的上下文窗口（默认 2400/400）。同一父块命中 ≥2 个子块时，检索器用父块文本
替换这些兄弟片段，只保留排名最高者的 `chunk_id`/`doc_id`/`score`（引用不丢），并记录
`merged_children`。

实现位置：

- `neblab_rag/rag/chunker.py:chunk_hierarchy` — L1/L2 切分；标题强制开新父块；子块
  被夹在父块内，绝不跨父块（否则 auto-merging 的归属就不明确）。
- `plant_virus_rag/db/models.py:PvChunkParent` + `PvChunk.parent_id`；
  Alembic `alembic_pv/versions/0002_add_chunk_parents.py`（幂等、向后兼容：`parent_id`
  为 NULL 时行为与平铺完全一致）。
- `plant_virus_rag/db/repositories.py:PvChunkParentRepository`（replace-on-write +
  `get_texts`）。
- `plant_virus_rag/rag/indexer.py` — `hierarchical=True` 时先写父块再写子块，payload
  带 `parent_id` / `section`；切回平铺会自动清理旧父块。
- `neblab_rag/rag/retriever.py:_auto_merge` — 注入式 `parent_loader`（neblab 层不
  import Postgres），loader 失败/父块缺失时原样返回；阈值
  `PV_PARENT_MERGE_MIN`（默认 2）。
- `plant_virus_rag/rag/pipeline.py` — 默认注入 DB loader，平铺索引下不会触发任何查询。

**启用步骤（运维动作，会重写 19.3 万条 chunk）**：

```bash
cd src/knowledge/rag/pv_rag
alembic -c alembic_pv/alembic.ini upgrade head     # 0002: pv_chunk_parents + parent_id
pv-ingest reset-status --yes                       # 只重置状态，不删数据
pv-ingest index --commit-every 200 --hierarchical  # ~2.5h + ¥20-40（embedding）
pv-ingest bm25-rebuild                             # 子块数变化，缓存自动对账
```

代码本身不依赖这次重建：未重建时 payload 无 `parent_id`，auto-merging 直接跳过。

### 3.10 结构化库工具路由（已实现）

参考项目把时效性问题路由到网页搜索；本项目更有价值的是自己的结构化表。新增
`plant_virus_rag/rag/structured_router.py`，在 META 之后、向量检索之前插入
`structured` 路由：

| 查询 | intent | SQL |
|---|---|---|
| 哪些病毒由烟粉虱传播 / which viruses are transmitted by whitefly | vector | `vector ILIKE` OR `transmission ILIKE` |
| 哪些病毒感染番茄 / which viruses infect tomato | host | `CAST(host_species AS TEXT) ILIKE` |
| Geminiviridae 科有哪些病毒 / viruses in family Geminiviridae | family | `CAST(taxonomy AS TEXT) ILIKE` |
| Potyvirus 属有哪些病毒 | genus | 同上 |

- 检测是**规则 + 双重门槛**：分类阶元必须带 `-viridae`/`-virus` 且出现 members 线索；
  宿主/介体必须同时出现"列表/数量"意图。这样 `Is TYLCV transmitted by whitefly?`
  这类是非问句不会被列表答案劫持（有回归测试）。
- 查询结果转成与向量检索相同的 `RetrievedChunk`（`doc_id = -record_id`），交给同一个
  generator 生成带 `[N]` 引用的回答；第一条片段带 `共 N 条匹配，展示 M 条`，让模型不必
  从截断列表里猜总数。
- 精确查询为空时**回退到向量检索**——"没查到"不等于"语料里没有"。
- 顺带修掉 `task_classifier` 两个过宽的 META 规则：`哪些(主题|病毒|…)` 和
  `which/what viruses` 会把 `哪些病毒感染番茄`、`which viruses infect tomato` 判成
  语料统计问题，既让 META 模板抢答，也挡住了结构化路由。现在统计类问题必须出现
  数据库/语料名词。

### 3.11 顺带修掉 6 个过期测试

改动前的测试基线是 `173 passed, 6 failed`，6 个失败全部是断言漂移，不是代码 bug：
`top_k` 默认值从 7 改为 12、chunk 格式改为带标签的 Fragment 块、oversample 加了 2x、
seed 题集路径 `evals/v1/` 从未存在、rewriter 新增 `expand` 跳。已逐条对齐到当前实现。

现状：

```
src/knowledge/rag/pv_rag  245 passed, 2 skipped
src/knowledge/rag         37 passed
```

### 3.12 线上可观测链路：trace + literature + SSE（2026-10-27）

原先前端只拿到一段答案文本和一个 sources 列表，检索做了什么、证据够不够、
论文元数据都不可见。本轮把内部链路显式化：

- `/query` 与新增的 `/query/stream` 都返回 `trace[]`：
  `received → relevance → retrieval → hits → evidence → generate → reasoning → citations`；
  每步是真实阶段，带 `label / detail / ms`，不做装饰性假步骤。
- `literature[]` 把 Papers 片段拆成卡片字段（`abstract / journal / doi / pmid / virus / host / ref`），
  前端按 `[N]` 引用号跳转；`/search` 的 Papers 结果也带同一结构。
- `/query/stream` 用 SSE 输出 `step | delta | reasoning | done | error`，回答逐字到达；
  `reasoning_content` 单独走 `reasoning` 事件，前端折叠展示。
- Nginx `/knowledge/` 必须 `proxy_buffering off`，否则帧会被缓冲到回答结束。
- 回归：`tests/test_api_server_routes.py` 新增 trace 契约、流式契约、Papers 卡片字段、
  DOI 去重、注入 LLM 的同步/流式生成用例（37 passed）。

### 3.13 结构化工具路由：档案 / 引物 / 结构 / 文献（2026-10-28）

系统一现在会在检索后按问题调用 API v1 网关，真正具备参考项目里“多个工具”的形态：

| 工具 | 端点 | 触发 | 产出 |
|---|---|---|---|
| `search_virus_profile` | `/search?type=virus` | 识别到病毒实体即调用 | 分类/宿主摘要 + 各模块计数 + 深链 |
| `search_primers` | `/primers/catalog` | primer/PCR/qPCR/LAMP/RPA/detection/引物/检测 | 5 对引物（序列、Tm、GC、产物、方法） |
| `search_structures` | `/structures/rvpsd.proteins`、`/structures/uniprot.proteins` | structure/3D/protein/pLDDT/AlphaFold/结构/蛋白 | RVPSD 模型（pLDDT 降序）+ UniProt 覆盖 |
| `search_literature` | `/literature/curated`（回退 `literature.papers`） | 识别到病毒实体即调用 | 最近 6 篇（标题、摘要、期刊、年份、DOI/PMID） |

- 实体识别用 KB 命中的 DPV/ICTV 标题，跳过科级报告（`-viridae/-virinae`）；KB 未命中时
  回退到问题中的 `... virus` 名称或大写缩写。
- 工具结果以 `[N]` 片段进入同一个 prompt；`tool_cards` 单独返回给前端渲染档案/引物/结构卡片；
  Papers 仍走 `literature[]` 卡片。
- `evidence.tool_fragments` 记录工具片段数；KB weak 且工具片段 ≥2 时提升为 strong
  （`boosted_by_tools`），避免“有引物实证却拒答”。
- 失败降级：首个连接失败即停止后续工具，trace 标 warn，答案继续用 KB；
  `PVDB_TOOLS_ENABLED=0` 可关闭，`PVDB_API_URL` 默认直连 `127.0.0.1:5010`（不走 nginx 限流）。
- 实测 CMV：档案 13 primers / 8 structures / 166 papers；引物 119 对取 5 对（qPCR 81–136 bp）；
  结构 136 个 RVPSD 模型（top pLDDT 94.4）；文献 6 篇 2025–2026；trace 12 步 / 385 ms / 4 tools。
- 首页全局检索复用同一条 `/query/stream`：结果底栏 `✦ Ask AI` / `Ctrl+Enter` 在
  下拉内原地渲染 trace、工具卡、文献卡（共享 `src/web/site/lib/agent-search.js`）；无即时
  匹配时也保留 AI 入口。Nginx 对 `/knowledge/query` 与 `/knowledge/query/stream`
  使用精确 `limit_req`（`pvdb_llm` 30 r/min）。
- 回归：新增工具计划、实体抽取、片段编号/卡片合并、工具失败降级、流式工具用例（37 passed）。

---

## 4. 仍需外部条件或后续迭代

### P1 — 执行一次层级重建（代码已就绪）

3.9 的代码路径完整并有单测，但**收益要等生产重建索引**。重建窗口约 2.5 小时、
embedding 费用约 ¥20-40；建议先在评测集上跑
`pv-eval --label hier --hierarchical`，对比 Recall@K / nDCG 与答案质量后再决定是否切换。
回滚很简单：`pv-ingest index --flat` 会把 `parent_id` 清空并恢复平铺行为。

### P2 — 复杂度规划与并行子问题

参考项目会把复杂问题拆成并行子问题分别检索再汇总。当前 `max_rewrites=1` 只做了单路重写。
多角度问题（“检测 + 防控 + 抗性育种”）适合 2-3 路并行检索后 RRF 合并，但会成倍增加
embedding/rerank 调用，建议在证据环稳定后再做。

### P2 — 线上系统接入 dense + reranker

系统一目前只有 BM25。pv_rag 已有完整 hybrid 栈，但部署成本高（Qdrant/Postgres/GPU 依赖）。
折中方案：线上加一个轻量向量索引（如 sqlite-vec / faiss + 小 embedding 模型），
只对 BM25 top-50 做重排，而不是全量向量召回。

### P2 — 查询缓存

- 相同的 `(query, top_k)` 结果缓存（会话级 + 短 TTL），META/FAQ 类问题可省掉重复生成。
- 流式输出已落地：`/query/stream`（SSE）+ 前端 trace/文献卡片，见 3.12。

---

## 5. 验证方式

```bash
# 系统二：单元 + 回归
cd src/knowledge/rag/pv_rag
python -m pytest -q                      # 245 passed, 2 skipped

# 系统一：检索器/路由/证据强度/API 路由
cd src/knowledge/rag
python -m pytest tests -q                # 24 passed

# 带证据环的评测（会产生真实 API 费用）
cd pv_rag
python -m plant_virus_rag.eval --questions evals/questions.json \
  --label agentic-a --judge --evidence-loop

# 层级检索 A/B（先完成 3.9 的迁移 + 重建）
python -m plant_virus_rag.eval --questions evals/questions.json \
  --label hier --hierarchical --judge

# 线上 META 路由（服务重启后）
curl -s -X POST http://127.0.0.1:5002/query \
  -H 'Content-Type: application/json' \
  -d '{"query":"数据库有多少病毒"}' | python -m json.tool
# 预期：route=meta，answer 为实时统计，无 LLM 调用

# 结构化路由（pv_rag，需 Postgres）
curl -s -X POST http://127.0.0.1:8001/query \
  -H 'Content-Type: application/json' \
  -d '{"query":"which viruses infect tomato","top_k":7}' | python -m json.tool
# 预期：route=structured，citations 为 pv_records 记录（record_id 非空）
```

---

## 6. 默认值与风险

| 项 | 默认 | 说明 |
|---|---|---|
| 证据环 | **关闭** | `PV_EVIDENCE_LOOP=1` 开启；会多 1-2 次 LLM 调用 |
| 弱证据阈值 | `coverage < 0.34` | 经验值，建议用评测集调；只影响提示词，不硬拒 |
| 证据环重写次数 | 1 | 与参考项目一致；不开放无界循环 |
| 线上段落数 | +~20% | 标题强制分段导致；实测 60,651 passages / 373MB 峰值 |
| 结构化记录 doc_id | 负数命名空间 | 任何按 `doc_id` 查 `pv_documents` 的新代码都必须先判负 |
| 层级索引 | **关闭**（`--flat`） | 需 `alembic upgrade head` + `index --hierarchical`；未重建时 payload 无 `parent_id`，行为不变 |
| 父块合并阈值 | `PV_PARENT_MERGE_MIN=2` | 同父命中 ≥2 才替换；调高更保守 |
| 结构化路由 | **开启** | 规则严格（列表意图 + 分类阶元/字段线索）；查空自动回退 RAG；`build_pv_router(with_structured=False)` 可关 |

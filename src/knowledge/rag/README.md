# 6. knowledge_rag — 植物病毒知识检索与 RAG 问答

> 两套独立检索系统: 轻量关键词引擎 (retriever.py) + 全栈 RAG 管线 (pv_rag/)。

**Live**: http://39.106.101.94/knowledge/

---

## 架构

### 系统一: 轻量关键词检索引擎

`retriever.py` + `api_server.py` (端口 5002)。纯内存操作, 无外部依赖。

- **数据源**: ICTV (192 个病毒科报告 MD) + DPV (363 个病毒描述 MD) + ViroidDB (57 MB JSON)
- **索引**: v5 BM25 段落级索引 — 文档按空行切分为约 1100 字符的段落, 对全篇正文 (不再只取前 3000 字符) 建立 IDF 加权的 BM25 统计。段落按 markdown 标题强制分段, 每条段落携带所属 `Section` (如 `## Host Range` / `### Transmission by Vectors`), 检索结果与 LLM 片段头都会带上, 避免把不同章节的句子混为一谈
- **路由**: `classify_meta_query()` — `数据库有多少病毒` / `how many virus species` / `你是谁` 这类问题直接由实时统计或身份模板回答 (0 检索 / 0 LLM); 判定要求出现语料/系统名词或可数名词, 不会误吞「TMV 基因组有多少个 ORF」这类内容问题
- **检索**: `search()` — BM25 段落级检索 (长度归一化), 精确物种名命中 +25 / 缩写展开命中 +10; DPV `Acronym:` 行建立缩写→物种索引, 查询里的中文术语经内置 zh→en 映射表展开后再检索; `search_full_text()` — 纯字符串 grep 全文搜索兜底
- **证据强度**: `evidence_strength()` — 查询实词在 top-5 片段中的覆盖率, 低于 0.34 判为弱证据; 弱证据不阻断生成, 而是向 system prompt 注入明确拒答指令, 并在响应中返回 `evidence` 供前端判断
- **引用校验**: 回答中的 `[N]` 必须落在实际片段范围内, 响应返回 `citation_valid` / `invalid_citations`
- **截断限制**: 单文档正文入库上限由环境变量 `KB_DOC_MAX_CHARS` 控制 (默认 60000 字符); 调小会系统性丢失 ICTV/DPV 长文后半部分 (症状/传播/检测段落), 旧版硬编码 12000 时实测 ICTV 正文丢失约 83%
- **结构化提取**: `_clean_text()` 正则提取 Family/Genus/Species/Acronym 字段

### 系统二: 全栈 RAG 管线

`pv_rag/` 子项目 (独立 Uvicorn 部署)。基于 NEBLab RAG 框架。

- **数据库**: PostgreSQL (Alembic 管理 schema: documents/abstracts/chunks 表)
- **向量库**: Qdrant (qdrant-client 操作, 支持本地文件/云集群双模式)
- **检索**: HybridRetriever (embedding 语义搜索 + BM25 + reranker 重排序)
- **路由**: `/query` 经 `PvRouter` — META(0 检索/0 LLM) / 结构化字段查询(宿主/介体/科属) / QA / PLANNING(独立 prompt), 响应回传 `route`
- **有界纠错** (可选): `PV_EVIDENCE_LOOP=1` — 生成前先给证据打分 (relevance/answerability/missing), 不足时最多一次 Step-back/HyDE 重写 + 复评, 仍不足则结构化拒答
- **层级检索** (可选): `pv-ingest index --hierarchical` — L1 父块按 markdown 标题切分 (2400/400), L2 子块 (1500/300) 检索命中后同父 ≥2 条用父块替换 (auto-merging); 需先 `alembic -c alembic_pv/alembic.ini upgrade head`
- **索引管线**: `_index_abstracts.py` — 摘要分块→逐批 embedding→upsert 到 Qdrant (≤200点/批)
- **评估**: 50 题基准 + 诊断脚本 (evals/); 支持路由准确率与 Recall@K/MRR/nDCG (需给题集补 `expected_task_type` / `relevant_doc_ids` 标签)

> 参考 Agentic_RAG 的改造细节、以及尚未落地的 L1/L2/L3 父子块路线图，见
> [AGENTIC_RAG_UPGRADE_20261024.md](AGENTIC_RAG_UPGRADE_20261024.md)。

### 继承关系

```
pv_rag/src/
├── neblab_rag/          # 通用 RAG 基础框架 (可复用库)
└── plant_virus_rag/     # 植物病毒专用层 (import neblab_rag)
```

## 检索升级：BM25 + 交叉编码重排（2026-11-22）

`/query` 与 `/query/stream` 的基础检索升级为 **BM25 top-60 候选 → ms-marco MiniLM 交叉编码器重排 → 每文档 2 段**（`hybrid.py:hybrid_search`），超时预算自动回退纯 BM25，启动时后台预热。
**病毒全景（Virus 360）**：`http://39.106.101.94/virus360/` —— 以病毒为核心的跨模块聚合页。
输入任意病毒名（俗名/缩写/变体），一次聚合 12 个维度：ICTV 分类（含 2023 拉丁名映射）、
curated 寄主范围、宿主关联对、介体三元组、检测引物（种级无则科级回退）、RVPSD/UniProt 结构、
抗病毒化合物、病毒源 siRNA、症状记录（中文）、症状照片、文献、知识库 RAG 问答（带引用）。
API：`/api/v1/virus360/<名称>`（api-gateway，`src/web/api_gateway/virus360.py`）。
v2（审稿轮强化）：双层名称匹配——种级（规范名/2023 拉丁名/分离株后缀/缩写）
驱动计数，共享前缀的姊妹种与卫星分子分桶单独报告，绝不混入种级数字；
每节带 provenance（数据集路径/匹配规则/时间戳）；覆盖率口径统一为记录数。
命名时代问题已实测：TYLCV 在关联数据集中以拉丁名 *Begomovirus coheni* 记录
（132 对寄主关联），按通用名查询会漏——双名匹配使种级引物 0→14、关联 0→132、化合物 12→64（真实总数）。
curated 寄主表确无 TYLCV（PAMiRDB 回退补 2 寄主）；真实缺口会在页面如实标注。
回归测试：`python src/web/api_gateway/test_virus360.py`（17 项断言）。

**输出渲染**：答案为富 markdown——### 结构小节、关键结论加粗、对比必用表格、
KaTeX 公式（本地 /lib/katex/）、Mermaid 流程图（传播循环/工作流，仅按片段关系绘制）、
::taxonomy/::hosts/::countries 指令渲染为分类面包屑与宿主/国家徽章、[n] 引用可点击跳转+悬停预览、
证据覆盖度条、数值表格一键转 ECharts 柱状图、序列块 FASTA 复制/下载、长答案自动目录。
全部库文件本地化于 39.106 Nginx `/lib/`（零外网 CDN）。生成端规则与前端渲染器见 `api_server.py`。

**上线状态**：2026-11-27 生产机升级为 **4 vCPU / 16 GiB / 80 GiB**（轻量应用服务器），
服务仍在 39.106 本地（`knowledge-rag.service` :5002），公共 URL 不变
（`http://39.106.101.94/knowledge/query`）。检索默认走 **BM25 + bge-m3 稠密 RRF**
（`dense_bge.py`，模型 2.2GB + 索引 511MB），ONNX int8 MiniLM 重排保留为回退方案；
yun280 反向隧道已退役。

596 题生产配置实测：**R@10 0.9513 / MRR 0.5361 / 0.93s 每题**
> **2026-12-06 复核**：0.9513 是扩展前（CountryRegs 358）的检索指标，加语料后尚未重跑；端到端正确率/幻觉率若被引用，必须注明是 `deepseek-chat` 同模型自评（`eval/human_validation/annotation_kit.tsv` 人工列全空），不能当作独立验证。

（CountryRegs 0.9674 · DPV 0.9141 · ICTV 0.9236 · Papers 0.9929）。
比 BM25 基线 +10.4 点、比 ONNX 重排 +4.5 点；比文档里 0.9648 的参考值低 1.35 点，
主因是 dense 索引仍建在 130,454 段 / DPV 363 的旧语料上，未覆盖新增 58 条 DPV。
关闭 struct expand/lookup 的对照评测为 0.9312（DPV 0.8828、ICTV 0.8681），
说明这两个开关对 R@10 有正收益，保留。

| 指标（596 题） | 基线 BM25 | ONNX 重排 | **bge-m3 RRF（生产）** |
|---|---:|---:|---:|
| Recall@10 | 0.8473 | 0.9060 | **0.9513** |
| MRR | 0.7382 | 0.7788 | 0.5361 |
| 中文回译检索（200 题） | 0.8350 | 0.9150 | 待测 |

**国家检疫语料扩展（2026-11-27）**：CountryRegs 从 358 份扩到 **926 份 / 149 个国家/地区**。
新增来自 ePing/WTO SPS、EPPO reporting、IPPC 的 **643 条植物病毒相关通知**（642 条成功；
1 条 IPPC 页面持续 500 暂不可得）；其中 59 份 WTO 文档实际是二进制 Word `.doc`
（以 `.asp` 后缀落盘），用 `antiword` 恢复；1 份扫描 PDF 用 `RapidOCR` 补出 3,383 字符。
新增文档当前只进 BM25 腿，bge-m3 稠密索引仍建在旧 13 万段上，待重建。
脚本：`src/knowledge/quarantine_registry/mirror_virus_notifications.py`、`ocr_scanned_pdfs.py`。
上面的 0.9513 是**扩展前**（CountryRegs 358）的评测结果，加语料后尚未重跑 596 题。

多跳题（法规×宿主）仍走 `deep="quota"` 的结构化配额检索（全跳召回 0.50），评测显示 hybrid 对多跳无增益。稠密向量腿（`kb_vec.py`，MiniLM 全库索引）在 CountryRegs 上召回高于 BM25（0.89 vs 0.83），但等权 RRF 融合实测负收益，默认关闭，仅在 `dense_extra=True` 时作为重排候选补充。

环境变量：`KNOWLEDGE_HYBRID_TIMEOUT`（默认 4s）、`KNOWLEDGE_HYBRID_RERANK`（默认 30）、`KB_VEC_DB`（向量索引路径）。详见 `eval/README.md`。

## 数据源

| 数据 | 内容 | 条目数 |
|------|------|--------|
| ICTV 分类报告 | 病毒科/属官方分类学描述 | 192 (实测) |
| DPV 数据库 | 植物病毒详细百科条目 | 363 (实测) |
| ViroidDB | 类病毒综合信息 | 57 MB JSON |
| Papers | PubMed / bioRxiv / Crossref / OpenAlex 摘要 | 36,813 |
| CNKI 中文文献 | 中文题录+摘要；默认只收能映射到植物病毒的记录 | 3,070 / 5,651 |
| Antivirals | 化合物–病毒聚合文档 | 1,670 |
| CountryRegs | 国家检疫法规文件 | 926 |

CNKI 开关：`KB_INCLUDE_CNKI=0` 关闭；`KB_CNKI_SCOPE=all` 改为全量 5,651 条（默认 `mapped`，用 `cnki_species_map.json` 过滤掉动物病毒/泛抗病毒综述）。中文检索走汉字二元组，不依赖 `ZH_TERM_MAP`。

## API 端点 (系统一, :5002)

| 端点 | 方法 | 功能 |
|:-----|:----:|:-----|
| `/query` | POST | 关键词检索 + LLM 生成回答（同步，返回 trace/literature） |
| `/query/stream` | POST | 同一链路的 SSE 流式版本（`step` / `delta` / `reasoning` / `done` / `error`） |
| `/search` | GET | 纯关键词检索 (无 LLM；Papers 结果带 `paper` 结构化字段) |
| `/stats` | GET | 文档统计 |
| `/` | GET | Web UI 页面 |

`/query` 与 `/query/stream` 返回同一组可观测字段：

- `trace[]`：`received → relevance → retrieval → hits → evidence → generate → reasoning → citations`，每步带 `label`、`detail`、`ms`，前端据此渲染思考过程；
- `literature[]`：Papers 命中的文献卡片（`title / abstract / year / journal / doi / pmid / virus / host / ref`）；
- `reasoning`：模型返回的 `reasoning_content`（仅推理模型有，前端折叠展示）；
- `citation_valid` / `invalid_citations`：回答里的 `[N]` 是否落在实际片段范围内。

`/query/stream` 使用 SSE。Nginx 的 `/knowledge/` location 必须关闭代理缓冲
（`proxy_buffering off`），否则浏览器要等整段回答结束后才收到帧。

### 结构化工具（2026-10-28）

`/query` 会按问题自动调用统一 API 网关的四个工具，工具调用与耗时进入 `trace`：

| 工具 | 数据源 | 触发条件 | 返回 |
|:-----|:------|:---------|:-----|
| `search_virus_profile` | `/api/v1/search?type=virus` | 识别到病毒实体时总是调用 | 分类/宿主摘要、ref/seq/primer/structure/paper/photo 计数、深链 |
| `search_primers` | `/api/v1/primers/catalog` | primer / PCR / qPCR / LAMP / RPA / detection / 引物 / 检测 | 5 对引物：Pair_ID、Fwd/Rev、Tm、GC、产物、方法 |
| `search_structures` | `/api/v1/structures/rvpsd.proteins` + `structures/uniprot.proteins` | structure / 3D / protein / pLDDT / AlphaFold / 结构 / 蛋白 | RVPSD 模型（pLDDT 降序）+ UniProt 覆盖 |
| `search_literature` | `/api/v1/literature/curated`（回退 `literature.papers`） | 识别到病毒实体时总是调用 | 最近 6 篇：标题、摘要、期刊、年份、DOI/PMID |

- **实体识别**：优先用 KB 命中的 DPV/ICTV 标题；跳过 `-viridae/-virinae` 科级报告；
  KB 未命中时从问题里抽 `... virus` 名称或大写缩写（CMV/TMV/TYLCV…）。
- **证据提升**：工具片段计入 `evidence.tool_fragments`；KB 覆盖率弱但工具片段 ≥2 时，
  `weak` 改为 `false` 并标记 `boosted_by_tools`，避免有引物/结构实证却触发拒答。
- **降级**：工具服务首个连接失败即停止后续工具，trace 标 `warn`，答案继续走 KB。
- **配置**：
  - `PVDB_API_URL` 默认 `http://127.0.0.1:5010/api/v1`（直连网关，不走 nginx 限流）；
  - `PVDB_TOOLS_ENABLED=0` 关闭全部工具；
  - `PVDB_TOOL_TIMEOUT` 默认 3 秒。
- **前端**：`tool_cards` 渲染病毒档案、引物（序列/Tm/GC/产物）、结构（pLDDT/模型）；
  文献仍走 `literature` 卡片；`[N]` 引用可跳到对应卡片。

### 首页全局检索（2026-10-28）

首页 `src/web/site/index.html` 的即时匹配保留；结果底栏 `✦ Ask AI` 和 `Ctrl/Cmd+Enter`
会在下拉内原地调用 `/knowledge/query/stream`，不再跳转：

- 共享渲染器 `src/web/site/lib/agent-search.{js,css}`：trace/齿轮工具步骤、Markdown 回答、
  档案/引物/结构卡、文献卡、References、引用跳转、复制。
- 无即时匹配时仍保留 `✦ AI 深度回答` 入口；`Back to results` 回到即时结果，
  `Open in Knowledge` 打开完整页。
- 面板打开时隐藏右下角浮动 AI/语言按钮；点击外部或 Esc 取消流式请求。
- Nginx 对 `/knowledge/query` 与 `/knowledge/query/stream` 使用精确 `limit_req`
  （`pvdb_llm` 30 r/min），避免首页入口绕过限流。

## 使用

```bash
# 系统一 (轻量)
python api_server.py        # :5002

# 系统二 (全栈, 需先构建索引)
cd pv_rag/
python scripts/_index_abstracts.py
uvicorn plant_virus_rag.api.main:create_pv_app --factory
```

## 结果

- 系统一: 纯内存倒排索引, 零外部依赖, 启动即用
- 系统二: PostgreSQL+Qdrant, HybridRetriever, 索引约 19.3 万 chunks（约 3.3 万论文）
- 评估题集与方法见 evals/（当前无 ground-truth correctness 指标）

## 部署

- **systemd**: `knowledge-rag.service` (:5002)
- **Nginx**: `/knowledge/` → proxy_pass :5002（`proxy_buffering off`，SSE 需要）
- **SSE 并发**: `/query/stream` 会占用一个 worker 直到回答结束；gunicorn 部署请用
  `--threads` 或 gevent worker，不要用单个 sync worker。
- **工具后端**: `api-gateway.service` (:5010)，knowledge 服务直连；未启动时工具自动降级。
- **向量库**: Qdrant (系统二独立部署)

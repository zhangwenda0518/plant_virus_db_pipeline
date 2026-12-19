# Plant-virus KB evaluation set v1

第一版基于全库语料、由 easy-dataset 生成的问答/评测集。用于检索召回评估、RAG 生成评估和后续微调数据冷启动。

## 文件

| 文件 | 内容 |
|---|---|
| `eval_dataset_v1.jsonl` | 596 条 QA，含问题、答案、思维链、来源锚点 |
| `eval_dataset_v1_clean.jsonl` | 通过忠实性审计的 594 条 QA（附 `audit` 字段） |
| `audit_v1.jsonl` / `audit_summary.json` | 逐题审计结论与汇总 |
| `manifest.json` | 语料 section id → 来源/标题/章节/SQLite rowid |
| `summary.json` | 生成与锚定统计 |
| `retrieval_bm25_k10.json` | BM25 基线逐题结果（596 题） |
| `retrieval_bm25_k10_ps25.json` | BM25 分层子集结果（每来源 25 题） |
| `retrieval_sag2_k10_ps25.json` | SAG2 分层子集结果（每来源 25 题） |
| `multihop_v1.jsonl` / `multihop_manifest.json` | 68 条跨文档多跳题（法规+DPV / 抗性+DPV / 化合物+DPV） |
| `retrieval_multihop_bm25_k10.json` | 多跳集 BM25 结果（双跳覆盖） |
| `retrieval_multihop_sag2_k10.json` | 多跳集 SAG2 结果（双跳覆盖） |
| `retrieval_multihop_sag2_quota_k10.json` | 多跳集 SAG2 + 来源配额结果 |
| `eval_zh_v1.jsonl` | 200 条中文查询（50/来源，保留英文原文与锚点） |
| `eval_zh_backen_v1.jsonl` | 200 条中文查询的英文回译（用于验证翻译后检索） |
| `retrieval_bm25_k10_zh.json` | 中文查询 BM25 结果 |
| `retrieval_bm25_k10_zh_backen.json` | 中文→英文回译 BM25 结果 |
| `e2e_rag_v1.jsonl` / `e2e_rag_summary.json` | 线上 `/knowledge/query` 端到端评测（英文 594） |
| `e2e_rag_v1_zh.jsonl` / `e2e_rag_summary_zh.json` | 线上中文端到端抽样（100） |

## 数据构成

源语料来自 `D:/acdrun/kb_sag2.sqlite`（45,596 文档 / 130,454 段落，全库 FTS5 索引）。按来源分层抽样，每层最多 120 个 section：

| 来源 | section 数 | 生成问题数 |
|---|---:|---:|
| DPV | 120 | 128 |
| ICTV | 120 | 144 |
| CountryRegs | 120 | 184 |
| Papers | 120 | 140 |
| **合计** | **480** | **596** |

- DPV/ICTV 过滤了纯参考文献段落。
- Papers 要求含 `journal:` 且带摘要/宿主/病毒字段。
- CountryRegs 要求含 pest/quarantine/phytosanitary/import/regulated 等词。
- 480/480 个抽样 section 至少被一条 QA 覆盖。

## 生成流程

1. `6.knowledge_rag/sag2_pilot.py --build` 建立全库 SQLite FTS5 索引。
2. `6.knowledge_rag/build_eval_corpus.py` 分层抽样并写出四份 markdown + `manifest.json`。
3. easy-dataset 1.7.3（本地 `D:/acdrun/easy-dataset`，端口 1717）导入四份文件，按 markdown 2500–4000 字符切块，得到 140 chunks。
4. DeepSeek `deepseek-chat` 逐块生成英文问题，再逐题生成答案与思维链。
5. `6.knowledge_rag/easy_dataset_worker.py export` 导出并通过 chunk 内容回溯源 section；同时去掉答案开头的 "Based on the reference content" 模板话术和内部 section id（原始回答仍保留在 easy-dataset 项目中）。分块会把某个 section 的标题切到上一块，导出时用正文片段反查补回该 section（每块最多补 1 个）。
6. `6.knowledge_rag/audit_eval_dataset.py` 用 DeepSeek 做忠实性审计：answerable / supported / complete 三项，通过者写入 clean 文件。

复现命令：

```bash
python 6.knowledge_rag/build_eval_corpus.py
python 6.knowledge_rag/easy_dataset_worker.py all
python 6.knowledge_rag/audit_eval_dataset.py --workers 8
python 6.knowledge_rag/eval_retrieval.py --system bm25 --k 10
python 6.knowledge_rag/eval_retrieval.py --system sag2 --k 10 --per-source 25
python 6.knowledge_rag/build_multihop_eval.py
python 6.knowledge_rag/eval_multihop.py --system bm25 --k 10
python 6.knowledge_rag/eval_multihop.py --system sag2_quota --k 10
python 6.knowledge_rag/build_zh_queries.py --per-source 50
python 6.knowledge_rag/eval_retrieval.py --system bm25 --k 10 \
  --questions 6.knowledge_rag/eval/eval_zh_v1.jsonl
python 6.knowledge_rag/translate_zh_back.py
python 6.knowledge_rag/eval_retrieval.py --system bm25 --k 10 \
  --questions 6.knowledge_rag/eval/eval_zh_backen_v1.jsonl
python 6.knowledge_rag/eval_e2e_rag.py --workers 4 --resume
python 6.knowledge_rag/eval_e2e_rag.py --questions 6.knowledge_rag/eval/eval_zh_v1.jsonl \
  --limit 100 --workers 3
```

easy-dataset 1.7.3 的 `lib/services/questions/index.js` 存在 `primaryGaPair is not defined` 缺陷，非 GA 模式需要把该参数改为 `null` 后重新构建；worker 已按此环境验证。

## 记录格式

```json
{
  "id": "dataset id",
  "question": "英文问题",
  "answer": "基于原文的答案",
  "cot": "思维链",
  "question_label": "Other",
  "chunk_name": "dpv-part-1",
  "source_sections": ["DPV-001", "DPV-002"],
  "anchors": [{"section_id": "DPV-001", "source": "DPV", "title": "...", "section": "..."}],
  "confirmed": false,
  "model": "deepseek-chat"
}
```

一个 chunk 可能覆盖多个 section，因此 `anchors` 可含多条；检索命中任一锚点即算召回。

## 质量审计

`audit_eval_dataset.py` 对 596 条逐题判定 answerable / supported / complete（判官为 deepseek-chat，输入为问题、答案和锚点原文）：

| 指标 | 值 |
|---|---:|
| 审计通过 | **594 / 596（99.66%）** |
| supported=2 / 1 / 0 | 590 / 6 / 0 |
| complete=2 / 1 / 0 | 587 / 9 / 0 |
| 标记问题 | unsupported_detail 5、partial_answer 7、source_missing 2 |

两条 source_missing 是原文只给了通知标题/编号、没有具体名录内容；其余 12 条属于答案细节超出所截取原文或问题要求过细，人工复核时可修正问题措辞。`eval_dataset_v1_clean.jsonl` 保留 594 条通过项。

## 基线结果

BM25（现有 `6.knowledge_rag/retriever.py`，top-10，全 596 题）：

| 指标 | 值 |
|---|---:|
| Recall@10（命中任一锚点） | **0.8406** |
| MRR | **0.7364** |

分来源 Recall@10：

| 来源 | n | Recall@10 |
|---|---:|---:|
| CountryRegs | 184 | 0.8315 |
| DPV | 128 | 0.7031 |
| ICTV | 144 | 0.8472 |
| Papers | 140 | 0.9714 |

### BM25 vs SAG2（同一分层子集，每来源 25 题）

| 系统 | Recall@10 | MRR | CountryRegs | DPV | ICTV | Papers |
|---|---:|---:|---:|---:|---:|---:|
| BM25 | 0.8300 | 0.7828 | 0.80 | 0.68 | 0.92 | 0.92 |
| SAG2 | **0.8800** | **0.8158** | **0.88** | **0.72** | **0.92** | **1.00** |

调参记录：SAG2 原 `fts_top` 直接把含连字符的 token 拼进 FTS5 查询（如 `OsRAV15-OsMYC2`），SQLite 将其解析为列过滤并抛 `no such column`，整条查询被吞掉，Papers 子集召回只有 0.51。改为逐 token 加引号并把连字符拆成空格后恢复到 0.94 以上。`deep_search` 另加了“LLM 全判 <2 分时回退 BM25 前 5 条”的兜底。

## 多跳评测（68 题）

由 `build_multihop_eval.py` 从结构化实体链接自动构造：

- 55 条 `country_dpv`：某国检疫文件列出病毒 V，DPV 的宿主范围包含宿主 H；问题给国家和 H，问病毒。
- 10 条 `resistance_dpv`：文献中有宿主 H 对病毒 V 的抗性声明，DPV 有 V 的宿主范围。
- 3 条 `compound_dpv`：化合物 X 对病毒 V 有活性，DPV 有 V 的基因组类型。

每题保留两个证据段落；评测按“文档级”计算，必须两个证据文档都进 top-10 才算全跳命中。

| 系统 | 全跳 Recall@10 | 任一跳 Recall@10 | 全跳 MRR |
|---|---:|---:|---:|
| BM25 | 0.1324 | 0.5441 | 0.0204 |
| SAG2 | 0.1176 | 0.6912 | 0.0447 |
| **SAG2 + 来源配额** | **0.5000** | **0.8676** | **0.1395** |

配额检索的做法：先把查询里的国家名解析到 CountryRegs 文档、宿主拉丁名解析到 DPV 宿主段落，并优先保留“国家文件里确实列出的 DPV 病毒”；再按 `CountryRegs 3 / DPV 5 / Papers 1 / ICTV 1` 的配额补齐，最后才用 LLM 打分结果填充。相对纯 SAG2，全跳召回从 11.76% 提到 **50.00%**，任一跳从 69.12% 提到 **86.76%**。

SAG2 单独使用时擅长扩展候选，但不会主动保证“两个来源各取一条”；配额层解决的就是这个覆盖问题。生产 `/knowledge/query` 已支持 `deep: "quota"`（8 秒预算，超时回退 BM25），UI 增加 `multi-hop` 复选框。

## 中文查询评测（200 题）

`build_zh_queries.py` 把 clean 集按来源各抽 50 条翻成中文，保留病毒学名、国家名和数字。BM25 直接检索英文库：

| 查询语言 | n | Recall@10 | MRR | CountryRegs | DPV | ICTV | Papers |
|---|---:|---:|---:|---:|---:|---:|---:|
| 英文（全量） | 596 | **0.8406** | 0.7364 | 0.8315 | 0.7031 | 0.8472 | 0.9714 |
| 中文（子集） | 200 | 0.5100 | 0.4174 | 0.3000 | 0.4000 | 0.8400 | 0.5000 |

ICTV 还能到 84%，因为问题里保留了拉丁学名；CountryRegs/DPV 掉到 30–40%，说明中文查询依赖少量 `ZH_TERM_MAP` 映射，跨语言检索是当前线上问答的主要短板。下一步优先级：查询翻译（中→英后再 BM25）或中英双语 embedding。

### 先翻译成英文再检索

`translate_zh_back.py` 把 200 条中文问题回译成英文，再跑同一套 BM25：

| 检索查询 | Recall@10 | MRR | CountryRegs | DPV | ICTV | Papers |
|---|---:|---:|---:|---:|---:|---:|
| 中文直接检索 | 0.5100 | 0.4174 | 0.30 | 0.40 | 0.84 | 0.50 |
| 中文→英文回译 | **0.8250** | **0.7147** | **0.80** | **0.68** | **0.88** | **0.94** |

提升 31.5 个点，基本回到英文检索水平。生产端已在 `/query` 和 `/query/stream` 接入：检测到 CJK 时先用 DeepSeek 翻成英文检索词（4 秒超时、512 条缓存），答案仍用原语言生成，trace 里增加 `query_translation` 步骤。

中文端到端抽样 100 题（与同 ID 英文题对比）：

| 查询语言 | n | 正确率 | grounded | 引用命中 gold |
|---|---:|---:|---:|---:|
| 英文 | 100 | 87.00% | 96.00% | 88.00% |
| 中文（翻译后检索） | 100 | **84.00%** | **93.00%** | **86.00%** |

翻译只损失约 3 个百分点，远好于不翻译时的 51% 检索召回。

## 混合检索（2026-11-22）

在 BM25 之上增加三条改造，全部离线可复现：

1. **稠密向量腿**：全库 130,454 段落用 `sentence-transformers/all-MiniLM-L6-v2` 嵌入（标题+章节作上下文前缀，即零成本版 contextual retrieval），fp16 存 `D:/acdrun/kb_vec.sqlite`（约 100 MB），查询时整矩阵点积 ~10 ms。
2. **RRF 融合**：BM25（含实体加成）与稠密两路 top-60 候选做 Reciprocal Rank Fusion（k=60）。
3. **交叉编码重排**：`cross-encoder/ms-marco-MiniLM-L6-v2`（22M 参数，CPU 354 pairs/s）对融合 top-30 重排，0.1 s 级延迟。

失败归因（线上 e2e 594 题）：175 个错答中 117 个是检索未命中锚点，anchor miss 后正确率仅 1.7% —— 检索是主要瓶颈，以上改造正对此项。

生产接入：`/query` 与 `/query/stream` 的基础检索改为 `hybrid_search`（4 秒预算，超时/失败自动回退纯 BM25；启动时后台预热线程加载索引+模型；trace 中 retrieval 步显示 legs 状态）。

构建与评测：

```bash
python 6.knowledge_rag/build_vector_index.py --model sentence-transformers/all-MiniLM-L6-v2
python 6.knowledge_rag/eval_hybrid.py --k 10 --rerank 30            # 596 题，bm25/dense/rrf/wsum/±rerank
python 6.knowledge_rag/eval_hybrid.py --k 10 --rerank 30     --questions 6.knowledge_rag/eval/eval_zh_backen_v1.jsonl --tag hybrid_zh_backen
python 6.knowledge_rag/eval_multihop_hybrid.py --k 10               # 多跳集 bm25/rrf/rrf+rerank
```

结果（R@10 / MRR，596 题）：

| 配置 | R@10 | MRR | CR | DPV | ICTV | Papers |
|---|---:|---:|---:|---:|---:|---:|
| BM25 基线 | 0.8473 | 0.7382 | 0.832 | 0.711 | 0.861 | 0.979 |
| **BM25+重排（采用）** | **0.9060** | **0.7788** | 0.804 | **0.906** | **0.958** | 0.986 |
| dense 单路 | 0.7299 | 0.5581 | **0.891** | 0.633 | 0.493 | 0.850 |
| RRF 融合 | 0.7836 | 0.3641 | 0.902 | 0.578 | 0.729 | 0.871 |
| RRF+重排 | 0.7265 | 0.5560 | 0.543 | 0.734 | 0.722 | 0.964 |
| 加权融合(0.7/0.3) | 0.7919 | 0.3821 | 0.880 | 0.547 | 0.764 | 0.929 |

结论：**等权 RRF 是负收益**（稠密腿质量低于 BM25 时会拖垮排序）；正确的用法是
**BM25 出候选 + 交叉编码器重排**（+6.5 点召回，DPV +19.5、ICTV +9.7，CountryRegs −2.8 可接受）。
朴素重排的 CountryRegs 回退来自 ms-marco 重排器偏好叙述文本、弱化法规表格。
补充实验 `bm25+union+rerank`（dense 候选只追加进重排池，不参与排序）= 0.9010，
未能补回 CR 且拉低 DPV（0.883）—— **dense 腿最终不启用**，`kb_vec.sqlite` 索引保留作后续资产（换 bge-m3 或做语义去重时可复用）。

中文→英文回译 200 题同构对比：BM25 0.8350 → **BM25+重排 0.9150**（DPV 0.90 / ICTV 0.98）。

**中文直查（不翻译，200 题，多语 paraphrase-multilingual-MiniLM 稠密索引）**：zh-BM25 0.510、
多语稠密 0.420、**RRF 融合 0.570（最高）**、ms-marco 重排 0.500（该重排器不支持中文查询，略有负收益）。
两个结论：① 直查任何配置都远低于翻译后检索（0.915），**翻译优先仍是中文唯一生产路径**；
② 与英文相反，中文场景 RRF 有效（zh-BM25 与多语稠密两腿都弱但互补）——融合是否有益取决于两腿相对强度，
不能套用通用结论。此路径仅作翻译超时时的兜底参考，未接入生产。

### 生产部署状态（2026-11-27，轻量升级 4c/16G/80G，bge-m3 已启用）

yun280 反向隧道方案已退役：39.106 的 Nginx 三处 `/knowledge/` upstream 全部指回
`127.0.0.1:5002`（`plant-virus.conf` 的三处 proxy_pass）。

- 机器：轻量应用服务器，**4 vCPU / 15.2 GiB 可用 / 80 GiB 系统盘**；
  升级后 `vda3` 已用 `growpart + resize2fs` 扩到 79G（根分区剩 ~29G）
- 服务：`knowledge-rag.service`（`/usr/bin/python3.8` + gunicorn `-w 1 --threads 4`），
  `systemctl enable` 已开；环境配置在
  `/etc/systemd/system/knowledge-rag.service.d/onnx.conf`
- 检索（生产默认）：**BM25 top-50 + bge-m3 稠密 RRF** → per-doc cap 2 →
  struct lookup/expand。模型 `/opt/plant_virus_db/models/bge_m3`（2.2G），
  索引 `/opt/plant_virus_db/models/bgem3_vec.sqlite`（511M），
  `KB_SAG2_DB=/opt/plant_virus_db/kb_sag2.sqlite`
- 回退：ONNX int8 ms-marco MiniLM 重排（`onnx_rerank.py`，23MB）仍在仓库里，
  把 `KNOWLEDGE_FUSION=0`、`KNOWLEDGE_HYBRID_RERANK=25` 即可切回（R@10 0.9060）
- 596 题生产配置实测：**R@10 0.9513 / MRR 0.5361 / 0.93s 每题**
  （CountryRegs 0.9674 · DPV 0.9141 · ICTV 0.9236 · Papers 0.9929）
- 对照实验：关闭 `KNOWLEDGE_STRUCT_EXPAND/LOOKUP` → R@10 **0.9312**
  （DPV 0.8828、ICTV 0.8681），说明两个开关对 R@10 有正收益，保留
- 与 0.9648 参考值的 1.35 点差距：dense 索引仍建在 **130,454 段 / DPV 363** 的旧语料上；
  评测时 BM25 是 **134,680 段 / DPV 421**（新增 58 条 DPV 只进关键词腿），所以 DPV 0.9141。
  2026-11-27 又把 CountryRegs 从 358 扩到 **926 份 / 149 个国家/地区**，当前 BM25 是
  **137,227 段**；上面的 0.9513 是**扩展前**的结果，新增检疫文档尚未重跑 596 题
- 线上验收（2026-11-27）：`/knowledge/stats` → **49,713 docs / 137,227 passages /
  DPV 421 / CountryRegs 926**；`/knowledge/query` retrieval **1.59s**（含工具总 ~14s），
  工具卡片正常，swap 0
- 磁盘：根分区 79G / 已用 49G / 剩 27G；原先计划的独立数据盘方案不适用（轻量不支持挂 ECS 云盘）

**39.106 侧运维命令**：

```bash
systemctl restart knowledge-rag            # 重启（预热约 35-40s：KB + bge-m3）
journalctl -u knowledge-rag -n 50 | grep warmup   # kb,reranker-off,first-query
curl -s http://127.0.0.1:5002/stats        # DPV 421 / CountryRegs 926 / 137,227 passages
curl -s "http://127.0.0.1:5002/search?q=TMV&limit=5"
tail -f /var/log/knowledge-rag-error.log
```

**回退**：

```bash
# 回退到 ONNX 重排（0.9060）
sed -i 's/^Environment=KNOWLEDGE_FUSION=.*/Environment=KNOWLEDGE_FUSION=0/' \
  /etc/systemd/system/knowledge-rag.service.d/onnx.conf
sed -i 's/^Environment=KNOWLEDGE_HYBRID_RERANK=.*/Environment=KNOWLEDGE_HYBRID_RERANK=25/' \
  /etc/systemd/system/knowledge-rag.service.d/onnx.conf
systemctl daemon-reload && systemctl restart knowledge-rag

# 回退到纯 BM25（应急）
# 同上，把 KNOWLEDGE_HYBRID_RERANK 改为 0
# 升级前的完整配置备份：onnx.conf.bak_pre_bgem3_20261127
```

## 外部基线（2026-11-23，独立代理完成）

596 题同口径评测（评分逻辑与现有 details 回放验证一致）：

| 系统 | R@10 | MRR | 说明 |
|---|---:|---:|---|
| BM25（基线） | 0.8473 | 0.7382 | 现有 |
| BM25+ms-marco 重排（v1 采用） | 0.9060 | 0.7788 | 现有 |
| **bge-m3 稠密（无截断）** | **0.9211** | 0.8120 | 单路稠密已超 v1 管线！CountryRegs 0.93 |
| **BM25 top-50 + bge-reranker-v2-m3** | **0.9346** | **0.8380** | **新最优**：R@10 +2.9 点、MRR +5.9 点（vs v1） |
| HyDE | 0.8406 | 0.6423 | **负结果**：生成的假设段落偏离库内原文，ICTV 掉 7 点 |

要点：
1. bge-m3 稠密（0.9211）远强于 MiniLM 稠密（0.7299）——MiniLM 时代的"稠密弱、融合负收益"结论**不适用于强稠密模型**；强稠密 + BM25 融合值得重测。
2. bge-reranker-v2-m3 全面优于 ms-marco MiniLM：DPV 0.93、ICTV 0.97，且 CountryRegs 不再回退（0.89 vs ms-marco 的 0.80）——**生产重排器升级候选**（模型 2.3GB，需 yun280 常驻）。
3. HyDE 证实负收益，不建议采用。
运行细节（模型哈希/耗时/共享卷 I/O 坑）：`eval/baselines_run.md`；脚本 `eval_bge_*.py/.sh`。

## 全集端到端终测（594 题，2026-11-23）

| 指标 | 基线 BM25 | 融合生产（RRF, top12） | 变化 |
|---|---:|---:|---|
| 检索锚点命中 | 79.97% | **95.79%** | **+15.8pp** |
| grounded | 82.32% | **90.24%** | +7.9pp |
| 正确率 | 70.54% | **72.73%** | +2.2pp（97 升 / 75 降） |
| 部分正确 | 3.37% | 7.07% | +3.7pp（答案更全面所致） |
| 错误/拒答 | 26.09% | **20.20%** | -5.9pp |
| 幻觉率 | 4.38% | **7.07%** | **+2.7pp ⚠** |
| p50 / p90 延迟 | 7.3s | 11.1s / 15.5s | +3.8s |

解读：检索层升级完全兑现（锚点命中 +15.8pp、grounded +7.9pp、错误率 -5.9pp）；
但正确率仅 +2.2pp 且幻觉率近翻倍。**注意“锚点命中”是 doc/title 级、any-hit 口径，
偏松**（见下节），正确率的真实瓶颈在**段落级检索**：结构化条目段落多、`per_doc_limit=2`
把答案所在章节挤出上下文，模型据实拒答或答不全。SFT 路线已暂停（见 `sft/SFT_ROUTE.md`），
当前优化集中在检索侧与评测口径修正。
配对转移：97 题改善 / 75 题退化（退化题多为多切面素材下的混搭）。

## 过度拒答治理（2026-11-23，结论已修正）

初版把 594 题中 41 条（6.9%）判为“锚点命中却拒答”。复核后该数字被两处度量缺陷
放大，**真实过度拒答远小于 6.9%**：

1. `anchors` 是 QA 生成时命中的段落集合（每题 1–7 个，中位 4 个），不是“必需文档集”。
   评测的“锚点命中”只要求命中其中任意一个：594 题 cited 覆盖率均值仅 **0.31**，
   全部锚点都出现的只有 **4%**。命中一个锚点 ≠ 答案所在段落进入了上下文
   （例：问“葡萄病毒 J 的基因组特征”，anchors[0] 是一篇 Streptomyces 糖蛋白论文，
   真正答案在 anchors[2]）。
2. `_build_sources()` 只回标题、不回正文，判官（grounded / hallucination）实际是在
   **看不到证据原文**的情况下打分。已修：sources 现在携带 600 字符正文摘录，
   评测同时持久化 `sources` 与 `anchor_section_hit`（段落级命中）。

按“答案是否显式拒答”重新归类 594 条：显式拒答 **31 条（5.2%）**，其中 28 条判错、
3 条判对（属“回答部分支持内容并说明缺失”的合理行为）。主体错误不是拒答，而是
**答了但错/不全**（correctness=0 共 92 条、=1 共 42 条）。

soft/hard 双模式 A/B（160 题探针）也证明软化提示词会反向：

| 配置 | 正确率 | 幻觉率 | 判错且显式拒答 |
|---|---:|---:|---:|
| hard（默认） | **69.4%** | **5.0%** | 13 |
| soft | 65.0% | 6.3% | 18 |

已回退 `KNOWLEDGE_EVIDENCE_MODE=hard`；soft 代码保留但不再默认。

## 证据召回诊断（2026-11-23）

锚点指标无法回答“答案事实是否真的进了上下文”，因此新增离线证据召回指标：
`build_gold_spans.py` 从 gold 答案抽取可核对事实（引号短语、斜体学名、数字+单位、
长数字、缩写，最多 6 个；问题里已给出的不算证据），`score_evidence.py` 检查这些
事实是否完整出现在检索片段的任一段落中。

指标有效性（594 题，答案文本 vs 判官标签）：

| 判官 correctness | 题数 | gold 事实在答案中的覆盖率 |
|---|---:|---:|
| 2（正确） | 337 | **0.912** |
| 1（部分） | 40 | 0.547 |
| 0（错误） | 93 | 0.318 |

即该指标与人工/判官口径强一致，可用于衡量“检索是否把证据给到了”。

### 根因：结构化条目的段落饥饿

DPV 平均 **31 段/条目**（最多 85），ICTV 平均 **70 段/条目**（最多 232），而生产的
`per_doc_limit=2` 只允许同一篇最多 2 段进入 top-k。实测两个失败案例：

- “JGMV 与哪种病毒血清学近缘？”——KB 中 `Johnsongrass mosaic virus` 的
  **Relationships** 段明确写着 watermelon mosaic virus 2；检索却给了 Notes /
  Host Range，答案段未进上下文，模型据实回答“片段未提及”。
- “Pyrstoviridae 的宿主范围/代表种？”——ICTV 的 **Summary** 段同时含
  Hatrivirus caudatum 与 Haloarcula 宿主；同样未进 top-9。

实体条目级 oracle（把该条目全部段落都给模型）覆盖率：DPV **0.91**、ICTV **0.98**。
说明答案在库里、条目选对了，**卡在段落选择**。

### 配置扫描（160 题探针，检索-only，无生成费用）

`/debug/retrieve` 逐题导出 top-k 片段后按 gold 事实核对（n=131 题有可核对事实）：

| 配置 | 证据完整率 | DPV | ICTV | CountryRegs | Papers |
|---|---:|---:|---:|---:|---:|
| cap2·k9（原生产） | 63.4% | 57% | 60% | 59% | 84% |
| cap2·k9 + 邻段扩展 | 66.4% | 63% | 68% | 59% | 84% |
| cap2·k12 + 扩展 | 67.9% | 63% | 76% | 59% | 84% |
| cap3·k9 + 扩展 | 70.2% | 77% | 68% | 59% | 84% |
| cap3·k12 + 扩展 | 71.8% | 77% | 76% | 59% | 84% |
| **cap3·k12 + 扩展 + 条目内查找（当前生产）** | **72.5%** | 77% | **80%** | 59% | 84% |
| cap4·k12 + 扩展 + 查找（部分，n=82） | 68.3% | — | 73% | 59% | 84% |

- 收益全部落在结构化条目（DPV +20pp、ICTV +20pp），CountryRegs/Papers 不变——
  与“段落饥饿只发生在长条目”的诊断一致。
- `cap`（同篇段落名额）解决 DPV，`top_k` 解决 ICTV（条目更长，需要更多槽位）；
  `cap` 继续加到 4 反而变差（同篇挤占其他来源），**cap=3 是拐点**。
- 条目内查找（`struct_lookup`）只对已进入前 4 的结构化条目生效：在该条目内用
  BM25 给其余章节打分，取前 2 段补进上下文。JGMV 案例中它把含
  “watermelon mosaic virus 2” 的 Relationships 段直接送进上下文。
- 证据完整率与正确率的关系（cap2·k9 基线）：证据完整题正确率 **81.9%**、
  部分证据 41.9%、无证据 47.1%——检索到位后仍有约 18% 的生成错误，是下一层瓶颈。

### 594 全集复核

| 配置 | 证据完整率 | DPV | ICTV | CountryRegs | Papers |
|---|---:|---:|---:|---:|---:|
| cap2·k9（原生产） | 68.5% | 64% | 73% | 60% | 80% |
| cap3·k12 + 扩展 + 查找 | **77.0%** | **81%** | **92%** | 61% | 80% |

n=470（594 题中有可核对 gold 事实的题）。结构化来源 +17~19pp，其他来源持平。

**指标校正（2026-11-23，子代理 D）**：上面的 `full` 要求**所有** gold span 都进上下文，
而 CountryRegs 的参考回答会复述自己的来源文档编号（"216"、"ALB"、"SPS"、标题里的
通报号），这类标识符 span 天然难以“出现在片段正文里”。按 span 类型拆开
（`score_evidence_by_span_kind.py`，标识符 = 纯数字/短大写代码）：

| 来源 | n | 旧 full_all | 旧 full_content | 新 full_all | 新 full_content |
|---|---:|---:|---:|---:|---:|
| CountryRegs | 146 | 60.3% | **86.3%** | 61.0% | **86.3%** |
| Papers | 109 | 79.8% | 81.7% | 79.8% | 81.7% |
| DPV | 105 | 63.8% | 70.5% | 81.0% | **82.9%** |
| ICTV | 110 | 72.7% | 78.2% | 91.8% | **94.5%** |
| 合计 | 470 | 68.5% | **79.8%** | 77.0% | **86.4%** |

结论修正：CountryRegs 并不存在“60% 的证据缺口”，其内容型覆盖率是 86.3% 且本次改动
不动它（`STRUCT_SOURCES` 只含 DPV/ICTV）；真实收益是 DPV +12.4pp、ICTV +16.3pp，
合计内容型证据完整率 **+6.6pp**。112 个未覆盖 span 中 101 个是“文档已在 top-9、
但具体段落没进来”（融合排序问题），0 个是解析丢表。

CountryRegs 专项结论（`countryregs_diagnosis.md`）：

- 解析不丢表：PDF 表格单元被拆成独立段落再与正文合并成 ~1100 字符块，文字都在，
  丢的是“行的上下文/类别标题”（如 `A2: list of Insects & other arthropods` 落在块中间）。
- CountryRegs 不在结构化路径内（`hybrid.py` 的 `STRUCT_SOURCES={"DPV","ICTV"}`），
  所以 cap 加成 / 邻段扩展 / 条目内查找对它都是空操作；357/358 个文档只有一个
  section 值（= 文档标题），章节名加权也无从下手。
- 试验过“把该文档最佳未检索段落并入 ≤1600 字符”：全命中 88→95 题，但内容型仅
  126→128——收益不足，**不上生产**；把文档标题前缀进每段可把表面数字抬到 69.9%，
  内容覆盖率不变，属纯注入，已否决。
- `build_gold_spans.py` 的 `RE_QTY` 缺词边界，会把 "regulation 15 have" 抽成 "15 h"；
  已修（全库只影响 1 题）。

### 594 全量端到端（最终结论，2026-11-23）

同 594 题、同一判官，旧配置（k12/cap2）→ 现生产（k12/cap2+结构化+1/邻段扩展/条目内查找）：

| 指标 | 旧 | 新 | 变化 |
|---|---:|---:|---|
| 正确 (correctness==2) | 432（72.7%） | **474（79.8%）** | **+7.1pp**，95% CI [+4.0, +10.3]，McNemar p=1.7×10⁻⁵ |
| 部分正确 | 42（7.1%） | 34（5.7%） | −1.3pp |
| 错/拒答 | 120（20.2%） | 86（14.5%） | −5.7pp |
| 显式拒答 | 3 | **0** | −3 |
| anchor 章节命中 | 旧 run 未记录 | 74.0%（有 section 的 454 题；全 594 为 56.6%） | — |
| 延迟 p50 / p90 | 11.1 / 15.5 s | 10.7 / 14.2 s | 略降 |

配对转移：406 both_correct / **68 improved / 26 regressed** / 94 both_wrong。

| 来源 | n | 旧 | 新 | Δ pp | McNemar p |
|---|---:|---:|---:|---:|---:|
| CountryRegs | 183 | 71.0% | 74.3% | +3.3 | 0.327（不显著） |
| DPV | 127 | 61.4% | **73.2%** | **+11.8** | 0.0026 |
| ICTV | 144 | 64.6% | **82.6%** | **+18.1** | 1.3×10⁻⁵ |
| Papers | 140 | 93.6% | 90.0% | −3.6 | 0.18（不显著，不能称退步） |

grounded 90.2→96.3%、幻觉 7.1→3.2% **不可直接比较**：旧 run 的 `sources` 只有标题，
判官看不到正文；新 run 每条 source 带摘录。正确率是唯一可比的主指标。
完整报告：`full594_report.md`。

### 调参过程（160 题探针，同一批题、同一判官）

| 轮次 | 配置 | 正确率 | grounded | 幻觉 | 来源引用命中 | 平均延迟 |
|---|---|---:|---:|---:|---:|---:|
| 基线 | cap2·k9（C1） | 69.4% | 91.9% | 5.0% | 92.5% | 15.7s |
| R1 | cap3·k12 + 扩展 + 查找（统一 cap） | 72.5% | 92.5% | 5.6% | 96.9% | 11.6s |
| R2 | + 分来源 cap + 证据窗口 | **75.6%** | **94.4%** | 5.0% | 95.6% | 12.0s |
| R3 | + 查找按“问题点名实体”（最终） | 73.1% | 95.0% | 5.0% | 96.9% | 12.3s |

配对检验（正确 vs 不正确）：基线→R2 19 改善 / 9 退化（McNemar p=0.087）；
基线→R3 17 / 11（p=0.345）；R2↔R3 p=0.52——**R2 与 R3 在 160 题上无法区分**，
选 R3 是因为它只扩展“问题里点名的条目”，不会把错条目的段落塞进上下文
（R2 在 Pyrstoviridae 题上把 Potyviridae 的段落当成了扩展目标，已修）。

分来源正确率（基线 → R3）：CountryRegs 60.0→68.3、DPV 60.0→65.0、
ICTV 76.7→73.3、Papers 93.3→93.3。n=30~60，单来源差异均在噪声内。

**结论**：160 题探针只能看方向（+4~6pp，均不显著），**定论以 594 全量为准**：
+7.1pp、McNemar p=1.7×10⁻⁵，收益集中在 DPV/ICTV（见上节）。

### 生成侧验证 pass（2026-11-23，结论：拒绝）

在 `/query` 生成后加一次 DeepSeek 校验重写（逐句核对片段、删无据陈述、保留 `[n]`），
影子实例 A/B（160 题，同题同判官）：

| 设计 | verify off | verify on | Δ |
|---|---:|---:|---|
| 影子端到端 A/B | 73.75% | 73.75% | 0（17 修 / 17 坏，McNemar p=1.0） |
| 同一批 draft 直接过校验（隔离生成噪声） | 73.12% | 73.12% | 0（1/1，p=1.0） |

- 89/160 条被改写（55.6%），引用数 25.5→25.6，无删除引用；校验调用 3.96 s/次（p50 3.87）。
- 两次 verify-off 重跑本身就有 17/16 的翻转 → **端到端噪声地板 ≈ 效应量**，160 题分辨不了 <2pp。
- grounded 95.63→95.00、幻觉 5.0→5.63（集中在 2 条措辞敏感样本）。
- 结论：零收益、每次多约 4 秒，**不采纳**；实验代码已回滚，patch 存档
  `verify_pass_experiment.patch`。
- 排障记录：首版影子启动目录不对，`7.literature_tracker` 未解析，只加载 10,604 文档
  （应为 49,087），得到 63.75% 的无效结果；修正目录后 `/stats` 与生产完全一致。

### 完整性 pass（2026-11-24，结论：零收益）

针对上一节指出的“漏写/错拒”，实现了 `6.knowledge_rag/completeness.py`：先列题目的
原子要求，再逐条从片段引原句（带 `[n]`）或标 UNSUPPORTED，最后按清单覆盖式作答；
草稿是拒答时，先用题目里的高区分度术语（缩写/数字/拉丁名/`X virus` 名称）重扫片段，
把命中项作为 RESCAN NOTE 注入提示词。**未接入生产代码**（模块独立，api_server 无引用）。

固定 160 条 draft + 真实片段上直接替换答案（不重新检索、不影响生成噪声）：

| 指标 | draft | completeness | Δ |
|---|---:|---:|---:|
| 正确 (correctness==2) | 73.12% | 73.12% | 0（0 改善 / 0 退化，p=1.0） |
| 拒答草稿 | 19 | — | 救回 **0** |
| 改写条数 | — | 88/160 | — |
| 退化回退（<50% 长度/变成拒答） | — | 42/160 | — |
| 单次耗时 | — | 4.07 s | — |

结论：**生成侧的“漏写/错拒”不是提示词或输出格式能修的**。抽查显示多数“拒答草稿”
其实是对的——目标文档根本没进片段（见下节的检索降级）。剩下的是模型对已有片段的
阅读理解错误，加一次重读不能纠正。

### 检索降级（2026-11-24 发现）

`_hybrid_retrieve` 在 hybrid 超过 `KNOWLEDGE_HYBRID_TIMEOUT`（10 s）或信号量已满时，
会**静默回退到纯 BM25**。yun280 是共享机，其他租户把 load 推到 130+ 时：

- hybrid 单次检索从 ~0.4 s 涨到 **25 s** → 超时 → 回退 BM25；
- BM25 对形容词形态匹配失败（`Nicaraguan` ≠ `Nicaragua`，`Jordanian` ≠ `Jordan`），
  于是“尼加拉瓜法规的目标”这题的 12 个片段里**没有一条尼加拉瓜文档**，
  模型据实拒答，判官记为错误。同一查询直连 hybrid 时尼加拉瓜排第 1–5 位。

修复（已上传服务器，**待负载回落后重启生效**）：

| 改动 | 位置 | 作用 |
|---|---|---|
| OOV 形态前缀桥接 | `retriever.py` `_prefix6` | 查询里未登录词（≥6 字符）用 6 字符前缀映射到词表词，`nicaraguan→nicaragua` |
| 槽位 2→4（env `KNOWLEDGE_HYBRID_SLOTS`） | `api_server.py` | 并发时不再一拥就“busy” |
| 基座查询优先等待 3 s | `api_server.py` `_hybrid_retrieve(priority=True)` | 基座不再立即降级；各切面仍快速放弃 |

注意：594 全量 e2e 是在 load≈35、4 workers 下跑的，可能有部分请求走了 “busy” 回退，
因此 **+7.1pp 是对降级路径的保守估计**；单用户低负载下应不低于该值。

### 判官校准（v2）

`JUDGE_V2` 增加两条：① 超出 gold 的额外正确细节不扣分；② 答案把事实归到不同的
文档/登录号/通报号时最多给 1 分。对 54 条“证据齐全但判错”重判：**5 条翻正**，
人工核对 **4 条成立 / 1 条误判**（漏了 "well-supported clade" 仍被判对）→ 判官过严
只能解释约 **1pp**，其余是真实系统侧失败。建议 v2 仅作敏感性分析，headline 用 v1
以保持与历史可比。


**分来源 cap（最终生产形态）**：DPV/ICTV 用 `base+1`，CountryRegs/Papers 维持 `base`。
原因：CountryRegs 的一个“文档”是一国文件，内部含多份互不相关的通报；同一文档多给
段落会把不同通报混进上下文（实测 Morocco 题串到另一份 MAR/122 通报）。
`KNOWLEDGE_STRUCT_CAP_BONUS=1` 控制该加成。

生产配置（`start_service.sh`）：`KNOWLEDGE_TOP_K=12`、`KNOWLEDGE_PER_DOC=2`、
`KNOWLEDGE_STRUCT_CAP_BONUS=1`（DPV/ICTV 实际 3）、`KNOWLEDGE_STRUCT_EXPAND=1`、
`KNOWLEDGE_STRUCT_LOOKUP=1`、`KNOWLEDGE_FRAG_CHARS=1600`；
可用 `KNOWLEDGE_STRUCT_EXPAND=0` / `KNOWLEDGE_STRUCT_LOOKUP=0` 单独回退。

复现：

```bash
python 6.knowledge_rag/eval/build_gold_spans.py          # gold -> 可核对事实
KNOWLEDGE_DEBUG_TOKEN=... python 6.knowledge_rag/eval/evidence_sweep.py \
    --spans 6.knowledge_rag/eval/gold_spans_probe160.jsonl \
    --out evidence_sweep_out.jsonl                       # 检索-only 导片段
python 6.knowledge_rag/eval/score_evidence.py --sweep evidence_sweep_out.jsonl
```

`/debug/retrieve` 仅在 `KNOWLEDGE_DEBUG_TOKEN` 设置时可用，调用需带
`X-Debug-Token` 头；不设该环境变量时端点返回 403。

已实现的改动（均可回滚、环境变量开关）：

| 改动 | 位置 | 作用 |
|---|---|---|
| `expand_struct` 邻段拼接（预算 1600 字符，最多 4 段） | `hybrid.py` | 命中的 DPV/ICTV 段落按文档顺序并入相邻章节 |
| 生成侧片段预算 1200 → 1600 字符 | `api_server.py` `KNOWLEDGE_FRAG_CHARS` | 让并入的章节不被截断 |
| 共享 KB 单例 + 锁（原来每进程建两份索引） | `retriever.py` / `api_server.py` | 启动内存减半、加载时间减半 |
| 检索-only 调试端点 `/debug/retrieve`（令牌保护） | `api_server.py` | 离线扫配置，不花生成费用 |
| `_get_kb` 锁外 import | `hybrid.py` | 修掉启动期 import 锁死锁（曾导致服务不可用） |


评测脚本 `eval_e2e_rag.py --questions eval/probe160.jsonl --out c1_soft`，
与 hard 模式（C1: 正确 69.4% / 幻觉 5.0%）同集对比。结果见 `e2e_rag_summary_c1_soft.json`。

## 基准可视化

- **交互仪表盘**（ECharts 单文件，零 CDN）：<https://plantvirusdb.top/ragbench/> —— 六面板：单跳 R@10 各配置、分来源召回、中文路径对比、多跳配额对比、e2e 质量三项、p50 延迟；负结果与采用方案注在页脚。
- **论文级 PNG**（matplotlib）：`eval/figs/fig1_retrieval_recall.png`（单跳 R@10 全配置）、`fig2_per_source.png`（BM25 vs BM25+RR 分来源）、`fig3_e2e_quality.png`（正确/grounded/幻觉三系统对比）、`fig4_multihop.png`（多跳全跳召回）。
- 重新生成：`python 6.knowledge_rag/build_benchmark_dashboard.py`（读 eval/*.json 全量重算，HTML 内联 echarts 约 1 MB）。
- 服务器部署位置：`39.106:docs/ragbench/`（Nginx `/ragbench/`，try_files 指向 benchmark_dashboard.html）。

## 回答全面性（多切面检索，2026-11-22 上线）

`/query` 现为**多切面检索**：问题先由 LLM 分解为 1-3 个切面子查询（分类/寄主/传播/症状/检测…），
骨干全查询 + 各切面并行 hybrid 检索，轮询合并去重（每文档 2 段），top_k 8→12；
生成端增加"覆盖清单"规则（先扫全部片段列事实点，答案逐条覆盖）。env 开关 `KNOWLEDGE_MULTIASPECT=0` 可关闭。

40 题分层抽样 before/after（LLM 判官测"答案覆盖片段中相关事实点的比例"）：

| 指标 | 改进前（top8 单查询） | **改进后（top12+多切面）** |
|---|---:|---:|
| 送入片段数 | 7.6 | **11.5** |
| 事实覆盖率 | 94.3% | **99.4%** |
| 满覆盖率（=1.0） | 90% | **97.5%** |
| CountryRegs / ICTV 覆盖 | 0.88 / 0.90 | **0.975 / 1.0** |

评测脚本：`python 6.knowledge_rag/eval_comprehensiveness.py --limit 40 --tag <before|after>`。

## 生产深度检索开关

`/knowledge/query` 支持两种深度模式：

| 参数 | 模式 | 预算 | UI |
|---|---|---|---|
| `"deep": true` | SAG2 单轮打分（`deep_search_fast`） | 3 秒 | `deep` 复选框 |
| `"deep": "quota"` | SAG2 + 国家/宿主解析 + 来源配额（`deep_search_quota`） | 8 秒 | `multi-hop` 复选框 |

- 先跑 BM25（始终保留），深度结果与 BM25 去重合并，最多 8 条。
- 超时/失败/并发占满时自动只用 BM25，响应 trace 里给出 `deep_retrieval` 状态。
- 全量 SAG2 索引部署在 `/opt/plant_virus_db/kb_sag2.sqlite`（181 MB），服务端 semaphore 限制 2 路并发。
- 中文查询在进入检索前自动翻译成英文（4 秒超时、512 条缓存），trace 增加 `query_translation`。

```bash
curl -X POST https://plantvirusdb.top/knowledge/query \
  -H 'Content-Type: application/json' \
  -d '{"query":"...","deep":"quota"}'
```

冷启动第一次深度查询可能超时回退；预热后 fast 约 2 秒、quota 约 3–5 秒（另加生成时间）。

## 端到端线上评测（clean 594）

对 `https://plantvirusdb.top/knowledge/query` 逐题调用（DeepSeek 判官按 gold answer 和引用来源打分）：

| 指标 | 值 |
|---|---:|
| 答案正确（correctness=2） | **70.54%** |
| 部分正确 | 3.37% |
| 错误/拒答 | 26.09% |
| grounded（答案被引用来源支持） | 82.32% |
| 幻觉率 | 4.38% |
| 引用中包含 gold 文档 | 79.97% |
| 服务端 citation_valid | 100% |
| 平均 / P50 / P90 延迟 | 7.27s / 7.39s / 9.85s |

按“引用是否命中 gold 文档”拆开：

| 条件 | n | 正确率 | grounded |
|---|---:|---:|---:|
| 引用命中 gold 文档 | 475 | **87.79%** | **96.21%** |
| 未命中 | 119 | **1.68%** | 26.89% |

结论很直接：生成模型不是主要瓶颈，**检索没把正确文档找回来时，答案几乎必然错误或拒答**。提升优先级应放在召回（多跳/中文/来源配额），而不是换更大的生成模型。

## 使用限制

- 锚点是 section 级，同一 section 内的不同段落都算命中；用于系统间相对比较，不等同于段落级标注。
- 问题由 DeepSeek 依据单块文本生成，答案也由同一模型生成，存在模型自洽偏差；审计同样是 LLM 判官，不能替代人工抽检。
- `question_label` 目前全部为 `Other`：建库时跳过了领域树重建（`domainTreeAction=keep`）。
- 语料以英文为主；中文查询集由英文题机器翻译而来，保留英文病毒名，仍不能覆盖“用户只用中文俗名提问”的场景。
- 多跳集的三个来源链路由规则+实体表自动构造，答案与证据是抽取式拼接；正式对外发布前建议人工复核一遍问题措辞。

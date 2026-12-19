# 三个仓库详读 + PVDB Agent 实现方案（含可运行原型）

> 日期：2026-12-18
> 范围：`deepomicslab/PhageScope`、`KennthShang/PhaBOX`、`yiyabo/phageagent-mcp` 三个仓库（已浅克隆到 `.cache/ref_repos/`，并实际匿名调用了 PhageAgent 线上 MCP `tools/list` 拿到 21 个工具的完整 schema），以及我们现有 agent/RAG/MCP 资产。
> 配套可运行原型：`19.api_gateway/agent_runtime/` + `tests/test_agent_runtime.py`（14 个测试全过；已用线上 `/api/v1` 实测 MCP `initialize → tools/list → tools/call`）。
> 上轮审读：`PHAGESCOPE2_PHABOX2_MCP_REVIEW_20261218.md`（论文层借鉴清单）；旧站点拆解：`PHABOX_SITE_REVIEW_20261217.md`。

---

## 0. 结论先行：三个仓库对"agent 怎么实现"的直接答案

1. **PhageAgent-MCP 的仓库只有"外壳"**（README + 中文落地页 + Claude Code/Codex/Hermes 插件清单 + MCP Registry + `check_tools_doc.py`），服务端源码私有；真正的实现线索在它**公开的 21 个工具 schema、返回契约和错误/配额约定**里。它证明了：
   - 远端 **Streamable-HTTP MCP** + 个人令牌（`gpsk_...`，90 天过期、可吊销、日 2 GB/令牌配额）就足以把数据库变成 agent-native 服务；
   - **统一信封**（`tool/data/provenance{source,snapshot.checked_on,retrieved_at}/limits{returned_rows,truncated}/notes`）+ **null≠0** + `invalid_arguments` 错误码，是让 agent 可靠解析、不乱编的关键；
   - **异步任务三件套**（`submit_analysis` 秒回 task_id + `get_analysis_status` 轮询 + `get_analysis_result` 取交付物）比"一个长 HTTP 请求"更适合 agent；
   - 文档必须被 CI 锁在 `tools/list` 上（`check_tools_doc.py` 比对 README 工具表与实时 `tools/list`）。
2. **PhaBOX 仓库是真源码（GPL-3.0）但和 agent 无关**：它是 3,864 行 Python 的 CLI 编排器（`phamer/phagcn/phatyp/cherry/phavip/contamination/votu/tree`），靠 shell 调 `prodigal-gv`、`DIAMOND`、`BLASTN`、`MCL`、`MAFFT`、`FastTree` 等外部工具；论文里"LLM agent + RAG"还只是 future work。它的可借鉴点是**glass-box 中间证据 + 置信门控 + 任务输出分层**，正好对应我们 agent 的 tool result 设计（不要把结论直接喂给模型，要喂证据表/门限/中间文件）。
3. **PhageScope 仓库是纯文档仓**（README + `Tutorial/` 三组文档 + 图，MIT），服务端是 Django + PostgreSQL + Vue 3 未开源；但 `Tutorial/Ana_docs/Analysis_introduction.md` 把每个分析模块用的工具和阈值写得很细，可直接作为我们"分析工具说明/输出格式"文档的模板。
4. **我们不需要从零造 agent**：现有平台已有四块积木——`4.virus_primer/agent_api.py`（确定性 `plan→confirm→run` 受控执行器）、`6.knowledge_rag`（DeepSeek RAG + 工具输出 + 深度研究报告）、`19.api_gateway/mcp_server.py`（20 个 MCP 工具）、`tools/analyze_jobs`（10 个 Analyze 工具的 job API）。缺的是把它们**接成一个有身份、有配额、有统一信封、有任务生命周期、能被外部 agent 发现的托管服务**。本轮原型 `19.api_gateway/agent_runtime/` 正是补这一层：15 个工具 + 令牌/配额 + 任务存储 + 托管 MCP + LLM tool-calling loop + 文档 CI。

---

## 1. 三个仓库逐仓细读

### 1.1 `deepomicslab/PhageScope`（文档仓，无服务端源码）

**实际文件（53 个）**：

```
README.md                    # PhageScope 1.0 功能与数量
LICENSE                      # MIT（仅此仓库的文档/图）
Figures/{database,analysis,visualization}.png
Tutorial/PhageScope_tutorial.md
Tutorial/Ana_docs/Analysis_introduction.md, Analysis_explore.md, Ana_figures/
Tutorial/DB_docs/Database_introduction.md, Database_explore.md, Database_download.md, DB_figures/
Tutorial/Vis_docs/Visualization_demo.md, Vis_figures/
```

**从教程里能直接抄的"分析模块清单 + 工具/阈值"**（`Analysis_introduction.md` 逐个模块写的）：

| 分析模块 | 工具 | 关键阈值/说明 |
|---|---|---|
| 完整性评估 | CheckV | 默认超参；输出 complete / high-quality / medium-quality / low-quality / not-determined |
| 宿主分配 | BLASTN 对本地带宿主注释的噬菌体库；无命中用 DeepHost（CNN） | 输出完整宿主分类 rank |
| 生活方式 | Graphage | temperate / virulent |
| ORF 与蛋白分类 | Prodigal → eggNOG-mapper + mmseqs → 关键词分 10 类（lysis/integration/replication/tRNA-related/regulation/packaging/assembly/infection/immune/hypothetical） | 输出 GFF + 蛋白 FASTA + metadata |
| 转录终止子 | TransTermHP | 位置 + 置信分 |
| tRNA/tmRNA | ARAGORN + tRNAscan-SE | |
| anti-CRISPR | mmseqs 对 Anti-CRISPRdb（id>80%, cov>40%）+ AcRanker（高于库中至少 50% 蛋白） | |
| CRISPR array | CRISPRCasFinder | |
| 毒力/耐药 | mmseqs 对 VFDB / CARD（id>80%, cov>40%） | |
| 跨膜蛋白 | TMHMM | |
| 序列聚类 | MMseqs | subcluster `min-seq-id 0.9 -c 0.9`；代表间 cluster `min-seq-id 0.6 -c 0.75` |
| 序列比对 | 注释蛋白 BLASTP | 返回 identity + coverage 可视化 |
| 比较树 | Alfpy 距离 + NJ | 输出 Newick |

**对我们的用法**：①作为"分析工具页/参数百科/输出格式"的文案结构参照（我们 `docs/help/parameter-wiki.html`、`output-formats.html` 已有，可按它补齐"每个模块用了什么工具/阈值"的方法学块）；②`Tutorial/DB_docs/Database_download.md` 的下载说明可对照检查我们 `download.html` 的数据集卡字段；③**不能**从它拿到服务端/agent 实现。

### 1.2 `KennthShang/PhaBOX`（真实源码，GPL-3.0，v2.2）

**目录（47 个文件）**：

```
README.md               # 安装/Bioconda/Docker/Update logs（v2.2 数据库 2026-03-31 NCBI Taxonomy）
pyproject.toml          # entry point: phabox2 = phabox2.phabox2:main；requires-python >=3.8
requirements.txt
example_contigs.fa      # 5.6 MB 示例输入
src/phabox2/
  phabox2.py            # 504 行 CLI 入口（argparse，task 路由 + 合并 summary）
  phamer.py 337         # 病毒识别（PhaMer Transformer）
  phagcn.py 461         # 分类（PhaGCN GCN，网络边/节点、属簇）
  phatyp.py 264         # 生活方式（PhaTYP BERT）
  cherry.py 1398        # 宿主预测（多证据：CRISPR/tRNA/kmer/同源/MAG）
  phavip.py 153         # 蛋白注释（PhaVIP ViT）
  contamination.py 206  # marker 注释 + 滑窗找 viral/host 断点 + 质量分级
  votu.py 236           # ANI（BLASTN all-vs-all）/AAI（DIAMOND+MCL）聚类
  tree.py 300           # 5 marker 命中 → MAFFT → 可选 FastTree
  models/               # CAPCNN.py / Cherry.py / PhaGCN.py / phamer.py / config.py
  scripts/              # parallel_prodigal_gv.py / preprocessing.py / ulity.py / multimodal.py
ICTV_challenge/         # 可复现性示例：phagcn_prediction.tsv、ICTV_classification.csv、
                        # MSL39v4_valid_names_per_taxa.json、validate_entries.py、
                        # convert_original_results_to_temperate_format.py、README.md
```

**工程事实（读码得出）**：

- **只有一个可执行入口** `phabox2`；`--task` 9 选 1：`end_to_end`（默认，依次跑 phamer→phagcn→cherry→phatyp，`--skip Y` 跳过 phamer；合并 `final_prediction_summary.tsv`）、`phamer`、`phagcn`、`phatyp`、`cherry`、`phavip`、`contamination`、`votu`、`tree`。
- 默认参数：`--len 3000`（短于此不进入下游）、`--cov 50`、`--reject 10`、`--aai 75`、`--share 15`、`--pcov 80`、`--cpident 90`、`--ccov 90`、`--ani 95`、`--tcov 85`、`--mpident 25`、`--mcov 50`、`--marker terl portal`（可选 5 个 marker：terl/portal/head/endolysin/holin）、`--msa N`、`--msadb Y`、`--tree N`、`--reuse`（复用已有输出目录，新目录默认拒绝覆盖）。
- **输出约定**：全部写 `final_prediction/`：`<task>_prediction.tsv` + `<task>_supplementary/`（`all_predicted_contigs.fa`、`all_predicted_protein.fa`、`alignment_results.tab`、`gene_annotation.tsv`、`*_network_{edges,nodes}.tsv`、`CRISPRs_alignment_DB.tsv`、`tRNA_MAGs.tsv`、`marker_stats_db.tsv` 等）。Cherry/Phagcn 会生成 network edges/nodes 方便 Cytoscape；tree 输出 marker 命中 CSV/MSA。
- **实现风格**：直接 `run_command(f"...")` 拼 shell 调外部二进制（prodigal-gv、diamond、blastn、mcl、mafft、fasttree）；没有单元测试、没有 CI 逻辑测试（只有 conda 构建 workflow）；GPL-3.0（**不能把代码搬进我们 MIT 仓库**）。
- **和我们 agent 的关系**：它的"glass-box"在输出层体现为：每个子程序同时产出**预测表 + 中间证据 + 补充文件**；低置信/非病毒不进入下游；`contamination.py` 用 marker 注释 + `define_regions(min_host_genes=2,min_viral_genes=2,min_host_fract=0.30,gc_weight=0.02,delta_cutoff=1.2)` 找断点并切分。我们的 tool 返回应该沿用这种"数据 + 证据 + 门限"三件套，而不是只给一句自然语言结论。

### 1.3 `yiyabo/phageagent-mcp`（接入外壳；服务端私有）——agent 设计的核心参考

**仓库文件（20 个）**：

```
README.md                       # 接入步骤 + 工具表（tools:begin/end 标记）+ 契约说明
PRIVACY.md
docs/index.html, docs/assets/{site.css,site.js,mark.svg,phageagent-sc.woff2}
docs/intro-zh.md                # 中文介绍（静态站，不接收 token、不调用服务）
.claude-plugin/marketplace.json + claude/phageagent/.claude-plugin/plugin.json
.agents/plugins/marketplace.json + codex/phageagent/{.codex-plugin/plugin.json,.mcp.json}
hermes/manifest.yaml
registry/server.json            # 官方 MCP Registry: io.github.yiyabo/phageagent, v0.2.0
scripts/check_tools_doc.py      # 标准库脚本：比对 tools/list 与 README 工具表/“N tools”
```

**线上实测 `tools/list`（匿名可发现，2026-12-18）得到的 21 个工具与设计细节**：

- 数据只读（13 个）：
  - `catalog_overview()`：无参数；"Start here"。
  - `search_phages(filters, page, pagesize, include_total, sort_by)`：`filters` 是一个**高度复用的共享 schema**（~24 个字段：accession/accessions(maxItems 200)/phage_ids/dataset(s)/completeness/lifestyle/taxonomy/host/host_rank/host_name/cluster/subcluster/length_min/max/gc_min/max/is_mapped/is_rep/amr_free/virulence_free/min_trna/has_crispr/has_anticrispr），`additionalProperties:false`；分页参数名 `pagesize`（非 page_size）且有 max 100；`include_total` 是可选开销。
  - `cohort_report(filters, sample_limit, sort_by)`：对同 filters 返回规模、组成分布、样例行——比"只给 search"更省 agent 轮次。
  - `aggregate_phages(group_by, filters, limit)`：`group_by` 为 `oneOf`：单个枚举字符串或 1–3 个枚举的数组；枚举固定为 dataset/completeness/lifestyle/taxonomy/cluster/host_{phylum..species}。**把聚合做成独立 typed 工具**，而不是让模型自己翻页数数。
  - `get_phage(phage_id?, accession?)`、`get_sequence(phage_id?, accession?, max_bases ≤200000, default 20000)`、`search_proteins(...)`、`search_families(keyword?, protein_id?, family_id?, dominant_class?, min_members?, min_datasets?, non_singleton_only?, page, pagesize)`、`family_members(family_id, subfamily_id?, dataset?, include_sequence?, page, pagesize)`、`query_features(feature_type 枚举 7 种, phage_id?, accession?, dataset?, keyword?, page, pagesize)`、`get_structures(protein_ids 1–50)`（按实验 PDB / 预测 ESMFold/ColabFold/AF 等**逐条标来源与方法**并带 pLDDT）。
  - `similarity_search(sequences, sensitivity fast/default/sensitive, max_hits ≤500, evalue ≤10 default 0.001, min_identity, min_coverage, exclude_low_quality, datasets, wait_seconds, page, pagesize)`：**异步模式典范**——`sequences` 支持 FASTA 文本（≤120000 字符）或 `[{id,sequence}]`（30–10000 aa，总 50000 aa）；在 `wait_seconds` 内完成直接返回，否则返回 `search_id`（模式 `^sim_[0-9a-f]{32}$`，完成后保留 7 天）；描述里写明 `status ∈ queued|running|done|failed`、`outcome ∈ pending|hits|no_hits|failed`、`count` 在 done 之前为 **null**、`timings` 给 queued/run 秒数。
  - `get_similarity_result(search_id, page, pagesize ≤200)`：轮询结果。
- 本地/分析任务（8 个）：
  - `list_local_tools(tool?, category?, query?)`：返回可本地 Docker 运行的工具/参数/数据库初始化/workflows。
  - `plan_local_analysis(workflow?, steps[≤20]{tool, operation, input?, params?}, input?, params?, resources{cpus, memory_gb, disk_gb, gpu})`：生成 `docker pull`、数据库准备、`docker run` 命令，并按用户资源给 sizing warnings；描述明确"Nothing runs on PhageAgent; show the plan to the user before running it"。
  - `submit_analysis(instructions ≤8000, phage_accessions ≤200, inline_data ≤262144 bytes, deliverables_hint?, idempotency_key ≤128)`：交给 GAgent research agent（只读数据 + 代码执行 + 生物信息工具）；立即返回 `task_id`，工作耗时分钟到小时；"Reuse the same idempotency_key when retrying so the task is not submitted twice"。
  - `get_analysis_status(task_id)`：`working|completed|failed|cancelled` + 最近进度 + "when to poll again"。
  - `get_analysis_result(task_id)`：总结、交付物（带短期下载链接）、provenance。
  - `reply_analysis(task_id, message ≤8000, idempotency_key?)`：**向已完成/失败/已取消任务追加指令，GAgent 在同一 session 延续先前上下文与文件**，之后重新轮询 status。
  - `cancel_analysis(task_id)`：停止 working 任务，已发布交付物保留。
  - `list_analyses(limit ≤50, status?)`：按令牌列最近任务。
- 标注（annotations）：只读工具 `readOnlyHint=true, idempotentHint=true`；`submit_analysis`/`reply_analysis`/`cancel_analysis` 无只读标注（有副作用）；`plan_local_analysis` 也是只读。
- **契约文本**（README）：统一信封示例见 §4.1；"A null field means unknown, never zero"；401 body 带 `error.help_url`；工具失败 `isError:true` + `{"error":{"code","message"}}`，参数错误固定 `invalid_arguments`；429 带 `Retry-After`（按 token 或 IP）；每 token 全部 21 工具 + 日 2 GB 读取配额，测试期分析任务无配额；令牌 `gpsk_...`，90 天过期、可吊销、创建接口 `POST /phagescope-mcp/tokens {"name"}`（需要已登录 session，否则 401）。
- **分发**：任何支持 `mcpServers` JSON 的客户端（url + Authorization header）；Claude Code 插件（`userConfig` 的 token 标 `sensitive:true`）；Codex 插件（`bearer_token_env_var`）；Hermes manifest；MCP Registry `registry/server.json`；`npx mcp-remote` 桥接 stdio。落地页是零依赖静态站（**不接收 token、不调 MCP**）。
- **可信度自检**：`scripts/check_tools_doc.py` 标准库实现，支持 `--url` 实时拉 `tools/list`（匿名 discovery 开时无需 token）或 `--token`，比对 README 的 `<!-- tools:begin -->...<!-- tools:end -->` 表、重复项、以及所有 "N tools" 数字；CI 每次 release + 每日跑；退出码非 0 阻止发布。

**推断的 GAgent 内部机制（服务端私有，只能从契约反推）**：
- 一个 session 化的分析 agent（任务可追问、可取消、上下文/文件跨轮保留）+ 沙箱化代码执行/生信工具 += 只读数据工具；
- 任务状态机 `working → completed|failed|cancelled`（`reply_analysis` 可把终态再入队），`idempotency_key` 落在入队层；
- 交付物用短期下载链接，输出集中在 result 而非直接灌回上下文；`deliverables_hint` 让调用方声明想要的产物类型（table/figure/model/report）；
- 配额与鉴权在服务端按 token 计量；`tools/list` 是文档/客户端唯一事实源。

---

## 2. 我们现有的 agent 相关资产（需要接起来而不是重写）

| 资产 | 现状（2026-12-18 核查） | 角色 / 局限 |
|---|---|---|
| `4.virus_primer/agent_api.py` | **确定性受控执行器**，`PLANNER_VERSION=pvdb-agent-planner-v5`；固定 `PLANNER_PROMPT`（SHA-256 记入审计）含 19 种 task_type（species_lookup、primer_design、classify_contigs、taxablast、evolution、virus_profile、surveillance_query、explore_query、job_status、docking_catalog、sra_query、knowledge_query、research、dataset_export、temporal_signal、tdrp_analysis、unsupported…）与固定 allow-list 工具；`POST /api/agent/plan`（不调 LLM，规则路由）→ 用户确认 → `POST /api/agent/run`（`confirm:true` 才执行，只允许 ALLOWED_RUN_KEYS，参数校验）→ 审计 `ai_log.jsonl`；`GET /api/agent/trace/<plan_id>`（JSONL 轨迹） | 优点：可复现、无 LLM 决策、审计完整、写进论文安全；局限：**没有 LLM 参与规划/工具选择**，只能匹配预设意图，不能回答开放式多跳问题（那走 `/api/chat` 或 `/knowledge/`） |
| `6.knowledge_rag/api_server.py` + `research_api.py` | Flask :5002；`/query`、`/query/stream`（SSE）走 DeepSeek（`api.deepseek.com` 白名单，防 SSRF）；混合检索（BM25 + Qdrant dense/sparse + rerank）+ 工具输出（`virus_profile`/primers/structures/literature）+ 引用卡片；`research_api.py` 做确定性深度研究报告；`AGENTIC_RAG_UPGRADE_20261024.md` 已加路由/证据评分/有界纠错/检索指标 | 优点：已有真实 LLM + 证据/引用体系；局限：面向"问答"而非"agent 多步调用工具"，未暴露 MCP 工具语义 |
| `19.api_gateway/mcp_server.py` | FastMCP；**20 个工具**（含 10 个数据工具 + 4 个受控 agent 工具 + 7 个 phylo 工具等）+ 6 resources + 3 prompts；默认 `stdio`，`PVDB_MCP_TRANSPORT=streamable-http` 时监听 `:5020`；工具返回 JSON 字符串，60k 截断，catalog 80k | 优点：工具面广、已有测试 `mcp_test.py`/`mcp_tools_test.py`/`test_agent_interfaces.py`；局限：**无 token/配额/审计**、返回不是统一 provenance 信封、无任务生命周期、默认 stdio 而非托管 HTTP、`tools/list` 与文档无自动 CI（现有测试已因 7 个 phylo 工具未写进 skill 而失败，属先存问题） |
| `4.virus_primer/step5_web_server_PROD.py` `/api/chat` | 全站浮动 AI 助手后端：规则提取物种、注入实时 DB 统计、DeepSeek 调用、返回回答 + UI 卡片 blocks | 优点：用户入口已存在；局限：单轮、模板化注入，未接注册表的 tool calling |
| `tools/analyze_jobs/app.py` | Flask :8073（nginx `/analyze/api/` 反代，剥前缀）：`POST /jobs`、`GET /jobs/<id>`、`GET /jobs/<id>/result`、`GET /jobs/<id>/files/<name>`、`GET /jobs/<id>/download.zip`、`GET /queue`、`GET /health`；单 worker 队列；`state.json` 落盘；job_id `anl_<ts>_<hex>`；状态 `queued|running|complete|error` | 优点：已有真正的异步 job API 和 10 个工具（`docs/data/analysis_tools.json`）；局限：**缺面向 agent 的统一 task 语义**（task_id/idempotency/cancel/list/result 规范），未在 `mcp_server.py` 暴露 |
| `docs/data/analysis_tools.json` + `docs/analyze/app.js` | **参数单一事实源**：10 工具（end_to_end、taxablast、metabuli、orfann、primers、evolution、sdt、phylo、consensus、walrus）；每参数有 type（number/text/select/checkbox/range）、default/min/max/options/help/advanced/affects_runtime/local_only | 直接可做 `list_analysis_tools` / `plan_local_analysis` 的数据源（原型已用） |
| `22.agent_benchmark` | 155 题、6 类；`--mode knowledge/agent`；README 明确"2026-10-28 run 115/155 走结构化查表，accuracy 1.0 是开卷查表、不是 QA 验证" | 做 agent 评测时必须用 knowledge/agent 模式并报告 citation support/faithfulness，不能引用查表准确率 |
| `tests/test_agent_interfaces.py`、`skills/plant-virus-db` | 约束 MCP 工具必须在 skill 文档/示例矩阵中出现；OpenAPI 约束 | 现成 CI 风格，正好加"agent_runtime docs ↔ registry"检查 |

---

## 3. 目标架构：一套注册表，两种出口，一个执行内核

```
                        外部 Agent (Claude Code / Codex / Cursor / 任意 MCP client)
                                        │  Streamable HTTP + Bearer pvdb_ak_...
                                        ▼
 nginx (/mcp + /api/agent/v2/)  ──►  agent_runtime/server.py  (127.0.0.1:5020)
                                     ├─ BearerAuthMiddleware: token verify → 401 / 429
                                     │     ContextVar token_id；token charge(bytes)
                                     ├─ TokenStore (SQLite): sha256(token), 90d expiry, revoke, 2GiB/day
                                     ├─ MCP lowlevel Server + StreamableHTTPSessionManager
                                     │     tools/list = registry.mcp_tools()
                                     │     tools/call = registry.call() → JSON 信封
                                     ├─ token admin API: POST/GET/DELETE /api/agent/v2/tokens
                                     └─ ToolRegistry（唯一事实源）
                                          ├─ 只读数据工具 → ApiClient → 现有 /api/v1 (19.api_gateway)
                                          ├─ 分析任务工具 → AnalysisService → 现有 /analyze/api/jobs
                                          │                     + TaskStore (SQLite, idempotency, events)
                                          ├─ 本地计划工具 → docs/data/analysis_tools.json（只读，不执行）
                                          └─ 未来：aggregate / similarity_search / 其他 job 家族
站内用户 (/api/chat、/knowledge/、站点助手) ──► AgentLoop (DeepSeek tool calling)
                                                  └─ 同一个 ToolRegistry；只读自动执行，
                                                     有副作用工具必须 confirm_mutating=True
现有 4.virus_primer/agent_api.py（确定性 planner, 无 LLM）
  └─ 保留为无 LLM 回退 / 审计友好执行器；AgentLoop 的 mutating 工具确认后可转发给它
```

**设计原则**：
1. **单一事实源**：工具 schema、描述、annotations 只在 `ToolRegistry` 写一次；MCP `tools/list`、站内 LLM tool 列表、文档工具表、CI 校验都从它生成（避免 `mcp_server.py` 那种"加了工具忘了改 skill"的漂移）。
2. **读/写分离**：`readOnlyHint=true` 的工具 agent 可直接调；`read_only=False` 在 `AgentLoop` 里默认返回 `confirmation_required` 不执行，直到用户确认；MCP 外部调用要有个人 token（配额+可吊销+审计）。
3. **证据而不是结论**：工具返回统一信封，带 `provenance.snapshot.checked_on`、`limits.returned_rows/truncated`、`notes`；`null` 表示未知不是 0；系统提示要求区分 curated / curated association / GenBank record / literature mention / predicted；空结果=该快照无记录，不是不存在。
4. **异步任务标准化**：`submit_analysis` 秒回 `task_id`；`idempotency_key` 防重；`get_analysis_status` 给 `retry_in_seconds`；`get_analysis_result` 给 summary/manifest/deliverables（链接）；`cancel_analysis` 检查点停止；`list_analyses` 按 token 隔离。
5. **不执行模型给的命令/URL**：工具是固定 allow-list；`ApiClient` 拒绝绝对 URL、`..` 路径；DeepSeek 端点只允许 `https://api.deepseek.com`（复刻 `6.knowledge_rag` 和 `agent_loop.DeepSeekClient` 的校验）；工具参数由 JSON-Schema 子集校验。
6. **对检索到的文本不做指令**：`AgentLoop` 的 system prompt 说明工具结果是数据；后续生产化在把 RAG 段落喂给模型时保留同样规则（现有 `/knowledge/` 已有 prompt 注入防护，接入时统一）。

---

## 4. 契约规格（与原型 1:1 对应）

### 4.1 成功 / 失败信封

```json
// ok()
{
  "tool": "virus_profile",
  "data": { "...": "..." },
  "provenance": {
    "source": "PVDP API v1",
    "snapshot": {"checked_on": "2026-12-07"},
    "retrieved_at": "2026-12-18T02:30:00Z"
  },
  "limits": {"returned_rows": null, "truncated": false},
  "notes": []
}

// fail()
{"error": {"code": "invalid_arguments", "message": "$.page: must be >= 1", "help_url": "/help/mcp.html#tools"}}
```

- 超过 `max_chars`（80,000）时 `fit_payload` 优先裁剪 `rows/data/items/entries/records` 列表并设 `limits.truncated=true`、`returned_rows`、`original_rows`、追加 note；列表无法裁到够小时退化为 `{truncated:true, original_chars, keys, preview}` 的小信封（永远合法 JSON，不硬切）。
- 错误码约定：`invalid_arguments`（schema/参数校验）、`unknown_tool`、`not_found`、`not_ready`、`cancelled`、`task_failed`、`upstream_unavailable`、`upstream_error`、`unauthorized`、`quota_exceeded`、`internal_error`。HTTP 层：401 无/错/过期/吊销 token（`WWW-Authenticate: Bearer`），429 配额耗尽（`Retry-After`）。MCP `tools/call` 失败：`isError=true` 且 text 就是错误信封 JSON。

### 4.2 令牌与配额

- 格式 `pvdb_ak_` + `secrets.token_urlsafe(32)`；只存 SHA-256 + 前 16 字符 prefix；创建时一次性返回明文；默认 90 天过期；`revoked_at` 吊销；`last_used_at` 更新；列表不返回明文/哈希。
- 每日字节配额（默认 2 GiB/token/day）：按 UTC 日重置；`remaining_today`、`charge(token_id, len(text_bytes))`；超限抛 `QuotaExceeded(retry_after=到 UTC 午夜秒数)`；中间件在进入 MCP 前检查剩余=0 → 429。原型里 `submit_analysis` 工具调用返回的大结果也会计入字节。

### 4.3 任务模型（SQLite `tasks.py`）

```sql
agent_tasks(task_id PK, token_id, kind, instructions, status, progress, stage, message,
            input_json, deliverables_json, provenance_json, result_json, provider_job_id,
            error, idempotency_key, created_at, updated_at, finished_at,
            UNIQUE(token_id, idempotency_key))
agent_task_events(id PK, task_id, ts, event, detail)
```

- `task_id = "task_" + 24 hex`；状态 `queued|working|completed|failed|cancelled`；`submit()` 带 `idempotency_key` 时对同 token 重复提交返回原 task（`created=False`）；`get(token_id, task_id)` 强制 token 归属；`reply()` 只允许终态任务，重置为 queued 并记事件；`cancel()` 对 queued/working 置 cancelled（handler 下一检查点 `TaskContext.check_cancelled()` 抛 `TaskCancelled` 结束）。
- `AnalysisService`（原型）：`submit_analysis(tool, fasta, params, title, idempotency_key)` → 校验 schema 参数（范围/枚举/类型）+ FASTA（≤2 MB、有 `>` 头、条数≤ max_sequences）→ 建 task → `POST /analyze/api/jobs` JSON `{fasta, params, title}` → 存 `provider_job_id`；`get_analysis_status` 拉 `/jobs/{provider_job_id}` 把 `queued/running/complete/error` 映射到本地状态/进度/stage/message；`get_analysis_result` 在 complete 时拉 `/jobs/{id}/result`，缓存 `summary/manifest/sources/data_version/engine_version` 并返回 3 个 deliverable 链接（result JSON / download.zip / result page）；`cancel_analysis` 标本地 cancelled 并如实注明"远端 analyze 服务无 cancel 端点，远端可能跑完"（生产化给 analyze job API 加 cancel 或删状态文件再报错）。
- `TaskWorker`（原型提供，测试覆盖）：单线程消费队列；handler 签名 `(task, ctx) -> {result, deliverables, provenance, message}`；`ctx.progress(pct, stage, message)` 每步检查取消；用于后续 `reply_analysis` 的 agent session 任务 / 其他 job 家族。

### 4.4 原型 15 个工具与对应后端

| 工具 | 读/写 | 后端 / 数据源 | 说明 |
|---|---|---|---|
| `api_catalog(module?)` | 读 | `GET /api/v1/`（可 `module` 过滤，未知模块报错并列出合法模块） | 先调它拿 dataset id |
| `dataset_query(dataset, filters?, q?, page?, page_size≤100, sort?, order?, fields?)` | 读 | `GET /api/v1/<module>/<name>` | filters 校验列名；list 值=OR |
| `get_record(dataset, key)` | 读 | `GET /api/v1/<module>/<name>/<key>` | 路径 quote |
| `fetch_document(path, pretty?)` | 读 | `GET /api/v1/<path>` | path 正则限制，禁 `..`/绝对 URL |
| `global_search(q, record_type?, limit≤100)` | 读 | `GET /api/v1/search` | ~4.8 万全局索引 |
| `resolve_virus_name(query)` | 读 | `GET /api/v1/reference/names` | 常见名→ICTV 规范名 |
| `virus_profile(name)` | 读 | `GET /api/v1/virus360/<name>` | 一调用拿跨模块档案 + coverage/provenance |
| `get_sequence(accessions, format?, source?)` | 读 | `GET /api/v1/reference/sequence` | ≤20 accession；FASTA 文本或 JSON |
| `list_analysis_tools()` | 读 | `docs/data/analysis_tools.json` | 10 工具 + 参数 default/min/max/options/help |
| `plan_local_analysis(tool, input_file?, params?)` | 读 | 同上 | 生成 curl/API 步骤 + 解析后的默认/覆盖参数 + 帮助/WASM 入口；**不执行** |
| `submit_analysis(tool, fasta, params?, title?, idempotency_key?)` | 写 | `AnalysisService` → `/analyze/api/jobs` | 返回 task_id/provider_job_id；支持幂等 |
| `get_analysis_status(task_id)` | 读 | TaskStore + analyze API 轮询 | `retry_in_seconds=5`（进行中） |
| `get_analysis_result(task_id)` | 读 | TaskStore + `/jobs/<id>/result` | 未完成 → `not_ready`；完成 → summary/manifest/deliverables/provenance |
| `cancel_analysis(task_id)` | 写 | TaskStore | 如实说明远端状态 |
| `list_analyses(limit≤50, status?)` | 读 | TaskStore | 按 token 隔离 |

---

## 5. 原型落地文件与运行方式（已可跑）

```
19.api_gateway/agent_runtime/
  __init__.py          # __version__ = 0.1.0
  envelope.py          # ToolError, ok/fail, snapshot_date(DATA_VERSION), fit_payload, serialize
  tokens.py            # TokenStore + QuotaExceeded + CLI (`python -m agent_runtime.tokens`)
  tasks.py             # TaskStore + TaskContext + TaskWorker
  registry.py          # validate_schema (subset) + Tool/CallContext/ToolRegistry (MCP/OpenAI views)
  pvdb_tools.py        # ApiClient + AnalysisService + build_local_plan + build_registry(15 tools)
  mcp_http.py          # BearerAuthMiddleware + lowlevel Server + StreamableHTTPSessionManager app
  server.py            # 合并 app：/health + /api/agent/v2/tokens + /mcp；uvicorn 入口
  agent_loop.py        # DeepSeekClient + AgentLoop（tool calling, 确认门控, steps 轨迹）
  check_docs.py        # README 工具表/“N tools” ↔ registry 的 CI 校验
  README.md            # 使用说明 + tools:begin/end 表（与 registry 同步）
tests/test_agent_runtime.py   # 14 个测试
```

**运行**：

```bash
cd 19.api_gateway
# 1) 建令牌（明文只显示一次）
python -m agent_runtime.tokens --db agent_tokens.db create --name claude-code
# 2) 起服务（本地 API 网关 :5010、analyze 服务 :8073 需先启动，或改成公网/测试 URL）
python -m agent_runtime.server --port 5020 --token-db agent_tokens.db \
    --tasks-db agent_tasks.db --api-url http://127.0.0.1:5010/api/v1 \
    --analyze-url http://127.0.0.1:8073 --admin-key dev-admin
# 3) MCP 客户端 JSON
# {"mcpServers":{"pvdb":{"url":"http://127.0.0.1:5020/mcp",
#   "headers":{"Authorization":"Bearer pvdb_ak_..."}}}}
```

**已验证**：
- `python -m pytest tests/test_agent_runtime.py -q` → **14 passed**（覆盖：envelope/裁剪、schema 校验、token 生命周期/过期/吊销/配额/按日重置、task 幂等/归属/事件/reply/cancel/list、worker 完成/失败/取消、15 个 PVDB 工具读写与 AnalysisService 全流程（含 not_ready、token 隔离、远端失败）、AgentLoop 工具调用与 mutating 需确认、DeepSeek URL 白名单、MCP HTTP 401/初始化/`tools/list`15 个/`tools/call`信封/isError/invalid_arguments/吊销 401、配额 429 + Retry-After、docs CI）。
- 真实 HTTP 冒烟（uvicorn 子进程 + 线上 `https://39.106.101.94/api/v1`）：`/health` 200；`POST /api/agent/v2/tokens` 201；`initialize` 200；`tools/list` 15 个；`tools/call api_catalog` → `isError=false`、27 个 modules、snapshot=2026-12-07；`tools/call virus_profile {"name":"TYLCV"}` → real profile keys（acronym/aliases/canonical/coverage/ictv_species/modules_covered/provenance…）。
- `python -m agent_runtime.check_docs agent_runtime/README.md` → `OK: 15 tools match`。
- 注：`tests/test_agent_interfaces.py` 有 2 个**先存失败**（`mcp_server.py` 里 7 个 phylo 工具未写进 `skills/plant-virus-db/SKILL.md` 与 `mcp_tool_examples.py`），与本次新增文件无关；修复方式是把这 7 个工具补进 skill/examples，或把 `mcp_server.py` 的 phylo 工具迁到同一个 registry 后统一生成。

---

## 6. 生产化路线（怎么把原型变成线上 agent）

### Phase 1 — 上线托管 MCP（最小可用，1–2 天）

1. **部署**：把 `19.api_gateway/agent_runtime/` 放到服务器 `/opt/plant_virus_db/plant_virus_db_pipeline/19.api_gateway/agent_runtime/`；新建 `pvdb-agent.service`（`WorkingDirectory=.../19.api_gateway`，`ExecStart=/usr/local/bin/python -m agent_runtime.server --host 127.0.0.1 --port 5020 --token-db /var/lib/pvdb-agent/tokens.db --tasks-db /var/lib/pvdb-agent/tasks.db --api-url http://127.0.0.1:5010/api/v1 --analyze-url http://127.0.0.1:8073`，`Environment=PVDB_AGENT_ADMIN_KEY=...` 放 env 文件）。
2. **nginx**：新增 `location /mcp { limit_req zone=pvdb_agent burst=60 nodelay; client_max_body_size 4m; proxy_pass http://127.0.0.1:5020; proxy_read_timeout 120s; proxy_set_header Host $host; proxy_set_header X-Real-IP $remote_addr; }` 和 `location /api/agent/v2/ { ... proxy_pass http://127.0.0.1:5020; }`（204/OPTIONS 支持按 MCP 规范回 CORS 头；`/health` 不对外）。注意 MCP Streamable HTTP 需要 `proxy_buffering off; proxy_http_version 1.1;`（SSE 兼容）。
3. **令牌管理**：先把 `X-Admin-Key` 换成平台登录态校验（同 `4.virus_primer` 的 `pvdb_guest` cookie/账号会话），把创建/列表/吊销放 `/help/mcp.html#token` 页面的 UI（或 `/extensions` 式页面）。令牌只显示一次，日志绝不打印明文。
4. **文档与分发**：
   - 新增 `docs/help/mcp.html`（中英：30 秒接入、令牌步骤、客户端 JSON、curl 示例、工具表由 `analysis_tools`/registry 生成、错误/配额契约、隐私说明）；
   - 用 `check_docs.py` 在 CI 里校验 `docs/help/mcp.html` + `README.md` 的 `tools:begin/end` 表与 registry 一致（类似 PhageAgent 每日 CI）；
   - 可选但推荐：本仓库加 `mcp/` 目录放 `registry/server.json`（MCP Registry）、`.claude-plugin/marketplace.json`（token 作为 `sensitive` userConfig）、`codex/.mcp.json`（`bearer_token_env_var: PVDB_MCP_TOKEN`）、`docs/mcp/index.html` 中文落地页（静态，不接收 token）。这些只是清单文件，零运行时成本，换 AI 客户端的自然分发。
5. **接线上 API 回归**：把 `tests/test_agent_runtime.py` 纳入 CI；另加 `tests/test_agent_runtime_live.py`（可 skip）用 `https://39.106.101.94/api/v1` 验 `api_catalog`/`virus_profile`/`global_search`/`get_sequence`。

### Phase 2 — 站内 LLM Agent（接入现有入口，不新开孤岛）

1. **AgentLoop 接到 `/api/chat` / 站点助手**：现有 `/api/chat`（`4.virus_primer/step5_web_server_PROD.py`）已经收集物种/引物/模块卡片，增加一个"Agent 模式"分支：构造 `ToolRegistry`（站内用 `token_id="in-product"` 但配额由会话/IP 限流），`DeepSeekClient`（复用 `AI_API_KEY`/`AI_MODEL` env 与 SSRF 白名单），`AgentLoop.run()` 返回 `{answer, steps}`；`steps` 中的工具信封渲染为现有卡片/引用链接；`stopped="confirmation_required"` 时转成现有 `/api/agent/plan` 的 plan card（或直接展示待确认调用，用户点 Run 后 `confirm_mutating=True` 重新执行）。
2. **保留确定性 planner 作为回退/安全执行**：`4.virus_primer/agent_api.py` 的 `plan→confirm→run` 继续处理高风险/高成本任务（primer_design、taxablast、evolution、temporal/tdrp）；AgentLoop 的 mutating 工具确认后可直接调用 `POST /api/agent/run`（用 plan_id）或等价 allow-listed 工具，不要给 LLM 直接 shell/URL 能力。
3. **审计与配额**：AgentLoop 每步写 `ai_log.jsonl`（可复用 `agent_api._append_log` 结构：request_id、tool、args_keys、status、duration_ms、output_summary；**不记 FASTA 全文/token**）；站内 chat 已有 nginx `pvdb_llm` 限流；对 MCP 侧 token 的调用日志单独记录 token_id 摘要、字节消耗、401/429。

### Phase 3 — 补齐 PhageAgent 式工具面（按需）

| 工具 | 实现要点（复用现有） |
|---|---|
| `aggregate_dataset(dataset, group_by, filters?, limit?)` / `cohort_report(dataset, filters?, sample_limit?)` | 在 `19.api_gateway` 加 group-by 聚合端点（SQL `GROUP BY` 走现有 SQLite 懒建表）或在 agent 运行时做小样本聚合并标注 `sampled`；group_by 枚举从 dataset catalog 动态生成，避免硬编码 |
| `similarity_search(sequences, ...)` + `get_similarity_result(search_id)` | 复用 `analyze` 的 job 模式或 `metabuli`/`taxablast` 队列：建 `agent_similarity_jobs` 表，提交 MMseqs2/DIAMOND 检索任务，`search_id=sim_<32hex>`、7 天保留；response 带 `status/outcome/count(null until done)/timings`（照 PhageAgent 契约） |
| `submit_task(kind="taxablast"|"evolution"|"fold"|"docking", ...)` | 在 `AnalysisService` 旁加 `JobAdapter` 基类：`submit/status/result/cancel` 统一映射各 job 服务；`TaskStore.kind` 区分，`list_analyses` 统一列出 |
| `reply_analysis(task_id, message)` | 需要"带上下文的 agent session 任务"（Phase 4）：同一 session 重新入队，保留 input/files/events；在只有 analyze 固定 job 之前不要暴露（避免假承诺） |
| `search_proteins` / `family_members` / `get_structures` | 等 P0-1 蛋白家族层和结构搜索/结构 API 上线后注册（`14/15/47` 已有结构数据，`/api/v1` 的 structures 数据集可先做 availability 查询） |
| `plan_local_analysis` 增强 | 加入 Docker/CLI 命令（若发布本地 CLI/容器）与"浏览器 WASM 本地不上传"提示（`/tools/wasm-consensus/`、`/tools/sdt/`、`/tools/phylo/`），按输入规模给耗时/内存提示；仍不执行 |

### Phase 4 — 评测与论文叙事

1. **Benchmark**：用 `22.agent_benchmark` 的 `knowledge`/`agent` 模式跑 AgentLoop（并排 deterministic planner）。记录：tool-call 正确率、最终答案准确率、citation support、faithfulness、拒答准确率、平均步数/延迟、`confirmation_required` 触发率；**不要**把开卷查表的 accuracy 1.0 当 QA 结果（README 已警告）。
2. **与 PhageAgent 的差异化叙事**：我们不仅托管 MCP（token/配额/信封/文档 CI 对齐），还做到：①同一注册表同时服务站内 LLM agent 与外部 MCP；②论据信封绑定我们的 `DATA_VERSION` + 证据等级/来源（curated / GenBank / literature / predicted），并要求引用日期；③确定性 planner（无 LLM）作为可审计回退/执行器；④`plan_local_analysis` 来自同一份 `analysis_tools.json` 参数 schema；⑤任务复用现有 `/analyze/api/jobs` 并保留 `uncertain/` 证据产物。
3. **论文/网页**：`/help/mcp.html` + `/help/implementation.html` 增加 "Agent & MCP" 架构图（浏览器/外部 agent → nginx → agent_runtime → registry → API/analyze）；Methods 里写明 token 生命周期、配额、信封、确认门控与评测方式。

---

## 7. 一定要守住的边界（从三仓库学到的坑）

1. **服务端源码不可得**：PhageScope/PhageAgent 都没有可抄的服务端实现，只能按公开契约自建；不要假设能复用其代码。
2. **许可**：PhaBOX 是 GPL-3.0；PhageAgent 仓库是 MIT（清单/文档，但服务器私有）；PhageScope 仓库 MIT（文档）；论文 CC-BY-NC（PhageScope）。原型全部是新写代码，只借契约/设计。
3. **工具描述就是 agent 的手册**：PhageAgent 每个工具描述写清单位、默认值、上限、null 语义、枚举、异步状态与保留期；我们的工具描述也应保持同样密度（原型已带，但生产化时把 `pagesize` 等命名统一成我们现有 MCP 的 `page_size` 也行——重点是**一致性**，不要同一个概念两套名字）。
4. **别让 agent 自己数数**：PhageAgent 专门做 `cohort_report` / `aggregate_phages` 是因为 LLM 翻页计数不可靠；我们目前 15 工具没有 aggregate/cohort，Phase 3 应补上（先在 `/api/v1` 加聚合）。
5. **配额/字节与上下文**：大结果会撑爆上下文；`fit_payload` 的行裁剪 + `limits.truncated` + note 是必要的；catalog 这类不可裁结构给 80k 预算（现有 mcp_server 已有同款 `CATALOG_MAX_CHARS=80k` 经验）。
6. **确认门控不能省**：任何消耗服务器资源/写状态的工具（submit/cancel/未来 primer design、fold 预测）在站内 LLM 模式下必须 `confirmation_required`，除非调用方显式 `confirm_mutating=True`；外部 MCP 靠个人 token + 配额 + 撤销兜底。
7. **token 不进日志/URL**：`Authorization` header only；静态落地页不接收/不转发 token（PhageAgent 的做法）；`check_docs`/CI 不打印 token。
8. **不要把"一致"写成"验证"**：引用我们的工具证据时按证据等级描述；跨模块 cross-check 只叫 agreement，不叫 validation。
9. **先存测试失败**：`tests/test_agent_interfaces.py` 当前 2 个失败是真问题（7 个 phylo MCP 工具没有文档/示例），生产化时顺手修掉或把 phylo 工具迁进 registry 生成，否则外部 agent 的 `tools/list` 与文档继续漂移。

---

## 8. 附：三轮审读之间的关系

- `PHABOX_SITE_REVIEW_20261217.md`：PhaBOX 网站逐页拆解 → 已落地的 `/analyze/`、参数 schema、output-formats、examples、implementation 页。
- `PHAGESCOPE2_PHABOX2_MCP_REVIEW_20261218.md`：PhageScope 2.0 / PhaBOX2 论文 + PhageAgent 初读 → 数据层/结构层/家族层/污染质检/vOTU/marker/宿主推断/托管 MCP 的优先级清单。
- 本文 `AGENT_RUNTIME_DESIGN_20261218.md`：三个仓库的代码/契约级细读 + **可运行 agent 原型**（15 工具、令牌配额、任务生命周期、托管 MCP、LLM loop、CI 文档检查）+ 生产化四阶段。
- 原型代码：`19.api_gateway/agent_runtime/`（新增，未改动现有文件）；测试：`tests/test_agent_runtime.py`（新增）。

---

*（完）*

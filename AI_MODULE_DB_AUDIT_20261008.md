# 在线网页 AI 模块 × 数据库联通性审查报告

- 日期：2026-10-08
- 范围：`39.106.101.94` 线上站点全部 AI 功能，及其与平台各数据库的实际联通情况
- 方法：本地源码静态审查 + 线上 SSH 实测 + 真实 HTTP 调用 + **直接查库逐条对拍**
- **本次未改动任何源文件**（只读审查）。仅新增本报告。

---

## 0. 一句话结论

**联通得比预想的好。** 站上其实有 **3 套互相独立的 AI**，其中最关键的浮动助手 `/api/chat` **确实深度接入了平台主库**——不是"挂了个 LLM 空壳"，而是把 SQLite 里的真实引物序列、物种分类、媒介-宿主关系、症状照片、站内深链一起注进上下文，**实测输出与库中记录逐条吻合**。

但有两个必须报告的问题：
1. **`/knowledge/` 页面的 AI 没有接平台主库**（它只读 ICTV/DPV/ViroidDB/文献，读不到引物/物种规范表/媒介库）。
2. **线上部署落后于本地**：本地已写好的 P0-5 安全修复**没有部署到线上**，且 literature 服务里**明文放着一把已泄露的 key**。

---

## 1. 站点 AI 模块清单（实测枚举）

| # | 入口 | 后端 | 出现页面 | 上下文(context) | 是否接主库 |
|---|---|---|---|---|---|
| 1 | `/api/chat` | primer-web `:5000` | 5 个静态页 + explorer | `reference_db` / `explorer` / `primers` | ✅ **深度接入** |
| 2 | `/knowledge/query` | knowledge-rag `:5002` | `/knowledge/` 页内嵌 AI Q&A | — | ❌ 仅接外部语料 |
| 3 | `/literature/api/summarize/*` | literature-tracker `:5003` | `/literature/` 页内 | — | ⚠️ 仅接论文摘要 |

承载 `/api/chat` 按钮的页面（实测 grep 全站，已排除 `.bak/.orig_/archive/analysis/oneoff_scripts`）：

- `docs/reference_index.html`、`docs/segmented.html`、`docs/nonsegmented.html`、`docs/submit.html`、`docs/download.html` → 均 `context:"reference_db"`
- `3.virus_explorer/app.py`（线上 `/explorer/`）→ `context:"explorer"`

> 首页 `/`、`/resources.html`、`/photos/`、`/metabuli/`、`/help/` **无** AI 入口（已逐一 grep 确认）。

---

## 2. `/api/chat` 的接地链路（核心，逐项已实测）

后端文件：`4.virus_primer/step5_web_server.py`（线上 `/opt/plant_virus_db/primer_design_server/step5_web_server.py`）。

一次 `/api/chat` 请求会依次拼装以下**真实数据**注入 LLM 上下文：

| 数据源 | 位置 | 用途 | 线上实测 |
|---|---|---|---|
| `primer_database.db` | primer 部署目录 | taxonomy(物种/科/基因组长) + primers(序列) + validation(评分) | ✅ 4,798 物种 / 50 科 / 57,075 引物对 / 4,788 物种 |
| `name_mapping.tsv` | `docs/data/` | 49,305 行俗名/缩写 → ICTV 规范名 别名词典 | ✅ 3.94 MB，线上可达 |
| `dashboard_stats.json` | `docs/data/` | 站点事实表（序列数/物种数/科数/宿主 Top） | ✅ 7.5 KB |
| `virus_vector_merged.json` | `8.plant-insect/` | 媒介-宿主关系 + 传播方式 + DOI | ✅ 2.83 MB |
| `unified_gallery.json` | `docs/data/` | 症状照片（缩略图/原图/说明） | ✅ 2.62 MB |
| `symptom_table.json` | `docs/data/` | 标准症状描述 + 寄主 | ✅ 1.51 MB |
| `/search` @ `:5002` | knowledge-rag | 知识库片段兜底（KB_SEARCH_URL） | ✅ 服务在线 |

**链路关键代码**（线上文件行号）：
- 物种识别：`_extract_species_from_message()` L118-148（n-gram 最长匹配，中英文/缩写通吃）
- 主库取数：`/api/chat` L2269-2301（taxonomy + primers + validation 三段 SQL）
- 跨库取数：`_cross_db_info()` L253-320
- 知识库兜底：L2316-2325

### 2.1 逐条对拍证据（最强证据）

**实验 A — CMV 引物**。向线上 `/api/chat` 提问 "Give me primers for cucumber mosaic virus"，同时用 SSH 直查 SQLite：

| 项 | AI 回答 | 直查库 | 一致 |
|---|---|---|---|
| 规范名 | Cucumovirus CMV | Cucumovirus CMV | ✅ |
| 引物总数 | 9 | 9 | ✅ |
| 类型分布 | 2 PCR / 4 TILED / 3 qPCR | 同 | ✅ |
| 评分分布 | 4 USABLE / 5 NOT_RECOMMENDED | 同 | ✅ |
| PCR#1 序列 | Fwd=CCCCTTGTTTTACGTTGCCAG Rev=GTAACTTCGTTGGCGTGCATT 257bp 75.0 | 完全一致 | ✅ |

**实验 B — TYLCV 引物**。提问 "What is tomato yellow leaf curl virus?"（context=explorer）：

- AI 输出 `Begomovirus coheni`、genome 2752 nt、11 条引物、PCR `GTGGATGTGAAGGCCCATGTA/TCATTCTTCACGGTTGCGGTA` 319bp Score=92.0 RECOMMENDED
- 直查库：**完全一致**（11 条；同序列；同产物长度；同评分）

**实验 C — 防幻觉**。提问 "Xyzzy fictional virus 9999"：AI 明确回 "No primers found… That name isn't in PrimerDB."，**未编造引物**。

> 结论：`/api/chat` **是真的在查库**，不是把问题转给 LLM 自由发挥。数字（4,798/50/57,075/4,788）与库中 `COUNT(*)` 完全一致。

---

## 3. `/knowledge/` 的边界（**未接主库**）

后端：`6.knowledge_rag/api_server.py` + `retriever.py`。

`retriever.load_all()`（L139-146）只加载 5 类文档：

```
ICTV (192) + DPV (363) + ViroidDB (9,691) + Papers (36,799) + Antivirals (1,670) = 48,715 docs
```

**已确认它不读**：`primer_database.db` / `species_canonical.tsv` / `virus_vector_merged.json` / `name_mapping.tsv` / `dashboard_stats.json`（grep 全无命中）。

实测：在 `/knowledge/` 问 "Give me PCR primer sequences for CMV"，它只能从**文献摘要正文**里抠出一对 V166/C563（400bp，来自某篇论文），**给不出平台引物库里那 9 条**。

> 这不是 bug，是设计边界：`/knowledge/` 定位是"文献/分类学问答"，`/api/chat` 才是"平台数据库助手"。但**用户从页面观感上分不出来**，建议老师决定是否统一。

---

## 4. 发现的问题（按严重级别）

### P0-1　literature 服务里明文存放已泄露的 key

线上 `literature-tracker.service`：

```
Environment="LLM_API_KEY=sk-a81b04a3bb0c4ba1ad23ca6469e8fbf5"
```

`SECURITY_REMEDIATION.md` §二.3 **明确点名** `sk-a81b…` 是要吊销的两把旧 key 之一。**它仍在生产环境以明文形式存在并正在使用**（服务文件任何有读权限者可见）。

### P0-2　`/literature/api/summarize/*` 无鉴权，任何人可消耗服务器 key

本地 `7.literature_tracker/api_server.py` 已有 `@require_api_token`（L37-41, 290, 331）+ 白名单校验；**线上版本没有这段**（grep 无命中）。

实测：**不带任何 token** 直接 POST `/literature/api/summarize/paper` → **200 并返回完整 13 字段 AI 摘要**。即匿名访客可无限制调用、烧服务器额度。

### P1-1　`/api/chat` 的 P0-5 修复未部署（SSRF + 匿名用服务器 key）

本地 `4.virus_primer/step5_web_server.py` 有 P0-5 修复（L58-62 常量 + L2229-2240）：**服务端固定 `api_url`、不再回退服务器 key**。
线上版本**没有**：仍 `api_url = data.get('api_url', ...)`（客户端可控 → SSRF），且 `if not api_key: api_key = SERVER_AI_CONFIG.get("AI_API_KEY")`（→ 匿名用户直接白用服务器 key）。

实测佐证：线上 `/api/chat` 传**空 key** 仍返回完整答案（走的正是服务端 key）。

### P1-2　`/knowledge/` 的加固未部署

本地 `6.knowledge_rag/api_server.py` 有 SSRF 白名单（`_llm_url_allowed`）、`MAX_QUERY_CHARS` 限长、cookie `httponly=True`；线上均无。

### P2　无速率限制

nginx 只对提交入口有 `limit_req`（`plant-virus.conf:4,205`），`/literature/api/`、`/knowledge/`、`/api/chat` **均无限流**。`SECURITY_REMEDIATION.md` §四明确要求给前两者加 `limit_req`，未见生效。

---

## 5. 「本地 vs 线上」差异汇总

| 文件 | 线上 md5 | 差异 |
|---|---|---|
| `step5_web_server.py` | `5fc278f2…`（124,648 B） | 缺 P0-5 全部（38 行差异，其余接地逻辑两边一致） |
| `6.knowledge_rag/api_server.py` | —（25,685 B） | 缺 SSRF 护栏 / 限长 / httponly |
| `7.literature_tracker/api_server.py` | — | 缺 `require_api_token` |

> 即：**本地是已修版，线上是未修版**。修复代码都在仓库里，只差部署。

---

## 6. 给老师的建议（待您定方向）

1. **部署安全修复**：把上述 3 个文件同步到服务器并重启对应服务（`primer-web` / `knowledge-rag` / `literature-tracker`）。风险点：`/api/chat` 去掉服务端 key 后，**普通访客需自备 key** 才能用——这是判定语义变更，需您确认是否接受。
2. **吊销并轮换** `sk-a81b…`（及 `.env` 里的 `sk-fe1b9…`），改走环境变量；确认线上 `.env`/service 文件不再有明文。
3. **决定 `/knowledge/` 是否要接主库**：若希望它也能答"某病毒的引物/宿主"，需在 `retriever` 里加主库数据源。
4. 给 `/literature/api/`、`/knowledge/` 加 nginx `limit_req`。

---

## 附：本次实测证据留档

- 线上服务：`primer-web`(:5000) / `knowledge-rag`(:5002) / `literature-tracker`(:5003) / `metabuli-api`(:5004) / `virus-explorer`(:8050) 全部 `active running`
- `/knowledge/stats` → `{"total_docs":48715,"sources":{"ICTV":192,"DPV":363,"ViroidDB":9691,"Papers":36799,"Antivirals":1670}}`
- 站内深链可达：`/primers/search`、`/species/`、`/vector/`、`/photos/`、`/knowledge/` 均 200

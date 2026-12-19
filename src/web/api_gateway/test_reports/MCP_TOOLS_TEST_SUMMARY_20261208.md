# MCP / API 工具全面测试报告 — 2026-12-08

> **2026-12-09 更新**：线上 `suggest` 的 HTTP 500（`TypeError: '<' not supported
> between instances of 'dict' and 'dict'`）已修复并部署；`api_catalog` 全量
> 目录改用 80k 上限，避免 62k 目录被 60k 截断成非法 JSON。最新全量矩阵为
> **87/87**，见 `test_reports/mcp_tools_20261209_210100.md`。下文 85/87 是修复前
> 的历史快照，保留作对照。

范围：13 个 MCP 工具、6 个资源、3 个提示词、72 个 REST 数据集、34 个文档端点、
skills CLI 的 10 条示例命令。示例数据集中在
`src/web/api_gateway/mcp_tool_examples.py`，执行器为
`src/web/api_gateway/mcp_tools_test.py`。

## 结果总览

| 测试面 | 环境 | 结果 |
|---|---|---|
| 13 个 MCP 工具 + 资源 + 提示词（87 用例） | 线上部署 `https://39.106.101.94` | **85/87** |
| 9 个查询工具 + 资源 + 提示词（77 用例） | 本仓库修复版本地网关 `127.0.0.1:5011` | **77/77** |
| 4 个 `agent_*` 工具（10 用例） | 线上 primer 服务 | **10/10** |
| 全 REST 端点（114 个） | 线上 | **114/114** |
| 全 REST 端点（114 个） | 本地修复版网关 | **114/114** |
| skills CLI（10 条示例） | 本地修复版网关 | **10/10** |
| skills CLI（10 条示例） | 线上 | **9/10**（`suggest` 待部署） |
| Agent 接口契约测试 | 仓库 | **7/7** |
| 全仓 pytest | 仓库 | **216 passed / 1 failed**（见下） |

线上 2 个失败均为同一个已修复但尚未部署的问题：`GET /api/v1/suggest?q=CTV`
与 `?virus` 返回 HTTP 500（下游 `suggest` 工具一并失败）。本地修复版已验证 200。

全仓 pytest 的唯一失败是既有的“截断上限登记表”基线过期：
`tests/test_no_silent_truncation.py::test_no_unregistered_truncation_caps`
报告 24 处未登记 cap，均位于本次未改动的构建脚本/旧测试助手
（`scripts/build_global_index.py`、`scripts/build_home_showcase.py`、
`scripts/build_taxa_kb.py`、`virus360.py`、`mcp_test.py` 等）。
新增的 `mcp_tools_test.py` 已按该测试的展示片段规范改写，贡献 0 条新 cap。
其余 216 项测试通过。

## 每个工具的示例数据与覆盖

| 工具 | 用例数 | 覆盖 |
|---|---:|---|
| `api_catalog` | 4 | 全目录、reference、primers、未知模块 |
| `dataset_query` | 13 | 过滤、OR 列表、q、排序、fields、分页、未知列 notes、404/本地参数错误 |
| `get_record` | 4 | 两个真实 accession、refseqs/sequences、未知 key 404 |
| `fetch_document` | 9 | stats、taxonomy、系统树、PAMiR genome、文献年份、virus360、openapi、404 |
| `global_search` | 5 | TYLCV、gene 类型、mosaic、limit 上限、空 q 400 |
| `suggest` | 5 | 部分名、缩写 CTV、前缀、limit 上限、空 q 400 |
| `resolve_virus_name` | 5 | 缩写、俗名、ICTV 名、PVY、无命中 |
| `virus_profile` | 5 | TYLCV、全名、ICTV 名、PVY、空名拒绝 |
| `get_sequence` | 10 | FASTA、JSON、版本号缺省、批量、source、缺失混合、404、格式/数量/source 参数错误 |
| `agent_plan` | 3 | species_lookup、FASTA 引物设计、research；校验 plan_id/确认门 |
| `agent_run` | 2 | 实际执行 species_lookup、`confirm=False` 本地拒绝 |
| `agent_research` | 2 | 2 步预算研究、空主题被拒绝 |
| `agent_log` | 3 | 最近 5 条、limit 下限/上限、审计字段 |
| 资源 | 9 | 6 个有效资源 + 3 个错误路径 |
| 提示词 | 3 | `virus_brief`、`evidence_check`、`dataset_recipe` |

固定示例值（均已在线上快照验证）：`MW365399.1`、`MW080369.1`、
`NC_116488`、`Potyviridae`、`Begomovirus coheni`、`TYLCV`、`PVY`、
`(-)-epicatechin 3-gallate`。

## 测试发现与修复

1. **完整目录返回非法 JSON** — 目录压缩后约 62,472 字符，超过 60k 上限被硬截断。
   修复：`api_catalog`/`pvdb://catalog` 使用 80k 上限
   （`src/web/api_gateway/mcp_server.py:40`、`:311`、`:640`）。

2. **`_cap` 对大结构化结果硬截断** — `phylo/taxonomy`（296k）、
   `literature/years/2024`（1.85M）、`global_search` 100 条（77k）、
   `agent_log` 200 条都会返回不可解析的 JSON。修复：有行列表时逐行裁剪并写
   `meta.truncated/returned/note`；无行列表时返回带 `keys/preview` 的合法 JSON
   信封（`src/web/api_gateway/mcp_server.py:195-264`）。本地已验证：
   taxonomy → `{"truncated":true,"keys":["meta","tree"],...}`，
   literature → 18 行合法 JSON，search → 76 条，agent_log → 123 条。

3. **`suggest` 常见查询 500** — `sorted()` 在得分相同时比较到第 7 元组元素
   （dict），或比较 `None` 与字符串，触发 `TypeError`。修复：显式排序键
   （`src/web/api_gateway/app.py:452-454`）。本地 `q=CTV`、`q=virus` 均 200；
   **线上待部署**。

4. **文档示例失效** — `NC_001926.1` 不在当前序列快照中，
   `compounds/emetine` 返回 404。已全部替换为真实可用的
   `MW365399.1`/`MW080369.1` 与 `(-)-epicatechin 3-gallate`
   （`src/web/api_gateway/mcp_server.py`、`openapi.py`、`app.py`、
   `skills/plant-virus-db/SKILL.md`、`scripts/pvdb.py`）。

5. **`get_sequence` 批量端点结构** — `?accessions=` JSON 返回的 `data` 是列表
   （即使单条）；测试已按真实契约断言，避免把列表当对象解析。

6. **空 research 主题** — 线上返回 400 “needs a non-empty query”，不会编造答案；
   已作为预期的拒绝用例纳入测试。

7. **限流** — 120 req/min/IP 在连续跑矩阵时会触发 429。测试执行器已加入
   429 退避重试；`smoke_test.py` 对公网默认 0.6s 间隔并在 429 后重试
   （`src/web/api_gateway/smoke_test.py`）。

## 复现

```bash
cd src/web/api_gateway

# 全量（13 工具 + 资源 + 提示词），对线上
python mcp_tools_test.py --api https://39.106.101.94/api/v1 --delay 0.35

# 对本地修复版网关
PVDB_API_PORT=5011 PVDB_WARM=0 python app.py &
python mcp_tools_test.py --api http://127.0.0.1:5011/api/v1 \
  --only api_catalog,dataset_query,get_record,fetch_document,global_search,\
suggest,resolve_virus_name,virus_profile,get_sequence,resources,prompts

# 全 REST 端点（114 个）
python smoke_test.py https://39.106.101.94       # 公网，自动 0.6s 间隔
python smoke_test.py http://127.0.0.1:5011 0     # 本地

# 契约测试
cd .. && python -m pytest tests/test_agent_interfaces.py -q
```

报告产物在 `src/web/api_gateway/test_reports/`：
`mcp_tools_<时间戳>.json`（逐用例参数、耗时、响应预览、失败原因）与同名 `.md`。

## 已知限制

- 60k 单结果上限是有意保护上下文；超大文档只能返回裁剪行或合法信封，完整内容
  请直接请求 REST 端点。
- `agent_plan/run/research/log` 由 primer web 服务提供，不属于 `/api/v1` 网关；
  本地只测网关时这 4 个工具会 404（预期）。
- 线上部署仍运行旧 `suggest` 代码；部署本分支后线上矩阵应为 87/87。

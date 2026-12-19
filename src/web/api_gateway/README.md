# src/web/api_gateway — 全站统一 REST API（/api/v1/）

只读 JSON API，把平台全部数据资产以程序化接口开放：参考序列、分类、宿主、引物、
图库、症状、化合物、统计、EVE、抗病基因、宿主-病毒关联、网络、媒介、PAmiRDB、
文献、系统发育、蛋白结构、蛋白组、分离物实体（PVDB-I）。共 **75 个可查询数据集 + 34 个文档端点 + 60 个手写端点**（实测 registry.py，2026-12-09）。

- 线上入口：`http://39.106.101.94/api/v1/`（目录）· `/api/v1/openapi.json`（OpenAPI 3 规范）
- 人类文档：`src/web/site/help/api.html`（`/help/api.html`）
- 服务：gunicorn 127.0.0.1:**5010**，systemd 单元 `api-gateway.service`
- 限流：nginx `pvdb_api` 区，120 req/min/IP，超出 429

## 架构

```
nginx /api/v1/ ──► gunicorn :5010 ──► app.py
                                      ├─ registry.py   数据集注册表（唯一事实来源）
                                      ├─ store.py      SQLite 懒构建查询引擎（cache/*.db）
                                      ├─ openapi.py    由注册表生成 OpenAPI 3
                                      └─ 手写端点       search / compounds / pamir genomes /
                                                       structures species / phylo family /
                                                       literature year / catalog / health
```

- **懒构建**：数据集首次被请求时从源文件（TSV/CSV/JSON）建 SQLite 表到
  `cache/ds_<id>.db`（先写临时文件再 `os.replace`，多 worker 竞争安全）；
  源文件 mtime 变化自动重建 —— **数据月更后无需任何手动操作**。
- **统一响应**：`{"meta": {total, page, page_size, pages}, "data": [...]}` +
  `X-Total-Count` 头；CORS `*`；文档端点带 ETag/304。
- **只读**：全部 GET，无任何写端点；写操作仍在各业务服务（/api/design、/api/chat 等）。

## 本地运行

```bash
cd src/web/api_gateway
PVDB_ROOT=$(pwd)/.. PVDB_API_PORT=5011 python app.py        # 开发服务器
python smoke_test.py http://127.0.0.1:5011                  # 全端点冒烟（顺带预热缓存）
```

`PVDB_ROOT` 默认取模块上一级目录；`PVDB_API_CACHE` 默认 `./cache`（已 gitignore）。

## 部署（阿里云 ECS）

```bash
# 1. 同步代码后，安装 systemd 单元
cp src/web/api_gateway/api-gateway.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now api-gateway
curl -s 127.0.0.1:5010/api/v1/health          # → {"status":"ok",...}

# 2. nginx：plant-virus.conf 已含 /api/v1/ location + pvdb_api 限流区
nginx -t && systemctl reload nginx
curl -s http://39.106.101.94/api/v1/health    # 公网验证

# 3. 文档页：src/web/site/help/api.html 随 src/web/site/ 正常发布
```

首次访问每个数据集会有一次建库延迟（大数据集如 literature.papers ≈ 77MB JSON，
建库数秒到数十秒），之后为毫秒级查询。也可部署后先跑一遍
`python smoke_test.py http://127.0.0.1:5010` 预热全部缓存。

## MCP server（AI 助手直连）

`mcp_server.py` 把 API 包装成 **Model Context Protocol** 服务器，**13 个工具 +
6 个资源 + 3 个提示词**，工具带 MCP annotations（`readOnlyHint` /
`destructiveHint` / `openWorldHint`）：

- 检索：`api_catalog`（目录入口）、`dataset_query`（覆盖全部 72 数据集：
  过滤/搜索/分页）、`get_record`、`fetch_document`（统计/EVE/进化树/化合物详情
  等文档端点）、`global_search`（4.8 万条全局索引）、`suggest`（输入补全）、
  `resolve_virus_name`（通用名 → ICTV 规范名）。
- 复合：`virus_profile`（一次调用拿到 taxonomy/hosts/vectors/primers/symptoms/
  structures/compounds/papers + coverage/provenance）、`get_sequence`
  （按 accession 取真实 FASTA/JSON 序列，最多 20 条）。
- 受控智能体（4 个）：

| 工具 | 签名 | 行为 |
|---|---|---|
| `agent_plan` | `(message, context="mcp")` | `POST /api/agent/plan`，只起草计划，不执行任何工具 |
| `agent_run` | `(plan_id, confirm=True)` | `POST /api/agent/run`；`confirm` 非 `True` 时本地直接拒绝 |
| `agent_research` | `(topic, include_web=True, max_steps=5)` | 先 plan（消息 `research: <topic>`）再 run，120 s 超时；无可执行计划时只返回 plan |
| `agent_log` | `(limit=20)` | `GET /api/agent/log?limit=N`，`N` 夹在 1–200；读取脱敏审计日志 |

资源（客户端可直接挂载，不占工具调用）：`pvdb://catalog`、
`pvdb://catalog/{module}`、`pvdb://dataset/{dataset}`、
`pvdb://stats/platform`、`pvdb://conventions`、`pvdb://sequence/{accession}`。
提示词：`virus_brief`、`evidence_check`、`dataset_recipe`。

智能体端点不在 `/api/v1` 下，而是同一站点的 `/api/agent/*`。`_site_base()` 从
`PVDB_API_URL` 去掉末尾的 `/api/v1`（或 `/api`）得到站点根（例如
`http://39.106.101.94/api/v1` → `http://39.106.101.94`），`_post_json()` /
`_site_get()` 再以站点根访问智能体端点。错误信息只保留 HTTP 状态与服务端
`error`/`message` 字段，绝不回显请求 payload（可能含用户 FASTA 序列）。
审计页：`/agent-log/`（`src/web/site/agent-log/`，noindex 诊断页）。

本地依赖：`pip install mcp requests`。测试：先起 API（或指向线上），跑
`python mcp_test.py http://127.0.0.1:5011/api/v1`（工具/资源/提示词/annotations 共 **23 项检查**）。

**客户端接入**（Claude Desktop / ZCode / Cursor 等，指向线上 API 无需本地数据）：

```json
{
  "mcpServers": {
    "plant-virus-db": {
      "command": "python",
      "args": ["D:/桌面/C-host_classify/plant_virus_db_pipeline/src/web/api_gateway/mcp_server.py"],
      "env": { "PVDB_API_URL": "http://39.106.101.94/api/v1" }
    }
  }
}
```

服务器侧远程托管（可选）：`PVDB_MCP_TRANSPORT=streamable-http PVDB_MCP_PORT=5020 python mcp_server.py`。

设计要点：不给模型堆 221 条 REST path，而是「1 目录 + 2 通用查询 + 5 个高频
查询 + 4 个智能体 + 资源/提示词」；工具 docstring 即模型可见说明书（含 ICTV
命名、filters 规范列名、meta.notes 行为约定）；单次返回截断 60k 字符，
page_size 上限 100 保护模型上下文。

## 分离物实体层 PVDB-I（2026-12-09）

两个数据集：`isolate.entities`（12,008 行，`pk=isolate_id`）与
`isolate.accessions`（33,636 行，`pk=accession`）。三条别名端点：

- `GET /api/v1/isolates` — 默认按 `n_accessions` 降序；支持 `status=active|review`、
  `species_ictv`、`family`、`multi_host`、`q`、`page`、`page_size`
- `GET /api/v1/isolates/{isolate_id}` — 单条实体（`review` 状态同样可查，含 `review_reason`）
- `GET /api/v1/isolates/{isolate_id}/accessions` — 成员 accession，可按 `segment` 过滤

ID 为 `PVDB-I` + sha1-base32 内容哈希，同一快照重建不变；注册表
`data/site/isolate_registry.json` append-only，消失的组标 `retired`。页面路径
`/i/<id>/`，sitemap `/i/sitemap.xml`。口径：≥2 条 accession、物种内同一编号、
单国家；证据级别固定 `sequence_derived`（非保藏凭证）。

## 序列端点（`sequences.py`）

`reference.sequences` 只给元数据；`GET /api/v1/reference/sequence/<accession>`
返回真实 residues（JSON 或 `?format=fasta`），也支持
`?accessions=A,B,C`（最多 50 条）。首次访问按需扫描
`Plant_Virus_Ref.nr.fasta`（~0.5 s）与 `Plant_Virus_Full.fasta`（~5 s）建立
SQLite 偏移索引，写入 `cache/seq_<source>.db`，源文件 mtime/size 变化自动重建。
`source=auto|ref|full` 控制回退顺序；非法 accession 返回 400，缺失返回 404。

## 可安装 Agent Skill（`skills/`）

仓库根目录 `skills/` 提供三套可直接安装的 `SKILL.md`，与 REST API、MCP 组成
「检索接口 + 使用规范」三件套：

- `plant-virus-db`：目录优先的检索流程（api_catalog → resolve_virus_name →
  dataset_query/get_record → fetch_document）、13 个 MCP 工具/资源/提示词、
  过滤/分页/字段裁剪、限流与引用格式；附 `references/datasets.md` 全量数据集
  手册、`scripts/pvdb.py` 标准库 CLI、`scripts/gen_reference.py` 生成器。
- `plant-virus-evidence`：证据分级、`virus360` 的 coverage/provenance 读法、
  快照口径、文献“提及”≠结论、预测结构≠实验结构、缺失记录≠不存在。
- `plant-virus-workflow`：病毒简报/比较/宿主介体/引物组合/抗病毒候选/文献综述
  的多步 SOP 与交付模板。

安装：`python skills/install.py --target claude`（或 `zcode` / `project`），
详见 `skills/README.md`。指向线上 API 即可，无需本地数据副本。

## 加新数据集

只改 `registry.py`：向 `DATASETS` 加一条声明（TSV/CSV/JSON 列表零代码；复合数据写
`records=` 生成器），或向 `PASSTHROUGH` 加文档路径。目录页与 OpenAPI 自动更新。
注意：**数据集 id 必须含点号**（`模块.名称`），它决定 URL `/api/v1/<模块>/<名称>`。

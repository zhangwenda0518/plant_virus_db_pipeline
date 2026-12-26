# PVDP (Plant Virus Database Platform) — agent interfaces

The original five wisp-* skills are native PVDP adaptations inspired by
[Wisp Science](https://github.com/xuzhougeng/wisp-science/tree/37649a83c00ee127ec2fff576b3dbc792a007688).
They cover literature reviews, citation checks and maps, evidence audits and research handoffs.
Hosted tools implement a bounded subset of Wisp's literature parameters (up to ten records)
plus Crossref and Europe PMC. Public queries go to the named providers. When direct arXiv
search is unavailable, plain keyword searches can use OpenAlex's arXiv location filter;
the response identifies the actual source. No desktop automation is imported.

Seven further native workflows cover PDF reading, figure review, journal club outlines, narrative, consistency checks, ontology lookup and analysis planning. Public queries may use NCBI PubMed and EBI OLS. These are web adaptations, not the Wisp desktop runtime.

`skills/biopython/` is a PVDP runtime adaptation of the K-Dense Scientific Agent Skills
`biopython` skill (pinned commit `157fc7be3a4b6784821be0b58fa19d69b26990e0`, Biopython 1.88),
condensed to fit the per-skill injection budget and scoped so PVDP tools stay first for real
database records while Biopython answers cover user-side Python scripts. Upstream `SKILL.md`
and `references/*.md` are kept verbatim beside it; see `skills/biopython/SOURCE.md`.

Three surfaces, one contract:

| Surface | Where | What it gives an agent |
|---|---|---|
| **REST API** | `https://plantvirusdb.top/api/v1` | OpenAPI 3.0.3, 75 datasets + 34 document endpoints + 61 handwritten routes (incl. `/api/v1/<module>/<name>/aggregate`); read-only JSON. |
| **Local MCP** | [`src/web/api_gateway/mcp_server.py`](../src/web/api_gateway/mcp_server.py) | 21 tools (data + aggregate + controlled agent + phylodynamics), 6 resources, 3 prompts; stdio (or streamable-http). |
| **Hosted MCP / agent** | [`src/web/api_gateway/agent_runtime/`](../src/web/api_gateway/agent_runtime/README.md) · `/mcp` · `/api/agent/chat` | 76 tools with personal Bearer tokens, quota, task lifecycle (Analyze/TaxaBLAST/Evolution/fold), similarity search, provenance envelope; see `/help/mcp.html`. |
| **Skills** | this directory | How to retrieve *and interpret* evidence: catalog-first queries, caveats, claim calibration, workflows. |

```text
skills/
├── plant-virus-db/        # retrieval: tools, resources, limits, citation contract
│   ├── SKILL.md
│   ├── references/datasets.md      # generated catalog snapshot (75 + 34)
│   └── scripts/
│       ├── pvdb.py                 # stdlib CLI (catalog/query/record/profile/sequence)
│       └── gen_reference.py        # regenerate references/datasets.md
├── plant-virus-evidence/  # appraisal: tiers, virus360 coverage/provenance, caveats
│   └── SKILL.md
├── plant-virus-workflow/  # multi-step SOPs: brief, compare, hosts, primers, drugs, lit
│   └── SKILL.md
└── install.py             # copy skills into Claude/ZCode/project roots
```

## Install

Skills follow the `SKILL.md` convention (YAML frontmatter `name` + `description`,
Markdown body). Copy whole directories; no build step, no local database.

```bash
python skills/install.py --list
python skills/install.py --target claude    # ~/.claude/skills
python skills/install.py --target zcode     # ~/.agents/skills
python skills/install.py --target project   # <repo>/.claude/skills
python skills/install.py --dest /custom/skills --force
```

Manual equivalent:

```bash
cp -r skills/plant-virus-db skills/plant-virus-evidence skills/plant-virus-workflow ~/.claude/skills/
```

## MCP servers

**Local stdio connector (21 tools):** `api_catalog`, `dataset_query`,
`aggregate_dataset`, `get_record`, `fetch_document`, `global_search`, `suggest`,
`resolve_virus_name`, `virus_profile`, `get_sequence`, `agent_plan`, `agent_run`,
`agent_research`, `agent_log`, plus 7 phylodynamics tools (`phylo_catalog`,
`evolution_temporal_signal`, `evolution_tdrp`, `deeppow_mode_b`,
`evotempo_drt_xml`, `evotempo_bets`, `phylo_job_status`).

**Hosted Streamable-HTTP MCP (76 tools):** the same core tools plus
`aggregate_dataset`, `cohort_report`, `get_structures`, `similarity_search`,
`get_similarity_result`, `list_analysis_tools`, `plan_local_analysis`,
`submit_analysis`, `submit_task`, `get_analysis_status`, `get_analysis_result`,
`cancel_analysis`, `list_analyses`, `reply_analysis`, `export_task_result`. Auth is a personal
`pvdb_ak_...` token from `/help/mcp.html#token`; results use the provenance
envelope (`tool/data/provenance/limits/notes`), failures carry structured error
codes, and task tools follow `queued|working|completed|failed|cancelled`.
The in-product agent endpoint `POST /api/agent/chat` uses the same registry and
requires `confirm_mutating: true` for side-effecting tools.

6 resources: `pvdb://catalog`, `pvdb://catalog/{module}`,
`pvdb://dataset/{dataset}`, `pvdb://stats/platform`, `pvdb://conventions`,
`pvdb://sequence/{accession}`.

3 prompts: `virus_brief`, `evidence_check`, `dataset_recipe`.

```json
{
  "mcpServers": {
    "plant-virus-db": {
      "command": "python",
      "args": ["<path-to>/src/web/api_gateway/mcp_server.py"],
      "env": { "PVDB_API_URL": "https://plantvirusdb.top/api/v1" }
    }
  }
}
```

Requirements: Python 3.10+, `pip install mcp requests`. The server calls the
public REST API; no local data copy.

Verify:

```bash
cd src/web/api_gateway
python mcp_test.py https://plantvirusdb.top/api/v1      # quick 23-check smoke
python mcp_tools_test.py --delay 0.35               # full 87-case matrix
cd .. && python tools/pvdp_agent_demo.py            # 14 application scenarios
```

The full matrix runs every tool with the example data in
`mcp_tool_examples.py`, plus all resources/prompts, and writes JSON+Markdown
reports under `src/web/api_gateway/test_reports/`.

## REST API

- Catalog: `GET /api/v1`
- OpenAPI: `GET /api/v1/openapi.json` or `/api/v1/openapi.yaml`
- New: `GET /api/v1/reference/sequence/<accession>` (JSON or `?format=fasta`),
  batch `?accessions=A,B,C` (max 50)
- New: `GET /api/v1/<module>/<name>/aggregate?group_by=col1[,col2[,col3]]&limit=50`
  (grouped counts, same filters as the dataset; error codes documented in OpenAPI)
- Human docs: `https://plantvirusdb.top/help/api.html`
- Read-only `GET`, 120 req/min/IP, CORS with `X-Total-Count` exposed.

## Verify skills

```bash
python -m pytest tests/test_agent_interfaces.py tests/test_agent_runtime.py \
  tests/test_agent_runtime_phase23.py tests/test_reliability_hardening.py -q
cd src/web/api_gateway && python -m agent_runtime.check_docs   # README + src/web/site/help/mcp.html ↔ registry
python skills/plant-virus-db/scripts/pvdb.py --help
python skills/plant-virus-db/scripts/pvdb.py profile TYLCV
python skills/plant-virus-db/scripts/pvdb.py aggregate reference.refseqs --group-by VMR_Family --limit 5
```

## Maintenance

- Datasets/endpoints: `src/web/api_gateway/registry.py`; catalog + OpenAPI update
  automatically.
- Tools/resources/prompts: `src/web/api_gateway/mcp_server.py`; update
  `plant-virus-db/SKILL.md` in the same commit.
- Dataset reference: `python skills/plant-virus-db/scripts/gen_reference.py
  --base <url>` after registry changes (includes handwritten routes such as `/aggregate`).
- Keep snapshot counts out of the skills; cite the retrieval date at answer time.

---

## 中文说明

PVDP 现在对外提供三套 Agent 接口：

1. **REST API**：`/api/v1`，OpenAPI 3.0.3（JSON + YAML 双格式），75 个数据集 +
   34 个文档端点 + 61 个手写端点；`reference/sequence/<accession>` 取真实序列
   （JSON/FASTA，支持批量）；`<module>/<name>/aggregate` 做分组计数。
2. **MCP**：本地 stdio 连接器 21 个工具（含 `aggregate_dataset` 与 7 个 phylodynamics 工具）；托管 Streamable-HTTP `/mcp` 71 个工具（个人令牌、配额、任务生命周期、相似性检索、provenance 信封），站内智能体 `POST /api/agent/chat` 共用同一注册表，写操作需确认；详见 `/help/mcp.html`。
3. **Skills**：三套可安装的 `SKILL.md`——
   `plant-virus-db`（检索）、`plant-virus-evidence`（证据评估）、
   `plant-virus-workflow`（多步研究流程），外加 `references/datasets.md`
   全量数据集手册和 `scripts/pvdb.py` 命令行客户端。

安装：`python skills/install.py --target claude`（或 `zcode` / `project`）。
MCP 客户端配置见上，无需本地数据副本。

# PVDB agent chain — end-to-end verification

- Started: 2026-12-17T20:14:25Z
- Finished: 2026-12-17T20:14:32Z
- Result: **28/28 checks passed**

| Check | Result | Detail |
|---|---|---|
| `api_gateway_health` | ok | HTTP 200 |
| `api_catalog_lists_aggregate` | ok | modules=28 custom=61 |
| `analyze_service_health` | ok | HTTP 200 |
| `agent_runtime_health` | ok | http://127.0.0.1:2854 |
| `token_admin_create` | ok | HTTP 201 prefix=pvdb_ak_UMrJ |
| `mcp_initialize` | ok | server=plant-virus-db-agent |
| `mcp_tools_list` | ok | 23 tools |
| `mcp_api_catalog` | ok | snapshot=2026-12-07 |
| `mcp_aggregate_dataset` | ok | rows=3 total_groups=81 top={'VMR_Family': 'Geminiviridae', 'count': 2096} |
| `mcp_dataset_query` | ok | total=629 rows=2 |
| `mcp_cohort_report` | ok | total=629 sample=2 |
| `mcp_resolve_virus_name` | ok | first=Begomovirus coheni |
| `mcp_get_sequence` | ok | 6409 chars |
| `mcp_plan_local_analysis` | ok | overrides=1 |
| `mcp_submit_analysis` | ok | task=task_8c2572c7149966eb20446174 job=anl_20261217_201428_6914980b |
| `mcp_idempotent_retry` | ok | same_task=True |
| `mcp_job_completed` | ok | status=completed stages=working:20 → working:20 → working:20 → completed:100 |
| `mcp_analysis_result` | ok | n_classified=1 primary=NC_001367.1 deliverables=3 |
| `analyze_result_payload` | ok | HTTP 200 keys=['blocks', 'data_version', 'engine_version', 'generated', 'job_id', 'manifest', 'ok', 'params'] |
| `analyze_file_summary_tsv` | ok | 373 bytes |
| `analyze_download_zip` | ok | files=['README.txt', 'blocks.json', 'closest_hits.tsv', 'manifest.json', 'orfs.tsv', 'summary.tsv', 'tree.newick', 'uncertain/README.txt', 'uncertain/reasons.json'] |
| `export_task_result_html` | ok | bytes=22913 sha=754ae33c880a |
| `export_task_result_markdown` | ok | file=task_8c2572c7149966eb20446174.md bytes=6220 |
| `export_task_result_csv` | ok | file=task_8c2572c7149966eb20446174.csv bytes=369 |
| `export_task_result_svg` | ok | file=task_8c2572c7149966eb20446174.svg bytes=2527 |
| `export_task_result_json` | ok | file=task_8c2572c7149966eb20446174.json bytes=36396 |
| `mcp_list_analyses` | ok | count=1 |
| `mcp_schema_error_contract` | ok | code=invalid_arguments |

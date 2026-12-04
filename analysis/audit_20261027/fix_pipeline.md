# 20.coverage_audit 管线改造报告（task-6）

日期：2026-10-27 ｜ 执行：pipeline-fix ｜ 审计输入：`analysis/audit_20261027/coverage.md` §3/§5/§6

## 0. 结论速览

| # | 项 | before | after | 验证方式 |
|---|---|---|---|---|
| P1-8 | 维度配比 | 443 检索：vector 408 / host 9 / detection 26（DIM_PRIORITY 截断） | 437 检索：vector 100 / host 100 / detection 50 / management 30，267 物种 | `--dry-run` 对比 + pytest 单测（配额/可复现/四分位） |
| P1-9 | 结构化门禁 | 82 断言 → 30 条 facts（43 条因 `missing_vector` 被挡） | 同批 82 断言 → 73 条 facts（+43），默认开关不变仍 30 | 基线表回放 + 缓存回放 + pytest |
| P2-15 | 抓取成功率 | 尝试 136/394，正文 130（33.0%），94 行被 `skip_known_failure` 直接跳过 | 尝试 394/394，正文 173（43.9%，+33 行），跳过 0 | 同一批 394 行检索结果的策略反事实对比（缓存口径）+ 12 条线上直连实测 |
| P2-16/P2-14 | 字段与口径 | prompt 无 host/传播方式强约束；审计无植物/虫媒口径 | prompt 新增 rule 11/12（`--emphasize-fields`）+ 5 列口径 + `domain_scope` 汇总 + 植物口径日志 | A/B 跑（0 单元格差异）+ pytest |

**未真实调用 DeepSeek API**（本机无 `DEEPSEEK_API_KEY`，调用必 401 且计费）。所有"after"数字来自 `--dry-run`、离线缓存回放、以及单元测试；标注"仅代码就绪"的项见 §7。

## 1. 改动清单（仅动 20.coverage_audit/）

| 文件 | 性质 |
|---|---|
| `20.coverage_audit/supplement/deepseek_search.py` | 新增 `--stratify/--quota/--stratify-plan/--fetch-retries/--antibot-direct`；`--fetch-top` 支持 `all`；新增 `strip_fragment/url_candidates`；作业构造拆成 stratify / legacy 两分支 |
| `20.coverage_audit/supplement/extract_assertions.py` | 新增 `--emphasize-fields/--allow-unstructured-facts/--out-dir/--replay-only`；`select_facts()/struct_gap_of()`；`build_prompt(..., emphasize=)` 追加 rule 11/12；输出加 `struct_gap` 列 |
| `20.coverage_audit/audit_coverage.py` | 新增 `host_domain/vector_domain/plant_scope/host_plant_recs/host_animal_recs` 5 列、`domain_scope` 汇总、"植物口径 coverage"日志段落；**未改**任何既有 `has_*`/`gap_*`/`priority_score` 判定 |
| `20.coverage_audit/supplement/test_pipeline_offline.py` | 新增 31 条离线验收测试（不联网、不调 API） |
| `20.coverage_audit/out/domain_scope/` | 改造后全库审计输出（不动 `out/` 既有基线文件） |
| `20.coverage_audit/out/deepseek/stratify_plan.tsv` | 分层抽样作业清单（280 cells） |

## 2. P1-8 分层抽样（`--stratify`）

**问题**：`DIM_PRIORITY=["vector","host","detection","management",...]` + `[:--max-dims]` 让 vector 抢占配额，实测 443 检索里 vector 408 / host 9（审计 §5 问题 2）。

**做法**：按维度分层，层内按 `priority_score` 四分位分段，配额摊到四段后段内用 `random.Random(f"{seed}:{dim}:q{q}")` 定随机起点做等距系统抽样（seed=20261027）。缺口资格列映射：host→`gap_host`、vector→`gap_vector`、detection→`gap_primer`、management→`gap_literature`（management 缺口即 `n_papers==0`，3,986 种）。

**after（`--dry-run` 实跑输出）**：

```
[stratify] dim=vector     eligible=3854 quota=100 selected=100 quartiles={0:25,1:25,2:25,3:25}
[stratify] dim=host       eligible= 153 quota=100 selected=100 quartiles={0:25,1:25,2:25,3:25}
[stratify] dim=detection  eligible= 391 quota= 50 selected= 50 quartiles={0:13,1:13,2:12,3:12}
[stratify] dim=management eligible=3986 quota= 30 selected= 30 quartiles={0:8,1:8,2:7,3:7}
[stratify] cells=280 species=267 per_dim={'vector':100,'host':100,'detection':50,'management':30} seed=20261027
[jobs] species=267 dimensions=4 searches=437
```

- host 153 种全量入样（100 配额 + 53 剩余由 `--quota host=153` 可覆盖）。
- 同一 seed 两次运行的 plan 文件 SHA1 相同（可复现）；`--quota "vector=5,host=3,detection=0,management=0"` 只选 8 cells。
- 成本：窗口内（至 2026-11-01 00:00）免费；窗口外 `--fetch-top 2` 约 6.55 元、`--fetch-top all` 约 24.04 元。
- 未真跑：真实检索调用本身（无 key），故"事实增量"只能沿用审计的 1 检索≈0.068 条的经验值估算。

## 3. P1-9 结构化门禁放行（`--allow-unstructured-facts`）

**问题**：`extract_assertions.py` 里 host 无 `taxon`、vector 无 `vector_taxon` 的断言被 `struct_check=missing_*` 挡在 `facts_structured.tsv` 外（82 条中 43 条，审计 §3）。

**做法**：`select_facts(rows, allow_unstructured=False)` 抽出门禁逻辑；默认分支与旧过滤逐条等价（host 仍要 taxon，vector 仍要 vector_taxon，detection 仍要 `detection_strength=="targeted"`）。打开后放行但保持 `review_status=need_review` 并写 `review_reasons`，同时新增 `struct_gap` 列标记是否是"靠宽松开关进来的"。

**验证**：
- 对既有 `out/deepseek/extracted_assertions.tsv`（82 行）直接调用：strict **30** 条（vector 20 / detection 10，与基线 `facts_structured.tsv` 30 条一致）；relaxed **73** 条，其中 **43** 条由门禁放行 —— 与审计的 43 条完全对上。
- 端到端缓存回放（83/99 组有缓存、199/394 行）：strict 30 断言 → 14 facts；relaxed → **27 facts（+13）**，日志打印 `13 relaxed by --allow-unstructured-facts`。
- `--replay-only` 强制只读本地 `extract_cache`，缓存缺失即失败，不会静默联网。
- 未真跑：真实抽取 API 调用；facts 也未写进下游库（事实落库仍是 §3 里别人的 1.5 人日任务）。

## 4. P2-15 抓取改造

**问题**：394 行检索结果里 295 行没正文（审计 §5 问题 4）；`fetch_top` 固定、失败不重试、`skip_known_failure` 一刀切、URL 带 `#1#3#1` 锚点。

**做法**：
1. `--fetch-top {int|all}`：`all` = 该次 `--count` 上限（50）。
2. `--fetch-retries N`：每条 URL 的直连重试次数（退避 1s、2s…）。
3. `--antibot-direct`：已知反爬域（EPPO/CABI/Wiley/MDPI/PubMed 之外的 21 个域）**先直连**，失败再付费 Fetch；对 `known_failures` 不再直接跳过。
4. `strip_fragment()/url_candidates()`：直连失败后用去锚点 URL 再试一次（实测 EPPO 带锚点 404、去锚点 200）；失败记录同时写原 URL 与去锚点 URL，避免同源锚点重复付费重试。

**同一批 394 行的策略反事实（缓存口径，`test_fetch_policy_counterfactual` 可复算）**：

| 策略 | 尝试 | 有正文 | 覆盖 | 直接跳过 |
|---|---|---|---|---|
| 旧：`fetch-top 2` + 跳过已知失败 | 136 | 130 | 33.0% | 94 |
| 新：`fetch-top all` + `--antibot-direct` | 394 | 173 | 43.9% | 0 |

**线上实测（12 条旧策略从不尝试的 URL，仅直连 HTTP，无 DeepSeek 调用）**：成功 1/12 —— PubMed 返回 128 字节 bot 墙，EPPO 下载端点 400/404，WUR edepot 的 PDF 解析为空。说明抓取瓶颈已不是"策略"而是**站点反爬/PDF 解析**：剩下的 221 行需要浏览器级抓取（Playwright）或官方 API（EPPO/CABI 需申请 key）。这部分未实现，属审计建议里"接 EPPO/CABI 官方 API"的后续工作。

## 5. P2-16 + P2-14：prompt 补字段与植物口径

**prompt（`--emphasize-fields`）**：新增 rule 11 COMPANION FIELDS（host 维也填 `vector_taxon/transmission_mode`；vector 维也填 `taxon/host_status`；detection 也填 host 与传播方式；引文出现 persistent/semipersistent/non-persistent/mechanical/seed/graft 时不得留空）与 rule 12 VALUE SHAPE。实测同一输入 prompt 由 3,296 字符增至 4,311 字符（+31%）。默认不开时与旧版**逐字节一致**（`test_prompt_default_unchanged_and_emphasize_adds_fields`）。87% 无 mode / 16.5% 无 host 的实际改善率需真实调用才能测，本次未跑。

**口径（audit_coverage.py）**：matrix 由 54 列增至 59 列；`host_domain` 五类（plant 4,939 / animal 47 / mixed 19 / microbe 19 / unknown 153），`vector_domain` 六类（unknown 4,575 / arthropod 517 / none 35 / fungus 32 / nematode 18 / plant 0），`plant_scope=1` 共 4,958 种。已知动物病毒单列：`animal_virus_species` 47 条 + `mixed_animal_virus_species` 1 条（SFTSV）＝ **48 条**，并在日志里给出"去掉这 48 条后的植物口径 4,957 种"。

植物口径 vs 全库覆盖率（`out/domain_scope/coverage_summary.json`）：

| 指标 | 植物口径 n=4,958 | 全库 n=5,177 |
|---|---|---|
| has_ref_sequence | 4,949（99.8%） | 5,168（99.8%） |
| has_complete_genome | 3,327（67.1%） | 3,443（66.5%） |
| has_any_host | 4,958（100%） | 5,024（97.0%） |
| has_vector | 1,328（26.8%） | 1,380（26.7%） |
| has_primer | 4,677（94.3%） | 4,786（92.4%） |
| has_structure | 3,586（72.3%） | 3,696（71.4%） |
| has_photo | 482（9.7%） | 495（9.6%） |
| has_symptom | 793（16.0%） | 813（15.7%） |
| has_dpv | 289（5.8%） | 299（5.8%） |
| has_literature | 1,174（23.7%） | 1,191（23.0%） |
| in_pamirdb | 4,665（94.1%） | 4,666（90.1%） |

**判定式未变的硬证据（A/B）**：`out/_abtest/make_ab.py` 用字符串裁剪剥掉新增口径块的当前文件 = old，当前文件 = new，同一份上游数据同一天跑：

```
rows 5177 / 5177 ; cols 54 -> 59 ; 原 54 列单元格差异 0
summary 差异键：仅 generated_at（时间戳）；新增键：domain_scope
```

（注：上游 `docs/`、`8.plant-insect/` 在工作期间被其他同事更新，`has_vector` 从 2026-10-25 基线的 1,323 涨到 1,374→1,380，所以跨天对比必须用同日 A/B，不能用旧 summary。）

## 6. 兼容性

- 不带新参数时：`deepseek_search.py --from-gap-priority 300 --max-dims 3 --dry-run` 仍是 `species=300 dimensions=3 searches=443`（与审计记录一致，维度 vector 408/host 9/detection 26）。
- `extract_assertions.py` 无新参数时 facts 仍是 30 条、prompt 逐字节一致、输出列只多一个 `struct_gap`（值 yes/no）。
- `audit_coverage.py` 无参数时除新增 5 列与日志段落外，原 54 列与 10 项指标完全一致（§5 A/B）。
- 全部 CLI `--help` 正常；三份脚本 `import` 正常；pytest 31 条通过。

## 7. 仅"代码就绪"、未真跑的项

1. P1-8 真实分层检索（无 key；plan 已生成，可复现）。
2. P1-9 真实抽取回放（只用 83 组缓存子集验证过）；facts 未入库。
3. P2-15 线上抓取增益：缓存口径 +33 行已验证，但真实网络下受反爬限制（12 条实测仅 1 条成功），EPPO/CABI 官方 API 与浏览器抓取均未接。
4. P2-16 字段填充率提升（需真实 API 调用前后对比）。
5. `--emphasize-fields` 与 `--allow-unstructured-facts` 组合的最终入库质量（需人工复核 need_review 队列）。

## 8. 已知局限

- `host_domain` 是 NCBI Host 字符串的多数判定，会误判：`Cymbidium chlorotic mosaic-like virus`、`Cynosurus mottle-like virus`、`Tobamovirus sp.`、`Potexvirus sp.`、`Nepovirus vaccinii` 等 11 例因宿主记录混入 Bos taurus/Ovis aries/Apis/Haemaphysalis 被判 animal；153 个 unknown 多为复合宿主名或高等分类单元。报告只统计不修改基座（基座清洗属 P2-14 后续）。
- SFTSV 因宿主含 Homo sapiens + 蜱 + 啮齿类被判 mixed（plant_scope=1），已单列进 `mixed_animal_virus_species`；若要把 mixed 一律移出植物口径，需产品决策。
- 抓取失败原因已在 `out/deepseek/fetch/failures.jsonl` 累积（60 条），去锚点后同源 URL 合并计数。

## 9. 复现命令

```powershell
$env:PYTHONIOENCODING='utf-8'
cd D:\桌面\C-host_classify\plant_virus_db_pipeline

# 口径审计（输出到新目录，不动基线 out/）
C:\Python312\python.exe -X utf8 20.coverage_audit/audit_coverage.py --out 20.coverage_audit/out/domain_scope

# 分层抽样干跑（看每维配额与 plan）
C:\Python312\python.exe -X utf8 20.coverage_audit/supplement/deepseek_search.py --stratify --dry-run
C:\Python312\python.exe -X utf8 20.coverage_audit/supplement/deepseek_search.py --from-gap-priority 300 --max-dims 3 --dry-run   # 旧行为对照

# 门禁放行（离线回放，不联网）
C:\Python312\python.exe -X utf8 20.coverage_audit/supplement/extract_assertions.py --replay-only --allow-unstructured-facts --out-dir 20.coverage_audit/out/replay_relaxed

# 抓取策略（窗口内免费；窗口外先干跑看成本）
C:\Python312\python.exe -X utf8 20.coverage_audit/supplement/deepseek_search.py --stratify --count 10 --fetch-top all --antibot-direct --fetch-retries 1 --dry-run

# 离线验收测试
C:\Python312\python.exe -X utf8 -m pytest 20.coverage_audit/supplement/test_pipeline_offline.py -q
# -> 31 passed
```

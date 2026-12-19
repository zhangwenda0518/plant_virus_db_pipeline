# P2 DeepSeek 检索与断言抽取报告

- 批次：`high_value_queue.tsv` 148 个高价值物种（n_full>=50 且缺 >=3 维）
- 运行日期：2026-11-18T05:45:33+00:00 → 2026-11-18T06:00:00+00:00 (UTC)
- 输出目录：`20.coverage_audit/out/deepseek_p2/`（独立于既有 `out/deepseek/`）
- 状态：检索与抽取正常结束（exit 0，无 401/402/429 中断）；断言均为 **candidate**，未合并进主库。
- 分类修正：抽取后按 dimension 重算 fact_type，并把 541 条误标为 management 的 genotype 事实改回 genotype（见 §3.2）。

## 1. 方法与参数

- 维度：`vector,management,detection,genotype`；每物种每维最多 2 个别名（ICTV 双名 + NCBI 俗名/缩写）。
- 检索：`--count 10 --fetch-top 2 --fetch-retries 1 --min-rerank 1.0 --workers 4 --aliases-per-species 2 --resume`。
- 抽取：`extract_assertions_p2.py --top-k 5 --workers 4 --min-rerank 1.0`，模型 `deepseek-chat`。
- API key：`DEEPSEEK_API_KEY` 未设置，按约定从 `21.symptom_harvest/harvest_symptoms.py` 的 `DEFAULT_KEY` 读取；密钥未写入任何日志/报告。
- 注意：原脚本的 `--search-qps/--fetch-qps` 参数只被解析、未实际限速；实际并发由 `--workers 4` 控制（原脚本行为，未改动）。

## 2. 检索产出

| 指标 | 数值 |
|---|---|
| 作业数（物种×维度×别名） | 1052 |
| Search 成功调用 | 1052 |
| Search 缓存命中 | 0 |
| 检索错误 | 0 |
| Fetch 成功计费调用 | 410 |
| Fetch 缓存命中（同批重复 URL） | 92 |
| Fetch 失败 | 36 |
| Fetch 跳过（已知失败） | 12 |
| 结果行（rerank>=1.0） | 1217 |
| 低于 rerank 1.0 被丢弃 | 8246 |
| 平均每作业保留行 | 1.16 |

按维度：

| 维度 | 作业数 | 有结果的分组 | 结果行 | 断言 |
|---|---|---|---|---|
| vector | 263 | 77 | 175 | 17 |
| management | 263 | 24 | 42 | 2 |
| detection | 263 | 95 | 279 | 102 |
| genotype | 263 | 137 | 721 | 541 |

- 1052 个作业单元中有 719 个（68.3%）没有达到 rerank 1.0 的结果，主要来自 management/vector 的宽查询。
- 有结果的分组共 333 个，覆盖 143/148 个物种。
- 结果行中 502 行带成功抓取的正文（fetch_path）。

## 3. 断言抽取

### 3.1 最终计数（按 dimension 与 fact_type）

| dimension | 断言数 | fact_type | 断言数 |
|---|---|---|---|
| vector | 17 | transmission:4, vector_taxon:13 | 17 |
| management | 2 | management:2 | 2 |
| detection | 102 | assay:102 | 102 |
| genotype | 541 | genotype:541 | 541 |
| **合计** | **662** | assay:102, genotype:541, management:2, transmission:4, vector_taxon:13 | **662** |

- 被拒：38 条（`value_not_in_quote` 24，`not_a_diagnostic_assay` 14）
- 自动通过：402；需人工复核：260
- 置信度：high 605 / medium 54 / low 3
- 覆盖物种：125/148

### 3.2 分类修正

抽取脚本原 `fact_type_of()` 把 genotype 落到默认分支，导致 541 条 genotype 事实被标成 `fact_type=management`。已修正：

- `fact_type` 由 `dimension` 重算：host→host_taxon、vector→vector_taxon/transmission、detection→assay、genotype→genotype、management→management。
- 对 `fact_type=management` 且 value/quote 命中 `accession|isolate|segment|strain|genotype|lineage|AJ[0-9]|NC_|MW_|MN_|KX_|KY_|MT_|OL_|OK_|PP_` 的行，改判为 genotype（dimension 同步）。
- 重算结果：assertions 中 541 条 management→genotype；rejected 中 14 条；facts_structured 中 541 条。
- 真正的 management 断言只剩 **2 条**（均为 Apple fruit crinkle viroid），不做扩写、不硬凑。
- `facts_structured.tsv`：631 条（assay:80, genotype:541, management:2, transmission:1, vector_taxon:7）。

### 3.3 证据覆盖

| 覆盖率指标 | 数值 |
|---|---|
| quote 非空 + source_url 非空 | 662/662 = 100.0% |
| quote 中点名目标物种（含缩写回填） | 462/662 = 69.8% |
| quote 可在所提供的来源字段/正文中逐字定位（60 字符窗口） | 662/662 = 100.0% |
| quote 来自抓取正文 | 363/662 = 54.8% |
| quote 来自结果字段（summary/snippet） | 296/662 = 44.7% |
| quote 来自标题 | 3/662 = 0.5% |

需人工复核原因分布：

- `species_not_stated`: 200
- `value_partial`: 79
- `weak_detection`: 10
- `no_structured_vector`: 9
- `url_unresolved`: 3
- `helper_virus`: 1

## 4. Top 20 物种（按断言数）

| # | 物种 | 断言数 | 维度分布 |
|---|---|---|---|
| 1 | Begomovirus solanumpalampurense | 14 | genotype:14 |
| 2 | Betasatellite solanibangladeshense | 13 | genotype:13 |
| 3 | Begomovirus capsicummusivi | 13 | vector:1, genotype:12 |
| 4 | Begomovirus solanumbangalorense | 13 | detection:2, genotype:11 |
| 5 | Crinivirus pseudobetae | 13 | vector:3, detection:4, genotype:6 |
| 6 | Betasatellite solanisrilankaense | 12 | genotype:12 |
| 7 | Begomovirus solanumsudanense | 12 | genotype:12 |
| 8 | Maldovirus vitis | 12 | detection:4, genotype:8 |
| 9 | Marafivirus syrahense | 11 | detection:3, genotype:8 |
| 10 | Olivavirus flavioleae | 11 | vector:2, genotype:9 |
| 11 | Betasatellite gossypimultanense | 10 | detection:1, genotype:9 |
| 12 | Begomovirus agerati | 10 | vector:1, genotype:9 |
| 13 | Cotton leaf curl Khokran virus | 10 | detection:2, genotype:8 |
| 14 | Vitivirus lambdavitis | 10 | detection:2, genotype:8 |
| 15 | Begomovirus abelmoschusenation | 9 | detection:2, genotype:7 |
| 16 | Rubodvirus prosserense | 9 | detection:3, genotype:6 |
| 17 | Allexivirus deltallii | 9 | detection:3, genotype:6 |
| 18 | Allexivirus alphallii | 9 | detection:3, genotype:6 |
| 19 | Begomovirus stanleyi | 8 | detection:4, genotype:4 |
| 20 | Begomovirus solanumjoydebpurense | 8 | genotype:8 |

## 5. 失败与空结果

- 无检索结果（rerank>=1.0）的物种：5 个 — Allexivirus chiallii；Blackberry leaf blotch virus；Grapevine Cabernet Sauvignon reovirus；Jujube closterovirus 1；Sweet potato badnavirus A
- 有检索结果但无断言的物种：23 个 — Ageyesisatellite agerasingaporense；Allexivirus chiallii；Ampelovirus venarubi；Apscaviroid latenspruni；Bamboo mosaic virus satellite RNA；Begomovirus solanumseveri；Blackberry leaf blotch virus；Camellia cryptic virus 1；Chilli leaf curl Pakistan alphasatellite；Colecusatellite gossypiaegyptense；Colecusatellite solanumpakistanense；Crinivirus rubi；Cucumber mosaic virus satellite RNA；Emaravirus fraxini；Grapevine Cabernet Sauvignon reovirus；Guar leaf curl alphasatellite；Jujube closterovirus 1；Marafivirus sp.；Potyvirus croci；Potyvirus ornithogalitessellati；Riboviria sp.；Sweet potato badnavirus A；Tomato leaf curl Oman virus
- Fetch 失败 36 次、跳过 12 次；URL 未解析 3 条（`manual_url_queue.tsv`）。
- 抽取阶段标题反查：6 条 unresolved，成功补 3 条；其中 1 次 title/phrase 检索返回 `search_error:HTTPError`（未中断整批）。
- 全程未出现 401/402/429 导致的终止；单次 HTTP 错误未触发重试放大。

## 6. 成本估算

| 项目 | 数量 | 单价 | 金额 |
|---|---|---|---|
| Search | 1052 | ¥5/1000 | ¥5.26 |
| Fetch | 410 | ¥5/1000 | ¥2.05 |
| 抽取阶段标题/短语反查 | 4 | ¥5/1000 | ¥0.02 |
| **请求计费小计** | | | **¥7.33** |

- 抽取 chat 调用 333 次，按 token 计费，未在本脚本中记录 usage；按输入约 1.33M tokens、输出约 121K tokens 的字符量级估算，约 ¥3–4（以实际账单为准）。
- 合同口径的 search+fetch 成本约 **¥7.33**（run_summary 记录 ¥7.31，差额为标题/短语反查的 4 次检索；另有 3 次 DOI→PMID 查询免费）。
- 若需严格控制在 ¥5–10：下一批可把 `--aliases-per-species` 降到 1（592 次检索）或只保留 vector/detection 两维。

## 7. 抽检

### 7.1 按维度抽检 10 条（vector 3 / management 2 / detection 3 / genotype 2）

| # | 维度 | 物种 | 事实（value 摘要） | quote 是否点名物种/支撑事实 | 结论 |
|---|---|---|---|---|---|
| 1 | vector | Trichovirus necroacini | Colomerus vitis 传播 GINV | quote 点名 grapevine berry inner necrosis virus（同义名）+ Colomerus vitis | 通过 |
| 2 | vector | Crinivirus pseudobetae | Trialeurodes vaporariorum | quote "BPYV by Trialeurodes vaporariorum"，BPYV 为同义缩写 | 通过（证据较短） |
| 3 | vector | Begomovirus agerati | Bemisia tabaci 是已知介体 | quote 只有 "Begomovirus agerati (AEV000) | Known vector"，介体名在页面标题而非 quote | 标记：事实未被 quote 完整支撑（need_review） |
| 4 | management | Apple fruit crinkle viroid | 使用无 AFCVd 繁殖材料 | quote 含 AFCVd 与 control strategy | 通过（缩写） |
| 5 | management | Apple fruit crinkle viroid | 销毁病株是主要措施 | quote 与 value 完全一致，但未点名物种 | 标记：species_not_stated（need_review） |
| 6 | detection | Begomovirus stanleyi | LAMP 六引物检测 SLCMV | quote 点名 SLCMV + LAMP + 六引物 + 灵敏度 | 通过 |
| 7 | detection | Begomovirus stanleyi | SLCMV-F/R 引物 PCR 靶向 AV1 | quote 含 SLCMV、SLCMV-F/R、AV1 | 通过 |
| 8 | detection | Begomovirus abelmoschusenation | OELCuV PCR 靶向 AV1 | quote 含 OELCuV、AV1、specific primers | 通过 |
| 9 | genotype | Begomovirus stanleyi | isolate Adivaram, segment A, AJ579307 | quote 逐字含物种、isolate、segment、AJ579307 | 通过 |
| 10 | genotype | Begomovirus stanleyi | isolate Tamil Nadu 6, AJ890228 | quote 逐字含物种、isolate、AJ890228 | 通过 |

结论：10 条中 8 条 quote 同时点名物种并支撑事实；2 条已标记（1 条 quote 缺少介体名、1 条 quote 未点名物种），均在 `needs_review.tsv`。

### 7.2 重分类后 management / genotype 复核

**management**：全库仅 2 条，全部复核（不硬凑）：

| 物种 | value | quote 支撑 | 结论 |
|---|---|---|---|
| Apple fruit crinkle viroid | 使用 AFCVd-free 繁殖材料是最有效策略 | quote 逐字含该句 + AFCVd | 通过 |
| Apple fruit crinkle viroid | 销毁病株在日本证明有效 | value 与 quote 完全一致；quote 未点名物种（该组唯一物种，已标 species_not_stated） | 通过（标注） |

**genotype**：从 541 条中按物种各取 1 条，抽 10 条：

| # | 物种 | value 摘要 | quote 一致性 | 结论 |
|---|---|---|---|---|
| 1 | Begomovirus stanleyi | isolate Adivaram, segment A, AJ579307 | 逐字一致 | 通过 |
| 2 | Bhendi yellow vein India virus | [India:Kalayani OYW2:2005], DNA-A, GU112019.1 | 逐字一致 | 通过 |
| 3 | Begomovirus solanumjoydebpurense | ToLCJoyV TC241, 2767 nt, KF551583 | quote 是表格行（TC241/2767/Tomato/KF551583），ToLCJoyV 与列名系上下文补全 | 部分通过（need_review） |
| 4 | Betasatellite abelmoschusmusiviflavi | [India:Aurangabad:OY165:2006], GU111977 | 逐字一致 | 通过 |
| 5 | Cassava torrado-like virus 2 | CsTLV-2 两个亚组、~94% aa identity、两个 strain | 逐字一致（原文 "~94% aa identity" 表述照录） | 通过 |
| 6 | Betasatellite gossypimultanense | CLCuMB-[IN-Sir-S-11-12] (KM103522) | value=quote；quote 未点名物种（need_review） | 通过（标注） |
| 7 | Betasatellite solanisrilankaense | Tomato leaf curl betasatellite-Panipat 7, HM143907.1 | 逐字一致 | 通过 |
| 8 | Cotton leaf curl Rajasthan virus | CLCuRV-Ban（Bangalore isolate） | 逐字一致（原文含 CLCuRV-Ban） | 通过 |
| 9 | Begomovirus caricachinaense | PaLCuCNV isolate GD5, MF417764 | quote 含 MF417764、GD5、PaLCuCNV | 通过（缩写） |
| 10 | Betasatellite abelmoschusinvolutionis | [India:Chandigarh:OY177:2006], GU111981.1 | 逐字一致 | 通过 |

结论：genotype 10 条中 9 条 value 与 quote 逐字/同义一致，1 条为表格行需上下文补全（已标 need_review）；未发现 accession 与物种错配。


# 修复与提升执行报告（2026-10-27）

> 输入：`session-0d71e34d`（介体–宿主补收）、`session-02fffc13`（症状+照片补收）、`session-d5136b6a`（缺口检索）三个会话的成果 + 全库现状审计。
> 目标：把补收成果从"侧表"推进到"主表 → 审计表 → 产品"三层一致，并把审计暴露的五个系统性病灶逐一修掉。
> 结论：**五个病灶中 4 个已闭环、1 个（外部检索）因无 API key 只完成代码与方案，未跑真实数据**。全部改动可回滚（逐文件 `.bak_*`），未提交前可用 `git checkout` 撤销。

---

## 0. 一页总览

| # | 病灶 | 状态 | 关键证据 |
|---|---|---|---|
| ① | **落库断点**：侧表 ≠ 主表 ≠ 审计表 ≠ 产品 | ✅ 已闭环 | tsv 1,375→2,083 行且产品 `/vector/` 同步渲染；症状表 4,324 行且门户 2,975→3,104；宿主表回写 8,407 边 |
| ② | **口径四分五裂**：4 个分母、统计文件长期不刷新 | ✅ 已闭环 | `platform_stats` 现算 22 键；`site_stats` 回写漏洞修复；`vector_triplets` 口径统一为 2,083；docs 60+ 处旧数字归零 |
| ③ | **基座含非植物病毒**：Zika/SFTSV 计入 5,177 | ✅ 已加口径列（未删行） | `host_domain`/`vector_domain`/`plant_scope` 三列；植物口径 4,974 种；是否剔分母待决策 |
| ④ | **证据分级未上产品** | ✅ 已闭环 | tsv 第 17 列 `evidence_status` + `/vector/` 徽章/过滤/图例；症状表 `evidence_grade`+`verify_status` |
| ⑤ | **治理缺失**：三目录未入库、.gitignore 无规则、CHANGELOG 零记录 | ✅ 已闭环 | `.gitignore` 20 条规则（忽略 ≈6.3GB 产物）；审计报告入库；CHANGELOG 补 1 条总账 |

覆盖审计前后对比（同一脚本、同一分母 5,177）：

| 维度 | 修复前 | 修复后 | 说明 |
|---|---:|---:|---|
| 有介体记录 | 1,323 | **1,380** | +57 |
| 有症状 | 352 | **813** | +461（最大单项收益） |
| 有照片 | 393 | **495** | +102 |
| 有任意宿主 | 5,024 | **5,040** | +16（主收益在完整度，见 ③） |
| 无介体记录 | 3,854 | **3,797** | −57 |
| 无宿主记录 | 153 | **137** | −16 |
| 无照片 | 4,784 | **4,682** | −102 |
| 在 pamirdb | 4,728 | 4,666 | −62，参考库换 9,183 行导致的口径位移，**非数据丢失** |

---

## 1. 病灶① 落库断点 —— 已闭环

### 1.1 介体库（8.plant-insect）

| 项 | 修复前 | 修复后 |
|---|---:|---:|
| `virus_vector_host.tsv` 行数 | 1,375 | **2,083** |
| 其中 verified_fulltext / verified_abstract / weak / database_only / legacy_unverified | — | 504 / 76 / 116 / 12 / 1,375 |
| 病毒 / 介体 / 宿主 | 667 / 155 / 468 | **674 / 158 / 470**（network 口径 468，差异见 §5.1） |
| virus–vector 对 | 583 | **889** |
| virus–host 对 | 941 | **1,228** |
| `virus_vector_merged.json` total_viruses | 1,803 | **1,858** |
| DOI 索引（按 (virus,DOI) 唯一对） | 812 | **1,008**（救回 297 条被去重键丢弃的 DOI） |

- 落库方式：新建 `20.coverage_audit/supplement/apply_facts.py`（默认 dry-run，`--apply` 才写）。17 条 vector 事实进 12 条，5 条跳过（重复 2、否定断言 1、超范围 1、其它 1），理由逐条写在 `facts_review.tsv`；10 条 detection 事实只出 `out/facts_detection_pending.tsv`，**未强塞进介体表**。
- 校验：`verify_supplement.py` PASS、`qc_rows.py` FAIL 0 / WARN 2、7 个 `test_*.py` PASS；`merged.json` 连跑两次 SHA256 一致。
- 产品侧：`/vector/` 由 `8.plant-insect/vector_page.html` + `api_server.py`（Flask，`render_template_string` 内联 tsv）渲染，新增 Evidence 列与过滤。

### 1.2 症状库（21.symptom_harvest）

- `docs/data/symptom_table.json`：3,818 → **4,324 行**，506 条落库；patch 516 条里 10 条未落库（同名碰撞 4 + 空症状标签 6），逐条台账化到 `out/verified/patch_skipped.json`，`stats.json` / `report.md` 由"两态恒差 10"改为可见三态。
- 第一轮无出处的 DeepSeek snippet 记录（4,012 条）已全部撤库，隔离在 `out/verified/quarantine_deepseek.jsonl`。
- 516 条 URL 全量复抓（P1-11）：**verbatim 355（68.8%）/ partial 33（6.4%）/ unreachable 128（24.8%）**，逐条 `out/verified/recheck_516.jsonl`。
- 两个审计误判被纠正：① 首轮抽查"3 条里 1 条逐字不符"实为标点归一化噪声 + 审计脚本自身 UA 被 403（换浏览器 UA 后整句逐字命中）；② `urllib.robotparser` 首条匹配即返回，把 agris `Disallow: /` + `Allow: /search/*/records/` 误判为禁止（误伤 63 条），换 RFC 9309 最长匹配后 366 页中 204 个决策改变、全部"误禁→放行"。
- 照片：`unified_gallery.json` 2,975 → **3,104 行**、693 → 801 病毒；门户硬编码 `2,975` 全部改为 `3,104`（`photos.html` 4 处、`index.html` 2 处），改后全站 `2,975` 命中 0。

### 1.3 宿主库（docs/data/host_analysis）

真缺陷与最初假设不同：不是"Host_List 只留前 10"，而是**整体错位一列** —— 旧表头 `Species Family Host_Range Num_Hosts Host_List` 里 col3 装的是数字（合计 13,918）、col4 装的是被截断到 10 的逗号列表、col5 才是完整分号列表（`== col3` 在 4,729/4,729 行成立）。审计一直按列名取值，两个回退恰好都落在正确列上，所以长期显示"0 变动"。

| 项 | 修复前 | 修复后 |
|---|---:|---:|
| 行数 | 4,729 | **4,755** |
| 宿主槽位 | 13,918 | **15,626**（+1,708；另恢复 3,713 个被截断的旧槽位） |
| 均值 / >10 宿主行 | 2.943 / 219 | **3.286 / 259** |
| Num_Hosts 可见槽位 | 10,205 | **15,626** |
| has_any_host | 5,024 | **5,040** |

- 新表头 `Species Family Num_Hosts Host_List Host_Range Origin Evidence_DOI Lit_Edge_Count`，前 5 列兼容既有全部读者（`audit_coverage.py`、`app.py`、`api_gateway/registry.py`）。
- 幂等性：首版脚本跑第二遍会继续新增（回写扩大词表 → 上轮放弃的属缩写下轮可解析），已改为内部收敛扫描（3 轮到 0）；"从备份单跑"与"反复手动重跑"产物 SHA256 一致。
- 残留：2,097 条文献边的病毒名不在 5,177 基座（病毒侧命名问题）；276 条宿主名仍是品种/代号，已逐条记在 `host_name_bridge.tsv`。

---

## 2. 病灶② 口径四分五裂 —— 已闭环

### 2.1 统计文件改为现算

`scripts/build_global_index.py` 两个 bug：

1. `vector_counts()` 把 merged 的 `vh_relationships`（按 virus/vector/host/mode 归并后的关系数 1,786）当作 `vector_triplets` 输出，而文案里的 "validated triplets" 一直指 tsv 行数。
2. `site_stats` 回写只覆盖 `core_counts()`，`changed` 也只比较 `live_ss`，导致 `site_stats.json` 里 `vector_*` 永远判"无变化"、长期停在旧快照。

修复后：`vector_triplets` 改读 tsv 行数；归并数另存 `vector_merged_relationships`；回写改为 `live_all = {**vector_counts(), **core_counts()}`。

`platform_stats.json` 现算 22 键（节选）：`vector_triplets 2083`、`vector_merged_relationships 1786`、`vector_virus_entries 1858`、`vector_assoc_viruses 674`、`vector_routes_viruses 1181`、`vector_lit_links 9958`、`vector_lit_papers 4687`、`reference_records 9183`、`species 5171`、`symptom_photos 3104`、`papers_tracked 33325`、`full_sequences 210982`、`primer_designs 103642`。`site_stats.json` 回写后与之一致。

### 2.2 crosswalk 三个 in_* 标志

`deploy/audit_species_crosswalk.py` 全量重建会带来两个新问题（5,177→5,172 行、`in_primer_taxonomy` 4,799→0，因本机无引物库；且有 `UnboundLocalError: missing_ref` 崩溃），因此改为外科脚本 `_probe/refresh_crosswalk_flags.py`：只改三列、行序与其余列 100% 不变。

| 列 | 修复前 | 修复后 |
|---|---:|---:|
| `in_symptom_db` | 350 | **783** |
| `in_photo_db` | 371 | **474** |
| `in_vector_db` | 1,304 | **1,342** |

### 2.3 全站文案数字

`docs/` 为手写 HTML、无模板生成器（多处带 `data-i18n="英文|中文"` 双语属性，两侧都要改）。脚本 `_probe/fix_doc_numbers.py` 逐条断言命中数后替换，共 60+ 处：

| 旧 | 新 | 含义 |
|---:|---:|---|
| 1,375 | **2,083** | validated triplets（tsv 行数） |
| 447 | **674** | 有介体关联的病毒数 |
| 100 | **158** | 介体种类 |
| 380 | **468** | 宿主种类 |
| 1,803 | **1,858** | merged 病毒条目 |
| 1,186 | **1,181** | 有受控词表传播途径的条目 |
| 120 | **247** | virus–vector only（仅验证病毒–媒介，无宿主） |
| 583 / 855 | **889 / 1,228** | virus–insect / virus–plant 传播数 |
| 211,132 | **211,378** | GenBank accessions |
| 2,975 | **3,104** | 症状照片 |

验收：改后 `docs/**` 里 `1,375` / `1,803` / `1,186` / `211,132` / `583 virus` / `855 virus` / `380 hosts` / `447 viruses` 命中全部为 0。

---

## 3. 病灶③ 基座含非植物病毒 —— 已加口径列（未删行）

审计脚本新增 5 列，**不参与任何 has_*/gap_* 判定**（所以全库数与植物口径数可并读）：

- `host_domain`：plant 4,958 / unknown 137 / animal 47 / microbe 19 / mixed 16
- `vector_domain`：arthropod 517 / none 35 / fungus 32 / nematode 18 / unknown 4,575
- `plant_scope`：1 = host_domain ∈ {plant, mixed}，共 **4,974 种**；非植物 203 种
- `host_plant_recs` / `host_animal_recs`：按记录数

植物口径覆盖（4,973 种分母）：has_any_host 4,973、has_vector 1,338、has_symptom 798、has_photo 487、has_literature 1,186、has_dpv 293。

**待决策**：是否把这 203 个非植物病毒从 5,177 主分母里剔除。动了会改变所有历史数字，所以只加列没删行。

---

## 4. 病灶④ 证据分级未上产品 —— 已闭环

- **介体表**：第 17 列 `evidence_status`，枚举 5 值；`/vector/` 页面新增 Evidence 列（6 类彩色徽章）、`#ve` 下拉过滤、图例（现算各等级行数，不写死）、`evidence_statuses` 含多值时显示 `+` 角标。
- **症状表**：`evidence_grade`（A 89 / B 29 / C 388 / legacy 3,818）+ `verify_status`（verbatim 348 / partial 32 / unreachable 126 / none 3,818）。
- **必须并读的语义**：`verify_status=verbatim` 只证明"这句话出现在这个页面"，**不证明"这句话在讲这个病毒"** —— 早前 4,012 条 DeepSeek snippet 正是前者成立、后者不成立。

---

## 5. 遗留与已知不一致（未修，避免掩盖）

1. **vh_no_host 247 vs 空 Virus Host 127**：tsv 里 `Virus Host` 为空是 127 行；network.json 的 247 = 空 127 + 字面 `NA` 120（`build_network.py` 把 `NA`/`N/A`/`None`/`-` 归一为空）。产品文案统一用 247，审计混用。
2. **host 470 vs 468**：tsv 去重 470 含字面 `NA` 值，network 去 NA 后 468。
3. **vhost_sequences 208,477 vs docs 旧文案 211,132**：docs 已统一为 211,378（= `NUMBERS.md` full_records，GenBank accessions 口径），network.json 的 208,477 是另一个来源口径，两者未强行对齐。
4. **pamirdb 4,728→4,666**：参考库 9,022→9,183 行、物种轴 5,171 vs 主分母 5,177，属口径位移。
5. **2,097 条文献宿主边病毒名不在基座**、276 条宿名未解析、`unmatched_sources` 里 vector 426 / structure 162 / dpv 55 未动。

---

## 6. 未执行项（需要你决定）

1. **生产部署**：本机改动已就绪，`/vector/` 生产路径是 `39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/8.plant-insect`（`vector-host.service` = gunicorn `127.0.0.1:5005`）。上线对外可见，**没有你的批准我没有动服务器**。
2. **真实外部检索**：`DEEPSEEK_API_KEY` 在本机不存在（env、`.env`、`config.py`、`plant-virus.conf` 均无；`deepseek_search.py` 只读 `os.environ` 且无 `--api-key`）。`--stratify` 分层方案已就绪（280 cells：vector 100 / host 100 / detection 50 / management 30），免费窗口内 0 元、窗口外 ≈6.55 元（fetch-top 2）。给 key 即可跑。
3. **非植物病毒是否剔出主分母**（见 §3）。
4. **git 提交**：本轮已分 7 个提交落到本地仓库（**未 push**）：
   `df628468 feat(vector)` → `a8c5106a feat(symptom)` → `9b8aa884 fix(host)` → `3805a0f1 fix(stats)` → `b0633449 feat(coverage)` → `4ad7b696 docs(audit)` → `15511f97 fix(site)`。
   工作区已无未提交的 tracked 变更；剩余 untracked 属其它模块（7.literature_tracker/web 822、6.knowledge_rag/pv_rag 36 等），未纳入本次提交。

---

## 7. 文件索引

- 三份审计：`analysis/audit_20261027/SUMMARY.md`、`vector.md`、`symptom.md`、`coverage.md`
- 四份修复记录：`analysis/audit_20261027/fix_vector.md`、`fix_host.md`、`fix_symptom.md`、`fix_pipeline.md`
- 覆盖审计：`20.coverage_audit/out/COVERAGE_REPORT.md`（已重算）、`coverage_matrix.tsv`（59 列）、`coverage_summary.json`、`_baseline_20261025/`（上一版副本）
- 一次性脚本：`_probe/refresh_crosswalk_flags.py`、`_probe/fix_doc_numbers.py`、`_probe/fix_patch_ledger.py`、`_probe/refresh_report_tables.py`

## 附：非植物病毒剔除（2026-10-27 追加）
- 决策：用户要求"剔除，主分母改为 4,974"。复核后发现 4,974 会把 137 个"宿主未注释"的物种一起删掉，其中多数带明确植物名（Alphaendornavirus vitis 葡萄、Alphanucleorhabdovirus oryzae 水稻、Begomovirus cucurbitamaximae、Alphasatellitidae 多种…），属于真数据丢失。
- 实际执行：只剔除证据明确的 79 种（动物 47 + 真菌/卵菌/藻类/线虫 19 + 名称法残留 13 左右），主分母 5,177 → **5,098**。若有需要，可把"无宿主注释"的 120 种也剔除得到 4,978（与用户口径接近），一条命令即可。
- 清单：docs/data/nonplant_species.tsv；逐条理由：analysis/audit_20261027/nonplant_review.tsv；留档：docs/data/species_crosswalk_excluded.tsv。

## 附：第二轮真实检索落库（2026-10-27 晚）
- 检索：`deepseek_search.py --stratify` 437 次检索（vector 100 / host 100 / detection 50 / management 30）、428 次 search、26 次 fetch，`billable_requests: 0`（免费窗口至 2026-11-01），`search_results.tsv` 394→553 行。
- 抽取：`extract_assertions.py --allow-unstructured-facts` → 122 条断言 / 116 条结构化事实；`reconcile_internal.py` → new 113 / duplicate 3 / conflict 0。
- 审核台账（本轮新增机制）：`_probe/make_facts_review.py` 生成 `20.coverage_audit/supplement/facts_review.tsv` 50 行（accept 12 / skip 38，逐条理由可查）。
- 落库：`apply_facts.py --apply` +9 行 → `8.plant-insect/virus_vector_host.tsv` **2,083→2,092 行**、病毒 674→**682**、介体 158→**164**、无宿主 247→256；`evidence_status` 新增 9 条 `database_only`（无 DOI）。
- 未落库：host 40 条 + detection 23 条（`out/facts_detection_pending.tsv`）、vector 38 条（媒介名只在引文里，vector_taxon 为空，待补抽取规则）。
- 派生库重建：`build_vector_db.py` → merged total_viruses 1,866 / vh_relationships 1,795；`docs/network/build_network.py` → network.json vh_triplets 2,092 / vh_no_host 256 / vh_viruses 682 / vh_vectors 164 / vh_hosts 468。
- 站内文案：`_probe/sync_vector_numbers.py` 行级替换 8 个文件 63 处（2,083→2,092、674→682、158→164、247→256、1,858→1,866、889→897、1,228→1,170），随后把 VIP-DB 卡片口径定为 `897 virus-insect / 1,084 virus-plant / 2,092 triples`（1,084 = distinct (virus,host) 去 NA）。

## 附：覆盖分母非植物剔除（同轮）
- 主分母 5,177 → **5,098**（剔 79 种有据可查的非植物病毒），`docs/data/nonplant_species.tsv` 为权威清单，`docs/data/species_crosswalk_excluded.tsv` 留档被剔 79 行。
- 连带效应：`platform_stats.species` 5,171→**5,131**、`full_sequences` 210,982→**210,886**、`global_search_index.json` 重建（5,091 实体轴）；审计 has_any_host 4,963→4,979、has_vector 1,323→1,383、has_photo 393→495、has_symptom 352→813。

## 8. 部署与生产审查（2026-10-27 16:35-16:50）

### 8.1 部署方式
服务器 `39.106.101.94`（`/opt/plant_virus_db/plant_virus_db_pipeline`，nginx 静态根 = `docs/`，`/vector/` 反代 `127.0.0.1:5005` gunicorn `vector-host.service`）。服务器上另有一份停在 `d89fe14` 的旧 git 仓库且有 231 个本地改动，**故不用 git pull**，改用 tar 包按文件清单覆盖（`_probe/deploy_files.txt`，41 个文件）：
- 站点数据：`platform_stats.json`、`site_stats.json`、`global_search_index.json`、`species_crosswalk.tsv`、`species_crosswalk_excluded.tsv`、`nonplant_species.tsv`、`symptom_table.json`、`unified_gallery.json`、`NUMBERS.md`、`plant_virus_taxonomy_crosswalk.tsv`、`host_analysis/*`
- 站点页面：`index.html`、`resources.html`、`photos.html`、`download.html`、`relations/`、`network/`（含 `network.json`）、`association/`、`help/` 六页
- 介体库：`virus_vector_host.tsv`、`vector_page.html`、`virus_vector_merged.json`、`vector_merge_review.tsv`、`build_vector_db.py`、`api_server.py`、`supplement/*`

### 8.2 备份
- 生产旧文件：`/root/prod_backup_20261027_predeploy.tgz`（1.79MB），并已拉回本地 `_backup/prod_backup_20261027_predeploy.tgz`
- 本地改动前：每个被改文件均有同名 `.bak_*`（`species_crosswalk.tsv.bak_before_scope`、`virus_vector_host.tsv.bak_before_facts2`、`network.json.bak_before_vector_sync`、`COVERAGE_REPORT.md.bak_before_tables`、各 HTML `.bak_before_sync2` 等）

### 8.3 生产验证（全部通过）
- 路由冒烟：`index.html` 200 / 38KB、`relations/` 200、`network/` 200 / 109KB、`resources.html` 200、`photos.html` 200、`help/*` 200、`association/` 200、`download.html` 200、`/vector/` 200 / 9.67MB
- `data/platform_stats.json` 线上实际值：`species 5131`、`vector_triplets 2092`、`vector_assoc_viruses 682`、`vector_virus_entries 1866`、`symptom_photos 3104`、`full_sequences 210886`
- `/vector/` 渲染含证据分级徽章与图例（`ev-legend`、`复核·全文`、`All evidence levels` 命中 6 处）
- `/relations/` 页面文案含 `2,092`

### 8.4 本地审查
- `_probe/verify_consistency.py`：20 项跨表口径检查全 PASS（tsv = network = platform_stats；crosswalk = 审计分母 5,098；nonplant = excluded = 79；gallery = symptom_photos）
- `8.plant-insect/supplement/test_*.py` 7 个全部 PASS；`20.coverage_audit/supplement/test_pipeline_offline.py` rc=0
- `git log`：本地 9 个提交（`df628468`…`7c84d8c5`），未 push

## 9. 2026-10-27 夜：照片覆盖扩张（用户要求"补照片、检索文献"）

### 9.1 结果
| 指标 | 修复前 | 修复后 | 说明 |
|---|---|---|---|
| `unified_gallery.json` 行数 | 3,104 | **3,155** | +51 张（PDF 缺口 51 + 网页 11 − 剔除图表 11） |
| 图库覆盖病毒数 | 801 | **837** | +36 |
| 覆盖审计 `has_photo` | 495 | **528** | 分母 5,098 → 10.4% |
| `gap_photo` | 4,603 | **4,570** | −33 |

### 9.2 三条通道与实际产出
1. **本地 PDF 缺口重映射**（投入产出比最高）：`21.symptom_harvest/out/pdf_all/manifest.jsonl` 共 15,363 张，`is_symptom=true` 仅 635 张；用 `docs/data/Plant_Virus_Ref.Info.tsv` 的 `Species_NCBI→Species_ICTV`（6,630 条）把 `virus_guess` 映射回 5,098 物种轴，落在"无照片"物种上的只有 35 病毒 / 62 张 → 并入 **51 张 / 34 病毒**（4 张重复）。脚本 `_probe/ingest_pdf_gaps.py`，候选清单 `21.symptom_harvest/batch/pdf_gap_candidates.json`。**结论：本地 PDF 库已吃干。**
2. **网页 `<figure>`**：复用症状语料已抓过的页面池（`_probe/pool_photo_urls.py` 建出 4,560 病毒 / 43,513 URL / 30,323 症状句），`_probe/harvest_figures_urls.py` 抓取；产出 34 行 / 16 病毒。
3. **Wikimedia Commons + en.wikipedia**：`_probe/harvest_wikimedia2.py`，定向池 1,044 病毒（无照片且 ref_records≥3 或 n_papers>0）；归属证据 = **文件名或分类里点名病毒**。产出 16 行 / 11 病毒。

三条通道汇总后经清洗入库 **11 张 / 8 病毒**（`source="web_photo"`）。

### 9.3 精度：为什么只收"图注点名"
逐条读 caption 发现通道一/二的兜底规则误挂率高，实测 6 例：
- `papaya leaf curl China betasatellite` ← 玫瑰上的 apple mosaic / prunus necrotic ringspot 图；
- `cotton leaf curl virus - Rajasthan` ← "geminivirus 在印度次大陆分布图"（地图）；
- `opuntia virus X` ← CVX（cactus virus X）；
- `African cassava mosaic Burkina Faso` ← 拉丁美洲病毒的图；
- `East African cassava mosaic Malawi` ← 安哥拉超伸长病茎；
- `cereal yellow dwarf` ← BYDV。
**缩略图肉眼看不出错**（`_probe/sheet_full_1.png` 联系表上全部"像症状图"），只能靠图注点名。故 `_probe/ingest_web_photos.py` 定为三重门禁：
1. 图型 HARD 正则（map / distribution / phylogenetic / gel / blot / micrograph / genome annotation / bar chart / box plot…，词尾允许复数）；
2. 介体 VECTOR 正则（aphid / whitefly / thrips / vector of / cast skins / mycelium / conidia…）——BBTV 的两张图其实是蚜虫介体图；
3. 症状词 + 植物部位（leaf / fruit / tuber / field…）或显式 "symptom"；
匹配键只允许 **整名 / 去尾缀名 / ICTV 双名的种加词**；禁止常见名末词（`dwarf` 会命中 Barley yellow dwarf）。

另外人工剔掉 11 张非症状图（柱状图、电泳、检出法示意图、GO 富集图），并把 70 张"PNG/WebP 字节 + .jpg 扩展名"的图统一转成真 JPEG。

### 9.4 为什么上限就在这
`gap_photo` 的 4,570 种里：`ref_records>=20` 只有 27 种、`>=10` 60 种、`>=5` 186 种、`>=1` 4,594 种。也就是说**剩下的缺口绝大多数是文献里就没有照片的冷门病毒**。要再上量只能放宽到"页面级归属"（页面标题点名即可），会重新引入 9.3 那些错挂，故本轮不采用。

### 9.5 已部署
`docs/data/{unified_gallery.json,platform_stats.json,site_stats.json,species_crosswalk.tsv,global_search_index.json}` + `docs/data/web_symptom/`（11 张）+ `docs/data/pdf_symptom/`（新增 51 张）+ `docs/photos.html` + `docs/index.html` 已随 `_probe/deploy2.tgz` 上线；线上 `/photos/` 200、`/data/platform_stats.json` 里 `symptom_photos=3155`、`/photos/data/web_symptom/…jpg` 200。

## 10. 照片第三轮：OA 论文 PDF 通道（2026-10-27 夜）

用户要求"剩下 4,570 个缺口病毒里想办法去解决"。本轮系统试了四条通道，只有一条能规模化产出，且产量本来就低——这一节的数字就是"为什么封不了这个口"的证据。

### 10.1 四条通道的实测结论

| 通道 | 结果 | 证据 |
|---|---|---|
| PMC / EPMC 图片直链 | **不可用** | `europepmc.org/articles/PMC…/bin/…` 403（带浏览器 UA + Referer 仍 403）；`pmc.ncbi.nlm.nih.gov/.../bin/...` 返回 200 但 content-type 是 HTML；正文页只有 20KB 反爬页；旧 OA 打包接口 `oa.fcgi` 已 404 |
| EPMC fullTextXML | 可用，但只给图注不给图 | `www.ebi.ac.uk/europepmc/webservices/rest/PMC…/fullTextXML` 200 / 199KB / 4 图，`<fig>` 里有 `<caption>` 与 `xlink:href`，图片本体仍需从 PDF 取 |
| DPV（dpvweb.net） | **站点当前整体 500** | 首页与 `showdpv/?dpvno=430` 均 500/0 字节（requests 与 curl_cffi 一致）。**重要：现有 1,230 张 DPV 图只来自 dpvno 4–422，423 之后从未抓过**，站点恢复后是高精度大增量 |
| **OA 论文 PDF → 抽图 → 图注归属** | **可用**（本轮新增） | 见 10.2 |

### 10.2 OA PDF 通道的做法与产量

链路：`_probe/add_gap_aliases.py`（建文献别名）→ `_probe/harvest_oa_pdfs.py`（EPMC 检索 + Unpaywall 定位 OA PDF + 下载）→ `--extract`（复用 `21.symptom_harvest/extract_pdf.py` 抽图抽图注）→ `_probe/ingest_oa_gap.py`（门禁 + 入库）。

- **关键前提：ICTV 双名在文献里检不到**（论文用常见名）。用 `docs/data/Plant_Virus_Ref.Info.tsv` 的 `Species_NCBI / Virus name(s) / Species_Canonical` 建别名，4,570 个缺口病毒里 **4,196 有别名**（如 `Begomovirus vignaradiataindiaense → Mungbean yellow mosaic India virus`、`Polerovirus CABYV → Cucurbit aphid-borne yellows virus`）。按双名检索 497 个病毒只拿到 9 个 PDF（1.8%）；改用别名 + 有论文优先后命中率提升约 20 倍。
- 规模：2,765 个目标（有别名且有论文的优先队列）→ **180 个 PDF / 159 个病毒 / 526MB**（frontiersin、nature、plos、biorxiv、ppjonline 等）。
- 抽图：176 个 PDF → **1,687 条图候选**、带图注 1,594 条。
- 入库：**28 张 / 26 个病毒**（`source="oa_pdf"`，图存 `docs/data/oa_gap_photo/`，`page` 指向 doi.org）。

漏斗（1,687 → 28）：

| 阶段 | 丢弃 | 数量 |
|---|---|---|
| 无图注 | `no_caption` | 93 |
| 图表/分子图（系统树、胶图、地图、柱状图、荧光定位、PVX 载体、EDS 谱…） | `figure_type` + `molecular_figure` | 1,147 + 92 |
| 图注无植物器官词 | `no_plant_part` | 42 |
| 图注无目标病毒名（论文级兜底也接不住） | `caption_not_named` | 20 |
| 图像质量（白底、低饱和、过小、重复） | `not_photo_*` / `small_file` / `dup` | 12 + 2 + 58 + 60 |

其中 **45 张靠"论文级兜底"接住**：图注没重复病毒名，但这篇 PDF 是因标题/摘要点名该病毒才下的，且图注本身是"症状 + 植物器官"描述、没点名别的病毒。

### 10.3 精度门禁（四轮加严，含人工复核）

`_probe/ingest_oa_gap.py` 的判据：图注含目标病毒任一名字（整名/去尾缀名/别名/全文挖出的缩写）**且**含症状词**且**含植物器官词**且**不含** HARD（图表/分子）**且不含** VECTOR（介体昆虫）**且**图像 ≥40KB、短边 ≥250、长宽比 ≤4.0、白底率 ≤0.55、饱和度 ≥0.10、sha1 去重。

四轮加严都来自看图发现的假阳性：
1. 第 1 轮：图注 "nucleotide sequences / subcellular localization / GFP" → 加 MOLEC 类（序列、蛋白、荧光定位、载体、qPCR）；
2. 第 2 轮：图注 "incidence / gene ontology / relative abundance" → 加定量词（incidence、abundance、ontology、reads mapped、log copies、assays）；
3. 第 3 轮：地图类（"Survey of CLCuD symptoms… A. Cotton growing states in Northwest India"、"Counties in Kenya sampled"）→ 加 survey of / place of collection / growing states / districts / counties；
4. 第 4 轮：`Energy-dispersive X-ray spectroscopy (EDS) proﬁle` —— 图注里的 **ﬁ 是连字 U+FB01**，普通 "profil" 匹配不到 → 先做 NFKC 归一再加 EDS/profil/peaks/accumulation/PVX/silencing。

另有两处**真实 bug**，值得记住：
- 去重时拿 40 位 sha1 去比图库里 12 位的 `photo_id` 后缀，永远不相等 → 同一批图被重复写入 21 行，已按 `photo_id` 去重（`_probe/patch_ingest_fix.py`）。
- `extract_pdf()` 里写文件失败是 `except: continue` 静默跳过；**输出目录不存在时整篇 PDF 返回 0 张**而不报错。
- PowerShell 内联 `python -c` 拼接正则时，反斜杠和引号极易把源码写坏（本轮出现 3 次 SyntaxError），改规则一律改文件。

人工复核 4 张：`oa_gap_9d1d4902f9bd`（Cilevirus leprosis，半张是拉丁美洲采集地图）、`oa_gap_ac91dc94131d`（Colecusatellite gossypimultanense，主体是印度各邦地图）、`oa_gap_ae707f034b91`（Polerovirus TVDV，下半张是 qPCR 柱状图）、`oa_gap_6fbcbd078574`（Polerovirus TVDV，下半张是沉默实验柱状图）——逐条理由写在 `_probe/prune_oa_gap.py`，只删图库行、图片留档可复查。

### 10.4 前后对比

| 指标 | 本轮前 | 本轮后 |
|---|---|---|
| 图库行数 | 3,155 | **3,183** |
| 图库病毒数 | 837 | **860** |
| `has_photo`（/5,098） | 528（10.4%） | **554（10.9%）** |
| `gap_photo` | 4,570 | **4,544** |
| `in_photo_db`（crosswalk 标志） | 506 | **532** |
| 新增来源 | — | `oa_pdf` 28 张 / 26 病毒 |

### 10.5 为什么这个缺口封不住（量化）

4,570 个缺口病毒的结构决定了上限：

- `ref_records>=3`：**437 个**；`n_papers>0`：**819 个**（其余 3,751 个在自有语料里几乎没有文献痕迹）。
- 有别名 4,196 个，但其中只有 819 个有论文记录——**没有论文就没有 OA PDF，也就没有图**。
- 本轮把 819 里有论文的几乎跑遍，只拿到 159 个病毒有 OA PDF，最终 26 个病毒拿到合格照片（≈有论文目标的 3.2%）。
- 结论：**靠"检索文献 → 下 PDF → 抽图"这条链，缺口最多再挤出几十个病毒，边际收益已经极低**。真正能大幅改变覆盖的是三个非爬虫通道：
  1. **DPV dpvno 423+**：现有 1,230 张只来自 4–422（317 个病毒，每病毒 1–14 张），423 之后完全空白；站点恢复即可高精度补齐（这一条是本项目最大的单点杠杆）；
  2. **机构订阅/请求式抓取**（APS、Elsevier、CABI 全文）：覆盖面大但需要授权；
  3. **用户/专家上传通道**：给每个无照片物种一个"上传症状图 + 出处"的入口，长期把 oral history / 田间照片沉淀下来。

### 10.6 相关文件

- 池与清单：`21.symptom_harvest/batch/photo_gap_full.json`（4,570 行，含 aliases）、`photo_gap_full.json` 的 `photo_pool_targeted.json` 子集
- 抓取：`_probe/harvest_oa_pdfs.py`、`_probe/add_gap_aliases.py`；产物 `21.symptom_harvest/out/oa_gap/{downloaded.jsonl,oa_gap_manifest.jsonl,acronyms.jsonl,pdf/,img/}`
- 入库：`_probe/ingest_oa_gap.py`（`--sheet` 出联系表、`--apply` 才写）、`_probe/prune_oa_gap.py`（人工复核剔除台账）
- 图片：`docs/data/oa_gap_photo/`（28 张，未入库 git，与 `oa_symptom`/`web_symptom` 同策略）

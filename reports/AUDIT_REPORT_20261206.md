# 植物病毒数据库平台 · 全库审查报告（审稿人视角）

> **审查日期**：2026-12-06  
> **审查对象**：工作树 `fix/web-ai-db-connectivity` @ `eeb43d68d`（与 origin 同步；710 个已跟踪文件有未提交修改，41,642 个未跟踪文件）  
> **范围**：51 个编号模块目录 + `docs/` 门户 + `scripts/`、`tests/`、部署配置  
> **方法**：7 路只读模块深审 + 主审机械复算；1,152 个 Python 文件语法解析、210 项 pytest、数字门复算、密钥扫描、git 历史/大文件/许可核查  
> **边界**：未登录生产服务器、未联网抓取外部数据库、未逐篇核对原文。凡标“需作者材料”的结论，需要作者提供原始记录才能最终定性。本报告只读审计，未修改任何业务文件。密钥值均已脱敏。

---

## 0. 总体结论

**当前状态：可演示，不可投稿、不可公开。**

平台的广度（45+ 模块、8,787 条参考序列、213,112 条全量记录、多个实体层）和工程留痕（CHANGELOG、审计报告、护栏账本、部分模块自曝局限）是真实优势。但当前公开仓库同时存在四类硬伤：

1. **安全**：公开 GitHub 仓库当前树与历史中含仍在使用的 DeepSeek key、GPU 主机 SSH root 口令、生产 ECS root 口令、旧 NCBI API key。
2. **版权**：6,169 张第三方图片、215 个 PDF、1 个 90 MB 专著 PDF + 41 MB DOCX 随公开仓库再分发，且许可页声明与事实不符；CC BY 4.0 声明与 Bugwood 非商业、Plantwise CC BY-NC-SA 冲突。
3. **数字口径**：平台自带的数字门 `sync_numbers.py` 当前有 6 项 FAIL；`--write` 会把正确的 7,122 张照片改回 3,183、把 103,642 条设计改回 83,830 条去重对；NAR 对比表仍用 2026-11-29 冻结值。
4. **验证链**：宿主分类、媒介“实验验证”、病害 curated、化合物活性、文献挖掘精度、AI agent benchmark、RAG 评测均存在循环验证、同源自评或标签缺失；“validated/curated/benchmark”在多数场景下没有独立证据支撑。

| 维度 | 评级 | 一句话依据 |
|---|---|---|
| 科学问题与资源价值 | B+ | 资源整合面广，确有空白；但多个层是“有数据”而非“有证据” |
| 数据完整性与一致性 | D | 405 条完全重复参考序列、5 条动物宿主、312 条 FASTA/元数据 accession 不对齐 |
| 方法可复现性 | D | 关键 DB 未入库、输入无 checksum、缓存按文件存在跳过、工具模块 0 tracked |
| 统计与验证 | D | 宿主分类 92.5/91.1 硬编码且自认泄漏；媒介 65.7% 未复核；病害门控前精度 11.3% |
| 安全与合规 | F | 公开仓库含现用凭据与版权材料 |
| 工程质量 | C- | 16 个自测失败、2 个语法错误、12,438 个日志/备份入库、7.3 GB tracked |
| 文档与数字治理 | D+ | README / DATA_VERSION / NUMBERS / platform_stats / 页面五套口径互斥 |

---

## 1. P0 — 阻断投稿/公开的问题

### P0-1 公开仓库含现用凭据，且已进入 git 历史

**事实**

- GitHub API 实测 `private: false`、`visibility: "public"`、`pushed_at: 2026-12-04`、仓库约 2.6 GB。
- 当前 HEAD 中仍有：
  - `21.symptom_harvest/harvest_symptoms.py:41`：`DEFAULT_KEY = 'sk-18b0…'`（DeepSeek 风格 key，35 字符），`:48` 作为 `DEEPSEEK_API_KEY` 缺失时的回退值。
  - `36.rna_structure/.zfold_scripts/explore2.py:5` 等 15+ 个 tracked 文件：`connect.nmb2.seetacloud.com:21785` 的 `root` + 明文口令（`wP6u…`）。
- git 历史中仍有：
  - `932364932:USER.md:19`：生产 ECS `root@39.106.101.94` 明文口令（`@ZWD…`）。
  - `3dbbf93e:1.Prepare_plant_virus_pipeline/U1_incremental_update.py:70`：旧 NCBI API key 字面量（`80a4…`）。
- 防再犯机制未拦住：`scripts/check_secrets.py:21` 的硬编码凭据正则要求值 ≥16 位且仅 `[A-Za-z0-9_-]`；12 位含 `+` 的 SSH 口令直接绕过；`.githooks/pre-commit` 只扫 staged diff，不扫历史。

**审稿人质疑**：任何匿名用户 clone 后即可使用平台额度、登录 GPU 主机；这不是“风险”，是已发生的泄露。

**修复（顺序不可乱）**

1. 立即吊销/轮换：DeepSeek key、GPU 主机 SSH 口令（改 key 登录）、ECS root 口令、NCBI key。
2. 排查 2026-10-03 以来的服务器登录日志与 API 用量。
3. `git filter-repo` / BFG 清历史后强推；通知所有 fork/clone 重新克隆。
4. 修复 `check_secrets.py`：覆盖特殊字符、任意长度、SHA256 指纹；把 `KNOWN_LEAKED` 改为哈希；pre-commit + CI 双跑。
5. 敏感凭据只走环境变量/secret manager，禁止默认值回退。

---

### P0-2 版权材料随公开仓库再分发，许可声明与事实不符

**事实**

- `unified_gallery.json` 7,122 条中，6,169 条的 `full` 是**本地路径**，不是外链：
  - Bugwood 3,482（许可字段：`free for non-commercial use with citation`）
  - DPV 1,230（`license=None`，版权属 BSA/原作者）
  - Plantwise 524（CABI，多为 `CC BY-NC-SA 4.0`）
  - PDF 512、Book 325、Web 96（`license=None`）
  - 仅 EPPO 925、Open-i 28 为外链。
- `docs/data/dpv_images` 3,286 个文件 / 162 MB tracked；`docs/data/book_images` 1,130 个文件 / 146 MB tracked。
- `10.virus_photos/15587070.pdf` 90.8 MB、同名 `.docx` 40.9 MB tracked；`.gitignore` 已忽略 PDF/DOCX，但文件早已被 tracked，忽略规则对它们无效。
- 全库 tracked PDF 215 个。
- `docs/license.html:39-47` 写“DPV/EPPO photos link back to the source page instead of claiming redistribution rights”，但 DPV 的 `full` 实际是本地 `data/dpv_images/...`；Bugwood 明确非商业；Plantwise 为 NC-BY-NC-SA。与此同时，`docs/license.html:32` 声称 curated data layers 为 CC BY 4.0。
- `10.virus_photos/README.md:165-167` 自认“其余 3,076 条仍无 license；DPV 版权属 BSA；对外公开发布或再分发前须逐源确认许可”。

**审稿人质疑**：论文若声明“data are freely available under CC BY 4.0”，但仓库内含非商业/NC-SA/无授权图片，属于许可污染；NAR 会要求逐项授权或改为外链。

**修复**

1. 立即从公开仓库移除 PDF/DOCX、DPV/Book/PDF/Web 本地图片；改为外链或仅保留缩略图 + 来源页。
2. 逐图补 `license` / `attribution` / `source_url`；无授权的一律不展示原图。
3. 重写 `license.html`：区分 code / curated tables / third-party images；删除“DPV/EPPO link back”的不实句。
4. 对 Bugwood/Plantwise 建立许可白名单；CC BY 4.0 只覆盖自建表格层。
5. 清史，避免已删除的版权文件仍可从历史取回。

---

### P0-3 数字门 6 项 FAIL，`--write` 会写坏正确值

**事实（只读复算，2026-12-06）**

| 检查 | 期望（NUMBERS/CONFIG） | 实际 | 结果 |
|---|---|---|---|
| DATA_VERSION.VERSION | 2026-11-23 | 2026-12-02 | FAIL |
| platform.species | 5,232 | 5,200 | FAIL |
| platform.full_sequences | 213,112 | 212,549 | FAIL |
| platform.primer_designs | 83,830 | 103,642 | FAIL |
| platform.symptom_photos | 3,183 | 7,122 | FAIL |
| platform.rvpsd_models | 53,240 | 48,795 | FAIL |

- `docs/data/NUMBERS.md:3` 生成于 2026-11-23；`docs/data/DATA_VERSION:14` VERSION=2026-12-02；`docs/lib/site-version.js` 为 2026-12-02；`platform_stats.json` 生成于 2026-12-03。
- `scripts/sync_numbers.py:47-57` 把 3,183 照片、83,830 引物、53,240 结构写成 `CONFIG` 常量；`:430` 的 `--write` 会把这些值写回 `DATA_VERSION`/`site-version.js`/`platform_stats.json`。也就是说，修复动作本身会**抹掉 7,122 与 103,642 的正确口径**。
- README/站点/数据的多套数字：
  - 照片：README 3,183；模块 README 7,121；实际 JSON 7,122；首页却写“7,122 DOI-linked”（实际 871 条有 DOI）。
  - 化合物：`compound_index.json` 1,670；首页 1,695；help 1,697（1,670 curated + 27 inducers）；27 个 inducer ID 悬空（见 P0-7）。
  - 结构：`structures_best.json` 14,508；`structures_index.json` 48,795；README 50,707；NAR 表 53,240；审计表 23,118。
  - 物种：DATA_VERSION 5,232；platform_stats 5,200；canonical 5,107 vs README 5,115；其中 99 行 canonical 为空。
  - 媒介：README 1,803 病毒 / 2,092 三元组；TSV 1,795 关系 / 682 病毒；合并 JSON 1,792 关系；NAR 表 1,795 / 682。
- `nar_compare/comparison/README.md` 明确写“numbers here are the 2026-11-29 freeze”“Before submission: re-run against final DATA_VERSION”，但表内仍用旧值（3,076 photos、53,240 models、1,795 relations）。

**审稿人质疑**：同一指标在摘要、表格、图注、网页、API 五个位置不一致，审稿人无法判断哪个是“结果”；更严重的是数字门会把错误值固化。

**修复**

1. 建立单一 registry：`key, value, definition, source_file, computed_at, owner`；所有页面/表/README 从 registry 渲染。
2. `sync_numbers.py` 改为纯 check（不写），删除 `CONFIG` 硬编码；把 103,642（设计）与 83,830（去重对）拆成两个 key。
3. 数字门扩到模块 README、NAR 表、`docs/data/*.json`、图注；CI 阻断。
4. 先人工裁决：照片 7,122；引物 83,830 去重对 / 103,642 设计；结构按“best model / all models / uniprot targets”三个 key；物种 5,232 标签 / 2,616 MSL41 正式种。

---

### P0-4 参考层“非冗余”含 405 条完全重复，且混入非植物病毒

**事实（主审复算）**

- `docs/data/Plant_Virus_Ref.fasta` 8,787 条；按序列 md5 去重后 8,575 条 → **193 组 / 405 条完全重复**（4.6%）。例：`NC_083851.1` 与 `BK010826.1`、`NC_077800.1` 与 `KY867751.1`。
- 5 条明确非植物宿主记录：
  - `PX733330.1` Bat astrovirus（complete genome，host=bat）
  - `PX942074.1` Tobamovirus sp.（host=Bos taurus）
  - `PX941720.1` Potexvirus sp.（host=Bos taurus）
  - `PX703877.1` Phenuiviridae（host=bat）
  - `PZ726164.1` Bean leaf curl Madagascar virus（host=Homo sapiens）
- FASTA 头与元数据不对齐：8,787 条中 **312 条** FASTA 头无版本后缀（如 `AF028004`），元数据为 `AF028004.1`；仅按版本号字符串 join 会丢 312 条。长度字段本身 0 mismatch（去版本后可匹配）。
- `Segment` 字段 54.4% 为空，且命名不统一：`RNA1/RNA2`、`DNA-A/DNA A`、`A`、`S/L` 并存；影响分段病毒的引物、共识、结构映射。
- 字段缺失：Host 13.9%、Geo_Location 20.4%、Collection_Date 37.8%。
- 深审补充：`.cache/gcluster/final.cluster.ref_info.tsv` 仅 8,464 条（旧簇），与发布 8,787 仅交集 6,941；V1 补收 1,112 条绕过聚类直接 append；RefSeq 代表全保留。
- `A2_merge_vhost_vhdb.py:117/155` 用 `unique(subset=["Acc_NoVersion"], keep="first")` 把多宿主压成单宿主；`:133-137` 对 VHDB-only accession 直接追加 `.1` 版本号（伪造版本）。

**审稿人质疑**：称“non-redundant reference”但 4.6% 完全重复；称“plant virus”但含 bat astrovirus；分段字段不可用于分段分析；accession 版本不一致使外部复现失败。

**修复**

1. 写盘前全局 md5 去重；保留重复组清单与代表选择理由。
2. 非植物记录逐条移除或明确标注为 outgroup；补 bat/vertebrate 词表，取消“植物科即豁免”。
3. FASTA header 统一为 `accession.version`；或发布 `accession_map.tsv` 并写进 README。
4. 统一 `Segment_std`（RNA1/RNA2/DNA-A/DNA-B…），把原始值保留为 `Segment_raw`。
5. 多宿主保留长表 `(accession, host)`；版本号只用 NCBI 实际值，缺失留空。
6. 重跑 V1 → F4/G2 → merge，输出“聚类前/后/补收”三分账。

---

### P0-5 宿主分类的“验证”是循环的

**事实**

- `1.Prepare_plant_virus_pipeline/C4_clean_all_tsvs.py:451-482` 先从 Insecta/Arachnida/Fungi/Animal_other/Aves 删除植物病毒记录，再在 `5.host_classify/1_cross_kingdom_overlap.py:26-28` 排除 `cross_species` 统计“跨界少”。先删再统计，不能作为独立验证。
- `5.host_classify/15_plot_two_level_genus_clusters.py:240,374` 把 `92.5% called / 91.1% all` 硬编码进图注；`31_validate_network_delivery.py:128` 仍引用该值。
- 项目自己的 `5.host_classify/network_two_level_20261108/audit_inputs/classifier_accuracy_REVIEW.md` 自认：
  - “标签质量：真值与建库同源，存在共享标签错误”
  - “开集属级 false-call 46–54%”
  - “HMM 评估泄漏：冲突解决器用的 HMM 训练集包含这 200 条测试基因组，属乐观估计”
  - “57 个属种界仍是兜底”
- `3_host_probability.py:64-105` 的 P(host|taxon) 是记录频率 + 熵置信度（`熵 × (1-exp(-n/5))`），阈值 0.8/0.4 无校准；9 步分析中没有 held-out 准确率、AUC/ECE 或 genus/family 基线。

**审稿人质疑**：论文若把 92.5% 作为分类器准确率，属于不可复现的硬编码；若把“跨界重叠低”作为独立验证，属于选择后统计。审稿人会要求 leave-one-out/时间切分、基线、置信区间，并解释 46–54% 开集 false-call 对宿主推断的影响。

**修复**

1. 删除图注硬编码；所有指标从评估 JSON 读取。
2. 报告 L7 前后两张矩阵；L7 仅作敏感性分析，不作主结果。
3. 补 held-out（按病毒/按时间）、AUC/ECE、属/科基线、混淆矩阵。
4. 明确 P(host|taxon) 是“记录频率”而非“感染概率”。

---

### P0-6 媒介层：“实验验证”被综述/教科书 DOI 兜底，合并 JSON 不可复现

**事实**

- `8.plant-insect/virus_vector_host.tsv:15`：Rice tungro bacilliform virus + *Laodelphax striatellus* + `10.1016/j.jviromet.2010.09.004`。RTBV 由叶蝉（*Nephotettix*）传播，*Laodelphax* 是飞虱；该 DOI 是方法文。
- 208 个病毒共用 `10.1016/j.molp.2023.02.007`，244 个共用 `10.1016/B978-0-12-800172-1.00004-5`（专著章节）；65.7%（1,375/2,092）行 `legacy_unverified`。
- `virus_vector_merged.json` 中 Tobacco mosaic virus 的 `relationships=0`，而 `virus_vector_host.tsv:307-309` 有 3 条、备份 JSON 也有 3 条；TSV 去重 1,795 条 vs JSON 1,792，差额恰为 TMV 的 3 条。用工作树脚本内存复算得 2,984 卡/4,851 匹配边，JSON 却是 3,789/6,142，说明产物不是当前代码+输入生成。
- `build_vector_db.py:110-119` 把 `semipersistent` 因包含 `persistent` 归为 Persistent (circulative)；`:356-359` 对同名 WUR 只保留首个 vector_label，21 组重名中 10 组 vector_org 冲突，与 README“不自动合并”相反。

**审稿人质疑**：把“被引/检出”写成“可传播”，把综述当逐条证据；合并 JSON 与源表矛盾；传播模式编码错误。媒介层是论文最容易被打的层。

**修复**

1. 每行补 `evidence_sentence` + `experiment_type`（传播试验/仅检测/仅文献提及）；限制单 DOI 复用上限。
2. 重建 JSON 并做 `JSON↔TSV` 关系数断言；固定输入哈希与构建 commit；TMV 类丢关系 CI 拦截。
3. 传播模式先归一再分类；WUR 同名冲突隔离并显示两说。
4. 未复核行不得进“实验验证”视图；页面明确“文献支持”与“实验验证”分层。

---

### P0-7 病害/症状/化合物三个 curated 层的“curated”名不副实

**病害**

- `31.disease_entities/merge_curated_v3.py:61` 把 EPPO 俗名并入直接写 `"evidence_status": "curated"`；v5 的 252 条 curated 中 248 条 `source=EPPO`，而 `docs/diseases/index.html:265` 称“all 364 supported/candidate links were manually re-reviewed”。
- 同名实体拆链：D00331 “Rose rosette” / D00642 “Rose rosette disease”；D00418 “Tomato spotted wilt” / D00693 “Tomato spotted wilt disease”。
- 页面自曝：150-link 分层审计“门控前严格精度 11.3%”；门控后 supported 88.9%、candidate 28.5%，但默认视图还包含 248 条未审计的 EPPO curated。

**症状**

- `docs/data/symptom_table.json` 仍有 1,208 行 `source=deepseek_search`、`verify_status` 为空；`21.symptom_harvest/README.md:130,148` 已声明“整批撤库/删 4,012 条”。
- 38 模块 `build_index.py:668,762` 中除 97 条外均 `needs_review=False`，这些未核行进入默认鉴别路径。
- 照片层：7,122 条中 540 条 `virus` 为空；PDF/Book 的病毒名由图注正则抽取，出现句子碎片；347 条 PDF 图注被替换为模板句。

**化合物**

- `docs/data/compound_index.json` 共 1,670 条，最大 ID `PVDB-C01670`；`inducer_index.json` 79 条中 49 条回链化合物，其中 **27 条指向 `PVDB-C01671–01697`，在 compound_index 中不存在**。
- 因此 README/help 的 1,697（1,670 curated + 27 inducers）、2,084 关联、392 PubChem 均不可复现（多出的 27/29/7 恰等于未落库诱导剂）。
- 1,041 行显式活性中，43 条 `over/less than` 只存 value 无 qualifier，44+11 条为区间；ChEMBL 5,655 条中 5,395 条为动物病毒（HIV-1 1,959、Flu A 580、SARS-CoV-2 556），API 默认不过滤。

**审稿人质疑**：把规则并入叫“人工复核”，把撤库数据留在默认路径，把未落库实体写进 KPI；三者都会被视为数据完整性问题。

**修复**

1. 病害：EPPO 另设 `eppo_datasheet` 层；curated 只留人工 verdict=true；按同义词簇归并；报告默认视图的 post-gate precision。
2. 症状：补 `verify_status`/证据等级；未核行默认排除；`/differential` 明示来源层；PDF 标签逐条人工确认。
3. 化合物：重跑 27 个诱导剂导入并加 FK 断言；否则撤回 1,697/2,084/392；bound 存 `>=/<=`；ChEMBL 默认 plant scope。

---

### P0-8 AI/文献/评测层的“准确率”不可采信

**文献挖掘**

- 历史自审计 90%/82.5%/92.5% 是 README 的核心卖点，但：
  - `1.Prepare_plant_virus_pipeline/data/host_literature_audit_sample.json` 的 60 条 `label` 全空；
  - `11.antiviral_genes/mine_resistance_literature.py:1278` `AUDIT_VERDICTS={}`；
  - `docs/data/impact_literature.json:31` 的 judgments 文件缺失；
  - `docs/data/literature_mining_audit.json:3` `auditor="session reviewer"`。
- 产量损失：README 165 声明，`impact_literature.json:45` hits=165 但 claims=167；qualitative 100/percent 64/currency 3，39 条无 crop；货币无币种/年份。
- ePing：`51.outbreak_context/normalize.py:230-244,349-356` 从标题猜国家；`out/context.db` 5,766 条 `G/SPS/N/<ISO3>` 通知中 **2,161 条 country_iso3 与代码不一致**（如 BRA/2557→KEN），2,113 条为空。

**Agent benchmark**

- `out/agent_benchmark_report.md`：155 题，六族 accuracy 全 **1.000**，结构化任务 avg citations **0.00**、faithful **0.045**；路由 `species_lookup` 115/155。
- `run_eval.py:667-671` 把工具返回的结构化结果直接当答案；数据集由仓库自己的表生成（taxonomy/host_vector/structures/onekp 均来自同一批 Ref/TSV），等于开卷查表。
- 无 BM25/检索基线，无人工金标准；`unanswerable` 由名称变异生成。

**RAG**

- `6.knowledge_rag/eval_e2e_rag.py:146-160` 用 `deepseek-chat` 判分；`audit_eval_dataset.py:120-127` 同模型审计；`eval/human_validation/annotation_kit.tsv` 121 行人工列全空。
- 0.798 正确率 / 0.032 幻觉率是同模型自评，不是独立金标准。
- `api_server.py:1396-1412` 只校验 `[N]` 在 `1..len(fragments)`；DPV/ICTV/ViroidDB 来源无 URL/页码；421 个 DPV 文件仅 365 个唯一标题。
- `api_server.py:1040-1046` 检索片段直接拼进 user message，无边界/隔离，存在 prompt injection 风险。

**审稿人质疑**：1.000 的 benchmark 不是 benchmark；同模型自评不是验证；引用编号校验不是引用支持。

**修复**

1. 公开逐条 label/verdict、双人标注与 κ；已审/未审分列。
2. Agent benchmark 改为 knowledge-only + 检索基线 + 引用支持率；结构化查表另列为“功能测试”，不计入 accuracy。
3. RAG 用独立判官 + 100–200 题双人盲标；报告 κ/CI；引用做 chunk 级 entailment，DPV 带编号/section/URL。
4. ePing 优先解析通知号 ISO3，文本仅回退；加回归样例。

---

### P0-9 质量门红：16 个自测失败、2 个语法错误、方法页被删

**事实**

- `python -m pytest -q tests`：**16 failed, 179 passed, 14 skipped, 1 xfailed**（210 collected，150.73s）。
  - `test_static_parity`：植物科 81 vs plant_scope 82；属计数 52 vs 53；骨架计数不符。
  - `test_taxa::test_by_name_index`：5,513 vs 5,512。
  - `test_relations_assertions`：实体页缺三列传播证据/evidence KPI；Explorer 资产缺失。
  - `test_homepage_markup`：`docs/help/index.html:264-266` 未闭合 i18n 属性。
  - `test_symptom_differential`：family 空串 vs `Unassigned`。
  - `test_virus_evidence_prompt`：4 项证据包/引用断言失败。
- 2 个 tracked Python 语法错误：
  - `3.virus_explorer/_chain_time.py:17`
  - `_nightfix_20261129/_patch_app_404.py:19`
- `docs/methods.html` 在工作树被删除（HEAD 仍有 51 KB），`plant-virus.conf:47-49` 新增 301 → `/help/`；但 README 仍列 `/methods.html`，静态托管/旧链接会 404 或丢锚点。
- 7 个被门户/README 宣传的模块 **0 tracked 文件**：
  - `42.wasm_consensus`、`43.sdt_wasm`、`44.phylo_synteny`、`19.api_gateway/shim_web`、`45.taxablast`、`46.explore_hub`、`26.serratus_explorer`
  - `docs/tools` 有 13,769 个未跟踪文件；`docs/taxablast` 0 tracked。
  - 新克隆无法复现 `/tools/wasm-consensus/`、`/tools/sdt/`、`/tools/phylo/`、`/tools/taxablast`、`/explore/`。

**审稿人质疑**：作者自己的测试是红的；方法页在仓库里不存在；宣传的工具源码不在仓库。NAR 的 “availability” 声明会被直接质疑。

**修复**

1. 修 16 个失败测试；CI 强制绿。
2. 删除/修复 2 个语法错误文件；加 `python -m compileall` 门。
3. 恢复 `docs/methods.html` 或完成 301 + README/导航更新。
4. 把 7 个工具模块纳入 git（或明确标注“未随仓库发布，仅线上部署”）；至少提交构建脚本、依赖锁、测试与版本。
5. 删除 `30.doadking`（0 字节 tracked 文件）与 `26.serratus_explorer` 死目录，或标注归档。

---

### P0-10 关键产物未入库，复现链断裂

**事实**

| 产物 | 状态 | 后果 |
|---|---|---|
| `4.virus_primer/primer_database.db` | 不存在，`.gitignore:5 *.db` | 引物站无法从克隆启动；66,891 RECOMMENDED 无数据可复算 |
| `12.pamirdb/data/pamirdb.sqlite` | 本地有；`predictions` 92 条 / 7 病毒，无 `predictions_v7` 表 | README 称线上 218,466 条；生产 DB 未入库/未 import |
| `18.homology_modeling` 模型 | 只存脚本，模型在 `246` | 16,564/16,573 无法本地复现 |
| `42-46` 工具 | 0 tracked | 新克隆缺 5 个工具 |
| `23.protein_annotation/analysis` | 0 tracked；回退 `sample_data` | 新克隆页面显示 SAMPLE DATA |
| `50.sra_surveillance` DB | 未入库；`build_surveillance.py:24` 硬编码 `/home/zhangwenda/plant_virus_mining` | Dashboard 数字不可核 |
| 输入快照 | 无 sha256/下载日/命令 | 277 GB AllNucleotide 等无法重建 |

- 缓存机制按“文件存在”跳过（`2.Build_plant_virus_db/build_virus_db.py:271-287/328-339`），输入变了仍可能复用旧库。
- VMR 版本不一致：主链 20260320；`5.host_classify` 20260729；`run_all.sh:195` 固定 20260320。
- 全库无 `_manifest.json`/checksum；`requirements.txt` 仅 10 个包，缺 Flask/FastAPI/Bio/Torch/Qdrant；`pixi.lock` 只覆盖 primer。

**审稿人质疑**：NAR 要求 “available without restriction” 和可复现；当前关键 DB 不在仓库，数字无法从发布物复算。

**修复**

1. 每次 run 生成 manifest：输入 URL/日期/SHA256、命令、工具版本、seed、输出 hash。
2. 关键 DB 走 Release/Zenodo（附 checksum），不入 git；提供 `make db`/`build_all.sh`。
3. 缓存 key 改为输入 hash；输入变即失效。
4. 统一 VMR 版本并记录；提供从 277 GB 数据到 8,787 参考层的端到端脚本。

---

### P0-11 防控层：7,649 被说成“EPPO 记录/12 类全覆盖”，实质引文仅约 684 条

**事实**

- 根 `README.md:116` 与 `docs/control/index.html:512` 把 7,649 条 `control_index_v2` 审计底表说成“EPPO 记录 / 12/12 类全覆盖”；页面实际消费的是 `control_strategies.json` 的 3,048 条策略-病毒关系 / 1,284 病毒，两者不是同一分类。
- 7,649 构成：`in_silico_design` 4,779 + `literature_title_keyword` 2,065（1,969 条 `quote_supports_method=false`）+ `review` 342 + `fragment` 2 + `datasheet` 461；非设计/非关键词 805 条，实质引文约 684 条；按 `(virus,text)` 去重 6,917（重复 732）。
- S01/S02 证据逐列相同（均 1,080 病毒 / `dpv_text=136` / `vector_db=944`）；S05/S06/S07/S10 均 31 条 EPPO 引句；`official_status` 在策略 JSON 中出现 0 次，但 README 把它列为最高证据层。
- 550 条 EPPO quote 中 59 条按标点严格匹配失败；页面丢失 `quote_section` 与 datasheet URL，EPPO 链接指向 `/taxon/{code}` 而非 datasheet。
- 引物计数六套：5,900 / 32,107 / 83,830 / 103,642 / 21,740 / 7,235（源 rank1 7,249）。

**审稿人质疑**：把“有设计/标题含方法词”计为防控检测证据；把审计底表当 EPPO 记录；“12/12 类”是分类覆盖不是实质措施覆盖。

**修复**

1. 拆成三口径：审计 7,649 / 页面关系 3,048 / EPPO datasheet 461；README 与页面同步改。
2. 7,649 分列 design-only / keyword / quote；未支持引文的 keyword 行不得计入证据。
3. 合并或重定义 S01/S02；官方状态单列法规视图；跨类重复按 `(virus,sentence)` 去重。
4. S11 等规则推断改 `conf=rule` 并写出推断；S04 删除 reservoir/overwinter 句。
5. 页面显示 `quote_section` + datasheet 深链 + `fetched_at`；59 条严格匹配失败逐条修。

---

## 2. 模块级 P1/P2（按模块）

### 2.1 主链与参考层（1 / 2 / 5 / 13.onekp / 17 / 18）

| 模块 | 主要问题 | 级别 |
|---|---|---|
| 1.Prepare | 405 条重复、5 条动物宿主、V1 绕过聚类、三套 last_sync、A2/C1 多宿主坍缩与伪造 `.1`、无 manifest | P0/P1 |
| 2.Build | README 写“18 种”但表合计 17；仍写 9,022（实际 8,787）；缓存无 hash；四列 map 直传 BLAST | P1 |
| 5.host_classify | 循环验证、92.5/91.1 硬编码、开集 false-call 46–54%、HMM 泄漏、无 held-out | P0 |
| 13.onekp | 1,341 筛查与 platform_stats 一致；但关联表是旧版 `virus_host_full_analysis.csv`，需版本化 | P2 |
| 17.genome_proteome | 1,011 文件多为 AF3 JSON/失败包，`af3server_failed.tar.gz` 等产物入库；与 15/18 的模型数不对账 | P2 |
| 18.homology_modeling | 16,564/16,573 是完成率不是可用率；无模板 identity/DOPE 分布与阈值；模型未入库 | P1 |

**补充证据**：`1.Prepare/README` 仍写 9,022/2026-10-03；`.cache/gcluster/final.cluster.ref_info.tsv` 8,464 条；`2.Build/README.md:6` 写“现行 9,022，与 DATA_VERSION 一致”（实际 8,787）。

### 2.2 门户 / 覆盖 / Explorer（docs / 3 / 20）

| 问题 | 证据 | 级别 |
|---|---|---|
| 覆盖矩阵 Vector 口径自相矛盾 | `scripts/build_insight_pages.py:567` 用 `has_vector`；`docs/coverage/app.js:109` 用 `has_vector_taxon`；1,151 个 placeholder 仍被计为有 vector；compare 页 37.7% vs 真实 15.1%（高估 22.6 pp） | P0 |
| 首页“7,122 DOI-linked” | `docs/index.html:524-525`；实际 871 条 DOI、685 条无 `page`；`docs/numbers.html:52,61` 自己写 347/7,122 | P0 |
| 证据库 131 vs 793 | `docs/data/evidence_summary.json` total=793，131 只是 detection 维度；269 条引句未点名目标物种；自动检查是 substring | P1 |
| 宿主数三套 | README 3,290/226/15,197；QPD 3,290/226/15,150；`host_tree.json` 3,260/236/15,657 | P1 |
| ICTV 树约一半未到种级 | `reference_taxonomy.json` 5,095 species；2,085 family fallback + 552 unassigned；help 仍称 42 科/200 属/2,637 种 | P1 |
| 别名多目标合并 | `virus_aliases.json` multi_target=2,089；Explorer `_expand_organisms` 静默 OR；Ageratum 查询返回 3 个 canon | P1 |
| AI 引用只改正则 | `3.virus_explorer/app.py:1335-1338`；`[99]` 也会变成锚点；`:1055` 国家数包含 Unknown | P1 |
| 覆盖页 HTML 破损 | `docs/coverage/index.html:175` `<th scope="col"ead>` 且在 `<thead>` 前 | P2 |
| 监管镜像声明过宽 | `docs/regulatory/index.html:246,282` 称每行有本地镜像；`docs/downloads/regulatory` 仅 38 文件，33 个 URL 抓取失败 | P2 |

### 2.3 序列 / 结构 / 工具（4 / 12 / 14 / 15 / 16 / 24 / 25 / 26 / 27 / 30.docking / 35 / 36 / 41–46）

| 模块 | 主要问题 | 级别 |
|---|---|---|
| 4.virus_primer | 83,830 去重对/4,789 种可复算；但发布 TSV 无 validation 字段，`README.md:100` 自认“本批次未运行 step3”，help 页却称 66,891 已验证；4,327/14,006 qPCR 无探针；8 行 Species=None；`spec=min(target)/min(total)` 不惩罚 off-target 数量；dG 存 INTEGER | P0 |
| 12.pamirdb | 线上 DB 仅 92 条/7 病毒，无 `predictions_v7`；218,466 只在 JSON；`poisson_filter.py` 的 Poisson+BH 未被流水线引用；`consensus.py:160-167` wobble 当 WC；14,314 事后过滤 | P0 |
| 14.rvpsd | `structures_best` 14,508 vs 审计 23,118；pLDDT null 9,510；1,817 重复 `fas`；README/NAR 表 50,707/53,240 | P1 |
| 15.uniprot | 新索引 16,869 行但 `pdb_ids`/`afdb_model` 全空；`stats.json` 13,554 蛋白；help 仍称 4,810/218 PDB/435 AFDB | P1 |
| 16.fold_web | `foldcore.py:336-345` 任意 rank_001 入库，pLDDT 只记录不设阈值；README 称“pLDDT 校验” | P1 |
| 24.orf_annotation | 离线 lite 与服务器 tier 分离，文档诚实；`analysis/protein_annotation` 0 tracked，新克隆回退 sample | P1 |
| 25.lucaprot | 无交互服务；依赖外部 LucaProt；许可/权重版本未记录 | P2 |
| analysis/mpact_plant42 | 42 科中 37 科/188 属有覆盖，文档诚实；但 `mpact_src` 第三方代码许可需台账 | P2 |
| 27.acvirus_plant | DB 生成到 `D:/tmp/acvirus_db` 硬编码；5 处 vendor 补丁无 upstream commit | P2 |
| 30.docking | NAR/README 写 346×40 规划，实际结果仅 10 化合物×1 受体；`D:/acdrun` 硬编码；上传文件名进 subprocess | P2 |
| 35.sequence_features | 仅 34 条参考轨道，预测层 pending；文档诚实，但门户若当“全库特征”会过度 | P2 |
| 36.rna_structure | 只覆盖 10 条序列（README 明确）；但 README 223/0.3055 与 `rna_muses.json` 341/0.523 不一致 | P2 |
| 41.genome_maps | 4,726 种/8,465 `.gb`/6,293+914 SVG，与发布 8,787 参考层不同版本；127 个物种记录级拓扑冲突 | P1 |
| 42–46 / 26.serratus | 0 tracked；新克隆缺工具；`45.taxablast` 自认非正式 API、robots Disallow、外接模式抓 JWT/伪造 pseudo-UID | P0/P1 |

**补充**：`15.uniprot` 的 `stats.json` 明确 `reviewed=0`、`own=12,744`、`none=810`；`14` 的 `best_selection_audit.tsv` 与 `structures_best.json` 不同源；`18` 的 “99.95% 成功” 是完成率。

### 2.4 AI / 文献 / API / 档案（6 / 7 / 19 / 22 / 23.outbreak / 23.protein / 39 / 40）

| 模块 | 主要问题 | 级别 |
|---|---|---|
| 6.knowledge_rag | 同模型自评（0.798/0.032）；人工标注空；引用只校验编号；DPV 421 文件/365 标题；DPV 全文镜像版权未授权；检索片段直接进 prompt | P0/P1 |
| 7.literature_tracker | 90/82.5/92.5% 审计标签空/verdict 缺失；产量损失 165 vs 167、39 条无 crop；ePing 2,161/5,766 国家码错；33,083/33,325 无 source；去重单键 | P0/P1 |
| 19.api_gateway | 66 数据集/43 手写端点；CORS `*`、无鉴权（只读）；cache DB 未入库；默认返回 candidate 文献 | P1/P2 |
| 22.agent_benchmark | 155 题 accuracy 1.000、citations 0、faithful 0.045；115/155 查表；无基线；数据集同源 | P0 |
| 51.outbreak_context | ePing 国家错配；来源解析脆弱；`context.db` 未入库 | P1 |
| 23.protein_annotation | 真实表 0 tracked，回退 SAMPLE DATA；页面有 data mode 标识（好） | P1 |
| 39.virus_descriptions | DPV 363 vs 421 文件/365 标题；整篇镜像版权；需摘录+链接 | P1 |
| 40.virus_profiles | AI 摘要无独立验证；与 Explorer 档案 tab 可能重复 | P2 |

**补充**：`6.knowledge_rag/README.md:76` R@10 0.9513/MRR 0.5361，`eval/kb_eval_20261129.json:22` 为 0.9362/0.5273；`39/README.md:16` DPV 363；`README.md:120` host 334/106/160，数据 188/162/250。

### 2.5 媒介 / 照片 / 症状 / 提交 / 病害（8 / 9 / 10 / 13.sra / 21 / 28 / 31 / 38）

| 模块 | 主要问题 | 级别 |
|---|---|---|
| 8.plant-insect | 65.7% legacy_unverified；208/244 病毒共用 1 个 DOI；RTBV-Laodelphax 错配；JSON 与 TSV 矛盾；semipersistent 误码 | P0 |
| 9.metabuli | 8,787 参考中 2,426 条 partial；`metabuli_api.py:1330-1331` 无 score/coverage 阈值；无 DB 版本；primer3/varvamp 无版本锁定 | P1 |
| 10.virus_photos | 3,183/7,121/7,122 三套；3,076 无 license；DPV/Book/Plantwise 本地再分发；图注抽病毒名错配；540 条 virus 空 | P0 |
| 50.sra_surveillance | 无 DB；硬编码 `/home/zhangwenda/plant_virus_mining`；仅 spots≥10，无覆盖度/identity | P1 |
| 21.symptom_harvest | 1,208 条 deepseek_search 未核行仍在 symptom_table；4,012 条已声明删除；PDF 版权 | P0 |
| 28.ncbi_submission | ledger 无 accession/内容 hash；`_quota_gate()` 对未登录放行；字段合规需逐条核 | P1 |
| 31.disease_entities | 252 curated 中 248 EPPO 规则并入；重复实体；门控前精度 11.3%；默认视图含未审计链接 | P0 |
| 38.symptom_differential | 依赖 21 的未核行；family 空串 vs Unassigned（测试失败）；证据层未在 UI 明示 | P0/P1 |

**补充**：`8` 的 README 1,803/2,092 与 TSV 1,795/682、JSON 1,792 不一致；`10` 的 `build_unified_gallery.py:87` 正则从图注抽病毒名；`28` 的 `ncbisub_ledger.py:45-49` 列只有 `bankit_submission_id/status/notes`。

### 2.6 化学 / 免疫 / RNAi / 检疫（11 / 29 / 32 / 33 / 34 / 37）

| 模块 | 主要问题 | 级别 |
|---|---|---|
| 11.antiviral_genes | NLR AA 415 vs CDS 400；sRNA/UPS 为 NCBI 关键词而非 HMM/Pfam；E1 500/Proteasome 500 整数上限可疑；WUS 误标 AGO；11,781 vs 11,780 | P1 |
| 29.chemistry | 27 个诱导剂 ID 悬空；1,697/2,084/392 不可复现；1,041 活性含 43 条界值/55 条区间；ChEMBL 95% 动物病毒默认返回；相似性阈值默认 0.0 | P0 |
| 32.immunity_inducers | 50 实体/79 记录；22 挂接；99 行 Excel 清洗规则需原文核对；与 29 重复计数风险 | P2 |
| 33.mirna_targets | 218,466 条 `seed_perfect` 全 True，而 `seed_perfect_wc` 1–7；`strong_edges==edges`；病毒数 4,423 accession vs 2,844 species（虚高 55%） | P1 |
| 34.quarantine_registry | 1,954=33 辖区（非 27 NPPO）；加拿大 63 条无生效日期；1,340 QPests vs 266 official_web；MaxEnt 仅 BLOCKED 预检，无 AUC/阈值 | P1 |
| 37.sirna_antiviral | README 866/706 是媒介传播层；37 实为 2,696/1,241/464；PVsiRNAdb 322,214 条中 67% 来自单篇 PMID；reads≠功能 | P1 |

**补充**：`29` 的 `compound_index.json` total=1,670、`inducer_imports=0`；`11` 的 `fetch_ncbi_srna.py:16-21` 为关键词查询；`33` 的 `predictions_v7_annotated.json` 218,466/218,466 `seed_perfect=True`。

### 2.7 防控 / 检测（52.control_detection / 30.doadking）

**P0：7,649 被公开页说成“EPPO 记录 / 12 类全覆盖”，实际是审计底表，且构成虚高。**

- 根 `README.md:116` 写“防控/检测记录 7,649 | 12/12 类全覆盖”；`docs/control/index.html:512` 写“EPPO 记录 7,649 条”。但 `control_strategies.json` 的 `summary` 是 `relations=3,048 / viruses=1,284`；页面的“12 策略”与旧“12 方法类”不是同一套分类。
- 7,649 条的实际构成（`control_index_v2.json` 复算）：
  - `in_silico_design` 4,779（只是“有引物设计”，不是防控/检测证据）
  - `literature_title_keyword` 2,065（其中 1,969 条 `quote_supports_method=false`，即标题含方法词但引文不支持）
  - `review` 342、`fragment` 2、`datasheet` 461
  - 非设计/非关键词仅 805 条，实质引文约 684 条
  - 按 `(virus, text)` 去重后 6,917 条（重复 732 条）
- 结论：7,649 不能作为“防控检测证据数”；“12/12 类全覆盖”是分类覆盖，不是实质措施覆盖。

**P1：S01/S02 同证据；official_status 页面为 0。**

- `strategy_audit.tsv`：S01/S02 均 1,080 病毒，逐列相同（`dpv_text=136 / vector_db=944`）；S05/S06/S07/S10 均 31 条 EPPO 引句。
- `control_strategies.json` 中 `official_status` 出现 0 次；但 README 的证据层级把 `official_status` 列为最高，且主数据声称有 121 条官方状态。策略页看不到这些状态。
- `build_strategies.py:751-754` 只让 `ACTION_RE` 命中的状态句进入 S04；其余官方状态没有进入策略层。

**P1：“7 个空类补齐”含状态与跨类重复。**

- `quarantine 154`（101 条是状态）、`pathway 128`（43 条是状态）；同一句“Plants for planting of Vaccinium…”同时在 certification/pathway（`PVDB-M007430/431`）。
- 10 条“EPPO A1 list: No. X”被标为 `sentence_quote` 而非 `official_status`（如 `PVDB-M007383`）。
- 35 条跨类重复计数；82/123 taxa 有 datasheet 记录，diagnostic 仅 10 条。

**P1：证据分级把传播生物学当防控措施。**

- `build_strategies.py:744-745` 把 `reservoir_text` 塞入 S04（清除病株/田间卫生）；`:816` 给 DPV 土传句追加“→ 轮作与残茬管理适用。”但仍标 `dpv_text`；S11 实为规则推断却伪装成 DPV 原文。
- 页面 608 条 `dpv_text` 中 506 条不含 roguing/rotation/control 等词；有媒介/土传/越冬句 ≠ 措施有效。

**P1：引物数字六套口径。**

- `README.md:116` “引物设计层 5,900” = 4,779 design + 1,117 title + 4 review；`primer_reference.tsv` 103,642 行；PCR+qPCR 32,107；按 `(Species,Fwd,Rev)` 去重 83,830；LAMP 21,740 套；页面取 rank1 后 7,235（源 rank1 行 7,249）。
- 5,900 既不是引物对也不是物种数；32,107 与 `/primers/` 的 83,830、21,740 不一致。

**P1：引文可回溯性不足。**

- 550 条 EPPO quote 中 59 条在去标签缓存中按标点严格匹配失败（严格字母数字 550/550 通过）；页面只保留 source 标签，丢失 `quote_section` 与 datasheet URL；EPPO 链接指向 `/taxon/{code}`（`docs/control/index.html:629`），不是 datasheet。
- `control_eppo_datasheet.json` 无 per-record `fetched_at/http_status`。

**P2：** `30.doadking` 是 0 字节 tracked 文件（`e69de29`），全仓无引用；疑似 `30.docking` 误命名/僵尸文件。

### 2.8 基础设施 / 仓库 / 文档

| 问题 | 证据 | 级别 |
|---|---|---|
| 仓库体积 | 115,136 tracked 文件 / 7.29 GB；`.git` 6.1 GB；GitHub public 2.6 GB | P1 |
| 日志/备份入库 | 12,432 `.log` + 116 `.err` + 131 `.out`；23 `.bak/.orig`；`docs/data/Plant_Virus_Ref.fasta.bak` 39 MB 且与当前 fasta **完全相同** | P1 |
| 重复大文件 | mirna_target_index 93 MB ×2；taxdump 76 MB ×2；pvsirnadb 33 MB ×2；lit results 55 MB ×2；host audit 51 MB ×2 | P1 |
| 模块编号冲突 | 13.onekp/13.sra；23.outbreak/23.protein；26.mpact/26.serratus；30.control/30.docking；44.phylo/44.shim | P2 |
| 模块数口径 | README “12+1”，TECH_REPORT “13”，实际 51 个编号目录 | P2 |
| 许可冲突 | 根 LICENSE MIT；SOUL.md “Not for commercial redistribution”；license.html “CC BY 4.0”；第三方数据许可未逐项列 | P0/P2 |
| 引用快照 | license.html 2026-12-01；DATA_VERSION 2026-12-02；NUMBERS 2026-11-23；NAR 表 2026-11-29 | P2 |
| CHANGELOG 过度声明 | “17 项全 PASS”与实际 6 FAIL 不符；“metabuli/PAmiRDB 回环”仍 `0.0.0.0`（`metabuli_api.py:2692`、`server_deploy.py:409`） | P2 |
| 服务权限 | 6 个 systemd `User=root`（19/3/7/8/9/13） | P1 |
| 个人信息 | `CHANGELOG` 含个人 QQ 邮箱；`20.coverage_audit/out/deepseek_p2/fetch/*.md` 收录作者邮箱 | P2 |
| 方法页 | `docs/methods.html` 工作树 D；nginx 301 到 `/help/`；README 仍列 `/methods.html` | P1 |
| 语法错误 | `3.virus_explorer/_chain_time.py:17`、`_nightfix_20261129/_patch_app_404.py:19` | P2 |

---

## 3. 模块健康度总表

> 评级：A=可投稿；B=有小问题；C=需修；D=阻断。  
> “证据”列只写最严重的一条。

| 模块 | 核心声明 | 复核结果 | 评级 | 最严重问题 |
|---|---|---|---|---|
| 1.Prepare | 8,787 非冗余参考 / 213,112 全量 | 计数对；405 重复、5 动物宿主 | D | 405 条完全重复；V1 绕过聚类 |
| 2.Build | 17/18 种分类器库 | 9,022 过期；缓存无 hash | C | 文档/数字漂移 |
| 3.Explorer | 实体页 + AI 助手 | 别名并集、引用只改正则 | C | 别名错误合并 / 引用不可核 |
| 4.virus_primer | 83,830 对 / 66,891 RECOMMENDED | 83,830 可算；validation 无产物 | D | “已验证”无数据 |
| 5.host_classify | 9 步宿主分析 | 循环验证、硬编码 92.5/91.1 | D | 开集 false-call 46–54% |
| 6.knowledge_rag | 60K+ 全文 RAG | 同模型自评、引用无 URL | D | 自评闭环 |
| 7.literature_tracker | 33,325/6,525 / 四层挖掘 | 审计标签空；ePing 国家错 | D | 精度不可复现 |
| 8.plant-insect | 1,803 病毒/2,092 三元组 | 1,795/682；JSON 矛盾 | D | 综述 DOI 兜底“实验验证” |
| 9.metabuli | contig 分类 | partial 参考、无阈值/版本 | C | 假阳性控制缺失 |
| 10.virus_photos | 3,183/7,122 图库 | 三套数字；3,076 无 license | D | 版权再分发 |
| 11.antiviral_genes | 415/11,780/3,996/83,166 | 计数基本对；分类为关键词 | C | UPS/sRNA 非 HMM |
| 12.pamirdb | 218,466 / 14,314 | DB 仅 92 条；无 FDR | D | 生产库未接入 |
| 13.onekp | 1,341 转录组 | 计数一致 | B | 与旧关联表绑定 |
| 13.sra | SRA 监测 | 无 DB、硬编码路径 | C | 不可复现 |
| 14.rvpsd | 50,707/53,240 模型 | 14,508 best；pLDDT null | C | 数字/审计不同源 |
| 15.uniprot | 4,810 蛋白/218 PDB/435 AFDB | PDB/AFDB=0；13,554 蛋白 | C | 实验结构归零 |
| 16.fold_web | ColabFold Web | 无 pLDDT 阈值 | C | 低分模型入库 |
| 17.genome_proteome | 蛋白组/AF3 | 产物/失败包入库 | B | 仓库卫生 |
| 18.homology | 16,564/16,573 成功 | 完成率非可用率 | C | 无质量门槛 |
| 19.api_gateway | 66 数据集/43 端点 | 只读、CORS *、无鉴权 | B | 鉴权/缓存未入库 |
| 20.coverage_audit | 5,098×10 覆盖 | vector 口径混用 | D | 缺口高估 22.6 pp |
| 21.symptom_harvest | 症状扩增 | 1,208 未核行仍在 | D | 撤库数据回流 |
| 22.agent_benchmark | 155 题 benchmark | accuracy 1.000/查表 | D | 非独立评测 |
| 23.outbreak | 疫情上下文 | ePing 国家错配 | C | 地理归一化 |
| 23.protein_annotation | 蛋白注释 | 真实表未入库 | C | 新克隆 sample |
| 24.orf_annotation | ORF 注释 | 离线/服务器分层清晰 | B | 策展权限/benchmark |
| 25.lucaprot | RdRP 判别 | 依赖外部模型 | B | 版本/许可 |
| 26.mpact | 42 科 MPACT | 37 科覆盖，文档诚实 | B | 第三方许可 |
| 26.serratus | — | 0 tracked | C | 死目录 |
| 27.acvirus | ACVirus 库 | 硬编码 D:/tmp | B | 可移植性 |
| 28.ncbi_submission | GenBank 提交 | ledger 无 accession | C | 防重复提交 |
| 29.chemistry | 1,697 化合物 | 1,670；27 悬空 | D | 未落库实体计入 KPI |
| 30.control | 7,649 / 12 策略 | 7,649 仅 684 条实质引文；S01/S02 复用 | D | 7,649 被称 EPPO 记录 |
| 30.docking | Vina 在线 | 10×1 vs 346×40 | B | 规模/硬编码 |
| 31.disease_entities | 379 病/512 链 | 248 EPPO 规则并入 | D | “curated”不实 |
| 32.immunity_inducers | 50/79 | 22 挂接 | B | 清洗规则 |
| 33.mirna_targets | 218,466 预测 | seed_perfect 全 True | C | 强证据无区分 |
| 34.quarantine | 1,954/33 辖区 | 加拿大无日期 | C | 法规可核验性 |
| 35.sequence_features | 残基特征 | 34 轨道/pending | B | 覆盖窄 |
| 36.rna_structure | 三源共识 | 10 条；数字不一致 | B | 试点边界 |
| 37.sirna_antiviral | 866/706 边 | 2,696/1,241/464 | C | 口径混淆 |
| 38.symptom_differential | 症状鉴别 | 依赖未核行 | D | 证据层 |
| 39.virus_descriptions | DPV 363 | 421 文件/365 标题 | C | 版权 |
| 40.virus_profiles | 病毒档案 | AI 摘要无验证 | B | 重复/验证 |
| 41.genome_maps | 6,293 SVG | 8,465 旧层 | C | 版本不一致 |
| 42.wasm_consensus | 共识序列 | 0 tracked | D | 不可复现 |
| 43.sdt_wasm | SDT | 0 tracked | D | 不可复现 |
| 44.phylo_synteny | 进化树 | 0 tracked | D | 不可复现 |
| 19.api_gateway/shim_web | MCP shim | 0 tracked | C | 不可复现 |
| 45.taxablast | TaxaBLAST | 0 tracked；JWT/pseudo-UID | D | 合规/不可复现 |
| 46.explore_hub | 探索入口 | 0 tracked | C | 不可复现 |
| docs 门户 | 统一门户 | 数字/覆盖/AI 引用问题 | D | 声明与数据不符 |
| tests | 210 项 | 16 failed | D | 质量门红 |
| 部署 | nginx/systemd | root 运行、0.0.0.0 | C | 权限/绑定 |

---

## 4. 审稿人最可能追问的 20 个问题

1. 8,787 条“非冗余”参考里为什么有 405 条序列完全相同？代表如何选？
2. 为什么 Bat astrovirus、Bos taurus tobamovirus 会进入植物病毒参考层？
3. FASTA 头 312 条无版本号、元数据有版本号，外部用户如何 join？
4. 宿主分类 92.5%/91.1% 的 held-out 集、基线、置信区间在哪？为什么图中是硬编码？
5. 先删除跨界记录再统计跨界重叠，如何避免选择偏差？
6. 媒介“实验验证”的 2,092 条中，有多少有传播试验原文？208 个病毒共用一篇综述如何解释？
7. `virus_vector_merged.json` 与 TSV 的 TMV 3 条关系为何消失？构建 commit/输入 hash 是什么？
8. 病害 curated 252 条中 248 条是 EPPO 规则并入，为什么称“manually re-reviewed”？
9. 默认疾病视图的 post-gate precision 是多少？11.3% 门控前精度如何得出？
10. 1,208 条 `deepseek_search` 症状行已声明撤库，为什么仍在 `symptom_table.json` 并被鉴别索引使用？
11. 27 个 `PVDB-C01671–01697` 化合物不存在，1,697/2,084/392 如何复算？
12. 1,041 条活性中 43 条只有“over 90%”没有 qualifier，如何作为定量活性？
13. 引物 66,891 RECOMMENDED 的 per-pair validation 表在哪？为什么发布 TSV 没有 validation 字段？
14. 4,327 对 qPCR 没有探针，为什么标 qPCR？
15. PAmiRDB 线上到底服务 92 条还是 218,466 条？`predictions_v7` 如何 import？
16. 文献挖掘 90/82.5/92.5% 的逐条 label、双人标注、κ 在哪？
17. Agent benchmark accuracy 1.000、citation 0，如何证明不是查表？
18. RAG 0.798/0.032 是哪个独立判官、多少题、κ/CI？
19. 6,169 张本地图片、215 个 PDF 的逐项授权在哪？CC BY 4.0 如何覆盖 Bugwood 非商业/Plantwise NC-SA？
20. 新克隆没有 `primer_database.db`、`pamirdb.sqlite`、42–46 工具源码，如何复现线上结果？

---

## 5. 修复路线图

### 24 小时内（阻断风险）

1. 吊销/轮换 4 类凭据；改 SSH key；查登录日志。
2. 从公开仓库移除版权 PDF/DOCX/图片；暂时把仓库设为 private，直到清史完成。
3. 修复 `check_secrets.py` 并全历史扫描；`git filter-repo` 清史后强推。
4. 把 `AUDIT_REPORT_20261206.md` 的 P0 清单发给全体作者，冻结“可公开”声明。

### 1 周内（投稿前必须）

1. 数字单一 registry；解决 6 项 FAIL；`sync_numbers.py` 改纯 check；NAR 表重跑。
2. 参考层去重 405 条、移除 5 条动物宿主、统一 accession/segment；重跑 V1→G2。
3. 修 16 个测试、2 个语法错误；恢复 methods 页；CI 绿。
4. 病害/症状/化合物三个 P0 数据层：EPPO 分层、1,208 行撤库、27 个诱导剂导入。
5. 媒介 JSON 重建 + `JSON↔TSV` 断言；TMV 类回归。

### 2–4 周（科学可信度）

1. 宿主分类 held-out + 基线 + CI；删除硬编码 92.5/91.1。
2. 文献挖掘双人标注 + κ；产量损失量化/定性分层；ePing 国家重导出。
3. Agent benchmark 重做：knowledge-only、检索基线、引用支持率；RAG 独立判官 + 人工盲标。
4. 引物 validation 表/DB 发布；PAmiRDB import 进流水线；结构层 best/audit 同源重生成。
5. 覆盖矩阵 vector 口径全面切换 `has_vector_taxon`；重算 gap/priority。

### 投稿前（NAR 标准）

1. 每源许可/授权台账；third-party notices；数据/代码 availability 声明。
2. 每 run manifest（输入 hash、命令、工具版本、seed）；关键 DB 走 Zenodo/Release。
3. 把“pilot/planning”模块（36/35/30.docking/25）明确标为试点，不进入主表。
4. 所有 headline 数字从 registry 渲染；图注/表注/摘要一致。
5. 对 42–46 工具：入 git 或从门户撤下；不要宣传不可复现的功能。

---

## 6. 复核命令（只读）

```bash
# 1) 数字门复算（不运行会写 out/ 的 sync_numbers）
python - <<'PY'
import json,re
n={}
for line in open('docs/data/NUMBERS.md',encoding='utf-8'):
    if line.strip().startswith('|'):
        c=[x.strip().strip('`') for x in line.strip().strip('|').split('|')]
        if len(c)>1 and re.fullmatch(r'-?\d+',c[1]): n[c[0]]=int(c[1])
dv=dict(l.strip().split('=',1) for l in open('docs/data/DATA_VERSION',encoding='utf-8')
        if l.strip() and not l.startswith('#') and '=' in l)
ps=json.load(open('docs/data/platform_stats.json'))['stats']
print('VERSION',dv['VERSION'],'NUMBERS 2026-11-23')
print('species',ps['species'],'vs',dv['SPECIES_COUNT'])
print('full',ps['full_sequences'],'vs',dv['RECORDS_PLANT'])
print('photos',ps['symptom_photos'],'primer',ps['primer_designs'],'rvpsd',ps['rvpsd_models'])
PY

# 2) 参考层重复
python - <<'PY'
import hashlib,collections
h={}; cur=None; buf=[]
for line in open('docs/data/Plant_Virus_Ref.fasta','rb'):
    if line.startswith(b'>'):
        if cur: h[cur]=hashlib.md5(b''.join(buf).upper()).hexdigest()
        cur=line[1:].split()[0].decode(); buf=[]
    else: buf.append(line.strip())
h[cur]=hashlib.md5(b''.join(buf).upper()).hexdigest()
c=collections.Counter(h.values())
print('records',len(h),'unique',len(c),'dup groups',sum(1 for v in c.values() if v>1),
      'records in dups',sum(v for v in c.values() if v>1))
PY

# 3) FASTA/元数据版本对齐
python - <<'PY'
import csv
fa={l[1:].split()[0].decode() for l in open('docs/data/Plant_Virus_Ref.fasta','rb') if l.startswith(b'>')}
info={r['Accession'] for r in csv.DictReader(open('docs/data/Plant_Virus_Ref.Info.tsv',encoding='utf-8'),delimiter='\t')}
print('fasta-only',len(fa-info),'info-only',len(info-fa))
PY

# 4) 悬空诱导剂 ID
python - <<'PY'
import json,re
ci=json.load(open('docs/data/compound_index.json',encoding='utf-8'))['compounds']
ids={r.get('id') for r in ci}
ii=json.load(open('docs/data/inducer_index.json',encoding='utf-8'))['inducers']
link={m.group(0) for r in ii for m in [re.search(r'PVDB-C\d+',str(r))] if m}
print('compounds',len(ids),'inducer rows',len(ii),'linked',len(link),'dangling',len(link-ids))
PY

# 5) 密钥格式扫描（只打印文件名，不打印值）
python - <<'PY'
import subprocess,re,os
files=subprocess.check_output(['git','ls-files','-z']).split(b'\0')
pat=re.compile(rb'sk-[A-Za-z0-9]{24,}|password\s*=\s*"[^"]{6,}"|-----BEGIN [A-Z ]*PRIVATE KEY-----',re.I)
for b in files:
    p=b.decode('utf-8','replace')
    if os.path.splitext(p)[1].lower() not in ('.py','.sh','.json','.md','.txt','.conf','.service'): continue
    try: d=open(p,'rb').read()
    except: continue
    if pat.search(d): print('HIT',p)
PY
```

---

## 7. 值得肯定的部分

- **广度**：从参考序列、宿主/媒介、引物、结构、化合物、症状、法规到 AI 问答，确实覆盖了植物病毒资源的主要维度。
- **留痕**：CHANGELOG、模块 REVIEW、`DATA_VERSION`、`NUMBERS.md`、`AUDIT_REPORT_20261003.md`、`SCRIPTS_OVERVIEW.md` 说明团队有自我审计意识。
- **诚实边界**：`31` 页自曝 11.3% 门控前精度；`36` 明确只覆盖 10 条序列；`35` 明确预测层 pending；`5.host_classify` 的 REVIEW 自认 false-call 46–54% 与 HMM 泄漏——这些是加分项，说明问题不是“不知道”，而是“还没修完”。
- **工程护栏**：断点续跑、原子写、幂等/去重意图、部分模块的鉴权与限流、`check_secrets.py` 的雏形。
- **可修性**：多数 P0 是“数据层未收口/数字未对齐/产物未入库”，不是方向性错误；按路线图可以在 1–4 周内显著改善。

---

## 8. 待作者提供的材料（按优先级）

1. 凭据轮换/吊销回执、清史后 `git log -S` 为空证明、仓库可见性说明。
2. 6,169 张本地图片 + 215 个 PDF + 90 MB 书/41 MB DOCX 的逐项授权；DPV/EPPO/Bugwood/Plantwise 的许可号/条款。
3. 单一数字 registry + run manifest（输入 URL/日期/SHA256、命令、工具版本、seed）；5,232/5,200、7,122/7,121/3,183、1,670/1,697、14,508/48,795/50,707/53,240 的裁决表。
4. 引物 per-pair validation 表/DB、step3 BLAST 命令/库版本/日志；PAmiRDB `predictions_v7` import 记录 + FDR/阴性对照。
5. 宿主分类 held-out 评估（AUC/ECE/基线/CI）；媒介逐条证据句 + 实验类型；病害 252 curated 的逐条复核记录。
6. 文献挖掘逐条 label/verdict + 双人 κ；Agent benchmark knowledge-only 全量结果 + 基线；RAG 人工盲标 + κ。
7. 化合物 1,041 条活性原文定位（DOI+Table/Fig+行列）、43 条界值/55 条区间的 qualifier；实体类型过滤规则。
8. 1,208 条 `deepseek_search` 症状行的批次与逐字回源；PDF 514 条标签人工核对表。
9. 42–46 工具源码/构建脚本/版本；或从门户撤下。
10. 13.sra/23.protein/4.primer/12.pamirdb 关键 DB 的 Release/Zenodo 链接 + checksum。

---

*本报告为只读审查产物；所有计数均在 2026-12-06 工作树复算。密钥值已脱敏，未写入任何凭据。*

---

## 9. 修复记录（2026-12-06 执行）

> 本节只记录已经实际修改并复核的项目；无法由本地仓库完成的动作单列在 §9.6。

### 9.1 安全与许可

- 移除 `21.symptom_harvest/harvest_symptoms.py` 的 DeepSeek key 默认值，改为 `DEEPSEEK_API_KEY` 必填、缺失即退出。
- 移除 `36.rna_structure/.zfold_scripts/`、`_tmp_zfold_repo/` 共 54 个脚本中的 SSH 主机/root 口令，改为 `ZFOLD_SSH_*` 环境变量，缺失即拒绝连接。
- 移除 `7.literature_tracker/archive/scripts/summarize_forever.py`、`scripts/build_rag_supplement.py`、`6.knowledge_rag/pv_rag/setup.sh` 及 8 个 `oneoff_scripts` 中的口令/DSN 字面量。
- 重写 `scripts/check_secrets.py`：覆盖任意长度/特殊字符口令、私钥、Bearer、API key；已知泄露值改用 SHA-256 指纹；新增 `--all` 源码扫描。当前 `--all` 结果为 PASS。
- `10.virus_photos/15587070.pdf/.docx`、`docs/data/dpv_images`、`book_images`、`pdf_images`、`pdf_symptom`、`21.symptom_harvest/out/oa_gap/pdf`、`_ref_UHVDB`、`_uhvdb_ref` 已 `git rm --cached`（文件仍在磁盘供线上展示），并加入 `.gitignore`。
- `docs/license.html` 改为如实声明：CC BY 4.0 只覆盖自建表格；DPV/Bugwood/Plantwise/PDF/Book 图片按上游条款，EPPO/Open-i 为热链。

### 9.2 数字与参考层

- `docs/data/NUMBERS.md` 重写为单一事实表；`DATA_VERSION`、`platform_stats.json`、`site-version.js` 同步到 `2026-12-06`。
- 数字门复算：**26 passed / 0 failed**。
- `scripts/sync_numbers.py` 删除 3,183/83,830/53,240 等硬编码；`--write` 只从 NUMBERS 派生。
- 参考层新增 `Sequence_MD5 / Duplicate_Group / Duplicate_Of / Host_Scope / Plant_Scope / Accession_Versioned` 六列；8,787 条中 **8,575 条唯一序列、405 条重复、5 条非植物** 已标记。
- 新增 `Plant_Virus_Ref.accession_map.tsv`（8,787 行，312 条无版本号/66 条元数据无版本的映射全部解析，unmatched=0）、`duplicates.tsv`、`nonplant.tsv`、`audit.json`。
- README/NAR 表/help 的头条数字改为：8,787 记录 / 8,575 唯一；5,232 标签 / 5,107 canonical；7,122 照片 / 871 DOI / 4,091 license；83,830 对 / 103,642 设计；1,697 化合物 / 2,082 关联 / 392 PubChem；48,795 RVPSD / 14,508 best / 13,554 UniProt；1,795 媒介关系 / 2,092 三元组。

### 9.3 数据层

- `scripts/import_inducer_compounds.py`：把 27 个 inducer 化合物（PVDB-C01671–01697）落入 `compound_index.json`；当前 total=1,697、virus_links=2,082、PubChem=392。
- 症状层：`symptom_table.json` 1,208 条 `deepseek_search` 移入 `symptom_table_quarantine.json`；`symptom_records.json` 3,464 条移入 `symptom_records_quarantine.json`；`symptom_supplement*.json` 全部标 `verify_status=unverified`；`38.symptom_differential` 只读已核表，重建后 1,924 条 / 923 种。
- 病害层：`scripts/annotate_disease_evidence.py` 新增 `evidence_layer`；248 条 EPPO 俗名从 `curated` 拆为 `eppo_common_name`，人工复核 211 条；页面披露改为 207 supported/candidate + 248 EPPO。
- 媒介层：`scripts/repair_vector_layer.py` 恢复 TMV 3 条关系（总 1,795）；RTBV/Laodelphax 标 `needs_review`；关系携带 `evidence_status`；`build_vector_db.py` 修正 `semipersistent` 误判。
- 引物层：`primer_reference.tsv` 全 103,642 行加 `Validation_Status=not_in_release`；`primer_summary.tsv` 同步；help/README 删除 66,891 RECOMMENDED 的未验证声明。
- PAmirDB：`import_v7_to_db.py` 先 drop 旧 view 再建表，导入 **218,466** 条；`run_v7.sh` 增加 annotate+import 步骤。
- 覆盖矩阵：`build_insight_pages.py` 的 `dims_present` 改用 `has_vector_taxon`；重建后 10/10 物种从 174 降到 140。

### 9.4 代码与文档声明

- `plant_scope.plant_families()` 过滤 `None` 并把缺失科映射为 `Unassigned`；静态 API 重建为 81 科 / 214 属 / 559 unassigned。
- 宿主分类图注/README 删除硬编码 92.5%/91.1%，改为“本发布包未独立验证（REVIEW 记录 HMM 泄漏与开集 false-call 46–54%）”。
- Explorer：新增 evidence-pack 兼容层（`_evidence_pack_for` / `_evidence_prompt_and_sources` / `_ai_public_sources`），prompt 注入 EVIDENCE PACK，`[E#]`/`[n]` 引用做边界校验。
- Agent benchmark 改为“functional smoke test”并加审计注记；RAG/literature README 标明自评/标签未公开；防控层 7,649 改为审计底表并标注 S01/S02、S05/S06/S07/S10 证据复用。
- `docs/methods.html` 恢复为 301/refresh 到 `/help/#methods`；42–46 共 99 个源文件入库（依赖/构建产物仍忽略）；删除 0 字节 `30.doadking`。

### 9.5 质量门

- `python -m pytest -q tests`：**195 passed, 14 skipped, 1 xfailed**。
- 全部 1,152 个 tracked Python 文件 `ast.parse`：**0 syntax errors**。
- `python scripts/sync_numbers.py`：**26 passed / 0 failed**。
- `python scripts/check_secrets.py --all`：**no credential-like strings**。

### 9.6 仍需仓库外动作（无法由本地代码完成）

1. **轮换/吊销凭据**：DeepSeek key、GPU 主机 SSH 口令、ECS root 口令、旧 NCBI key；排查登录日志。
2. **清史强推**：`git filter-repo`/BFG 清除上述凭据与版权文件后 force-push；通知所有 clone/fork 重新克隆。脚本建议见 §6。
3. **人工标注/独立验证**：文献挖掘逐条 label + 双人 κ；RAG 人工盲标；宿主分类 held-out；引物 step3 validation 表；Agent benchmark knowledge-only + 基线。这些不能用代码伪造。
4. **版权授权**：DPV/Bugwood/Plantwise/Book/PDF 的逐项授权；未授权项从线上撤下或改外链。
5. **生产复核**：线上 `/primers/`、`/pamirdb/`、`/metabuli/`、`/knowledge/` 重新部署本次 DB/代码后复测。


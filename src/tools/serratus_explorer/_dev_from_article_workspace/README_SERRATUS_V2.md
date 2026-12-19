# Serratus 模块 v2 —— STAT 式信息架构（构建说明）

日期：2026-11-29
状态：**已部署上线（2026-11-29 22:37 UTC+8），8 条冒烟全 200**
线上：http://39.106.101.94/serratus/ （family / otu / contig / compare / methods）
回滚备份：`/opt/plant_virus_db/plant_virus_db_pipeline/src/tools/serratus_explorer/_bak_20261129_223713/`

## 一、站点现状（2026-11-29 盘点）

| 模块 | 技术 | 数据 | 页面 |
|---|---|---|---|
| STAT `/sra/`（模块 13） | Flask `sra_app.py` + SQLite `sra_detail.db`(698MB)，端口 5007 | run_meta 1,310,830 / run_virus 3,673,616 / virus_tax 15,951 | 概览 / 病毒→宿主域 / 植物→病毒 / 昆虫→病毒 / 三方共现 / 潜在样本 / 1KP / 方法 |
| Serratus `/serratus/`（模块 26，旧） | Flask `serratus_app.py` + SQLite `serratus.db`(63MB)，端口 5011 | candidates 325,249（28 科 × 窗口 45-89/90-100）/ plant_host 7,566 | 单页：总览 / 候选检索 / 宿主分布 / 植物宿主库 / 方法 |

旧 Serratus 页只做「候选检索 + 宿主聚合」，缺 STAT 那样的：科→run 家族视角、门1-4 漏斗、OTU/contig 层、平台对比、方法与冻结数字。

## 二、v2 数据层（`serratus_v2.db`，本地已构建）

在原 `serratus.db` 基础上新增 7 张表（原表不动，API 向后兼容）：

| 表 | 行数 | 内容 | 来源 |
|---|---:|---|---|
| `candidates` | 325,249 | run × 科 × 窗口（45-89/90-100）+ identity/score/n_reads/depth + 宿主类/物种/国家/日期/测序类型 | 原模块 26 |
| `plant_host` | 7,566 | 植物宿主（科/属/目/种 × runs/cand） | 原模块 26 |
| `sv_family` | 50 | 42 科口径 + 8 真菌对照：类型(RNA/DNA/Viroid)、RdRP 可检出、Serratus/OV runs、已知≥90/新45-89、植物 runs/contigs、门1-4 通过、OTU | fam42_final + v4 产物 |
| `sv_compare` | 43 | 42 科 × Serratus vs OpenVirome（交集/仅此/仅彼/状态） | fam42_final_20261031.csv |
| `sv_otu` | 9,048 | OTU：代表 contig/长度/深度/run、成员科、科/属状态、宿主标签、scope2 | OTU_MASTER_TABLE_v4.tsv |
| `sv_contig` | 10,452 | 门1-4 最终通过 contig | v4_pass_contigs.tsv |
| `sv_plant_contig` | 39,944 | 门3 明确植物样本 contig（15,212 distinct runs） | plant_sample_contigs_v4.tsv |
| `sv_tier` | 17,911 | 分层 contig（T0-T3） | all_tier_contigs.tsv |
| `sv_run_meta` | 156,233 | run 元数据（物种/国家/日期/类型） | runs_meta.tsv |
| `sv_meta` | 14 | 冻结数字与口径 | 汇总 |

构建脚本：`build_serratus_v2.py`（可重跑，幂等）。

## 三、v2 页面（`serratus_app_v2.py`）

| 路由 | 内容 | 对应 STAT 页 |
|---|---|---|
| `/serratus/` | 原候选检索页（index.html，已加 6 个导航链接 + Logan 有/无列与筛选） | 潜在样本（检索） |
| `/serratus/novel` | **新病毒发现**：45-89 新带信号 + 12 纯科内属未定 OTU（A–D 分级）+ 代表序列下载 | （STAT 无对应页） |
| `/serratus/family` | 42 科 → Run：类型标签、Serratus/OV runs、已知/新分带、植物 runs/contigs 条形、门1-4、OTU | 病毒 → 宿主域 |
| `/serratus/otu` | OTU 浏览器：代表 contig、长度/深度、代表 run（外链 SRA）、属状态 | （STAT 无，Serratus 独有） |
| `/serratus/contig` | 39,944 植物样本 contig 浏览器 | （同上） |
| `/serratus/compare` | 42 科 vs OpenVirome + 盲区/口径警示 | — |
| `/serratus/methods` | 四道闸 + 阈值 + 冻结数字（build_time 等） | 方法与口径 |

新增 API：`/serratus/api/family.csv`、`/serratus/api/otu.csv`、`/serratus/api/contig.csv`、
`/serratus/api/novel_otu.csv`、`/serratus/api/otu_seq/<otu>`（代表 contig FASTA，9,048 条）；
原有 `/serratus/api/{overview,candidates,hostagg,countries,plant_host,export}` 全部保留。

设计复用：`/lib/design-tokens.css`、`/lib/site-nav.js`、站点配色与卡片/表格样式（与 STAT 一致）。

## 四、部署（待执行）

```bash
# 本地
scp serratus_v2.db serratus_app_v2.py build_serratus_v2.py deploy_serratus_v2.sh \
    root@39.106.101.94:/tmp/serratus_v2/
# ECS
ssh root@39.106.101.94 "bash /tmp/serratus_v2/deploy_serratus_v2.sh"
```

部署脚本会：备份原文件到 `_bak_<时间戳>/` → 复制 v2 → 语法检查 → `systemctl restart serratus-explorer` → 8 条冒烟 → 打印回滚命令。
nginx 无需改动（`location /serratus/` 已存在，指向 127.0.0.1:5011）。

## 五、口径注意事项（写进 methods 页）

1. Explorer 重拉口径 identity≥45 & score≥10；页面展示窗口 45-89（新）/90-100（已知），旧页另有 score≥50 过滤——引用时必须写明。
2. 42 科中 RdRP 可检出 20 科；DNA/卫星/类病毒 11 科为设计性盲区，必须由 STAT/Kraken2 补位，不能读作"无检出"。
3. 冻结数字：候选 325,249；植物样本 contig 39,944（15,212 runs）；门1-4 通过 10,452；严格保留 OTU 6,371。
4. 历史口径（4,747 / 3,302 / 2,247）仅留档，不再用于页面。
5. 新病毒发现页：潜在新病毒 OTU = 12 个纯植物病毒科内属未定 OTU（1,134 个，10 科）；A 级 6 个（≥2kb 且 ≥2 contigs）；混合科（Rhabdoviridae/Phenuiviridae）属未定按门2 不进表。
6. Logan 覆盖标记：2,598 个 run（iyun280 两半区实际在库），命中 8,024 行候选。


## 六、v2.1 更新（2026-11-30）——性能与展示补全

### 性能（线上实测，冷启动）
| 接口/页面 | 优化前 | 优化后 |
|---|---:|---:|
| /api/hostagg | 960 ms | 28 ms |
| /api/countries | 427 ms | 26 ms |
| /api/candidates 深分页(10万偏移) | 852 ms | 37 ms |
| /api/overview（冷启动） | 235 ms | 33 ms |
| /serratus/novel | 210 ms | 76 ms |
| /api/otu_all.fasta.gz | 12 s | 29 ms |

手段：复合索引（score DESC, n_reads DESC）、预聚合表（agg_overview / agg_host / agg_country）、
novel 基线数预计算入 sv_meta、SQLite cache_size/mmap、gzip（nginx 已开）、静态 gz 直发。

### 新增展示
- `/serratus/logan` Logan 数据页：在库 2,598 / 2,791（93.1%），246=1,278(缺118)、241=1,320(缺75)；
  科级覆盖条形；逐 run 清单（分页 + SRA / Serratus 微组装外链）；缺失清单 CSV。
- `/serratus/api/contig_all.fasta.gz`：门1-4 通过 contig 全序列 9,637 条（gz 3.2MB；815 条回收子集序列未在 rdrp1 库）。
- `/serratus/api/otu_all.fasta.gz`：OTU 代表序列 9,048 条（gz 3.2MB）。
- 新病毒发现页新增「新带证据年份分布」（2005-2026，CSS 条形）。
- 科表：Explorer 空返回/网关 502 的科显示「—」而非误导性的 0；OTU 属状态改中文。

### 仍缺的展示（按优先级）
1. OTU 成员清单（每条 OTU 含哪些 contig/run/宿主）——需从 cd-hit clstr 导入。
2. 地理可视化（167 国家已有字段，缺地图/时间×地理联动）。
3. Logan dehosted contigs 公网下载（现仅 iyun280 内网 + S3 原始微组装外链）。
4. 与 STAT 的交叉验证视图（20_relations/24_crossval 已算，未上站）。
5. 系统发育 / ANI / 基因组完成度（新种确认层，产物仍在整理）。
6. 宿主 → 病毒矩阵（植物科 × 病毒科热图，可预聚合）。
7. 图表中心（figures_202608 等已出图，未挂站）。


## 七、v2.2 更新（2026-11-30）——首页卡片 / pigz / 内存

- **首页卡片**：`/opt/.../docs/index.html` 的 Data Resources 区新增「Serratus Discovery / Serratus 病毒发现」卡片
  （32.5 万候选 · 9,048 OTU · 1,134 潜在新病毒 · 2,598 Logan contigs；中英双语），链接 `/serratus/`。
- **pigz**：构建脚本压缩改为优先 `pigz -9 -p 8`（无 pigz 时回落 gzip）。nginx 运行时 gzip 是内置 zlib，无法换成 pigz；
  大数据（Logan contigs）用 zstd，本身已优于 pigz。
- **内存**（ECS 已扩至 4C/14GB）：SQLite `cache_size=1GB` + `mmap=1GB` + 首次请求后台预热热表，
  128MB 数据库实际常驻内存；页面 30-80ms。
- **未压缩数据**：新增未压缩下载端点 `/api/otu_all.fasta`（10.8MB）、`/api/contig_all.fasta`（12.7MB）；
  保留 gz 端点（3.2MB）供网络传输优先的场景。


## 八、v2.3 更新（2026-11-30）——子 tab 修复 + 属级页

- **子 tab 点不动的根因**：`tab-se/ho/ph/mt` 四个面板缺少 `class="tab"`，JS 只隐藏 `.tab`，
  切换时旧面板不消失、内容叠在一起（表现为"点了没反应"）。已补齐 class。
- **改为链接 + 服务端渲染**：子 tab 现为 `<a href="?tab=xx">`，Flask 在 `/serratus/` 按 `?tab=`
  直接渲染对应面板（禁用 JS 也能切换）；JS 仅做无刷新增强。
- **属级页 `/serratus/genus`**：95 个属 / 2,722 个有属注释 OTU（30.1%）/ 22 科；
  属注释取 `otu_taxonomy_anchored.tsv` 的 consensus_genus，并与 `plant_virus_genera_vmr.tsv`
  做属-科一致性校验（保留 2,929、剔除 434 条不一致/非植物属）。
  OTU 页新增「属」列；新增 `/serratus/api/genus.csv`。


## 九、v2.4（2026-11-30）——属级改为多工具共识（更正）

**原逻辑（不是六工具投票）**：`merge_tax.py` / `otu_final.py` 中
- 科：六方法多数投票（DIAMOND / ACvirus / geNomad / MetaBuli / DIAMOND-LCA / MMseqs2）→ `consensus_family`
- 属：**优先级取第一个非空**（`acv_genus or ge_gen or me_gen or dl_gen or ms_gen`），单工具、非投票

**现逻辑（已重建）**：逐 contig 收集 5 个工具的属判定 → 投票
- ≥2 工具一致：记「共识」（1,258 OTU），`genus_n`≥2，页面标「N工具」
- 仅 1 工具：弱证据，按优先级保留并标 `genus_src=priority`（1,541 OTU）
- 全部经 VMR 属-科一致性校验，不一致/非植物属剔除

**线上数字**：95 属 / 2,799 个有属 OTU（30.9%）/ 6,249 属未定 / 23 科；
属页新增「其中≥2工具」列与「仅多工具共识」筛选；OTU 页属名旁标注工具数。
数据源：`merged_taxonomy.tsv`（246: 02_otu_catalog）→ `work/genus_votes.tsv`（102,661 contig 有属判定，17,855 个 ≥2 工具一致）。


## 十、v2.5（2026-11-30）——属未定原因分解 + 覆盖率回收

- 属注释覆盖率：2,799 → **3,256 / 9,048（36.0%）**。新增「直接按 contig 匹配多工具投票」回退路径，
  回收 457 个未进入旧注释表但 contig 有属判定的 OTU。
- 属未定 5,792 的原因分解（页面「为什么还有 N 个 OTU 属未定」卡片）：
  * 未进入六工具注释管线 **2,301**（v4 新增/回收簇，需补跑五工具）
  * 工具只给到科 **3,296**（与已知属差异过大 → 潜在新属候选池，非缺陷）
  * 属-科不一致被剔除 **195**（门2 一致性规则）
- 多工具共识：vote 1,399 OTU；单工具 priority 1,857 OTU（页面可筛「仅多工具共识」）。


## 十一、v2.6（2026-11-30）——280 三工具复核属级

- 在 iyun280（88 核/503GB）用 MMPV-RNA 分类器对 9,048 个 OTU 代表序列跑
  **metabuli + mmseqs + ACVirus**（64 线程，约 1 小时），产出 24,720 条工具级判定，8,487 条 contig 有属。
- 作为**独立证据列**入库：`genus_v280 / genus_v280_n / genus_v280_methods`，不与原六工具投票混算。
- 属页新增两个选择器：证据来源（合并视图/仅原始/仅 280）、范围（仅植物病毒科/含真菌科）。
- 覆盖率（植物科口径 6,371 个 OTU）：原始 3,139（49.3%）→ 合并 **4,868（76.4%）**，≥2 工具 3,770。
- 全库口径（9,048）：合并 6,152（68.0%），未定 2,896 =
  非植物属/科冲突 2,434（如 Unuamitovirus/Scleroulivirus 等真菌属、Zeavirus 科冲突）+ 只到科 289 + 未入池 173。
- OTU 页并列「属（原始）」与「属（280 复核）」两列，两者不一致的 116 个 OTU 可直接对比。
- 工具集差异：280 与 246 原六工具共有 ACvirus/MetaBuli/MMseqs2；280 无 geNomad/DIAMOND-LCA（仓库自带 CAT/VITAP，本次未跑）。


## 十二、v2.7（2026-11-30）——属级合并为三工具（最终口径）

- 按操作者裁定：**geNomad / DIAMOND-LCA 结果较弱，不参与属判定**；属以 **ACvirus / MetaBuli / MMseqs2** 为准。
- 合并 246 原始注释与 280 复核两轮中的这三个工具判定（按 contig 归一名合并），逐 contig 投票：
  同名工具不重复计票，≥2 工具一致 = 共识，单工具 = 弱证据。
- 覆盖率（植物病毒科口径 6,371 OTU）：原始 3,139（49.3%）→ **合并 4,748（74.5%）**，其中 ≥2 工具 3,901。
- 全库口径（9,048）：合并 **5,976（66.0%）**；属未定 3,072 = 三工具均无属判定 476 +
  属名不在 VMR 植物属表/科冲突 2,596（多为真菌属，按门2 隔离）。
- 页面默认「合并（ACvirus+MetaBuli+MMseqs2）」；仍可切换查看「仅 280 复核」「仅原始」「所有来源并集」。
- OTU 页改为单列「属（合并）」并标注工具数。
- 新增列：`genus_merged / genus_merged_n / genus_merged_methods`；新表 `sv_genus_merged`。


## 十三、v2.8（2026-11-30）——移除真菌科展示

- 真菌科簇（Mitoviridae 1,725 / Totiviridae 482 / Narnaviridae 398 / Chrysoviridae 72，共 2,677）
  来自 v4 OTU 主表，是门1 剔除的部分，此前仅作门1 漏斗对照入站。
- 已从属页与 OTU 页彻底移除（页面只显示植物病毒科 6,371 簇）：
  * 属页：104 属 / 4,748 OTU（74.5%）/ 未定 1,623（三工具无判定 388 + 非植物属或科冲突 1,235）
  * OTU 页：6,371 个植物科簇；真菌簇不再列出
- 真菌科计数仅保留在「科→Run」页的门1 漏斗说明中（作为被剔除量），不进入属/OTU 视图。


## 十四、v3.0（2026-11-30）——信息架构重构（按操作者口径）

导航精简为 4 项：**候选检索 / 新病毒发现 / 科 · 属 / 样本**。
删除导航中的 Logan 数据、平台对比、方法与口径（路由保留，不再展示）。

- **科 · 属**：STAT 式左树导航。左侧 42 科（显示属数/OTU 数），点击展开属；
  右侧按选择展示属表或属内 OTU 表（含代表序列 FASTA）。
- **样本**：STAT 式样本表（Run / 宿主 / 宿主科 / 宿主属 / 国家 / 等级 / 科命中 /
  最高 id / 最高 score / 新带候选 / 命中的病毒科 / contigs / Logan）。
  等级 A–E（A 新带≥5 条且 score≥100 且有 contig；B 有新带；C 已知高信号；D 已知；E 弱），
  信号仅统计植物病毒科。
- **样本详情 `/serratus/sample/<acc>`**：合并原 OTU 与 Contig 两页——候选命中、
  contig 清单（含 OTU 归属与 FASTA）、OTU 表。
- 新增 `sv_sample` 表（15,212 run）：宿主谱系、科命中数、最高 id/score、新带数、代表科、等级。


## 十五、v3.1（2026-11-30）——Run 点击进入详情（对齐 STAT）

- 导航最终为 3 项：**候选检索 / 新病毒发现 / 科 · 属**（「样本」独立 tab 取消）。
- 检索表的 Run 列改为内部详情链接 `/serratus/sample/<acc>`（STAT 为 `/sra/run/<acc>`）；
  SRA / ENA / Serratus 微组装外链移到详情页顶部，检索表外链列保留快捷入口。
- 详情页：外链（NCBI SRA · ENA · Serratus 微组装）→ KPI（contig/OTU/Logan）→
  候选命中 → contig 清单（含 OTU 归属与 FASTA）→ OTU 表。
- 数据事实：候选库 156,690 runs 中只有 15,212 个在门3 植物 contig 层（39,944 contig），
  其余 run 详情页只有候选命中，页面会显式提示「该 run 不在门3 植物样本层」。
- `/serratus/samples` 列表路由保留但不再出现在导航（供批量浏览/筛选使用）。


## 十六、v3.2（2026-11-30）——视觉与语言统一

发现旧检索页与新页面是两套皮肤，已统一：

- **CSS 统一**：旧页自带的 header/nav/KPI/表格样式整段替换为新页面的设计 token
  （渐变 header、副标题独立成行、下划线 tab、KPI 卡片、统一表头/边框/页宽）；
  “占比条”由墨绿改为与新页一致的蓝色渐变。
- **语言统一**：旧页缺少 `/i18n.js`，导致站级导航固定英文；已给所有 Serratus 页面补上
  `i18n.js` + `site-nav.js`，语言选择跨页持久（实测中/EN 切换后四个页面保持一致）。
- `<html lang>` 统一为 `zh-CN`。


## 十七、v3.3（2026-11-30）——吸收 Serratus Explorer 的展示方式

对照 https://serratus.io/explorer/rdrp 的布局，把其核心视图并入「科 · 属」页：

| Serratus Explorer | 我们的对应 |
|---|---|
| 左侧：Family/GenBank/SRA Run 检索 + 分类下拉 | 左侧：42 科 → 属 树（分类导航） |
| 左侧：identity / score 滑条 | 右侧「序列」页的 Score ≥ / Identity ≥ 输入 |
| 左侧：identity 分布直方图 | 右侧「序列」页顶部 Identity 分布条形图（5 分箱） |
| 「View N Matches」 | 顶部标签页 + 列表 + Download Matches CSV |
| 右侧：Sequence 标签（Coverage Heatmap + Score/Identity/Reads 色条） | 右侧「序列」标签：25-bin 覆盖热图 + Score/Identity/Reads 色条 |
| Geo 标签 | 「地理」标签：国家分布条形 |
| Host 标签 | 「宿主」标签：宿主物种分布条形 |

- 覆盖率数据：新增 `sv_cov`（281,442 行，20 个科，来自 Explorer 逐 run CSV，
  含 25-bin `coverage_bins`）；无数据的科（Explorer 502/空返回）显示说明。
- 覆盖编码：25 字符，字符越靠后覆盖越高，按六级白→红渲染（页面已注明）。
- 热图每行 Run 链接到样本详情（候选命中 / contig / OTU）。


## 十八、v3.4（2026-11-30）——补充已知病毒 contig（rdrp1 索引）

- 从 246 `rdrp1.mu.fa`（3.4GB，8,552,990 条 contig）抽取 run→contig 元数据，
  建独立索引库 `contig_index.db`（表 `contig(run, contig, length, depth)`，685MB，含 run 索引）。
- 覆盖：488,292 个 run；候选库 156,690 个 run 中命中 **95,009（60.6%）**，
  植物候选 73,018 中命中 42,778（58.6%）。
- 样本详情页改为读取该索引：列出该 run 的全部 contig（不只 novel），
  标注「novel / 已知·未入池」；novel 的给 OTU FASTA，已知的给 Serratus assembly 外链。
- KPI 的 Contig 数改为索引总数，并显示其中 novel 条数。
- 仍不在索引中的 run（如 SRR12464142）会显示说明：该 run 无 rdrp1 微组装记录，
  可用顶部「Serratus 微组装」外链查看。
- 构建脚本：`build_contig_index.py`（在本机运行，读取 246 导出的 zst）。


### 已知病毒补充的边界（v3.4 补记）
- rdrp1 索引覆盖 488,292 个 run；候选库 156,690 中 95,009 有 rdrp1 微组装。
- 其余 61,681 个候选 run 抽样 15 个查 Serratus S3：**15/15 返回 404**——上游本就没有微组装，
  不是本项目的缺口，页面已明确提示。


## 十九、v3.5（2026-11-30）——全站收敛到 42 植物病毒科 + 属黑名单

- 植物病毒科口径：以 `fam42_final_20261031.csv` 的 42 科为准（剔除 "Reoviridae(旧名…)" 别名行）。
- 候选层新增 `plant_family` 标记：325,249 → **199,329** 条植物科候选；所有 API/页面默认只出植物科
  （`scope=all` 仅作内部排查）。
- 样本表 `sv_sample`、覆盖表 `sv_cov`（19 科）、family/genus/OTU/taxonomy 全部按 42 科过滤；
  分类树只显示 42 个植物病毒科（真菌科不再出现）。
- 属黑名单：加载 `blacklist_344_genera.csv`（344 个非植物属，均落在植物病毒科内）；
  `sv_otu.blacklisted` 标记 + 所有属/OTU 查询硬过滤。当前站点 106 个已注释属中黑名单命中 0
  （因属注释已要求 VMR 植物属一致），过滤作为防回归保险。
- 首页检索 KPI 更新为：植物科候选 199,329 / 植物来源 102,700 / 可检出科 21（42 科口径）。


## 二十、v3.6（2026-11-30）——信息架构重排（对齐 STAT，三项）

去重原则：**同一实体归一个页面**。STAT 是「概览 / 病毒→宿主 / 样本 / 方法」，
我们收敛为三项：

| 导航 | 页面 | 内容 | 合并自 |
|---|---|---|---|
| **概览** | `/serratus/overview`（新） | KPI（199,329 候选 / 21 可检出科 / 6,268 OTU / 1,134 潜在新病毒）+ Top10 科 + Top10 宿主 + Identity 分布 + Top8 国家 | 旧检索页的「总览」子页 |
| **样本检索** | `/serratus/`（原 SPA，去掉总览子页） | run 级检索（科/窗口/宿主/score/identity/reads/Logan），子页：检索表 / 宿主分布 / 植物宿主库 / 数据说明 | 原「候选检索」 |
| **科 · 属** | `/serratus/taxonomy` | 左侧 42 科→属树；右侧 tabs：属 / **潜在新病毒**（原「新病毒发现」并入）/ 序列（覆盖热图）/ 地理 / 宿主 | 原「科·属」+「新病毒发现」 |

- 「新病毒发现」不再单列 tab，改为 科·属 内的「潜在新病毒」视图（12 纯科内属未定 OTU）；
  原 `/serratus/novel` 保留为深链（含 A–D 分级与年份趋势）。
- 重复项处理：候选检索与样本本质都是 run → 合成「样本检索」；科属与新病毒发现本质都是 OTU → 合成「科·属」。
- 首页 nav 同步为 概览 / 样本检索 / 科 · 属 三项。


## 二十一、v3.7（2026-11-30）——按操作者意见再精简

- **宿主分布并入概览**：概览页新增「宿主分布 Top 100」与「国家分布 Top 100」（可滚动），
  不再放在样本检索页。
- **植物宿主库删除**：该子页只列物种/属/科计数，无下钻入口，已整块移除。
- **数据说明删除**：检索页的说明子页移除（口径说明由概览脚注与「方法与口径」深链承担）。
- 样本检索页只剩「检索表」：筛选（科/窗口/宿主类/score/identity/reads/菌种国家/Logan/排序）
  + 结果表 + CSV 导出；SPA 无子 tab。
- 导航仍为三项：概览 / 样本检索 / 科 · 属。


## 二十二、v3.8（2026-11-30）——植物宿主库恢复并支持下钻

- `/serratus/hosts`（导航第 4 项「宿主库」）：左侧 科 → 属 树（369 科 / 7,566 物种），
  右侧 属→种 表；点种显示该宿主的 run × 病毒科命中（可继续点 Run 进样本详情）。
- 支持物种搜索框（跨科属匹配）。
- 概览「宿主分布」卡片头部加直达链接。
- 数据源 `plant_host`（organism/genus/family × n_runs/n_cand）+ `candidates`（species→runs）。


## 二十三、v3.9（2026-11-30）——导航命名与宿主去重

- 导航改为 **概览 / 样本检索 / 植物病毒 / 宿主植物**：
  * 「科 · 属」→「植物病毒」（对应 STAT 的「病毒 → 宿主域」方向命名）
  * 「宿主库」→「宿主植物」（对应 STAT 的「植物 → 病毒」方向命名）
- 修复宿主重复：原 `plant_host` 有严格 2× 重复（7,566 行 / 3,783 唯一物种），
  新建 `sv_host` 按物种去重（3,783 行），宿主页全部改用；Poaceae 由 638 种纠正为 319 种、
  Zea 由 12 种纠正为 6 种。
- 参数联动：属表、种表、搜索、计数均走 `sv_host`。


## 二十四、v4.0（2026-11-30）——样本检索表：表头排序 + Run 筛选

- **表头点击排序**：Run / 科 / 窗口 / identity / score / reads / depth / 宿主 / 物种 / 国家 / 日期 / Logan
  共 12 列可点击排序，再点一次切换升降序（▲/▼ 指示）；默认 score 降序。
- **API 排序白名单扩展**：score/nreads/identity/depth/date/run/family/window/organism/country/host/logan
  各支持 asc/desc（`/serratus/api/candidates?sort=identity_asc`）。
- **新增 Run 筛选框**：按 SRR/ERR/DRR 前缀模糊匹配（`run=` 参数）。
- 原有筛选保留：病毒科、窗口、宿主类、score≥、identity≥、n_reads≥、物种/国家、Logan；导出 CSV 跟随当前筛选与排序。
- 实测：点 identity → 100（降序），再点 → 50（升序）；Run=SRR1289905 → 14 条。


## 二十五、v4.1（2026-11-30）——发现分级（新种/新属/新科）

新增「发现分级」页 `/serratus/novelty`（导航第 5 项），OTU 级四档：

| 级别 | 判据 | OTU |
|---|---|---:|
| 已知近缘 | 有属注释 且 代表 run 该科最优 identity ≥90 | **392** |
| 新种候选 | 有属注释 且 identity <90（同属远缘） | **4,356** |
| 新属候选 | 12 纯植物病毒科内 属未定 | **316** |
| 混合科属未定 | 混合科内属未定（门2 不列为新属） | **1,204** |

- 新科候选 **= 0**：门1 要求 contig 落在植物病毒科内，科级新发现无法由 RdRP 比对直接给出，
  需系统发育定位（分析层待补）。
- identity 取该 OTU 代表 run 在该科的最优比对（5,684/6,268 OTU 有值，584 个缺 identity）。
- 数据表 `sv_novelty`；页面支持按级别/科筛选、CSV 导出、逐 OTU FASTA 下载。
- 概览 KPI 改为「新属候选 316 / 新种候选 4,356」。


## 二十六、v4.2（2026-11-30）——弱信号（score 10–49）入库但默认隐藏

- 从 21 个科的 Explorer CSV 导入 score 10–49 的弱信号 **188,148 条**（去重：已存在
  run×family 的强信号不重复导入；宿主/国家/日期取自 runs_meta，host_label 记 unknown）。
- `candidates.weak` 标记：默认所有查询加 `weak=0`；概览聚合、样本表、样本详情候选、
  宿主页 run 列表、novelty identity 均只看强信号。
- 检索页新增「弱信号」下拉：**不含（默认）/ 包含 score 10–49**；勾选后总数
  199,329 → **387,477**，弱行 Score 列带「弱」标记。
- 覆盖热图（sv_cov）本就含 score≥10 全量，不受影响。


## 二十七、v4.3（2026-11-30）——Logan 直连下载

- 检索表 Logan 列改为**直连 AWS S3 下载**：`logan-pub.s3.us-east-1.amazonaws.com/c/<acc>/<acc>.contigs.fa.zst`（实测 206 可下）。
  * 绿色「有 ⬇」= 本项目已下载并去宿主（iyun280 有副本）
  * 灰色「⬇」= 本地无副本，但可直接从 Logan 官方桶下载（多为上游存在，实测含本标记的 run 也可下）
- 样本详情页外链行新增「Logan contigs（.fa.zst）」下载。
- 筛选标签改为「Logan 本地副本」，避免误读为"上游无文件"。
- 文件为 zstd 压缩（.fa.zst），需 `zstd -d` 解压。

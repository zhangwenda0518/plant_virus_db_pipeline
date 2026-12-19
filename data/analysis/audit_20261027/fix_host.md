# 宿主维度修复：virus_host_range.tsv schema 修正 + 介体文献宿主回写

日期：2026-10-27　执行：host-fix（task-5）　工作目录：`D:\桌面\C-host_classify\plant_virus_db_pipeline`

## 0. 一页结论

审计（`analysis/audit_20261027/coverage.md` §2.2）指出的两处缺陷**位置与任务描述不同**，已按下表实测结果修复，并顺带把 8,407 条文献宿主边（`8.plant-insect/vector_host_lit.json`）回写进生产表。

| 指标 | before | after | 变化 |
| --- | --- | --- | --- |
| 表行数（有 curated 行的物种） | 4,729 | 4,755 | **+26** |
| 宿主槽位总数（Σ len(Host_List)） | 13,918 | 15,626 | **+1,708（+12.27%）** |
| 平均宿主数/行 | 2.943 | 3.286 | +0.343 |
| 宿主数 >10 的行 | 219 | 259 | +40 |
| 单行最多宿主 | 421 | 474 | +53 |
| **Num_Hosts 列可见槽位** | 10,205（被截断到 10） | 15,626（= 完整列表） | **+5,421** |
| 审计 has_any_host | 5,024 / 5,177 | **5,040 / 5,177** | **+16（+0.32%）** |
| 审计 has_host_curated | 4,729 | 4,755 | +26 |
| 审计 gap_host | 153 | 137 | −16 |
| 审计 species_total | 5,177 | 5,177 | 0（基座未动） |

一句话：**coverage 物种数只 +16（符合预期，别夸大）**；真正的收益在 `Host_List` 完整度——宿主槽位 +12.27%、被截断而"看不见"的 3,713 个槽位全部恢复可见，另有 1,708 个文献新槽位进表。

## 1. 缺陷实测（与任务描述的差异）

旧表头：`Species  Family  Host_Range  Num_Hosts  Host_List`（4,729 行，全部 5 列）。

- col3 `Host_Range` = **纯数字计数**（4,729/4,729 全为数字，合计 13,918）。
- col4 `Num_Hosts` = **逗号分隔宿主列表，被截断到最多 10 个**（合计 10,205；250 行正好 10 个）。
- col5 `Host_List` = 分号分隔**完整**列表（合计 13,918；最大 421；219 行 >10）。

即：**列名与内容整体错位一列**（`Host_Range` 里装计数、`Num_Hosts` 里装列表），且**截断发生在 `Num_Hosts`（靠前的列表列）**，不是 `Host_List`。校验：`Host_Range == len(Host_List)` 在 4,729/4,729 行成立，`== len(Num_Hosts)` 仅 4,510 行。丢失槽位 = 13,918 − 10,205 = **3,713**。

这正是 coverage 审计"0 变动"的原因：审计按列名取值（`audit_coverage.py:310` 读 `Host_Range` 当计数、`:315` 读 `Host_List` 当名字），两个回退恰好都落在正确的一列上，所以错位与截断一直不体现为覆盖率变化。

## 2. 修复 1：schema 就地修正

脚本：`docs/data/host_analysis/tools/fix_host_range_schema.py`（幂等，`--dry-run` 可试跑）

- 新表头（前 5 列语义归位，新增 3 列追加在后）：`Species  Family  Num_Hosts  Host_List  Host_Range  Origin  Evidence_DOI  Lit_Edge_Count`
  - `Num_Hosts` / `Host_Range` 均为数字且 `= len(Host_List)`（`Host_Range` 作为 legacy 别名保留，供既有读者继续工作）。
  - `Host_List` = 唯一的分号分隔完整宿主列表（不会再有"两种列表列"的歧义）。
- 备份：`docs/data/host_analysis/virus_host_range.tsv.bak_before_hostfix`（原始遗留布局，勿删）。
- 报告：`_probe/host_fix/schema_report.json`（含从备份重算的 `legacy_before_fix`，before 数字可复现）。
- 校验全 0：`Num_Hosts ≠ len(Host_List)` 0 行、`Host_Range ≠ len(Host_List)` 0 行、重复宿主 0 行、空 `Host_List` 0 行；13,918 槽位一个不丢（max 421 / mean 2.943 与修复前一致）。

## 3. 修复 2：文献宿主回写（别名桥接）

脚本：`docs/data/host_analysis/tools/apply_lit_hosts.py`；桥接字典落盘 `docs/data/host_analysis/host_name_bridge.tsv`（2,501 行 = distinct 原始 target × 解析结果 × 方法 × 边数，可逐条复核）；报告 `_probe/host_fix/apply_lit_hosts_report.json`；备份 `docs/data/host_analysis/virus_host_range.tsv.bak_before_lit`。

### 3.1 物种键桥接（漏 90%+ 的那一步）
`8.plant-insect/vector_host_lit.json` 里 8,407 条 `infects_host` 边；病毒名先在 **5,177 基座**里精确匹配，再走别名：

- `docs/data/species_crosswalk.tsv` 的 `ictv_name` + `ncbi_names`
- `docs/data/species_aliases.tsv` 的 `ictv_name` / `ncbi_names` / `abbreviations`
- `docs/data/name_mapping.tsv` 的 `Lookup_Key` / `Common_Name` / `Abbreviation`（仅当 `ICTV_Name` ∈ 基座）

反查索引 10,993 个键。结果：**6,310 / 8,407 条边**匹配到基座物种（其余 2,097 条是文献名在 5,177 基座里没有对应物种，不是宿主侧问题）。

### 3.2 宿主名桥接（俗名 vs 拉丁双名）
`resolve_host` 逐级尝试，顺序与理由都写在脚本里：清洗（去地点子句/`cultivar 'X'`/`(cv. …)`/`×`）→ 去作物后缀（plants/plants/trees/vines/…）→ 动物·泛称排除 → 括号内拉丁（`tomato (Solanum lycopersicum L.)`）→ 属名缩写展开（`N. benthamiana`、`C. quinoa`，用表内 1,212 个属 + 属频次消歧）→ 小写俗名/科名/表内词表/旧名同义词 → 前置修饰词回退（`Croatian grapevines`→`grapevine`）→ 拉丁双名（要求是真正的双名）。

宿主名解析结果：**5,764 / 8,407 条边**（68.6%）；`excluded` 269（动物/泛指：plants/host plants/cattle/…）、`excluded_genera` 9（真菌/昆虫/脊椎动物属）、`unresolved` 276（主要是品种名与品种代号：`Gala`、`Yolo Wonder`、`Col-0`、`IR64`）。

方法分布（收敛后最后一轮的**边级**计数，拆分/修饰词回退会额外记子项，故合计 6,326 > 5,764 条边）：`vocab_common` 2,281 / `common_bridge` 2,095 / `paren_latin` 484 / `genus_abbrev` 288 / `excluded` 269 / `latin_verbatim` 210 / `family_bridge` 166 / `common_bridge_tail` 143 / `synonym_bridge` 24 / `vocab_common_tail` 24 / `common_bridge_split` 13（"tomato and pepper" 这类多宿主串）/ `family_bridge_tail` 11 / `excluded_genera` 9 / `multi_split` 8 / `latin_genus` 8 / `genus_abbrev_synonym` 7 等。`unresolved` 276 不计入写入。

### 3.3 写入规则（只增不减）
- 逐物种在既有 `Host_List` **之后追加**新宿主，大小写不敏感去重；**没有任何一行丢失过宿主**（对 4,729 行逐行比对 `.bak_before_lit`：`rows that LOST a host: 0`；Species 集合无删除）。
- `Num_Hosts = Host_Range = len(Host_List)`；`Origin` 标 `metadata` / `metadata+lit_edges`（4,119 / 610）/ `lit_edges`（26，新行）；`Evidence_DOI` = 贡献新宿主的边 DOI（去重取前 8，631 行有值）；`Lit_Edge_Count` = 解析到的边数（636 行 >0）。仅极少数贡献边的 DOI 为空。
- 无 curated 行的物种新开一行（26 个，全部 ∈ 5,177 基座，Family 取自 `docs/data/plant_virus_taxonomy_crosswalk.tsv`），因此行数 4,729 → **4,755**。
- 新增 distinct 宿主名 302 个（`Solanaceae` 31 边、`Pisum sativum` 24、`Petunia hybrida` 17、`Citrus limon` 7、`Physalis floridana` 7…）；1,708 个新槽位里大部分是"已存在于别的行的宿主被补到更多病毒"，而非新名字（610 个既有物种获得新宿主）。

### 3.4 幂等与收敛（为什么不是"跑一遍就完"）
首版脚本跑第二遍会再新增（1,693 → 15 槽位），根因是**回写会扩大宿主词表**（3,180 名称/1,212 属 → 3,483 名称/1,308 属），上一轮因"名字不在表内"而放弃的属缩写/俗名下一轮就能解析。修法：`apply_lit_hosts.py` 内部递归扫描，直到某一轮新增为 0（上限 3 轮）。验证：

- 从 `.bak_before_lit` **单次运行**即收敛（1,693 → 15 → 0），产物与"反复手动重跑"的表 **SHA256 完全一致**。
- 对已收敛的表再跑一次：`species with new hosts: 0 / new host slots: 0`，`Origin`/DOI/`Lit_Edge_Count` 不叠加。
- 报告里的 `cumulative_vs_backup` 从备份重算（`rows 4,729 → 4,755`、`slots 13,918 → 15,626`），不受"最后一轮新增为 0"影响而显示成 0。

## 4. 修复 3：派生表刷新

- `docs/data/host_analysis/virus_host_range_summary.tsv`（46 行，按科汇总）：**已重算**。先用 `.bak_before_lit` 反推验证规则与旧文件**逐字节一致**（`python docs/data/host_analysis/tools/refresh_host_summary.py --check` → `exact match: True`，46/46 行的 `Num_Species`/`Total_Hosts`/`Host_List` 全部相同；规则 = 科内 distinct 宿主数 + 前 20 名截断）。重算后 `Num_Species` 合计 4,729 → 4,755，例：Potyviridae 959→1,050 宿主、Geminiviridae 853→903、Bromoviridae 614→688、Virgaviridae 343→422、Tospoviridae 239→305。备份 `virus_host_range_summary.tsv.bak_before_refresh`。
- `docs/data/host_analysis/host_frequency.tsv`（200 行）：**未动**。它不是本表的派生表——200 行 Count 合计 142,048、Percentage 合计 86.19%，外推语料约 164,783 条宿主记录（本表只有 15,626 槽位），来自更大的权威语料，我的改动不影响它。

## 5. 审计 before/after（可复现命令）

```
$env:PYTHONIOENCODING='utf-8'
C:\Python312\python.exe 20.coverage_audit\audit_coverage.py --root . --out _probe\coverage_hostcheck_before   # 修复前基线
C:\Python312\python.exe 20.coverage_audit\audit_coverage.py --root . --out _probe\coverage_hostcheck          # 修复后
```

- 日志：`[host] rows=4729 mapped=4729 unmatched=0` → `[host] rows=4755 mapped=4755 unmatched=0`（宿主表 100% 映射到基座，无孤儿）。
- `has_any_host` 5,024 → **5,040（+16，+0.32%）**；`gap_host` 153 → 137。与预期 +10~20 物种一致：新增 26 行里只有 16 行是"此前既无 metadata 也无 curated"的真空白物种。
- `host_domain_counts`：plant 4,939 → 4,958（+19）、unknown 172 → 137（−35）、animal 47 → 47（**未增**，动物宿主全部拦在表外）、mixed 19 → 16。
- `host_metadata_buckets` 不变（该桶由 NCBI Host 元数据计算，与 curated 表无关）。
- ⚠️ 并发噪声：同批审计里 `has_vector` 1,374 → 1,380、`vector_domain_counts` 等变化来自**同事正在改的 vector 侧**（`8.plant-insect/virus_vector_host.tsv` / `virus_vector_merged.json` / `audit_coverage.py` 在我作业期间由他人编辑），与本次宿主修复无关，不要算进本报告收益。

## 6. generator 排查（关键：下次重跑会不会回退）

- 全库 grep（`*.py/*.md/*.ps1/*.ipynb`，排除 `.pixi`/`archive`/`node_modules`）：**没有任何 generator 脚本写 `virus_host_range.tsv`**，只有读者（`20.coverage_audit/audit_coverage.py`、`3.virus_explorer/app.py:2459`、`app_server.py:1830`、`build_assertions.py`、`apply_supplement.py`、`19.api_gateway/registry.py:195-197`）与报告引用。表是静态产物 → **不存在"改了表但下次 generator 覆盖"的回退风险**。
- 任务里提到的 `8.plant-insect/supplement/fix_host_range_schema.py` **不存在**；真正的同名脚本在 `20.coverage_audit/supplement/fix_host_range_schema.py`（属 pipeline-fix 的写范围，我未修改）。它的历史缺陷 `hosts = split_hosts(list_a) or split_hosts(list_b)` **优先取被截断的列表列**（旧布局下导致 219 行仍截断，即其报告 `mismatch_count=219` 的来源）。修复后它的定位读法 `r[:5] = species, family, Num_Hosts, Host_List, Host_Range` 恰好成立（`list_a` 现在是完整 `Host_List`、`count_s` 是数字），因此**对新布局它已能产出正确结果**；但它写着 `OUT/supplement/virus_host_range.fixed.tsv`，**切勿用它对旧快照（.bak_before_hostfix）再跑**并把产物当真。建议 pipeline-fix 加"表头感知"分支或直接退役该脚本。
- 兼容性：新布局前 5 列语义已归位，`audit_coverage.py` / app / api_gateway 都按列名取，无需改动；唯一按位置读的上游脚本见上。

## 7. 未做 / 建议 / 风险

未做（有意）：
1. 未改 5,177 物种基座：`docs/data/species_crosswalk.tsv` 仍 5,178 行（含表头），行集合未变。
2. 未碰 `8.plant-insect/virus_vector_host.tsv`、`virus_vector_merged.json`、`vector_host_lit.json`（只读）、`20.coverage_audit/**`、`3.virus_explorer/**`。
3. 未执行任何 git 操作。

风险与建议：
- **剩余可回收量**：2,097 条边的病毒名无法映射到基座物种（文献名 vs 5,177 基座口径差异），另有 276 条宿主名未解析（多数是品种名/品种代号）。要再涨 coverage 应优先做**病毒名侧**歧义消解，宿主侧收益已接近枯竭。
- **同义词改名的可复核性**：`Lycopersicon esculentum`→`Solanum lycopersicum`、`Vigna sinensis`→`Vigna unguiculata`、`Brassica campestris`→`Brassica rapa` 等做了现代名归一，逐行 diff 会看到"宿主被改名"；这类决定逐条记录在 `host_name_bridge.tsv` 的 `method` 列（`synonym_bridge` / `paren_latin` / `vocab_common`）。
- **少量噪声**：`Arenaria interpres`（鸟类）漏过 1 条；属名缩写展开在多个属共享种加词时按"表内属频次最高"取值（如 `A. chinensis`→Actinidia chinensis），属启发式、已记录方法名。
- **`virus_host_range_summary.tsv` 的 Host_List 仍只列前 20 名**（沿用旧约定，`Total_Hosts` 给真实数字）。若下游需要完整名单，请改读 `virus_host_range.tsv`。
- 旧快照 `*.bak_before_hostfix` / `*.bak_before_lit` / `*.bak_before_refresh` 建议保留到验收后，便于 before/after 复核。

## 8. 变更文件清单

| 文件 | 动作 |
| --- | --- |
| `docs/data/host_analysis/virus_host_range.tsv` | 改：schema 归位 + 文献宿主回写（4,729→4,755 行，13,918→15,626 槽位） |
| `docs/data/host_analysis/virus_host_range.tsv.bak_before_hostfix` | 新增（遗留布局快照） |
| `docs/data/host_analysis/virus_host_range.tsv.bak_before_lit` | 新增（回写前快照） |
| `docs/data/host_analysis/virus_host_range_summary.tsv` | 改：按科重算（4,729→4,755，宿主数上调） |
| `docs/data/host_analysis/virus_host_range_summary.tsv.bak_before_refresh` | 新增 |
| `docs/data/host_analysis/host_name_bridge.tsv` | 新增：2,501 行宿名桥接审计表 |
| `docs/data/host_analysis/tools/fix_host_range_schema.py` | 新增（幂等 schema 修复） |
| `docs/data/host_analysis/tools/apply_lit_hosts.py` | 新增（文献边回写 + 桥接） |
| `docs/data/host_analysis/tools/refresh_host_summary.py` | 新增（派生表重算，`--check` 可验证规则） |
| `_probe/host_fix/schema_report.json`、`_probe/host_fix/apply_lit_hosts_report.json` | 新增（机器可读报告） |
| `_probe/coverage_hostcheck_before/`、`_probe/coverage_hostcheck/` | 新增（审计 before/after 全套输出） |

一键复现：

```
$env:PYTHONIOENCODING='utf-8'
C:\Python312\python.exe docs\data\host_analysis\tools\fix_host_range_schema.py --dry-run
C:\Python312\python.exe docs\data\host_analysis\tools\apply_lit_hosts.py --dry-run
# 规则溯源：从旧数据重算，比对刷新前的旧派生表（应 exact match: True）
C:\Python312\python.exe docs\data\host_analysis\tools\refresh_host_summary.py --check
# 新鲜度：当前表 对 当前派生表（应 exact match: True）
C:\Python312\python.exe docs\data\host_analysis\tools\refresh_host_summary.py --check --from docs\data\host_analysis\virus_host_range.tsv --against docs\data\host_analysis\virus_host_range_summary.tsv
```

（三个脚本默认都会保留/生成备份；重复执行不产生重复宿主、不重复追加 Origin/DOI，schema 修复脚本对已修复表只重算计数并保留 Origin/DOI/Lit_Edge_Count。）

# PVDive × 本地植物病毒库 比对报告

- 比对日期: 2026-11-15
- PVDive 数据版本: API v1.1.0, dataset 2026-09-30（VMR MSL41.v1.20260320）
- 本地库版本: 2026-10-27 快照（SOURCE_ICTV=MSL41 2026-03-20；Ref 9,183 / Full 211,378）
- 数据来源:
  - PVDive REST API 全量: `data/external/pvdive/{viruses,isolates,host-plants}.json`
    （viruses 2,832 / isolates 832 / host-plants 267；许可证 CC BY 4.0）
  - 本地: `docs/data/Plant_Virus_Ref.Info.tsv`（8,787 行）、`docs/data/Plant_Virus_Full.Info.tsv`（211,378+ 行）
- 论文: Osojnik et al. 2026, Nucleic Acids Res, doi:10.1093/nar/gkag1085

## 一、总体规模

| 维度 | PVDive | 本地库 | 结论 |
|---|---|---|---|
| 病毒物种实体 | 2,832 | 5,171（Ref.Species_ICTV 唯一值） | 本地 ≈ 1.8× |
| 分离物/样本 | 832（DSMZ 保藏） | —（本地为序列级，非保藏级） | 维度不同 |
| 序列条目 | 1,141 GenBank accession | 213,111 唯一 accession | 本地 ≈ 187× |

PVDive 的独特价值不在规模，而在：DSMZ 保藏分离物的**样本级元数据**（采样日期精度、
样本传承史、混合感染标记、确认状态、Nagoya 协议链接）、**新旧名权威映射**、
EPPO 代码、寄主 WFO 谱系——这些是本地表没有的维度。

## 二、物种覆盖（正向: PVDive → 本地）

- 2,832 个 PVDive 物种中:
  - **2,654（93.8%）** 以 ICTV 双名直接命中本地 `Species_ICTV`
  - **12（0.4%）** 经旧名映射命中
  - **166（5.9%）** 本地缺失 → `pvdive_not_in_local.tsv`
- 166 缺失拆分:
  - **108 个**属设计性口径排除（C4/U1 的排除科清单:
    Genomoviridae 35 / Fiersviridae 33 / Pseudoviridae 22 / Mitoviridae 9 /
    Chrysoviridae 4 等——内源元件、真菌病毒、CRESS-like 污染易感科）
  - **58 个候选真缺口** → `pvdive_missing_candidates.tsv`

## 三、物种覆盖（反向: 本地 → PVDive)

- 本地 9,050 个唯一名称中 **4,138 个不在 PVDive**（含大量 NCBI 分离株级后缀名
  `-[location:...]` 噪声；剔除噪声后 PVDive 收录仍明显窄于本地）
- PVDive 只覆盖 ICTV 分类实体 + DSMZ 关注名单，不含 NCBI 分离株级命名

## 四、分类一致性（属+科）

- 2,643 可比对物种对: **2,621（99.2%）完全一致**
- 22 个"不一致"全部是 PVDive 侧 `classifiedByIctv=false` + 空 lineage
  （PVDive 数据质量小缺口，含 "Endive yellows virus" 这种确定 ICTV 物种；
  本地 VMR 列反而更完整）

## 五、序列（accession）重叠

- PVDive 分离物带 1,141 个 GenBank accession:
  - **1,109（97.2%）** 已在本地 Full 表
  - 51 个进入本地 Ref 代表集
  - **32 个本地缺失**，全部来自 3 个物种:
    - **Orthotospovirus tomatomaculae**（Tospovirus，27 条 MZ/MT/MW/ON/OQ/OR）
    - **Miraophiovirus lactucae**（4 条 ON398506-509）
    - **Stralarivirus fragariae**（1 条 OQ953830，对应 Strawberry latent ringspot
      virus satellite RNA——本地口径把卫星 RNA 排除了）

## 六、候选真缺口清单（58 种，重点看这些）

高价值（知名病原 + 本地完全无记录）:
- **Tymovirus melonis** = Melon rugose mosaic virus（葫芦重要病原）
- **Fijivirus allii** = Garlic dwarf virus；**Fijivirus digitariae** = Pangola stunt virus
- **Phytoreovirus vulnustumoris** = Wound tumor virus
- **Nepovirus maculanulatum** = Mulberry ringspot virus；Nepovirus cichorii /
  aegaeum / hibisci / trifolii（共 6 个 Nepovirus）
- **Potyvirus daturae** = Datura shoestring virus；Potyvirus commelinae /
  iris / nothoscordi / pastinacae / batatamaculae（共 6 个 Potyvirus）
- **Tymovirus arachidis / calopogonii / theobromatis / voandzeiae**（共 5 个 Tymovirus）
- **Umbravirus lactucae** = Lettuce speckles mottle virus
- **Comovirus glycinis / musivi / pisi / ulluci**（4 个 Comovirus）
- Tenuivirus echinochloae（= Echinochloa hoja blanca virus）、
  Oryzavirus echinochloae、Polerovirus TNDV、Tobamovirus ulluci、
  Hordeivirus anthoxanthi、Spicivirus sani 等其余
- 19 个 unclassified（Ahlum waterborne virus、Banana virus X、Bean mild mosaic
  virus、Cucumber soil-borne virus 等）

初步归因（待验证）: 这些物种在 VMR MSL41 里都有，本地 VMR 同为 MSL41，因此不是
版本差。更可能是**收集阶段按 NCBI taxid/host 过滤时丢失**（如 host 标注为昆虫
传毒介体细胞培养、或 taxid 树挂载点遗漏），建议用 H1/V1 的收集日志对上述物种
做定向回补（`V1_vmr_directed_collect.py` 正好是定向收集入口）。

## 七、本地可从 PVDive 拿到的增量

1. 新旧名映射表（`virusNames.names` ↔ ICTV 双名）——比 name_mapping.tsv 更权威
2. EPPO 代码（约千级物种带 EPPO ID）
3. DSMZ 832 个保藏分离物的样本级元数据（采样年份+精度、传承史、混合感染、
   GenBank 链接）
4. 寄主 WFO 谱系与 WFO ID（267 种寄主）
5. 数据许可 CC BY 4.0，可直接入库，引用 doi:10.1093/nar/gkag1085

## 附: 产物文件

| 文件 | 内容 |
|---|---|
| `data/external/pvdive/viruses.json` + `viruses_flat.tsv` | PVDive 全量物种 |
| `data/external/pvdive/isolates.json` + `isolates_flat.tsv` | PVDive 全量分离物 |
| `data/external/pvdive/host-plants.json` | PVDive 全量寄主 |
| `out/pvdive_compare/local_species.tsv` | 本地唯一物种名清单（9,050） |
| `out/pvdive_compare/pvdive_not_in_local.tsv` | PVDive 有而本地无（166） |
| `out/pvdive_compare/pvdive_missing_candidates.tsv` | 候选真缺口（58） |
| `out/pvdive_compare/local_not_in_pvdive.tsv` | 本地有而 PVDive 无（4,138） |

---

# 八、PVDive 图库采集（10.virus_photos 增源）

采集日期: 2026-11-15。PVDive Gallery explorer 匿名可浏览（分页 10 页×16 项 = **151 条记录 / 151 张图 / 53 个物种**）。

## 采集与许可

- **入口**: https://pvdive.dsmz.com/gallery-explorer (分页 UI 匿名可访问)
- **清单接口** `/api/gallery` 需要会话 token（匿名 token 仅在首次加载时发放一次，不可重放），但**静态图片 `/img/gallery/...` 匿名可下载**（已实测 200）
- **许可**: 全部 CC BY 4.0（页面每图注明），引用 doi:10.1093/nar/gkag1085
- 方法: 浏览器自动化遍历 10 页分页, 从卡片模态框提取元数据（寄主/寄主类型/DSMZ 编号/病毒内容）, 再用 urllib 下载静态图
- 每张图自带 DSMZ 保藏号（PV-xxxx）与寄主标注 —— **本地 unified_gallery.json 里没有这两个字段**（EPPO/DPV 图无保藏号）

## 产物

| 文件 | 内容 |
|---|---|
| `data/external/pvdive/gallery/` (151 张 jpg) | 症状/寄主照片, 文件名 `PV-xxxx_原文件名.jpg` |
| `data/external/pvdive/gallery_manifest.tsv` | 151 行: photo_id, local_file, virus_binomial, host, host_type, remote, license |
`gallery_manifest.tsv` 的 `virus_binomial` 已对齐 PVDive 的 ICTV 双名（经 virusNames 旧名映射）。

## 与现有图库（unified_gallery.json, 3,183 条 / EPPO+DPV+PDF+专著+Open-i）的对比

- 53 个物种中: **20 物种与现有图库重叠**（30 张图），**33 物种为新增**（73 张图 → 图库覆盖物种 +1.0%），包含本地序列库缺口物种 **Nepovirus betae**（PV-0179, Nicotiana clevelandii 实验寄主照片）
 Nepovirus betae 在候选缺口清单里，图+元数据+保藏号一次到位。
- 现有图库强项是症状图（EPPO/DPV 有 photographer/caption/symptoms 标注）；PVDive 强项是**保藏级溯源**（保藏号/寄主类型 original/experimental/DSMZ 保藏现场照）——互补不重复

## 建议入库动作（待确认后执行）

1. 把 `gallery_manifest.tsv` 151 条按 unified schema 转换后并入 `unified_gallery.json`（source=PVDive-DSMZ）
2. photo browser 网页 (photos.html) 的 source filter 加 "PVDive-10.virus_photos 模块加 PVDive 源卡片说明 + CC BY 4.0 硬性标注
3. 后续可在 monthly_update.sh 加 PVDive gallery 分页巡检（分页数变化=有新图）


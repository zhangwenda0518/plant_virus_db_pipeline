# src/tools/rna_structure — RNA 二级结构层（MUSES 风格三源共识试点）

RNA 结构层的**小规模试点**：把热力学最小自由能结构（RNAfold）与深度学习配对概率图
（BPfold）集成成带置信分级的共识配对集，产出可供页面/API 消费的 JSON。
本模块只覆盖 10 条精选序列，不代表全库结构注释；页面入口由主会话统一接入。

## 数据流

```
data/site/Plant_Virus_Ref.Info.tsv            # 参考层实体（全库）
        │  精选（PSTVd 全长、TMV 3'端、4 组病毒 RNA 的 5'/3' 端各 200 nt）
        ▼
src/tools/rna_structure/data/rna_select.fasta        # 10 条序列，header = name|region
        ├──► RNAfold（ViennaRNA）              # data/rnafold/<name>.fold.txt
        │       dot-bracket + MFE
        └──► BPfold（multimolecule/bpfold）    # data/bpfold_results.json
                配对概率图，pairs=[[i,j,prob],...]（0-based，prob>0.5）
        ▼
src/tools/rna_structure/muses_ensemble.py            # 三源集成：热力学 + 概率图 + 一致性共识
        ▼
data/site/rna_muses.json                      # 本模块交付物（页面/API 数据源）
```

上游推理脚本（GPU 主机执行，产物已回传本目录）：`run_bpfold.sh`、`run_bpfold2.sh`、
`run_mm_batch.sh`、`run_mm_bpfold.sh`；RNAfold 由本地 ViennaRNA 生成。
structRFM 试算产物在 `data/structrfm_results.json`，尚未进入共识（见“下一轮”）。

## 输入 / 输出

| 文件 | 说明 |
|---|---|
| `data/rna_select.fasta` | 10 条精选序列；header 形如 `PSTVd_full\|full`、`Solanum ophiovirus 3 RNA2\|5end200` |
| `data/rnafold/*.fold.txt` | RNAfold 三行输出：`>name`、序列、dot-bracket + `(MFE)`；文件名 = header `\|` 前段空格转下划线 |
| `data/bpfold_results.json` | `[{name, len, n_pairs, pairs:[[i,j,prob],...]}]`，name 与 FASTA header 完全一致 |
| `data/site/rna_muses.json` | 集成结果：`generated / provenance / stats / entities` |

`entities[]` 每条包含 `entity_id`、`region`、`length`、`rnafold:{mfe,n_pairs,sequence_matches_entity}`、
`bpfold:{n_pairs}`、`consensus:{high,rna_only,bpfold_only,bpfold_strong}`、`agreement_rate`；
`region` 含 `5end` 的实体额外带 `caution`。

## 共识分级口径

| 层级 | 定义 | 输出 |
|---|---|---|
| `consensus_high` | RNAfold 配对 ∩ BPfold 配对（prob ≥ 0.5） | `[i, j, conf]`，`conf = min(1.0, prob)`；每实体上限 300 |
| `rna_only` | 仅 RNAfold 预测 | `[i, j]`；每实体上限 150 |
| `bpfold_only` | 仅 BPfold 预测（prob ≥ 0.5） | `[i, j, prob]`；每实体上限 150 |
| `bpfold_strong` | `bpfold_only` 中 prob ≥ 0.75 的高置信对 | 仅计数（每实体 + `stats` 汇总） |

`stats` 的 `pairs_*` 为**未截断**的全量计数；截断只作用于 `entities[].consensus` 的数组。
`agreement_rate` 定义：逐条序列计算 `high / min(n_rnafold, n_bpfold)`，再对序列取均值
（本批 10 条 = 0.3055）。分母为 0 时按 0 处理。

## 复现

在仓库根目录执行：

```bash
python src/tools/rna_structure/muses_ensemble.py \
    --data-dir src/tools/rna_structure/data \
    --out data/site/rna_muses.json
```

脚本仅用 Python 3.12 标准库，无第三方依赖；输出为 UTF-8、2 空格缩进、原子写入。
自验：终端汇总表逐条打印 agreement_rate，末行给出 `consensus_high` 等总数。

本批结果（2026-11-16 试点，10 条）：

| entity_id | len | RNAfold | BPfold | consensus_high | agreement_rate |
|---|---:|---:|---:|---:|---:|
| PSTVd_full\|full | 361 | 131 | 179 | 37 | 0.2824 |
| TMV_3end300\|3end300 | 300 | 89 | 149 | 59 | 0.6629 |
| Solanum ophiovirus 3 RNA2\|5end200 | 200 | 66 | 99 | 0 | 0.0000 ⚠ |
| Solanum ophiovirus 3 RNA2\|3end200 | 200 | 66 | 99 | 34 | 0.5152 |
| Solanum ophiovirus 3 RNA3\|5end200 | 200 | 48 | 99 | 0 | 0.0000 ⚠ |
| Solanum ophiovirus 3 RNA3\|3end200 | 200 | 48 | 97 | 27 | 0.5625 |
| Poaceae liege partitivirus 7 RNA1\|5end200 | 200 | 65 | 98 | 1 | 0.0154 ⚠ |
| Poaceae liege partitivirus 7 RNA1\|3end200 | 200 | 65 | 99 | 32 | 0.4923 |
| Beet western yellows virus associated RNA2\|5end200 | 200 | 63 | 100 | 3 | 0.0476 ⚠ |
| Beet western yellows virus associated RNA2\|3end200 | 200 | 63 | 98 | 30 | 0.4762 |

合计：`consensus_high=223`、`rna_only=481`、`bpfold_only=894`、`bpfold_strong=539`。
若剔除 4 条 5' 碰撞实体，6 条有效序列的均值一致性为 0.4986（仅供参考；
`stats.agreement_rate` 仍按 10 条全量计算 = 0.3055）。

**试点碰撞（⚠）**：RNAfold 文件名取 header `|` 前段，因此 4 条 5' 端实体与其 3' 端实体
共享同一个 `.fold.txt`。文件内实际是 3' 端序列（`rnafold.sequence_matches_entity=false`），
两段序列不同，其 agreement_rate **不具生物学含义**（本批观测 0.0000–0.0476，并非真实
一致性，更不是“虚高”）。JSON 中已对 `region` 含 `5end` 的实体写死
`"caution": "rnafold file shared with 3end in pilot"`；页面、统计与方法描述不得把这 4 条
纳入一致性结论。修复方式是为 5' 序列单独跑 RNAfold 并按 `..._5end200.fold.txt` 命名后再生成。

## 口径红线

- **预测 ≠ 验证**：RNAfold/BPfold 及共识结果均为**计算预测**，本批没有任何 SHAPE/DMS
  探针、冷冻电镜、晶体或 NMR 实验结构验证。JSON `provenance` 已写明
  “computational predictions, NOT experimentally validated structures”；
  页面文案与 methods 不得使用“已验证结构”“实验结构”等表述。
- **BPfold 训练域**：权重基于 RNAStrAlign / bpRNA 训练，主要覆盖常规 RNA 二级结构；
  本批对象为植物病毒/类病毒 RNA（含 PSTVd 环状类病毒片段），属跨域迁移使用，
  方法描述须注明训练域与适用范围，置信度不可外推为实验概率。
- **BPfold 许可**：权重 `multimolecule/bpfold` 为 **AGPL-3.0**。平台引用、分发或提供
  网络服务时须注明 AGPL-3.0 许可并评估其传染性条款（法务确认）；RNAfold 所属
  ViennaRNA 套件另有学术/商用许可条款，分发前同样需确认。
- **截断不改变统计**：`entities[].consensus` 数组有上限（300/150/150），全量口径以
  `stats.pairs_*` 为准；引用单实体配对数时需说明是否截断。
- **5' 碰撞隔离**：带 `caution` 的 4 条实体不得进入任何一致性/质量统计或对外结论。

## 2D 可视化（RNAplot / VARNA / forna）

面向页面的三条 2D 展示路径。序列现随 `rna_full_dbn.json` / `rna_window_dbn.json`
一起下发（字段 `s`，由 `tools/build_rna_figure_index.py` 从参考 FASTA 注入），
forna 回退不再单独依赖 `rna_2d_structures.json`（后者仍供 BPfold 概率投影使用，
2,147 条全长折叠记录，含 `acc/species/len/mfe/dbn/sequence`）：

| 路径 | 覆盖 | 产物 | 说明 |
|---|---|---|---|
| RNAplot（ViennaRNA 2.7.2） | ≤500 nt 238 条 | `data/site/rna_svg_rnaplot/`（14 MB）+ `rna_2d_rnaplot_index.json` | `RNAplot --output-format=svg`，naview 布局；比 VARNA 小约 4×（PSTVd 63 KB vs 241 KB） |
| VARNA 预渲染 | 90 条（80 条与 2,147 对应） | `data/site/rna_svg/`（48.8 MB）+ `rna_2d_svg_index.json` | 试点期产物，页面作为回退 |
| forna（浏览器端） | ≤500 nt 全部 | 页面内 d3/forna 渲染 | `/features/` 无预渲染 SVG 时自动回退；5′/3′ 500 nt 末端窗口与 ≤500 nt 全长记录均已接入。依赖记录里的真实 `sequence`，不得由 dbn 反推 |
| 弧形图 / 山地图 | 2,147 条全部 | 页面内计算 | 无需预渲染 |

全量 RNAplot 已在 GPU 主机渲染完成（2,147 张，333 MB），受 ECS 根分区 99% 限制只部署
≤500 nt 子集（238 张）；其余 1,886 张留在 `src/tools/rna_structure/data/rnaplot_full/`，扩容后可整批同步。
所有图均为**计算预测**，不是实验验证结构。

## NuFold 3D 试点（2026-11-18）

NuFold（Nat Commun 2025，GPL-3.0）已在 4090 上跑通：761 MB 权重、24 GB 显存、单目标 1–3 分钟，
输出全原子 PDB + pLDDT。PSTVd 全长（361 nt，186 行 MAFFT MSA + RNAfold ss）结果：
pLDDT 76.3、Rg 80.0 Å、轴比 6.63，但相对 RNAfold 配对图的严格回收仅 5/131（±1 容差 51/131），
接触图相关 0.026；与 Zfold 对照（8/131、52/131、0.048）处于同一水平，**全局拓扑不可用**。
2DER_C（76 nt，有天然结构）TM 0.4867 / RMSD 4.33 Å，仅作流程 sanity check（旧 PDB，可能训练重叠）。

结论：NuFold 可做快速草稿和模型对照，不能作为对外发布的真实 3D 结构；瓶颈是 MSA 深度
（rMSA 宏基因组库约 2 TB，本机 150 GB 数据盘放不下）。完整记录见 `nufold_pilot.md`，
指标 JSON 见 `data/site/rna_3d_pilot_metrics.json`，PSTVd 模型与 Zfold 对照已接入 `/features/` 3D 面板。


> **展示决策（2026-11-18）**：`/features/` 不再展示任何 RNA 全局三级结构（Zfold/NuFold 面板与 3Dmol 已移除），只保留二级结构（RNAplot/VARNA/forna/弧形图/山地图）。3D 数据与基准仅存档于 `nufold_pilot.md` / `nufold_benchmark.md` 与 `data/site/nufold_benchmark.json`，不作为对外展示。

## 下一轮

1. **3D 结构（已试点 Zfold / NuFold）**：两者在 PSTVd 上都只达到“整体伸长、局部螺旋错位”，
   接触图相关 0.03–0.05；下一步是加深 MSA（rMSA 库或扩大的 Rfam/RNAcentral 同源集）或换有参考结构的短目标，
   在此之前 3D 只作为草稿层展示，不作为结论。
2. **全库批跑**：把 `rna_select.fasta` 的 10 条扩到 Ref.Info 全库实体；按长度分块、
   批量 RNAfold、GPU 批量 BPfold，输出按实体分片避免单 JSON 过大；同时修复 5' 端
   RNAfold 文件命名碰撞。
3. **structRFM embedding 第四源**：现有 `data/structrfm_results.json` 只是隐藏态
   相似度的启发式解码，需改为正式 embedding/配对头后再作为第四源参与共识
   （第四源权重与冲突裁决规则另行定义）。

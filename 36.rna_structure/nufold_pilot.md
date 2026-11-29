# NuFold 3D 试点（2026-11-18）

## 结论（先看这段）

NuFold 可以在 4090 上跑通，速度是分钟级，输出全原子 PDB 和 pLDDT；但对 361 nt 的 PSTVd，
**全局拓扑不可用**：与 RNAfold 配对图的接触图相关只有 0.026，严格配对回收 5/131（±1 容差 51/131）。
它和此前的 Zfold 处在同一水平（Zfold：相关 0.048，严格 8/131，±1 52/131），
区别是 NuFold 的 pLDDT 均值 76（过度自信），Zfold 的 eRMSD 49（低置信）。

因此：**NuFold 适合做“快速全原子草稿 + 模型对照”，不能作为平台对外发布的病毒 RNA 真实 3D 结构。**
下一步如果要用它，先把 MSA 做深（rMSA 宏基因组库约 2 TB，本机 150 GB 数据盘放不下；
替代是扩大 RNAcentral/Rfam 同源集或换有参考结构的短目标验证），再谈批次化。

## 环境与输入

| 项 | 值 |
|---|---|
| 代码 | `kiharalab/NuFold` master（GPL-3.0） |
| 权重 | `global_step145245.pt`，761,404,143 bytes（kiharalab.org） |
| GPU | RTX 4090 24 GB（AutoDL） |
| Python | 3.12 + torch 2.8.0+cu128；补装 ml-collections、dm-tree、deepspeed |
| 补丁 | `torch.load(..., weights_only=False)`（torch ≥2.6 默认翻转） |
| 输入 | `<TARGET_ID>.fasta` + `.a3m` + `.ipknot.ss`（三行：header / seq / dot-bracket） |
| ss 来源 | 本试点用 RNAfold MFE dot-bracket 代替 IPknot（格式同为三行，解析器按 `.ipknot` 取第 3 行） |
| MSA | PSTVd：186 行 MAFFT（RNAcentral 同源集）；**不是** rMSA 宏基因组库 |

运行：

```bash
cd /root/autodl-tmp/NuFold-master
python run_nufold.py --ckpt_path /root/autodl-tmp/nufold_ckpt/global_step145245.pt   --input_fasta /root/autodl-tmp/nufold_inputs/PSTVd_full/PSTVd_full.fasta   --input_dir /root/autodl-tmp/nufold_inputs   --output_dir /root/autodl-tmp/nufold_out   --config_preset initial_training --recycle 3
```

单个目标约 1–3 分钟（2DER 76 nt <1 min；PSTVd 361 nt ≈2.5 min），输出 4 个 recycling 模型按 pLDDT 排序。

## 结果

评估口径：C1' 原子；配对 = C1'-C1' ≤ 10.5 Å 且 |i−j| ≥ 4；参考 = RNAfold MFE dot-bracket（131 对）；
“±1” = 参考配对 (i,j) 在预测中存在 (i±1, j±1)；接触图相关 = 上三角（|i−j| ≥ 4）二值图 Pearson。

| 模型 | 长度 | pLDDT | Rg (Å) | 轴比 | 严格回收 | ±1 回收 | 接触图相关 |
|---|---|---|---|---|---|---|---|
| NuFold rank1（PSTVd） | 361 | 76.3 | 80.0 | 6.63 | 5/131 (3.8%) | 51/131 (38.9%) | 0.026 |
| NuFold rank2 | 361 | — | 79.2 | 6.29 | 7/131 (5.3%) | 48/131 (36.6%) | 0.039 |
| NuFold rank3 | 361 | — | 74.9 | 5.85 | 7/131 (5.3%) | 46/131 (35.1%) | 0.036 |
| NuFold rank4 | 361 | — | 68.5 | 4.83 | 11/131 (8.4%) | 24/131 (18.3%) | 0.071 |
| Zfold reflect（对照） | 361 | — | 79.1 | 4.27 | 8/131 (6.1%) | 52/131 (39.7%) | 0.048 |

有天然结构的对照（流程 sanity check，非植物病毒）：

| 目标 | 长度 | 天然链 | 公共残基 | TM-score | RMSD (Å) | pLDDT |
|---|---|---|---|---|---|---|
| 2DER_C（tRNA 类） | 76 | C（73 res） | 73 | **0.4867** | 4.33 | 91.0 |

2DER 是 2023 年前的旧 PDB，可能落在训练集内，0.49 只能说明“流程与公开水平一致”，
不能外推为植物病毒 RNA 的预期精度。RNAGym 零样本基准（215 个 2023 年后 PDB 结构）给出的
单链平均 TM≈0.393（NuFold 在该基准中为单链最佳；复合物最佳是 AlphaFold3，TM≈0.38），
非 Watson–Crick 相互作用普遍更弱。


## 原文口径（Nat Commun 2025, PMC11751094）

- **端到端、无模板**：论文明确 “a deep neural network trained end-to-end for the output structure from the input sequence”；
  与 RNAbuilder/ModeRNA 这类模板法相对，NuFold 不做模板检索、不用模板特征，直接输出全原子坐标。
- **但不是“无输入依赖”**：流程固定为 `sequence → rMSA 生成 MSA → IPknot 预测二级结构 → 网络 → 全原子模型`；
  MSA 与 ss 都是输入特征（ss 也可以用 MXfold2/SPOT-RNA 替换）。
- **消融数字**：baseline 平均 RMSD 6.98 Å；+recycles 6.87；+metagenome MSA 6.68；两者合用 6.67（GDT-TS 0.443→0.456）。
- **长度与 MSA 深度是硬边界**：测试集所有 <50 nt 目标都折进 6 Å；>100 nt 后大误差比例上升；
  验证集 31 个 MSA 有效深度 <100 的目标中 45.2% RMSD >6 Å；论文里最长 <6 Å 的例子是 168 nt（rp06，3.10 Å）。
- 训练数据长度 10–1500 nt；RNA-Puzzles 案例 rp12（125 nt ydaO riboswitch）3.55 Å。

对照我们的 PSTVd：361 nt、186 行 MSA，落在“长度超出口径 + MSA 偏浅”的区间，结果差与原文趋势一致，
不是“缺模板”，而是 MSA 深度与长度共同决定。
## 判断

1. **速度与工程性合格**：单卡 24 GB、分钟级、全原子 + pLDDT，比 Zfold 的 PyRosetta 折叠链简单得多。
2. **精度不够发布**：361 nt 类病毒的接触图相关 ≈0.03，和随机水平接近；pLDDT 高但拓扑错位，
   不能把 pLDDT 当作可信度对外展示。
3. **瓶颈在 MSA**：本试点只有 186 行同源序列；NuFold 论文明确 MSA 深度（宏基因组）带来增益。
   要用它做生产，先解决 rMSA 库（~2 TB）或等价的深 MSA 构建。
4. **平台定位**：可作为 `/features/` 3D 面板的第二个对照模型（已接入 Zfold/NuFold 切换），
   标注“计算预测、非实验验证、拓扑未验证”。

## 相关工具（同批资料）

- **trRosettaRNA server**（Nature Protocols 2026, Wang/Liu/Peng/Yang）：Zfold 的母方法，网页版可做免安装基线。
- **RNAdvisor 2**（Sci Rep 2025）：RNA 3D 模型质量评估平台（metrics + scoring functions + meta-metrics），
  可作为后续参考无关质量打分。
- **RNAGym**（bioRxiv 2025.06.16.660049）：215 个近期 PDB 结构的零样本三级结构基准，
  给出 NuFold / AlphaFold3 / RhoFold+ / RoseTTAFold2NA / trRosettaRNA 的横向比较。

## NuFold DB（Springer 协议配套数据库，实测 2026-11-18）

Springer 章节 *RNA Tertiary Structure Prediction and Analysis Using NuFold and the NuFold Database*
（Liu, Kagaya, Platt, Kihara；Methods Mol Biol 2027, DOI 10.1007/978-1-0716-5583-2_13）描述的是
“本地跑 NuFold + 查预计算库”的完整流程。配套库 **https://nufold.kiharalab.org/** 实测：

| 项 | 实测值 |
|---|---|
| 条目数 | 514,124（release 9-14-2026） |
| 物种 | 48 个细胞生物（人 97,385；小鼠 115,391；大鼠 91,458；拟南芥 85,033 等） |
| 长度范围 | 0–400 nt |
| 每条内容 | NuFold 4 个 rank 的 PDB、逐残基 pLDDT、MSA 深度、R2DT/IPknot/MC-Annotate 二级结构一致性 |
| API | `GET /api/rna/{URS_ID}`、`/pdb?rank=N`、`/msa`；限速 20 req/s |
| 批量 | `/downloads/nufold/nufold-9-14-2026-pdb-rank-1.tar.gz` 等（另有 48 个按物种分包） |

**病毒覆盖实测为 0**：站内检索 `Potato spindle tuber viroid`、`viroid`、`Tobacco mosaic virus`、`PSTVd`
均无结果（结果页 0 个 `/rna/` 链接）；数据库只有 48 个细胞生物 taxonomy，不含病毒 taxid。
因此该库**不能**为我们的植物病毒 RNA 直接提供 3D 模型。

**但它给出了 MSA 深度的标尺**（实测 API 样本）：

| 条目 | 长度 | MSA 深度 | 平均 pLDDT |
|---|---|---|---|
| Arabidopsis AGO4 片段 | 24 | 1 | 63.2 |
| 人 tRNA | 73 | 5,589 | 90.6（R2DT vs MC-Ann F1 0.905） |
| 曼氏血吸虫 tRNA | 73 | 11,695 | 74.4 |

我们 PSTVd 试点只有 186 行 MSA，比库内条目低 1–2 个数量级——这正是模型拓扑不可用的主因，
也说明“先解决深 MSA，再谈批次 3D”的顺序不能反。

## 对平台的含义

1. 该协议可作为方法学引用（输入三件套、rMSA、IPknot、pLDDT/secF1 口径），但不能替代我们自己的病毒 MSA 构建。
2. 库的字段设计值得照搬：逐残基 pLDDT + MSA 深度 + secF1；我们已在 `/features/` 3D 面板补上 MSA 深度（Zfold 2 / NuFold 186）。
3. 若未来部署 rMSA（约 2 TB）或自建病毒专用深 MSA，NuFold 才具备进入生产层的条件。

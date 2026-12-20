# src/tools/sdt_wasm — SDT（Sequence Demarcation Tool）WASM 可行性验证

> 目标对象：`D:\桌面\延伸基因组\MMPV-RNA\biosoft\SDTMPI_Linux64`
> 结论：**可以做 WASM**，但不是“把现成二进制转成 wasm”，而是把 Python 包装逻辑移植到 JS，
> 再换用 wasm 版比对引擎。仓库里已附一个可运行的 Node 原型（MUSCLE wasm + MAFFT 精确后端）。

---

## 1. 先看清 SDTMPI 到底是什么

`SDTMPI_Linux64/` 不是 SDT 的 GUI，也不是单个自包含程序，而是一个 **Python + mpi4py 包装脚本**：

```
SDTMPI_Linux64.py          # 主逻辑（约 370 行）
bin/muscle3.8.31_i86linux64   # x86-64 ELF，静态链接
bin/clustalw2                 # i386 ELF，动态链接
bin/neighbor                  # x86-64 ELF（PHYLIP Neighbor-Joining）
test.fas / output/            # 测试数据与既有结果
```

流程（逐行核对过脚本）：

1. 读入 multi-FASTA，N 条序列；
2. 对全部 `N(N-1)/2` 个配对，各写一个两序列 FASTA；
3. 调 MUSCLE / ClustalW / MAFFT 做**两两比对**；
4. 计算 `identity = 1 - 差异数 / (比对长度 - 双 gap 列数)`；
5. 组装距离矩阵，加一个 outgroup，喂 PHYLIP `neighbor` 得到 NJ 树；
6. 按树叶顺序输出 `.sdt`（SDT GUI 格式）、`_mat.txt`（下三角矩阵）、`_col.txt`（配对清单）。

**关键点：x86-64/ELF 二进制不能直接转 WASM。** Emscripten 是“源码 → wasm”，不是“二进制翻译”。
所以路线只能是：**移植 Python 包装 + 用/编译 wasm 版比对引擎**。

---

## 2. 引擎可行性（已实测）

| 引擎 | wasm 现状 | 实测结论 |
|---|---|---|
| **MUSCLE 3.8.1551** | biowasm 有完整 CLI 构建（`muscle.js` 83 KB + `muscle.wasm` 204 KB） | ✅ 在 Node 里直接跑通；可重复 `callMain`，无需每次重载。另有 MUSCLE v5 构建，见第 6 节 |
| **MAFFT 7.x** | biowasm 只有 `tbfast`、`dvtditr` 两个核心组件，**没有 `mafft` 驱动** | ⚠️ 不能直接当完整 MAFFT 用；驱动是 Bash/Perl + 多程序流水线 |
| **ClustalW2** | 无现成 wasm | ❌ 需自行编译源码 |
| **PHYLIP neighbor** | 无现成 wasm；但只用于**排序** | ✅ 可用 JS 重写 NJ（原型已实现，约 60 行） |

### 2.1 一个重要的数据口径发现

用 SDT 目录里现成的 `output/test.fas_col.txt` 反查，第一对 `a_AB007990 × a_AB014346` 的既有结果是：

```
0.7056466302367942
```

分别用三种比对器算同一对：

| 比对器 | identity |
|---|---|
| MUSCLE 3.8.31（SDT 自带 Windows 版） | 0.727173 |
| ClustalW 2.0.10 | 0.714701 |
| **MAFFT 7.526 `--localpair`** | **0.7056466302367942（逐位完全一致）** |

结论：**这批既有 SDT 结果是 MAFFT `--localpair` 跑出来的，不是 MUSCLE。**
所以“用 MUSCLE wasm 复刻”会有系统偏差；要逐位复刻必须用 MAFFT。

### 2.2 全量对比（test.fas，10 条序列，45 对）

| 后端 | 45 对耗时 | 与既有 MAFFT 结果相比 |
|---|---|---|
| MUSCLE wasm（本机 Node） | **3.6 s** | MAE **0.01596**，最大 **0.0339**，80% 阈值判定翻转 **0** |
| MAFFT 7.526 CLI（精确后端） | 171 s（Windows 进程启动开销大） | MAE **0.00000**，最大 **0.0000** |

MUSCLE 的偏差集中在 1–3 个百分点，来自 gap 放置差异；在 80% 物种界线上，测试集没有翻转，
但边界附近的样本仍可能翻转。**如果结果要跟既有 SDT 表严格对账，必须用 MAFFT 口径。**

### 2.3 速度对比（Windows 本机实测，含进程启动）

| 场景 | MUSCLE | MAFFT |
|---|---|---|
| 两两比对（10 对，每对起一次进程） | v3 **209 ms/对** | `--localpair` **3.06 s/对** |
| MSA 10 条 × 2.8 kb | v3 12.9 s | `--auto` 7.2 s / `--localpair` 7.7 s |
| MSA 17 条 × 16 kb | v3 约 3 min 20 s | `--auto` >3 min 未完成（已中止） |
| wasm 两两比对 | v3 **80 ms/对**（复用模块）；v5 ~1 s/对 | 无完整 wasm 构建 |

解读：

- **SDTMPI 的“每对单独起进程”模式**：MUSCLE 快约一个数量级。MAFFT 每次启动要走 Bash/Perl 驱动 + 多个子程序，
  `--localpair` 本身又是迭代优化，单对成本很高；MUSCLE 是单个静态二进制，启动几乎为零。
- **一次性 MSA、短序列**：MAFFT 反而更快（10×2.8 kb：7 s vs 13 s），因为省掉了 N² 次进程启动。
- **长序列（16 kb）MSA**：两者都慢；MUSCLE 约 3 分 20 秒完成，MAFFT `--auto` 3 分钟仍未结束。
- **WASM**：MUSCLE v3 复用模块 80 ms/对，是目前浏览器里唯一实用的选择；MUSCLE v5 精度更好但 ~1 s/对；
  MAFFT 没有完整 wasm。

---

## 3. 仓库里的可运行原型

```bash
cd src/tools/sdt_wasm

# 1) MUSCLE wasm 后端（纯本地、无需安装比对软件）
node sdt_wasm.cjs \
  -i "/d/桌面/延伸基因组/MMPV-RNA/biosoft/SDTMPI_Linux64/test.fas" \
  -o _out_muscle --threshold 80 --order nj \
  --compare "/d/桌面/延伸基因组/MMPV-RNA/biosoft/SDTMPI_Linux64/output/test.fas_col.txt"

# 2) MAFFT 精确后端（需本机有 mafft；Windows 可指向 mafft.bat）
node sdt_wasm.cjs \
  -i ".../test.fas" -o _out_mafft \
  --aligner mafft --mafft "C:/.../mafft.bat" \
  --compare ".../output/test.fas_col.txt"
```

输出：

```
<name>.sdt        # SDT GUI 格式：[[[>seq...]]] + 下三角 identity
<name>_mat.txt    # 行=id,1.000,NaN...,下三角值（NJ 顺序）
<name>_col.txt    # First sequence, Second sequence, Indentity score
summary.json      # 序列数、配对数、阈值、聚类结果
```

### 3.1 浏览器界面（已实现）

```
cd src/tools/sdt_wasm
python -m http.server 8123
# 打开 http://localhost:8123/web/
```

- **Input Sequences**：粘贴 multi-FASTA，或 **Upload FASTA** 选择本地 `.fa/.fas/.fasta`；Load Example 载入 `test.fas`（10 条 begomovirus）。
- **Mode**：`SDT pairwise`（默认，MUSCLE wasm 两两比对）、`Pre-aligned nt`（已比对 FASTA，直接算 nt identity，不重跑 MSA）或 `Codon-aligned nt+aa`（已按密码子比对，直接算 nt/aa 联合同一性）。
- **Run SDT / Run nt+aa**：SDT 模式用 4–8 个 Web Worker，每个加载一份 MUSCLE 3.8 wasm；Codon 模式用一个 Worker 直接统计；主线程汇总矩阵，带进度条。
- **Pairwise Identity Matrix**：Canvas 热图，悬停显示两条序列的 identity；对角线按 100% identity 上色；`100` 数字跟随 Cell values 开关（PNG/SVG 同步），画布自带留白，可直接拖拽平移；支持 **Lower triangle**（SDT 标准下三角）。结果区为三栏：Display options 左、矩阵中、Identity Distribution 右；左侧为与结果行等高、内部独立滚动的 sticky 面板；<1280px 回落单列。
- **Pairwise Alignment**：运行结束后自动显示当前顺序的第一对；点击其他格子即时切换这一对，彩色碱基 + 保守行（`*`），可切 Conservation / Residue type / Mismatch only，支持 Wrap 与滚动。
- **Aligned FASTA 下载**：不再占用页面展示，Export 卡提供 **Download aligned FASTA**，下载当前 pairwise 两条或 all-seq 全部序列的比对文件（80 列换行）。
- **Build all-seq MSA**（可选）：对全部序列做一次 MUSCLE 多序列比对，显示彩色比对 + Conserved 行；与两两比对相互独立（一次性 worker，避免先看 pairwise 后建 MSA 的 FS 状态冲突）；10 条 × 2.8 kb 实测约 **5.6 s**，上限 150 条。
- **Identity Distribution**：全部配对 identity 的**平滑密度曲线**（x = Identity 40–100%，y = Proportion），红色曲线 + 峰值标注；用于观察分布与选择物种分界阈值。
- **Display options**（矩阵右侧竖排面板，分 Matrix / Layout & Tree 两组）：
  - 配色：**33 套**——SDT / Threshold，Viridis / Plasma / Inferno / Magma / Cividis / Turbo / Blues / Greens / Reds / Purples / Oranges / Greys / YlGnBu / YlOrRd / GnBu / BuGn / PuBu / OrRd，Spectral / RdYlGn / RdYlBu / RdBu / PiYG / PRGn / BrBG / PuOr / Coolwarm / Seismic，Jet / Rainbow，以及 Custom 3-stop；支持 Reverse palette；
  - Cell values（格内 identity 数值）、Grid lines（网格）、Font / Label 长度、Tree font / Tree labels；
  - **Zoom**：60–200% 滑杆、Fit width、Ctrl + 滚轮、双击画布复位；
  - **Legend**：四角预设 / 隐藏 / 直接拖拽到任意位置（独立覆盖层，不随矩阵滚动；位置持久化）；
  - Preset：Default / Publication / Minimal，一键切换；设置写入 `localStorage`；
  - **交互**：滚轮缩放（以光标为中心）、直接拖拽平移、快捷键 `+`/`-`/`0`/`F`/`Esc`；
  - **配置**：Export config / Import config 导出或恢复整套显示参数（JSON）。
- **交互**：点击格子固定一对（十字线 + 描边，显示是否同 cluster）；
  阈值滑杆实时重算聚类与配色。
- **Clusters**：不单独占卡片；阈值聚类用于 best 参考选择与 `clusters.tsv` 导出，聚类数显示在顶部统计。
- **Phylogeny**：SDT 不再绘制任何树；`Matrix order` 的 NJ 只用于矩阵行列排序（display only），不是系统发育推断。真正的进化树 + 共线性见 `/tools/phylo/`（MAFFT/trimAl/FastTree 或任意 Newick）。
- **导出**（右栏 Identity Distribution 下方）：`.sdt`、`_mat.txt`、`_col.txt`、`clusters.tsv`、**`sdt_representatives.fas`（每个阈值 cluster 的首条代表序列）**、矩阵 PNG、**矢量 SVG**；Codon 模式另有 **nt/aa CSV** 与 **heatmap CSV**（下三角 nt、上三角 aa）。
- **卡片内快捷导出**：Pairwise Identity Matrix 卡片标题下提供 **Save PNG / Save SVG**；Identity Distribution 卡片提供 **Save PNG / Save SVG / Save CSV**（`sdt_distribution.{png,svg,csv}` / `codon_distribution.{png,svg,csv}`，CSV 列为 0.5% bin 的 `bin_start_pct,bin_end_pct,count,proportion,smoothed_proportion`）。

![SDT browser UI](web/screenshot.png)

![SDT multiple alignment](web/screenshot-msa.png)

实测：10 条序列 / 45 对 / 4 workers ≈ **2.1–2.2 s**；输入上限 300 条。
布局参考了 `evolighting/muscle_wasm` 的信息层级（输入 / 结果 / 可视化 / 树），代码为独立实现。

原型包含：FASTA 解析、MUSCLE wasm 驱动、SDT identity 公式、NJ 排序、阈值聚类（union-find）、
三种输出文件、与既有 `_col.txt` 的对比统计。MUSCLE 与 MAFFT 两条后端共用同一套矩阵/输出代码。

> 原型是 Node CLI，用于验证算法与口径；浏览器版把同一套函数搬进 Web Worker 即可。

### 3.2 Codon nt+aa 模式（BioAider 复刻）

页面顶部 **Mode** 切到 `Codon-aligned nt+aa` 后：

- 输入必须是**已按密码子比对**的编码序列（等长；长度 `% 3 == 0`；允许 `-` gap）。
- 可选 **25 张 NCBI 密码子表**（Standard / Vertebrate Mitochondrial / Yeast Mitochondrial / … / Cephalodiscidae）。
- 可选 **Condense gap**：每 3 个连续 gap 列合计只算 1 个差异。
- **Color by** 可切 nt / aa；矩阵、分布、聚类、UPGMA 树都跟着当前指标重算。
- 点击矩阵格子，下方显示 **密码子分组的 nt 比对 + 逐密码子 aa 比对**，不需要再跑 MUSCLE。
- `Load Example` 载入 `example_codon.fas`（6 条 180 nt 的 CP 片段演示：同义突变、非同义突变、3 nt / 6 nt 缺失）。

![Codon nt+aa mode](web/screenshot-codon.png)

**计算口径**（逐行核对 BioAider v1.727 的 `custom_libraries/calculationlib.pyc`）：

```text
双 gap 列：忽略（不计入分子/分母）
单侧 gap：计为 1 个差异
nt identity = A / (A + B)
  A = 相同且非双 gap 的列数
  B = 不同的列数（含单侧 gap）

Condense gap：
  denominator = A + B - 2 * gap_columns / 3
  即 3 个 gap 列只贡献 1 个差异
```

氨基酸同一性用同一公式，输入是逐密码子翻译后的 aa 串；`U` 先转 `T`，`---` 译为 `-`。Codon 模式下
nt 使用 Condense gap（如勾选），aa 始终用普通公式，与 BioAider 一致。

**输出**：

- `Download nt/aa CSV`：BioAider 风格，标题两行 + 表头 + `nt%/aa%` 单元格；对角线 `-`。
- `Download heatmap CSV`：`下三角 = nt`、`上三角 = aa`，可直接给 seaborn / pheatmap / ChiPlot 画图。

**对账**：

```bash
node tests/test_codon_identity.js
# codon identity: 1729 checks passed
```

测试数据 `tests/bioaider_golden.json` 不是手算的：把 BioAider v1.727 的 PyInstaller 包解开、
用其原始 `seqIndetity` / `seqIndetity_Condense_gap` 字节码实际跑出矩阵，再与 JS 逐格比对。
25 张密码子表也由 BioAider 字节码导出，见 `tests/codon_tables_bioaider.json`。

> 唯一有意的差异：BioAider 对未知/模糊密码子追加单字符 `?`，会使后续 aa 阅读框错位；这里按密码子
> 译成 `X` 并保持逐密码子对齐。规范 ACGT 输入下两者逐格一致；有模糊碱基时页面会给出 warning。

---

### 3.3 从 Evolution 直接载入比对结果

Evolution 结果页的 **Open alignment in SDT** 会打开 `/tools/sdt/?job=<job_id>`，页面自动拉取
`/tools/evolution/api/jobs/<job_id>/alignment`，切到 **Pre-aligned nt** 模式并填入比对序列；点击 Run 即可得到 identity 矩阵、阈值聚类和代表序列。

## 4. 浏览器版实现方案

### 4.1 推荐架构（纯客户端，MUSCLE 口径）

```
index.html
  ├─ 主线程：FASTA 解析、配对表、矩阵汇总、NJ、聚类、Canvas 热图、导出
  └─ N 个 Web Worker（navigator.hardwareConcurrency，通常 4–8）
       └─ 每个 worker 加载 tools/muscle/muscle.{js,wasm}
            接收 [{i,j,seqA,seqB}] → MUSCLE 比对 → identity → 回传
```

要点：

- **不要在主线程跑 MUSCLE**；每对 60–80 ms，N=121 时有 7,260 对，单线程约 8–10 分钟，8 worker 约 1–1.5 分钟。
- 每个 worker 一个 wasm 实例，`callMain` 可重复调用（已实测）；用 `FS.writeFile` 写 `/pair.fa`、
  `callMain(['-quiet','-in','/pair.fa','-out','/pair.aln'])`、再读 `/pair.aln`。
- 任务粒度按块下发（每块 50–200 对），避免 postMessage 过碎。
- 矩阵只在主线程维护，worker 只回传 `[i,j,value]`。
- 热图用 Canvas 2D 画 N×N 色块；阈值滑杆（默认 80%）实时重算 union-find 聚类。
- 导出直接在前端生成 `.sdt` / `_mat.txt` / `_col.txt`（格式与 SDTMPI 一致），无需后端。

### 4.2 精确口径（MAFFT）的两条路

1. **服务端 API（推荐，工作量最小）**
   - 在服务器跑现有 `SDTMPI_Linux64` 或 MAFFT CLI，暴露 `POST /api/sdt`：
     入参 FASTA + 阈值，出参矩阵/聚类/`.sdt`。
   - 浏览器页面里一键切“MAFFT 精确模式”。
   - 优点：与既有结果逐位一致；可用 MPI/多进程，121 条序列也快。
   - 缺点：不是纯客户端，序列要上传（可在页面上明确标注）。

2. **MAFFT 核心编译成 wasm（纯客户端精确版，工作量大）**
   - MAFFT 源码可编译（`core/Makefile`），但 `mafft` 命令是 Bash 驱动 + 多个 C 程序 + 文件中间态：
     `tbfast` 产生 `pre/hat2/hat3`，再由 `f2cl` 转 FASTA。
   - 已抓到 `--localpair` 的精确 tbfast 参数（见下），但 `hat2→FASTA` 的转换链路尚未在 wasm 里跑通；
     需要移植驱动中的 `f2cl` 调用或直接解析 hat 格式。
   - 预估 2–4 天工程量；若一定要“浏览器 + 逐位复刻”，这是唯一路径。

捕获到的 `--localpair` 核心命令（供后续移植）：

```
tbfast _ -u 0.0 -l 2.7 -C 0 -b 62 -g -0.100 -f -2.00 -Q 100.0 -h 0.1 \
  -L _ -+ 0 -W 0.00001 -V -1.53 -s 0.0 -O -C 0 -b 62 -f -1.53 -Q 100.0 \
  -h 0 -F -l 2.7 -X 0.1
```

### 4.3 建议的落地顺序

| 阶段 | 内容 | 工期 |
|---|---|---|
| P0 | 已有 Node 原型（本目录） | ✅ 完成 |
| P1 | 浏览器纯客户端 MUSCLE 版（v3 默认，v5 可选，见第 6 节）：解析 → worker 池 → 矩阵 → 热图 → 阈值聚类 → 导出 | 2–3 天 |
| P2 | 服务端 MAFFT 精确模式（复用现有 SDTMPI/MAFFT） | 1–2 天 |
| P3 | （可选）MAFFT 核心 wasm 化，替换 P2 的服务端依赖 | 2–4 天 |

P1 的结果会与既有 SDT 表有 1–3 个百分点差异；页面需明确标注“MUSCLE 口径”。
P2 才能做到 `MAE=0` 的对账。

---

## 5. 其他注意点

- **排序**：PHYLIP `neighbor` 只决定矩阵显示顺序，不影响 identity 和聚类；原型用 JS NJ 替代，
  与 PHYLIP 的 tie-break 可能不同，但矩阵值一致。
- **序列命名**：SDTMPI 会清洗名字（空格/冒号/括号→下划线，截断 10 字符）后喂 PHYLIP；
  浏览器版可以保留完整 ID，仅在导出 `.sdt` 时按需清洗。
- **输入规模**：配对数是 O(N²)。N=50 → 1,225 对；N=121 → 7,260 对；N=300 → 44,850 对。
  浏览器版建议软上限 200–300 条，超过走服务端。
- **License**：SDTMPI 脚本由 Brejnev Muhire 编写；MUSCLE 3.8 已捐赠公有领域；
  MAFFT 为 BSD 系许可；PHYLIP 为 BSD 系。商用/再分发时保留出处即可。

---

## 6. 关于 `evolighting/muscle_wasm`

该仓库是一个 **MUSCLE v5** 的 Emscripten 构建 + 演示页面（`muscle.js` 133 KB / `muscle.wasm` 1.17 MB），
调用方式为 `muscle -align input.fa -output output.afa`；`app.js` 里还包含模块复用、ErrnoError 后重载、
Guide Tree 和对齐可视化，可作为 UI 参考。

实测（在 Node 里直接跑它的 wasm，test.fas，45 对）：

| 模式 | 与既有 MAFFT 结果相比 | 耗时 |
|---|---|---|
| v5 两两比对 | MAE **0.00291**，max 0.0068，80% 翻转 0 | 43 s / 45 对（每对新建模块） |
| v5 一次性 MSA + 从 MSA 算 pairwise | MAE **0.00368**，max 0.0087，80% 翻转 0 | 单个 10 序列 MSA **39–42 s** |

结论：

- **精度**：v5 明显比 v3 更接近 MAFFT（MAE 0.003 vs 0.016），说明“不想上 MAFFT 服务端”时，v5 是更好的近似。
- **速度**：这个 `-O1`、无 SIMD、单线程的构建很慢——两两模式约 1 s/对，10 条序列的 MSA 要 40 s，
  121 条序列的两两模式（7,260 对）不可接受。演示页本身也提示“大输入请耐心等待”。
- **许可**：该仓库**没有 LICENSE**，且描述写明内容由 LLM 生成；不建议把它的 `muscle.js/wasm` 直接并入平台。
  官方 MUSCLE v5（`rcedgar/muscle`）是 **GPL-3.0**；如要用 v5，应自行用官方源码 + Emscripten 编译，
  并像 `src/tools/wasm_consensus` 一样作为独立 GPL 模块分发。
- **建议**：
  - 大批量、要速度 → 用 biowasm 的 MUSCLE 3.8.1551（公有领域，80 ms/对）；
  - 小批量、要更接近 MAFFT → 可评估自编译 MUSCLE v5 或 MSA-first 模式；
  - 要逐位对账 → 仍然只有 MAFFT 服务端（P2）。

---

## 7. 目录

```
src/tools/sdt_wasm/
├── sdt_wasm.cjs            # Node 原型：MUSCLE wasm / MAFFT 双后端
├── tools/muscle/           # biowasm MUSCLE 3.8.1551（js + wasm）
├── web/                    # 浏览器界面
│   ├── index.html          # 页面结构（SDT / Codon 双模式）
│   ├── app.js              # 矩阵、聚类、树、分布、比对、导出
│   ├── codon.js            # codon nt+aa 算法 + 25 张密码子表
│   ├── codon.worker.js     # Codon 模式后台计算
│   ├── worker.js           # MUSCLE wasm 两两比对 / MSA
│   ├── example.fas         # SDT 示例（10 条 begomovirus）
│   └── example_codon.fas   # Codon 示例（6 条 180 nt 密码子比对）
├── tests/
│   ├── test_codon_identity.js   # 1729 项对账
│   ├── bioaider_golden.json     # BioAider 原始字节码跑出的矩阵
│   └── codon_tables_bioaider.json
├── README.md               # 本文件
└── .gitignore
```

---

## 8. 部署到 `/tools/sdt/`

静态文件同步到线上 `src/web/site/tools/sdt/`：

```bash
ssh root@39.106.101.94 'mkdir -p /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/tools/sdt/tools/muscle'
scp web/index.html web/app.js web/codon.js web/codon.worker.js web/worker.js \
    web/style.css web/example.fas web/example_codon.fas \
    web/screenshot*.png root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/tools/sdt/
scp tools/muscle/muscle.js tools/muscle/muscle.wasm \
    root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/tools/sdt/tools/muscle/
```

nginx 片段见 `nginx-sdt.conf`：复制为 `/etc/nginx/snippets/pvdb_sdt.conf`，在
`/etc/nginx/conf.d/plant-virus.conf` 的 server 块内 `include snippets/pvdb_sdt.conf;`，
`nginx -t && systemctl reload nginx`。`.wasm` 必须返回 `application/wasm`；本工具不需要 COOP/COEP。

门户入口：`src/web/site/index.html` 的「鉴定与注释」栏 `Sequence Demarcation` 卡片 → `/tools/sdt/`。


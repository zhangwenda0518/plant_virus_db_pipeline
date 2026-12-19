# 自建系统发育树 — 可复现记录（试点）

**状态：可行性已跑通（WSL），参数与范围待老师定。**
**尚未产出任何上线的树，也没有改动任何已有的产物。**

> 2026-09-22 更新：本记录原先只记录了服务器上的 4 次失败。之后在本机 WSL
> 把**完整流程跑通了一次**（105 条 Caulimoviridae），并因此把管线修正为
> **比对 → 修剪 → 建树** 三段式。新增内容见第 3、4、6 节。

---

## 1. 输入选择（确定性）

```bash
cd docs/phylo
python build_own_trees.py --family Caulimoviridae --segment mono --complete-only \
       --out work/Caulimoviridae.fa
```

- 源：`docs/data/Plant_Virus.complete_ref.fasta`（5,773 条）
  + `docs/data/Plant_Virus.complete_ref_info.tsv`
- 筛选条件：`VMR_Family == Caulimoviridae` 且 `Nuc_Completeness == complete`
  且 `norm_segment(Segment) == mono`
- **未启用** `--min-len` / `--max-len` / `--refseq-only` / `--derep-species`
  （这些是判定语义的选择，默认全关，由使用者显式指定）
- 结果：**105 条序列 / 104 个物种 / 11 个属，6,450..9,872 bp，平均 7,735 bp**
- 每一步筛选的条数、每条序列的归属都写在 `work/Caulimoviridae.manifest.tsv` 头部

**确定性验证**（本地与服务器各自跑一遍）：

| 文件 | MD5 | 字节 |
|:---|:---|---:|
| `Caulimoviridae.fa` | `b0d3a738126fd2012fa855e6b2a01f1d` | 827,882 |
| `Caulimoviridae.manifest.tsv` | `27dc4a12fc1f25cdee57a37f7098439f` | 9,964 |

两个文件在两台机器上**逐字节一致**，说明选择过程是确定性的。

---

## 2. 工具链

| 环境 | 核 / 内存 | MAFFT | IQ-TREE | 其他 |
|:---|:---|:---|:---|:---|
| 服务器 `39.106.101.94` | 2 / 3.5 GB | v7.525 | 3.1.3 | trimal、seqkit 2.13.0 |
| 本地 Windows（Git Bash） | 20 / 63.8 GB | 无 | 无 | 无 |
| **本地 WSL `Ubuntu-24.04`** | **20 / 31 GB** | **v7.526** | **3.1.3** | **seqkit 2.13.0 + trimal** |

> bioconda 的 `mafft` **不支持 win-64**（只有 `linux-64` / `osx-64` / `linux-aarch64`），
> 所以 Windows 侧无法 `pixi add mafft`，必须走 WSL。
> 项目 `pixi.toml` 的 `target.linux-64.dependencies` **已含 `mafft = ">=7.520"`**。

**WSL 环境的实际装法**（已执行，未改系统配置、未改 PATH、未改任何项目文件）：

```bash
curl -Ls --retry 5 --retry-delay 3 --max-time 600 \
  https://micro.mamba.pm/api/micromamba/linux-64/latest | tar -xj -C ~/plantvirus-tools bin/micromamba
~/plantvirus-tools/bin/micromamba create -y -p ~/plantvirus-tools/env \
  -c conda-forge -c bioconda mafft iqtree seqkit
~/plantvirus-tools/bin/micromamba install -y -p ~/plantvirus-tools/env -c bioconda trimal
```

用时 **48 秒**（对比：从 `mafft.cbrc.jp` 下官方 portable 包只有 ~11 KB/s，13 分钟只下了 8.5 MB 里的一小半，最后 `curl: (18)` 中断）。
版本与服务器几乎一致（IQ-TREE 3.1.3、seqkit 2.13.0 完全相同；MAFFT 7.526 vs 7.525）。

---

## 3. 最终参数（WSL 上实际跑通的那一套）

管线是**三段式：比对 → 修剪 → 建树**。中间那步不能省 —— 全长基因组差异大，
L-INS-i 会过度插空（实测 26,163 列 / 70.4% 间隙，而序列本身才 ~7.7 kb，膨胀 3.4 倍），
不修剪直接建树不可信。

| 项 | 值 | 说明 |
|:---|:---|:---|
| MAFFT 模式 | `--auto`（→ L-INS-i） | 换到大内存机器后回到 `--auto`；实测 `--retree 2 --maxiterate 0 --6merpair` **并不省内存** |
| MAFFT 线程 | `--thread 20` | 标度实验用 `--thread 1` / `--thread 2` |
| 修剪 | `trimal -automated1`（对照用 `-gappyout`） | **两种模式给的列集合不同，是判定语义的选择** |
| IQ-TREE 模型 | `-m MFP` | ModelFinder Plus（DNA 共 968 个模型） |
| 支持度 | `-B 1000` | UFBoot 1000 次重抽样 |
| **随机种子** | **`--seed 42`** | 固定 |
| IQ-TREE 线程 | `-T 20` | |

```bash
cd docs/phylo/work
# ① 比对
mafft --auto --thread 20 Caulimoviridae.fa > Caulimoviridae.fa.aln
# ② 修剪（两种都出，用于对照）
trimal -gappyout   -in Caulimoviridae.fa.aln -out Caulimoviridae.trim_gappyout.fa
trimal -automated1 -in Caulimoviridae.fa.aln -out Caulimoviridae.trim_automated1.fa
# ③ 建树
iqtree -s Caulimoviridae.trim_automated1.fa -m MFP -B 1000 --seed 42 -T 20 \
       -pre Caulimoviridae.trim
```

### 3.1 实测数据（WSL 20 核 / 31 GB）

| 步骤 | 结果 |
|:---|:---|
| ① MAFFT `--auto --thread 20` | rc=0，峰值 RSS **12,447,840 kB（12.4 GB）**，墙钟 **10:54.65**，105 条，比对 2,747,115 字符 / 26,163 列 / **70.4% 间隙** |
| ② `trimal -gappyout` | 5,231 列 / 105 条 / 8.8% 间隙 |
| ② `trimal -automated1` | 3,955 列 / 105 条 / 7.6% 间隙 |
| ③ ModelFinder | 968 个模型全测；最佳 **GTR+F+R8**（AIC / AICc / BIC 三者一致）；CPU 23,210.840 s（6h26m50s）/ 墙钟 **1,185.463 s（19m45s）** |

> **内存随线程数也增长**：同一条数据、同一套参数，`--thread 2` 峰值 2.93 GB，
> `--thread 20` 峰值 **12.4 GB** —— 线程缓冲区是复制的。31 GB 里放 12.4 GB 很宽松。

> **为什么用 `--auto` 而不是 `--retree 2`**：`--auto` 的 `disttbfast` 参数里**本来就有 `-W 6`**
> （6-mer 距离），所以再加 `--6merpair` 是多余的；而实测两者峰值 RSS 几乎相同
> （2.93 vs 2.92 GB），`--retree 2` 换不到任何内存收益，只降低比对质量。
> 在内存足够的机器上应当用 `--auto`。

---

## 4. 实测结果：四次尝试全部失败（都在 MAFFT 阶段）

服务器上执行，输入固定为上面那份 105 条 / 812 kb。

| # | 配置 | 结果 | 峰值 RSS | 墙钟 |
|:--|:---|:---|---:|---:|
| 1 | `--auto`（→ L-INS-i） | 内核 OOM 杀 `disttbfast`，`.aln` 留 0 字节 | 2.92 GB | ~6 min |
| 2 | 配置 3 + `ulimit -v 2200000` | MAFFT 自报 `Allocation error( 21210 int vec )` | 1.70 GB | 4:31 |
| 3 | `--retree 2 --maxiterate 0 --6merpair` | 内核 OOM 杀 `disttbfast` | **2.93 GB** | 8:29 |
| 4 | 配置 3 + `--parttree --partsize 30` | 参数被静默忽略，与 #3 同样被杀 | 2.93 GB | — |

内核日志（#3）：

```
[Tue Sep 22 01:24:10 2026] Out of memory: Killed process 2933508 (disttbfast)
  total-vm:3735580kB, anon-rss:2931724kB
oom-kill:constraint=CONSTRAINT_NONE,...,global_oom
```

### 4.1 三个被实测推翻的想当然

1. ~~`--6merpair` / FFT-NS-2 能降内存~~ —— **不降**。#3 的 2.93 GB 与 #1 的 2.92 GB 几乎相同。
2. ~~`ulimit -v` 是合适的内存护栏~~ —— **不是**。它限**虚拟地址空间**，而多线程 glibc
   会预留大量从未触碰的地址空间。#2 在 **RSS 仅 1.70 GB** 时报 `Allocation error`
   —— 连 85 KB 的小向量都申请不到，是**被护栏误杀**。
3. ~~`systemd-run -p MemoryMax=` 可兜底~~ —— **本机不生效**。实测 `MemoryMax=300M`
   下成功分配 600 MB（systemd 239 / cgroup v1，memory 控制器未接管）。
   **本机没有可用的内存硬限。**

### 4.2 运维事实

- 三次 OOM，内核**每次都挑 `disttbfast`**（oom_score 最高）当受害者，
  线上站点三次都活着（`/` 200）。**这是运气不是设计** —— 全局 OOM 的受害者由
  oom_score 决定，换负载组合就可能轮到 gunicorn。
- 自建看门狗（每 5 秒采样 RSS，>2.4 GB 即杀）**没来得及触发**：一次 realloc 就从阈值下
  冲到 2.93 GB。采样间隔太粗。
- 站点在全部试验期间保持可用：`/` 200 / 0.0005–0.007 s；
  `/reference/phylo/molecular/families/` 200 / 0.0006 s。

---

## 5. 根因：内存与时间由**序列长度**主导

固定 N=11 条（`seqkit sample -n 12 -s 42` 实际取到 11 条），只改截取长度：

```bash
seqkit subseq -r 1:$L n12.fa > n12_L$L.fa
mafft --retree 2 --maxiterate 0 --thread 1 n12_L$L.fa > n12_L$L.aln
```

| 截取长度 | 峰值 RSS | 墙钟 | 输出 |
|---:|---:|---:|---:|
| 1,000 bp | **39 MB** | <1 s | 21,654 B |
| 2,500 bp | **102 MB** | 4 s | 48,120 B |
| 5,000 bp | **265 MB** | 34 s | 98,368 B |
| 7,786 bp（全长） | — | **>10 min 未完成** | — |

长度 2×（2,500→5,000）→ 内存 2.6×、时间 8.5×；再到全长（1.56×）时**超过 10 分钟仍未结束**。

> **内存墙不是「105 条太多」，而是「每条 7.8 kb 太长」。**
> 截到 1 kb 时 11 条只要 39 MB —— 与全长的 2.93 GB 差 75 倍。

> **但这条结论在第 8 节被进一步推翻了一半**：长度不只是"参数"，它其实是
> **输入区域选错了**的症状。ICTV 建同一棵树用的是 ~1.2 kb 的保守区，
> 不是全长基因组。换成 1.2 kb 后，**2 线程只要 269 MB —— 服务器根本不需要换**。

---

## 6. 结论与可选路径

**这台 2 vCPU / 3.5 GB 的服务器不适合做全长基因组的比对。** 它是 web 服务器，不是计算节点。
建树应当在别处算完，再把结果作为静态数据部署。

| 路径 | 状态 | 说明 |
|:---|:---|:---|
| **A. 本机 WSL 建树** | ✅ **已跑通** | WSL `Ubuntu-24.04` 20 核 / 31 GB；`/mnt/d/...` 直接可见项目目录；micromamba 48 秒装好 MAFFT + IQ-TREE + seqkit + trimal。**这是推荐路径。** |
| **B. 改比对保守区** | 未执行 | 截到 ~1.5 kb 的 RT/RNase H 区，服务器就能跑（1 kb 只要 39 MB）。但本地库**没有 CDS 坐标**，须另从 NCBI 取注释 |
| **C. 补齐缺口序列** | 未执行 | Rhabdoviridae 615→90、Geminiviridae 560→197 等大科要另取 GenBank。需先定口径（全部 GenBank / 只要 RefSeq / 按物种去冗余） |

**仍需老师定的三件事**：

1. **在哪里建树** —— A 已实测可行；B/C 是另外两条路，不互斥。
2. **建哪些科、长度窗口取多少** —— `README.md` M9 的「建议建树清单」列出 17 个 ≥50% 覆盖的科
   （合计 1,212 条 / 7.6 M字符），但这是**建议不是决定**。尤其 Potyviridae（1,479..11,519 bp）与
   Closteroviridae（12,971..21,087 bp）长度跨度极大，混着基因区与全长建树没有意义。
3. **修剪口径** —— `trimal -automated1`（3,955 列 / 7.6% 间隙）与 `-gappyout`（5,231 列 / 8.8% 间隙）
   给的列集合不同。计划两套都建、对比属的单系性，用来判断结论对修剪方案是否敏感。

---

## 7. 复现方式

```bash
# 0. 环境（WSL，一次性）
~/plantvirus-tools/bin/micromamba create -y -p ~/plantvirus-tools/env \
    -c conda-forge -c bioconda mafft iqtree seqkit trimal

# 1. 选序列（确定性，产出 FASTA + manifest）
python docs/phylo/build_own_trees.py --family Caulimoviridae --segment mono \
       --complete-only --out docs/phylo/work/Caulimoviridae.fa

# 2. 比对 → 修剪 → 建树（在 WSL 或任何有 MAFFT/IQ-TREE/trimal 的机器上）
cd docs/phylo/work
export PATH=~/plantvirus-tools/env/bin:$PATH
mafft --auto --thread 20 Caulimoviridae.fa > Caulimoviridae.fa.aln
trimal -automated1 -in Caulimoviridae.fa.aln -out Caulimoviridae.trim_automated1.fa
iqtree -s Caulimoviridae.trim_automated1.fa -m MFP -B 1000 --seed 42 -T 20 \
       -pre Caulimoviridae.trim

# 3. 体检（结构 + 属单系性 + 与 ICTV 已发表树对拍）
python ../check_tree.py --tree Caulimoviridae.trim.treefile \
       --manifest Caulimoviridae.manifest.tsv \
       --ref "../ictv_raw/Caulimoviridae/ORTD.Caulimo.Fig4..v9_treefile.txt"

# 4. 渲染（不经浏览器看图）
python ../render_tree_svg.py --tree Caulimoviridae.trim.treefile \
       --out Caulimoviridae.trim.svg --manifest Caulimoviridae.manifest.tsv
```

**验收基线**：

| 检查项 | 期望值 |
|:---|:---|
| 第 1 步 `Caulimoviridae.fa` | MD5 `b0d3a738126fd2012fa855e6b2a01f1d`，827,882 字节 |
| 第 1 步 `Caulimoviridae.manifest.tsv` | MD5 `27dc4a12fc1f25cdee57a37f7098439f`，9,964 字节 |
| 第 1 步序列数 | 105 条 |
| 第 2 步比对 | 2,747,115 字符 / 26,163 列 |
| 第 2 步修剪（automated1） | 3,955 列 / 105 条 |
| 第 2 步最佳模型 | `GTR+F+R8` |
| 第 3 步 `check_tree.py` | 退出码 0；属单系率不低于脚本里的参考线 |

第 1 步是纯确定性的（本地与服务器逐字节一致）。
第 2 步因 `--seed 42` 固定，同一 MAFFT / IQ-TREE 版本应给出同一棵树；
换版本或换线程数可能给出不同结果 —— **记录版本号是必要的**。

---

## 8. 决定性发现：输入区域选错了（这是本试点最重要的结论）

### 8.1 从哪发现的

ICTV 为每棵树**同时发布了背后的比对文件**（`ictv_raw/manifest.json` 里 `kind: "align"`，
全库 42 个比对 vs 38 棵树）。当初只下载了树文件 —— 因为**比对条目没有 `local` 字段**，
很容易被忽略。补下 `ORTD.Caulimo.Fig4.v9_align.txt`（185,517 字节）后：

| 项 | ICTV Fig4 的比对 | 本次试点用的输入 |
|:---|---:|---:|
| 序列数 | 108 | 105 |
| 比对列数 | **1,674** | 26,163 |
| 每条去间隙长度 | **1,158–1,512 bp（中位 1,227）** | 6,450–9,872 bp |
| 间隙率 | 26.6% | **70.4%** |
| 占全长基因组的比例 | **16–21%** | 100% |

> **勘误**：本节初稿写的是「每条 1,194–1,227 bp / 占 15–17%」，**是错的** ——
> 1,227 是**中位数**，被误当成上界，于是区间被压成了「中位数上下 3%」这种不合常理的样子。
> 逐条重算（108 条全部 1,674 列，去 `-`/`.` 后 1,158–1,512，中位 1,227；文件内无 `?`）后真值如上。
> 复核命令：`python work/measure_ictv_aligns.py`。
>
> 同一批把 manifest 里 42 条 `kind:"align"` 里的 19 条补下并逐条量了一遍（`work/ictv_align_survey.md`），
> 结论从「1 个科的个案」升级为「19 个科的普遍做法」：**10/19 是氨基酸比对**，
> 核苷酸的覆盖基因组 7–54%，间隙率中位 26.6%。

拿共有序列回本库全长里定位，ICTV 那个区域落在：

| 序列 | 全长 | 区域位置 | 占全长 |
|:---|---:|:---|---:|
| `DQ822073.1` | 7,261 bp | 5,515–6,741 | 17% |
| `LC625373.1` | 7,948 bp | 4,112–5,305 | 15% |
| `OP860304.1` | 7,485 bp | 5,409–6,632 | 16% |

位置与 ORF3 的 **RT / RNaseH 区**相符（**推断，未做蛋白级验证**）。

### 8.2 这个差异导致了什么（可证伪的判据）

把两棵树共有的 12 条叶剪枝后比较，其中 8 条属于 Badnavirus：

| 树 | 8 条 Badnavirus 是否单系 | 含全部 8 条的最小枝 |
|:---|:---|:---|
| **ICTV Fig4**（保守区） | **是 ✓** | 8 条，零混入 |
| **本树**（全长基因组） | **否 ✗** | 12 条（= 全部），混入 Caulimovirus×1 / Rosadnavirus×1 / Soymovirus×2 |

**两棵树在一个可证伪的命题上直接冲突，而 ICTV 那棵与分类一致。**

根因也定位到了：本树的根是**三叉** ——
`DQ822073.1_Badnavirus_etadioscoreae`（1 条，枝长 0.257）
+ 一条 101 叶的大枝（支持度 99）+ 3 条 `dioscoreae` 类（支持度 99）。
即 **Dioscorea bacilliform 类群落在整棵树的最基部**，把 Badnavirus 拆成多系。

其他症状同源：70.4% 间隙、22.5% 的节点支持度 <95。

### 8.3 换成保守区后，内存墙消失（实测）

把 105 条各截到 1,200 bp（长度代理），同机同参数重跑 MAFFT：

| 输入 | 线程 | 峰值 RSS | 墙钟 | 结果 |
|:---|---:|---:|---:|:---|
| 全长 7,735 bp | 2 | **2.93 GB** | 8:29 | 服务器上被 OOM 杀 |
| 全长 7,735 bp | 20 | **12.4 GB** | 10:55 | 成功（WSL） |
| **1,200 bp** | **2** | **269 MB** | **26 s** | 成功 |
| **1,200 bp** | 20 | **965 MB** | **12.5 s** | 成功 |

**结论：那台 2 核 / 3.5 GB 的服务器完全能跑保守区比对（269 MB / 26 s）。**
"必须换机器"是**输入区域选错**造成的假象，不是硬件不足。

### 8.4 修正后的配方

```
① 按科定保守区（Caulimoviridae → ORF3 的 RT/RNaseH；Geminiviridae → Rep；…）
② 把该科全部序列截到该区域
③ MAFFT → trimal → IQ-TREE（参数同第 3 节）
④ check_tree.py 体检：属单系性 + 与 ICTV 已发表树对拍
```

**第 ① 步是判定语义的选择，需要老师定方向**，因为本地库**没有 CDS 坐标**，
取区域需要另想办法（蛋白域检索 / 与参考序列比对定位 / 用 ICTV 的比对反推坐标）。

### 8.5 仍然成立的两条结论

1. **管线本身是通的**：`build_own_trees.py` → MAFFT → trimal → IQ-TREE → `check_tree.py`
   → `render_tree_svg.py` 全链路跑通，输出可复现（固定 `--seed 42`）。
2. **服务器不该跑全长基因组比对**：4 次尝试、3 次内核 OOM，每次受害者都由 oom_score
   挑中 `disttbfast`，站点活着是运气。**这条与"该不该换机器"无关 —— 是"该不该喂全长"的问题。**

### 8.6 把个案推广到 19 个科（回答"凭一个科怎么下结论"）

8.1–8.4 的证据只有 Caulimoviridae **一个科**，而结论是通用的 —— 这在方法论上站不住：
万一是这个科的特例呢？于是把 manifest 里 42 条 `kind:"align"` 中**能下到的 19 条**
全部补下并逐条量了一遍。脚本：`work/measure_ictv_aligns.py`（可重跑）；
结果表：`work/ictv_align_survey.md`（脚本生成）。

**结果**：

| 项 | 数值 |
|:---|:---|
| 实测比对 | 19 / 42 条（其余 23 条未下载，见下） |
| **氨基酸（蛋白）比对** | **10 条** |
| 核苷酸比对 | 9 条 |
| 核苷酸比对覆盖基因组比例 | **7% – 54%** |
| 间隙率 | 0% – 53.6%，中位 **26.6%** |
| 对照：本库全长 Caulimoviridae | 26,163 列 / 间隙率 **70.4%** |

**类型判据是可自证的**：用 A/C/G/T/U 占非间隙字符的比例判定，结果**完全双峰** ——
核苷酸的一律 **100.0%**，蛋白的一律 **17.4%–27.3%**，中间**没有任何边界样本**。
所以"是蛋白还是核苷酸"不是主观判断，而是数据本身分得干干净净。

**文件名直接写着区域**，不需要额外推断：

```
Alphaflexiviridae Fig3  Replicase.aa        → 复制酶（蛋白）
Alphaflexiviridae Fig4  Capsid.aa           → 衣壳蛋白
Solemoviridae    Fig3A  RdRPalignment       → RdRP
Solemoviridae    Fig3B  CPalignment         → 外壳蛋白
```

**一个重要的反例（别把结论说过头）**：Potyviridae Fig3 是 **3,084 aa**（中位）的比对，
208 条里 **GDD 聚合酶催化基序 208/208 全有**、KITC（HC-Pro 蚜传基序，靠近 N 端）64/208，
3,084 aa × 3 = 9,252 nt ≈ 该科完整基因组中位数 9,736 nt 的 **95%** ——
**它比对的是整个多聚蛋白，不是"一小段保守区"**。

所以准确的表述是：

> **ICTV 比对的是「同源编码区」，而且常常以氨基酸形式 —— 不是全长的核苷酸基因组。**
> 这个区域可能很小（Caulimoviridae 的 RT/RNaseH，占基因组 16–21%），
> 也可能几乎覆盖全部编码区（Potyviridae 的多聚蛋白，占 95%）。
> **共同点是：不喂全长核苷酸。**

**这也意味着 8.4 的配方要按科分别定**：不是一律"截一小段"，
而是"截到该科用于建树的那个同源编码区"（Caulimoviridae → RT/RNaseH；
Potyviridae → 多聚蛋白，且**建议在氨基酸层面**做）。

**未下载的 23 条**：本次只下了与建树计划最相关的 12 个科。
其余（Rhabdoviridae 6 条、Benyviridae 3 条、Konkoviridae 2 条、
Botourmiaviridae 2 条、Aspiviridae 2 条、Avsunviroidae / Endornaviridae /
Fimoviridae / Kitaviridae / Metaviridae / Phenuiviridae / Pospiviroidae / Pseudoviridae 各 1 条）
按需再下即可 —— URL 已在 `manifest.json` 里，下载方式见 8.6 的脚本。

### 8.7 保守区坐标怎么取（原以为卡住的问题，已实测可解）

8.4 的第 ① 步曾是**卡住**的：本地库 `Plant_Virus_Full.Info.tsv` **只有
Family / Segment / Length，没有任何 CDS 坐标**，所以"截哪一段"无从下手。

**实测结论：不需要注释文件也能取到坐标。** 方法只有一句：

> ICTV 比对里每条序列，本来就是它从该科全长上**截下来的那一段**。
> 把比对序列去掉间隙后，在库内对应全长上做**精确子串匹配** —— 匹配到的区间就是坐标。

因为 ICTV 自己就是这么截的，匹配是**精确**的，不需要比对、不需要容错。
匹配不上再试反向互补链。脚本：`work/derive_region_coords.py`（只读）。

**三个科实测**：

| 科 | ICTV 比对 | 命中 | 区间中位 | 占全长 | 起点范围 |
|:--|:--|--:|--:|:--|:--|
| Caulimoviridae | Fig4（108 条） | **104 / 108** | 1,227 bp | **16.2%**（12.1–19.0%） | 2,728 – 7,050 |
| Virgaviridae | Fig3（57 条） | **54 / 57** | 466 bp | **7.3%**（6.8–31.2%） | 90 – 6,126 |
| Geminiviridae | Fig3（29 条） | 19 / 29 | 2,861 bp | **100.0%** | 1 – 1 |

**两个必须注意的点**：

1. **不能全科硬编码一个坐标窗口。** Caulimoviridae 的起点范围是 2,728–7,050 ——
   虽然都落在 ~16% 的位置上，但**绝对坐标差异很大**（各属基因组结构不同）。
   所以必须**逐条推导**，不能写死 `subseq -r 5223:6449`。
   脚本的做法正是逐条匹配，因此天然满足这一点。
2. **Geminiviridae 是反例**：那里 ICTV 用的是**全长组件**（区间 = 100%，起点全是 1）。
   再次说明 8.6 的结论 —— **取哪个区域是按科定的，不是一条通用规则。**

**已知限制（不隐瞒）**：登录号查找会漏掉"ICTV 用原始 GenBank 号、本库是 RefSeq"的情况。
Geminiviridae 有 9/29 条因此没匹配上（如 `X15656` vs 库内 `NC_*`）。
补法是再加一层按物种名的模糊匹配，但那是另一件事，本次未做。

**对建树的意义**：8.4 的第 ① 步**从"需要老师定方法"变成"方法已验证，只需老师定用哪个区域"**。
如果决定"照抄 ICTV 的区域"，那连选择都不需要 —— 直接用本脚本的输出即可。

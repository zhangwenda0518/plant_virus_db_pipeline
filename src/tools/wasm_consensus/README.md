# src/tools/wasm_consensus — 植物病毒共识序列（reads / contigs）

> 基于 [ViralWasm-Consensus](https://github.com/Niema-Lab/ViralWasm-Consensus)（GPL-3.0）的本地修改版：
> 参考序列直接取自本库 `data/site/Plant_Virus_Ref.fasta` + `Plant_Virus_Ref.Info.tsv`，
> 支持 **测序 reads** 与 **组装 contigs** 两种输入，在浏览器内生成**按片段（segment）分组**的共识序列与覆盖汇总。
> 不依赖服务器，不上传数据。

- 上游快照：`master`（2026-12-03 拉取）
- License：GPL-3.0（`app/LICENSE` 原样保留；修改版整体仍为 GPL-3.0）
- 单测：25 项通过；真实 minimap2 wasm 端到端通过；内置示例浏览器端到端通过；`vite build` 通过
- **已上线**：http://39.106.101.94/tools/wasm-consensus/ （门户「鉴定与注释」栏的 Consensus Genome 卡片）

---

## 1. 相对上游改了什么

| # | 改动 | 说明 |
|---|---|---|
| 1 | **植物参考面板** | `build_refpanel.py` 把参考库按 `Species_Canonical` 切成分片：4,980 物种 / 7,634 条参考 / 36.4 MB。页面按物种懒加载，不再内置人类病毒参考。 |
| 2 | **单次比对 + 按参考拆分** | 上游对多序列参考是“每条参考各跑一次 minimap2”。现在 FASTQ 只对整块面板比对一次，再按 `RNAME` 拆分 SAM，逐参考调用 ViralConsensus。 |
| 3 | **Contig 共识模式** | 输入组装 contigs（FASTA/.gz），`minimap2` 比对（默认 `-x sr`，可选 `asm5/asm10/asm20`）后按 CIGAR 做碱基堆积，多数票呼叫共识；不套用 reads 的 `-d 10` 深度阈值。 |
| 4 | **分段汇总表** | 每条参考输出 breadth、mean depth、identity、consensus 长度、N 比例；按 `segment` 以 breadth→identity 选 `best`；同时输出 TSV。 |
| 5 | **UI** | 参考面板搜索/多选、reads/contigs 模式切换、contig 参数（preset、min support、IUPAC）、结果表格。 |
| 6 | **多病毒组合** | 跨物种把参考加入 cart，一次比对构建多个病毒；`keep_multimapped` 的 none/best/all 与 MultiVirusConsensus 对齐；汇总新增 `species` / `depth_ge_pct` / `likely_exists`。 |
| 7 | **两处 upstream bug** | `trimInput` 状态与方法同名导致始终走 trimmed 文件名；SAM 文本读取改为 `binary + TextDecoder`（Emscripten FS 对 `utf8` 支持不稳定）。 |

上游自带的示例数据（`example.bam`、人类病毒参考）未随本 fork 分发；改为内置植物病毒示例（见 5.0 与 `build_example.py`）：Tomato mosaic leaf curl virus（DNA-A + DNA-B），提供模拟 reads 与组装 contigs 两套 demo，页面顶部一键加载参考选择、输入文件与推荐参数。
页面布局同步优化：Hero 保留说明文案并紧凑化（eyebrow + 标题 + 一行说明）；两个示例按钮以一行紧凑示例条内置于左栏 Input 的「1 Input data」输入模式下方（DEMO + 说明 + 2 个小按钮，加载状态显示在该行下方）；工作区左右两栏——左栏 Input（输入数据 + 参考序列），右栏 Parameters & Output（参数选项 + Reset/Run 操作条 + 可折叠 Console 日志，默认展开、约 270px 高）；结果区通栏（下载按钮网格 + 覆盖度可视化 + 覆盖汇总表）；移动端自动单栏。

结果可视化：逐参考覆盖度深度曲线（可按参考切换，或点击汇总表行），阈值虚线、低覆盖缺口红色背景带、共识简并碱基橙色底轨；统计卡给出 breadth / mean depth / depth≥D / 低覆盖缺口 bp 与区间数 / consensus N / identity；缺口列表列出低覆盖区间（如 `1–10`、`2,540–2,560`），悬停显示位置范围、平均深度与是否低于阈值。

---

## 2. 目录

```
src/tools/wasm_consensus/
├── app/                          # fork 源码（GPL-3.0）
│   ├── src/plantPanel.js         # 纯 JS 核心：FASTA/SAM 解析、CIGAR 堆积、consensus、汇总
│   ├── src/App.jsx               # 流程与 UI
│   ├── tests/                    # node:test 单测 + 合成 SAM 集成测试
│   ├── public/refpanel/          # 生成物（git 忽略）
│   ├── public/example/           # 内置示例（build_example.py 生成，已纳入版本库）
│   └── vite.config.js            # 默认 base = /tools/wasm-consensus/
├── build_refpanel.py             # 参考面板生成器
├── build_example.py              # 内置示例生成器（Tomato mosaic leaf curl virus）
├── nginx-wasm-consensus.conf     # 部署 location 片段
└── README.md
```

---

## 3. 快速开始

```bash
# 1) 生成参考面板（约 4 秒）
cd src/tools/wasm_consensus
python -I build_refpanel.py

# 2) 安装、测试、构建
cd app
npm ci
npm test
npm run build

# 3) 本地预览（base 改为 /）
VITE_BASE=/ npm run build
python run_website.py            # http://localhost:5000
```

Windows cmd 下设置环境变量：`set VITE_BASE=/ && npm run build`。

构建产物 `app/dist/` 约 56 MB（其中参考面板 36 MB），可直接静态托管。

---

## 4. 部署（nginx）

把 `app/dist/` 同步到服务器，例如 `/var/www/plant-virus/tools/wasm-consensus/`，并加入：

```nginx
location /tools/wasm-consensus/ {
    alias /var/www/plant-virus/tools/wasm-consensus/;
    index index.html;
    try_files $uri $uri/ /tools/wasm-consensus/index.html;

    types { application/wasm wasm; }
    gzip on;
    gzip_types application/json application/javascript application/wasm text/css text/plain;

    # Biowasm 需要 SharedArrayBuffer；若 HTTPS 可用，前端 coi-serviceworker 也会补头
    add_header Cross-Origin-Opener-Policy same-origin always;
    add_header Cross-Origin-Embedder-Policy require-corp always;
    add_header Cross-Origin-Resource-Policy same-origin always;
}
```

现有 `plant-virus.conf` 的 `X-Frame-Options SAMEORIGIN` 不影响同源 iframe。
门户入口建议：`/tools/wasm-consensus/`，文案“测序 reads / contigs → 共识序列（本地运行，不上传）”。

---

## 5. 使用方式

### 5.0 内置示例（Demo）

页面顶部「Try a built-in example」提供两个按钮，无需准备文件：

| 按钮 | 加载内容 | 推荐参数 |
|---|---|---|
| **Example · Sequencing reads** | `example/reads.fastq.gz`（2,712 条 150 bp 单端 reads，80×，含 0.2% 测序错误） | reads 模式；min depth 10、base quality 20、min freq 0.5；`-x sr` |
| **Example · Assembled contigs** | `example/contigs.fasta`（4 条 contig，每片段 2 条 10% 重叠，跨全基因） | contig 模式；`-x asm5`、min support 1、min freq 0.5 |

两套示例都基于参考面板中的 **Tomato mosaic leaf curl virus**（Geminiviridae，DNA-A `NC_005850.1` 2560 bp + DNA-B `NC_005851.1` 2525 bp），
并自动载入该物种分片、勾选两条参考、填入推荐参数；点击 Run 即可在约 0.1 秒内完成（实测本机 headless Chrome：reads breadth 99.8–99.9%、mean depth 80×；contigs breadth 100%、identity 99.93%）。
样本序列在参考序列上人工引入 4 个 SNP（每片段 2 个：DNA-A 640 T→C、1843 A→G；DNA-B 631 G→A、1818 A→G），共识应还原这 4 个位点。
示例由 `build_example.py` 确定性生成（固定随机种子），元数据在 `app/public/example/index.json`；更新参考面板后重新运行即可刷新：

```bash
cd src/tools/wasm_consensus
python build_example.py
```

### 5.1 Reads 模式
1. 搜索并选择植物参考面板（物种 → 勾选参考，可按 segment 多选）。
2. 选择 FASTQ / FASTQ.gz / BAM / SAM。
3. 设置 `min depth`、`min freq`、`ambiguous symbol`（ViralConsensus 参数）。
4. 运行：整块面板比对一次 → 拆分 SAM → 每条参考调用一次 ViralConsensus。

> Reads 路径固定使用 `-x sr`；contig 路径默认 `-x sr`，可在 Contig Options 里改选 `asm5/asm10/asm20`。

### 5.2 Contigs 模式
1. 选择参考面板（或上传自定义 multi-FASTA）。
2. 选择组装 contigs（FASTA / FASTA.gz）。
3. Minimap2 preset：默认 `sr`，可按相似度改选 `asm20/asm10/asm5`。
4. `min contig support`：单 contig 设 1；多条重叠 contig 可设 2+。
5. 勾选 IUPAC 时，平票位点输出 R/Y/K 等简并码；默认输出 N。

### 5.3 多病毒混合样本（MVC 兼容）

同一份 reads 里同时构建多个病毒时，不需要逐个物种跑：

1. 搜索物种 A → 选中参考 → 点 **加入多病毒组合**；
2. 继续搜索物种 B、C…… 同样加入组合（组合会跨物种保留）；
3. 上传 reads/contigs 后点 Run，面板会被整个组合替换，一次比对、逐参考出共识。

- 组合优先于当前单物种面板；点「清空组合」恢复单物种模式。
- `Multi-mapped Reads / Contigs` 与 MultiVirusConsensus 的 `--keep_multimapped` 同义：
  `none`（默认，丢弃未比对与 MAPQ=0）、`best`（只丢 secondary）、`all`（全保留）。
  参考面板里同一 segment 有多条近缘参考时，建议用 `best`，否则 MAPQ=0 的 primary 会被丢掉。
- 汇总表新增 `species`、`depth_ge_pct`、`likely_exists`；`likely_exists = mean_depth ≥ 1 且 depth≥D 位点比例 ≥ 10%`，
  与 MVC `summary.py` 的默认阈值一致，仅作提示。
- `best_for_segment` 现在按 **species + segment** 分组。

> 与 [MultiVirusConsensus](https://github.com/niemasd/MultiVirusConsensus) 的关系：MVC 是 Python CLI
> （minimap2 + samtools + ViralConsensus），核心流程同样是“多条参考合并后比对一次 → 按 RNAME 分流 →
> 每条参考独立调 ViralConsensus”，本工具在浏览器内复刻了这条主链路。MVC 额外提供合并 BAM、
> manifest、并行 VC 子进程和 `summary.py` 的逐位点统计；本工具不依赖 samtools，输出 `panel.sam`、
> 逐参考共识和汇总 TSV。

### 5.4 覆盖度可视化与缺口

- 结果区新增 **Coverage profile & gaps**：每个参考一条深度曲线（480 bins 平均深度），可点顶部参考 chip 或致汇总表行切换；鼠标悬停显示 `位置范围 bp / 平均深度 / 是否低于阈值`。
- 低覆盖缺口判定：`depth < D`（reads 的 D = min depth，contigs 的 D = min support），图上以红色半透明带标出，并在下方列出区间 chip（最多显示前 8 个，超出显示 +N）。
- 共识简并/未定碱基（共识序列中的非 ACGT 字符，如 N/IUPAC）在统计卡显示比例与 bp，并在图底部以橙色轨道标出；无低覆盖缺口时显示绿色 “No low-coverage gaps” 徽标。
- 覆盖度数据在 `summarizeReference` 之外由 `buildCoverageProfile` 计算并随结果行保存在内存中（不写入汇总 TSV），`panelRows` 刷新后自动重新计算。

### 5.5 输出
| 文件 | 内容 |
|---|---|
| `panel-consensus.fas` | 合并的共识序列（每条参考一条，header 带 segment） |
| `panel-summary.tsv` | 每条参考的 alignments / breadth / mean depth / identity / consensus 长度 / N% / status / best_for_segment |
| `<acc>.consensus.fas` / `<acc>.contig.consensus.fas` | 逐参考共识 |
| `panel.sam` | minimap2 对整块面板的比对结果 |

---

## 6. 方法学

- **Reads 共识**：ViralConsensus 原生逻辑（碱基质量、深度、频率、简并符）。
- **Contig 共识**：CIGAR 堆积 → 每位点 A/C/G/T 计数；满足 `support ≥ minSupport` 且 `freq ≥ minFreq` 的多数碱基被呼叫；平票输出 N（或 IUPAC）；缺失多数则省略该位点（形成 gap，不输出 `-`）；插入不进入共识。
- **参考选择**：同一 segment 内按 `breadth` 优先、`identity` 次优选 `best`（零覆盖不参与）；reads/contigs 只比对到最匹配的参考，同一 segment 的近缘参考中未获比对者标 `no_alignment`，属正常现象。
- **索引**：不预建 `.mmi`。每次运行由 minimap2 在浏览器内存中对“当前选中的面板 FASTA”建索引（上面的日志会显示 `loaded/built the index for N target sequence(s)`）。植物病毒参考只有 2–30 kb，建索引是毫秒级；而面板是用户动态勾选的子集，预建索引无法覆盖任意组合，收益可忽略。
- **覆盖统计**：`breadth` = 被比对覆盖的参考位点比例（含 deletion 位点）；`mean_depth` 按全长平均；`identity` = matches / (matches + mismatches + inserted + deleted)。

---

## 7. 局限与注意事项

1. **一致性与重组**：每条参考独立呼叫共识；混合感染、重组或重配不会自动拆分，重组区段可能由不同参考各自“拼接”出看似完整的序列，需结合 VGV/系统发育复核。
2. **环状基因组**：跨越复制起点的 contig 会以 supplementary alignment 出现，已纳入统计，但起点附近仍可能有缺口；必要时先用旋转后的参考。
3. **分段病毒**：按 `Segment_std`（缺失时从标题推断 DNA-A/RNA1 等）分组；同一 segment 的多条参考不会自动合并。
4. **面板范围**：默认只收 `complete`；某物种没有 complete 时保留 1 条 partial。`Plant_Virus_Ref.Info.tsv` 有 312 行的 Accession 不在 `Plant_Virus_Ref.fasta` 中（版本漂移），构建时跳过并打印 WARNING。
5. **性能**：全部在浏览器内存中完成；GB 级 FASTQ 不建议。数千万 reads 时 SAM 文本与 JS 覆盖统计会吃内存。
6. **License**：GPL-3.0。修改版不要并入 MIT 主仓库；以独立目录/独立服务分发，并保留 `LICENSE` 与上游链接。上游论文与工具引用见页面 footer。

---

## 8. 更新面板

参考库更新后重跑：

```bash
cd src/tools/wasm_consensus
python -I build_refpanel.py --max-per-segment 6
cd app && npm run build
```

仅重建某个物种（调试用）：

```bash
python -I build_refpanel.py --species "Begomovirus coheni" --out _tmp_panel
```

---

## 9. 测试

```bash
cd app
npm test          # 25 项：FASTA/SAM 解析、CIGAR 堆积、consensus、汇总、内置示例、覆盖度剖面/缺口
npm run test:e2e  # 真实 minimap2 2.22 (wasm) 端到端
```

`npm run test:e2e` 直接用 `public/tools/minimap2` 里的同一份 wasm：
合成两条参考（3 kb / 1.5 kb）与三条 contig（含 3 个 SNP、1 bp deletion），
用 `-x sr` 比对后走 `splitSamByRef → scanSam → callConsensus`，
断言共识序列与预期逐碱基一致（本机实测通过：refA identity 99.9%、breadth 100%，refB 1 bp gap 正确还原）。

2026-12-03 线上 headless Chrome 实测（http://39.106.101.94/tools/wasm-consensus/）：

- 参考面板索引加载成功（默认列出前 30 个物种，搜索 `Begomovirus coheni` 命中 11 条参考）；
- contig 模式：1200 bp contig → 命中 1 条参考，1200/2794 bases called；
- reads 模式：120 条 150 bp reads（68 alignments）→ ViralConsensus 正常输出 consensus；
- 无 JS 错误；原上游遗留的 `coreutils/du` 外链（biowasm CDN）已移除，字体文件已补齐。

单元测试覆盖：多序列 FASTA、SAM 按参考拆分、CIGAR 的 M/I/D/S/=/X、反向链 SEQ 约定、
次要比对/未比对过滤、supplementary 合并、软剪切、多数票/平票/deletion/IUPAC、
汇总 TSV、best-per-segment，以及跨 segment 的合成 SAM 集成用例。

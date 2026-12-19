# src/tools/lucaprot — LucaProt RdRP 判别（功能注释用）

用 Alibaba 开源的 **LucaProt**（SSFN + ESM-2 3B embedding）给植物病毒蛋白打
**RdRP（RNA 依赖的 RNA 聚合酶）** 判别分数，补 `src/db_builder/protein_annotation` 里
"功能未知 / hypothetical" 那部分的口径。

---

## 1. 在线访问：没有可交互服务

官方 README 里的 "LucaProtApp" 链接 `http://47.93.21.181/Benchmark/LucaProtApp/`
**不是网页应用**，是一台 nginx 的静态目录索引（`Index of /Benchmark/LucaProtApp/`），
里面放的是 LucaProtApp 的代码包 + 模型 + 测试数据，供下载用。

- `http://47.93.21.181/Benchmark/LucaProtApp/` → 200，目录列表
- `/index.html`、`/app`、`/static/` → 404
- `:8000`（自托管 Flask 端口）→ 不通

所以**只有本地/服务器跑这一条路**。好消息是这台镜像站国内直连很快
（实测 0.07 s 建连，94 MB 全包秒下），比 GitHub clone（828 MB）省事得多。

## 2. 依赖真相：不需要 GPU，也不需要 ESMFold

`models/logs/.../logs.txt` 里的训练配置：

```
has_seq_encoder       = True
has_struct_encoder    = False     <-- 结构分支关闭
has_embedding_encoder = True
embedding_type        = matrix
input_mode            = single
```

`has_struct_encoder=False` 意味着 `predict_pdb()` 整条 ESMFold 分支不会被调用。
实际算的是：**蛋白序列 → ESM-2 3B 逐残基 embedding → SSFN（BERT 序列编码器 +
embedding 编码器）→ 二分类**。所以：

- 不需要 GPU
- 不需要 ESMFold（省掉 8.4 GB 权重 + 每蛋白几分钟的折叠）
- 只需要 ESM-2 3B 权重（5.68 GB）常驻，单进程约 **12–13 GB RSS**

## 3. 部署

### 3.1 取包

```bash
python -I src/tools/lucaprot/fetch_bundle.py <dest_dir>
```

从阿里云镜像递归拉 `algorithms/ + models/ + data/test/ + vocab/ + subword/`，
默认跳过 `tools/`（UniRef/DIAMOND 库，几百 GB）和计时用数据集，共 60 个文件 94 MB。

### 3.2 环境

上游钉的是 Python 3.9.13 / torch 1.13.1。**按原样装最省事**（已验证）：

```bash
conda create -y -n lucaprot python=3.9.13
PY=~/mambaforge/envs/lucaprot/bin/python
$PY -m pip install torch==1.13.1 --index-url https://download.pytorch.org/whl/cpu
$PY -m pip install transformers==4.26.0 tokenizers==0.13.2 numpy==1.24.2 \
    pandas==1.5.3 scikit-learn==1.2.1 biopython==1.80 subword-nmt==0.3.8 \
    matplotlib==3.6.3 fair-esm gemmi==0.5.8
```

ESM-2 3B 权重由 fair-esm 首次加载时自动下载到
`~/.cache/torch/hub/checkpoints/esm2_t36_3B_UR50D.pt`（5,678,116,398 B）。
**注意**：如果这个文件是残缺的（比如 172 MB），torch 会报
`PytorchStreamReader failed reading zip archive`，删掉重下即可。

### 3.3 补丁

```bash
python -I src/tools/lucaprot/patch_compat.py <bundle_dir>
```

四处改动，都可重复执行：

| 补丁 | 原因 |
|---|---|
| `csv.field_size_limit(min(sys.maxsize, 2**31-1))` | Windows 上 C long 是 32 位，`sys.maxsize` 直接 OverflowError |
| `fasta_reader` 去掉 header 的 `>` | 上游把 `>` 留在 ID 里；Linux 上能当文件名，Windows 上 `torch.save` 报 OSError 22 |
| `torch.distributed.fsdp` 导入加 try/except | torch ≥ 2.5 导入路径变化；只有 GPU 分支用到 |
| `tfrecord` 导入改成可选 | 只训练/tfrecords 路径用，不装 TensorFlow（2 GB） |

## 4. 跑

```bash
export LUCAPROT_BUNDLE=<bundle_dir>
export LUCAPROT_PYTHON=<python_with_torch>
export LUCAPROT_EMB=<emb_cache_dir>
python -I src/tools/lucaprot/run_lucaprot.py \
    --fasta data/site/Plant_Virus_proteins.faa \
    --out   results/plant_virus_rdrp.tsv \
    --shards 8 --min-len 30
```

输出 TSV：

```
seq_id	seq_len	rdrp_prob	rdrp_call
```

- `rdrp_prob`：RdRP 概率（sigmoid 输出）
- `rdrp_call`：`prob >= --threshold`（默认 0.5）记 1

`run_lucaprot.py` 相对上游 `predict.py` 多做的事：

- 把 header 清洗成文件系统安全且唯一的 ID 再喂上游，结果按原 ID 回填
  （上游直接拿 header 当文件名，`|`、空格、`/` 在 Windows 上会炸）
- `--shards N` 起 N 个独立进程并行，最后合并
- embedding 缓存在 `--emb-dir`（按 ID），重跑几乎免费；删掉即重算
- `--min-len` / `--max-len` 过滤，`--limit` 抽样

## 5. 实测

单进程、双序列冒烟（含模型加载）：

| 平台 | 耗时 | 结果 |
|---|---|---|
| 本机 i7-12700K / 64 GB / 无 GPU | 50.8 s | 正样本 prob=1.0，肌动蛋白 prob=2.8e-11 |
| 246 节点 / 256 核 / 629 GB | 204 s（含 5.7 GB 权重落盘加载） | 同上，完全一致 |

> 246 是共享机，实测 load average 在 130–150 之间，实际吞吐受邻居影响。

## 6. 结果怎么接回注释表

`join_rdrp.py` 把 TSV 按 `protein_id` 接回 `analysis/protein_annotation/cds_annot.tsv`：

```bash
python -I src/tools/lucaprot/join_rdrp.py \
    --rdrp results/plant_virus_rdrp.tsv \
    --cds  analysis/protein_annotation/cds_annot.tsv \
    --out  analysis/protein_annotation/cds_annot.rdrp.tsv
```

FASTA header 形如
`lcl|NC_116488.1_prot_YP_013024979.1_1 [protein=...] [protein_id=YP_013024979.1]`，
脚本从中取 `accession` 与 `protein_id`，拼成 `cds_annot.tsv` 的 `key`
（`<accession>|<protein_id>`）。

## 7. 后续（未做）

- **180 个超群分类**：仓库根目录 `PostProcessingWorkflow.md` 用 `ClstrSearch/`
  的 `RdRp_20230215.fas` 做聚类，把阳性 RdRP 分到超群或判为 novel。需要额外
  拉 `ClstrSearch/`（45 MB 参考序列）+ 跑 mmseqs/diamond。
- 阈值扫描：`--threshold` 可调；论文里 0.5 是默认操作点，做"高置信"子集时
  可以另存一列 0.9 的结果。

## 8. 首批结果：hypothetical 子集（2026-11-01，241 节点）

输入 `analysis/hyp_protein/F_hyp_annotated.tsv` 的 3,183 个 key，从
`data/site/Plant_Virus_proteins.faa` 匹配出 **3,182 条**（1 条
`NZ_CP011102.1|` protein_id 为空，无法映射），共 75.1 万残基。

16 分片 × 14 线程，**56 分钟跑完**（含模型加载），2736–3348 s/分片，
14–17 s/条。产出：

| 文件 | 内容 |
|---|---|
| `analysis/hyp_protein/F_hyp_rdrp.tsv` | F_hyp_annotated + `rdrp_prob` / `rdrp_call` 两列（3,183 行） |
| `src/tools/lucaprot/test/hyp_rdrp.tsv` | 原始打分（seq_id / seq_len / prob / call） |
| 241: `~/lucaprot/results/hyp_rdrp.tsv` | 服务器侧原件 |

**判别结果**：120 条 RdRP(+)（3.8%）；110 条 p≥0.9，10 条 0.5–0.9。

**交叉验证（模型与现有证据对齐）**：

- 有 Pfam RdRP 结构域的 hyp 蛋白共 55 条 → LucaProt **全部判 +**，0 漏检
- RVDB HMM 命中的 hyp 蛋白为 0 条（本表 RVDB 列为空），无从对账

**增量拆解（120 条阳性）**：

| 类别 | 条数 | 说明 |
|---|---|---|
| Pfam 已有 RdRP 域 | 55 | 与现有证据一致，属复核确认 |
| 疑似 DNA 病毒交叉反应 | 13 | Chlorovirus（Phycodnaviridae，NCLDV）×11、Iridoviridae ×1、类 Caulimoviridae 复制酶（NP_620040.1，p=1.0，基因本体是 RT/RNaseH 逆转录酶，与 RdRP 同属 palm 域超家族，**判 0 更合理**）×1。chloro 大 DNA 病毒本身编码 RNAP 亚基，属模型已知混淆面，建议人工复核或直接置 0 |
| nr 同源已标 polymerase/RdRp/replicase | ~7 | 注释升级：同源物是 RdRP 但本体缺 Pfam 域（片段/变异），LucaProt 补上了 |
| **纯新增候选** | **~45** | 全表无任何功能信号（Blast/Pfam/CDD/VOG/eggNOG/Foldseek/RVDB 全空），只有 LucaProt 一票。典型：PQ067560.1、PP681873/887/894 系列 Chlorovirus MAG 蛋白（排除 DNA 交叉后剩余的）、MZ209911.1 SToV3、MZ599624/639 MAG 等 |

全表概率分布：p<0.01 共 3,019 条（干净本底），0.01–0.1 共 21 条，
0.1–0.5 共 22 条（灰色区，可按需复核）。

**使用注意**：LucaProt 只回答"是不是 RdRP"，不回答"是哪个科的 RdRP"。
p≥0.5 的 120 条里 34 条无 family 归属，需靠 `PostProcessingWorkflow`
（超群分类）或后续比对落位。

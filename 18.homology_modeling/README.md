# 同源建模批量流水线（Modeller）

代表结构（AF3 cif）作模板 → 同簇成员序列比对 → Modeller 批量建模。
2026-10-11 实跑：**16,564 / 16,573 成功（99.95%）**，246 服务器 200 并行约 25 分钟完成。

## 脚本清单（本地 = 246 上实跑版本，md5 一致）

| 脚本 | 作用 |
|---|---|
| `cif2pdb.py` | AF3 cif → PDB（Modeller 输入格式），gemmi 转换、去氢、去 altloc |
| `split_seqs.py` | 从全量蛋白 faa 按 worklist 拆分成员单序列 fasta |
| `model_one.py` | 单条建模：任务目录内短编码（seq/template）规避 Modeller 命名坑，输出 model.pdb + DOPE |
| `runner.sh` | 单任务包装：建工作目录 → 建模 → 成品搬 models/ 并清理 |
| `run_all.sh` | 并行驱动：`bash run_all.sh [并行数] [worklist]`，xargs 调度 |

## 关键经验（踩坑记录）

1. **Modeller PIR 读取必须显式 `alignment_format="FASTA"`**——`alignment.append()` 默认按 PIR 解析，喂 FASTA 会报 read_al_373E 且报错信息具有误导性（看似名字不匹配，实则格式不对）
2. **序列/模板编码只用 `seq`/`template` 短名**：真实 ID（`NZ_CP011102.1_prot_WP_xxx.1_123`）含多个点号与下划线，Modeller 对齐编码解析不稳定
3. **每任务独立工作目录**（`work/{idx}/`），完成即搬 `models/{真实ID}.pdb` 并删目录——天然断点续跑（重跑自动跳过已有模型）
4. **automodel 输出名是 `seq.B99990001.pdb`**，从 `a.outputs[0]["name"]` 取，不要猜文件名
5. **Modeller 10.x import**：`from modeller import *; from modeller.automodel import *`（assess 在 automodel 命名空间）
6. **License**：学术免费，key `MODELIRANJE`（所有平台通用），conda 装法：
   `conda create -n modeller -c salilab -c conda-forge python=3.11 modeller gemmi`（安装时已内置 key）
7. **CRLF**：Windows 写的脚本/worklist 上 Linux 前必须 `sed -i 's/\r$//'` 或以 LF 落盘（worklist 里 rep 字段带 \r 会 NO_TEMPLATE）

## 实跑输入（246:~/plant_virus_db_homolog/）

- `model_worklist.tsv`：member \t rep（16,573 行，源自 cluster50 簇里"有兄弟成员的成功代表"2,496 个簇）
- `templates/`（2,496 cif）→ `templates_pdb/`（转 pdb）
- `seqs/`（16,573 成员单序列 fasta，源 `docs/data/Plant_Virus_proteins.faa` 29,059 条）
- `Plant_Virus_Ref.Info.tsv`：基因组→病毒种名（同源建模不需要，台账用）

## 实跑输出

- `models/`：16,564 × {成员ID.pdb + 成员ID.dope（DOPE 评分）}
- 失败 9 条清单：`full_run.log` 里 `ERR` 行（多为无蛋白 ID 的 CDS 推断序列，归直接引用档）

## 复跑

```bash
cd ~/plant_virus_db_homolog
source ~/mambaforge/etc/profile.d/conda.sh && conda activate modeller
bash run_all.sh 200            # 全量（自动跳过 models/ 已有）
bash run_all.sh 2 test_wl.tsv  # 小样测试
```

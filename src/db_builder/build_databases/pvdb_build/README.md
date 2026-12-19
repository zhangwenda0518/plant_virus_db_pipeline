# pvdb_build — PVDB 数据库构建工具链

构建 `pvdb-vX.Y` 数据库目录（`seq/ hmm/ meta/ cdd/ bfvd/`），产物与
[src/db_builder/orf_annotation/pvdb_annotate.py](../../src/db_builder/orf_annotation/pvdb_annotate.py) 的
`paths()` 布局一一对应。

## 脚本清单

| 脚本 | 作用 |
|---|---|
| `build_pvdb.py` | **统一构建入口**：refset + 探针裁剪 HMM 层 + cdd/bfvd + meta 一站式 |
| `prune_extra_hmm.py` | 探针裁剪单层 HMM（build_pvdb 内部复用；也可单独调用给已建库补层） |

## 数据流

```
data/site/Plant_Virus_Ref.fasta (9,022 accessions)
        │  oneoff_scripts/pv_proteome/fetch_all_proteins.py (efetch fasta_cds_aa)
        ▼
data/site/Plant_Virus_proteins.faa  ── refset
        │                            ├─ seq/pvdb-<V>.prot.faa (+dmnd/blast 索引)
        │                            ├─ meta/proteins.tsv (id, canonical_function, source)
        ▼
服务器全量 HMM 库                    ├─ hmm/pvdb-<V>.<layer>.hmm   探针裁剪子集
(Pfam-A / VOG / vFam /              ├─ meta/model_support.tsv     每模型命中蛋白数
 VirBot / RdRpCatch / RVDB)         ├─ meta/hmm_refz.tsv          每源 E 值校准表
        │                            ▼
        └── build_pvdb.py all ───────┤ cdd/ + bfvd/  mmseqs 库（--cdd-faa/--bfvd-faa）
                                     └─ meta/manifest.json  版本/参数/文件清单
```

## 版本命名

- 目录名与文件名用 `pvdb-<V>` 前缀（F() 规则 `pvdb-<V>.<layer>.<ext>`）；
- `PVDB_VERSION=v1.3-ie1e-2` 环境变量（或 build/annotate 两侧一致的命名约定）控制版本；
  **build 与 annotate 必须用同一个 VERSION**，否则 paths() 找不到文件。
- `ie1e-2` / `ie1e-3` 后缀 = 探针入选线 i-E≤1e-2 / 1e-3（`--ie` 参数）。
  v1.2 起 pfam/vog/vfam 用 1e-2（裁到 1,027/6,538 模型）；新源（virbot/rdrpcatch/rvdbp）
  同一策略，精确数落盘在 `meta/hmm_refz.tsv`。

## 复现命令（计算服务器）

```bash
cd src/db_builder/build_databases/pvdb_build

# 0) 蛋白集（一次性/月度更新时重跑上游）
python3 ../../../oneoff_scripts/pv_proteome/fetch_all_proteins.py

# 1) 一站式构建（新版本目录）
PVDB_VERSION=v1.3-ie1e-2 python3 build_pvdb.py all \
    --db ~/hyp_annot_20261029/work/db/pvdb-v1.3-ie1e-2 \
    --refset ../../../data/site/Plant_Virus_proteins.faa \
    --hmm pfam=~/database/pfam-v35/Pfam-A.hmm \
    --hmm vog=~/hyp_annot_20261029/work/db/vog_all.hmm \
    --hmm vfam=~/biosoft/vFam/vFam.hmm \
    --hmm virbot=~/biosoft/VirBot/ref/VirBot.hmm --taxa virbot=~/biosoft/VirBot/ref/taxa.tsv \
    --hmm rdrpcatch=~/biosoft/RdRpCatch/db/RdRp.hmm \
    --hmm rvdbp=~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm \
        --taxa rvdbp=~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.info.tab \
    --cdd-faa ~/database/cdd/cdd_profiles.faa \
    --bfvd-faa ~/database/bfvd/bfvd_proteins.faa \
    --ie 1e-2 --threads 24 --report build_report.json
```

## 构建后验证

```bash
# 1) 库自检（pvdb_annotate report）
python3 src/db_builder/orf_annotation/pvdb_annotate.py report --db <db> --out pvdb_report.html

# 2) 小样本注释冒烟（应无 layer missing）
python3 src/db_builder/orf_annotation/pvdb_annotate.py annotate --db <db> \
    --query <样本>.faa --out smoke

# 3) E 值校准核对：hmm_refz.tsv 的 full_models 应等于各源全库模型数
grep -c "^NAME" ~/biosoft/VirBot/ref/VirBot.hmm
```

## 注意事项

- **E 值校准是硬约束**：hmmscan 的 E = P×Z（Z=库内模型数）。裁剪子集必须把 Z 钉回
  各源**全库**模型数（`meta/hmm_refz.tsv`），annotate 侧 `_ref_z()` 自动按层解析
  （env `PVDB_HMM_REF_Z_<层名>` > refz 表 > 全局兜底），两侧来源一致即可保证
  域判定与全量库逐条一致。
- RVDB 植物子集防过滤过头：先全量探针，植物谱系由 taxa 表在注释侧标注，不做硬过滤；
  若要硬过滤，用 `--ie` 收紧而不是删家族。
- 本地 Windows 的 pyhmmer `HMM.write()` 有间歇死锁（构建脚本不受影响——只用文本抽取
  与 pyhmmer 读路径）；服务器 Linux 正常。

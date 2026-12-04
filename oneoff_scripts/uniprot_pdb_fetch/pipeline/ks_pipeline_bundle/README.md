# 4090/hx 双机流水线 —— 完整运行脚本包（实战验证版）

> 打包时间：2026-10-08。全部脚本来自实战验证过的运行实例。
> 三台机器角色：**4090 新实例**（4 卡，ksai.scnet.cn:10167，MSA 主厂+推理）｜
> **hx 站**（SLURM，zzeshell.scnet.cn:65032，推理厂）｜旧 1 卡实例（已退役）。

## 目录结构

```
scripts/
├── hx_workers_v5.slurm        hx 站 worker 池（领任务制+断点续跑+JAX缓存+triton/cutlass降级）
├── hx_env.sh                  hx 平台 AF3 容器环境（singularity+数据库路径，平台原生）
├── hx_parallel_alphafold3.sh  hx 平台官方批量脚本（并行方式）
├── hx_serial_alphafold3.slurm hx 平台官方串行模板
├── hx_run_alphafold.py        hx 平台 AF3 运行代码（run_alphafold.py 主程序）
├── hx_alphafold-3-singularity_bw  hx 平台模块文件
├── msa_group.sh               【4090】双组批量 MSA（分库+分卡，GPU search 主力）
├── ks_seq_infer.sh            【4090】顺序分片推理（无锁、跳已有 cif、断点续跑）
├── ks_inf_worker.sh           【4090】锁式推理 worker（旧版，有死循环 bug，留档）
├── copy_dbs.sh                【4090】四库本地化复制（共享盘→本地，~700MB/s）
├── parse_a3m.py               a3m 平铺文件解析（空 entry 分段规则）
├── build_3lib_json.py         三库合并组装器（a3m→AF3 JSON，含 templates:[]）
├── build_premsa_json.py       单库（uniref90）组装器
├── mkjson.py                  单条 JSON 组装样例
├── patch_3lib.py / patch_build.py  组装器 templates 字段补丁
```

## 关键流程

### A. hx 站（SLURM）推理 364 真零清单
```bash
sbatch workers_v5.slurm   # worker 池：每 array 元素 16c+1dcu，领任务制
# 已知问题：worker 完成少数任务后可能退出 → 定时重提（cron 每3h）：
squeue 空 → sbatch workers_v5.slurm（rm -rf locks5 重置锁）
```

### B. 4090 实例：MSA 批量（GPU）
```bash
# 四库本地化（共享盘→本地盘，8 分钟 380G）
bash copy_dbs.sh
# 双组并行（每组 2 卡 32 线程）
msa_group.sh 1 0,1 mgnify_db small_bfd_db &
msa_group.sh 2 2,3 uniref90_db uniprot_cluster_annot_db &
```

### C. 4090 实例：三库版 JSON 组装 + 推理铺量
```bash
python3 build_3lib_json.py          # 三库 a3m 合并 → premsa_json3/*.json（含 templates:[]）
for s in 0 1 2 3; do ks_seq_infer.sh $s $s & done   # 4 分片顺序推理（跳已有 cif）
```

## 坑位清单（全部实测踩过）

1. **SFTP 上传 Windows 反斜杠**：posixpath.basename 对 `D:/x/json\Y.json` 失效 →
   文件名带 `json\` 前缀 → 下游全灭。修：远端 Python os.rename 清洗。
2. **GPU 模式无断点**：mmseqs GPU search 中断即从头（中间态在显存）；
   res split 文件只在完成后落盘。
3. **共享盘 IO 慢 40 倍**：库必须复制到本地盘（parastor 直读 777s vs 本地 16s）。
4. **嵌套 heredoc 静默失效**：Git Bash 外层 <<'EOF' 内嵌 <<'PY' 会吞内层——
   远端脚本一律 SFTP 上传文件方式，不用 heredoc 内嵌。
5. **AF3 推理必须 templates 字段**：JSON protein 缺 `"templates": []` →
   validate_fold_input 报 missing Templates（哪怕空列表都行，缺失不行）。
6. **CCD 字典查找路径**：mkdssp_pybind.cc 在 **site-packages/share/libcifpp/** 查找
   components.cif（非 /usr/local/share）。
7. **mmseqs GPU 进程名**：ungappedprefilter（≠ 'mmseqs search'），pkill 模式要对应。
8. **24GB 显存边界**：2303aa OOM 实测（需 >24GB，转 hx 64G 卡）；
   286aa 114s；AF3 推理时间随长度超线性增长。
9. **xla 模式零额外依赖**：triton 模式需 jax-triton（版本匹配麻烦），xla 直接可用。
10. **Python 3.12 + numpy 2.1.3 + jax 0.4.34 + jaxlib cu12 plugin/pjrt 0.4.34**：
    实测可用组合（wheel 包见 assets）。
```

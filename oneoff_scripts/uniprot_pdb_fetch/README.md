# uniprot_pdb_fetch — AF3 结构预测跨机作战（hx 超算 + 4090 + DCU）

> 目标：植物病毒蛋白宇宙（29,059 蛋白 → 11,017 代表）的结构缺口批量补齐。
> **首扫结果：10,031 / 11,010 代表成功（91.1%）**，全量回传本地并上线网站库（2026-10-11）。

## 目录分层

```
pipeline/    正式核心脚本（按管线阶段命名，可复跑）
archive/     调试期一次性脚本（保留踩坑记录，无复跑价值）
_work_mmseqs/   MMseqs2 工具链（源码 + GPU/CPU 二进制，863M）
ksai_archive/   4090 (ksai) 实跑日志全量存档（11,079 个：分片日志/任务报错/部署脚本）
```

## pipeline/ 按阶段索引

| 阶段 | 脚本 | 跑在哪 |
|---|---|---|
| **① 任务构建** MSA 原料 → AF3 输入 json | `build_3lib_json.py.txt` `build_premsa_json3.py.txt` `ks_mkjson.py` | 4090 |
| **② a3m 解析** | `ks_parse_a3m.py` `parse_a3m_remote.py.txt` | 4090 |
| **③ 环境部署** AF3 源码/权重/libcifpp | `ks_deploy_infer.py` `ks_stage_fc.py` `ks_patch_cmake_fc.py` `inject_fc_dirs.py` `ks_af3_build.py` `ks_pipeline_bundle/` | 4090 |
| **④ 批量推理** worker | `ks_seq_infer.sh`（4 分片断点续跑主力）`ks_inf_worker.sh` `dcu_inf_worker.sh`（DCU 版） | 4090 / DCU |
| **⑤ 传输回传** 分片打包+SFTP | `ks_par_upload.py` `ks_par_upload_w.py` `ks_par_download.py` `ks_incremental_fetch.py` `ks_resume_get.py` | 本地 ⇄ 4090 |
| **⑥ 监控** | `scnet_monitor.py` `scnet_poll.py` | 本地 |
| **⑦ 补充通道** ColabFold/Foldify 输入准备 | `prepare_colabfold_input.py` `prepare_alphafast_input.py` `sifts_sweep.py` `uniprot_structure_fetch.py` | 本地 |
| **⑧ 台账** | `build_structures_index.py`（15 模块 structures_index.tsv 构建） | 本地 |
| hx 站提交 | `scnet_submit_full.py` `scnet_submit_v5.py` `scnet_submit_workers.py` | 本地 → hx |

`.py.txt` 后缀 = 当时以文本形式上传到服务器再改名的部署方式，内容即正式脚本。

## 关键战果与约定

- **4090 (ksai.scnet.cn)**：4×RTX4090，`ks_seq_infer.sh` 四分片 + 2 个清尾 rebal worker，6 worker 全 FINISHED；
  FAIL 979 条为长蛋白 OOM（52GB 分配 > 24GB 显存），清单在服务器 `/root/pv/failed_tasks.txt`（快照也在 `ksai_archive/`）
- **hx 站 (zzeshell.scnet.cn)**：真零清单 365 条跳搜推理，FAIL=0，滚动回传+清理机制见 cron 自动任务
- **结果账目**：`acc_success_list.txt` / `acc_missing_list.txt` / `model_worklist.tsv` 在 `C:\Users\17711\pv_structures_3lib\`
- 复跑入口：4090 上 `/root/pv/ks_seq_infer.sh`（跳过已有 cif 自动断点续跑）；数据已迁 `/root/private_data/pv/`（持久盘）

#!/usr/bin/env bash
# =============================================================================
# run_zfold_success.sh — Zfold 全原子 Rosetta 折叠 (PSTVd), 在 256 核 CPU 服务器复现
# -----------------------------------------------------------------------------
# 目标机 : success = zhangwenda@202.119.189.246
#          CentOS 8.4 / glibc 2.28 / 256 cores AMD EPYC 7742 / 629 GB / /home 15 TB
#          共享机 (load 320-410/256), 并发必须 <=16
# 源机   : AutoDL connect.nmb2.seetacloud.com:21785 (root), 128 cores
# 产物   : PSTVd 全原子 PDB, 361 nt, 11550 ATOM
#
# 实测状态: TESTED  (2026-11-17)
#   canonical / fast / ultra / refine 四个变体全部产出 PDB,
#   11550 ATOM / 361 残基 / eRMSD 58.34 / 48.00 / 52.99 / 49.09,
#   单变体耗时 6-9 min (5 进程并行)。
#   实测证据: src/tools/rna_structure/data/zfold_pstvd_fullatom/
# =============================================================================
set -euo pipefail

SUCCESS="success"                 # ~/.ssh/config 里的 alias -> 202.119.189.246
WORK="$HOME/zfold_work"           # success 上的工作根
ENV_DIR="$HOME/zfold_env"         # PyRosetta 环境 (conda-pack 解压)
NPZ="$WORK/data/PSTVd_full.npz"   # 128,848,745 B, distance 361x361x38 + contact
FA="$WORK/data/PSTVd_full.fa"     # 374 B, 361 nt
NMODELS="${NMODELS:-5}"           # 必须 >=5 (见 PITFALL-1)
NCPU="${NCPU:-5}"                 # 每变体并发进程数; 共享机保持 <=5

# -----------------------------------------------------------------------------
# STEP 0. 最小输入集 (fold 阶段)
# -----------------------------------------------------------------------------
# 必需:
#   Zfold/src/Zfold/fold.py
#   Zfold/src/Zfold/util/utils_cst.py     npz -> Rosetta CST (纯 numpy)
#   Zfold/src/Zfold/util/utils_ros.py     PyRosetta 折叠 + eRMSD
#   Zfold/src/Zfold/util/__init__.py
#   data/PSTVd_full.npz
#   data/PSTVd_full.fa
# 不需要:
#   model.pt (449 MB)  -- fold 链路无 torch.load; 只有 predict.py 用
#   *.a3m / *.db       -- 只服务 predict 阶段的 MSA / 二级结构
#
# 打包 (AutoDL 侧):  tar czf /root/autodl-tmp/zfold_transfer.tar.gz zfold_work reference
#                    md5 dcb732e6ef963b567f97b4f6be22e0cb, 130,178,561 B

# -----------------------------------------------------------------------------
# STEP 1. 传输入 (AutoDL -> 本地 -> success)
# -----------------------------------------------------------------------------
transfer_inputs() {
  local tar="zfold_transfer.tar.gz"
  # 本地已有中转包时跳过 AutoDL 拉取
  [ -f "$tar" ] || scp root@connect.nmb2.seetacloud.com:/root/autodl-tmp/$tar .   # 端口 21785
  md5sum "$tar" | grep -q dcb732e6ef963b567f97b4f6be22e0cb
  scp "$tar" "$SUCCESS:~/"
  ssh "$SUCCESS" "mkdir -p ~/zfold_work && cd ~/zfold_work && tar xzf ~/$tar"
  # 得到 ~/zfold_work/{Zfold,data,out,tmp} + reference/
}

# -----------------------------------------------------------------------------
# STEP 2. PyRosetta 环境 —— 实测只有方式 (c) 可行
# -----------------------------------------------------------------------------
# success **完全无外网**: curl 到 conda.anaconda.org / conda.rosettacommons.org /
# pypi.org / mirrors.tuna.tsinghua.edu.cn 全部 HTTP 000 (15 s timeout)。
#
# (a) FAILED:
#     ~/mambaforge/bin/conda create -y -p ~/zfold_env \
#       -c https://conda.rosettacommons.org pyrosetta
#     -> CondaHTTPError: HTTP 000 CONNECTION FAILED for url
#        <https://conda.rosettacommons.org/linux-64/current_repodata.json>
#
# (b) FAILED (同样依赖外网, 已用 curl 验证 conda-forge 与 pypi 均 000):
#     ~/mambaforge/bin/conda create -y -p ~/zfold_env \
#       -c conda-forge -c rosettacommons pyrosetta
#
# (c) WORKED:
install_env_condapack() {
  local tar="$1"                  # zfold_env.tar.gz, 1,916,278,586 B
  # --- AutoDL 侧 (有外网) ---
  #   conda-pack -p /root/miniconda3/envs/zfold -o /root/autodl-tmp/zfold_env.tar.gz
  scp "$tar" "$SUCCESS:~/"
  ssh "$SUCCESS" "mkdir -p ~/zfold_env && tar xzf ~/zfold_env.tar.gz -C ~/zfold_env && \
    ~/zfold_env/bin/python ~/zfold_env/bin/conda-unpack && \
    ~/zfold_env/bin/python -c \"import pyrosetta,numpy,sys; \
      print(sys.version.split()[0], numpy.__version__, getattr(pyrosetta,'__version__','ok'))\""
  # 实测: python 3.12.16 / numpy 2.5.5 / pyrosetta ok   (解压 36 s)
  # 版本: PyRosetta4.conda.ubuntu.cxx11thread.serialization.Ubuntu.python312.Release 2026.39
  # glibc 兼容: rosetta.so 最高 GLIBC_2.27, python3.12 最高 GLIBC_2.28, success glibc 2.28 -> ok
}

# -----------------------------------------------------------------------------
# STEP 3. 运行 fold
# -----------------------------------------------------------------------------
# 实测成功的确切命令 (canonical)。与 AutoDL 原命令只差 -nm 1 -> -nm 5。
run_fold() {
  local variant="$1"   # canonical | fast | ultra | refine
  local code="$WORK/Zfold/src/Zfold"
  local tmp="$WORK/tmp/temp_fold"
  local out="$WORK/out/PSTVd_full.pdb"
  if [ "$variant" != "canonical" ]; then
    tmp="$WORK/tmp/temp_fold_${variant}"
    out="$WORK/out/PSTVd_full_${variant}.pdb"
  fi
  [ "$variant" = "refine" ] && code="$WORK/code_refine/Zfold/src/Zfold"   # 见 STEP 4

  ssh "$SUCCESS" "cd $code && \
    export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 && \
    nohup ~/zfold_env/bin/python fold.py \
      -npz $NPZ -fa $FA -out $out \
      -nm $NMODELS -tmp $tmp --CPU $NCPU \
      > $WORK/fold_${variant}_success.log 2>&1 &"
}
# 注意: cwd 是 Zfold/src/Zfold, 到工作根是 ../../../ 三级。
#   错误: -npz ../../data/...  -> 指向 Zfold/data (不存在) -> FileNotFoundError
#   正确: 用绝对路径 (如上)

# -----------------------------------------------------------------------------
# STEP 4. refine 变体 (真正的"全原子精修")
# -----------------------------------------------------------------------------
# 发布代码 utils_ros.py:142 是 `pass  # ULTRA_PATCH: skip run_refine`, 把
# run_refine = IdealizeMover + ref2015_cart 笛卡尔最小化 (max_iter 200) 关掉了。
# 打开它即可得到精修模型。实测 refine 是四个变体里最优 (bbox 84x230x230, 0 clash)。
enable_refine() {
  ssh "$SUCCESS" "cd $WORK && rm -rf code_refine && mkdir -p code_refine && cp -r Zfold code_refine/ && \
    ~/zfold_env/bin/python -c \"
import pathlib
p = pathlib.Path('$WORK/code_refine/Zfold/src/Zfold/util/utils_ros.py')
s = p.read_text()
old = '    run_min(cst_file, pose, repeat_mover, min_mover)\n    pass  # ULTRA_PATCH: skip run_refine\n'
new = '    run_min(cst_file, pose, repeat_mover, min_mover)\n    run_refine(pose)\n'
assert old in s, 'ANCHOR_NOT_FOUND'
p.write_text(s.replace(old, new))
print('PATCHED: run_refine enabled')\""
}

# -----------------------------------------------------------------------------
# STEP 5. 验收
# -----------------------------------------------------------------------------
check() {
  ssh "$SUCCESS" "for f in ~/zfold_work/out/*.pdb; do
      echo \"\$(basename \$f): ATOM=\$(grep -c '^ATOM' \$f) RES=\$(grep '^ATOM' \$f | cut -c23-26 | sort -u | wc -l) \$(head -1 \$f | grep -o 'eRMSD = [0-9.]*')\"; done"
}
# 期望每个文件 ATOM=11550 RES=361

# -----------------------------------------------------------------------------
# 主流程
# -----------------------------------------------------------------------------
main() {
  case "${1:-all}" in
    env)      install_env_condapack "${2:?need zfold_env.tar.gz}";;
    refine)   enable_refine;;
    canonical|fast|ultra) run_fold "$1";;
    all)
      run_fold canonical; sleep 5
      run_fold fast;      sleep 5
      run_fold ultra;     sleep 5
      enable_refine;      run_fold refine
      ;;
    check)    check;;
    *) echo "usage: $0 {env <tar>|refine|canonical|fast|ultra|all|check}"; exit 2;;
  esac
}
main "$@"

# =============================================================================
# PITFALL-1 (最关键): eRMSD 硬编码 5 个模型
#   utils_ros.py:429  def eRMSD(npz, data_dir):
#       for i in range(1, 6):        <-- 硬编码 1..5
#           for j in range(i, 6):
#               p1 = get_atom_positions_pdb(f'{data_dir}/model_{i}.pdb')
#   fold_from_cst 里 top5 = sorted(...)[:5] 只 dump args.nmodels 个;
#   AutoDL 用 -nm 1 -> 只有 model_1.pdb -> eRMSD 找 model_2.pdb -> FileNotFoundError。
#   崩溃发生在 best_pose.dump_pdb(args.OUT) **之前**, 所以 PSTVd_full.pdb 从未生成
#   (tmp/model_1.pdb 其实已完整写出, 是有效的全原子模型)。
#   修复: -nm 5 (或 >=5)。
#
# PITFALL-2: success 无外网, conda/pip 在线安装必然 curl 超时, 只能 conda-pack。
# PITFALL-3: 共享机 load 320-410/256 核; 本脚本每变体 5 进程 + BLAS 单线程,
#            三变体同时跑也只有 ~15 核, 远低于 16 上限。
# PITFALL-4: fast/ultra 在 AutoDL 上的日志与 canonical 内容相同 (仅 -tmp 不同);
#            "# FASTFOLD_PATCH"/"# ULTRA_PATCH" 只是历史标记, 当前三者共用一份
#            utils_ros.py。差异来自 decoy 随机性, 不是参数差异。
#
# 质量说明:
#   eRMSD 48-58 属于很差的范围 (近天然通常个位数~十几), 且 canonical/fast/ultra 的
#   bbox 都在 200-440 Å, 远超 361 nt 紧凑 RNA 应有的 ~100 Å。refine (84x230x230) 最接近。
#   这是上游 npz 约束质量 + fold 后处理 (run_refine 被关) 的问题, 不是算力问题。
#   要提升: 扩 MSA 后重跑 predict.py / 提高 -nm 取最优 decoy / 用同源实验结构做模板。
# =============================================================================

#!/usr/bin/env bash
# =============================================================================
# run_zfold.sh — Zfold (structRFM 三级结构任务) 在 AutoDL RTX 4090 上的可复现流程
#
# 目标：PSTVd (361 nt, 类病毒) 3D 结构，输出 PDB。
#
# 实测环境 (2026-11-16, AutoDL):
#   base:  /root/miniconda3/bin/python 3.12.16, torch 2.8.0+cu128,
#          structRFM 0.0.9, BPfold 0.3.1, numpy 2.3.2, biopython 1.88,
#          pandas 3.1.1, transformers 5.23.0, huggingface_hub 2.4.0 (不要升级)
#   zfold: /root/miniconda3/envs/zfold/bin/python 3.12 + PyRosetta4 2026.39
#          (conda 从 https://conda.rosettacommons.org 安装；无 torch 也可，fold 只用 numpy+pyrosetta)
#
# 权重 / 代码来源:
#   repo:     https://codeload.github.com/heqin-zhu/structRFM/zip/refs/heads/master
#             (Zfold 位于 tasks/Zfold，不是独立 repo)
#   权重:     https://github.com/heqin-zhu/structRFM/releases/download/v0.0.8/checkpoints.tar.gz.part-000 ... part-005
#             5.58 GB，6 段按序 cat 后 gzip -t / tar -xzf，得到
#             ckpt/checkpoints/Zfold/model.pt (449 MB) 与
#             ckpt/checkpoints/structRFM_checkpoint/ (344 MB safetensors)
#   (备用: structRFM_checkpoint.tar.gz 319 MB, tasks_data.tar.gz.part-000..003)
#
# 重要实现说明:
#   1) predict.py 里 structRFM_infer.extract_feature 默认取 attention；
#      transformers>=5 默认 sdpa，outputs.attentions 为空 -> torch.cat([]) 崩。
#      Zfold 实际只用 mat_feat = hidden @ hidden.T，故本脚本注入 NOATTN 补丁
#      (跳过 attention，只用最后一层 hidden_states)，无需 transformers 降级。
#   2) Zfold 原始输入是 rMSA (a3m) + SS。这里没有跑 rMSA，用单序列 a3m
#      (query-only) + BPfold/ViennaRNA 预测的 dot-bracket，属于降级输入：
#      结构质量会低于论文设置，但流程/权重/显存均验证可用。
#   3) predict 结束时常在解释器 teardown 阶段 SIGSEGV (RC=139，torch+OpenBLAS 已知问题)，
#      只要 run/PSTVd_full.npz 已完整写出即视为成功；fold 只读 npz。
#      因此脚本用 `|| true`，并检查 npz 是否可加载。
#   4) 同一 GPU 上可能有其他推理进程；本流程 predict 峰值约 2.3 GB，fold 在 CPU。
#      不要 kill 别人的进程，也不要写别人的输出目录。
# =============================================================================
set -uo pipefail

ROOT=/root/autodl-tmp/zfold_pstvd           # 工作根目录（可改）
DATA_FA=/root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa   # 输入 fasta
SS_TXT=/root/autodl-tmp/rna_out/rnafold/PSTVd_full.fold.txt  # 最后一行 dot-bracket
TARGET=PSTVd_full
BASE_PY=/root/miniconda3/bin/python
ZFOLD_PY=/root/miniconda3/envs/zfold/bin/python
REPO_ZIP=$ROOT/structRFM.zip
CKPT_TGZ=$ROOT/checkpoints.tar.gz

export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
export TRANSFORMERS_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
export OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
mkdir -p "$ROOT" "$ROOT/dl" "$ROOT/run"

# -----------------------------------------------------------------------------
# 1. 代码（禁止 git clone：该机 git HTTP2 会崩；用 codeload zip）
# -----------------------------------------------------------------------------
if [ ! -d "$ROOT/Zfold/src/Zfold" ]; then
  curl -sL --retry 3 -o "$REPO_ZIP" \
    https://codeload.github.com/heqin-zhu/structRFM/zip/refs/heads/master
  "$BASE_PY" - "$REPO_ZIP" "$ROOT" <<'PY'
import sys, zipfile
zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2] + "/_repo")
PY
  cp -r "$ROOT/_repo/structRFM-master/tasks/Zfold" "$ROOT/Zfold"
fi

# -----------------------------------------------------------------------------
# 2. Python 依赖（清华源；不要升级 huggingface_hub）
# -----------------------------------------------------------------------------
# $BASE_PY -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple \
#     structRFM BPfold biopython pandas tqdm
# PyRosetta（只需一次；conda classic solver）:
# conda create -n zfold python=3.12 -y --solver classic
# conda install -n zfold -c https://conda.rosettacommons.org --override-channels \
#     -y --solver classic pyrosetta=2026.39

# -----------------------------------------------------------------------------
# 3. 权重（6 段，断点/重试；已存在则跳过）
# -----------------------------------------------------------------------------
if [ ! -d "$ROOT/ckpt/checkpoints/Zfold" ]; then
  for i in 000 001 002 003 004 005; do
    f="$ROOT/dl/checkpoints.tar.gz.part-$i"
    if [ ! -s "$f" ]; then
      curl -L --retry 5 --retry-delay 2 -C - -o "$f" \
        "https://github.com/heqin-zhu/structRFM/releases/download/v0.0.8/checkpoints.tar.gz.part-$i"
    fi
  done
  cat "$ROOT"/dl/checkpoints.tar.gz.part-000 \
      "$ROOT"/dl/checkpoints.tar.gz.part-001 \
      "$ROOT"/dl/checkpoints.tar.gz.part-002 \
      "$ROOT"/dl/checkpoints.tar.gz.part-003 \
      "$ROOT"/dl/checkpoints.tar.gz.part-004 \
      "$ROOT"/dl/checkpoints.tar.gz.part-005 > "$CKPT_TGZ"
  gzip -t "$CKPT_TGZ"
  mkdir -p "$ROOT/ckpt"
  tar -xzf "$CKPT_TGZ" -C "$ROOT/ckpt"
fi
test -f "$ROOT/ckpt/checkpoints/Zfold/model.pt"

# -----------------------------------------------------------------------------
# 4. 输入：单序列 a3m + dot-bracket（对齐长度）
# -----------------------------------------------------------------------------
"$BASE_PY" - "$DATA_FA" "$SS_TXT" "$ROOT/run" "$TARGET" <<'PY'
import sys
from pathlib import Path
fa_p, ss_p, out, name = sys.argv[1:5]
fa = Path(fa_p).read_text().strip().splitlines()
seq = "".join(fa[1:]).strip().upper().replace("T", "U")
lines = [l for l in Path(ss_p).read_text().strip().splitlines() if l.strip()]
ss = lines[-1].split()[0].strip()
assert len(ss) == len(seq), (len(ss), len(seq), "SS/seq length mismatch")
Path(out, name + ".fa").write_text(f">{name}\n{seq}\n")
Path(out, name + ".a3m").write_text(f">{name}\n{seq}\n")   # query-only MSA (降级)
Path(out, name + ".db").write_text(f">{name}\n{seq}\n{ss}\n")
print("input ok", name, len(seq), "nt, pairs", ss.count("("))
PY

# -----------------------------------------------------------------------------
# 5. 补丁：跳过 attention，仅用 hidden_states 计算 mat_feat
# -----------------------------------------------------------------------------
"$BASE_PY" - "$ROOT/Zfold/src/Zfold/predict.py" <<'PY'
import sys
p = sys.argv[1]
s = open(p).read()
if "NOATTN_PATCH" not in s:
    anchor = "from structRFM.infer import structRFM_infer\n"
    ins = anchor + """
# NOATTN_PATCH: transformers>=5 defaults to sdpa -> outputs.attentions is empty.
def _extract_feature_noattn(self, seq, is_training=False):
    outputs = self.model_forward(seq, output_attentions=False, is_training=is_training)
    last = outputs.hidden_states[-1][0]
    seq_feat = last[1:-1, :]
    return {'cls_feat': last[0, :], 'seq_feat': seq_feat,
            'mat_feat': seq_feat @ seq_feat.transpose(-1, -2)}

structRFM_infer.extract_feature = _extract_feature_noattn
"""
    open(p, "w").write(s.replace(anchor, ins, 1))
print("patch ok")
PY

# -----------------------------------------------------------------------------
# 6. predict：structRFM 矩阵特征 + Zfold 几何预测 -> npz (361x361 contact/distance)
# -----------------------------------------------------------------------------
cd "$ROOT"
"$BASE_PY" Zfold/src/Zfold/predict.py \
  -i run/$TARGET.a3m -o run/$TARGET.npz \
  -ss run/$TARGET.db -ss_fmt dot_bracket \
  -gpu 0 --cpu 8 \
  --para_dir ckpt/checkpoints \
  --LM_para_name structRFM_checkpoint \
  --Zfold_para_name Zfold \
  --window 100 --stru_feat_type LM --LM_name structRFM \
  > run/predict.log 2>&1 || echo "[warn] predict rc=$? (npz 已写出时 RC=139 可忽略)"
"$BASE_PY" -c "import numpy as np;d=np.load('run/$TARGET.npz',allow_pickle=True);assert d['contact'].shape[0]>0;print('npz ok',d['contact'].shape)" \
  || { echo "[fatal] npz invalid"; exit 1; }

# -----------------------------------------------------------------------------
# 7. fold：npz -> Rosetta CST -> PyRosetta 全原子能量最小化 -> PDB
#    -nm 1 先拿首模型；要 5 个模型改 -nm 5（并行，耗时约数倍）
#    !! 本段在 2026-11-16 的 AutoDL 主机上 UNTESTED-TO-COMPLETION：
#       该主机 load average ~44（16 核超售），Rosetta 单进程仅得 3-10% 单核，
#       3 个变体（10000x5 / 2000x2 / 500x1）25+ 分钟均未产出 PDB。
#       代码路径、CST 生成、PyRosetta 2026.39 初始化均已验证通过；
#       在空闲 CPU（>=8 核可用）上预计单模型 5-15 分钟。
#       若长时间无输出，可用 src/web/tools/embed_zfold.py 先从 npz 做 GPU 距离嵌入粗模型。
# -----------------------------------------------------------------------------
mkdir -p run/temp_fold
cd "$ROOT/Zfold/src/Zfold"
"$ZFOLD_PY" fold.py \
  -npz "$ROOT/run/$TARGET.npz" \
  -fa  "$ROOT/run/$TARGET.fa" \
  -out "$ROOT/run/$TARGET.pdb" \
  -nm 1 -tmp "$ROOT/run/temp_fold" --CPU 8 \
  > "$ROOT/run/fold.log" 2>&1
echo "fold rc=$?"

ls -la "$ROOT/run/$TARGET.pdb"
grep -c "^ATOM" "$ROOT/run/$TARGET.pdb"

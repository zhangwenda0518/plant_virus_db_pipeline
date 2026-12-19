# -*- coding: utf-8 -*-
"""4090 推理环境一键部署（wheels 到货后运行）：离线装 jax → AF3 源码编译安装 → 权重解压 → 冒烟。"""
import paramiko
import os

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("ksai.scnet.cn", port=50345, username="root", password=os.environ["PVDB_SSH_PASSWORD"],
          timeout=20, banner_timeout=30, look_for_keys=False, allow_agent=False)

DEPLOY = r"""
set -x
export PATH=/opt/conda/bin:/usr/local/cuda/bin:$PATH
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:$LD_LIBRARY_PATH

# 1) wheels
mkdir -p /root/pv/wheels && cd /root/pv/wheels
[ -f jaxwheels.tar.gz ] && tar xzf jaxwheels.tar.gz
pip install --no-index --find-links /root/pv/wheels \
  "jax==0.4.34" "jaxlib==0.4.34" "jax-cuda12-plugin==0.4.34" "jax-cuda12-pjrt==0.4.34" 2>&1 | tail -3
python -c "import jax; print('jax', jax.__version__, jax.devices())" 2>&1 | tail -1

# 2) AF3 源码安装（编译 CUDA kernels）
AF3SRC=/root/private_data/apprepo/model/20261006171803/alphafold3/alphafold3
cd $AF3SRC
pip install --no-build-isolation --no-deps . 2>&1 | tail -3
python -c "import alphafold3; print('alphafold3 OK', alphafold3.__file__)" 2>&1 | tail -1

# 3) 权重解压
mkdir -p /root/pv/models
python - <<'PY'
try:
    import zstandard
    print("zstandard available")
except ImportError:
    print("zstandard MISSING")
PY

# 4) 冒烟输入就位
mkdir -p /root/pv/smoke
ls /root/pv/smoke/ 2>/dev/null
echo DEPLOY-STEP1-DONE
"""

_, o, e = c.exec_command(DEPLOY, timeout=2400)
print(o.read().decode(errors="replace"))
err = e.read().decode(errors="replace").strip()
if err: print("STDERR:", err[-400:])
c.close()

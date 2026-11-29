import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
cd /root/autodl-tmp/zfold_pstvd
/root/miniconda3/bin/python - <<'PY'
import numpy as np
d=np.load('run/PSTVd_full.npz',allow_pickle=True)
print('KEYS', list(d.keys()))
for k in d.keys():
    v=d[k]
    try: print(k, v.shape, v.dtype)
    except Exception: print(k, type(v))
print('distance_type', type(d['distance'].item()) if 'distance' in d else None)
PY
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=90)
print(stdout.read().decode(errors="replace"))
print("ERR:", stderr.read().decode(errors="replace")[-800:])
cmd2 = r'''
cd /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold
mkdir -p /root/autodl-tmp/zfold_pstvd/run/temp_fold
export OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
nohup /root/miniconda3/envs/zfold/bin/python fold.py \
  -npz /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.npz \
  -fa /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.fa \
  -out /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.pdb \
  -nm 1 -tmp /root/autodl-tmp/zfold_pstvd/run/temp_fold --CPU 8 \
  > /root/autodl-tmp/zfold_pstvd/run/fold2.log 2>&1 &
echo FOLD_PID=$!
'''
stdin, stdout, stderr = c.exec_command(cmd2, timeout=60)
print(stdout.read().decode(errors="replace"))
c.close()

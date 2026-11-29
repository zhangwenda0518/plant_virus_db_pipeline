import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
kill 120733 2>/dev/null; sleep 1
/root/miniconda3/bin/python - <<'PY'
p='/root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py'
s=open(p).read()
import re
s=re.sub(r"-default_max_cycles 50  # FASTFOLD_PATCH -detect_disulf -detect_disulf_tolerance 3\.0'\)",
         "-default_max_cycles 50 -detect_disulf -detect_disulf_tolerance 3.0')  # FASTFOLD_PATCH", s)
open(p,'w').write(s)
PY
sed -n 19,23p /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py
mkdir -p /root/autodl-tmp/zfold_pstvd/run/temp_fold_fast
cd /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold
export OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
nohup /root/miniconda3/envs/zfold/bin/python fold.py \
  -npz /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.npz \
  -fa /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.fa \
  -out /root/autodl-tmp/zfold_pstvd/run/PSTVd_full_fast.pdb \
  -nm 1 -dcut 0.6 -tmp /root/autodl-tmp/zfold_pstvd/run/temp_fold_fast --CPU 4 \
  > /root/autodl-tmp/zfold_pstvd/run/fold_fast.log 2>&1 &
echo FAST_PID=$!
sleep 15; tail -5 /root/autodl-tmp/zfold_pstvd/run/fold_fast.log
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
print(stdout.read().decode(errors="replace"))
c.close()

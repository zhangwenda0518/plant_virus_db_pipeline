import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
/root/miniconda3/bin/python - <<'PY'
p='/root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py'
s=open(p).read()
if 'FASTFOLD_PATCH' not in s:
    s=s.replace("min_mover.max_iter(10000)","min_mover.max_iter(2000)  # FASTFOLD_PATCH")
    s=s.replace("repeat_mover = RepeatMover(min_mover, 5)","repeat_mover = RepeatMover(min_mover, 2)  # FASTFOLD_PATCH")
    s=s.replace("-default_max_cycles 200","-default_max_cycles 50  # FASTFOLD_PATCH")
    open(p,'w').write(s); print('FAST_PATCHED')
else: print('ALREADY')
PY
grep -n "FASTFOLD_PATCH" /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py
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
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
print(stdout.read().decode(errors="replace"))
c.close()

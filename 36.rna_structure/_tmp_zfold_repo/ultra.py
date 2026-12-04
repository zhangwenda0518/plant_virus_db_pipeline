import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
/root/miniconda3/bin/python - <<'PY'
p='/root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py'
s=open(p).read()
s=s.replace("min_mover.max_iter(2000)  # FASTFOLD_PATCH","min_mover.max_iter(500)  # ULTRA_PATCH")
s=s.replace("repeat_mover = RepeatMover(min_mover, 2)  # FASTFOLD_PATCH","repeat_mover = RepeatMover(min_mover, 1)  # ULTRA_PATCH")
s=s.replace("    run_refine(pose)\n","    pass  # ULTRA_PATCH: skip run_refine\n")
open(p,'w').write(s)
print('ULTRA_PATCHED')
PY
grep -n "ULTRA_PATCH" /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py
mkdir -p /root/autodl-tmp/zfold_pstvd/run/temp_fold_ultra
cd /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold
export OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
nohup /root/miniconda3/envs/zfold/bin/python fold.py \
  -npz /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.npz \
  -fa /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.fa \
  -out /root/autodl-tmp/zfold_pstvd/run/PSTVd_full_ultra.pdb \
  -nm 1 -dcut 0.8 -tmp /root/autodl-tmp/zfold_pstvd/run/temp_fold_ultra --CPU 2 \
  > /root/autodl-tmp/zfold_pstvd/run/fold_ultra.log 2>&1 &
echo ULTRA_PID=$!
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
print(stdout.read().decode(errors="replace"))
c.close()

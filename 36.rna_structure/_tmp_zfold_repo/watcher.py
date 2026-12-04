import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
cd /root/autodl-tmp/zfold_pstvd
cat > run_fold_watch.sh <<'SH'
#!/bin/bash
cd /root/autodl-tmp/zfold_pstvd
PID=$1
while kill -0 $PID 2>/dev/null; do sleep 5; done
echo "PREDICT_EXITED $(date +%H:%M:%S)" > run/fold.log
if [ ! -f run/PSTVd_full.npz ]; then echo "NO_NPZ" >> run/fold.log; exit 2; fi
cd Zfold/src/Zfold
export OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
/root/miniconda3/envs/zfold/bin/python fold.py \
  -npz ../../../run/PSTVd_full.npz \
  -fa ../../../run/PSTVd_full.fa \
  -out ../../../run/PSTVd_full.pdb \
  -nm 1 -tmp ../../../run/temp_fold --CPU 8 >> ../run/fold.log 2>&1
echo "FOLD_RC=$? $(date +%H:%M:%S)" >> ../../../run/fold.log
ls -la ../../../run/ >> ../../../run/fold.log
SH
chmod +x run_fold_watch.sh
nohup bash run_fold_watch.sh 37086 > run/watch_outer.log 2>&1 &
echo WATCHER=$!
sleep 2; ps aux | grep "[r]un_fold_watch" | head -2
echo "--- predict log key ---"; grep -a "Running on\|predict geometries\|ngrid\|Traceback\|Error" run/predict.log | tail -10
nvidia-smi --query-gpu=memory.used --format=csv,noheader
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
print(stdout.read().decode(errors="replace"))
c.close()

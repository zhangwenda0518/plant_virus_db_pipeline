import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
echo "== ckpt tree =="; find /root/autodl-tmp/zfold_pstvd/ckpt -maxdepth 4 -printf "%y %p %s\n" 2>/dev/null | head -40
echo "== predict.log tail =="; tail -40 /root/autodl-tmp/zfold_pstvd/run/predict.log 2>/dev/null
echo "== import_test.log =="; tail -20 /root/autodl-tmp/zfold_pstvd/import_test.log 2>/dev/null
echo "== make_inputs.sh =="; cat /root/autodl-tmp/zfold_pstvd/make_inputs.sh 2>/dev/null
echo "== a3m =="; head -4 /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.a3m 2>/dev/null; wc -l /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.a3m 2>/dev/null
echo "== timestamps =="; ls -la --time-style=+"%F %T" /root/autodl-tmp/zfold_pstvd/ | head -30
echo "== pyrosetta ver =="; /root/miniconda3/envs/zfold/bin/python -c "import pyrosetta;print(pyrosetta.__version__ if hasattr(pyrosetta,'__version__') else 'na')" 2>&1|tail -2
echo "== zfold env pkgs =="; /root/miniconda3/envs/zfold/bin/pip list 2>/dev/null | head -20
echo "== run dir =="; ls -la /root/autodl-tmp/zfold_pstvd/run/
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=120)
print(stdout.read().decode(errors="replace"))
print("STDERR:", stderr.read().decode(errors="replace")[-1200:])
c.close()

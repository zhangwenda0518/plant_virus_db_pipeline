import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
echo "== npz =="; ls -la /root/autodl-tmp/zfold_pstvd/run/*.npz 2>/dev/null
echo "== predict tail =="; grep -av "OpenBLAS\|pthread_create\|address space\|RLIMIT" /root/autodl-tmp/zfold_pstvd/run/predict.log | tail -20
echo "== fold log =="; tail -20 /root/autodl-tmp/zfold_pstvd/run/fold.log 2>/dev/null
echo "== procs =="; ps aux | grep -E "[p]redict.py|[f]old.py" | awk '{print $2,$11,$12,$13}'
echo "== gpu =="; nvidia-smi --query-gpu=memory.used --format=csv,noheader
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
print(stdout.read().decode(errors="replace"))
c.close()

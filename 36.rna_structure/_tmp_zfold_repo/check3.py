import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
echo "== procs =="; ps aux | grep "[p]redict.py" | head
echo "== log head =="; head -30 /root/autodl-tmp/zfold_pstvd/run/predict.log
echo "== log non-openblas tail =="; grep -v "OpenBLAS\|pthread_create\|address space" /root/autodl-tmp/zfold_pstvd/run/predict.log | tail -25
echo "== npz =="; ls -la /root/autodl-tmp/zfold_pstvd/run/
echo "== ulimit =="; bash -lc 'ulimit -u; nproc'
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
print(stdout.read().decode(errors="replace"))
c.close()

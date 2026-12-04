import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
sed -n 1,170p /root/miniconda3/lib/python3.12/site-packages/structRFM/infer.py
echo "=== run_predict.sh ==="; cat /root/autodl-tmp/zfold_pstvd/run_predict.sh
echo "=== copy_pyro.sh ==="; cat /root/autodl-tmp/zfold_pstvd/copy_pyro.sh
echo "=== pyro size ==="; du -sh /root/miniconda3/envs/zfold/lib/python3.12/site-packages/pyrosetta 2>/dev/null; ls /root/miniconda3/envs/zfold/lib/python3.12/site-packages/ | head
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=100)
print(stdout.read().decode(errors="replace"))
print("STDERR:", stderr.read().decode(errors="replace")[-800:])
c.close()

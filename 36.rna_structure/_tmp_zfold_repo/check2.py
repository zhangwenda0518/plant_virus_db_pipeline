import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
tail -25 /root/autodl-tmp/zfold_pstvd/run/predict.log
echo "---"; ls -la /root/autodl-tmp/zfold_pstvd/run/ | grep npz
echo "---gpu---"; nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
print(stdout.read().decode(errors="replace"))
c.close()

import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
grep -c NOATTN_PATCH /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/predict.py
ps aux | grep -c "[p]redict.py"
tail -15 /root/autodl-tmp/zfold_pstvd/run/predict.log
ls -la /root/autodl-tmp/zfold_pstvd/run/
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
print(stdout.read().decode(errors="replace"))
print("STDERR:", stderr.read().decode(errors="replace")[-300:])
c.close()

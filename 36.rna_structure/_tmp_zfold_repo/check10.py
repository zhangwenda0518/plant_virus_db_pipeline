import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
echo "== real fold log =="; cat /root/autodl-tmp/zfold_pstvd/Zfold/src/run/fold.log 2>/dev/null | tail -40
echo "== predict_outer =="; cat /root/autodl-tmp/zfold_pstvd/run/predict_outer.log
echo "== predict end =="; tail -12 /root/autodl-tmp/zfold_pstvd/run/predict.log
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=40)
print(stdout.read().decode(errors="replace"))
c.close()

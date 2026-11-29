import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
sed -n 20,90p /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_cst.py
echo "== grep bins =="; grep -rn "dist_min\|dist_max\|bins_size\|arange" /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_cst.py | head -20
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=40)
stdout.channel.settimeout(50)
print(stdout.read().decode(errors="replace"))
c.close()

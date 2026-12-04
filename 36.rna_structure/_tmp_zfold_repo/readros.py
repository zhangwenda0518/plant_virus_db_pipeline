import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
sed -n 80,150p /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py
echo "=== init line ==="; grep -n "default_max_cycles\|relax:default_repeats\|init(" /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py
echo "=== fold_single tail ==="; sed -n 280,340p /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=40)
print(stdout.read().decode(errors="replace"))
c.close()

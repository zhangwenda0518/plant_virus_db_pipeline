import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
export PATH=/root/miniconda3/bin:$PATH
/root/miniconda3/bin/python -m pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple py-spy 2>&1 | tail -2
/root/miniconda3/bin/py-spy dump --pid 78965 2>&1 | head -50
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=90)
print(stdout.read().decode(errors="replace"))
print("ERR:", stderr.read().decode(errors="replace")[-500:])
c.close()

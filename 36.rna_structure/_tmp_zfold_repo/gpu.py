import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = "nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader; ps -o pid,etime,time,pcpu,stat -p 123468; ls -la /root/autodl-tmp/zfold_pstvd/run/*.pdb 2>/dev/null"
stdin, stdout, stderr = c.exec_command(cmd, timeout=30)
stdout.channel.settimeout(45)
print(stdout.read().decode(errors="replace"))
c.close()

import paramiko, time
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = "nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader; sleep 3; nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader; ps -o pid,etime,time,pcpu -p 37086; ls /root/autodl-tmp/zfold_pstvd/run/*.npz 2>/dev/null; date +%H:%M:%S"
stdin, stdout, stderr = c.exec_command(cmd, timeout=30)
print(stdout.read().decode(errors="replace"))
c.close()

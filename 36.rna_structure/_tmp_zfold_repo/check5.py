import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = "ps -o pid,etime,time,pcpu,rss,stat -p 37086; cat /proc/37086/status | grep -E 'Threads|VmRSS'; ls -la /root/autodl-tmp/zfold_pstvd/run/; date +%H:%M:%S"
stdin, stdout, stderr = c.exec_command(cmd, timeout=30)
print(stdout.read().decode(errors="replace"))
c.close()

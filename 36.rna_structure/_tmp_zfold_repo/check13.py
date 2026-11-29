import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
ps -o pid,ppid,stat,etime,time,pcpu,rss,wchan:25 -p 78599
echo "--children--"; ps --ppid 78599 -o pid,stat,etime,time,pcpu,rss,wchan:20 2>/dev/null | head -15
echo "--threads--"; ls /proc/78599/task | wc -l
echo "--io--"; cat /proc/78599/io 2>/dev/null
echo "--open files--"; ls -l /proc/78599/fd 2>/dev/null | tail -8
echo "--syscalls--"; timeout 3 strace -p 78599 -f -e trace=read,write,futex,wait4 2>&1 | head -20
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=45)
print(stdout.read().decode(errors="replace"))
c.close()

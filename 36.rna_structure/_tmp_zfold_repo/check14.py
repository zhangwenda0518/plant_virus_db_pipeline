import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
ps --ppid 78599 -o pid,stat,etime,time,pcpu,rss,wchan:20 | head -12
echo "--files--"; find /root/autodl-tmp/zfold_pstvd/run -maxdepth 2 -newermt '-10 minutes' -printf '%T@ %p %s\n' | sort -n | tail -15
echo "--cpu--"; cat /proc/78965/stat 2>/dev/null | awk '{print "utime",$14,"stime",$15}'
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=30)
print(stdout.read().decode(errors="replace"))
c.close()

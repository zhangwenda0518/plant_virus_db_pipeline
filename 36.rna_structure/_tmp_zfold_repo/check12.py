import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = "ps -o pid,etime,time,pcpu,rss -p 78599 2>/dev/null; echo '--log--'; grep -av 'Warning' /root/autodl-tmp/zfold_pstvd/run/fold2.log | tail -25; echo '--files--'; ls -la /root/autodl-tmp/zfold_pstvd/run/*.pdb 2>/dev/null; find /root/autodl-tmp/zfold_pstvd/run/temp_fold -maxdepth 1 -type f -printf '%f %s\n' | head"
stdin, stdout, stderr = c.exec_command(cmd, timeout=30)
print(stdout.read().decode(errors="replace"))
c.close()

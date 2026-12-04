import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = "ps -o pid,etime,time,pcpu,rss -p 78599 2>/dev/null; echo '--log--'; tail -30 /root/autodl-tmp/zfold_pstvd/run/fold2.log; echo '--files--'; ls -la /root/autodl-tmp/zfold_pstvd/run/*.pdb 2>/dev/null; ls /root/autodl-tmp/zfold_pstvd/run/temp_fold/"
stdin, stdout, stderr = c.exec_command(cmd, timeout=30)
print(stdout.read().decode(errors="replace"))
c.close()

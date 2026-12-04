import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = "ps -o pid,etime,time,pcpu,stat -p 78599,120855,121665 2>/dev/null; echo --; ls -la /root/autodl-tmp/zfold_pstvd/run/*.pdb 2>/dev/null; echo --; for l in fold_ultra fold_fast; do echo $l; tail -3 /root/autodl-tmp/zfold_pstvd/run/$l.log 2>/dev/null; done"
stdin, stdout, stderr = c.exec_command(cmd, timeout=30)
stdout.channel.settimeout(45)
print(stdout.read().decode(errors="replace"))
c.close()

import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
echo "== embed log =="; tail -12 /root/autodl-tmp/zfold_pstvd/run/embed.log
echo "== pdbs =="; ls -la /root/autodl-tmp/zfold_pstvd/run/*.pdb 2>/dev/null
for f in /root/autodl-tmp/zfold_pstvd/run/*.pdb; do [ -f "$f" ] && echo "$f ATOM=$(grep -c '^ATOM' $f)"; done
echo "== folds =="; ps -o pid,etime,time,pcpu -p 78599,120855,121665,125768 2>/dev/null
'''
stdin,stdout,stderr=c.exec_command(cmd,timeout=30); stdout.channel.settimeout(50)
print(stdout.read().decode(errors='replace'))
c.close()

import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
echo "== parents =="; ps -o pid,etime,time,pcpu,stat -p 78599,120855 2>/dev/null
echo "== children =="; ps --ppid 78599 -o pid,time,pcpu,stat --no-headers 2>/dev/null | head -3; echo --; ps --ppid 120855 -o pid,time,pcpu,stat --no-headers 2>/dev/null | head -3
echo "== fast log =="; grep -av Warning /root/autodl-tmp/zfold_pstvd/run/fold_fast.log | tail -8
echo "== pdbs =="; ls -la /root/autodl-tmp/zfold_pstvd/run/*.pdb 2>/dev/null
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=30)
print(stdout.read().decode(errors="replace"))
c.close()

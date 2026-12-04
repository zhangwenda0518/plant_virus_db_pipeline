import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
echo "== pyro install log head =="; head -25 /root/autodl-tmp/zfold_pstvd/pyro_install.log 2>/dev/null
echo "== install_pyrosetta.sh =="; cat /root/autodl-tmp/zfold_pstvd/install_pyrosetta.sh 2>/dev/null
echo "== dl_par.log =="; cat /root/autodl-tmp/zfold_pstvd/dl_par.log 2>/dev/null
echo "== concat.sh =="; cat /root/autodl-tmp/zfold_pstvd/concat.sh 2>/dev/null
echo "== extract.sh =="; cat /root/autodl-tmp/zfold_pstvd/extract.sh 2>/dev/null
echo "== fold procs =="; ps -o pid,etime,time,pcpu -p 78965
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=40)
print(stdout.read().decode(errors="replace"))
c.close()

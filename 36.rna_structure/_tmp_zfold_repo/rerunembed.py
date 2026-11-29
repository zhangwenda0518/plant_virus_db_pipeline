import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
sftp=c.open_sftp(); sftp.put(r'D:\桌面\C-host_classify\plant_virus_db_pipeline\36.rna_structure\_tmp_zfold_repo\embed_zfold.py','/root/autodl-tmp/zfold_pstvd/tools/embed_zfold.py'); sftp.close()
cmd = r'''
kill 123468 2>/dev/null; sleep 1
export PATH=/root/miniconda3/bin:$PATH
cd /root/autodl-tmp/zfold_pstvd
nohup /root/miniconda3/bin/python -u tools/embed_zfold.py run/PSTVd_full.npz run/PSTVd_full.fa run/PSTVd_full_embed.pdb > run/embed.log 2>&1 &
echo EMBED_PID=$!
'''
stdin,stdout,stderr=c.exec_command(cmd,timeout=40); stdout.channel.settimeout(50)
print(stdout.read().decode(errors='replace'))
c.close()

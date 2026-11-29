import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
sftp = c.open_sftp()
sftp.exec_command if False else None
try: sftp.mkdir('/root/autodl-tmp/zfold_pstvd/tools')
except Exception: pass
sftp.put(r'D:\桌面\C-host_classify\plant_virus_db_pipeline\36.rna_structure\_tmp_zfold_repo\embed_zfold.py',
         '/root/autodl-tmp/zfold_pstvd/tools/embed_zfold.py')
sftp.close()
cmd = r'''
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
cd /root/autodl-tmp/zfold_pstvd
nohup /root/miniconda3/bin/python tools/embed_zfold.py run/PSTVd_full.npz run/PSTVd_full.fa run/PSTVd_full_embed.pdb > run/embed.log 2>&1 &
echo EMBED_PID=$!
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=40)
stdout.channel.settimeout(50)
print(stdout.read().decode(errors="replace"))
c.close()

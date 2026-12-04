import paramiko, os, time
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
# compact matrices on server
cmd = r'''
/root/miniconda3/bin/python - <<'PY'
import numpy as np
d=np.load('/root/autodl-tmp/zfold_pstvd/run/PSTVd_full.npz',allow_pickle=True)
np.save('/root/autodl-tmp/zfold_pstvd/run/PSTVd_full_contact.npy', d['contact'].astype(np.float16))
dist=d['distance'].item(); cen=3.5+np.arange(37)
out={}
for a in ["P","C1'","C3'","C4","N1"]:
    q=np.asarray(dist[a],dtype=np.float64)[:,:,1:38]
    m=q.sum(-1); qn=q/np.clip(m[...,None],1e-9,None)
    out[a]=(qn*cen).sum(-1).astype(np.float32)
np.savez_compressed('/root/autodl-tmp/zfold_pstvd/run/PSTVd_full_expdist.npz', **out)
print('compact ok')
PY
ls -la /root/autodl-tmp/zfold_pstvd/run/PSTVd_full_contact.npy /root/autodl-tmp/zfold_pstvd/run/PSTVd_full_expdist.npz
'''
stdin,stdout,stderr=c.exec_command(cmd,timeout=90); stdout.channel.settimeout(100)
print(stdout.read().decode(errors='replace'))
sftp=c.open_sftp()
local=r'D:\桌面\C-host_classify\plant_virus_db_pipeline\36.rna_structure\data\zfold_pstvd'
os.makedirs(local, exist_ok=True)
files = {
 'run/PSTVd_full_embed.pdb':'PSTVd_full_embed.pdb',
 'run/PSTVd_full_contact.npy':'PSTVd_full_contact.npy',
 'run/PSTVd_full_expdist.npz':'PSTVd_full_expdist.npz',
 'run/PSTVd_full.fa':'PSTVd_full.fa',
 'run/PSTVd_full.a3m':'PSTVd_full.a3m',
 'run/PSTVd_full.db':'PSTVd_full.db',
 'run/predict.log':'predict.log',
 'run/fold2.log':'fold_canonical.log',
 'run/fold_fast.log':'fold_fast.log',
 'run/fold_ultra.log':'fold_ultra.log',
 'run/embed.log':'embed.log',
}
for r,l in files.items():
    try:
        sftp.get('/root/autodl-tmp/zfold_pstvd/'+r, os.path.join(local,l))
        print('OK',l,os.path.getsize(os.path.join(local,l)))
    except Exception as e:
        print('FAIL',l,e)
sftp.close(); c.close()

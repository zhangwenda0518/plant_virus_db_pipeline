import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
/root/miniconda3/bin/python - <<'PY'
import numpy as np
p='/root/autodl-tmp/zfold_pstvd/run/PSTVd_full_embed.pdb'
P={}
for l in open(p):
    if l.startswith('ATOM'):
        i=int(l[22:26]); a=l[12:16].strip(); P.setdefault(a,{})[i]=[float(l[30:38]),float(l[38:46]),float(l[46:54])]
xyz=np.array([P['P'][i] for i in sorted(P['P'])])
print('res',len(xyz),'finite',np.isfinite(xyz).all())
d=np.linalg.norm(np.diff(xyz,axis=0),axis=1)
print('P-P consecutive mean %.2f min %.2f max %.2f'%(d.mean(),d.min(),d.max()))
print('bbox',xyz.min(0).round(1),xyz.max(0).round(1))
PY
grep -c "^ATOM" /root/autodl-tmp/zfold_pstvd/run/PSTVd_full_embed.pdb
md5sum /root/autodl-tmp/zfold_pstvd/run/PSTVd_full_embed.pdb
'''
stdin,stdout,stderr=c.exec_command(cmd,timeout=60); stdout.channel.settimeout(70)
print(stdout.read().decode(errors='replace'))
c.close()

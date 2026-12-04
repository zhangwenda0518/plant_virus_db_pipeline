import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
sed -n 1,80p /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/network/config.py
echo "== npz keys =="
cd /root/autodl-tmp/zfold_pstvd
/root/miniconda3/bin/python - <<'PY'
import numpy as np, json
d=np.load('run/PSTVd_full.npz',allow_pickle=True)
dist=d['distance'].item()
out={k:list(np.asarray(v).shape) for k,v in dist.items()}
print(json.dumps(out))
print('contact',list(d['contact'].shape))
PY
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=90)
stdout.channel.settimeout(100)
print(stdout.read().decode(errors="replace")[:4000])
c.close()

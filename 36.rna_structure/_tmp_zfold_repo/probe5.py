import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
echo "=== predict.py 215-265 ==="; sed -n 215,265p /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/predict.py
echo "=== get_structRFM ==="; grep -n "def get_structRFM" -A 30 /root/miniconda3/lib/python3.12/site-packages/structRFM/model.py
echo "=== utils_cst imports ==="; head -20 /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_cst.py
echo "=== fold py imports torch? ==="; grep -rn "import torch" /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/ /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/fold.py
echo "=== pyro init quick ==="; cd /root/autodl-tmp/zfold_pstvd && timeout 120 /root/miniconda3/envs/zfold/bin/python -c "import pyrosetta; pyrosetta.init('-mute all'); print('PYRO_INIT_OK')" 2>&1 | tail -5
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=160)
print(stdout.read().decode(errors="replace"))
print("STDERR:", stderr.read().decode(errors="replace")[-1000:])
c.close()

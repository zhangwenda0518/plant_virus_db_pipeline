import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
export PATH=/root/miniconda3/bin:$PATH
Z=/root/miniconda3/envs/zfold/bin/python
echo "== zfold env =="; $Z -V; $Z -c "import torch;print('torch',torch.__version__,torch.cuda.is_available())" 2>&1|tail -2
echo "== pyrosetta in zfold env =="; $Z -c "import pyrosetta;print('OK',pyrosetta.__file__)" 2>&1|tail -3
echo "== zfold_pstvd tree =="; find /root/autodl-tmp/zfold_pstvd -maxdepth 3 | head -40
echo "== checkpoints =="; find /root/autodl-tmp -maxdepth 4 \( -iname "*Zfold_checkpoint*" -o -iname "*.pth" -o -iname "*.pt" \) -printf "%p %s\n" 2>/dev/null | head -20
echo "== hf cache structRFM =="; du -sh /root/autodl-tmp/hf_cache/hub/models--heqin-zhu--structRFM 2>/dev/null; find /root/autodl-tmp/hf_cache/hub/models--heqin-zhu--structRFM -type f -printf "%p %s\n" 2>/dev/null | head
echo "== scripts =="; cat /root/autodl-tmp/install_structrfm.sh 2>/dev/null | head -40; echo ---; cat /root/autodl-tmp/run_structrfm.sh 2>/dev/null | head -60
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=150)
print(stdout.read().decode(errors="replace"))
print("STDERR:", stderr.read().decode(errors="replace")[-1500:])
c.close()

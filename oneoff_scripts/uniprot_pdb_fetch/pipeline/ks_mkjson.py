# -*- coding: utf-8 -*-
"""4090 上组装内嵌 MSA 的 AF3 JSON（SFTP 写脚本避免 heredoc 嵌套）。"""
import paramiko

MKJSON = (
    "import json\n"
    "lines = open('/root/pv/e2e/msa.a3m').read().split('\\n')\n"
    "entries, cur = [], None\n"
    "for l in lines:\n"
    "    if l.startswith('>'):\n"
    "        if cur: entries.append(cur)\n"
    "        cur = [l[1:], '']\n"
    "    elif l and cur is not None:\n"
    "        cur[1] += l\n"
    "if cur: entries.append(cur)\n"
    "entries = [(h, s) for h, s in entries if s]\n"
    "a3m = chr(10).join('>' + h + chr(10) + s for h, s in entries)\n"
    "seq = entries[0][1].upper().replace('-', '')\n"
    "j = {'name': 'Q0PIV3',\n"
    "     'sequences': [{'protein': {'id': 'A', 'sequence': seq,\n"
    "                                'unpairedMsa': a3m, 'pairedMsa': ''}}],\n"
    "     'modelSeeds': [1], 'dialect': 'alphafold3', 'version': 1}\n"
    "open('/root/pv/e2e/Q0PIV3_preMSA.json', 'w').write(json.dumps(j, indent=1))\n"
    "print('a3m entries:', len(entries), '| query len:', len(seq))\n"
)

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("ksai.scnet.cn", port=50345, username="root", password=os.environ["PVDB_SSH_PASSWORD"],
          timeout=20, banner_timeout=30, look_for_keys=False, allow_agent=False)
sftp = c.open_sftp()
with sftp.open("/root/pv/mkjson.py", "w") as f:
    f.write(MKJSON)
_, o, e = c.exec_command("/opt/conda/bin/python3 /root/pv/mkjson.py && ls -la /root/pv/e2e/*.json", timeout=60)
print(o.read().decode(errors="replace"))
err = e.read().decode(errors="replace").strip()
if err: print("STDERR:", err[-200:])

import os
os.makedirs(r"D:/桌面/C-host_classify/plant_virus_db_pipeline/17.genome_proteome", exist_ok=True)
sftp.get("/root/pv/e2e/Q0PIV3_preMSA.json",
         r"D:/桌面/C-host_classify/plant_virus_db_pipeline/17.genome_proteome/Q0PIV3_preMSA.json")
print("pulled to local 17.genome_proteome/")
sftp.close(); c.close()

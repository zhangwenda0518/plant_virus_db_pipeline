# -*- coding: utf-8 -*-
"""解析平铺 a3m 的段结构（统计与样例）。"""
SCRIPT = (
    "import sys\n"
    "entries = []\n"
    "cur = None\n"
    "with open('/root/pv/msa_out/msa_uniref90_db.a3m') as f:\n"
    "    for line in f:\n"
    "        line = line.rstrip('\\n')\n"
    "        if line.startswith('>'):\n"
    "            if cur is not None:\n"
    "                entries.append(cur)\n"
    "            cur = (line[1:], 0)\n"
    "        elif cur is not None:\n"
    "            cur = (cur[0], cur[1] + len(line))\n"
    "    if cur is not None:\n"
    "        entries.append(cur)\n"
    "print('total entries:', len(entries))\n"
    "empties = [(i, h) for i, (h, s) in enumerate(entries) if s == 0]\n"
    "print('empty entries:', len(empties))\n"
    "print('first 8:', [(h[:50], s) for h, s in entries[:8]])\n"
    "print('empty sample:', empties[:4])\n"
)
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("ksai.scnet.cn", port=10167, username="root", password=os.environ["PVDB_SSH_PASSWORD"],
          timeout=25, banner_timeout=30, look_for_keys=False, allow_agent=False)
sftp = c.open_sftp()
with sftp.open("/root/pv/parse_a3m.py", "w") as f:
    f.write(SCRIPT)
sftp.close()
_, o, e = c.exec_command("/opt/conda/bin/python3 /root/pv/parse_a3m.py", timeout=1200)
print(o.read().decode(errors="replace"))
err = e.read().decode(errors="replace").strip()
if err: print("STDERR:", err[-200:])
c.close()

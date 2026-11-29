# -*- coding: utf-8 -*-
"""监控 hx 站 worker 池产出（cif 计数），有产出或结束时打印详情。"""
import time

import paramiko

from scnet_probe import HOST, PORT, USER

KEY = r"C:/Users/17711/.ssh/scnet_fstrain047"
B = "/public/home/fstrain047/af3_plantvirus/batch"

CMD = (f"echo CIF=$(find {B}/res_s2 -name '*model.cif' 2>/dev/null | wc -l) "
       f"FAIL=$(grep -h 'FAIL' {B}/w4_logs/*.out 2>/dev/null | wc -l); "
       f"squeue -u fstrain047 -h -o '%.12i %.8T %.9M' | head -7; "
       f"tail -3 {B}/w4_logs/1.out 2>/dev/null")

for i in range(10):
    try:
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        c.connect(HOST, port=PORT, username=USER, key_filename=KEY, timeout=25)
        _, o, _ = c.exec_command(CMD, timeout=90)
        print(f"--- [{time.strftime('%H:%M:%S')}] poll {i+1} ---", flush=True)
        print(o.read().decode(errors="replace"), flush=True)
        c.close()
    except Exception as e:
        print(f"[{time.strftime('%H:%M:%S')}] conn err: {type(e).__name__} {str(e)[:80]}", flush=True)
    time.sleep(180)
print("=== monitor window ended ===")

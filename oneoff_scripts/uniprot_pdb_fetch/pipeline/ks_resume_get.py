# -*- coding: utf-8 -*-
"""单连接断点续传拉取大文件（循环重试，每次从本地已有大小继续）。"""
import os
import time

import paramiko

HOST, PORT, USER, PW = "ksai.scnet.cn", 10167, "root", "LLFUQHCVVVSM7XD"
RPATH = "/root/pv/ks_results_2342.tar.gz"
LPATH = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\oneoff_scripts\pv_proteome\_fcdeps\ks_results_2342.tar.gz"

for attempt in range(30):
    try:
        local_size = os.path.getsize(LPATH) if os.path.exists(LPATH) else 0
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        c.connect(HOST, port=PORT, username=USER, password=PW, timeout=25,
                  banner_timeout=30, look_for_keys=False, allow_agent=False)
        sftp = c.open_sftp()
        remote_size = sftp.stat(RPATH).st_size
        if local_size >= remote_size:
            print(f"already complete: {local_size}", flush=True)
            sftp.close(); c.close()
            break
        print(f"attempt {attempt+1}: local={local_size} remote={remote_size}, resuming...", flush=True)
        with sftp.open(RPATH, "rb") as rf:
            rf.seek(local_size)
            with open(LPATH, "ab") as lf:
                while True:
                    chunk = rf.read(4 << 20)
                    if not chunk:
                        break
                    lf.write(chunk)
        sftp.close(); c.close()
    except Exception as e:
        print(f"attempt {attempt+1} error: {type(e).__name__} {str(e)[:80]}", flush=True)
        time.sleep(10)

final = os.path.getsize(LPATH) if os.path.exists(LPATH) else 0
print(f"final size: {final} (expect {remote_size if 'remote_size' in dir() else '?'})", flush=True)
if final == remote_size:
    print("COMPLETE", flush=True)

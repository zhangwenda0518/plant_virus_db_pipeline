# -*- coding: utf-8 -*-
"""并行分段 SFTP 拉取：8 连接并发，本地合并校验。目标：4090 实例的 ks_results 打包。"""
import os
import threading
import time

import paramiko

HOST, PORT, USER, PW = "ksai.scnet.cn", 10167, "root", "LLFUQHCVVVSM7XD"
N = 8
RPATH = "/root/pv/ks_results_2342.tar.gz"
LPATH = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\oneoff_scripts\pv_proteome\_fcdeps\ks_results_2342.tar.gz"


def worker(offset, length, results, i):
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, port=PORT, username=USER, password=PW, timeout=25,
              banner_timeout=30, look_for_keys=False, allow_agent=False)
    sftp = c.open_sftp()
    lpart = f"{LPATH}.part{i}"
    rpart = f"{RPATH}.part{i}"
    with sftp.open(rpart, "rb") as rf:
        rf.seek(offset)
        remaining = length
        with open(lpart, "wb") as lf:
            while remaining > 0:
                chunk = rf.read(min(4 << 20, remaining))
                if not chunk:
                    break
                lf.write(chunk)
                remaining -= len(chunk)
    got = os.path.getsize(lpart)
    results[i] = (got == length)
    sftp.close()
    c.close()
    print(f"part {i}: {got == length}", flush=True)


c0 = paramiko.SSHClient()
c0.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c0.connect(HOST, port=PORT, username=USER, password=PW, timeout=25,
           banner_timeout=30, look_for_keys=False, allow_agent=False)
sftp0 = c0.open_sftp()
size = sftp0.stat(RPATH).st_size
sftp0.close(); c0.close()
print(f"download {size/1048576:.0f}MB in {N} parts", flush=True)

seg = (size + N - 1) // N
t0 = time.time()
results = {}
threads = []
for i in range(N):
    offset = i * seg
    length = min(seg, size - offset)
    if length <= 0:
        results[i] = True
        continue
    t = threading.Thread(target=worker, args=(offset, length, results, i))
    t.start()
    threads.append(t)
    time.sleep(0.3)
for t in threads:
    t.join()
dt = time.time() - t0
if not all(results.get(i, False) for i in range(N)):
    print("FAILED some parts", flush=True)
    raise SystemExit(1)
with open(LPATH, "wb") as out:
    for i in range(N):
        with open(f"{LPATH}.part{i}", "rb") as pf:
            out.write(pf.read())
got = os.path.getsize(LPATH)
print(f"merged: {got} (expect {size}) in {dt:.0f}s = {size/1048576/dt:.1f}MB/s", flush=True)
for i in range(N):
    os.remove(f"{LPATH}.part{i}")
print("ALL-DOWNLOADED", flush=True)

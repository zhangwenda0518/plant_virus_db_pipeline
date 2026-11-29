# -*- coding: utf-8 -*-
"""并行分段 SFTP 上传：8 连接并发，远端合并校验。文件：wheels.tar.gz + af3.bin.zst。"""
import os
import sys
import threading
import time

import paramiko

HOST, PORT, USER, PW = "ksai.scnet.cn", 50345, "root", "EQAWLQN6MAC05OW"
N = 8

JOBS = [
    (r"D:/桌面/C-host_classify/plant_virus_db_pipeline/oneoff_scripts/pv_proteome/_jaxwheels/jaxwheels.tar.gz",
     "/root/pv/wheels/jaxwheels.tar.gz"),
    (r"D:/桌面/C-host_classify/plant_virus_db_pipeline/16.fold_web/models/af3.bin.zst",
     "/root/pv/af3.bin.zst"),
]


def worker(host, port, user, pw, lpath, rpath, part_idx, nseg, offset, length, results, i):
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(host, port=port, username=user, password=pw, timeout=25,
              banner_timeout=30, look_for_keys=False, allow_agent=False)
    sftp = c.open_sftp()
    with open(lpath, "rb") as f:
        f.seek(offset)
        remaining = length
        rpart = f"{rpath}.part{part_idx}"
        try:
            st = sftp.stat(rpart)
            if st.st_size == length:
                results[i] = True
                sftp.close(); c.close()
                print(f"part {part_idx} skip (done)", flush=True)
                return
            sftp.remove(rpart)
        except IOError:
            pass
        with sftp.open(rpart, "wb") as rf:
            while remaining > 0:
                chunk = f.read(min(4 << 20, remaining))
                if not chunk:
                    break
                rf.write(chunk)
                remaining -= len(chunk)
        st = sftp.stat(rpart)
        results[i] = (st.st_size == length)
    sftp.close()
    c.close()


for lpath, rpath in JOBS:
    size = os.path.getsize(lpath)
    seg = (size + N - 1) // N
    print(f"upload {os.path.basename(lpath)} {size/1048576:.0f}MB in {N} parts", flush=True)
    t0 = time.time()
    results = {}
    threads = []
    for i in range(N):
        offset = i * seg
        length = min(seg, size - offset)
        if length <= 0:
            results[i] = True
            continue
        t = threading.Thread(target=worker,
                             args=(HOST, PORT, USER, PW, lpath, rpath, i, N, offset, length, results, i))
        t.start()
        threads.append(t)
        time.sleep(0.3)
    for t in threads:
        t.join()
    dt = time.time() - t0
    if not all(results.get(i, False) for i in range(N)):
        print(f"FAILED {lpath}", flush=True)
        sys.exit(1)
    print(f"{os.path.basename(lpath)} done: {size/1048576:.0f}MB in {dt:.0f}s = {size/1048576/dt:.1f}MB/s", flush=True)

# 远端合并 + 校验
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(HOST, port=PORT, username=USER, password=PW, timeout=25,
          look_for_keys=False, allow_agent=False)
for lpath, rpath in JOBS:
    size = os.path.getsize(lpath)
    n = N
    cmd = (f"cd $(dirname {rpath}) && cat "
           + " ".join(f"{os.path.basename(rpath)}.part{i} " for i in range(n))
           + f"> {rpath} && rm -f {rpath}.part* && "
             f"sz=$(stat -c %s {rpath}) && echo \"{os.path.basename(rpath)} merged $sz (expect {size})\" "
             f"&& [ $sz -eq {size} ] && echo OK-{os.path.basename(rpath)}")
    _, o, e = c.exec_command(cmd, timeout=300)
    print(o.read().decode(errors="replace").strip(), flush=True)
c.close()
print("ALL-UPLOADED")

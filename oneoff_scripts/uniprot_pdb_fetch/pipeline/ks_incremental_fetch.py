# -*- coding: utf-8 -*-
"""增量拉取：扫 res_s2 各 acc 目录，跳过本地已有的，逐 acc 拉回（cif+置信度）。循环直到全部拉完。"""
import os
import time

import paramiko

HOST, PORT, USER, PW = "ksai.scnet.cn", 10167, "root", "LLFUQHCVVVSM7XD"
B = "/root/pv/ks_results"
LOCAL = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\15.uniprot_plant_virus_structures\structures_selffold"
os.makedirs(LOCAL, exist_ok=True)

for round_i in range(3):
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect(HOST, port=PORT, username=USER, password=PW, timeout=25,
                  banner_timeout=30, look_for_keys=False, allow_agent=False)
    except Exception as e:
        print(f"round {round_i} connect fail: {e}", flush=True)
        time.sleep(15)
        continue
    sftp = c.open_sftp()
    have = {os.path.basename(f).split("__")[0] for f in os.listdir(LOCAL) if f.endswith(".cif")}
    accs = [a for a in sftp.listdir(B) if not a.startswith("pipeline")]
    new = [a for a in accs if a not in have]
    print(f"round {round_i}: remote accs={len(accs)} local have={len(have)} new to fetch={len(new)}", flush=True)
    fetched = 0
    for acc in new:
        try:
            for f in sftp.listdir(f"{B}/{acc}"):
                if f.endswith((".cif", "_summary_confidences.json", "_ranking_scores.csv")):
                    sftp.get(f"{B}/{acc}/{f}", f"{LOCAL}/{acc}__{f}")
            fetched += 1
        except IOError:
            pass
    print(f"round {round_i}: fetched {fetched} new accs", flush=True)
    sftp.close(); c.close()
    if round_i >= 2:
        break
    time.sleep(120)  # 等 2 分钟让推理再产出一批
print("INCREMENTAL-FETCH-DONE", flush=True)

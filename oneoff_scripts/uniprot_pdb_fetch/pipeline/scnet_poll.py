# -*- coding: utf-8 -*-
"""轮询超算 AF3 冒烟作业状态（直到作业结束或达到轮询次数上限）。

用法: python scnet_poll.py <jobid> [max_rounds] [sleep_sec]
"""
import sys
import time

import paramiko

from scnet_probe import HOST, PORT, USER

KEY = r"C:/Users/17711/.ssh/scnet_fstrain047"
H = "/public/home/fstrain047"


def query(cmd):
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, port=PORT, username=USER, key_filename=KEY, timeout=25)
    _, o, _ = c.exec_command(cmd, timeout=60)
    out = o.read().decode(errors="replace")
    c.close()
    return out


def main():
    job = sys.argv[1]
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    wait = int(sys.argv[3]) if len(sys.argv) > 3 else 110
    S = f"{H}/af3_plantvirus/smoke"
    for i in range(rounds):
        n = query(f"squeue -j {job} -h | wc -l").strip()
        if n == "0":
            print(f"=== JOB {job} FINISHED ===")
            print(query(
                f"cat {S}/slurm-{job}.out 2>/dev/null | tail -15; "
                f"echo '--- s1 tail ---'; "
                f"tail -6 {S}/out_s1/pipeline_Q0PIV3_s1.log 2>/dev/null; "
                f"echo '--- s2 files ---'; "
                f"ls -la {S}/out_s2/ 2>/dev/null; "
                f"find {S}/out_s2 -name '*.cif' 2>/dev/null | head"))
            return
        tail = query(f"tail -c 400 {S}/out_s1/pipeline_Q0PIV3_s1.log 2>/dev/null").strip()
        print(f"[{time.strftime('%H:%M:%S')}] job {job} running, msa log tail: ...{tail[-200:]}", flush=True)
        time.sleep(wait)
    print("=== POLL WINDOW ENDED (job may still be running) ===")


if __name__ == "__main__":
    main()

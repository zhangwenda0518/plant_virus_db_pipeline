import paramiko

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)


def run(cmd, label=None, timeout=180):
    print("\n" + "=" * 70)
    print("### " + (label or cmd))
    print("=" * 70)
    stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    if out:
        print(out)
    if err.strip():
        print("[STDERR] " + err)
    return out


run("wc -l /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py; grep -n 'def \\|range(' /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py", "utils_ros defs")
run("grep -n 'def eRMSD' -A 45 /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py", "eRMSD def")
run("find /root/autodl-tmp/zfold_pack/zfold_work -maxdepth 4 -type f | head -40; echo '--- data ---'; ls -la /root/autodl-tmp/zfold_pack/zfold_work/data/; echo '--- diff utils_ros ---'; diff /root/autodl-tmp/zfold_pack/zfold_work/Zfold/src/Zfold/util/utils_ros.py /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py && echo IDENTICAL", "zfold_pack bundle + diff")
run("cat /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.fa; echo; head -3 /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.a3m; echo; cat /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.db", "inputs fa/a3m/db")
run("nproc; uptime; conda --version 2>/dev/null; ls /root/miniconda3/envs/", "autodl env")
c.close()

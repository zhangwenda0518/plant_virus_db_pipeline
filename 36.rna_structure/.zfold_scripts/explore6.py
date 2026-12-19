import paramiko
import os

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
_zf_host = os.environ.get("ZFOLD_SSH_HOST", "")
if not _zf_host:
    raise SystemExit("ZFOLD_SSH_HOST is not set; refusing to connect with no credentials")
c.connect(_zf_host, port=int(os.environ.get("ZFOLD_SSH_PORT", "22")), username=os.environ.get("ZFOLD_SSH_USER", ""), password=os.environ.get("ZFOLD_SSH_PASSWORD", ""), timeout=25)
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

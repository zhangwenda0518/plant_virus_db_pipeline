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


run("find /root/autodl-tmp/zfold_pstvd/run/temp_fold /root/autodl-tmp/zfold_pstvd/run/temp_fold_fast /root/autodl-tmp/zfold_pstvd/run/temp_fold_ultra -maxdepth 3 | head -60", "temp_fold trees")
run("ls -la /root/autodl-tmp/zfold_pstvd/run/temp_fold/ /root/autodl-tmp/zfold_pstvd/run/temp_fold/cst 2>&1 | head -40", "temp_fold listing")
run("echo '--- fold.py ---'; cat /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/fold.py", "fold.py")
run("echo '--- run scripts ---'; for f in /root/autodl-tmp/zfold_pstvd/run_fold_watch.sh /root/autodl-tmp/zfold_pstvd/run_predict.sh; do echo \"== $f\"; cat $f; done", "run scripts")
run("ls -la /root/autodl-tmp/zfold_pack/ 2>&1 | head; echo ---; ls -la /root/autodl-tmp/zfold_pack/zfold_work/ 2>&1 | head -20", "zfold_pack prior attempt")
c.close()

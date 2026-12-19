import paramiko, sys
import os

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
_zf_host = os.environ.get("ZFOLD_SSH_HOST", "")
if not _zf_host:
    raise SystemExit("ZFOLD_SSH_HOST is not set; refusing to connect with no credentials")
c.connect(_zf_host, port=int(os.environ.get("ZFOLD_SSH_PORT", "22")), username=os.environ.get("ZFOLD_SSH_USER", ""), password=os.environ.get("ZFOLD_SSH_PASSWORD", ""), timeout=25)
def run(cmd, label=None, timeout=120):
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
    return out, err


run("ls -la /root/autodl-tmp/structRFM-master/tasks/Zfold/", "Zfold task dir")
run("ls -la /root/autodl-tmp/zfold_pstvd/", "zfold_pstvd workdir")
run("ls -la /root/autodl-tmp/zfold_pstvd/run/ 2>/dev/null | head -40", "npz run dir")
run("cat /root/autodl-tmp/zfold_pstvd/fold_canonical.log", "fold_canonical.log")
c.close()

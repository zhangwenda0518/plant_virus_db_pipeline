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


run("sed -n '470,540p' /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py", "eRMSD body")
run("grep -n 'def \\|^import\\|^from' /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_cst.py | head -30; echo '--- deps ---'; grep -n '^import\\|^from' /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_cst.py", "utils_cst defs/imports")
run("cat /root/autodl-tmp/zfold_pstvd/run/fold.log; echo '=== watch_outer ==='; cat /root/autodl-tmp/zfold_pstvd/run/watch_outer.log; echo '=== embed.log ==='; cat /root/autodl-tmp/zfold_pstvd/run/embed.log", "fold.log + watch + embed")
run("find /root/autodl-tmp -name 'utils_ros*.py' -o -name 'fold_*.py' -o -name '*fold*.py' 2>/dev/null | grep -v site-packages | head -20", "other code copies")
run("ls -la /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/; echo ---; du -sh /root/autodl-tmp/zfold_pstvd/Zfold; echo ---; ls -la /root/autodl-tmp/zfold_pstvd/ckpt/checkpoints/Zfold/ | head", "util dir + ckpt")
c.close()

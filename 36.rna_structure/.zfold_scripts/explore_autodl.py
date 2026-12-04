import paramiko, sys

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)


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

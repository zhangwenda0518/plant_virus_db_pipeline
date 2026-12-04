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


run("find /root/autodl-tmp -maxdepth 4 -type d -name 'Zfold' 2>/dev/null", "find Zfold dirs")
run("ls -la /root/autodl-tmp/zfold_pstvd/Zfold/ 2>&1; echo ---; find /root/autodl-tmp/zfold_pstvd/Zfold -maxdepth 3 | head -60", "inner Zfold")
run("cat /root/autodl-tmp/zfold_pstvd/run/fold2.log", "run/fold2.log")
run("cat /root/autodl-tmp/zfold_pstvd/run/fold_ultra.log", "run/fold_ultra.log")
run("cat /root/autodl-tmp/zfold_pstvd/run/fold_fast.log", "run/fold_fast.log")
c.close()

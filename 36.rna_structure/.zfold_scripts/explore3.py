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


run("find /root/autodl-tmp/zfold_pstvd/run/temp_fold /root/autodl-tmp/zfold_pstvd/run/temp_fold_fast /root/autodl-tmp/zfold_pstvd/run/temp_fold_ultra -maxdepth 3 | head -60", "temp_fold trees")
run("ls -la /root/autodl-tmp/zfold_pstvd/run/temp_fold/ /root/autodl-tmp/zfold_pstvd/run/temp_fold/cst 2>&1 | head -40", "temp_fold listing")
run("echo '--- fold.py ---'; cat /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/fold.py", "fold.py")
run("echo '--- run scripts ---'; for f in /root/autodl-tmp/zfold_pstvd/run_fold_watch.sh /root/autodl-tmp/zfold_pstvd/run_predict.sh; do echo \"== $f\"; cat $f; done", "run scripts")
run("ls -la /root/autodl-tmp/zfold_pack/ 2>&1 | head; echo ---; ls -la /root/autodl-tmp/zfold_pack/zfold_work/ 2>&1 | head -20", "zfold_pack prior attempt")
c.close()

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


run("cd /root/autodl-tmp/zfold_pstvd/run/temp_fold && echo ATOM=$(grep -c '^ATOM' model_1.pdb) HETATM=$(grep -c '^HETATM' model_1.pdb) RES=$(grep '^ATOM' model_1.pdb | cut -c23-26 | sort -u | wc -l) ; head -5 model_1.pdb; echo ...; tail -5 model_1.pdb; echo '--- residues present ---'; grep '^ATOM' model_1.pdb | awk '{print substr($0,23,4)}' | uniq | head -8; grep '^ATOM' model_1.pdb | awk '{print substr($0,23,4)}' | uniq | tail -4", "model_1.pdb stats")
run("echo '=== utils_ros.py (1-140) ==='; sed -n '1,140p' /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py", "utils_ros 1-140")
run("echo '=== utils_ros.py eRMSD 400-470 ==='; sed -n '320,470p' /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py", "utils_ros eRMSD")
run("echo '=== imports across fold chain ==='; grep -rn '^\\(import\\|from\\)' /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_ros.py /root/autodl-tmp/zfold_pstvd/Zfold/src/Zfold/util/utils_cst.py", "imports")
c.close()

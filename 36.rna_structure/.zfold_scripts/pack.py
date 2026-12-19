import paramiko, os
import os

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
_zf_host = os.environ.get("ZFOLD_SSH_HOST", "")
if not _zf_host:
    raise SystemExit("ZFOLD_SSH_HOST is not set; refusing to connect with no credentials")
c.connect(_zf_host, port=int(os.environ.get("ZFOLD_SSH_PORT", "22")), username=os.environ.get("ZFOLD_SSH_USER", ""), password=os.environ.get("ZFOLD_SSH_PASSWORD", ""), timeout=25)
def run(cmd, label=None, timeout=300):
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


# 1. verify bundle completeness
run("find /root/autodl-tmp/zfold_pack/zfold_work -type f | sort", "bundle file list")

# 2. build transfer tar in a fresh dir (do not touch existing products)
run("""
set -e
rm -f /root/autodl-tmp/zfold_transfer.tar.gz
cd /root/autodl-tmp/zfold_pack
# add reference results + logs into a staging copy
rm -rf /root/autodl-tmp/zfold_stage
mkdir -p /root/autodl-tmp/zfold_stage/reference
cp -r zfold_work /root/autodl-tmp/zfold_stage/zfold_work
cp /root/autodl-tmp/zfold_pstvd/run/temp_fold/model_1.pdb /root/autodl-tmp/zfold_stage/reference/model_1_autodl.pdb
cp /root/autodl-tmp/zfold_pstvd/run/fold2.log /root/autodl-tmp/zfold_stage/reference/fold_canonical.log
cp /root/autodl-tmp/zfold_pstvd/run/fold_fast.log /root/autodl-tmp/zfold_stage/reference/fold_fast.log
cp /root/autodl-tmp/zfold_pstvd/run/fold_ultra.log /root/autodl-tmp/zfold_stage/reference/fold_ultra.log
cd /root/autodl-tmp/zfold_stage
tar czf /root/autodl-tmp/zfold_transfer.tar.gz zfold_work reference
ls -la /root/autodl-tmp/zfold_transfer.tar.gz
md5sum /root/autodl-tmp/zfold_transfer.tar.gz
""", "build tar")

# 3. record timing evidence of prior run
run("stat -c '%y %n' /root/autodl-tmp/zfold_pstvd/run/temp_fold/model_1.pdb /root/autodl-tmp/zfold_pstvd/run/fold2.log /root/autodl-tmp/zfold_pstvd/run/temp_fold/cstfile.txt; echo ---; grep -c . /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.fa", "timing evidence")

c.close()

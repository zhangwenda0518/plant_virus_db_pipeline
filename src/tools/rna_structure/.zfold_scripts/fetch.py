import paramiko, os, time
import os

LOCAL = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\src/tools/rna_structure\data\zfold_transfer\zfold_transfer.tar.gz"

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
_zf_host = os.environ.get("ZFOLD_SSH_HOST", "")
if not _zf_host:
    raise SystemExit("ZFOLD_SSH_HOST is not set; refusing to connect with no credentials")
c.connect(_zf_host, port=int(os.environ.get("ZFOLD_SSH_PORT", "22")), username=os.environ.get("ZFOLD_SSH_USER", ""), password=os.environ.get("ZFOLD_SSH_PASSWORD", ""), timeout=25)
sftp = c.open_sftp()
st = sftp.stat("/root/autodl-tmp/zfold_transfer.tar.gz")
print("remote size", st.st_size)
t0 = time.time()
last = [0]

def cb(done, total):
    if done - last[0] > 30 * 1024 * 1024 or done == total:
        last[0] = done
        print(f"  {done/1e6:.0f}/{total/1e6:.0f} MB  {done/1e6/max(time.time()-t0,0.1):.1f} MB/s", flush=True)

sftp.get("/root/autodl-tmp/zfold_transfer.tar.gz", LOCAL, callback=cb)
sftp.close()
c.close()
print("DONE", os.path.getsize(LOCAL), f"{time.time()-t0:.1f}s")

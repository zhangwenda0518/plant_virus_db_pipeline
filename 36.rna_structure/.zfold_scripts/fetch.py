import paramiko, os, time

LOCAL = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\36.rna_structure\data\zfold_transfer\zfold_transfer.tar.gz"

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)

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

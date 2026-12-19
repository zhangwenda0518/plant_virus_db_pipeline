import paramiko, os

DEST = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\src/tools/rna_structure\data\zfold_pstvd_fullatom"
os.makedirs(DEST, exist_ok=True)

from paramiko import SSHConfig
cfg = SSHConfig()
with open(os.path.expanduser("~/.ssh/config"), "r", encoding="utf-8", errors="replace") as f:
    cfg.parse(f)
h = cfg.lookup("success")

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
kw = dict(hostname=h.get("hostname", "202.119.189.246"), port=int(h.get("port", 22)),
          username=h.get("user", "zhangwenda"), timeout=25, allow_agent=True, look_for_keys=True)
idf = h.get("identityfile")
if idf:
    kw["key_filename"] = [os.path.expanduser(p) for p in (idf if isinstance(idf, list) else [idf])]
c.connect(**kw)

sftp = c.open_sftp()
base = "/home/zhangwenda/zfold_work"
files = [
    (f"{base}/out/PSTVd_full.pdb", "PSTVd_full.pdb"),
    (f"{base}/out/PSTVd_full_fast.pdb", "PSTVd_full_fast.pdb"),
    (f"{base}/out/PSTVd_full_ultra.pdb", "PSTVd_full_ultra.pdb"),
    (f"{base}/fold_canonical_success.log", "fold_canonical_success.log"),
    (f"{base}/fold_fast_success.log", "fold_fast_success.log"),
    (f"{base}/fold_ultra_success.log", "fold_ultra_success.log"),
]
for r, l in files:
    try:
        sftp.get(r, os.path.join(DEST, l))
        print("got", l, os.path.getsize(os.path.join(DEST, l)))
    except Exception as e:
        print("SKIP", l, e)
sftp.close()
c.close()

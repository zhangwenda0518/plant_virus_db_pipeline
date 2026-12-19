import paramiko, os

DEST = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\src/tools/rna_structure\data\zfold_pstvd_fullatom"
os.makedirs(DEST, exist_ok=True)

HOST = "202.119.189.246"
USER = "zhangwenda"

# Use the same ssh key/config as `ssh success`. Paramiko can read the local ssh config
# and keys via ~/.ssh; simplest is ProxyCommand-free direct connect with key lookup.
import getpass
from paramiko import SSHConfig

cfg = SSHConfig()
with open(os.path.expanduser("~/.ssh/config"), "r", encoding="utf-8", errors="replace") as f:
    cfg.parse(f)
h = cfg.lookup("success")
print("config hostname:", h.get("hostname"), "user:", h.get("user"), "port:", h.get("port"),
      "identityfile:", h.get("identityfile"))

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
kw = dict(hostname=h.get("hostname", HOST), port=int(h.get("port", 22)),
          username=h.get("user", USER), timeout=25, allow_agent=True, look_for_keys=True)
idf = h.get("identityfile")
if idf:
    kw["key_filename"] = [os.path.expanduser(p) for p in (idf if isinstance(idf, list) else [idf])]
c.connect(**kw)

sftp = c.open_sftp()
files = [
    ("/home/zhangwenda/zfold_work/out/PSTVd_full.pdb", "PSTVd_full.pdb"),
    ("/home/zhangwenda/zfold_work/fold_canonical_success.log", "fold_canonical_success.log"),
]
for r, l in files:
    sftp.get(r, os.path.join(DEST, l))
    print("got", l, os.path.getsize(os.path.join(DEST, l)))
sftp.close()
c.close()

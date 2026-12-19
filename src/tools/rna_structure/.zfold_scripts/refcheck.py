import paramiko, os, sys
import os

DEST = r"D:\桌面\C-host_classify\plant_virus_db_pipeline\src/tools/rna_structure\data\zfold_pstvd_fullatom"
os.makedirs(DEST, exist_ok=True)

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


# ---- gather bond-length sanity + PDB inventory from AutoDL reference model ----
run("""
python3 - <<'PY'
import numpy as np
def atoms(p):
    out=[]
    for line in open(p):
        if line.startswith('ATOM'):
            out.append((line[12:16].strip(), line[17:20].strip(),
                        int(line[22:26]), line[26], np.array([float(line[30:38]),float(line[38:46]),float(line[46:54])])))
    return out
for p in ["/root/autodl-tmp/zfold_pstvd/run/temp_fold/model_1.pdb"]:
    A=atoms(p)
    print(p, "atoms:", len(A), "res:", len(set((a[2],a[3]) for a in A)))
    # consecutive P-P distance stats (backbone continuity)
    P=[a[4] for a in A if a[0]=='P']
    d=[np.linalg.norm(P[i+1]-P[i]) for i in range(len(P)-1)]
    print("P-P consecutive: n=%d mean=%.2f sd=%.2f min=%.2f max=%.2f" % (len(d), np.mean(d), np.std(d), min(d), max(d)))
PY
""", "AutoDL reference bond geometry")
c.close()

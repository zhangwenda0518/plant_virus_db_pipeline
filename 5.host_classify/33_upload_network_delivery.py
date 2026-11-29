"""Upload only the new audited delivery and validate its manifest on the server."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import paramiko

HERE = Path(__file__).resolve().parent
archive = HERE / "network_corrected_20261108.zip"
base = "/home/zhangwenda/plant_virus_db/1.virus-host_db/C-host_classify"
remote_archive = base + "/" + archive.name
checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect("202.119.189.246", username="zhangwenda", password=os.environ["SSH_PASSWORD"],
               look_for_keys=False, allow_agent=False, timeout=25)
try:
    sftp = client.open_sftp()
    progress = [0]
    def callback(sent, total):
        current = int(sent * 4 / total)
        if current > progress[0]:
            progress[0] = current
            print(f"Uploaded {int(100 * sent / total)}%", flush=True)
    sftp.put(str(archive), remote_archive + ".uploading", callback=callback)
    sftp.posix_rename(remote_archive + ".uploading", remote_archive)
    sftp.close()
    remote = r'''
import csv,hashlib,json,sys,zipfile
from datetime import datetime
from pathlib import Path
base=Path(sys.argv[1]).resolve()
archive=base/"network_corrected_20261108.zip"
expected=sys.argv[2]
assert hashlib.sha256(archive.read_bytes()).hexdigest()==expected,"Archive checksum mismatch"
target=base/"network_corrected_20261108"
assert target.parent.resolve()==base
if target.exists():
    assert target.resolve().parent==base and target.name=="network_corrected_20261108"
    target.rename(base/("network_corrected_20261108.previous_"+datetime.now().strftime("%Y%m%d_%H%M%S")))
with zipfile.ZipFile(archive) as z:
    for member in z.infolist():
        path=(base/member.filename).resolve()
        assert path.is_relative_to(target),"Unexpected archive target"
    z.extractall(base)
with (target/"manifest_sha256.tsv").open(encoding="utf-8",newline="") as f:
    rows=list(csv.DictReader(f,delimiter="\t"))
for row in rows:
    path=target/row["path"]
    assert path.is_file(),row["path"]
    assert path.stat().st_size==int(row["bytes"]),row["path"]
    assert hashlib.sha256(path.read_bytes()).hexdigest()==row["sha256"],row["path"]
validation=json.loads((target/"independent_validation.json").read_text(encoding="utf-8"))
assert validation["failed"]==0
print(json.dumps(dict(server_directory=str(target),validated_files=len(rows),
    independent_checks=validation["passed"],zip_sha256=expected),ensure_ascii=False))
'''
    stdin, stdout, stderr = client.exec_command("python3 - " + shlex.quote(base) + " " +
        shlex.quote(checksum), timeout=240)
    stdin.write(remote)
    stdin.channel.shutdown_write()
    text = stdout.read().decode("utf-8")
    error = stderr.read().decode("utf-8")
    if stdout.channel.recv_exit_status():
        raise RuntimeError(error)
    result = json.loads(text)
    (HERE / "network_corrected_20261108_server_receipt.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
finally:
    client.close()

"""deploy_gapfill_to_prod.py

Push the literature gap-fill results to the production site.

The site is served from /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site on 39.106.101.94, and
this box has no SSH alias for it — the deploy path used elsewhere in this repo is paramiko with
root and a password from the ECS_ROOT_PWD environment variable, which is how this script works
too. The password is never written to disk.

What gets sent:
    the JSON the pages read (gallery, photo index, symptom table, coverage, search index)
    the thumbnails the gallery grid loads

What does not, by default:
    the 436 MB of full-size figures. The gallery grid only needs thumbnails, and the box runs
    39 services on 3.5 GB of RAM; pass --with-images when the originals are actually needed.

Every remote file is backed up with a .bak_<stamp> suffix and every upload is md5-verified against
the local copy.

Usage:
    python deploy_gapfill_to_prod.py --check
    python deploy_gapfill_to_prod.py --deploy
    python deploy_gapfill_to_prod.py --deploy --with-images
"""

from __future__ import annotations

import argparse
import hashlib
import os
import posixpath
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
HOST = "39.106.101.94"
USER = "root"
PORT = 22
REMOTE_DATA = "/opt/plant_virus_db/plant_virus_db_pipeline/data/site"

JSON_FILES = [
    "unified_gallery.json",
    "photo_index.json",
    "symptom_table.json",
    "coverage_summary.json",
    "coverage_matrix.json",
    "global_search_index.json",
    "site_stats.json",
    "lit_gapfill_gallery.json",
]


def md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="connect and report remote state only")
    ap.add_argument("--deploy", action="store_true")
    ap.add_argument("--with-images", action="store_true",
                    help="also upload data/site/lit_gapfill_images (436 MB)")
    args = ap.parse_args()

    pwd = os.environ.get("ECS_ROOT_PWD", "")
    if not pwd:
        print("ECS_ROOT_PWD is not set.")
        print("The password was removed from source on 2026-10-03; export it before running, e.g.")
        print("  $env:ECS_ROOT_PWD = '<root password>'   (PowerShell, current session only)")
        return

    try:
        import paramiko
    except ImportError:
        print("paramiko not installed: pip install paramiko")
        return

    files: list[tuple[Path, str]] = []
    for name in JSON_FILES:
        p = DATA / name
        if p.exists():
            files.append((p, posixpath.join(REMOTE_DATA, name)))
    thumbs = DATA / "lit_gapfill_thumbs"
    if thumbs.exists():
        for f in sorted(thumbs.iterdir()):
            if f.is_file():
                files.append((f, posixpath.join(REMOTE_DATA, "lit_gapfill_thumbs", f.name)))
    if args.with_images:
        imgs = DATA / "lit_gapfill_images"
        if imgs.exists():
            for f in sorted(imgs.iterdir()):
                if f.is_file():
                    files.append((f, posixpath.join(REMOTE_DATA, "lit_gapfill_images", f.name)))

    total = sum(p.stat().st_size for p, _ in files)
    print(f"local files to send : {len(files)}  ({total / 1024 ** 2:.1f} MB)")
    for p, r in files[:6]:
        print(f"  {p.name:34s} -> {r}")
    if len(files) > 6:
        print(f"  ... and {len(files) - 6} more")

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    print(f"\nconnecting {USER}@{HOST}:{PORT} ...")
    client.connect(HOST, port=PORT, username=USER, password=pwd, timeout=30)
    print("connected")

    def run(cmd: str) -> str:
        _in, out, err = client.exec_command(cmd, timeout=120)
        return out.read().decode("utf-8", "replace") + err.read().decode("utf-8", "replace")

    for label, name in (("gallery", "unified_gallery.json"), ("symptom", "symptom_table.json"),
                        ("coverage", "coverage_summary.json")):
        print(f"remote {label:8s}: {run(f'ls -la {REMOTE_DATA}/{name} 2>/dev/null | head -1').strip() or 'missing'}")

    if args.check:
        client.close()
        print("\ncheck only; nothing uploaded")
        return

    if not args.deploy:
        client.close()
        print("\ndry run; add --deploy to upload")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    sftp = client.open_sftp()
    run(f"mkdir -p {REMOTE_DATA}/lit_gapfill_thumbs")
    if args.with_images:
        run(f"mkdir -p {REMOTE_DATA}/lit_gapfill_images")

    sent = failed = 0
    for local, remote in files:
        try:
            if run(f"test -f {remote} && echo yes").strip() == "yes":
                run(f"cp -p {remote} {remote}.bak_{stamp}")
            sftp.put(str(local), remote)
            remote_md5 = run(f"md5sum {remote}").split()[0]
            if remote_md5 == md5(local):
                sent += 1
            else:
                failed += 1
                print(f"  MD5 MISMATCH {local.name}")
            if sent % 50 == 0:
                print(f"  {sent} verified ...")
        except Exception as exc:
            failed += 1
            print(f"  FAILED {local.name}: {exc}")

    sftp.close()
    client.close()
    print(f"\nuploaded and verified : {sent}")
    print(f"failed                : {failed}")
    print(f"remote backups suffix : .bak_{stamp}")
    print("\nnext: restart the service that serves /photos and the dashboard if it caches data")


if __name__ == "__main__":
    main()

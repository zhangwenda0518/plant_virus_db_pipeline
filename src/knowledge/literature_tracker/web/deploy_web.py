#!/usr/bin/env python3
"""Deploy web files + updated Python scripts to server 39.106.101.94."""
import paramiko, os, sys

HOST = "39.106.101.94"
PORT = 22
USER = "root"
REMOTE_DIR = "/opt/plant_virus_db/plant_virus_db_pipeline/src/knowledge/literature_tracker"
REMOTE_WEB = f"{REMOTE_DIR}/web"

# Files to sync: local relative path (from this script's dir) -> remote dir
FILES = [
    ("index.html", REMOTE_WEB),
    ("app.js", REMOTE_WEB),
    # Python files in parent dir
    ("../digest.py", REMOTE_DIR),
    ("../build_data.py", REMOTE_DIR),
    ("../summarize_papers.py", REMOTE_DIR),
    ("../config.py", REMOTE_DIR),
    ("../pipeline.py", REMOTE_DIR),
    ("../update_cron.sh", REMOTE_DIR),
]

def deploy():
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    # Try key-based auth first, then password
    try:
        ssh.connect(HOST, port=PORT, username=USER, timeout=10)
    except paramiko.AuthenticationException:
        import getpass
        pw = getpass.getpass(f"Password for {USER}@{HOST}: ")
        ssh.connect(HOST, port=PORT, username=USER, password=pw, timeout=10)

    sftp = ssh.open_sftp()
    local_base = os.path.dirname(os.path.abspath(__file__))

    for local_rel, remote_dir in FILES:
        local_path = os.path.normpath(os.path.join(local_base, local_rel))
        if not os.path.exists(local_path):
            print(f"  SKIP (not found): {local_rel}")
            continue
        remote_path = f"{remote_dir}/{os.path.basename(local_rel)}"
        try:
            sftp.put(local_path, remote_path)
            print(f"  OK  {local_rel} -> {remote_path}")
        except Exception as e:
            print(f"  FAIL {local_rel}: {e}")

    sftp.close()

    # 2026-09-22 移除：原先还往 src/web/site/literature 同步 index.html + app.js。
    # 该路径被 nginx `location /literature/`(proxy_pass :5003) 完全遮蔽，同步到那里
    # 对站点**零效果**；且只同步了 2 个文件（缺 styles.css 与 data/），反而让
    # 历史别名 /reference/literature/ 变成「页面能开、数据 404」的坏页面。
    # src/web/site/literature/ 整份是 src/knowledge/literature_tracker/web/ 的陈旧重复副本
    # （data/ 863 文件中 862 个逐字节相同），已于同日归档，
    # 详见 archive/_pending_delete_20260922/MANIFEST.tsv 的 literature_stale_static_copy 行。
    # 线上唯一入口是 Flask 5003 提供的 /literature/，本脚本只维护 src/knowledge/literature_tracker/web/。

    # Restart web server (if systemd service exists)
    stdin, stdout, stderr = ssh.exec_command("systemctl is-active literature-web 2>/dev/null && systemctl restart literature-web && echo 'restarted' || echo 'no service'")
    out = stdout.read().decode().strip()
    print(f"\n  Web server: {out}")

    ssh.close()
    print("\nDeploy complete.")

if __name__ == "__main__":
    deploy()

# -*- coding: utf-8 -*-
"""新实例（4 卡 64 核）：上传 FetchContent 离线包 → 离线编译 AF3 → 验证 import。"""
import os

import paramiko

FC = r"D:/桌面/C-host_classify/plant_virus_db_pipeline/oneoff_scripts/pv_proteome/_fcdeps"

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("ksai.scnet.cn", port=10167, username="root", password=os.environ["PVDB_SSH_PASSWORD"],
          timeout=25, banner_timeout=30, look_for_keys=False, allow_agent=False)
c.exec_command("mkdir -p /root/pv/fc")[1].channel.recv_exit_status()
sftp = c.open_sftp()
for f in os.listdir(FC):
    if f.endswith(".tar.gz"):
        sftp.put(os.path.join(FC, f), f"/root/pv/fc/{f}")
        print("put", f)
# 解压并统一目录名
CMD = r"""
cd /root/pv/fc
for t in *.tar.gz; do tar xzf $t; done
rm -f *.tar.gz
# 解压出的目录名带 commit 后缀，重命名为稳定名
[ -d abseil-cpp ] || mv abseil-cpp-* abseil-cpp 2>/dev/null
[ -d pybind11 ] || mv pybind11-* pybind11 2>/dev/null
[ -d pybind11_abseil ] || mv pybind11_abseil-* pybind11_abseil 2>/dev/null
[ -d libcifpp ] || mv libcifpp-* libcifpp 2>/dev/null
[ -d dssp ] || mv dssp-* dssp 2>/dev/null
ls -d */
"""
_, o, _ = c.exec_command(CMD, timeout=180)
print(o.read().decode(errors="replace"))
sftp.close(); c.close()
print("fc deps staged")

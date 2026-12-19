# -*- coding: utf-8 -*-
"""注入 pyproject.toml 的 cmake.define（离线 FetchContent 供给）并重编 AF3。"""
import paramiko
import os

PATCH = (
    "p = '/root/private_data/apprepo/model/20261006171803/alphafold3/alphafold3/pyproject.toml'\n"
    "src = open(p).read()\n"
    "if 'FETCHCONTENT_SOURCE_DIR_ABSEIL_CPP' not in src:\n"
    "    src += chr(10) + '[tool.scikit-build.cmake.define]' + chr(10)\n"
    "    src += 'FETCHCONTENT_SOURCE_DIR_ABSEIL_CPP = ' + chr(34) + '/root/pv/fc/abseil-cpp' + chr(34) + chr(10)\n"
    "    src += 'FETCHCONTENT_SOURCE_DIR_PYBIND11 = ' + chr(34) + '/root/pv/fc/pybind11' + chr(34) + chr(10)\n"
    "    src += 'FETCHCONTENT_SOURCE_DIR_PYBIND11_ABSEIL = ' + chr(34) + '/root/pv/fc/pybind11_abseil' + chr(34) + chr(10)\n"
    "    src += 'FETCHCONTENT_SOURCE_DIR_CIFPP = ' + chr(34) + '/root/pv/fc/libcifpp' + chr(34) + chr(10)\n"
    "    src += 'FETCHCONTENT_SOURCE_DIR_DSSP = ' + chr(34) + '/root/pv/fc/dssp' + chr(34) + chr(10)\n"
    "    open(p, 'w').write(src)\n"
    "print('patched')\n"
    "print([l for l in src.splitlines() if 'FETCHCONTENT' in l][:5])\n"
)

CMD = (
    "export PATH=/opt/conda/bin:/usr/local/cuda/bin:$PATH\n"
    "export LD_LIBRARY_PATH=/usr/local/cuda/lib64:$LD_LIBRARY_PATH\n"
    "/opt/conda/bin/python3 /root/pv/patch_pyproject.py\n"
    "AF3SRC=/root/private_data/apprepo/model/20261006171803/alphafold3/alphafold3\n"
    "cd $AF3SRC\n"
    "pip install --no-build-isolation --no-deps . > /root/pv/af3build5.log 2>&1\n"
    "echo rc=$?\n"
    "grep -icE 'FETCHCONTENT_SOURCE_DIR' /root/pv/af3build5.log\n"
    "grep -iE 'error|Successfully installed alphafold3' /root/pv/af3build5.log | tail -5\n"
    "python -c \"import alphafold3; print('alphafold3 import OK:', alphafold3.__file__)\" 2>&1 | tail -1\n"
)

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("ksai.scnet.cn", port=10167, username="root", password=os.environ["PVDB_SSH_PASSWORD"],
          timeout=25, banner_timeout=30, look_for_keys=False, allow_agent=False)
sftp = c.open_sftp()
with sftp.open("/root/pv/patch_pyproject.py", "w") as f:
    f.write(PATCH)
sftp.close()
_, o, e = c.exec_command(CMD, timeout=3600)
print(o.read().decode(errors="replace"))
err = e.read().decode(errors="replace").strip()
if err: print("STDERR:", err[-200:])
c.close()

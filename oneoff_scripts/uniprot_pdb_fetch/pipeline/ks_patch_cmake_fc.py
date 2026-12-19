# -*- coding: utf-8 -*-
"""在 AF3 源码 CMakeLists 开头注入 FetchContent 本地供给路径（set 普通变量覆盖 FetchContent 默认行为）。"""
import paramiko
import os

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("ksai.scnet.cn", port=50368, username="root", password=os.environ["PVDB_SSH_PASSWORD"],
          timeout=25, banner_timeout=30, look_for_keys=False, allow_agent=False)

PATCH = r"""
AF3SRC=/root/private_data/apprepo/model/20261006171803/alphafold3/alphafold3
CMK=$AF3SRC/CMakeLists.txt
python3 - <<'PYEOF'
p = '/root/private_data/apprepo/model/20261006171803/alphafold3/alphafold3/CMakeLists.txt'
src = open(p).read()
marker = 'include(FetchContent)'
if 'FETCHCONTENT_SOURCE_DIR_LIBMCFP' not in src:
    inject = (
        '# Offline FetchContent supply (injected)\n'
        'set(FETCHCONTENT_SOURCE_DIR_LIBMCFP /root/pv/fc/libmcfp)\n'
        'set(FETCHCONTENT_SOURCE_DIR_PYBIND11 /root/pv/fc/pybind11)\n'
        'set(FETCHCONTENT_SOURCE_DIR_ABSEIL-CPP /root/pv/fc/abseil-cpp)\n'
        'set(FETCHCONTENT_SOURCE_DIR_PYBIND11_ABSEIL /root/pv/fc/pybind11_abseil)\n'
        'set(FETCHCONTENT_SOURCE_DIR_CIFPP /root/pv/fc/libcifpp)\n'
        'set(FETCHCONTENT_SOURCE_DIR_DSSP /root/pv/fc/dssp)\n'
        'set(FETCHCONTENT_SOURCE_DIR_MY-EIGEN3 /root/pv/fc/my-eigen3)\n'
    )
    # 在 include(FetchContent) 之后插入
    idx = src.index(marker) + len(marker)
    src = src[:idx] + '\n' + inject + src[idx:]
    open(p, 'w').write(src)
    print('injected OK')
else:
    print('already injected')
PYEOF
"""
_, o, e = c.exec_command(PATCH, timeout=60)
print(o.read().decode(errors="replace"))
c.close()

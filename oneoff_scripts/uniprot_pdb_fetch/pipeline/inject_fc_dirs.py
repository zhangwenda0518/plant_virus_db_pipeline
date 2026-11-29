p = '/root/private_data/apprepo/model/20261006171803/alphafold3/alphafold3/CMakeLists.txt'
src = open(p).read()
if 'FETCHCONTENT_SOURCE_DIR_LIBMCFP' not in src:
    marker = 'include(FetchContent)'
    inject = (
        '\n# Offline FetchContent supply (injected)\n'
        'set(FETCHCONTENT_SOURCE_DIR_LIBMCFP /root/pv/fc/libmcfp)\n'
        'set(FETCHCONTENT_SOURCE_DIR_PYBIND11 /root/pv/fc/pybind11)\n'
        'set(FETCHCONTENT_SOURCE_DIR_ABSEIL-CPP /root/pv/fc/abseil-cpp)\n'
        'set(FETCHCONTENT_SOURCE_DIR_PYBIND11_ABSEIL /root/pv/fc/pybind11_abseil)\n'
        'set(FETCHCONTENT_SOURCE_DIR_CIFPP /root/pv/fc/libcifpp)\n'
        'set(FETCHCONTENT_SOURCE_DIR_DSSP /root/pv/fc/dssp)\n'
        'set(FETCHCONTENT_SOURCE_DIR_MY-EIGEN3 /root/pv/fc/my-eigen3)\n'
    )
    idx = src.index(marker) + len(marker)
    src = src[:idx] + inject + src[idx:]
    open(p, 'w').write(src)
    print('injected OK')
else:
    print('already injected')

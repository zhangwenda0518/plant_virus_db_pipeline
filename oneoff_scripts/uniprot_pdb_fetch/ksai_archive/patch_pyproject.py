p = '/root/private_data/apprepo/model/20261006171803/alphafold3/alphafold3/pyproject.toml'
src = open(p).read()
if 'FETCHCONTENT_SOURCE_DIR_ABSEIL_CPP' not in src:
    src += chr(10) + '[tool.scikit-build.cmake.define]' + chr(10)
    src += 'FETCHCONTENT_SOURCE_DIR_ABSEIL_CPP = ' + chr(34) + '/root/pv/fc/abseil-cpp' + chr(34) + chr(10)
    src += 'FETCHCONTENT_SOURCE_DIR_PYBIND11 = ' + chr(34) + '/root/pv/fc/pybind11' + chr(34) + chr(10)
    src += 'FETCHCONTENT_SOURCE_DIR_PYBIND11_ABSEIL = ' + chr(34) + '/root/pv/fc/pybind11_abseil' + chr(34) + chr(10)
    src += 'FETCHCONTENT_SOURCE_DIR_CIFPP = ' + chr(34) + '/root/pv/fc/libcifpp' + chr(34) + chr(10)
    src += 'FETCHCONTENT_SOURCE_DIR_DSSP = ' + chr(34) + '/root/pv/fc/dssp' + chr(34) + chr(10)
    open(p, 'w').write(src)
print('patched')
print([l for l in src.splitlines() if 'FETCHCONTENT' in l][:5])

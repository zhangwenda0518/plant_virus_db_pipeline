#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
PY=/root/miniconda3/bin/python
echo "=== structRFM modules ==="
$PY -c "
import structRFM, pkgutil, os
p = os.path.dirname(structRFM.__file__)
print('pkg dir:', p)
for m in pkgutil.iter_modules([p]): print(' ', m.name)
"
echo "=== infer API ==="
$PY -c "
from structRFM import infer
import inspect
obj = getattr(infer, 'structRFM_infer')
print('init:', inspect.signature(obj.__init__))
for n in ('extract_feature','predict_ss','muses','fold'):
    f = getattr(obj, n, None)
    if f: print(' .', n, inspect.signature(f))
"
echo "=== BPfold CLI ==="
($PY -m bpfold -h 2>&1 || bpfold -h 2>&1) | head -6
echo "=== bioconda viennarna ==="
/root/miniconda3/bin/conda install -y -c bioconda viennarna 2>&1 | tail -2
RNAfold --version 2>&1 | head -1

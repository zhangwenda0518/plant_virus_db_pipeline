import sys, os, shutil, re
sys.path.insert(0, '.')
sys.stdout.reconfigure(encoding='utf-8')
import i18n_fix as F
from i18n_vocab import VOCAB
F.VOCAB, _ = F.build_vocab_variants(VOCAB)
os.makedirs(r'D:\桌面\C-host_classify\plant_virus_db_pipeline\_tmp_staging', exist_ok=True)
q = r'D:\桌面\C-host_classify\plant_virus_db_pipeline\_tmp_staging\cov2.html'
shutil.copy(r'D:\桌面\C-host_classify\plant_virus_db_pipeline\docs\coverage\index.html', q)
t = open(q, encoding='utf-8').read()
parts = F.PROT.split(t)
print('segments:', len(parts))
for k, seg in enumerate(parts):
    if 'Any coverage' in seg:
        i = seg.find('Any coverage')
        print('seg', k, 'len', len(seg), repr(seg[i-90:i+40]))

seg = [s for s in parts if 'Any coverage' in s][0]
def show(m):
    print('FIXSEG sees:', repr(m.group(0)[:70]))
    return m.group(0)
out = F.TAG.sub(show, seg)
print('done')

import sys
sys.path.insert(0, r'D:\桌面\C-host_classify\plant_virus_db_pipeline\8.plant-insect')
import importlib.util
spec = importlib.util.spec_from_file_location("bvd", r'D:\桌面\C-host_classify\plant_virus_db_pipeline\8.plant-insect\build_vector_db.py')
bvd = importlib.util.module_from_spec(spec); spec.loader.exec_module(bvd)
from pathlib import Path
here = Path(r'D:\桌面\C-host_classify\plant_virus_db_pipeline\8.plant-insect')
canon = bvd.load_name_map(here.parent/'docs'/'data'/'name_mapping.tsv')
viruses = bvd.load_vh(here/'virus_vector_host.tsv', canon)
wur = bvd.load_wur(here/'wur_virus_full.tsv')
idx = bvd.build_vh_index(viruses, canon)
review = bvd.match_wur(wur, viruses, idx, canon)
for n in ['Tomato spotted wilt virus']:
    print('card exists:', n in viruses, '| ictv:', viruses.get(n,{}).get('ictv_name'))
print('idx lookups:', idx.get('tomato spotted wilt virus'), '|', idx.get('orthotospovirus tomatomaculae'))

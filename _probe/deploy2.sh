#!/bin/bash
set -e
cd /opt/plant_virus_db/plant_virus_db_pipeline
tar xzf /root/deploy2.tgz
echo "--- files:"
ls -l docs/data/web_symptom | head -3
ls docs/data/pdf_symptom | wc -l
echo "--- stats:"
python3 - <<'PY'
import json
d = json.load(open('docs/data/platform_stats.json'))
s = d['stats']
print('photos', s['symptom_photos'], 'species', s['species'], 'triplets', s['vector_triplets'])
g = json.load(open('docs/data/unified_gallery.json'))
print('gallery rows', len(g), 'viruses', len({(r.get('virus') or '').lower() for r in g}))
PY
echo "--- web:"
curl -s -o /dev/null -w "photos.html %{http_code} %{size_download}\n" http://127.0.0.1/photos/
curl -s http://127.0.0.1/data/platform_stats.json | head -c 200
echo
curl -s -o /dev/null -w "web_symptom img %{http_code} %{size_download}\n" "http://127.0.0.1/photos/data/web_symptom/web_barley_yellow_dwarf_virus_55db0381beb4.jpg"

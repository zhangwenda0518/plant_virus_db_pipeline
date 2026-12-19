#!/usr/bin/env bash
set -u
OUT="_upstream/vwc"
BASE="https://api.github.com/repos/Niema-Lab/ViralWasm-Consensus/contents"
FILES=".eslintrc.cjs LICENSE README.md index.html package.json package-lock.json vite.config.js run_website.py src/App.jsx src/App.scss src/constants.js src/index.css src/main.jsx public/coi-serviceworker.js public/robots.txt public/data/REFS.json public/tools/aioli.js public/tools/minimap2/minimap2.js public/tools/minimap2/minimap2.wasm public/tools/minimap2/minimap2.data public/tools/minimap2/minimap2-simd.js public/tools/minimap2/minimap2-simd.wasm public/tools/minimap2/minimap2-simd.data public/tools/fastp/fastp.js public/tools/fastp/fastp.wasm public/tools/fastp/fastp.data public/tools/viral_consensus/viral_consensus.js public/tools/viral_consensus/viral_consensus.wasm"
fail=0
for f in $FILES; do
  dest="$OUT/$f"
  mkdir -p "$(dirname "$dest")"
  if ! curl -sL --max-time 90 --retry 2 "$BASE/$f?ref=master" -o _tmp.json; then
    echo "FAIL net $f"; fail=$((fail+1)); continue
  fi
  if ! python -I -c "
import json,base64,sys
d=json.load(open('_tmp.json',encoding='utf-8'))
c=d.get('content')
if not c: sys.exit('no content')
open(sys.argv[1],'wb').write(base64.b64decode(c))
" "$dest"; then
    echo "FAIL decode $f"; fail=$((fail+1)); continue
  fi
  echo "ok $f $(stat -c %s "$dest")"
done
rm -f _tmp.json
echo "failures=$fail"

#!/bin/bash
# Resumable hf-mirror fetch into a plain model dir (hf_hub streaming stalled).
# usage: eval_bge_download_model.sh <tag> <repo_id>
set -u
tag="$1"; repo="$2"
base="https://hf-mirror.com"
dir="$HOME/pvrag_baselines/models/$tag"
mkdir -p "$dir"

url_size() {
  curl -sIL --max-time 30 "$base/$repo/resolve/main/$1" \
    | awk 'tolower($1)=="content-length:"{v=$2} END{print v+0}'
}

fetch() {
  f="$1"; out="$dir/$f"
  mkdir -p "$(dirname "$out")"
  exp=$(url_size "$f")
  loc=$(stat -c%s "$out" 2>/dev/null || echo 0)
  if [ "$exp" -gt 0 ] && [ "$loc" -eq "$exp" ]; then
    echo "[$tag] skip $f ($loc bytes)" >&2
    return 0
  fi
  for i in $(seq 1 60); do
    exp=$(url_size "$f")
    loc=$(stat -c%s "$out" 2>/dev/null || echo 0)
    if [ "$exp" -gt 0 ] && [ "$loc" -eq "$exp" ]; then
      echo "[$tag] ok $f ($loc bytes)" >&2
      return 0
    fi
    if [ "$exp" -gt 0 ] && [ "$loc" -gt "$exp" ]; then
      echo "[$tag] oversize $f ($loc > $exp), restart" >&2
      rm -f "$out"
    fi
    echo "[$tag] fetch($i) $f local=$loc exp=$exp" >&2
    if curl -sSL --fail --retry 3 --retry-delay 2 --connect-timeout 20 \
         --speed-time 30 --speed-limit 200000 -C - -o "$out" \
         "$base/$repo/resolve/main/$f"; then
      continue
    fi
    echo "[$tag] curl failed on $f, restarting file" >&2
    rm -f "$out"
    sleep 2
  done
  echo "[$tag] FAILED $f" >&2
  return 1
}

if [ "$tag" = "bge-m3" ]; then
  files="config.json modules.json sentence_bert_config.json config_sentence_transformers.json \
tokenizer.json tokenizer_config.json special_tokens_map.json sentencepiece.bpe.model \
1_Pooling/config.json pytorch_model.bin"
else
  files="config.json tokenizer.json tokenizer_config.json special_tokens_map.json \
sentencepiece.bpe.model model.safetensors"
fi

for f in $files; do
  fetch "$f" || exit 1
done
echo "[$tag] ALL DONE" >&2
ls -la "$dir" >&2

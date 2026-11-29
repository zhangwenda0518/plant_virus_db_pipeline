#!/bin/bash
# Fetch a BAAI model from ModelScope into $MODEL_ROOT/<tag> (local fast disk).
# usage: MODEL_ROOT=/tmp/pvrag_models eval_bge_fetch_modelscope.sh <tag> <repo_id>
set -u
tag="$1"; repo="$2"
root="${MODEL_ROOT:-$HOME/pvrag_baselines/models}"
base="https://modelscope.cn/models"
dir="$root/$tag"
mkdir -p "$dir"

url_size() {
  curl -sIL --max-time 30 "$base/$repo/resolve/master/$1" \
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
  for i in $(seq 1 30); do
    exp=$(url_size "$f")
    loc=$(stat -c%s "$out" 2>/dev/null || echo 0)
    if [ "$exp" -gt 0 ] && [ "$loc" -eq "$exp" ]; then
      echo "[$tag] ok $f ($loc bytes)" >&2
      return 0
    fi
    echo "[$tag] fetch($i) $f local=$loc exp=$exp" >&2
    if curl -sSL --fail --retry 3 --retry-delay 2 --connect-timeout 20 \
         --speed-time 30 --speed-limit 500000 -C - -o "$out" \
         "$base/$repo/resolve/master/$f"; then
      if [ "$exp" -eq 0 ]; then
        echo "[$tag] ok $f ($(stat -c%s "$out" 2>/dev/null) bytes, no CL)" >&2
        return 0
      fi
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
pytorch_model.bin"
else
  files="config.json tokenizer.json tokenizer_config.json special_tokens_map.json \
sentencepiece.bpe.model model.safetensors"
fi

for f in $files; do
  fetch "$f" || exit 1
done
echo "[$tag] ALL DONE" >&2
ls -la "$dir" >&2

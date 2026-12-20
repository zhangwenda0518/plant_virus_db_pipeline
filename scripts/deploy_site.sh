#!/usr/bin/env bash
# scripts/deploy_site.sh - deploy docs files listed in a manifest to production.
# Backup -> push (tar over ssh) -> regenerate pre-compressed variants ->
# verify compressed consistency + manifest -> per-file md5 readback verify.
# Usage: bash scripts/deploy_site.sh <manifest.txt>   (one src/web/site/ relative path per line)
set -euo pipefail
HOST="${PVDB_SSH_HOST:-root@39.106.101.94}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DOCS="$REPO/src/web/site"
MANIFEST="$1"
if [ ! -f "$MANIFEST" ]; then echo "manifest missing: $MANIFEST"; exit 1; fi
# 0) local preflight: manifest-static.json must match docs files before deploy.
if [ "${PVDB_SKIP_STATIC_CHECK:-0}" != "1" ] && [ -f "$DOCS/manifest-static.json" ]; then
  if command -v python >/dev/null 2>&1; then PY=python; else PY=python3; fi
  if [ -f "$REPO/scripts/verify_static_assets.py" ]; then
    "$PY" "$REPO/scripts/verify_static_assets.py" --docs "$DOCS" --no-html || {
      echo "[FAIL] static manifest check failed; run scripts/build_static_manifest.py and commit src/web/site/manifest-static.json"; exit 1; }
  fi
fi
REMOTE_SITE=$(ssh "$HOST" 'cd /opt/plant_virus_db/plant_virus_db_pipeline || exit 1
  for site in src/web/site docs; do
    if [ -f "$site/index.html" ]; then echo "$site"; exit 0; fi
  done
  exit 1')
case "$REMOTE_SITE" in
  src/web/site|docs) ;;
  *) echo "[FAIL] unknown remote site"; exit 1 ;;
esac
STAMP=$(date +%Y%m%d_%H%M%S)
# 1) server-side backup of files that already exist (ignore the not-yet-existing ones)
tar -czf _deploy_push.tar.gz -C "$DOCS" -T "$MANIFEST"
scp -q "$MANIFEST" "$HOST:/tmp/pvdb_manifest.txt" || { echo "manifest upload failed"; exit 1; }
scp -q _deploy_push.tar.gz "$HOST:/tmp/pvdb_deploy.tar.gz"
ssh "$HOST" bash -s "$STAMP" "$REMOTE_SITE" <<'REMOTE'
set -eu
STAMP="$1"
cd "/opt/plant_virus_db/plant_virus_db_pipeline/$2"
while IFS= read -r f || [ -n "$f" ]; do
  if [ -f "$f" ]; then echo "$f"; fi
done < /tmp/pvdb_manifest.txt > /tmp/pvdb_manifest_existing.txt
tar -czf "/opt/backups/manifest_backup_$STAMP.tar.gz" -T /tmp/pvdb_manifest_existing.txt
REMOTE
echo "[backup] manifest_backup_$STAMP.tar.gz"
# 2) push
ssh "$HOST" "cd /opt/plant_virus_db/plant_virus_db_pipeline/$REMOTE_SITE && tar -xzf /tmp/pvdb_deploy.tar.gz"
echo "[push] $(wc -l < "$MANIFEST") files"
# 2b) regenerate nginx pre-compressed variants. gzip_static is preferred over the
# source file, so a stale .gz silently serves old data to browsers that send
# Accept-Encoding: gzip (all of them) even after the .json itself is updated.
ssh "$HOST" bash -s "$REMOTE_SITE" <<'REMOTE'
set -eu
cd "/opt/plant_virus_db/plant_virus_db_pipeline/$1"
while IFS= read -r f || [ -n "$f" ]; do
  [ -f "$f" ] || continue
  case "$f" in
    *.json|*.js|*.mjs|*.css|*.htm|*.html|*.svg|*.xml|*.txt|*.tsv)
      gzip -9 -c "$f" > "$f.gz.tmp"; mv "$f.gz.tmp" "$f.gz"
      if command -v brotli >/dev/null 2>&1; then
        brotli -q 11 -c "$f" > "$f.br.tmp"; mv "$f.br.tmp" "$f.br"
      fi
      ;;
  esac
done < /tmp/pvdb_manifest.txt
REMOTE
echo "[compress] gzip/brotli variants regenerated"
# 2c) verify pre-compressed variants decode back to the exact source bytes.
ssh "$HOST" bash -s "$REMOTE_SITE" <<'REMOTE'
set -eu
cd "/opt/plant_virus_db/plant_virus_db_pipeline/$1"
python3 - <<'PY'
import gzip, hashlib, os, shutil, subprocess, sys
from pathlib import Path
exts = {".html", ".htm", ".js", ".mjs", ".css", ".json", ".svg", ".xml", ".txt", ".tsv"}
errors = []
checked = 0
for raw in Path("/tmp/pvdb_manifest.txt").read_text(encoding="utf-8").splitlines():
    f = raw.strip()
    if not f or not Path(f).is_file() or Path(f).suffix.lower() not in exts:
        continue
    p = Path(f)
    src = p.read_bytes()
    want = hashlib.sha256(src).hexdigest()
    gz = p.with_name(p.name + ".gz")
    if not gz.is_file():
        errors.append("missing gzip: " + f)
    else:
        try:
            if hashlib.sha256(gzip.decompress(gz.read_bytes())).hexdigest() != want:
                errors.append("stale gzip: " + f)
            else:
                checked += 1
        except Exception as exc:
            errors.append("bad gzip: %s (%s)" % (f, exc))
    br = p.with_name(p.name + ".br")
    if br.is_file():
        raw_br = None
        try:
            import brotli  # type: ignore
            raw_br = brotli.decompress(br.read_bytes())
        except Exception:
            exe = shutil.which("brotli")
            if exe:
                proc = subprocess.run([exe, "-d", "-c"], input=br.read_bytes(), capture_output=True)
                if proc.returncode == 0:
                    raw_br = proc.stdout
        if raw_br is None:
            errors.append("cannot decode brotli: " + f)
        elif hashlib.sha256(raw_br).hexdigest() != want:
            errors.append("stale brotli: " + f)
        else:
            checked += 1
if errors:
    for e in errors[:40]:
        print("[FAIL compress] " + e, file=sys.stderr)
    sys.exit(1)
print("[verify compress] %d variants decode to source sha256" % checked)
PY
REMOTE
# 2d) rebuild and verify the production static manifest when the scripts are present.
ssh "$HOST" bash -s "$REMOTE_SITE" <<'REMOTE'
set -eu
SITE="$1"
cd /opt/plant_virus_db/plant_virus_db_pipeline
if [ -f scripts/build_static_manifest.py ] && [ -f scripts/verify_static_assets.py ]; then
  python3 scripts/build_static_manifest.py --docs "$SITE" --out "$SITE/manifest-static.json" || exit 1
  python3 scripts/verify_static_assets.py --docs "$SITE" --manifest "$SITE/manifest-static.json" --no-html || exit 1
  # nginx gzip_static/brotli_static prefer the sibling compressed copies; refresh
  # them after the manifest rewrite so clients never receive a stale manifest.
  if [ -f "$SITE/manifest-static.json" ]; then
    gzip -9 -c "$SITE/manifest-static.json" > "$SITE/manifest-static.json.gz.tmp"
    mv "$SITE/manifest-static.json.gz.tmp" "$SITE/manifest-static.json.gz"
    if command -v brotli >/dev/null 2>&1; then
      brotli -q 11 -c "$SITE/manifest-static.json" > "$SITE/manifest-static.json.br.tmp"
      mv "$SITE/manifest-static.json.br.tmp" "$SITE/manifest-static.json.br"
    fi
    chmod 644 "$SITE/manifest-static.json"
  fi
  echo "[manifest] production manifest rebuilt, verified and recompressed"
fi
REMOTE
# 3) readback verify (one batched ssh round-trip; .gz/.br are regenerated on
# the server in 2b/2d so compare the source files only)
rm -f _deploy_push.tar.gz
LOCAL_MD5=$(mktemp)
REMOTE_MD5=$(mktemp)
while IFS= read -r f || [ -n "$f" ]; do
  [ -n "$f" ] || continue
  case "$f" in *.gz|*.br) continue ;; esac
  [ -f "$DOCS/$f" ] || continue
  printf '%s  %s\n' "$(md5sum "$DOCS/$f" | cut -d' ' -f1)" "$f"
done < "$MANIFEST" > "$LOCAL_MD5"
ssh "$HOST" bash -s "$REMOTE_SITE" <<'REMOTE' > "$REMOTE_MD5"
set -eu
cd "/opt/plant_virus_db/plant_virus_db_pipeline/$1"
while IFS= read -r f || [ -n "$f" ]; do
  [ -n "$f" ] || continue
  case "$f" in *.gz|*.br) continue ;; esac
  [ -f "$f" ] || continue
  md5sum -- "$f"
done < /tmp/pvdb_manifest.txt
REMOTE
if ! diff -u "$LOCAL_MD5" "$REMOTE_MD5" > /tmp/pvdb_readback_diff.txt; then
  head -40 /tmp/pvdb_readback_diff.txt >&2
  echo "[FAIL] md5 readback mismatch" >&2
  rm -f "$LOCAL_MD5" "$REMOTE_MD5" /tmp/pvdb_readback_diff.txt
  exit 1
fi
COUNT=$(wc -l < "$REMOTE_MD5")
rm -f "$LOCAL_MD5" "$REMOTE_MD5" /tmp/pvdb_readback_diff.txt
echo "[verify] all files readback OK ($COUNT files)"
exit 0

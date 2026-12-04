#!/usr/bin/env bash
set -u
echo "[1] java"
which java || (apt-get update -qq 2>/dev/null; apt-get install -y default-jre-headless 2>&1 | tail -2)
java -version 2>&1 | head -2
echo "[2] VARNA jar"
mkdir -p /root/autodl-tmp/varna && cd /root/autodl-tmp/varna
for u in \
 "http://varna.lri.fr/bin/VARNAv3-93.jar" \
 "https://varna.lri.fr/bin/VARNAv3-93.jar" \
 "http://varna.lri.fr/bin/VARNAv3-9.jar"; do
  echo "try $u"
  curl -sL --max-time 60 -o VARNA.jar "$u" && SZ=$(stat -c%s VARNA.jar 2>/dev/null || echo 0) && echo "size=$SZ" && [ "$SZ" -gt 500000 ] && break
done
ls -la VARNA.jar
echo "[3] test render (PSTVd db)"
cd /root/autodl-tmp/varna
java -cp VARNA.jar fr.orsay.lri.varna.applications.VARNAcmd \
  -sequenceDBN "$(sed -n '2p' /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.db)" \
  -structureDBN "$(sed -n '3p' /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.db)" \
  -o pstvd_test.svg -format svg 2>&1 | tail -5
ls -la pstvd_test.svg 2>/dev/null && head -c 200 pstvd_test.svg
echo VARNA_DONE

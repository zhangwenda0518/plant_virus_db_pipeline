#!/usr/bin/env bash
# deploy/build_nginx_brotli.sh — rebuild nginx 1.24.0 with ngx_brotli statically.
#
# Why static: the vendor nginx (Alibaba Cloud Linux) loads dynamic modules but
# its struct layout differs from upstream 1.24.0, so a dynamically built
# ngx_brotli loads yet misreads ngx_http_request_t (status garbage; brotli_static
# segfaults). Static-linking Brotli into a same-version nginx binary removes the
# ABI boundary entirely.
#
# Run as root on the server:
#   bash deploy/build_nginx_brotli.sh
#
# It keeps:
#   /usr/sbin/nginx.vendor-1.24.0.bak   (first run only)
#   /usr/sbin/nginx                     (new binary)
# and leaves the config untouched (brotli directives already in plant-virus.conf).
#
# NOTE: a later `dnf update nginx` will overwrite /usr/sbin/nginx and drop
# Brotli. Re-run this script afterwards (or pin/exclude the nginx package).
set -euo pipefail

NGINX_VERSION="${NGINX_VERSION:-1.24.0}"
BUILD_DIR="${BUILD_DIR:-/opt/build/brotli}"
VENDOR_BAK=/usr/sbin/nginx.vendor-1.24.0.bak

if [ "$(id -u)" -ne 0 ]; then
  echo "must run as root" >&2
  exit 1
fi

mkdir -p "$BUILD_DIR"
cd "$BUILD_DIR"

if [ ! -d "nginx-$NGINX_VERSION" ]; then
  curl -fsSLO "https://nginx.org/download/nginx-$NGINX_VERSION.tar.gz"
  tar xzf "nginx-$NGINX_VERSION.tar.gz"
  rm -f "nginx-$NGINX_VERSION.tar.gz"
fi

if [ ! -d ngx_brotli ]; then
  git clone --depth 1 --recursive https://github.com/google/ngx_brotli.git
fi

cd "nginx-$NGINX_VERSION"

./configure \
  --prefix=/usr/share/nginx \
  --sbin-path=/usr/sbin/nginx \
  --modules-path=/usr/lib64/nginx/modules \
  --conf-path=/etc/nginx/nginx.conf \
  --error-log-path=/var/log/nginx/error.log \
  --http-log-path=/var/log/nginx/access.log \
  --http-client-body-temp-path=/var/lib/nginx/tmp/client_body \
  --http-proxy-temp-path=/var/lib/nginx/tmp/proxy \
  --http-fastcgi-temp-path=/var/lib/nginx/tmp/fastcgi \
  --http-uwsgi-temp-path=/var/lib/nginx/tmp/uwsgi \
  --http-scgi-temp-path=/var/lib/nginx/tmp/scgi \
  --pid-path=/run/nginx.pid \
  --lock-path=/run/lock/subsys/nginx \
  --user=nginx --group=nginx \
  --with-file-aio \
  --with-http_ssl_module \
  --with-http_v2_module \
  --with-http_realip_module \
  --with-stream_ssl_preread_module \
  --with-http_addition_module \
  --with-http_sub_module \
  --with-http_dav_module \
  --with-http_flv_module \
  --with-http_mp4_module \
  --with-http_gunzip_module \
  --with-http_gzip_static_module \
  --with-http_random_index_module \
  --with-http_secure_link_module \
  --with-http_degradation_module \
  --with-http_slice_module \
  --with-http_stub_status_module \
  --with-http_auth_request_module \
  --with-pcre --with-pcre-jit \
  --with-stream --with-stream_realip_module --with-stream_ssl_module \
  --with-debug --with-compat \
  --with-cc-opt="-O2 -g -pipe -Wall -fstack-protector-strong -Wp,-D_FORTIFY_SOURCE=2" \
  --add-module=../ngx_brotli

nice -n 10 make -j"$(nproc)"

./objs/nginx -t

if [ ! -f "$VENDOR_BAK" ]; then
  cp -a /usr/sbin/nginx "$VENDOR_BAK"
  echo "saved vendor binary -> $VENDOR_BAK"
fi

# Cannot overwrite a running binary ("Text file busy"): stop, swap, start.
systemctl stop nginx
cp objs/nginx /usr/sbin/nginx
chmod 755 /usr/sbin/nginx
systemctl start nginx

sleep 1
systemctl is-active nginx
/usr/sbin/nginx -v
echo "brotli check:"
curl -sk -D - -o /dev/null -H "Accept-Encoding: br" https://127.0.0.1/ \
  | grep -iE "HTTP/|content-encoding" || true

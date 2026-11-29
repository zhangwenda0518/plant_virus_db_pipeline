#!/usr/bin/env bash
# scripts/enable_tls.sh — 在生产服务器上启用 HTTPS + HTTP/2（一次性）
#
# 前提:
#   * certbot 1.22.0 + python3-certbot-nginx 已安装（2026-11-23 已预装）
#   * <domain> 的 A 记录已指向 39.106.101.94，且阿里云安全组已放行 443/tcp
#     （本脚本不代管安全组，需在阿里云控制台操作）
#   * 80 端口公网可达（ACME HTTP-01 校验走 80）
#
# 用法（在生产服务器上执行，或先 scp 本脚本上去）:
#   bash enable_tls.sh <你的域名> [letsencrypt联系邮箱]
#   例: bash enable_tls.sh pvdb.example.cn me@example.com
#
# 完成后: 443 上自动获得 HTTP/2 + HSTS；80 全部 301 到 https；
# 续期由 certbot systemd timer / cron 处理。
set -euo pipefail
DOMAIN="${1:?用法: enable_tls.sh <domain> [email]}"
EMAIL_ARG=(); [ -n "${2:-}" ] && EMAIL_ARG=(--email "$2")
CONF=/etc/nginx/conf.d/plant-virus.conf
test -f "$CONF"

# 0) 预检: 域名必须解析到本机出口 IP
MYIP="$(curl -s --max-time 10 ifconfig.me || true)"
DOMIP="$(getent hosts "$DOMAIN" | awk '{print $1; exit}')"
if [ -z "$DOMIP" ] || [ "$DOMIP" != "$MYIP" ]; then
    echo "FATAL: $DOMAIN 解析到 ${DOMIP:-无记录}，本机出口 IP ${MYIP:-未知}。" \
         "请先在域名服务商处加 A 记录指向 39.106.101.94 并等待生效。" >&2
    exit 1
fi

# 1) 签发证书 + 自动配置 443 server + 80→443 301 + HSTS（certbot nginx 插件全包）
certbot --nginx -d "$DOMAIN" "${EMAIL_ARG[@]}" \
    --redirect --hsts --agree-tos --no-eff-email \
    --non-interactive --keep-until-expiring

# 2) 启用 HTTP/2（certbot 1.22 的 nginx 插件不会加）
if grep -q 'listen 443 ssl;' "$CONF" && ! grep -q 'listen 443 ssl http2' "$CONF"; then
    sed -i.bak_tls 's/listen 443 ssl;/listen 443 ssl http2;/' "$CONF"
    /usr/sbin/nginx -t && systemctl reload nginx
    echo "[OK] HTTP/2 enabled on $CONF"
fi

# 3) 自动续期兜底（certbot 装包通常已带 systemd timer，这里确保有）
systemctl list-timers --no-pager 2>/dev/null | grep -q certbot || {
    (crontab -l 2>/dev/null; echo '23 4 * * * certbot renew --quiet') | crontab -
    echo "[OK] certbot renew cron installed"
}

# 4) 验证
curl -sI "https://$DOMAIN/" | head -3
echo "完成: https://$DOMAIN 已启用（HTTP/2 + HSTS + 自动续期）。"
echo "后续: 把 site_pages.py 的 canonical 基址从 http://39.106.101.94 换成 https://$DOMAIN 并重建站点页。"

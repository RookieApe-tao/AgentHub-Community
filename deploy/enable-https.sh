#!/bin/sh
set -eu
cd /opt/agenthub
case "${1:-}" in
    ""|*[!0-9.]*|.*|*..*|*.) echo "Supply the server IPv4 address" >&2; exit 1 ;;
esac
test -s "/etc/letsencrypt/live/$1/fullchain.pem"
conf=/etc/nginx/conf.d/agenthub.conf
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
sed "s/PUBLIC_IP/$1/g" deploy/https.conf > "$tmp"
existing=no
if [ -f "$conf" ]; then
    cp -p "$conf" "$conf.prev"
    existing=yes
fi
install -m 644 "$tmp" "$conf"
if ! nginx -t; then
    if [ "$existing" = yes ]; then mv "$conf.prev" "$conf"; else rm -f "$conf"; fi
    exit 1
fi
systemctl reload nginx
install -d /etc/letsencrypt/renewal-hooks/deploy
printf '#!/bin/sh\n/usr/sbin/nginx -t && /usr/bin/systemctl reload nginx\n' > /etc/letsencrypt/renewal-hooks/deploy/agenthub
chmod 755 /etc/letsencrypt/renewal-hooks/deploy/agenthub
echo '23 */6 * * * root /opt/agenthub/certbot-venv/bin/certbot renew --quiet' > /etc/cron.d/agenthub-cert
systemctl enable --now cron

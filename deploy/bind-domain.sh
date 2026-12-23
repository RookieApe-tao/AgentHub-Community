#!/bin/sh
# Bind the named user site. Never present the IP certificate as a domain certificate.
set -eu
cd /opt/agenthub
host=${AGENTHUB_DOMAIN:?Set AGENTHUB_DOMAIN}
case "$host" in
    *[!a-zA-Z0-9.-]*|.*|*..*|-*|*.) echo "Invalid domain" >&2; exit 1 ;;
esac
conf=/etc/nginx/conf.d/agenthub-name.conf
cert=/etc/letsencrypt/live/$host/fullchain.pem
umask 077
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
write_config() {
    cat > "$tmp" <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name $host;
    access_log off;
    location ^~ /.well-known/acme-challenge/ { root /var/www/html; try_files \$uri =404; }
EOF
    if [ -s "$cert" ]; then
        printf '    location / { return 308 https://%s$request_uri; }\n}\n' "$host" >> "$tmp"
        sed -n '/^    listen 443 ssl default_server;/,$p' deploy/https.conf |
            sed "1i server {
            s/ ssl default_server;/ ssl;/
            s/PUBLIC_IP/$host/g" >> "$tmp"
    else
        cat >> "$tmp" <<EOF
    location / { return 503; }
}
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name $host;
    ssl_reject_handshake on;
}
EOF
    fi
    if [ -f "$conf" ]; then cp -p "$conf" "$conf.prev"; fi
    install -m 644 "$tmp" "$conf"
    if ! nginx -t; then
        if [ -f "$conf.prev" ]; then mv "$conf.prev" "$conf"; else rm -f "$conf"; fi
        exit 1
    fi
    systemctl reload nginx
}
write_config
if [ "${1:-prepare}" = issue ] && [ ! -s "$cert" ]; then
    ./certbot-venv/bin/certbot certonly --non-interactive --webroot -w /var/www/html -d "$host"
    write_config
fi

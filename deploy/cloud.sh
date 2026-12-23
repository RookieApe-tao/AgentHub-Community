#!/bin/sh
set -eu
umask 077
cd /opt/agenthub
if [ ! -f .env ]; then
    printf "POSTGRES_PASSWORD=%s\nAPP_DB_PASSWORD=%s\n" "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > .env
fi
docker compose -p agenthub -f compose.yml -f deploy/cloud.yml up -d --no-build --wait
# Bind-mounted Python changes do not alter the Compose service definition.
docker compose -p agenthub -f compose.yml -f deploy/cloud.yml up -d --no-build --no-deps --force-recreate --wait backend web
if [ -s operator.hash ]; then
    test -f .env.admin && grep -q '^ADMIN_ID=.' .env.admin || {
        echo 'Legacy hash requires an existing operator configuration' >&2
        exit 1
    }
    { grep -v '^ADMIN_PASSWORD_HASH=' .env.admin
      printf "ADMIN_PASSWORD_HASH='%s'\n" "$(cat operator.hash)"
    } > .env.admin.next
    mv .env.admin.next .env.admin
    rm -f operator.hash
fi
if [ ! -f .env.admin ]; then
    printf "ADMIN_ALLOW_SETUP=1\nADMIN_DB_PASSWORD=%s\n" "$(openssl rand -hex 32)" > .env.admin
fi
password=$(sed -n 's/^ADMIN_DB_PASSWORD=//p' .env.admin)
test "${#password}" = 64
{ printf "\\set ops_password '%s'\n" "$password"; cat deploy/ops.sql; } | docker compose -p agenthub exec -T db psql -U postgres -d app -v ON_ERROR_STOP=1 -q
docker compose --env-file .env.admin -p agenthub-admin -f compose.admin.yml -f deploy/cloud.admin.yml up -d --no-build --force-recreate --wait
curl --noproxy '*' -fsS http://127.0.0.1:18781/api/v1/health
curl --noproxy '*' -fsS http://127.0.0.2:18783/api/v1/health

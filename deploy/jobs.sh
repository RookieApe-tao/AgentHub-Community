#!/bin/sh
# Run once per minute under the same host lock as backup.sh.
set -eu
umask 077
if [ "${AGENTHUB_DRILL_QA:-}" = 1 ]; then
  db() { "$@"; }
else
  cd /opt/agenthub
  db() { docker compose -p agenthub exec -T db "$@"; }
fi
sql() { db psql -U postgres -d app -XAtq -v ON_ERROR_STOP=1 "$@"; }

# With the lock acquired no previous job can still be running.
sql <<'SQL'
UPDATE opsjob SET state='failed',finished=now(),summary='interrupted' WHERE state='running';
WITH clock AS (
 SELECT *,now() AT TIME ZONE 'Asia/Shanghai' AS t FROM opspolicy WHERE id=1
)
INSERT INTO opsjob(kind,schedule)
SELECT k,k||'-'||to_char(t,'YYYYMMDD') FROM clock CROSS JOIN (VALUES ('backup'),('drill'),('logs')) v(k)
WHERE (k='logs' AND (request_days>0 OR login_days>0))
 OR (extract(hour from t)=backup_hour AND extract(minute from t)>=backup_minute
     AND (k='backup' OR extract(dow from t)=drill_day))
ON CONFLICT DO NOTHING;
SQL

job=$(sql -c "UPDATE opsjob SET state='running' WHERE id=(SELECT id FROM opsjob WHERE state='queued'
 ORDER BY CASE kind WHEN 'backup' THEN 0 WHEN 'drill' THEN 1 ELSE 2 END,id LIMIT 1) RETURNING id,kind")
[ -n "$job" ] || exit 0
id=${job%|*}
kind=${job#*|}
case "$kind" in
  backup|drill)
    keep=$(sql -c 'SELECT keep_days FROM opspolicy WHERE id=1')
    if result=$(sh deploy/backup.sh "$kind" "$keep"); then
      result=$(printf '%s\n' "$result" | tail -1)
    else
      sql -v job="$id" <<'SQL'
UPDATE opsjob SET state='failed',finished=now(),summary='check host log' WHERE id=:'job';
SQL
      exit 1
    fi ;;
  logs)
    result=$(sql <<'SQL'
WITH p AS (SELECT * FROM opspolicy WHERE id=1),
 a AS (DELETE FROM loginevent USING p WHERE p.login_days>0 AND occurred_at<now()-p.login_days*interval '1 day' RETURNING 1),
 b AS (DELETE FROM agentrequest USING p WHERE p.request_days>0 AND created_at<extract(epoch from now()-p.request_days*interval '1 day') RETURNING 1)
SELECT '登录日志 '||(SELECT count(*) FROM a)||' 条，助手请求 '||(SELECT count(*) FROM b)||' 条' FROM p;
SQL
) ;;
  *) exit 2 ;;
esac
sql -v job="$id" -v result="$result" <<'SQL'
UPDATE opsjob SET state='done',finished=now(),summary=:'result' WHERE id=:'job';
SQL

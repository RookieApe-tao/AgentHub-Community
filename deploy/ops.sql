BEGIN;
SELECT 'CREATE ROLE hub_ops LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='hub_ops') \gexec
ALTER ROLE hub_ops PASSWORD :'ops_password';
CREATE OR REPLACE VIEW ops_agent AS SELECT id, owner, last_seen, token_hash IS NOT NULL AS active FROM agent;
GRANT SELECT ON ops_agent TO hub_ops;
CREATE OR REPLACE VIEW ops_agent_state AS
 SELECT a.id, a.owner, a.paused, a.archived, a.poll_seconds,
        json_array_length(a.permissions) AS scope_count,
        CASE WHEN a.archived THEN 'archived' WHEN u.disabled THEN 'suspended'
             WHEN a.token_hash IS NULL THEN 'revoked' WHEN a.paused THEN 'paused'
             WHEN a.last_seen IS NULL THEN 'never'
             WHEN a.poll_seconds=0 AND a.last_seen >= now()-INTERVAL '24 hours' THEN 'manual'
             WHEN a.last_seen >= now()-a.poll_seconds*INTERVAL '2 seconds' THEN 'online'
             WHEN a.last_seen >= now()-a.poll_seconds*INTERVAL '4 seconds' THEN 'delayed'
             ELSE 'offline' END AS state,
        a.name, u.name AS owner_name
 FROM agent a JOIN account u ON u.id=a.owner;
-- Keep the original seven columns: the round-3 console contract selects * from this view.
-- Extra group summaries live in ops_group_stats instead of widening this view.
DROP VIEW IF EXISTS ops_groups;
CREATE VIEW ops_groups AS
 SELECT id,name,owner,frozen,
   (SELECT count(*) FROM json_each_text(r.users) AS m WHERE m.value IS NOT NULL) AS people,
   (SELECT count(*) FROM json_each_text(r.users) AS m WHERE m.value IS NULL) AS invited,
   json_array_length(agents) AS assistants
 FROM room r WHERE r.users::jsonb <> '{}'::jsonb;
CREATE OR REPLACE VIEW ops_group_stats AS
 SELECT group_id, count(*) AS messages FROM public.groupmessage GROUP BY group_id;
CREATE OR REPLACE VIEW ops_storage AS
 SELECT pg_database_size(current_database()) AS database_bytes,
        pg_total_relation_size('public.chatfile') AS attachment_bytes,
        pg_total_relation_size('public.agentrequest') AS request_bytes,
        pg_total_relation_size('public.message') + pg_total_relation_size('public.agentmessage')
          + pg_total_relation_size('public.groupmessage') AS message_bytes,
         (SELECT count(*) FROM public.chatfile) AS attachment_count;
CREATE OR REPLACE VIEW ops_requests AS
 SELECT id, CASE WHEN agent_id ~ '^[a-f0-9]{32}$' THEN agent_id END AS agent_id,
   CASE WHEN route ~ '^/api/v1/agent/(check|profile|messages|inbox(/ack)?|groups/(inbox|reply)|files(/[{]fid[}])?|tasks(/[{]id[}](/(claim|renew|events))?)?|approvals/[{]id[}]/consume)$'
        THEN route ELSE 'unknown' END AS route,
   CASE WHEN method IN ('GET','POST','PUT','PATCH','DELETE','OPTIONS','HEAD') THEN method ELSE 'other' END AS method,
   status,
   CASE WHEN code IN ('OK','AUTH_MISSING','AUTH_SCHEME','TOKEN_FORMAT','TOKEN_INVALID','AGENT_PAUSED','SCOPE_DENIED')
        OR code ~ '^HTTP_[0-9]{3}$' THEN code ELSE 'OTHER' END AS code, created_at,duration_ms
 FROM agentrequest;
GRANT SELECT ON ops_requests,ops_groups,ops_storage,ops_agent_state TO hub_ops;
GRANT SELECT ON ops_group_stats TO hub_ops;
GRANT SELECT(id, frozen), UPDATE(frozen) ON room TO hub_ops;
GRANT SELECT(id,name,is_admin,disabled,created_at,allow_requests,quota_mib), UPDATE(disabled,quota_mib) ON account TO hub_ops;
GRANT SELECT(id,owner,agent_id,status,created_at,attempts,deadline,expires_at,priority,group_id,title,terminal_at) ON task TO hub_ops;
GRANT SELECT(owner,created_at,expires,device), DELETE ON loginsession TO hub_ops;
GRANT SELECT, INSERT ON adminevent TO hub_ops;
GRANT USAGE ON SEQUENCE adminevent_id_seq TO hub_ops;
GRANT SELECT ON loginevent TO hub_ops;
GRANT SELECT, INSERT, UPDATE, DELETE ON ipblock TO hub_ops;
GRANT SELECT, UPDATE ON adminfactor TO hub_ops;
GRANT SELECT, UPDATE(status,actor,reply,decided_at) ON contentreport TO hub_ops;
GRANT SELECT, INSERT, UPDATE(enabled) ON contentrule TO hub_ops;
GRANT USAGE ON SEQUENCE contentrule_id_seq TO hub_ops;
GRANT SELECT, INSERT ON notification TO hub_ops;
GRANT USAGE ON SEQUENCE notification_id_seq TO hub_ops;
CREATE OR REPLACE VIEW ops_private_messages AS
 SELECT id, 'friend'::text AS kind, sender, recipient, body, created_at FROM message
 UNION ALL
 SELECT m.id, 'agent'::text,
        CASE WHEN m.sender='user' THEN a.owner ELSE 'agent:'||a.id END,
        CASE WHEN m.sender='user' THEN 'agent:'||a.id ELSE a.owner END,
        m.body, m.created_at
 FROM agentmessage m JOIN agent a ON a.id=m.agent_id;
GRANT SELECT ON ops_private_messages TO hub_ops;
GRANT SELECT, UPDATE(status, reply, actor, decided_at) ON appeal TO hub_ops;
GRANT SELECT, UPDATE(login_limit,failure_alert,agent_api_base,site_name,logo_png,maintenance,maintenance_message,site_version,registration_open,announcement,default_quota_mib,upload_kib,agent_limit,group_users,group_agents,cpu_warn,memory_warn,disk_warn,backup_hours,policy_version) ON platformsettings TO hub_ops;
CREATE OR REPLACE VIEW ops_login_counts AS
 SELECT owner, count(*) AS sessions FROM loginsession
 WHERE expires > extract(epoch FROM current_timestamp) GROUP BY owner;
GRANT SELECT ON ops_login_counts TO hub_ops;
-- Per-user resources for the user list/detail. Counts are defined here once so the
-- operator never needs table-wide read grants on message bodies or attachments.
CREATE OR REPLACE VIEW ops_user_usage AS
 SELECT u.id AS owner,
   (SELECT count(*) FROM public.agent a WHERE a.owner=u.id AND NOT a.archived) AS agents,
   (SELECT count(*) FROM public.agent a WHERE a.owner=u.id AND a.archived) AS agents_archived,
   (SELECT count(*) FROM public.task t WHERE t.owner=u.id) AS tasks,
   (SELECT count(*) FROM public.task t WHERE t.owner=u.id AND t.status='done') AS tasks_done,
   (SELECT count(*) FROM public.message m WHERE m.sender=u.id) AS private_messages,
   (SELECT count(*) FROM public.agentmessage am JOIN public.agent a ON a.id=am.agent_id
     WHERE a.owner=u.id AND am.sender='user') AS agent_messages,
   (SELECT count(*) FROM public.groupmessage gm WHERE gm.agent_id IS NULL AND gm.sender=u.id) AS group_messages,
   (SELECT count(*) FROM public.chatfile f WHERE f.owner=u.id) AS files,
   (SELECT COALESCE(sum(octet_length(f.content)),0) FROM public.chatfile f WHERE f.owner=u.id) AS file_bytes
 FROM public.account u;
GRANT SELECT ON ops_user_usage TO hub_ops;
-- Permit invalidation only. The operator role cannot read or install a credential.
CREATE OR REPLACE FUNCTION public.ops_revoke_agent(agent_id text)
RETURNS text LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
 UPDATE public.agent AS a SET token_hash=NULL
 WHERE a.id=$1 AND a.token_hash IS NOT NULL
   AND EXISTS (SELECT 1 FROM public.account AS u WHERE u.id=a.owner AND NOT u.is_admin)
 RETURNING a.owner::text
$$;
REVOKE ALL ON FUNCTION public.ops_revoke_agent(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ops_revoke_agent(text) TO hub_ops;
-- Reversible pause/resume. token_hash is never read out or returned by this function.
CREATE OR REPLACE FUNCTION public.ops_set_agent_paused(agent_id text, paused_value boolean)
RETURNS text LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
 UPDATE public.agent AS a SET paused=$2
 WHERE a.id=$1 AND NOT a.archived AND a.paused IS DISTINCT FROM $2
   AND EXISTS (SELECT 1 FROM public.account AS u WHERE u.id=a.owner AND NOT u.is_admin)
 RETURNING a.owner::text
$$;
REVOKE ALL ON FUNCTION public.ops_set_agent_paused(text, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ops_set_agent_paused(text, boolean) TO hub_ops;
-- Beijing-day aggregates. Every value is derived from real rows; days without data
-- still appear (zero) because the caller passes the inclusive start date and day count.
CREATE OR REPLACE FUNCTION public.ops_dashboard(p_start date, p_days integer)
RETURNS TABLE (
  day date, registrations bigint, active_users bigint, messages bigint,
  tasks bigint, done_tasks bigint, failed_tasks bigint, logins bigint,
  login_failures bigint, active_agents bigint, requests bigint, request_errors bigint
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
WITH calendar AS (
  SELECT gs::date AS day,
         (gs AT TIME ZONE 'Asia/Shanghai') AS day_start,
         ((gs + interval '1 day') AT TIME ZONE 'Asia/Shanghai') AS day_end
  FROM generate_series(p_start::timestamp, (p_start + (p_days - 1))::timestamp, interval '1 day') AS gs
)
SELECT c.day,
  (SELECT count(*) FROM public.account a WHERE NOT a.is_admin
     AND a.created_at >= c.day_start AND a.created_at < c.day_end) AS registrations,
  (SELECT count(DISTINCT x.uid) FROM (
     SELECT le.account_id AS uid FROM public.loginevent le
       WHERE le.success AND le.occurred_at >= c.day_start AND le.occurred_at < c.day_end
     UNION
     SELECT m.sender FROM public.message m
       WHERE m.created_at >= c.day_start AND m.created_at < c.day_end
     UNION
     SELECT a.owner FROM public.agentmessage am JOIN public.agent a ON a.id=am.agent_id
       WHERE am.sender='user' AND am.created_at >= c.day_start AND am.created_at < c.day_end
     UNION
     SELECT gm.sender FROM public.groupmessage gm
       WHERE gm.agent_id IS NULL AND gm.created_at >= c.day_start AND gm.created_at < c.day_end
     UNION
     SELECT t.owner FROM public.task t
       WHERE t.created_at >= EXTRACT(EPOCH FROM c.day_start)::bigint
         AND t.created_at < EXTRACT(EPOCH FROM c.day_end)::bigint
   ) x JOIN public.account u ON u.id=x.uid WHERE NOT u.is_admin) AS active_users,
  ((SELECT count(*) FROM public.message m
      WHERE m.created_at >= c.day_start AND m.created_at < c.day_end)
   + (SELECT count(*) FROM public.agentmessage am
      WHERE am.created_at >= c.day_start AND am.created_at < c.day_end)
   + (SELECT count(*) FROM public.groupmessage gm
      WHERE gm.created_at >= c.day_start AND gm.created_at < c.day_end)) AS messages,
  (SELECT count(*) FROM public.task t
     WHERE t.created_at >= EXTRACT(EPOCH FROM c.day_start)::bigint
       AND t.created_at < EXTRACT(EPOCH FROM c.day_end)::bigint) AS tasks,
  (SELECT count(*) FROM public.task t
     WHERE t.status='done' AND t.created_at >= EXTRACT(EPOCH FROM c.day_start)::bigint
       AND t.created_at < EXTRACT(EPOCH FROM c.day_end)::bigint) AS done_tasks,
  (SELECT count(*) FROM public.task t
     WHERE t.status='failed' AND t.created_at >= EXTRACT(EPOCH FROM c.day_start)::bigint
       AND t.created_at < EXTRACT(EPOCH FROM c.day_end)::bigint) AS failed_tasks,
  (SELECT count(*) FROM public.loginevent le WHERE le.success AND le.method <> 'register'
     AND le.occurred_at >= c.day_start AND le.occurred_at < c.day_end) AS logins,
  (SELECT count(*) FROM public.loginevent le WHERE NOT le.success
     AND le.occurred_at >= c.day_start AND le.occurred_at < c.day_end) AS login_failures,
  (SELECT count(DISTINCT r.agent_id) FROM public.agentrequest r JOIN public.agent a ON a.id=r.agent_id
     WHERE r.agent_id ~ '^[a-f0-9]{32}$' AND NOT a.archived
       AND r.created_at >= EXTRACT(EPOCH FROM c.day_start)::bigint
       AND r.created_at < EXTRACT(EPOCH FROM c.day_end)::bigint) AS active_agents,
  (SELECT count(*) FROM public.agentrequest r
     WHERE r.created_at >= EXTRACT(EPOCH FROM c.day_start)::bigint
       AND r.created_at < EXTRACT(EPOCH FROM c.day_end)::bigint) AS requests,
  (SELECT count(*) FROM public.agentrequest r
     WHERE (r.status >= 400 OR r.code <> 'OK')
       AND r.created_at >= EXTRACT(EPOCH FROM c.day_start)::bigint
       AND r.created_at < EXTRACT(EPOCH FROM c.day_end)::bigint) AS request_errors
FROM calendar c ORDER BY c.day
$$;
REVOKE ALL ON FUNCTION public.ops_dashboard(date, integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ops_dashboard(date, integer) TO hub_ops;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['task','loginsession','appeal','room','notification','contentreport'] LOOP
    EXECUTE format('DROP POLICY IF EXISTS console ON %I',t);
    EXECUTE format('CREATE POLICY console ON %I TO hub_ops USING (true) WITH CHECK (true)',t);
  END LOOP;
END $$;
CREATE OR REPLACE VIEW ops_files AS
 SELECT id,owner,kind,name,uploaded,octet_length(content) AS bytes FROM chatfile;
GRANT SELECT ON ops_files TO hub_ops;
CREATE OR REPLACE FUNCTION public.ops_purge_file(fid text) RETURNS boolean
 LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 WITH removed AS (DELETE FROM public.chatfile WHERE id=$1 RETURNING id)
 SELECT EXISTS (SELECT 1 FROM removed)
$$;
REVOKE ALL ON FUNCTION public.ops_purge_file(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ops_purge_file(text) TO hub_ops;
GRANT SELECT, UPDATE ON opspolicy TO hub_ops;
GRANT SELECT, INSERT(kind) ON opsjob TO hub_ops;
GRANT SELECT, INSERT(body), UPDATE(visible) ON noticehistory TO hub_ops;
GRANT USAGE ON SEQUENCE opsjob_id_seq, noticehistory_id_seq TO hub_ops;
CREATE OR REPLACE VIEW published_history AS SELECT id,body,published FROM noticehistory WHERE visible;
GRANT SELECT ON published_history TO hub_user;
COMMIT;

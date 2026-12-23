"""Run once after migrations, never during web requests."""
import os
import psycopg
from psycopg import sql

with psycopg.connect(os.environ["DATABASE_URL"].replace("+psycopg", "")) as db:
    if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='hub_user'").fetchone():
        db.execute("CREATE ROLE hub_user LOGIN")
    db.execute(sql.SQL("ALTER ROLE hub_user PASSWORD {}").format(sql.Literal(os.environ["APP_DB_PASSWORD"])))
    db.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON loginsession, friendship, message, agent, "
               "agentmessage, task, approval, room, discussion, groupmessage, grouprequest TO hub_user")
    db.execute("GRANT SELECT, INSERT, UPDATE(password_hash,name,closed,signature,allow_requests) ON account TO hub_user")
    db.execute("GRANT USAGE ON SEQUENCE message_id_seq, agentmessage_id_seq, groupmessage_id_seq TO hub_user")
    db.execute("GRANT SELECT, INSERT ON appeal TO hub_user")
    db.execute("GRANT SELECT ON platformsettings, contentrule TO hub_user")
    db.execute("GRANT SELECT(address,expires_at) ON ipblock TO hub_user")
    db.execute("GRANT INSERT(owner,kind,peer,message_id,author,body,reason,status,created_at,actor,reply,decided_at), SELECT(id) ON contentreport TO hub_user")
    db.execute("GRANT USAGE ON SEQUENCE contentreport_id_seq TO hub_user")
    db.execute("GRANT SELECT, INSERT ON agentrequest TO hub_user")
    db.execute("GRANT USAGE ON SEQUENCE agentrequest_id_seq TO hub_user")
    # Login audit is append-only for the service role: RETURNING needs only the generated id.
    db.execute("GRANT INSERT, SELECT(id) ON loginevent TO hub_user")
    db.execute("GRANT USAGE ON SEQUENCE loginevent_id_seq TO hub_user")
    # Users may read broadcast notices and notices addressed to themselves, never drafts
    # intended for someone else. RLS below enforces the row scope; no write grant.
    db.execute("GRANT SELECT(id,title,body,recipient,created_at) ON notification TO hub_user")
    db.execute("REVOKE UPDATE ON room FROM hub_user")
    db.execute("GRANT UPDATE(users,agents,latest,discussion,owner,bulletin) ON room TO hub_user")
    db.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON contactpref,portrait TO hub_user")
    db.execute("GRANT SELECT,INSERT,UPDATE ON conversationstate TO hub_user")
    db.execute("GRANT SELECT,INSERT,DELETE ON tasktemplate TO hub_user")
    db.execute("GRANT SELECT(id,retry_seconds,offline_seconds,ai_turns,ai_chars,ai_seconds) ON opspolicy TO hub_user")
    db.execute("""
        CREATE OR REPLACE FUNCTION public.hub_schedule_owners(moment bigint)
        RETURNS TABLE(uid text) LANGUAGE sql SECURITY DEFINER STABLE SET search_path=pg_catalog,pg_temp AS $$
          SELECT t.owner::text FROM public.task t JOIN public.account u ON u.id=t.owner
          WHERE current_setting('hub.auth',true)='planner' AND t.wake_at<=moment AND NOT u.disabled AND NOT u.closed
          GROUP BY t.owner ORDER BY min(t.wake_at),t.owner
        $$;
        REVOKE ALL ON FUNCTION public.hub_schedule_owners(bigint) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.hub_schedule_owners(bigint) TO hub_user
    """)
    db.execute("""
        CREATE OR REPLACE FUNCTION public.hub_blocked(p text)
        RETURNS boolean LANGUAGE sql SECURITY DEFINER STABLE SET search_path=pg_catalog,pg_temp AS $$
          SELECT EXISTS(SELECT 1 FROM public.contactpref c WHERE c.blocked AND
            (c.owner,c.peer) IN ((current_setting('hub.uid',true),p),(p,current_setting('hub.uid',true))))
        $$;
        CREATE OR REPLACE FUNCTION public.hub_readers(k text,p text)
        RETURNS TABLE(reader text,cursor_id integer) LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path=pg_catalog,pg_temp AS $$
          WITH me AS (SELECT nullif(current_setting('hub.uid',true),'') AS uid)
          SELECT s.owner::text,s.read_id FROM public.conversationstate s,me
          WHERE nullif(current_setting('hub.bot',true),'') IS NULL AND s.kind=k AND (
             (k='friend' AND s.peer=me.uid AND s.owner=p AND EXISTS
               (SELECT 1 FROM public.friendship f WHERE f.accepted AND
                f.first=least(me.uid,p) AND f.second=greatest(me.uid,p)))
             OR (k='group' AND s.peer=p AND EXISTS
               (SELECT 1 FROM public.room r WHERE r.id=p AND r.users->>me.uid IS NOT NULL
                AND r.users->>s.owner IS NOT NULL)))
        $$;
        REVOKE ALL ON FUNCTION public.hub_readers(text,text),public.hub_blocked(text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.hub_readers(text,text),public.hub_blocked(text) TO hub_user
    """)
    db.execute("GRANT SELECT,INSERT,DELETE ON messagefavorite TO hub_user")
    db.execute("GRANT SELECT,INSERT ON chatfile TO hub_user")
    db.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON recoverycode,pushsubscription TO hub_user")
    db.execute("""
        CREATE OR REPLACE FUNCTION public.hub_muted(recipient text,k text,p text)
        RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
          SELECT EXISTS (SELECT 1 FROM public.conversationstate s
                         WHERE s.owner=$1 AND s.kind=$2 AND s.peer=$3 AND s.muted)
        $$;
        REVOKE ALL ON FUNCTION public.hub_muted(text,text,text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.hub_muted(text,text,text) TO hub_user
    """)
    # Policies apply only to the service role. The operator has separate column grants.
    uid = "NULLIF(current_setting('hub.uid',true),'')"
    bot = "NULLIF(current_setting('hub.bot',true),'')"
    auth = "NULLIF(current_setting('hub.auth',true),'')"
    human = f"{uid} IS NOT NULL AND {bot} IS NULL"
    own = f"owner={uid} AND {bot} IS NULL"
    task = f"owner={uid} AND ({bot} IS NULL OR agent_id={bot})"
    room = f"users::jsonb ? {uid} AND ({bot} IS NULL OR agents::jsonb ? {bot})"
    joined = f"SELECT id FROM room WHERE users->>{uid} IS NOT NULL"
    agent = f"(owner={uid} AND ({bot} IS NULL OR id={bot})) OR token_hash={auth}"
    private = f"({human}) AND {uid} IN (sender,recipient)"
    avatar_owner = f"""({human}) AND ((kind='user' AND target={uid})
        OR (kind='agent' AND EXISTS (SELECT 1 FROM agent a WHERE a.id=target AND a.owner={uid}))
        OR (kind='group' AND EXISTS (SELECT 1 FROM room r WHERE r.id=target AND r.owner={uid})))"""
    avatar_view = f"""({human}) AND (({avatar_owner}) OR
        (kind='user' AND EXISTS (SELECT 1 FROM friendship f WHERE f.accepted AND target IN (f.first,f.second)))
        OR EXISTS (SELECT 1 FROM room r WHERE r.users->>{uid} IS NOT NULL AND
          ((kind='group' AND target=r.id) OR (kind='user' AND r.users->>target IS NOT NULL)
          OR (kind='agent' AND r.agents::jsonb ? target))))"""
    db.execute(f"""
        CREATE OR REPLACE VIEW my_login_history WITH (security_barrier=true) AS
        SELECT id,account_id,success,occurred_at,method FROM loginevent WHERE account_id={uid} AND {bot} IS NULL;
        GRANT SELECT ON my_login_history TO hub_user;
        -- Expose only the polling agent's visibility boundaries and exclusions.
        -- Conversation settings and model generation data remain owner-only.
        CREATE OR REPLACE VIEW public.agent_context_cutoffs WITH (security_barrier=true) AS
        SELECT s.kind,s.peer,s.cleared FROM public.conversationstate s
        WHERE s.owner={uid} AND {bot} IS NOT NULL AND
          ((s.kind='agent' AND s.peer={bot}) OR
           (s.kind='group' AND EXISTS (SELECT 1 FROM public.room r WHERE r.id=s.peer
             AND r.users->>{uid} IS NOT NULL AND r.agents::jsonb ? {bot})));
        CREATE OR REPLACE VIEW public.agent_context_exclusions WITH (security_barrier=true) AS
        SELECT prompt,answer,thread_id FROM public.generation
        WHERE owner={uid} AND agent_id={bot};
        GRANT SELECT ON public.agent_context_cutoffs,public.agent_context_exclusions TO hub_user
    """)
    db.execute("GRANT SELECT,INSERT,UPDATE ON agentthread TO hub_user")
    db.execute("GRANT SELECT,INSERT,UPDATE ON connector,generation,ecogrant,ecodelivery TO hub_user")
    db.execute("GRANT SELECT,INSERT ON connectoraudit,ecoaudit TO hub_user")
    db.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON resource,devicevalue TO hub_user")
    policies = {
        "devicevalue": (own,None),
        "resource": (own,None),
        "connector": (own,None), "generation": (own,None), "connectoraudit": (own,None),
        "ecogrant": (f"owner={uid}",None), "ecodelivery": (f"owner={uid}",None), "ecoaudit": (f"owner={uid}",None),
        "agentthread": (f"agent_id IN (SELECT id FROM agent WHERE owner={uid}) AND ({bot} IS NULL OR agent_id={bot})", None),
        "contactpref": (own,None),
        "portrait": (avatar_owner,avatar_owner),
        "contentreport": (own, f"({own}) AND status='pending' AND actor IS NULL AND reply IS NULL AND decided_at IS NULL"),
        "agentrequest": (f"agent_id IN (SELECT id FROM agent WHERE owner={uid}) AND {bot} IS NULL", "true"),
        "message": (private, f"({human}) AND sender={uid}"),
        "friendship": (f"({human}) AND {uid} IN (first,second)", None),
        "task": (task, None),
        "tasktemplate": (own,None),
        "approval": ("task_id IN (SELECT id FROM task)", None),
        "appeal": (f"user_id={uid} AND {bot} IS NULL", None),
        "conversationstate": (own, None),
        "messagefavorite": (own, None),
        "agentmessage": (f"agent_id IN (SELECT id FROM agent WHERE owner={uid}) AND ({bot} IS NULL OR agent_id={bot})", None),
        "room": (room, f"{uid} IS NOT NULL"),
        "discussion": (f"group_id IN ({joined})", None),
        "grouprequest": (f"group_id IN ({joined})", None),
        "groupmessage": (f"""EXISTS (SELECT 1 FROM room r WHERE r.id=group_id
                            AND groupmessage.id > (r.users->>{uid})::int)
                            AND (discussion_id IS NULL OR EXISTS (SELECT 1 FROM discussion d
                            WHERE d.id=discussion_id AND d.required::jsonb ? {uid}))""", None),
        "chatfile": (f"""(kind='friend' AND {bot} IS NULL AND {uid} IN (owner,peer))
                       OR (kind='agent' AND owner={uid} AND ({bot} IS NULL OR peer={bot}))
                       OR (kind='group' AND {bot} IS NULL AND EXISTS
                           (SELECT 1 FROM groupmessage g WHERE g.id=chatfile.message_id AND g.group_id=peer))""",
                     f"owner={uid} AND ({bot} IS NULL OR (kind='agent' AND peer={bot}))"),
        "loginsession": (f"({own}) OR digest={auth} OR {auth}='worker'", own),
        "agent": (agent, f"owner={uid} AND ({bot} IS NULL OR id={bot})"),
        "notification": (f"({bot} IS NULL) AND (recipient IS NULL OR recipient={uid})", None),
    }
    for table, (condition, check) in policies.items():
        # Table names and expressions come exclusively from the constants above.
        db.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        db.execute(f"DROP POLICY IF EXISTS workspace ON {table}")
        db.execute(f"CREATE POLICY workspace ON {table} TO hub_user USING ({condition}) WITH CHECK ({check or condition})")
    db.execute("GRANT DELETE ON chatfile TO hub_user")
    db.execute("DROP POLICY IF EXISTS file_owner_delete ON chatfile")
    db.execute(f"CREATE POLICY file_owner_delete ON chatfile AS RESTRICTIVE FOR DELETE TO hub_user USING ({own})")
    db.execute("DROP POLICY IF EXISTS file_owner_read ON chatfile")
    db.execute(f"CREATE POLICY file_owner_read ON chatfile FOR SELECT TO hub_user USING ({own})")
    db.execute("DROP POLICY IF EXISTS view_portrait ON portrait")
    db.execute(f"CREATE POLICY view_portrait ON portrait FOR SELECT TO hub_user USING ({avatar_view})")
    db.execute("DROP POLICY IF EXISTS departing ON room")
    db.execute("""CREATE POLICY departing ON room FOR SELECT TO hub_user USING
                  (id=NULLIF(current_setting('hub.departing',true),''))""")
    db.execute("DROP POLICY IF EXISTS shared_agent ON agent")
    db.execute(f"""CREATE POLICY shared_agent ON agent FOR SELECT TO hub_user USING
                   (EXISTS (SELECT 1 FROM room r WHERE r.users->>{uid} IS NOT NULL
                    AND r.agents::jsonb ? agent.id))""")

"""Lifecycle controls, scope gates, paused-request atomicity and diagnostics."""
import json

from sqlalchemy import text
from sqlmodel import Session, select

import main
from agents import Agent, AgentMessage, SCOPES
from messaging import ChatFile
from models import Account, LoginEvent
from operations import AgentRequest
from work import Approval, Task
from test_api import clients, register  # noqa: F401

PASSWORD = 'private-passphrase'


def make_agent(owner, name='Muse', **card):
    r = owner.post('agents', json={'name': name, **card})
    assert r.is_success, r.text
    body = r.json()
    return f"agents/{body['agent']['id']}", {'Authorization': 'Bearer ' + body['token']}, body['agent']['id']


def manage(owner, path, **payload):
    return owner.post(path + '/manage', json=payload)


def set_permissions(owner, path, permissions):
    r = manage(owner, path, action='permissions', permissions=list(permissions))
    assert r.is_success, r.text
    assert r.json()['permissions'] == [s for s in SCOPES if s in permissions]
    return r.json()


def test_owner_controls_pause_resume_and_archive_keeps_history(clients):
    owner, other, bot = clients
    register(owner, 'alice')
    register(other, 'bob')
    path, headers, aid = make_agent(owner)
    card = owner.get('agents').json()[0]
    assert card['permissions'] == list(SCOPES)
    assert card['paused'] is False and card['active'] is True
    for payload in ({'action': 'pause'}, {'action': 'permissions', 'permissions': []}, {'action': 'archive'}):
        assert other.post(path + '/manage', json=payload).status_code == 404
    assert manage(owner, path, action='explode').status_code == 422
    assert manage(owner, path, action='permissions', permissions=['root']).status_code == 422
    assert manage(owner, path, action='permissions').status_code == 422
    assert manage(owner, path, action='permissions', permissions=None).status_code == 422
    assert manage(owner, path, action='pause', unknown=1).status_code == 422
    # Unknown/duplicate scopes are rejected or normalized to the canonical order.
    assert card['permissions'] == list(SCOPES)
    set_permissions(owner, path, ['files', 'tasks', 'tasks'])
    set_permissions(owner, path, list(SCOPES))
    # Pause is visible on the card and blocks the live credential.
    paused = manage(owner, path, action='pause')
    assert paused.status_code == 200 and paused.json()['paused'] is True and paused.json()['status'] == 'paused'
    assert owner.post(path+'/messages', json=dict(body='hi', client_id='paused')).status_code == 409
    assert owner.post('conversations/agent/'+aid+'/files', json=dict(
        name='note.txt', content='aGVsbG8=', client_id='paused')).status_code == 409
    denied = bot.get('agent/profile', headers=headers)
    assert denied.status_code == 403 and denied.headers['X-Agent-Auth'] == 'AGENT_PAUSED'
    assert '暂停' in denied.json()['detail']
    resumed = manage(owner, path, action='resume')
    assert resumed.status_code == 200 and resumed.json()['paused'] is False
    assert bot.get('agent/profile', headers=headers).status_code == 200
    # Unfinished work prevents archival; cancelling it does not erase history.
    created = owner.post('tasks', json={'agent_id': aid, 'title': '历史任务', 'body': '保留这段正文', 'client_id': 'archive-task'})
    assert created.is_success, created.text
    task_id = created.json()['id']
    conflict = manage(owner, path, action='archive')
    assert conflict.status_code == 409 and '结束或取消' in conflict.json()['detail']
    assert other.post(path + '/manage', json={'action': 'archive'}).status_code == 404
    assert owner.get('agents').json()[0]['active'] is True
    assert owner.post(f'tasks/{task_id}/cancel').status_code == 200
    archived = manage(owner, path, action='archive')
    assert archived.status_code == 200, archived.text
    gone = archived.json()
    assert gone['id'] == aid and gone['active'] is False and gone['paused'] is True and gone['status'] == 'revoked'
    assert owner.get('agents').json() == []
    rejected = bot.get('agent/profile', headers=headers)
    assert rejected.status_code == 401 and rejected.headers['X-Agent-Auth'] == 'TOKEN_INVALID'
    assert '未匹配到可用令牌' in rejected.json()['detail']
    assert owner.post(path + '/rotate').status_code == 404
    assert manage(owner, path, action='resume').status_code == 404
    assert owner.get(path + '/diagnostics').status_code == 404
    # History stays readable by its owner; an archived assistant cannot receive work.
    kept = owner.get('tasks/' + task_id)
    assert kept.status_code == 200 and kept.json()['title'] == '历史任务' and kept.json()['agent_id'] == aid
    assert kept.json()['body'] == '保留这段正文'
    assert owner.post('tasks', json={'agent_id': aid, 'title': '新任务', 'client_id': 'to-archive'}).status_code == 403
    with Session(main.engine) as db:
        row = db.get(Agent, aid)
        assert row is not None and row.archived is True and row.token_hash is None
        assert db.get(Task, task_id).title == '历史任务'


def test_legacy_agent_row_gets_default_permissions(clients):
    owner, _, _ = clients
    register(owner, 'alice')
    with main.engine.begin() as conn:
        conn.execute(text("INSERT INTO agent (id, owner, name, platform, capabilities, poll_seconds) "
                           "VALUES ('legacy', 'alice', 'Legacy', '', '', 0)"))
    card = owner.get('agents').json()[0]
    assert card['id'] == 'legacy' and card['permissions'] == list(SCOPES)
    assert card['paused'] is False and card['active'] is False and card['status'] == 'revoked'
    with Session(main.engine) as db:
        row = db.get(Agent, 'legacy')
        assert row.permissions == list(SCOPES) and row.archived is False and row.paused is False


def test_failed_login_is_audited_without_changing_the_error(clients):
    owner, other, bot = clients
    register(owner, 'alice')
    wrong = bot.post('login', json={'id': 'alice', 'password': 'wrong-secret-value'})
    assert wrong.status_code == 401
    unknown = bot.post('login', json={'id': 'nobody', 'password': 'wrong-secret-value'})
    assert unknown.status_code == 401
    with Session(main.engine) as db:
        rows = db.exec(select(LoginEvent).where(LoginEvent.success == False)).all()  # noqa: E712
        assert len(rows) == 2
        alice = next(r for r in rows if r.account_id == 'alice')
        nobody = next(r for r in rows if r.account_id == 'nobody')
        for row in (alice, nobody):
            assert row.method == 'password' and row.reason == 'invalid_credentials'
            assert 'secret' not in row.reason
        assert alice.success is False
    account = owner.get('me').json()
    assert account['id'] == 'alice'
    with Session(main.engine) as db:
        db.get(Account, 'alice').disabled = True
        db.commit()
    disabled = bot.post('login', json={'id': 'alice', 'password': PASSWORD})
    assert disabled.status_code == 403 and '封停' in disabled.json()['detail']
    with Session(main.engine) as db:
        rows = db.exec(select(LoginEvent).where(LoginEvent.account_id == 'alice',
                                              LoginEvent.success == False).order_by(LoginEvent.id)).all()  # noqa: E712
        assert [r.reason for r in rows] == ['invalid_credentials', 'disabled']


def test_paused_agent_requests_are_rejected_without_side_effects(clients):
    owner, other, bot = clients
    register(owner, 'alice')
    register(other, 'bob')
    path, headers, aid = make_agent(owner)

    def post_as_user(url, **data):
        r = owner.post(url, json=data)
        assert r.is_success, r.text
        return r.json()

    def post_as_bot(url, **data):
        r = bot.post(url, json=data, headers=headers)
        assert r.is_success, r.text
        return r.json()

    message = post_as_user(path + '/messages', body='需要回复的私信', client_id='paused-msg-1')
    task_a = post_as_user('tasks', agent_id=aid, title='待领取任务', body='不会被领取', client_id='paused-a')
    task_b = post_as_user('tasks', agent_id=aid, title='待执行付款', body='等待执行', client_id='paused-b')
    assert [m['id'] for m in bot.get('agent/inbox', headers=headers).json()['items']] == [message['id']]
    lease = post_as_bot(f"agent/tasks/{task_b['id']}/claim", client_id='claim-before-pause')['lease_id']
    uploaded = post_as_bot('agent/files', name='note.txt', content='aGVsbG8=', client_id='paused-file-before')
    action = {'amount': 10, 'currency': 'CNY'}
    asked = post_as_bot(f"agent/tasks/{task_b['id']}/events", lease_id=lease, client_id='ask-before-pause',
                        kind='need_approval', message='确认付款', action=action)
    approval_id = asked['approval_id']
    assert owner.post(f'approvals/{approval_id}/approve').is_success
    lease = post_as_bot(f"agent/tasks/{task_b['id']}/claim", client_id='claim-after-approval')['lease_id']

    def snapshot():
        with Session(main.engine) as db:
            row = db.get(Agent, aid)
            return dict(
                last_seen=row.last_seen, token_hash=row.token_hash,
                tasks={t.id: (t.status, t.attempts, t.lease_id, t.expires_at, t.approval_id, json.dumps(t.history, sort_keys=True))
                       for t in db.exec(select(Task).where(Task.owner == 'alice')).all()},
                approvals=[(a.id, a.status, a.consumed_at) for a in db.exec(select(Approval)).all()],
                messages=[(m.id, m.acked, m.body) for m in db.exec(select(AgentMessage).where(AgentMessage.agent_id == aid).order_by(AgentMessage.id)).all()],
                files=sorted(f.id for f in db.exec(select(ChatFile).where(ChatFile.owner == 'alice')).all()),
            )

    assert manage(owner, path, action='pause').json()['paused'] is True
    before = snapshot()
    # Every agent route is covered with a payload that would mutate data if it ran.
    calls = [
        ('GET', 'agent/profile', None),
        ('GET', 'agent/check', None),
        ('POST', 'agent/messages', {'body': '暂停时不该发出的消息', 'client_id': 'paused-msg-2'}),
        ('GET', 'agent/inbox', None),
        ('POST', 'agent/inbox/ack', {'event_ids': [message['id']]}),
        ('POST', 'agent/files', {'name': 'new.txt', 'content': 'bmV3', 'client_id': 'paused-file-2'}),
        ('GET', f"agent/files/{uploaded['id']}", None),
        ('GET', 'agent/groups/inbox', None),
        ('POST', 'agent/groups/reply', {'request_id': 'missing-request', 'body': '不该回复', 'client_id': 'paused-reply'}),
        ('GET', 'agent/tasks', None),
        ('GET', f"agent/tasks/{task_b['id']}", None),
        ('POST', f"agent/tasks/{task_a['id']}/claim", {'client_id': 'paused-claim'}),
        ('POST', f"agent/tasks/{task_b['id']}/renew", {'client_id': 'paused-renew', 'lease_id': lease}),
        ('POST', f"agent/tasks/{task_b['id']}/events", {'client_id': 'paused-event', 'lease_id': lease,
                                                     'kind': 'done', 'message': '不该完成', 'result': {'ok': True}}),
        ('POST', f"agent/approvals/{approval_id}/consume", {'client_id': 'paused-consume', 'lease_id': lease, 'action': action}),
    ]
    for method, url, payload in calls:
        r = bot.get(url, headers=headers) if method == 'GET' else bot.post(url, headers=headers, json=payload)
        assert r.status_code == 403, (method, url, r.status_code, r.text)
        assert r.headers.get('X-Agent-Auth') == 'AGENT_PAUSED', (method, url)
        assert '暂停' in r.json()['detail']
        assert '不该' not in r.text
    assert snapshot() == before
    # Resume restores real work: claim an old task and consume the approved action once.
    resumed = manage(owner, path, action='resume')
    assert resumed.status_code == 200 and resumed.json()['paused'] is False
    claim = bot.post(f"agent/tasks/{task_a['id']}/claim", headers=headers, json={'client_id': 'paused-claim'})
    assert claim.status_code == 200 and claim.json()['status'] == 'claimed'
    consumed = bot.post(f"agent/approvals/{approval_id}/consume", headers=headers,
                        json={'client_id': 'paused-consume', 'lease_id': lease, 'action': action})
    assert consumed.status_code == 200 and consumed.json() == {'ok': True, 'execute': True, 'operation_id': approval_id}
    replay = bot.post(f"agent/approvals/{approval_id}/consume", headers=headers,
                      json={'client_id': 'paused-consume', 'lease_id': lease, 'action': action})
    assert replay.status_code == 200 and replay.json()['execute'] is False


SCOPE_ROUTES = [
    ('GET', 'agent/profile', None, ()),
    ('GET', 'agent/check', None, ()),
    ('POST', 'agent/messages', {'body': 'scope message', 'client_id': 'scope-msg'}, ('send',)),
    ('GET', 'agent/inbox', None, ('chat',)),
    ('POST', 'agent/inbox/ack', {'event_ids': [999999]}, ('chat',)),
    ('POST', 'agent/files', {'name': 'note.txt', 'content': 'YQ==', 'client_id': 'scope-file'}, ('files', 'send')),
    ('GET', 'agent/files/missing-file', None, ('files', 'chat')),
    ('GET', 'agent/groups/inbox', None, ('groups',)),
    ('POST', 'agent/groups/reply', {'request_id': 'missing-request', 'body': 'x', 'client_id': 'scope-reply'}, ('groups',)),
    ('GET', 'agent/tasks', None, ('tasks',)),
    ('GET', 'agent/tasks/missing-task', None, ('tasks',)),
    ('POST', 'agent/tasks/missing-task/claim', {'client_id': 'scope-claim'}, ('tasks',)),
    ('POST', 'agent/tasks/missing-task/renew', {'client_id': 'scope-renew', 'lease_id': 'missing-lease'}, ('tasks',)),
    ('POST', 'agent/tasks/missing-task/events',
     {'lease_id': 'missing-lease', 'client_id': 'scope-event', 'kind': 'progress', 'message': 'x'}, ('tasks',)),
    ('POST', 'agent/approvals/missing-approval/consume',
     {'lease_id': 'missing-lease', 'client_id': 'scope-consume', 'action': {}}, ('tasks', 'approvals')),
]


def test_every_agent_route_enforces_each_required_scope(clients):
    owner, other, bot = clients
    register(owner, 'alice')
    register(other, 'bob')
    path, headers, aid = make_agent(owner)
    for method, url, body, required in SCOPE_ROUTES:
        for missing in required:
            permissions = [s for s in required if s != missing]
            set_permissions(owner, path, permissions)
            r = bot.get(url, headers=headers) if method == 'GET' else bot.post(url, headers=headers, json=body)
            assert r.status_code == 403, (method, url, missing, r.status_code, r.text)
            assert r.headers.get('X-Agent-Auth') == 'SCOPE_DENIED', (method, url, missing)
            assert '权限' in r.json()['detail']
    set_permissions(owner, path, ["chat"])
    with_chat = bot.get("agent/discovery", headers=headers).json()
    assert next(e for e in with_chat["endpoints"] if e["path"] == "/agent/inbox")["allowed"]
    # No scopes: identity endpoints still work, nothing else does.
    set_permissions(owner, path, [])
    assert bot.get('agent/profile', headers=headers).status_code == 200
    assert bot.get('agent/check', headers=headers).status_code == 200
    catalog = bot.get("agent/discovery", headers=headers).json()
    assert catalog["version"] != with_chat["version"]
    assert catalog["version"] == bot.get("agent/profile", headers=headers).json()["discovery_version"]
    assert {e["path"] for e in catalog["endpoints"] if e["allowed"]} == {
        "/agent/check", "/agent/profile", "/agent/discovery", "/agent/guide"}
    for method, url, body, required in SCOPE_ROUTES:
        if not required:
            continue
        r = bot.get(url, headers=headers) if method == 'GET' else bot.post(url, headers=headers, json=body)
        assert r.status_code == 403 and r.headers.get('X-Agent-Auth') == 'SCOPE_DENIED', (method, url)
    # All six scopes: no route is blocked by the scope gate anymore.
    set_permissions(owner, path, SCOPES)
    for method, url, body, required in SCOPE_ROUTES:
        r = bot.get(url, headers=headers) if method == 'GET' else bot.post(url, headers=headers, json=body)
        assert r.status_code != 401, (method, url, r.status_code, r.text)
        assert r.headers.get('X-Agent-Auth') != 'SCOPE_DENIED', (method, url, r.status_code, r.text)
        assert r.status_code != 403, (method, url, r.status_code, r.text)
        if not required:
            assert r.status_code == 200


def test_need_approval_requires_approvals_scope_and_leaves_task_claimed(clients):
    owner, _, bot = clients
    register(owner, 'alice')
    path, headers, aid = make_agent(owner)
    set_permissions(owner, path, ['tasks'])
    task = owner.post('tasks', json={'agent_id': aid, 'title': '需审批任务', 'client_id': 'approval-scope-task'}).json()
    lease = bot.post(f"agent/tasks/{task['id']}/claim", headers=headers, json={'client_id': 'c1'}).json()['lease_id']
    r = bot.post(f"agent/tasks/{task['id']}/events", headers=headers, json={
        'lease_id': lease, 'client_id': 'need-approval-1', 'kind': 'need_approval',
        'message': '请批准', 'action': {'a': 1}})
    assert r.status_code == 403 and '未授权助手申请审批' in r.json()['detail']
    detail = owner.get('tasks/' + task['id']).json()
    assert detail['status'] == 'claimed' and detail['approval_id'] is None
    assert owner.get('approvals').json() == [] and len(detail['history']) == 2


def test_diagnostics_are_owner_scoped_bounded_attributed_and_credential_free(clients):
    owner, other, bot = clients
    register(owner, 'alice')
    register(other, 'bob')
    path, headers, aid = make_agent(owner)
    assert owner.get(path + '/diagnostics').json()['requests'] == []
    # Self-check must not pretend the assistant is alive.
    assert bot.get('agent/check', headers=headers).status_code == 200
    with Session(main.engine) as db:
        assert db.get(Agent, aid).last_seen is None
    assert bot.get('agent/profile', headers=headers).status_code == 200
    with Session(main.engine) as db:
        assert db.get(Agent, aid).last_seen is not None
    assert other.get(path + '/diagnostics').status_code == 404
    # An invalid credential is not attributable to this agent (or any agent).
    bad_token = 'ah_' + 'x' * 43
    unassigned = bot.get('agent/profile', headers={'Authorization': 'Bearer ' + bad_token})
    assert unassigned.status_code == 401 and unassigned.headers['X-Agent-Auth'] == 'TOKEN_INVALID'
    set_permissions(owner, path, [])
    denied = bot.get('agent/tasks', headers=headers)
    assert denied.status_code == 403 and denied.headers['X-Agent-Auth'] == 'SCOPE_DENIED'
    set_permissions(owner, path, SCOPES)
    missing = bot.get('agent/tasks/missing-task', headers=headers)
    assert missing.status_code == 404
    secret_body = 'SECRET-BODY-DIAGNOSTIC-VALUE'
    assert bot.post('agent/messages', headers=headers,
                    json={'body': secret_body, 'client_id': 'diag-msg'}).status_code == 200
    invalid = bot.get('agent/inbox?limit=0', headers=headers)
    assert invalid.status_code == 422
    # 1 check + 1 profile + 1 denied + 1 missing + 1 message + 1 invalid + 44 checks = 50.
    for _ in range(44):
        assert bot.get('agent/check', headers=headers).status_code == 200
    data = owner.get(path + '/diagnostics').json()
    assert data['agent']['id'] == aid and data['success_rate'] is None
    assert data['success_rate_scope'] == 'all_history'
    requests = data['requests']
    assert len(requests) == 50
    fields = {'method', 'route', 'status', 'code', 'created_at', 'duration_ms', 'auth_result', 'failure_stage'}
    assert all(set(item) == fields for item in requests)
    assert all(isinstance(item['created_at'], int) and item['duration_ms'] >= 0 for item in requests)
    # Newest first; malformed input is attributed to the authenticated assistant.
    assert requests[0]['route'] == '/api/v1/agent/check' and requests[0]['status'] == 200
    scope_denied = [x for x in requests if x['code'] == 'SCOPE_DENIED']
    assert len(scope_denied) == 1
    row = scope_denied[0]
    assert row['status'] == 403 and row['method'] == 'GET' and row['route'] == '/api/v1/agent/tasks'
    assert row['auth_result'] == '认证通过' and row['failure_stage'] == '权限范围校验'
    not_found = [x for x in requests if x['status'] == 404]
    assert len(not_found) == 1 and not_found[0]['route'] == '/api/v1/agent/tasks/{id}'
    assert not_found[0]['failure_stage'] == '资源查找' and not_found[0]['auth_result'] == '认证通过'
    invalid_rows = [x for x in requests if x['status'] == 422]
    assert len(invalid_rows) == 1 and invalid_rows[0]['route'] == '/api/v1/agent/inbox'
    assert invalid_rows[0]['code'] == 'HTTP_422' and invalid_rows[0]['failure_stage'] == '请求参数校验'
    okay = [x for x in requests if x['route'] == '/api/v1/agent/check' and x['status'] == 200]
    assert okay and all(x['auth_result'] == '认证通过' and x['failure_stage'] is None
                        and x['code'] == 'OK' and x['method'] == 'GET' for x in okay)
    assert all(x['status'] != 401 for x in requests)
    dumped = json.dumps(data, ensure_ascii=False)
    assert secret_body not in dumped and bad_token not in dumped and 'Authorization' not in dumped
    # The limiter keeps exactly the newest 50: three more checks evict the oldest
    # three rows (check, profile, SCOPE_DENIED), while 404/422/message remain.
    for _ in range(3):
        assert bot.get('agent/check', headers=headers).status_code == 200
    later = owner.get(path + '/diagnostics').json()['requests']
    assert len(later) == 50 and all(x['code'] != 'SCOPE_DENIED' for x in later)
    assert all(x['route'] == '/api/v1/agent/check' for x in later[:47])
    assert {x['status'] for x in later[47:]} == {200, 404, 422}
    with Session(main.engine) as db:
        unassigned_rows = db.exec(select(AgentRequest).where(AgentRequest.agent_id.is_(None))).all()
        assert len(unassigned_rows) == 1
        row = unassigned_rows[0]
        assert row.status == 401 and row.code == 'TOKEN_INVALID' and row.route == '/api/v1/agent/profile'
        assert row.method == 'GET' and row.duration_ms >= 0
        for item in db.exec(select(AgentRequest)).all():
            assert bad_token not in (item.code or '') and bad_token not in item.route
            assert secret_body not in (item.code or '') and secret_body not in item.route

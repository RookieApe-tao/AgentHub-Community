"""Command-center aggregation: overview, agent cards, states and Beijing-day timeline."""
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, select

import main
import operations
from agents import Agent
from work import Task
from test_api import clients, register  # noqa: F401


CARD_KEYS = {
    'id', 'name', 'platform', 'capabilities', 'poll_seconds', 'status', 'paused',
    'permissions', 'active', 'last_seen', 'running', 'pending', 'failed', 'done',
    'success_rate', 'success_rate_scope', 'current_task', 'waiting_approval', 'approvals',
    'blocked', 'load', 'work_state', 'current_action', 'offline_minutes', 'offline_estimate',
}
COUNT_KEYS = {'online', 'total', 'paused', 'running', 'pending', 'approvals', 'done_today', 'issues'}
EVENT_KEYS = {'at', 'kind', 'action_label', 'actor_kind', 'actor_id', 'actor_name',
              'title', 'detail', 'message', 'task_id', 'agent_id'}


def make_agent(owner, name, aid, poll_seconds=0, last_seen=None):
    r = owner.post('agents', json={'name': name})
    assert r.is_success, r.text
    real = r.json()['agent']['id']
    if poll_seconds is not None:
        r = owner.post(f'agents/{real}/card', json={'name': name, 'platform': '', 'capabilities': '',
                                                  'poll_seconds': poll_seconds})
        assert r.is_success, r.text
    if isinstance(last_seen, (int, float)):
        last_seen = datetime.fromtimestamp(last_seen, UTC)
    with Session(main.engine) as db:
        row = db.get(Agent, real)
        row.id = aid
        row.last_seen = last_seen
        db.commit()
    return aid


def add_task(owner_id, aid, tid, *, title='任务', status='pending', history=(), created_at=0,
             deadline=None):
    with Session(main.engine) as db:
        db.add(Task(id=tid, owner=owner_id, agent_id=aid, title=title, body='', status=status,
                    history=list(history), created_at=created_at, deadline=deadline,
                    client_id='cc-' + tid))
        db.commit()


def ev(kind, at, message=''):
    return {'kind': kind, 'at': at, 'message': message}


def center(client):
    r = client.get('command-center')
    assert r.status_code == 200, r.text
    return r.json()


def test_center_overview_cards_states_and_detailed_timeline(clients, monkeypatch):
    owner, other, _ = clients
    me = register(owner, 'alice')
    bob = register(other, 'bob')
    now = int(datetime(2026, 12, 22, 4, 0, tzinfo=UTC).timestamp())  # 12:00 in Beijing
    midnight = now - 12 * 3600
    monkeypatch.setattr(operations, 'now_epoch', lambda: now)

    # Working, online: one running task and one task finished today (yesterday's creation events exist too).
    make_agent(owner, 'Work', 'a-work', poll_seconds=15, last_seen=now - 10)
    add_task(me['id'], 'a-work', 't-claim', title='执行构建', status='running', created_at=now - 320,
             history=[ev('pending', now - 310, '创建执行任务'), ev('claimed', now - 200, '助手领取'),
                      ev('started', now - 150, '开始执行')])
    add_task(me['id'], 'a-work', 't-work-done', title='已完成的发布', status='done', created_at=midnight - 100,
             history=[ev('pending', midnight - 100, '昨天创建'), ev('claimed', midnight - 50, '昨天领取'),
                      ev('done', now - 100, '发布完成')])
    # Manual assistant waiting for approval.
    make_agent(owner, 'Await', 'a-await', poll_seconds=0, last_seen=now - 300)
    add_task(me['id'], 'a-await', 't-approval', title='发布审批', status='need_approval', created_at=now - 100,
             history=[ev('need_approval', now - 50, '申请批准发布')])
    # Online assistant whose most recent task failed.
    make_agent(owner, 'Error', 'a-error', poll_seconds=15, last_seen=now - 5)
    add_task(me['id'], 'a-error', 't-failed', title='同步失败', status='failed', created_at=now - 30,
             history=[ev('failed', now - 20, '上游超时')])
    make_agent(owner, 'Idle', 'a-idle', poll_seconds=15, last_seen=now - 5)
    # Paused assistant keeps its task/load but is not online and reports paused.
    make_agent(owner, 'Paused', 'a-paused', poll_seconds=0, last_seen=now - 60)
    add_task(me['id'], 'a-paused', 't-paused-pending', title='待恢复任务', status='pending', created_at=now - 210,
             history=[ev('pending', now - 210, '创建待恢复任务')])
    r = owner.post('agents/a-paused/manage', json={'action': 'pause'})
    assert r.is_success, r.text
    # Offline assistant with an estimate; never-connected one without a numeric estimate.
    make_agent(owner, 'Offline', 'a-offline', poll_seconds=15, last_seen=now - 3600)
    make_agent(owner, 'Never', 'a-never', poll_seconds=0, last_seen=None)
    # Blocked assistant (issue) and an assistant with an overdue pending task (issue).
    make_agent(owner, 'Blocked', 'a-blocked', poll_seconds=0, last_seen=now - 120)
    add_task(me['id'], 'a-blocked', 't-blocked', title='等待上游', status='blocked', created_at=now - 80,
             history=[ev('blocked', now - 30, '依赖不可用')])
    make_agent(owner, 'Overdue', 'a-overdue', poll_seconds=0, last_seen=now - 120)
    add_task(me['id'], 'a-overdue', 't-overdue', title='逾期任务', status='pending', created_at=now - 500,
             deadline=now - 100, history=[ev('pending', now - 500, '创建逾期任务')])
    # Archived assistant with a completed and a failed task: all hidden from the default center view.
    make_agent(owner, 'Archived', 'a-archived', poll_seconds=0, last_seen=now - 100)
    add_task(me['id'], 'a-archived', 't-arch-done', title='归档前完成', status='done', created_at=now - 800,
             history=[ev('done', now - 10, '归档前完成')])
    add_task(me['id'], 'a-archived', 't-arch-failed', title='归档前失败', status='failed', created_at=now - 700,
             history=[ev('failed', now - 15, '归档前失败')])
    r = owner.post('agents/a-archived/manage', json={'action': 'archive'})
    assert r.is_success, r.text
    assert owner.get('tasks/t-arch-done').status_code == 200
    # Another owner's agent and its events must not leak into alice's center.
    make_agent(other, 'BobAgent', 'b-other', poll_seconds=0, last_seen=now - 5)
    add_task(bob['id'], 'b-other', 't-other-running', title='Bob 执行中', status='running', created_at=now - 100,
             history=[ev('pending', now - 100, '创建'), ev('claimed', now - 50, '领取')])
    add_task(bob['id'], 'b-other', 't-other-done', title='Bob 已完成', status='done', created_at=now - 90,
             history=[ev('pending', now - 90, '创建'), ev('done', now - 10, '完成')])

    data = center(owner)
    assert data['now'] == now
    assert set(data) == {'now', 'agents', 'counts', 'activities'}
    assert set(data['counts']) == COUNT_KEYS
    cards = {c['id']: c for c in data['agents']}
    assert set(cards) == {'a-work', 'a-await', 'a-error', 'a-idle', 'a-paused', 'a-offline',
                          'a-never', 'a-blocked', 'a-overdue'}
    assert 'a-archived' not in cards and 'b-other' not in cards
    assert all(set(c) == CARD_KEYS for c in cards.values())
    assert data['counts'] == {'online': 3, 'total': 9, 'paused': 1, 'running': 1, 'pending': 2,
                              'approvals': 1, 'done_today': 1, 'issues': 3}

    w = cards['a-work']
    assert w['status'] == 'online' and w['work_state'] == 'working'
    assert w['current_action'] == '正在执行：执行构建' and w['current_task'] == {'id': 't-claim', 'title': '执行构建'}
    assert w['running'] == 1 and w['pending'] == 0 and w['load'] == 1
    assert w['success_rate'] == 100.0 and w['success_rate_scope'] == 'all_history'
    assert w['done'] == 1 and w['failed'] == 0
    assert w['offline_minutes'] is None and w['offline_estimate'] is False
    assert w['permissions'] and w['paused'] is False and w['active'] is True

    a = cards['a-await']
    assert a['status'] == 'manual' and a['work_state'] == 'awaiting_approval'
    assert a['current_action'] == '等待审批：发布审批'
    assert a['waiting_approval'] == 1 and a['approvals'] == 1 and a['blocked'] == 0 and a['load'] == 1
    assert a['success_rate'] is None and a['success_rate_scope'] == 'all_history'
    assert a['done'] == 0 and a['failed'] == 0

    e = cards['a-error']
    assert e['status'] == 'online' and e['work_state'] == 'error'
    assert e['current_action'] == '最近任务失败：同步失败'
    assert e['failed'] == 1 and e['done'] == 0 and e['success_rate'] == 0.0 and e['load'] == 0

    i = cards['a-idle']
    assert i['work_state'] == 'idle' and i['current_action'] == '' and i['success_rate'] is None

    p = cards['a-paused']
    assert p['status'] == 'paused' and p['paused'] is True and p['work_state'] == 'paused'
    assert p['current_action'] == '' and p['pending'] == 1 and p['load'] == 1
    assert p['success_rate'] is None

    o = cards['a-offline']
    assert o['status'] == 'offline' and o['work_state'] == 'offline'
    assert o['offline_minutes'] == 60 and o['offline_estimate'] is True
    assert o['current_action'] == '' and o['success_rate'] is None

    n = cards['a-never']
    assert n['status'] == 'never' and n['work_state'] == 'offline'
    assert n['offline_minutes'] is None and n['offline_estimate'] is False

    b = cards['a-blocked']
    assert b['status'] == 'manual' and b['work_state'] == 'blocked'
    assert b['current_action'] == '已阻塞：等待上游' and b['blocked'] == 1 and b['load'] == 1
    assert b['success_rate'] is None

    overdue = cards['a-overdue']
    assert overdue['work_state'] == 'queued' and overdue['current_action'] == '待领取：逾期任务'
    assert overdue['pending'] == 1 and overdue['load'] == 1

    acts = data['activities']
    assert all(set(x) == EVENT_KEYS for x in acts)
    assert [x['at'] for x in acts] == [now - 20, now - 30, now - 50, now - 100, now - 150, now - 200,
                                      now - 210, now - 310, now - 500]
    assert all(x['task_id'] != 't-arch-done' and x['task_id'] != 't-arch-failed' for x in acts)
    assert all(x['agent_id'] not in {'a-archived', 'b-other'} for x in acts)
    assert not any(x['task_id'].startswith('t-other-') for x in acts)
    assert all(x['message'] == x['title'] for x in acts)
    failed, blocked, approval, done, started, claimed = acts[:6]
    assert (failed['kind'], failed['action_label']) == ('failed', '报告失败')
    assert failed['actor_kind'] == 'agent' and failed['actor_id'] == 'a-error' and failed['actor_name'] == 'Error'
    assert (failed['task_id'], failed['agent_id'], failed['title'], failed['detail']) == (
        't-failed', 'a-error', '同步失败', '上游超时')
    assert (blocked['kind'], blocked['action_label']) == ('blocked', '阻塞任务')
    assert (approval['kind'], approval['action_label']) == ('need_approval', '申请审批')
    assert approval['actor_id'] == 'a-await' and approval['actor_name'] == 'Await'
    assert (done['kind'], done['action_label'], done['task_id']) == ('done', '完成任务', 't-work-done')
    assert done['detail'] == '发布完成' and done['actor_name'] == 'Work'
    assert (started['kind'], started['action_label']) == ('started', '开始执行')
    assert (claimed['kind'], claimed['action_label']) == ('claimed', '领取任务')
    user_event = next(x for x in acts if x['task_id'] == 't-claim' and x['kind'] == 'pending')
    assert user_event['actor_kind'] == 'user' and user_event['actor_id'] == me['id']
    assert user_event['actor_name'] == me['name'] and user_event['action_label'] == '创建任务'
    assert user_event['detail'] == '创建执行任务' and user_event['at'] == now - 310

    # Bob's center only contains Bob's agent, task counts and events.
    bob_data = center(other)
    assert bob_data['counts'] == {'online': 0, 'total': 1, 'paused': 0, 'running': 1, 'pending': 0,
                                  'approvals': 0, 'done_today': 1, 'issues': 0}
    assert [c['id'] for c in bob_data['agents']] == ['b-other']
    assert bob_data['agents'][0]['work_state'] == 'working'
    assert bob_data['agents'][0]['current_action'] == '正在执行：Bob 执行中'
    assert all(x['agent_id'] == 'b-other' for x in bob_data['activities'])
    assert {x['task_id'] for x in bob_data['activities']} == {'t-other-running', 't-other-done'}


def test_center_beijing_day_boundary_all_history_success_and_40_event_limit(clients, monkeypatch):
    owner, _, _ = clients
    me = register(owner, 'alice')
    midnight = int(datetime(2026, 12, 22, 16, 0, tzinfo=UTC).timestamp())  # 2026-12-23 00:00 Beijing
    end = midnight + 24 * 3600
    now = end - 1  # last second of 2026-12-23 in Beijing
    monkeypatch.setattr(operations, 'now_epoch', lambda: now)
    assert operations.beijing_day_start(now) == midnight
    make_agent(owner, 'Timeline', 'a-time', poll_seconds=15, last_seen=now - 5)

    def task(tid, title, status, history, **extra):
        add_task(me['id'], 'a-time', tid, title=title, status=status, history=history,
                 created_at=midnight - 1000, **extra)

    # Previous Beijing day: completed, but neither done_today nor today's timeline.
    task('t-before', '昨日完成', 'done', [ev('done', midnight - 1, '昨日完成')])
    # Exact start of the Beijing day counts.
    task('t-at-start', '零点完成', 'done', [ev('done', midnight, '零点完成')])
    # Last second of the day counts; the first second of the next day does not.
    task('t-last-end', '日末完成', 'done', [ev('done', end - 1, '日末完成')])
    task('t-next-day', '次日完成', 'done', [ev('done', end, '次日完成')])
    # Overdue but done is not an issue; overdue and still pending is an issue (covered in the other test).
    task('t-done-overdue', '逾期但完成', 'done', [ev('done', now - 20, '完成')], deadline=now - 100)
    task('t-yesterday-failed', '昨日失败', 'failed', [ev('failed', midnight - 100, '失败')])
    task('t-today-failed', '今日失败', 'failed', [ev('failed', now - 5, '失败')])
    # Cancelled tasks never count as today's completions or issues, even with deadlines or a done event.
    task('t-cancelled-overdue', '已取消逾期', 'cancelled', [ev('cancelled', now - 10, '取消')], deadline=now - 100)
    task('t-cancelled-done', '取消的完成事件', 'cancelled', [ev('done', midnight + 10, '完成过')])
    # 50 progress events near the start of the day; together with the events above there are 56 today.
    many_history = [ev('progress', midnight + 100 + i, f'进度 {i}') for i in range(50)]
    task('t-many', '批量历史', 'pending', many_history)
    # Old out-of-day event on the pending task to ensure it does not affect today's totals.
    also_today = [
        {'at': midnight, 'kind': 'done', 'task_id': 't-at-start'},
        {'at': end - 1, 'kind': 'done', 'task_id': 't-last-end'},
        {'at': now - 20, 'kind': 'done', 'task_id': 't-done-overdue'},
        {'at': now - 5, 'kind': 'failed', 'task_id': 't-today-failed'},
        {'at': now - 10, 'kind': 'cancelled', 'task_id': 't-cancelled-overdue'},
        {'at': midnight + 10, 'kind': 'done', 'task_id': 't-cancelled-done'},
    ] + [{'at': midnight + 100 + i, 'kind': 'progress', 'task_id': 't-many'} for i in range(50)]
    expected = sorted(also_today, key=lambda e: -e['at'])[:40]

    data = center(owner)
    cards = {c['id']: c for c in data['agents']}
    card = cards['a-time']
    # 5 done + 2 failed over all history: yesterday's done and failed still affect the all-history rate.
    assert card['done'] == 5 and card['failed'] == 2 and card['pending'] == 1
    assert card['success_rate'] == 71.4 and card['success_rate_scope'] == 'all_history'
    assert card['work_state'] == 'queued' and card['current_action'] == '待领取：批量历史'
    assert card['load'] == 1
    assert data['counts'] == {'online': 1, 'total': 1, 'paused': 0, 'running': 0, 'pending': 1,
                              'approvals': 0, 'done_today': 3, 'issues': 2}
    acts = data['activities']
    assert len(acts) == 40
    assert [(x['at'], x['kind'], x['task_id']) for x in acts] == [
        (e['at'], e['kind'], e['task_id']) for e in expected]
    assert all(midnight <= x['at'] < end for x in acts)
    assert all(set(x) == EVENT_KEYS for x in acts)
    assert all(x['at'] <= now for x in acts)
    # The earliest today events (midnight and midnight+10) are pushed out by the 40-item cap.
    assert all(x['task_id'] != 't-before' and x['task_id'] != 't-next-day' and x['task_id'] != 't-yesterday-failed'
               for x in acts)
    assert all(x['task_id'] != 't-at-start' for x in acts)
    assert any(x['task_id'] == 't-many' and x['action_label'] == '更新进度' for x in acts)
    assert acts[0]['at'] == end - 1 and acts[0]['action_label'] == '完成任务'
    assert acts[1]['kind'] == 'failed' and acts[1]['action_label'] == '报告失败'
    assert acts[2]['kind'] == 'cancelled' and acts[2]['action_label'] == '取消任务'


def test_center_requires_login_and_returns_no_token_material(clients):
    owner, _, _ = clients
    register(owner, 'alice')
    # TestClient without the session cookie cannot read the owner-scoped aggregate.
    from fastapi.testclient import TestClient
    with TestClient(main.app, base_url='https://testserver/api/v1/') as anonymous:
        assert anonymous.get('command-center').status_code == 401
    data = center(owner)
    # No credentials, hashes or lease secrets appear anywhere in the aggregate payload.
    text = str(data)
    for forbidden in ('token_hash', 'lease_id', 'client_id', 'authorization', 'Bearer ', 'ah_'):
        assert forbidden not in text, forbidden

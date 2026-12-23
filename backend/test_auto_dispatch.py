"""Private-task auto assignment: eligibility, ordering, idempotency and races."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

import main
from agents import Agent, SCOPES
from work import Task
from test_api import clients, register  # noqa: F401


def new_agent(owner, name, aid, poll_seconds=None):
    r = owner.post('agents', json={'name': name})
    assert r.is_success, r.text
    body = r.json()
    real = body['agent']['id']
    if poll_seconds is not None:
        r = owner.post(f'agents/{real}/card', json={'name': name, 'platform': '', 'capabilities': '',
                                                  'poll_seconds': poll_seconds})
        assert r.is_success, r.text
    with Session(main.engine) as db:
        row = db.get(Agent, real)
        row.id = aid
        db.commit()
    return {'id': aid, 'path': f'agents/{aid}', 'headers': {'Authorization': 'Bearer ' + body['token']}}


def set_last_seen(aid, value):
    with Session(main.engine) as db:
        row = db.get(Agent, aid)
        row.last_seen = value
        db.commit()


def auto(owner, client_id, **extra):
    return owner.post('tasks', json={'agent_id': 'auto', 'title': '自动任务', 'client_id': client_id, **extra})


def task_rows(owner='alice'):
    with Session(main.engine) as db:
        return db.exec(select(Task).where(Task.owner == owner)).all()


def test_auto_prefers_lowest_load_then_recent_contact(clients):
    owner, _, _ = clients
    register(owner, 'alice')
    new_agent(owner, 'Alpha', 'a')
    new_agent(owner, 'Bravo', 'b')
    new_agent(owner, 'Charlie', 'c')
    base = datetime.now(UTC)
    set_last_seen('a', base - timedelta(minutes=5))
    set_last_seen('b', base - timedelta(minutes=1))
    set_last_seen('c', base - timedelta(minutes=1))
    # A has one explicit pending task; B and C are idle with equal contact time.
    occupied = owner.post('tasks', json={'agent_id': 'a', 'title': '占用 A', 'client_id': 'load-a'})
    assert occupied.is_success, occupied.text
    first = auto(owner, 'auto-1')
    assert first.status_code == 200, first.text
    assert first.json()['agent_id'] == 'b'
    second = auto(owner, 'auto-2')
    assert second.status_code == 200 and second.json()['agent_id'] == 'c'
    # All three have load 1. B and C contacted more recently than A; B has the lower id.
    third = auto(owner, 'auto-3')
    assert third.status_code == 200 and third.json()['agent_id'] == 'b'
    tasks = task_rows()
    assert len(tasks) == 4
    assert Counter(t.agent_id for t in tasks) == {'a': 1, 'b': 2, 'c': 1}
    auto_tasks = [t for t in tasks if t.client_id.startswith('auto-')]
    assert len(auto_tasks) == 3
    assert all(t.status == 'pending' and t.history[0]['kind'] == 'pending' and t.history[0]['automatic'] is True
               for t in auto_tasks)
    assert all('自动指派给' in t.history[0]['message'] for t in auto_tasks)


def test_auto_breaks_equal_load_and_contact_by_agent_id(clients):
    owner, _, _ = clients
    register(owner, 'alice')
    # Insertion order is intentionally different from id order.
    new_agent(owner, 'Zed', 'c')
    new_agent(owner, 'Amy', 'a')
    new_agent(owner, 'Moe', 'b')
    same = datetime.now(UTC) - timedelta(minutes=2)
    for aid in ('a', 'b', 'c'):
        set_last_seen(aid, same)
    first = auto(owner, 'tie-1')
    assert first.status_code == 200, first.text
    assert first.json()['agent_id'] == 'a'
    second = auto(owner, 'tie-2')
    assert second.status_code == 200 and second.json()['agent_id'] in {'b', 'c'}
    assert Counter(t.agent_id for t in task_rows()) == {'a': 1, second.json()['agent_id']: 1}


def test_auto_only_considers_owner_unarchived_unpaused_online_or_manual_agents_with_tasks(clients):
    owner, other, bot = clients
    register(owner, 'alice')
    register(other, 'bob')
    now = datetime.now(UTC)
    eligible = new_agent(owner, 'Eligible', 'm-eligible')
    set_last_seen(eligible['id'], now - timedelta(minutes=2))
    paused = new_agent(owner, 'Paused', 'a-paused')
    set_last_seen(paused['id'], now)
    assert owner.post(paused['path'] + '/manage', json={'action': 'pause'}).is_success
    archived = new_agent(owner, 'Archived', 'a-archived')
    set_last_seen(archived['id'], now)
    assert owner.post(archived['path'] + '/manage', json={'action': 'archive'}).is_success
    no_scope = new_agent(owner, 'NoTasks', 'a-noscope')
    r = owner.post(no_scope['path'] + '/manage', json={'action': 'permissions',
                                                    'permissions': [s for s in SCOPES if s != 'tasks']})
    assert r.is_success, r.text
    set_last_seen(no_scope['id'], now)
    never = new_agent(owner, 'Never', 'a-never')
    old_manual = new_agent(owner, 'OldManual', 'a-old')
    set_last_seen(old_manual['id'], now - timedelta(hours=25))
    delayed = new_agent(owner, 'Delayed', 'a-delayed', poll_seconds=15)
    set_last_seen(delayed['id'], now - timedelta(seconds=45))
    poll_offline = new_agent(owner, 'PollOffline', 'a-polloff', poll_seconds=15)
    set_last_seen(poll_offline['id'], now - timedelta(hours=2))
    revoked = new_agent(owner, 'Revoked', 'a-revoked')
    set_last_seen(revoked['id'], now)
    assert owner.post(revoked['path'] + '/revoke').is_success
    # Another owner's fresh agent has an id sorting before ours; ownership must still win.
    theirs = new_agent(other, 'Theirs', '0-theirs')
    set_last_seen(theirs['id'], now - timedelta(hours=23, minutes=59))
    first = auto(owner, 'eligible-1')
    assert first.status_code == 200, first.text
    assert first.json()['agent_id'] == 'm-eligible'
    # Manual agents remain eligible just under 24 hours, but the auto task load changes ranking.
    other_auto = other.post('tasks', json={'agent_id': 'auto', 'title': '另一个所有者', 'client_id': 'their-auto'})
    assert other_auto.status_code == 200, other_auto.text
    assert other_auto.json()['agent_id'] == '0-theirs'
    assert task_rows('bob') and task_rows('bob')[0].agent_id == '0-theirs'
    # Ineligible assistants cannot be targeted explicitly either.
    for item in (paused, archived, no_scope, revoked):
        r = owner.post('tasks', json={'agent_id': item['id'], 'title': '不可执行', 'client_id': 'x-' + item['id']})
        assert r.status_code == 403, (item['id'], r.status_code, r.text)
    assert len(task_rows()) == 1


def test_auto_retry_is_idempotent_and_never_reselects(clients):
    owner, _, _ = clients
    register(owner, 'alice')
    new_agent(owner, 'Alpha', 'a')
    new_agent(owner, 'Bravo', 'b')
    base = datetime.now(UTC)
    set_last_seen('a', base - timedelta(minutes=5))
    set_last_seen('b', base - timedelta(minutes=1))
    payload = {'agent_id': 'auto', 'title': '幂等任务', 'body': '一次创建', 'client_id': 'idem'}
    first = owner.post('tasks', json=payload)
    assert first.status_code == 200, first.text
    task = first.json()
    assert task['agent_id'] == 'b'
    # Make B busy and introduce a fresher idle candidate. A retry must still return B's task.
    busy = owner.post('tasks', json={'agent_id': 'b', 'title': '占用 B', 'client_id': 'load-b'})
    assert busy.is_success, busy.text
    new_agent(owner, 'Charlie', 'c')
    set_last_seen('c', datetime.now(UTC))
    for _ in range(2):
        retry = owner.post('tasks', json=payload)
        assert retry.status_code == 200, retry.text
        assert retry.json()['id'] == task['id'] and retry.json()['agent_id'] == 'b'
    rows = task_rows()
    assert len(rows) == 2 and sum(t.client_id == 'idem' for t in rows) == 1
    original = next(t for t in rows if t.client_id == 'idem')
    assert original.history[0]['automatic'] is True and len(original.history) == 1
    for change in ({'title': '改标题'}, {'body': '改正文'}, {'priority': 'urgent'}):
        assert owner.post('tasks', json={**payload, **change}).status_code == 409
    # The same client_id with a different allocation mode is a conflicting request.
    assert owner.post('tasks', json={**payload, 'agent_id': 'b'}).status_code == 409
    assert len(task_rows()) == 2
    # A fresh client_id performs a fresh selection and prefers the idle, freshest C.
    nxt = owner.post('tasks', json={**payload, 'client_id': 'idem-next'})
    assert nxt.status_code == 200, nxt.text
    assert nxt.json()['agent_id'] == 'c' and nxt.json()['id'] != task['id']
    assert len(task_rows()) == 3


def test_auto_without_candidates_returns_409_creates_nothing_and_group_auto_is_422(clients):
    owner, _, _ = clients
    register(owner, 'alice')
    for i in range(3):
        r = owner.post('tasks', json={'agent_id': 'auto', 'title': '无候选', 'client_id': f'none-{i}'})
        assert r.status_code == 409 and '没有可自动派单的助手' in r.json()['detail']
        assert owner.get('tasks').json() == []
    only = new_agent(owner, 'Only', 'only')
    assert owner.post(only['path'] + '/manage', json={'action': 'pause'}).is_success
    r = auto(owner, 'none-paused')
    assert r.status_code == 409 and owner.get('tasks').json() == []
    assert owner.post(only['path'] + '/manage', json={'action': 'resume'}).is_success
    assert owner.post(only['path'] + '/manage', json={'action': 'archive'}).is_success
    r = auto(owner, 'none-archived')
    assert r.status_code == 409 and owner.get('tasks').json() == []
    new_agent(owner, 'Ready', 'ready')
    set_last_seen('ready', datetime.now(UTC))
    r = auto(owner, 'group-auto', group_id='group-1')
    assert r.status_code == 422 and '群任务需指定助手' in r.json()['detail']
    assert owner.get('tasks').json() == []
    assert task_rows() == []
    r = auto(owner, 'none-ready')
    assert r.status_code == 200, r.text
    assert r.json()['agent_id'] == 'ready' and r.json()['group_id'] is None
    assert len(owner.get('tasks').json()) == 1


def test_auto_serializes_concurrent_creates_without_duplicates_or_imbalance(clients):
    owner, _, _ = clients
    register(owner, 'alice')
    new_agent(owner, 'Alpha', 'a')
    new_agent(owner, 'Bravo', 'b')
    same = datetime.now(UTC) - timedelta(minutes=1)
    set_last_seen('a', same)
    set_last_seen('b', same)
    cookie = owner.cookies[main.COOKIE]

    def send(payload):
        # One TestClient per thread; the session cookie comes from the fixture's user.
        with TestClient(main.app, base_url='https://testserver/api/v1/') as client:
            r = client.post('tasks', json=payload, headers={'Cookie': f'{main.COOKIE}={cookie}'})
            return r.status_code, r.json()

    def run(payloads):
        with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
            return list(pool.map(send, payloads))

    duplicate = {'agent_id': 'auto', 'title': '同号并发', 'client_id': 'same-concurrent'}
    responses = run([duplicate] * 6)
    assert all(status == 200 for status, _ in responses), responses
    assert len({body['id'] for _, body in responses}) == 1
    assert len([t for t in task_rows() if t.client_id == 'same-concurrent']) == 1
    assert len(task_rows()) == 1
    payloads = [{'agent_id': 'auto', 'title': f'并发-{i}', 'client_id': f'parallel-{i}'} for i in range(6)]
    responses = run(payloads)
    assert all(status == 200 for status, _ in responses), responses
    assert len({body['id'] for _, body in responses}) == 6
    allocated = Counter(body['agent_id'] for _, body in responses)
    assert set(allocated) == {'a', 'b'} and max(allocated.values()) - min(allocated.values()) <= 1, allocated
    rows = task_rows()
    assert len(rows) == 7
    total = Counter(t.agent_id for t in rows)
    assert set(total) == {'a', 'b'} and max(total.values()) - min(total.values()) <= 1, total

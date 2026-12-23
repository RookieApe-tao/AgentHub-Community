"""Pure invariants for request diagnostics, workload stats and center state."""
import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import operations


def task(id, status, title='任务'):
    return SimpleNamespace(id=id, status=status, title=title)


def test_beijing_day_boundary():
    zone = ZoneInfo('Asia/Shanghai')
    midnight = int(datetime(2026, 12, 22, tzinfo=zone).timestamp())
    assert operations.beijing_day_start(midnight) == midnight
    assert operations.beijing_day_start(midnight + operations.DAY - 1) == midnight
    assert operations.beijing_day_start(midnight - 1) == midnight - operations.DAY
    # 16:00 UTC is already the next calendar day in Beijing (UTC+8).
    utc_midnight = int(datetime(2026, 12, 21, 16, tzinfo=UTC).timestamp())
    assert utc_midnight == midnight
    assert operations.beijing_day_start(int(datetime(2026, 12, 21, 15, 59, 59, tzinfo=UTC).timestamp())) == midnight - operations.DAY


def test_summarize_success_rate_scope_and_load():
    empty = operations.summarize([])
    assert empty['success_rate'] is None
    assert empty['success_rate_scope'] == 'all_history'
    assert empty['load'] == 0 and empty['running'] == 0 and empty['current_task'] is None
    # Failed-only history has terminal samples: 0%, not missing data.
    assert operations.summarize([task(1, 'failed')])['success_rate'] == 0.0
    rows = [task(1, 'done'), task(2, 'done'), task(3, 'failed'), task(4, 'claimed', '执行中'),
            task(5, 'running'), task(6, 'pending'), task(7, 'need_approval'), task(8, 'blocked'),
            task(9, 'cancelled')]
    summary = operations.summarize(rows)
    assert summary['done'] == 2 and summary['failed'] == 1
    assert summary['success_rate'] == 66.7 and summary['success_rate_scope'] == 'all_history'
    assert summary['running'] == 2 and summary['pending'] == 1
    assert summary['waiting_approval'] == summary['approvals'] == 1
    assert summary['blocked'] == 1 and summary['load'] == 5
    # current_task only reflects claimed/running, not pending work.
    assert summary['current_task'] == {'id': 4, 'title': '执行中'}
    assert operations.summarize([task(1, 'done'), task(2, 'failed')])['success_rate'] == 50.0
    assert operations.summarize([task(1, 'done'), task(2, 'failed'), task(3, 'failed')])['success_rate'] == 33.3
    assert operations.summarize([task(1, 'done')])['success_rate'] == 100.0
    assert operations.summarize([task(1, 'done'), task(2, 'pending')])['load'] == 1


def test_work_state_precedence_and_error_boundary():
    def agent(token='hash', paused=False):
        return SimpleNamespace(token_hash=token, paused=paused, last_seen=None)

    assert operations.work_state(agent(token=None), [task(1, 'claimed')], 'online') == 'revoked'
    assert operations.work_state(agent(paused=True), [task(1, 'claimed')], 'online') == 'paused'
    assert operations.work_state(agent(), [task(1, 'need_approval'), task(2, 'running')], 'online') == 'working'
    assert operations.work_state(agent(), [task(1, 'blocked'), task(2, 'claimed')], 'online') == 'working'
    assert operations.work_state(agent(), [task(1, 'pending'), task(2, 'need_approval')], 'online') == 'awaiting_approval'
    assert operations.work_state(agent(), [task(1, 'pending'), task(2, 'blocked')], 'online') == 'blocked'
    assert operations.work_state(agent(), [task(1, 'pending')], 'online') == 'queued'
    # Error needs the newest task to be failed AND no active work left.
    assert operations.work_state(agent(), [task(3, 'failed'), task(2, 'done')], 'online') == 'error'
    assert operations.work_state(agent(), [task(3, 'failed')], 'offline') == 'error'
    assert operations.work_state(agent(), [task(3, 'done'), task(2, 'failed')], 'online') == 'idle'
    assert operations.work_state(agent(), [], 'offline') == 'offline'
    assert operations.work_state(agent(), [], 'delayed') == 'offline'
    assert operations.work_state(agent(), [], 'never') == 'offline'
    assert operations.work_state(agent(), [task(1, 'done')], 'online') == 'idle'
    assert operations.work_state(agent(), [task(1, 'cancelled')], 'manual') == 'idle'


def test_current_action_matches_state():
    tasks = [task(1, 'pending', '待办'), task(2, 'failed', '旧失败'), task(3, 'need_approval', '等批准'),
             task(4, 'blocked', '阻塞标题'), task(5, 'claimed', '正在跑')]
    assert operations.current_action('working', tasks) == '正在执行：正在跑'
    assert operations.current_action('awaiting_approval', tasks) == '等待审批：等批准'
    assert operations.current_action('blocked', tasks) == '已阻塞：阻塞标题'
    assert operations.current_action('queued', tasks) == '待领取：待办'
    assert operations.current_action('error', [task(1, 'failed', '旧失败')]) == '最近任务失败：旧失败'
    for state in ('idle', 'offline', 'paused', 'revoked'):
        assert operations.current_action(state, tasks) == ''


def test_offline_minutes_are_estimates_from_last_seen():
    now = 1_800_000_000
    seen = datetime.fromtimestamp(now - 125, UTC)
    agent = SimpleNamespace(last_seen=seen)
    assert operations.offline_minutes(agent, 'offline', now) == 2
    assert operations.offline_minutes(agent, 'delayed', now) == 2
    assert operations.offline_minutes(agent, 'online', now) is None
    assert operations.offline_minutes(agent, 'manual', now) is None
    assert operations.offline_minutes(agent, 'paused', now) is None
    assert operations.offline_minutes(SimpleNamespace(last_seen=None), 'offline', now) is None
    assert operations.offline_minutes(SimpleNamespace(last_seen=datetime.fromtimestamp(now + 60, UTC)), 'offline', now) == 0


def test_event_entry_actor_and_labels():
    task_row = SimpleNamespace(id=7, title='发布版本', agent_id='a1')
    user = SimpleNamespace(id='alice', name='Alice')
    names = {'a1': 'Muse'}
    done = operations.event_entry(task_row, {'kind': 'done', 'at': 100, 'message': '完成发布'}, user, names)
    assert done['at'] == 100 and done['kind'] == 'done' and done['action_label'] == '完成任务'
    assert done['actor_kind'] == 'agent' and done['actor_id'] == 'a1' and done['actor_name'] == 'Muse'
    assert done['title'] == '发布版本' and done['detail'] == '完成发布' and done['message'] == '发布版本'
    assert done['task_id'] == 7 and done['agent_id'] == 'a1'
    approved = operations.event_entry(task_row, {'kind': 'approved', 'at': 50, 'message': '同意'}, user, names)
    assert approved['actor_kind'] == 'user' and approved['actor_id'] == 'alice' and approved['actor_name'] == 'Alice'
    assert approved['action_label'] == '批准操作'
    unknown = operations.event_entry(task_row, {'kind': 'mystery'}, user, names)
    assert unknown['actor_kind'] == 'system' and unknown['actor_id'] is None and unknown['actor_name'] == '系统'
    assert unknown['at'] == 0 and unknown['action_label'] == 'mystery'
    assert operations.event_entry(task_row, {'kind': 'done', 'at': 1}, user, {})['actor_name'] == '助手'


def test_request_outcome_matrix():
    def outcome(status, code=''):
        return operations.request_outcome(SimpleNamespace(status=status, code=code))

    assert outcome(200, 'OK') == {'auth_result': '认证通过', 'failure_stage': None}
    assert outcome(204)['failure_stage'] is None
    assert outcome(401, 'TOKEN_INVALID') == {'auth_result': '未通过令牌认证', 'failure_stage': '令牌认证'}
    assert outcome(401, 'AUTH_MISSING') == {'auth_result': '未通过令牌认证', 'failure_stage': '令牌认证'}
    assert outcome(403, 'SCOPE_DENIED') == {'auth_result': '认证通过', 'failure_stage': '权限范围校验'}
    assert outcome(403, 'AGENT_PAUSED') == {'auth_result': '认证通过', 'failure_stage': '助手状态校验'}
    assert outcome(403, 'HTTP_403')['failure_stage'] == '业务校验'
    assert outcome(404, 'HTTP_404')['failure_stage'] == '资源查找'
    assert outcome(422, 'HTTP_422')['failure_stage'] == '请求参数校验'
    assert outcome(429, 'HTTP_429')['failure_stage'] == '请求频率限制'
    assert outcome(500, 'HTTP_500')['failure_stage'] == '服务端处理'
    assert outcome(503, 'HTTP_503')['failure_stage'] == '服务端处理'
    assert outcome(409, 'HTTP_409')['failure_stage'] == '业务校验'
    assert outcome(409, 'SCOPE_DENIED')['failure_stage'] == '权限范围校验'


def test_record_request_never_breaks_business_request():
    class Broken:
        def begin(self):
            raise RuntimeError('diagnostics database is down')

    # Attach directly: TestClient lifespans may reconfigure uvicorn's propagation.
    records = []

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    banner = logging.getLogger('uvicorn.error')
    handler = Capture()
    was_disabled, old_level = banner.disabled, banner.level
    # Alembic's fileConfig (run by earlier TestClient fixtures) disables existing loggers.
    banner.disabled = False
    if banner.getEffectiveLevel() > logging.WARNING:
        banner.setLevel(logging.WARNING)
    banner.addHandler(handler)
    try:
        assert operations.record_request(Broken(), agent_id=None, route='/api/v1/agent/check',
                                         method='GET', status=200, code='OK', created_at=1, duration_ms=1) is None
    finally:
        banner.removeHandler(handler)
        banner.disabled, banner.level = was_disabled, old_level
    assert records == ['Cannot store agent request metadata']

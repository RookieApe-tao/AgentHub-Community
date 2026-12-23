export type CenterTone =
  | 'run' | 'wait' | 'bad' | 'idle' | 'off' | 'pause' | 'info' | 'good' | 'neutral'

export type CenterAgentState =
  | 'approval' | 'error' | 'blocked' | 'working' | 'queued' | 'delayed'
  | 'idle' | 'paused' | 'offline' | 'never' | 'revoked' | 'unknown'

export type AgentAction = 'approval' | 'tasks' | null
export type CenterActorKind = 'user' | 'agent' | 'system' | 'unknown'

export type CenterTask = {id: string; title: string}

export type CenterAgent = {
  id: string
  name: string
  connection: string
  active: boolean
  paused: boolean
  lastSeenMs: number | null
  running?: number
  pending?: number
  waitingApproval?: number
  blocked?: number
  done?: number
  failed?: number
  load?: number
  successRate?: number | null
  currentTask: CenterTask | null
  currentAction: string
  offlineMinutes: number | null
  offlineEstimated: boolean
  stateKey: CenterAgentState
  stateLabel: string
  tone: CenterTone
  sortRank: number
  info: string
  cta: AgentAction
}

export type CenterActivity = {
  key: string
  atMs: number | null
  time: string
  dateTime: string | null
  kind: string
  action: string
  tone: CenterTone
  actorKind: CenterActorKind
  actorId: string
  actorName: string
  title: string
  detail: string
  taskId: string | null
  agentId: string | null
  clickable: 'task' | 'agent' | null
}

export type CenterCounts = {
  online?: number
  total?: number
  running?: number
  pending?: number
  approvals?: number
  doneToday?: number
  issues?: number
  paused?: number
}

export type CenterView = {
  nowMs: number
  agents: CenterAgent[]
  counts: CenterCounts
  activities: CenterActivity[]
}

type StateMeta = {key: CenterAgentState; label: string; tone: CenterTone; rank: number}

const WORK_STATES: Record<string, StateMeta> = {
  awaiting_approval: {key: 'approval', label: '等待审批', tone: 'wait', rank: 0},
  error: {key: 'error', label: '异常', tone: 'bad', rank: 1},
  blocked: {key: 'blocked', label: '已阻塞', tone: 'bad', rank: 2},
  working: {key: 'working', label: '执行中', tone: 'run', rank: 3},
  queued: {key: 'queued', label: '待领取', tone: 'info', rank: 4},
  delayed: {key: 'delayed', label: '同步延迟', tone: 'wait', rank: 5},
  idle: {key: 'idle', label: '空闲', tone: 'idle', rank: 6},
  paused: {key: 'paused', label: '已暂停', tone: 'pause', rank: 7},
  offline: {key: 'offline', label: '离线', tone: 'off', rank: 8},
  never: {key: 'never', label: '尚未连接', tone: 'off', rank: 9},
  revoked: {key: 'revoked', label: '已吊销', tone: 'off', rank: 10},
  unknown: {key: 'unknown', label: '状态未知', tone: 'neutral', rank: 11},
}

const ACTION_BY_KIND: Record<string, string> = {
  pending: '创建任务', created: '创建任务', claimed: '领取任务', started: '开始执行',
  progress: '更新进度', done: '完成', failed: '执行失败', blocked: '任务阻塞',
  need_approval: '请求审批', approved: '批准操作', rejected: '拒绝操作',
  expired: '已过期', cancelled: '取消任务', resume: '恢复任务', renew: '续租',
  consumed: '核销授权',
}

const TONE_BY_KIND: Record<string, CenterTone> = {
  pending: 'info', created: 'info', claimed: 'run', started: 'run', progress: 'run',
  renew: 'run', consumed: 'run', done: 'good', approved: 'good', resume: 'info',
  need_approval: 'wait', blocked: 'wait', expired: 'wait',
  failed: 'bad', rejected: 'neutral', cancelled: 'neutral',
}

// Legacy /api/v1/command-center activities carried only kind, task title and agent_id.
// These verbs are written by the owner (or by server expiry), not reported by an agent.
const LEGACY_ACTOR: Record<string, 'user' | 'system'> = {
  pending: 'user', created: 'user', approved: 'user', rejected: 'user',
  cancelled: 'user', resume: 'user', expired: 'system',
}

const AVATAR_COLORS = ['#1f6f78', '#42628c', '#875639', '#685392', '#3d7255', '#874c5b']
const BEIJING_OFFSET_MS = 8 * 3600 * 1000
const DAY_MS = 86400000
const MAX_ACTIVITIES = 40

const timeFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
const clockFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})
const monthDayFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', month: 'long', day: 'numeric',
})
const weekdayFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', weekday: 'short',
})

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function asText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function asNumber(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

function asCount(value: unknown): number | undefined {
  const n = asNumber(value)
  return n === undefined || n < 0 ? undefined : Math.round(n)
}

export function parseInstant(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value < 1e11 ? value * 1000 : value
  }
  const text = asText(value)
  if (!text) return null
  if (/^\d+(\.\d+)?$/.test(text)) {
    const n = Number(text)
    return n < 1e11 ? n * 1000 : n
  }
  const parsed = Date.parse(text)
  return Number.isFinite(parsed) ? parsed : null
}

export function beijingDayKey(ms: number): number {
  return Math.floor((ms + BEIJING_OFFSET_MS) / DAY_MS)
}

export function formatTime(ms: number): string {
  return timeFormat.format(new Date(ms))
}

export function formatClock(ms: number): string {
  return clockFormat.format(new Date(ms))
}

export function formatDayLabel(ms: number, referenceMs: number): string {
  const today = beijingDayKey(ms) === beijingDayKey(referenceMs)
  return `${monthDayFormat.format(new Date(ms))} · ${weekdayFormat.format(new Date(ms))}${today ? '（今日）' : ''}`
}

export function formatRate(rate: number | null | undefined): string {
  if (rate === null || rate === undefined || !Number.isFinite(rate)) return '—'
  return `${Number.isInteger(rate) ? rate : rate.toFixed(1).replace(/\.0$/, '')}%`
}

export function formatMinutes(minutes: number): string {
  const m = Math.max(0, Math.floor(minutes))
  if (m < 1) return '不足 1 分钟'
  if (m < 60) return `${m} 分钟`
  if (m < 1440) {
    const hours = Math.floor(m / 60)
    const rest = m % 60
    return rest ? `${hours} 小时 ${rest} 分钟` : `${hours} 小时`
  }
  const days = Math.floor(m / 1440)
  const hours = Math.floor((m % 1440) / 60)
  return hours ? `${days} 天 ${hours} 小时` : `${days} 天`
}

export function avatarColor(seed: string): string {
  let hash = 0
  for (const ch of seed) hash = (Math.imul(hash, 31) + (ch.codePointAt(0) ?? 0)) >>> 0
  return AVATAR_COLORS[hash % AVATAR_COLORS.length]
}

export function avatarInitial(name: string): string {
  return Array.from(name.trim())[0]?.toUpperCase() || '·'
}

function centeredTask(value: unknown): CenterTask | null {
  if (!isRecord(value)) return null
  const id = asText(value.id)
  if (!id) return null
  return {id, title: asText(value.title) || '未命名任务'}
}

function deriveState(seed: {
  active: boolean
  paused: boolean
  connection: string
  running?: number
  pending?: number
  waiting?: number
  blocked?: number
}): StateMeta {
  if (!seed.active) return WORK_STATES.revoked
  if (seed.paused) return WORK_STATES.paused
  if ((seed.blocked ?? 0) > 0) return WORK_STATES.blocked
  if ((seed.waiting ?? 0) > 0) return WORK_STATES.awaiting_approval
  if ((seed.running ?? 0) > 0) return WORK_STATES.working
  if (seed.connection === 'offline') return WORK_STATES.offline
  if (seed.connection === 'never') return WORK_STATES.never
  if (seed.connection === 'delayed') return WORK_STATES.delayed
  if ((seed.pending ?? 0) > 0) return WORK_STATES.queued
  return WORK_STATES.idle
}

function resolveState(rawState: string, seed: {
  active: boolean
  paused: boolean
  connection: string
  running?: number
  pending?: number
  waiting?: number
  blocked?: number
}): StateMeta {
  if (!rawState) return deriveState(seed)
  if (!Object.prototype.hasOwnProperty.call(WORK_STATES, rawState)) return WORK_STATES.unknown
  const direct = WORK_STATES[rawState]
  // The API folds delayed/never/offline into work_state='offline'. Refine the label
  // from the connection status, while keeping task states (working etc.) intact.
  if (direct.key === 'idle' || direct.key === 'offline') {
    if (!seed.active) return WORK_STATES.revoked
    if (seed.paused) return WORK_STATES.paused
    if (seed.connection === 'offline') return WORK_STATES.offline
    if (seed.connection === 'never') return WORK_STATES.never
    if (seed.connection === 'delayed') return WORK_STATES.delayed
  }
  return direct
}

function describeAgent(
  state: StateMeta,
  seed: {
    connection: string
    lastSeenMs: number | null
    pending?: number
    waiting?: number
    blocked?: number
    offlineMinutes: number | null
    offlineEstimated: boolean
  },
): string {
  const offlineSuffix = seed.offlineEstimated ? '（按最近联系估算）' : ''
  switch (state.key) {
    case 'idle':
      if (seed.waiting) return `有 ${seed.waiting} 项操作等待你的审批`
      if (seed.connection === 'manual') return '手动同步模式，当前空闲'
      if (seed.connection === 'online') return '在线，当前空闲'
      return '当前空闲'
    case 'queued':
      return seed.pending ? `有 ${seed.pending} 项任务等待领取` : '有任务等待领取'
    case 'offline':
      return seed.offlineMinutes === null
        ? '已离线，暂无最近联系时间'
        : `已离线 ${formatMinutes(seed.offlineMinutes)}${offlineSuffix}`
    case 'delayed':
      if (seed.offlineMinutes !== null) {
        return `同步延迟，约 ${formatMinutes(seed.offlineMinutes)}未联系${offlineSuffix}`
      }
      return seed.lastSeenMs === null
        ? '同步延迟，暂无最近联系时间'
        : `同步延迟，上次联系于 ${formatTime(seed.lastSeenMs)}`
    case 'approval':
      return seed.waiting ? `有 ${seed.waiting} 项操作等待你的审批` : '有操作等待你的审批'
    case 'blocked':
      return seed.blocked ? `有 ${seed.blocked} 项任务被阻塞` : '有任务被阻塞，需要处理'
    case 'error':
      return '有任务需要关注，请查看任务列表'
    case 'paused':
      return '已暂停，恢复后才会继续领取任务'
    case 'revoked':
      return '令牌已吊销，不能继续执行任务'
    case 'never':
      return '尚未连接过工作区'
    case 'working':
      return '正在执行任务'
    default:
      return '暂无更多状态信息'
  }
}

function normalizeAgent(raw: Record<string, unknown>, index: number, serverNowMs: number): CenterAgent {
  const id = asText(raw.id) || `unknown-${index}`
  const name = asText(raw.name) || id
  const connection = asText(raw.status).toLowerCase()
  const active = raw.active !== false
  const paused = raw.paused === true
  const lastSeenMs = parseInstant(raw.last_seen)
  const running = asCount(raw.running)
  const pending = asCount(raw.pending)
  const waitingApproval = asCount(raw.waiting_approval) ?? asCount(raw.approvals)
  const blocked = asCount(raw.blocked)
  const apiLoad = asCount(raw.load)
  const components = [running, pending, waitingApproval, blocked]
  const load = apiLoad ?? (components.some(v => v !== undefined)
    ? (running ?? 0) + (pending ?? 0) + (waitingApproval ?? 0) + (blocked ?? 0)
    : undefined)
  const done = asCount(raw.done)
  const failed = asCount(raw.failed)
  const rawRate = raw.success_rate
  const successRate = rawRate === null ? null : asNumber(rawRate)

  let offlineMinutes: number | null = asNumber(raw.offline_minutes) ?? null
  if (offlineMinutes !== null) offlineMinutes = Math.max(0, Math.floor(offlineMinutes))
  let offlineEstimated = raw.offline_estimate === true
  if (offlineMinutes === null && lastSeenMs !== null
      && (connection === 'offline' || connection === 'delayed')) {
    const elapsed = serverNowMs - lastSeenMs
    if (elapsed >= 0) {
      offlineMinutes = Math.floor(elapsed / 60000)
      offlineEstimated = true
    }
  }

  const state = resolveState(asText(raw.work_state), {
    active, paused, connection, running, pending, waiting: waitingApproval, blocked,
  })

  const seed = {
    connection, lastSeenMs, pending, waiting: waitingApproval, blocked,
    offlineMinutes, offlineEstimated,
  }
  const info = describeAgent(state, seed)

  let cta: AgentAction = null
  const waitingCount = waitingApproval ?? 0
  if ((state.key === 'approval' || state.key === 'working') && waitingCount > 0) cta = 'approval'
  else if (state.key === 'error' || state.key === 'blocked') cta = 'tasks'
  else if (waitingCount > 0) cta = 'approval'

  return {
    id, name, connection, active, paused, lastSeenMs,
    running, pending, waitingApproval, blocked, done, failed, load, successRate,
    currentTask: centeredTask(raw.current_task),
    currentAction: asText(raw.current_action),
    offlineMinutes, offlineEstimated,
    stateKey: state.key, stateLabel: state.label, tone: state.tone, sortRank: state.rank,
    info, cta,
  }
}

function actorFallback(kind: string, agentName: string): {actorKind: CenterActorKind; actorName: string} {
  if (LEGACY_ACTOR[kind] === 'user') return {actorKind: 'user', actorName: '你'}
  if (LEGACY_ACTOR[kind] === 'system') return {actorKind: 'system', actorName: '系统'}
  return {actorKind: 'agent', actorName: agentName || '助手'}
}

export function normalizeCenter(raw: unknown, fallbackNowMs = Date.now()): CenterView | null {
  if (!isRecord(raw)) return null
  const serverNowMs = parseInstant(raw.now) ?? fallbackNowMs
  const rawAgents = Array.isArray(raw.agents) ? raw.agents : []
  const agents = rawAgents
    .filter(isRecord)
    .map((item, index) => normalizeAgent(item, index, serverNowMs))
  const agentById = new Map(agents.map(agent => [agent.id, agent]))
  const rosterIds = new Set(agentById.keys())

  agents.sort((a, b) =>
    a.sortRank - b.sortRank
    || (b.waitingApproval ?? 0) - (a.waitingApproval ?? 0)
    || (b.blocked ?? 0) - (a.blocked ?? 0)
    || (b.running ?? 0) - (a.running ?? 0)
    || a.name.localeCompare(b.name, 'zh-CN')
    || a.id.localeCompare(b.id))

  const rawCounts = isRecord(raw.counts) ? raw.counts : {}
  const online = asCount(rawCounts.online)
  const total = asCount(rawCounts.total)
  const running = asCount(rawCounts.running)
  const pending = asCount(rawCounts.pending)
  const approvals = asCount(rawCounts.approvals)
  const doneToday = asCount(rawCounts.done_today)
  const issues = asCount(rawCounts.issues)
  const paused = asCount(rawCounts.paused)
  const counts: CenterCounts = {online, total, running, pending, approvals, doneToday, issues, paused}

  const dayStart = beijingDayKey(serverNowMs) * DAY_MS - BEIJING_OFFSET_MS
  const dayEnd = dayStart + DAY_MS

  const rawActivities = Array.isArray(raw.activities) ? raw.activities : []
  const mapped = rawActivities.filter(isRecord).map(item => {
    const atMs = parseInstant(item.at)
    const kind = asText(item.kind)
    const taskId = asText(item.task_id) || null
    const rawAgentId = asText(item.agent_id) || null
    const agentId = rawAgentId && rosterIds.has(rawAgentId) ? rawAgentId : null
    const structuredTitle = asText(item.title)
    const message = asText(item.message)
    const title = structuredTitle || message
    let detail = asText(item.detail)
    if (!detail && message && message !== title) detail = message
    if (detail === title) detail = ''

    const namedKind = asText(item.actor_kind) as CenterActorKind
    const actorKind: CenterActorKind = ['user', 'agent', 'system'].includes(namedKind)
      ? namedKind : actorFallback(kind, rawAgentId ? agentById.get(rawAgentId)?.name ?? '' : '').actorKind
    const fallback = actorFallback(kind, rawAgentId ? agentById.get(rawAgentId)?.name ?? '' : '')
    const actorName = asText(item.actor_name) || (actorKind === 'user' ? '你' : actorKind === 'system' ? '系统' : actorKind === 'agent' ? fallback.actorName : '系统')
    const actorId = asText(item.actor_id) || (actorKind === 'agent' ? rawAgentId ?? '' : actorName)
    const action = asText(item.action_label) || ACTION_BY_KIND[kind] || kind || '动态'
    const tone: CenterTone = TONE_BY_KIND[kind] ?? 'neutral'
    const clickable = taskId ? 'task' as const : agentId ? 'agent' as const : null
    return {
      atMs, kind, action, tone, actorKind, actorId, actorName, title, detail,
      taskId, agentId, clickable,
    }
  })

  const activities: CenterActivity[] = mapped
    .filter(item => item.atMs !== null && item.atMs >= dayStart && item.atMs < dayEnd)
    .sort((a, b) => (b.atMs ?? -Infinity) - (a.atMs ?? -Infinity))
    .slice(0, MAX_ACTIVITIES)
    .map((item, index) => ({
      ...item,
      key: `${item.atMs ?? 'x'}-${item.kind}-${item.taskId ?? ''}-${item.actorId}-${index}`,
      time: item.atMs === null ? '—' : formatTime(item.atMs),
      dateTime: item.atMs === null ? null : new Date(item.atMs).toISOString(),
    }))

  return {nowMs: serverNowMs, agents, counts, activities}
}

import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Activity, AlertTriangle, ArrowUpRight, Ban, Bot, CheckCircle2, ChevronRight,
  Clock, Info, PauseCircle, PlayCircle, Plus, RefreshCw, ShieldCheck, Users, WifiOff,
} from 'lucide-react'
import './center.css'
import {
  avatarColor, avatarInitial, formatClock, formatDayLabel, formatRate, normalizeCenter,
  type CenterAgent, type CenterAgentState, type CenterView,
} from './center-model'

export type CenterGo = (tab: number, id?: string, open?: boolean) => void

const POLL_MS = 10000
const TIMEOUT_MS = 15000

const states: Record<string, string> = {
  online: '在线', delayed: '同步延迟', offline: '离线', manual: '手动同步',
  never: '尚未连接', paused: '已暂停', revoked: '已吊销',
}

/** Shared with the assistant list/controls; keep its historical return values stable. */
export function statusName(a: {active: boolean; paused?: boolean; status?: string}): string {
  if (!a.active) return states.revoked
  if (a.paused) return states.paused
  return states[a.status || 'never'] || '状态未知'
}

async function getCommandCenter(signal: AbortSignal): Promise<unknown> {
  let response: Response
  try {
    response = await fetch('/api/v1/command-center', {cache: 'no-store', signal})
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') throw cause
    throw new Error('网络连接失败，请稍后重试')
  }
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new Event('sessionExpired'))
    const detail = body !== null && typeof body === 'object' && 'detail' in body
      ? (body as {detail?: unknown}).detail : undefined
    throw new Error(typeof detail === 'string' ? detail
      : response.status === 422 ? '请检查输入内容' : '服务暂时不可用，请稍后重试')
  }
  if (body === null || typeof body !== 'object') throw new Error('服务返回的数据格式无法识别，请稍后重试')
  return body
}

function AgentNowIcon({state}: {state: CenterAgentState}) {
  switch (state) {
    case 'working': return <PlayCircle aria-hidden="true" />
    case 'approval': return <ShieldCheck aria-hidden="true" />
    case 'blocked':
    case 'error': return <AlertTriangle aria-hidden="true" />
    case 'offline': return <WifiOff aria-hidden="true" />
    case 'paused': return <PauseCircle aria-hidden="true" />
    case 'revoked': return <Ban aria-hidden="true" />
    case 'queued':
    case 'delayed':
    case 'never': return <Clock aria-hidden="true" />
    default: return <Activity aria-hidden="true" />
  }
}

function LoadTrack({agent, maxLoad}: {agent: CenterAgent; maxLoad: number}) {
  const parts = [
    {key: 'run', label: '执行中', value: agent.running ?? 0},
    {key: 'queue', label: '待领取', value: agent.pending ?? 0},
    {key: 'wait', label: '待审批', value: agent.waitingApproval ?? 0},
    {key: 'blocked', label: '已阻塞', value: agent.blocked ?? 0},
  ]
  const hasParts = parts.some(part => part.value > 0)
  const scale = Math.max(1, maxLoad)
  return (
    <span className="centerLoadTrack" role="img"
      aria-label={hasParts ? `负载构成：${parts.map(part => `${part.label} ${part.value}`).join('，')}` : `当前负载 ${agent.load ?? 0}`}>
      {hasParts ? parts.filter(part => part.value > 0).map(part => (
        <i key={part.key} className={`centerLoadSeg is-${part.key}`}
          style={{width: `${Math.min(100, (part.value / scale) * 100)}%`}} />
      )) : (
        <i className="centerLoadSeg is-rest" style={{width: `${Math.min(100, ((agent.load ?? 0) / scale) * 100)}%`}} />
      )}
    </span>
  )
}

function AgentRow({agent, maxLoad, go}: {agent: CenterAgent; maxLoad: number; go: CenterGo}) {
  const task = agent.currentTask
  const hasAction = agent.currentAction.length > 0
  const loadParts: string[] = []
  if (agent.running !== undefined) loadParts.push(`执行中 ${agent.running}`)
  if (agent.pending !== undefined) loadParts.push(`待领取 ${agent.pending}`)
  if (agent.waitingApproval !== undefined) loadParts.push(`待审批 ${agent.waitingApproval}`)
  if (agent.blocked !== undefined) loadParts.push(`已阻塞 ${agent.blocked}`)
  const loadTitle = agent.load === undefined ? '暂无负载数据'
    : loadParts.length ? `负载 ${agent.load}：${loadParts.join('，')}` : `当前负载 ${agent.load}`
  const rateTitle = agent.successRate == null
    ? '暂无已完成或失败的任务，暂时无法计算成功率'
    : `按全部历史中已完成和失败的任务计算${agent.done !== undefined && agent.failed !== undefined ? `：完成 ${agent.done} 项，失败 ${agent.failed} 项` : ''}`

  return (
    <li className="centerAgent">
      <div className="centerAgentTop">
        <span className="centerAvatar" style={{backgroundColor: avatarColor(agent.id || agent.name)}} aria-hidden="true">
          {avatarInitial(agent.name)}
        </span>
        <button type="button" className="loadName" onClick={() => go(3, '$' + agent.id)} aria-label={`查看助手：${agent.name}`}>
          <span className="centerAgentIdentity">
            <strong className="centerAgentName">{agent.name}</strong>
            <small className="centerAgentId">@{agent.id}</small>
          </span>
        </button>
        <span className={`centerStatus tone-${agent.tone}`}>
          <i aria-hidden="true" />{agent.stateLabel}
        </span>
        <ChevronRight className="centerAgentArrow" aria-hidden="true" />
      </div>

      <div className="centerAgentWork">
        <span className={`centerNowIcon tone-${agent.tone}`} aria-hidden="true">
          <AgentNowIcon state={agent.stateKey} />
        </span>
        <div className="centerNowBody">
          {hasAction && <span className="centerAgentNowText">{agent.currentAction}</span>}
          {task && (hasAction ? (
            <button type="button" className="currentLink isCompact" onClick={() => go(4, task.id)}
              aria-label={`查看任务：${task.title}`}>
              查看任务<ArrowUpRight aria-hidden="true" />
            </button>
          ) : (
            <button type="button" className="currentLink" onClick={() => go(4, task.id)} title={task.title}>
              <span className="centerCurrentPrefix">当前任务</span>
              <span className="centerCurrentTitle">{task.title}</span>
              <ArrowUpRight aria-hidden="true" />
            </button>
          ))}
          {!hasAction && !task && <span className="centerAgentNowText">{agent.info}</span>}
        </div>
        {agent.cta === 'approval' && (
          <button type="button" className="centerMiniLink" onClick={() => go(5, '', false)}>
            去审批<ChevronRight aria-hidden="true" />
          </button>
        )}
        {agent.cta === 'tasks' && !task && (
          <button type="button" className="centerMiniLink" onClick={() => go(4, '', false)}>
            查看任务<ChevronRight aria-hidden="true" />
          </button>
        )}
      </div>

      <div className="centerAgentFoot">
        <div className="centerLoad" title={loadTitle}>
          <span className="centerLoadText">负载 <strong>{agent.load ?? '—'}</strong></span>
          {agent.load !== undefined && agent.load > 0 && <LoadTrack agent={agent} maxLoad={maxLoad} />}
        </div>
        {agent.successRate !== undefined && (
          <span className="centerRate" title={rateTitle}>全历史成功率 <strong>{formatRate(agent.successRate)}</strong></span>
        )}
      </div>
    </li>
  )
}

function AgentsEmpty({go}: {go: CenterGo}) {
  return (
    <div className="centerEmpty">
      <span className="centerEmptyIcon"><Bot aria-hidden="true" /></span>
      <strong className="centerEmptyTitle">还没有助手</strong>
      <p className="centerEmptyDesc">注册助手并连接到工作区后，这里会显示它的状态、负载与任务进展。</p>
      <button type="button" className="centerSoftBtn" onClick={() => go(3, '$register')}>
        <Plus aria-hidden="true" />注册助手
      </button>
    </div>
  )
}

function FeedEmpty({go}: {go: CenterGo}) {
  return (
    <div className="centerEmpty">
      <span className="centerEmptyIcon"><Activity aria-hidden="true" /></span>
      <strong className="centerEmptyTitle">今天还没有动态</strong>
      <p className="centerEmptyDesc">助手领取任务或提交进展后，会按时间出现在这里。</p>
      <button type="button" className="centerSoftBtn" onClick={() => go(4, '', false)}>
        查看全部任务<ChevronRight aria-hidden="true" />
      </button>
    </div>
  )
}

function CenterSkeleton() {
  return (
    <>
      <p className="centerSrOnly" role="status">正在加载指挥中心…</p>
      <div className="centerSkeleton" aria-hidden="true">
        <div className="centerMetrics">
          {[0, 1, 2, 3, 4].map(i => (
            <div className="centerMetricSkeleton" key={i}>
              <span className="centerSkelLine isLabel" />
              <span className="centerSkelLine isValue" />
              <span className="centerSkelLine isNote" />
            </div>
          ))}
        </div>
        <div className="centerColumns">
          <section className="centerPanel centerSkelPanel">
            <span className="centerSkelLine isHeading" />
            <span className="centerSkelLine isSub" />
            {[0, 1, 2].map(i => (
              <div className="centerSkelRow" key={i}>
                <span className="centerSkelAvatar" />
                <div className="centerSkelRowBody">
                  <span className="centerSkelLine isName" />
                  <span className="centerSkelLine isRowNote" />
                  <span className="centerSkelLine isRowFoot" />
                </div>
              </div>
            ))}
          </section>
          <section className="centerPanel centerSkelPanel">
            <span className="centerSkelLine isHeading" />
            <span className="centerSkelLine isSub" />
            {[0, 1, 2, 3].map(i => (
              <div className="centerSkelEvent" key={i}>
                <span className="centerSkelLine isTime" />
                <div className="centerSkelRowBody">
                  <span className="centerSkelLine isName" />
                  <span className="centerSkelLine isRowNote" />
                </div>
              </div>
            ))}
          </section>
        </div>
      </div>
    </>
  )
}

export function Center({go}: {go: CenterGo}) {
  const [data, setData] = useState<CenterView | null>(null)
  const [updatedAt, setUpdatedAt] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [syncing, setSyncing] = useState(true)
  const sequence = useRef(0)
  const abortRef = useRef<AbortController | null>(null)

  const refresh = useCallback(async () => {
    const seq = ++sequence.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    let timedOut = false
    const timer = window.setTimeout(() => {
      timedOut = true
      controller.abort()
    }, TIMEOUT_MS)
    setSyncing(true)
    try {
      const raw = await getCommandCenter(controller.signal)
      const view = normalizeCenter(raw, Date.now())
      if (!view) throw new Error('服务返回的数据格式无法识别，请稍后重试')
      if (seq !== sequence.current) return
      // Keep the last good payload visible on every later refresh; only swap it when a newer one arrives.
      setData(view)
      setUpdatedAt(Date.now())
      setError(null)
    } catch (cause) {
      if (seq !== sequence.current) return
      setError(timedOut ? '请求超时，请稍后重试' : cause instanceof Error ? cause.message : '加载失败，请稍后重试')
    } finally {
      window.clearTimeout(timer)
      if (abortRef.current === controller) abortRef.current = null
      if (seq === sequence.current) setSyncing(false)
    }
  }, [])

  useEffect(() => {
    // Automatic polls must not replace an in-flight request: canceling it also
    // clears its timeout, which would let a hung request stay busy forever.
    const poll = () => {
      if (!document.hidden && abortRef.current === null) void refresh()
    }
    void refresh()
    const timer = window.setInterval(poll, POLL_MS)
    document.addEventListener('visibilitychange', poll)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', poll)
      sequence.current += 1
      abortRef.current?.abort()
      abortRef.current = null
    }
  }, [refresh])

  const statusLabel = updatedAt !== null
    ? `北京时间 ${formatClock(updatedAt)} 更新`
    : syncing ? '正在同步工作区…' : error ? '尚未取得数据' : '等待同步'
  const dayLabel = data ? formatDayLabel(data.nowMs, updatedAt ?? data.nowMs) : ''
  const show = (value: number | undefined) => value === undefined ? '—' : String(value)

  const counts = data?.counts
  const agents = data?.agents ?? []
  const activities = data?.activities ?? []
  const maxLoad = agents.reduce((max, agent) => Math.max(max, agent.load ?? 0), 0)
  const onlineCount = counts?.online
  const totalCount = counts?.total
  const runningCount = counts?.running
  const approvalsCount = counts?.approvals
  const issuesCount = counts?.issues
  const pausedCount = counts?.paused
  const onlineNote = totalCount !== undefined
    ? pausedCount ? `共 ${totalCount} 位 · 已暂停 ${pausedCount} 位` : `共 ${totalCount} 位助手`
    : pausedCount ? `已暂停 ${pausedCount} 位` : '助手总数暂不可用'
  const runningNote = runningCount === undefined
    ? '执行中统计暂不可用' : runningCount > 0 ? '已领取或正在执行' : '当前没有执行中任务'
  const approvalsNote = approvalsCount === undefined
    ? '审批统计暂不可用' : approvalsCount > 0 ? '需要你的确认' : '暂无待审批'
  const issuesNote = issuesCount === undefined
    ? '异常统计暂不可用' : issuesCount > 0 ? '失败、阻塞或已超时' : '当前没有异常任务'

  return (
    <div className="centerPage">
      <div className="centerWrap">
        <section className="centerHero">
          <svg className="centerHeroArt" viewBox="0 0 560 260" aria-hidden="true">
            <g fill="none" stroke="currentColor" strokeWidth="1">
              <circle cx="468" cy="14" r="76" opacity=".26" />
              <circle cx="468" cy="14" r="132" opacity=".17" strokeDasharray="3 9" />
              <circle cx="468" cy="14" r="194" opacity=".09" />
              <path d="M-20 238 C 130 186 250 252 580 126" opacity=".16" />
              <path d="M-10 262 C 170 204 330 248 580 158" opacity=".1" />
              <circle cx="298" cy="222" r="4" fill="currentColor" stroke="none" opacity=".55" />
              <circle cx="380" cy="72" r="4.5" fill="currentColor" stroke="none" opacity=".5" />
            </g>
          </svg>
          <div className="centerHeroCopy">
            <div className="centerEyebrow">
              <span className="centerEyebrowMark" aria-hidden="true" />
              AGENTHUB 工作台<span className="centerEyebrowSlash">/</span>指挥中心
            </div>
            <h1>指挥中心</h1>
            <p>一览所有助手的当前状态与今日进展，及时处理需要你决定的事。</p>
          </div>
          <div className="centerHeroSide">
            <span className="centerLive">
              <i className={syncing ? 'isSyncing' : ''} aria-hidden="true" />
              {statusLabel}
            </span>
            <div className="centerHeroActions">
              <button type="button" className="centerRefresh" onClick={() => void refresh()} aria-busy={syncing} aria-label="刷新指挥中心">
                <RefreshCw className={syncing ? 'isSpin' : ''} aria-hidden="true" />
                <span>刷新</span>
              </button>
              <button type="button" className="centerHeroPrimary" onClick={() => go(4, 'create')}>
                <Plus aria-hidden="true" /><span>新建任务</span>
              </button>
            </div>
          </div>
        </section>

        {data === null && error !== null && (
          <div className="centerErrorPanel" role="alert">
            <span className="centerErrorIcon" aria-hidden="true"><AlertTriangle /></span>
            <h2>暂时无法加载指挥中心</h2>
            <p className="centerErrorDetail">{error}</p>
            <p className="centerErrorHint">请检查网络连接，或稍后再试。</p>
            <button type="button" className="centerSolidBtn" onClick={() => void refresh()} aria-busy={syncing}>
              <RefreshCw className={syncing ? 'isSpin' : ''} aria-hidden="true" />
              {syncing ? '正在重试…' : '重试'}
            </button>
          </div>
        )}

        {data === null && error === null && <CenterSkeleton />}

        {data !== null && (
          <>
            {error !== null && (
              <div className="centerStale" role="alert">
                <AlertTriangle className="centerStaleIcon" aria-hidden="true" />
                <p className="centerStaleText">
                  <strong>数据可能已过期</strong>：{error} 当前显示的是 {updatedAt !== null ? formatClock(updatedAt) : '上一次'} 获取的数据。
                </p>
                <button type="button" className="centerRetry" onClick={() => void refresh()} aria-busy={syncing}>
                  <RefreshCw className={syncing ? 'isSpin' : ''} aria-hidden="true" />
                  {syncing ? '正在重试…' : '重试'}
                </button>
              </div>
            )}

            <section className="centerMetrics" aria-label="今日工作概览">
              <button type="button" className="centerMetric tone-run" onClick={() => go(3, '', false)}
                aria-label={`在线助手 ${show(onlineCount)} / ${show(totalCount)}，${onlineNote}。查看助手`}>
                <span className="centerMetricTop">
                  <span className="centerMetricIcon" aria-hidden="true"><Users /></span>
                  <span className="centerMetricLabel">在线助手</span>
                  <ArrowUpRight className="centerMetricArrow" aria-hidden="true" />
                </span>
                <span className="centerMetricValue">
                  <strong>{show(onlineCount)}</strong>
                  <span className="centerMetricDivider">/</span>
                  <span className="centerMetricTotal">{show(totalCount)}</span>
                </span>
                <span className="centerMetricNote">{onlineNote}</span>
              </button>

              <button type="button" className="centerMetric tone-run" onClick={() => go(4, '', false)}
                aria-label={`执行中任务 ${show(runningCount)}，${runningNote}。查看任务`}>
                <span className="centerMetricTop">
                  <span className="centerMetricIcon" aria-hidden="true"><PlayCircle /></span>
                  <span className="centerMetricLabel">执行中任务</span>
                  <ArrowUpRight className="centerMetricArrow" aria-hidden="true" />
                </span>
                <span className="centerMetricValue"><strong>{show(runningCount)}</strong></span>
                <span className="centerMetricNote">{runningNote}</span>
              </button>

              <button type="button" className={`centerMetric tone-wait${approvalsCount === undefined ? '' : approvalsCount > 0 ? ' isAlert' : ' isQuiet'}`}
                onClick={() => go(5, '', false)}
                aria-label={`等待审批 ${show(approvalsCount)}，${approvalsNote}。查看审批`}>
                <span className="centerMetricTop">
                  <span className="centerMetricIcon" aria-hidden="true"><ShieldCheck /></span>
                  <span className="centerMetricLabel">等待审批</span>
                  <ArrowUpRight className="centerMetricArrow" aria-hidden="true" />
                </span>
                <span className="centerMetricValue"><strong>{show(approvalsCount)}</strong></span>
                <span className="centerMetricNote">{approvalsNote}</span>
              </button>

              <button type="button" className="centerMetric tone-good" onClick={() => go(4, '', false)}
                aria-label={`今日已完成 ${show(counts?.doneToday)}，按北京时间今日统计。查看任务`}>
                <span className="centerMetricTop">
                  <span className="centerMetricIcon" aria-hidden="true"><CheckCircle2 /></span>
                  <span className="centerMetricLabel">今日已完成</span>
                  <ArrowUpRight className="centerMetricArrow" aria-hidden="true" />
                </span>
                <span className="centerMetricValue"><strong>{show(counts?.doneToday)}</strong></span>
                <span className="centerMetricNote">按北京时间今日统计</span>
              </button>

              <button type="button" className={`centerMetric tone-bad${issuesCount === undefined ? '' : issuesCount > 0 ? ' isAlert' : ' isQuiet'}`}
                onClick={() => go(4, '', false)}
                aria-label={`异常任务 ${show(issuesCount)}，${issuesNote}。查看任务`}>
                <span className="centerMetricTop">
                  <span className="centerMetricIcon" aria-hidden="true"><AlertTriangle /></span>
                  <span className="centerMetricLabel">异常任务</span>
                  <ArrowUpRight className="centerMetricArrow" aria-hidden="true" />
                </span>
                <span className="centerMetricValue"><strong>{show(issuesCount)}</strong></span>
                <span className="centerMetricNote">{issuesNote}</span>
              </button>
            </section>

            <p className="centerScope">
              <Info aria-hidden="true" />
              <span>今日按北京时间自然日统计</span>
              <span className="centerScopeDot" aria-hidden="true">·</span>
              <span>全历史成功率 = 已完成 ÷（已完成 + 失败）</span>
              <span className="centerScopeDot" aria-hidden="true">·</span>
              <span>负载 = 待领取 + 执行中 + 待审批 + 已阻塞</span>
              <span className="centerScopeDot" aria-hidden="true">·</span>
              <span>每 10 秒自动同步</span>
            </p>

            <div className="centerColumns">
              <section className="centerPanel centerAgents" aria-labelledby="center-agents-title">
                <div className="centerPanelHead">
                  <div className="centerPanelTitle">
                    <h2 id="center-agents-title">助手状态<span className="centerCount">{agents.length}</span></h2>
                    <p>等待审批、异常与执行中优先，离线与已暂停排在后面。</p>
                  </div>
                  <button type="button" className="centerTextLink" onClick={() => go(3, '', false)}>
                    管理助手<ChevronRight aria-hidden="true" />
                  </button>
                </div>
                {agents.length === 0 ? <AgentsEmpty go={go} /> : (
                  <ul className="centerAgentList">
                    {agents.map(agent => (
                      <AgentRow key={agent.id} agent={agent} maxLoad={maxLoad} go={go} />
                    ))}
                  </ul>
                )}
              </section>

              <section className="centerPanel centerFeed" aria-labelledby="center-feed-title">
                <div className="centerPanelHead">
                  <div className="centerPanelTitle">
                    <h2 id="center-feed-title">今日动态<span className="centerCount">{activities.length}</span></h2>
                    <p>{dayLabel} · 时间倒序</p>
                  </div>
                  <button type="button" className="centerTextLink" onClick={() => go(5, '', false)}>
                    查看审批<ChevronRight aria-hidden="true" />
                  </button>
                </div>
                {activities.length === 0 ? <FeedEmpty go={go} /> : (
                  <ol className="centerTimeline">
                    {activities.map(event => {
                      const jump = event.clickable === 'task' && event.taskId
                        ? () => go(4, event.taskId as string)
                        : event.clickable === 'agent' && event.agentId ? () => go(3, '$' + event.agentId) : null
                      const body = (
                        <>
                          <span className="centerEventMeta">
                            <span className="centerEventActor">
                              <span className="centerActorBadge" style={{backgroundColor: avatarColor(event.actorId || event.actorName)}} aria-hidden="true">
                                {avatarInitial(event.actorName)}
                              </span>
                              <span className="centerEventActorName">{event.actorName}</span>
                            </span>
                            <span className={`centerEventAction tone-${event.tone}`}>{event.action}</span>
                            {jump && <ArrowUpRight className="centerEventJump" aria-hidden="true" />}
                          </span>
                          {event.title && <span className="centerEventTitle">{event.title}</span>}
                          {event.detail && <span className="centerEventDetail" title={event.detail}>{event.detail}</span>}
                        </>
                      )
                      return (
                        <li className={`centerEventItem tone-${event.tone}`} key={event.key}>
                          <time className="centerEventTime" dateTime={event.dateTime ?? undefined}>{event.time}</time>
                          <span className="centerEventRail" aria-hidden="true"><i /></span>
                          {jump ? (
                            <button type="button" className="centerEvent" onClick={jump}>
                              {body}
                            </button>
                          ) : (
                            <div className="centerEvent isStatic">{body}</div>
                          )}
                        </li>
                      )
                    })}
                  </ol>
                )}
              </section>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

import {useEffect,useRef,useState} from 'react'
import {Activity,Check,KeyRound,Pause,Play,RefreshCw,ShieldCheck,Trash2} from 'lucide-react'
import {api} from './api'
import type {Agent} from './controls'
import './agent-tools.css'

export const connectionLabels:Record<string,string>={
 online:'在线',delayed:'同步延迟',offline:'离线',manual:'手动同步',never:'尚未联系',paused:'已暂停',revoked:'已吊销'
}
const scopes=[
 ['chat','接收私信','拉取和确认私信'],
 ['send','主动发信','向你发送私信'],
 ['groups','群聊与讨论','接收点名和讨论请求，回复群消息'],
 ['tasks','执行任务','领取任务、续租和回传结果'],
 ['approvals','操作审批','核销审批，需同时开启执行任务'],
 ['files','附件','接收还需私信权限，发送还需发信权限'],
]
type Hint={good:boolean,title:string,advice:string}

function checkHint(status:number,code:string):Hint{
 if(status===401){
  let title='未通过令牌认证。',advice='请用当前配置的令牌在本面板自检，并核对站点地址、Authorization 请求头与账号状态。'
  if(code==='AUTH_MISSING'){title='未收到 Authorization 请求头。';advice='请检查反向代理是否转发 Authorization；客户端应发送：Authorization: Bearer <令牌>。'}
  else if(code==='AUTH_SCHEME'){title='Authorization 必须是单个 Bearer 凭证。';advice='只保留一个 Authorization 请求头，格式为 Bearer、一个空格、原始令牌；不要重复写 Bearer。'}
  else if(code==='TOKEN_FORMAT'){title='令牌格式不正确。';advice='请输入原始令牌，不要包含 Bearer、引号、空格、换行、占位符或截断内容。'}
  else if(code==='TOKEN_INVALID'){title='令牌未匹配到可用助手。';advice='请核对站点地址与账号状态；令牌可能已轮换、吊销或助手已归档。请把客户端中的令牌更新为最新值后重试。'}
  return {good:false,title:'HTTP 401'+(code?' · '+code:'')+' · '+title,advice}
 }
 if(status===403){
  if(code==='AGENT_PAUSED')return {good:false,title:'HTTP 403 · AGENT_PAUSED · 助手已暂停或已归档。',advice:'请助手所有者在「助手管理」中恢复助手；已归档的助手无法恢复，需要重新注册并更新令牌。'}
  if(code==='SCOPE_DENIED')return {good:false,title:'HTTP 403 · SCOPE_DENIED · 助手缺少此接口所需的权限范围。',advice:'请在「访问权限」中开启对应范围并保存。/agent/check 只需有效令牌，不受范围限制；若自检出现此码请核对你实际请求的地址。'}
  return {good:false,title:'HTTP 403 · 请求被拒绝。',advice:'请确认从用户站点正常访问；若是操作被拒绝，请刷新登录状态后重试。'}
 }
 if(status===404)return {good:false,title:'HTTP 404 · 接口或资源不存在。',advice:'核对站点地址与路径是否为 /api/v1/agent/check，确认反向代理没有改写路径。'}
 if(status===422)return {good:false,title:'HTTP 422 · 请求格式不符合要求。',advice:'自检只应发送 Authorization 请求头；若经过代理，请检查代理是否改写了请求。'}
 if(status===429)return {good:false,title:'HTTP 429 · 请求过于频繁。',advice:'请稍候片刻再试，并降低轮询与自检频率。'}
 if(status>=500)return {good:false,title:'HTTP '+status+' · 服务端暂时无法完成认证检查。',advice:'请稍后重试；持续出现请联系站点管理员，并附上时间与状态码。'}
 return {good:false,title:'HTTP '+status+' · 自检请求未成功。',advice:'请核对站点地址、账号状态与权限后重试。'}
}

export function CheckToken({id,token}:{id:string,token?:string}){
 const field=useRef<HTMLInputElement>(null)
 const [hint,show]=useState<Hint|null>(null)
 const [busy,setBusy]=useState(false)
 const [valid,setValid]=useState(false)
 async function check(){
  const raw=(token||field.current?.value||'').trim()
  if(field.current)field.current.value=''
  setValid(false)
  if(!raw||/\s/.test(raw)||!/^[a-zA-Z0-9_-]+$/.test(raw))return show({good:false,title:'请输入完整令牌，不要包含 Bearer、空格或引号。',advice:'令牌是注册或轮换后展示的原始值，请完整粘贴。'})
  setBusy(true);show(null)
  const controller=new AbortController()
  const timer=setTimeout(()=>controller.abort(),12000)
  try{
   const result=await fetch('/api/v1/agent/check',{
    headers:{Authorization:'Bearer '+raw},signal:controller.signal,
    redirect:'error',credentials:'omit',cache:'no-store',mode:'same-origin',referrerPolicy:'no-referrer'
   })
   if(!result.ok){
    show(checkHint(result.status,result.headers.get('X-Agent-Auth')||''))
   }else{
    let data:{id?:string}
    try{data=await result.json()}
    catch{return show({good:false,title:'HTTP '+result.status+' · 返回内容无法解析。',advice:'请检查反向代理是否返回了网页错误页，或改写了接口响应。'})}
    const match=data.id===id
    setValid(match)
    show(match?{good:true,title:'鉴权通过，助手身份一致。',advice:'当前令牌可用；自检不会更新最近联系时间。'}
      :{good:false,title:'返回身份不符，请核对助手和令牌。',advice:'该令牌属于另一个助手；请重新复制本助手的最新令牌，并确认站点地址。'})
   }
  }catch{
   show(controller.signal.aborted
    ?{good:false,title:'连接超时 · 12 秒内没有收到响应。',advice:'请检查网络、HTTPS 证书和反向代理的响应时间，稍后重试。'}
    :{good:false,title:'连接失败 · 没有收到可用的 HTTP 响应。',advice:'请检查网络、HTTPS 证书和反向代理；接口不能重定向，且应允许当前站点访问。'})
  }
  finally{clearTimeout(timer);setBusy(false)}
 }
 return <div className="agentCheck">
 {!token&&<><label>自检令牌<input autoComplete="off" type="password" ref={field} spellCheck={false}
   placeholder="粘贴原始令牌，不带 Bearer" disabled={busy} onChange={()=>{show(null);setValid(false)}}/></label>
   <small>仅发送到当前站点，提交后清空输入框。自检不会更新最近联系时间。</small></>}
 <button className="soft" disabled={busy} onClick={check}><KeyRound/>{busy?'检查中…':'鉴权自检'}</button>
 {hint&&<p role={hint.good?'status':'alert'}><strong>{hint.title}</strong><small>{hint.advice}</small></p>}
 </div>
}

type Log={method:string,route:string,status:number,code:string,created_at:number,duration_ms:number,auth_result?:string,failure_stage?:string|null}
type Diagnostics={requests:Log[],agent:Agent,running:number,pending:number,done:number,failed:number,success_rate:number|null,success_rate_scope?:string,waiting_approval?:number,blocked?:number,load?:number}
const authFailures:Record<string,string>={
 AUTH_MISSING:'未收到 Authorization 请求头。',
 AUTH_SCHEME:'Authorization 不是单个 Bearer 凭证。',
 TOKEN_FORMAT:'令牌格式不正确。',
 TOKEN_INVALID:'令牌未匹配到可用助手（可能已轮换、吊销、归档或账号不可用）。',
}
function describe(entry:Log){
 const {status,code}=entry
 if(status<400)return {good:true,reason:'请求成功：令牌认证与权限校验通过，操作已生效。',advice:'无需处理。'}
 if(status===401)return {good:false,reason:'认证失败：'+(authFailures[code]||'未通过令牌认证。'),advice:'请用当前配置的令牌在上方「鉴权自检」核对；无法识别身份的 401 不会出现在本列表。'}
 if(status===403){
  if(code==='AGENT_PAUSED')return {good:false,reason:'助手已暂停或已归档，本次请求被拒绝，未执行业务操作。',advice:'已暂停：请所有者在「助手管理」中恢复助手；已归档：令牌已失效，请重新注册助手并更新令牌。'}
  if(code==='SCOPE_DENIED')return {good:false,reason:'助手缺少此接口所需的权限范围，本次请求被拒绝，未执行业务操作。',advice:'请在「访问权限」中开启对应范围并保存后重试；私信、发信、群聊、任务、审批、附件使用不同的范围组合。'}
  return {good:false,reason:'请求被拒绝，未执行业务操作。',advice:'请确认从用户站点正常访问；若仍失败请刷新登录状态后重试。'}
 }
 if(status===404)return {good:false,reason:'未找到对应资源或助手（可能不属于你、已归档或编号不存在）。',advice:'核对编号与方法；已归档助手不再可用，请创建新助手并更新令牌。'}
 if(status===422)return {good:false,reason:'请求参数格式或长度不符合要求，接口未执行业务操作。',advice:'核对 JSON 字段名、类型与长度限制，不要发送额外字段后重试。'}
 if(status===429)return {good:false,reason:'请求过于频繁，已被限流。',advice:'请降低轮询与重试频率，稍后再试。'}
 if(status>=500)return {good:false,reason:'服务端处理失败，本次操作结果不确定。',advice:'稍后重试；写操作请使用同一个 client_id 幂等重试，或先查询任务状态，避免重复执行；持续失败请联系管理员。'}
 return {good:false,reason:'请求未成功（业务校验或冲突），未执行新的业务操作。',advice:'按操作类型核对当前状态后重试；任务编号冲突时，同一个 client_id 只能用于同一请求内容。'}
}

function DiagnosticsPanel({agent}:{agent:Agent}){
 const [open,toggle]=useState(false)
 const [data,update]=useState<Diagnostics>()
 const [busy,wait]=useState(false)
 const [error,fail]=useState('')
 async function load(){
  wait(true);fail('')
  try{update(await api<Diagnostics>('/agents/'+agent.id+'/diagnostics'))}
  catch(e){fail('暂时无法读取诊断记录：'+(e as Error).message+'。请稍后重试。')}
  finally{wait(false)}
 }
 return <details className="agentDetails" onToggle={e=>{
    const next=e.currentTarget.open
    toggle(next)
    if(next&&!busy)load()
 }}>
 <summary><Activity/>接入诊断与请求记录</summary>
 {open&&<>
 <div className="row agentLine"><strong>任务概况</strong><button className="soft" disabled={busy} onClick={load}><RefreshCw/>刷新记录</button></div>
 {error&&<p role="alert">{error}</p>}
 {data&&<div className="agentMetrics">
 {['待领取','执行中','已完成','失败','成功率'].map((title,i)=><span key={title}><small>{title}</small>
 <strong>{[data.pending,data.running,data.done,data.failed,data.success_rate==null?'—':data.success_rate+'%'][i]}</strong></span>)}
 </div>}
 {data&&<p className="agentNote">成功率采用全历史口径：已完成 ÷（已完成 + 失败），不含已取消、已过期和进行中的任务；暂无已完成或失败样本时显示 —。它不是「今日成功率」。</p>}
 {data&&data.load!==undefined&&<p className="agentNote">等待审批 {data.waiting_approval??0} · 阻塞 {data.blocked??0} · 活跃负载 {data.load}（待领取、已领取、执行中、待审批、阻塞）。</p>}
 <CheckToken id={agent.id}/>
 <p className="agentNote">遇到 401 时，先核对站点地址和 Authorization 请求头。无效、已轮换或已吊销令牌的 401 发生在识别身份之前，服务端无法安全归属到具体助手，后台只会计入未归属 401，不会出现在本列表；请用当前配置的令牌在上方「鉴权自检」核对。</p>
 <strong>最近请求（最多 50 条）</strong>
 {data?.requests.map((entry,i)=>{
  const info=describe(entry)
  const when=new Date(entry.created_at*1000).toLocaleString('zh-CN',{hour12:false})
  const auth=entry.auth_result??(entry.status===401?'未通过令牌认证':'认证通过')
  const stage=entry.failure_stage??(entry.status<400?'已通过':'—')
  return <div className="agentRequest" key={i}>
  <b className={info.good?'':'problem'}>{entry.status}</b>
  <div className="agentBody">
  <code>{entry.method} {entry.route.split(/[?#]/)[0]}</code>
  <small>{when} · 耗时 {entry.duration_ms} ms · 代码 {entry.code}</small>
  <small>认证结果：{auth} · 失败阶段：{stage}</small>
  <p className={info.good?'agentGood':'agentReason'}>{info.reason}</p>
  <p className="agentAdvice">处理建议：{info.advice}</p>
  </div></div>
 })}
 {!busy&&data&&!data.requests.length&&<p>还没有归属到该助手的请求。</p>}
 {busy&&!data&&<p>正在读取诊断记录…</p>}
 </>}
 </details>
}

type Action='pause'|'resume'|'archive'|'permissions'
export function AgentTools({agent,save,onDelete}:{agent:Agent,save:(a:Agent)=>void,onDelete?:(id:string)=>void}){
 const [busy,wait]=useState(false)
 const [error,fail]=useState('')
 const [ok,notice]=useState('')
 const [confirm,ask]=useState(false)
 const [selected,set]=useState(agent.permissions)
 const signature=agent.permissions.join(',')
 useEffect(()=>set(agent.permissions),[signature])
 async function manage(action:Action){
  wait(true);fail('');notice('')
  try{
   const result=await api<Agent>('/agents/'+agent.id+'/manage',action==='permissions'?{action,permissions:selected}:{action})
   if(action==='archive'){onDelete?.(agent.id);return}
   save(result)
   notice(action==='permissions'?'权限已保存':action==='pause'?'助手已暂停':'助手已恢复')
  }catch(e){fail((e as Error).message)}
  finally{wait(false)}
 }
 return <section className="agentTools">
 <div className="row agentLine">
 <h3>助手管理</h3>
 {agent.active&&<button disabled={busy} className="soft" onClick={()=>manage(agent.paused?'resume':'pause')}>
 {agent.paused?<><Play/>恢复助手</>:<><Pause/>暂停助手</>}</button>}
 </div>
 <p className="agentNote">暂停后，助手已认证的请求会返回 403 AGENT_PAUSED，且不会执行业务操作；恢复后即可继续。归档会立即吊销令牌、移出群聊且无法恢复，历史数据保留。</p>
 <details className="agentDetails"><summary><ShieldCheck/>访问权限</summary>
 <div className="agentGrants">
 {scopes.map(([key,title,description])=><label key={key}>
 <input type="checkbox" disabled={busy} checked={selected.includes(key)}
 onChange={e=>set(e.target.checked?[...selected,key]:selected.filter(v=>v!==key))}/>
 <span>{title}<small>{description}</small></span>
 </label>)}
 </div>
 <button className="primary" disabled={busy} onClick={()=>manage('permissions')}><Check/>保存权限</button>
 </details>
 <DiagnosticsPanel agent={agent}/>
 {onDelete&&(!confirm?<button className="danger" disabled={busy} onClick={()=>{ask(true);notice('');fail('')}}><Trash2/>归档助手</button>:
 <div><p>归档「{agent.name}」将立即吊销令牌并移出所有群聊，且无法恢复；任务、消息和诊断等历史数据会保留。请先结束未完成的任务及进行中的群讨论。</p>
 <div className="row controls"><button disabled={busy} className="danger" onClick={()=>manage('archive')}>确认归档</button>
 <button disabled={busy} onClick={()=>{ask(false);fail('')}}>取消</button></div></div>)}
 {ok&&<p role="status">{ok}</p>}{error&&<p role="alert">{error}</p>}
 </section>
}

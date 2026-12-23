import {useState} from 'react'
import {api} from './api'

type Item = {name:string,kind:string,mode:string,tool:string,ops:boolean,cancel:boolean,scopes:string[]}
type State = {
 stopped:boolean, targets:Item[],agents:{id:string,name:string}[],
 history:{id:string,target:string,event:string,created_at:number,state:string,attempts:number}[],
 audit:{id:string,at:number,target:string,scope:string,action:string,operation:string}[]
}
const events:Record<string,string> = {failed:'任务失败',approval:'待审批',ops:'运维告警'}
const alerts:Record<string,string> = {'ops.disk':'磁盘','ops.memory':'内存','ops.cpu':'CPU','ops.backup':'备份','ops.stale':'监控快照'}
const channels:Record<string,string> = {webhook:'Webhook',wecom:'企业微信群',qq:'QQ 频道'}
const states:Record<string,string> = {queued:'排队中',sending:'投递中',sent:'已送达接口',failed:'投递失败',retry:'等待重试',cancelled:'已取消'}
const time = (at:number)=>new Date(at*1000).toLocaleString()
export function Ecosystem(){
 const [data,setData]=useState<State>()
 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')
 async function run(path?:string, body:unknown={}){
   setBusy(true)
   setError('')
   try{
     if(path)await api('/ecosystem/'+path,body)
     setData(await api<State>('/ecosystem'))
   }catch(e){setError((e as Error).message)}
   finally{setBusy(false)}
 }
 return <details style={{overflowWrap:'anywhere'}} onToggle={e=>{if(e.currentTarget.open)void run()}}>
 <summary>工具与外部通知</summary>
 <p>授权后，助手可向指定工具发送参数。写入需逐次审批。通知只发事件摘要和配置的工作台入口。</p>
 {error&&<p role="alert">{error}</p>}
 <button type="button" disabled={busy} onClick={()=>run()}>刷新记录</button>
 {data&&<>
 <button type="button" disabled={busy} className={data.stopped?'soft':'danger'}
 onClick={()=>run(data.stopped?'resume':'stop')}>{data.stopped?'恢复派发':'紧急停止派发'}</button>
 <p>{data.stopped?'已停止新工具调用与外部通知，待发通知已取消。':''}已派发操作可能仍在执行，无法撤回，请到执行端确认。</p>
 {!data.targets.length&&<p>尚未配置接入项。请联系管理员为此账号配置 MCP 工具或通知渠道。</p>}
 {data.targets.map(item=>{
   const tool=item.kind==='mcp'
   const scopes=tool?data.agents:Object.entries(events).filter(([key])=>key!=='ops'||item.ops).map(([id,name])=>({id,name}))
   return <section key={item.name}>
   <h4>{item.name} · {tool?'MCP '+item.tool+(item.mode==='read'?'（只读）':'（写入）'):channels[item.kind]}</h4>
   {!scopes.length&&<p>请先添加助手</p>}
   {scopes.map(scope=><label key={scope.id} className="toggle">{scope.name}
     <input type="checkbox" disabled={busy} checked={item.scopes.includes(scope.id)}
       onChange={e=>run('grant',{target:item.name,scope:scope.id,enabled:e.target.checked})}/>
   </label>)}
   </section>
 })}
 <details><summary>最近投递 · {data.history.length}</summary>
 {data.history.map(d=><p key={d.id}>{time(d.created_at)} · {d.target} · {events[d.event]||alerts[d.event]} · {states[d.state]}（{d.attempts} 次）</p>)}</details>
 <details><summary>授权和执行记录 · {data.audit.length}</summary>
 {data.audit.map(a=><p key={a.id}>{time(a.at)} · {a.action} {a.target} {events[a.scope]||data.agents.find(x=>x.id===a.scope)?.name||a.scope} {a.operation}
 {data.stopped&&a.action==='已派发'&&data.targets.some(t=>t.name===a.target&&t.cancel&&t.scopes.includes(a.scope))
 &&!data.audit.some(r=>r.operation===a.operation&&['执行端确认停止','执行端已回复'].includes(r.action))
 &&<button type="button" disabled={busy} onClick={()=>run('stop/'+a.operation)}>请求执行端停止</button>}</p>)}</details>
 </>}
 </details>
}

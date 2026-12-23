import {useAndroidBack} from './Android'
import {Picture,PictureEdit} from './Social'
import {AgentTools, CheckToken, connectionLabels} from './AgentTools'
import {Guide} from './Guide'
import {useState, type FormEvent} from 'react'
import {Bot, ChevronDown, Copy, MessageCircle, Pencil} from 'lucide-react'
import {api, type User} from './api'

export function Password(){
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[ok,setOk]=useState(false)
 async function submit(e:FormEvent<HTMLFormElement>){
  e.preventDefault()
  const form=e.currentTarget
  const {old_password,new_password,confirm}=Object.fromEntries(new FormData(form))
  setOk(false)
  if(new_password!==confirm)return setError('两次输入的新密码不一致')
  setBusy(true);setError('')
  try{await api('/password',{old_password,new_password});form.reset();setOk(true)}
  catch(e){setError((e as Error).message)}
  finally{setBusy(false)}
 }
 return <form onSubmit={submit}>
 <label>当前密码<input name="old_password" type="password" required autoComplete="current-password"/></label>
 <label>新密码<input name="new_password" type="password" placeholder="8–128 个字符" required minLength={8} maxLength={128} autoComplete="new-password"/></label>
 <label>确认新密码<input name="confirm" type="password" required autoComplete="new-password"/></label>
 {error&&<p role="alert">{error}</p>}{ok&&<p role="status">密码已修改</p>}
 <button className="primary" disabled={busy}>保存密码</button></form>
}
export type Agent=User & {active:boolean,paused:boolean,permissions:string[],status:string,last_seen:string|null,platform:string,capabilities:string,poll_seconds:number}
type Secret={agent:Agent,token:string}
export function AgentInfo({agent,save,chat,onDelete}:{onDelete?:(id:string)=>void,agent?:Agent,save:(a:Agent)=>void,chat:(a:Agent)=>void}){
 const [editing,edit]=useState(false)
 const [secret,setSecret]=useState<Secret>()
 const [busy,setBusy]=useState(false),[error,setError]=useState('')
 const [action,setAction]=useState(''),[copied,setCopied]=useState(false)
 useAndroidBack(editing||!!action,()=>{if(!busy){edit(false);setAction('');setError('')}})
 async function update(mode:'rotate'|'revoke'|'register',name?:string){
  setBusy(true);setError('');setCopied(false)
  try{
   if(mode==='revoke'&&agent){
    await api('/agents/'+agent.id+'/revoke',{});save({...agent,active:false,status:'revoked'})
   }else{
    const data=await api<Secret>(agent?'/agents/'+agent.id+'/rotate':'/agents',name?{name}:{})
    setSecret(data)
   }
   setAction('')
  }catch(e){setError((e as Error).message)}
  finally{setBusy(false)}
 }
 async function copy(){
  try{await navigator.clipboard.writeText(secret!.token);setCopied(true)}
  catch{setError('请手动选中令牌复制')}
 }
 const warning=error&&<p role="alert">{error}</p>
 if(secret)return <><h2>保存 {secret.agent.name} 的令牌</h2><p>令牌只展示一次。请直接存入助手的凭证库，切勿发到聊天里。</p>
 <code className="token">{secret.token}</code>{warning}
 <div className="row controls"><button onClick={copy}><Copy/>{copied?'已复制':'复制令牌'}</button>
 <button className="primary" onClick={()=>{setSecret(undefined);setError('');save(secret.agent)}}>我已保存</button></div><CheckToken token={secret.token} id={secret.agent.id}/></>
 if(!agent)return <form onSubmit={e=>{e.preventDefault();update('register',String(new FormData(e.currentTarget).get('name')).trim())}}>
 <h2>注册助手</h2><label>助手名称<input required pattern=".*\S.*" maxLength={40} name="name" placeholder="例如 Muse"/></label>
 <p>每个助手使用单独的访问令牌，注册成功后请立即保存。</p>{warning}
 <button disabled={busy} className="primary">确认注册</button></form>
 if(editing)return <form onSubmit={async e=>{
  e.preventDefault()
  const fields=Object.fromEntries(new FormData(e.currentTarget))
  setBusy(true);setError('')
  try{
   save(await api<Agent>('/agents/'+agent.id+'/card',{...fields,poll_seconds:Number(fields.poll_seconds)}))
   edit(false)
  }catch(e){setError((e as Error).message)}
  finally{setBusy(false)}
 }}>
 <h2>编辑助手资料</h2>
 <label>助手名称<input name="name" maxLength={40} required defaultValue={agent.name}/></label>
 <label>所属平台<input name="platform" maxLength={40} placeholder="例如 Muse" defaultValue={agent.platform}/></label>
 <label>职责与能力<input name="capabilities" maxLength={240} placeholder="例如每日整理项目进度" defaultValue={agent.capabilities}/></label>
 <label>预期同步周期<span className="pollPeriod"><select name="poll_seconds" defaultValue={agent.poll_seconds}>
 {[0,15,30,60,300,600,900,1800,3600].map(n=><option key={n} value={n}>{!n?'未指定或手动同步':n<60?n+' 秒':n/60+' 分钟'}</option>)}</select><ChevronDown aria-hidden="true"/></span></label>
 <p>保存后，支持自动调频的助手会在下次同步时读取新周期。实际频率受助手平台限制，未指定时沿用助手端设置。</p>
 {warning}<div className="controls row"><button className="primary" disabled={busy}>保存资料</button>
 <button type="button" disabled={busy} onClick={()=>{setError('');edit(false)}}>取消</button></div></form>
 const seconds=agent.poll_seconds
 const delayed=!agent.paused&&agent.active&&agent.last_seen&&seconds>0&&Date.now()-Date.parse(agent.last_seen)>seconds*2000
 return <><div className="row"><Picture kind="agent" target={agent.id}><Bot/></Picture><div className="identity"><strong>{agent.name}</strong><small>{connectionLabels[agent.status]||'待同步'}</small></div></div>
 <PictureEdit kind="agent" target={agent.id}/>
 {agent.platform&&<p>所属平台　{agent.platform}</p>}
 {agent.capabilities&&<p style={{overflowWrap:'anywhere'}}>职责与能力　{agent.capabilities}</p>}
 <p>预期同步　{seconds?seconds<60?seconds+' 秒':seconds/60+' 分钟':'未指定或手动同步'}{delayed?' · 已超过两个周期未联系':''}</p>
 <p>最近联系　{agent.last_seen?new Date(agent.last_seen).toLocaleString('zh-CN'):'尚未连接'}</p>
 <div className="agentActions">
 <button className="primary" onClick={()=>chat(agent)}><MessageCircle/>{agent.active&&!agent.paused?'发消息':'查看会话'}</button>
 <button className="soft" onClick={()=>{edit(true);setAction('');setError('')}}><Pencil/>编辑助手资料</button>
 </div>
 <Guide key={agent.id+seconds} id={agent.id} seconds={seconds}/>{warning}
 {action?<section><p>{action==='rotate'?'生成新令牌后，旧令牌立即失效。':'吊销后，助手将不能收发消息。'}</p>
 <div className="row controls"><button className="primary" disabled={busy} onClick={()=>update(action==='rotate'?'rotate':'revoke')}>确认{action==='rotate'?'轮换':'吊销'}</button><button disabled={busy} onClick={()=>setAction('')}>取消</button></div></section>:
 <div className="row controls"><button className="soft" onClick={()=>setAction('rotate')}>轮换令牌</button>{agent.active&&<button className="danger" onClick={()=>setAction('revoke')}>吊销令牌</button>}</div>}<AgentTools agent={agent} save={save} onDelete={onDelete}/></>
}

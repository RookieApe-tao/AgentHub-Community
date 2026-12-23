import {useAndroidBack} from './Android'
import {Picture,PictureEdit,useReceipts} from './Social'
import {useHistory} from './History'
import {Bubble, Tools, useRead, useUnread} from './Messaging'
import {useLive} from './live'
import {LinkedTasks} from './work'
import {Fragment,useEffect,useRef,useState, type FormEvent} from 'react'
import {ArrowLeft, AtSign, Bot, CirclePlus, MessagesSquare, Users, SendHorizontal} from 'lucide-react'
import {api, type User, type Message} from './api'
import type {Agent} from './controls'

export type Room={id:string,name:string,status:'joined'|'invited',owner:string}
type Member=User & {status:string}
type Assistant=User & {owner:string}
type Discussion={
 id:string,topic:string,agent_ids:string[],leader_id:string,
 rounds:number, minutes:number, round:number, required:string[],approved:string[],
 status:'pending'|'running'|'summary'|'done'|'stopped'|'expired'
}
type Snapshot=Room & {
 bulletin:string,frozen:boolean,
 users:Member[],agents:Assistant[],
 messages:(Message & {agent_id:string|null,discussion_id:string|null})[],
 discussion:Discussion|null
}
type Props={mid?:number,room?:Room,agents:Agent[],friends:User[],me:User,back:()=>void,open:(id:string)=>void}
export type Draft={agent_id:string,group_id:string|null,agent_ids?:string[],group_name?:string}
export function assign(detail:Draft){window.dispatchEvent(new CustomEvent('assign',{detail}))}
const labels={pending:'等待授权',running:'正在讨论',summary:'汇总中',done:'已完成',stopped:'已停止',expired:'已到期'}
function Person({user}:{user:User|Assistant}){
 return <span className="groupPerson"><Picture kind={'owner' in user?'agent':'user'} target={user.id}>{'owner' in user?<Bot/>:<Users/>}</Picture><span>{user.name}<small>@{'owner' in user?String(user.owner):user.id}</small></span></span>
}
function Discuss({agents,busy,submit}:{agents:Assistant[],busy:boolean,submit:(data:unknown)=>void}){
 const [selected,set]=useState(agents.map(a=>a.id))
 const [rounds,change]=useState(2)
 const participants=agents.filter(a=>selected.includes(a.id))
 return <form onSubmit={e=>{
   e.preventDefault()
   const data=new FormData(e.currentTarget)
   submit({topic:data.get('topic'),agent_ids:participants.map(a=>a.id),rounds,minutes:Number(data.get('minutes')),leader_id:data.get('leader')})
 }}>
 <h2>发起自主讨论</h2>
 <label>议题<input name="topic" placeholder="这次讨论要解决什么问题？" required maxLength={200}/></label>
 <p>参与助手</p>
 {agents.map(a=><label className="pick" key={a.id}><input type="checkbox" checked={selected.includes(a.id)} onChange={e=>set(e.target.checked?[...selected,a.id]:selected.filter(id=>id!==a.id))}/><Person user={a}/></label>)}
 <div className="groupFields">
 <label>轮数<input name="rounds" type="number" min="1" max="5" required value={rounds||''} onChange={e=>change(Number(e.target.value))}/></label>
 <label>时间限制（分钟）<input name="minutes" type="number" min="1" max="180" required defaultValue="60"/></label>
 </div>
 <label>汇总助手<select name="leader" required>{participants.map(a=><option key={a.id} value={a.id}>{a.name} · @{a.owner}</option>)}</select></label>
 <p>{participants.length<2?'至少选择两位助手。':'最多 '+(participants.length*rounds+1)+' 次请求。需发起人和助手所有者逐一确认，授权仅限本次讨论与汇总。'}</p>
 <button className="primary" disabled={busy||participants.length<2}>提交授权</button>
 </form>
}
export function Group({mid,room,me,agents,friends,back,open}:Props){
 const [data,set]=useState<Snapshot>()
 const [page,view]=useState(room?'chat':'new')
 const [busy,lock]=useState(false),[error,alert]=useState(''),[offline,warn]=useState(false)
 const [selected,choose]=useState<string[]>([])
 const [picking,pick]=useState(false)
 const feed=useRef<HTMLDivElement>(null)
 const field=useRef<HTMLTextAreaElement>(null)
 const request=useRef(''),revision=useRef(0)
 const path='/groups/'+room?.id
 const joined=room?.status==='joined'
 const history=useHistory<Snapshot['messages'][number]>(feed,'group',joined?room!.id:'','',mid,page==='chat'&&!!data)
 const results=history.items||[]
 useRead(feed,'group',room?.id||'',page==='chat'?history.last:undefined)
 const unread=useUnread(feed,'group',room?.id||'',history.items,history.last!==undefined)
 const owner=data?.owner===me.id&&!data.frozen
 const receipt=useReceipts('group',joined&&page==='chat'?room!.id:'')
 function manage(action:string,payload:object){
  run(async()=>{
   await api(path+'/'+action,payload)
   if(action==='dissolve')open('')
   else await refresh()
  })
 }
 async function metadata(){
  const version=++revision.current
  try{
   const result=await api<Snapshot>(path+'?include_messages=false')
   if(version===revision.current){set(result);warn(false)}
  }catch{if(version===revision.current)warn(true)}
 }
 async function refresh(){await Promise.all([metadata(),history.refresh()])}
 useEffect(()=>{if(joined)void metadata()},[joined])
 useLive(me.id,'group',joined?room!.id:'',refresh)
 const availableFriends=friends.filter(f=>!data?.users.some(u=>u.id===f.id))
 const availableAgents=agents.filter(a=>a.active&&!data?.agents.some(g=>g.id===a.id))
 const mine=data?.agents.filter(a=>a.owner===me.id).map(a=>a.id)??[]
 const d=data?.discussion
 const live=d&&['pending','running','summary'].includes(d.status)
 function navigate(next:string){view(next);alert('')}
 async function run(task:()=>Promise<void>){
  if(busy)return
  lock(true);alert('')
  try{await task()}catch(e){alert((e as Error).message)}finally{lock(false)}
 }
 function members(e:FormEvent<HTMLFormElement>){
  e.preventDefault()
  const form=new FormData(e.currentTarget)
  const selection={user_ids:form.getAll('users'),agent_ids:form.getAll('agents')}
  if(!selection.agent_ids.length&&!selection.user_ids.length)return alert('请选择至少一位好友或助手')
  run(async()=>{
   if(!room){
    const created=await api<Room>('/groups',{name:form.get('name'),...selection})
    open(created.id)
   }else{
    await api(path+'/members',selection);await refresh();navigate('members')
   }
  })
 }
 function act(action:string){
  run(async()=>{
   await api(path+'/'+action,{})
   open(action==='accept'?room!.id:'')
  })
 }
 function discuss(suffix:string,body:unknown={}){
  run(async()=>{await api(path+'/discussions'+suffix,body);await refresh();navigate('chat')})
 }
 function send(){
  const input=field.current!,body=input.value.trim()
  if(!body||busy)return
  request.current||=Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')
  run(async()=>{
   await api(path+'/messages',{body,client_id:request.current,agent_ids:selected})
   request.current='';input.value='';input.dispatchEvent(new Event('input'));choose([]);pick(false);await refresh()
  })
 }
 const chat=page==='chat'&&joined
 const title=page==='new'?'发起群聊':page==='add'?'添加成员':page==='members'?'群成员':page==='discuss'?'讨论设置':room?.name
 const cancel=()=>!room||page==='chat'?back():navigate(page==='add'?'members':'chat')
 useAndroidBack(picking||!!room&&page!=='chat',()=>{if(picking)pick(false);else cancel()},15)
 const botName=(id:string)=>data?.agents.find(a=>a.id===id)?.name||'已离群助手'
 return <main className="group">
 <header><button className="groupBack" aria-label="返回" onClick={cancel}><ArrowLeft/></button>
 <h3>{title}</h3>
 {chat&&<>{history.control}{!live&&<button className="soft" onClick={()=>navigate('discuss')}><MessagesSquare/>发起讨论</button>}<button className="members" aria-label="群成员" onClick={()=>navigate('members')}><Users/><span>群成员</span></button></>}
 </header>
 {error&&<p role="alert">{error}</p>}
 {(offline||history.offline)&&<p role="alert">无法同步群聊，正在重试…</p>}
 {chat&&data?<>{data.bulletin&&<details className="groupNews"><summary>群公告 · {data.bulletin.slice(0,42)}</summary><p>{data.bulletin}</p></details>}<LinkedTasks group={room!.id}/>{d&&<div className="statusBand">
 <strong>{labels[d.status]} · {d.topic}</strong>
 <small>{d.agent_ids.map(id=>botName(id)+' @'+(data.agents.find(a=>a.id===id)?.owner||'已离群')).join('、')} · 汇总人 {botName(d.leader_id)} · {Math.min(d.round,d.rounds)}/{d.rounds} 轮 · {d.minutes} 分钟</small>
 {live&&<div className="groupActions">
 {d.status==='pending'&&<small>待确认 {d.required.filter(u=>!d.approved.includes(u)).map(u=>'@'+u).join('、')}</small>}
 {d.status==='pending'&&d.required.includes(me.id)&&!d.approved.includes(me.id)&&<button className="primary" disabled={busy} onClick={()=>discuss('/'+d.id+'/confirm')}>确认授权</button>}
 {d.required.includes(me.id)&&<button className="danger" disabled={busy} onClick={()=>discuss('/'+d.id+'/stop')}>停止讨论</button>}
 </div>}</div>}
 <div className="feed" ref={feed} onScroll={history.scroll}>{unread.top}{history.start}
 {history.query&&history.items?.length===0&&<p className="muted">未找到匹配的消息</p>}
 {!history.query&&history.items?.length===0&&<p className="muted">普通群消息不会唤醒助手。需要回复时，请点「提及助手」。</p>}
 {results.map(m=>{
 const own=!m.agent_id&&m.sender===me.id
 const name=m.agent_id?m.sender+' · 助手':(data.users.find(u=>u.id===m.sender)?.name||m.sender)+' @'+m.sender
 return <Fragment key={m.id}>{m.id===unread.mark&&!history.query&&unread.divider}<article tabIndex={-1} id={'msg-'+m.id} className={own?'mine':''}>
 <Picture kind={m.agent_id?'agent':'user'} target={m.agent_id||m.sender}><span className="avatar soft">{m.agent_id?<Bot/>:name.slice(0,1)}</span></Picture>
 <div><small>{name}　{new Date(m.created_at).toLocaleString('zh-CN',{hour12:false})}{m.discussion_id?' · 讨论':''}</small><Bubble author={name} reload={history.reload} reply={s=>{
 const el=field.current;if(!el)return
 if(s.length+el.value.length>4000)return alert('引用后超过 4000 字')
 el.value=s+el.value;el.dispatchEvent(new Event('input'));request.current='';history.reset();el.focus()
 }} reportable={!own} kind="group" peer={room!.id} id={m.id} body={m.body} receipt={own&&!m.discussion_id&&receipt(m.id)}/></div>
 </article></Fragment>
 })}{unread.bottom}{history.end}
 </div>
 <div className="write">
 {picking&&<div className="mentions">{data.agents.map(a=><button key={a.id} aria-pressed={selected.includes(a.id)} className={selected.includes(a.id)?'soft':''} onClick={()=>choose(selected.includes(a.id)?selected.filter(id=>id!==a.id):[...selected,a.id])}>@{a.name} · {a.owner}</button>)}
 <button onClick={()=>choose(data.agents.map(a=>a.id))}>@所有助手</button><button onClick={()=>pick(false)}>完成</button></div>}
 {selected.length>0&&<small>请求回复（{selected.length} 位）　{selected.map(botName).join('、')}</small>}
 <textarea ref={field} placeholder="输入群消息…" maxLength={4000} readOnly={busy} onChange={()=>request.current=''} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();send()}}}/>
 <div className="groupActions">
 <Tools field={field} kind="group" peer={room!.id} refresh={refresh}/>
 <button disabled={!data.agents.length||busy} onClick={()=>pick(!picking)}><AtSign/>提及助手</button>
 <button disabled={!mine.length} title={mine.length?'指派给群中自己的助手':'请先添加自己的助手'} onClick={()=>assign({group_id:room!.id,group_name:room!.name,agent_ids:mine,agent_id:mine.length===1?mine[0]:''})}><CirclePlus/>派任务</button>
 <button disabled={busy} className="primary" onClick={send}><SendHorizontal/>发送</button></div>
 </div></>:<div className="scroll"><div className="paper">
 {page==='new'||page==='add'?<form onSubmit={members}>
 {!room&&<label>群名称<input required name="name" maxLength={40} placeholder="输入群名称"/></label>}
 <p>好友 · 需要接受邀请后入群</p>
 {availableFriends.map(f=><label key={f.id} className="pick"><input type="checkbox" name="users" value={f.id}/><Person user={f}/></label>)}
 {!availableFriends.length&&<small>暂无可邀请的好友</small>}
 <p>我的助手 · 仅限自己管理的助手</p>
 {availableAgents.map(a=><label className="pick" key={a.id}><input type="checkbox" name="agents" value={a.id}/><Bot/>{a.name}</label>)}
 {!availableAgents.length&&<small>暂无可添加的助手</small>}
 <div className="row controls"><button className="primary" disabled={busy}>{room?'确认添加':'创建群聊'}</button><button type="button" onClick={cancel}>取消</button></div>
 </form>:!joined?<><h2>加入 {room?.name}</h2><p>群主 @{room?.owner}</p>
 <div className="row controls"><button disabled={busy} className="primary" onClick={()=>act('accept')}>接受邀请</button><button disabled={busy} onClick={()=>act('reject')}>拒绝邀请</button></div></>:
 !data?'正在加载…':page==='discuss'?<Discuss agents={data.agents} busy={busy} submit={payload=>discuss('',payload)}/>:<>
 <div className="row"><Picture kind="group" target={data.id}><span className="avatar soft"><Users/></span></Picture><h2>{data.name}</h2></div>
 {owner&&<><PictureEdit kind="group" target={data.id}/>
 <form className="bulletinForm" onSubmit={e=>{
  e.preventDefault()
  const body=String(new FormData(e.currentTarget).get('body')).trim()
  if(body!==data.bulletin&&confirm(body?'向全群发布这条公告？':'撤下当前公告？'))manage('bulletin',{body})
 }}>
 <label>群公告<textarea key={data.bulletin} name="body" maxLength={500} defaultValue={data.bulletin} placeholder="写下群公告，留空可撤下"/></label>
 <button className="soft" disabled={busy}>更新公告</button></form></>}
 <div className="row"><h2>成员与助手</h2><button className="soft" onClick={()=>navigate('add')}>添加成员</button></div>
 {data.users.map(u=><div className="row roster" key={u.id}><Person user={u}/><small>{u.id===data.owner?'群主':u.status==='invited'?'待接受':'成员'}</small>
 {owner&&u.id!==me.id&&<div className="groupActions">
 {u.status==='joined'&&<button disabled={busy} className="soft" onClick={()=>{if(confirm('将群主权限转让给 @'+u.id+'？你将成为普通成员。'))manage('transfer',{user_id:u.id})}}>转让群主</button>}
 <button disabled={busy} className="danger" onClick={()=>{if(confirm('从群聊移除 @'+u.id+' 及其助手？'))manage('remove',{user_id:u.id})}}>{u.status==='invited'?'取消邀请':'移除成员'}</button>
 </div>}</div>)}
 {data.agents.map(a=><div className="row roster" key={a.id}><Person user={a}/><small>助手</small></div>)}
 {owner&&<section><h3>解散群聊</h3><p>成员将失去聊天记录访问权限，待处理的群请求和讨论会关闭。已派任务和已执行的外部操作不会撤销。</p>
 <button className="danger" disabled={busy} onClick={()=>{
 const confirm_name=prompt('解散后无法恢复。请输入完整群名「'+data.name+'」确认')
 if(confirm_name!==null)manage('dissolve',{confirm_name})
 }}>解散群聊</button></section>}
 {data.owner!==me.id&&<button className="danger" onClick={()=>{if(confirm('确定退出此群？'))act('leave')}}>退出群聊</button>}
 </>}
 </div></div>}
 </main>
}

import {androidClient,ClientSettings,useAndroidBack} from './Android'
import {AgentBase} from './Guide'
import {createPortal} from 'react-dom'
import {Pencil,MessageSquarePlus,Download,Plus,BookOpen} from 'lucide-react'
import {useHistory} from './History'
import {Downloads} from './Downloads'
import {useLive,useCloud} from './live'
import {Library} from './Library'
import {ConnectorCenter,GenerationPanel} from './Connectors'
import {Social, Picture, ContactActions, useReceipts, useSocial} from './Social'
import {Notices} from './Notices'
import {Megaphone} from 'lucide-react'
import {Center,statusName} from './Center'
import {LayoutDashboard,Ellipsis,X,ChevronRight} from 'lucide-react'
import {ForgotPassword} from './AccountSecurity'
import {ChatList, Messaging, Badge, Tools, Bubble, Favorites, useRead,useThreadStatus,useUnread} from './Messaging'
import {Star} from 'lucide-react'
import {SettingsView,sections,preferences,type Site,type Prefs} from './SettingsView'
import {Appeals} from './Appeals'
import {createContext, Fragment, useLayoutEffect, useContext, useState, useEffect, useRef, type FormEvent} from 'react'
import {createRoot} from 'react-dom/client'
import {MessageCircle, Contact, Settings, UserPlus, SendHorizontal, Search, ArrowLeft, Check, LogOut, ArrowRight, MessagesSquare, Users} from 'lucide-react'
import {api, bindWorkspace, type User, type Message, type Relation, type Action} from './api'
import {Bot} from 'lucide-react'
import {AgentInfo, type Agent} from './controls'
import {ListChecks,Inbox} from 'lucide-react'
import {Group,assign,type Room,type Draft} from './groups'
import {Work,LinkedTasks} from './work'
import './style.css'
import './chat.css'

type Branding={agent_api_base?:string,site_name:string,logo_png:string,maintenance:boolean,maintenance_message:string}
const standard:Branding={site_name:'AgentHub',logo_png:'',maintenance:false,maintenance_message:''}
const IdentityContext=createContext(standard)
function Brand(){
 const {logo_png}=useContext(IdentityContext)
 if(logo_png)return <img className="brand" alt="" src={'data:image/png;base64,'+logo_png}/>
 return <svg className="brand" viewBox="0 0 40 40" aria-hidden="true">
 <rect width="40" height="40" rx="12" fill="#10b497"/>
 <path d="M9 29L19 10Q20 8 21 10L31 29M15 23H25" stroke="white" fill="none" strokeWidth="4" strokeLinecap="round"/>
 <circle cx="30" cy="11" r="3" fill="#97ffdf"/>
</svg>}
function Avatar({user,kind='user'}:{user:User,kind?:string}){
 return <Picture kind={kind} target={user.id}><span className="avatar" style={{background:['#42769f','#a26968','#6f68ab','#418173'][user.id.charCodeAt(0)%4]}}>{Array.from(user.name).at(-1)}</span></Picture>
}
function Identity({user}:{user:User}){
 return <><Avatar user={user}/><span className="identity"><strong>{user.name}</strong><small>@{user.id}</small></span></>
}
function Login({done}:{done:(u:User)=>void}){
 const {site_name}=useContext(IdentityContext)
 const [site,configure]=useState<Site>()
 useEffect(()=>{
  const read=()=>api<Site>('/site').then(configure).catch(()=>{})
  read()
  const id=setInterval(read,60000)
  return ()=>clearInterval(id)
 },[])
 const closed=site?.registration_open===false
 const [appeal,setAppeal]=useState(false)
 const [register,toggle]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 useAndroidBack(appeal||register,()=>{setAppeal(false);toggle(false);setError('')})
 async function submit(e:FormEvent<HTMLFormElement>){
  e.preventDefault()
  const fields=Object.fromEntries(new FormData(e.currentTarget))
  if(register&&fields.password!==fields.confirm_password)return setError('两次输入的密码不一致')
  if(!register&&(!/^[a-z0-9_-]{3,32}$/.test(String(fields.id))||String(fields.password).length<8))return setError('账号或密码错误')
  setBusy(true)
  try{done(await api<User>(register?'/register':'/login',fields))}
  catch(err){setError((err as Error).message);setBusy(false)}
 }
 if(appeal)return <Appeals back={()=>{setAppeal(false);setError('')}}/>
 return <div className="auth"><section>
 <aside><div className="row"><Brand/> <span className="siteTitle">{site_name}</span></div>
 <svg viewBox="0 0 320 200" className="art" aria-hidden="true">
   <g fill="none" stroke="#67dec1" strokeWidth="1.5" opacity=".65">
    <path d="M46 65H110Q160 65 160 118V169M276 97H230Q160 97 160 118"/>
    <circle cx="160" cy="120" r="58" strokeDasharray="3 7"/><circle cx="160" cy="120" r="96" strokeOpacity=".2"/>
   </g>
   <g fill="#b2f5de"><circle cx="160" cy="169" r="5"/><circle cx="160" cy="24" r="4"/><circle cx="224" cy="97" r="5"/></g>
   <g transform="translate(18 37)"><rect width="56" height="56" rx="17" fill="#b5adf9"/><Users x="14" y="14" width="28" height="28" color="#212949"/></g>
   <g transform="translate(120 82)"><rect width="80" height="76" rx="26" fill="#13ad91"/><MessagesSquare x="20" y="18" width="40" height="40"/></g>
   <g transform="translate(248 69)"><rect width="56" height="56" rx="17" fill="#ffcf89"/><SendHorizontal x="14" y="14" width="28" height="28" color="#573825"/></g>
 </svg>
 <h2>你的个人工作区</h2><p>通过 ID 添加好友，随时继续对话。</p><a href="/about/">了解 AgentHub</a></aside>
 <div className="authPane"><form onSubmit={submit}><div className="row compact"><Brand/> <span className="siteTitle">{site_name}</span></div>
 <h1>{register?'创建账号':'登录'}</h1>
 {site?.announcement&&<p className="announcement"><strong>站内公告</strong><br/>{site.announcement}</p>}
 {closed&&<p role="status">注册暂时关闭，已有账号仍可登录。</p>}
 <label>用户 ID<input required autoComplete="username" name="id" minLength={register?3:undefined} maxLength={32} pattern={register?"[a-z0-9_\\x2D]{3,32}":undefined} title="3–32 位小写字母、数字、下划线或连字符" placeholder={register?'3–32 位小写字母、数字、_ 或 -':'请输入用户 ID'}/></label>
 {register&&<label>昵称<input name="name" required pattern=".*\S.*" maxLength={40} placeholder="你的显示名称"/></label>}
 <label>密码<input name="password" type="password" required minLength={register?8:undefined} maxLength={128} autoComplete={register?'new-password':'current-password'} placeholder={register?'至少 8 个字符':'请输入密码'}/></label>
 {register&&<label>确认密码<input name="confirm_password" type="password" required maxLength={128} autoComplete="new-password" placeholder="请再次输入密码"/></label>}
 {register&&<small>为处理违规内容，平台管理员可按账号和日期审核好友与助手私聊。每次查询均记录原因。请勿发送密码或密钥。</small>}
 {error&&<p role="alert">{error}</p>}
 <button className="primary" disabled={busy||(register&&closed)}>{register?'注册并登录':'登录'}<ArrowRight/></button>
 {(register||!closed)&&<small>{register?'已有账号？':'还没有账号？'}<button type="button" className="link" onClick={()=>{toggle(!register);setError('')}}>{register?'返回登录':'注册账号'}</button></small>}
 {!register&&<small><button className="link" type="button" onClick={()=>setAppeal(true)}>封号申诉</button></small>}
 <a className="downloadLink" href="/download"><Download/>下载客户端</a>
 <a className="downloadLink" href="/about/#source">许可与源码</a>
 </form>{!register&&<ForgotPassword/>}
 {androidClient&&<details className="loginClient"><summary>更多设置</summary><ClientSettings/></details>}</div></section></div>
}
type ChatProps={toolbar:HTMLDivElement|null,mid?:number,me:User,user:User,agent?:Agent,original?:string}
function Conversation(props:ChatProps){
 const [target,focus]=useState(props.mid)
 const [thread,set]=useState<string|undefined>(props.agent&&props.mid?undefined:''),[list,load]=useState<{id:string,name:string}[]>([]),[error,fail]=useState('')
 const counters=useThreadStatus(props.user.id)
 const path='/agents/'+props.user.id+'/threads'
 function refresh(){api<typeof list>(path).then(load).catch(e=>fail(e.message))}
 useEffect(()=>{if(props.agent){
  refresh()
  if(props.mid)api<{thread_id:string}>('/conversations/agent/'+props.user.id+'/thread/'+props.mid)
   .then(row=>set(row.thread_id)).catch(e=>{focus(undefined);set('');fail(e.message)})
 }},[])
 async function change(rename=false){
  const name=prompt(rename?'重命名':'新会话名称',rename?list.find(t=>t.id===thread)?.name:'')?.trim()
  if(!name)return
  try{const row=await api<{id:string}>(path+(rename?'/'+thread:''),{name});if(!rename)focus(undefined);set(row.id);refresh();fail('')}
  catch(e){fail((e as Error).message)}
 }
 if(thread===undefined)return <p className="muted">正在定位消息…</p>
 const controls=props.agent&&<><select aria-label="助手会话" value={thread} onFocus={refresh} onChange={e=>{focus(undefined);set(e.target.value)}}>
 <option value="">默认会话</option>{list.map(t=><option key={t.id} value={t.id}>{t.name}{counters?.[t.id]?.unread?' · '+counters[t.id].unread+' 未读':''}</option>)}</select>
 {thread&&<button aria-label="重命名" title="重命名" onClick={()=>change(true)}><Pencil/></button>}
 <button aria-label="新会话" title="新会话" onClick={()=>change()}><MessageSquarePlus/><span>新会话</span></button></>
 return <>{error&&<p role="alert">{error}</p>}
 <Timeline {...props} mid={target} controls={controls} key={thread} thread={thread}/></>
}
function Timeline({me,user,agent,original,thread,mid,toolbar,controls}:ChatProps&{thread:string,controls:React.ReactNode}){
 const [pending,setPending]=useState(false),[error,setError]=useState('')
 const feed=useRef<HTMLDivElement>(null),key=useRef(''),input=useRef<HTMLTextAreaElement>(null)
 const path=agent?'/agents/'+user.id+'/messages':'/messages/'+user.id
 const kind=agent?'agent':'friend'
 const receipt=useReceipts(kind,user.id)
 const history=useHistory<Message>(feed,kind,user.id,thread,mid)
 const {items,refresh,offline}=history
 useRead(feed,kind,user.id,history.last,thread)
 const unread=useUnread(feed,kind,user.id,items,history.last!==undefined,thread)
 const mine=(m:Message)=>m.sender===(agent?'user':me.id)
 useLive(me.id,kind,user.id,refresh)
 async function send(){
  const field=input.current!,body=field.value.trim()
  if(!body||pending)return
  setPending(true)
  key.current ||= Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')
  try{await api(path,{client_id:key.current,body,...(agent?{thread_id:thread}:{})});field.value='';field.dispatchEvent(new Event('input'));key.current='';setError('');await refresh()}
  catch(err){setError((err as Error).message)}
  finally{setPending(false);field.focus()}
 }
 return <>{toolbar&&createPortal(<>{controls}{history.control}</>,toolbar)}
 <div ref={feed} className="feed" onScroll={history.scroll}>{unread.top}{history.start}
 {history.query&&items?.length===0&&<p className="muted">未找到匹配的消息</p>}
 {!history.query&&!items?.length&&<p className="muted">{items?agent?'向助手发送第一条消息。':'你们已经是好友了，打个招呼吧。':'正在获取消息…'}</p>}
 {items?.map(m=><Fragment key={m.id}>{m.id===unread.mark&&!history.query&&unread.divider}<article tabIndex={-1} id={'msg-'+m.id} className={mine(m)?'mine':''}>
 <Avatar kind={agent&&!mine(m)?'agent':'user'} user={mine(m)?me:user}/><div><small>{new Date(m.created_at).toLocaleString('zh-CN',{hour12:false})}</small><Bubble author={mine(m)?me.name:original||user.name} reload={history.reload} reply={s=>{
 const el=input.current;if(!el)return
 if(s.length+el.value.length>4000)return setError('引用后超过 4000 字')
 el.value=s+el.value;el.dispatchEvent(new Event('input'));key.current='';history.reset();el.focus()
 }} reportable={!mine(m)} kind={kind} peer={user.id} id={m.id} body={m.body} receipt={mine(m)&&receipt(m.id)}/></div></article></Fragment>)}{unread.bottom}{history.end}</div>
 {agent&&<GenerationPanel id={user.id} thread={thread}/>}
 {offline&&<p role="alert">暂时无法同步，正在重试…</p>}{error&&<p role="alert">{error}</p>}
 {agent&&!agent.active?<p className="muted">令牌已吊销，只可查看历史消息。</p>:<div className="write"><textarea ref={input} onChange={()=>key.current=''} maxLength={4000} readOnly={pending} placeholder="输入消息…" onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();send()}}}/>
 <div className="row"><Tools thread={thread} field={input} kind={kind} peer={user.id} refresh={refresh}/><button disabled={pending} className="primary" onClick={send}><SendHorizontal/>发送</button></div></div>}</>
}
const pages=['会话','通讯录','设置','助手','任务','审批','指挥中心']
const navigationIcons=[MessageCircle,Contact,Settings,Bot,ListChecks,Inbox,LayoutDashboard]
const extraTabs=[5,6,2]

function QuickActions({go}:{go:(tab:number,id:string)=>void}){
 const [open,show]=useState(false)
 useAndroidBack(open,()=>show(false),30)
 const root=useRef<HTMLDivElement>(null),trigger=useRef<HTMLButtonElement>(null)
 useEffect(()=>{
  if(!open)return
  function outside(e:Event){if(!root.current?.contains(e.target as Node))show(false)}
  function escape(e:KeyboardEvent){if(e.key==='Escape'){show(false);trigger.current?.focus()}}
  document.addEventListener('pointerdown',outside)
  document.addEventListener('focusin',outside)
  document.addEventListener('keydown',escape)
  return ()=>{
   document.removeEventListener('pointerdown',outside)
   document.removeEventListener('focusin',outside)
   document.removeEventListener('keydown',escape)
  }
 },[open])
 function choose(tab:number,id:string){show(false);go(tab,id)}
 return <div className="quickActions" ref={root}>
  <button ref={trigger} className="quickAdd" aria-expanded={open} aria-label="快捷操作" title="快捷操作" onClick={()=>show(!open)}><Plus/></button>
  {open&&<div className="quickList" role="group" aria-label="快捷操作列表">
   <button onClick={()=>choose(1,'$find')}><UserPlus/>加好友</button>
   <button onClick={()=>choose(0,'#new')}><Users/>发起群聊</button>
   <button onClick={()=>choose(0,'#library')}><BookOpen/>知识中心</button>
   <button onClick={()=>choose(0,'#saved')}><Star/>我的收藏</button>
   <a href="/download"><Download/>下载客户端</a>
   <a href="/about/#source"><BookOpen/>许可与源码</a>
  </div>}
 </div>
}

function WorkspaceNav({me,tab,open,alerts,pending}:{
 me:User,tab:number,open:(id:number)=>void,alerts:boolean[],pending:number
}){
 const [compact,setCompact]=useState(()=>matchMedia('(max-width:780px)').matches)
 const sheet=useRef<HTMLDialogElement>(null)
 useEffect(()=>{
  const media=matchMedia('(max-width:780px)')
  const change=()=>setCompact(media.matches)
  media.addEventListener('change',change)
  return ()=>media.removeEventListener('change',change)
 },[])
 const moreActive=extraTabs.includes(tab)
 return <>
 <nav aria-label="工作台导航"><Brand/>
 {navigationIcons.map((Icon,id)=>compact&&extraTabs.includes(id)?null:
  <button key={id} aria-current={tab===id?'page':undefined} className={(tab===id?'active ':'')+(id===2?'navSettings':'')} onClick={()=>open(id)}>
   <Icon/>{pages[id]}{alerts[id]&&<i/>}
  </button>)}
 {compact&&<button className={moreActive?'active':''} aria-haspopup="dialog" aria-controls="workspaceMore"
  aria-description={pending?pending+' 项待审批':undefined} onClick={()=>sheet.current?.showModal()}>
  <Ellipsis/>更多{pending>0&&<i/>}
 </button>}
 <Avatar user={me}/></nav>
 {compact&&<dialog ref={sheet} id="workspaceMore" className="moreSheet" aria-labelledby="moreTitle"
  onClick={e=>{if(e.target===e.currentTarget)sheet.current?.close()}}>
  <div>
   <div className="row"><h3 id="moreTitle">更多</h3><button aria-label="关闭更多" onClick={()=>sheet.current?.close()}><X/></button></div>
   {extraTabs.map(id=>{
    const Icon=navigationIcons[id]
    return <button key={id} className="entry" aria-label={pages[id]} aria-current={tab===id?'page':undefined}
     onClick={()=>{sheet.current?.close();open(id)}}>
     <Icon/>{pages[id]}{id===5&&pending>0&&<b>{pending} 项待审批</b>}<ChevronRight/>
    </button>
   })}
   <ClientSettings close={()=>sheet.current?.close()}/>
  </div>
 </dialog>}
 </>
}

function Workspace({me,logout,onName}:{me:User,logout:()=>void,onName:(name:string)=>void}){
 const [prefs,apply]=useState(()=>preferences(me.id))
 const [dark,theme]=useState(()=>matchMedia('(prefers-color-scheme: dark)').matches)
 const [notification,notify]=useState('')
 const lastTotal=useRef<Record<string,number>>({})
 const syncPrefs=useCloud(me.id,'prefs',s=>{
  try{const v=JSON.parse(s);if(typeof v.alerts==='boolean'&&['light','dark','system'].includes(v.theme)&&(!v.quiet||Array.isArray(v.quiet))){
   apply(v);localStorage.setItem('agenthub:prefs:'+me.id,s)
  }}catch{}
 },JSON.stringify(prefs))
 function changePrefs(value:Prefs){
  syncPrefs(JSON.stringify(value))
  apply(value)
  if(!value.alerts)notify('')
  try{localStorage.setItem('agenthub:prefs:'+me.id,JSON.stringify(value))}
  catch{notify('浏览器不支持本地存储，偏好仅当前页面有效。')}
 }
 useEffect(()=>{
  const media=matchMedia('(prefers-color-scheme: dark)')
  const update=()=>theme(media.matches)
  media.addEventListener('change',update)
  return ()=>media.removeEventListener('change',update)
 },[])
 useEffect(()=>{
  if(!notification)return
  const timer=setTimeout(()=>notify(''),5500)
  return ()=>clearTimeout(timer)
 },[notification])
 const [loaded,ready]=useState({friends:false,groups:false})

 const [tab,setTab]=useState(0),[key,select]=useState(''),[detail,show]=useState(false),[list,setList]=useState<Relation[]>([]),[q,filter]=useState(''),[found,lookup]=useState<User>(),[error,alert]=useState(''),[busy,setBusy]=useState(false),[offline,setOffline]=useState(false)
 const sequence=useRef(0)
 // Memory-only marker: detail views opened from Center get an explicit way back.
 const [returnToCenter,setReturnToCenter]=useState(false)
 const returnToCenterRef=useRef(false)
 const [rooms,setRooms]=useState<Room[]>([])
 const [draft,setDraft]=useState<Draft>()
 const [counts,setCounts]=useState({pending:0,blocked:0,overdue:0})
 const room=rooms.find(r=>'#'+r.id===key)
 const sequenceRooms=useRef(0)
 async function lists(){
  const version=++sequenceRooms.current
  try{
   const data=await api<Room[]>('/groups')
   if(version===sequenceRooms.current)setRooms(data)
   setCounts(await api<{pending:number,blocked:number,overdue:number}>('/work-counts'));ready(old=>old.groups?old:{...old,groups:true})
  }catch{setOffline(true)}
 }
 useEffect(()=>{
  lists();const timer=setInterval(lists,4000)
  const start=(event:Event)=>{go(4);setDraft((event as CustomEvent<Draft>).detail)}
  const jump=(e:Event)=>go(4,(e as CustomEvent<string>).detail)
  window.addEventListener('openTask',jump)
  window.addEventListener('assign',start)
  return ()=>{clearInterval(timer);window.removeEventListener('assign',start);window.removeEventListener('openTask',jump)}
 },[])
 function enter(id:string){
  lists().then(()=>go(0,id?'#'+id:'',!!id))
 }
 const [agents,setAgents]=useState<Agent[]>([])
 const agent=agents.find(a=>key==='$'+a.id)
 const matches=agents.filter(a=>a.name.toLowerCase().includes(q.toLowerCase()))
 function save(a:Agent){setAgents(old=>[a,...old.filter(i=>i.id!==a.id)]);filter('');go(3,'$'+a.id)}
 async function refresh(){
  const token=++sequence.current
  try{const result=await api<Relation[]>('/friends');if(token===sequence.current){setList(result);setOffline(false);ready(old=>old.friends?old:{...old,friends:true})}}
  catch{setOffline(true)}
 }
 useEffect(()=>{
  async function sync(){
   try{setAgents(await api<Agent[]>('/agents'))}
   catch(e){alert((e as Error).message)}
  }
  refresh();sync()
  const id=setInterval(refresh,4000),aid=setInterval(sync,12000)
  return ()=>{clearInterval(id);clearInterval(aid)}
 },[])
 const {contacts}=useSocial()
 const aliases=new Map(contacts.map(c=>[c.peer,c.remark]))
 const friends=list.filter(r=>r.status==='friend').map(r=>({...r,user:{...r.user,name:aliases.get(r.user.id)||r.user.name}})),requests=list.filter(r=>r.status!=='friend')
 const visible=friends.filter(({user})=>(user.name+'@'+user.id+' '+list.find(r=>r.user.id===user.id)?.user.name).toLowerCase().includes(q.toLowerCase()))
 const chosen=agent||friends.find(r=>r.user.id===key)?.user
 const incoming=requests.filter(r=>r.status==='incoming').length
 const invitations=rooms.filter(r=>r.status==='invited').length
 useEffect(()=>{
  const totals:Record<string,number>={}
  if(loaded.friends)totals['好友申请']=incoming
  if(loaded.groups)Object.assign(totals,{'群邀请':invitations,'待审批':counts.pending,'阻塞任务':counts.blocked,'逾期任务':counts.overdue})
  const changes=Object.keys(totals).filter(k=>!prefs.quiet?.includes(k)&&totals[k]>lastTotal.current[k])
  if(prefs.alerts&&changes.length)notify(changes.map(k=>k+' · '+totals[k]).join('　'))
  lastTotal.current=totals
 },[loaded,incoming,invitations,counts.pending,counts.blocked,counts.overdue,prefs.alerts])
 const [mid,locate]=useState<number>(),[source,cite]=useState('')
 const route={tab,key,detail,mid,source,returnToCenter,draft}
 const stack=useRef<(typeof route)[]>([])
 useLayoutEffect(()=>{
  if(!androidClient)return
  const entries=stack.current
  // A list is a single destination regardless of which item was last selected.
  const index=entries.findIndex(r=>r.tab===tab&&r.detail===detail&&
    (!detail||(r.key===key&&r.mid===mid&&r.source===source)))
  if(index>=0)entries.splice(index)
  entries.push(route)
  if(entries.length>48)entries.splice(1,1)
 },[tab,key,detail,mid,source,returnToCenter,draft])
 useAndroidBack(detail||tab!==0||!!q,()=>{
  if(!detail&&q){filter('');return}
  const previous=stack.current.at(-2)
  if(!previous){go(0,'',false,false);return}
  go(previous.tab,previous.key,previous.detail,previous.returnToCenter)
  locate(previous.mid);cite(previous.source);setDraft(previous.draft)
 },0)
 useEffect(()=>{
  const jump=(e:Event)=>{go(0,'#library');cite((e as CustomEvent).detail)}
  window.addEventListener('citation',jump);return ()=>window.removeEventListener('citation',jump)
 },[tab])
 function jump(t:number,id:string,n?:number){go(t,id);locate(n)}
 function go(t:number,id='',open=true,origin?:boolean){
  const keep=[3,4,5].includes(t)&&(origin===true||(origin===undefined&&returnToCenterRef.current))
  returnToCenterRef.current=keep;setReturnToCenter(keep)
  if(t!==tab)filter('')
  locate(undefined);cite('');setDraft(undefined);setTab(t);select(id);show(open);alert('');lookup(undefined)
 }
 async function run(action:()=>Promise<void>){
  if(busy)return
  setBusy(true);alert('')
  try{await action()}catch(err){alert((err as Error).message)}finally{setBusy(false)}
 }
 function change(id:string,action:Action,note=''){
  run(async()=>{await api('/friends/'+id,{action,note});await refresh();filter('');go(1,action==='accept'?id:'')})
 }
 function find(e:FormEvent<HTMLFormElement>){
  e.preventDefault()
  const id=String(new FormData(e.currentTarget).get('target')).trim().replace(/^@/,'')
  lookup(undefined)
  if(!/^[a-z0-9_-]{3,32}$/.test(id))return alert('请输入完整的小写用户 ID')
  if(id===me.id)return alert('这是你自己的账号')
  run(async()=>lookup(await api<User>('/users/'+id)))
 }
 const {site_name}=useContext(IdentityContext)
 const [toolbar,setToolbar]=useState<HTMLDivElement|null>(null)
 const [noticeRequest,openNotices]=useState(0)
 const add=<button className="soft" onClick={()=>go(1,'$find')}><UserPlus/>加好友</button>
 function request(r:Relation){
  const {user,status,note}=r
  return <section key={user.id}><div className="row"><Identity user={user}/></div>
  {note&&<p>{note}</p>}<div className="row">
  {status==='incoming'?<><button disabled={busy} className="primary" onClick={()=>change(user.id,'accept')}><Check/>接受</button><button disabled={busy} onClick={()=>change(user.id,'reject')}>拒绝</button></>:status==='outgoing'?<><small>等待对方确认</small><button disabled={busy} onClick={()=>change(user.id,'withdraw')}>撤回</button></>:chat(user)}</div>{status==='incoming'&&<ContactActions user={user} friend={false} done={contactDone}/>}</section>
 }
 function contactDone(){refresh();go(1)}
 const chat=(user:User)=><button className="primary" onClick={()=>go(0,user.id)}><MessageCircle/>发消息</button>
 const match=list.find(r=>r.user.id===found?.id)
 const title=key==='#library'?'知识中心':key==='$connect'?'接入与对比':key==='#saved'?'我的收藏':tab===3?(key==='$register'?'注册助手':'助手资料'):tab===2?sections.find(r=>r.key===key)?.label:tab===1?(key==='$find'?'添加好友':chosen?'好友资料':'新的朋友'):chosen?.name||'会话'
 const targets=[
  ...rooms.map(r=>({kind:'group',peer:r.id,name:r.name,subtitle:r.status==='invited'?'待接受邀请':'群聊',invited:r.status==='invited'})),
  ...agents.map(a=>({kind:'agent',peer:a.id,name:a.name,subtitle:statusName(a)})),
  ...friends.map(({user})=>({kind:'friend',peer:user.id,name:user.name,subtitle:'@'+user.id}))
 ]
 return <Messaging targets={targets} notify={notify} enabled={prefs.alerts&&!prefs.quiet?.includes('聊天消息')}><div className={'shell '+(detail?'detail ':'')+((prefs.theme==='system'?dark:prefs.theme==='dark')?'night':'')}>
 <Notices key={me.id} account={me.id} request={noticeRequest}/>
 {notification&&<button role="status" className="reminder" onClick={()=>notify('')}>{notification}　×</button>}
 <WorkspaceNav me={me} tab={tab} open={t=>go(t,'',false,false)} pending={counts.pending}
  alerts={[invitations>0,incoming>0,false,false,counts.blocked>0||counts.overdue>0,counts.pending>0,false]}/>
 {tab===6?<Center go={(t,id='',open=true)=>go(t,id,open,true)}/>:tab>=4?<Work key={tab+key} initialId={key} openItem={(mode,id)=>go(mode==='tasks'?4:mode==='approvals'?5:0,id)} mode={tab===4?'tasks':'approvals'} agents={agents} onBack={()=>go(0,'',false,false)} setDetail={show} draft={draft} backToCenter={returnToCenter?()=>go(6,'',false,false):undefined}/>:<>
 <div className="side">{returnToCenter&&tab===3&&!detail&&<button type="button" className="soft" aria-label="返回指挥中心" onClick={()=>go(6,'',false,false)} style={{display:'inline-flex',margin:'0 6px 14px'}}><ArrowLeft/><span>返回指挥中心</span></button>}<div className="row"><h2 className="siteTitle" title={tab?pages[tab]:site_name}>{tab?pages[tab]:site_name}</h2>{tab===0&&<button className="noticeOpen" title="公告与通知" aria-label="公告与通知" onClick={()=>openNotices(n=>n+1)}><Megaphone size={19}/></button>}{tab===3?<button className="soft" onClick={()=>go(3,'$register')}>注册助手</button>:tab===0?<QuickActions go={go}/>:tab!==2&&add}</div>
 {tab===2?<>{sections.map(({key:id,label,icon:Icon})=><button key={id} className={'entry '+(id===key?'selected':'')} onClick={()=>go(2,id)}><Icon/>{label}</button>)}<ClientSettings/></>:<>
 <div className="search"><Search/><input value={q} placeholder={tab===3?'搜索助手':tab?'搜索联系人':'搜索会话'} onChange={e=>filter(e.target.value)}/></div>
  {!tab&&<>
 <ChatList query={q} active={key} go={(id,n)=>n?jump(0,id,n):go(0,id,!!id)}/>
 </>}
 {tab===1&&<button className={'entry '+(!key?'selected':'')} onClick={()=>go(1)}><UserPlus/>新的朋友{incoming>0&&<b>{incoming}</b>}</button>}
 {tab===3&&<><button className="entry" onClick={()=>go(3,'$connect')}><Bot/>接入与对比</button><small>助手 · {matches.length}</small>{matches.map(a=><button className={'entry '+(agent?.id===a.id?'selected':'')} key={a.id} onClick={()=>go(tab,'$'+a.id)}><span className="avatar soft"><Bot/></span><span className="identity"><strong>{a.name}</strong><small>{statusName(a)}</small></span><Badge kind="agent" peer={a.id}/></button>)}{tab===3&&!matches.length&&<p className="muted">暂无匹配的助手</p>}</>}
 {tab===1&&<><small>好友 · {visible.length}</small>
 {visible.map(({user})=><button key={user.id} className={'entry '+(user.id===chosen?.id?'selected':'')} onClick={()=>go(tab,user.id)}><Identity user={user}/><Badge kind="friend" peer={user.id}/></button>)}
 {!visible.length&&<p className="muted">{q?'未找到匹配结果':tab?'暂无好友':'暂无会话'}</p>}</>}</>}
 {offline&&<p role="alert">暂时无法同步，正在重试…</p>}</div>
  {!tab&&(room||key==='#new')?<Group mid={mid} key={key+':'+mid} room={room} me={me} agents={agents} friends={friends.map(f=>f.user)} back={()=>go(0,'',false,false)} open={enter}/>:<main><header>{(!returnToCenter||detail)&&<button className={returnToCenter?'soft':undefined} aria-label={returnToCenter?'返回指挥中心':'返回'} onClick={()=>returnToCenter?go(6,'',false,false):show(false)} style={returnToCenter?{display:'flex'}:undefined}><ArrowLeft/>{returnToCenter&&<span>返回指挥中心</span>}</button>}<h3>{title}</h3>{!tab&&chosen&&<div className="chatTools" ref={setToolbar}/>}{!tab&&agent?.active&&!agent.paused&&agent.permissions?.includes("tasks")&&<button className="soft assignButton" onClick={()=>assign({group_id:null,agent_id:agent.id})}>派任务</button>}</header>
 {error&&<p role="alert">{error}</p>}
 {!tab&&agent&&<LinkedTasks key={agent.id} agent={agent.id}/>}
 {!tab&&chosen?<Conversation toolbar={toolbar} mid={mid} original={agent?agent.name:list.find(r=>r.user.id===chosen.id)?.user.name} me={me} user={chosen} agent={agent} key={(agent?'$'+agent.id:chosen.id)+':'+mid}/>:<div className="scroll"><div className={tab===2?'paper preferencesPanel':'paper'}>
 {key==='#library'?<Library initial={source} agents={agents} open={jump}/>:key==='$connect'?<ConnectorCenter agents={agents}/>:key==='#saved'?<Favorites open={(id,n)=>jump(0,id,n)}/>:tab===3?<AgentInfo key={key} agent={agent} save={save} onDelete={id=>{setAgents(old=>old.filter(a=>a.id!==id));go(3,'',false)}} chat={a=>go(0,'$'+a.id)}/>:tab===2?<SettingsView page={key} key={key} prefs={prefs} change={changePrefs} onName={onName}
 identity={<Identity user={me}/>}
 logout={<button className="danger" disabled={busy} onClick={()=>run(async()=>{await api('/logout',{});logout()})}><LogOut/>退出登录</button>}/>:
 !tab?<div className="empty"><MessagesSquare/><h2>选择一段会话</h2><p>从会话列表打开好友、群聊或助手。</p><button className="primary" onClick={()=>go(1,'$find')}><UserPlus/>添加好友</button></div>:
 key==='$find'?<><h2>通过用户 ID 查找</h2><p>我的 ID　@{me.id}</p>
 <form className="row" onSubmit={find}><input name="target" required autoComplete="off" onChange={()=>{lookup(undefined);alert('')}} placeholder="输入完整用户 ID"/><button className="primary" disabled={busy}><Search/>查找</button></form>
 {found&&(match?request(match):<section><div className="row"><Identity user={found}/></div>
 <form onSubmit={e=>{e.preventDefault();change(found.id,'request',String(new FormData(e.currentTarget).get('note')))}}><label>验证消息<input name="note" maxLength={200} defaultValue={'你好，我是'+me.name+'，想添加你为好友。'}/></label><button className="primary" disabled={busy}>发送申请</button></form><ContactActions key={found.id} user={found} friend={false} done={contactDone}/></section>)}</>:
 chosen?<><div className="row"><Identity user={chosen}/></div><p>昵称 · {list.find(r=>r.user.id===chosen.id)?.user.name}</p><p>{list.find(r=>r.user.id===chosen.id)?.signature}</p>{chat(chosen)}<ContactActions key={chosen.id} user={chosen} friend done={contactDone}/></>:
 <><div className="row"><h2>好友申请</h2>{add}</div>{requests.length?requests.map(request):<p>暂无待处理申请</p>}<small>添加好友后可以互发私信，个人工作区仍保持私密。</small></>}
 </div></div>}
 </main>}</>}</div></Messaging>
}
function Session(){
 const [user,setUser]=useState<User|null>()
 useEffect(()=>{
  const expire=()=>setUser(null)
  window.addEventListener('sessionExpired',expire)
  api<User>('/me').then(setUser).catch(expire)
  return ()=>window.removeEventListener('sessionExpired',expire)
 },[])
 if(user===undefined)return <p className="muted">正在载入工作区…</p>
 bindWorkspace(user?.id||'')
 return user?<Social id={user.id} key={user.id}><Workspace me={user} onName={name=>setUser(old=>old&&old.id===user.id?{...old,name}:old)} logout={()=>setUser(null)}/></Social>:<Login done={setUser}/>
}
function Maintenance(){
 const {site_name,maintenance_message}=useContext(IdentityContext)
 const [status,setStatus]=useState('')
 async function leave(){
  try{await api('/logout',{});setStatus('已退出登录')}
  catch{setStatus('退出失败，请重试')}
 }
 return <div className="maintenance"><section>
  <div className="row"><Brand/><strong>{site_name}</strong></div>
  <h1>系统维护中</h1><p>{maintenance_message||'服务暂时不可用，请稍后再试。'}</p>
  <small>每 30 秒检查一次，恢复后自动返回。</small>
  <div className="row"><button className="primary" onClick={()=>location.reload()}>重新检查</button>
  {status==='已退出登录'?null:<button className="link" onClick={leave}>退出登录</button>}</div>
  <small role="status">{status}</small>
 </section></div>
}
function App(){
 const [brand,update]=useState<Branding>()
 useEffect(()=>{
  let active=true,seq=0
  async function read(){
   const id=++seq
   try{
    const next=await api<Branding>('/branding')
    if(!active||seq!==id)return
    document.title=next.site_name+' · '+(next.maintenance?'系统维护中':'个人工作区')
    update(next)
   }catch{if(active&&id===seq)update(old=>old??standard)}
  }
  void read()
  const tick=()=>{if(!document.hidden)void read()}
  const timer=setInterval(tick,30000)
  window.addEventListener('maintenance',read)
  document.addEventListener('visibilitychange',tick)
  return ()=>{active=false;clearInterval(timer);window.removeEventListener('maintenance',read);document.removeEventListener('visibilitychange',tick)}
 },[])
 if(!brand)return <p className="muted">正在加载站点…</p>
 if(location.pathname.replace(/\/$/,'')==='/download')return <Downloads name={brand.site_name}/>
 return <IdentityContext.Provider value={brand}>{brand.maintenance?<Maintenance/>:<AgentBase.Provider value={brand.agent_api_base || ""}><Session/></AgentBase.Provider>}</IdentityContext.Provider>
}
createRoot(document.getElementById('root')!).render(<App/>)

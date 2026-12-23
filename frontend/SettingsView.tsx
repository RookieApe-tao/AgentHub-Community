import {Ecosystem} from './Ecosystem'
import {PictureEdit,Blacklist,useSocial} from './Social'
import {OfflinePush,Recovery} from './AccountSecurity'
import {useEffect,useState,type ReactNode} from 'react'
import {FolderOpen,Info,Bell,KeyRound,Megaphone,Monitor,Shield,UserRound} from 'lucide-react'
import {api} from './api'
import {Password} from './controls'

type Session={id:string,current:boolean,expires:number,device:string,created_at:number}
type Settings={name:string,signature:string,allow_requests:boolean,sessions:Session[],announcement:string}
export type Site={registration_open:boolean,announcement:string}
export const sections=[
 {key:'',label:'个人资料',icon:UserRound},
 {key:'privacy',label:'隐私设置',icon:Shield},
 {key:'password',label:'修改密码',icon:KeyRound},
 {key:'sessions',label:'登录会话',icon:Monitor},
 {key:'appearance',label:'提醒与外观',icon:Bell},
 {key:'ecosystem',label:'工具与渠道',icon:Monitor},
 {key:'files',label:'我的文件',icon:FolderOpen},
 {key:'about',label:'关于与反馈',icon:Info},
 {key:'notice',label:'站内公告',icon:Megaphone}
]
export type Prefs={alerts:boolean,quiet?:string[],theme:'light'|'dark'|'system'}
export function preferences(id:string):Prefs{
 try{
  const data=JSON.parse(localStorage.getItem('agenthub:prefs:'+id)||'{}')
  return {quiet:Array.isArray(data.quiet)?data.quiet:[],alerts:data.alerts!==false,theme:['light','dark','system'].includes(data.theme)?data.theme:'light'}
 }catch{return {alerts:true,theme:'light'}}
}

function Appearance({prefs,change}:{prefs:Prefs,change:(v:Prefs)=>void}){
 return <>
 <label className="toggle">前台提醒<input type="checkbox" checked={prefs.alerts} onChange={e=>change({...prefs,alerts:e.target.checked})}/></label>
 <p>工作台打开时，显示以下类别的新提醒。</p>
 <div className="alertChoices">
 {['聊天消息','好友申请','群邀请','待审批','阻塞任务','逾期任务'].map(k=><label className="toggle" key={k}>{k}
 <input type="checkbox" disabled={!prefs.alerts} checked={!prefs.quiet?.includes(k)} onChange={e=>change({...prefs,quiet:e.target.checked?prefs.quiet?.filter(x=>x!==k):[...prefs.quiet||[],k]})}/></label>)}
 </div>
 <OfflinePush/><section><h3>外观</h3>
 <div className="themeChoice" role="group" aria-label="外观模式">{(['light','dark','system'] as const).map((theme,i)=>
 <button key={theme} aria-pressed={prefs.theme===theme} className={prefs.theme===theme?'soft':''} onClick={()=>change({...prefs,theme})}>{['浅色','深色','跟随系统'][i]}</button>)}</div>
 <p>前台提醒与外观按账号跨设备同步。离线推送需在每台设备单独授权。</p></section>
 </>
}
function timestamp(seconds:number){return new Date(seconds*1000).toLocaleString('zh-CN',{hour12:false})}

type Props={
 page:string,identity:ReactNode,logout:ReactNode,onName:(name:string)=>void,
 prefs:Prefs,change:(v:Prefs)=>void
}
export function SettingsView({page,identity,logout,onName,prefs,change}:Props){
 const {id}=useSocial()
 const [data,setData]=useState<Settings>()
 const [busy,wait]=useState(false)
 const [error,fail]=useState('')
 const [success,report]=useState('')
 const [target,confirm]=useState('')
 const [retry,load]=useState(0)

 useEffect(()=>{
  if(['appearance','password','files','about'].includes(page))return
  let cancelled=false
  api<Settings>('/settings').then(s=>{
   if(!cancelled){setData(s);onName(s.name)}
  }).catch(e=>{if(!cancelled)fail(e.message)})
  return ()=>{cancelled=true}
 },[page,retry])

 async function write(path:string,payload:object){
  wait(true);fail('');report('')
  try{
   const result=await api<Settings>(path,payload)
   setData(result);onName(result.name);confirm('')
   report(path==='/settings'?'已保存':'已退出所选会话')
  }catch(e){fail((e as Error).message)}
  finally{wait(false)}
 }
 function revoke(id:string,title:string){
  return target!==id?<button className="danger" disabled={busy} onClick={()=>confirm(id)}>{title}</button>:
   <div className="row"><button disabled={busy} className="danger" onClick={()=>write('/sessions/'+encodeURIComponent(id)+'/revoke',{})}>确认退出</button>
   <button disabled={busy} onClick={()=>confirm('')}>取消</button></div>
 }
 if(page==='ecosystem')return <Ecosystem/>
 if(page==='files')return <Files/>
 if(page==='appearance')return <Appearance prefs={prefs} change={change}/>
 if(page==='about')return <About/>
 if(page==='password')return <><Password/><Recovery/><CloseAccount id={id}/></>
 return <>
 {!page&&<div className="profileHeading"><div className="row">{identity}</div><PictureEdit kind="user" target={id}/></div>}
 {error&&<p role="alert">{error}</p>}
 {success&&<p role="status">{success}</p>}
 {!data?error?<button onClick={()=>{fail('');load(retry+1)}}>重试</button>:<p>正在读取设置…</p>:
 page==='notice'?<p className="announcement">{data.announcement||'暂无公告'}</p>:
 page==='sessions'?<>
 <div className="row controls"><h3>在线设备 · {data.sessions.length}</h3>
 {data.sessions.some(s=>!s.current)&&revoke('others','退出其他会话')}</div>
 {data.sessions.map(s=><section key={s.id}>
 <div className="row controls"><strong>{s.device||'未知设备'}</strong>{s.current?<small>当前会话</small>:revoke(s.id,'退出')}</div>
 <p>{s.created_at?'登录于 '+timestamp(s.created_at):'旧会话'}<br/>到期时间　{timestamp(s.expires)}</p>
 </section>)}
 <History/>
 </>:page==='privacy'?<><form onSubmit={e=>{
   e.preventDefault()
   write('/settings',{name:data.name,allow_requests:new FormData(e.currentTarget).has('allow_requests')})
 }}>
 <label className="toggle">允许好友申请<input type="checkbox" name="allow_requests" defaultChecked={data.allow_requests}/></label>
 <p>关闭后其他用户将无法向你发送新的好友申请，已有好友关系不受影响。</p>
 <button className="primary" disabled={busy}>保存设置</button></form><Blacklist/></>:
 <form onSubmit={e=>{
   e.preventDefault()
   write('/settings',{name:String(new FormData(e.currentTarget).get('name')).trim(),signature:new FormData(e.currentTarget).get('signature'),allow_requests:data.allow_requests})
 }}>
 <label>昵称<input name="name" defaultValue={data.name} maxLength={40} required pattern=".*\S.*"/></label>
 <label>个性签名（仅好友可见）<input name="signature" defaultValue={data.signature} maxLength={120}/></label>
 <button disabled={busy} className="primary">保存资料</button></form>}
 {!page&&<section>{logout}</section>}
 </>
}

function History(){
 const [data,set]=useState<{occurred_at:string,success:boolean}[]>()
 const [error,fail]=useState('')
 useEffect(()=>{api<NonNullable<typeof data>>('/personal/history').then(set).catch(e=>fail(e.message))},[])
 return <section><h3>最近登录记录</h3>{error||(!data?'正在加载…':!data.length?'暂无记录':data.map((r,i)=>
 <div className="row loginRecord" key={i}><span>{new Date(r.occurred_at).toLocaleString('zh-CN')}</span>
 <span className={r.success?'':'danger'}>{r.success?'登录成功':'登录失败'}</span></div>))}</section>
}

type Listing={used:number,quota:number|null,more:boolean,items:{id:string,name:string,uploaded:number,size:number}[]}
function size(n:number){
 return n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KiB':(n/1048576).toFixed(2)+' MiB'
}
function Files(){
 const [data,set]=useState<Listing>()
 const [q,search]=useState('')
 const [page,go]=useState(1)
 const [revision,reload]=useState(0)
 const [error,fail]=useState('')
 const [busy,wait]=useState(false)
 useEffect(()=>{
  let live=true
  fail('')
  api<Listing>('/personal/files?page='+page+'&q='+encodeURIComponent(q)).then(result=>{
   if(!live)return
   if(page>1&&!result.items.length)go(page-1)
   else set(result)
  }).catch(e=>{if(live)fail(e.message)})
  return ()=>{live=false}
 },[q,page,revision])
 async function remove(id:string,name:string){
  if(!window.confirm('永久删除「'+name+'」？聊天中的所有人将无法再下载此附件。'))return
  wait(true)
  try{await api('/personal/files/'+id+'/delete',{});reload(x=>x+1)}
  catch(e){fail((e as Error).message)}finally{wait(false)}
 }
 return <>
 {data&&<><h3>已用 {size(data.used)}　<small>{data.quota===null?'不限容量':'共 '+size(data.quota)}</small></h3>
 {data.quota!==null&&<progress aria-label="附件空间" style={{width:'100%',accentColor:'var(--teal)'}} value={data.used} max={data.quota||1}/>}</>}
 <p>包含你和名下助手上传的附件。删除后，聊天记录中的下载链接也会失效。</p>
 <input type="search" aria-label="搜索文件名" placeholder="搜索文件名" maxLength={120} value={q} onChange={e=>{search(e.target.value);go(1)}}/>
 {error?<p role="alert">{error}</p>:!data?<p>正在读取文件…</p>:!data.items.length?<p>{q?'没有匹配的文件':'暂无附件'}</p>:
 data.items.map(f=><section className="row storedFile" key={f.id}>
 <div style={{minWidth:0,flex:1}}><strong>{f.name}</strong><br/><small>{size(f.size)} · {timestamp(f.uploaded)}</small></div>
 <button className="danger" disabled={busy} onClick={()=>remove(f.id,f.name)}>删除</button></section>)}
 {(page>1||data?.more)&&<div className="row"><button disabled={page===1} onClick={()=>go(page-1)}>上一页</button>{page}<button disabled={!data?.more} onClick={()=>go(page+1)}>下一页</button></div>}
 </>
}

function About(){
 const [busy,wait]=useState(false)
 const [message,show]=useState('')
 return <><h3>AgentHub · 工作台</h3>
 <p>在同一个工作台与好友、助手沟通，跟踪任务进展和审批请求。</p>
 <section><h3>版本更新 · 个人中心</h3>
 <p>新增好友签名、登录历史和附件清理。聊天中的操作按钮已移到消息下方。</p>
 <button onClick={()=>location.reload()}>重新加载最新工作台</button></section>
 <section><h3>意见反馈</h3><p>回复将通过站内通知送达。请勿提交密码、令牌或恢复码。</p>
 <form onSubmit={async e=>{
  e.preventDefault()
  const form=e.currentTarget
  wait(true);show('')
  try{await api('/personal/feedback',{body:new FormData(form).get('body')});form.reset();show('反馈已提交')}
  catch(e){show((e as Error).message)}finally{wait(false)}
 }}>
 <textarea name="body" aria-label="反馈内容" required maxLength={2000} rows={5} placeholder="请描述遇到的问题或建议"/>
 <button className="primary" disabled={busy}>提交反馈</button><span role="status">{message}</span></form></section></>
}

function CloseAccount({id}:{id:string}){
 const [busy,wait]=useState(false)
 const [error,fail]=useState('')
 return <section><details className="closeAccount"><summary>注销账号</summary>
 <p>注销不可恢复。所有设备将退出，助手令牌和恢复码失效，头像、签名和上传的附件将被删除。账号 ID 将保留，无法重新注册。历史消息、任务、审计记录和已有备份仍会保留。</p>
 <form onSubmit={async e=>{
  e.preventDefault()
  const data=new FormData(e.currentTarget)
  if(data.get('id')!==id)return fail('账号 ID 不匹配')
  if(!confirm('永久注销 @'+id+' 并删除全部附件？'))return
  wait(true);fail('')
  try{await api('/personal/close',{id,password:data.get('password')});location.reload()}
  catch(e){fail((e as Error).message)}finally{wait(false)}
 }}>
 <label>输入账号 ID 确认<input name="id" required autoComplete="off"/></label>
 <label>当前密码<input name="password" required type="password" autoComplete="current-password"/></label>
 {error&&<p role="alert">{error}</p>}<button className="danger" disabled={busy}>永久注销</button>
 </form></details></section>
}

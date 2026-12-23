import {useDraft} from './live'
import {SaveNote} from './Library'
import {Reading,CopyText} from './Reading'
import {createContext,useContext,useEffect,useLayoutEffect,useState,useRef,type RefObject,type ReactNode} from 'react'
import {createPortal} from 'react-dom'
import {Bot,Users,Ellipsis,Search,Flag,Star,Paperclip,BellOff,Bell,Download,ArrowUp,ArrowDown} from 'lucide-react'
import {Picture,ImagePreview,QuickInsert,useSocial} from './Social'
import {api} from './api'

type State={threads?:Record<string,{read_id:number,unread:number}>,kind:string,peer:string,read_id:number,muted:boolean,unread:number,pinned?:boolean,marked?:boolean,hidden?:boolean}
type Saved=Pick<State,'kind'|'peer'>&{id:number,body:string,created_at:string}
type Store={targets:Target[],rows:State[],saved:Saved[],refresh:()=>void,warn:(s:string)=>void}
const Context=createContext<Store>({targets:[],rows:[],saved:[],refresh(){},warn(){}})
const path=(kind:string,peer:string)=>'/conversations/'+kind+'/'+peer
const UPLOAD_ACCEPT='.txt,.md,.markdown,.log,.csv,.tsv,.json,.xml,.yaml,.yml,.ini,.conf,.cfg,.html,.htm,.png,.jpg,.jpeg,.gif,.webp,.bmp,.pdf,.docx,.xlsx'
const UPLOAD_TYPES='文本（TXT、MD、CSV、JSON、XML、YAML、HTML 等）、图片（PNG、JPEG、GIF、WebP、BMP）及 PDF、DOCX、XLSX'
const IMAGE_FILE=/\.(png|jpe?g|gif|webp|bmp)$/i
const TEXT_FILE=/\.(txt|md|markdown|log|csv|tsv|json|xml|yaml|yml|ini|conf|cfg|html?|pdf|docx|xlsx)$/i
export function Messaging({children,notify,enabled,targets}:{targets:Target[],children:ReactNode,notify:(s:string)=>void,enabled:boolean}){
 const [rows,setRows]=useState<State[]>([])
 const [saved,setSaved]=useState<Saved[]>([])
 const previous=useRef<State[]|undefined>(undefined),seq=useRef(0)
 async function refresh(){
  const id=++seq.current
  try{
   const [list,stars]=await Promise.all([api<State[]>('/conversations'),api<Saved[]>('/favorites')])
   if(seq.current!==id)return
   if(enabled&&previous.current&&list.some(s=>!s.muted&&s.unread>(previous.current?.find(p=>p.kind===s.kind&&p.peer===s.peer)?.unread??0)))notify('收到新消息')
   previous.current=list;setRows(list);setSaved(stars)
  }catch{/* Retry on the next short poll. */}
 }
 useEffect(()=>{refresh();const timer=setInterval(refresh,5000);return()=>clearInterval(timer)},[enabled])
 return <Context.Provider value={{targets,rows,saved,refresh,warn:notify}}>{children}</Context.Provider>
}
export function Badge({kind,peer}:{kind:string,peer:string}){
 const s=useContext(Context).rows.find(r=>r.kind===kind&&r.peer===peer)
 if(!s)return null
 return <>{s.muted&&<BellOff/>}{(s.unread>0||s.marked)&&<b style={s.muted?{background:'#77828b'}:undefined}>{s.unread||'•'}</b>}</>
}
export function useThreadStatus(peer:string){
 return useContext(Context).rows.find(r=>r.kind==='agent'&&r.peer===peer)?.threads
}
export function useUnread(feed:RefObject<HTMLDivElement|null>,kind:string,peer:string,items:{id:number}[]|undefined,live:boolean,thread=""){
 const {rows}=useContext(Context)
 const state=rows.find(r=>r.kind===kind&&r.peer===peer)
 const key=kind+':'+peer+':'+thread
 const track=useRef<{key:string,read?:number|null,seenId?:number|null,last?:number,used?:boolean}>({key})
 const shown=useRef<number|null>(null),pin=useRef(false)
 if(track.current.key!==key)track.current={key},shown.current=null
 const [mark,setMark]=useState<number|null>(null),[pins,setPins]=useState({above:false,fresh:false,below:false})
 useLayoutEffect(()=>{
  const t=track.current
  // Sample the read position once per open, before the newest message is marked as read.
  if(t.read===undefined&&state)t.read=state.marked||!(thread?state.threads?.[thread]?.unread:state.unread)?null:(thread?state.threads?.[thread]?.read_id:state.read_id)||0
  if(mark!==null&&!items?.some(m=>m.id===mark))setMark(null)
  if(!items?.length)return
  // First unread message of this open, then the first message of each batch that arrives while open.
  const read=t.read,opened=read!==undefined&&read!==null&&!t.used?items.find(m=>m.id>read)?.id:undefined
  if(opened!==undefined)t.used=true
  const last=t.last,start=opened??(last===undefined?undefined:items.find(m=>m.id>last)?.id)
  pin.current=!!feed.current&&feed.current.scrollHeight-feed.current.scrollTop-feed.current.clientHeight<=24
  if(start&&(mark===null||t.seenId===mark)){t.seenId=null;setMark(start)}
  t.last=items.at(-1)?.id
 },[key,state,items])
 useLayoutEffect(()=>{
  const el=feed.current
  if(!el)return
  // Keep the newest message in view when the divider first appears above it.
  if(mark!==null&&shown.current!==mark){shown.current=mark;if(pin.current)el.scrollTop=el.scrollHeight}
  function measure(){
   const el=feed.current,t=track.current
   if(!el||document.hidden)return
   const node=el.querySelector<HTMLElement>('[data-unread-mark]'),box=el.getBoundingClientRect(),top=node?.getBoundingClientRect().top??0
   const inside=!!node&&top>=box.top&&top<=box.bottom-24
   if(node&&live&&inside)t.seenId=mark
   const unseen=!!node&&live&&t.seenId!==mark&&!inside,above=unseen&&top<box.top+24,fresh=unseen&&top>box.bottom-24
   const below=live&&el.scrollHeight-el.scrollTop-el.clientHeight>120
   setPins(p=>p.above===above&&p.fresh===fresh&&p.below===below?p:{above,fresh,below})
  }
  measure()
  if(!live)return
  el.addEventListener('scroll',measure,{passive:true}),document.addEventListener('visibilitychange',measure)
  const resize=new ResizeObserver(measure)
  resize.observe(el)
  return()=>{el.removeEventListener('scroll',measure),document.removeEventListener('visibilitychange',measure),resize.disconnect()}
 },[feed,mark,items,live])
 function jump(){
  const el=feed.current,node=el?.querySelector<HTMLElement>('[data-unread-mark]')
  if(el&&node)el.scrollTop+=node.getBoundingClientRect().top-el.getBoundingClientRect().top-32
 }
 return {mark,divider:mark?<div className="unreadMark" data-unread-mark role="separator">以下为新消息</div>:null,
 top:live&&pins.above?<div className="unreadBar"><button className="soft" onClick={jump}><ArrowUp/>新消息</button></div>:null,
 bottom:live&&pins.below?<div className="unreadBar bottom"><button className="soft" onClick={()=>{pins.fresh?jump():feed.current?.scrollTo({top:feed.current.scrollHeight})}}><ArrowDown/>{pins.fresh?'新消息':'回到最新'}</button></div>:null}
}

export function useRead(feed:RefObject<HTMLDivElement|null>,kind:string,peer:string,last?:number,thread=""){
 const {rows,refresh}=useContext(Context)
 const state=rows.find(r=>r.kind===kind&&r.peer===peer)
 const synced=state?.marked?-1:(thread?state?.threads?.[thread]?.read_id:state?.read_id)||0
 const pending=useRef(false)
 useEffect(()=>{
  const el=feed.current
  if(!last||!el||last<=synced)return
  function read(){
   if(!el?.clientHeight||document.hidden||pending.current||el.scrollHeight-el.scrollTop-el.clientHeight>24)return
   pending.current=true
   api(path(kind,peer),{read_id:last}).then(refresh).catch(()=>{}).finally(()=>pending.current=false)
  }
  const timer=setTimeout(read,250)
  document.addEventListener('visibilitychange',read)
  el.addEventListener('scroll',read)
  return ()=>{clearTimeout(timer);document.removeEventListener('visibilitychange',read);el.removeEventListener('scroll',read)}
 },[feed,kind,peer,last,synced,rows])
}
export function Tools({kind,peer,refresh,field,thread=""}:{thread?:string,field:RefObject<HTMLTextAreaElement|null>,kind:string,peer:string,refresh:()=>void}){
 const store=useContext(Context)
 useDraft(field,useSocial().id,[kind,peer,thread].join(':'))
 const input=useRef<HTMLInputElement>(null)
 const [busy,set]=useState(false)
 const muted=store.rows.find(r=>r.kind===kind&&r.peer===peer)?.muted||false
 const url=path(kind,peer)
 async function update(file?:File){
  set(true)
  try{
   if(file){
    const {upload_kib}=await api<{upload_kib:number}>('/upload-limit')
    if(!file.size||file.size>upload_kib*1024)throw Error('仅支持 1 字节至 '+upload_kib+' KiB 的附件')
    const content=await new Promise<string>((resolve,reject)=>{
     const reader=new FileReader()
     reader.onload=()=>resolve(String(reader.result).split(',')[1])
     reader.onerror=()=>reject(Error('读取失败'))
     reader.readAsDataURL(file)
    })
    await api(url+'/files',{content,thread_id:thread,name:file.name,client_id:Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')})
    refresh()
   }else await api(url,{muted:!muted})
   store.refresh()
  }catch(e){store.warn((e as Error).message)}
  finally{set(false)}
 }
 useEffect(()=>{
  const area=field.current?.closest('main')||field.current?.closest('.write')
  if(!area)return
  const over=(e:Event)=>e.preventDefault()
  const drop=(e:Event)=>{
   e.preventDefault()
   const files=(e as DragEvent).dataTransfer?.files
   if(!files?.length||busy)return
   if(files.length!==1)return store.warn('请每次拖入一个附件')
   if(confirm('发送附件 '+files[0].name+'？'))update(files[0])
  }
  area.addEventListener('dragover',over);area.addEventListener('drop',drop)
  return ()=>{area.removeEventListener('dragover',over);area.removeEventListener('drop',drop)}
 },[field,busy,peer,thread])
 return <div className="messageTools"><QuickInsert field={field}/>
 <button disabled={busy} aria-label="发送附件" title={'选择后立即发送 · '+UPLOAD_TYPES} onClick={()=>input.current?.click()}><Paperclip/>附件</button>
 <input ref={input} type="file" hidden accept={UPLOAD_ACCEPT} onChange={e=>{const f=e.target.files?.[0];if(f)update(f);e.target.value=''}}/>
 <button disabled={busy} onClick={()=>update()}>{muted?<BellOff/>:<Bell/>}{muted?'取消静音':'静音'}</button>
 </div>
}
function Report({kind,peer,id}:{kind:string,peer:string,id:number}){
 const {warn}=useContext(Context)
 const ref=useRef<HTMLDialogElement>(null)
 const [open,setOpen]=useState(false)
 useEffect(()=>{if(open)ref.current?.showModal()},[open])
 const [busy,setBusy]=useState(false),[error,setError]=useState('')
 return <>
  <button className="saveStar" aria-label="举报消息" title="举报消息" onClick={()=>{setError('');setOpen(true)}}><Flag/></button>
  {open&&createPortal(<dialog onClose={()=>setOpen(false)} className="reportDialog" ref={ref} aria-label="举报消息" onCancel={e=>{if(busy)e.preventDefault()}}>
   <form onSubmit={async e=>{
    e.preventDefault()
    const form=e.currentTarget
    const reason=String(new FormData(form).get('reason')).trim()
    if(!reason)return setError('请填写举报原因')
    setBusy(true);setError('')
    try{
     const result=await api<{id:number}>(path(kind,peer)+'/report',{message_id:id,reason})
     ref.current?.close();form.reset();warn('举报 #'+result.id+' 已提交，处理结果将在公告与通知中显示')
    }catch(err){setError((err as Error).message)}
    finally{setBusy(false)}
   }}>
    <h2>举报消息</h2>
    <small>管理员可以查看这条消息和举报原因。请勿填写密码、令牌等敏感信息。</small>
    <label>举报原因<textarea required name="reason" maxLength={500} rows={4} placeholder="请说明这条消息存在的问题"/></label>
    {error&&<div role="alert">{error}</div>}
    <div className="row"><button type="button" disabled={busy} onClick={()=>ref.current?.close()}>取消</button>
     <button className="primary" disabled={busy}>提交举报</button></div>
   </form>
  </dialog>,document.body)}
 </>
}
function Preview({id,name}:{id:string,name:string}){
 const [open,show]=useState(false),[content,set]=useState(''),[error,fail]=useState('')
 const pdf=/\.pdf$/i.test(name)
 useEffect(()=>{
  if(!open)return
  let live=true,url=''
  async function read(){
   if(!pdf){
    const data=await api<{text:string}>('/files/'+id+'/text')
    if(live)set(data.text||'文档没有可读取的文本')
    return
   }
   const res=await fetch('/api/v1/files/'+id,{cache:'no-store'})
   if(!res.ok)throw Error('无法访问附件')
   const blob=await res.blob()
   if(live)set(url=URL.createObjectURL(new Blob([blob],{type:'application/pdf'})))
  }
  set('');fail('');read().catch(e=>{if(live)fail(e.message)})
  return ()=>{live=false;if(url)URL.revokeObjectURL(url)}
 },[id,open])
 return <><button onClick={()=>show(true)}>预览</button>{open&&<Modal title={name} close={()=>show(false)}>
 {!pdf&&content&&<button onClick={async()=>{
  try{await api('/library',{kind:'knowledge',source:'file:'+id,title:name.slice(0,100)});show(false);window.dispatchEvent(new CustomEvent('citation',{detail:''}))}
  catch(e){fail((e as Error).message)}
 }}>导入知识库</button>}
 {error||(!content?'读取中…':pdf?<iframe title={name} src={content} style={{width:'100%',height:'60vh'}}/>:<pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{content}</pre>)}
 </Modal>}</>
}
export function Bubble(props:BubbleProps){
 const {kind,peer,id,body,reportable}=props
 const {saved,refresh,warn}=useContext(Context)
 const on=saved.some(s=>s.kind===kind&&s.peer===peer&&s.id===id)
 const file=body.match(/^\[附件:([a-f0-9]{32})\] (.+)$/)
 async function toggle(){
  try{await api(path(kind,peer)+'/favorite',{message_id:id,saved:!on});refresh()}
  catch(e){warn((e as Error).message)}
 }
 if(body==='［消息已撤回］')return <p className="muted">{body}</p>
 return <>{file?<p className="bubbleText">{IMAGE_FILE.test(file[2])&&<ImagePreview url={'/api/v1/files/'+file[1]} name={file[2]}/>}<a href={'/api/v1/files/'+file[1]} download><Download/>{file[2]}</a>{TEXT_FILE.test(file[2])&&<Preview id={file[1]} name={file[2]}/>}</p>:<Reading body={body}/>}
 {Array.from(body.matchAll(/\[资料:([a-f0-9]{32})@(\d+)\]/g),(m,i)=><button key={i} onClick={()=>window.dispatchEvent(new CustomEvent('citation',{detail:m[1]}))}>查看引用 · v{m[2]}</button>)}
 <div className="messageFooter"><MessageActions {...props}/><button className="saveStar" title={on?'取消收藏':'收藏消息'} onClick={toggle}><Star fill={on?'#f9b139':'none'}/></button>{reportable&&<Report kind={kind} peer={peer} id={id}/>}{props.receipt}</div></>
}
export type Target={kind:string,peer:string,name:string,subtitle:string,invited?:boolean}
const keyOf=(t:Pick<Target,'kind'|'peer'>)=>(t.kind==='group'?'#':t.kind==='agent'?'$':'')+t.peer
const names:Record<string,string>={group:'群聊',agent:'助手',friend:'好友'}
function Modal({title,close,children}:{title:string,close:()=>void,children:ReactNode}){
 const dialog=useRef<HTMLDialogElement>(null)
 useEffect(()=>{dialog.current?.showModal()},[])
 return createPortal(<dialog className="chatModal" aria-label={title} ref={dialog} onCancel={e=>{e.preventDefault();close()}}>
  <div className="row"><h2>{title}</h2><button aria-label="关闭" onClick={close}>×</button></div>
  {children}
 </dialog>,document.body)
}

export function ChatList({query,active,go}:{query:string,active:string,go:(s:string,n?:number)=>void}){
 const {rows,targets,refresh,warn}=useContext(Context)
 const [menu,setMenu]=useState<Target>(),[filter,setFilter]=useState('all')
 const [hits,results]=useState<Saved[]>()
 useEffect(()=>{results(undefined)},[query])
 const state=(t:Target)=>rows.find(r=>r.kind===t.kind&&r.peer===t.peer)
 const flag=(t:Target)=>!!(state(t)?.unread||state(t)?.marked)
 const list=targets.filter(t=>(t.name+' '+t.peer).toLowerCase().includes(query.trim().toLowerCase()))
 const shown=list.filter(t=>t.invited?filter==='all':filter==='hidden'?state(t)?.hidden:filter==='unread'?flag(t):!state(t)?.hidden)
 const [busy,lock]=useState(false)
 async function change(t:Target,action:string){
  if(busy)return
  if(action==='clear'&&!confirm('删除本账号的会话历史及对应收藏入口？对方保留记录，收到新消息时会话重新出现。'))return
  lock(true)
  try{
   await api(path(t.kind,t.peer),action==='pin'?{pinned:!state(t)?.pinned}:{action})
   if(['hide','clear','unread'].includes(action)&&active===keyOf(t))go('')
   if(action==='show')setFilter('all')
   setMenu(undefined);refresh()
  }catch(err){warn((err as Error).message)}
  finally{lock(false)}
 }
 return <>
 {query.trim()&&<button className="entry" onClick={()=>api<Saved[]>('/history-search',{query:query.trim()}).then(results).catch(e=>warn(e.message))}><Search/>搜索全部聊天记录</button>}
 {hits&&<><small>最近匹配 · {hits.length}</small>{hits.map(h=><button key={h.kind+h.id} className="entry" onClick={()=>go(keyOf(h),h.id)}>
 <span className="identity"><strong>{targets.find(t=>keyOf(t)===keyOf(h))?.name||h.peer}</strong><small>{h.body}</small></span></button>)}</>}
 <div className="chatFilters">{[['all','全部'],['unread','未读'],['hidden','已隐藏']].map(([id,name])=>
  <button key={id} aria-pressed={filter===id} onClick={()=>setFilter(id)}>{name}</button>)}</div>
 {['pin','group','agent','friend'].map(k=>{
  const items=shown.filter(t=>(state(t)?.pinned&&!t.invited?'pin':t.kind)===k)
  return items.length?<div key={k}><small>{k==='pin'?'置顶':names[k]} · {items.length}</small>
   {items.map(t=><div key={keyOf(t)} className={'chatItem '+(active===keyOf(t)?'selected':'')}>
    <button className="entry" onClick={()=>go(keyOf(t))}>
     <Picture kind={t.kind==='friend'?'user':t.kind} target={t.peer}><span className="avatar soft">{t.kind==='agent'?<Bot/>:t.kind==='group'?<Users/>:t.name.slice(0,1)}</span></Picture>
     <span className="identity"><strong>{t.name}</strong><small>{t.subtitle}</small></span>
     <Badge kind={t.kind} peer={t.peer}/>
    </button>
    {!t.invited&&<button className="chatMore" aria-label={t.name+' 会话操作'} onClick={()=>setMenu(t)}><Ellipsis/></button>}
   </div>)}</div>:null
 })}
 {!shown.length&&<p className="muted">暂无匹配会话</p>}
 {menu&&<Modal title={menu.name} close={()=>setMenu(undefined)}>
  <div className="chatChoices">
   <button disabled={busy} onClick={()=>change(menu,'pin')}>{state(menu)?.pinned?'取消置顶':'置顶会话'}</button>
   <button disabled={busy} onClick={()=>change(menu,flag(menu)?'read':'unread')}>{flag(menu)?'标为已读':'标为未读'}</button>
   <button disabled={busy} onClick={()=>change(menu,state(menu)?.hidden?'show':'hide')}>{state(menu)?.hidden?'恢复会话':'隐藏会话'}</button>
   <button disabled={busy} className="danger" onClick={()=>change(menu,'clear')}>删除会话</button>
  </div>
 </Modal>}
 </>
}

type BubbleProps={receipt?:ReactNode,kind:string,peer:string,id:number,body:string,reportable?:boolean,author?:string,
 reply?:(s:string)=>void,reload?:(recalled?:number)=>void}
function MessageActions({kind,peer,id,body,author,reportable,reply,reload}:BubbleProps){
 const {targets,refresh,warn}=useContext(Context)
 const [open,show]=useState(false),[forward,pick]=useState(false),[busy,lock]=useState(false)
 const [query,search]=useState(''),[error,fail]=useState('')
 const request=useRef('')
 const available=targets.filter(t=>!t.invited&&(t.name+' '+t.peer).toLowerCase().includes(query.toLowerCase()))
 async function perform(t?:Target){
  if(busy)return
  if(!t&&!confirm('撤回原消息？已复制或转发的内容及外部操作无法撤销。'))return
  lock(true);fail('')
  try{
   if(t){
    request.current ||= Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')
    await api(path(kind,peer)+'/forward',{message_id:id,kind:t.kind,peer:t.peer,client_id:request.current})
    warn('已转发至 '+t.name)
   }else await api(path(kind,peer)+'/recall',{message_id:id})
   show(false);refresh();reload?.(t?undefined:id)
  }catch(e){fail((e as Error).message)}
  finally{lock(false)}
 }
 return <><button className="saveStar" aria-label="消息操作" onClick={()=>{request.current='';show(true);pick(false);search('');fail('')}}><Ellipsis/></button>
 {open&&<Modal title={forward?'选择转发会话':'消息操作'} close={()=>{if(!busy)show(false)}}>
  <p className="chatExcerpt">{body.replace(/^\[附件:[a-f0-9]{32}\] /,'附件 · ').slice(0,120)}</p>
  {error&&<p role="alert">{error}</p>}
  <div className="chatChoices">
  {forward?<><input type="search" placeholder="搜索转发对象" value={query} onChange={e=>search(e.target.value)}/>
   <small>点选后立即转发，附件副本会占用你的配额。</small>
   {available.map(t=><button disabled={busy} key={keyOf(t)} onClick={()=>perform(t)}>{t.name}<small>{names[t.kind]} · {t.peer}</small></button>)}
   {!available.length&&<small>暂无匹配会话</small>}</>:<>
   <CopyText text={body} label="复制原文"/>{reply&&<button onClick={()=>{reply('「'+author+'」 '+body.replace(/^\[附件:[a-f0-9]{32}\] /,'附件 · ').replace(/\s+/g,' ').slice(0,120)+'\n');show(false)}}>引用回复</button>}
   <button onClick={()=>pick(true)}>转发</button>
   {reportable===false&&<button className="danger" disabled={busy} onClick={()=>perform()}>撤回消息</button>}
  </>}
  </div>
 </Modal>}</>
}

export function Favorites({open}:{open:(id:string,n:number)=>void}){
 const {saved}=useContext(Context)
 return <>{saved.length===0&&<p className="muted">点击消息旁的星标即可收藏。</p>}
 {saved.map(m=><section key={m.kind+m.id}>
 <small>{new Date(m.created_at).toLocaleString('zh-CN')}</small>
 <Bubble {...m}/>
 <SaveNote source={'star:'+m.kind+':'+m.peer+':'+m.id} title={m.body}/>
 <button className="link" onClick={()=>open((m.kind==='agent'?'$':m.kind==='group'?'#':'')+m.peer,m.id)}>查看会话</button>
 </section>)}</>
}

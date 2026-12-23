import {useCloud} from './live'
import {PromptList} from './Library'
import {createContext,useContext,useEffect,useRef,useState,type ReactNode} from 'react'
import {api,type User} from './api'
import {Camera,CheckCheck,SmilePlus} from 'lucide-react'
import {createPortal} from 'react-dom'

type Pref={peer:string,remark:string,blocked:boolean}
type SocialData={id:string,contacts:Pref[],versions:Record<string,string>,refresh:()=>void}
const Context=createContext<SocialData>({id:'',contacts:[],versions:{},refresh(){}})
export const useSocial=()=>useContext(Context)

export function Social({id,children}:{id:string,children:ReactNode}){
 const [contacts,setContacts]=useState<Pref[]>([]),[versions,setVersions]=useState<Record<string,string>>({})
 const seq=useRef(0)
 async function refresh(){
  const n=++seq.current
  try{
   const [c,v]=await Promise.all([api<Pref[]>('/contacts'),api<Record<string,string>>('/portraits')])
   if(n===seq.current){setContacts(c);setVersions(v)}
  }catch{/* Retry with next refresh */}
 }
 useEffect(()=>{refresh();const timer=setInterval(refresh,20000);return()=>clearInterval(timer)},[id])
 return <Context.Provider value={{id,contacts,versions,refresh}}>{children}</Context.Provider>
}

type PictureProps={kind:string,target:string}
export function Picture({kind,target,children}:{children:ReactNode}&PictureProps){
 const v=useSocial().versions[kind+':'+target]
 const [failed,fail]=useState('')
 return v&&failed!==v?<img className="avatar portrait" alt="" src={'/api/v1/portraits/'+kind+'/'+target+'?v='+v} onError={()=>fail(v)}/>:<>{children}</>
}
async function pixels(file:File){
 if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>5*1024*1024)throw Error('请选择 5 MiB 以内的 PNG、JPEG 或 WebP 图片')
 const bitmap=await createImageBitmap(file)
 try{
  const canvas=document.createElement('canvas')
  canvas.width=canvas.height=96
  const ctx=canvas.getContext('2d')!,side=Math.min(bitmap.width,bitmap.height)
  ctx.drawImage(bitmap,(bitmap.width-side)/2,(bitmap.height-side)/2,side,side,0,0,96,96)
  return btoa(String.fromCharCode(...ctx.getImageData(0,0,96,96).data))
 }finally{bitmap.close()}
}

export function PictureEdit({kind,target}:PictureProps){
 const input=useRef<HTMLInputElement>(null),{refresh,versions}=useSocial()
 const [busy,lock]=useState(false),[error,fail]=useState('')
 async function save(file?:File){
  lock(true);fail('')
  try{
   await api('/portraits/'+kind+'/'+target,{rgba:file?await pixels(file):''})
   refresh()
  }catch(e){fail((e as Error).message)}finally{lock(false)}
 }
 return <div className="pictureEdit">
  <input type="file" accept="image/png,image/jpeg,image/webp" hidden ref={input} onChange={e=>{const file=e.target.files?.[0];if(file)save(file);e.target.value=''}}/>
  <button type="button" className="soft" disabled={busy} onClick={()=>input.current?.click()}><Camera/>更换头像</button>
  {versions[kind+':'+target]&&<button type="button" disabled={busy} onClick={()=>save()}>恢复默认头像</button>}
  {error&&<p role="alert">{error}</p>}
 </div>
}

export function Blacklist(){
 const {contacts,refresh}=useSocial(),blocked=contacts.filter(c=>c.blocked)
 const [error,fail]=useState('')
 return <section><h3>黑名单 · {blocked.length}</h3>
 <p>加入黑名单后双方无法互加好友，已有共同群聊不受影响。移出后需重新申请好友。</p>
 {blocked.map(c=><div className="row" key={c.peer}><strong>@{c.peer}</strong><button className="soft" onClick={async()=>{
  try{await api('/contacts/'+c.peer,{action:'unblock'});refresh()}catch(e){fail((e as Error).message)}
 }}>移出黑名单</button></div>)}
 {error&&<p role="alert">{error}</p>}</section>
}

export function ContactActions({user,friend,done}:{user:User,friend:boolean,done:()=>void}){
 const {contacts,refresh}=useSocial(),pref=contacts.find(c=>c.peer===user.id)
 const [busy,lock]=useState(false),[error,fail]=useState(''),[saved,status]=useState(false)
 async function change(action:string,remark=''){
  if(action==='remove'&&!confirm('删除好友 @'+user.id+'？双方将无法私聊，重新成为好友后历史消息仍可见。'))return
  if(action==='block'&&!confirm('将 @'+user.id+' 加入黑名单并解除好友关系？双方将无法互加好友。'))return
  lock(true);fail('');status(false)
  try{
   await api('/contacts/'+user.id,{action,remark})
   refresh()
   if(action==='remark')status(true);else done()
  }catch(e){fail((e as Error).message)}finally{lock(false)}
 }
 return <section>{friend&&<form onSubmit={e=>{e.preventDefault();change('remark',String(new FormData(e.currentTarget).get('remark')))}}><label>好友备注<input key={pref?.remark} name="remark" maxLength={40} defaultValue={pref?.remark} placeholder="仅自己可见，留空恢复原昵称" onChange={()=>status(false)}/></label>
 <button disabled={busy} className="soft">保存备注</button>{saved&&<small role="status">备注已保存</small>}</form>}
 <div className="controls row">
 {friend&&<button disabled={busy} className="danger" onClick={()=>change('remove')}>删除好友</button>}
 {pref?.blocked?<button disabled={busy} onClick={()=>change('unblock')}>移出黑名单</button>:<button disabled={busy} className="danger" onClick={()=>change('block')}>加入黑名单</button>}
 </div>{error&&<p role="alert">{error}</p>}</section>
}

type ReceiptData={readers?:{read:number,since:number}[],acked?:number[]}
export function useReceipts(kind:string,peer:string){
 const [data,set]=useState<ReceiptData>({})
 useEffect(()=>{
  if(!peer)return
  let live=true,busy=false
  async function check(){
   if(document.hidden||busy)return
   busy=true
   try{
    const d=await api<ReceiptData>('/conversations/'+kind+'/'+peer+'/receipts')
    if(live)set(d)
   }catch{if(live)set({})}finally{busy=false}
  }
  check();const timer=setInterval(check,5000)
  return()=>{live=false;clearInterval(timer)}
 },[kind,peer])
 const acked=new Set(data.acked)
 return (id:number)=>{
  const readers=data.readers?.filter(r=>r.since<id)
  const count=readers?.filter(r=>r.read>=id).length
  const text=kind==='agent'?(data.acked?acked.has(id)?'已确认接收':'待确认':''):
    !readers?.length?'':kind==='group'?count+'/'+readers.length+' 已读':count?'已读':'未读'
  return text?<small className={'readStamp '+(count||acked.has(id)?'seen':'')}><CheckCheck/>{text}</small>:null
 }
}

const IMAGE_TYPES:Record<string,string>={png:'image/png',gif:'image/gif',webp:'image/webp',bmp:'image/bmp'}
function imageType(name:string){return IMAGE_TYPES[name.split('.').pop()?.toLowerCase()??'']||'image/jpeg'}


export function ImagePreview({url,name}:{url:string,name:string}){
 const [src,set]=useState(''),[err,fail]=useState(''),[busy,lock]=useState(false)
 const ref=useRef<HTMLDialogElement>(null)
 useEffect(()=>{if(src)ref.current?.showModal();return()=>{if(src)URL.revokeObjectURL(src)}},[src])
 async function open(){
  lock(true);fail('')
  try{
   const response=await fetch(url,{cache:'no-store'})
   if(!response.ok)throw Error('图片不可用或无权访问')
   set(URL.createObjectURL(new Blob([await response.blob()],{type:imageType(name)})))
  }catch(e){fail((e as Error).message)}finally{lock(false)}
 }
 return <><button className="previewLink" onClick={open} disabled={busy}>{busy?'加载中…':'预览图片'}</button>
 {err&&<small role="alert">{err}</small>}
 {src&&createPortal(<dialog className="pictureViewer" ref={ref} aria-label="图片预览" onClose={()=>set('')}>
  <div className="row"><strong>{name}</strong><a href={url} download>下载</a><button onClick={()=>ref.current?.close()}>关闭</button></div>
  <img src={src} alt={name} onError={()=>{fail('无法解码图片');ref.current?.close()}}/>
 </dialog>,document.body)}</>
}

const defaults=['收到，谢谢！','好的，我来处理。','请稍等，我确认一下。','已完成，请查收。']
export function QuickInsert({field}:{field:React.RefObject<HTMLTextAreaElement|null>}){
 const key='agenthub.replies.'+useSocial().id
 const dialog=useRef<HTMLDialogElement>(null)
 const [list,update]=useState<string[]>(()=>{try{const v=JSON.parse(localStorage.getItem(key)||'null');if(Array.isArray(v)&&v.every(t=>typeof t==='string'))return v}catch{}return defaults})
 const [error,fail]=useState('')
 const sync=useCloud(useSocial().id,'replies',s=>{
  try{const v=JSON.parse(s);if(Array.isArray(v)&&v.every(i=>typeof i==='string')){update(v);localStorage.setItem(key,s)}}catch{}
 },JSON.stringify(list))
 function save(v:string[]){
  sync(JSON.stringify(v))
  try{localStorage.setItem(key,JSON.stringify(v));update(v);fail('');return true}catch{fail('无法保存快捷回复');return false}
 }
 function insert(s:string){
  const el=field.current
  if(!el||el.readOnly)return
  if(el.value.length+s.length-(el.selectionEnd-el.selectionStart)>el.maxLength)return fail('超过消息长度上限')
  el.setRangeText(s,el.selectionStart,el.selectionEnd,'end')
  el.dispatchEvent(new Event('input',{bubbles:true}))
  dialog.current?.close();el.focus()
 }
 return <><button aria-label="表情和快捷回复" title="表情和快捷回复" onClick={()=>{fail('');dialog.current?.showModal()}}><SmilePlus/></button>
 {createPortal(<dialog ref={dialog} className="chatModal" aria-label="表情和快捷回复">
  <div className="row"><h2>表情</h2><button aria-label="关闭" onClick={()=>dialog.current?.close()}>×</button></div>
  <div className="emojiGrid">{Array.from('😀😊😂🥰😅😎🤔😴😭😮🥳🤝👍👏🙏💪👌❤️🎉🚀✅💡📌☕'.replace('️','')).map(s=><button key={s} onClick={()=>insert(s)}>{s}</button>)}</div>
  <PromptList field={field} close={()=>dialog.current?.close()}/>
  <h3>快捷回复</h3><small>按账号同步，点击插入草稿。</small>
  {list.map((s,i)=><div className="replyLine" key={i}><button onClick={()=>insert(s)}>{s}</button><button aria-label={'删除快捷回复 '+s} onClick={()=>save(list.filter((_,n)=>n!==i))}>×</button></div>)}
  <form className="replyLine" onSubmit={e=>{e.preventDefault();const v=String(new FormData(e.currentTarget).get('text')).trim();if(v&&!list.includes(v)&&save([...list,v]))e.currentTarget.reset()}}>
   <input required name="text" maxLength={200} placeholder="新建快捷回复"/><button>添加</button>
  </form>{error&&<p role="alert">{error}</p>}
 </dialog>,document.body)}</>
}

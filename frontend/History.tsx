import {useAndroidBack} from './Android'
import {useEffect,useLayoutEffect,useRef,useState,type RefObject} from 'react'
import {Search,X} from 'lucide-react'
import {api,type Message} from './api'

type Page<T>={items:T[],has_more:boolean,cutoff:number}

export function useHistory<T extends Message>(feed:RefObject<HTMLDivElement|null>,kind:string,peer:string,thread:string,mid?:number,visible=true){
 const [query,search]=useState(''),[anchor,locate]=useState(mid)
 const [page,render]=useState<Page<T>>(),[loading,busy]=useState(false),[offline,warn]=useState(false)
 const current=useRef<Page<T>|undefined>(undefined),epoch=useRef(0),pending=useRef(false),serial=useRef(0)
 const position=useRef<{id:number,top:number}|null>(null),bottom=useRef(true)
 const path='/conversations/'+kind+'/'+peer+'/history'
 const read=(before?:number)=>api<Page<T>>(path,{before,query,thread_id:thread})
 function commit(next:Page<T>){
  current.current=next
  render(next)
  warn(false)
 }
 async function refresh(){
  if(!peer)return
  const request=++serial.current
  try{
   const next=await read(anchor&&!query?anchor+1:undefined)
   if(request!==serial.current)return
   const old=current.current,el=feed.current
   if(old&&el)bottom.current=el.scrollHeight-el.scrollTop-el.clientHeight<32
   // Replace the overlapping tail, keeping older pages the reader already opened.
   const first=next.items[0]?.id
   if(old&&first&&old.cutoff===next.cutoff&&next.has_more&&first<=(old.items.at(-1)?.id||0)){
    const earlier=old.items.filter(m=>m.id<first)
    next.items=[...earlier,...next.items]
    next.has_more=old.has_more
   }
   commit(next)
  }catch{if(request===serial.current)warn(true)}
 }
 async function older(){
  const old=current.current,token=epoch.current
  if(!old?.has_more||pending.current)return
  pending.current=true;busy(true)
  try{
   const next=await read(old.items[0].id)
   const now=current.current,el=feed.current
   if(token!==epoch.current||!now||!el||old.items[0].id!==now.items[0].id)return
   if(now.cutoff!==next.cutoff){await refresh();return}
   const first=el.querySelector('article')
   if(first)position.current={id:now.items[0].id,top:first.getBoundingClientRect().top}
   bottom.current=false
   commit({...next,items:[...next.items,...now.items]})
  }catch{if(token===epoch.current)warn(true)}
  finally{if(token===epoch.current){pending.current=false;busy(false)}}
 }
 const latest=useRef(refresh)
 latest.current=refresh
 useEffect(()=>{
  epoch.current++;serial.current++;current.current=undefined;pending.current=false
  busy(false);render(undefined);position.current=null;bottom.current=true
  const timer=window.setTimeout(()=>latest.current(),query?220:0)
  return ()=>{clearTimeout(timer);epoch.current++;serial.current++}
 },[path,thread,query,anchor])
 useLayoutEffect(()=>{
  const el=feed.current
  if(!el||!page||!visible)return
  const saved=position.current
  if(saved){
   const first=document.getElementById('msg-'+saved.id)
   if(first)el.scrollTop+=first.getBoundingClientRect().top-saved.top
   position.current=null
  }else if(bottom.current){
   el.scrollTop=el.scrollHeight
   if(anchor&&!query)document.getElementById('msg-'+anchor)?.focus({preventScroll:true})
  }
 },[page,visible])
 function reload(recalled?:number){
  const old=current.current
  if(recalled&&old){
   const items=old.items.map(m=>m.id===recalled?{...m,body:'［消息已撤回］'}:m)
   commit({...old,items})
  }
  return refresh()
 }
 function reset(){locate(undefined);search('')}
 function scroll(){
  const el=feed.current
  if(el&&el.scrollTop<65&&el.scrollHeight>el.clientHeight+1)void older()
 }
 const start=page?.has_more&&<button className="older" disabled={loading} onClick={older}>{loading?'正在加载…':'加载更早消息'}</button>
 const end=anchor&&!query&&<button className="latest soft" onClick={reset}>回到最新消息</button>
 const control=<HistorySearch value={query} change={search} count={page?.items.length} more={page?.has_more}/>
 return {items:page?.items,query,reset,reload,control,start,end,scroll,offline,refresh,last:query||anchor?undefined:page?.items.at(-1)?.id}
}

function HistorySearch({value,change,count,more}:{value:string,change:(s:string)=>void,count?:number,more?:boolean}){
 const [open,show]=useState(false)
 useAndroidBack(open,close,25)
 const button=useRef<HTMLButtonElement>(null)
 function close(){change('');show(false);button.current?.focus()}
 return <>
 <button className="searchToggle" ref={button} title="搜索聊天记录" aria-label="搜索聊天记录" aria-expanded={open} onClick={()=>open?close():show(true)}><Search/></button>
 {open&&<div className="historySearch" onKeyDown={e=>{if(e.key==='Escape')close()}}>
 <Search/><input autoFocus type="search" maxLength={100} aria-label="聊天记录关键词" placeholder="搜索聊天记录" value={value} onChange={e=>change(e.target.value)}/>
 {value&&count!==undefined&&<small aria-live="polite">{count}{more?'+':''} 条</small>}
 <button title="退出搜索" aria-label="退出搜索" onClick={close}><X/></button></div>}
 </>
}

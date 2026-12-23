import {useEffect, useRef, useState} from 'react'
import {Megaphone, X} from 'lucide-react'
import {api} from './api'
import './notices.css'

type Notice = {id:number,title:string,body:string,created_at:string,broadcast:boolean}
type Feed = {announcement:string, items:Notice[]}

export function Notices({account,request}:{account:string,request:number}){
 const dialog=useRef<HTMLDialogElement>(null)
 const [feed,setFeed]=useState<Feed>()
 const [history,setHistory]=useState<{id:number,body:string,published:string}[]>([])
 const [error,setError]=useState(false)
 const key='agenthub.notices.'+account
 const seen=useRef('')
 useEffect(()=>{
  let active=true, busy=false
  const el=dialog.current!
  async function check(manual=false){
   if(busy || document.hidden || (el.open&&!manual))return
   busy=true
   try{
    const [site,items,records]=await Promise.all([api<{announcement:string}>('/site'),api<Notice[]>('/notifications'),api<{id:number,body:string,published:string}[]>('/announcement-history')])
    if(!active)return
    const announcement=site.announcement.trim()
    const version=JSON.stringify([announcement,items[0]?.id??0])
    setHistory(records.filter(r=>r.body.trim()!==announcement));setFeed({announcement,items})
    setError(false)
    try{seen.current=localStorage.getItem(key)??seen.current}catch{/* session only */}
    if(!announcement&&!items.length){
     seen.current=''
     try{localStorage.removeItem(key)}catch{/* session only */}
    }else if(seen.current!==version && !document.hidden && !document.querySelector('dialog[open]')){
     el.showModal()
    }
   }catch{if(active)setError(true)}
   finally{busy=false}
  }
  const poll=()=>void check()
  void check(request>0)
  const timer=setInterval(poll,60000)
  document.addEventListener('visibilitychange',poll)
  return ()=>{active=false;clearInterval(timer);document.removeEventListener('visibilitychange',poll)}
 },[key,request])
 useEffect(()=>{if(request)dialog.current?.showModal()},[request])
 function close(){
  if(feed){
   seen.current=JSON.stringify([feed.announcement,feed.items[0]?.id??0])
   try{localStorage.setItem(key,seen.current)}catch{/* session only */}
  }
  dialog.current?.close()
 }
 return <dialog ref={dialog} className="noticePanel" aria-labelledby="noticeTitle" onCancel={e=>{e.preventDefault();close()}}>
  <div className="noticeBar"><Megaphone/><h2 id="noticeTitle">公告与通知</h2>
   <button aria-label="关闭公告" onClick={close}><X/></button></div>
  <div className="noticeList">
   {error&&<p role="alert">暂时无法更新公告，请稍后重试。</p>}
   {!feed&&!error&&<p className="muted">正在读取公告…</p>}
   {feed?.announcement&&<section><strong>站内公告</strong><p>{feed.announcement}</p></section>}
   {history.length>0&&<details><summary>历史公告 · {history.length}</summary>
    {history.map(r=><section key={r.id}><small>{new Date(r.published).toLocaleString('zh-CN')}</small><p>{r.body}</p></section>)}
   </details>}
   {feed&&!feed.announcement&&!feed.items.length&&!history.length&&<p className="muted">暂无公告与通知</p>}
   {feed?.items.map((item,i)=><details key={item.id} open={i===0}>
    <summary><strong>{item.title}</strong><small>{item.broadcast?'全员通知':'发给我的通知'} · {new Date(item.created_at).toLocaleString('zh-CN')}</small></summary>
    <p>{item.body}</p>
   </details>)}
  </div>
  <div className="noticeFoot"><small>最近 50 条通知</small><button className="primary" onClick={close}>我知道了</button></div>
 </dialog>
}

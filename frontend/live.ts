import {useEffect,useRef,type RefObject} from 'react'
import {api} from './api'

// WebSocket hints never append to the timeline. Reconcile by ordered server
// snapshot on every reconnect, cursor change and heartbeat, even after gaps.
export function useLive(owner:string,kind:string,peer:string,refresh:()=>void){
 const callback=useRef(refresh)
 callback.current=refresh
 useEffect(()=>{
  const sync=()=>callback.current()
  if(!peer)return
  let active=true,socket:WebSocket|undefined,timer=0,last=0
  function connect(){
   if(!active)return
   let seq=-1
   try{socket=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/api/v1/live/'+kind+'/'+peer)}
   catch{return}
   socket.onmessage=e=>{
    if(!active)return
    const data=JSON.parse(e.data)
    if(data.owner!==owner){window.dispatchEvent(new Event('sessionExpired'));return}
    if(!Number.isSafeInteger(data.seq)||data.seq<=seq)return
    seq=data.seq;last=Date.now();sync()
   }
   socket.onclose=()=>{last=0;if(active)timer=window.setTimeout(connect,5000)}
  }
  connect()
  const poll=setInterval(()=>{if(Date.now()-last>12000)sync()},3000)
  window.addEventListener('online',sync)
  return ()=>{active=false;clearTimeout(timer);clearInterval(poll);socket?.close();window.removeEventListener('online',sync)}
 },[owner,kind,peer])
}

type Value={version:number,value:string}
type Cache=Value & {dirty:boolean}
function cached(key:string):Cache{
 try{const v=JSON.parse(localStorage.getItem(key)||'null');if(v&&typeof v.value==='string')return v}catch{}
 return {version:0,value:'',dirty:false}
}
export function useCloud(owner:string,name:string,receive:(s:string)=>void,seed=''){
 const apply=useRef(receive)
 apply.current=receive
 const write=useRef((s:string)=>{})
 useEffect(()=>{
  const key='hub-sync:'+owner+':'+name,path='/sync/'+encodeURIComponent(name)
  const state=cached(key)
  let live=true,busy=false,timer=0
  function keep(){try{localStorage.setItem(key,JSON.stringify(state))}catch{}}
  function change(value:string){
   state.dirty=true;state.value=value;keep()
   clearTimeout(timer);timer=window.setTimeout(sync,400)
  }
  async function sync(){
   if(busy)return
   busy=true
   try{
    const remote=await api<Value>(path,undefined,owner)
    if(!live)return
    if(remote.version!==state.version&&state.dirty&&state.value!==remote.value){
     if(!confirm('另一台设备修改了'+(name.startsWith('draft')?'这份草稿':name==='prefs'?'提醒与外观':'快捷回复')+'。确定保留本机版本？取消将使用云端版本。'))state.dirty=false
    }
    if(!remote.version&&!state.dirty&&seed)change(seed)
    state.version=remote.version
    if(state.dirty&&state.value!==remote.value){
     const sent=state.value
     const result=await api<Value>(path,{version:state.version,value:sent},owner)
     state.version=result.version
     state.dirty=state.value!==sent
    }else{
     if(remote.version&&state.value!==remote.value){state.value=remote.value;apply.current(remote.value)}
     state.dirty=false
    }
    if(live||cached(key).value===state.value)keep()
   }catch{/* Offline or concurrent save. Keep the pending value for reconciliation. */}
   finally{busy=false}
  }
  write.current=change
  if(state.version||state.dirty)apply.current(state.value)
  sync()
  const poll=setInterval(sync,5000)
  window.addEventListener('online',sync)
  return ()=>{
   live=false;clearTimeout(timer);clearInterval(poll);window.removeEventListener('online',sync)
   if(state.dirty&&!busy){
    const sent=state.value
    api<Value>(path,{version:state.version,value:sent},owner).then(r=>{
     if(cached(key).value===sent){state.version=r.version;state.dirty=false;keep()}
    }).catch(()=>{})
   }
  }
 },[owner,name])
 return (value:string)=>write.current(value)
}

export function useDraft(field:RefObject<HTMLTextAreaElement|null>,owner:string,name:string){
 const save=useCloud(owner,'draft:'+name,s=>{if(field.current&&!field.current.readOnly)field.current.value=s})
 useEffect(()=>{
  const el=field.current
  if(!el)return
  const handle=()=>save(el.value)
  el.addEventListener('input',handle)
  return ()=>el.removeEventListener('input',handle)
 },[field])
}

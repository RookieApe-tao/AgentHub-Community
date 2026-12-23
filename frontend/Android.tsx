import {useLayoutEffect} from 'react'
import {Globe,RefreshCw} from 'lucide-react'

export const androidClient=navigator.userAgent.includes(' AgentHubAndroid/')
const handlers=new Map<()=>void,number>()

// Android asks the active UI first. Leaving the event uncancelled lets the
// WebView handle real document history or show its native exit confirmation.
if(androidClient)window.addEventListener('agenthub-back',event=>{
 const dialog=document.querySelector<HTMLDialogElement>('dialog[open]:focus-within')||
   Array.from(document.querySelectorAll<HTMLDialogElement>('dialog[open]')).at(-1)
 if(dialog){
  event.preventDefault()
  if(dialog.dispatchEvent(new Event('cancel',{cancelable:true})))dialog.close()
  return
 }
 const settings=document.querySelector<HTMLDetailsElement>('.loginClient[open]')
 if(settings){event.preventDefault();settings.open=false;return}
 const top=Array.from(handlers).sort((a,b)=>b[1]-a[1])[0]
 if(top){event.preventDefault();top[0]()}
})

export function useAndroidBack(active:boolean,handle:()=>void,priority=10){
 useLayoutEffect(()=>{
  if(!androidClient||!active)return
  handlers.set(handle,priority)
  return ()=>{handlers.delete(handle)}
 },[active,handle,priority])
}

export function ClientSettings({close}:{close?:()=>void}){
 if(!androidClient)return null
 return <div className="clientSettings">
  <small>客户端设置</small>
  <a className="entry" href="/_agenthub/switch" onClick={close}><Globe/>切换站点</a>
  {navigator.userAgent.includes(' AgentHubUpdates/1')&&
   <a className="entry" href="/_agenthub/update" onClick={close}><RefreshCw/>检查更新</a>}
 </div>
}

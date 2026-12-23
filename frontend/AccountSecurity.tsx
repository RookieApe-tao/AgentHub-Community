import {useState,useEffect} from 'react'
import {api} from './api'

import {useAndroidBack} from './Android'
export function ForgotPassword(){
 const [open,toggle]=useState(false),[msg,say]=useState(''),[busy,wait]=useState(false)
 useAndroidBack(open,()=>{if(!busy)toggle(false)},20)
 if(!open)return <><button type="button" onClick={()=>{toggle(true);say('')}}>忘记密码</button>{msg&&<p role="status">{msg}</p>}</>
 return <form onSubmit={async e=>{
  e.preventDefault();wait(true);say('')
  const body=Object.fromEntries(new FormData(e.currentTarget))
  try{await api('/recovery/reset',body);toggle(false);say('密码已重置，请用新密码登录并重新生成恢复码。')}
  catch(err){say((err as Error).message)}finally{wait(false)}
 }}>
 <h3>使用恢复码重置</h3><p>恢复码需要在登录后提前生成。重置将退出全部设备。</p>
 <label>账号 ID<input required name="id" autoComplete="username"/></label>
 <label>一次性恢复码<input required name="code" type="password" autoComplete="off"/></label>
 <label>新密码<input required type="password" name="new_password" minLength={8} maxLength={128} autoComplete="new-password"/></label>
 <label>确认新密码<input required type="password" name="confirm_password" minLength={8} maxLength={128} autoComplete="new-password"/></label>
 {msg&&<p role="alert">{msg}</p>}
 <button className="primary" disabled={busy}>重置密码</button>
 <button type="button" onClick={()=>{toggle(false);say('')}}>返回登录</button></form>
}

export function Recovery(){
 const [code,set]=useState(''),[error,fail]=useState(''),[busy,wait]=useState(false)
 return <section><h3>一次性恢复码</h3>
 <p>遗忘密码时可用恢复码重置。请离线妥善保管，重新生成或修改密码都会让旧码失效。</p>
 {code?<><p>只显示一次，请立即保存。</p><code>{code}</code><button onClick={()=>set('')}>我已保存</button></>:
 <form onSubmit={async e=>{
  e.preventDefault();const form=e.currentTarget;wait(true);fail('')
  try{set((await api<{code:string}>('/recovery/generate',{password:new FormData(form).get('password')})).code);form.reset()}
  catch(err){fail((err as Error).message)}finally{wait(false)}
 }}>
 <label>验证当前密码<input name="password" type="password" required autoComplete="current-password"/></label>
 {error&&<p role="alert">{error}</p>}<button disabled={busy} className="primary">生成恢复码</button></form>}
 </section>
}

type PushConfig={enabled:boolean,public_key:string,subscribed:boolean}
export function OfflinePush(){
 const [cfg,set]=useState<PushConfig>(),[msg,say]=useState(''),[busy,wait]=useState(false)
 const supported=window.isSecureContext&&'serviceWorker' in navigator&&'PushManager' in window&&'Notification' in window
 useEffect(()=>{api<PushConfig>('/push/config').then(set).catch(e=>say(e.message))},[])
 async function run(mode:'enable'|'disable'|'test'){
  if(!cfg)return
  wait(true);say('')
  try{
   if(mode==='test'){await api('/push/test',{});say('测试提醒已排队');return}
   if(mode==='disable'){
    await api('/push/unsubscribe',{})
    set({...cfg,subscribed:false})
    const reg=await navigator.serviceWorker?.getRegistration('/')
    await (await reg?.pushManager.getSubscription())?.unsubscribe()
    return
   }
   if(await Notification.requestPermission()!=='granted')throw Error('请在浏览器设置中允许本站通知')
   await navigator.serviceWorker.register('/push-worker.js')
   const reg=await navigator.serviceWorker.ready
   const old=await reg.pushManager.getSubscription()
   if(old)await old.unsubscribe()
   const sub=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:cfg.public_key})
   await api('/push/subscribe',sub.toJSON())
   set({...cfg,subscribed:true});say('已开启此浏览器的离线提醒')
  }catch(e){say((e as Error).message)}finally{wait(false)}
 }
 return <section><h3>浏览器离线推送</h3><p>页面关闭后也可收到私聊、好友申请和重要任务提醒，不显示消息正文。退出登录后订阅失效。</p>
 {!supported?<p>请通过 HTTPS 使用支持推送的浏览器。</p>:cfg&&!cfg.enabled?<p>服务器尚未配置推送服务。</p>:null}
 {cfg?.subscribed?<><button disabled={busy} onClick={()=>run('test')}>发送测试提醒</button><button disabled={busy} onClick={()=>run('disable')}>关闭离线推送</button></>:cfg?.enabled&&supported?<button disabled={busy} onClick={()=>run('enable')}>开启离线推送</button>:null}
 {msg&&<p role="status">{msg}</p>}</section>
}

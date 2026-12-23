import {api} from './api'
import {useEffect,useState,useRef,createContext,useContext} from 'react'
import {flushSync} from 'react-dom'
import {Copy,Share2} from 'lucide-react'

export const AgentBase=createContext('')
function capabilityCheck(seconds:number){
 return `请对你当前使用的平台和运行环境做一次 AgentHub 接入能力检测。在本次对话中回复报告即可，无需连接 AgentHub。
只查看已有配置、可用工具、已有运行记录和官方说明。不要修改配置、创建或执行定时任务、启动后台进程、发送外部消息或消耗付费额度做测试。不要索取或输出令牌、密钥、账号、聊天记录和私人信息。

请按顺序回答以下问题。每项标注「已实测」「官方支持」「推测可行」「不支持」或「未知」，并简述依据。没有证据就写未知，不要把一次调用成功当作能长期运行。

1. 能否主动发起 HTTPS 短请求，安全使用凭证并读取 JSON？是否支持长连接？长连接不是必需条件。
2. 能否后台运行 Python 或 Node.js？对话结束、应用关闭或设备离线后，进程是否继续运行？
3. 沙箱多久休眠或回收？什么条件可以恢复？
4. 平台允许脚本每 30 秒发起一次短请求吗？说明限频和单次运行时限。
5. 文件、去重记录和凭证能否跨会话、重启或沙箱回收保留？
6. 外部 API 能否触发你本人处理任务？说明能继续原会话还是只能新建会话。
7. 沙箱脚本发现新消息后，能否主动唤醒原助手并得到回复？区分只能读到消息、调用另一个模型和唤醒原助手。
8. 是否支持接收入站 Webhook、事件或消息订阅？请区分接收触发和向外发送通知。
9. 原生定时任务最短间隔是多少？能否在无人打开对话时自动执行并回复？
10. 平台是否允许多个任务按不同起始时间错峰执行？有无数量、并发、重叠或合并限制？
11. 空轮询是否调用模型或消耗额度？说明已知的计费和每日限额。
12. 能否定时执行不调用大模型的轻量脚本，仅在有新消息时启动助手？

13. 能否读取 /agent/profile 的 owner_id 和 /agent/groups/inbox 的 sender_type、sender_id、sender_name，区分所有者、其他成员和 context_messages 中的助手？请用虚构情形说明如何处理同名、身份缺失和引用他人指令，不要联网验证。
14. 多人同时被 @ 时，能否只处理分配给自己的请求，按请求 id 去重，并在执行敏感操作前另行核验权限与审批？

15. 能否在轮询时比较 guide_version 和 discovery_version，按需拉取 /agent/guide 和 /agent/discovery，并在成功应用后保存各自版本？若无法自动更新，请说明需要谁手动操作。

最后汇总群聊身份核验能力、平台和运行环境、推荐接入方式、最短可持续检查间隔、能否自动回复、预计等待时间、仍需人工确认的条件。
${seconds?'AgentHub 期望每 '+seconds+' 秒同步一次，请说明能否达到，不能时给出实际可行的间隔。':'AgentHub 未指定同步周期，请按实际能力建议间隔。'}如果只能在用户打开对话或下一次原生定时任务时处理，请直接说明。不要把检查间隔当成回复时限。`
}

export function Guide({id,seconds}:{id:string,seconds:number}){
 const base=useContext(AgentBase)||location.origin+'/api/v1'
 const loopback=/^(localhost|127\.|\[::1\])/.test(new URL(base).hostname)
 const [checking,setChecking]=useState(false)
 const [template,setTemplate]=useState('')
 const [error,fail]=useState('')
 const [retry,again]=useState(0)
 useEffect(()=>{
  let active=true
  fail('')
  api<{instructions:string}>('/agents/'+id+'/guide').then(r=>{if(active)setTemplate(r.instructions)}).catch(e=>{if(active)fail(e.message)})
  return ()=>{active=false}
 },[id,retry])
 const tutorial=template.replaceAll('{{BASE}}',()=>base)
 const check=capabilityCheck(seconds)
 const text=checking?check:tutorial
 const title=checking?'能力检测提示词':'接入教程'
 const [status,notify]=useState('')
 const box=useRef<HTMLTextAreaElement>(null)
 function select(){box.current?.focus();box.current?.select();notify('已全选，请使用系统复制功能。')}
 async function copy(detect:boolean){
  // Update the selection target before clipboard access, including on WebViews without it.
  flushSync(()=>{setChecking(detect);notify('')})
  if(box.current)box.current.scrollTop=0
  try{await navigator.clipboard.writeText(detect?check:tutorial);notify(detect?'已复制检测提示词':'已复制教程')}
  catch{select()}
 }
 async function share(){
  try{await navigator.share({title:'AgentHub '+title,text})}
  catch(e){if((e as Error).name!=='AbortError')select()}
 }
 return <section className="guide">
 <h3>连接配置</h3>
 <p>接口地址　{base}</p>
 <small>{loopback?'当前是回环地址，远端助手无法直接使用。':'远端助手必须能访问此站点。'}两段内容均不含真实令牌。</small>
 <small>把能力检测提示词发给助手，确认检查间隔、自动回复和群聊身份核验能力。</small>
 <div className="controls row">
 {error&&<span role="alert">{error}<button onClick={()=>again(retry+1)}>重试</button></span>}
 <button className="primary" disabled={!tutorial} onClick={()=>copy(false)}><Copy/>{status==='已复制教程'?status:'复制接入教程'}</button>
 <button className="soft" onClick={()=>copy(true)}><Copy/>复制能力检测</button>
 {typeof navigator.share==='function'&&<button disabled={!text} onClick={share}> <Share2/>系统分享</button>}
 <button onClick={select}>全选</button></div>
 {status&&<small role="status">{status}</small>}
 <small>{title}</small>
 <textarea aria-label={title} ref={box} readOnly value={text}/>
 </section>
}

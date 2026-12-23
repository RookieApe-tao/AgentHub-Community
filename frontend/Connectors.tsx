import {useEffect,useState} from 'react'
import type {Agent} from './controls'
import {api} from './api'
import './connectors.css'

type Config={mode:string,provider:string,model:string,role:string,tags:string,team:string,stream:boolean,configured:boolean,remaining:number|null,reset:string,updated:number,providers:string[],history:{action:string,created:number}[]}
type Job={prompt:number,seq:number,source:string,text:string,error:string,state:string,acked:boolean,polled?:boolean,duration:number|null,tokens:number|null,cost:string}
type Item={id:string,body:string,client_id:string}
const labels:Record<string,string>={manual:'手动同步',poll:'自动轮询',local:'本地执行端',api:'平台主动调用',pause:'暂停',resume:'恢复'}
const path=(id:string)=>'/connectors/'+id
const pending=(j:Job)=>['running','waiting'].includes(j.state)
const stamp=(time:number)=>new Date(time*1000).toLocaleString()

function useGeneration(id:string,query:string,fixed=false){
 const [job,set]=useState<Job|null>(null)
 const [error,report]=useState('')
 useEffect(()=>{
  let live=true,timer=0
  async function refresh(){
   let delay=3000
   try{
    const next=await api<Job|null>(path(id)+'/latest?'+query)
    if(!live)return
    report('')
    set(old=>old&&next&&(old.prompt>next.prompt||old.prompt===next.prompt&&old.seq>next.seq)?old:next)
    if(next?.state==='running')delay=550
    if(fixed&&next&&!pending(next))return
   }catch(e){if(live)report((e as Error).message)}
   if(live)timer=window.setTimeout(refresh,delay)
  }
  refresh()
  return ()=>{live=false;clearTimeout(timer)}
 },[id,query,fixed])
 return {job,error,set,report}
}

function Status({job:j}:{job:Job}){
 return <span>{j.source} · {j.state==='running'?'生成中':j.state==='waiting'?(j.acked?'已确认接收，等待关联回复':j.polled?'已轮询，等待确认':'等待领取'):j.error||'已回复'}
 {j.duration!=null&&' · '+(j.duration/1000).toFixed(1)+' 秒'}
 {j.state==='done'&&<> · Token {j.tokens??'未知'} · 费用 {j.cost||'未知'}</>}</span>
}

export function GenerationPanel({id,thread}:{id:string,thread:string}){
 const {job,error,set,report}=useGeneration(id,'thread='+encodeURIComponent(thread))
 const [busy,lock]=useState(false)
 if(!job)return null
 async function control(action:string){
  if(!job)return
  lock(true)
  try{
   await api(path(id)+'/'+job.prompt+'/'+action,{})
   set(await api<Job>(path(id)+'/latest?thread='+encodeURIComponent(thread)))
  }catch(e){report((e as Error).message)}
  finally{lock(false)}
 }
 return <aside className="genInfo">
  {job.state==='running'&&job.text&&<div className="genText">{job.text}</div>}
  <Status job={job}/> {job.state!=='waiting'&&job.source!=='助手收件箱'&&<button type="button" disabled={busy} onClick={()=>control(job.state==='running'?'stop':'again')}>{job.state==='running'?'停止生成':'重新生成'}</button>}
  {error&&<span role="alert">{error}</span>}
 </aside>
}

function Answer({id,prompt,retry}:{id:string,prompt:number,retry:()=>void}){
 const {job,error}=useGeneration(id,'prompt='+prompt,true)
 return <>{error&&<span role="alert">{error}</span>}{job?<><Status job={job}/><div className="genText">{job.text}</div>
 {job.state==='failed'&&<button onClick={retry}>仅重试此项</button>}</>:'等待状态…'}</>
}

function RequestCard({item,name,retry}:{item:Item,name:string,retry:(fresh:boolean)=>void}){
 const [prompt,set]=useState(0)
 const [error,report]=useState('')
 useEffect(()=>{
  let live=true
  report('')
  api<{prompt:number}>(path(item.id)+'/ask',{body:item.body,client_id:item.client_id})
   .then(r=>{if(live)set(r.prompt)}).catch(e=>{if(live)report(e.message)})
  return ()=>{live=false}
 },[item])
 return <article><strong>{name}</strong>
 {error?<><span role="alert">{error}</span><button onClick={()=>retry(false)}>重试投递</button></>:
 prompt?<Answer id={item.id} prompt={prompt} retry={()=>retry(true)}/>:'正在投递…'}
 </article>
}

function Profile({id}:{id:string}){
 const [config,set]=useState<Config>()
 const [notice,say]=useState('')
 const [busy,lock]=useState(false)
 useEffect(()=>{api<Config>(path(id)).then(set).catch(e=>say(e.message))},[id])
 if(!config)return <span>{notice||'加载中…'}</span>
 return <form onSubmit={async event=>{
  event.preventDefault()
  const form=event.currentTarget
  const data=Object.fromEntries(new FormData(form))
  lock(true)
  try{
   set(await api<Config>(path(id),{...data,stream:!!data.stream,secret:data.secret||null}))
   const field=form.elements.namedItem('secret') as HTMLInputElement|null
   if(field)field.value=''
   say('配置已保存。可在下方发送接入测试。')
  }catch(e){say((e as Error).message)}
  finally{lock(false)}
 }}>
 <label>接入方式<select name="mode" value={config.mode} onChange={e=>set({...config,mode:e.target.value})}>
 {['manual','poll','local','api'].map(m=><option key={m} value={m}>{labels[m]}</option>)}</select></label>
 {config.mode==='api'?<>
 <p>保存后，私聊文字、角色指令和本配置下同会话最近六轮对话将提交至所选平台。测试和对比独立提问。请先确认授权及计费。</p>
 <label>授权平台<select required name="provider" defaultValue={config.provider}><option value="">{config.providers.length?'请选择':'运营方尚未配置平台'}</option>{config.providers.map(p=><option key={p}>{p}</option>)}</select></label>
 <label>模型 ID<input required name="model" maxLength={100} defaultValue={config.model}/></label>
 <label>API 密钥<input type="password" name="secret" autoComplete="new-password" placeholder={config.configured?'留空保留原密钥':'请输入已授权的密钥'}/></label>
 <label><input type="checkbox" name="stream" defaultChecked={config.stream}/> 流式回复</label>
 <small>平台响应头 · 剩余请求 {config.remaining??'未知'} · 重置 {config.reset||'未知'} · {config.updated?stamp(config.updated):'尚未获取'}</small>
 </>:<small>轮询与本地执行需在助手端启动客户端。切出主动调用会清除已保存的平台密钥。</small>}
 <label>角色指令<textarea name="role" defaultValue={config.role} maxLength={500}/></label>
 <label>分组<input name="team" defaultValue={config.team} maxLength={40}/></label>
 <label>标签<input name="tags" defaultValue={config.tags} maxLength={100} placeholder="用逗号分隔"/></label>
 <button className="primary" disabled={busy}>保存接入配置</button>
 {notice&&<span role="status">{notice}</span>}
 {config.history.length>0&&<details><summary>最近操作</summary>{config.history.map((h,i)=><div key={i}>{stamp(h.created)} · {labels[h.action]}</div>)}</details>}
 </form>
}

export function ConnectorCenter({agents,initial}:{agents:Agent[],initial?:string}){
 const [selected,choose]=useState<string[]>(initial?[initial]:[])
 const [id,select]=useState(initial||agents[0]?.id)
 const [body,write]=useState('')
 const [items,show]=useState<Item[]>([])
 const [results,report]=useState<Record<string,string>>({})
 if(!agents.length)return <p>注册助手后即可配置接入方式和对比回答。</p>
 const send=(ids:string[],question:string)=>show(ids.map(id=>({id,body:question,client_id:crypto.randomUUID()})))
 const batch=async(action:string)=>{
  try{report(await api<Record<string,string>>('/connectors/batch',{action,ids:selected}))}
  catch(e){report({error:(e as Error).message})}
 }
 return <section className="connectHub">
 <select aria-label="配置助手" value={id} onChange={e=>select(e.target.value)}>{agents.map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select>
 <Profile key={id} id={id}/>
 <button onClick={()=>send([id],'接入测试，请回复“连接正常”。')}>发送接入测试</button>
 <p>轮询助手请先在令牌自检中验证身份，再使用关联回复协议。普通回复仍可在私聊查看。</p>
 <strong>选择参与助手</strong>
 {agents.map(a=><label key={a.id}><input type="checkbox" checked={selected.includes(a.id)} onChange={e=>choose(e.target.checked?[...selected,a.id]:selected.filter(i=>i!==a.id))}/> {a.name} · {a.capabilities||'未声明能力'} {results[a.id]}</label>)}
 {results.error&&<span role="alert">{results.error}</span>}
 <button disabled={!selected.length} onClick={()=>batch('pause')}>批量暂停</button>
 <button disabled={!selected.length} onClick={()=>batch('resume')}>批量恢复</button>
 <textarea value={body} maxLength={4000} placeholder="分别发送同一问题，助手之间不共享答复" onChange={e=>write(e.target.value)}/>
 <button disabled={!body.trim()||!selected.length} className="primary" onClick={()=>send(selected,body)}>提问并对比</button>
 {items.length>0&&<><p>{items[0].body}</p><div className="answerGrid">{items.map(item=><RequestCard key={item.client_id} item={item} name={agents.find(a=>a.id===item.id)?.name||'助手'} retry={fresh=>show(old=>old.map(i=>i===item?{...i,client_id:fresh?crypto.randomUUID():i.client_id}:i))}/>)}</div></>}
 </section>
}

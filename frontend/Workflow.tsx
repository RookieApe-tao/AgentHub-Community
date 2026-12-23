import {useState,useRef} from 'react'
import {api} from './api'
import type {Agent} from './controls'
import type {Step} from './Planner'
import type {Task} from './work'

type Candidate={id:string,name:string,eligible:boolean,reason:string,role:string,capabilities:string}
type FileEntry={name:string,id:string}
const labels={simple:'常规任务',compare:'并行比较',review:'相互评审',relay:'接力执行',proposal:'指挥官提案',command:'确认分工'}
type Mode=keyof typeof labels
type Stage=Step & {role:string}
const blank=(role:string):Stage=>({role,title:role,body:'',agent_id:''})
const defaults:Record<Mode,string[]>={simple:[],compare:['方案甲','方案乙'],review:['初稿','评审','修订'],relay:['第一棒','第二棒'],proposal:[],command:['执行']}
const key=()=>Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')

export function Routing({choose,capability,change}:{choose:(id:string)=>void,capability:string,change:(s:string)=>void}){
 const [rows,set]=useState<Candidate[]>([]),[error,fail]=useState('')
 async function load(){
  try{
   const list=await api<Candidate[]>('/task-routing?'+new URLSearchParams({capability}))
   set(list);fail(list.length?'':'还没有可推荐的助手')
  }catch(e){fail((e as Error).message)}
 }
 return <details className="taskOptions"><summary>按能力推荐助手</summary>
  <label>能力关键词<input maxLength={64} placeholder="例如，写作" value={capability} onChange={e=>{change(e.target.value);set([])}}/></label>
  <small>按声明的能力、任务权限和在线状态筛选，再按负载、额度及最近联系排序。可手动指定。</small>
  <div><button type="button" className="soft" onClick={load}>查看推荐</button></div>
  {error&&<small role="alert">{error}</small>}
  {rows.map((r,i)=><div className="planLinks" key={r.id}><strong>{r.eligible&&!i?'首选 · ':''}{r.name} {r.role}</strong>
   <p>{r.capabilities}</p><small>{r.reason}</small>
   {r.eligible&&<button type="button" className="link" onClick={()=>choose(r.id)}>选择 {r.name}</button>}
  </div>)}
 </details>
}

export function Handoff({fields,files,setFields,setFiles}:{fields:string[],files:string[],setFields:(x:string[])=>void,setFiles:(x:string[])=>void}){
 const [items,set]=useState<FileEntry[]>([]),[error,fail]=useState(''),[q,query]=useState('')
 async function load(){
  try{
   const data=await api<{items:FileEntry[]}>('/personal/files?'+new URLSearchParams({q}))
   set([...items.filter(i=>files.includes(i.id)),...data.items.filter(i=>!files.includes(i.id))])
   fail(data.items.length?'':'没有匹配的文件')
  }catch(e){fail((e as Error).message)}
 }
 function check(list:string[],update:(x:string[])=>void,id:string,label:string){
  return <label key={id} className="taskCheck"><input type="checkbox" checked={list.includes(id)}
   onChange={e=>update(e.target.checked?[...list,id]:list.filter(v=>v!==id))}/>{label}</label>
 }
 return <fieldset><legend>交接给指定负责人</legend>
  <small>不勾选只等待。选中的字段来自全部前置任务，可能含敏感信息。附件仅在有效租约内可读。取消无法收回已读内容。</small>
  {check(fields,setFields,'message','完成说明')}{check(fields,setFields,'result','完整结果')}
  <input placeholder="搜索我的附件" value={q} onChange={e=>query(e.target.value)} maxLength={120}/>
  <button type="button" className="soft" onClick={load}>选择附件</button>
  {error&&<small>{error}</small>}
  {items.map(i=>check(files,setFiles,i.id,i.name+' · '+i.id.slice(0,6)))}
 </fieldset>
}

export function Workflow({agents,tasks,busy,submit,children}:{agents:Agent[],tasks:Task[],busy:boolean,submit:(x:object)=>void,children:React.ReactNode}){
 const [mode,set]=useState<Mode>('simple')
 const [steps,edit]=useState<Stage[]>([]),[proposal,select]=useState(''),[lead,choose]=useState('')
 const [title,name]=useState(''),[body,describe]=useState(''),[criteria,rules]=useState(''),[cap,filter]=useState('')
 const token=useRef(key())
 const valid=agents.filter(a=>a.active&&!a.paused&&a.permissions.includes('tasks'))
 const proposals=tasks.filter(t=>t.plan.workflow==='proposal'&&t.status==='done'&&!t.plan.confirmed_id)
 const planning=mode==='proposal',review=mode==='review',compare=mode==='compare'
 function change(i:number,patch:Partial<Stage>){
  edit(steps.map((s,n)=>n===i?{...s,...patch}:s))
 }
 function load(id:string){
  select(id)
  const source=proposals.find(t=>t.id===id)
  const data=source?.history.find(h=>h.kind==='done')?.result as {steps?:Partial<Stage & {agent_name:string}>[]}
  name(source?.title||'');describe(source?.body||'');choose(source?.agent_id||'');rules(source?.plan.criteria||'')
  const proposed=Array.isArray(data?.steps)?data.steps.filter(x=>x&&typeof x.title==='string').slice(0,12):[]
  edit(proposed.length?proposed.map(s=>({title:s.title!.slice(0,128),body:typeof s.body==='string'?s.body.slice(0,4000):'',
   role:typeof s.role==='string'?s.role.slice(0,128):'执行',agent_id:valid.find(a=>a.name===s.agent_name)?.id||''})):[blank('执行')])
 }
 function agent(value:string,onChange:(v:string)=>void){
  return <select required value={valid.some(a=>a.id===value)?value:''} onChange={e=>onChange(e.target.value)}>
   <option disabled value="">请选择助手</option>{valid.map(a=><option value={a.id} key={a.id}>{a.name}</option>)}</select>
 }
 return <>
 <label className="presetRow">协作模式<select value={mode} onChange={e=>{
  const m=e.target.value as Mode;set(m);edit(defaults[m].map(blank));select('');choose('');token.current=key()
 }}>{Object.entries(labels).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
 {mode==='simple'?children:<form className="workform" onChange={()=>token.current=key()} onSubmit={e=>{
  e.preventDefault()
  submit({title,body,agent_id:lead,client_id:token.current,collaboration:{mode,criteria,proposal_id:proposal||null,roles:steps.map(s=>s.role)},
   steps:steps.map((s,i)=>({title:compare?title:s.title,body:compare?body:s.body,agent_id:review&&i===steps.length-1?steps[0].agent_id:s.agent_id}))})
 }}>
 {mode==='command'&&<label>待确认提案<select required value={proposals.some(t=>t.id===proposal)?proposal:''} onChange={e=>load(e.target.value)}>
  <option disabled value="">{proposals.length?'选择提案并载入建议':'请先完成指挥官提案'}</option>
  {proposals.map(t=><option key={t.id} value={t.id}>{t.title} · {t.id.slice(0,6)}</option>)}</select></label>}
 <label>协作目标<input required maxLength={128} value={title} onChange={e=>name(e.target.value)}/></label>
 <label>{compare?'发给所有参与者的问题':'主任务说明'}<textarea maxLength={4000} value={body} onChange={e=>describe(e.target.value)}/></label>
 <label>评审标准<textarea required={review} value={criteria} onChange={e=>rules(e.target.value)} maxLength={4000}/></label>
 <label>{planning?'指挥官':'汇总助手'}{agent(lead,choose)}</label>
 <Routing choose={v=>{choose(v);token.current=key()}} capability={cap} change={filter}/>
 <p>{planning?'只请求提案。完成后在“确认分工”中编辑并派发。':review?'评审者分别收到初稿，作者收到初稿和全部评审结果后修订。':mode==='relay'?'每一步接收前一步的完成说明和完整结果。':'各步骤独立执行，互不共享回答。'}</p>
 {!planning&&<div className="taskOptions">
 <small>所有步骤均收到评审标准。请逐项检查指令和接收方，汇总助手将收到全部完成说明和完整结果。</small>
 {steps.map((s,i)=><fieldset key={i}><legend>步骤 {i+1}</legend>
 <label>角色<input maxLength={128} required value={s.role} onChange={e=>change(i,{role:e.target.value})}/></label>
 <label>执行者{review&&i===steps.length-1?' · 由初稿作者修订':agent(s.agent_id,v=>change(i,{agent_id:v}))}</label>
 {!compare&&<><label>步骤名称<input maxLength={128} required value={s.title} onChange={e=>change(i,{title:e.target.value})}/></label>
 <label>独立执行说明<textarea maxLength={4000} value={s.body} onChange={e=>change(i,{body:e.target.value})}/></label></>}
 {steps.length>defaults[mode].length&&(!review||i>0&&i<steps.length-1)&&<button type="button" onClick={()=>{edit(steps.filter((_,n)=>i!==n));token.current=key()}}>移除步骤</button>}
 </fieldset>)}
 <button type="button" className="soft" disabled={steps.length>=12} onClick={()=>{
  const next=[...steps];next.splice(review?steps.length-1:steps.length,0,blank(review?'评审':'执行'));edit(next);token.current=key()
 }}>{review?'增加评审者':'新增步骤'}</button>
 </div>}
 <button className="primary" disabled={busy}>{planning?'请求提案':'确认分工并派发'}</button>
 </form>}
 </>
}

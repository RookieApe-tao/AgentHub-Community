import {useAndroidBack} from './Android'
import {useEffect,useRef,useState, type FormEvent} from 'react'
import {ArrowLeft, Plus, Search, ClipboardList, ShieldCheck, Check, X, Clock3, Bot} from 'lucide-react'
import {api} from './api'
import type {Agent} from './controls'
import {Overview,PlanInfo,type Plan,type Template,type Preset,type Step} from './Planner'
import './work.css'
import {Workflow,Routing,Handoff} from './Workflow'
import {SaveNote} from './Library'

type Draft={agent_id:string,group_id:string|null,agent_ids?:string[],group_name?:string}
type Props={initialId?:string,openItem:(mode:'tasks'|'approvals'|'chat',id:string)=>void,mode:'tasks'|'approvals',agents:Agent[],draft?:Draft,setDetail:(x:boolean)=>void,onBack:()=>void,backToCenter?:()=>void}
type RecordBase={id:string,title:string,agent_id:string,created_at:number,status:string}
type History={kind:string,message:string,at:number,result?:object}
export type Task=RecordBase & {plan:Plan,duration_seconds:number,attempts:number,approval_id?:string,history:History[],body:string,deadline?:number,group_id?:string,priority:string}
type Approval=RecordBase & {message:string,action:object,expires_at:number,task_id:string,consumed_at?:number,decided_at?:number}
const names:Record<string,string>={confirmed:'确认分工',waiting:'等待依赖',scheduled:'待调度',retry:'等待重试',overdue:'逾期提醒',archive:'归档变更',stopped:'停止重复',reassigned:'离线重派',released:'开放领取',pending:'待领取',claimed:'已领取',running:'进行中',done:'已完成',failed:'失败',blocked:'已阻塞',need_approval:'待审批',cancelled:'已取消',approved:'已批准',rejected:'已拒绝',expired:'已过期',consumed:'已核销',superseded:'已替换',started:'开始执行',progress:'进度更新',renew:'续租',resume:'恢复执行'}
const time=(t:number)=>new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
const active=['scheduled','waiting','pending','running','claimed']
const newId=()=>Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')
function Create({draft,agents,submit,busy,tasks,templates,remove}:{draft?:Draft,agents:Agent[],submit:(v:object)=>void,busy:boolean,tasks:Task[],templates:Template[],remove:(id:string)=>void}){
 const [preset,select]=useState('')
 const template=templates.find(t=>t.id===preset)
 const basic=<>
 {!draft?.group_id&&templates.length>0&&<div className="presetRow"><select aria-label="任务模板" value={preset} onChange={e=>select(e.target.value)}>
  <option value="">空白任务</option>{templates.map(t=><option key={t.id} value={t.id}>{t.name}</option>)}</select>
  {template&&<button onClick={()=>{if(confirm('删除模板「'+template.name+'」？'))remove(template.id)}}>删除模板</button>}</div>}
 <TaskForm key={template?.id||'new'} preset={template?.draft} draft={draft} agents={agents} submit={submit} busy={busy} tasks={tasks}/>
 </>
 return draft?.group_id?basic:<Workflow agents={agents} tasks={tasks} busy={busy} submit={submit}>{basic}</Workflow>
}

function TaskForm({draft,agents,submit,busy,tasks,preset}:{draft?:Draft,agents:Agent[],submit:(v:object)=>void,busy:boolean,tasks:Task[],preset?:Preset}){
 const [lead,choose]=useState(preset?.agent_id||draft?.agent_id||'')
 const [steps,setSteps]=useState<Step[]>(preset?.steps||[])
 const [repeat,setRepeat]=useState(String((preset?.repeat_seconds||0)/60))
 const [deps,setDeps]=useState<string[]>([])
 const [fields,setFields]=useState<string[]>([]),[files,setFiles]=useState<string[]>([]),[capability,cap]=useState('')
 const [reroute,allow]=useState(preset?.reroute||false)
 const valid=agents.filter(a=>a.active&&!a.paused&&a.permissions.includes('tasks')&&(!draft?.agent_ids||draft.agent_ids.includes(a.id)))
 useEffect(()=>{setFiles([]);setFields([])},[lead,deps,reroute,steps.length])
 const share=!draft?.group_id&&!steps.length&&!!deps.length&&!reroute&&lead&&lead!=='auto'
 const options=valid.map(a=><option key={a.id} value={a.id}>{a.name}</option>)
 const key=useRef(newId())
 function change(i:number,patch:Partial<Step>){setSteps(old=>old.map((s,n)=>i===n?{...s,...patch}:s))}
 function onSubmit(e:FormEvent<HTMLFormElement>){
  e.preventDefault()
  const data=new FormData(e.currentTarget)
  function stamp(k:string){return data.get(k)?Math.floor(Date.parse(String(data.get(k)))/1000):null}
  submit({title:data.get('title'),body:data.get('body'),priority:data.get('priority'),agent_id:data.get('agent_id'),
   deadline:stamp('deadline'),run_at:stamp('run_at'),repeat_seconds:Number(repeat)*60,retries:Number(data.get('retries')),
   collaboration:share&&(fields.length||files.length)?{mode:'handoff',fields,files}:lead==='auto'&&capability.trim()?{mode:'route',capability}:undefined,
   depends_on:deps,steps,reroute,group_id:draft?.group_id||null,client_id:key.current})
 }
 const prior=tasks.filter(t=>!t.plan.archived&&!['failed','cancelled'].includes(t.status))
 return <form className="workform" onSubmit={onSubmit} onChange={()=>key.current=newId()}>
  <h2>派发给助手</h2>
  {draft?.group_id&&<p>来自群聊 · {draft.group_name}。仅能选择自己的群内助手。</p>}
  <label>任务标题<input name="title" defaultValue={preset?.title} placeholder="例如，比较三家服务商的续费价格" required maxLength={128} pattern=".*\S.*"/></label>
  <label>任务说明<textarea name="body" defaultValue={preset?.body} placeholder="补充背景、交付要求和执行限制" maxLength={4000}/></label>
  <label>{steps.length?'汇总助手':'负责人'}<select name="agent_id" onChange={e=>choose(e.target.value)} required value={valid.some(a=>a.id===lead)||lead==='auto'?lead:''}>
   <option value="" disabled>选择执行助手</option>
   {!draft?.group_id&&!steps.length&&<option value="auto">自动派单</option>}{options}</select></label>
  {!draft?.group_id&&<Routing choose={id=>{choose(id);key.current=newId()}} capability={capability} change={cap}/>}
  {lead==='auto'&&<p>{capability.trim()?'能力要求 · '+capability+'。':''}创建时从有任务权限的在线助手或近 24 小时联系过的手动助手中选择，优先派给负载低、额度充足且最近联系过的助手。</p>}
  {!valid.length&&<p role="alert">{draft?.group_id?'请先将自己的有效助手加入该群。':'请先启用拥有任务权限的助手。'}</p>}
  <div className="row"><label>优先级<select name="priority" defaultValue={preset?.priority}><option value="normal">普通</option><option value="urgent">紧急</option></select></label>
  <label>截止时间（选填）<input type="datetime-local" name="deadline" max="9999-12-31T23:59"/></label></div>
  <div className="row"><label>计划执行（留空立即）<input type="datetime-local" name="run_at" max="9999-12-31T23:59"/></label>
   {!draft?.group_id&&<label>重复间隔（分钟）<input type="number" disabled={!!steps.length||!!deps.length} min={0} max={525600} step={1} value={repeat} onChange={e=>setRepeat(e.target.value)}/></label>}</div>
  {!draft?.group_id&&<small>0 表示单次执行。周期任务成功后生成下一次，不补跑错过的周期。失败或取消后停止。</small>}
  <details className="taskOptions" open={!!preset?.retries||preset?.reroute}>
   <summary>失败重试与离线重派</summary>
   <label>失败后自动重试次数<input type="number" name="retries" min="0" max="10" step="1" defaultValue={preset?.retries||0}/></label>
   <small>只为可重复执行的任务开启。已申请审批或重试将超过截止时间时不会自动重试。</small>
   {!draft?.group_id&&!steps.length&&<label className="taskCheck"><input type="checkbox" checked={reroute} onChange={e=>allow(e.target.checked)}/>尚未领取且助手离线时，允许重派给我的其他可用助手一次</label>}
  </details>
  {!Number(repeat)&&<details className="taskOptions" open={!!preset?.steps.length}>
   <summary>前置依赖与多助手协作</summary>
   <small>前置任务全部完成后才会执行。默认不共享结果，指定单一负责人并关闭重派后可选交接。</small>
   <div className="depList">{prior.map(t=><label className="taskCheck" key={t.id}><input type="checkbox" checked={deps.includes(t.id)} onChange={e=>setDeps(e.target.checked?[...deps,t.id]:deps.filter(d=>d!==t.id))}/>{t.title} · {names[t.status]}</label>)}
   {!prior.length&&<small>暂无可选前置任务</small>}</div>
   {share&&<Handoff fields={fields} files={files} setFields={setFields} setFiles={setFiles}/>}
   {steps.map((s,i)=><fieldset key={i}><legend>子任务 {i+1}</legend>
    <input aria-label={'子任务名称 '+(i+1)} placeholder="子任务名称" maxLength={128} required value={s.title} onChange={e=>change(i,{title:e.target.value})}/>
    <select aria-label={'执行助手 '+(i+1)} required value={valid.some(a=>a.id===s.agent_id)?s.agent_id:''} onChange={e=>change(i,{agent_id:e.target.value})}>
     <option value="" disabled>选择执行助手</option>{options}</select>
    <textarea aria-label={'子任务说明 '+(i+1)} placeholder="独立执行说明" maxLength={4000} value={s.body} onChange={e=>change(i,{body:e.target.value})}/>
    <button type="button" onClick={()=>{key.current=newId();setSteps(steps.filter((_,n)=>i!==n))}}>移除此项</button>
   </fieldset>)}
   <button className="soft" type="button" disabled={steps.length>=12||lead==='auto'} onClick={()=>{allow(false);key.current=newId();setSteps([...steps,{title:'',body:'',agent_id:''}])}}>添加子任务</button>
   <small>指定负责人后可添加最多 12 个并行子任务。全部成功后，子任务的完成说明与结果会交给汇总助手。</small>
  </details>}
  <button className="primary" disabled={busy||!valid.length}>确认派发</button>
 </form>
}
export function Work({initialId,openItem,mode,agents,draft,setDetail,onBack,backToCenter}:Props){
 const review=mode==='approvals',path='/'+mode
 const [rows,setRows]=useState<(Task|Approval)[]>([]),[id,choose]=useState(initialId||(draft&&!review?'create':'')),[query,search]=useState('')
 const [filter,pick]=useState(0),[busy,wait]=useState(false),[error,fail]=useState(''),[offline,setOffline]=useState(false)
 const [note,setNote]=useState(''),[confirm,setConfirm]=useState(false),[ready,setReady]=useState(false)
 const [open,setOpen]=useState(Boolean(initialId)||Boolean(draft))
 useAndroidBack(open&&!initialId&&!draft,()=>{setDetail(false);setOpen(false);choose('');setConfirm(false)})
 const seq=useRef(0)
 const [templates,presets]=useState<Template[]>([]),[savedTemplate,saved]=useState('')
 const tasks=review?[]:rows as Task[]
 const [archived,archive]=useState(false)
 const overview=!review&&(id==='board'||id==='calendar')
 async function readTemplates(){
  try{presets(await api<Template[]>('/task-templates'))}catch(e){fail((e as Error).message)}
 }
 useEffect(()=>{if(!review)readTemplates()},[review])
 async function template(url:string,data:object={}){
  wait(true);fail('')
  try{
   await api(url,data);await readTemplates()
   saved('name' in data?'模板「'+String(data.name)+'」已保存，新建任务时可选用。':'模板已删除')
  }
  catch(e){fail((e as Error).message)}finally{wait(false)}
 }
 async function refresh(){
  const n=++seq.current
  try{const list=await api<(Task|Approval)[]>(path)
   if(seq.current===n){setRows(list);setOffline(false);setReady(true)}
  }catch{if(seq.current===n)setOffline(true)}
 }
 useEffect(()=>{refresh();const timer=setInterval(refresh,4000);return ()=>clearInterval(timer)},[mode])
 function show(k:string){
  if(k==='create'){archive(false);pick(0);search('')}
  const row=tasks.find(t=>t.id===k)
  if(row){archive(!!row.plan.archived);pick(0);search('')}
  saved('');choose(k);setNote('');setConfirm(false);fail('');setDetail(true);setOpen(true)}
 const assistant=(a:string)=>agents.find(x=>x.id===a)?.name||'助手'
 const state=(s:string)=>review&&s==='pending'?'待审批':names[s]||s
 const filters=review?['全部','待审批','已处理']:['全部','执行中','待处理','已结束']
 const shown=rows.filter(x=>{
  if('plan' in x && !!x.plan.archived!==archived)return false
  const bucket=review?(x.status==='pending'?1:2):active.includes(x.status)?1:['blocked','need_approval'].includes(x.status)?2:3
  return (!filter||bucket===filter)&&(x.title+assistant(x.agent_id)).toLowerCase().includes(query.trim().toLowerCase())
 })
 const item=id?shown.find(x=>x.id===id):shown[0]
 useEffect(()=>{if(initialId&&id===initialId&&tasks.find(t=>t.id===id)?.plan.archived)archive(true)},[initialId,id,rows])
 // Keep the decision attached to the visible request even when another one arrives.
 useEffect(()=>{if(!id&&item)choose(item.id)},[id,item?.id])
 async function perform(url:string,payload:object={}){
  wait(true);fail('')
  try{
   const data=await api<RecordBase&{plan?:Plan}>(url,payload)
   await refresh();pick(0);search('');show(data.id)
   if(data.plan)archive(!!data.plan.archived)
  }
  catch(e){fail((e as Error).message);await refresh()}finally{wait(false)}
 }
 const creating=id==='create'&&!review
 const label=review?'审批中心':'任务中心'
 return <><div className="side workside">
  {backToCenter&&!open&&<button type="button" className="soft" aria-label="返回指挥中心" onClick={backToCenter} style={{display:'inline-flex',margin:'0 6px 14px'}}><ArrowLeft/><span>返回指挥中心</span></button>}
  <div className="row"><h2>{label}</h2>{!review&&<button className="soft" onClick={()=>show('create')}><Plus/>新建任务</button>}</div>
  {!review&&<div className="workfilters taskViews">
    <button className={id==='board'?'soft':''} onClick={()=>show('board')}>看板</button>
    <button className={id==='calendar'?'soft':''} onClick={()=>show('calendar')}>日历</button>
    <button className={archived?'soft':''} onClick={()=>{archive(!archived);choose('');pick(0);search('')}}>{archived?'返回任务':'结果归档'}</button>
  </div>}
  <div className="search"><Search/><input placeholder="搜索标题或助手" value={query} onChange={e=>{search(e.target.value);if(!overview)choose('');setConfirm(false)}}/></div>
  <div className="workfilters">{filters.map((s,i)=><button key={s} className={filter===i?'soft':''} onClick={()=>{pick(i);if(!overview)choose('');setConfirm(false);fail('')}}>{s}</button>)}</div>
  {shown.map(r=><button key={r.id} className={'entry '+(!creating&&item?.id===r.id?'selected':'')} onClick={()=>show(r.id)}>
   <span className={'workicon '+r.status}>{review?<ShieldCheck/>:<ClipboardList/>}</span>
   <span className="identity"><strong>{'priority' in r&&r.priority==='urgent'?'[紧急] ':''}{r.title}</strong><small>{assistant(r.agent_id)} · {state(r.status)}</small></span>
  </button>)}
  {offline?<p role="alert">暂时无法同步，正在重试</p>:!shown.length&&<p className="muted">{ready?'暂无记录':'正在加载…'}</p>}
 </div><main className={'workmain'+(overview?' overview':'')}><header>{backToCenter&&open?<button type="button" className="soft" aria-label="返回指挥中心" onClick={backToCenter} style={{display:'flex'}}><ArrowLeft/><span>返回指挥中心</span></button>:!backToCenter?<button aria-label="返回" onClick={()=>{setDetail(false);setOpen(false);choose('');setConfirm(false)}}><ArrowLeft/></button>:null}<h3>{overview?(id==='board'?'任务看板':'任务日历'):creating?'新建任务':review?'审批详情':'任务详情'}</h3></header>
 <div className="scroll" key={creating?'new':item?.id}><div className="paper">
 {error&&<div role="alert">{error}</div>}
 {savedTemplate&&<div role="status" className="workmeta">{savedTemplate}</div>}
 {offline&&<div role="alert">网络中断，正在重新同步</div>}
 {overview?<Overview tasks={shown as Task[]} calendar={id==='calendar'} open={show} name={state} agent={assistant}/>:creating?<Create templates={templates} tasks={tasks} remove={id=>template('/task-templates/'+id+'/delete')} agents={agents} draft={draft} busy={busy} submit={data=>perform('/tasks',data)}/>:!item?<div className="empty">{review?<ShieldCheck/>:<ClipboardList/>}<h2>{ready?'暂无'+(review?'审批':'任务'):'正在加载…'}</h2>
 {review?<p>助手提出的操作申请会显示在这里。</p>:<p>创建任务后可跟踪助手进度，查看交付结果。</p>}<button onClick={onBack}>返回会话</button></div>:<>
 <div className="row"><h2>{item.title}</h2><span className={'workstatus '+item.status}>{state(item.status)}</span></div>
 <div className="workmeta"><Bot/>{assistant(item.agent_id)} <Clock3/>{time(item.created_at)}</div>
 {'action' in item?<><section><h3>申请说明</h3><p>{item.message}</p>
 <button className="link" onClick={()=>openItem("tasks",item.task_id)}>查看对应任务 →</button>
 <h3>本次操作参数</h3><pre>{JSON.stringify(item.action,null,2)}</pre>
 <small>授权截至 {time(item.expires_at)}</small>
 {item.decided_at&&<p>处理时间　{time(item.decided_at)}</p>}
 {item.consumed_at&&<p>核销时间　{time(item.consumed_at)}</p>}</section>
 {item.status==='pending'&&<><p>仅授权以上参数对应的一次操作。请核对目标、金额和内容。</p><div className="row">
 <button disabled={busy||offline} className="primary" onClick={()=>perform(path+'/'+item.id+'/approve')}><Check/>批准本次操作</button>
 <button disabled={busy||offline} className="danger" onClick={()=>perform(path+'/'+item.id+'/reject')}><X/>拒绝</button></div></>}
 </>:<>
 {item.body&&<p>{item.body}</p>}
 <small>{item.group_id?'群内指派 · ':''}{item.priority==='urgent'?'紧急':'普通'} · {item.deadline?'截止 '+time(item.deadline):'未设置截止时间'}</small>
 {item.deadline&&item.deadline<Date.now()/1000&&!['cancelled','done','failed'].includes(item.status)&&<p className="danger">任务已逾期</p>}
 <PlanInfo task={item} tasks={tasks} open={show} name={state} agent={assistant}/>
 <section><h3>执行记录</h3><div className="timeline">{item.history.map((e,i)=><div key={i}><strong>{names[e.kind]||e.kind}</strong> <small>{time(e.at)}</small><p>{e.message}</p>{e.result&&<pre>{JSON.stringify(e.result,null,2)}</pre>}</div>)}</div></section>
 <div className="row controls">
 <button className="soft" onClick={()=>openItem('chat',item.group_id?'#'+item.group_id:'$'+item.agent_id)}>回到会话</button>
 {item.approval_id&&<button className="primary" onClick={()=>openItem('approvals',item.approval_id!)}>查看审批</button>}</div>
 <div className="row controls">
 {item.plan.archived&&<SaveNote source={'task:'+item.id} title={item.title}/>}
 {!item.group_id&&!item.plan.workflow&&<button className="soft" disabled={busy} onClick={()=>{const name=prompt('模板名称（保留说明和分工，不含结果、时间、前置依赖或审批）',item.title);if(name?.trim())template('/tasks/'+item.id+'/template',{name:name.trim()})}}>存为模板</button>}
 {['done','failed','cancelled'].includes(item.status)&&<button className="soft" disabled={busy} onClick={()=>perform('/tasks/'+item.id+'/archive',{archived:!item.plan.archived})}>{item.plan.archived?'移出归档':'归档结果'}</button>}
 {!!item.plan.repeat_seconds&&!item.plan.stopped&&!['done','failed','cancelled'].includes(item.status)&&<button disabled={busy} onClick={()=>perform('/tasks/'+item.id+'/stop-repeat')}>本次结束后停止重复</button>}
 </div>
 {item.status==='blocked'&&<label>补充信息<input maxLength={4000} value={note} onChange={e=>setNote(e.target.value)} placeholder="说明处理方式或核实结果"/></label>}
 {confirm&&<p>取消会同时结束未完成的子任务，立即撤销租约和未使用的审批，无法撤回已执行的外部操作。</p>}
 <div className="row">
 {item.status==='blocked'&&<button disabled={busy} className="primary" onClick={()=>perform(path+'/'+item.id+'/resume',{message:note})}>恢复任务</button>}
 {!['cancelled','done','failed'].includes(item.status)&&<button className="danger" disabled={busy} onClick={()=>confirm?perform(path+'/'+item.id+'/cancel'):setConfirm(true)}>{confirm?'确认取消':'取消任务'}</button>}
 {confirm&&<button onClick={()=>setConfirm(false)}>保留</button>}</div>
 </>}
 </>}
 </div></div></main></>
}

export function LinkedTasks({group,agent}:{group?:string,agent?:string}){
 const [rows,set]=useState<RecordBase[]>([])
 useEffect(()=>{
  let alive=true
  async function poll(){
   try{
    const list=await api<RecordBase[]>('/tasks-linked?'+new URLSearchParams(group?{group_id:group}:{agent_id:agent!}))
    if(alive)set(list)
   }catch{if(alive)set([])}
  }
  poll()
  const id=setInterval(poll,6000)
  return ()=>{alive=false;clearInterval(id)}
 },[group,agent])
 if(!rows.length)return null
 return <div className="linkedTasks" aria-label="我的关联任务">{rows.map(t=>
  <button key={t.id} onClick={()=>window.dispatchEvent(new CustomEvent('openTask',{detail:t.id}))}>
  <ClipboardList/><span>{t.title}</span><small>{names[t.status]}</small></button>
 )}</div>
}

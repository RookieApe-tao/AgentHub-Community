import {useState} from 'react'
import {CalendarDays,ChevronLeft,ChevronRight,Clock3} from 'lucide-react'
import type {Task} from './work'

export type Step={title:string,body:string,agent_id:string}
export type Preset=Step & {priority:string,steps:Step[],repeat_seconds:number,retries:number,reroute:boolean}
export type Template={id:string,name:string,draft:Preset}
export type Plan={workflow?:string,role?:string,criteria?:string,proposal_id?:string,confirmed_id?:string,fields?:string[],files?:string[],run_at?:number,repeat_seconds?:number,retries?:number,retried?:number,
 reroute?:boolean,depends_on?:string[],children?:string[],parent_id?:string,previous?:string,
 next_id?:string,archived?:boolean,stopped?:boolean,inputs?:{title:string,message:string,result?:object}[]}
const ended=['done','failed','cancelled']
export function duration(n:number){
 if(n<60)return n+' 秒'
 const minutes=Math.floor(n/60)
 return (minutes>=60?Math.floor(minutes/60)+' 时 ':'')+(minutes%60)+' 分 '+(n%60)+' 秒'
}
function day(t:Task){return new Date((t.plan.run_at||t.deadline||t.created_at)*1000)}
function dateKey(d:Date){return d.toDateString()}
function due(t:Task){return !!t.deadline&&t.deadline*1000<Date.now()&&!ended.includes(t.status)}
type Props={tasks:Task[],open:(id:string)=>void,name:(s:string)=>string,agent:(id:string)=>string}

export function Overview({tasks,open,name,agent,calendar}:Props&{calendar:boolean}){
 const [date,setDate]=useState(new Date())
 const year=date.getFullYear(),month=date.getMonth()
 const start=(new Date(year,month,1).getDay()+6)%7
 const days=Array.from({length:42},(_,i)=>new Date(year,month,1+i-start))
 const chosen=tasks.filter(t=>dateKey(day(t))===dateKey(date)).sort((a,b)=>+day(a)-+day(b))
 const complete=tasks.filter(t=>t.status==='done')
 const average=complete.length?duration(Math.round(complete.reduce((s,t)=>s+t.duration_seconds,0)/complete.length)):'—'
 const lanes=[
  {label:'计划中',statuses:['scheduled','waiting']},
  {label:'待领取',statuses:['pending']},
  {label:'执行中',statuses:['claimed','running']},
  {label:'需处理',statuses:['blocked','need_approval','failed']},
  {label:'已结束',statuses:['done','cancelled']}
 ]
 function card(t:Task){
  return <button className="planCard" key={t.id} onClick={()=>open(t.id)}>
   <small>{t.priority==='urgent'?'紧急 · ':''}{agent(t.agent_id)}</small>
   <strong>{t.title}</strong><small>{name(t.status)} · {day(t).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})}</small>
   {due(t)&&<span className="lateTag">已逾期</span>}
  </button>
 }
 return <div className="planning">
  <div className="planNumbers">
   <div><small>当前任务</small><strong>{tasks.length}</strong></div>
   <div><small>已逾期</small><strong>{tasks.filter(due).length}</strong></div>
   <div><small>完成任务平均执行耗时</small><strong>{average}</strong></div>
  </div>
  {calendar?<><div className="monthStrip">
   <button aria-label="上个月" onClick={()=>setDate(new Date(year,month-1,1))}><ChevronLeft/></button>
   <h2>{year} 年 {month+1} 月</h2>
   <button aria-label="下个月" onClick={()=>setDate(new Date(year,month+1,1))}><ChevronRight/></button>
   <button className="soft" onClick={()=>setDate(new Date())}>今天</button>
  </div>
  <div className="dayGrid">
   {Array.from('一二三四五六日').map(d=><small key={d}>{d}</small>)}
   {days.map(d=>{
    const items=tasks.filter(t=>dateKey(day(t))===dateKey(d))
    return <button key={dateKey(d)} className={d.getMonth()===month?'':'faded'} aria-pressed={dateKey(date)===dateKey(d)}
      onClick={()=>setDate(d)}>{d.getDate()}{items.length>0&&<b className={items.some(due)?'lateTag':''}>{items.length}</b>}</button>
   })}
  </div>
  <div className="workmeta"><CalendarDays/>{date.toLocaleDateString('zh-CN')} · {chosen.length} 项</div>
  {chosen.map(card)}<small>按本地时间显示。优先采用计划执行时间，其次为截止或创建时间。仅显示已生成的周期。</small></>:
  <div className="laneGrid">{lanes.map(l=>{
   const entries=tasks.filter(t=>l.statuses.includes(t.status))
   return <div key={l.label} className="taskLane"><h3>{l.label} <small>{entries.length}</small></h3>
    {entries.map(card)}{!entries.length&&<small>暂无任务</small>}</div>
  })}</div>}
 </div>
}

export function PlanInfo({task:t,tasks,open,name,agent}:Props&{task:Task}){
 const p=t.plan
 const links:[string,string[]][]=[['指挥官提案',p.proposal_id?[p.proposal_id]:[]],['确认后的任务',p.confirmed_id?[p.confirmed_id]:[]],['所属主任务',p.parent_id?[p.parent_id]:[]],['前置任务',p.depends_on||[]],['协作子任务',p.children||[]],
  ['上一周期',p.previous?[p.previous]:[]],['下一周期',p.next_id?[p.next_id]:[]]]
 return <div className="planInfo">
  <div className="workmeta"><Clock3/>累计执行 {duration(t.duration_seconds)} · 领取 {t.attempts} 次</div>
  {p.workflow&&<p>{{handoff:'指定交接',proposal:'指挥官提案',command:'确认分工',review:'相互评审',relay:'接力执行',compare:'并行比较'}[p.workflow]} · {p.role||agent(t.agent_id)}</p>}
  {p.criteria&&<p>评审标准　{p.criteria}</p>}
  {p.workflow==='handoff'&&<small>授权范围　{p.fields?.map(f=>f==='message'?'完成说明':'完整结果').join('、')} · {p.files?.length||0} 项附件</small>}
  {p.workflow==='proposal'&&!p.confirmed_id&&t.status==='done'&&<p>请在新建任务中选择“确认分工”，编辑提案后派发。</p>}
  {p.run_at&&<p>计划执行　{new Date(p.run_at*1000).toLocaleString('zh-CN')}</p>}
  {!!p.repeat_seconds&&<p>每 {p.repeat_seconds/60} 分钟重复 · {p.stopped?'本次结束后停止':p.next_id?'已生成下一周期':ended.includes(t.status)?'已停止':'成功后生成下一周期'}</p>}
  {!!p.retries&&<p>失败重试　{p.retried||0} / {p.retries}</p>}
  {p.reroute&&!t.attempts&&!ended.includes(t.status)&&<small>允许在负责人离线且尚未领取时自动重派一次</small>}
  {links.map(([label,ids])=>ids.length>0&&<div className="planLinks" key={label}><small>{label}</small>{ids.map(id=>{
   const row=tasks.find(r=>r.id===id)
   return row&&<button className="link" key={id} onClick={()=>open(id)}>{row.title} · {agent(row.agent_id)} · {name(row.status)} →</button>
  })}</div>)}
  {p.workflow==='compare'&&p.children?.map(id=>{
   const child=tasks.find(r=>r.id===id),answer=child?.history.find(e=>e.kind==='done'||e.kind==='failed')
   return child&&<section key={id}><strong>{agent(child.agent_id)} · {name(child.status)} · {duration(child.duration_seconds)}</strong>
    <p>{answer?.message}</p>{answer?.result&&<pre>{JSON.stringify(answer.result,null,2)}</pre>}</section>
  })}
  {p.workflow!=='compare'&&p.inputs?.map((v,i)=><details key={i}><summary>{v.title} · 交接结果</summary><p>{v.message}</p>{v.result&&<pre>{JSON.stringify(v.result,null,2)}</pre>}</details>)}
 </div>
}

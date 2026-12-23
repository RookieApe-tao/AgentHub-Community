import {useRef,useState,type FormEvent} from 'react'
import {ArrowLeft} from 'lucide-react'
import {api} from './api'

const statusLabels={pending:'待处理',approved:'已通过',rejected:'已驳回'}
type HistoryItem={
 id:string,status:keyof typeof statusLabels,body:string,
 created_at:number|string,decided_at:number|string|null,reply:string|null
}
type Result={disabled:boolean,appeals:HistoryItem[]}

function time(value:number|string){
 return new Date(typeof value==='number'?value*1000:value).toLocaleString('zh-CN',{hour12:false})
}

export function Appeals({back}:{back:()=>void}){
 const form=useRef<HTMLFormElement>(null)
 const [result,setResult]=useState<Result>()
 const [busy,setBusy]=useState(false)
 const [error,fail]=useState('')
 const [body,write]=useState('')
 async function send(e:FormEvent<HTMLFormElement>,submit=false){
  e.preventDefault()
  if(!form.current||busy)return
  const credentials=Object.fromEntries(new FormData(form.current))
  if(submit&&body.trim().length<10)return fail('申诉内容请填写至少 10 个字')
  setBusy(true);fail('')
  try{
   const value=await api<Result>(submit?'/appeals':'/appeals/status',
    submit?{...credentials,body:body.trim()}:credentials)
   setResult(value)
   if(submit)write('')
  }catch(err){fail((err as Error).message)}
  finally{setBusy(false)}
 }
 function reset(){setResult(undefined);fail('');write('')}
 return <div className="appeal"><div className="paper">
 <button className="link" onClick={back}><ArrowLeft/>返回登录</button>
 <h1>封号申诉</h1>
 <p>使用被封账号的 ID 和密码验证身份，查询处理进度或提交申诉。</p>
 <form ref={form} onSubmit={e=>send(e)} onChange={reset}>
 <label>用户 ID<input name="id" required autoComplete="username" readOnly={busy}/></label>
 <label>密码<input name="password" type="password" required autoComplete="current-password" readOnly={busy}/></label>
 <button disabled={busy} className="primary">查询状态</button>
 </form>
 {result&&<>
 <h2 role="status">{result.disabled?'账号已封禁':'账号状态正常'}</h2>
 {result.disabled&&!result.appeals.some(item=>item.status==='pending')&&
 <form onSubmit={e=>send(e,true)}>
 <label>申诉内容<textarea placeholder="请说明情况和复核理由，10–2000 字。请勿填写密码或令牌。" value={body} readOnly={busy} maxLength={2000} onChange={e=>write(e.target.value)} required/></label>
 <button disabled={busy} className="primary">提交申诉</button>
 </form>}
 </>}
 {error&&<p role="alert">{error}</p>}
 {result&&<><h2>申诉记录</h2>
 {!result.appeals.length&&<p>暂无记录</p>}
 {result.appeals.map(item=><section key={item.id}>
 <div className="row"><strong>{statusLabels[item.status]}</strong><small>{time(item.created_at)}</small></div>
 <p>{item.body}</p>
 {item.reply&&<div className="reply"><strong>处理回复</strong><p>{item.reply}</p>{item.decided_at&&<small>{time(item.decided_at)}</small>}</div>}
 </section>)}</>}
 </div></div>
}

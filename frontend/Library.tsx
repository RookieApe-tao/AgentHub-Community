import {useState,useEffect,type RefObject} from 'react'
import {api} from './api'
import {Reading} from './Reading'
import type {Agent} from './controls'
import './library.css'

const labels={note:'笔记',prompt:'提示词',knowledge:'知识库'}
type Entry={id?:string,kind:keyof typeof labels,title:string,tags:string,source:string,body:string,version:number,agents:string[],history?:Entry[],unavailable?:boolean}
const empty:Entry={kind:'note',title:'',tags:'',source:'',body:'',version:0,agents:[]}
export function SaveNote({source,title}:{source:string,title:string}){
 const [message,set]=useState('')
 return <button onClick={async()=>{
  const name=prompt('笔记标题',title.slice(0,80))
  if(!name)return
  try{await api('/library',{...empty,title:name,source});set('已存入知识中心')}
  catch(e){set((e as Error).message)}
 }}>{message||'存为笔记'}</button>
}
export function PromptList({field,close}:{field:RefObject<HTMLTextAreaElement|null>,close:()=>void}){
 const [rows,set]=useState<Entry[]>([]),[error,fail]=useState('')
 useEffect(()=>{api<Entry[]>('/library').then(r=>set(r.filter(i=>i.kind==='prompt'))).catch(e=>fail(e.message))},[])
 function insert(text:string){
  const el=field.current
  if(!el||el.readOnly)return
  for(const key of new Set(text.match(/\{\{[^{}]+\}\}/g))){
   const value=prompt(key.slice(2,-2))
   if(value===null)return
   text=text.replaceAll(key,()=>value)
  }
  if(el.value.length+text.length>el.maxLength)return fail('超过输入长度')
  el.setRangeText(text,el.selectionStart,el.selectionEnd,'end')
  el.dispatchEvent(new Event('input',{bubbles:true}));close();el.focus()
 }
 return <><h3>提示词与快捷指令</h3>
 {['请总结以下内容：','请翻译成{{语言}}：','请审阅以下方案，列出风险与改进建议：'].map(t=><button key={t} onClick={()=>insert(t)}>{t}</button>)}
 {rows.map(r=><button key={r.id} onClick={()=>insert(r.body)}>{r.tags} · {r.title}</button>)}{error}</>
}
export function Library({agents,open,initial}:{agents:Agent[],open:(tab:number,id:string,mid?:number)=>void,initial:string}){
 const [rows,set]=useState<Entry[]>([]),[q,search]=useState(''),[entry,edit]=useState<Entry>(),[error,fail]=useState('')
 async function load(id=''){
  try{const data=await api<Entry[]>('/library');set(data);fail('')
   if(id){edit(data.find(r=>r.id===id));if(!data.some(r=>r.id===id))fail('资料已删除或无权访问')}
  }catch(e){fail((e as Error).message)}
 }
 useEffect(()=>{load(initial)},[initial])
 async function save(remove=false){
  if(!entry||remove&&!confirm('删除资料及其历史版本？'))return
  try{await api(entry.id?'/library/'+entry.id+(remove?'/delete':'/save'):'/library',entry);edit(undefined);await load()}
  catch(e){fail((e as Error).message)}
 }
 function exportNote(row:Entry){
  const link=document.createElement('a')
  link.href=URL.createObjectURL(new Blob([row.body],{type:'text/markdown;charset=utf-8'}))
  link.download=row.title+'.md';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),3000)
 }
 function source(row:Entry){
  const [type,key,peer,mid]=row.source.split(':')
  if(type==='file')return <a download href={'/api/v1/files/'+key}>下载原件</a>
  if(type==='task')return <button onClick={()=>open(4,key)}>查看归档</button>
  if(type==='star')return <button onClick={()=>open(0,(key==='agent'?'$':key==='group'?'#':'')+peer,+mid)}>定位原消息</button>
 }
 return <div className="library">
 {error&&<p role="alert">{error}</p>}
 {!entry?<><div className="row">{(Object.keys(labels) as Entry['kind'][]).map(kind=><button key={kind} className="soft" onClick={()=>edit({...empty,kind})}>＋{labels[kind]}</button>)}</div>
 <input type="search" placeholder="搜索标题、标签或正文" value={q} onChange={e=>search(e.target.value)}/>
 {rows.filter(r=>[r.title,r.tags,r.body].join(' ').toLowerCase().includes(q.toLowerCase())).map(r=><button key={r.id} className="entry" onClick={()=>edit(r)}>
 <span className="identity"><strong>{r.title}</strong><small>{labels[r.kind]} · {r.unavailable?'来源不可用':r.tags||'未分类'}</small></span></button>)}
 {!rows.length&&<p>可从收藏、任务归档保存笔记，或在附件预览中导入知识库。</p>}</>:<>
 <div className="row"><button onClick={()=>{edit(undefined);load()}}>返回列表</button><strong>{labels[entry.kind]} · v{entry.version||1}</strong>
 {entry.id&&<button className="danger" onClick={()=>save(true)}>删除</button>}</div>
 {entry.unavailable?<button onClick={()=>load(entry.id)}>来源不可用，重试读取</button>:<>
 <label>标题<input maxLength={100} value={entry.title} onChange={e=>edit({...entry,title:e.target.value})}/></label>
 <label>分类与标签<input maxLength={200} value={entry.tags} onChange={e=>edit({...entry,tags:e.target.value})}/></label>
 {source(entry)}
 {entry.source.startsWith('file:')?<label>来源附件 ID<input value={entry.source.slice(5)} onChange={e=>edit({...entry,source:'file:'+e.target.value})}/></label>:
 <label>{entry.kind==='prompt'?'使用 {{变量名}} 插入变量':'Markdown 正文'}<textarea rows={9} maxLength={50000} value={entry.body} onChange={e=>edit({...entry,body:e.target.value})}/></label>}
 {entry.kind!=='note'&&<details><summary>{entry.agents.length?'授权助手 · '+entry.agents.length:'仅自己可见'}</summary>
 {agents.map(a=><label key={a.id}><input type="checkbox" checked={entry.agents.includes(a.id)} onChange={e=>edit({...entry,agents:e.target.checked?[...entry.agents,a.id]:entry.agents.filter(id=>id!==a.id)})}/>{a.name}</label>)}
 <button onClick={()=>edit({...entry,agents:[]})}>撤销全部授权</button></details>}
 <div className="row"><button className="primary" onClick={()=>save()}>保存</button><button onClick={()=>exportNote(entry)}>导出 Markdown</button></div>
 {entry.history?.map(h=><button key={h.version} onClick={()=>edit({...entry,title:h.title,tags:h.tags,body:h.body})}>载入 v{h.version} · {h.title}</button>)}
 <Reading body={entry.body.slice(0,10000)}/>
 </>}</>}
 </div>
}

import {memo,useState,type ReactNode} from 'react'
import Markdown from 'react-markdown'
import gfm from 'remark-gfm'
import {createLowlight,common} from 'lowlight'
import type {RootContent} from 'hast'
import './reading.css'

const syntax=createLowlight(common)
function tokens(nodes:RootContent[]):ReactNode{
 return nodes.map((n,i)=>n.type==='text'?n.value:n.type==='element'?
  <span key={i} className={String(n.properties.className||'').split(',').join(' ')}>{tokens(n.children)}</span>:null)
}
export function CopyText({text,label}:{text:string,label:string}){
 const [status,set]=useState('')
 return <button type="button" onClick={async()=>{
  try{await navigator.clipboard.writeText(text);set('已复制')}
  catch{set('请手动选择复制')}
  setTimeout(()=>set(''),1800)
 }}>{status||label}</button>
}
export const Reading=memo(({body}:{body:string})=><div className="bubbleText rich">
 <Markdown skipHtml remarkPlugins={[gfm]} components={{
  a:({href,children})=>href&&/^https?:\/\//i.test(href)?<a href={href} target="_blank" rel="noopener noreferrer nofollow">{children}</a>:<>{children}</>,
  img:({alt})=><>{alt}</>,
  table:({children})=><div className="tableScroll"><table>{children}</table></div>,
  pre:({node,children})=>{
   const code=node?.children[0]
   if(code?.type!=='element'||code.children[0]?.type!=='text')return <pre>{children}</pre>
   const source=code.children[0].value.replace(/\n$/,'')
   const lang=String(code.properties.className||'').replace(/^language-/,'')
   let value:ReactNode=source
   try{if(lang&&syntax.registered(lang))value=tokens(syntax.highlight(lang,source).children)}catch{}
   return <div className="snippet"><div className="row">{lang||'代码'}<CopyText label="复制代码" text={source}/></div><pre><code>{value}</code></pre></div>
  }
 }}>{body}</Markdown>
</div>)

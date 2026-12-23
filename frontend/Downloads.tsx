import {useEffect,useState} from 'react'
import {ArrowLeft,Download,Monitor,Smartphone,FileCheck2} from 'lucide-react'

export function Downloads({name}:{name:string}){
 const [ready,setReady]=useState(false)
 useEffect(()=>{
  const controller=new AbortController()
  fetch('/downloads/SHA256SUMS.txt',{signal:controller.signal,cache:'no-store'})
   .then(r=>r.ok?r.text():'')
   .then(text=>setReady(['AgentHub-0.1.5.apk','AgentHub-0.1.1.0-x64.exe'].every(file=>
    text.split(/\r?\n/).some(line=>/^[a-f0-9]{64}  /i.test(line)&&line.slice(66)===file))))
   .catch(()=>{})
  return ()=>controller.abort()
 },[])
 return <main className="downloads">
  <div className="downloadNav"><strong>{name}</strong><a href="/"><ArrowLeft/>返回首页</a></div>
  <section>
   <h1>下载客户端</h1>
   <a href="/about/#source">许可与源码</a>
   <p>用同一个账号登录手机和电脑，继续你的会话和任务。</p>
   {!ready?<p role="status">本站暂未提供安装包，可直接使用网页版。</p>:<>
   <div className="packageRow">
    <Smartphone aria-hidden="true"/>
    <div><h2>Android</h2><small>0.1.5 · Android 8.0 及以上 · 24.5 KB</small></div>
    <a className="primary" download href="/downloads/AgentHub-0.1.5.apk"><Download/>下载 APK</a>
   </div>
   <div className="packageRow">
    <Monitor aria-hidden="true"/>
    <div><h2>Windows</h2><small>0.1.1.0 · x64 · 49.7 MB</small></div>
    <a className="primary" download href="/downloads/AgentHub-0.1.1.0-x64.exe"><Download/>下载 EXE</a>
    <p>需要 Microsoft Edge WebView2 运行时。此 EXE 未进行数字签名，Windows 可能提示发布者未知。</p>
   </div>
   <a className="checksums" download href="/downloads/SHA256SUMS.txt"><FileCheck2/>下载 SHA-256 校验文件</a>
   </>}
  </section>
 </main>
}

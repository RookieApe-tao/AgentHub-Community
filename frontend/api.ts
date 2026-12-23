export type User = { id: string; name: string }
export type Relation = { signature?:string; user: User; status: 'friend'|'incoming'|'outgoing'; note: string }
export type Message = { thread_id?:string; id: number; sender: string; body: string; created_at: string }
export type Action = 'request'|'accept'|'reject'|'withdraw'

let workspace=''
export function bindWorkspace(id:string){workspace=id}
export async function api<T>(path:string, body?:unknown, owner?:string):Promise<T> {
  owner=owner||workspace
  const res = await fetch('/api/v1'+path, {
    cache:'no-store',
    headers:owner?{'X-Workspace':owner}:{},
    ...(body === undefined ? {} : {
      method:'POST', headers:{...(owner?{'X-Workspace':owner}:{}),'Content-Type':'application/json'}, body: JSON.stringify(body)
    })
  }).catch(()=>{throw new Error('网络连接失败，请稍后重试')})
  const data = await res.json().catch(()=>null)
  if(!res.ok) {
    if(res.status===503&&res.headers.get('X-AgentHub-Maintenance')==='1')window.dispatchEvent(new Event('maintenance'))
    if(res.status===401 && path!=='/login' && path!=='/password') window.dispatchEvent(new Event('sessionExpired'))
    if(path==='/login' && res.status===401) throw new Error('账号或密码错误')
    throw new Error(typeof data?.detail==='string'?data.detail:
      res.status===422?'请检查输入内容':'服务暂时不可用，请稍后重试')
  }
  return data
}

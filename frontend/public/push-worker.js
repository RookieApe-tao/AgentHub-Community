self.addEventListener('push',event=>{
 event.waitUntil(self.registration.showNotification('AgentHub',{
  body:'有新的消息或待处理事项，打开工作台查看。',tag:'agenthub-update'
 }))
})
self.addEventListener('notificationclick',event=>{
 event.notification.close()
 event.waitUntil(self.clients.matchAll({type:'window',includeUncontrolled:true}).then(windows=>{
  const page=windows.find(w=>new URL(w.url).origin===self.location.origin)
  return page?page.focus():self.clients.openWindow('/')
 }))
})

const answers = document.querySelector('#answers')
const choices = document.querySelectorAll('[data-id]')
const both = document.querySelector('#both')
const replies = [
  ['小禾', '文档', '飞书里的上线计划有两项要求：更新帮助页，完成移动端真机验收。'],
  ['小蓝', '待办', '钉钉待办里，帮助页已更新。还差移动端真机验收，截止时间是周四下午。']
]
function show(ids) {
  answers.replaceChildren()
  for (const id of ids) {
    const [name, role, text] = replies[id]
    const row = document.createElement('div')
    row.className = 'reply bot' + id
    row.innerHTML = '<i aria-hidden="true"></i><div><b>' + name + ' · ' + role + '</b><div>' + text + '</div></div>'
    answers.append(row)
  }
  choices.forEach((button, id) => button.setAttribute('aria-pressed', ids.includes(id)))
  both.setAttribute('aria-pressed', ids.length === 2)
}
choices.forEach((button, id) => button.onclick = () => show([id]))
both.onclick = () => show([0, 1])
show([0, 1])

const sourceZip = document.querySelector('#sourceZip')
fetch(sourceZip.href, { method: 'HEAD', cache: 'no-store' })
  .then(response => {
    // Missing files on SPA hosts may return index.html with status 200.
    if (response.ok && /^application\/(zip|x-zip-compressed|octet-stream)\b/i.test(response.headers.get('content-type') || '')) {
      sourceZip.hidden = false
      document.querySelector('#sourceStatus').hidden = true
    }
  }).catch(() => {})

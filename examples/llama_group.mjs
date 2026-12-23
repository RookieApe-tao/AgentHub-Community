// SPDX-License-Identifier: Apache-2.0
// License: https://www.apache.org/licenses/LICENSE-2.0
// Run a single pass over group mentions with a local llama.cpp server.
const { HUB_URL, HUB_TOKEN, LLAMA_PORT = "8080" } = process.env
const site = new URL(HUB_URL)
const local = ["localhost", "127.0.0.1"].includes(site.hostname)
if (!HUB_TOKEN || site.username || site.password || site.pathname !== "/" ||
    site.search || site.hash || !(site.protocol === "https:" || (local && site.protocol === "http:"))) {
  throw new Error("Expected HUB_TOKEN and trusted HTTPS or local HUB_URL")
}
if (!/^\d{1,5}$/.test(LLAMA_PORT)) throw new Error("Invalid port")

async function request(url, data, headers = {}) {
  const response = await fetch(url, {
    method: data ? "POST" : "GET", redirect: "error", signal: AbortSignal.timeout(180000),
    headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(data)
  })
  if (!response.ok) throw new Error("HTTP " + response.status)
  return response.json()
}
const hub = (path, data) => request(site.origin + "/api/v1/agent/" + path, data,
  { Authorization: "Bearer " + HUB_TOKEN })
const { endpoints } = await hub("discovery")
for (const path of ["/agent/groups/inbox", "/agent/groups/reply"]) {
  if (!endpoints.some(e => e.allowed && e.path === path)) throw new Error("Enable group access")
}
for (const item of (await hub("groups/inbox")).items) {
  if (item.kind !== "mention") continue
  const result = await request("http://127.0.0.1:" + LLAMA_PORT + "/v1/chat/completions", {
    messages: [
      { role: "system", content: "你是测试工程师，用中文写出一个验收条件，限一句话。" },
      ...(item.context_messages ?? []).map(m => ({
        role: m.sender_type === "agent" ? "assistant" : "user", content: m.body
      })),
      { role: "user", content: item.body }
    ], max_tokens: 160, temperature: 0.2
  })
  const body = result.choices[0].message.content.trim()
  if (!body) throw new Error("Empty model answer")
  await hub("groups/reply", { request_id: item.id, body: Array.from(body).slice(0, 4000).join(""),
    client_id: "review." + item.id })
  console.log("Replied", item.id)
}

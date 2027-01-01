// 与 Python 侧 app/web/bridge.py 配套的薄封装。
// 三种宿主、同一份契约：
//   1. Playwright 壳 / Electron 壳：window.$py(method, payload)（CDP / IPC 直通）
//   2. Web 模式（Docker / 服务器）：没有 $py —— 走 HTTP POST /api/<method>，
//      事件走 SSE GET /api/events（webserver.py）
// 页面 -> Python：返回值已 JSON 化；Python -> 页面：window.__pyOn(event, data)。
//
// 注意：宿主先加载页面、再暴露桥（暴露在导航前的桥会变成坏的函数），
// 所以页面在桥就绪之前发起的调用要排队，等就绪后统一放行。

const handlers = new Map()
const pending = []

// 注册在 window 上：主循环用 page.evaluate 调用它推事件（Web 模式由 sse.js 等价触发）
window.__pyOn = (event, data) => {
  const handler = handlers.get(event)
  if (handler) handler(data)
}

// 桥两端传的都是 JSON 值。但 Electron 壳的 IPC / contextBridge 走「结构化克隆」，
// 而 Vue 3 的响应式状态是 Proxy —— 直接把 state.config 传过去会抛
// "an object could not be cloned"，保存配置因此从来没成功过。
// 统一在出口处做一次 JSON 归一化：Proxy 会被拆成普通对象，
// 顺带也保证传给后端的确实是可序列化的纯数据。
function plain(value) {
  if (value === undefined || value === null) return null
  try {
    return JSON.parse(JSON.stringify(value))
  } catch (exc) {
    throw new Error(`参数无法序列化：${exc.message}`)
  }
}

function callNow(method, payload) {
  return window.$py(method, plain(payload)).then((res) => {
    if (res && typeof res === 'object' && 'error' in res) {
      const err = new Error(String(res.error))
      err.pyError = true
      throw err
    }
    return res
  })
}

// Web 模式：HTTP 桥。返回契约与 callNow 完全一致（错误也走 {error} → reject）。
async function callHttp(method, payload) {
  let res
  try {
    res = await fetch(`/api/${encodeURIComponent(method)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(plain(payload)),
    })
  } catch (exc) {
    throw new Error(`后端不可达：${exc.message}`)
  }
  const data = await res.json().catch(() => null)
  if (!res.ok || (data && typeof data === 'object' && 'error' in data)) {
    const err = new Error(String((data && data.error) || `HTTP ${res.status}`))
    err.pyError = true
    throw err
  }
  return data
}

// Web 模式探测：页面既不是 file:// 也没有 $py → 走 HTTP 桥。
// 只判定一次，结果缓存（file:// 下 fetch /api 必然失败，不会误判）。
const isWebMode =
  typeof window.$py !== 'function' && window.location.protocol.startsWith('http')

export function py(method, payload) {
  // 用 Promise.resolve().then 包一层：归一化失败时报错要变成 reject，
  // 不能同步抛出（调用方都是 await py(...) 的 try/catch）
  if (typeof window.$py === 'function') return Promise.resolve().then(() => callNow(method, payload))
  if (isWebMode) return Promise.resolve().then(() => callHttp(method, payload))
  return new Promise((resolve, reject) => {
    pending.push({ method, payload, resolve, reject })
  })
}

function flushPending() {
  if (typeof window.$py !== 'function') return
  if (!pending.length) return
  const snapshot = pending.splice(0)
  for (const item of snapshot) {
    // 同样：某一条参数序列化不了只 reject 它自己，别把后面排队的调用一起带崩
    Promise.resolve().then(() => callNow(item.method, item.payload)).then(item.resolve, item.reject)
  }
}

setInterval(flushPending, 120)

export function on(event, handler) {
  handlers.set(event, handler)
  return () => handlers.delete(event)
}

// Web 模式：订阅 SSE 事件流，把推送转交给 __pyOn 同一入口。
// 桌面模式（有 $py / file://）不做任何事。
if (isWebMode) {
  const es = new EventSource('/api/events')
  const forward = (event) => (e) => {
    let data = null
    try { data = JSON.parse(e.data) } catch { /* 空/坏 payload 忽略 */ }
    window.__pyOn(event, data)
  }
  // 已知事件显式监听 + 兜底监听任意事件（bridge 事件名固定，够用）
  for (const name of ['ready', 'run_now', 'browser_event', 'notify']) {
    es.addEventListener(name, forward(name))
  }
}

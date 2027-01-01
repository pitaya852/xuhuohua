// 回归测试：桥的出口必须把 Vue 响应式对象归一化成纯数据。
//
// 起因：Electron 壳的 IPC / contextBridge 用「结构化克隆」传参，Proxy 传不过去，
// 用户看到的是 "an object could not be cloned"，实际后果是保存配置从来没成功过、
// .env 一直是空的、界面上加的账号一刷新就没了。
// 这里用 Node 的 structuredClone 原样复现那条边界，验证 src/api.js 的修复。
//
//   运行：npm run test:bridge（在 app/web/ui 目录下）
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'

let flush = null
globalThis.setInterval = (fn) => { flush = fn; return 0 }
globalThis.clearInterval = () => {}

const calls = []
const bridge = async (method, payload) => {
  calls.push(method)
  structuredClone(payload) // 模拟 Electron：传 Proxy 会在这里抛 DataCloneError
  return { echo: payload }
}

globalThis.window = { $py: bridge }

const api = await import(new URL('../src/api.js', import.meta.url).href)

// 一个 Vue 3 响应式状态的样子：读起来是普通对象，本体是 Proxy
const reactiveConfig = new Proxy({ accounts: [{ username: '账号1', targets: ['好友A'] }] }, {})

// 1) 裸 Proxy 过不了克隆边界 —— 这就是用户报的错
await assert.rejects(
  window.$py('save_config', reactiveConfig),
  (err) => err.name === 'DataCloneError',
  'Proxy 应该被 structuredClone 拒绝'
)

// 2) 走 py() 就正常：参数在出口被归一化成纯数据
const res = await api.py('save_config', { config: reactiveConfig, proxy: { enabled: false } })
assert.deepEqual(
  res.echo,
  { config: { accounts: [{ username: '账号1', targets: ['好友A'] }] }, proxy: { enabled: false } },
  '归一化后要保住数据内容'
)

// 3) 桥还没就绪时排队的调用，放行后同样要归一化
delete window.$py
const queued = api.py('notify_test', { notification: reactiveConfig })
window.$py = bridge
flush()
const queuedRes = await queued
assert.deepEqual(queuedRes.echo, { notification: { accounts: [{ username: '账号1', targets: ['好友A'] }] } })

// 4) 无参调用统一成 null，别把 undefined 传过桥
await api.py('get_config')
assert.equal(calls.at(-1), 'get_config')
assert.equal(await api.py('ping', undefined).then((r) => r.echo), null)

console.log('bridge payload 归一化测试通过')

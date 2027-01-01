// 只暴露一个 $py：页面侧 api.js 的契约本来就是「window.$py(method, payload) 返回
// Promise」，与 Playwright 的 expose_function 完全同形，所以网页代码一行都不用改。
// 反方向（Python 主动推事件）由主进程 executeJavaScript 调 window.__pyOn，
// 和 host.py 的 page.evaluate 是同一个套路。
const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('$py', (method, payload) =>
  ipcRenderer.invoke('py-call', method, payload === undefined ? null : payload)
)

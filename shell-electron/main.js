// 抖音火花桌面壳（macOS / Windows 通用）。
//
// 存在的理由只有一件事：Chromium 的 --app 窗口拿不到真正的无边框标题栏
// （Window Controls Overlay 只对「已安装的 PWA」生效，而这个 Chromium build
// 没有命令行安装应用的入口），于是深色系统下永远是「深灰标题栏压着浅色页面」。
// 只有原生窗口才做得到沉浸：mac 用 hiddenInset 把红绿灯压在界面上，Windows 用
// titleBarOverlay 把最小化/最大化/关闭悬浮在内容右上角。
// 界面还是同一份 dist/index.html，后端还是同一套 Python 桥，只是传输换成
// spawn `python -m app.web.stdio_host` 走 stdin/stdout 的行协议（见该文件文档）。
const { app, BrowserWindow, Menu, ipcMain, dialog, nativeTheme, screen } = require('electron')
const { spawn } = require('child_process')
const readline = require('readline')
const fs = require('fs')
const path = require('path')
const P = require('./paths')

// 项目根：环境变量 → project.json → 从 exe / 本文件往上找。
// Windows 是便携包，用户会把整个文件夹挪位置，所以不能只认写死的绝对路径。
const PROJECT = P.resolveProject({
  envRoot: process.env.DOUYIN_SPARK_ROOT,
  configFile: path.join(__dirname, 'project.json'),
  baseDirs: [path.dirname(process.execPath), __dirname],
})
const UI_FILE = PROJECT && path.join(PROJECT, 'app', 'web', 'dist', 'index.html')
// 与 Playwright 壳（app/web/window.py）共用同一份窗口记忆，换壳不丢位置
const STATE_FILE = PROJECT && path.join(PROJECT, 'app', 'window.json')
const PYTHON = PROJECT && P.pythonBinary(PROJECT)
const BROWSER = PROJECT && P.browserBinary(PROJECT)

let win = null
let py = null
let stopping = false
let seq = 0
const pending = new Map()

function readBounds() {
  try {
    return JSON.parse(fs.readFileSync(STATE_FILE, 'utf8')) || {}
  } catch {
    return {}
  }
}

function saveBounds() {
  if (!win || win.isDestroyed() || win.isMinimized()) return
  // 最大化/全屏时 getBounds 返回的是整个屏幕的矩形，不能存成「用户的窗口大小」，
  // 否则下次启动窗口会大得离谱。这里按真实状态存，还原时再走 setBounds 恢复。
  if (win.isFullScreen()) {
    writeState({ maximized: false, fullscreen: true })
    return
  }
  if (win.isMaximized()) {
    writeState({ maximized: true, fullscreen: false })
    return
  }
  const b = win.getBounds()
  writeState({ left: b.x, top: b.y, width: b.width, height: b.height, maximized: false, fullscreen: false })
}

function writeState(state) {
  try {
    fs.writeFileSync(STATE_FILE, JSON.stringify(state, null, 2))
  } catch {
    /* 记不上就算了 */
  }
}

// 恢复上次的窗口状态；再把窗口钳回可视屏幕（屏幕插拔 / 分辨率变了之后，
// 记忆的 x/y 可能把标题栏整个推出屏幕外 —— 没有边框可拖，窗口就永远找不回来了）。
function restoreWindow() {
  const saved = readBounds()
  if (saved.fullscreen) {
    win.setFullScreen(true)
    return
  }
  if (saved.maximized) {
    win.maximize()
    return
  }
  if (Number.isFinite(saved.left) && Number.isFinite(saved.top)) {
    const area = displayAreaFor(saved)
    if (area) {
      // 每次最多推出 80px，保证标题栏（以及安全区里的窗控）始终留在屏内可抓
      const x = Math.min(Math.max(saved.left, area.x - 80), area.x + area.width - 80)
      const y = Math.min(Math.max(saved.top, area.y), area.y + area.height - 80)
      if (x !== saved.left || y !== saved.top) win.setPosition(x, y)
    }
  }
}

function displayAreaFor(saved) {
  try {
    let display = screen.getDisplayMatching({
      x: saved.left || 0, y: saved.top || 0, width: saved.width || 800, height: saved.height || 600,
    })
    if (display.workArea.width < 300 || display.workArea.height < 200) {
      display = screen.getPrimaryDisplay()
    }
    return display.workArea
  } catch {
    return null
  }
}

// 红绿灯（三大金刚键）压在左上角侧栏上：这块安全区交给页面自己让位。
// 实测高度是 32pt；给 34 留点呼吸感。浏览器直接跑 python main.py app 时
// 这个变量不存在，布局自动退回 0 —— 代码里所有用到它的地方都带 fallback。
function trafficSafeHeight() {
  const zoom = Math.min(Math.max(win && win.webContents ? win.webContents.getZoomFactor() : 1, 1), 2)
  return Math.round(34 * zoom)
}

// 无边框之后「哪里能拖着走」必须由页面声明：顶栏和侧栏空白可拖，按钮不能吞点击。
// 另外系统窗控压在界面上，得让出它那一块：mac 是左上角红绿灯（压在侧栏顶部，
// 高度见 trafficSafeHeight()），Windows 是右上角三个按钮（会盖住「运行」）。
// 这段只属于桌面壳，注入而不写进网页构建产物 —— 浏览器跑 python main.py app 时
// 变量不存在，布局自动退回 0。
const DRAG_CSS = `
  .app-header, .app-aside { -webkit-app-region: drag; }
  .app-header button, .app-header .page-title, .run-split,
  .sidebar-content button, .nav-item { -webkit-app-region: no-drag; }
`

function shellCss() {
  if (P.IS_WIN) {
    // Windows 悬浮窗控固定 40px 高、宽约 138px，右侧再留 12px 呼吸感
    return `${DRAG_CSS}
      :root { --traffic-safe-w: 150px; --traffic-safe-h: 40px; }
      .app-header { padding-right: var(--traffic-safe-w); }
    `
  }
  return `${DRAG_CSS}`
}

// mac 红绿灯让位走 JS 注入（高度随缩放算，CSS 变量写死做不到）；
// Windows 那份是常量，直接进上面 shellCss()。
function safeAreaCss() {
  if (P.IS_WIN) return ''
  return `:root { --traffic-safe-h: ${trafficSafeHeight()}px; }`
}

// Windows 悬浮窗控的配色要跟系统深浅色一致
function overlayOptions() {
  const dark = nativeTheme.shouldUseDarkColors
  return {
    color: dark ? '#2a2a2e' : '#ffffff',
    symbolColor: dark ? '#f5f5f7' : '#1d1d1f',
    height: 40,
  }
}

function startPython() {
  py = spawn(PYTHON, ['-m', 'app.web.stdio_host'], {
    cwd: PROJECT,
    env: {
      ...process.env,
      PYTHONUNBUFFERED: '1',
      CLOAKBROWSER_BINARY_PATH: BROWSER,
      CLOAKBROWSER_AUTO_UPDATE: 'false',
    },
  })

  const lines = readline.createInterface({ input: py.stdout })
  lines.on('line', (line) => {
    line = line.trim()
    if (!line) return
    let msg
    try {
      msg = JSON.parse(line)
    } catch {
      return
    }
    if (msg.id !== undefined) {
      const call = pending.get(msg.id)
      if (call) {
        pending.delete(msg.id)
        call.resolve(msg.response)
      }
      return
    }
    if (msg.event && win && !win.isDestroyed()) {
      // 与 host.py 的 page.evaluate 同一手法：直接调页面里 api.js 注册的 __pyOn，
      // 这样事件推送不需要在隔离世界里再搭一座桥。
      win.webContents
        .executeJavaScript(
          `window.__pyOn && window.__pyOn(${JSON.stringify(msg.event)}, ` +
            `${JSON.stringify(msg.data ?? null)})`
        )
        .catch(() => {})
    }
  })

  py.stderr.on('data', (chunk) => process.stderr.write(`[后端] ${chunk}`))

  py.on('exit', (code) => {
    // 后端没了，等回包的调用必须报错收尾，否则界面会永远转圈（「保存中…」卡死）
    for (const [, call] of pending) call.reject(new Error('后端进程已退出'))
    pending.clear()
    // 关窗/强退时子进程是被信号带走的（code 为 null），不该弹框吓人；
    // 只有后端真的自己报错退出才值得打扰用户。
    if (stopping || code === null) return
    stopping = true
    dialog.showErrorBox(
      '抖音火花',
      `后端进程意外退出（退出码 ${code}）。可以重新打开应用；\n日志在 ${path.join(PROJECT, 'logs', 'app.log')}`
    )
    app.quit()
  })
}

function callPython(method, payload) {
  return new Promise((resolve, reject) => {
    if (!py || py.killed) {
      reject(new Error('后端未运行'))
      return
    }
    const id = ++seq
    pending.set(id, { resolve, reject })
    py.stdin.write(JSON.stringify({ id, method, payload: payload ?? null }) + '\n')
  })
}

function createWindow() {
  const saved = readBounds()
  const dark = nativeTheme.shouldUseDarkColors
  win = new BrowserWindow({
    width: Math.max(620, saved.width || 940),
    height: Math.max(480, saved.height || 640),
    x: Number.isFinite(saved.left) ? saved.left : undefined,
    y: Number.isFinite(saved.top) ? saved.top : undefined,
    minWidth: 620, // 侧栏常驻，再窄下去内容区就没法看了
    minHeight: 450,
    show: false,
    title: '抖音火花',
    // 背景色跟着系统外观，免得启动瞬间闪一下另一种颜色
    backgroundColor: dark ? '#1c1c1e' : '#ffffff',
    ...(P.IS_WIN
      ? { titleBarStyle: 'hidden', titleBarOverlay: overlayOptions(), autoHideMenuBar: true }
      : { titleBarStyle: 'hiddenInset', trafficLightPosition: { x: 18, y: 16 } }),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })

  win.loadFile(UI_FILE)
  win.once('ready-to-show', () => win.show())
  // insertCSS 在 webContents 上，不在 BrowserWindow 上
  win.webContents.on('did-finish-load', () => {
    try {
      win.webContents.insertCSS(shellCss()).catch(() => {})
    } catch {
      /* 注入失败只是不能拖窗口，不该带走整个应用 */
    }
    // 红绿灯安全区单独注入：窗口尺寸变化（含最大化还原）后要重算
    injectSafeArea()
  })
  // 窗口尺寸变化时重算并重注入安全区变量；防抖 200ms 避免拖拽时狂刷
  let safeTimer = null
  const scheduleSafeArea = () => {
    if (safeTimer) clearTimeout(safeTimer)
    safeTimer = setTimeout(() => {
      safeTimer = null
      injectSafeArea()
    }, 200)
  }
  win.on('maximize', scheduleSafeArea)
  win.on('unmaximize', scheduleSafeArea)
  win.on('enter-full-screen', scheduleSafeArea)
  win.on('leave-full-screen', scheduleSafeArea)
  win.webContents.on('zoom-changed', scheduleSafeArea)
  // 退出全屏回到普通窗口时，保存的边界还是全屏前的旧值，强制按当前状态记账
  win.on('leave-full-screen', () => setTimeout(saveBounds, 120))

  function injectSafeArea() {
    if (!win || win.isDestroyed()) return
    try {
      win.webContents.insertCSS(safeAreaCss()).catch(() => {})
    } catch {
      /* 安全区注入失败只是可能顶到红绿灯，不影响功能 */
    }
  }
  if (P.IS_WIN) {
    // 系统里换深浅色时，悬浮窗控的颜色也要跟着换
    nativeTheme.on('updated', () => {
      if (win && !win.isDestroyed()) win.setTitleBarOverlay(overlayOptions())
    })
  }
  win.on('resized', saveBounds)
  win.on('moved', saveBounds)
  win.on('maximize', saveBounds)
  win.on('unmaximize', saveBounds)
  win.on('enter-full-screen', saveBounds)
  win.on('leave-full-screen', saveBounds)
  win.on('close', saveBounds)
  win.on('closed', () => { win = null })
}

function buildMenu() {
  const name = '抖音火花'
  if (P.IS_WIN) {
    // Windows 上没有 mac 那种应用菜单；平时藏起来（按 Alt 出现），
    // 留着重新载入和开发者工具，出问题时能自己查
    Menu.setApplicationMenu(Menu.buildFromTemplate([
      { label: '文件', submenu: [{ role: 'quit', label: `退出${name}` }] },
      {
        label: '视图',
        submenu: [
          { role: 'reload', label: '重新载入界面' },
          { role: 'toggleDevTools', label: '开发者工具' },
        ],
      },
    ]))
    return
  }
  // 默认菜单顶栏会显示 "Electron"；换成应用自己的名字，只留必要项
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    {
      label: name,
      submenu: [
        { role: 'about', label: `关于${name}` },
        { type: 'separator' },
        { role: 'hide', label: `隐藏${name}` },
        { role: 'hideOthers', label: '隐藏其他' },
        { role: 'unhide', label: '全部显示' },
        { type: 'separator' },
        { role: 'quit', label: `退出${name}` },
      ],
    },
    {
      label: '窗口',
      submenu: [
        { role: 'minimize', label: '最小化' },
        { role: 'zoom', label: '缩放' },
        { type: 'separator' },
        { role: 'front', label: '前置全部窗口' },
      ],
    },
  ]))
}

// 同一个应用开两份必然抢同一个浏览器 profile，第二个直接唤起已有窗口
if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore()
      win.focus()
    }
  })

  app.whenReady().then(() => {
    if (!PROJECT) {
      dialog.showErrorBox(
        '抖音火花 打不开',
        '找不到项目文件（main.py 和已构建的界面）。如果是整个文件夹被移动或删过，需要重新安装。'
      )
      app.quit()
      return
    }
    app.setName('抖音火花')
    buildMenu()
    startPython()
    createWindow()
    // 上次的窗口状态（最大化/位置）要在窗口就绪后恢复；顺带把越界位置钳回屏幕
    restoreWindow()
    ipcMain.handle('py-call', (_event, method, payload) => callPython(method, payload))

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow()
    })
  })

  app.on('window-all-closed', () => {
    stopping = true
    if (py) {
      // 只说一声「关店」并关掉管道：后端会自己把浏览器会话收干净再退出。
      // 直接 SIGTERM 会让 worker 线程死在半路，留下占着配置目录的 Chromium，
      // 下次「刷新登录信息」就被 SingletonLock 拒掉。
      try { py.stdin.write(JSON.stringify({ method: 'shutdown' }) + '\n') } catch {}
      try { py.stdin.end() } catch {}
    }
    app.quit()
  })
}

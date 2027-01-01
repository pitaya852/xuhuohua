// 桌面壳路径逻辑的单测：node --test 直接跑，不需要 electron。
//   npm run test:shell   （在 shell-electron 目录下）
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const P = require('./paths')

// 造一个「像项目」的目录树
function fakeProject() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dsf-root-'))
  fs.mkdirSync(path.join(root, 'app', 'web', 'dist'), { recursive: true })
  fs.writeFileSync(path.join(root, 'main.py'), '')
  fs.writeFileSync(path.join(root, 'app', 'web', 'dist', 'index.html'), '')
  return root
}

test('looksLikeProject 要同时看到入口和已构建界面', () => {
  const root = fakeProject()
  assert.equal(P.looksLikeProject(root), true)
  fs.rmSync(path.join(root, 'app', 'web', 'dist', 'index.html'))
  assert.equal(P.looksLikeProject(root), false, '界面没构建过就不算可用的项目')
})

test('findProjectRoot 会从子目录往上找', () => {
  const root = fakeProject()
  const deep = path.join(root, 'shell-electron', 'node_modules', 'electron')
  fs.mkdirSync(deep, { recursive: true })
  assert.equal(P.findProjectRoot(deep), root)
  assert.equal(P.findProjectRoot(os.tmpdir(), 2), null, '找不到就返回 null，别乱猜')
})

test('resolveProject 的优先级：环境变量 > project.json > 从 exe 往上找', () => {
  const a = fakeProject()
  const b = fakeProject()
  const config = path.join(b, 'project.json')
  fs.writeFileSync(config, JSON.stringify({ root: b }))

  assert.equal(P.resolveProject({ envRoot: a, configFile: config, baseDirs: [] }), a)
  assert.equal(P.resolveProject({ envRoot: '', configFile: config, baseDirs: [] }), b)
  assert.equal(
    P.resolveProject({ envRoot: '', configFile: '/nonexistent.json', baseDirs: [path.join(a, 'x', 'y')] }),
    a
  )
  assert.equal(P.resolveProject({ envRoot: '', configFile: '/nonexistent.json', baseDirs: [os.tmpdir()] }), null)
})

test('venv 解释器与自带浏览器的路径按平台分支', () => {
  const root = fakeProject()
  const py = P.pythonBinary(root)
  const browser = P.browserBinary(root)
  if (process.platform === 'win32') {
    assert.match(py, /\.venv\\Scripts\\python\.exe$/)
    assert.match(browser, /cloakbrowser-windows-x64\\chrome\.exe$/)
  } else {
    assert.match(py, /\.venv\/bin\/python$/)
    assert.match(browser, /cloakbrowser-darwin-x64\/Chromium\.app\/Contents\/MacOS\/Chromium$/)
  }
})

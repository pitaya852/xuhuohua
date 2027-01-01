// 桌面壳的路径与平台判定。
//
// 单独成模块、且不 require electron，是为了能被 node 直接单测（main.js 一 require
// electron 就跑不起来了）。
const fs = require('fs')
const path = require('path')

const IS_WIN = process.platform === 'win32'

// 一个目录像不像「本项目」：有入口 main.py，且界面已经构建出来
function looksLikeProject(dir) {
  if (!dir) return false
  try {
    return (
      fs.existsSync(path.join(dir, 'main.py')) &&
      fs.existsSync(path.join(dir, 'app', 'web', 'dist', 'index.html'))
    )
  } catch {
    return false
  }
}

// 从给定目录向上找项目根。便携包是把整个项目放在 exe 同级，用户会把文件夹
// 挪来挪去，所以不能只认写死的绝对路径。
function findProjectRoot(startDir, levels = 6) {
  let dir = startDir ? path.resolve(String(startDir)) : ''
  for (let i = 0; i <= levels; i += 1) {
    if (looksLikeProject(dir)) return dir
    const parent = path.dirname(dir)
    if (!parent || parent === dir) break
    dir = parent
  }
  return null
}

function readConfigRoot(configFile) {
  try {
    const raw = JSON.parse(fs.readFileSync(configFile, 'utf8'))
    return raw && raw.root ? String(raw.root) : ''
  } catch {
    return ''
  }
}

/**
 * 项目根目录，按优先级：
 *   1. DOUYIN_SPARK_ROOT 环境变量（排查问题、多份安装时用）
 *   2. project.json 里写死的 root（mac 上自己装的那份）
 *   3. 从 exe 所在目录、以及本文件所在目录向上找
 * 找不到返回 null，由调用决定怎么报错。
 */
function resolveProject({ envRoot, configFile, baseDirs = [] } = {}) {
  const candidates = [envRoot, readConfigRoot(configFile)].filter(Boolean)
  for (const candidate of candidates) {
    const found = findProjectRoot(candidate)
    if (found) return found
  }
  for (const base of baseDirs) {
    const found = findProjectRoot(base)
    if (found) return found
  }
  return null
}

// venv 里的解释器：Windows 是 Scripts\python.exe，类 Unix 是 bin/python
function pythonBinary(root) {
  return path.join(root, '.venv', IS_WIN ? 'Scripts' : 'bin', IS_WIN ? 'python.exe' : 'python')
}

// 自带隐身 Chromium：上游按平台发不同包，目录名与 app/paths.py 的约定保持一致
function browserBinary(root) {
  return IS_WIN
    ? path.join(root, 'app', 'cloakbrowser-windows-x64', 'chrome.exe')
    : path.join(root, 'app', 'cloakbrowser-darwin-x64', 'Chromium.app', 'Contents', 'MacOS', 'Chromium')
}

module.exports = {
  IS_WIN,
  looksLikeProject,
  findProjectRoot,
  resolveProject,
  pythonBinary,
  browserBinary,
}

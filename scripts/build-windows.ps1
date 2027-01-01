#requires -version 5
<#
抖音火花 Windows 一键构建脚本

在 **Windows 机器上**跑（Python 依赖和 CloakBrowser 的 win 二进制只能在 Windows 装）。
跑完得到一个能直接双击的自包含文件夹：

    抖音火花-win-x64\
      抖音火花.exe            ← 双击这个
      resources\app\          ← Electron 壳（main.js / preload.js / paths.js）
      main.py  core\  utils\  app\（含界面产物 + 自带浏览器）
      .venv\                  ← Python 依赖

用法（在解压出来的源码目录里，右键“通过 PowerShell 运行”，或）：
    powershell -ExecutionPolicy Bypass -File scripts\build-windows.ps1

全程走国内镜像（npmmirror / 清华 / gh-proxy），不需要管理员权限，
所有工具都装在源码目录下的 .tools\ 里，删掉文件夹就等于卸载。

注意：.venv 不可跨机器搬（venv 里记着解释器的绝对路径）。把整个包拷到
**另一台** Windows 上时，要在那台机器上重新跑一遍本脚本。
#>
[CmdletBinding()]
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [string]$OutDir = "",
    [switch]$Zip,
    [string]$PythonVersion = "3.11.9",
    [string]$NodeVersion = "v22.14.0",
    [string]$CloakVersion = "146.0.7680.177.5",
    [string]$ElectronVersion = "44.7.0",
    [string]$PypiMirror = "https://pypi.tuna.tsinghua.edu.cn/simple",
    [string]$NpmMirror = "https://registry.npmmirror.com",
    # GitHub 直连慢/断时用它加速；设为空字符串则直连 GitHub
    [string]$GhPrefix = "https://gh-proxy.com/"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest 的进度条能拖慢十倍

$Tools = Join-Path $Root ".tools"
$Cache = Join-Path $Root ".build-cache"
foreach ($d in @($Tools, $Cache)) { if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d | Out-Null } }
if (-not $OutDir) { $OutDir = Join-Path $Root "build-out" }

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Info($msg) { Write-Host "    $msg" -ForegroundColor Gray }

function Get-Remote($url, $dest) {
    if (Test-Path $dest) { Info "已存在，跳过下载：$(Split-Path -Leaf $dest)"; return }
    # 先直连原地址，再试 GitHub 代理前缀：实测这台网络下直连 1.9MB/s、
    # gh-proxy 只有 10KB/s，但换网络就可能反过来，所以两个都留、按顺序试。
    $candidates = @($url)
    if ($GhPrefix -and $url -like "https://github.com/*") {
        $candidates += ($GhPrefix.TrimEnd('/') + "/" + $url)
    }
    foreach ($candidate in $candidates) {
        for ($i = 1; $i -le 2; $i++) {
            try {
                Info "下载 $candidate"
                Invoke-WebRequest -Uri $candidate -OutFile "$dest.part" -UseBasicParsing -TimeoutSec 1800
                Move-Item "$dest.part" $dest -Force
                return
            } catch {
                Info "第 $i 次失败：$($_.Exception.Message)"
                if (Test-Path "$dest.part") { Remove-Item "$dest.part" -Force }
            }
        }
    }
    throw "所有地址都下载失败：$($candidates -join ' , ')"
}

# npm 在 Windows 上是 npm.cmd；Start-Process 直接给 "npm" 有时解析不到
$Npm = "npm.cmd"

function Invoke-Tool($exe, $arguments) {
    # 用进程方式调用，避免 PATH 改动只影响子进程时踩坑
    $p = Start-Process -FilePath $exe -ArgumentList $arguments -NoNewWindow -Wait -PassThru -WorkingDirectory $Root
    if ($p.ExitCode -ne 0) { throw "$exe $($arguments -join ' ') 失败，退出码 $($p.ExitCode)" }
}

# ---------------------------------------------------------------- 1. 工具链
Step "检查 / 准备 Node 与 Python（都装在 $Tools 下，不动系统）"

$nodeDir = Join-Path $Tools "node"
if (Get-Command node -ErrorAction SilentlyContinue) {
    Info "用系统里现成的 node：$((node -v))"
} else {
    if (-not (Test-Path (Join-Path $nodeDir "node.exe"))) {
        $nodeZip = Join-Path $Cache "node-$NodeVersion-win-x64.zip"
        Get-Remote "https://npmmirror.com/mirrors/node/$NodeVersion/node-$NodeVersion-win-x64.zip" $nodeZip
        Expand-Archive $nodeZip -DestinationPath $Cache -Force
        Move-Item (Join-Path $Cache "node-$NodeVersion-win-x64") $nodeDir -Force
    }
    $env:PATH = "$nodeDir;$env:PATH"
    Info "用脚本自带的 node：$(node -v)"
}

$pythonExe = Join-Path $Tools "python\python.exe"
if (-not (Test-Path $pythonExe)) {
    $basePython = Get-Command python -ErrorAction SilentlyContinue
    if ($basePython) {
        # 系统里已有 Python 就直接用，省掉 25 分钟的安装包下载
        $pythonExe = $basePython.Source
        Info "用系统里现成的 python：$pythonExe"
    } else {
        $pyMsi = Join-Path $Cache "python-$PythonVersion-amd64.exe"
        Get-Remote "https://registry.npmmirror.com/-/binary/python/$PythonVersion/python-$PythonVersion-amd64.exe" $pyMsi
        Info "静默安装 Python $PythonVersion 到 $Tools\python（当前用户，不需要管理员）"
        Invoke-Tool $pyMsi @("/quiet", "InstallAllUsers=0", "PrependPath=0", "Include_launcher=0",
                            "Include_test=0", "Include_pip=1", "TargetDir=$Tools\python")
        if (-not (Test-Path $pythonExe)) { throw "Python 安装后没找到 $pythonExe" }
    }
}

# ---------------------------------------------------------------- 2. Python 依赖
Step "创建 venv 并安装 Python 依赖"
if (-not (Test-Path (Join-Path $Root ".venv\Scripts\python.exe"))) {
    Invoke-Tool $pythonExe @("-m", "venv", ".venv")
}
$venvPython = Join-Path $Root ".venv\Scripts\python.exe"
Invoke-Tool $venvPython @("-m", "pip", "install", "--upgrade", "pip", "-i", $PypiMirror)
Invoke-Tool $venvPython @("-m", "pip", "install", "-r", "requirements.txt", "-i", $PypiMirror)

# ---------------------------------------------------------------- 3. 前端
Step "构建界面（Vite）"
$ui = Join-Path $Root "app\web\ui"
Push-Location $ui
try {
    Invoke-Tool $Npm @("ci", "--no-audit", "--no-fund", "--registry=$NpmMirror")
    Invoke-Tool $Npm @("run", "build")
} finally { Pop-Location }
$distIndex = Join-Path $Root "app\web\dist\index.html"
if (-not (Test-Path $distIndex)) { throw "前端没构建出来：$distIndex" }

# ---------------------------------------------------------------- 4. 自带隐身浏览器
Step "下载 CloakBrowser（Windows x64，约 530MB）"
$cloakDir = Join-Path $Root "app\cloakbrowser-windows-x64"
if (-not (Test-Path (Join-Path $cloakDir "chrome.exe"))) {
    $cloakZip = Join-Path $Cache "cloakbrowser-windows-x64-$CloakVersion.zip"
    Get-Remote "https://github.com/CloakHQ/CloakBrowser/releases/download/chromium-v$CloakVersion/cloakbrowser-windows-x64.zip" $cloakZip
    Info "解压（这个包很大，要等一会儿）"
    $extract = Join-Path $Cache "cloak-extract"
    if (Test-Path $extract) { Remove-Item $extract -Recurse -Force }
    Expand-Archive $cloakZip -DestinationPath $extract -Force
    # 压缩包里可能多套几层目录，按 chrome.exe 反查真实目录，别写死层级
    $exe = Get-ChildItem -Path $extract -Recurse -Filter chrome.exe | Select-Object -First 1
    if (-not $exe) { throw "压缩包里没有 chrome.exe，检查上游资产布局是否变了" }
    if (Test-Path $cloakDir) { Remove-Item $cloakDir -Recurse -Force }
    Copy-Item $exe.Directory.FullName $cloakDir -Recurse
    Info "就位：$cloakDir"
} else {
    Info "已存在，跳过"
}

# ---------------------------------------------------------------- 5. Electron 壳
Step "下载 Electron（win32 x64）"
$electronZip = Join-Path $Cache "electron-v$ElectronVersion-win32-x64.zip"
Get-Remote "https://npmmirror.com/mirrors/electron/$ElectronVersion/electron-v$ElectronVersion-win32-x64.zip" $electronZip
$electronDir = Join-Path $Cache "electron-win"
if (Test-Path $electronDir) { Remove-Item $electronDir -Recurse -Force }
Expand-Archive $electronZip -DestinationPath $electronDir -Force

Step "组装可双击的应用包"
$pkg = Join-Path $OutDir "抖音火花-win-x64"
if (Test-Path $pkg) { Remove-Item $pkg -Recurse -Force }
New-Item -ItemType Directory -Path $pkg | Out-Null

# 5.1 Electron 运行时（exe / dll / resources / locales ...）
Copy-Item (Join-Path $electronDir "*") $pkg -Recurse -Force
$exePath = Join-Path $pkg "electron.exe"
if (-not (Test-Path $exePath)) { throw "解压出来的 Electron 里没有 electron.exe" }
$appExe = Join-Path $pkg "抖音火花.exe"
Rename-Item $exePath "抖音火花.exe"

# 5.2 壳代码 → resources\app
$shellDest = Join-Path $pkg "resources\app"
if (-not (Test-Path $shellDest)) { New-Item -ItemType Directory -Path $shellDest | Out-Null }
foreach ($f in @("main.js", "preload.js", "paths.js", "package.json")) {
    Copy-Item (Join-Path $Root "shell-electron\$f") $shellDest -Force
}
# root 留空：壳会从 exe 所在目录往上找项目，整包搬到哪都能跑
# PS 5.1 的 Set-Content -Encoding UTF8 会写 BOM，Node 的 JSON.parse 不认，用无 BOM 写法
[IO.File]::WriteAllText((Join-Path $shellDest "project.json"), '{ "root": "" }')

# 5.3 项目运行所需文件（跳过开发期大件和运行时数据）
function Copy-Project($from, $to) {
    $exclude = @("node_modules", "__pycache__", ".venv", ".git", ".tools", ".build-cache",
                 "build-out", ".ui-profile", "profiles", ".scheduler", "logs", "chat_exports",
                 "dist", "tests", "docs", "docker", "deploy", "har_logs")
    if (-not (Test-Path $to)) { New-Item -ItemType Directory -Path $to | Out-Null }
    Get-ChildItem $from | ForEach-Object {
        if ($_.PSIsContainer) {
            if ($exclude -contains $_.Name) { return }
            Copy-Project $_.FullName (Join-Path $to $_.Name)
        } elseif ($_.Name -notin @(".env", ".DS_Store", "*.pyc")) {
            Copy-Item $_.FullName $to -Force
        }
    }
}
foreach ($item in @("main.py", "VERSION", "requirements.txt", "requirements-macos.txt")) {
    if (Test-Path (Join-Path $Root $item)) { Copy-Item (Join-Path $Root $item) $pkg -Force }
}
foreach ($dir in @("core", "utils")) { Copy-Project (Join-Path $Root $dir) (Join-Path $pkg $dir) }
# app\ 要保留 web\dist（界面产物）和 cloakbrowser-windows-x64（自带浏览器），
# 所以单独拷、点名排除开发期目录
$robocopyArgs = @(
    (Join-Path $Root "app"), (Join-Path $pkg "app"),
    "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP",
    # 别把 mac/linux 的自带浏览器和开发期目录一起塞进 Windows 包
    "/XD", "node_modules", "__pycache__", ".ui-profile", "profiles", ".scheduler",
    "logs", "chat_exports", "sessions", "cloakbrowser-darwin-arm64", "cloakbrowser-darwin-x64",
    "cloakbrowser-linux-arm64", "cloakbrowser-linux-x64", "gost"
)
& robocopy @robocopyArgs | Out-Null
if ($LASTEXITCODE -ge 8) { throw "拷贝 app\ 失败（robocopy 退出码 $LASTEXITCODE）" }
$global:LASTEXITCODE = 0

# 5.4 venv（含已装好的依赖）
Copy-Item (Join-Path $Root ".venv") (Join-Path $pkg ".venv") -Recurse -Force

# 5.5 图标 + 版本信息（rcedit 拉不到就跳过，不影响能用）
$icon = Join-Path $Root "app\logo.ico"
if (Test-Path $icon) {
    try {
        $rcedit = Join-Path $Cache "rcedit-x64.exe"
        Get-Remote "https://github.com/electron/rcedit/releases/download/v2.0.0/rcedit-x64.exe" $rcedit
        & $rcedit $appExe --set-icon $icon
        & $rcedit $appExe --set-version-string "ProductName" "抖音火花" `
            --set-version-string "FileDescription" "抖音火花" `
            --set-version-string "CompanyName" "DouYinSparkFlow"
        Info "已换上应用图标"
    } catch {
        Info "图标没设置成功（还是 Electron 默认图标），不影响使用：$($_.Exception.Message)"
    }
}

# ---------------------------------------------------------------- 6. 自检 + 收尾
Step "包内自检"
foreach ($required in @(
    "抖音火花.exe", ".venv\Scripts\python.exe", "main.py",
    "app\web\dist\index.html", "app\cloakbrowser-windows-x64\chrome.exe",
    "resources\app\main.js"
)) {
    if (-not (Test-Path (Join-Path $pkg $required))) { throw "包里缺 $required" }
    Info "OK  $required"
}

if ($Zip) {
    Step "压缩成 zip"
    $zipPath = Join-Path $OutDir "抖音火花-win-x64.zip"
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
    Compress-Archive -Path $pkg -DestinationPath $zipPath
    Info "安装包：$zipPath"
}

$size = [math]::Round(((Get-ChildItem $pkg -Recurse | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "`n完成：$pkg（$size MB）" -ForegroundColor Green
Write-Host "双击「抖音火花.exe」即可使用；开机自启把它放进 shell:startup 或任务计划里。"
Write-Host "提醒：.venv 里记着解释器绝对路径，整个文件夹搬到另一台电脑要在那边重新跑本脚本。" -ForegroundColor Yellow

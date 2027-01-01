# DouYinSparkFlow · 抖音火花自动续火

![cover](docs/images/cover.png)

> ## 🙏 本项目基于原作者 **盧瞳** 的开源项目修改而来
>
> **原项目：[DouYinSparkFlow](https://github.com/2061360308/DouYinSparkFlow)**（作者：[2061360308 盧瞳](https://github.com/2061360308)）
>
> 本仓库是原作者项目的**二次开发分支（fork 衍生版）**，核心的浏览器自动化引擎、会话扫描库（core/douyin_im.py）、消息模板系统、通知框架均出自原作者的设计与实现，本分支在其 MIT 协议授权下进行修改与扩展。使用前请先给原作者点个 Star ⭐，所有功劳归于原作者；本分支新增功能的缺陷请优先在本仓库提 Issue，不要打扰原作者。

一款开源的抖音火花自动续火工具：多账号管理、按好友 uid 精确匹配、多代理池分流、支持桌面端（macOS / Windows / Linux）与 Docker 浏览器访问，全程本地运行、凭据不出本机。

> ⚠️ **免责声明**：本项目仅供学习研究与个人社交维系使用。使用本脚本产生的一切风险（包括账号限流、封禁等）由使用者自行承担。请遵守《抖音用户服务协议》，合理控制频率，勿用于商业或恶意用途。

---

## 🔄 与原项目的关系（当时在其他渠道拿到源码应该是前期款的后来使用的时候使用 ai 增加部分功能“原作者的仓库早已实现”）

| | 原项目（盧瞳） | 本分支 |
|---|---|---|
| 定位 | 单账号/多账号定时续火 + 云函数部署 | 二次开发分支：增强本地多账号管理与自动化体验 |
| 运行形态 | GitHub Actions / Docker cron / 云函数 | 在原基础上新增：**macOS/Windows 桌面应用、Docker 浏览器界面** |
| 核心引擎 | ✅ `core/douyin_im.py` 会话扫描、`core/tasks.py` 任务流、通知框架 —— **均出自原作者** | 沿用原作者引擎，未做破坏性改动 |

**本分支在其基础上新增/修改**（均不改原作者核心逻辑的对外行为）：

- 多账号折叠管理 + 账号专属指纹浏览器（新开自动交接关闭旧浏览器）
- 一键获取好友列表（uid 身份入库）与 🔥 一键获取正在续火花的好友
- 续火花匹配标准改为 uid 优先（含折叠组/陌生人组补扫）
- 多代理池（每 N 个账号一个代理，IP 归属地分流）
- 今日执行状态标签、简单易懂的执行日志、实时运行进度
- macOS Electron 桌面壳（无边框标题栏 + 红绿灯安全区）、Docker `LAUNCH_MODE=web` 浏览器界面（HTTP + SSE 桥）
- 开机自启开关（iOS 风格滑动开关）

**继承自原项目的完整功能**：GitHub Actions 云端定时、Docker cron、云函数（FC）部署、消息模板 + 一言、多渠道通知 —— 用法见下文与原作者仓库文档。

---

## ✨ 功能特性

- **多账号管理**：折叠式账号列表，一个账号 = 一个独立指纹浏览器（固定指纹种子 + 独立配置目录），互不串扰
- **一键获取好友列表**：无头浏览器自动滚动扫描（含折叠组/陌生人组补扫），好友名字 + uid 一次抓全
- **按 uid 精确匹配**：续火花以好友 uid（永久不变的内部身份）为准，备注/昵称/抖音号作兜底 —— 撞名、改名都不会发错人也不会漏发
- **🔥 一键获取正在续火花的好友**：识别会话列表上的火花徽标，自动勾选仍与你有火花的朋友
- **今日执行状态**：绿（今日完成）/ 黄（待执行）/ 红（失败）小标签，一眼看清
- **多代理池**：每 N 个账号共用一个代理，出口 IP 归属地互不相同
- **AI 陪聊**（可选）：接入 DeepSeek 等 OpenAI 兼容接口，独立于续火花任务
- **三种运行方式**：常驻定时 / 开机执行 / 生成配置给其它设备
- **多种通知**：Bark / Telegram / 企业微信 / Server酱 等，跑完推送结果
- **Docker 浏览器访问**：`LAUNCH_MODE=web` 起一个网页版管理界面，手机/电脑浏览器直接操作，适合挂 NAS/路由器

## 📦 目录结构

```
DouYinSparkFlow/
├── main.py                 # 入口：python main.py [task|app|scheduler|chat]
├── core/                   # 核心任务逻辑（浏览器自动化、消息构建、通知）
├── app/                    # 可视化工具（Web 界面后端 + 账号管理 + 调度）
│   ├── config/             #   配置读写（.env ↔ 内存模型）
│   ├── web/                #   三种宿主：Playwright 窗口 / Electron stdio / HTTP+SSE
│   ├── browser/            #   浏览器会话管理（登录/拉好友/导出聊天）
│   └── scheduler/          #   系统定时任务（launchd/计划任务/crontab）
├── utils/                  # 配置与日志
├── shell-electron/         # macOS/Windows 桌面壳（Electron）
├── docker/                 # Docker 入口脚本（cron / fc / web 三种模式）
├── app/web/dist/           # 界面构建产物（需先 npm run build）
└── tests/                  # 测试套件（315 个用例）
```

## 🚀 快速开始

### 0. 环境要求

- Python 3.9+（建议 3.11）
- Node.js 18+（仅构建界面时需要）
- 抖音网页版账号（能正常登录 [douyin.com/chat](https://www.douyin.com/chat)）

### 1. 安装依赖

```bash
# 创建虚拟环境（任选一种方式）
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -r requirements.txt    # macOS Intel 用户请用 requirements-macos.txt
```

### 2. 构建界面

```bash
cd app/web/ui
npm install
npm run build      # 产物：app/web/dist/index.html（单文件）
cd ../..
```

### 3. 启动可视化界面

```bash
python main.py app
```

会自动打开一个应用窗口（首次启动需构建界面，见上一步）。

### 4. 添加账号

1. 点 **「＋ 添加账号」** → 自动弹出隐身 Chromium
2. 在弹出的浏览器里扫码登录抖音
3. 登录成功后自动抓取 Cookie、昵称、抖音号并保存（无需手动操作）
4. 每个账号拥有独立的浏览器指纹与配置目录，重复打开会自动交接关闭旧窗口

### 5. 获取好友列表（一键）

账号卡片上点 **「一键获取好友列表」**：

- 无头浏览器自动打开抖音聊天页，滚动加载全部会话（含折叠组/陌生人组补扫 —— 刚续过火花的好友也能抓到）
- 抓完好友名字 + uid 自动保存，在下拉框里显示「名字 + UID」
- **🔥 一键获取正在续火花**：只扫带火花徽标的会话，扫完自动勾选为目标好友

### 6. 选择目标好友 & 运行

- 在「目标好友」下拉里勾选好友（按 uid 精确匹配），或直接输入抖音号回车
- 右上角「运行」按钮 → 选 **常驻定时**（每天定点自动执行）/ **马上运行**（立即跑一轮）
- 侧栏「开机自启」开关 = 开机登录后补跑一轮（与常驻定时的区别见悬停提示）

### 7. 今日状态

账号卡上有状态小标签：🟢 今日完成 / 🟡 待执行 / 🔴 执行失败，跑完自动更新。

## 🐳 Docker 部署（浏览器访问，适合 NAS/路由器）

```bash
# 1. 构建界面（与上面相同）
cd app/web/ui && npm install && npm run build && cd ../..

# 2. 准备配置
cp .env.example config/.env    # 编辑 config/.env，按提示填好

# 3. 构建镜像并启动（含浏览器界面）
docker compose --profile web up -d --build

# 4. 浏览器访问
#    http://<机器IP>:8000
```

容器内自带无头 Chromium，添加账号/拉好友/跑任务全部在容器里完成。数据卷：

| 宿主目录 | 内容 |
|---|---|
| `config/` | .env 播种源（首次启动复制进数据卷） |
| `docker-data/` | **持久化核心**：好友 uid、登录态浏览器、.env、调度状态 |
| `logs/` | 任务日志 |

**公网安全**：需要端口转发到公网时，务必在 `docker-compose.yml` 里设置：

```yaml
environment:
  WEB_USER: admin
  WEB_PASSWORD: 一串足够长的随机密码
```

## ⏰ 云端定时（GitHub Actions）

仓库自带 `.github/workflows/schedule.yml`：fork 本仓库后，在仓库的
**Settings → Environments → New environment** 创建 `user-data` 环境，添加：

- Environment variables：`PROXY_ADDRESS`、`MESSAGE_TEMPLATE`、`HITOKOTO_TYPES`、`TASKS` 等
- Environment secrets：`COOKIES_<你的抖音号>`（Cookie JSON）

然后在 **Actions → DouYin Spark Flow Schedule Run → Run workflow** 手动触发一次，之后每天定时自动执行。
Cookie 的获取方法见 docs/images/Cookies获取.png（浏览器装 Cookie-Editor 扩展 → Export As JSON）。

## 🧪 运行测试

```bash
python -m pytest tests/ -q     # 315 个用例
```

## 🛠 常见问题

| 问题 | 处理 |
|---|---|
| 拉好友列表提示「列表未就绪」 | 容器/网络慢时在「高级配置」把「门禁等待上限」调大（如 180 秒） |
| 某个好友没续到 | 确认已用新版重新抓过好友列表（老数据没有 uid）；好友可能在折叠组里，新版已自动补扫 |
| Cookie 失效 | 账号卡上点「刷新登录信息」重新扫码 |
| Docker 保存配置报 Device busy | 升级到包含数据卷挂载方案的版本（`docker-data` 卷） |
| macOS Intel 安装依赖失败 | 用 `requirements-macos.txt`（cryptography 版本兼容） |

## 🙏 致谢

- **[盧瞳（2061360308）](https://github.com/2061360308)** —— 原项目 [DouYinSparkFlow](https://github.com/2061360308/DouYinSparkFlow) 的作者，本项目全部核心引擎（IM 会话扫描、任务流、通知框架）出自其手。没有他的开源工作就没有这个分支。
- [CloakBrowser](https://github.com/CloakHQ/CloakBrowser) —— 反检测 Chromium 与拟人化自动化底座
- [Element Plus](https://github.com/element-plus/element-plus) / [Vue 3](https://github.com/vuejs/core) —— 界面组件
- 所有在原项目提交 Issue 与 PR 的贡献者

## 📄 开源协议

本项目基于 **[MIT License](LICENSE)** 开源，原始版权归 **盧瞳（2061360308）** 所有，本分支的修改部分同样以 MIT 协议发布。

再分发时请保留 LICENSE 文件与 README 中对本项目出处的署名 —— 这既是 MIT 协议的要求，也是对原作者最基本的尊重。

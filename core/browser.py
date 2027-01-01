import os
import sys
import traceback
from pathlib import Path

from cloakbrowser import launch
from utils.config import DEBUG, get_config

# 浏览器二进制的定位走 cloakbrowser 的约定（不是 Playwright 的 PLAYWRIGHT_BROWSERS_PATH）：
#   CLOAKBROWSER_BINARY_PATH  二进制绝对路径
#   CLOAKBROWSER_AUTO_UPDATE  是否允许自更新
# Docker 里由 Dockerfile 的 ENV 统一给出（/opt/cloakbrowser/chrome）；
# 本地没设时回落到仓库自带的 chrome/ 目录。用 setdefault 是为了不覆盖 Docker 的值。
_REPO_ROOT = Path(__file__).resolve().parent.parent
_LOCAL_CHROME = _REPO_ROOT / "chrome" / ("chrome.exe" if os.name == "nt" else "chrome")
if "CLOAKBROWSER_BINARY_PATH" not in os.environ and _LOCAL_CHROME.exists():
    os.environ["CLOAKBROWSER_BINARY_PATH"] = str(_LOCAL_CHROME)
# 上面只认仓库根的 chrome/，macOS 上没有 cloakbrowser 的自动下载可用（上游不发
# darwin 包），所以再回退到界面自带的那份 Chromium —— 与 app 走的是同一个二进制。
if "CLOAKBROWSER_BINARY_PATH" not in os.environ:
    try:
        from app import paths

        _bundled = paths.browser_binary()
        if _bundled.is_file():
            os.environ["CLOAKBROWSER_BINARY_PATH"] = str(_bundled)
    except Exception:
        pass
os.environ.setdefault("CLOAKBROWSER_AUTO_UPDATE", "false")


# ---------------------------------------------------------------------------
# 多代理池：按账号顺序每 N 个账号共用一个代理，出口 IP 归属地各不相同。
#
#   账号 1..N       → proxies[0]
#   账号 N+1..2N    → proxies[1]
#   …
# 账号序号从 .env TASKS 的顺序来（同一顺序在界面/文件里都稳定）。
# 池子没启用、列表为空、或序号越界时退回全局 PROXY_ADDRESS —— 行为与
# 没有代理池的旧版本完全一致。
# ---------------------------------------------------------------------------
def _pool_settings():
    """读 local.json 的多代理池配置；工具数据目录不存在时静默退回关闭态。"""
    try:
        from app.config import settings

        pool = settings.proxy_pool_config()
        if pool.get("enabled") and pool.get("proxies"):
            return pool
    except Exception:
        pass
    return None


def proxy_for_account(account_index: int = 0, total: int = 1):
    """返回该账号（0-based 全局序号）应使用的代理地址；None = 直连。

    多代理池启用时按 group_size 分组取；否则用全局 PROXY_ADDRESS。
    池子列表比需要的短时按序循环（3 个代理 8 个账号 → 第 8 个走 proxies[1]），
    保证任何账号都有归属，不因配置不全而直连暴露真实 IP。
    """
    pool = _pool_settings()
    if pool is None:
        address = get_config()["proxyAddress"]
        return address or None
    size = max(1, int(pool.get("group_size") or 5))
    proxies = [p for p in (pool.get("proxies") or []) if p]
    if not proxies:
        return get_config()["proxyAddress"] or None
    index = (account_index // size) % len(proxies)
    return proxies[index]


def get_browser(fingerprint=None, account_index: int = 0, total: int = 1):
    """启动浏览器实例。account_index/total 用于多代理池分组选出口。"""
    proxyAddress = proxy_for_account(account_index, total)
    headless = not DEBUG
    
    BASE_CHROME_ARGS = [
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-dev-shm-usage",
        "--disable-extensions",
        "--disable-popup-blocking",
        "--disable-background-networking",
        "--metrics-recording-only",
        "--ignore-gpu-blocklist",
        "--disable-gpu",
        # 关掉指纹噪声注入、显式指定存储配额：两者都是反检测（FingerprintJS /
        # BrowserScan）推荐的开关。cloakbrowser 默认每次随机指纹，噪声反而会被
        # ML 判成「浏览器被篡改」。注意不要加 --enable-unsafe-swiftshader：它会让
        # WebGL 暴露 SwiftShader 软件渲染串，是典型的机器特征（cloakbrowser 内部
        # 也专门屏蔽它）。
        "--fingerprint-noise=false",
        "--fingerprint-storage-quota=2048",
    ]

    # 固定指纹：传了种子就钉死；没传就不加 —— cloakbrowser 默认会自己塞一个
    # 随机种子（--fingerprint=<随机>），这里再补一个空值的 --fingerprint 反而会
    # 把那个随机种子覆盖掉。同一账号天天换指纹在风控眼里等于「不停换设备」，
    # 所以有种子时必须钉死。
    if fingerprint:
        BASE_CHROME_ARGS.append(f"--fingerprint={str(fingerprint)}")

    launch_kwargs = {"headless": headless, "humanize": True, "args": BASE_CHROME_ARGS}

    try:
        # 启动浏览器（cloakbrowser 自带 humanize 拟人化，调用方不要再叠加延迟）
        if not proxyAddress:
            return launch(**launch_kwargs)

        # 走代理时用 geoip 按出口 IP 自动匹配时区/语言，否则 UTC + en-US 本身
        # 就是风控信号。0.5.10 起 geoip 解析失败会直接抛错中断启动，这里降级
        # 重试一次（失败发生在浏览器真正启动之前，重试是安全的）。
        try:
            return launch(proxy=proxyAddress, geoip=True, **launch_kwargs)
        except RuntimeError as exc:
            print(f"GeoIP 自动时区/语言失败，改用本机默认时区继续：{exc}")
            return launch(proxy=proxyAddress, **launch_kwargs)
    except Exception as e:
        if "Executable doesn't exist" in str(e):
            print("浏览器可执行文件不存在！请安装CloakBrowser")
            sys.exit(1)
        else:
            traceback.print_exc()

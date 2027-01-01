"""本工具自己的本地设置（local.json）。

为什么不写进 .env：
    .env 是供主程序（上游还有云函数）读取的配置文件，工具私有的键放进去既会污染主程序配置，
    也会被一起带到云函数上。所以单独落一份 JSON，跟着程序目录走。

目前只存两块 —— 抓 Cookie 时的 gost 隧道、多代理池：

    {
      "version": 1,
      "proxy": {
        "enabled": true,
        "tunnel": "wss://xxxx.cn-hangzhou.fcapp.run:443?path=/ws",
        "user": "gost",
        "password": "...",
        "gost_path": ""
      },
      "proxy_pool": {
        "enabled": false,
        "group_size": 5,
        "proxies": ["socks5://1.2.3.4:1080", "http://5.6.7.8:8080", ...]
      }
    }

``tunnel`` 里不要写用户名密码（工具会自己插进去并做转义），只写地址和参数。
``gost_path`` 留空表示自动查找：程序目录 → 程序目录/gost → 程序目录/bin。

多代理池（proxy_pool）：按账号顺序每 group_size 个账号共用一个代理，
账号 1-5 走 proxies[0]、账号 6-10 走 proxies[1]……不同代理出口 IP 归属地不同，
账号之间不会挤在同一台机器上。格式支持 http:// 与 socks5://（带不带用户名密码都行）。

安全提醒：密码是明文落在这份文件里的，它只该待在本机程序目录，不要连同工具一起发给别人。
"""

from __future__ import annotations

from app import jsonstore, paths

SETTINGS_FILE = paths.LOCAL_SETTINGS
VERSION = 2

DEFAULT_PROXY = {
    "enabled": False,
    "tunnel": "",
    "user": "",
    "password": "",
    # 留空 = 自动查找 gost.exe
    "gost_path": "",
}

DEFAULT_PROXY_POOL = {
    "enabled": False,
    # 每组账号数：代理 1 给第 1-5 个账号，代理 2 给第 6-10 个……
    "group_size": 5,
    "proxies": [],
}

_KEYS = ("tunnel", "user", "password", "gost_path")


def _clean_proxy(raw) -> dict:
    """归一化代理配置：缺字段补默认值，多余字段丢掉。"""
    data = dict(DEFAULT_PROXY)
    if isinstance(raw, dict):
        data["enabled"] = bool(raw.get("enabled", False))
        for key in _KEYS:
            data[key] = str(raw.get(key) or "").strip()
    return data


def _clean_proxy_pool(raw) -> dict:
    """归一化多代理池配置。group_size 显式给出时即使非法也按 1 处理（用户明确填了）。"""
    data = dict(DEFAULT_PROXY_POOL)
    if isinstance(raw, dict):
        data["enabled"] = bool(raw.get("enabled", False))
        if "group_size" in raw:
            try:
                size = int(raw.get("group_size"))
            except (TypeError, ValueError):
                size = 1
            data["group_size"] = max(1, min(50, size))
        proxies = raw.get("proxies")
        if isinstance(proxies, list):
            data["proxies"] = [str(item or "").strip() for item in proxies if str(item or "").strip()]
    return data


def load() -> dict:
    """读设置。文件不存在或内容坏了都退回默认值（绝不抛异常）。"""
    data = jsonstore.read_json(SETTINGS_FILE)
    if not isinstance(data, dict):
        data = {}
    return {
        "version": VERSION,
        "proxy": _clean_proxy(data.get("proxy")),
        "proxy_pool": _clean_proxy_pool(data.get("proxy_pool")),
    }


def save(settings) -> None:
    """整表写回（原子替换，避免中途崩掉留下半个文件）。"""
    payload = {
        "version": VERSION,
        "proxy": _clean_proxy((settings or {}).get("proxy")),
        "proxy_pool": _clean_proxy_pool((settings or {}).get("proxy_pool")),
    }
    jsonstore.write_json(SETTINGS_FILE, payload)


def save_proxy(proxy) -> None:
    """只更新代理那一块，其余设置原样保留。"""
    settings = load()
    settings["proxy"] = _clean_proxy(proxy)
    save(settings)


def save_proxy_pool(pool) -> None:
    """只更新多代理池那一块，其余设置原样保留。"""
    settings = load()
    settings["proxy_pool"] = _clean_proxy_pool(pool)
    save(settings)


def proxy_config() -> dict:
    return load()["proxy"]


def proxy_pool_config() -> dict:
    return load()["proxy_pool"]


def proxy_ready(proxy) -> tuple:
    """检查代理配置能不能用来起隧道，返回 (是否可用, 说明)。"""
    proxy = _clean_proxy(proxy)
    if not proxy["enabled"]:
        return False, "未启用配套代理"
    if not proxy["tunnel"]:
        return False, "没有填隧道地址"
    if not proxy["tunnel"].startswith(("ws://", "wss://")):
        return False, "隧道地址要以 ws:// 或 wss:// 开头"
    return True, ""

"""Web 模式的宿主：同一套桥，换 HTTP + SSE 传输 —— 浏览器直接访问。

与 Playwright 壳（host.py）/ Electron 壳（stdio_host.py）同源的业务层
（app/web/service.py + app/browser/sessions.py），本模块只做三件事：

    GET  /                → 界面（app/web/dist/index.html，单文件自包含）
    GET  /assets/<name>   → 界面引用的静态资源（一般已内联，兜底用）
    POST /api/<method>    → bridge.call(method, payload)（body 是 JSON payload）
    GET  /api/events      → SSE 长连接：bridge 事件以 text/event-stream 推送

前端 api.js 会自动探测：没有 window.$py 时走 HTTP /api，事件走 /api/events。

安全模型（挂路由器/内网时请配合反代加认证）：
    - 默认监听 0.0.0.0:8000，可用 WEB_HOST / WEB_PORT 覆盖；
    - 可选 Basic Auth：设 WEB_USER / WEB_PASSWORD 即启用；
    - bridge 方法本身没有鉴权分级 —— 不要把端口直接暴露公网。
"""

from __future__ import annotations

import base64
import json
import os
import queue
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app import paths
from app.web.bridge import Bridge
from app.web.service import make_bridge

PUMP_INTERVAL = 0.15
# 源码运行：bundle_dir() 是 app/ → dist 在 app/web/dist；打包运行：与 exe 同级 web/dist。
# 与 host.py::resolve_ui_url 的候选顺序一致（resource_dir 优先，app_dir 兜底）。
_DIST_CANDIDATES = [
    paths.resource_dir() / "web" / "dist",
    paths.app_dir() / "web" / "dist",
    paths.resource_dir() / "app" / "web" / "dist",
]
DIST_DIR = next((p for p in _DIST_CANDIDATES if (p / "index.html").is_file()), _DIST_CANDIDATES[0])

_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}


class WebHost:
    """业务宿主：桥 + 事件泵，事件扇出给所有 SSE 订阅者。"""

    def __init__(self) -> None:
        self.bridge = Bridge()
        self.ops = make_bridge(self.bridge)
        self._work_lock = threading.Lock()
        self._stop = threading.Event()
        # SSE 订阅者队列：每个浏览器标签页一个；断开时移除
        self._subscribers: list = []
        self._sub_lock = threading.Lock()

    # ---------------------------------------------------------------- 订阅
    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=500)
        with self._sub_lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._sub_lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _fanout(self, events: list) -> None:
        with self._sub_lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            for event, data in events:
                try:
                    q.put_nowait((event, data))
                except queue.Full:
                    pass  # 订阅者消费太慢：丢事件总比拖死泵强

    # ---------------------------------------------------------------- 泵
    def _pump(self) -> None:
        events: list = []
        with self._work_lock:
            try:
                self.ops.pump()
            except Exception as exc:  # noqa: BLE001
                print(f"事件泵异常：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            events = self.bridge.drain()
        if events:
            self._fanout(events)

    def _pump_loop(self) -> None:
        while not self._stop.wait(PUMP_INTERVAL):
            self._pump()

    def _ensure_default_schedule(self) -> None:
        try:
            from app.scheduler import api

            api.ensure_default_mode()
        except Exception as exc:  # noqa: BLE001
            print(f"调度任务初始化失败：{type(exc).__name__}: {exc}", file=sys.stderr)

    def shutdown(self) -> None:
        self._stop.set()
        try:
            self.ops.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.ops.ai_chat.stop()
            self.ops.ai_chat.wait(3)
        except Exception:  # noqa: BLE001
            pass

    def serve_forever(self) -> int:
        self._ensure_default_schedule()
        pump = threading.Thread(target=self._pump_loop, daemon=True, name="event-pump")
        pump.start()
        host = os.getenv("WEB_HOST", "0.0.0.0")
        port = int(os.getenv("WEB_PORT", "8000") or 8000)
        server = ThreadingHTTPServer((host, port), _make_handler(self))
        server.daemon_threads = True

        def _bye(*_args):
            self.shutdown()
            raise SystemExit(0)

        signal.signal(signal.SIGTERM, _bye)
        signal.signal(signal.SIGINT, _bye)
        print(f"[web] 界面已就绪：http://{host}:{port}/", flush=True)
        print(f"[web] 内网其它设备访问：http://<本机IP>:{port}/", flush=True)
        try:
            server.serve_forever(poll_interval=0.5)
        finally:
            self.shutdown()
            server.server_close()
        return 0


def _check_auth(handler: BaseHTTPRequestHandler) -> bool:
    """可选 Basic Auth：WEB_USER / WEB_PASSWORD 都设置时启用。"""
    user = os.getenv("WEB_USER", "").strip()
    password = os.getenv("WEB_PASSWORD", "")
    if not user or not password:
        return True
    header = handler.headers.get("Authorization", "")
    expected = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
    return header == expected


def _make_handler(host: WebHost):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        # -- 基础 -----------------------------------------------------------
        def log_message(self, fmt, *args):  # noqa: A003
            pass  # 静默默认访问日志（重要的错误走 print）

        def _json(self, code: int, obj) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _forbid(self) -> None:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="DouYinSparkFlow"')
            self.send_header("Content-Length", "0")
            self.end_headers()

        # -- 路由 -----------------------------------------------------------
        def do_GET(self):  # noqa: N802
            if not _check_auth(self):
                self._forbid()
                return
            path = self.path.split("?")[0]
            if path == "/api/events":
                self._sse()
                return
            # GET /api/<method>：无 payload 的桥调用（浏览器地址栏可直接访问）
            if path.startswith("/api/"):
                self._bridge_call(path[len("/api/"):], None)
                return
            if path in ("/", "/index.html"):
                self._file(DIST_DIR / "index.html")
                return
            # 静态资源（singlefile 一般全内联，这里兜底 /favicon 之类）
            name = Path(path).name
            candidate = DIST_DIR / name
            if candidate.is_file() and name != "index.html":
                self._file(candidate)
                return
            self._json(404, {"error": f"not found: {path}"})

        def do_POST(self):  # noqa: N802
            if not _check_auth(self):
                self._forbid()
                return
            path = self.path.split("?")[0]
            if not path.startswith("/api/") or path == "/api/events":
                self._json(404, {"error": f"not found: {path}"})
                return
            method = path[len("/api/"):].strip()
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else None
            except json.JSONDecodeError as exc:
                self._json(400, {"error": f"body 不是合法 JSON：{exc}"})
                return
            self._bridge_call(method, payload)

        def _bridge_call(self, method: str, payload) -> None:
            # 桥调用与事件泵都要 work_lock：profile_store 整表覆盖写不能并发
            with host._work_lock:
                response = host.bridge.call(method, payload)
            self._json(200, response)

        # -- 静态文件 ---------------------------------------------------------
        def _file(self, path: Path) -> None:
            if not path.is_file():
                self._json(404, {"error": f"not found: {path.name}"})
                return
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", _MIME.get(path.suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        # -- SSE ---------------------------------------------------------------
        def _sse(self) -> None:
            """事件流：桥事件以 `event: <name>\\ndata: <json>` 推送。

            心跳注释行保活（路由器/Nginx 的读超时一般 60s+）。
            """
            q = host.subscribe()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "keep-alive")
                # 关掉代理缓冲：SSE 必须逐块到达
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                # 先发一条连通确认（前端据此切换到 SSE 通道）
                self.wfile.write(b"event: ready\ndata: {}\n\n")
                self.wfile.flush()
                while not host._stop.is_set():
                    try:
                        event, data = q.get(timeout=10)
                        payload = json.dumps(data, ensure_ascii=False, default=str)
                        chunk = f"event: {event}\ndata: {payload}\n\n"
                        self.wfile.write(chunk.encode("utf-8"))
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass  # 页面关了
            finally:
                host.unsubscribe(q)

    return Handler


def main() -> int:
    return WebHost().serve_forever()


if __name__ == "__main__":
    raise SystemExit(main())

#!/bin/bash
set -euo pipefail

# Web 模式专用入口：起 HTTP 服务（界面 + 桥 API + SSE），浏览器直接访问。
#
#   docker compose 里 LAUNCH_MODE=web 即进入本入口。
#
# 环境变量：
#   WEB_HOST       监听地址（默认 0.0.0.0）
#   WEB_PORT       监听端口（默认 8000）
#   WEB_USER       Basic Auth 用户名（与 WEB_PASSWORD 同设才启用）
#   WEB_PASSWORD   Basic Auth 密码 —— 挂公网/路由器转发时务必设置！
#
# 与 cron 模式的区别：本模式常驻（前台进程），cron 定时跑任务的功能
# 由调度器接管 —— 界面里点「运行」/改执行时间都会同步本容器的注册。
# 任务在容器内直接跑（有自带 Chromium）。

CONFIG_ENV_PATH="/app/.env"
CONFIG_SOURCE="${CONFIG_SOURCE:-/app/config-mounted/.env}"
# .env 的持久层：放数据卷（APP_DATA_DIR），保存配置的原子替换发生在卷内，
# 容器删除/重建都不丢。启动时若卷里还没有就从 CONFIG_SOURCE 播种。
DATA_ENV="${APP_DATA_DIR:-/app/data}/.env"

mkdir -p "$(dirname "$DATA_ENV")"
if [[ ! -f "$DATA_ENV" && -f "$CONFIG_SOURCE" ]]; then
  cp "$CONFIG_SOURCE" "$DATA_ENV"
  echo "[web] .env 已从 $CONFIG_SOURCE 播种到数据卷 $DATA_ENV"
fi

# /app/.env（主程序读的位置）软链到数据卷：env_store 的原子替换写在卷内。
# 若上一轮保存已把它变成实体文件（升级场景），搬进数据卷再重建软链。
if [[ -f "$DATA_ENV" ]]; then
  if [[ -f "$CONFIG_ENV_PATH" && ! -L "$CONFIG_ENV_PATH" ]]; then
    cp "$CONFIG_ENV_PATH" "$DATA_ENV" 2>/dev/null || true
    rm -f "$CONFIG_ENV_PATH"
  fi
  ln -sfn "$DATA_ENV" "$CONFIG_ENV_PATH"
  echo "[web] /app/.env -> $DATA_ENV（数据卷，保存配置原子替换且持久化）"
elif [[ ! -f "$CONFIG_ENV_PATH" && -f "$CONFIG_SOURCE" ]]; then
  ln -sfn "$CONFIG_SOURCE" "$CONFIG_ENV_PATH"
  echo "[web] /app/.env -> $CONFIG_SOURCE（只读挂载，界面里保存配置需改用数据卷）"
fi

if [[ -f "$CONFIG_ENV_PATH" ]]; then
  # 与 cron 入口一致：把 .env 合并进进程环境（主任务读 TASKS/COOKIES_*）。
  # 优先级：.env 只补「容器环境里没有的键」—— WEB_USER/WEB_PASSWORD/WEB_PORT
  # 这类 compose 里显式设置的安全配置不会被 .env 里的旧值覆盖。
  python - <<'PY'
import os
import shlex
from dotenv import dotenv_values

file_vars = {k: v for k, v in dotenv_values("/app/.env").items() if v is not None}
merged = {k: v for k, v in file_vars.items() if k not in os.environ or not os.environ[k]}
if os.environ.get("TZ"):
    merged.pop("TZ", None)

with open('/etc/douyin-spark-flow.env', 'w', encoding='utf-8') as f:
    for key, value in merged.items():
        f.write(f'export {key}={shlex.quote(value)}\n')
PY
  # 只 source，不覆盖容器里已有的 WEB_* 设置
  set -a
  # shellcheck disable=SC1091
  source /etc/douyin-spark-flow.env
  set +a
else
  echo "[web] 提示：未找到 $CONFIG_ENV_PATH —— 界面可打开，但任务需要先配置账号" >&2
fi

export TZ="${TZ:-Asia/Shanghai}"
echo "[web] timezone: ${TZ}"
echo "[web] auth: $([[ -n "${WEB_USER:-}" && -n "${WEB_PASSWORD:-}" ]] && echo "enabled (user: ${WEB_USER})" || echo "disabled —— 挂公网前请设置 WEB_USER/WEB_PASSWORD")"

exec python -m app.web.webserver

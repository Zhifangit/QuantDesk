#!/usr/bin/env bash
# QuantDesk 启动脚本（Linux / macOS；Windows 用 start_quantdesk.bat）
# 用法：
#   ./run.sh              前台启动（日志直接打屏）
#   ./run.sh --daemon     后台启动，日志写 data/quantdesk.out
#   ./run.sh --stop       停止后台实例
# 环境变量：
#   QUANTDESK_HOST  默认 127.0.0.1；云服务器要给外部访问就设 0.0.0.0（请自行评估风险）
#   QUANTDESK_PORT  默认 4917
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
export PYTHONIOENCODING=utf-8
export QUANTDESK_HOST="${QUANTDESK_HOST:-127.0.0.1}"
export QUANTDESK_PORT="${QUANTDESK_PORT:-4917}"
URL="http://127.0.0.1:${QUANTDESK_PORT}"
PIDFILE="data/quantdesk.pid"
mkdir -p data

case "${1:-}" in
  --stop)
    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
      kill "$(cat "$PIDFILE")" && rm -f "$PIDFILE" && echo "[QuantDesk] 已停止"
    else
      echo "[QuantDesk] 未在运行"
    fi
    exit 0
    ;;
  --daemon)
    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
      echo "[QuantDesk] 已在运行 → $URL"; exit 0
    fi
    nohup "$PY" -X utf8 app.py > data/quantdesk.out 2>&1 &
    echo $! > "$PIDFILE"
    echo "[QuantDesk] 后台启动 PID $(cat "$PIDFILE")，等待就绪..."
    ;;
  *)
    # v3 审计修（P1）：旧版无默认分支——裸跑 ./run.sh 不 exec 任何进程，直接进等待循环
    # 80 秒后报「启动失败」。补默认分支：前台启动（日志直接打屏）。
    exec "$PY" -X utf8 app.py
    ;;
esac

# 等 /healthz 就绪（冷启动要 import akshare，20 秒内连不上属正常）
for i in $(seq 1 40); do
  if curl -fsS -m 3 "$URL/healthz" >/dev/null 2>&1; then
    echo "[QuantDesk] 就绪 → $URL"
    echo "[QuantDesk] LLM 状态：$(curl -fsS -m 5 "$URL/api/llm" 2>/dev/null | head -c 200)"
    exit 0
  fi
  sleep 2
done

echo "[QuantDesk] 启动失败或超时，日志见 data/quantdesk.out" >&2
exit 1
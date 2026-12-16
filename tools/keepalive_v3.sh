#!/usr/bin/env bash
# QuantDesk v3 常驻守护：每 15 秒检查 3001/3002 端口，掉了立即用 setsid 拉起。
# 关键：设 QD_NO_KEEPALIVE=1 关闭 app.py 内置 keepalive，避免双重守护抢端口。
# 本脚本自身用 nohup+setsid 启动，脱离工具会话常驻（PPID=1）。
PY=/root/.pyenv/versions/3.11.1/bin/python3
BASE=/workspace/QuantDeskV3
LOG="$BASE/data/keepalive_v3.log"
cd "$BASE" || exit 1
interval=15
while true; do
  ts=$(date '+%F %T')
  if ! ss -ltn 2>/dev/null | grep -q ':3001 '; then
    echo "$ts 3001 掉了，拉起..." >> "$LOG"
    setsid env QUANTDESK_HOST=0.0.0.0 QUANTDESK_PORT=3001 QD_NO_KEEPALIVE=1 "$PY" -X utf8 app.py \
      >> "$LOG" 2>&1 < /dev/null &
  fi
  if ! ss -ltn 2>/dev/null | grep -q ':3002 '; then
    echo "$ts 3002 掉了，拉起..." >> "$LOG"
    setsid env QUANTDESK_HOST=0.0.0.0 QUANTDESK_PORT=3002 QD_NO_KEEPALIVE=1 "$PY" -X utf8 app.py \
      >> "$LOG" 2>&1 < /dev/null &
  fi
  sleep "$interval"
done

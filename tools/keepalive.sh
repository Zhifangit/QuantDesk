#!/usr/bin/env bash
# QuantDesk 常驻守护：每 15 秒检查 3000/4917 端口，掉了立即拉起。
# 用 setsid 让每个服务进程脱离任何终端会话（PPID=1、无 tty），
# 这样工具会话/终端断开时不会带走服务——这是反复"打不开"的根因。
PY=/root/.pyenv/versions/3.11.1/bin/python3
BASE=/workspace/QuantDesk
LOG="$BASE/data/keepalive.log"
interval=15
while true; do
  ts=$(date '+%F %T')
  if ! ss -ltn 2>/dev/null | grep -q ':3000 '; then
    echo "$ts 3000 掉了，拉起..." >> "$LOG"
    setsid env QUANTDESK_HOST=0.0.0.0 QUANTDESK_PORT=3000 "$PY" -X utf8 app.py \
      >> "$LOG" 2>&1 < /dev/null &
  fi
  if ! ss -ltn 2>/dev/null | grep -q ':4917 '; then
    echo "$ts 4917 掉了，拉起..." >> "$LOG"
    setsid env QUANTDESK_HOST=0.0.0.0 QUANTDESK_PORT=4917 "$PY" -X utf8 app.py \
      >> "$LOG" 2>&1 < /dev/null &
  fi
  sleep "$interval"
done

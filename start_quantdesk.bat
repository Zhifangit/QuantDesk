@echo off
rem QuantDesk 一键启动（v2：等待 /healthz 就绪后再开浏览器；加了 -Stop 停止）
rem 真正的逻辑在 start_quantdesk.ps1（UTF-8 BOM，避免中文乱码）
setlocal
cd /d "%~dp0"
if /i "%~1"=="-stop" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_quantdesk.ps1" -Stop
  exit /b 0
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_quantdesk.ps1"
exit /b %errorlevel%

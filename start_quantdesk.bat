@echo off
rem QuantDesk launcher (v3)
rem IMPORTANT: keep this file pure ASCII - cmd.exe parses it under the GBK
rem codepage and any non-ASCII byte can be mis-read as a command (garbled error).
rem All Chinese messages live in start_quantdesk.ps1 (UTF-8 with BOM).
setlocal
cd /d "%~dp0"
if /i "%~1"=="-stop" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_quantdesk.ps1" -Stop
  exit /b 0
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_quantdesk.ps1"
exit /b %errorlevel%

@echo off
rem QuantDesk helper CLI  (ASCII only: keep cmd encoding-safe)
rem Usage:
rem   qt check                data health check (read-only)
rem   qt fix-etf              refetch ETF history + split normalization
rem   qt rebuild-ledger       delete clean ledger rows and recompute T+1/T+5
rem   qt backup               copy quant.db to data\backup\
rem   qt vacuum               shrink database file
rem   qt prune-kline 5        keep only last N years of kline
rem   qt test                 run engine unit tests
setlocal
set "BASE=%~dp0"
rem Resolve python: env var, then bundled venv, then PATH, then a known portable copy.
set "PY=%QUANTDESK_PYTHON%"
if not "%PY%"=="" if exist "%PY%" goto :pydone
set "PY=%BASE%.venv\Scripts\python.exe"
if exist "%PY%" goto :pydone
set "PY=C:\TradingAgentsCN\vendors\python\python.exe"
if exist "%PY%" goto :pydone
set "PY=python"
:pydone

if /i "%~1"=="test" (
  rem v3 audit fix (P2-2): old list missed test_v23 / test_llm_multichannel / test_audit_1210
  rem (28 cases) while docs claim "qt test 76 cases all pass". Now runs all test files.
  "%PY%" -X utf8 "%BASE%tests\test_engine.py" || exit /b 1
  "%PY%" -X utf8 "%BASE%tests\test_analysis.py" || exit /b 1
  "%PY%" -X utf8 "%BASE%tests\test_v21.py" || exit /b 1
  "%PY%" -X utf8 "%BASE%tests\test_auction.py" || exit /b 1
  "%PY%" -X utf8 "%BASE%tests\test_v22.py" || exit /b 1
  "%PY%" -X utf8 "%BASE%tests\test_v23.py" || exit /b 1
  "%PY%" -X utf8 "%BASE%tests\test_llm_multichannel.py" || exit /b 1
  "%PY%" -X utf8 "%BASE%tests\test_audit_1210.py" || exit /b 1
  "%PY%" -X utf8 "%BASE%tests\test_signals.py" || exit /b 1
  "%PY%" -X utf8 "%BASE%tests\test_eypai.py" || exit /b 1
"%PY%" -X utf8 "%BASE%tests\test_market_temp.py" || exit /b 1
"%PY%" -X utf8 "%BASE%tests\test_risk_tags.py" || exit /b 1
"%PY%" -X utf8 "%BASE%tests\test_live_market.py" || exit /b 1
"%PY%" -X utf8 "%BASE%tests\test_concepts.py" || exit /b 1
  exit /b 0
)
if "%~1"=="" (
  echo Usage: qt check ^| fix-etf ^| rebuild-ledger ^| backup ^| vacuum ^| prune-kline N ^| expand-rs ^| week ^| month ^| test
  exit /b 1
)
"%PY%" -X utf8 "%BASE%maintain.py" %*
exit /b %errorlevel%

# -*- coding: utf-8 -*-
"""QuantDesk v3.2 跑批子进程入口（Windows 安全跑批）。

背景：akshare 依赖的 py_mini_racer(V8) 在 Windows 服务进程的工作线程里重复初始化会触发
[FATAL:partition_address_space.cc] Check failed: !IsConfigurablePoolInitialized()，
整个 app.py 进程被 abort，首页/接口全挂。v3.2 起，Windows 上 POST /api/run 由 app.py
spawn 本脚本（独立进程、主线程执行 run_pipeline）；即使子进程异常，FastAPI 服务也保持在线。

用法（由 app.py 自动调用，也可手动）：
    python -X utf8 run_paper_batch.py [postmarket|intraday] [1|0]
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import app  # noqa: E402

if __name__ == '__main__':
    session = sys.argv[1] if len(sys.argv) > 1 else 'postmarket'
    do_screen = True
    if len(sys.argv) > 2:
        try:
            do_screen = bool(int(sys.argv[2]))
        except Exception:
            do_screen = True
    app.run_pipeline(session, do_screen)

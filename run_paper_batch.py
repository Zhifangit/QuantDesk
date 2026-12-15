# -*- coding: utf-8 -*-
"""QuantDesk v4.1 模拟盘安全跑批入口（独立进程，避开服务线程里的 py_mini_racer V8 崩溃）。

用法（在 paper_v41 目录）：
    C:\TradingAgentsCN\vendors\python\python.exe -X utf8 run_paper_batch.py
可选参数：postmarket（默认）/ intraday。
注意：服务（app.py）保持运行；本脚本只写同一个 data/quant.db，完成后刷新页面即可。
"""
import os, sys
BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE); sys.path.insert(0, BASE)
import app
if __name__ == '__main__':
    session = sys.argv[1] if len(sys.argv) > 1 else 'postmarket'
    app.run_pipeline(session, True)
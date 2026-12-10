# -*- coding: utf-8 -*-
"""暂存实例启动器（只用于本地双端口验证，不参与生产）"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

import uvicorn

import app as app_mod

if __name__ == '__main__':
    uvicorn.run(app_mod.app, host='127.0.0.1', port=4918, log_level='info')

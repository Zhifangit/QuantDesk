# -*- coding: utf-8 -*-
"""QuantDesk 看门狗：定时检查 /healthz，服务不可达且无进程时自动拉起"""
import datetime
import os
import subprocess
import sys
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
URL = 'http://127.0.0.1:4917/healthz'
LOG = os.path.join(BASE, 'data', 'watchdog.log')
INTERVAL = 120          # 检查间隔（秒）
CREATE_NO_WINDOW = 0x08000000


def _append(path, text):
    """追加写文件（失败吞掉）。多处调用统一走这里。"""
    try:
        with open(path, 'a', encoding='utf-8') as f:
            f.write(text)
    except Exception:
        pass


def log(msg):
    _append(LOG, '%s %s\n' % (datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg))


def healthy():
    try:
        with urllib.request.urlopen(URL, timeout=5) as r:
            return r.status == 200
    except Exception:
        return False


def service_proc_alive():
    """是否存在 QuantDesk app.py 进程（启动宽限期内不误拉起）"""
    ps = ("(Get-CimInstance Win32_Process -Filter \"Name like '%python%'\" "
          "-ErrorAction SilentlyContinue | "
          "Where-Object { $_.CommandLine -like '*QuantDesk*app.py*' } | "
          "Measure-Object).Count")
    try:
        out = subprocess.run(['powershell', '-NoProfile', '-Command', ps],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        return out.isdigit() and int(out) > 0
    except Exception:
        return False


def start_service():
    # 日志用追加模式（保留崩溃现场），data/ 目录先创建。
    py = sys.executable
    pyw = py[:-len('python.exe')] + 'pythonw.exe' if py.lower().endswith('python.exe') else py
    if not os.path.exists(pyw):
        pyw = py
    env = dict(os.environ,
               PYTHONIOENCODING='utf-8',
               QUANTDESK_HOST='127.0.0.1',
               QUANTDESK_PORT='4917')
    os.makedirs(os.path.join(BASE, 'data'), exist_ok=True)
    with open(os.path.join(BASE, 'data', 'stdout.log'), 'a') as fo, \
            open(os.path.join(BASE, 'data', 'stderr.log'), 'a') as fe:
        subprocess.Popen([pyw, '-X', 'utf8', os.path.join(BASE, 'app.py')],
                         cwd=BASE, env=env, stdout=fo, stderr=fe,
                         creationflags=CREATE_NO_WINDOW)
    log('服务不可达且无进程 → 已自动拉起')


def main():
    log('看门狗启动（间隔 %ds）' % INTERVAL)
    while True:
        time.sleep(INTERVAL)
        if healthy():
            continue
        if service_proc_alive():
            log('healthz 不可达但进程在（启动中？），本轮跳过')
            continue
        try:
            start_service()
        except Exception as e:
            log('自动拉起失败: %s' % str(e))


if __name__ == '__main__':
    main()
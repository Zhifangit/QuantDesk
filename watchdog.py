# -*- coding: utf-8 -*-
"""QuantDesk 看门狗：定时检查 /healthz，服务不可达且无进程时自动拉起"""
import datetime
import os
import subprocess
import sys
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
PORT = 4917
URL = 'http://127.0.0.1:%d/healthz' % PORT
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
    """探测服务是否活着。
    v4（2026-12-13）：改探首页 `/`，不再探 `/healthz`。
    原因：healthz 会真打 LLM 通道探活（首次冷启动实测 12.7s），看门狗 5s 超时必然
    误判「不可达」，然后每轮都去查进程——这是弹窗高频的真正元凶。
    首页是静态响应（实测 3ms），足以证明进程在服务。"""
    import socket
    try:
        s = socket.create_connection(('127.0.0.1', PORT), timeout=8)
    except Exception:
        return False
    try:
        s.settimeout(8)
        s.sendall(b'GET / HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n')
        # 只读首个数据包：状态行必在其中，避免服务端 keep-alive 导致 recv 阻塞到超时
        head = s.recv(512)
        return head.startswith(b'HTTP/') and b' 200 ' in head.split(b'\r\n', 1)[0]
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def service_proc_alive():
    """是否存在 QuantDesk app.py 进程（启动宽限期内不误拉起）。
    v2（2026-12-13）：改用 psutil / 端口探测，零子进程。
    旧实现每次 spawn powershell，而 pythonw 无控制台会让 Windows 为其新建
    控制台窗口——每 2 分钟桌面弹一次黑框，正是这次要根治的问题。"""
    # 1) psutil 直接枚举（不创建任何子进程）
    try:
        import psutil
        for p in psutil.process_iter(['pid', 'cmdline']):
            try:
                cl = ' '.join(p.info['cmdline'] or [])
            except Exception:
                continue
            if 'app.py' in cl and 'QuantDesk' in cl:
                return True
        return False
    except Exception:
        pass
    # 2) 降级：端口在听 = 进程在（纯 socket，同样无窗口）
    import socket
    s = socket.socket()
    s.settimeout(1.5)
    try:
        s.connect(('127.0.0.1', PORT))
        return True
    except Exception:
        return False
    finally:
        s.close()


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
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0          # SW_HIDE
    with open(os.path.join(BASE, 'data', 'stdout.log'), 'a') as fo, \
            open(os.path.join(BASE, 'data', 'stderr.log'), 'a') as fe:
        subprocess.Popen([pyw, '-X', 'utf8', os.path.join(BASE, 'app.py')],
                         cwd=BASE, env=env, stdout=fo, stderr=fe,
                         startupinfo=si, creationflags=CREATE_NO_WINDOW)
    log('服务不可达且无进程 → 已自动拉起')


def main():
    log('看门狗启动（间隔 %ds）' % INTERVAL)
    miss = 0
    while True:
        time.sleep(INTERVAL)
        if healthy():
            if miss:
                log('服务已恢复（连续失败 %d 次后）' % miss)
            miss = 0
            continue
        miss += 1
        # 连续 2 轮不可达才判定异常，避免瞬时抖动（GC/密集IO）误拉起
        if miss < 2:
            continue
        if service_proc_alive():
            log('连续 %d 轮不可达但进程在，跳过拉起' % miss)
            continue
        try:
            start_service()
            miss = 0
        except Exception as e:
            log('自动拉起失败: %s' % str(e))


if __name__ == '__main__':
    main()
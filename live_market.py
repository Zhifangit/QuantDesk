# -*- coding: utf-8 -*-
"""盘中实时大盘（腾讯行情，30s 缓存）。

为什么需要：eypai 的情绪/主线/温度都在收盘后才更新（盘中刷新仍是上一交易日数据），
所以盘中不能拿昨天的情绪当今天的环境——这里单独取「今天实时指数涨跌」做修正。
"""
import time
import urllib.request

_UA = {'User-Agent': 'Mozilla/5.0'}
_CACHE = {'ts': 0.0, 'at': '', 'val': None}
IDX = [('sh000300', '沪深300'), ('sh000001', '上证指数'), ('sz399001', '深证成指')]


def index_now(timeout=6):
    """→ dict(ok, at, pct, idx={code:{name,pct,px}}) 或 None；30 秒缓存，避免批量调用重复请求"""
    if _CACHE['val'] is not None and time.time() - _CACHE['ts'] < 30:
        return dict(_CACHE['val'])
    syms = ','.join(c for c, _ in IDX)
    try:
        req = urllib.request.Request('https://qt.gtimg.cn/q=' + syms, headers=_UA)
        txt = urllib.request.urlopen(req, timeout=timeout).read().decode('gbk', 'ignore')
        out = {}
        for code, name in IDX:
            i = txt.find('v_' + code + '="')
            if i < 0:
                continue
            seg = txt[i + len(code) + 4: txt.find('"', i + len(code) + 4)]
            f = seg.split('~')
            if len(f) > 4:
                try:
                    cur, prev = float(f[3]), float(f[4])
                    if cur > 0 and prev > 0:
                        out[code] = dict(name=name, pct=round((cur / prev - 1) * 100, 2), px=cur)
                except Exception:
                    pass
        if out:
            val = dict(ok=True, at=time.strftime('%H:%M'),
                       pct=out.get('sh000300', {}).get('pct'), idx=out)
            _CACHE.update(ts=time.time(), val=val)
            return dict(val)
    except Exception:
        pass
    return None

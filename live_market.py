# -*- coding: utf-8 -*-
"""盘中实时大盘 + 盘中环境因子（腾讯行情，30s 缓存）。

为什么需要：eypai 的情绪/主线/温度都在收盘后才更新（盘中刷新仍是上一交易日数据），
所以盘中不能拿昨天的情绪当今天的环境——这里单独取「今天实时数据」算盘中环境因子。

两套因子（都走 eypai.market_factor(db, mode=...) 统一入口）：
- postmarket：盘后因子，源 emo_daily/eypai_daily，收盘定稿，用于盘后跑批/回测/台账；
- intraday：盘中因子，源实时指数/市场宽度/日内基差/成交动能，用于盘中重筛/重估。
盘中因子在盘中重筛时「替代」盘后因子，不叠加，避免昨日扣分与今日扣分重复。
"""
import time
import urllib.request

_UA = {'User-Agent': 'Mozilla/5.0'}
_CACHE = {'ts': 0.0, 'at': '', 'val': None}
# 五大指数：覆盖主板/创业板/科创板，用「涨跌幅%」口径（点位 scale 不同，不能加涨跌额）。
IDX = [('sh000300', '沪深300'), ('sh000001', '上证指数'), ('sz399001', '深证成指'),
       ('sz399006', '创业板指'), ('sh000688', '科创50')]

# 盘中因子进程内缓存（30s，和指数行情同频；screener 逐只调用不重复算）
_MF_CACHE = {'ts': 0.0, 'val': None}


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


def market_factor_intraday(db, timeout=6):
    """盘中环境因子 → (adj, reasons, meta)。

    四项（各约 -3~+3，总限幅 ±10，与盘后 market_factor 同量纲）：
      ① 指数动能：五大指数等权平均涨跌幅%   (>1.5 +3 / <-1.5 -3，线性)
      ② 市场宽度：spot 涨跌家数比          (>0.60 +3 / <0.30 -3，线性)
      ③ 日内基差：IF/IM 的 delta_day 均值   (>0 收敛 +2 / <-8 扩散 -2，线性)
      ④ 成交动能：实时成交额相对近5日全天均额按时间进度折算 (>1.2 +2 / <0.7 -2)
    盘中只做"环境微调"，不替代个股自身档位判定。
    meta 带 data_date/mode/at，供前端标注来源。
    """
    now = time.time()
    if _MF_CACHE['val'] is not None and now - _MF_CACHE['ts'] < 30:
        adj, why, meta = _MF_CACHE['val']
        return adj, list(why), dict(meta)

    adj = 0.0
    why = []
    idx = index_now(timeout=timeout)   # 30s 缓存的指数涨跌

    # ① 指数动能
    if idx and idx.get('idx'):
        pcts = [v['pct'] for v in idx['idx'].values() if v.get('pct') is not None]
        if pcts:
            avg = sum(pcts) / len(pcts)
            s = max(-3.0, min(3.0, avg / 1.5 * 3.0))
            adj += s
            why.append(f'指数均涨{avg:+.2f}%({s:+.1f})')

    # ② 市场宽度（spot 全市场涨跌家数比，剔除涨跌停/停牌噪声：pct==0 不计入分母）
    try:
        up = db.execute('SELECT COUNT(*) FROM spot WHERE pct>0').fetchone()[0]
        down = db.execute('SELECT COUNT(*) FROM spot WHERE pct<0').fetchone()[0]
        if up + down > 0:
            ratio = up / (up + down)
            s = max(-3.0, min(3.0, (ratio - 0.45) / 0.25 * 3.0))
            adj += s
            why.append(f'涨跌家数比{ratio * 100:.0f}%({s:+.1f})')
    except Exception:
        pass

    # ③ 日内基差（ext_json.basis_conv，分钟级；delta_day>0 表示贴水收敛/升水，偏多）
    try:
        import eypai as _ey
        bc = _ey.get_ext(db, 'basis_conv') or {}
        dd = []
        for k in ('IF', 'IM'):
            v = (bc.get('by_sym') or {}).get(k) or {}
            if v.get('ok') and v.get('delta_day') is not None:
                dd.append(float(v['delta_day']))
        if dd:
            b = sum(dd) / len(dd)
            s = max(-2.0, min(2.0, b / 8.0 * 2.0))
            adj += s
            why.append(f'基差日内{b:+.1f}({s:+.1f})')
    except Exception:
        pass

    # ④ 成交动能：当日 spot 成交额之和 vs 近5日全天均额 × 时间进度。
    # 时间进度按 09:30~15:00 的 240 分钟线性折算，早盘只占小部分，避免误判"极缩"。
    try:
        # spot.amount 单位是「元」；emo_daily.amt 单位是「万亿元」。统一折算成万亿。
        today_amt = (db.execute('SELECT COALESCE(SUM(amount),0) FROM spot WHERE amount>0').fetchone()[0] or 0) / 1e12
        hist_amt = [r[0] for r in db.execute(
            'SELECT amt FROM emo_daily ORDER BY date DESC LIMIT 5').fetchall() if r[0]]
        nowt = time.localtime()
        mins = nowt.tm_hour * 60 + nowt.tm_min
        elapsed = max(1, min(240, mins - 570 if mins < 840 else 240 + (mins - 840) // 3))
        # 09:30=570 起，11:30=690(120min)，13:00=780 继续到 15:00=900(240min)
        if 570 <= mins <= 690:
            elapsed = mins - 570
        elif 780 <= mins <= 900:
            elapsed = 120 + (mins - 780) / 2.0
        elif 690 < mins < 780:
            elapsed = 120
        else:
            elapsed = 240  # 盘后/盘前不据此扣分
        if hist_amt and elapsed > 0 and 570 <= mins <= 900:
            base_amt = sum(hist_amt) / len(hist_amt) * (elapsed / 240.0)
            if base_amt > 0:
                ratio = today_amt / base_amt
                s = max(-2.0, min(2.0, (ratio - 1.0) * 2.0))
                adj += s
                why.append(f'成交进度{ratio:.2f}倍({s:+.1f})')
    except Exception:
        pass

    adj = max(-10.0, min(10.0, adj))
    adj = round(adj, 1)
    meta = dict(mode='intraday', data_date=time.strftime('%Y-%m-%d'),
                at=idx.get('at') if idx else time.strftime('%H:%M'), source='实时指数/宽度/基差/成交')
    _MF_CACHE.update(ts=now, val=(adj, list(why), dict(meta)))
    return adj, why, meta

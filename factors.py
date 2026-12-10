# -*- coding: utf-8 -*-
"""因子服务 v2：RS 相对强度（Minervini）+ 大盘 β + 行业 β，统一一处实现

v1 的问题
- 因子计算散在 app.py 里（约 150 行），rescreen 又抄了一份，阈值兜底不同、逐步漂移
- RS 全域缓存无锁，rescreen 6 线程并发时会重复构建
v2
- 集中到本模块，app.py / screener.py 共用；RS 缓存加锁，按基准日失效
- compute_factors 返回 {mkt, ind, rs, why[], score_adj, rs_data}，任何一路失败降级为 0
- 阈值判断由调用方用 score_raw；score_adj 仅用于展示与排序
"""
import os
import threading

import quantdb as qdb

LOG = lambda msg: None

_RS_CACHE = {'key': None, 'data': {}, 'sorted': None, 'lock': threading.Lock()}

# v3 审计修（RS 可复现）：RS 全域原为「本地 kline 里 ≥125 根的票」——随库积累漂移，
# 新实例与老实例百分位不同 → 满仓/轻仓漂移。改为随部署包发布的固定清单 rs_universe.txt，
# 任何实例都在同一清单上算百分位。清单缺失/空时回退旧行为（向后兼容）。
_RS_UNIVERSE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rs_universe.txt')
_RS_UNI_CACHE = {'codes': None}


def rs_universe_codes():
    """RS 固定全域清单（一行一个代码）。缺失/空返回 [] → rs_rating 回退旧行为。"""
    if _RS_UNI_CACHE['codes'] is None:
        try:
            with open(_RS_UNIVERSE_FILE, encoding='utf-8') as f:
                _RS_UNI_CACHE['codes'] = [ln.strip() for ln in f if ln.strip()]
        except Exception:
            _RS_UNI_CACHE['codes'] = []
    return _RS_UNI_CACHE['codes']


def set_logger(fn):
    global LOG
    LOG = fn


# ---------------- 沪深300 基准 ----------------
def sync_bench(db):
    try:
        import akshare as ak
        import datalayer
        df = datalayer._call(ak.stock_zh_index_daily, 20, symbol='sh000300')
        rows = [(str(r['date'])[:10], float(r['close'])) for _, r in df.iterrows()][-600:]
        db.executemany('INSERT OR REPLACE INTO bench_daily(date, close) VALUES(?,?)', rows)
        db.commit()
        LOG(f'基准同步: 沪深300 {len(rows)}条')
        return len(rows)
    except Exception as e:
        LOG(f'基准同步失败(忽略): {str(e)[:80]}')
        return 0


def _bench_ret(db, days):
    rows = db.execute('SELECT close FROM bench_daily ORDER BY date DESC LIMIT ?',
                      (days + 1,)).fetchall()
    if len(rows) < days + 1 or not rows[-1]['close']:
        return None
    return (rows[0]['close'] / rows[-1]['close'] - 1) * 100


def rs_rating(db, code):
    """RS 评级 0~100：个股 vs 沪深300 超额收益(20/50/120日)在全域百分位，加权 4:3:3"""
    b = {d: _bench_ret(db, d) for d in (20, 50, 120)}
    if None in (b[20], b[50], b[120]):
        return None
    try:
        bdate = db.execute('SELECT MAX(date) FROM bench_daily').fetchone()[0]
    except Exception:
        return None
    if not bdate:
        return None
    with _RS_CACHE['lock']:
        if _RS_CACHE['key'] != bdate:
            uni = {}
            _uni = rs_universe_codes()
            if _uni:
                ph = ','.join('?' * len(_uni))
                codes = [r['code'] for r in db.execute(
                    f'SELECT code FROM kline WHERE code IN ({ph}) '
                    'GROUP BY code HAVING COUNT(*) >= 125', _uni)]
            else:
                codes = [r['code'] for r in db.execute(
                    'SELECT code FROM kline GROUP BY code HAVING COUNT(*) >= 125')]
            for cd in codes:
                rows = db.execute('SELECT close FROM kline WHERE code=? '
                                  'ORDER BY date DESC LIMIT 121', (cd,)).fetchall()
                if len(rows) < 121:
                    continue
                px = [r['close'] for r in rows]
                if not all(px):
                    continue
                try:
                    uni[cd] = ((px[0] / px[20] - 1) * 100 - b[20],
                               (px[0] / px[50] - 1) * 100 - b[50],
                               (px[0] / px[120] - 1) * 100 - b[120])
                except Exception:
                    continue
            # v2.2：预排序一次并缓存；RS 全域扩到 3000+ 后，逐只排序会拖慢筛选（300 只×3 次排序）
            _RS_CACHE.update({'key': bdate, 'data': uni,
                              'sorted': (sorted(x[0] for x in uni.values()),
                                         sorted(x[1] for x in uni.values()),
                                         sorted(x[2] for x in uni.values()))})
        uni = _RS_CACHE['data']
    if code not in uni or len(uni) < 30:
        return None
    import bisect
    s20, s50, s120 = _RS_CACHE['sorted']
    prank = lambda s, v: bisect.bisect_left(s, v) / len(s) * 100
    r20, r50, r120 = uni[code]
    rating = round(0.4 * prank(s20, r20) + 0.3 * prank(s50, r50) + 0.3 * prank(s120, r120))
    return dict(rs20=round(r20, 1), rs50=round(r50, 1), rs120=round(r120, 1),
                rs_rating=rating, universe=len(uni))


def rs_adj_of(rs):
    if not rs:
        return 0
    v = rs['rs_rating']
    if v >= 80:
        return 3
    if v >= 70:
        return 2
    if v < 20:
        return -3
    if v < 30:
        return -2
    return 0


# ---------------- 组合因子 ----------------
def compute_factors(db, code):
    """{mkt, ind, rs, why[], score_adj, rs_data}；三路因子都只读库，不发网络请求（可批量调用）"""
    out = dict(mkt=0, ind=0, rs=0, why=[], rs_data=None, score_adj=0.0, mkt_ok=True)
    try:
        import eypai as eypai_mod
        mf, why = eypai_mod.market_factor(db)
        out['mkt'] = mf
        out['mkt_ok'] = not (mf == 0 and why and '罗盘无数据' in why)
        if why:
            out['why'].append('大盘%+d: %s' % (mf, '；'.join(why)))
    except Exception as e:
        out['mkt_ok'] = False
        LOG(f'{code}: 大盘因子失败(忽略) {str(e)[:60]}')
    try:
        import gelhon as gelhon_mod
        ia, why = gelhon_mod.ind_factor(db, code)
        out['ind'] = ia
        if why:
            out['why'].append('行业%+d: %s' % (ia, '；'.join(why)))
    except Exception as e:
        LOG(f'{code}: 行业因子失败(忽略) {str(e)[:60]}')
    try:
        rs = rs_rating(db, code)
        if rs:
            out['rs_data'] = rs
            out['rs'] = rs_adj_of(rs)
            if out['rs']:
                out['why'].append(f'RS评级{rs["rs_rating"]}({rs["rs20"]:+.0f}/{rs["rs50"]:+.0f}/'
                                  f'{rs["rs120"]:+.0f}%) {out["rs"]:+d}')
    except Exception as e:
        LOG(f'{code}: RS计算失败(忽略) {str(e)[:60]}')
    out['score_adj'] = round(out['mkt'] + out['ind'] + out['rs'], 1)
    return out

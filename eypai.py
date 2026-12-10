# -*- coding: utf-8 -*-
"""鳄鱼罗盘集成：拉 eypai.net 大盘评级 + 龙头双榜 → eypai_daily 表
数据源（免登录 JSON）：
  https://www.eypai.net/eyupai_score_result_v8.json   大盘综合评级/风格/预警
  https://www.eypai.net/data/market_leader_live.json  龙头双榜（高标榜+主线池，带行业）
"""
import json
import urllib.request


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode('utf-8', 'ignore'))


def sync(db):
    """拉取并入库，返回 1/0"""
    sc = _get('https://www.eypai.net/eyupai_score_result_v8.json')
    leaders = []
    try:
        ld = _get('https://www.eypai.net/data/market_leader_live.json')
        for key in ('gaobiao', 'leader'):
            blk = (ld.get('styles') or {}).get(key) or {}
            for l in (blk.get('latest') or []):
                leaders.append(dict(code=str(l.get('code', ''))[-6:],
                                    name=l.get('name', ''), ind=l.get('ind', ''),
                                    lianban=l.get('lianban', 0), board=key))
    except Exception:
        pass
    inds = sorted({l['ind'] for l in leaders if l.get('ind')})
    db.execute(
        "INSERT OR REPLACE INTO eypai_daily"
        "(date,rate,total,full_avail,state,style,style_note,veto,veto_reason,warns,leader_inds,leaders) "
        "VALUES(:date,:rate,:total,:full_avail,:state,:style,:style_note,:veto,:veto_reason,:warns,:leader_inds,:leaders)",
        dict(date=sc.get('date'), rate=sc.get('rate'), total=sc.get('total'),
             full_avail=sc.get('full_available'), state=sc.get('state', ''),
             style=sc.get('e1_style', ''), style_note=sc.get('e1_note', ''),
             veto=int(bool(sc.get('veto'))), veto_reason=sc.get('veto_reason', ''),
             warns='；'.join(sc.get('soft_warns') or []),
             leader_inds='、'.join(inds),
             leaders=json.dumps(leaders, ensure_ascii=False)))
    db.commit()
    return 1


def get_latest(db):
    r = db.execute("SELECT * FROM eypai_daily ORDER BY date DESC LIMIT 1").fetchone()
    return dict(r) if r else None


_MF_CACHE = {'key': None, 'val': (0, [])}

def market_factor(db):
    """大盘环境因子：鳄鱼罗盘四信号 → 个股分数加减（限幅±10）
    ①综合得分率: ≥70%+5 / 40~70持平 / 20~40 -4 / <20或veto -8
    ②炸板率近1年分位: ≤25%+3 / ≥75%-3
    ③成交额分位: ≥60%+2 / ≤10%-2
    ④IF基差20日变化: ≥+10 +3 / ≤-10 -3
    v2：加进程内缓存（screener 会按 300 只候选逐只调用）
    返回 (adj, reasons)"""
    try:
        k1 = db.execute("SELECT MAX(date) FROM eypai_daily").fetchone()[0]
        k2 = db.execute("SELECT MAX(date) FROM emo_daily").fetchone()[0]
        key = (k1, k2)
    except Exception:
        key = None
    if key and _MF_CACHE['key'] == key:
        return _MF_CACHE['val']
    r = db.execute("SELECT rate, veto FROM eypai_daily ORDER BY date DESC LIMIT 1").fetchone()
    hist = [dict(x) for x in db.execute(
        "SELECT zbr, amt, if_basis FROM emo_daily ORDER BY date DESC LIMIT 260").fetchall()]
    if not r:
        _MF_CACHE.update({'key': key, 'val': (0, ['罗盘无数据'])})
        return 0, ['罗盘无数据']
    adj, why = 0, []
    if r['veto']:
        adj -= 8
        why.append('一票否决-8')
    elif r['rate'] is not None:
        if r['rate'] >= 70:
            adj += 5
            why.append(f'得分率{r["rate"]:.0f}%健康+5')
        elif r['rate'] < 40:
            d = -8 if r['rate'] < 20 else -4
            adj += d
            why.append(f'得分率{r["rate"]:.0f}%{d}')

    def _pct(key, v):
        vs = [h[key] for h in hist if h.get(key) is not None]
        if v is None or not vs:
            return None
        return 100.0 * sum(1 for x in vs if x <= v) / len(vs)

    if hist:
        z = _pct('zbr', hist[0].get('zbr'))
        if z is not None and z <= 25:
            adj += 3
            why.append(f'炸板率分位{z:.0f}%低+3')
        elif z is not None and z >= 75:
            adj -= 3
            why.append(f'炸板率分位{z:.0f}%高-3')
        a = _pct('amt', hist[0].get('amt'))
        if a is not None and a >= 60:
            adj += 2
            why.append(f'量能分位{a:.0f}%有量+2')
        elif a is not None and a <= 10:
            adj -= 2
            why.append(f'量能分位{a:.0f}%极缩-2')
        if (len(hist) > 20 and hist[0].get('if_basis') is not None
                and hist[20].get('if_basis') is not None):
            chg = hist[0]['if_basis'] - hist[20]['if_basis']
            if chg >= 10:
                adj += 3
                why.append(f'基差20日收敛{chg:+.0f}点+3')
            elif chg <= -10:
                adj -= 3
                why.append(f'基差20日扩散{chg:+.0f}点-3')
    adj = max(-10, min(10, adj))
    _MF_CACHE.update({'key': key, 'val': (adj, why)})
    return adj, why


def _g(ser, k, i):
    v = (ser.get(k) or [None] * (i + 1))[i] if i < len(ser.get(k) or []) else None
    return v


def sync_emo(db):
    """情绪时序(2015起) + 四品种期指基差(新浪主力-现货指数) → emo_daily，增量入库"""
    req = urllib.request.Request('https://www.eypai.net/data/emo_series.json',
                                 headers={'User-Agent': 'Mozilla/5.0'})
    j = json.loads(urllib.request.urlopen(req, timeout=25).read().decode('utf-8', 'ignore'))
    days = j['days']; ser = j['ser']; idx = j.get('idx') or {}
    last_db = db.execute("SELECT MAX(date) FROM emo_daily").fetchone()[0]
    start = 0 if not last_db else max(0, days.index(last_db)) if last_db in days else len(days)
    # 基差：只算最近 300 日（akshare 主力连续 + 现货指数日线）
    basis_map = {}
    try:
        import akshare as ak
        fut_map = {}
        for fut in ('IF0', 'IH0', 'IC0', 'IM0'):
            try:
                df = ak.futures_main_sina(symbol=fut)
                fut_map[fut] = {str(r['日期']): float(r['收盘价']) for _, r in df.tail(320).iterrows()}
            except Exception:
                pass
        spot_map = {}
        for key, code in (('IF', 'sh000300'), ('IH', 'sh000016'), ('IC', 'sh000905'), ('IM', 'sh000852')):
            try:
                df = ak.stock_zh_index_daily(symbol=code)
                spot_map[key] = {str(r['date']): float(r['close']) for _, r in df.tail(320).iterrows()}
            except Exception:
                pass
        for d in days[-320:]:
            row = {}
            for key in ('IF', 'IH', 'IC', 'IM'):
                f = fut_map.get(key + '0', {}).get(d)
                s = spot_map.get(key, {}).get(d)
                if f is not None and s is not None:
                    row[key.lower() + '_basis'] = round(f - s, 2)
            basis_map[d] = row
    except Exception:
        pass
    n = 0
    for i in range(start, len(days)):
        d = days[i]
        b = basis_map.get(d, {})
        ix = idx.get(d) or {}
        db.execute(
            "INSERT OR REPLACE INTO emo_daily(date,red,green,zt,dt,zb,zbr,lb,lb4,maxboard,yizi,amt,jinji,med,hs300,if_basis,im_basis) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (d, _g(ser, 'red', i), _g(ser, 'green', i), _g(ser, 'zt', i), _g(ser, 'dt', i),
             _g(ser, 'zb', i), _g(ser, 'zbr', i), _g(ser, 'lb', i), _g(ser, 'lb4', i),
             _g(ser, 'maxboard', i), _g(ser, 'yizi', i), _g(ser, 'amt', i), _g(ser, 'jinji', i),
             _g(ser, 'med', i), ix.get('hs300'), b.get('if_basis'), b.get('im_basis')))
        n += 1
    db.commit()
    return n
# -*- coding: utf-8 -*-
"""鳄鱼罗盘集成：拉 eypai.net 大盘评级 + 龙头双榜 → eypai_daily 表
数据源（免登录 JSON）：
  https://www.eypai.net/eyupai_score_result_v8.json   大盘综合评级/风格/预警
  https://www.eypai.net/data/market_leader_live.json  龙头双榜（高标榜+主线池，带行业）
"""
import datetime
import json
import urllib.request


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode('utf-8', 'ignore'))


# 扩展数据端点（公开 JSON，免登录）：name 固定入库 ext_json
EXT_ENDPOINTS = (
    ('sentiment', 'data/sentiment.json'),
    ('mainline', 'data/mainline_daily.json'),
    ('basis_conv', 'data/basis_conv.json'),
    ('event_cal', 'data/event_cal.json'),
    ('tech_linkage', 'data/tech_linkage_daily.json'),
    ('etf_share', 'data/etf_share_summary.json'),
    ('score', 'eyupai_score_result_v8.json'),
)


def _payload_date(payload):
    """从 payload 提取数据日（各端点字段名不一）；取不到则用今天"""
    if isinstance(payload, dict):
        for k in ('date', 'day', 'trade_date'):
            v = payload.get(k)
            if v:
                return str(v)[:10]
    return datetime.date.today().isoformat()


def sync_ext(db, sc=None):
    """拉 7 个公开 JSON → ext_json（逐个 try/except，失败跳过不阻塞）
    sc 传入已拉取的 score_result_v8 时复用，避免重复请求。返回成功条数。"""
    now = datetime.datetime.now().isoformat(timespec='seconds')
    ok = 0
    for name, path in EXT_ENDPOINTS:
        try:
            payload = sc if (name == 'score' and sc is not None) \
                else _get('https://www.eypai.net/' + path)
            db.execute('INSERT OR REPLACE INTO ext_json(name,date,payload,updated) '
                       'VALUES(?,?,?,?)',
                       (name, _payload_date(payload),
                        json.dumps(payload, ensure_ascii=False), now))
            ok += 1
        except Exception:
            continue
    db.commit()
    return ok


def get_ext(db, name):
    """读扩展 JSON：取该 name 最新 date 的 payload（dict|None）"""
    try:
        r = db.execute('SELECT payload FROM ext_json WHERE name=? '
                       'ORDER BY date DESC LIMIT 1', (name,)).fetchone()
        if not r or not r['payload']:
            return None
        return json.loads(r['payload'])
    except Exception:
        return None


def leaders_full(db):
    """龙头双榜全字段（含 zt10/nh_days/score/alive）→ list"""
    try:
        r = db.execute('SELECT leaders FROM eypai_daily ORDER BY date DESC LIMIT 1').fetchone()
        if not r or not r['leaders']:
            return []
        v = json.loads(r['leaders'])
        return v if isinstance(v, list) else []
    except Exception:
        return []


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
                                    lianban=l.get('lianban', 0), board=key,
                                    zt10=l.get('zt10'), nh_days=l.get('nh_days'),
                                    score=l.get('score'), alive=l.get('alive')))
    except Exception:
        pass
    inds = sorted({l['ind'] for l in leaders if l.get('ind')})
    db.execute(
        "INSERT OR REPLACE INTO eypai_daily"
        "(date,rate,total,full_avail,state,style,style_note,veto,veto_reason,warns,leader_inds,leaders,"
        "vix_mild,lhb_warn) "
        "VALUES(:date,:rate,:total,:full_avail,:state,:style,:style_note,:veto,:veto_reason,:warns,"
        ":leader_inds,:leaders,:vix_mild,:lhb_warn)",
        dict(date=sc.get('date'), rate=sc.get('rate'), total=sc.get('total'),
             full_avail=sc.get('full_available'), state=sc.get('state', ''),
             style=sc.get('e1_style', ''), style_note=sc.get('e1_note', ''),
             veto=int(bool(sc.get('veto'))), veto_reason=sc.get('veto_reason', ''),
             warns='；'.join(sc.get('soft_warns') or []),
             leader_inds='、'.join(inds),
             leaders=json.dumps(leaders, ensure_ascii=False),
             vix_mild=int(bool(sc.get('vix_mild'))),
             lhb_warn=int(bool(sc.get('_lhb_warn')))))
    db.commit()
    sync_ext(db, sc=sc)   # 扩展端点顺带拉取（score 复用已拉的 sc，不重复请求）
    return 1


def get_latest(db):
    r = db.execute("SELECT * FROM eypai_daily ORDER BY date DESC LIMIT 1").fetchone()
    return dict(r) if r else None


_MF_CACHE = {'key': None, 'val': (0, [])}

def market_factor(db, mode='postmarket'):
    """大盘环境因子 → (adj, reasons)，限幅±10。两种口径：

    - mode='postmarket'（默认，行为与历史完全一致）：鳄鱼罗盘四信号，收盘定稿。
      ①综合得分率 ≥70%+5/20~40-4/<20或veto-8 ②炸板率分位 ③成交额分位 ④IF基差20日变化。
      用于盘后跑批/回测/台账。
    - mode='intraday'：委托 live_market.market_factor_intraday，取实时指数/宽度/日内基差/
      成交动能。用于盘中重筛/重估。盘中重筛时用它「替代」盘后因子，不叠加。
    返回始终是二元组 (adj, reasons)，下游零改动。"""
    if mode == 'intraday':
        try:
            import live_market as _lm
            adj, why, meta = _lm.market_factor_intraday(db)
            tag = f"[盘中因子 {meta.get('at', '')}·实时]"
            return adj, ([tag] + list(why))
        except Exception:
            # 盘中因子任何异常都不阻断，退回中性 0（宁可不调，也不拿昨日因子误伤）
            return 0, ['盘中因子不可用·不调整']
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
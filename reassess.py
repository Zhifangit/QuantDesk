# -*- coding: utf-8 -*-
"""盘中重估：现价 + 时点修正量能 + 位置×强弱 三维确认（全交易时段有效）"""
import datetime

import engine
import quantdb as qdb
import signals

WINDOW = ((9, 30), (11, 30)), ((13, 0), (15, 0))   # 盘中重估：现价实时评估，全交易时段有效



def _f(x, d=0.0):
    try:
        return float(x)
    except Exception:
        return d

def _in_session(hm):
    """整个交易时段（9:30–15:00，含午休）；子窗口细节由调用方叠加。两处调用统一走这里。"""
    return (9 * 60 + 30) <= hm < (15 * 60)


def _window_text():
    """WINDOW 常量生成时段文案，避免硬编码漂移。"""
    return ' / '.join(f'{a[0]}:{a[1]:02d}–{b[0]}:{b[1]:02d}' for a, b in WINDOW)


def in_window(now=None):
    now = now or datetime.datetime.now()
    if not qdb.is_trading_day(now.date()):      # v3：节假日不出结论
        return False
    if now.weekday() >= 5:
        return False
    hm = (now.hour, now.minute)
    # v3：上界开区间，15:00:00 起不再算盘中时段（原 <= 会把 15:00:30 也算进去）
    return _in_session(hm[0] * 60 + hm[1]) and any(a <= hm < b for a, b in WINDOW)


def window_msg(now=None):
    now = now or datetime.datetime.now()
    _wt = _window_text()
    if in_window(now):
        return f'盘中重估时段（{_wt}）：现价 + 时点修正量能 + 位置强弱三维确认'
    return (f'当前 {now.strftime("%H:%M")} 不在盘中时段（仅 {_wt} 有效）：'
            f'非交易时间现价快照不更新')


# A 股日内成交量进度（累计占全天比例，经验 U 型曲线；用于把"盘中累计额"折成全天口径）
_CURVE = ((9, 30, 0.00), (10, 0, 0.20), (10, 30, 0.28), (11, 0, 0.35), (11, 30, 0.42),
          (13, 0, 0.42), (13, 30, 0.50), (14, 0, 0.60), (14, 30, 0.75), (15, 0, 1.00))


def _elapsed_frac(now=None):
    """当前时点已完成的全天成交量比例（0~1）；非交易时段返回 1.0"""
    now = now or datetime.datetime.now()
    hm = now.hour * 60 + now.minute
    if now.weekday() >= 5:
        return 1.0
    if not _in_session(hm):
        return 1.0
    if 11 * 60 + 30 < hm < 13 * 60:
        return 0.42
    prev = _CURVE[0]
    for cur in _CURVE[1:]:
        a, b = prev[0] * 60 + prev[1], cur[0] * 60 + cur[1]
        if hm <= b:
            span = max(b - a, 1)
            return round(prev[2] + (cur[2] - prev[2]) * (hm - a) / span, 4)
        prev = cur
    return 1.0


def time_adjusted_vr(amount_now, avg_amount_5d, now=None):
    """时点修正量能倍率：今日累计成交额 / (前5日均额 × 当前时点已完成比例)

    ≈1.0 = 与平日同步；≥1.5 = 明显放量；<0.8 = 缩量。数据缺失返回 None（不臆测）。
    """
    if not amount_now or not avg_amount_5d:
        return None
    frac = _elapsed_frac(now)
    if frac < 0.08:
        return None
    return round((amount_now / avg_amount_5d) / frac, 2)


def _spot_map(db=None):
    """改读缓存快照（竞价/再评估/重筛共用，避免一次页面加载拉两遍全市场）"""
    import datalayer
    if db is None:
        with datalayer.qdb.db_ctx() as _d:
            db = _d
    return datalayer.spot_map_cached(db)


def reassess_all(db, progress=None):
    valid = in_window()
    import engine as _engine
    conclusions = qdb.latest_conclusions(db, engine_version=_engine.VERSION)
    concl = {c['code']: c for c in conclusions}
    # v3.2.2 用户口径：盘中重估只重估「筛选榜」和「买入信号」两个榜，不再扫自选/持仓/预备池
    lt = qdb.latest_trade_date(db)
    top = qdb.get_screen_top(db, lt)
    picks = qdb.get_picks(db, lt)
    top_codes = [t['code'] for t in top]
    pick_codes = [p['code'] for p in picks]
    hot = []
    _seen = set()
    for _t in top:
        code = _t['code']
        c = concl.get(code)
        if c is None:
            c = dict(code=code, name=_t.get('name') or code, date=lt, session='postmarket',
                     level=_t.get('level') or '观望', action='', close_px=_t.get('price'),
                     buy_lo=None, buy_hi=None, sl=None, tp1=None, features='{}',
                     score_raw=_t.get('score'), score_adj=_t.get('score'), rr_now=None,
                     confidence=None, basalt_view='', risk=None, rationale='')
        else:
            c = dict(c)
        hot.append(c)
        _seen.add(code)
    for _p in picks:
        code = _p['code']
        if code in _seen:
            continue
        c = concl.get(code)
        if c is None:
            c = dict(code=code, name=_p.get('name') or code, date=lt, session='postmarket',
                     level='观望', action='', close_px=_p.get('price'),
                     buy_lo=None, buy_hi=None, sl=None, tp1=None, features='{}',
                     score_raw=_p.get('score'), score_adj=_p.get('score'), rr_now=None,
                     confidence=None, basalt_view='', risk=None, rationale='')
        else:
            c = dict(c)
        hot.append(c)
        _seen.add(code)
    # v2.3 专家团：reassess_vr30(×8粗调) → reassess_vr_thr(直接倍率，默认1.0，范围0.3~3.0)
    _vr_setting = qdb.get_number(db, 'reassess_vr_thr', 1.0)
    vr_ok = max(0.6, min(2.5, _vr_setting))
    vr_strong = round(vr_ok * 1.5, 2)
    thr_full_rr = qdb.get_number(db, 'thr_full_rr')
    thr_full_score = qdb.get_number(db, 'thr_full_score')
    # 持仓集合（真实持仓设置 + 模拟盘在手持仓）：供 price_verdict 的 is_holding
    holdings = set(x for x in (qdb.get_setting(db, 'holdings') or '').split(',') if x.strip())
    try:
        holdings |= {r['code'] for r in qdb.sim_holding(db)}
    except Exception:
        pass
    now = datetime.datetime.now()
    try:
        import live_market as _lm2
        _live2 = _lm2.index_now()
    except Exception:
        _live2 = None
    _idx2 = (_live2 or {}).get('pct')
    _today = now.date().isoformat()
    prev = {}
    for c in hot:
        rows = db.execute('SELECT amount FROM kline WHERE code=? AND date<? '
                          'ORDER BY date DESC LIMIT 5', (c['code'], _today)).fetchall()
        vals = [float(x['amount']) for x in rows if x['amount']]
        prev[c['code']] = (sum(vals) / len(vals)) if vals else None
    # 名字解析链：conclusions 无 name 列 → codes → spot → 代码兜底
    def _nm(code):
        for sql in ('SELECT name FROM codes WHERE code=?', 'SELECT name FROM spot WHERE code=?'):
            try:
                r = db.execute(sql, (code,)).fetchone()
                if r and r['name'] and r['name'] != code:
                    return r['name']
            except Exception:
                pass
        return code
    names = {c['code']: (c.get('name') or _nm(c['code'])) for c in hot}
    spot = _spot_map(db) if hot else {}
    def judge(c):
        code = c['code']
        # v7：与盘中重筛对齐的决策字段——同名同口径，前端两个页面共用一套决策卡
        _feat0 = {}
        try:
            import json as _json
            _feat0 = _json.loads(c.get('features') or '{}')
        except Exception:
            pass
        _detail0 = ' · '.join(f'{k}{_feat0[k]:.1f}/25' for k in ('trend','momentum','volume','position')
                              if isinstance(_feat0.get(k), (int, float)))
        row = dict(code=code, name=names.get(code, code), level=c['level'],
                   action=c.get('action'), sig_date=c['date'],
                   prev_close=c.get('close_px'), buy_lo=c.get('buy_lo'),
                   buy_hi=c.get('buy_hi'), sl=c.get('sl'), tp1=c.get('tp1'),
                   open_px=None, cur_px=None, vr30=None, verdict='无数据', note='',
                   window_ok=valid,
                   score=c.get('score_adj'), score_raw=c.get('score_raw'),
                   rr_now=c.get('rr_now'), conf=c.get('confidence'),
                   view=c.get('basalt_view'), risk=c.get('risk'),
                   rationale=c.get('rationale') or '', detail=_detail0)
        if not valid:
            row['verdict'] = '非评估时段'
            row['note'] = window_msg(now)
            return row
        # 纯现价判定：能拉现价就不看30分钟K，直接按现价评估——spot 实时价为准
        sp = spot.get(code)   # _spot_map 返回 {code: {price, pct}}
        if not sp or not sp.get('price'):
            # ETF 拉不到快照直接去掉（spot 源只覆盖个股，留着只显灰行）
            nm_ = names.get(code, code)
            if code.startswith(('58', '56', '15', '18')) or 'ETF' in nm_:
                return None
            row['note'] = '无现价快照（先点盘中重筛/盘后跑一轮刷新快照）'
            return row
        cur = float(sp['price'])
        pct = float(sp.get('pct') or 0)
        amt_now = float(sp.get('amount') or 0)
        vr = time_adjusted_vr(amt_now, prev.get(code), now)     # 时点修正量能倍率
        row.update(cur_px=cur, pct_chg=round(pct, 2), vr30=vr)
        # === 实时因子重估：用现价 cur 覆盖当日bar的close，重算特征/评分/价格区间 ===
        # 避免"涨跌幅用实时、RSI/位置/ATR停在跑批时点"的错配。追涨(v3)/反转(v4.1)都走各自 engine 口径。
        try:
            import json as _j2
            _f2 = _j2.loads(c.get('features') or '{}')
            _kl2 = qdb.get_kline(db, code, 400)
            if _kl2 and len(_kl2) >= engine.MIN_BARS:
                _last = _kl2[-1]
                _today_s = datetime.date.today().isoformat()
                # 用实时价覆盖/补一根今日bar（保留当日 high/low 包住 cur）
                if str(_last.get('date'))[:10] == _today_s:
                    _last['close'] = round(cur, 3)
                    _last['high'] = round(max(float(_last.get('high') or cur), cur), 3)
                    _last['low'] = round(min(float(_last.get('low') or cur), cur), 3)
                else:
                    _prev2 = cur / (1 + pct / 100.0) if pct > -99 else cur
                    _kl2 = list(_kl2) + [dict(
                        code=code, date=_today_s, open=round(_prev2, 3),
                        high=round(max(_prev2, cur), 3), low=round(min(_prev2, cur), 3),
                        close=round(cur, 3), volume=int(float(sp.get('amount') or 0) / max(cur, .01)))]
                _ff2 = engine.compute_features(_kl2)
                if _ff2:
                    # 盘中量能归一（与重筛/score_and_level同源）
                    try:
                        engine.normalize_intraday(_ff2)
                    except Exception:
                        pass
                    row['score_raw'] = round(_ff2.get('score_raw') or 0, 1)
                    row['score'] = round(_ff2.get('score_adj') or _ff2.get('score_raw') or 0, 1)
                    row['rsi6'] = round(_ff2.get('rsi6') or 0, 1)
                    row['pos60'] = round((_ff2.get('pos_in_60d') or 0) * 100, 1)
                    row['detail_live'] = ' · '.join(
                        f'{k}{_ff2.get("score_detail", {}).get(k, 0):.0f}/25'
                        for k in ('trend', 'momentum', 'volume', 'position'))
                    # 用实时特征重算价格区间（买区/止损/止盈），与重筛同口径
                    try:
                        _z2 = engine.price_zones(_ff2)
                        if _z2:
                            row['buy_lo'], row['buy_hi'] = _z2.get('buy_lo'), _z2.get('buy_hi')
                            row['sl'], row['tp1'] = _z2.get('sl'), _z2.get('tp1')
                    except Exception:
                        pass
        except Exception:
            pass
        # 结论里的 close_px 盘中可能是未完成 bar 的价，涨幅一律用快照的 pct（vs 真实昨收）
        # 价格区间优先用实时因子重算值（row），无重算则回退结论旧值
        sl = row.get('sl') if row.get('sl') is not None else c['sl']
        tp1 = row.get('tp1') if row.get('tp1') is not None else c['tp1']
        blo = row.get('buy_lo') if row.get('buy_lo') is not None else c['buy_lo']
        bhi = row.get('buy_hi') if row.get('buy_hi') is not None else c['buy_hi']
        rr_cur = ((tp1 - cur) / (cur - sl)) if (tp1 and sl and cur > sl) else None
        rr_txt = f'现价赔率{rr_cur:.1f}:1' if rr_cur else '赔率未知'
        if vr is None:
            vr_txt = '量能未知'
        else:
            vr_txt = (f'量能{vr:.1f}×' + ('放量' if vr >= vr_strong else ('正常' if vr >= vr_ok else '缩量'))
                      + f'（达标线{vr_ok:.1f}×）')
        head = f'现价{cur:.2f}({pct:+.2f}%)'
        lv = c['level']

        # v3：统一价格判定——五段矩阵（跌破止损/到止盈/越买区上沿/买区内三维/买区下方）
        # 收敛为一次 signals.price_verdict 调用（三模块共用同一套判定，规格第3节）
        _feat = {}
        try:
            import json as _json
            _feat = _json.loads(c.get('features') or '{}')
        except Exception:
            _feat = {}
        # 盘后闸门：统一口径 engine.full_gates（分数/机器档位/大盘/过热）；数据缺失按不满足处理
        try:
            import market_temp as _mt4
            _db4 = qdb.get_conn()
            try:
                _temp = _mt4.compute(_db4).get('score')
            finally:
                _db4.close()
        except Exception:
            _temp = None
        gates_ok = engine.full_gates({**_feat, 'score_raw': c.get('score_raw'),
                                      'mkt_adj': c.get('mkt_adj')}, thr_full_score,
                                     temp=_temp)
        res = signals.price_verdict(
            lv, cur, buy_lo=blo, buy_hi=bhi, sl=sl, tp1=tp1,
            pct=pct, vr=vr, vr_ok=vr_ok, vr_strong=vr_strong,
            rr=rr_cur, thr_full_rr=thr_full_rr,
            gates_ok=gates_ok, is_holding=code in holdings,
            max_chase_px=engine.max_chase_px(bhi),
            cur_level=lv, overheat=engine.is_overheat(_feat)[0])
        row['verdict'] = res['verdict']
        # 盘中守卫（与竞价/重筛同口径）：过热降档 → 温度计封顶 → 机器档位闸
        row['verdict'], _notes = engine.intraday_level_guard(
            row['verdict'], {**_feat, 'score_raw': c.get('score_raw'),
                             'mkt_adj': c.get('mkt_adj')}, _temp)
        _v4 = engine.intraday_market_cap(row['verdict'], _idx2)
        if _v4 != row['verdict']:
            _notes.append(f'实时大盘{_idx2:+.1f}%降档')
            row['verdict'] = _v4
        _temp_extra = ('｜' + '；'.join(_notes)) if _notes else ''
        row['action'] = res['action']
        row['note'] = '；'.join([head] + list(res.get('reasons') or [])
                               + [vr_txt, rr_txt] + ([_temp_extra] if _temp_extra else []))
        return row

    results = [r for r in (judge(c) for c in hot) if r]   # 纯本地快照查询，无需并发；None=剔除（无快照ETF）
    order_top = {code: i for i, code in enumerate(top_codes)}
    order_pick = {code: i for i, code in enumerate(pick_codes)}
    for r in results:
        code = r['code']
        r['board_top'] = code in order_top
        r['board_pick'] = code in order_pick
        r['rank'] = order_top.get(code)
        r['pick_rank'] = order_pick.get(code)
        r['prev_level'] = r.get('level')
        # 信号是否变化：原档位（结论档/公式档） vs 现价重估后的 verdict
        r['changed'] = (r.get('verdict') != r.get('prev_level')) if valid else None
        r['signal_now'] = r.get('verdict')
    top_rows = sorted([r for r in results if r.get('board_top')], key=lambda x: order_top.get(x['code'], 999))
    pick_rows = sorted([r for r in results if r.get('board_pick')], key=lambda x: order_pick.get(x['code'], 999))
    combined = top_rows + [r for r in pick_rows if r['code'] not in order_top]
    return dict(rows=combined, top_rows=top_rows, pick_rows=pick_rows,
                top_codes=top_codes, pick_codes=pick_codes,
                at=now.strftime('%H:%M'), market_live=_live2,
                vr_thr=round(vr_ok, 2), vr_strong=round(vr_strong, 2),
                window_ok=valid, window_msg=window_msg(now),
                vr_mode='时点修正量能（今日累计额/前5日均额/时段进度）',
                scope='two_boards: screen_top + screen_picks@latest_trade_date')

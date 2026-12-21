# -*- coding: utf-8 -*-
"""竞价策略：统一走 signals.price_verdict 判定，窗口 9:25–9:30，返回 (rows, sentiment)"""
import datetime
import json
import urllib.request

import engine
import quantdb as qdb
import signals

WINDOW = ((9, 25), (9, 30))   # v4：上界收紧到 9:30（审查报告口径；旧代码误为 9:35）


def in_window(now=None):
    now = now or datetime.datetime.now()
    if not qdb.is_trading_day(now.date()):      # v3：节假日不出结论
        return False
    if now.weekday() >= 5:
        return False
    # v4：上界开区间，9:30:00 起进入连续竞价，不再算竞价时段
    return WINDOW[0] <= (now.hour, now.minute) < WINDOW[1]


def window_msg(now=None):
    now = now or datetime.datetime.now()
    if in_window(now):
        return '竞价时段 9:25–9:30，数据有效'
    return (f'当前 {now.strftime("%H:%M")} 不在竞价时段（仅 9:25–9:30 有效）：'
            f'“竞价量/前日竞价额”为竞价口径，判定仅供参考')


def _spot_now(db):
    """全市场快照 → (map, 涨跌家数统计)，读缓存快照；涨跌家数只统计主板 00/60"""
    import datalayer
    out = datalayer.spot_map_cached(db)
    up, dn, dt = 0, 0, 0
    for code, v in out.items():
        if not (code.startswith('00') or code.startswith('60')):
            continue   # 情绪只统计主板（账户只买主板）
        pct = v.get('pct') or 0
        if pct > 0:
            up += 1
        elif pct < 0:
            dn += 1
        if pct <= -9.8:
            dt += 1
    return out, dict(up=up, down=dn, limit_down=dt, ts=datetime.datetime.now().strftime('%H:%M'))


def _features(c):
    """conclusions.features → dict；取不到/坏 JSON 按空 dict 处理（缺项自然不达标）。"""
    try:
        return json.loads(c.get('features') or '{}')
    except Exception:
        return {}


def _build_features(c):
    """conclusions → 闸门用特征 dict（features + score_raw + mkt_adj）。多处调用统一走这里。"""
    f = _features(c)
    f['score_raw'] = c.get('score_raw')
    f['mkt_adj'] = c.get('mkt_adj')
    return f


def _gates_ok(c, thr_full_score, temp=None):
    """盘后闸门：统一口径 engine.full_gates（分数/机器档位/大盘/过热）。
    features 取不到时按空 dict 处理，缺项自然不达标（保守）。"""
    return engine.full_gates(_build_features(c), thr_full_score, temp=temp)


def _map_signals(r):
    """signals.price_verdict 结果 → 竞价词表：zone_full→出手；
    zone_light / over_buy追强（轻仓尝试）→谨慎出手；chase_abort（超最高容忍价）→观望；
    其余→观望。"""
    tag = r['tag']
    if tag == 'zone_full':
        return '出手'
    if tag == 'zone_light' or (tag == 'over_buy' and r['verdict'] == '轻仓尝试'):
        return '谨慎出手'
    if tag == 'chase_abort':
        return '观望'
    return '观望'


def auction_verdict(gap, in_zone, over_buy, vr, thr_lo, thr_hi, thr_vol):
    """竞价判定薄封装（旧签名兼容，便于测试）：内部走 signals.price_verdict。

    用代表性买区 [100,101)、止损 90、止盈 110、满仓档合成价格场景，
    结果映射回旧词表/旧 tag：zone_full→出手(in_zone)；zone_light→谨慎出手(in_zone)；
    over_buy追强→谨慎出手(over_buy_vol)，否则观望(over_buy_novol)；
    gap>=thr_hi→观望(gap_hi)；区下/平开→观望(flat/low)。旧 gap_ok 分支不可达，已删除。
    """
    if gap >= thr_hi:
        return '观望', 'gap_hi'
    lo, hi, sl, tp1 = 100.0, 101.0, 90.0, 110.0
    if in_zone:
        px, pct = 100.5, 1.0            # 区内上半部+上涨 → strong，量能定 full/light
    elif over_buy:
        px, pct = hi + 0.5, max(gap, 0.1)   # 越沿追强：只看 vr>=vr_strong(=thr_vol)
    else:
        px, pct = lo - 0.5, gap         # 区下/平开低开 → 观望
    r = signals.price_verdict('满仓猛干', px, lo, hi, sl, tp1,
                              pct=pct, vr=vr, vr_ok=thr_vol, vr_strong=thr_vol,
                              gates_ok=True, is_holding=False)
    tag = r['tag']
    verdict = _map_signals(r)      # 词表映射统一走 _map_signals，不再双写
    if tag == 'zone_full':
        return verdict, 'in_zone'
    if tag == 'zone_light':
        return verdict, 'in_zone'
    if tag == 'over_buy':
        return verdict, ('over_buy_vol' if r['verdict'] == '轻仓尝试' else 'over_buy_novol')
    return verdict, ('flat' if gap > -thr_lo else 'low')


def _tencent_open(codes):
    """腾讯行情批量拉今开价（f[5]）——9:25 后即为竞价成交价"""
    out = {}
    for i in range(0, len(codes), 60):
        batch = codes[i:i + 60]
        url = 'http://qt.gtimg.cn/q=' + ','.join(
            (__import__('datalayer').market_prefix(c)) + c for c in batch)
        try:
            raw = urllib.request.urlopen(url, timeout=10).read().decode('gbk', 'ignore')
        except Exception:
            continue
        for line in raw.split(';'):
            if '=' not in line:
                continue
            try:
                f = line.split('=', 1)[1].strip('"').split('~')
                if len(f) > 5 and f[5]:
                    out[f[2]] = float(f[5])
            except Exception:
                continue
    return out


def check_auction(db):
    """对 自选(全档位)+最新筛选的满仓/轻仓标的做竞价检查。返回 (rows, sentiment)

    v3.2（2026-12-20）修复：
    - 榜单只认「最新交易日（信号日 T）的 screen_picks」，没有就为空；不再用 MAX(date) 回退旧榜单；
    - 榜单标的只认 date==T 的最新结论，禁止用旧日结论配新 picks；
    - 温度/大盘闸门用与回测共用 market_regime 历史代理（temp），不再用 7 项 live 温度。
    对象范围：自选池的票无论结论档位都进竞价检查；筛选榜标的只取满仓/轻仓。
    自选但无结论的票跳过。判定统一走 signals.price_verdict。
    """
    import engine as _engine
    import market_regime as _mr
    sig_date = qdb.latest_trade_date(db)
    try:
        _temp = _mr.proxy_for_date(db, sig_date or '')[0]
    except Exception:
        _temp = None
    conclusions = qdb.latest_conclusions(db, engine_version=_engine.VERSION)
    by_code = {c['code']: c for c in conclusions}
    watch = {r['code'] for r in db.execute('SELECT code FROM codes')}
    picks = ({r['code'] for r in db.execute(
        'SELECT code FROM screen_picks WHERE date=?', (sig_date,))}
        if sig_date else set())
    hot = []
    for code in sorted(watch | picks):
        c = by_code.get(code)
        if c is None:
            continue
        if code in picks and str(c.get('date') or '')[:10] != str(sig_date)[:10]:
            continue   # 榜单标的必须有当次信号日盘后结论；旧结论不得配新榜单
        if code in watch or c['level'] in ('满仓猛干', '轻仓尝试'):
            hot.append(c)
    spot, sentiment = _spot_now(db)
    # 盘中实时大盘（eypai 情绪只到收盘，用今天的指数修正档位）
    try:
        import live_market as _lm
        _live = _lm.index_now()
    except Exception:
        _live = None
    _idx = (_live or {}).get('pct')
    try:
        if isinstance(sentiment, dict):
            sentiment['market_live'] = _live
    except Exception:
        pass
    valid = in_window()
    # 竞价时段用今开（9:25 后即为竞价成交价）；非竞价时段刷新必须展示实时现价，不能用今开。
    opens = _tencent_open([c['code'] for c in hot]) if valid else {}
    today = datetime.date.today().isoformat()
    thr_lo = qdb.get_number(db, 'auction_open_lo', 2.0)
    thr_hi = qdb.get_number(db, 'auction_open_hi', 7.0)
    thr_vol = qdb.get_number(db, 'auction_vol_ratio', 1.0) / 100.0   # 竞价额/前日全天额 门槛
    thr_full_score = qdb.get_number(db, 'thr_full_score')
    results = []
    import ledger as _led
    for c in hot:
        code = c['code']
        # v3.2.3 统一口径：只有主榜 picks 能出买入判定；自选股即使个股结论是轻仓/满仓，这里也按观望
        if code not in picks and c.get('level') in ('满仓猛干', '轻仓尝试'):
            c = dict(c)
            c['level'] = '观望'
        s = spot.get(code)
        # v3.2：基准 K 线必须是信号日 T 当天（最新交易日）；缺失/滞后不再拿更早的收盘凑数
        base = db.execute('SELECT date, close, amount FROM kline WHERE code=? AND date=?',
                          (code, sig_date)).fetchone() if sig_date else None
        if not base:
            row = dict(code=code, name=_led._name_of(db, code) or c.get('name') or code,
                       level=c['level'], prev_close=(c.get('close_px') or 0), sig_date=sig_date,
                       buy_lo=c['buy_lo'], buy_hi=c['buy_hi'], sl=c['sl'],
                       auction_px=None, gap_pct=None, vol_ratio=None,
                       verdict='无数据', note='信号日K线缺失，暂不判定', window_ok=valid)
            results.append(row)
            continue
        base_px = float(base['close'])
        base_date = base['date']
        row = dict(code=code, name=_led._name_of(db, code) or c.get('name') or code,
                   level=c['level'], prev_close=base_px, sig_date=base_date,
                   buy_lo=c['buy_lo'], buy_hi=c['buy_hi'], sl=c['sl'],
                   auction_px=None, gap_pct=None, vol_ratio=None,
                   verdict='无数据', note='', window_ok=valid)
        if not s or not s['price']:
            row['note'] = '快照无此标的（ETF/停牌？）'
            results.append(row)
            continue
        # 竞价窗口内用今开（竞价价）；窗口外“刷新竞价”用最新价，避免一直显示不变的今开。
        px = (opens.get(code) or s['price']) if valid else s['price']
        gap = (px / base_px - 1) * 100 if base_px else 0
        # 竞价量能：vr = 今日竞价额 / 前日全天成交额（规格第2节口径）。
        # 同时把今日竞价额落库 auction_hist，供后续复盘。
        vr = None
        if valid:
            prev_amt = float(base['amount']) if base and base['amount'] else None
            if prev_amt and s['amount']:
                vr = s['amount'] / prev_amt
            try:
                db.execute('INSERT OR REPLACE INTO auction_hist(code,date,amount) '
                           'VALUES(?,?,?)', (code, today, s['amount']))
            except Exception:
                pass
        vol_note = ''
        if vr is not None:
            vol_note = (f'竞价额/前日全天额{vr * 100:.2f}%' +
                        ('✓' if vr >= 1.0 else '（缩量减分）'))
        elif valid:
            vol_note = '竞价量能未知'
        else:
            vol_note = '非竞价时段·量能不可用'
        key = '⭐' if c['level'] == '满仓猛干' else ''
        over_buy = bool(c['buy_hi'] and px >= c['buy_hi'])
        gates_ok = _gates_ok(c, thr_full_score, temp=_temp)
        # 过热统一口径（与盘中重估/重筛一致）：过热股不得给买入档
        _over, _over_reasons = engine.is_overheat(_build_features(c))
        _over_down = False
        if not valid:
            verdict, tag, r = '非竞价时段', 'no_window', None
        elif gap >= thr_hi:
            verdict, tag, r = '观望', 'gap_hi', None
        else:
            r = signals.price_verdict(c['level'], px, c['buy_lo'], c['buy_hi'],
                                      c['sl'], c.get('tp1'), pct=gap, vr=vr,
                                      vr_ok=thr_vol, vr_strong=thr_vol * 1.5,
                                      gates_ok=gates_ok, is_holding=False,
                                      max_chase_px=engine.max_chase_px(c['buy_hi']),
                                      cur_level=c['level'], overheat=_over)
            tag = r['tag']
            verdict = _map_signals(r)
            # 过热降档：映射后仍是买入档 → 观望，原因保留进 note
            if _over and verdict in ('出手', '谨慎出手'):
                verdict = '观望'
                _over_down = True
            # 温度闸门（盘中口径）：情绪只到收盘才更新，昨日数据只用于“不给重仓”
            if _temp is not None and _temp < 50 and verdict == '出手':
                verdict = '谨慎出手'
            # 实时大盘修正：今天开盘就弱 → 不给重仓/不出手
            if _idx is not None:
                if _idx <= -1.5 and verdict in ('出手', '谨慎出手'):
                    verdict = '观望'
                elif _idx <= -0.7 and verdict == '出手':
                    verdict = '谨慎出手'
            # v7.1 竞价放宽：结论是观望档、但竞价明显高开+放量且未追高时，给"可试探"软提示。
            # 仅竞价页展示用，不改结论档位、不进台账、不下单；提醒用户人工重点观察。
            need_probe = (c['level'] not in ('满仓猛干', '轻仓尝试')
                          and verdict == '观望' and not _over_down
                          and thr_lo <= gap < thr_hi
                          and vr is not None and vr >= thr_vol
                          and not over_buy)
            if need_probe:
                # 大盘若明显走弱则不给试探提示
                if _idx is None or _idx > -1.5:
                    verdict = '可试探'
        head = (f'{key}结论:{c["level"]}，买区 {c["buy_lo"]}~{c["buy_hi"]}，'
                f'止损 {c["sl"]}')
        if tag == 'no_window':
            note = (f'{key}非竞价时段（9:25–9:30）拉取，仅展示价格。'
                    f'高开{gap:+.1f}%，买区 {c["buy_lo"]}~{c["buy_hi"]}，止损 {c["sl"]}')
        elif tag == 'gap_hi':
            note = (f'{key}高开{gap:+.1f}%>{thr_hi:.0f}% 追高不追，等回踩再考虑。'
                    f'{head} {vol_note}')
        else:
            over_txt = (f'（已越买区上沿{c["buy_hi"]:.2f} {(px / c["buy_hi"] - 1) * 100:+.1f}%）'
                        if over_buy else '')
            note = (f'{head}{over_txt}；' + '；'.join(r['reasons']) + f' {vol_note}')
            if verdict == '可试探':
                note = (f'⚠可试探（非结论买入档，仅竞价异动提示、不改档位不下单）：'
                        f'高开{gap:+.1f}%、放量达标；{head} {vol_note}')
            if _over_down:
                note += f'；过热降档（{"、".join(_over_reasons)}）'
        row['verdict'] = verdict
        row['note'] = note
        row.update(auction_px=px, gap_pct=round(gap, 2), over_buy=int(over_buy),
                   vol_ratio=round(vr * 100, 2) if vr is not None else None,
                   amount=float(s.get('amount') or 0) if s else None,
                   price_source='今开' if (valid and opens.get(code)) else '最新价')
        # 竞价判定落库：供台账按"竞价确认"记账（仅竞价时段、买入档票）。
        # verdict 取映射后的动作词（出手/谨慎出手/观望/可试探），入场价用竞价价 px。
        if valid:
            try:
                db.execute(
                    'INSERT OR REPLACE INTO auction_hist'
                    '(code,date,amount,verdict,tag,gap_pct,vol_ratio,px,level,sig_date) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (code, today, float(s.get('amount') or 0) if s else None,
                     verdict, tag, round(gap, 2),
                     round(vr, 4) if vr is not None else None,
                     round(px, 3), c.get('level'), base_date))
                db.commit()   # db_ctx 退出只 close 不 commit，这里须显式提交
            except Exception:
                pass
        results.append(row)
    results.sort(key=lambda r: ({'出手': 0, '谨慎出手': 1, '可试探': 2}.get(r['verdict'], 3),
                                -(r['gap_pct'] or -99)))
    return results, sentiment
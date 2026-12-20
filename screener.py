# -*- coding: utf-8 -*-
"""全市场筛选 v4.0：反转共振主榜 / 反转预备池（watchpool）/ 趋势池默认禁用

v4.0 改造（2026-12 研究报告集结论）：
- 策略方向：急跌收阳反转（v4.2：当日跌幅≥6% + 收阳 + 三共振 超卖/低位/放量），不再追涨
- regime 闸：market_temp.compute(db) 的 temp>=regime_temp_min(55) 且 zbr>=regime_zbr_min(23.9)
  不通过 → 仍生成并展示主榜候选排名，但终评全部降为「观望」、不开新仓（回测口径仍空仓）
  v4.1.1：不为空榜，方便用户看高位排名与四色判定；之前直接返回 [] 看不到票
- 入场特征（与回测 mk() 同口径）：rsi6<=35、pos60<=0.30、pct_chg∈[-7,-3]、atr_pct>=2.5
- 排序：反转四维 score_raw 降序（同分按 code 升序稳定）
- 不再要求「20日内≥5%大阳」（screen_big_day_min 默认 0=关闭），不再 EPS 软加分
- watchpool 改为「反转预备池」：逼近超卖但尚未达标的观察池（不买，仅观察）
- trendpool 保留代码；默认 tp_enabled=0（关闭）返回 []，settings 置 1 可恢复旧趋势池
"""
from concurrent.futures import ThreadPoolExecutor

import engine
import factors
import quantdb as qdb

EXCLUDE_KEYWORDS = ('ST', 'st', '退', '*ST', 'S')


def _sync_one(code):
    """并发 worker：独立连接增量同步一只的日K"""
    try:
        import datalayer
        d2 = qdb.get_conn()
        try:
            datalayer.sync_code(d2, code, 'stock', timeout=15)
        finally:
            d2.close()
    except Exception:
        pass


def ytd_allowed(ytd_ratio, limit):
    """现价/年内低点 是否允许入选（limit<=0 放行一切）。"""
    limit = float(limit or 0)
    if limit <= 0:
        return True
    return (ytd_ratio or 0) < limit


def _regime(db):
    """v4 regime 闸 → (ok, temp, zbr, note)。market_temp 异常时按不通过（保守）。"""
    try:
        import market_temp as _mt
        v = _mt.compute(db)
        t = v.get('score')
        z = v.get('zbr')
        tmin = qdb.get_number(db, 'regime_temp_min', engine.REGIME_TEMP_MIN)
        zmin = qdb.get_number(db, 'regime_zbr_min', engine.REGIME_ZBR_MIN)
        ok = (t is not None and z is not None and float(t) >= tmin and float(z) >= zmin)
        note = f'市场温度{t if t is not None else "?"}/{tmin:g} 炸板率{z if z is not None else "?"}/{zmin:g}'
        return ok, t, z, note
    except Exception as e:
        return False, None, None, f'温度计不可用({str(e)[:40]})'


def screen(db, top_n=None, amount_min_yi=None, progress=None, mode='main', live_features=False):
    # live_features=True（盘中重筛用）：对无当日K线的候选，用实时spot价补一根临时今日bar
    # 再算特征，让 RSI6/60日位置/ATR 跟上盘中出现价，避免"涨跌幅用实时、因子停昨天"的错配。
    # 默认 False，盘后正式跑批口径不变。
    """mode='main' 反转共振主榜（默认）/ 'watchpool' 反转预备池 / 'trendpool' 趋势池（默认禁用）"""
    cfg = {k: qdb.get_setting(db, k) for k in (
        'screen_top_n', 'screen_amount_min', 'fmv_min', 'fmv_max', 'price_min',
        'price_max', 'turnover_min', 'turnover_max', 'screen_ytd_max',
        'screen_big_day_min')}
    top_n = min(int(float(top_n or cfg['screen_top_n'] or 10)), 50)
    if mode == 'trendpool':
        try:
            if qdb.get_number(db, 'tp_enabled', 0.0) <= 0:
                if progress:
                    progress('趋势池已禁用（v4 反转策略，tp_enabled=0）')
                return []
        except Exception:
            return []
    if mode == 'watchpool':
        try:
            if qdb.get_number(db, 'wp_enabled', 1.0) <= 0:
                return []
        except Exception:
            pass
    # v4 regime 闸：环境不达标时不给买入档，但主榜仍生成候选排名（四色终评会全部为观望）。
    # v4.1.1：之前直接 return [] 导致用户看不到“排名高但只能观望”的股票；现在只降档、不清榜。
    regime_ok = True
    if mode == 'main' and getattr(engine, 'REGIME_GATE', False):
        ok, _t, _z, _note = _regime(db)
        regime_ok = bool(ok)
        if progress:
            if regime_ok:
                progress(f'regime 通过（{_note}）→ 正常筛选；主榜候选仍需终评')
            else:
                progress(f'regime 不通过（{_note}）→ 仍生成候选排名，但全部按规则降为观望，不开新仓')
    fmv_lo, fmv_hi = float(cfg['fmv_min']), float(cfg['fmv_max'])
    px_lo, px_hi = float(cfg['price_min']), float(cfg['price_max'])
    to_lo, to_hi = float(cfg['turnover_min']), float(cfg['turnover_max'])
    rows = db.execute(
        "SELECT s.code,s.name,s.price,s.pct,s.amount,s.open FROM spot s "
        "JOIN ext_quote e ON s.code=e.code "
        "WHERE (s.code LIKE '00%' OR s.code LIKE '60%') "
        "AND s.name NOT LIKE '%ST%' AND s.name NOT LIKE '%退%' AND s.name NOT LIKE 'S%' "
        "AND e.float_mv>=? AND e.float_mv<=? "
        "AND e.turnover>=? AND e.turnover<=? "
        "AND s.price>=? AND s.price<=? "
        "AND abs(s.pct)<9.75",
        (fmv_lo, fmv_hi, to_lo, to_hi, px_lo, px_hi)).fetchall()
    cand = [dict(r) for r in rows
            if not any(k in (r['name'] or '') for k in EXCLUDE_KEYWORDS)]
    if progress:
        progress(f'预筛候选 {len(cand)} 只，开始拉K线打分...')
    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(_sync_one, [c['code'] for c in cand]))
    ytd_lim = float(cfg.get('screen_ytd_max') or 0)
    # v4 入场阈值（settings 可调；默认与研究回测一致）
    ent_drop_min = qdb.get_number(db, 'ent_drop_min', engine.ENTRY_DROP_MIN)
    ent_yang = int(qdb.get_number(db, 'ent_yang_required',
                                  1 if engine.ENTRY_YANG_REQUIRED else 0))
    ent_rsi6 = qdb.get_number(db, 'ent_rsi6_max', engine.ENTRY_RSI6_MAX)      # 共振项（非硬门槛）
    ent_pos60 = qdb.get_number(db, 'ent_pos60_max', engine.ENTRY_POS60_MAX)   # 共振项（非硬门槛）
    ent_pct_hi = qdb.get_number(db, 'ent_pct_max', engine.ENTRY_PCT_MAX)      # legacy 展示
    ent_pct_lo = qdb.get_number(db, 'ent_pct_min', engine.ENTRY_PCT_MIN)      # legacy 展示
    ent_atr = qdb.get_number(db, 'ent_atr_min', engine.ENTRY_ATR_MIN)

    def _entry_ok(f, eff_pct):
        try:
            if eff_pct > -float(ent_drop_min) or eff_pct <= -9.75:
                return False
            if (f.get('atr_pct') or 0) < ent_atr:
                return False
            if ent_yang and not (float(f.get('close') or 0) > float(f.get('open') or 0)):
                return False
            return True
        except Exception:
            return False
    # 预备池参数（反转预备：逼近超卖但未达标）
    wp_rsi_max = qdb.get_number(db, 'wp_rsi_max', 45.0)        # 超卖逼近线
    wp_pos_max = qdb.get_number(db, 'wp_pos60_max', 0.40)      # 低位逼近线
    wp_vr_max = qdb.get_number(db, 'wp_vr_max', 1.5)           # 量能未失控
    wp_score_min = qdb.get_number(db, 'wp_score_min', 20.0)    # 基础分下限
    tp_score_min = qdb.get_number(db, 'tp_score_min', 62.0)
    tp_pos60_min = qdb.get_number(db, 'tp_pos60_min', 0.85)
    lt = qdb.latest_trade_date(db)
    min_valid = lt
    try:
        import datetime as _dt
        _now = _dt.datetime.now()
        if lt and qdb.is_trading_day(_now.date()) \
                and _dt.time(9, 25) <= _now.time() < _dt.time(15, 5):
            _d = _dt.date.fromisoformat(lt)
            for _ in range(10):
                _d -= _dt.timedelta(days=1)
                if qdb.is_trading_day(_d):
                    min_valid = _d.isoformat()
                    break
    except Exception:
        pass
    scored = []
    n_stale = 0
    n_skip = 0
    for i, c in enumerate(cand):
        if progress and i % 25 == 0 and mode == 'main':
            progress(f'打分进度 {i}/{len(cand)}')
        try:
            kl = qdb.get_kline(db, c['code'], 400)
            # 盘中实时因子：无当日bar时用spot价补一根临时bar，让RSI/位置/ATR跟上现价
            if live_features and c.get('price') and c.get('pct') is not None:
                try:
                    import datetime as _dt_live
                    _today = _dt_live.date.today().isoformat()
                    if not kl or kl[-1].get('date') != _today:
                        _px = float(c['price'])
                        _pctv = float(c['pct'])
                        _prev = _px / (1 + _pctv / 100.0) if _pctv > -99 else _px
                        _vol = int(c.get('amount') or 0) / max(_px, 0.01)  # 由成交额估算量
                        try:
                            _op = float(c.get('open') or 0)
                        except Exception:
                            _op = 0.0
                        _op = _op if _op > 0 else _prev   # 无今开时退回昨收
                        kl = list(kl) + [dict(
                            code=c['code'], date=_today,
                            open=round(_op, 3), high=round(max(_op, _px), 3),
                            low=round(min(_op, _px), 3), close=round(_px, 3),
                            volume=int(_vol), amount=float(c.get('amount') or 0),
                            is_synthetic=1, synced_at='live')]
                except Exception:
                    pass
            f = engine.compute_features(kl)
            if not f:
                continue
            # 盘中 vol_ratio 按时段进度归一（窗口 9:25–15:00）
            try:
                import datetime as _dt
                import reassess as _rs
                _now = _dt.datetime.now()
                if str(f['date'])[:10] == _now.date().isoformat() \
                        and _dt.time(9, 25) <= _now.time() < _dt.time(15, 0):
                    _frac = _rs._elapsed_frac(_now)
                    _auction_tail = _now.time() < _dt.time(9, 30)
                    if _auction_tail:
                        _frac = 0.02
                    if _frac and ((_auction_tail and _frac == 0.02)
                                  or (0.15 <= _frac <= 1.0)):
                        f['vol_ratio'] = round(min(6.0, max(0.02, f['vol_ratio'] / _frac)), 2)
                        f['score_raw'], f['score_detail'] = engine.quant_score(f)
                        f['score'] = f['score_raw']
            except Exception:
                pass
            if min_valid and f['date'] < min_valid:
                n_stale += 1
                continue
            ytd = f.get('ytd_ratio') or 0
            if not ytd_allowed(ytd, ytd_lim):
                continue
            live_pct = None
            try:
                import datetime as _dt2
                _sq = db.execute('SELECT data_date FROM spot WHERE code=?',
                                 (c['code'],)).fetchone()
                if c.get('pct') is not None and _sq \
                        and str(_sq['data_date'])[:10] == _dt2.date.today().isoformat():
                    live_pct = float(c['pct'])
            except Exception:
                live_pct = None
            _eff_pct = live_pct if live_pct is not None else f['pct_chg']
            if mode == 'trendpool':
                # 旧趋势池（默认禁用）：高位慢牛，未异动
                if f.get('big_day_20') or (live_pct is not None and abs(live_pct) >= 5.0):
                    continue
                if not (f['ma5'] > f['ma10'] > f['ma20'] and f['close'] >= f['ma20']):
                    continue
                if (f['pos_in_60d'] or 0) < tp_pos60_min:
                    continue
                if f['score_raw'] < tp_score_min:
                    continue
            elif mode == 'watchpool':
                # v4 反转预备池：逼近超卖/低位但尚未达主榜入场线（只观察，不买）
                if abs(_eff_pct) >= 9.75:
                    continue
                if (f['rsi6'] or 50) > wp_rsi_max:
                    continue
                if (f['pos_in_60d'] or 1.0) > wp_pos_max:
                    continue
                if (f['vol_ratio'] or 0) > wp_vr_max:
                    continue
                if (f['atr_pct'] or 0) < 1.5:
                    continue
                if f['score_raw'] < wp_score_min:
                    continue
                # 已入主榜入场线的剔出观察池（主榜负责）
                if _entry_ok(f, _eff_pct):
                    continue
            else:
                # v4.2 主榜入场特征：急跌≥6% + 收阳 + ATR≥2.5（与回测 _signal_on 同口径）
                if not _entry_ok(f, _eff_pct):
                    n_skip += 1
                    continue
                # 老开关保留：screen_big_day_min>0 时仍要求 20 日大阳（默认 0 关闭）
                try:
                    _bd_min = float(cfg.get('screen_big_day_min') or 0)
                except Exception:
                    _bd_min = 0.0
                if _bd_min > 0 and not (f.get('big_day_20')
                                        or (live_pct is not None and abs(live_pct) >= 5.0)):
                    continue
                if abs(_eff_pct) >= 9.75:
                    continue
            eq = db.execute('SELECT float_mv, turnover FROM ext_quote WHERE code=?',
                            (c['code'],)).fetchone()
            if eq is not None:
                fmv = eq['float_mv'] or 0
                if fmv < fmv_lo or fmv > fmv_hi:
                    continue
                t = eq['turnover']
                if t and (t < to_lo or t > to_hi):
                    continue
            if f['close'] < px_lo or f['close'] > px_hi:
                continue
            fac = factors.compute_factors(db, c['code'])
            score_adj = round(min(100.0, max(0.0, f['score_raw'] + fac['score_adj'])), 1)
            z = f['zones']
            scored.append(dict(
                code=c['code'], name=c['name'],
                pct=(c['pct'] if c['pct'] is not None else f['pct_chg']),
                price=c['price'], amount=c['amount'],
                score=f['score_raw'], score_raw=f['score_raw'], score_adj=score_adj,
                score_detail=f['score_detail'], close=f['close'], vol_ratio=f['vol_ratio'],
                ma_bull=f['ma_bull'], macd_golden=f['macd_golden'], near_hi20=f['near_hi20'],
                pos_in_60d=f['pos_in_60d'], ytd_ratio=f.get('ytd_ratio'),
                rsi6=f['rsi6'], atr_pct=f.get('atr_pct'), chg20=f.get('chg20'),
                action=(z['action'] if (mode != 'main'
                                        or (not getattr(engine, 'REGIME_GATE', False))
                                        or regime_ok) else '观望（regime不通过，仅观察）'),
                rr_now=z['rr_now'],
                buy_lo=z['buy_lo'], buy_hi=z['buy_hi'], sl=z['sl'], tp1=z['tp1']))
        except Exception as e:
            if progress and i < 5:
                progress(f'打分异常 {c["code"]}: {str(e)[:60]}')
            continue
    # 排序：score_raw 降序；同分按 code 升序（稳定，可复现；与回测 (date,score,code) 同序）
    scored.sort(key=lambda x: (-x['score_raw'], x['code']))
    picks = scored[:top_n]
    if progress:
        if n_stale:
            progress(f'跳过 {n_stale} 只（当日K线缺失或滞后）')
        if mode == 'main' and n_skip:
            progress(f'入场特征不达标 {n_skip} 只（急跌≥6%/收阳/ATR）')
        progress(f'筛选完成 top{top_n}: ' + ','.join(p['code'] for p in picks))
    return picks

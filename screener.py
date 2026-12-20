# -*- coding: utf-8 -*-
"""全市场筛选：快照预筛 → 并发补K线 → 四维打分 + 因子 → topN；另有 watchpool 蓄势池模式（与主榜互斥）"""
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
    """现价/年内低点 是否允许入选

    v2.2：旧版 `ytd_ratio >= 2` 硬剔除与 RS（相对强度奖励强势股）/趋势/位置因子方向相反，
    且评估侧已有 overheat 降级与 LLM 提示词约束 → 改为可配置：limit<=0 放行一切。
    """
    limit = float(limit or 0)
    if limit <= 0:
        return True
    return (ytd_ratio or 0) < limit


def screen(db, top_n=None, amount_min_yi=None, progress=None, mode='main', live_features=False):
    # live_features=True（盘中重筛用）：无当日K线时用实时spot价补一根临时bar再算特征，
    # 让 RSI6/60日位置/ATR 跟上盘中现价（v3追涨口径：避免因子停昨天、涨跌幅用实时的错配）。
    """mode='main' 主榜筛选（默认，行为不变）/ 'watchpool' 蓄势池（与主榜互斥）"""
    cfg = {k: qdb.get_setting(db, k) for k in (
        'screen_top_n', 'screen_amount_min', 'fmv_min', 'fmv_max', 'price_min',
        'price_max', 'turnover_min', 'turnover_max', 'screen_ytd_max',
        'screen_big_day_min',
        'screen_vr_min', 'screen_pos60_max', 'screen_amt_pct_min')}
    top_n = min(int(float(top_n or cfg['screen_top_n'] or 10)), 50)   # 尊重设置（白名单上限 50）
    if top_n > 20:
        if progress:
            progress(f'深析 {top_n} 只会明显变慢（每只一次 LLM），建议 ≤20')
    # v4 改：去掉成交额门槛与「按成交额排序取前300」。
    # 旧逻辑 WHERE amount>=5亿 ORDER BY amount DESC LIMIT 300 里，5亿门槛从未真正生效
    # （第300名实测 7.92亿），真正卡人的是成交额排序——100亿市值/3%换手（≈3亿成交额）
    # 的好票排名在 650 名以后，永远进不了候选。改为按「板块+非ST+市值+换手+价格+
    # 非涨跌停」前置过滤，候选由量化分决定，成交额不再越权入围资格。
    # 过滤条件挪到 SQL 阶段，避免给注定被剔除的票白拉 K 线（921→624 只）。
    fmv_lo, fmv_hi = float(cfg['fmv_min']), float(cfg['fmv_max'])
    px_lo, px_hi = float(cfg['price_min']), float(cfg['price_max'])
    to_lo, to_hi = float(cfg['turnover_min']), float(cfg['turnover_max'])
    # v4 稳定性：不再在筛选内调 spot_snapshot()。跑批开头 app.py 已刷新快照，
    # 重筛接口也会刷新；此处二次调用会让 py_mini_racer 0.14.1 在同进程内重复初始化
    # V8，与后面的并发拉K线叠加触发 [FATAL] partition_address_space，整个进程被 abort。
    # 若 spot 表为空（单独调用 screen 的场景），回退用 ext_quote 里的现价，不再拉V8。
    rows = db.execute(
        "SELECT s.code,s.name,s.price,s.pct,s.amount FROM spot s "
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
    # 蓄势池参数（蓄势池专用，专家团为硬编码；此处读 settings、未配置时用默认值，建议后续入 DEFAULT_SETTINGS）
    wp_score_min = qdb.get_number(db, 'wp_score_min', 62.0)    # 技术面基础分门槛
    wp_vr_lo = qdb.get_number(db, 'wp_vr_lo', 0.5)             # 温和量能带下沿
    wp_vr_hi = qdb.get_number(db, 'wp_vr_hi', 1.5)             # 温和量带上沿
    wp_pos60_max = qdb.get_number(db, 'wp_pos60_max', 0.9)     # 60日位置上限（蓄势应在中低位）
    tp_score_min = qdb.get_number(db, 'tp_score_min', 62.0)     # 趋势池技术面门槛
    tp_pos60_min = qdb.get_number(db, 'tp_pos60_min', 0.85)     # 趋势池：60日位置下限（高位慢牛）
    lt = qdb.latest_trade_date(db)
    # 盘中放宽滞后门槛：盘中以「上一交易日」为最低有效基准，最新bar比它旧才算真滞后；
    # 收盘后（今日bar定稿）行为不变。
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
    # v3 优化：全市场成交额近250日分位（emo_daily.amt，与回测 amt_pct 同口径；每日一个值）
    _mkt_amt_pct = None
    try:
        _arows = db.execute("SELECT amt FROM emo_daily WHERE amt IS NOT NULL ORDER BY date DESC LIMIT 251").fetchall()
        _avals = [float(r[0]) for r in _arows][::-1]
        if len(_avals) >= 30:
            _cur_a = _avals[-1]
            _hist_a = _avals[:-1]
            _mkt_amt_pct = 100.0 * sum(1 for a in _hist_a if a <= _cur_a) / len(_hist_a)
    except Exception:
        _mkt_amt_pct = None
    scored = []
    n_stale = 0
    for i, c in enumerate(cand):
        if progress and i % 25 == 0:
            progress(f'打分进度 {i}/{len(cand)}')
        try:
            kl = qdb.get_kline(db, c['code'], 400)
            _frac_live = 1.0
            # 盘中实时因子：无当日bar时用spot价补一根临时bar，让RSI/位置/ATR跟上现价
            if live_features and c.get('price') and c.get('pct') is not None:
                try:
                    import datetime as _dt_live
                    _today = _dt_live.date.today().isoformat()
                    if not kl or kl[-1].get('date') != _today:
                        _px = float(c['price']); _pctv = float(c['pct'])
                        _prev = _px / (1 + _pctv / 100.0) if _pctv > -99 else _px
                        _vol = int(c.get('amount') or 0) / max(_px, 0.01)
                        kl = list(kl) + [dict(
                            code=c['code'], date=_today,
                            open=round(_prev, 3), high=round(max(_prev, _px), 3),
                            low=round(min(_prev, _px), 3), close=round(_px, 3),
                            volume=int(_vol), amount=float(c.get('amount') or 0),
                            is_synthetic=1, synced_at='live')]
                except Exception:
                    pass
            f = engine.compute_features(kl)
            if not f:
                continue
            # 盘中 vol_ratio 按时段进度归一（窗口 9:25–15:00，9:30 前给 2% 下限）。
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
                    if _frac and 0.15 <= _frac <= 1.0:
                        _frac_live = _frac
                    if _frac and ((_auction_tail and _frac == 0.02)
                                  or (0.15 <= _frac <= 1.0)):
                        f['vol_ratio'] = round(min(6.0, max(0.02, f['vol_ratio'] / _frac)), 2)
                        f['score_raw'], f['score_detail'] = engine.quant_score(f)
                        f['score'] = f['score_raw']
            except Exception:
                pass
            if min_valid and f['date'] < min_valid:   # 最新bar比最低有效基准还旧 → 真滞后剔除
                n_stale += 1
                continue
            # v2.2：默认放行年内翻倍票（见 ytd_allowed 说明），设置 >0 时按旧逻辑封顶
            ytd = f.get('ytd_ratio') or 0
            if not ytd_allowed(ytd, ytd_lim):
                continue
            # 盘中口径（当日实时）：spot 当日 pct 可用时，涨停/大阳过滤用实时涨幅，
            # 不用昨日日K的 pct_chg（只影响当日盘中；收盘后 spot data_date 过期自动回退）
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
            if mode == 'trendpool':
                # 趋势池（12-11）：没有≥5%大阳（未启动），但高位、趋势已成（慢牛）
                if f.get('big_day_20') or (live_pct is not None and abs(live_pct) >= 5.0):
                    continue   # 盘中实时涨幅≥5% 视同已启动
                if not (f['ma5'] > f['ma10'] > f['ma20'] and f['close'] >= f['ma20']):
                    continue
                if (f['pos_in_60d'] or 0) < tp_pos60_min:
                    continue
                if f['score_raw'] < tp_score_min:
                    continue
            elif mode == 'watchpool':
                # 蓄势池过滤（照抄专家团 screener.py，与主榜互斥）：主力尚未拉出大阳，
                # 但技术面已蓄势待发。注意 vol_ratio 已在上方按时段进度归一，盘中口径一致。
                if f.get('big_day_20') or (live_pct is not None and abs(live_pct) >= 5.0):
                    continue                       # 已启动的归主榜（盘中实时涨幅≥5%同口径）
                if f['close'] < f['ma20']:
                    continue                       # 需站上MA20（趋势基础在）
                if not (wp_vr_lo <= (f['vol_ratio'] or 0) <= wp_vr_hi):
                    continue                       # 温和量能：缩量蓄势/温和放量，排除极度缩量与派发
                if (f['pos_in_60d'] or 0) > wp_pos60_max:
                    continue                       # 排除已在60日顶部的（蓄势应在中低位）
                if f['score_raw'] < wp_score_min:
                    continue                       # 技术面须有基础，别把弱势横盘也收进来
            else:
                # v3：20日大阳过滤改为可配置（默认 5=沿用旧行为；设 0 关闭，避免误杀强势慢票）
                try:
                    _bd_min = float(cfg.get('screen_big_day_min') or 0)
                except Exception:
                    _bd_min = 5.0
                if _bd_min > 0 and not (f.get('big_day_20')
                                        or (live_pct is not None and abs(live_pct) >= 5.0)):
                    continue   # 盘中实时涨幅≥5% 视同大阳（只影响当日盘中）
                # v3 优化（2026-12-20）：三道信号质量过滤（设置 0/1 可关闭）
                # 回测 2020–2026（267 笔）：放量≥2倍 + 60日位置≤0.9 + 成交额近一年前50%
                # → 胜率 53.6%、盈亏比 1.82、PF 2.09（未过滤：45.4% / 1.23 / 1.02）
                try:
                    _vr_min = float(cfg.get('screen_vr_min') or 0)
                    _p60_max = float(cfg.get('screen_pos60_max') or 1.0)
                    _amt_min = float(cfg.get('screen_amt_pct_min') or 0)
                except Exception:
                    _vr_min, _p60_max, _amt_min = 0.0, 1.0, 0.0
                if _vr_min > 0 and (f.get('vol_ratio') or 0) < _vr_min:
                    continue
                if _p60_max < 1.0 and (f.get('pos_in_60d') or 0) > _p60_max:
                    continue
                if _amt_min > 0 and _mkt_amt_pct is not None and _mkt_amt_pct < _amt_min:
                    continue   # 全市场成交额近一年分位不足（大盘量能条件，与回测 amt_pct 同口径）
            _eff_pct = live_pct if live_pct is not None else f['pct_chg']
            if abs(_eff_pct) >= 9.75:
                continue      # 今日涨跌停（盘中用实时涨幅）
            # v4/B4：EPS 由硬过滤改软加分（原「≤0 剔除」误杀优质票）；EPS>0 加 1 分
            eps = qdb.get_eps(db, c['code'])
            if eps is not None and eps > 0:
                f['score_raw'] = min(100.0, (f.get('score_raw') or 0) + 1.0)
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
                # 盘中口径：涨幅/现价用实时 spot，不用昨日日K的 pct_chg
                pct=(c['pct'] if c['pct'] is not None else f['pct_chg']),
                price=c['price'], amount=c['amount'],
                score=f['score_raw'], score_raw=f['score_raw'], score_adj=score_adj,
                score_detail=f['score_detail'], close=f['close'], vol_ratio=f['vol_ratio'],
                ma_bull=f['ma_bull'], macd_golden=f['macd_golden'], near_hi20=f['near_hi20'],
                pos_in_60d=f['pos_in_60d'], ytd_ratio=f.get('ytd_ratio'),
                action=z['action'], rr_now=z['rr_now'],
                buy_lo=z['buy_lo'], buy_hi=z['buy_hi'], sl=z['sl'], tp1=z['tp1']))
        except Exception as e:
            if progress and i < 5:
                progress(f'打分异常 {c["code"]}: {str(e)[:60]}')
            continue
    # v2.2：排序用 score_raw —— 四色定档吃的是 score_raw，榜单名次必须同口径
    # （原按 score_adj 排序会出现「综合分高但原始分低」的名次颠倒）
    scored.sort(key=lambda x: -x['score_raw'])
    picks = scored[:top_n]
    if progress:
        if n_stale:
            progress(f'跳过 {n_stale} 只（当日K线缺失或滞后）')
        progress(f'筛选完成 top{top_n}: ' + ','.join(p['code'] for p in picks))
    return picks

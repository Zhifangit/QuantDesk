# -*- coding: utf-8 -*-
"""全市场筛选：快照预筛 → 并发补K线 → 四维打分/定档 → topN；另有 watchpool / trendpool 模式

v3.2.1（2026-12-20 晚，按用户口径修正）：
  票池 = spot 00/60 主板 + **fmv≥100亿（不炒小炒差）**，换手率不再做 0.5–20% 限制
  （当前快照换手不代表历史每日换手；历史无可靠逐日换手数据，用户要求去掉；可在 settings 自行恢复）。
  不再使用 v32_universe.txt 冻结票池（那是研究期的偏优子集；已废弃，仅留作研究留档）。
  1) 先按公式在全市场买入档候选（满仓/轻仓，不含 LLM）中按 (满仓优先, score_raw 降序, code)
     排名取前 top_n（默认 10）——top10-buyable；
  2) 再对这批 top 候选施加质量过滤：三道既有过滤（量比≥2、60日位置≤0.9、全市场成交额分位≥50%）
     + 新增风险过滤（60日涨幅≤20%、量比≤3；ATR 过滤默认关闭，可在 settings 设 0/5）；
  3) 通过者才进入 picks → app 逐只 LLM/因子定档 → 竞价确认。
注意：这是由原部署 v3 的 fmv≥100亿 + turnover 0.5–20% 改为“仅 fmv≥100亿”（去 turnover）。
"""
from concurrent.futures import ThreadPoolExecutor

import engine
import factors
import quantdb as qdb

EXCLUDE_KEYWORDS = ('ST', 'st', '退', '*ST', 'S')
LAST_MAIN_TOP = []   # 最近一次 screen() 的公式可买档 topN 快照（供盘中重筛取“观望最高分”用）
LAST_LIGHT_TOP = []  # 盘中重筛专用：去掉量能限制后的轻仓候选 topN（含实时特征，不进主榜）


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


def _mkt_amt_percentile(db, sig_date):
    """全市场成交额（emo_daily.amt）近 250 日分位 %，与 v3_long_eval/v3_opt_features 同口径。

    - 窗口含当日：取 date<=sig_date 的最近 250 个非空 amt，`100*count(x<=cur)/len`（min_periods=60）
    - emo_daily 最新日期必须覆盖 sig_date，否则返回 None（保守：不拿旧市场值当当日）。
    """
    try:
        mx = db.execute('SELECT MAX(date) AS d FROM emo_daily').fetchone()
        mx = str(mx['d'])[:10] if mx and mx['d'] else ''
        if not mx or mx < str(sig_date)[:10]:
            return None
        rows = db.execute(
            'SELECT amt FROM emo_daily WHERE amt IS NOT NULL AND date<=? '
            'ORDER BY date DESC LIMIT 250', (str(sig_date)[:10],)).fetchall()
        vals = [float(r[0]) for r in rows][::-1]
        if len(vals) < 60:
            return None
        cur = vals[-1]
        return 100.0 * sum(1 for a in vals if a <= cur) / len(vals)
    except Exception:
        return None


def _market_jinji_ma5(db, sig_date):
    """市场情绪 jinji 的 5 日均值（最近5个有值交易日，min_periods=3；必须覆盖 sig_date）。
    与 S3 研究口径一致：emo_daily.jinji 的 5 日均值（原始字段，越高越偏投机高热）。"""
    try:
        mx = db.execute('SELECT MAX(date) AS d FROM emo_daily WHERE jinji IS NOT NULL').fetchone()
        mx = str(mx['d'])[:10] if mx and mx['d'] else ''
        if not mx or mx < str(sig_date)[:10]:
            return None
        rows = db.execute(
            'SELECT jinji FROM emo_daily WHERE jinji IS NOT NULL AND date<=? '
            'ORDER BY date DESC LIMIT 5', (str(sig_date)[:10],)).fetchall()
        vals = [float(r[0]) for r in rows]
        if len(vals) < 3:
            return None
        return sum(vals) / len(vals)
    except Exception:
        return None


def screen(db, top_n=None, amount_min_yi=None, progress=None, mode='main', live_features=False):
    global LAST_MAIN_TOP, LAST_LIGHT_TOP
    LAST_LIGHT_TOP = []
    # live_features=True（盘中重筛用）：无当日K线时用实时spot价补一根临时bar再算特征，
    # 让 RSI6/60日位置/ATR 跟上盘中现价（v3追涨口径：避免因子停昨天、涨跌幅用实时的错配）。
    """mode='main' 主榜筛选（v3.2.4 默认 top15 / v3.2 先排名后过滤）/ 'watchpool' 蓄势池 / 'trendpool' 趋势池"""
    cfg = {k: qdb.get_setting(db, k) for k in (
        'screen_top_n', 'screen_amount_min', 'fmv_min', 'fmv_max', 'price_min',
        'price_max', 'turnover_min', 'turnover_max', 'screen_ytd_max',
        'screen_big_day_min',
        'screen_vr_min', 'screen_vr_max', 'screen_pos60_max', 'screen_amt_pct_min',
        'screen_ret60_max', 'screen_atr_pct_max', 'screen_jinji_ma5_max')}
    top_n = min(int(float(top_n or cfg['screen_top_n'] or 15)), 50)   # 尊重设置（白名单上限 50；v3.2.4 默认15）
    if top_n > 20:
        if progress:
            progress(f'深析 {top_n} 只会明显变慢（每只一次 LLM），建议 ≤20')
    # 前置池：板块+非ST+市值+换手+价格+非涨跌停；过滤条件挪到 SQL 阶段，避免给注定被剔除的票白拉 K 线。
    # v3.2：为与研究票池对齐，默认 fmv_min=0 / turnover_min=0 / turnover_max=100（见 quantdb.DEFAULT_SETTINGS）。
    fmv_lo, fmv_hi = float(cfg['fmv_min']), float(cfg['fmv_max'])
    px_lo, px_hi = float(cfg['price_min']), float(cfg['price_max'])
    to_lo, to_hi = float(cfg['turnover_min']), float(cfg['turnover_max'])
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
        progress(f'预筛候选 {len(cand)} 只（v3.2.1 主板+fmv≥100亿，无换手限制），开始拉K线打分...')
    if not live_features:
        # 盘后/首次筛选才逐只增量同步K线；盘中重筛(live_features=True)用已有K线+实时spot
        # 合成当日临时bar（下方计算特征时注入），不必同步上千只（否则盘中会被网络拖到数分钟）。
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
    # v3.2：全市场成交额分位（含当日，与 v3_long_eval 同口径）
    _mkt_amt_pct = _mkt_amt_percentile(db, lt) if lt else None
    # S3：市场情绪 jinji 5日均值（外部因子；阈值在 settings 固定为 2021–25 的90分位=32.22）
    _mkt_jinji_ma5 = _market_jinji_ma5(db, lt) if lt else None
    # v3.2：与回测共用的市场温度/大盘代理（market_regime；历史可复现，逐日只用到当日）
    try:
        import market_regime
        _temp_proxy, _mkt_proxy = market_regime.proxy_for_date(db, lt or '')
    except Exception:
        _temp_proxy, _mkt_proxy = 50.0, 0.0
    scored = []
    buy_entries = []
    n_stale = 0
    for i, c in enumerate(cand):
        if progress and i % 25 == 0:
            progress(f'打分进度 {i}/{len(cand)}')
        try:
            kl = qdb.get_kline(db, c['code'], 400)
            _frac_live = 1.0
            # 盘中实时因子：用spot价补/刷新当日临时bar，让RSI/位置/ATR/量比跟上现价
            # 修复（2026-12-21，线上 hotfix 并入官方）：当日bar若为早前合成快照(synthetic)，其成交额
            # 停留在旧时刻（如 603893 09:42 的9.6亿 vs 10:17 实时27亿），量比会被严重低估；
            # live_features 下一律用实时 spot 覆盖当日 synthetic bar，非 synthetic 的最终bar不动。
            if live_features and c.get('price') and c.get('pct') is not None:
                try:
                    import datetime as _dt_live
                    _today = _dt_live.date.today().isoformat()
                    _px = float(c['price']); _pctv = float(c['pct'])
                    _prev = _px / (1 + _pctv / 100.0) if _pctv > -99 else _px
                    _vol = int(c.get('amount') or 0) / max(_px, 0.01)
                    _live_bar = dict(
                        code=c['code'], date=_today,
                        open=round(_prev, 3), high=round(max(_prev, _px), 3),
                        low=round(min(_prev, _px), 3), close=round(_px, 3),
                        volume=int(_vol), amount=float(c.get('amount') or 0),
                        is_synthetic=1, synced_at='live')
                    if not kl or kl[-1].get('date') != _today:
                        kl = list(kl) + [_live_bar]
                    elif kl[-1].get('is_synthetic'):
                        # 当日已有合成bar（旧快照）→ 用实时spot覆盖，避免量比/分数用陈旧成交额
                        kl = list(kl[:-1]) + [_live_bar]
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
            _eff_pct = live_pct if live_pct is not None else f['pct_chg']

            if mode == 'main':
                # ===== v3.2 主榜：先算全市场公式可买档并排名(topN)，再做质量过滤 =====
                if abs(_eff_pct) >= 9.75:
                    continue      # 今日涨跌停（盘中用实时涨幅）
                try:
                    _bd_min = float(cfg.get('screen_big_day_min') or 0)
                except Exception:
                    _bd_min = 5.0
                if _bd_min > 0 and not (f.get('big_day_20')
                                        or (live_pct is not None and abs(live_pct) >= 5.0)):
                    continue   # 盘中实时涨幅≥5% 视同大阳（只影响当日盘中）
                # 公式可买档（无 LLM，与 backtest_auction._signal_on 同口径；temp/mkt 用共享代理）
                f['conf_band'] = engine.confidence_band(f)
                f['score_raw'] = f.get('score') if f.get('score') is not None else f.get('score_raw')
                f['score'] = f['score_raw']
                _prelim = engine.preliminary_level(f, temp=_temp_proxy, mkt_adj=_mkt_proxy)
                if not _prelim:
                    continue
                buy_entries.append(dict(
                    code=c['code'], name=c['name'],
                    pct=(c['pct'] if c['pct'] is not None else f['pct_chg']),
                    price=(c['price'] if c.get('price') is not None else f['close']),
                    amount=c['amount'], f=f, prelim=_prelim,
                    score=float(f['score_raw'] or 0)))
                continue

            # ===== 以下为 watchpool / trendpool 旧路径（主榜不走这里） =====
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
            if abs(_eff_pct) >= 9.75:
                continue      # 今日涨跌停（盘中用实时涨幅）
            # v4/B4：EPS 由硬过滤改软加分（原「≤0 剔除」误杀优质票）；v3.2 主榜不再加 EPS，
            # 为与研究 score_raw 同口径；watchpool/trendpool 保留旧行为（不影响主策略）。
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

    # ===== S3 主榜：filter-first 全票池先过滤，再按(满仓优先, score)取每日第1 =====
    if mode == 'main':
        buy_entries.sort(key=lambda e: (0 if e['prelim'] == '满仓猛干' else 1,
                                        -e['score'], e['code']))
        if progress:
            progress(f'公式可买档 {len(buy_entries)} 只；S3 全票池先质量/情绪过滤，不截断 topN...')
        try:
            _vr_min = float(cfg.get('screen_vr_min') or 0)
            _vr_max = float(cfg.get('screen_vr_max') or 0)
            _p60_max = float(cfg.get('screen_pos60_max') or 1.0)
            _amt_min = float(cfg.get('screen_amt_pct_min') or 0)
            _r60_max = float(cfg.get('screen_ret60_max') or 0)
            _atr_max = float(cfg.get('screen_atr_pct_max') or 0)
            _jinji_max = float(cfg.get('screen_jinji_ma5_max') or 0)
        except Exception:
            _vr_min, _vr_max, _p60_max, _amt_min, _r60_max, _atr_max, _jinji_max = 2.0, 0.0, 0.9, 50.0, 0.0, 0.0, 0.0
        _jinji_ok = (_jinji_max <= 0) or (_mkt_jinji_ma5 is not None and _mkt_jinji_ma5 <= _jinji_max)
        _passing = []
        for rank, e in enumerate(buy_entries, 1):
            f = e['f']
            try:
                if _vr_min > 0 and (f.get('vol_ratio') or 0) < _vr_min:
                    continue
                if _vr_max > 0 and (f.get('vol_ratio') or 0) > _vr_max:
                    continue
                if _p60_max < 1.0 and (f.get('pos_in_60d') or 0) > _p60_max:
                    continue
                if _amt_min > 0 and (_mkt_amt_pct is None or _mkt_amt_pct < _amt_min):
                    continue   # 全市场成交额分位不足（含 emo 未更新到 T 日→保守不买）
                if _r60_max > 0:
                    _r60 = f.get('ret60')
                    if _r60 is None or _r60 > _r60_max:
                        continue
                if _atr_max > 0 and (f.get('atr_pct') or 0) > _atr_max:
                    continue
                if _jinji_max > 0 and not _jinji_ok:
                    continue   # S3 市场情绪过热闸（jinji 5日均值超阈值，全市场当日不买）
                fac = factors.compute_factors(db, e['code'])
                score_raw = float(f.get('score_raw') or f.get('score') or 0)
                score_adj = round(min(100.0, max(0.0, score_raw + fac['score_adj'])), 1)
                z = f['zones']
                _passing.append(dict(
                    code=e['code'], name=e['name'],
                    pct=e['pct'], price=e['price'], amount=e['amount'],
                    score=score_raw, score_raw=score_raw, score_adj=score_adj,
                    score_detail=f['score_detail'], close=f['close'],
                    vol_ratio=f['vol_ratio'], ma_bull=f['ma_bull'],
                    macd_golden=f['macd_golden'], near_hi20=f['near_hi20'],
                    pos_in_60d=f['pos_in_60d'], ytd_ratio=f.get('ytd_ratio'),
                    action=z['action'], rr_now=z['rr_now'],
                    buy_lo=z['buy_lo'], buy_hi=z['buy_hi'], sl=z['sl'], tp1=z['tp1'],
                    buy_rank=rank, prelim_level=e['prelim'],
                    ret60=f.get('ret60'), atr_pct=f.get('atr_pct')))
            except Exception as ee:
                if progress:
                    progress(f'主榜质量过滤异常 {e["code"]}: {str(ee)[:60]}')
                continue
        # 每日只取通过全部质量/情绪过滤后排名最靠前的那1只；其余通过票不进入主榜/台账/竞价。
        picks = _passing[:1]
        if progress:
            if n_stale:
                progress(f'跳过 {n_stale} 只（当日K线缺失或滞后）')
            _jtxt = ('jinji_ma5 %.2f≤%.2f' % (_mkt_jinji_ma5, _jinji_max)) if _mkt_jinji_ma5 is not None and _jinji_max > 0 else ('jinji_ma5=%s' % _mkt_jinji_ma5)
            progress(f'S3 主榜完成：全票池公式可买档 {len(buy_entries)} 只，质量/情绪通过 {len(_passing)} 只'
                     + (f'（{_jtxt}）' if _jinji_max > 0 else '')
                     + f'；每日只取第1只: ' + ','.join(p['code'] for p in picks))
        # 筛选榜：仍是公式可买档 topN（分数序，仅展示）；quality_pass 标记“是否通过全部质量/情绪过滤”，
        # 主榜/买入信号/台账只认 picks（每日第1只）。
        try:
            _top_rows = []
            for _rk, _e in enumerate(buy_entries[:top_n], 1):
                _f = _e['f']
                _vr = float(_f.get('vol_ratio') or 0)
                _pos = float(_f.get('pos_in_60d') or 0)
                _r60 = _f.get('ret60')
                _atr = float(_f.get('atr_pct') or 0)
                _other = True
                if _vr_min > 0 and _vr < _vr_min: _other = False
                if _vr_max > 0 and _vr > _vr_max: _other = False
                if _p60_max < 1.0 and _pos > _p60_max: _other = False
                if _r60_max > 0 and (_r60 is None or float(_r60) > _r60_max): _other = False
                if _atr_max > 0 and _atr > _atr_max: _other = False
                if _jinji_max > 0 and not _jinji_ok: _other = False
                _amt_ok = (_amt_min <= 0) or (_mkt_amt_pct is not None and _mkt_amt_pct >= _amt_min)
                _qpass = bool(_other and _amt_ok)
                _top_rows.append(dict(
                    rank=_rk, code=_e['code'], name=_e['name'], score=float(_e['score'] or 0),
                    level=_e['prelim'], quality_pass=int(_qpass),
                    pass_other=int(_other), need_volume=int(_other and not _amt_ok),
                    amt_pct=(round(float(_mkt_amt_pct), 1) if _mkt_amt_pct is not None else None),
                    price=float(_e['price'] or 0), pct=float(_e['pct'] or 0),
                    vol_ratio=_vr, pos_in_60d=_pos,
                    ret60=(float(_r60) if _r60 is not None else None), atr_pct=_atr))
            LAST_MAIN_TOP = _top_rows
            if not live_features:
                qdb.replace_screen_top(db, lt, _top_rows)
        except Exception as ee:
            if progress:
                progress(f'候选榜 top{top_n} 落库失败(忽略): {str(ee)[:80]}')
        # ===== 盘中重筛专用：去量能限制的轻仓候选榜 =====
        # 去掉两条量能限制：个股量比 screen_vr_min/max、全市场成交额分位 screen_amt_pct_min；
        # 保留 S3 的其余质量/情绪过滤（60日位置、ret60、ATR20、jinji_ma5）。
        # 这些票只用于盘中重筛的“轻仓候选/轻仓买入”判断，不进入 picks、screen_top、竞价与台账。
        if live_features:
            try:
                _alt_j = _mkt_jinji_ma5
                if _jinji_max > 0 and _alt_j is None:
                    _emx = db.execute('SELECT MAX(date) AS d FROM emo_daily WHERE jinji IS NOT NULL').fetchone()
                    _emx = str(_emx['d'])[:10] if _emx and _emx['d'] else ''
                    if _emx:
                        _alt_j = _market_jinji_ma5(db, _emx)
                _alt_j_ok = (_jinji_max <= 0) or (_alt_j is not None and _alt_j <= _jinji_max)
                _light = []
                for _e in buy_entries:
                    _f = _e['f']
                    _pos = float(_f.get('pos_in_60d') or 0)
                    _r60 = _f.get('ret60')
                    _atr = float(_f.get('atr_pct') or 0)
                    if _p60_max < 1.0 and _pos > _p60_max:
                        continue
                    if _r60_max > 0 and (_r60 is None or float(_r60) > _r60_max):
                        continue
                    if _atr_max > 0 and _atr > _atr_max:
                        continue
                    if _jinji_max > 0 and not _alt_j_ok:
                        continue
                    _z = _f.get('zones') or {}
                    _score = float(_f.get('score_raw') or _e.get('score') or 0)
                    _light.append(dict(
                        code=_e['code'], name=_e['name'], price=_e['price'], pct=_e['pct'],
                        amount=_e.get('amount'), score=_score, score_raw=_score,
                        score_detail=_f.get('score_detail') or {}, close=_f.get('close'),
                        vol_ratio=_f.get('vol_ratio'), pos_in_60d=_pos,
                        ret60=(float(_r60) if _r60 is not None else None), atr_pct=_atr,
                        ma_bull=_f.get('ma_bull'), macd_golden=_f.get('macd_golden'),
                        near_hi20=_f.get('near_hi20'), action=_z.get('action'),
                        rr_now=_z.get('rr_now'), buy_lo=_z.get('buy_lo'), buy_hi=_z.get('buy_hi'),
                        sl=_z.get('sl'), tp1=_z.get('tp1'), prelim_level=_e.get('prelim'), f=_f))
                # 按实时分 score_raw 降序（用户口径：这个榜按分数排，不按档位优先）
                _light.sort(key=lambda x: (-float(x['score'] or 0), str(x['code'])))
                LAST_LIGHT_TOP = _light[:top_n]
                if progress:
                    progress(f'去量能轻仓候选榜：通过 pos60/ret60/ATR/jinji 的公式可买档 {len(_light)} 只，按分数取前 {len(LAST_LIGHT_TOP)}')
            except Exception as _ee:
                LAST_LIGHT_TOP = []
                if progress:
                    progress(f'去量能轻仓候选榜生成失败(忽略): {str(_ee)[:80]}')
        return picks

    # v2.2：排序用 score_raw —— 四色定档吃的是 score_raw，榜单名次必须同口径
    scored.sort(key=lambda x: -x['score_raw'])
    picks = scored[:top_n]
    if progress:
        if n_stale:
            progress(f'跳过 {n_stale} 只（当日K线缺失或滞后）')
        progress(f'筛选完成 top{top_n}: ' + ','.join(p['code'] for p in picks))
    return picks

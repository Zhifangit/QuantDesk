# -*- coding: utf-8 -*-
"""量化引擎：指标计算、四维评分、结构性价位、四色终评"""
import math
from quantdb import DEFAULT_SETTINGS as _DS

import pandas as pd

VERSION = 'v3.0'

# 赔率口径常量（v2.2：action 与 final_level 共用同一组数字，避免多处硬编码漂移）
RR_ACTION = 2.0        # v3：现价入场赔率 ≥2.0 才说'现价可买'（旧 1.4 因止损口径几乎恒真）
RR_ZONE_ACTION = 2.0   # v3：回踩赔率 ≥2.0 才说'等回踩 x 再买'，否则'不参与'
MIN_BARS = 60          # 少于 60 根无法算 MA60，v1 用 30 导致 ma60=NaN 使 /api/kline 500
CHASE_TOL = 0.01       # 最高容忍价：买区上沿再上浮 1%，超过即放弃（不追）


def _f(x, default=0.0):
    """安全浮点：NaN/None/异常 → default"""
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except Exception:
        return default


def _r(x, n=2):
    return round(_f(x), n)


def _safe_num(x):
    """严格数值防御：非数值/None 返回 None（不用 _f，调用方需要区分“缺失”与 0）。多处调用统一走这里。"""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _ma3_bull(f):
    """MA5>MA10>MA20 三元组多头判定。多处调用统一走这里。"""
    return bool(_f(f.get('ma5')) > _f(f.get('ma10')) > _f(f.get('ma20')))


def _band_hi(f):
    """conf_band 上限（机器档位）；缺失返回 None。多处调用统一走这里。"""
    band = f.get('conf_band') or [None, None]
    return band[1] if isinstance(band, (list, tuple)) and len(band) > 1 else None


def compute_features(kline, min_bars=MIN_BARS):
    """kline: list[dict] 按日期升序。返回特征 dict（末行为最新交易日），不足 min_bars 返回 None"""
    if not kline or len(kline) < min_bars:
        return None
    df = pd.DataFrame(kline)
    for col in ('open', 'high', 'low', 'close', 'volume'):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')
    df = df.dropna(subset=['open', 'high', 'low', 'close'])
    if len(df) < min_bars:
        return None
    c = df['close']
    for n in (5, 10, 20, 60):
        df[f'ma{n}'] = c.rolling(n).mean()
    # MACD
    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    df['dif'] = ema12 - ema26
    df['dea'] = df['dif'].ewm(span=9, adjust=False).mean()
    df['macd_hist'] = (df['dif'] - df['dea']) * 2
    # RSI（Wilder 平滑）
    diff = c.diff()
    for n in (6, 12, 24):
        up = diff.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
        dn = (-diff.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
        df[f'rsi{n}'] = 100 - 100 / (1 + up / dn.replace(0, 1e-9))
    # BOLL
    df['boll_mid'] = c.rolling(20).mean()
    sd = c.rolling(20).std()
    df['boll_up'] = df['boll_mid'] + 2 * sd
    df['boll_dn'] = df['boll_mid'] - 2 * sd
    # 量能：前 5 日均量（不含当日）
    df['vol_ma5_prev'] = df['volume'].shift(1).rolling(5).mean()
    last, prev = df.iloc[-1], df.iloc[-2]
    n = len(df)
    hi20 = _f(df['high'].tail(20).max())
    lo20 = _f(df['low'].tail(20).min())
    hi60 = _f(df['high'].tail(60).max())
    lo60 = _f(df['low'].tail(60).min())
    pc = c.shift(1)
    tr = pd.concat([(df['high'] - df['low']),
                    (df['high'] - pc).abs(),
                    (df['low'] - pc).abs()], axis=1).max(axis=1)
    atr20 = _f(tr.tail(20).mean())
    hi250 = _f(df['high'].tail(250).max())
    lo250 = _f(df['low'].tail(250).min())
    close = _f(last['close'])
    # 「新鲜压力位」= 近3根内刚创的20日高且当日冲高回落；不作止盈突破目标。
    hi20_fresh = False
    try:
        tail20 = df.tail(20)
        hi20_idx = tail20['high'].idxmax()
        hi20_age = len(df) - 1 - df.index.get_loc(hi20_idx)
        hb = df.loc[hi20_idx]
        reject = (_f(hb['high']) - min(_f(hb['close']), _f(hb['open']))) / max(_f(hb['high']), 1e-9) >= 0.03
        if hi20_age <= 3 and reject and close < hi20 * 0.95:
            hi20_fresh = True
    except Exception:
        pass
    vol_prev5 = _f(last['vol_ma5_prev'], 0.0)
    vol_ratio = _f(_f(last['volume']) / vol_prev5, 1.0) if vol_prev5 > 0 else 1.0
    # 前一交易日的量比（v2.1 误把当日 vol_ratio 复制过来，前端详情「量比(不含当日)」会显示错值）
    if len(df) >= 7:
        _pm = _f(df['volume'].iloc[-7:-2].mean())
        vol_ratio_prev = _f(_f(df['volume'].iloc[-2]) / _pm, 1.0) if _pm > 0 else 1.0
    else:
        vol_ratio_prev = 1.0
    chg20 = ((close / _f(df['close'].iloc[-21], close) - 1) * 100) if len(df) > 21 else 0.0
    # v3.2（2026-12-20）：60 日涨幅（T 日收盘 / 60 个交易日前收盘 - 1）；样本不足 61 根返回 None
    _c60 = _f(df['close'].iloc[-61], 0.0) if len(df) > 60 else 0.0
    ret60 = round((close / _c60 - 1) * 100, 2) if _c60 > 0 else None
    _dl, _dh = _f(last['low']), _f(last['high'])
    day_close_pos = _f((close - _dl) / max(1e-9, _dh - _dl), 0.5)   # 收盘在当日振幅中的位置
    f = dict(
        date=str(last['date'])[:10], close=close,
        ma5=_r(last['ma5']), ma10=_r(last['ma10']),
        ma20=_r(last['ma20']), ma60=_r(last['ma60']),
        dif=_r(last['dif'], 3), dea=_r(last['dea'], 3), macd_hist=_r(last['macd_hist'], 3),
        hist_prev=_r(df['macd_hist'].iloc[-2], 3),
        rsi6=_r(last['rsi6'], 1), rsi12=_r(last['rsi12'], 1), rsi24=_r(last['rsi24'], 1),
        boll_up=_r(last['boll_up']), boll_mid=_r(last['boll_mid']), boll_dn=_r(last['boll_dn']),
        vol_ratio=_r(vol_ratio, 2), vol_ratio_prev=_r(vol_ratio_prev, 2),
        day_close_pos=_r(day_close_pos, 3),
        hi20=_r(hi20), lo20=_r(lo20), hi60=_r(hi60), lo60=_r(lo60),
        hi20_fresh=bool(hi20_fresh),
        atr20=_r(atr20, 3), hi250=_r(hi250), lo250=_r(lo250),
        pct_chg=_r((close / _f(prev['close'], close) - 1) * 100, 2),
        chg20=_r(chg20, 2),
        ret60=ret60,
    )
    # v3.0：趋势维需要 MA20 斜率（5 个交易日），与「完全多头排列」分开计分
    try:
        _ma20_prev5 = _f(df['ma20'].iloc[-6]) if len(df) >= 6 else 0.0
        f['ma20_prev5'] = _r(_ma20_prev5, 3)
        f['ma20_slope5'] = _r((f['ma20'] / _ma20_prev5 - 1) * 100, 2) if _ma20_prev5 else 0.0
    except Exception:
        f['ma20_prev5'] = 0.0
        f['ma20_slope5'] = 0.0
    f['atr_pct'] = _r(f['atr20'] / close * 100, 2) if close else 0.0
    # 动态回踩线/极限位：上一根 MA10、前 9 日收盘均值、10 日前收盘
    try:
        f['ma10_prev'] = _f(df['ma10'].iloc[-2]) if len(df) >= 2 else 0.0
        f['mean9_prev'] = _f(df['close'].iloc[-9:].mean()) if len(df) >= 9 else 0.0
        f['close_10ago'] = _f(df['close'].iloc[-11]) if len(df) >= 11 else 0.0
    except Exception:
        f['ma10_prev'] = f['mean9_prev'] = f['close_10ago'] = 0.0
    f['pos_in_250d'] = _r((close - lo250) / max(1e-9, hi250 - lo250), 3)
    f['pos_in_60d'] = _r((close - lo60) / max(1e-9, hi60 - lo60), 3)
    f['pos_in_60d'] = max(0.0, min(1.0, f['pos_in_60d']))
    f['dist_52w_hi'] = _r((close / hi250 - 1) * 100, 1) if hi250 else 0.0
    f['ma20_dev'] = _r((close / f['ma20'] - 1) * 100, 2) if f['ma20'] else 0.0
    f['ma_bull'] = bool(f['ma5'] > f['ma10'] > f['ma20'] > f['ma60'])
    f['macd_golden'] = bool(f['dif'] > f['dea'] and f['macd_hist'] > 0)
    f['hist_expand'] = bool(f['macd_hist'] > f['hist_prev'])
    f['near_hi20'] = bool(close >= hi20 * 0.97)
    # 年内低点/倍数（保留给 basalt 与筛选）
    year = str(last['date'])[:4]
    try:
        ydf = df[df['date'].astype(str).str.startswith(year)]
        ytd_low = _f(ydf['low'].min(), lo20)
    except Exception:
        ytd_low = lo20
    f['ytd_low'] = _r(ytd_low)
    f['ytd_ratio'] = _r(close / ytd_low, 2) if ytd_low else None
    f['big_day_20'] = bool((df['close'].pct_change().tail(20) >= 0.05).any())
    f['score_raw'], f['score_detail'] = quant_score(f)
    f['score'] = f['score_raw']            # 兼容旧调用；加因子后的综合分由调用方算 score_adj
    f['zones'] = price_zones(f)
    f['engine_version'] = VERSION
    return f


def quant_score(f):
    """四维原始分 0~100：趋势 25 + 动能 25 + 量能 25 + 位置 25（v3.0）

    设计原则：一个事实只给一次分；每维内部不再出现「A 成立必然导致 B 成立」的重复计分。
    """
    d, s = {}, 0.0
    # ---- 趋势 25：完全多头 12 + MA20 斜率 7 + 收盘在 MA20 上方 6（完全多头时降为 2）----
    t = 0.0
    bull_all = bool(f.get('ma_bull', f['ma5'] > f['ma10'] > f['ma20'] > f['ma60']))
    if bull_all:
        t += 12
    if _f(f.get('ma20_slope5'), 0.0) > 0:
        t += 7
    if f['close'] > f['ma20']:
        t += 6
    t = min(25.0, t)
    d['trend'] = round(t, 1)
    s += t
    # ---- 动能 25：DIF>DEA 10 + 柱体放大 7（仅正柱 3）+ RSI12 健康 8，红柱衰减扣分 ----
    m = 0.0
    if f['dif'] > f['dea']:
        m += 10
    hh, hp = _f(f.get('macd_hist')), _f(f.get('hist_prev'))
    if f.get('hist_expand') and hh > 0:
        m += 7
    elif hh > 0:
        m += 3
    pen = 0.0
    if hh > 0 and hp > 0 and not f.get('hist_expand'):
        shrink = 1 - hh / hp
        if shrink >= 0.30:
            pen = 5.0
        elif shrink >= 0.10:
            pen = 2.0
    r12 = f['rsi12']
    if 50 < r12 < 75:
        m += 8
    elif 45 <= r12 <= 50 or 75 <= r12 <= 82:
        m += 4
    m = max(0.0, min(25.0, m - pen))
    d['momentum'] = round(m, 1)
    d['momentum_decay_pen'] = pen
    s += m
    # ---- 量能 25：量比档 12/10/7/4 + 放量上涨 8 + 收盘强势 5 - 放量下跌 4 + 缩量回踩 3/4 ----
    v = 0.0
    vr, pct = f['vol_ratio'], f['pct_chg']
    if vr >= 1.5:
        v += 12
    elif vr >= 1.2:
        v += 10
    elif vr >= 1.0:
        v += 7
    elif vr >= 0.85:
        v += 4
    if pct > 0 and vr >= 1.2:
        v += 8            # 放量上涨：资金真进
    if pct > 0 and f.get('day_close_pos', 0.5) >= 0.6:
        v += 5            # 收盘收在当日振幅上半部
    if pct < 0 and vr >= 1.5:
        v -= 4            # 放量下跌：出货嫌疑
    if 0.6 <= vr < 0.9 and f['close'] >= f['ma20'] and not _ma3_bull(f):
        v += 3            # 温和缩量回踩 MA20 未破
    if vr < 0.85 and _ma3_bull(f):
        v += 4            # 多头缩量回调：洗盘
    v = max(0.0, min(25.0, v))
    d['volume'] = round(v, 1)
    s += v
    # ---- 位置 25：贴近关键位 15（取近者）+ MA20 乖离健康 5（仅①用距20日高时）+ 52周位置 5 ----
    pd_ = position_breakdown(f)
    p = pd_['total']
    d['position'] = round(p, 1)
    s += p
    return round(min(100.0, s), 1), d


def resonance(f):
    """量价共振三条（与 basalt 提示词的信心档位同源，机器可算）

    ① 放量上涨：量比≥1.2 且 当日涨跌>0
    ② 多头排列：MA5>MA10>MA20>MA60
    ③ MACD 红柱放大：柱体>0 且较前一日放大
    另算"过热/矛盾"四条（RSI6≥80、缩量上涨、20日涨>30%、60日位置≥95%）
    """
    conds = (
        ('放量上涨', (_f(f.get('vol_ratio'), 0) >= 1.2 and _f(f.get('pct_chg'), 0) > 0)),
        ('多头排列', bool(f.get('ma_bull'))),
        ('红柱放大', bool(f.get('hist_expand')) and _f(f.get('macd_hist'), 0) > 0),
    )
    over = is_overheat(f)[1]     # 过热判定唯一口径：is_overheat（RSI6/60日位置/20日涨幅）
    hits = [n for n, ok in conds if ok]
    return dict(n_hit=len(hits), total=3, hits=hits,
                missing=[n for n, ok in conds if not ok], over=over)


def allowed_bands(f):
    """提示词信心档位的**允许区间集合**（与 SYSTEM 逐条对应）

    关键：提示词 40~69 写的是「只成立一条，**或信号互相矛盾**」，所以「成立两条但存在
    过热项」时 LLM 降到 40~69 是**允许**的（600570：共振2/3、RSI6=85.7、信心62 不算偏离）。
    返回 dict(lo, hi, bands=[[lo,hi],...], reason, over)；lo/hi 是主档（供满仓闸用）。
    """
    r = resonance(f)
    hit, over = r['n_hit'], len(r['over'])
    rsi6 = _f(f.get('rsi6'), 0)
    pos60 = _f(f.get('pos_in_60d'), 0)
    if over >= 2:
        bands = [[0, 39]]
        reason = '过热/矛盾≥2：' + '、'.join(r['over'])
    elif hit >= 3 and pos60 < 0.70 and rsi6 < 80:
        bands = [[85, 100]]
        reason = '三条共振全中且位置/超买达标'
    elif hit >= 2:
        bands = [[70, 84]]
        reason = '共振两条'
        if over >= 1:      # 提示词允许的「信号互相矛盾」档
            bands.append([40, 69])
            reason += '（有%s → 亦允许40~69）' % '、'.join(r['over'])
    else:
        bands = [[40, 69]]
        reason = ('只成立一条' if hit == 1 else '无共振')
    return dict(lo=bands[0][0], hi=bands[0][1], bands=bands, reason=reason, over=r['over'])


def confidence_band(f):
    """主档位（兼容旧调用）→ (lo, hi, reason)"""
    ab = allowed_bands(f)
    return (ab['lo'], ab['hi'], ab['reason'])


def conf_offband(f, conf, tol=5.0):
    """LLM 信心是否偏离所有允许区间（容差 tol 分，避免边界抖动）→ 0/1"""
    try:
        c = _f(conf, 0)
        for lo, hi in allowed_bands(f)['bands']:
            if lo - tol <= c <= hi + tol:
                return 0
        return 1
    except Exception:
        return 0


def position_breakdown(f):
    """位置维 25 分的逐项拆解（v3.0：与 quant_score 同一口径，避免重复计分）

    ① 贴近关键位 15 分：dist = min(距20日高, 距MA20且价在MA20上方)，5% 窗口线性到 0
    ② MA20 乖离健康 5 分：仅当 ① 用的是「距20日高」时给（0~15%），否则与①同源、不给分
    ③ 52 周位置 5 分：30%~95% 给满；<30%（深跌）与 >95%（追高）都不给
    """
    close = _f(f.get('close'))
    hi20 = _f(f.get('hi20'), 0)
    ma20 = _f(f.get('ma20'), 0)
    dev = _f(f.get('ma20_dev'), 99)
    pos250 = _f(f.get('pos_in_250d'), -1)
    dist_hi = ((hi20 - close) / hi20) if hi20 > 0 else 9.9
    dist_hi = max(0.0, dist_hi)
    dist_ma = ((close - ma20) / ma20) if (ma20 > 0 and close >= ma20) else 9.9
    if dist_ma < dist_hi:
        prox_src, dist = 'MA20', dist_ma
    else:
        prox_src, dist = '20日高', dist_hi
    prox = 1 - max(0.0, min(1.0, dist / 0.05))
    p_hi = 15 * prox
    p_dev = 5.0 if (prox_src == '20日高' and 0.0 <= dev <= 15.0) else 0.0
    # v3.1：60日位置≥95%（贴顶追高）时不给 52 周位置分，与过热口径对齐
    p_250 = 5.0 if (0.30 <= pos250 <= 0.95 and _f(f.get('pos_in_60d'), 0) < 0.95) else 0.0
    return dict(total=round(min(25.0, p_hi + p_dev + p_250), 1),
                p_hi=round(p_hi, 1), p_dev=round(p_dev, 1), p_250=round(p_250, 1),
                prox_src=prox_src,
                dist_hi_pct=round(dist_hi * 100, 2) if hi20 > 0 else None,
                ma20_dev=round(dev, 2) if dev != 99 else None,
                pos250=round(pos250, 3) if pos250 >= 0 else None,
                pos60=round(_f(f.get('pos_in_60d'), 0), 3))


def is_overheat(f):
    """过热判定（唯一口径）：RSI6>=80 或 60日位置>=95% 或 20日涨幅>=25%。返回 (bool, reasons[])"""
    rsi6 = _f(f.get('rsi6'), 0.0)
    pos60 = _f(f.get('pos_in_60d'), 0.0)
    chg20 = _f(f.get('chg20'), 0.0)
    reasons = []
    if rsi6 >= 80:      # 与 resonance 的过热项(RSI6>=80)同口径
        reasons.append(f'RSI6={rsi6:.1f}')
    if pos60 >= 0.95:
        reasons.append(f'60日位置{pos60:.0%}')
    if chg20 >= 25:
        reasons.append(f'20日涨幅{chg20:.0f}%')
    return bool(reasons), reasons


def full_gates(f, thr_full_score=None, temp=None):
    """盘后满仓闸门（唯一口径）：分数达标 + 机器档位上限>=85 + 大盘>-6 + 未过热。

    v3.1：档位上限≥85 = 三条共振全中且 60日位置<70%、RSI6<80；
    「成立两条」的 70~84 档最多轻仓，不再给满仓（12-11 定）。
    v3.2（任务 B）：市场温度计 temp 非 None 且 <50 → 不给满仓（直接 False）。
    """
    thr_full_score = _f(thr_full_score, float(_DS['thr_full_score']))
    if temp is not None and _f(temp, 100.0) < 50:
        return False
    band_hi = _band_hi(f)
    over, _ = is_overheat(f)
    return bool((_f(f.get('score_raw'), 0) >= thr_full_score)
                and (band_hi is not None and _f(band_hi, 0) >= 85)
                and (_f(f.get('mkt_adj'), 0) > -6)
                and not over)


def preliminary_level(f, temp=None, mkt_adj=None):
    """T 日收盘后的「公式可买档」（不依赖 LLM），与回测 backtest_auction._signal_on 同口径。

    用途：screener 在应用三道质量过滤之前，先在全市场算出可买档并按 (满仓优先, score, code)
    排名取 topN（研究口径：top10-buyable → 质量过滤）。实盘最终四色仍由 score_and_level 给出。

    返回 '满仓猛干' / '轻仓尝试' / None（非买入档）。
    """
    try:
        temp_v = _f(temp, 50.0)
        if temp_v < 30:
            return None
        band_hi = _band_hi(f)
        if band_hi is None:
            band_hi = allowed_bands(f).get('hi')
        if _f(band_hi, 0) < 40:
            return None
        z = f.get('zones') or price_zones(f)
        score = _f(f.get('score_raw', f.get('score')), 0.0)
        rr_now = _f(z.get('rr_now'), 0.0)
        rr_zone = _f(z.get('rr_zone'), 0.0)
        mkt_v = _f(mkt_adj, 0.0)
        lvl = None
        if (score >= _f(_DS['thr_full_score'], 82.0) and _f(band_hi, 0) >= 85
                and rr_now >= _f(_DS['thr_full_rr'], 1.4)
                and mkt_v > -6 and temp_v >= 50):
            lvl = '满仓猛干'
        elif (score >= _f(_DS['thr_light_score'], 60.0)
              and (rr_now >= _f(_DS['thr_light_rr'], 0.9) or rr_zone >= RR_ZONE_ACTION)):
            lvl = '轻仓尝试'
        if lvl is None:
            return None
        over, _ = is_overheat(f)
        if lvl == '满仓猛干' and _f(f.get('atr_pct'), 0.0) > 6.0:
            lvl = '轻仓尝试'
        if lvl == '满仓猛干' and over:
            lvl = '轻仓尝试'
        elif lvl == '轻仓尝试' and over:
            return None
        return lvl
    except Exception:
        return None


def intraday_market_cap(level, idx_pct):
    """盘中实时大盘修正（针对「昨天情绪好、今天开盘差」的滞后问题）。

    - 沪深300 实时跌幅 <= -1.5%：买入档 → '观望'
    - -1.5% < 跌幅 <= -0.7%：满仓猛干 → '轻仓尝试'（轻仓保留）
    - 其余原样；idx_pct 为 None/非数值不修正。
    """
    if idx_pct is None:
        return level
    p = _safe_num(idx_pct)
    if p is None:
        return level
    if level in ('满仓猛干', '轻仓尝试'):
        if p <= -1.5:
            return '观望'
        if p <= -0.7 and level == '满仓猛干':
            return '轻仓尝试'
    return level


def apply_temp_cap(level, temp, intraday=False):
    """市场温度计对买入档位的封顶（任务 B，12-11）：

    - 收盘口径（intraday=False）：temp<30 → 买入档全部 '观望'；30<=temp<50 → 满仓降轻仓
    - 盘中口径（intraday=True）：情绪数据是上一交易日收盘值，只做「不给满仓」
      （temp<50 时满仓→轻仓），不拿昨日冰点去禁今天的新开仓
    - 其余原样返回；temp 为 None/非数值视为无温度计，不封顶。
    """
    if temp is None:
        return level
    t = _safe_num(temp)
    if t is None:
        return level
    if not intraday and t < 30 and level in ('满仓猛干', '轻仓尝试'):
        return '观望'
    if t < 50 and level == '满仓猛干':
        return '轻仓尝试'
    return level


def _intraday_frac(now=None):
    """当前时点的交易时段进度 frac（线性口径，与 screener 归一同源）。

    两段：9:30–11:30 + 13:00–15:00，共 240 分钟；午休按 11:30 计（frac=0.5）。
    非交易时段 / 周末 / 开盘 15 分钟内（量未稳定）→ None（不归一）。
    now 可显式传入（datetime），便于测试不依赖真实时间。
    """
    import datetime as _dt
    now = now or _dt.datetime.now()
    if now.weekday() >= 5:
        return None
    hm = now.hour * 60 + now.minute
    if hm < 9 * 60 + 30 or hm >= 15 * 60:
        return None
    if hm < 9 * 60 + 45:                       # 开盘 15 分钟内不归一
        return None
    if hm <= 11 * 60 + 30:
        elapsed = hm - (9 * 60 + 30)
    elif hm < 13 * 60:
        elapsed = 120                          # 午休按 11:30 计
    else:
        elapsed = 120 + (hm - 13 * 60)
    return round(elapsed / 240.0, 4)


def normalize_intraday(f, now=None):
    """盘中 vol_ratio 归一到全天口径并重算分（与 screener 同口径，修分数口径不一致）。

    - frac = _intraday_frac(now)；非交易时段/开盘15分钟内/frac<0.15 → f 原样返回
    - 否则 vol_ratio = clamp(vr/frac, 0.02, 6.0)，再 quant_score 重算 score_raw/score_detail/score
    """
    frac = _intraday_frac(now)
    if frac is None or not (0.15 <= frac <= 1.0):
        return f
    vr = _f(f.get('vol_ratio'), 1.0)
    f['vol_ratio'] = round(min(6.0, max(0.02, vr / frac)), 2)
    f['score_raw'], f['score_detail'] = quant_score(f)
    f['score'] = f['score_raw']
    return f


def intraday_level_guard(level, f, temp=None):
    """盘中档位守卫 → (level2, notes[])：过热降档 → 温度计封顶 → 机器档位闸。

    ① is_overheat 且买入档 → '观望'（过热不追，盘中口径）
    ② apply_temp_cap(intraday=True)：情绪为上一交易日收盘值，只做「不给满仓」
    ③ 机器档位 conf_band[1]：<40 → '观望'；<70 且满仓 → '轻仓尝试'
    """
    notes = []
    over, _ = is_overheat(f)
    if over and level in ('满仓猛干', '轻仓尝试'):
        return '观望', ['过热降档']
    level2 = apply_temp_cap(level, temp, intraday=True)
    if level2 != level:
        notes.append(f'温度计降档：{level}→{level2}')
    band_hi = _band_hi(f)
    if band_hi is not None:
        if _f(band_hi, 100) < 40:
            level2 = '观望'
            notes.append(f'机器档位{band_hi}<40：过热封顶，观望')
        elif _f(band_hi, 100) < 70 and level2 == '满仓猛干':
            level2 = '轻仓尝试'
            notes.append(f'机器档位{band_hi}<70：满仓降轻仓')
    return level2, notes


def max_chase_px(buy_hi):
    """最高容忍买价：买区上沿 buy_hi 上浮 CHASE_TOL(1%)。空/异常返回 None。"""
    v = _safe_num(buy_hi)
    return None if v is None else round(v * (1 + CHASE_TOL), 2)


def rr_stars(rr_zone):
    """赔率星级（1~5 星，按回踩赔率 rr_zone）：>=3.0→5，>=2.5→4，>=2.0→3，>=1.5→2，其余 1；
    None/异常 → 0。"""
    v = _safe_num(rr_zone)
    if v is None:
        return 0
    if v >= 3.0:
        return 5
    if v >= 2.5:
        return 4
    if v >= 2.0:
        return 3
    if v >= 1.5:
        return 2
    return 1


def dynamic_buy_lo(f, px):
    """盘中价 px 时的动态买区下沿（明日 MA10 口径）。

    明日 MA10 = (前9日收盘和 + px) / 10；买线下沿含 MA10，所以股价下跌时它也会下移（滞后）。
    """
    m9 = _f(f.get('mean9_prev'))
    sl = _f(f.get('sl') or 0)
    p = _f(px)
    if p <= 0:
        return 0.0
    ma10_dyn = (m9 * 9 + p) / 10 if m9 > 0 else p
    lo = max(ma10_dyn, p * 0.96)
    if sl > 0:
        lo = max(lo, sl * 1.005)
    return round(lo, 3)


def pullback_floor(f):
    """回踩极限位：价格与 MA10 的收敛点 = 前 9 日均价；不得低于止损锚，跌破 MA20 作废。"""
    m9 = _f(f.get('mean9_prev'))
    sl = _f(f.get('sl') or 0)
    ma20 = _f(f.get('ma20') or 0)
    entry, parts = None, []
    if m9 > 0:
        entry = round(m9, 3)
        parts.append(f'MA10收敛{m9:.2f}')
    if sl > 0:
        s_ = round(sl * 1.005, 3)
        parts.append(f'止损锚{s_:.2f}')
        entry = s_ if entry is None else max(entry, s_)
    cancel = round(ma20, 3) if ma20 > 0 else None
    if cancel:
        parts.append(f'跌破{cancel:.2f}作废')
    return dict(entry=entry, cancel=cancel, parts=parts)


def price_zones(f):
    """结构性价位 + 诚实赔率（v2）

    设计口径（短线波段，持有 1~5 个交易日）：
    - 止损 = 1.6×ATR20，且不宽于 −8%、不窄于 −3%
    - 止盈 = max(现价+2.4×ATR20, 现价×1.06, 20日高×1.01)，不高于 +30%
      即「1.5 倍止损距离」为基准，同时尊重 20 日高这一真实阻力位
    - 赔率分别按「现价入场」与「回踩买区入场」计算
    """
    close = _f(f['close'])
    if close <= 0:
        return dict(buy_lo=0.0, buy_hi=0.0, tp1=0.0, tp2=0.0, sl=0.0,
                    rr_now=0.0, rr_zone=0.0, action='不参与', atr_N=0.0,
                    risk_pct=0.0, target_pct=0.0,
                    max_chase=max_chase_px(0.0), rr_stars=rr_stars(0.0),
                    pullback_floor=None, buy_lo_dyn=0.0)
    N = max(_f(f.get('atr20'), 0.0), close * 0.015)      # ATR 下限 1.5%，防退化
    # 止损距离由 ATR 决定：至少 1.6ATR 或 3%，最多 8%。
    risk = max(1.6 * N, close * 0.03)
    risk = min(risk, close * 0.08)
    sl = close - risk
    # 止盈：1.5 倍止损距离（≈2.4N）+ 至少 +6% + 20 日高上方 1%；上限同时受 ATR 与 +30% 约束
    tp1 = max(close + 2.4 * N, close * 1.06, _f(f.get('hi20'), 0.0) * 1.01)
    # 新鲜压力位不作止盈锚点：止盈改用现价 +8%（且不超过该高点）。
    if f.get('hi20_fresh') and _f(f.get('hi20'), 0.0) > close:
        tp1 = min(tp1, close * 1.08, _f(f.get('hi20'), 0.0) * 0.995)
    tp1 = min(tp1, close + 6.0 * N, close * 1.30)
    hi60 = _f(f.get('hi60'), 0.0)
    tp2 = max(close + 4.0 * N, tp1 * 1.10, hi60 if hi60 > tp1 * 1.02 else 0.0)
    tp2 = min(tp2, close * 1.60)
    # 买区：可小幅追（+0.5%），回踩不深于 −4%；且必须高于止损（否则赔率分母为负）
    buy_hi = close * 1.005
    buy_lo = max(_f(f.get('ma10'), 0.0), close - 1.2 * N, close * 0.96, sl * 1.005)
    # v3：MA10 高于现价时 buy_lo 会被顶到现价上方（13/302 只），「等回踩」实际是追高
    buy_lo = min(buy_lo, close * 0.995)
    # v4/B5：买区下沿距止损 ≥1×ATR，否则 rr_zone 虚高（止损贴脸、回踩即扫）
    if buy_lo - sl < N:
        buy_lo = sl + N
    if buy_lo >= buy_hi:
        buy_lo = close * 0.985
    risk = max(close - sl, 0.01)
    rr_now = _f((tp1 - close) / risk, 0.0)
    rr_zone = _f((tp1 - buy_lo) / max(buy_lo - sl, 0.01), 0.0)
    rr_zone = min(rr_zone, 20.0)          # 回踩越接近止损，赔率越极端，封顶避免输出 579 这种噪声值
    if rr_now >= RR_ACTION:
        action = '现价可买'
    elif rr_zone >= RR_ZONE_ACTION:
        action = f'等回踩 {buy_lo:.2f} 再买'
    else:
        action = '不参与'
    return dict(buy_lo=round(buy_lo, 3), buy_hi=round(buy_hi, 3),
                tp1=round(tp1, 3), tp2=round(tp2, 3), sl=round(sl, 3),
                rr_now=round(rr_now, 2), rr_zone=round(rr_zone, 2), action=action,
                atr_N=round(N, 3),
                risk_pct=round((1 - sl / close) * 100, 2),
                target_pct=round((tp1 / close - 1) * 100, 2),
                max_chase=max_chase_px(buy_hi),
                rr_stars=rr_stars(round(rr_zone, 2)),   # 星级与下发的 rr_zone 同口径（避免舍入边界错位）
                pullback_floor=pullback_floor({**f, 'sl': sl}),
                buy_lo_dyn=dynamic_buy_lo({**f, 'sl': sl}, close))


def trailing_stop(entry_px, base_sl, high_since, cur_px, atr_N,
                 mode='breakeven', trigger_pct=5.0, atr_mult=1.6):
    """移动止损：持仓走对后把止损上移，保护利润。

    - breakeven 模式（默认）：涨幅达 trigger_pct% 后，止损抬到成本价 entry_px
    - atr 模式：止损 = 入场以来最高价 - atr_mult×ATR，只上移不下移
    返回 (effective_sl, raised, info)；输入不全返回 (None, False, '')。
    """
    try:
        entry_px = float(entry_px)
        base_sl = float(base_sl)
    except (TypeError, ValueError):
        return None, False, ''
    if entry_px <= 0 or base_sl <= 0:
        return None, False, ''
    if str(mode).lower() == 'atr':
        try:
            high_since = float(high_since)
            atr_N = float(atr_N)
        except (TypeError, ValueError):
            return base_sl, False, ''
        if high_since <= 0 or atr_N <= 0:
            return base_sl, False, ''
        eff = max(base_sl, high_since - atr_mult * atr_N)
        raised = eff > base_sl + 1e-9
        info = (f'ATR跟踪：最高 {high_since:.2f} − {atr_mult}×ATR → 止损 {eff:.2f}'
                if raised else '')
        return eff, raised, info
    # breakeven 模式（默认）：触发线 = 成本 × (1 + trigger_pct%)
    trigger_px = entry_px * (1.0 + trigger_pct / 100.0)
    try:
        hs = float(high_since) if high_since else float(cur_px)
    except (TypeError, ValueError):
        hs = float(cur_px) if cur_px else 0.0
    if hs and hs >= trigger_px:
        eff = max(base_sl, entry_px)
        raised = eff > base_sl + 1e-9
        if raised:
            info = (f'保本锁定：涨幅已达 {trigger_pct}% 触发线({trigger_px:.2f})，'
                    f'止损抬至成本 {entry_px:.2f}')
        else:
            info = f'已达触发线但成本 {entry_px:.2f} ≤ 原止损 {base_sl:.2f}，无需上移'
        return eff, raised, info
    return base_sl, False, ''


LEVEL_COLORS = {'满仓猛干': '#16a34a', '轻仓尝试': '#ca8a04', '观望': '#6b7280', '立即止损': '#dc2626'}


def apply_view_override(level, view, below_sl, in_holdings):
    """LLM 定性对最终档位的覆盖（v2.2 收窄）

    - 跌破止损（价格事实）→ 立即止损，任何观点都不能翻案
    - 观点悲观但没破止损：持仓票只降为「观望」并提示减仓，**不再直接给「立即止损」**
      （历史教训：v2 曾用 LLM 悲观把未破止损的持仓票判止损，次日 +4.55%）
    """
    if below_sl:
        return level, ''
    if view != '悲观':
        return level, ''
    if in_holdings and level != '立即止损':
        return '观望', 'LLM悲观(持仓): 建议减仓并收紧观察，止损仍以价格为准'
    if not in_holdings and level in ('满仓猛干', '轻仓尝试'):
        return '观望', 'LLM悲观: 降为观望'
    return level, ''
ACTION_COLORS = {'现价可买': '#2563eb', '不参与': '#6b7280'}


def final_level(quant_score_v, basalt_view, confidence, risk, below_sl,
                thr_full_score=None, thr_full_conf=None, thr_light_score=None,
                rr_now=9.0, rr_zone=9.0, mkt_adj=0,
                thr_full_rr=None, thr_light_rr=None, band_hi=None):
    """四色终评 v2.2：四道闸

    ① 赔率闸：满仓要求现价赔率 ≥ thr_full_rr；轻仓要求「现价赔率 ≥ thr_light_rr 或 回踩赔率 ≥ RR_ZONE_ACTION(2.0)」
    ② 大盘否决：mkt_adj ≤ -6（大盘极弱）时不给满仓
    ③ 机器档位闸：band_hi < 70（共振不足两条 / 过热≥2 条）时不给满仓
       （LLM 信心在过热票上会给出 62~72，单靠 conf≥70 会被绕过）
    ④ 过热封顶：band_hi < 40（过热/矛盾≥2 条）时最多「观望」，不给任何买入档
    quant_score_v 传 score_raw（四维原始分），不传加因子后的分数，避免阈值随大盘平移
    """
    # C1：门槛单一来源——未传值时一律回退 quantdb.DEFAULT_SETTINGS，不再各自硬编码
    thr_full_score = _f(thr_full_score, float(_DS['thr_full_score']))
    thr_full_conf = _f(thr_full_conf, float(_DS['thr_full_conf']))
    thr_light_score = _f(thr_light_score, float(_DS['thr_light_score']))
    thr_full_rr = _f(thr_full_rr, float(_DS['thr_full_rr']))
    thr_light_rr = _f(thr_light_rr, float(_DS['thr_light_rr']))
    if below_sl:
        return '立即止损'
    # v2.2：机器档位 0~39（过热/矛盾 ≥2 条）→ 最多观望，不给任何买入档
    if band_hi is not None and _f(band_hi, 100) < 40:
        return '观望'
    view = basalt_view or '中性'
    conf = _f(confidence, 0)
    rk = _f(risk, 0.6)
    # 机器档位闸（v3.1）：档位上限 < 85 不给满仓——只有「三条共振全中且 60日位置<70%、
    # RSI6<80」的干净形态才配满仓；「成立两条」（70~84）最多轻仓。
    if band_hi is not None and _f(band_hi, 100) < 85:
        pass
    elif (quant_score_v >= thr_full_score and view == '乐观' and conf >= thr_full_conf
            and rk <= 0.55 and rr_now >= thr_full_rr and _f(mkt_adj, 0) > -6):
        return '满仓猛干'
    # v4/B2：轻仓不再被 LLM 单点乐观打开——必须 score_raw≥轻仓线 + 赔率闸
    if quant_score_v >= thr_light_score and \
            (rr_now >= thr_light_rr or rr_zone >= RR_ZONE_ACTION):
        return '轻仓尝试'
    return '观望'

# -*- coding: utf-8 -*-
"""量化引擎 v4.1：指标计算、反转共振四维评分、结构性价位、四色终评

v4.0 改造要点（2026-12 研究报告集结论落地）：
  - 策略方向由「追涨（趋势/动能/量能/位置正向）」改为「反转共振（超卖/低位/缩量）」
  - regime 闸：市场温度 temp≥55 且 炸板率 zbr≥23.9（日级，来自 market_temp.compute）
  - 入场特征：RSI6≤35、60日位置≤0.30、当日跌幅 3%~7%、ATR20≥2.5%
  - 排序评分：反转四维（超跌趋势/超卖动能/缩量量能/低位位置），每维 0~25，合计 0~100
  - 共振三条：超卖 / 低位 / 缩量；3/3 → 满仓档，2/3 → 轻仓档
  - 出场（v4.1 候选 B）：N=max(ATR20, close*1.5%)；止损=close-3.5N；止盈=close+6N（不封顶）
  - 价位语义为「触价」（盘中 low/high 触及即成交），非收盘确认

v4.2 急跌收阳改造（2026-12-20，依据 47 策略扫描 + 同口径对照）：
  - 入场由「缩量超卖回调（-7%~-3%、缩量）」改为「急跌收阳（当日跌幅≥6%、收盘>开盘、ATR20≥2.5%）」
  - 共振三条改为：超卖(RSI6≤35) / 低位(60日位置≤0.30) / 放量(量比≥1.2)；3/3 → 满仓档，2/3 → 轻仓档
  - 评分四维里的「缩量量能」改为「放量量能」（量比越高、超卖越深越高分）
  - regime 闸默认关闭（REGIME_GATE=False）：急跌收阳多出现在情绪冰点日，regime 过滤恰好筛掉高超额样本

v4.2.1 风险项精简（2026-12-20 探针 §8）：
  - 硬风险项只剩「放量爆量下跌」vr≥2.5 且 pct<0（唯一负超额分组）
  - 20日跌>30% / MA60乖离≤-35% / ATR>10% / RSI6≤5 移入 soft_risks()：仅提示，不再否决/降档
    （C+ATR≥2.5 的 490 个信号里，命中这几项的 T+5 胜率 75~90%，旧口径把它们当“自由落体”误杀）
"""
import math
from quantdb import DEFAULT_SETTINGS as _DS

import pandas as pd

VERSION = 'v4.2.1'
# v4.2：regime 闸是否参与决策（False=仅展示市场温度/炸板率，不再一票否决/封顶）
REGIME_GATE = False

# v4.1 赔率口径常量（审计后重定，研究候选 B / 3.5N-6N）：止损 3.5N、止盈 close+6N（去掉 15% 封顶）。
# 改动理由：v4.0 的 2N 止盈 / 5N 止损让胜率 81.7% 却只有盈亏比 0.44（负偏），
# 回测（real 现金顺序）下不满足用户「胜率 50–60% + 盈亏比≥1.5 + PF≥1.3」的收益形态。
# 注意：这是 2015-2026 全样本研究候选，严格 walk-forward 年化仅约 4.6%，不应视为已稳健验证的 10%。
SL_MULT = 3.5             # 初始止损 = close - 3.5*N
TP_MULT = 6.0             # 止盈 = close + 6N（v4.1 不再用 close*1.15 封顶；无 BE/trail/时间止损）
TP_CAP = None             # None = 不封顶；若改回小数如 0.15 则 tp=min(close+6N, close*(1+cap))
RR_ACTION = 0.35          # 现价入场赔率 ≥0.35 才说「现价可买」（v4.1 rr_now≈1.71）
RR_ZONE_ACTION = 0.35     # 回踩赔率 ≥0.35 才说「等回踩 x 再买」，否则「不参与」
RR_ZONE_LIGHT = 0.60      # 轻仓档回踩赔率兜底线（rr_zone≥该值也视为赔率过闸，前端未用）
MIN_BARS = 60             # 少于 60 根无法算 MA60
CHASE_TOL = 0.01          # 最高容忍价：买区上沿再上浮 1%，超过即放弃（不追）

# v4 regime 闸常量（默认值；可通过 settings regime_temp_min / regime_zbr_min 覆盖）
REGIME_TEMP_MIN = 55.0    # 市场温度下限（expanding 全历史分位口径）
REGIME_ZBR_MIN = 23.9     # 炸板率下限（%）
# v4 入场特征常量（与回测研究口径一致；screener 使用）
ENTRY_RSI6_MAX = 35.0
ENTRY_POS60_MAX = 0.30
ENTRY_PCT_MAX = -3.0
ENTRY_PCT_MIN = -7.0
ENTRY_ATR_MIN = 2.5
# v4.2 急跌收阳入场常量
ENTRY_DROP_MIN = 6.0       # 当日跌幅至少 6%（pct_chg <= -6.0）
ENTRY_YANG_REQUIRED = True # 收阳确认（close > open）
# v4.2 共振三条阈值：超卖 / 低位 / 放量
RES_RSI6 = 35.0
RES_POS60 = 0.30
RES_VR = 1.2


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


def _regime_limits(f=None):
    """v4.1：取 regime 阈值。优先 f 上由调用方从 settings 注入的 regime_temp_min/zbr_min，
    其次模块常量。score_and_level/overview/kline/reassess/auction/_wp_live 都会注入，
    这样设置页改 regime_* 后筛选、终评、竞价、重估不会各说各话。"""
    tmin, zmin = REGIME_TEMP_MIN, REGIME_ZBR_MIN
    if isinstance(f, dict):
        tv = _safe_num(f.get('regime_temp_min'))
        zv = _safe_num(f.get('regime_zbr_min'))
        if tv is not None:
            tmin = tv
        if zv is not None:
            zmin = zv
    return tmin, zmin


def _ma3_bull(f):
    """MA5>MA10>MA20 三元组多头判定（v4 保留兼容；反转策略不使用）。"""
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
    # 「新鲜压力位」= 近3根内刚创的20日高且当日冲高回落；反转策略下止盈仍尊重（上限 15% 已内置）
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
    if len(df) >= 7:
        _pm = _f(df['volume'].iloc[-7:-2].mean())
        vol_ratio_prev = _f(_f(df['volume'].iloc[-2]) / _pm, 1.0) if _pm > 0 else 1.0
    else:
        vol_ratio_prev = 1.0
    chg20 = ((close / _f(df['close'].iloc[-21], close) - 1) * 100) if len(df) > 21 else 0.0
    _dl, _dh = _f(last['low']), _f(last['high'])
    day_close_pos = _f((close - _dl) / max(1e-9, _dh - _dl), 0.5)
    _open = _f(last['open'])
    f = dict(
        date=str(last['date'])[:10], open=_r(_open), close=close,
        is_yang=bool(close > _open),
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
    )
    try:
        _ma20_prev5 = _f(df['ma20'].iloc[-6]) if len(df) >= 6 else 0.0
        f['ma20_prev5'] = _r(_ma20_prev5, 3)
        f['ma20_slope5'] = _r((f['ma20'] / _ma20_prev5 - 1) * 100, 2) if _ma20_prev5 else 0.0
    except Exception:
        f['ma20_prev5'] = 0.0
        f['ma20_slope5'] = 0.0
    f['atr_pct'] = _r(f['atr20'] / close * 100, 2) if close else 0.0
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
    # v4：先把 regime 相关字段挂上（market_temp 由调用方注入 market_temp / zbr），
    # 这样 quant_score / resonance / price_zones 在 compute_features 内部也能拿到同一口径。
    f['score_raw'], f['score_detail'] = quant_score(f)
    f['score'] = f['score_raw']            # 兼容旧调用；加因子后的综合分由调用方算 score_adj
    f['zones'] = price_zones(f)
    f['engine_version'] = VERSION
    return f


# ---------------- v4.0 反转共振评分 ----------------

def _rev_q(f):
    """超卖强度 0~1：q = clip((35 - rsi6)/35, 0, 1)。rsi6≤0 → 1，≥35 → 0。"""
    return max(0.0, min(1.0, (RES_RSI6 - _f(f.get('rsi6'), 50.0)) / RES_RSI6))


def quant_score(f):
    """反转四维原始分 0~100（v4.0）：超跌趋势 25 + 超卖动能 25 + 缩量量能 25 + 低位位置 25

    设计原则（与回测研究 exp32 build() 逐项同口径）：
      ① 超跌趋势 d_trend = round(25*sqrt(q)*0.6, 1)          —— 超跌越深、趋势修复空间越大（0~15）
      ② 超卖动能 d_mom   = round(25*q, 1)                       —— RSI6 越低越超卖（0~25）
      ③ 放量量能 d_vol   = clip(12*clip((vr-0.8)/1.2,0,1)+12.5*q, 0, 25).round(1) —— v4.2 放量承接（0~25）
      ④ 低位位置 d_pos   = clip((p_hi+p_dev+p_250)*(1+clip(q-0.5,0,1)*0.6), 0, 25).round(1)
         p_hi  = 15*clip(dev60/12, 0, 1)   dev60=(ma60-close)/close*100（深度超跌）
         p_dev = 5*clip(((ma20-close)/close*100)/6, 0, 1)（MA20 下方乖离）
         p_250 = 5*clip((0.85-pos60)/0.55, 0, 1)（60日位置越低越好）
    说明：v3.0 的趋势/动能/量能/位置是追涨方向；v4.0 方向整体反转为超跌反转，
    分位 [5,10,25,50,75,90,95] ≈ [29.7,33.9,40.4,48.7,58.1,66.1,69.4]。
    """
    q = _rev_q(f)
    close = _f(f.get('close'))
    ma60 = _f(f.get('ma60'))
    ma20 = _f(f.get('ma20'))
    pos60 = _f(f.get('pos_in_60d'), 0.5)
    vr = _f(f.get('vol_ratio'), 1.0)

    d_trend = round(25.0 * math.sqrt(q) * 0.6, 1)
    d_mom = round(25.0 * q, 1)
    d_vol = round(max(0.0, min(25.0, 12.0 * max(0.0, min(1.0, (vr - 0.8) / 1.2)) + 12.5 * q)), 1)
    dev60 = max(0.0, min(45.0, ((ma60 - close) / close * 100.0) if close > 0 else 0.0))
    p_hi = 15.0 * max(0.0, min(1.0, dev60 / 12.0))
    p_dev = 5.0 * max(0.0, min(1.0, (((ma20 - close) / close * 100.0) / 6.0) if close > 0 else 0.0))
    p_250 = 5.0 * max(0.0, min(1.0, (0.85 - pos60) / 0.55))
    d_pos = round(max(0.0, min(25.0, (p_hi + p_dev + p_250) * (1.0 + max(0.0, min(1.0, q - 0.5)) * 0.6))), 1)

    d = {'trend': d_trend, 'momentum': d_mom, 'volume': d_vol, 'position': d_pos}
    return round(min(100.0, d_trend + d_mom + d_vol + d_pos), 1), d


def position_breakdown(f):
    """位置维 25 分的逐项拆解（v4.0：低位/超跌位置语义，与 quant_score 的 d_pos 同源）

    返回键保持不变（前端详情面板读取 total/p_hi/p_dev/p_250/dist_hi_pct/ma20_dev/pos250/pos60）：
      p_hi  /15：深度超跌 dev60=(MA60−close)/close*100，12% 封顶（原「距20日高」的 15 分位）
      p_dev /5 ：MA20 下方乖离 ((MA20−close)/close*100)/6 线性到 1（原「MA20 乖离健康」的 5 分位）
      p_250 /5 ：60日位置越低越好 (0.85−pos60)/0.55 线性到 1（与 d_pos 的 p_250 同式）
      total  = min(25, (p_hi+p_dev+p_250) * (1 + clip(q−0.5,0,1)*0.6))，与 d_pos 完全一致
    dist_hi_pct 仍回传「距20日高%」（面板按该键展示，仅数值语义参考），ma20_dev 回传 MA20 乖离。
    """
    close = _f(f.get('close'))
    ma20 = _f(f.get('ma20'))
    ma60 = _f(f.get('ma60'))
    hi20 = _f(f.get('hi20'), 0)
    dev = _f(f.get('ma20_dev'), 99)
    pos250 = _f(f.get('pos_in_250d'), -1)
    pos60 = _f(f.get('pos_in_60d'), 0.0)
    q = _rev_q(f)
    dev60 = ((ma60 - close) / close * 100.0) if (close > 0 and ma60 > 0) else 0.0
    dev60_ = max(0.0, min(45.0, dev60))
    below_ma20 = (((ma20 - close) / close * 100.0) if (close > 0 and ma20 > 0) else 0.0)
    p_hi = 15.0 * max(0.0, min(1.0, dev60_ / 12.0))
    p_dev = 5.0 * max(0.0, min(1.0, below_ma20 / 6.0))
    p_250 = 5.0 * max(0.0, min(1.0, (0.85 - pos60) / 0.55))
    total = max(0.0, min(25.0, (p_hi + p_dev + p_250) * (1.0 + max(0.0, min(1.0, q - 0.5)) * 0.6)))
    dist_hi = ((hi20 - close) / hi20) if hi20 > 0 else 9.9
    dist_hi = max(0.0, dist_hi)
    return dict(total=round(total, 1),
                p_hi=round(p_hi, 1), p_dev=round(p_dev, 1), p_250=round(p_250, 1),
                prox_src='低位',
                dist_hi_pct=round(dist_hi * 100, 2) if hi20 > 0 else None,
                ma20_dev=round(dev, 2) if dev != 99 else None,
                pos250=round(pos250, 3) if pos250 >= 0 else None,
                pos60=round(pos60, 3))


def soft_risks(f):
    """v4.2.1 软提示项（只展示，不否决/不降档）→ reasons[]

    20日跌>30% / MA60乖离≤-35% / ATR>10% / RSI6≤5：v4.1 曾当硬风险项，
    但 C+ATR≥2.5 探针（§8）里命中它们的 T+5 胜率 75~90%、超额 +4~+7%，属超跌反弹强信号，改为仅提示。
    """
    out = []
    chg20 = _f(f.get('chg20'), 0.0)
    close = _f(f.get('close'), 0.0)
    ma60 = _f(f.get('ma60'), 0.0)
    atr_pct = _f(f.get('atr_pct'), 0.0)
    rsi6 = _f(f.get('rsi6'), 50.0)
    if chg20 <= -30:
        out.append(f'20日跌幅{chg20:.0f}%')
    if close > 0 and ma60 > 0 and (close / ma60 - 1) <= -0.35:
        out.append(f'MA60乖离{(close / ma60 - 1) * 100:.0f}%')
    if atr_pct > 10.0:
        out.append(f'ATR{atr_pct:.1f}%')
    if rsi6 <= 5:
        out.append(f'RSI6={rsi6:.1f}')
    return out


def is_overheat(f):
    """v4.2.1 硬风险项（唯一否决口径）→ (bool, reasons[])

    硬风险项只剩一条：
      - 放量爆量下跌：vol_ratio≥2.5 且 pct_chg<0（杀跌未止；探针里唯一 T+5 超额为负的分组）
    其余旧风险项（20日跌>30% / MA60乖离≤-35% / ATR>10% / RSI6≤5）见 soft_risks()，仅提示不拦。
    v4.2：市场温度/炸板率不再计入风险项（regime 闸默认关闭）；量比 1.2~2.5 = 放量承接（共振项），≥2.5 = 爆量风险项。
    """
    reasons = []
    vr = _f(f.get('vol_ratio'), 1.0)
    pct = _f(f.get('pct_chg'), 0.0)
    if vr >= 2.5 and pct < 0:
        reasons.append(f'放量下跌(量比{vr:.1f})')
    if REGIME_GATE:
        tmin, zmin = _regime_limits(f)
        mt = _safe_num(f.get('market_temp'))
        if mt is None:
            reasons.append('市场温度缺失')
        elif mt < tmin:
            reasons.append(f'市场温度{mt:.0f}<{tmin:.0f}')
        zb = _safe_num(f.get('zbr'))
        if zb is None:
            reasons.append('炸板率缺失')
        elif zb < zmin:
            reasons.append(f'炸板率{zb:.1f}<{zmin:g}')
    return bool(reasons), reasons


def resonance(f):
    """反转共振三条（与 basalt 提示词/档位同源，机器可算）→ dict(n_hit,total,hits,missing,over)

    ① 超卖：RSI6 ≤ 35
    ② 低位：60日位置 ≤ 0.30
    ③ 放量：量比 ≥ 1.2（v4.2；量比≥2.5 会同时命中「放量下跌」风险项）
    over = 风险/环境项（见 is_overheat），含 regime（v4.1：market_temp / zbr 缺失按不通过，fail-closed）
    """
    rsi6 = _f(f.get('rsi6'), 50.0)
    pos60 = _f(f.get('pos_in_60d'), 0.5)
    vr = _f(f.get('vol_ratio'), 1.0)
    conds = (
        ('超卖', rsi6 <= RES_RSI6),
        ('低位', pos60 <= RES_POS60),
        ('放量', vr >= RES_VR),
    )
    r = is_overheat(f)
    over = r[1]
    hits = [n for n, ok in conds if ok]
    return dict(n_hit=len(hits), total=3, hits=hits,
                missing=[n for n, ok in conds if not ok], over=over)


def allowed_bands(f):
    """提示词信心档位的允许区间（与 SYSTEM 逐条对应）→ dict(lo,hi,bands,reason,over)

    v4 档位：
      风险/环境项 ≥2 条 → 0~39（观望）
      regime 不通过（market_temp<55 或 zbr<23.9，已含在 over 中）→ 最低档
      三共振 3/3 → 85~100（乐观，满仓档）
      二共振 2/3 → 70~84（中性，轻仓档）
      一共振 1/3 → 40~69（中性）
      0 共振     → 0~39（悲观）
    """
    r = resonance(f)
    hit, over = r['n_hit'], len(r['over'])
    reg_bad = _regime_bad(f) if REGIME_GATE else []
    if over >= 2:
        bands = [[0, 39]]
        reason = '风险/环境项≥2：' + '、'.join(r['over'])
    elif reg_bad:
        bands = [[0, 39]]
        reason = 'regime不通过：' + '、'.join(reg_bad)
    elif hit >= 3:
        bands = [[85, 100]]
        reason = '三条共振全中（超卖+低位+放量）'
    elif hit == 2:
        bands = [[70, 84]]
        reason = '共振两条'
    elif hit == 1:
        bands = [[40, 69]]
        reason = '只成立一条'
    else:
        bands = [[0, 39]]
        reason = '无共振'
    return dict(lo=bands[0][0], hi=bands[0][1], bands=bands, reason=reason, over=r['over'])


def _regime_bad(f):
    """regime 不通过原因列表；v4.1 起字段缺失也视为不通过（fail-closed，不再放行）。"""
    out = []
    tmin, zmin = _regime_limits(f)
    mt = _safe_num(f.get('market_temp'))
    if mt is None:
        out.append('市场温度缺失')
    elif mt < tmin:
        out.append(f'市场温度{mt:.0f}<{tmin:.0f}')
    zb = _safe_num(f.get('zbr'))
    if zb is None:
        out.append('炸板率缺失')
    elif zb < zmin:
        out.append(f'炸板率{zb:.1f}<{zmin:g}')
    return out


def regime_ok(temp=None, zbr=None, temp_min=None, zbr_min=None):
    """v4 regime 闸（日级）：temp≥阈值 且 zbr≥阈值。任一为 None 视为不通过。
    v4.1：阈值可由调用方传入（默认模块常量）。"""
    t = _safe_num(temp)
    z = _safe_num(zbr)
    if t is None or z is None:
        return False
    tmin = _safe_num(temp_min)
    zmin = _safe_num(zbr_min)
    tmin = REGIME_TEMP_MIN if tmin is None else tmin
    zmin = REGIME_ZBR_MIN if zmin is None else zmin
    return bool(t >= tmin and z >= zmin)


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


def full_gates(f, thr_full_score=None, temp=None, zbr=None, temp_min=None, zbr_min=None):
    """盘后满仓闸门（唯一口径）：分数达标 + 机器档位上限≥85 + 大盘>-6 + 未过热 + regime 通过。

    v4.0：
      - 档位上限≥85 = 三条共振全中（超卖+低位+缩量）
      - regime 闸：temp≥55 且 zbr≥23.9（temp/zbr 优先用入参，其次 f 内 market_temp/zbr）
      - 过热/风险项：is_overheat 为 True 直接不给满仓
    """
    from quantdb import DEFAULT_SETTINGS as _DS2
    thr_full_score = _f(thr_full_score, float(_DS2['thr_full_score']))
    mt = _safe_num(temp if temp is not None else f.get('market_temp'))
    zb = _safe_num(zbr if zbr is not None else f.get('zbr'))
    # v4.1：显式入参 > f 上注入的 settings 值 > DEFAULT_SETTINGS > 常量
    tmin = _safe_num(temp_min)
    zmin = _safe_num(zbr_min)
    if tmin is None:
        tmin = _safe_num(f.get('regime_temp_min'))
    if zmin is None:
        zmin = _safe_num(f.get('regime_zbr_min'))
    if tmin is None:
        tmin = _f(_DS2.get('regime_temp_min'), REGIME_TEMP_MIN)
    if zmin is None:
        zmin = _f(_DS2.get('regime_zbr_min'), REGIME_ZBR_MIN)
    if REGIME_GATE and (mt is None or zb is None or mt < tmin or zb < zmin):
        return False
    band_hi = _band_hi(f)
    over, _ = is_overheat(f)
    return bool((_f(f.get('score_raw'), 0) >= thr_full_score)
                and (band_hi is not None and _f(band_hi, 0) >= 85)
                and (_f(f.get('mkt_adj'), 0) > -6)
                and not over)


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


def _temp_floor(f=None, temp=None):
    """读取 temp/zbr 下限：f 上注入的 settings 值 > DEFAULT_SETTINGS > 常量（v4.1）"""
    try:
        from quantdb import DEFAULT_SETTINGS as _DS2
        tmin = _f(_DS2.get('regime_temp_min'), REGIME_TEMP_MIN)
        zmin = _f(_DS2.get('regime_zbr_min'), REGIME_ZBR_MIN)
    except Exception:
        tmin, zmin = REGIME_TEMP_MIN, REGIME_ZBR_MIN
    if isinstance(f, dict):
        tv = _safe_num(f.get('regime_temp_min'))
        zv = _safe_num(f.get('regime_zbr_min'))
        if tv is not None:
            tmin = tv
        if zv is not None:
            zmin = zv
    return tmin, zmin


def apply_temp_cap(level, temp, intraday=False, zbr=None, temp_min=None, zbr_min=None):
    """regime 闸对买入档位的封顶（v4.0）：

    - 收盘口径（intraday=False）：temp<55 或 zbr<23.9 → 买入档全部 '观望'
      （regime 不通过 = 环境不支持反转抄底，回测口径直接空仓）
    - 盘中口径（intraday=True）：情绪是上一交易日收盘值，只做「不给满仓」
      （满仓→轻仓），不拿昨日数据去禁今天的新开仓
    - v4.1：temp/zbr 缺失（None）视为 regime 不通过（fail-closed），不再放行满仓。
    - 其余原样返回。
    """
    if not REGIME_GATE:
        return level                     # v4.2：regime 闸关闭（仅展示，不封顶）
    t = _safe_num(temp)
    zb = _safe_num(zbr)
    tmin, zmin = _temp_floor()
    _tm = _safe_num(temp_min)
    _zm = _safe_num(zbr_min)
    if _tm is not None:
        tmin = _tm
    if _zm is not None:
        zmin = _zm
    bad = (t is None) or (zb is None) or (t < tmin) or (zb < zmin)
    if not intraday and bad and level in ('满仓猛干', '轻仓尝试'):
        return '观望'
    if bad and level == '满仓猛干':
        return '轻仓尝试'
    return level


def apply_regime_cap(level, temp=None, zbr=None, intraday=False, temp_min=None, zbr_min=None):
    """别名（语义更清晰）：regime 封顶 = apply_temp_cap。"""
    return apply_temp_cap(level, temp, intraday=intraday, zbr=zbr,
                          temp_min=temp_min, zbr_min=zbr_min)


def _intraday_frac(now=None):
    """当前时点的交易时段进度 frac（线性口径，与 screener 归一同源）。"""
    import datetime as _dt
    now = now or _dt.datetime.now()
    if now.weekday() >= 5:
        return None
    hm = now.hour * 60 + now.minute
    if hm < 9 * 60 + 30 or hm >= 15 * 60:
        return None
    if hm < 9 * 60 + 45:
        return None
    if hm <= 11 * 60 + 30:
        elapsed = hm - (9 * 60 + 30)
    elif hm < 13 * 60:
        elapsed = 120
    else:
        elapsed = 120 + (hm - 13 * 60)
    return round(elapsed / 240.0, 4)


def normalize_intraday(f, now=None):
    """盘中 vol_ratio 归一到全天口径并重算分。

    v4.1：改用 reassess._elapsed_frac 的 U 型时段进度（与 screener.screen 完全同源）；
    之前这里用 _intraday_frac 线性曲线，重筛深析与候选筛选的 score_raw 可能不一致。
    """
    frac = None
    try:
        import reassess as _rs
        frac = _rs._elapsed_frac(now)
    except Exception:
        frac = _intraday_frac(now)
    if frac is None or not (0.15 <= frac <= 1.0):
        return f
    vr = _f(f.get('vol_ratio'), 1.0)
    f['vol_ratio'] = round(min(6.0, max(0.02, vr / frac)), 2)
    f['score_raw'], f['score_detail'] = quant_score(f)
    f['score'] = f['score_raw']
    return f


def intraday_level_guard(level, f, temp=None):
    """盘中档位守卫 → (level2, notes[])：过热/风险降档 → regime 封顶 → 机器档位闸。

    ① is_overheat 且买入档 → '观望'（风险项/环境不通过，盘中口径）
    ② apply_temp_cap(intraday=True)：只做「不给满仓」
    ③ 机器档位 conf_band[1]：<40 → '观望'；<85 且满仓 → '轻仓尝试'
    """
    notes = []
    over, _ = is_overheat(f)
    if over and level in ('满仓猛干', '轻仓尝试'):
        return '观望', ['过热降档']
    level2 = apply_temp_cap(level, temp, intraday=True, zbr=f.get('zbr'),
                            temp_min=f.get('regime_temp_min'), zbr_min=f.get('regime_zbr_min'))
    if level2 != level:
        notes.append(f'温度计降档：{level}→{level2}')
    band_hi = _band_hi(f)
    if band_hi is not None:
        if _f(band_hi, 100) < 40:
            level2 = '观望'
            notes.append(f'机器档位{band_hi}<40：风险封顶，观望')
        elif _f(band_hi, 100) < 85 and level2 == '满仓猛干':
            level2 = '轻仓尝试'
            notes.append(f'机器档位{band_hi}<85：满仓降轻仓')
    return level2, notes


def max_chase_px(buy_hi):
    """最高容忍买价：买区上沿 buy_hi 上浮 CHASE_TOL(1%)。空/异常返回 None。"""
    v = _safe_num(buy_hi)
    return None if v is None else round(v * (1 + CHASE_TOL), 2)


def rr_stars(rr_zone):
    """赔率星级（1~5 星，按回踩赔率 rr_zone，v4.1 重标定到 3.5N/6N 口径）：
    >=2.5→5，>=2.0→4，>=1.5→3，>=1.0→2，其余 1；None/异常 → 0。

    注：v4.1 rr_zone 典型 1.5~3.0（回踩越深越接近止损、赔率越高）。
    """
    v = _safe_num(rr_zone)
    if v is None:
        return 0
    if v >= 2.5:
        return 5
    if v >= 2.0:
        return 4
    if v >= 1.5:
        return 3
    if v >= 1.0:
        return 2
    return 1


def dynamic_buy_lo(f, px):
    """盘中价 px 时的动态买区下沿（v4.1：以 3.5N 止损与现价几何为准，MA10 仅作约束上限）。"""
    N = max(_f(f.get('atr20'), 0.0), _f(px) * 0.015)
    sl = _f(f.get('sl') or 0)
    p = _f(px)
    if p <= 0:
        return 0.0
    lo = max(p - 1.5 * N, p * 0.961)
    if sl > 0:
        lo = max(lo, sl * 1.005)
    return round(min(lo, p * 0.985), 3)


def pullback_floor(f):
    """回踩极限位（v4.1：反向推导——跌到这里就接近 3.5N 止损，跌破即作废）。"""
    N = max(_f(f.get('atr20'), 0.0), _f(f.get('close'), 0.0) * 0.015)
    close = _f(f.get('close'), 0.0)
    sl = _f(f.get('sl') or 0)
    entry, parts = None, []
    if close > 0:
        base = max(sl * 1.005 if sl > 0 else 0.0, close - 1.5 * N)
        entry = round(base, 3)
        parts.append(f'低吸{base:.2f}')
    cancel = round(sl, 3) if sl > 0 else None
    if cancel:
        parts.append(f'跌破{cancel:.2f}止损')
    return dict(entry=entry, cancel=cancel, parts=parts)


def price_zones(f):
    """结构性价位 + 诚实赔率（v4.1 审计后研究候选 B）

    口径：
    - N = max(ATR20, close*1.5%)
    - 止损 sl = close − 3.5*N（不设 8% 上限；仓位 30%/15%）
    - 止盈 tp1 = close + 6.0*N（v4.1 取消 15% 封顶；入场 ATR≥2.5% 时相当于至少 +15%）
    - tp2 = min(max(tp1*1.15, close + 8.0*N), close*1.45)（延伸目标，仅展示）
    - 买区 buy_hi = close*1.02（允许 +2% 跳空开盘），buy_lo = close*0.985（回踩 1.5%）
    - rr_now = (tp1-close)/(close-sl) ≈ 1.71；rr_zone = (tp1-buy_lo)/(buy_lo-sl)，展示上限 3.0
    出场语义：止损用 low 触价、止盈用 high 触价（盘中触及即成交）；无 BE/移动止损/时间止损。
    回测（real 现金顺序、30/15 fixed）胜率 56.6% / 盈亏比 1.94 / PF 2.49 / CAGR 10.39%（样本内）；
    严格 walk-forward 年化仅约 4.6%，属于研究候选，不能当作已稳健验证。
    """
    close = _f(f['close'])
    if close <= 0:
        return dict(buy_lo=0.0, buy_hi=0.0, tp1=0.0, tp2=0.0, sl=0.0,
                    rr_now=0.0, rr_zone=0.0, action='不参与', atr_N=0.0,
                    risk_pct=0.0, target_pct=0.0,
                    max_chase=max_chase_px(0.0), rr_stars=rr_stars(0.0),
                    pullback_floor=None, buy_lo_dyn=0.0)
    N = max(_f(f.get('atr20'), 0.0), close * 0.015)
    sl = close - SL_MULT * N
    tp1 = close + TP_MULT * N
    if TP_CAP is not None:
        tp1 = min(tp1, close * (1.0 + TP_CAP))
    tp2 = min(max(tp1 * 1.15, close + 8.0 * N), close * 1.45)
    buy_hi = close * 1.02
    buy_lo = max(close - 1.5 * N, sl * 1.005, close * 0.961)
    buy_lo = min(buy_lo, close * 0.985)
    risk = max(close - sl, 0.01)
    rr_now = _f((tp1 - close) / risk, 0.0)
    rr_zone = _f((tp1 - buy_lo) / max(buy_lo - sl, 0.01), 0.0)
    rr_zone = min(rr_zone, 3.0)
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
                rr_stars=rr_stars(round(rr_zone, 2)),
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
                thr_full_rr=None, thr_light_rr=None, band_hi=None,
                temp=None, zbr=None, overheat=False,
                regime_temp_min=None, regime_zbr_min=None):
    """四色终评 v4.0：与前端 detail.js 本地推导同形（保证前端可复现）

    满仓猛干：band_hi≥85 且 raw≥thr_full_score 且 观点乐观 且 conf≥thr_full_conf
              且 risk≤0.55 且 rr_now≥thr_full_rr 且 mkt>-6 且 未过热 且 regime 通过
    轻仓尝试：raw≥thr_light_score 且 (rr_now≥thr_light_rr 或 rr_zone≥RR_ZONE_ACTION)
              且 band_hi≥40 且 观点非悲观 且 regime 通过
    否则观望；below_sl → 立即止损。

    参数说明：temp/zbr 为 v4 regime 闸（None 时若 f 内也无该字段则不触发 regime 否决，
    由调用方保证注入；full_gates/apply_temp_cap 在调用方另做兜底）。
    """
    thr_full_score = _f(thr_full_score, float(_DS['thr_full_score']))
    thr_full_conf = _f(thr_full_conf, float(_DS['thr_full_conf']))
    thr_light_score = _f(thr_light_score, float(_DS['thr_light_score']))
    thr_full_rr = _f(thr_full_rr, float(_DS['thr_full_rr']))
    thr_light_rr = _f(thr_light_rr, float(_DS['thr_light_rr']))
    if below_sl:
        return '立即止损'
    # 机器档位 0~39（风险/环境项≥2 或 regime 不通过）→ 最多观望
    if band_hi is not None and _f(band_hi, 100) < 40:
        return '观望'
    # regime 闸（v4.1）：阈值可由调用方传入；temp/zbr 任一缺失按不通过处理（fail-closed）。
    t = _safe_num(temp)
    z = _safe_num(zbr)
    tmin = _safe_num(regime_temp_min)
    zmin = _safe_num(regime_zbr_min)
    tmin = REGIME_TEMP_MIN if tmin is None else tmin
    zmin = REGIME_ZBR_MIN if zmin is None else zmin
    if REGIME_GATE and (t is None or z is None or t < tmin or z < zmin):
        return '观望'
    view = basalt_view or '中性'
    conf = _f(confidence, 0)
    rk = _f(risk, 0.6)
    if (band_hi is not None and _f(band_hi, 100) >= 85
            and quant_score_v >= thr_full_score and view == '乐观' and conf >= thr_full_conf
            and rk <= 0.55 and rr_now >= thr_full_rr and _f(mkt_adj, 0) > -6 and not overheat):
        return '满仓猛干'
    if (quant_score_v >= thr_light_score
            and (rr_now >= thr_light_rr or rr_zone >= RR_ZONE_ACTION)
            and (band_hi is None or _f(band_hi, 100) >= 40) and view != '悲观'):
        return '轻仓尝试'
    return '观望'

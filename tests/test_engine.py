# -*- coding: utf-8 -*-
"""engine 纯函数单元测试（不联网、不碰数据库）

跑法：python -m pytest tests -q   或   python tests/test_engine.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import engine


def _fake_bars(n=120, start=10.0, drift=0.002, amp=0.02, seed=1):
    """构造一段可复现的上升趋势 K 线"""
    import math
    rows = []
    for i in range(n):
        base = start * (1 + drift) ** i
        wob = base * amp * math.sin(i / 3.0 + seed)
        o = base + wob * 0.3
        c = base + wob
        h = max(o, c) * (1 + amp * 0.6)
        l = min(o, c) * (1 - amp * 0.6)
        rows.append(dict(date=f'2026-{1 + i // 28:02d}-{1 + i % 28:02d}', open=round(o, 2),
                         high=round(h, 2), low=round(l, 2), close=round(c, 2),
                         volume=1e6 * (1 + 0.1 * math.sin(i)), amount=1e8))
    return rows


def test_min_bars_returns_none():
    assert engine.compute_features([]) is None
    assert engine.compute_features(_fake_bars(59)) is None
    f = engine.compute_features(_fake_bars(60))
    assert f is not None and f['close'] > 0


def test_features_have_no_nan():
    f = engine.compute_features(_fake_bars(300))
    for k, v in f.items():
        if isinstance(v, float):
            assert v == v, f'{k} 是 NaN'          # NaN != NaN
            assert abs(v) != float('inf'), f'{k} 是 inf'


def test_score_bounds():
    f = engine.compute_features(_fake_bars(300))
    assert 0 <= f['score_raw'] <= 100
    d = f['score_detail']
    assert 0 <= d['trend'] <= 25
    assert 0 <= d['momentum'] <= 25
    assert 0 <= d['volume'] <= 25
    assert 0 <= d['position'] <= 25


def test_momentum_not_double_counted():
    """v1 的 hist>0 与 dif>dea 等价，重复给 18 分；v2 单条件最多 12 分 + RSI 13"""
    f = engine.compute_features(_fake_bars(300))
    d = f['score_detail']
    assert d['momentum'] <= 25
    # 同一根 K 线上 MACD 方向与柱体方向必须一致（数学等价）
    assert (f['macd_hist'] > 0) == (f['dif'] > f['dea'])


def test_zone_geometry():
    for seed in (1, 2, 3, 7):
        f = engine.compute_features(_fake_bars(300, seed=seed))
        z = f['zones']
        assert z['sl'] < f['close'], '止损必须低于现价'
        assert z['tp1'] > f['close'], '止盈必须高于现价'
        assert z['buy_lo'] <= z['buy_hi'], '买区下沿必须 ≤ 上沿'
        assert 3.0 - 1e-6 <= z['risk_pct'] <= 8.0 + 1e-6, f"风险预算越界: {z['risk_pct']}"
        assert z['target_pct'] >= 6.0 - 1e-6, f"止盈空间不足: {z['target_pct']}"
        assert z['rr_now'] == round((z['tp1'] - f['close']) / (f['close'] - z['sl']), 2) \
            or abs(z['rr_now'] - (z['tp1'] - f['close']) / (f['close'] - z['sl'])) < 0.02


def test_rr_now_reasonable():
    """现价赔率 rr_now 必须 ≥1.0（否则不该给"现价可买"）"""
    f = engine.compute_features(_fake_bars(300))
    z = f['zones']
    assert z['rr_now'] >= 1.0
    if z['action'] == '现价可买':
        assert z['rr_now'] >= 1.4


def test_buy_zone_reachable():
    """v1 买区上沿中位在现价下方 5%+（永远等不到）；v2 必须在现价附近"""
    f = engine.compute_features(_fake_bars(300))
    z = f['zones']
    assert z['buy_hi'] <= f['close'] * 1.006
    assert z['buy_lo'] >= f['close'] * 0.955, '回踩买区不应低于现价 4.5%'


def test_position_breakdown_matches_score():
    """v2.2：位置维拆解必须与实际打分一致（603305 实测 7.3 = 2.3+5+0）"""
    bars = _fake_bars(120)
    f = engine.compute_features(bars)
    pd_ = engine.position_breakdown(f)
    score, d = engine.quant_score(f)
    assert abs(pd_['total'] - d['position']) < 0.11, (pd_, d['position'])
    assert abs(pd_['p_hi'] + pd_['p_dev'] + pd_['p_250'] - pd_['total']) < 0.11


def test_resonance_and_confidence_band():
    """v2.2：共振三条机器可算；信心档位与提示词一致（600570 实测 2/3 缺放量 → 70~84）"""
    f = dict(vol_ratio=1.01, pct_chg=0.68, ma_bull=True, hist_expand=True,
             macd_hist=0.906, rsi6=85.7, pos_in_60d=0.894, chg20=12.0)
    r = engine.resonance(f)
    assert r['n_hit'] == 2 and r['missing'] == ['放量上涨'], r
    lo, hi, why = engine.confidence_band(f)
    assert (lo, hi) == (70, 84), (lo, hi, why)

    # 三条全中 + 位置/超买达标 → 85~100
    f2 = dict(f, vol_ratio=1.5, rsi6=60, pos_in_60d=0.50)
    assert engine.resonance(f2)['n_hit'] == 3
    assert engine.confidence_band(f2)[:2] == (85, 100)

    # 三条全中但 RSI6≥80 → 主档 70~84，且允许 40~69（信号矛盾）
    f2b = dict(f2, rsi6=82)
    assert engine.confidence_band(f2b)[:2] == (70, 84)
    assert engine.allowed_bands(f2b)['bands'] == [[70, 84], [40, 69]]

    # 过热两条 → 0~39
    f3 = dict(f, rsi6=88, pos_in_60d=0.97)
    assert engine.confidence_band(f3)[:2] == (0, 39)


def test_conf_offband_uses_allowed_bands():
    base = dict(vol_ratio=1.01, pct_chg=0.68, ma_bull=True, hist_expand=True,
                macd_hist=0.906, pos_in_60d=0.60, chg20=10.0)
    # 共振 2/3、过热 1 条（RSI6≥80）：62 落在允许的 40~69 → 不算偏离
    f_over = dict(base, rsi6=85.7)
    assert engine.conf_offband(f_over, 62) == 0
    # 共振 2/3、无过热：只允许 70~84，62 算偏离
    f_clean = dict(base, rsi6=60)
    assert engine.conf_offband(f_clean, 62) == 1
    assert engine.conf_offband(f_clean, 74) == 0


def test_volume_dim_can_reach_25():
    """v2.2：量能维上限必须是 25（v2.1 实际只有 18，四维满分 93 会让满仓 80 线隐性抬高）"""
    f = dict(ma5=11, ma10=10.8, ma20=10.5, ma60=10, close=10.6, ma20_dev=3.0,
             dif=0.1, dea=0.05, macd_hist=0.1, hist_expand=True,
             rsi6=60, rsi12=62, rsi24=58,
             vol_ratio=1.8, vol_ratio_prev=1.0, pct_chg=3.0, day_close_pos=0.9, ma20_slope5=1.2,
             hi20=10.6, lo20=9.5, hi60=11, lo60=9, lo5=10,
             pos_in_60d=0.7, pos_in_250d=0.6, atr20=0.2, near_hi20=True)
    score, d = engine.quant_score(f)
    assert d['volume'] == 25.0, f"量能维 = {d['volume']}，应为 25"
    assert d['trend'] == 25.0 and d['momentum'] == 25.0
    assert score == 100.0, f'四维全满时应为 100，实际 {score}'


def test_vol_ratio_prev_is_previous_day():
    """v2.1 的 vol_ratio_prev 直接复制了当日值（前端「量比(不含当日)」显示错数）"""
    bars = _fake_bars(120)
    # 最后一天量能放大 5 倍
    bars[-1]['volume'] = bars[-2]['volume'] * 5
    f = engine.compute_features(bars)
    assert f['vol_ratio'] > 2.0, f['vol_ratio']
    assert f['vol_ratio_prev'] < 1.5, f"vol_ratio_prev 应接近前一日常规量比，实际 {f['vol_ratio_prev']}"
    assert abs(f['vol_ratio_prev'] - f['vol_ratio']) > 0.5


def test_band_hi_veto_blocks_full_position():
    """v2.2：机器档位 <70（共振不足/过热≥2）时，LLM 信心再高也不给满仓"""
    kw = dict(quant_score_v=95, basalt_view='乐观', confidence=80, risk=0.3,
              below_sl=False, rr_now=2.0)
    assert engine.final_level(**kw) == '满仓猛干'
    assert engine.final_level(**kw, band_hi=84) == '轻仓尝试'    # 70~84 最多轻仓（v3.1）
    assert engine.final_level(**kw, band_hi=85) == '满仓猛干'    # ≥85 才满仓
    assert engine.final_level(**kw, band_hi=39) == '观望'        # 档位 0~39 → 最多观望
    assert engine.final_level(**kw, band_hi=69) == '轻仓尝试'


def test_view_override_never_overrides_price_stop():
    """v2.2：LLM 悲观不得把未破止损的持仓票判成"立即止损"；破止损由上游先行处理"""
    assert engine.apply_view_override('满仓猛干', '悲观', False, True)[0] == '观望'
    assert engine.apply_view_override('轻仓尝试', '悲观', False, True)[0] == '观望'
    assert engine.apply_view_override('轻仓尝试', '悲观', False, False)[0] == '观望'
    assert engine.apply_view_override('满仓猛干', '悲观', True, True)[0] == '满仓猛干'
    assert engine.apply_view_override('轻仓尝试', '乐观', False, True)[0] == '轻仓尝试'
    assert engine.apply_view_override('观望', '悲观', False, False)[0] == '观望'


def test_final_level_gates():
    ok = dict(quant_score_v=90, basalt_view='乐观', confidence=80, risk=0.3, below_sl=False)
    assert engine.final_level(**ok, rr_now=2.0) == '满仓猛干'
    # 赔率不足 → 不给满仓
    assert engine.final_level(**ok, rr_now=1.0, rr_zone=2.0) != '满仓猛干'
    # 大盘极弱 → 不给满仓
    assert engine.final_level(**ok, rr_now=2.0, mkt_adj=-8) != '满仓猛干'
    # 跌破止损优先
    assert engine.final_level(quant_score_v=95, basalt_view='乐观', confidence=90,
                             risk=0.1, below_sl=True) == '立即止损'
    # 悲观 + 低分 → 观望
    assert engine.final_level(quant_score_v=40, basalt_view='悲观', confidence=70,
                             risk=0.6, below_sl=False, rr_now=2.0) == '观望'
    # v4/B2：乐观但赔率一般且分数达标 → 轻仓
    assert engine.final_level(quant_score_v=70, basalt_view='乐观', confidence=60,
                             risk=0.6, below_sl=False, rr_now=1.0, rr_zone=1.8) == '轻仓尝试'
    # v4/B2：乐观但分数不够轻仓线 → 观望（不再被单点乐观打开）
    assert engine.final_level(quant_score_v=50, basalt_view='乐观', confidence=60,
                             risk=0.6, below_sl=False, rr_now=1.0, rr_zone=1.8) == '观望'
    # 高分但赔率、回踩赔率都差 → 观望
    assert engine.final_level(quant_score_v=90, basalt_view='乐观', confidence=80,
                             risk=0.3, below_sl=False, rr_now=0.5, rr_zone=0.5) == '观望'


def test_hot_stock_not_full_position():
    """过热（RSI6≥85 / 60日位置≥95% / 20日涨≥25%）由 app 层降级；这里校验引擎给出的位置分可识别"""
    f = engine.compute_features(_fake_bars(300, drift=0.012, amp=0.01))
    assert f['pos_in_60d'] > 0.8


def test_trailing_stop_breakeven():
    """移动止损-保本模式：触发线前不动，触发后抬到成本价，且棘轮不回退"""
    # 未触发：最高 10.3 < 触发线 10.5（成本10、5%）→ 保持原止损
    eff, raised, info = engine.trailing_stop(
        entry_px=10.0, base_sl=9.0, high_since=10.3, cur_px=10.2, atr_N=0.5,
        mode='breakeven', trigger_pct=5.0)
    assert eff == 9.0 and raised is False
    # 触发：最高 10.6 ≥ 10.5 → 止损抬到成本 10.0
    eff, raised, info = engine.trailing_stop(
        entry_px=10.0, base_sl=9.0, high_since=10.6, cur_px=10.1, atr_N=0.5,
        mode='breakeven', trigger_pct=5.0)
    assert eff == 10.0 and raised is True and '保本' in info
    # 棘轮：价格回落到 9.8 但最高价已触触发线 → 仍生效（不因回落而解除）
    eff, raised, info = engine.trailing_stop(
        entry_px=10.0, base_sl=9.0, high_since=10.6, cur_px=9.8, atr_N=0.5,
        mode='breakeven', trigger_pct=5.0)
    assert eff == 10.0 and raised is True


def test_trailing_stop_atr_mode():
    """移动止损-ATR跟踪模式：止损=最高-mult×ATR，只上移不下移"""
    # 最高 12、ATR 0.5、mult 1.6 → 跟踪线 11.2 > 原止损 9 → 上移
    eff, raised, info = engine.trailing_stop(
        entry_px=10.0, base_sl=9.0, high_since=12.0, cur_px=11.5, atr_N=0.5,
        mode='atr', atr_mult=1.6)
    assert abs(eff - 11.2) < 1e-6 and raised is True
    # 跟踪线低于原止损（最高价回落）→ 保持原止损不下移
    eff, raised, info = engine.trailing_stop(
        entry_px=10.0, base_sl=9.0, high_since=9.5, cur_px=9.3, atr_N=0.5,
        mode='atr', atr_mult=1.6)
    assert eff == 9.0 and raised is False


def test_trailing_stop_edge():
    """移动止损-边界：输入不全返回 None"""
    assert engine.trailing_stop(0, 9.0, 10.0, 10.0, 0.5)[0] is None
    assert engine.trailing_stop(10.0, None, 10.0, 10.0, 0.5)[0] is None
    assert engine.trailing_stop(10.0, 9.0, None, None, None, mode='atr')[0] == 9.0


def test_is_overheat_and_full_gates():
    """过热唯一口径 + 盘后满仓闸门：分数/档位/大盘/过热四条件"""
    f = dict(rsi6=86, pos_in_60d=0.5, chg20=5, score_raw=90, conf_band=[85, 100], mkt_adj=0)
    assert engine.is_overheat(f)[0] is True          # RSI6=86 ≥ 85 → 过热
    f['rsi6'] = 60
    f['pos_in_60d'] = 0.9
    assert engine.is_overheat(f)[0] is False         # 三项都不达标
    assert engine.full_gates(f) is True              # 分数90≥82、档位上限100≥70、大盘0>-6、未过热
    f['mkt_adj'] = -7
    assert engine.full_gates(f) is False             # 大盘 ≤ -6 → 闸门关闭


def test_position_high_pos60_no_52w_points():
    """60日位置≥95%（贴顶追高）时不给 52 周位置分"""
    f = dict(close=10, hi20=10, ma20=9.5, ma20_dev=5, pos_in_250d=0.66, pos_in_60d=0.98)
    assert engine.position_breakdown(f)['p_250'] == 0.0


def test_max_chase_px():
    """最高容忍价 = buy_hi × (1+CHASE_TOL=1%)，保留 2 位；空/异常 → None"""
    assert engine.CHASE_TOL == 0.01
    assert engine.max_chase_px(10.0) == 10.1
    assert engine.max_chase_px(12.34) == round(12.34 * 1.01, 2)
    assert engine.max_chase_px(None) is None
    assert engine.max_chase_px('abc') is None
    assert engine.max_chase_px(float('nan')) is None


def test_rr_stars():
    """赔率星级：>=3.0→5，>=2.5→4，>=2.0→3，>=1.5→2，其余 1；None/异常 → 0"""
    assert engine.rr_stars(3.0) == 5
    assert engine.rr_stars(4.8) == 5
    assert engine.rr_stars(2.5) == 4
    assert engine.rr_stars(2.0) == 3
    assert engine.rr_stars(1.5) == 2
    assert engine.rr_stars(1.0) == 1
    assert engine.rr_stars(0.0) == 1
    assert engine.rr_stars(None) == 0
    assert engine.rr_stars('abc') == 0


def test_price_zones_has_max_chase_and_rr_stars():
    """price_zones 返回须含 max_chase（≈buy_hi×1.01）与 rr_stars（按 rr_zone 档位）"""
    for seed in (1, 2, 3):
        f = engine.compute_features(_fake_bars(300, seed=seed))
        z = f['zones']
        assert 'max_chase' in z and 'rr_stars' in z
        assert abs(z['max_chase'] - z['buy_hi'] * 1.01) < 0.011, z
        assert z['max_chase'] > z['buy_hi'], '容忍价必须高于买区上沿'
        assert z['rr_stars'] == engine.rr_stars(z['rr_zone'])
        # 星级档位抽查：rr_zone>=3 → 5 星；2.0~2.5 → 3 星
        if z['rr_zone'] >= 3.0:
            assert z['rr_stars'] == 5




def test_dynamic_buy_lo_and_pullback_floor():
    f = dict(mean9_prev=100.0, sl=90.0, ma20=96.0)
    assert engine.dynamic_buy_lo(f, 105) == 100.8      # max((900+105)/10=100.5, 105*0.96=100.8)
    assert engine.dynamic_buy_lo(f, 95) == 99.5        # (900+95)/10
    fl = engine.pullback_floor(dict(mean9_prev=100.0, sl=101.0, ma20=96.0))
    assert fl['entry'] == 101.505                      # max(100, 101*1.005)
    assert fl['cancel'] == 96.0
    fl2 = engine.pullback_floor(dict(mean9_prev=100.0, sl=90.0, ma20=96.0))
    assert fl2['entry'] == 100.0


def test_intraday_frac():
    """时段进度：10:30→0.25、14:00→0.75、午休按11:30计；盘后/开盘15分钟内/周末→None"""
    import datetime as dt
    fri = dt.datetime(2026, 12, 11)            # 周五
    assert engine._intraday_frac(fri.replace(hour=10, minute=30)) == 0.25
    assert engine._intraday_frac(fri.replace(hour=14, minute=0)) == 0.75
    assert engine._intraday_frac(fri.replace(hour=12, minute=0)) == 0.5   # 午休按11:30计
    assert engine._intraday_frac(fri.replace(hour=20, minute=0)) is None  # 非交易时段
    assert engine._intraday_frac(fri.replace(hour=9, minute=40)) is None  # 开盘15分钟内
    assert engine._intraday_frac(dt.datetime(2026, 12, 12, 10, 30)) is None  # 周六


def test_normalize_intraday_scales_vol_ratio_and_rescores():
    """盘中归一：vol_ratio 按时段进度放大，且 score_raw/score 同步重算"""
    import datetime as dt
    base = dict(ma5=11, ma10=10.8, ma20=10.5, ma60=10, close=10.6, ma20_dev=3.0,
                dif=0.1, dea=0.05, macd_hist=0.1, hist_expand=True,
                rsi6=60, rsi12=62, rsi24=58,
                vol_ratio=0.3, pct_chg=1.0, day_close_pos=0.7, ma20_slope5=1.0,
                hi20=10.6, lo20=9.5, hi60=11, lo60=9, lo5=10,
                pos_in_60d=0.5, pos_in_250d=0.5, atr20=0.2)
    fri = dt.datetime(2026, 12, 11)
    # 10:30 → frac=0.25：0.3/0.25=1.2
    f = dict(base)
    out = engine.normalize_intraday(f, now=fri.replace(hour=10, minute=30))
    assert out['vol_ratio'] == 1.2
    sr, sd = engine.quant_score(out)
    assert out['score_raw'] == sr and out['score'] == sr and out['score_detail'] == sd
    # 14:00 → frac=0.75：0.3/0.75=0.4
    f2 = dict(base)
    out2 = engine.normalize_intraday(f2, now=fri.replace(hour=14, minute=0))
    assert out2['vol_ratio'] == 0.4
    # 20:00 非交易时段 → f 原样不动
    f3 = dict(base)
    out3 = engine.normalize_intraday(f3, now=fri.replace(hour=20, minute=0))
    assert out3['vol_ratio'] == 0.3 and 'score_raw' not in out3


def test_intraday_level_guard_overheat():
    """过热买入档 → 观望/过热降档"""
    f = dict(rsi6=90.7, pos_in_60d=0.98, chg20=30)
    lv, notes = engine.intraday_level_guard('满仓猛干', f)
    assert lv == '观望' and notes == ['过热降档']
    lv2, _ = engine.intraday_level_guard('轻仓尝试', f)
    assert lv2 == '观望'


def test_intraday_level_guard_temp_cap():
    """温度计 temp=40（盘中口径）→ 满仓降轻仓，记 note"""
    f = dict(rsi6=50, pos_in_60d=0.5, chg20=5, conf_band=[70, 84])
    lv, notes = engine.intraday_level_guard('满仓猛干', f, temp=40)
    assert lv == '轻仓尝试' and any('温度计' in n for n in notes)


def test_intraday_level_guard_band_gates():
    """机器档位闸：band_hi<40 → 观望；40~69 且满仓 → 轻仓"""
    f_lo = dict(rsi6=50, pos_in_60d=0.5, chg20=5, conf_band=[0, 39])
    lv, notes = engine.intraday_level_guard('满仓猛干', f_lo)
    assert lv == '观望' and any('机器档位' in n for n in notes)
    f_mid = dict(rsi6=50, pos_in_60d=0.5, chg20=5, conf_band=[40, 69])
    lv2, notes2 = engine.intraday_level_guard('满仓猛干', f_mid)
    assert lv2 == '轻仓尝试' and any('机器档位' in n for n in notes2)




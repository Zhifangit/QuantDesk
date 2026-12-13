# -*- coding: utf-8 -*-
"""四项失真修复回归测试

跑法：python -m pytest tests/test_v23.py -q
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import engine


def _base(**kw):
    f = dict(close=10.0, ma5=9.9, ma10=9.7, ma20=9.5, ma60=9.0,
             dif=0.3, dea=0.1, macd_hist=0.4, hist_prev=0.4,
             rsi6=55, rsi12=60, rsi24=55, boll_up=10.5, boll_mid=9.8, boll_dn=9.1,
             vol_ratio=1.0, vol_ratio_prev=1.0, day_close_pos=0.5,
             hi20=10.2, lo20=9.0, hi60=10.8, lo60=8.8, lo5=9.6,
             hi20_fresh=False, atr20=0.3, hi250=11.0, lo250=8.0,
             pct_chg=1.0, chg20=10.0, ma_bull=True, above_all_ma=True,
             macd_golden=True, hist_expand=True, near_hi20=True,
             pos_in_250d=0.6, pos_in_60d=0.6, dist_52w_hi=-7.0,
             ma20_dev=5.0, ytd_low=8.0, ytd_ratio=1.25, big_day_20=True)
    f.update(kw)
    return f


# ---------- 红柱衰减扣分 ----------

def test_momentum_decay_penalty_30():
    f = _base(macd_hist=0.4, hist_prev=1.0, hist_expand=False)  # 缩 60%
    _, d = engine.quant_score(f)
    assert d['momentum_decay_pen'] == 5.0


def test_momentum_decay_penalty_10_30():
    f = _base(macd_hist=0.8, hist_prev=1.0, hist_expand=False)  # 缩 20%
    _, d = engine.quant_score(f)
    assert d['momentum_decay_pen'] == 2.0


def test_momentum_no_penalty_when_expand():
    f = _base(macd_hist=1.0, hist_prev=0.4, hist_expand=True)
    _, d = engine.quant_score(f)
    assert d['momentum_decay_pen'] == 0.0


# ---------- 弱势缩量回踩 +3 ----------

def test_weak_volume_pullback_plus3():
    f = _base(vol_ratio=0.7, ma_bull=False, ma5=9.6, ma10=9.7, ma20=9.9,
              close=10.0, pct_chg=-1.0)
    _, d = engine.quant_score(f)
    # 多头缩量分支不成立（非多头），应走弱势缩量 +3
    assert d['volume'] >= 3


def test_weak_volume_not_given_when_below_ma20():
    f = _base(vol_ratio=0.7, ma_bull=False, ma5=9.6, ma10=9.7, ma20=10.2,
              close=10.0, pct_chg=-1.0)
    _, d = engine.quant_score(f)
    assert d['volume'] == 0.0


# ---------- 新鲜压力位封顶止盈 ----------

def test_fresh_resistance_caps_tp1():
    f = _base(hi20_fresh=True, hi20=10.2, close=9.5)
    z = engine.price_zones(f)
    assert z['tp1'] <= 9.5 * 1.08 + 1e-6
    assert z['tp1'] <= 10.2 * 0.995 + 1e-6


def test_no_fresh_no_cap():
    f = _base(hi20_fresh=False, hi20=10.2, close=9.5)
    z = engine.price_zones(f)
    assert z['tp1'] > 9.5 * 1.08  # 正常锚点应高于 +8%


# ---------- 位置维互斥修复 ----------

def test_position_prox_from_ma20_when_pulled_back():
    # 回踩到 MA20 附近（距 MA20 1%），远离 20 日高（距 10%）→ 应拿贴近分，来源 MA20
    f = _base(close=9.6, ma20=9.5, hi20=10.6, ma20_dev=1.0)
    pd_ = engine.position_breakdown(f)
    assert pd_['prox_src'] == 'MA20'
    assert pd_['p_hi'] > 10


def test_position_no_prox_when_broken_below_ma20():
    # 破位（close < ma20）→ 贴近分不给
    f = _base(close=9.3, ma20=9.5, hi20=10.6, ma20_dev=-2.0)
    pd_ = engine.position_breakdown(f)
    assert pd_['p_hi'] == 0.0


def test_position_new_high_still_full():
    f = _base(close=10.2, ma20=9.5, hi20=10.2, ma20_dev=7.0)
    pd_ = engine.position_breakdown(f)
    assert pd_['prox_src'] == '20日高'
    assert pd_['p_hi'] >= 14.9


def test_position_breakdown_matches_score_v23():
    f = _base()
    _, d = engine.quant_score(f)
    pd_ = engine.position_breakdown(f)
    assert abs(pd_['total'] - d['position']) < 0.11
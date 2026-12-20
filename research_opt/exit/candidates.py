# -*- coding: utf-8 -*-
"""候选规则的实现（含网格之外用于机制拆解/严格无前视检验的变体）。"""
import numpy as np
import engine as E


def strong_d2_ge1(U):
    return E.sim_strong_extend(U, 2, 1.0, 3, 10)


def strong_d2_ge2(U):
    return E.sim_strong_extend(U, 2, 2.0, 3, 10)


def strong_d2_ge5(U):
    return E.sim_strong_extend(U, 2, 5.0, 3, 10)


def strong_d1_ge3(U):
    return E.sim_strong_extend(U, 1, 3.0, 3, 10)


def strong_d1_ge5(U):
    return E.sim_strong_extend(U, 1, 5.0, 3, 10)


def strong_d1_ge7(U):
    return E.sim_strong_extend(U, 1, 7.0, 3, 10)


def strong_d1_ge7_to5(U):
    return E.sim_strong_extend(U, 1, 7.0, 3, 5)


def strong_d1_ge5_to5(U):
    return E.sim_strong_extend(U, 1, 5.0, 3, 5)


def strong_d1_ge3_to5(U):
    return E.sim_strong_extend(U, 1, 3.0, 3, 5)


def strong_d2_ge1_ride_open(U):
    return E.ride_overlay(U, *strong_d2_ge1(U), mode='open')


def strong_d2_ge2_ride_open(U):
    return E.ride_overlay(U, *strong_d2_ge2(U), mode='open')


def strong_d2_ge5_ride_open(U):
    return E.ride_overlay(U, *strong_d2_ge5(U), mode='open')


def strong_d1_ge3_ride_open(U):
    return E.ride_overlay(U, *strong_d1_ge3(U), mode='open')


def strong_d1_ge5_ride_open(U):
    return E.ride_overlay(U, *strong_d1_ge5(U), mode='open')


def strong_d1_ge7_ride_open(U):
    return E.ride_overlay(U, *strong_d1_ge7(U), mode='open')


def strong_d1_ge7_to5_ride_open(U):
    return E.ride_overlay(U, *strong_d1_ge7_to5(U), mode='open')


def tp_close(U, tp=6.0, h=3):
    return E.sim_close_trigger(U, h, tp=tp, exec_='close')


def tp_nextopen(U, tp=6.0, h=3):
    return E.sim_close_trigger(U, h, tp=tp, exec_='next_open')


def tp_ride(U, tp=6.0, h=3, mode='open'):
    return E.ride_overlay(U, *E.sim_close_trigger(U, h, tp=tp, exec_='close'), mode=mode)


def _ride_exit(U, i, h0):
    """从 h0 收盘涨停被封开始，找第一个可卖点。返回 (h, ret, kind)。"""
    for d in range(h0 + 1, U.H + 1):
        if not np.isfinite(U.open_ret[i, d]):
            break
        if not U.lim_open[i, d]:
            return d, U.open_ret[i, d], 'ride_open'
        if not U.lim_close[i, d]:
            return d, U.r[i, d], 'ride_open'
    d = U.H
    while d > h0 and not np.isfinite(U.r[i, d]):
        d -= 1
    return d, U.r[i, d], 'ride_close'


def tp_strict(U, tp=6.0, base_h=3, ride=True):
    """严格口径：收盘确认止盈/T+3定时卖，若触发日非涨停 → 次日开盘卖；若触发日收盘涨停
    （或 T+3 收盘涨停）→ 不卖，持有到开板（开盘非涨停→开盘卖；开盘涨停但盘中开板→收盘卖）。"""
    nt = U.nt
    eh = np.full(nt, base_h, dtype=int)
    er = U.r[:, base_h].copy()
    ek = np.array(['time'] * nt, dtype=object)
    done = np.zeros(nt, dtype=bool)
    for d in range(1, base_h):
        trig = (~done) & (U.r[:, d] >= tp)
        if not trig.any():
            continue
        if not ride:
            eh[trig] = d + 1; er[trig] = U.open_ret[trig, d + 1]; ek[trig] = 'TP'; done |= trig
            continue
        nos = trig & ~U.lim_close[:, d]
        sealed = trig & U.lim_close[:, d]
        eh[nos] = d + 1; er[nos] = U.open_ret[nos, d + 1]; ek[nos] = 'TP'; done |= nos
        for i in np.where(sealed)[0]:
            h, r, knd = _ride_exit(U, i, d)
            eh[i] = h; er[i] = r; ek[i] = knd; done[i] = True
    if ride:
        sealed0 = (~done) & U.lim_close[:, base_h]
        for i in np.where(sealed0)[0]:
            h, r, knd = _ride_exit(U, i, base_h)
            eh[i] = h; er[i] = r; ek[i] = knd; done[i] = True
    return eh, er, ek


def tp_strict_ride(U, tp=6.0, base_h=3):
    return tp_strict(U, tp, base_h, ride=True)


def strong_stop(U, d=2, s=1.0, sl=5.0, short_h=3, long_h=10):
    """强则持有到 long_h、弱则 short_h，全程叠加固定百分比盘中止损 sl（保守成交）。"""
    nt = U.nt
    strong = U.r[:, d] >= s
    target = np.where(strong, long_h, short_h).astype(int)
    ar = np.arange(nt)
    eh = target.copy()
    er = U.r[ar, target].copy()
    ek = np.where(strong, 'strong_hold', 'time').astype(object)
    done = np.zeros(nt, dtype=bool)
    stop_ret = -float(sl)
    for day in range(1, long_h + 1):
        live = (~done) & (day <= target)
        hit = live & (U.lo_ret[:, day] <= stop_ret)
        if hit.any():
            eh[hit] = day
            er[hit] = np.minimum(U.open_ret[hit, day], stop_ret)
            ek[hit] = 'SL'
            done |= hit
    return eh, er, ek


def strong_atr_stop(U, d=2, s=1.0, k=2.0, short_h=3, long_h=10):
    nt = U.nt
    strong = U.r[:, d] >= s
    target = np.where(strong, long_h, short_h).astype(int)
    ar = np.arange(nt)
    eh = target.copy()
    er = U.r[ar, target].copy()
    ek = np.where(strong, 'strong_hold', 'time').astype(object)
    done = np.zeros(nt, dtype=bool)
    stop_ret = -k * U.atr_pct
    for day in range(1, long_h + 1):
        live = (~done) & (day <= target)
        hit = live & (U.lo_ret[:, day] <= stop_ret)
        if hit.any():
            eh[hit] = day
            er[hit] = np.minimum(U.open_ret[hit, day], stop_ret[hit])
            ek[hit] = 'SL'
            done |= hit
    return eh, er, ek


def strong_limitride_strict(U, d=2, s=1.0, short_h=3, long_h=10):
    """强/弱规则 + 收盘涨停不卖，直到开板。"""
    return E.ride_overlay(U, *E.sim_strong_extend(U, d, s, short_h, long_h), mode='open')


# 候选清单（名称 → fn, family, 描述）
def candidate_dict():
    C = {}
    def add(name, family, desc, fn):
        C[name] = dict(name=name, family=family, desc=desc, fn=fn)
    add('fixed_h1', 'baseline_family', '固定持有 T+1 收盘卖', lambda U: E.sim_fixed(U, 1))
    add('fixed_h3', 'baseline', '基准：固定持有 T+3 收盘卖', lambda U: E.sim_fixed(U, 3))
    add('fixed_h5', 'baseline_family', '固定持有 T+5 收盘卖', lambda U: E.sim_fixed(U, 5))
    add('strong_d2_ge1_to10', 'conditional', 'T+2收盘>=+1% → 持有到T+10，否则T+3', strong_d2_ge1)
    add('strong_d2_ge2_to10', 'conditional', 'T+2收盘>=+2% → T+10，否则T+3', strong_d2_ge2)
    add('strong_d2_ge5_to10', 'conditional', 'T+2收盘>=+5% → T+10，否则T+3', strong_d2_ge5)
    add('strong_d1_ge3_to10', 'conditional', 'T+1收盘>=+3% → T+10，否则T+3', strong_d1_ge3)
    add('strong_d1_ge5_to10', 'conditional', 'T+1收盘>=+5% → T+10，否则T+3', strong_d1_ge5)
    add('strong_d1_ge7_to10', 'conditional', 'T+1收盘>=+7% → T+10，否则T+3', strong_d1_ge7)
    add('strong_d1_ge7_to5', 'conditional', 'T+1收盘>=+7% → T+5，否则T+3', strong_d1_ge7_to5)
    add('strong_d1_ge5_to5', 'conditional', 'T+1收盘>=+5% → T+5，否则T+3', strong_d1_ge5_to5)
    add('strong_d1_ge3_to5', 'conditional', 'T+1收盘>=+3% → T+5，否则T+3', strong_d1_ge3_to5)
    add('strong_d2_ge1_ride_open', 'conditional+ride', 'strong_d2_ge1 + 涨停封板不卖/开板卖', strong_d2_ge1_ride_open)
    add('strong_d2_ge2_ride_open', 'conditional+ride', 'strong_d2_ge2 + 涨停ride', strong_d2_ge2_ride_open)
    add('strong_d2_ge5_ride_open', 'conditional+ride', 'strong_d2_ge5 + 涨停ride', strong_d2_ge5_ride_open)
    add('strong_d1_ge3_ride_open', 'conditional+ride', 'strong_d1_ge3 + 涨停ride', strong_d1_ge3_ride_open)
    add('strong_d1_ge5_ride_open', 'conditional+ride', 'strong_d1_ge5 + 涨停ride', strong_d1_ge5_ride_open)
    add('strong_d1_ge7_ride_open', 'conditional+ride', 'strong_d1_ge7 + 涨停ride', strong_d1_ge7_ride_open)
    add('strong_d1_ge7_to5_ride_open', 'conditional+ride', 'strong_d1_ge7_to5 + 涨停ride', strong_d1_ge7_to5_ride_open)
    add('strong_d2_ge1_sl3', 'conditional+stop', 'strong_d2_ge1 + 盘中止损-3%', lambda U: strong_stop(U, 2, 1.0, 3.0))
    add('strong_d2_ge1_sl5', 'conditional+stop', 'strong_d2_ge1 + 盘中止损-5%', lambda U: strong_stop(U, 2, 1.0, 5.0))
    add('strong_d2_ge1_sl8', 'conditional+stop', 'strong_d2_ge1 + 盘中止损-8%', lambda U: strong_stop(U, 2, 1.0, 8.0))
    add('strong_d2_ge1_atr15', 'conditional+stop', 'strong_d2_ge1 + 盘中止损1.5ATR', lambda U: strong_atr_stop(U, 2, 1.0, 1.5))
    add('strong_d2_ge1_atr20', 'conditional+stop', 'strong_d2_ge1 + 盘中止损2.0ATR', lambda U: strong_atr_stop(U, 2, 1.0, 2.0))
    add('strong_d2_ge5_sl5', 'conditional+stop', 'strong_d2_ge5 + 盘中止损-5%', lambda U: strong_stop(U, 2, 5.0, 5.0))
    add('tp6_close', 'take_profit', '收盘>=+6%则当日收盘卖，否则T+3收盘', lambda U: tp_close(U, 6.0, 3))
    add('tp6_nextopen', 'take_profit_strict', '收盘>=+6% → 次日开盘卖（无ride），否则T+3收盘', lambda U: tp_nextopen(U, 6.0, 3))
    add('tp6_ride_open', 'take_profit+ride', 'TP+6%收盘确认 + 收盘涨停不卖/开板卖', lambda U: tp_ride(U, 6.0, 3, 'open'))
    add('tp6_ride_close', 'take_profit+ride', 'TP+6% + 涨停只按收盘确认开板', lambda U: tp_ride(U, 6.0, 3, 'close'))
    add('tp6_strict_ride', 'take_profit+ride_strict', 'TP+6%严格口径：非涨停次日开盘卖；涨停开板才卖', lambda U: tp_strict_ride(U, 6.0, 3))
    add('tp6_strict_noride', 'take_profit_strict', 'TP+6%严格口径：非涨停次日开盘卖，无涨停处理', lambda U: tp_strict(U, 6.0, 3, ride=False))
    add('tp10_ride_open', 'take_profit+ride', 'TP+10% + 涨停ride', lambda U: tp_ride(U, 10.0, 3, 'open'))
    add('limitride_open_fixed_h1', 'limit_ride', 'T+1收盘卖；若T+1收盘涨停→开板才卖', lambda U: E.ride_overlay(U, *E.sim_fixed(U, 1), mode='open'))
    add('limitride_open_fixed_h3', 'limit_ride', 'T+3收盘卖；若T+3收盘涨停→开板才卖', lambda U: E.ride_overlay(U, *E.sim_fixed(U, 3), mode='open'))
    add('intra_sl5_h10', 'intraday_sltp', '持有到T+10，盘中止损-5%', lambda U: E.sim_intraday(U, 10, sl=5))
    add('intra_sl3_h10', 'intraday_sltp', '持有到T+10，盘中止损-3%', lambda U: E.sim_intraday(U, 10, sl=3))
    add('close_sl8_h10_c', 'close_sltp', '持有到T+10，收盘<=-8%止损(收盘成交)', lambda U: E.sim_close_trigger(U, 10, sl=8, exec_='close'))
    add('intra_tp6_h3', 'intraday_sltp', '盘中止盈+6%，否则T+3收盘', lambda U: E.sim_intraday(U, 3, tp=6))
    return C

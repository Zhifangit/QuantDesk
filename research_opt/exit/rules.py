# -*- coding: utf-8 -*-
"""预注册的卖出规则网格（规则数量约 300；用于训练段筛选、OOS 验证，不以全样本择优）。"""
import engine as E


def _fmt(x):
    return str(x).replace('.', 'p').replace('-', 'm')


def registry():
    R = []

    def add(name, family, params, fn):
        R.append(dict(name=name, family=family, params=params, fn=fn))

    # ---------------- 1) 固定持有 T+1..T+10 收盘
    for h in range(1, 11):
        add(f'fixed_h{h}', 'fixed', f'h={h}', lambda U, h=h: E.sim_fixed(U, h))

    # ---------------- 2) 收盘确认止损/止盈（同收盘成交 c / 次日开盘成交 no）
    for ex, exn in (('close', 'c'), ('next_open', 'no')):
        for sl in (3, 5, 8, 10):
            for h in (3, 5, 10):
                add(f'close_sl{sl}_h{h}_{exn}', 'close_sltp', f'sl=-{sl};base={h};exec={ex}',
                    lambda U, h=h, sl=sl, ex=ex: E.sim_close_trigger(U, h, sl=sl, exec_=ex))
        for tp in (5, 8, 10, 15, 20):
            for h in (3, 5, 10):
                add(f'close_tp{tp}_h{h}_{exn}', 'close_sltp', f'tp=+{tp};base={h};exec={ex}',
                    lambda U, h=h, tp=tp, ex=ex: E.sim_close_trigger(U, h, tp=tp, exec_=ex))
        for sl, tp in ((3, 6), (5, 8), (5, 10), (8, 15)):
            for h in (3, 5, 10):
                add(f'close_sl{sl}_tp{tp}_h{h}_{exn}', 'close_sltp',
                    f'sl=-{sl};tp=+{tp};base={h};exec={ex}',
                    lambda U, h=h, sl=sl, tp=tp, ex=ex: E.sim_close_trigger(U, h, sl=sl, tp=tp, exec_=ex))

    # ---------------- 3) 盘中止损/止盈（日K近似，保守成交，止损优先）
    for sl in (3, 5, 8):
        for h in (3, 5, 10):
            add(f'intra_sl{sl}_h{h}', 'intraday_sltp', f'sl=-{sl};base={h}',
                lambda U, h=h, sl=sl: E.sim_intraday(U, h, sl=sl))
    for tp in (6, 10, 15):
        for h in (3, 5, 10):
            add(f'intra_tp{tp}_h{h}', 'intraday_sltp', f'tp=+{tp};base={h}',
                lambda U, h=h, tp=tp: E.sim_intraday(U, h, tp=tp))
    for sl, tp in ((3, 6), (5, 10), (8, 15)):
        for h in (3, 5, 10):
            add(f'intra_sl{sl}_tp{tp}_h{h}', 'intraday_sltp', f'sl=-{sl};tp=+{tp};base={h}',
                lambda U, h=h, sl=sl, tp=tp: E.sim_intraday(U, h, sl=sl, tp=tp))
    for k in (1.0, 1.5, 2.0, 2.5, 3.0):
        for h in (3, 5, 10):
            add(f'intra_atr{_fmt(k)}_h{h}', 'intraday_sltp', f'stop=-{k}*ATR;base={h}',
                lambda U, h=h, k=k: E.sim_intraday(U, h, atr_k=k))
    for k in (1.5, 2.0, 2.5):
        for tp in (10, 15):
            for h in (3, 5):
                add(f'intra_atr{_fmt(k)}_tp{tp}_h{h}', 'intraday_sltp',
                    f'stop=-{k}*ATR;tp=+{tp};base={h}',
                    lambda U, h=h, k=k, tp=tp: E.sim_intraday(U, h, tp=tp, atr_k=k))

    # ---------------- 4) 移动止损 / 保本 / 涨停连板
    for x in (3, 5, 8, 10):
        for h in (3, 5, 10):
            add(f'trail_high{x}_h{h}', 'trail', f'high_drawdown={x}%;base={h}',
                lambda U, h=h, x=x: E.sim_trail_pct(U, h, x))
    for arm in (3, 5):
        for x in (5, 8):
            for h in (5, 10):
                add(f'trail_high{x}_arm{arm}_h{h}', 'trail', f'high_drawdown={x}%;arm_gain={arm}%;base={h}',
                    lambda U, h=h, x=x, arm=arm: E.sim_trail_pct(U, h, x, arm_gain=arm))
    for k in (1.5, 2.0, 2.5, 3.0):
        for h in (3, 5, 10):
            add(f'trail_atr{_fmt(k)}_h{h}', 'trail', f'trail={k}*ATR;base={h}',
                lambda U, h=h, k=k: E.sim_trail_atr(U, h, k))
    for arm in (3, 5):
        for k in (2.0, 2.5):
            for h in (5, 10):
                add(f'trail_atr{_fmt(k)}_arm{arm}_h{h}', 'trail', f'trail={k}*ATR;arm_gain={arm}%;base={h}',
                    lambda U, h=h, k=k, arm=arm: E.sim_trail_atr(U, h, k, arm_gain=arm))
    for trig in (3, 5, 8, 10):
        for h in (3, 5, 10):
            add(f'breakeven{trig}_h{h}', 'trail', f'arm_gain={trig}%;stop=entry;base={h}',
                lambda U, h=h, trig=trig: E.sim_breakeven(U, h, trig))
    for trig in (3, 5, 8):
        for buf in (0.5, 1.0):
            for h in (5, 10):
                add(f'breakeven{trig}_buf{_fmt(buf)}_h{h}', 'trail',
                    f'arm_gain={trig}%;stop=entry+{buf}%;base={h}',
                    lambda U, h=h, trig=trig, buf=buf: E.sim_breakeven(U, h, trig, buffer_ret=buf))
    for mode in ('open', 'close'):
        for h in (1, 3, 5, 10):
            add(f'limitride_{mode}_fixed_h{h}', 'limit_ride', f'mode={mode};base={h}',
                lambda U, h=h, mode=mode: E.ride_overlay(U, *E.sim_fixed(U, h), mode=mode))
        for tp in (6, 10):
            add(f'limitride_{mode}_close_tp{tp}_h3', 'limit_ride', f'mode={mode};tp=+{tp}%;base=3',
                lambda U, tp=tp, mode=mode: E.ride_overlay(
                    U, *E.sim_close_trigger(U, 3, tp=tp, exec_='close'), mode=mode))
        add(f'limitride_{mode}_strong_ge3_to10', 'limit_ride', f'mode={mode};strong r1>=3 -> 10',
            lambda U, mode=mode: E.ride_overlay(
                U, *E.sim_strong_extend(U, 1, 3.0, 3, 10), mode=mode))

    # ---------------- 5) 条件退出
    for ex, exn in (('close', 'c'), ('next_open', 'no')):
        for th in (-2, -1, 0, 1):
            for h in (3, 5, 10):
                add(f'weak_r1_lt{_fmt(th)}_h{h}_{exn}', 'conditional',
                    f'r1<{th}% -> exit at T+1 {ex}; else hold {h}',
                    lambda U, h=h, th=th, ex=ex: E.sim_weak(U, h, 1, th, ex))
        for th in (-1, 0):
            for h in (3, 5, 10):
                add(f'weak_r2_lt{_fmt(th)}_h{h}_{exn}', 'conditional',
                    f'r2<{th}% -> exit at T+2 {ex}; else hold {h}',
                    lambda U, h=h, th=th, ex=ex: E.sim_weak(U, h, 2, th, ex))
    for d in (1, 2):
        for s in (1, 2, 3, 5, 7):
            for lh in (5, 10):
                add(f'strong_d{d}_ge{_fmt(s)}_to{lh}_short3', 'conditional',
                    f'r{d}>={s}% -> hold {lh}; else 3',
                    lambda U, d=d, s=s, lh=lh: E.sim_strong_extend(U, d, s, 3, lh))
    for s in (2, 3, 5):
        for x in (5, 8):
            add(f'strong_d1_ge{s}_trail{x}_to10', 'conditional',
                f'r1>={s}% -> trail {x}% (cap 10); else max 3',
                lambda U, s=s, x=x: E.sim_strong_trail(U, 1, s, x, 3, 10))
    for x in (3, 5, 8):
        for h in (5, 10):
            add(f't1profit_trail{x}_h{h}', 'conditional',
                f'r1<=0 -> T+1 close; r1>0 -> trail {x}%; fallback {h}',
                lambda U, h=h, x=x: E.sim_t1_profit_trail(U, h, x))
    for ma in ('ma5', 'ma10'):
        for ex, exn in (('close', 'c'), ('next_open', 'no')):
            for h in (5, 10):
                add(f'{ma}_break_h{h}_{exn}', 'conditional', f'close<{ma} -> exit {ex}; fallback {h}',
                    lambda U, h=h, ma=ma, ex=ex: E.sim_ma(U, ma, h, ex))

    # 去重保护
    names = [r['name'] for r in R]
    assert len(names) == len(set(names)), 'duplicate rule names'
    return R


if __name__ == '__main__':
    R = registry()
    from collections import Counter
    print('total rules', len(R), Counter(r['family'] for r in R))

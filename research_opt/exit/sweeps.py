# -*- coding: utf-8 -*-
"""参数邻域稳健性：强/弱持有阈值×止损、止盈阈值×涨停ride/严格口径。输出 strong_sweep.csv、tp_sweep.csv。"""
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd
import engine as E
import candidates as C

OUT = E.OUT
U = E.U('filtered')
Ur = U.subset(U.rk == 1)
mask = U.rk == 1
OOS_START = E.first_date_ge('2021-01-01')

def strong_close_stop(U, d=2, s=1.0, sl=8.0, short_h=3, long_h=10, exec_='next_open'):
    nt = U.nt
    strong = U.r[:, d] >= s
    target = np.where(strong, long_h, short_h).astype(int)
    ar = np.arange(nt)
    eh = target.copy(); er = U.r[ar, target].copy()
    ek = np.where(strong, 'strong_hold', 'time').astype(object)
    done = np.zeros(nt, dtype=bool)
    for day in range(1, long_h + 1):
        live = (~done) & (day < target)
        trig = live & (U.r[:, day] <= -sl)
        if not trig.any():
            continue
        if exec_ == 'close':
            eh[trig] = day; er[trig] = U.r[trig, day]; ek[trig] = 'SL'; done |= trig
        else:
            eh[trig] = day + 1; er[trig] = U.open_ret[trig, day + 1]; ek[trig] = 'SL'; done |= trig
    return eh, er, ek

def eval_rule(name, family, desc, eh, er, ek, store, extra=None):
    df = E.attach_meta(U, eh, er, ek)
    out = dict(rule=name, family=family, desc=desc)
    for nm, m in (('all', np.ones(U.nt, bool)), ('train', U.sig_date < E.SPLIT_CUT), ('oos', U.sig_date >= E.SPLIT_CUT),
                  ('atrain', U.sig_date < '2020-01-01'), ('aoos', U.sig_date >= '2020-01-01')):
        st = E.tstats(df.net.values[m])
        for k in ('n', 'win', 'mean', 'median', 'pl', 'pf', 'hold'):
            if k == 'hold':
                out[f'{nm}_{k}'] = round(df.exit_h.values[m].mean(), 2)
            else:
                out[f'{nm}_{k}'] = st.get(k)
    eh1 = eh[mask]; er1 = er[mask]
    for tag, mtm, sd_, ed_ in (('full_lin', 'linear', '2015-01-05', None), ('full_cls', 'close', '2015-01-05', None),
                               ('train_lin', 'linear', '2015-01-05', '2020-12-31'), ('oos_lin', 'linear', OOS_START, None),
                               ('train_cls', 'close', '2015-01-05', '2020-12-31'), ('oos_cls', 'close', OOS_START, None)):
        p, _ = E.portfolio(Ur, eh1, er1, mtm=mtm, start_date=sd_, end_date=ed_)
        for k in ('cagr', 'mdd', 'sharpe', 'calmar', 'n', 'win', 'mean', 'pf'):
            out[f'{tag}_{k}'] = p.get(k)
    store.append(out)

t0 = time.time()
rows = []
for d in (1, 2):
    for s in (0, 1, 2, 3, 5, 7):
        variants = {}
        eh, er, ek = E.sim_strong_extend(U, d, s, 3, 10)
        base = (eh, er, ek)
        variants['none'] = base
        variants['ride'] = E.ride_overlay(U, *base, mode='open')
        for sl in (5, 8, 10):
            variants[f'intraSL{sl}'] = C.strong_stop(U, d, s, sl)
            variants[f'closeSL{sl}_nextopen'] = strong_close_stop(U, d, s, sl, exec_='next_open')
            variants[f'closeSL{sl}_close'] = strong_close_stop(U, d, s, sl, exec_='close')
        for k in (1.5, 2.0):
            variants[f'atrSL{k}'] = C.strong_atr_stop(U, d, s, k)
        for x in (5, 8):
            variants[f'trail{x}'] = E.sim_strong_trail(U, d, s, x, 3, 10)
        variants['intraSL8_ride'] = E.ride_overlay(U, *C.strong_stop(U, d, s, 8), mode='open')
        for vn, (eh, er, ek) in variants.items():
            eval_rule(f'd{d}_s{s}_{vn}', 'strong_sweep', f'd={d};s={s};{vn}', eh, er, ek, rows)
print('strong sweep rows', len(rows), round(time.time() - t0, 1))
pd.DataFrame(rows).to_csv(f'{OUT}\\strong_sweep.csv', index=False, encoding='utf-8-sig')

rows = []
for tp in (4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 25):
    for vn, fn in (
            ('close', lambda tp=tp: C.tp_close(U, tp, 3)),
            ('nextopen', lambda tp=tp: C.tp_nextopen(U, tp, 3)),
            ('ride_open', lambda tp=tp: C.tp_ride(U, tp, 3, 'open')),
            ('ride_close', lambda tp=tp: C.tp_ride(U, tp, 3, 'close')),
            ('strict_ride', lambda tp=tp: C.tp_strict_ride(U, tp, 3)),
            ('strict_noride', lambda tp=tp: C.tp_strict(U, tp, 3, ride=False))):
        eh, er, ek = fn()
        eval_rule(f'tp{tp}_{vn}', 'tp_sweep', f'tp={tp};{vn}', eh, er, ek, rows)
print('tp sweep rows', len(rows), round(time.time() - t0, 1))
pd.DataFrame(rows).to_csv(f'{OUT}\\tp_sweep.csv', index=False, encoding='utf-8-sig')
print('done', round(time.time() - t0, 1))

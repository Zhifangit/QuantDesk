# -*- coding: utf-8 -*-
"""按用户意见：用 2024-09 ~ 2026-12 全样本选参（同一套 Stage A/B 网格），
再拆两个子区间看一致性（2024-09~2025-12 / 2026）。"""
import pandas as pd
import numpy as np
import struct_test as st
from optimize_win import simulate2, build_sig

FULL = ('2024-09-01', '2026-12-15')
P1 = ('2024-09-01', '2025-12-31')
P2 = ('2026-01-01', '2026-12-15')
BASE_EXIT = dict(tp_mult=1.0, sl_mult=2.5, sl_mode='close', tp_mode='close',
                 buy_mode='open', trail_on=False)


def sim(bt, sig, plan, rng=None):
    if rng is None:
        return simulate2(bt, sig, plan)
    return simulate2(bt, sig, plan, start_date=rng[0], end_date=rng[1])


def main():
    bt, t, hs_map = st.load_all()
    print("加载完成")

    extras = {
        'none': {}, 'pct<=-3': dict(use_pct_chg=-3), 'pct<=-4': dict(use_pct_chg=-4),
        'pct<=-3&t50': dict(use_pct_chg=-3, temp_min=50),
        'pct<=-3&t45': dict(use_pct_chg=-3, temp_min=45),
        'ma60': dict(close_gt_ma60=True),
    }
    grid = []
    for rule in ['b3', 'b2', 'union']:
        for rsi_max in [40, 35, 30, 25, 20]:
            for pos_max in ([0.30, 0.20] if rule != 'b2' else [0.0]):
                for extra_name, extra in extras.items():
                    grid.append(dict(rule=rule, rsi_max=rsi_max, pos_max=pos_max,
                                     extra_name=extra_name, extra=extra))

    # ===== Stage A：全样本入场网格 =====
    rows = []
    for i, c in enumerate(grid):
        sig = build_sig(t, rule=c['rule'], rsi_max=c['rsi_max'],
                        pos_max=c['pos_max'], **c['extra'])
        if sig.empty:
            continue
        m, _, _ = sim(bt, sig, BASE_EXIT)
        if m['n'] < 60:
            continue
        rows.append(dict(rule=c['rule'], rsi_max=c['rsi_max'], pos_max=c['pos_max'],
                         extra=c['extra_name'], **m))
    ea = pd.DataFrame(rows)
    ea['bal'] = (ea['win'] * ea['avg']).round(1)
    ea = ea[ea['avg'] > 0].sort_values('bal', ascending=False)
    ea.to_csv('wf_full_stageA.csv', index=False)
    print("\n=== Stage A 全样本 TOP15 ===")
    print(ea.head(15).to_string())

    top_entries = ea.head(3).to_dict('records')
    print("\n进入 Stage B 的入场配置:")
    for e in top_entries:
        print(" ", e['rule'], e['rsi_max'], e['pos_max'], e['extra'],
              "| 胜", e['win'], "期", e['avg'], "n", e['n'])

    exits = []
    for tp_mult in [0.8, 1.0, 1.2, 1.6, 2.4]:
        for sl_mult in [1.6, 2.0, 2.5, 3.0]:
            for sl_mode, tp_mode in [('close', 'close'), ('low', 'close')]:
                for gap in [None, 2.0]:
                    exits.append(dict(tp_mult=tp_mult, sl_mult=sl_mult, sl_mode=sl_mode,
                                      tp_mode=tp_mode, max_open_gap_up=gap))

    rows2 = []
    for ei, e in enumerate(top_entries):
        sig = build_sig(t, rule=e['rule'], rsi_max=e['rsi_max'],
                        pos_max=e['pos_max'], **extras[e['extra']])
        for xp in exits:
            plan = dict(BASE_EXIT, **xp)
            m, _, _ = sim(bt, sig, plan)
            if m['n'] < 60:
                continue
            rows2.append(dict(ei=ei,
                              entry=f"{e['rule']}_r{e['rsi_max']}_p{e['pos_max']}_{e['extra']}",
                              **{k: (str(v) if v is None else v) for k, v in xp.items()},
                              **m))
        print(f"  StageB entry{ei} done ({len(exits)} exits)")
    eb = pd.DataFrame(rows2)
    eb['bal'] = (eb['win'] * eb['avg']).round(1)
    eb = eb[eb['avg'] > 0].sort_values('bal', ascending=False)
    eb.to_csv('wf_full_stageB.csv', index=False)
    print("\n=== Stage B 全样本 TOP15 ===")
    print(eb.head(15).to_string())

    # ===== 冻结全样本第一：拆子区间看一致性 =====
    best = eb.iloc[0].to_dict()
    ei = int(best['ei']); e = top_entries[ei]
    args = dict(rule=e['rule'], rsi_max=e['rsi_max'], pos_max=e['pos_max'],
                **extras[e['extra']])
    plan = dict(BASE_EXIT, tp_mult=float(best['tp_mult']), sl_mult=float(best['sl_mult']),
                sl_mode=best['sl_mode'], tp_mode=best['tp_mode'],
                max_open_gap_up=(None if best['max_open_gap_up'] == 'None' else float(best['max_open_gap_up'])))
    sig = build_sig(t, **args)
    mfull, td, eq = sim(bt, sig, plan)
    m1, td1, eq1 = sim(bt, sig, plan, P1)
    m2, td2, eq2 = sim(bt, sig, plan, P2)
    print("\n=== 全样本第一名（冻结）===")
    print("entry:", args, "exit:", plan)
    print("全样本:", mfull)
    print("2024-09~2025-12:", m1)
    print("2026:", m2)
    td.to_csv('wf_full_best_trades.csv', index=False)
    eq.to_csv('wf_full_best_equity.csv', index=False)

    # 全样本 TOP5 子区间一致性
    rows3 = []
    for r in eb.head(5).to_dict('records'):
        e2 = top_entries[int(r['ei'])]
        a2 = dict(rule=e2['rule'], rsi_max=e2['rsi_max'], pos_max=e2['pos_max'],
                  **extras[e2['extra']])
        p2 = dict(BASE_EXIT, tp_mult=float(r['tp_mult']), sl_mult=float(r['sl_mult']),
                  sl_mode=r['sl_mode'], tp_mode=r['tp_mode'],
                  max_open_gap_up=(None if r['max_open_gap_up'] == 'None' else float(r['max_open_gap_up'])))
        sg = build_sig(t, **a2)
        a, _, _ = sim(bt, sg, p2, P1)
        b, _, _ = sim(bt, sg, p2, P2)
        rows3.append(dict(entry=r['entry'], tp=r['tp_mult'], sl=r['sl_mult'],
                          slm=r['sl_mode'], tpm=r['tp_mode'], gap=r['max_open_gap_up'],
                          p1_win=a['win'], p1_avg=a['avg'], p1_total=a['total'], p1_n=a['n'],
                          p2_win=b['win'], p2_avg=b['avg'], p2_total=b['total'], p2_n=b['n']))
    df3 = pd.DataFrame(rows3)
    df3.to_csv('wf_full_top5_subperiod.csv', index=False)
    print("\n=== 全样本 TOP5 子区间对照 ===")
    print(df3.to_string())

    # 对照旧终稿（全样本调参版：E1+t50+gap<=1.5）
    old_entry = dict(rule='b3', rsi_max=35, pos_max=0.30, use_pct_chg=-3, temp_min=50)
    old_plan = dict(BASE_EXIT, max_open_gap_up=1.5)
    sgo = build_sig(t, **old_entry)
    fo, _, _ = sim(bt, sgo, old_plan)
    o1, _, _ = sim(bt, sgo, old_plan, P1)
    o2, _, _ = sim(bt, sgo, old_plan, P2)
    print("\n=== 对照：旧终稿(E1+t50+gap1.5) ===")
    print("全样本:", fo)
    print("2024-09~2025-12:", o1)
    print("2026:", o2)
    pd.DataFrame([dict(name='全样本最优', set='full', **mfull),
                  dict(name='全样本最优', set='p1', **m1),
                  dict(name='全样本最优', set='p2', **m2),
                  dict(name='旧终稿', set='full', **fo),
                  dict(name='旧终稿', set='p1', **o1),
                  dict(name='旧终稿', set='p2', **o2)]).to_csv('wf_full_compare.csv', index=False)


if __name__ == '__main__':
    main()

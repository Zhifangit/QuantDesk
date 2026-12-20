# -*- coding: utf-8 -*-
"""样本外验证（walk-forward）：
① 只用 2024-09-02~2025-12-31（训练集）搜索参数；
② 按预先规定的选择规则冻参数：n>=60 且 avg>0，按 平衡分=win*avg 取第一；
③ 冻结后只测 2026-01-01~2026-12-15（样本外），评估衰减。
"""
import pandas as pd
import numpy as np
import struct_test as st
from optimize_win import simulate2, build_sig

TRAIN = ('2024-09-01', '2025-12-31')
OOS = ('2026-01-01', '2026-12-15')

# 基准出场（stage A 固定用）
BASE_EXIT = dict(tp_mult=1.0, sl_mult=2.5, sl_mode='close', tp_mode='close',
                 buy_mode='open', trail_on=False)


def ev(bt, sig, plan):
    """返回 train 与 oos 的指标"""
    tr, ttd, teq = simulate2(bt, sig, plan, start_date=TRAIN[0], end_date=TRAIN[1])
    oo, otd, oeq = simulate2(bt, sig, plan, start_date=OOS[0], end_date=OOS[1])
    return tr, oo, ttd, otd, teq, oeq


def entry_grid():
    out = []
    for rule in ['b3', 'b2', 'union']:
        for rsi_max in [40, 35, 30, 25, 20]:
            for pos_max in ([0.30, 0.20] if rule != 'b2' else [0.0]):
                for extra_name, extra in [
                    ('none', {}),
                    ('pct<=-3', dict(use_pct_chg=-3)),
                    ('pct<=-4', dict(use_pct_chg=-4)),
                    ('pct<=-3&t50', dict(use_pct_chg=-3, temp_min=50)),
                    ('pct<=-3&t45', dict(use_pct_chg=-3, temp_min=45)),
                    ('ma60', dict(close_gt_ma60=True)),
                ]:
                    out.append(dict(rule=rule, rsi_max=rsi_max, pos_max=pos_max,
                                    extra_name=extra_name, extra=extra))
    return out


def main():
    bt, t, hs_map = st.load_all()
    print("加载完成")

    # ===== Stage A：入场网格（在训练集评估）=====
    rows = []
    _grid = entry_grid()
    for i, c in enumerate(_grid):
        sig = build_sig(t, rule=c['rule'], rsi_max=c['rsi_max'],
                        pos_max=c['pos_max'], **c['extra'])
        if sig.empty:
            continue
        tr, _, _, _, _, _ = ev(bt, sig, BASE_EXIT)
        if tr['n'] < 60:
            continue
        rows.append(dict(rule=c['rule'], rsi_max=c['rsi_max'], pos_max=c['pos_max'],
                         extra=c['extra_name'], tr_total=tr['total'], tr_win=tr['win'],
                         tr_avg=tr['avg'], tr_mdd=tr['mdd'], tr_n=tr['n']))
        if i % 30 == 0:
            print(f"  entry {i}/{len(_grid)} ...")
    ea = pd.DataFrame(rows)
    ea['bal'] = (ea['tr_win'] * ea['tr_avg']).round(1)
    ea = ea[ea['tr_avg'] > 0].sort_values('bal', ascending=False)
    ea.to_csv('wf_stageA_entry_train.csv', index=False)
    print("\n=== Stage A 训练集 TOP15（平衡分=胜率*期望）===")
    print(ea.head(15).to_string())

    # 取训练集前3入场配置，进入出场网格
    top_entries = ea.head(3).to_dict('records')
    print("\n进入 Stage B 的入场配置:")
    for e in top_entries:
        print(" ", e['rule'], e['rsi_max'], e['pos_max'], e['extra'],
              "| train 胜", e['tr_win'], "期", e['tr_avg'], "n", e['tr_n'])

    # ===== Stage B：出场 + 跳空 + 票数 网格（训练集）=====
    rows2 = []
    exits = []
    for tp_mult in [0.8, 1.0, 1.2, 1.6, 2.4]:
        for sl_mult in [1.6, 2.0, 2.5, 3.0]:
            for sl_mode, tp_mode in [('close', 'close'), ('low', 'close')]:
                for gap in [None, 2.0]:
                    exits.append(dict(tp_mult=tp_mult, sl_mult=sl_mult, sl_mode=sl_mode,
                                      tp_mode=tp_mode, max_open_gap_up=gap))
    for ei, e in enumerate(top_entries):
        sig = build_sig(t, rule=e['rule'], rsi_max=e['rsi_max'],
                        pos_max=e['pos_max'], **_extra_of(e['extra']))
        for xi, xp in enumerate(exits):
            plan = dict(BASE_EXIT, **xp)
            tr, _, _, _, _, _ = ev(bt, sig, plan)
            if tr['n'] < 60:
                continue
            rows2.append(dict(ei=ei, entry=f"{e['rule']}_r{e['rsi_max']}_p{e['pos_max']}_{e['extra']}",
                              **{k: (str(v) if v is None else v) for k, v in xp.items()},
                              tr_total=tr['total'], tr_win=tr['win'], tr_avg=tr['avg'],
                              tr_mdd=tr['mdd'], tr_n=tr['n']))
        print(f"  StageB entry{ei} done ({len(exits)} exits)")
    eb = pd.DataFrame(rows2)
    eb['bal'] = (eb['tr_win'] * eb['tr_avg']).round(1)
    eb = eb[eb['tr_avg'] > 0].sort_values('bal', ascending=False)
    eb.to_csv('wf_stageB_exit_train.csv', index=False)
    print("\n=== Stage B 训练集 TOP15 ===")
    print(eb.head(15).to_string())

    # ===== 冻结：训练集第一名 =====
    best = eb.iloc[0].to_dict()
    print("\n=== 冻结参数（训练集第一）===")
    print(best)
    ben = None
    # 找到对应 entry dict
    # 从 eb 行反查 entry 参数
    ei = int(best['ei'])
    e = top_entries[ei]
    entry_args = dict(rule=e['rule'], rsi_max=e['rsi_max'], pos_max=e['pos_max'],
                      **_extra_of(e['extra']))
    plan_best = dict(BASE_EXIT, tp_mult=float(best['tp_mult']), sl_mult=float(best['sl_mult']),
                     sl_mode=best['sl_mode'], tp_mode=best['tp_mode'],
                     max_open_gap_up=(None if best['max_open_gap_up'] == 'None' else float(best['max_open_gap_up'])))
    sig_best = build_sig(t, **entry_args)
    tr, oo, ttd, otd, teq, oeq = ev(bt, sig_best, plan_best)
    print("\n=== 冻结参数评估 ===")
    print("训练集 2024-09~2025-12:", tr)
    print("样本外 2026-01-01~2026-12-15:", oo)

    # 同时输出训练集前5名各自 OOS，看衰减普适性
    top5 = eb.head(5).to_dict('records')
    rows3 = []
    for r in top5:
        ei = int(r['ei']); e = top_entries[ei]
        args = dict(rule=e['rule'], rsi_max=e['rsi_max'], pos_max=e['pos_max'],
                    **_extra_of(e['extra']))
        p = dict(BASE_EXIT, tp_mult=float(r['tp_mult']), sl_mult=float(r['sl_mult']),
                 sl_mode=r['sl_mode'], tp_mode=r['tp_mode'],
                 max_open_gap_up=(None if r['max_open_gap_up'] == 'None' else float(r['max_open_gap_up'])))
        sg = build_sig(t, **args)
        tr2, oo2, _, _, _, _ = ev(bt, sg, p)
        rows3.append(dict(entry=r['entry'],
                          tp=r['tp_mult'], sl=r['sl_mult'], slm=r['sl_mode'], tpm=r['tp_mode'],
                          gap=r['max_open_gap_up'],
                          tr_win=tr2['win'], tr_avg=tr2['avg'], tr_total=tr2['total'], tr_n=tr2['n'],
                          oos_win=oo2['win'], oos_avg=oo2['avg'], oos_total=oo2['total'],
                          oos_mdd=oo2['mdd'], oos_n=oo2['n']))
    df3 = pd.DataFrame(rows3)
    df3.to_csv('wf_top5_train_vs_oos.csv', index=False)
    print("\n=== 训练集 TOP5 在 2026 样本外的表现 ===")
    print(df3.to_string())

    # 保存冻结方案详情 + 交易
    otd.to_csv('wf_oos_trades.csv', index=False)
    oeq.to_csv('wf_oos_equity.csv', index=False)
    ttd.to_csv('wf_train_trades.csv', index=False)
    teq.to_csv('wf_train_equity.csv', index=False)
    pd.DataFrame([dict(set='train', **tr), dict(set='oos', **oo)]).to_csv('wf_frozen_final.csv', index=False)

    # 对照：旧"全样本调参终稿"(用了2026信息) 在训练/样本外的表现
    old_entry = dict(rule='b3', rsi_max=35, pos_max=0.30, use_pct_chg=-3, temp_min=50)
    old_plan = dict(BASE_EXIT, max_open_gap_up=1.5)
    sig_old = build_sig(t, **old_entry)
    tro, ooo, _, _, _, _ = ev(bt, sig_old, old_plan)
    print("\n=== 对照：旧终稿（全样本调参，跳空≤1.5%）===")
    print("train:", tro)
    print("oos:", ooo)
    pd.DataFrame([dict(set='train', **tro), dict(set='oos', **ooo)]).to_csv('wf_oldfinal.csv', index=False)


def _extra_of(name):
    return {'none': {}, 'pct<=-3': dict(use_pct_chg=-3), 'pct<=-4': dict(use_pct_chg=-4),
            'pct<=-3&t50': dict(use_pct_chg=-3, temp_min=50),
            'pct<=-3&t45': dict(use_pct_chg=-3, temp_min=45),
            'ma60': dict(close_gt_ma60=True)}[name]


if __name__ == '__main__':
    main()

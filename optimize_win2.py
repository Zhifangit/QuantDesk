# -*- coding: utf-8 -*-
"""阶段2：止盈止损/持有期网格 + 入场组合，平衡胜率与期望。"""
import pandas as pd
import numpy as np
import struct_test as st
from optimize_win import simulate2, build_sig


def main():
    bt, t, hs_map = st.load_all()
    print("加载完成")

    entries = {
        'E1_b3_rsi35_pos30_pct-3': dict(rule='b3', rsi_max=35, pos_max=0.30, use_pct_chg=-3),
        'E2_b3_rsi25_pos20_pct-3': dict(rule='b3', rsi_max=25, pos_max=0.20, use_pct_chg=-3),
        'E3_b3_rsi30_pos30_ma60': dict(rule='b3', rsi_max=30, pos_max=0.30, close_gt_ma60=True),
        'E4_b3_rsi35_pos30_pct-3_ma60': dict(rule='b3', rsi_max=35, pos_max=0.30, use_pct_chg=-3, close_gt_ma60=True),
        'E5_union_rsi35_pos30_pct-3': dict(rule='union', rsi_max=35, pos_max=0.30, use_pct_chg=-3),
    }

    # ---------- 2a) 在 E1 上扫 exit 参数 ----------
    sig_e1 = build_sig(t, **entries['E1_b3_rsi35_pos30_pct-3'])
    rows = []
    for tp_mult in [1.0, 1.2, 1.6, 2.0, 2.4]:
        for sl_mult in [1.6, 2.0, 2.5]:
            for sl_mode in ['low', 'close']:
                for tp_mode in ['high', 'close']:
                    for max_hold in [None, 5, 10]:
                        plan = dict(buy_mode='open', trail_on=False,
                                    tp_mult=tp_mult, sl_mult=sl_mult,
                                    sl_mode=sl_mode, tp_mode=tp_mode, max_hold=max_hold)
                        res, _, _ = simulate2(bt, sig_e1, plan)
                        if res['n'] < 40:
                            continue
                        rows.append(dict(tp_mult=tp_mult, sl_mult=sl_mult, sl_mode=sl_mode,
                                         tp_mode=tp_mode, max_hold=str(max_hold), **res))
    df = pd.DataFrame(rows)
    df.to_csv('win_grid_stage2_exit.csv', index=False)
    print("\n=== 阶段2a 胜率TOP20（E1 上扫 exit，n>=40）===")
    print(df.sort_values('win', ascending=False).head(20).to_string())
    print("\n=== 阶段2a 期望TOP15 ===")
    print(df.sort_values('avg', ascending=False).head(15).to_string())

    # 综合分：胜率与期望兼顾（win * avg 简化为平衡指标，再看总收益）
    df['bal'] = df['win'] * df['avg']
    print("\n=== 阶段2a 平衡分TOP15（win*avg）===")
    print(df.sort_values('bal', ascending=False).head(15).to_string())

    # ---------- 2b) 最优 exit 配置应用到所有 entry ----------
    best_exit = df.sort_values('bal', ascending=False).iloc[0].to_dict()
    print("\n选出的 exit 组合:", {k: best_exit[k] for k in
                                 ['tp_mult', 'sl_mult', 'sl_mode', 'tp_mode', 'max_hold']})
    mh = None if best_exit['max_hold'] == 'None' else int(float(best_exit['max_hold']))
    plan_best = dict(buy_mode='open', trail_on=False,
                     tp_mult=float(best_exit['tp_mult']), sl_mult=float(best_exit['sl_mult']),
                     sl_mode=best_exit['sl_mode'], tp_mode=best_exit['tp_mode'], max_hold=mh)

    rows2 = []
    for ename, eparam in entries.items():
        sig = build_sig(t, **eparam)
        res, td, eq = simulate2(bt, sig, plan_best)
        res['entry'] = ename
        rows2.append(res)
        print(f"  {ename}: 总{res['total']}% 回撤{res['mdd']}% 胜率{res['win']}% 期望{res['avg']}% n={res['n']}")
    df2 = pd.DataFrame(rows2)
    df2.to_csv('win_grid_stage2_entries.csv', index=False)


if __name__ == '__main__':
    main()

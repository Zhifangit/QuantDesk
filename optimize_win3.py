# -*- coding: utf-8 -*-
"""阶段3：在最优框架上加过滤微调，并做 2026-01-01~2026-12-15 单独回测。"""
import pandas as pd
import numpy as np
import struct_test as st
from optimize_win import simulate2, build_sig

EXITS = {
    'X_win_max':  dict(tp_mult=1.0, sl_mult=2.5, sl_mode='close', tp_mode='close'),
    'X_balance':  dict(tp_mult=1.0, sl_mult=2.0, sl_mode='close', tp_mode='close'),
    'X_ret_max':  dict(tp_mult=2.4, sl_mult=2.0, sl_mode='close', tp_mode='close'),
    'X_ret_max2': dict(tp_mult=2.4, sl_mult=2.5, sl_mode='close', tp_mode='close'),
}


def main():
    bt, t, hs_map = st.load_all()
    print("加载完成")

    # 2026 单年标签
    Y26 = ('2026-01-01', '2026-12-15')

    # ---------- 3a) 附加过滤微调（在 E1 基础上），用平衡配置 ----------
    base_e = dict(rule='b3', rsi_max=35, pos_max=0.30, use_pct_chg=-3)
    variants = {
        'E1_base': {},
        '+温度>=50': dict(temp_min=50),
        '+HS300>MA20': dict(mkt_gate='ma20'),
        '+chg20<=-10': dict(chg20_max=-10),
        '+量比<=1.5': dict(vol_ratio_max=1.5),
        '+rsi<=30': dict(rsi_max=30),
        '+pos<=0.2': dict(pos_max=0.2),
    }
    rows = []
    for vname, extra in variants.items():
        e = dict(base_e)
        mg = extra.pop('mkt_gate', None)
        e.update(extra)
        sig = build_sig(t, **e, hs_map=hs_map, mkt_gate=mg)
        for xname, xp in EXITS.items():
            plan = dict(buy_mode='open', trail_on=False, **xp)
            full, _, _ = simulate2(bt, sig, plan)
            y26, _, _ = simulate2(bt, sig, plan, start_date=Y26[0], end_date=Y26[1])
            rows.append(dict(variant=vname, exit=xname, **{f'f_{k}': v for k, v in full.items()},
                             **{f'y_{k}': v for k, v in y26.items()}))
    df = pd.DataFrame(rows)
    df.to_csv('win_grid_stage3.csv', index=False)
    cols = ['variant', 'exit', 'f_total', 'f_win', 'f_avg', 'f_n', 'f_mdd',
            'y_total', 'y_win', 'y_avg', 'y_n', 'y_mdd']
    print("\n=== 阶段3 全量 + 2026单年 ===")
    print(df[cols].sort_values('y_win', ascending=False).to_string())


if __name__ == '__main__':
    main()

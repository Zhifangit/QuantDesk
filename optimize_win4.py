# -*- coding: utf-8 -*-
"""第四轮：排序/形态过滤/择时组合/票数/保本止损/跳空过滤 + 2026 样本外对照。"""
import pandas as pd
import numpy as np
import struct_test as st
from optimize_win import simulate2, build_sig

BASE_ENTRY = dict(rule='b3', rsi_max=35, pos_max=0.30, use_pct_chg=-3, temp_min=50)
BASE_EXIT = dict(tp_mult=1.0, sl_mult=2.5, sl_mode='close', tp_mode='close')
Y26 = ('2026-01-01', '2026-12-15')
TRAIN = ('2024-09-01', '2025-12-31')


def metrics(bt, sig, plan, label, rows):
    f, td, eq = simulate2(bt, sig, plan)
    y, _, _ = simulate2(bt, sig, plan, start_date=Y26[0], end_date=Y26[1])
    tr, _, _ = simulate2(bt, sig, plan, start_date=TRAIN[0], end_date=TRAIN[1])
    rows.append(dict(test=label, f_total=f['total'], f_win=f['win'], f_avg=f['avg'],
                     f_mdd=f['mdd'], f_n=f['n'],
                     tr_total=tr['total'], tr_win=tr['win'], tr_n=tr['n'],
                     y_total=y['total'], y_win=y['win'], y_avg=y['avg'], y_n=y['n']))
    print(f"{label:32s} 全:{f['total']:+6.1f}% 胜{f['win']:5.1f}% 期{f['avg']:+5.2f}% n{f['n']:<4d}"
          f" | 2024-25:{tr['total']:+6.1f}% 胜{tr['win']:5.1f}% | 2026:{y['total']:+6.1f}% 胜{y['win']:5.1f}% n{y['n']}")


def main():
    bt, t, hs_map = st.load_all()
    print("加载完成")

    sig_base = build_sig(t, **BASE_ENTRY)
    print("基础信号行数:", len(sig_base))
    # 形态字段（从行情计算，仅对候选行）
    def add_pattern(sig):
        rec = []
        for date, code in zip(sig['date'], sig['code']):
            p = bt.price.get(code)
            if p is None or date not in p.index:
                rec.append((np.nan, np.nan, np.nan)); continue
            r = p.loc[date]
            hi, lo, op, cl = float(r['high']), float(r['low']), float(r['open']), float(r['close'])
            rg = max(hi - lo, 1e-9)
            rec.append(((cl - lo) / rg, (min(op, cl) - lo) / rg, (hi - max(op, cl)) / rg))
        out = sig.copy()
        out['day_close_pos'], out['lower_shadow'], out['upper_shadow'] = zip(*rec)
        return out

    sp = add_pattern(sig_base)
    rows = []

    print("\n=== A. 排序规则（同信号池，换选股排序） ===")
    metrics(bt, sp, dict(BASE_EXIT, buy_mode='open', trail_on=False), 'A0 排序=100-rsi6(现)', rows)
    for name, col, asc in [
        ('A1 排序=跌破布林深度', 'boll_depth', False),
        ('A2 排序=pos60最低', 'low_pos60', False),
        ('A3 排序=chg20跌最深', 'big_chg20', False),
        ('A4 排序=当日跌幅最大', 'big_pct', False),
    ]:
        s2 = sp.copy()
        if col == 'boll_depth':
            s2['score'] = ((s2['boll_dn'] - s2['close']) / s2['close'] * 100).round(3)
        elif col == 'low_pos60':
            s2['score'] = ((1 - s2['pos60']) * 100).round(2)
        elif col == 'big_chg20':
            s2['score'] = (-s2['chg20']).round(2)
        elif col == 'big_pct':
            s2['score'] = (-s2['pct_chg']).round(2)
        metrics(bt, s2, dict(BASE_EXIT, buy_mode='open', trail_on=False), name, rows)

    print("\n=== B. 形态过滤 ===")
    for name, cond in [
        ('B1 收盘位于日内上1/3', sp['day_close_pos'] >= 0.66),
        ('B2 收盘位于日内下1/3', sp['day_close_pos'] <= 0.33),
        ('B3 下影线>=20%', sp['lower_shadow'] >= 0.20),
        ('B4 上影线<=30%', sp['upper_shadow'] <= 0.30),
        ('B5 下影线>=20%&收上1/3', (sp['lower_shadow'] >= 0.2) & (sp['day_close_pos'] >= 0.66)),
    ]:
        metrics(bt, sp[cond], dict(BASE_EXIT, buy_mode='open', trail_on=False), name, rows)

    print("\n=== C. 大盘/温度组合 ===")
    for name, cond in [
        ('C1 mkt>=-5', sp['mkt'] >= -5),
        ('C2 mkt>=0', sp['mkt'] >= 0),
    ]:
        metrics(bt, sp[cond], dict(BASE_EXIT, buy_mode='open', trail_on=False), name, rows)
    for tm in [45, 55]:
        s2 = build_sig(t, **dict(BASE_ENTRY, temp_min=tm))
        metrics(bt, s2, dict(BASE_EXIT, buy_mode='open', trail_on=False), f'C3 温度>={tm}', rows)

    print("\n=== D. 票数/仓位 ===")
    for topn in [3, 5, 8, 10]:
        metrics(bt, sp, dict(BASE_EXIT, buy_mode='open', trail_on=False, topn=topn),
                f'D topn={topn}', rows)

    print("\n=== E. 开盘跳空过滤 / 保本 / 持期 ===")
    for gu in [2, 3, 5]:
        metrics(bt, sp, dict(BASE_EXIT, buy_mode='open', trail_on=False, max_open_gap_up=gu),
                f'E1 开盘跳空<={gu}%才买', rows)
    for be in [3, 5]:
        metrics(bt, sp, dict(BASE_EXIT, buy_mode='open', trail_on=False, be_trigger=be),
                f'E2 涨{be}%后止损抬保本', rows)
    for mh in [15, 20]:
        metrics(bt, sp, dict(BASE_EXIT, buy_mode='open', trail_on=False, max_hold=mh),
                f'E3 最长持有{mh}天', rows)

    df = pd.DataFrame(rows)
    df.to_csv('win_round4.csv', index=False)
    print("\n=== TOP by 2026 win ===")
    print(df.sort_values('y_win', ascending=False).head(12).to_string())
    print("\n=== TOP by full avg ===")
    print(df.sort_values('f_avg', ascending=False).head(12).to_string())


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""追加：fullpool 最终推荐信号集 S2 与 S2+zone_pos>=0.8 的仓位方案补算。

S2  = in_top10 & auction_verdict∈{出手,谨慎出手} & 三道过滤(vol_ratio>=2, pos_in_60d<=0.9, amt_pct>=50)
      & ret60<=20 & 2<=vol_ratio<=3 → 每个 buy_date 内按 pick_rank 排序取第 1 只（rk=1）。
S2p = S2 & zone_pos>=0.8 & gap_pct>0。
对照：R243 = ret60<=20（不设 vol_ratio<=3）的 rk1，243 笔。

方案：
  B0  : 50%×5 槽，先到先得，无现金收益（费 0.127%）
  B2  : 50%×5 槽 + 闲置现金 2%
  ENV : 环境减半主推：w=50%×(zbr<=28?0.5:1)×(hs_vol20>20?0.5:1)，5 槽，先到先得，现金 2%
  C30 : 30%×5 槽 + 闲置现金 2%
另加 ENV0（环境减半、无现金收益）用于看环境规则本身在 S2 上的作用。

输出：addendum_s2_metrics.csv / addendum_s2_trade_stats.csv / addendum_s2_yearly.csv /
      addendum_s2_taken_trades.csv / addendum_s2_summary.json
只写 research_opt/portfolio/。运行：
  C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\portfolio\\addendum_s2.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portfolio_lab import (OUT, FEE_DEFAULT, START, YEARS, PERIODS, load_market, load_candidates, build_signals,
                           get_signal_set, simulate, full_metrics, period_metrics, yearly_returns, trade_stats)

H = lambda col, op, thr, sc: {'col': col, 'op': op, 'thr': thr, 'scale': sc}
ENV_WS = {'kind': 'regime', 'p': {'base': 50, 'conds': [H('zbr', '<=', 28, 0.5), H('hs_vol20', '>', 20, 0.5)]}}

SCHEMES = [
    ('B0', '50%×5槽，无现金收益', {'kind': 'fixed', 'p': {'w': 50}}, 0.0),
    ('B2', '50%×5槽 + 现金2%', {'kind': 'fixed', 'p': {'w': 50}}, 0.02),
    ('ENV', '环境减半主推(zbr≤28×hs_vol20>20各×0.5)+现金2%', ENV_WS, 0.02),
    ('ENV0', '环境减半（无现金收益，仅机制对照）', ENV_WS, 0.0),
    ('C30', '30%×5槽 + 现金2%', {'kind': 'fixed', 'p': {'w': 30}}, 0.02),
]
PERIODS_USE = [('full', START, None)] + [(pn, a, b) for pn, a, b in PERIODS]


def build_s2():
    dates, emo = load_market()
    pos = {d: i for i, d in enumerate(dates)}
    df = load_candidates()
    passed = df['auction_verdict'].isin(['出手', '谨慎出手'])
    F = df[df['in_top10'] & passed & (df['vol_ratio'] >= 2.0) & (df['pos_in_60d'] <= 0.9) & (df['amt_pct'] >= 50.0)].copy()
    F = F.sort_values(['sig_date', 'pick_rank'], kind='mergesort').reset_index(drop=True)
    S = F[(F['ret60'] <= 20.0) & (F['vol_ratio'] <= 3.0)].copy().reset_index(drop=True)
    S['rk'] = S.groupby('buy_date', sort=False).cumcount().astype(int) + 1
    S2 = S[S['rk'] == 1].copy().reset_index(drop=True)
    S2p = S2[(S2['zone_pos'] >= 0.8) & (S2['gap_pct'] > 0)].copy().reset_index(drop=True)
    out = {}
    for nm, s in [('S2', S2), ('S2p', S2p)]:
        s['bi'] = s['buy_date'].map(pos).astype(int)
        s['ret'] = s['r3'].astype(float)
        s = s.merge(emo, left_on='sig_date', right_on='date', how='left').drop(columns=['date'])
        out[nm] = s.sort_values(['bi', 'rk'], kind='mergesort').reset_index(drop=True)
    return out, dates, len(dates), emo


def main():
    s2sets, dates, ND, emo = build_s2()
    rsets, _, _ = build_signals()
    sets = {'R243': get_signal_set(rsets, 'R_rk1'), 'S2': s2sets['S2'], 'S2p': s2sets['S2p']}
    print('counts:', {k: (len(v), int((v['sig_date'] < '2022-01-01').sum()), int((v['sig_date'] >= '2022-01-01').sum())) for k, v in sets.items()}, flush=True)

    rows = []
    yrows = []
    tk_rows = []
    summ = {'counts': {k: dict(n=int(len(v)), train=int((v['sig_date'] < '2022-01-01').sum()), oos=int((v['sig_date'] >= '2022-01-01').sum())) for k, v in sets.items()},
            'note': 'S2: in_top10 & auction pass & three filters & ret60<=20 & 2<=vol_ratio<=3, rk=1 per buy_date; S2p: S2 & zone_pos>=0.8 & gap_pct>0; R243: ret60<=20 rk1.',
            'key': {}}
    for sig, tr in sets.items():
        for code, label, ws, cy in SCHEMES:
            runs = {}
            for mtm in ('lin', 'cls'):
                runs[mtm] = simulate(tr, ND, ws, slots=5, cash_mode='first', fee=FEE_DEFAULT, cash_yield=cy, mtm=mtm)
            for mtm in ('lin', 'cls'):
                run = runs[mtm]
                for pn, a, b in PERIODS_USE:
                    if pn == 'full':
                        m = full_metrics(run, dates)
                    else:
                        m = period_metrics(run, dates, a, b)
                    row = dict(signal_set=sig, scheme=code, scheme_label=label, mtm=mtm, period=pn, fee=FEE_DEFAULT, cash_yield=cy)
                    for k, v in m.items():
                        row[k] = v
                    rows.append(row)
                yr = yearly_returns(run, dates)
                for y in YEARS:
                    yrows.append(dict(signal_set=sig, scheme=code, mtm=mtm, year=y, ret_pct=yr[y]))
            tk = runs['cls']['taken'].copy()
            tk.insert(0, 'signal_set', sig); tk.insert(1, 'scheme', code)
            tk_rows.append(tk)
            fm = full_metrics(runs['cls'], dates); fl = full_metrics(runs['lin'], dates)
            summ['key'][f'{sig}|{code}'] = dict(signal_set=sig, scheme=code, label=label, cash_yield=cy,
                                                full_cls={k: fm[k] for k in ['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'vol', 'avg_expo', 'avg_npos', 'max_w_actual', 'tk_n', 'tk_win', 'tk_mean', 'tk_median', 'tk_pl', 'tk_pf', 'avg_w_target', 'avg_w_actual', 'time_invested']},
                                                full_lin={k: fl[k] for k in ['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'vol', 'avg_expo', 'avg_npos', 'max_w_actual', 'tk_n', 'tk_win', 'tk_mean', 'tk_pf']})
            print(sig, code, 'cls', {k: fm[k] for k in ['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo', 'tk_n', 'tk_win', 'tk_mean', 'tk_pf']},
                  'lin', {k: fl[k] for k in ['cagr', 'mdd', 'sharpe', 'calmar']}, flush=True)

    met = pd.DataFrame(rows)
    met.to_csv(OUT / 'addendum_s2_metrics.csv', index=False, encoding='utf-8-sig')
    pd.DataFrame(yrows).to_csv(OUT / 'addendum_s2_yearly.csv', index=False, encoding='utf-8-sig')
    pd.concat(tk_rows, ignore_index=True).to_csv(OUT / 'addendum_s2_taken_trades.csv', index=False, encoding='utf-8-sig')

    # ---------------- 逐笔统计（信号集层面；费 0.127 / 0.2）
    ts_rows = []
    for sig, tr in sets.items():
        net = tr['ret'].values.astype(float) - FEE_DEFAULT
        y = tr['sig_date'].str[:4].astype(int).values
        masks = {'full': np.ones(len(tr), bool), 'train_2015_2021': y <= 2021, 'oos_2022_2026': y >= 2022,
                 'alt_2015_2019': y <= 2019, 'alt_2020_2026': y >= 2020, 'recent_2024_2026': y >= 2024}
        for fee in (0.127, 0.2):
            nv = tr['ret'].values.astype(float) - fee
            for pn, m in masks.items():
                st = trade_stats(nv[m])
                ts_rows.append(dict(signal_set=sig, fee=fee, period=pn, **st))
            # 逐年
            for yy in YEARS:
                st = trade_stats(nv[y == yy])
                ts_rows.append(dict(signal_set=sig, fee=fee, period=str(yy), **st))
    ts = pd.DataFrame(ts_rows)
    ts.to_csv(OUT / 'addendum_s2_trade_stats.csv', index=False, encoding='utf-8-sig')

    # ---------------- 环境状态分布（S2 vs R243）
    state_rows = []
    for sig, tr in sets.items():
        a = tr['zbr'] <= 28; b = tr['hs_vol20'] > 20; net = tr['ret'].values - FEE_DEFAULT
        for lab, m in [('zbr>28 & hs_vol20<=20 (满配50%)', (~a) & (~b)), ('仅 zbr<=28 (25%)', a & (~b)),
                       ('仅 hs_vol20>20 (25%)', (~a) & b), ('zbr<=28 & hs_vol20>20 (12.5%)', a & b),
                       ('hs_vol20>20 任一', b), ('zbr<=28 任一', a)]:
            if m.sum() == 0:
                continue
            s = pd.Series(net[m])
            w = s[s > 0].sum(); l = abs(s[s <= 0].sum())
            state_rows.append(dict(signal_set=sig, state=lab, n=int(m.sum()), share=round(float(m.mean() * 100), 1), mean=round(float(s.mean()), 3),
                                   win=round(float((s > 0).mean() * 100), 1), pf=round(float(w / l), 2) if l > 0 else None))
    stdf = pd.DataFrame(state_rows)
    stdf.to_csv(OUT / 'addendum_s2_states.csv', index=False, encoding='utf-8-sig')

    with open(OUT / 'addendum_s2_summary.json', 'w', encoding='utf-8') as f:
        json.dump(summ, f, ensure_ascii=False, indent=2, default=str)
    print('written addendum CSVs')


if __name__ == '__main__':
    main()

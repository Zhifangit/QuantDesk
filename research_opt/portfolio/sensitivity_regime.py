# -*- coding: utf-8 -*-
"""市场环境缩放：阈值邻域敏感性（R_rk1，base=50%，slots=5，first，fee=0.127，yield=0 / 2%）。

输出 regime_sensitivity.csv（长表：rule, zbr_thr, vol_thr, yield, full metrics, train/OOS）。
只写 research_opt/portfolio/。复现：
  C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\portfolio\\sensitivity_regime.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portfolio_lab import OUT, build_signals, get_signal_set, simulate, full_metrics, period_metrics

h = lambda col, op, thr, sc: {'col': col, 'op': op, 'thr': thr, 'scale': sc}
inv = lambda col, target, floor: {'col': col, 'mode': 'clip_inv', 'target': target, 'floor': floor, 'cap': 1.0}


def rules():
    out = []
    for thr in [24, 25, 26, 27, 28, 30, 32, 35, 38, 40]:
        out.append((f'zbrle{thr}_half', 'zbr<=thr half', thr, None, [h('zbr', '<=', thr, 0.5)]))
    for thr in [16, 18, 20, 22, 25, 30, 35]:
        out.append((f'v20gt{thr}_half', 'hs_vol20>thr half', None, thr, [h('hs_vol20', '>', thr, 0.5)]))
    for tz in [25, 28, 30, 32]:
        for tv in [18, 20, 22, 25]:
            out.append((f'zbrle{tz}_AND_v20gt{tv}_half', 'zbr<=tz half AND hs_vol20>tv half', tz, tv,
                        [h('zbr', '<=', tz, 0.5), h('hs_vol20', '>', tv, 0.5)]))
    # 原始任务点名但先验上更像"风险规避"的条件，一并作对照
    out.append(('upma20_below_zero', 'hs_up_ma20 false -> 0', None, None, [h('hs_up_ma20', '<', 0.5, 0.0)]))
    out.append(('upma20_below_half', 'hs_up_ma20 false -> half', None, None, [h('hs_up_ma20', '<', 0.5, 0.5)]))
    out.append(('upma60_below_half', 'hs_up_ma60 false -> half', None, None, [h('hs_up_ma60', '<', 0.5, 0.5)]))
    for thr in [-2, -3, -5, -7]:
        out.append((f'ret5lt{abs(thr)}_half', 'hs_ret5<thr half', None, None, [h('hs_ret5', '<', thr, 0.5)]))
    out.append(('ret20lt0_half', 'hs_ret20<0 half', None, None, [h('hs_ret20', '<', 0, 0.5)]))
    out.append(('ret20ge0_half', 'hs_ret20>=0 half', None, None, [h('hs_ret20', '>=', 0, 0.5)]))
    for tv, fl in [(15, 0.25), (18, 0.3), (20, 0.3), (20, 0.5), (22, 0.5), (25, 0.5)]:
        out.append((f'volcont{tv}_fl{fl:g}', 'w=base*clip(tv/hs_vol20,floor,1)', None, tv, [inv('hs_vol20', tv, fl)]))
    return out


def main():
    sets, dates, ND = build_signals()
    tr = get_signal_set(sets, 'R_rk1')
    rows = []
    scen = [('base_fixed50', None, None, None, None)]
    for tag, desc, tz, tv, conds, in rules():
        scen.append((tag, desc, tz, tv, conds))
    for tag, desc, tz, tv, conds in scen:
        if conds is None:
            ws = {'kind': 'fixed', 'p': {'w': 50}}
        else:
            ws = {'kind': 'regime', 'p': {'base': 50, 'conds': conds}}
        for y in [0.0, 0.02]:
            rl = simulate(tr, ND, ws, slots=5, cash_mode='first', mtm='lin', cash_yield=y)
            rc = simulate(tr, ND, ws, slots=5, cash_mode='first', mtm='cls', cash_yield=y)
            ml = full_metrics(rl, dates); mc = full_metrics(rc, dates)
            trm = period_metrics(rc, dates, '2015-01-01', '2021-12-31')
            oo = period_metrics(rc, dates, '2022-01-01', '2026-12-31')
            rows.append(dict(rule=tag, desc=desc or 'baseline fixed w=50', zbr_thr=tz, vol_thr=tv, cash_yield=y,
                             cagr_lin=ml['cagr'], mdd_lin=ml['mdd'], sharpe_lin=ml['sharpe'], calmar_lin=ml['calmar'],
                             cagr_cls=mc['cagr'], mdd_cls=mc['mdd'], sharpe_cls=mc['sharpe'], calmar_cls=mc['calmar'],
                             avg_expo=mc['avg_expo'], avg_w_target=mc['avg_w_target'], tk_n=mc['tk_n'],
                             cagr_train=trm['cagr'], mdd_train=trm['mdd'], sharpe_train=trm['sharpe'], calmar_train=trm['calmar'],
                             cagr_oos=oo['cagr'], mdd_oos=oo['mdd'], sharpe_oos=oo['sharpe'], calmar_oos=oo['calmar']))
    df = pd.DataFrame(rows)
    df.to_csv(OUT / 'regime_sensitivity.csv', index=False, encoding='utf-8-sig')
    print('wrote', OUT / 'regime_sensitivity.csv', df.shape)


if __name__ == '__main__':
    main()

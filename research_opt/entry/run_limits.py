# -*- coding: utf-8 -*-
"""任务2：买入时点（T+1开盘 / T+1收盘 / T+2开盘 / T+3开盘）与限价单评估。

输出:
- timing_results.csv   : 各买入时点逐笔统计 + 组合（同一卖出日 buy+3 close）
- limit_results.csv    : 限价单：成交率 / 成交子集 / 未成交机会成本 / 每信号期望 / 组合
运行: python -X utf8 run_limits.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
import common as C

HERE = os.path.dirname(os.path.abspath(__file__))
df = C.load()

POOLS = {
    'P1_305': df[df['rk_top10Fap'] == 1].copy(),
    'P2_848': df[df['rk_Fap'] == 1].copy(),
    'U1all_357': df[df['top'] & df['F'] & df['ap']].copy(),
    'U2all_1645': df[df['F'] & df['ap']].copy(),
}
# 推荐规则下的集合（zone>=0.8 & in_zone 的每日第一只）
z08 = df['inzone'] & (df['zone_pos'] >= 0.8)
POOLS['Z08_U1'] = df[z08 & df['top'] & df['F']].groupby('buy_date', sort=False).head(1).copy()
POOLS['Z08_U2'] = df[z08 & df['F']].groupby('buy_date', sort=False).head(1).copy()


def stat_row(x, fee=C.FEE):
    a = pd.to_numeric(pd.Series(x), errors='coerce').dropna().to_numpy(float) - fee
    n = len(a)
    if n == 0:
        return dict(n=0)
    w = a[a > 0]
    l = a[a <= 0]
    sd = a.std(ddof=1) if n > 1 else np.nan
    return dict(n=n, win=round(float((a > 0).mean() * 100), 1), mean=round(float(a.mean()), 3),
                median=round(float(np.median(a)), 3),
                pl=round(float(w.mean() / abs(l.mean())), 2) if len(w) and len(l) and l.mean() != 0 else None,
                pf=round(float(w.sum() / abs(l.sum())), 2) if len(l) and l.sum() != 0 else None,
                t=round(float(a.mean() / (sd / np.sqrt(n))), 2) if n > 1 and sd > 0 else None)


# ------------------------------------------------------------------ timing
timing_defs = [
    # name, ret_col, entry_shift ( bi + shift ), hold_days (exit index = bi+shift+hold )
    ('T+1_open', 'r3', 0, 3),
    ('T+1_close', 'e_close3', 0, 3),
    ('T+2_open', 'e_open2', 1, 2),
    ('T+3_open', 'e_open3', 2, 2),
    ('T+1_close_hold5', 'e_close5', 0, 5),
    ('T+2_open_exit5', 'e_open2_5', 1, 4),
]
trows = []
for pool, sub in POOLS.items():
    for nm, col, shift, hold in timing_defs:
        s = sub.dropna(subset=[col]).copy()
        rec = dict(pool=pool, timing=nm, ret_col=col, entry_shift=shift, hold=hold)
        rec.update(stat_row(s[col]))
        ss = s.copy()
        ss['bi'] = ss['bi'].astype(int) + shift
        pf = C.portfolio(ss, ret_col=col, h=hold)
        rec.update({('port_' + k): v for k, v in pf.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo')})
        trows.append(rec)
timing = pd.DataFrame(trows).sort_values(['pool', 'entry_shift', 'hold'])
timing.to_csv(os.path.join(HERE, 'timing_results.csv'), index=False, encoding='utf-8')
print('saved timing_results.csv', timing.shape)

# ------------------------------------------------------------------ limits
limit_defs = [
    ('limit_0.3%', 'lim0p3_ret', 'lim0p3_fill'),
    ('limit_0.5%', 'lim0p5_ret', 'lim0p5_fill'),
    ('limit_1.0%', 'lim1_ret', 'lim1_fill'),
    ('limit_1.5%', 'lim1p5_ret', 'lim1p5_fill'),
    ('limit_2.0%', 'lim2_ret', 'lim2_fill'),
    ('limit_prev_close', 'limPC_ret', 'limPC_fill'),
    ('limit_buy_lo', 'limBL_ret', 'limBL_fill'),
    ('limit_buy_lo*1.01', 'limBL1_ret', 'limBL1_fill'),
    ('GTC_0.5%_T+1..T+2', 'gtc0p5_ret', 'gtc0p5_fill'),
    ('GTC_1.0%_T+1..T+2', 'gtc1_ret', 'gtc1_fill'),
    ('GTC_1.5%_T+1..T+2', 'gtc1p5_ret', 'gtc1p5_fill'),
    ('GTC_2.0%_T+1..T+2', 'gtc2_ret', 'gtc2_fill'),
]
lrows = []
for pool, sub in POOLS.items():
    n = len(sub)
    base = (sub['r3'] - C.FEE).dropna()
    for nm, col, fcol in limit_defs:
        fill = sub[fcol].fillna(False).astype(bool)
        filled = sub.loc[fill, col] - C.FEE
        unfilled = ~fill
        st = stat_row(sub.loc[fill, col])
        exp_all = float(filled.sum() / n) if n else np.nan
        oc = float((sub.loc[unfilled, 'r3'] - C.FEE).mean()) if unfilled.any() else np.nan
        rec = dict(pool=pool, policy=nm, n=n,
                   fill_pct=round(float(fill.mean() * 100), 1), filled_n=int(fill.sum()),
                   filled_win=st.get('win'), filled_mean=st.get('mean'), filled_median=st.get('median'),
                   filled_pf=st.get('pf'), filled_pl=st.get('pl'), filled_t=st.get('t'),
                   exp_per_signal=round(exp_all, 3),
                   base_mean=round(float(base.mean()), 3),
                   diff_vs_open=round(exp_all - float(base.mean()), 3),
                   unfilled_n=int(unfilled.sum()),
                   unfilled_oc=round(oc, 3) if np.isfinite(oc) else np.nan,
                   unfilled_win=round(float((sub.loc[unfilled, 'r3'] > C.FEE).mean() * 100), 1) if unfilled.any() else np.nan)
        if fill.any():
            pf = C.portfolio(sub.loc[fill], ret_col=col, h=3)
            rec.update({('port_' + k): v for k, v in pf.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo')})
        lrows.append(rec)
    # hybrid: place limit at open*(1-d); if unfilled buy at T+1 close
    for d, tag in ((0.3, '0p3'), (0.5, '0p5'), (1.0, '1'), (1.5, '1p5'), (2.0, '2')):
        fill = sub['lim%s_fill' % tag].fillna(False).astype(bool)
        hyb = np.where(fill, sub['lim%s_ret' % tag], sub['e_close3'])
        st = stat_row(hyb)
        rec = dict(pool=pool, policy='hybrid_limit_or_close_%g%%' % d, n=n,
                   fill_pct=round(float(fill.mean() * 100), 1), filled_n=int(fill.sum()),
                   filled_win=st['win'], filled_mean=st['mean'], filled_median=st['median'],
                   filled_pf=st['pf'], filled_pl=st['pl'], filled_t=st['t'],
                   exp_per_signal=round(st['mean'], 3), base_mean=round(float(base.mean()), 3),
                   diff_vs_open=round(st['mean'] - float(base.mean()), 3),
                   unfilled_n=int((~fill).sum()),
                   unfilled_oc=round(float((sub.loc[~fill, 'e_close3'] - C.FEE).mean()), 3) if (~fill).any() else np.nan,
                   unfilled_win=round(float((sub.loc[~fill, 'e_close3'] > C.FEE).mean() * 100), 1) if (~fill).any() else np.nan)
        ss = sub.copy()
        ss['hybret'] = hyb
        pf = C.portfolio(ss, ret_col='hybret', h=3)
        rec.update({('port_' + k): v for k, v in pf.items() if k in ('cagr', 'mdd', 'sharpe', 'calmar', 'avg_expo')})
        lrows.append(rec)

lim = pd.DataFrame(lrows)
lim.to_csv(os.path.join(HERE, 'limit_results.csv'), index=False, encoding='utf-8')
print('saved limit_results.csv', lim.shape)

sel = ['policy', 'fill_pct', 'filled_n', 'filled_mean', 'filled_win', 'filled_pf', 'exp_per_signal', 'diff_vs_open', 'unfilled_n', 'unfilled_oc', 'port_cagr', 'port_mdd', 'port_sharpe']
for pool in ('P1_305', 'P2_848', 'Z08_U1', 'Z08_U2'):
    print('\n==', pool, 'n=', len(POOLS[pool]))
    print(lim[lim.pool == pool][sel].to_string(index=False))
    print(timing[timing.pool == pool][['timing', 'n', 'win', 'mean', 'median', 'pf', 't', 'port_cagr', 'port_mdd', 'port_sharpe', 'port_calmar', 'port_avg_expo']].to_string(index=False))

# -*- coding: utf-8 -*-
"""候选规则深度评估：两套切分、逐年、成本/滑点、极端值、退出类型分解。
输出 candidate_summary.csv、candidate_yearly_linear.csv、candidate_yearly_close.csv、candidate_alt_metrics.csv。"""
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd
import engine as E
import candidates as C

OUT = E.OUT
OOS_START = E.first_date_ge('2021-01-01')
ALT_CUT = '2020-01-01'
ALT_OOS_START = E.first_date_ge('2020-01-01')

t0 = time.time()
U = E.U('filtered')
U_all = E.U('all')
mask_rk1 = U.rk == 1
Ur = U.subset(mask_rk1)
CAND = C.candidate_dict()

rows = []
yearly_lin = {}
yearly_cls = {}
alt_rows = []
kind_rows = []
trade_store = {}

def add_pf(out, prefix, p):
    for k in ['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'n', 'win', 'mean', 'pl', 'pf']:
        out[prefix + k] = p.get(k)

for name, c in CAND.items():
    eh, er, ek = c['fn'](U)
    df = E.attach_meta(U, eh, er, ek)
    df['net'] = df.gross - E.FEE
    trade_store[name] = df
    s, _ = E.summarize(U, eh, er, ek)
    out = dict(rule=name, family=c['family'], desc=c['desc'])
    for seg in ('all', 'train', 'oos'):
        for k in ['n', 'win', 'mean', 'median', 'std', 'pl', 'pf', 'avg_win', 'avg_loss', 'worst', 'best', 'tstat', 'hold']:
            out[f'{seg}_{k}'] = s.get(f'{seg}_{k}')
    # alt split trade stats
    m_tr = U.sig_date < ALT_CUT; m_oos = ~m_tr
    for nm, m in (('atrain', m_tr), ('aoos', m_oos)):
        st = E.tstats(df.net.values[m], nm)
        for k, v in st.items():
            out[f'{nm}_{k}'] = v
    # rk1 trade stats
    sr = E.tstats(df.net.values[mask_rk1])
    for k in ('n', 'win', 'mean', 'median', 'pl', 'pf'):
        out[f'rk1_{k}'] = sr.get(k)
    # exit mix and contribution
    for knd, g in df.groupby('kind'):
        kind_rows.append(dict(rule=name, kind=knd, n=len(g), pct=round(len(g) / len(df) * 100, 1),
                              mean_gross=round(g.gross.mean(), 3), mean_net=round(g.net.mean(), 3),
                              sum_net=round(g.net.sum(), 1), win=round((g.net > 0).mean() * 100, 1)))
    # portfolios rk1
    eh1 = eh[mask_rk1]; er1 = er[mask_rk1]
    pconf = [
        ('pf_full_lin_', 'linear', '2015-01-05', None, 0.0),
        ('pf_full_cls_', 'close', '2015-01-05', None, 0.0),
        ('pf_train_lin_', 'linear', '2015-01-05', '2020-12-31', 0.0),
        ('pf_train_cls_', 'close', '2015-01-05', '2020-12-31', 0.0),
        ('pf_oos_lin_', 'linear', OOS_START, None, 0.0),
        ('pf_oos_cls_', 'close', OOS_START, None, 0.0),
        ('pfa_train_lin_', 'linear', '2015-01-05', '2019-12-31', 0.0),
        ('pfa_train_cls_', 'close', '2015-01-05', '2019-12-31', 0.0),
        ('pfa_oos_lin_', 'linear', ALT_OOS_START, None, 0.0),
        ('pfa_oos_cls_', 'close', ALT_OOS_START, None, 0.0),
        ('pf_cost020_lin_', 'linear', '2015-01-05', None, 0.073),
        ('pf_cost020_cls_', 'close', '2015-01-05', None, 0.073),
        ('pf_cost030_lin_', 'linear', '2015-01-05', None, 0.173),
        ('pf_cost030_cls_', 'close', '2015-01-05', None, 0.173),
        ('pf_slip010_lin_', 'linear', '2015-01-05', None, 0.100),
        ('pf_slip010_cls_', 'close', '2015-01-05', None, 0.100),
    ]
    for prefix, mtm, sd_, ed_, xc in pconf:
        p, det = E.portfolio(Ur, eh1, er1, mtm=mtm, start_date=sd_, end_date=ed_, extra_cost=xc)
        add_pf(out, prefix, p)
        if prefix == 'pf_full_lin_':
            yearly_lin[name] = p['yearly']
        if prefix == 'pf_full_cls_':
            yearly_cls[name] = p['yearly']
    # all 357 portfolio full both mtm
    for tag, mtm in (('lin', 'linear'), ('cls', 'close')):
        p, det = E.portfolio(U, eh, er, mtm=mtm, start_date='2015-01-05', end_date=None)
        add_pf(out, f'p357_full_{tag}_', p)
    # exchange: rk1 full-year yearly rows saved below
    # unfiltered 3881 trade stats
    ueh, uer, uek = c['fn'](U_all)
    us, _ = E.summarize(U_all, ueh, uer, uek)
    for seg in ('all', 'train', 'oos'):
        for k in ('n', 'win', 'mean', 'median', 'pl', 'pf', 'hold'):
            out[f'unf_{seg}_{k}'] = us.get(f'{seg}_{k}')
    # unfiltered alt split
    udf = E.attach_meta(U_all, ueh, uer, uek)
    for nm, m in (('unf_atrain', U_all.sig_date < ALT_CUT), ('unf_aoos', U_all.sig_date >= ALT_CUT)):
        st = E.tstats(udf.gross.values[m] - E.FEE)
        for k in ('n', 'win', 'mean', 'median', 'pl', 'pf'):
            out[f'{nm}_{k}'] = st.get(k)
    # ---- 极端值/稳健性 (rk1 net trades & all-357 net trades)
    for scope, netv, grossv in (('rk1', df.net.values[mask_rk1], df.gross.values[mask_rk1]),
                                ('all357', df.net.values, df.gross.values)):
        v = np.sort(netv[np.isfinite(netv)])
        out[f'{scope}_net_sum'] = round(v.sum(), 1)
        out[f'{scope}_top1pct_sum_share'] = round(v[-max(1, int(len(v) * 0.01)):].sum() / v.sum() * 100, 1) if v.sum() > 0 else None
        out[f'{scope}_top5_sum'] = round(v[-5:].sum(), 1) if len(v) >= 5 else None
        out[f'{scope}_top5_share'] = round(v[-5:].sum() / v.sum() * 100, 1) if len(v) >= 5 and v.sum() > 0 else None
        out[f'{scope}_mean_ex_top5'] = round(v[:-5].mean(), 3) if len(v) > 5 else None
        out[f'{scope}_mean_ex_best_year'] = None
        q = np.quantile(v, [0.01, 0.99])
        out[f'{scope}_winsor_mean_1_99'] = round(np.clip(v, q[0], q[1]).mean(), 3)
        out[f'{scope}_median'] = round(np.median(v), 3)
    rows.append(out)
    print(f'{name:30s} done  {time.time()-t0:.1f}s', flush=True)

res = pd.DataFrame(rows)
res.to_csv(f'{OUT}\\candidate_summary.csv', index=False, encoding='utf-8-sig')
pd.DataFrame.from_dict(yearly_lin, orient='index').rename_axis('rule').reset_index().to_csv(f'{OUT}\\candidate_yearly_linear.csv', index=False, encoding='utf-8-sig')
pd.DataFrame.from_dict(yearly_cls, orient='index').rename_axis('rule').reset_index().to_csv(f'{OUT}\\candidate_yearly_close.csv', index=False, encoding='utf-8-sig')
pd.DataFrame(kind_rows).to_csv(f'{OUT}\\candidate_exit_mix.csv', index=False, encoding='utf-8-sig')
# trade store (pickle)
pd.to_pickle(trade_store, f'{OUT}\\candidate_trades.pkl')
print('saved', res.shape, 'elapsed', round(time.time() - t0, 1))

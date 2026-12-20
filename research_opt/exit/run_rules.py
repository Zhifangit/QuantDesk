# -*- coding: utf-8 -*-
"""运行预注册规则网格：逐笔 train/OOS/全样本 + 组合（两种盯市、三个区间、两种信号集）。
输出 rules_all_results.csv、rules_portfolio_yearly_*.csv。"""
import sys, os, time, json, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd
import engine as E
import rules as R

OUT = E.OUT
OOS_START = E.first_date_ge('2021-01-01')
print('OOS_START', OOS_START)

t0 = time.time()
U = E.U('filtered')
U_all = E.U('all')
mask_rk1 = U.rk == 1
Ur = U.subset(mask_rk1)
print('loaded U', U.nt, 'rk1', Ur.nt, 'U_all', U_all.nt, 'in', round(time.time() - t0, 1), 's')

REG = R.registry()
print('rules', len(REG))

TRADE_KEYS = ['n', 'win', 'mean', 'median', 'std', 'pl', 'pf', 'avg_win', 'avg_loss', 'worst', 'best', 'tstat', 'hold']
PF_KEYS = ['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'n', 'win', 'mean', 'pl', 'pf']

rows = []
yc_lin = {}
yc_cls = {}

def flatten_pf(prefix, p, out):
    for k in PF_KEYS:
        out[prefix + k] = p.get(k)

for ri, r in enumerate(REG):
    try:
        eh, er, ek = r['fn'](U)
        s, df = E.summarize(U, eh, er, ek)
        out = dict(rule=r['name'], family=r['family'], params=r['params'])
        for seg in ('all', 'train', 'oos'):
            for k in ['n', 'win', 'mean', 'median', 'pl', 'pf', 'hold']:
                out[f'{seg}_{k}'] = s.get(f'{seg}_{k}')
        out['all_std'] = s.get('all_std'); out['all_avg_win'] = s.get('all_avg_win'); out['all_avg_loss'] = s.get('all_avg_loss')
        out['all_worst'] = s.get('all_worst'); out['all_best'] = s.get('all_best'); out['all_tstat'] = s.get('all_tstat')
        # rk1 trade stats (all/train/oos) too
        sr = E.tstats(df.net.values[mask_rk1])
        for k in ['n', 'win', 'mean', 'pl', 'pf', 'hold']:
            if k == 'hold':
                out[f'rk1_{k}'] = round(df.exit_h.values[mask_rk1].mean(), 2)
            else:
                out[f'rk1_{k}'] = sr.get(k)
        # portfolios on rk1
        eh1 = eh[mask_rk1]; er1 = er[mask_rk1]
        for tag, mtm, sd_, ed_ in (
                ('lin_full', 'linear', '2015-01-05', None),
                ('lin_train', 'linear', '2015-01-05', '2020-12-31'),
                ('lin_oos', 'linear', OOS_START, None),
                ('cls_full', 'close', '2015-01-05', None),
                ('cls_train', 'close', '2015-01-05', '2020-12-31'),
                ('cls_oos', 'close', OOS_START, None)):
            p, det = E.portfolio(Ur, eh1, er1, mtm=mtm, start_date=sd_, end_date=ed_)
            flatten_pf(f'pf_{tag}_', p, out)
            if tag == 'lin_full':
                yc_lin[r['name']] = p['yearly']
            if tag == 'cls_full':
                yc_cls[r['name']] = p['yearly']
        # portfolio on all filtered 357 (50% alloc, 5 slots)
        for tag, mtm in (('lin_full', 'linear'), ('cls_full', 'close')):
            p, det = E.portfolio(U, eh, er, mtm=mtm, start_date='2015-01-05', end_date=None)
            flatten_pf(f'p357_{tag}_', p, out)
        # unfiltered 3881 trade-level robustness
        ueh, uer, uek = r['fn'](U_all)
        us, udf = E.summarize(U_all, ueh, uer, uek)
        for seg in ('all', 'train', 'oos'):
            for k in ('n', 'win', 'mean', 'median', 'pl', 'pf', 'hold'):
                out[f'unf_{seg}_{k}'] = us.get(f'{seg}_{k}')
        rows.append(out)
    except Exception as ex:
        print('FAILED', r['name'], ex)
        traceback.print_exc()
    if (ri + 1) % 25 == 0:
        print(f'  {ri+1}/{len(REG)} done {time.time()-t0:.1f}s', flush=True)

res = pd.DataFrame(rows)
res.to_csv(f'{OUT}\\rules_all_results.csv', index=False, encoding='utf-8-sig')
pd.DataFrame.from_dict(yc_lin, orient='index').rename_axis('rule').reset_index().to_csv(
    f'{OUT}\\rules_portfolio_yearly_linear.csv', index=False, encoding='utf-8-sig')
pd.DataFrame.from_dict(yc_cls, orient='index').rename_axis('rule').reset_index().to_csv(
    f'{OUT}\\rules_portfolio_yearly_close.csv', index=False, encoding='utf-8-sig')
print('saved', res.shape, 'elapsed', round(time.time() - t0, 1), 's')
print(res.groupby('family').size().to_dict())

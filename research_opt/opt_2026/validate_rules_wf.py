# -*- coding: utf-8 -*-
"""把 Phase2/3 初筛出的候选规则做“滚动前推 + 2026 留出”验证。
规则 = base config(D/H/B) + 一个替换/新增的外部或函数条件；阈值每折只用 train 期数据分位点确定。
fold: 2021-22→2023, 2021-23→2024, 2021-24→2025, 2021-25→2026；另报 2021-25(dev) → 2026(holdout) 一次性。
输出 wf_rule_validation.csv / 日志。
"""
import os, sys, time
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026'); DATA = os.path.join(OUT, 'data')
sys.path.insert(0, os.path.join(ROOT, 'research_opt', 'validate_2021'))
import fullchain_grid as fg
fg.init_worker(os.path.join(ROOT, 'research_opt', 'validate_2021', 'fullchain_base_prepared.pkl')); G = fg._G
alt = pd.read_pickle(os.path.join(DATA, 'alt_features_base_v2.pkl'))
emo = pd.read_csv(os.path.join(DATA, 'emo_features_2021_2026.csv')); emo['date'] = emo['date'].astype(str).str[:10]
for c in ['breadth', 'zt_dt', 'zt_ratio', 'zbr', 'maxboard', 'lb', 'lb4', 'yizi', 'amt', 'amt_pct250', 'jinji', 'med', 'hs_ret5', 'hs_ret20', 'hs_vol20']:
    emo[c + '_ma5'] = emo[c].rolling(5, min_periods=3).mean()
    emo[c + '_chg5'] = emo[c] - emo[c].shift(5)
assert len(alt) == len(G['code']) and (alt.code.values == G['code']).all() and (alt.sig_date.values == G['sig_date']).all()
for c in [x for x in alt.columns if x not in ('code','sig_date') and pd.api.types.is_numeric_dtype(alt[x])]:
    if c not in G: G['ext_' + c] = alt[c].values.astype(float)
# aliases
G['ret5'] = G['ext_ret5']; G['ret10'] = G['ext_ret10']; G['ret20'] = G['ext_ret20']; G['ret120'] = G['ext_ret120']
G['rvol60'] = G['ext_rvol60']; G['rvol20'] = G['ext_rvol20']; G['atr60'] = G['ext_atr60']; G['atr14'] = G['ext_atr14']
G['to_T'] = G['ext_to_T']; G['to_ratio5'] = G['ext_to_ratio5']; G['ma60_dev'] = G['ext_ma60_dev']; G['chg5'] = G['ext_chg5']
# emo map by date
EMO_COLS = ['zbr_chg5', 'hs_ret1', 'maxboard', 'jinji_ma5', 'maxboard_ma5', 'zt_dt', 'hs_ret5_ma5', 'breadth']
emo = emo.set_index('date')
for c in EMO_COLS:
    if c not in emo.columns: print('missing emo', c)
EMO = {c: emo[c].to_dict() for c in EMO_COLS if c in emo.columns}
BASE = {'D': dict(top_n=15, amt_min=50, vr=(1.8, 3.0), pos=.9, ret=26, atr=5.5),
        'H': dict(top_n=20, amt_min=52, vr=(1.5, 5.0), pos=.9, ret=26, atr=None),
        'B': dict(top_n=10, amt_min=50, vr=(1.8, 5.0), pos=.9, ret=24, atr=5.0)}
DATES = np.asarray(G['dates']); SIG = G['sig_date']; BI = G['bi']; EX = G['exit']; AMT = G['amt_pct']; RANK = G['rank_all']; VB = G['verdict_buy']

def date_lo(d):
    try: return int(next(i for i, x in enumerate(DATES) if x >= d))
    except StopIteration: return len(DATES) - 1
def date_hi(d):
    return int(max(i for i, x in enumerate(DATES) if x <= d))

# rule: name, base, op, feature, params
# op: replace_ret (upper q), replace_atr (upper q), add_feature (upper/lower q or fixed lo/hi), add_market (dir,q), add_turnover (qlo,qhi / fixed)
RULES = [
 ('D_ret5_le_q85', 'D', 'replace_ret', 'ret5', {'q': .85}),
 ('D_chg5_le_q80', 'D', 'replace_ret', 'chg5', {'q': .80}),
 ('D_rvol60_le_q75', 'D', 'replace_atr', 'rvol60', {'q': .75}),
 ('D_rvol60_le_q85', 'D', 'replace_atr', 'rvol60', {'q': .85}),
 ('D_atr60_le_q92', 'D', 'replace_atr', 'atr60', {'q': .92}),
 ('D_add_zbrchg5_ge_q20', 'D', 'add_market', 'zbr_chg5', {'dir': 'ge', 'q': .20}),
 ('D_add_hsret1_le_q95', 'D', 'add_market', 'hs_ret1', {'dir': 'le', 'q': .95}),
 ('D_add_maxboard_le_q70', 'D', 'add_market', 'maxboard', {'dir': 'le', 'q': .70}),
 ('D_add_toT_q10_q95', 'D', 'add_turnover', 'to_T', {'qlo': .10, 'qhi': .95}),
 ('H_rvol60_le_q80', 'H', 'replace_atr', 'rvol60', {'q': .80}),
 ('H_rvol60_le_q85', 'H', 'replace_atr', 'rvol60', {'q': .85}),
 ('H_atr60_le_q75', 'H', 'replace_atr', 'atr60', {'q': .75}),
 ('H_add_jinjima5_le_q90', 'H', 'add_market', 'jinji_ma5', {'dir': 'le', 'q': .90}),
 ('H_add_maxboardma5_ge_q30', 'H', 'add_market', 'maxboard_ma5', {'dir': 'ge', 'q': .30}),
 ('H_add_toT_q30_q98', 'H', 'add_turnover', 'to_T', {'qlo': .30, 'qhi': .98}),
 ('B_rvol60_le_q75', 'B', 'replace_atr', 'rvol60', {'q': .75}),
 ('B_ret120_le_q95', 'B', 'replace_ret', 'ret120', {'q': .95}),
 ('B_add_hsret1_le_q95', 'B', 'add_market', 'hs_ret1', {'dir': 'le', 'q': .95}),
 ('B_add_ztdt_le_q50', 'B', 'add_market', 'zt_dt', {'dir': 'le', 'q': .50}),
 ('B_add_toT_q10_q98', 'B', 'add_turnover', 'to_T', {'qlo': .10, 'qhi': .98}),
 ('B_add_toT_0.5_20', 'B', 'add_turnover', 'to_T', {'lo': 0.5, 'hi': 20.0}),
]
# also base rows for comparison
BASE_RULE_NAMES = ['BASE_D', 'BASE_H', 'BASE_B']

def base_mask(cfg):
    m = VB & np.isfinite(AMT)
    v = G['vol_ratio']; m &= (v >= cfg['vr'][0]) & (v <= cfg['vr'][1])
    m &= G['pos_in_60d'] <= cfg['pos']
    r = G['ret60']; m &= np.isfinite(r) & (r <= cfg['ret'])
    if cfg['atr'] is not None: m &= G['atr_pct'] <= cfg['atr']
    return m

def thresholds(rule, train_lo, train_hi):
    name, bk, op, f, p = rule
    if op in ('replace_ret', 'replace_atr', 'add_feature'):
        v = G[f] if f in G else G['ext_' + f]
        tm = (SIG >= DATES[train_lo]) & (SIG <= DATES[train_hi])
        x = v[tm & np.isfinite(v)]
        if f == 'ret5' or f == 'chg5' or f == 'rvol60' or f == 'atr60' or f == 'ret120':
            return {'thr': float(np.quantile(x, p['q']))}
        return {'thr': float(np.quantile(x, p['q']))}
    if op == 'add_market':
        # quantile over emo trading dates in train
        dts = [d for d in emo.index if DATES[train_lo] <= d <= DATES[train_hi]]
        vals = np.array([EMO[f].get(d, np.nan) for d in dts], float); vals = vals[np.isfinite(vals)]
        if len(vals) == 0: return {'thr': np.nan}
        return {'thr': float(np.quantile(vals, p['q'])), 'lo': float(np.min(vals)), 'hi': float(np.max(vals))}
    if op == 'add_turnover':
        v = G['to_T']; tm = (SIG >= DATES[train_lo]) & (SIG <= DATES[train_hi])
        x = v[tm & np.isfinite(v)]
        if 'lo' in p: return {'lo': p['lo'], 'hi': p['hi']}
        return {'lo': float(np.quantile(x, p['qlo'])), 'hi': float(np.quantile(x, p['qhi']))}
    return {}

def rule_mask(rule, th):
    name, bk, op, f, p = rule; cfg = BASE[bk]; m = base_mask(cfg)
    if op == 'replace_ret':
        m = m & ~((G['ret60'] > -1e9))  # dummy; rebuild below
        # rebuild without ret filter: take base mask and remove current ret condition by recomputing
        m = VB & np.isfinite(AMT); v = G['vol_ratio']; m &= (v >= cfg['vr'][0]) & (v <= cfg['vr'][1]); m &= G['pos_in_60d'] <= cfg['pos']; 
        if cfg['atr'] is not None: m &= G['atr_pct'] <= cfg['atr']
        vv = G[f] if f in G else G['ext_' + f]; m &= np.isfinite(vv) & (vv <= th['thr'])
    elif op == 'replace_atr':
        m = VB & np.isfinite(AMT); v = G['vol_ratio']; m &= (v >= cfg['vr'][0]) & (v <= cfg['vr'][1]); m &= G['pos_in_60d'] <= cfg['pos']; r = G['ret60']; m &= np.isfinite(r) & (r <= cfg['ret'])
        vv = G[f] if f in G else G['ext_' + f]; m &= np.isfinite(vv) & (vv <= th['thr'])
    elif op == 'add_market':
        vals = np.array([EMO[f].get(d, np.nan) for d in SIG], float)
        if p['dir'] == 'ge': m &= np.isfinite(vals) & (vals >= th['thr'])
        else: m &= np.isfinite(vals) & (vals <= th['thr'])
    elif op == 'add_turnover':
        vv = G['to_T']; m &= np.isfinite(vv) & (vv >= th['lo']) & (vv <= th['hi'])
    elif op == 'add_feature':
        vv = G[f] if f in G else G['ext_' + f]; m &= np.isfinite(vv) & (vv <= th['thr'])
    return m

def select_and_metrics(rule, th, lo, hi):
    name, bk, op, f, p = rule; cfg = BASE[bk]; m = rule_mask(rule, th)
    idx = np.flatnonzero(m & (RANK <= cfg['top_n']))
    if len(idx) == 0: return None
    d = BI[idx]; first = idx[np.r_[True, d[1:] != d[:-1]]]; sel = first[AMT[first] >= cfg['amt_min']]
    # restrict to trades closed within [lo, hi]
    sel = sel[(BI[sel] >= lo) & (EX[sel] <= hi)]
    if len(sel) < 5: return None
    old = G['si'], G['ei']; G['si'] = lo; G['ei'] = hi
    try: ev = fg._eval_sel(sel)
    finally: G['si'], G['ei'] = old
    return ev

# fold boundaries by buy_date: train starts 2021-01-04; test years
FOLDS = [('2021-01-04', '2022-12-31', '2023-01-01', '2023-12-31'),
         ('2021-01-04', '2023-12-31', '2024-01-01', '2024-12-31'),
         ('2021-01-04', '2024-12-31', '2025-01-01', '2025-12-31'),
         ('2021-01-04', '2025-12-31', '2026-01-01', '2026-12-18')]
rows = []
for fold_i, (tr_s, tr_e, te_s, te_e) in enumerate(FOLDS):
    lo_tr, hi_tr = date_lo(tr_s), date_hi(tr_e); lo_te, hi_te = date_lo(te_s), date_hi(te_e)
    for bk, cfg in BASE.items():
        ev_tr = select_and_metrics(('', bk, 'none', '', {}), {}, lo_tr, hi_tr)
        ev_te = select_and_metrics(('', bk, 'none', '', {}), {}, lo_te, hi_te)
        rows.append(dict(fold=fold_i+1, train=tr_s+'..'+tr_e, test=te_s+'..'+te_e, rule='BASE_'+bk, base=bk, family='base', feature='current', param='', thr=None, n_tr=ev_tr[0] if ev_tr else 0, cagr_tr=ev_tr[7] if ev_tr else None, mdd_tr=ev_tr[8] if ev_tr else None, sharpe_tr=ev_tr[9] if ev_tr else None, calmar_tr=ev_tr[10] if ev_tr else None, n_te=ev_te[0] if ev_te else 0, win_te=ev_te[1] if ev_te else None, mean_te=ev_te[2] if ev_te else None, cagr_te=ev_te[7] if ev_te else None, mdd_te=ev_te[8] if ev_te else None, sharpe_te=ev_te[9] if ev_te else None, calmar_te=ev_te[10] if ev_te else None))
    for rule in RULES:
        th = thresholds(rule, lo_tr, hi_tr)
        if not any(pd.notna(v) for v in th.values()): continue
        ev_tr = select_and_metrics(rule, th, lo_tr, hi_tr)
        ev_te = select_and_metrics(rule, th, lo_te, hi_te)
        rows.append(dict(fold=fold_i+1, train=tr_s+'..'+tr_e, test=te_s+'..'+te_e, rule=rule[0], base=rule[1], family=rule[2], feature=rule[3], param=str(rule[4]), thr=str({k: round(v, 4) if isinstance(v, float) else v for k, v in th.items()}), n_tr=ev_tr[0] if ev_tr else 0, cagr_tr=ev_tr[7] if ev_tr else None, mdd_tr=ev_tr[8] if ev_tr else None, sharpe_tr=ev_tr[9] if ev_tr else None, calmar_tr=ev_tr[10] if ev_tr else None, n_te=ev_te[0] if ev_te else 0, win_te=ev_te[1] if ev_te else None, mean_te=ev_te[2] if ev_te else None, cagr_te=ev_te[7] if ev_te else None, mdd_te=ev_te[8] if ev_te else None, sharpe_te=ev_te[9] if ev_te else None, calmar_te=ev_te[10] if ev_te else None))
# dev 2021-25 -> holdout 2026 once
r = pd.DataFrame(rows); r.to_csv(os.path.join(DATA, 'wf_rule_validation.csv'), index=False, encoding='utf-8-sig')
print('saved wf rows', len(r), flush=True)
# summarize each rule: equal-year test metrics & fold average; compare base
for rule in RULES + [('BASE_D','D','base','',''), ('BASE_H','H','base','',''), ('BASE_B','B','base','','')]:
    x = r[r.rule == rule[0] + ('' if not rule[0].startswith('BASE_') else '')] if rule[0].startswith('BASE_') else r[r.rule == rule[0]]
    if len(x) == 0: continue
    print('\n', rule[0], 'base', rule[1], rule[2], rule[3], rule[4])
    print(x[['fold','n_te','cagr_te','mdd_te','sharpe_te','calmar_te']].to_string(index=False))
    print('mean test cagr %.2f sharpe %.2f calmar %.2f; beat base? ' % (x.cagr_te.mean(), x.sharpe_te.mean(), x.calmar_te.mean()))

# -*- coding: utf-8 -*-
"""Phase4: 用 LightGBM 排序/分类模型替换公式 score 排名（其余 D/H 质量过滤与竞价链保持），
严格 expanding walk-forward：
  train 2021-22 → test 2023; train 2021-23 → test 2024; train 2021-24 → test 2025; train 2021-25 → test 2026。
特征只用 T 日及以前（score/technical/alt window/turnover/market breadth）；标签为 T+2 原始收益。
比较: 公式 score 排名(D) vs ML 回归/分类排名(D) vs ML 排名(H)。2026 只作最后测试，不调参。
"""
import os, sys, time, json
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026'); DATA = os.path.join(OUT, 'data')
sys.path.insert(0, os.path.join(OUT, 'pylibs'))
import lightgbm as lgb
# fullchain_grid uses system numpy/pandas-compatible pickles; keep validate dir import
sys.path.insert(0, os.path.join(ROOT, 'research_opt', 'validate_2021'))
import fullchain_grid as fg
fg.init_worker(os.path.join(ROOT, 'research_opt', 'validate_2021', 'fullchain_base_prepared.pkl')); G = fg._G
alt = pd.read_pickle(os.path.join(DATA, 'alt_features_base_v2.pkl'))
emo = pd.read_csv(os.path.join(DATA, 'emo_features_2021_2026.csv')); emo['date'] = emo['date'].astype(str).str[:10]
for c in ['breadth', 'zt_dt', 'zt_ratio', 'zbr', 'maxboard', 'lb', 'lb4', 'yizi', 'amt', 'amt_pct250', 'jinji', 'med', 'hs_ret5', 'hs_ret20', 'hs_vol20']:
    emo[c + '_ma5'] = emo[c].rolling(5, min_periods=3).mean(); emo[c + '_chg5'] = emo[c] - emo[c].shift(5)
emo['trade_date'] = emo['date']
assert len(alt) == len(G['code']) and (alt.code.values == G['code']).all() and (alt.sig_date.values == G['sig_date']).all()
# feature set (all known at T close; no gap/tag/verdict/buy_date/r2)
FEATS = ['score','band_hi','rr_now','rr_zone','atr_pct','temp','mkt','rsi6','chg20_x','pos_in_60d','pos_in_250d','vol_ratio','ret60_x','amt_pct','fmv',
         'vr3','vr5','vr10','vr20','ar5','vz5','ar10','vz10','ar20','vz20','ret5','ret10','ret20','ret60_y','ret120',
         'pos20','pos60','pos120','pos250','atr14','atr20','atr60','rvol20','rvol60','chg5','ma5_dev','chg20_y','ma20_dev','chg60','ma60_dev',
         'to_T','to_ma5','to_ratio5','to_ma10','to_ratio10','to_ma20','to_ratio20','to_z20','float_mv_hist']
EMO_FEATS = ['breadth','zt_dt','zt_ratio','zbr','maxboard','lb','lb4','yizi','amt','amt_pct250','jinji','med','hs_ret1','hs_ret5','hs_ret20','hs_vol20','hs_above20','hs_above60']
EMO_FEATS += [c + '_ma5' for c in ['breadth','zt_dt','zbr','maxboard','lb4','jinji','med','hs_ret5']]
EMO_FEATS += [c + '_chg5' for c in ['breadth','zt_dt','zbr','maxboard','lb4','jinji','med']]
X = alt[['sig_date','buy_date','code'] + FEATS].merge(emo[['trade_date'] + EMO_FEATS].rename(columns={'trade_date':'sig_date'}), on='sig_date', how='left')
FEATURES = FEATS + EMO_FEATS
print('[ml] rows', len(X), 'features', len(FEATURES), 'nan%', round(float(X[FEATURES].isna().mean().mean()*100),1), flush=True)
y = G['r2']; BI = G['bi']; EX = G['exit']; SIG = G['sig_date']; DATES = np.asarray(G['dates'])
valid_y = np.isfinite(y)
# base D & H filters helper
def apply_chain(rank_score, bk, lo, hi, top_n):
    """rank_score: array of scores for all rows; higher better; returns metrics for selected trades in [lo,hi]."""
    cfg = {'D': dict(vr=(1.8,3.0), pos=.9, ret=26, atr=5.5, amt=50),
           'H': dict(vr=(1.5,5.0), pos=.9, ret=26, atr=None, amt=52)}[bk]
    m = G['verdict_buy'] & np.isfinite(G['amt_pct']) & (G['amt_pct'] >= cfg['amt'])
    v = G['vol_ratio']; m &= (v >= cfg['vr'][0]) & (v <= cfg['vr'][1])
    m &= G['pos_in_60d'] <= cfg['pos']; r = G['ret60']; m &= np.isfinite(r) & (r <= cfg['ret'])
    if cfg['atr'] is not None: m &= G['atr_pct'] <= cfg['atr']
    # ML rank within each day among all rows (no eligibility restriction before topN? current topN ranks formula-buyable candidates all base rows)
    dfr = pd.DataFrame({'sig': SIG, 'bi': BI, 'score': rank_score})
    dfr['rk'] = dfr.groupby('sig')['score'].rank(ascending=False, method='first')
    rk = dfr['rk'].values
    m &= (rk <= top_n) & (BI >= lo) & (EX <= hi)
    idx = np.flatnonzero(m)
    if len(idx) == 0: return None
    # one per buy day: choose min rank
    df2 = pd.DataFrame({'bi': BI[idx], 'rk': rk[idx], 'idx': idx}).sort_values(['bi', 'rk']).drop_duplicates('bi')
    sel = np.sort(df2['idx'].values)
    old = G['si'], G['ei']; G['si'] = lo; G['ei'] = hi
    try: ev = fg._eval_sel(sel)
    finally: G['si'], G['ei'] = old
    return ev

FOLDS = [('2021-01-04','2022-12-31','2023-01-01','2023-12-31'), ('2021-01-04','2023-12-31','2024-01-01','2024-12-31'), ('2021-01-04','2024-12-31','2025-01-01','2025-12-31'), ('2021-01-04','2025-12-31','2026-01-01','2026-12-18')]
def dlo(d): return int(next(i for i,x in enumerate(DATES) if x >= d))
def dhi(d): return int(max(i for i,x in enumerate(DATES) if x <= d))
rows = []
for fi, (trs, tre, tes, tee) in enumerate(FOLDS):
    ltr, htr = dlo(trs), dhi(tre); lte, hte = dlo(tes), dhi(tee)
    # purge: train only samples whose T+2 exit is before test start; use buy date index <= lte-3
    tr_mask = valid_y & (BI <= lte - 3) & (BI >= ltr)
    te_mask = valid_y & (BI >= lte) & (BI <= hte)
    Xtr = X.loc[tr_mask, FEATURES]; ytr = np.clip(y[tr_mask], -15, 15)
    Xte = X.loc[te_mask, FEATURES]; yte = y[te_mask]
    print('\n[ml] fold', fi+1, 'train', tr_mask.sum(), 'test', te_mask.sum(), flush=True)
    t0 = time.time()
    # formula baseline and ML models
    for variant, score in [('formula_score', G['score'].astype(float))]:
        ev = apply_chain(score, 'D', lte, hte, 15); rows.append(dict(fold=fi+1, model=variant, chain='D', n=ev[0], cagr=ev[7], mdd=ev[8], sharpe=ev[9], calmar=ev[12] if len(ev)>12 else None, win=ev[1], mean=ev[2]))
        print(' ', variant, ev, flush=True)
    models = {
      'lgb_reg': lgb.LGBMRegressor(n_estimators=300, learning_rate=0.03, num_leaves=15, min_child_samples=100, subsample=0.8, colsample_bytree=0.8, random_state=42, n_jobs=8, verbose=-1),
      'lgb_bin': lgb.LGBMClassifier(n_estimators=300, learning_rate=0.03, num_leaves=15, min_child_samples=100, subsample=0.8, colsample_bytree=0.8, random_state=42, n_jobs=8, verbose=-1),
    }
    for mn, model in models.items():
        if mn == 'lgb_reg': model.fit(Xtr, ytr)
        else: model.fit(Xtr, (ytr - 0.127 > 0).astype(int))
        pred = model.predict(X.loc[te_mask, FEATURES]) if mn == 'lgb_reg' else model.predict_proba(X.loc[te_mask, FEATURES])[:, 1]
        score = np.full(len(X), np.nan); score[te_mask] = pred
        for ch in ['D', 'H']:
            ev = apply_chain(score, ch, lte, hte, 15 if ch == 'D' else 20)
            if ev is None: continue
            rows.append(dict(fold=fi+1, model=mn, chain=ch, n=ev[0], cagr=ev[7], mdd=ev[8], sharpe=ev[9], calmar=ev[10], win=ev[1], mean=ev[2]))
            print(' ', mn, ch, 'n=%d cagr=%.2f mdd=%.2f sharpe=%.2f calmar=%.2f' % (ev[0], ev[7], ev[8], ev[9], ev[10]), flush=True)
        # feature importance summary
        imp = pd.Series(model.feature_importances_, index=FEATURES).sort_values(ascending=False).head(10)
        print('  top feats:', imp.round(1).to_dict(), flush=True)
    print('  time %.1fs' % (time.time()-t0), flush=True)
r = pd.DataFrame(rows); r.to_csv(os.path.join(DATA, 'ml_rank_results.csv'), index=False, encoding='utf-8-sig')
print('\n[ml] saved', len(r), flush=True)

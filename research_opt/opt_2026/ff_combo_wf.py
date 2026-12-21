# -*- coding: utf-8 -*-
"""F1（filter-first 全票池先过滤）联合候选的滚动验证：F1 + 替换ATR为 rvol60/atr60 + 市场情绪/北向可选。
每折阈值只用 train 分位；test 下一年。也输出 2021-25 dev 拟合→2026 一次性测试。
"""
import os, sys, time
import numpy as np, pandas as pd
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT=os.path.join(ROOT,'research_opt','opt_2026'); DATA=os.path.join(OUT,'data')
sys.path.insert(0, os.path.join(ROOT,'research_opt','validate_2021')); import fullchain_grid as fg
fg.init_worker(os.path.join(ROOT,'research_opt','validate_2021','fullchain_base_prepared.pkl')); G=fg._G
alt=pd.read_pickle(os.path.join(DATA,'alt_features_base_v2.pkl'))
emo=pd.read_csv(os.path.join(DATA,'emo_features_2021_2026.csv')); emo['date']=emo['date'].astype(str).str[:10]
for c in ['breadth','zt_dt','zt_ratio','zbr','maxboard','lb','lb4','yizi','amt','amt_pct250','jinji','med','hs_ret5','hs_ret20','hs_vol20']:
    emo[c+'_ma5']=emo[c].rolling(5,min_periods=3).mean(); emo[c+'_chg5']=emo[c]-emo[c].shift(5)
emo=emo.set_index('date')
assert len(alt)==len(G['code']) and (alt.code.values==G['code']).all()
for c in ['atr60','rvol60','to_T']: G[c]=alt[c].values.astype(float)
vr=G['vol_ratio']; pos=G['pos_in_60d']; atr=G['atr_pct']; ret=G['ret60']; amt=G['amt_pct']; vb=G['verdict_buy']; bi=G['bi']; ex=G['exit']; SIG=G['sig_date']; DATES=np.asarray(G['dates'])
def dlo(d): return next(i for i,x in enumerate(DATES) if x>=d)
def dhi(d): return max(i for i,x in enumerate(DATES) if x<=d)

def base_mask():
    return (vr>=2.0)&(vr<=6.0)&(pos<=.92)&np.isfinite(ret)&(ret<=26)&(amt>=56)&vb&np.isfinite(amt)

def thresholds(overlays, lo, hi):
    tm=(SIG>=DATES[lo])&(SIG<=DATES[hi]); out=[]
    for o in overlays:
        if o['op'] in ('replace_atr','add_market','add_feature'):
            if o['op']=='add_market':
                dts=[d for d in emo.index if DATES[lo]<=d<=DATES[hi]]; a=np.array([emo.at[d,o['feature']] for d in dts],float); a=a[np.isfinite(a)]; out.append(float(np.quantile(a,o['q'])))
            else:
                v=G[o['feature']]; x=v[tm&np.isfinite(v)]; out.append(float(np.quantile(x,o['q'])))
    return out

def mask_for(overlays, th):
    reps={o['op'] for o in overlays}; m=base_mask()
    if 'replace_atr' not in reps: m &= atr<=4.5
    for o,t in zip(overlays,th):
        if o['op']=='replace_atr':
            v=G[o['feature']]; m &= np.isfinite(v)&(v<=t)
        elif o['op']=='add_market':
            vals=np.array([emo.at[d,o['feature']] if d in emo.index else np.nan for d in SIG],float)
            m &= np.isfinite(vals)&((vals>=t) if o['dir']=='ge' else (vals<=t))
    return m

def ev(overlays, th, lo, hi):
    m=mask_for(overlays,th); idx=np.flatnonzero(m)
    if len(idx)==0: return None
    d=bi[idx]; first=idx[np.r_[True,d[1:]!=d[:-1]]]; s=first[(bi[first]>=lo)&(ex[first]<=hi)]
    if len(s)<5: return None
    old=G['si'],G['ei']; G['si']=lo; G['ei']=hi
    try: return fg._eval_sel(s)
    finally: G['si'],G['ei']=old

RULES=[
 ('F1', []),
 ('F1_rvol60', [dict(op='replace_atr',feature='rvol60',q=.70)]),
 ('F1_atr60', [dict(op='replace_atr',feature='atr60',q=.85)]),
 ('F1_jinji', [dict(op='add_market',feature='jinji_ma5',dir='le',q=.90)]),
 ('F1_hsret1', [dict(op='add_market',feature='hs_ret1',dir='le',q=.95)]),
 ('F1_rvol60_jinji', [dict(op='replace_atr',feature='rvol60',q=.70),dict(op='add_market',feature='jinji_ma5',dir='le',q=.90)]),
 ('F1_rvol60_hsret1', [dict(op='replace_atr',feature='rvol60',q=.70),dict(op='add_market',feature='hs_ret1',dir='le',q=.95)]),
 ('F1_atr60_jinji', [dict(op='replace_atr',feature='atr60',q=.85),dict(op='add_market',feature='jinji_ma5',dir='le',q=.90)]),
 ('F1_rvol60_hsret1_jinji', [dict(op='replace_atr',feature='rvol60',q=.70),dict(op='add_market',feature='hs_ret1',dir='le',q=.95),dict(op='add_market',feature='jinji_ma5',dir='le',q=.90)]),
 ('F1_zbr', [dict(op='add_market',feature='zbr_chg5',dir='ge',q=.20)]),
 ('F1_hsret1_zbr', [dict(op='add_market',feature='hs_ret1',dir='le',q=.95),dict(op='add_market',feature='zbr_chg5',dir='ge',q=.20)]),
]
FOLDS=[('2021-01-01','2022-12-31','2023-01-01','2023-12-31'),('2021-01-01','2023-12-31','2024-01-01','2024-12-31'),('2021-01-01','2024-12-31','2025-01-01','2025-12-31'),('2021-01-01','2025-12-31','2026-01-01','2026-12-18')]
rows=[]
for fi,(a1,a2,b1,b2) in enumerate(FOLDS):
    ltr,htr=dlo(a1),dhi(a2); lte,hte=dlo(b1),dhi(b2)
    for nm,ovs in RULES:
        th=thresholds(ovs,ltr,htr); a=ev(ovs,th,ltr,htr); b=ev(ovs,th,lte,hte)
        rows.append(dict(fold=fi+1,name=nm,n_tr=a[0] if a else 0,cagr_tr=a[7] if a else None,sharpe_tr=a[9] if a else None,mdd_tr=a[8] if a else None,n_te=b[0] if b else 0,cagr_te=b[7] if b else None,mdd_te=b[8] if b else None,sharpe_te=b[9] if b else None,calmar_te=b[10] if b else None,win_te=b[1] if b else None,mean_te=b[2] if b else None,thr=str(th)))
r=pd.DataFrame(rows); r.to_csv(os.path.join(DATA,'ff_combo_validation.csv'),index=False,encoding='utf-8-sig')
for nm,_ in RULES:
    x=r[r.name==nm].set_index('fold')
    print('%-28s CAGR %s mean %.2f | Sharpe %s mean %.2f | MDD %s'%(nm,'/'.join('%.1f'%x.loc[i,'cagr_te'] if pd.notna(x.loc[i,'cagr_te']) else 'NA' for i in [1,2,3,4]),x.cagr_te.mean(),'/'.join('%.2f'%x.loc[i,'sharpe_te'] if pd.notna(x.loc[i,'sharpe_te']) else 'NA' for i in [1,2,3,4]),x.sharpe_te.mean(),'/'.join('%.1f'%x.loc[i,'mdd_te'] if pd.notna(x.loc[i,'mdd_te']) else 'NA' for i in [1,2,3,4])))

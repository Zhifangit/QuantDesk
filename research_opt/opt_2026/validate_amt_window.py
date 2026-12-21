# -*- coding: utf-8 -*-
"""补验证：S3（filter-first F1_jinji）下全市场成交额分位窗口长度 20/60/120/250/500/750 日的稳健性。
- 除 amt 分位窗口外，S3 其余过滤/情绪固定（vr2–6, pos<=.92, atr<=4.5, ret60<=26, jinji_ma5<=32.2214）。
- 每个窗口：阈值 0..100 扫；固定阈值 56；4折滚动（固定56）；看 250 是否特殊。
输出 research_opt/opt_2026/data/amt_window_validation.csv / .log
"""
import os, sys, time
import numpy as np, pandas as pd
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT=os.path.join(ROOT,'research_opt','opt_2026'); DATA=os.path.join(OUT,'data')
sys.path.insert(0, os.path.join(ROOT,'research_opt','validate_2021')); import fullchain_grid as fg
fg.init_worker(os.path.join(ROOT,'research_opt','validate_2021','fullchain_base_prepared.pkl')); G=fg._G
emo=pd.read_csv(os.path.join(DATA,'emo_features_2021_2026.csv')); emo['date']=emo['date'].astype(str).str[:10]
# need full history beyond 2021 for long windows: read emo_daily from DB
import sqlite3
con=sqlite3.connect('file:C:/QuantDesk/data/quant.db?mode=ro',uri=True)
e=pd.read_sql_query("select date,amt,jinji from emo_daily where amt is not null order by date",con); con.close()
e['date']=e['date'].astype(str).str[:10]; e['amt']=pd.to_numeric(e['amt'],errors='coerce')
e['jinji_ma5']=pd.to_numeric(e['jinji'],errors='coerce').rolling(5,min_periods=3).mean()
for w in [20,60,120,250,500,750]:
    minp = 20 if w==20 else min(60,w)
    e[f'amt_pct_{w}']=e['amt'].rolling(w,min_periods=minp).apply(lambda x: 100.0*(x<=x.iloc[-1]).mean(),raw=False)
e=e.set_index('date')
vr=G['vol_ratio']; pos=G['pos_in_60d']; atr=G['atr_pct']; ret=G['ret60']; vb=G['verdict_buy']; bi=G['bi']; ex=G['exit']; SIG=G['sig_date']; DATES=np.asarray(G['dates'])
base=((vr>=2.0)&(vr<=6.0)&(pos<=.92)&np.isfinite(ret)&(ret<=26)&(atr<=4.5)&vb)
jmap=e['jinji_ma5'].reindex(SIG).values.astype(float); base &= np.isfinite(jmap)&(jmap<=32.2214)
si,ei=int(G['si']),int(G['ei'])
def ev_for(amtser,thr):
    vals=amtser.reindex(SIG).values.astype(float); ok0=np.isfinite(vals)
    m=base&ok0&(vals>=thr); idx=np.flatnonzero(m)
    if len(idx)==0: return None
    d=bi[idx]; s=idx[np.r_[True,d[1:]!=d[:-1]]]
    s=s[(bi[s]>=si)&(ex[s]<=ei)]
    if len(s)<5: return None
    old=G['si'],G['ei']; G['si']=si; G['ei']=ei
    try: return fg._eval_sel(s)
    finally: G['si'],G['ei']=old
rows=[]; t0=time.time()
for w in [20,60,120,250,500,750]:
    ser=e[f'amt_pct_{w}']; vals=ser.reindex(SIG).values.astype(float)
    print('\nWINDOW',w,'coverage',int(np.isfinite(vals).sum()),'2021-26 range',round(float(np.nanmin(vals)),1),round(float(np.nanmax(vals)),1),flush=True)
    for thr in range(0,101,2):
        x=ev_for(ser,thr)
        if x is None: continue
        rows.append(dict(window=w,threshold=thr,n=x[0],win=x[1],mean=x[2],pf=x[3],t=x[4],taken=x[5],final=x[6],cagr=x[7],mdd=x[8],sharpe=x[9],calmar=x[10]))
    x=ev_for(ser,56); print(' fixed56',('n%d cagr%.2f mdd%.2f sharpe%.2f calmar%.2f'%(x[0],x[7],x[8],x[9],x[10])) if x else None,flush=True)
    # rolling fixed threshold 56 (window unchanged)
    ts=[]
    for a,b in [('2023-01-01','2023-12-31'),('2024-01-01','2024-12-31'),('2025-01-01','2025-12-31'),('2026-01-01','2026-12-18')]:
        lo=next(i for i,d in enumerate(DATES) if d>=a); hi=max(i for i,d in enumerate(DATES) if d<=b)
        mm=base&np.isfinite(vals)&(vals>=56); idx=np.flatnonzero(mm); d=bi[idx]; s=idx[np.r_[True,d[1:]!=d[:-1]]]; s=s[(bi[s]>=lo)&(ex[s]<=hi)]
        if len(s)<5: ts.append(None); continue
        old=G['si'],G['ei']; G['si']=lo; G['ei']=hi
        try: y=fg._eval_sel(s)
        finally: G['si'],G['ei']=old
        ts.append(y)
    print(' fold test CAGR:',[round(y[7],1) if y else None for y in ts],'Sharpe:',[round(y[9],2) if y else None for y in ts],'meanCAGR',round(np.mean([y[7] for y in ts if y]),2),flush=True)
r=pd.DataFrame(rows); r.to_csv(os.path.join(DATA,'amt_window_validation.csv'),index=False,encoding='utf-8-sig')
print('\n=== summary per window (n>=100) ===')
for w in [20,60,120,250,500,750]:
    x=r[(r.window==w)&(r.n>=100)]
    if len(x)==0: print(w,'none'); continue
    b=x.sort_values('cagr',ascending=False).iloc[0]; s=x.sort_values('sharpe',ascending=False).iloc[0]; c=x.sort_values('calmar',ascending=False).iloc[0]
    print('window',w,'bestCAGR thr%g %.2f%% MDD%.1f Sh%.2f | bestSharpe thr%g %.2f%% Sh%.2f | bestCalmar thr%g %.2f%% Cal%.2f | fixed56:'%(b.threshold,b.cagr,b.mdd,b.sharpe,s.threshold,s.cagr,s.sharpe,c.threshold,c.cagr,c.calmar), end=' ')
    z=r[(r.window==w)&(r.threshold==56)]; print(('%.2f%% %.1f %.2f'%(z.iloc[0].cagr,z.iloc[0].mdd,z.iloc[0].sharpe)) if len(z) else 'NA')

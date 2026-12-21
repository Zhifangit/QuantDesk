# -*- coding: utf-8 -*-
"""F1_jinji vs 当前生产 D 的配对 moving-block bootstrap（2021–2026每日组合收益，块长20日，2000次）。
注意：F1_jinji 是研究筛选出的候选；bootstrap 只反映“固定规则下”的抽样不确定性，不消除选参偏差。
"""
import os, sys
import numpy as np, pandas as pd
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT=os.path.join(ROOT,'research_opt','opt_2026'); DATA=os.path.join(OUT,'data')
sys.path.insert(0, os.path.join(ROOT,'research_opt','validate_2021')); import fullchain_grid as fg
fg.init_worker(os.path.join(ROOT,'research_opt','validate_2021','fullchain_base_prepared.pkl')); G=fg._G
emo=pd.read_csv(os.path.join(DATA,'emo_features_2021_2026.csv')); emo['date']=emo['date'].astype(str).str[:10]
emo['jinji_ma5']=emo['jinji'].rolling(5,min_periods=3).mean(); emo=emo.set_index('date')
vr=G['vol_ratio']; pos=G['pos_in_60d']; atr=G['atr_pct']; ret=G['ret60']; amt=G['amt_pct']; vb=G['verdict_buy']; bi=G['bi']; ex=G['exit']; SIG=G['sig_date']; DATES=np.asarray(G['dates'])
# F1 filter-first
mF=(vr>=2.0)&(vr<=6.0)&(pos<=.92)&np.isfinite(ret)&(ret<=26)&(amt>=56)&vb&np.isfinite(amt)&(atr<=4.5)
dts=[d for d in emo.index if '2021-01-04'<=d<='2025-12-31']; thr=float(np.quantile(emo.loc[dts,'jinji_ma5'].dropna().values,.90)); print('jinji thr',thr)
mF &= np.isfinite(emo['jinji_ma5'].reindex(SIG).values) & (emo['jinji_ma5'].reindex(SIG).values<=thr)
idx=np.flatnonzero(mF); d=bi[idx]; selF=idx[np.r_[True,d[1:]!=d[:-1]]]
selF=selF[(bi[selF]>=int(G['si']))&(ex[selF]<=int(G['ei']))]
# D current topN-before
mD=(vr>=1.8)&(vr<=3.0)&(pos<=.9)&np.isfinite(ret)&(ret<=26)&(atr<=5.5)&(amt>=50)&vb&np.isfinite(amt)&(G['rank_all']<=15)
idx=np.flatnonzero(mD); d=bi[idx]; selD=idx[np.r_[True,d[1:]!=d[:-1]]]
selD=selD[(bi[selD]>=int(G['si']))&(ex[selD]<=int(G['ei']))]
si,ei=int(G['si']),int(G['ei']); nd=ei-si+1
def daily_ret(sel):
    r2=G['r2']; ex=G['exit']; p0=G['p0']; p1=G['p1']; p2=G['p2']; bi=G['bi']; x=G['p2'] if False else None
    eq=1.0; cash=1.0; posl=[]; ptr=0; ns=len(sel); out=[]; prev=1.0
    for j in range(si,ei+1):
        while ptr<ns and int(bi[sel[ptr]])==j:
            k=int(sel[ptr]); alloc=min(eq*0.5,cash)
            if alloc>1e-12: posl.append([int(ex[k]),alloc,k,int(bi[k])]); cash-=alloc
            ptr+=1
        mv=0.0; q=0
        while q<len(posl):
            xx,al,k,b=posl[q]
            if xx<=j: cash+=al*(p2[k]-fg.FEE/100.0); posl.pop(q)
            else:
                ratio=p0[k] if j==b else (p1[k] if j==b+1 else p2[k]); mv+=al*ratio; q+=1
        eq=cash+mv; out.append(eq/prev-1 if prev>0 else 0.0); prev=eq
    return np.asarray(out)
rf=daily_ret(selF); rd=daily_ret(selD); assert len(rf)==len(rd)
def metrics(r):
    eq=np.cumprod(1+r); cagr=eq[-1]**(252/len(r))-1 if len(r)>0 else 0; sd=r.std(ddof=1); sh=r.mean()/sd*np.sqrt(252) if sd>0 else 0; peak=np.maximum.accumulate(eq); mdd=(eq/peak-1).min(); return cagr*100,sh,mdd*100
print('actual F1_jinji',metrics(rf),'D',metrics(rd),'diff',tuple(np.array(metrics(rf))-np.array(metrics(rd))))
rng=np.random.default_rng(20261221); n=len(rf); block=20; nb=int(np.ceil(n/block)); reps=2000
diffs=[]; fs=[]; ds=[]; fcs=[]; dcs=[]
for _ in range(reps):
    starts=rng.integers(0,n,size=nb); idxs=np.concatenate([np.arange(s,s+block) for s in starts])[:n] % n
    a=metrics(rf[idxs]); b=metrics(rd[idxs]); fs.append(a); ds.append(b); diffs.append((a[0]-b[0],a[1]-b[1],a[2]-b[2])); fcs.append(a[0]); dcs.append(b[0])
for arr,nm in [(np.array(fs),'F1_jinji'),(np.array(ds),'D'),(np.array(diffs),'diff(F1-D)')]:
    print(nm,'CAGR 2.5/50/97.5:',np.percentile(arr[:,0],[2.5,50,97.5]).round(1),'Sharpe:',np.percentile(arr[:,1],[2.5,50,97.5]).round(2),'MDD:',np.percentile(arr[:,2],[2.5,50,97.5]).round(1))
print('P(diff CAGR>0)=',round(float((np.array(diffs)[:,0]>0).mean()*100),1),'P(diff Sharpe>0)=',round(float((np.array(diffs)[:,1]>0).mean()*100),1))

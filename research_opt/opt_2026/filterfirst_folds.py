# -*- coding: utf-8 -*-
"""filter-first 全票池先过滤口径的滚动前推（2021–2026）：
同 25,920 组合（vr×pos×atr×ret×amt）；每折只在 train 选参（Sharpe/Calmar/CAGR），再测下一年。
并评估固定候选 F1（amt56/vr2-6/pos.92/atr4.5/ret26）及各折表现。
"""
import os, sys, time, json
from concurrent.futures import ProcessPoolExecutor, as_completed
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'opt_2026'); DATA = os.path.join(OUT, 'data')
sys.path.insert(0, os.path.join(ROOT, 'research_opt', 'validate_2021'))
import fullchain_grid as fg
PREP = os.path.join(ROOT, 'research_opt', 'validate_2021', 'fullchain_base_prepared.pkl')
_G = {}
FOLDS = [('2021-01-01', '2022-12-31', '2023-01-01', '2023-12-31'), ('2021-01-01', '2023-12-31', '2024-01-01', '2024-12-31'),
         ('2021-01-01', '2024-12-31', '2025-01-01', '2025-12-31'), ('2021-01-01', '2025-12-31', '2026-01-01', '2026-12-18')]

def init(prep):
    fg.init_worker(prep)
import pickle

def dlo(d): return next(i for i,x in enumerate(_G['dates']) if x>=d)
def dhi(d): return max(i for i,x in enumerate(_G['dates']) if x<=d)

def worker(task):
    vr,pos,atr,ret,amt = task  # vr tuple
    G=fg._G; v=G['vol_ratio']; po=G['pos_in_60d']; a=G['atr_pct']; r=G['ret60']; am=G['amt_pct']; vb=G['verdict_buy']; bi=G['bi']; ex=G['exit']
    m=(v>=vr[0])&(v<=vr[1])&(po<=pos)&np.isfinite(r)&(r<=ret)&vb&np.isfinite(am)
    if atr>0: m &= a<=atr
    idx=np.flatnonzero(m)
    if len(idx)==0: return []
    d=bi[idx]; first=idx[np.r_[True,d[1:]!=d[:-1]]]
    sel=first[am[first]>=amt]
    rows=[]; old=(G['si'],G['ei'])
    bounds=[(next(i for i,x in enumerate(G['dates']) if x>=a1),max(i for i,x in enumerate(G['dates']) if x<=a2),next(i for i,x in enumerate(G['dates']) if x>=b1),max(i for i,x in enumerate(G['dates']) if x<=b2)) for (a1,a2,b1,b2) in FOLDS]
    for (a1,a2,b1,b2) in bounds:
        # train/test windows
        for lab,lo,hi in [('tr',a1,a2),('te',b1,b2)]:
            s=sel[(bi[sel]>=lo)&(ex[sel]<=hi)]
            if len(s)<5: ev=None
            else:
                G['si']=lo; G['ei']=hi
                try: ev=fg._eval_sel(s)
                finally: G['si'],G['ei']=old
            rows.append(ev)
    return [tuple([vr[0],vr[1],pos,atr,ret,amt] + [x for ev in rows for x in (ev or [None]*11)])]

def main():
    global BOUNDS
    with open(PREP,'rb') as f: prep=pickle.load(f)
    dates=prep['dates']; ds=[d for d in dates]
    BOUNDS=[(next(i for i,x in enumerate(dates) if x>=a1),max(i for i,x in enumerate(dates) if x<=a2),next(i for i,x in enumerate(dates) if x>=b1),max(i for i,x in enumerate(dates) if x<=b2)) for (a1,a2,b1,b2) in FOLDS]
    tasks=[(vr,pos,atr,ret,amt) for vr in fg.VRV for pos in fg.POSV for atr in fg.ATRV for ret in fg.RETV for amt in fg.AMOUNTS]
    print('[ff-folds] tasks',len(tasks),flush=True); t0=time.time(); rows=[]
    with ProcessPoolExecutor(max_workers=18, initializer=init, initargs=(PREP,)) as ex:
        futs=[ex.submit(worker,t) for t in tasks]
        for k,f in enumerate(as_completed(futs)):
            rows.extend(f.result())
            if (k+1)%2000==0: print('[ff-folds]',k+1,'/',len(tasks),'rows',len(rows),'%.1fs'%(time.time()-t0),flush=True)
    # flatten into long dataframe: each result row has 6 params + 8 windows * 11 metrics
    names=[]
    for fi,(a1,a2,b1,b2) in enumerate(FOLDS):
        for lab in ['tr','te']:
            for m in ['n','win','mean','pf','t','taken','final','cagr','mdd','sharpe','calmar']:
                names.append(f'f{fi+1}_{lab}_{m}')
    df=pd.DataFrame(rows,columns=['vr_min','vr_max','pos60_max','atr_max','ret60_max','amt_min']+names)
    df.to_pickle(os.path.join(DATA,'filterfirst_folds.pkl'))
    print('[ff-folds] saved rows',len(df),'elapsed %.1f'%(time.time()-t0),flush=True)
    # summary: for each fold, pick best by train criterion; print test metrics; fixed F1 and D
    F1=dict(vr_min=2.0,vr_max=6.0,pos60_max=.92,atr_max=4.5,ret60_max=26.0,amt_min=56.0)
    for fi,(a1,a2,b1,b2) in enumerate(FOLDS):
        pref=f'f{fi+1}_'; tr=f'{pref}tr_'; te=f'{pref}te_'
        q=df[(df[tr+'n']>=20)&(df[tr+'mdd']>=-25)].copy()
        print('\nFOLD',fi+1,a2[:4],'->',b2[:4],'train candidates',len(q),flush=True)
        for crit in ['sharpe','calmar','cagr']:
            r=q.sort_values(tr+crit,ascending=False).iloc[0]
            print(' pick',crit,'params',r[['vr_min','vr_max','pos60_max','atr_max','ret60_max','amt_min']].to_dict(),'| train n%d cagr%.1f sh%.2f | TEST n%d cagr%.1f mdd%.1f sh%.2f cal%.2f'%(r[tr+'n'],r[tr+'cagr'],r[tr+'sharpe'],r[te+'n'],r[te+'cagr'],r[te+'mdd'],r[te+'sharpe'],r[te+'calmar']),flush=True)
        z=df[(df.vr_min==F1['vr_min'])&(df.vr_max==F1['vr_max'])&(df.pos60_max==F1['pos60_max'])&(df.atr_max==F1['atr_max'])&(df.ret60_max==F1['ret60_max'])&(df.amt_min==F1['amt_min'])].iloc[0]
        print(' F1 fixed: train n%d cagr%.1f sh%.2f | TEST n%d cagr%.1f mdd%.1f sh%.2f cal%.2f'%(z[tr+'n'],z[tr+'cagr'],z[tr+'sharpe'],z[te+'n'],z[te+'cagr'],z[te+'mdd'],z[te+'sharpe'],z[te+'calmar']),flush=True)

if __name__=='__main__':
    main()

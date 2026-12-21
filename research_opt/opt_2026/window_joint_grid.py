# -*- coding: utf-8 -*-
"""S3 filter-first 下：全市场成交额分位窗口（20/60/120/250/500/750日）
× 阈值(27档) × vr区间(8) × pos60(5) × ATR(4) × ret60(9)，固定 jinji_ma5<=32.2214
= 233,280 组合全链路（全票池先过滤；按满仓优先+score取每日第1；T+2/50%×5槽/费0.127%/真实收盘）。
验证“250日窗口是否只是因为配合原参数”，以及换窗口后重调其他参数能否反超。
"""
import os, sys, time, pickle
from concurrent.futures import ProcessPoolExecutor, as_completed
import numpy as np, pandas as pd, sqlite3
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT=os.path.join(ROOT,'research_opt','opt_2026'); DATA=os.path.join(OUT,'data')
sys.path.insert(0, os.path.join(ROOT,'research_opt','validate_2021')); import fullchain_grid as fg
PREP=os.path.join(ROOT,'research_opt','validate_2021','fullchain_base_prepared.pkl')
WINDOWS=[20,60,120,250,500,750]
AMTS=[0,5,10,15,20,25,30,35,40,42,44,45,46,48,50,52,54,55,56,58,60,62,65,70,80,90,100]
_G={}
def init(prep):
    fg.init_worker(prep); G=fg._G
    con=sqlite3.connect('file:C:/QuantDesk/data/quant.db?mode=ro',uri=True)
    e=pd.read_sql_query("select date,amt,jinji from emo_daily where amt is not null order by date",con); con.close()
    e['date']=e['date'].astype(str).str[:10]; e['amt']=pd.to_numeric(e['amt'],errors='coerce'); e['jinji']=pd.to_numeric(e['jinji'],errors='coerce'); e['jinji_ma5']=e['jinji'].rolling(5,min_periods=3).mean()
    for w in WINDOWS:
        minp=20 if w==20 else min(60,w)
        e[f'p{w}']=e['amt'].rolling(w,min_periods=minp).apply(lambda x:100.0*(x<=x.iloc[-1]).mean(),raw=False)
    e=e.set_index('date')
    _G['amts']={w:e[f'p{w}'].reindex(G['sig_date']).values.astype(float) for w in WINDOWS}
    _G['jinji']=e['jinji_ma5'].reindex(G['sig_date']).values.astype(float)
    fg._G['amts']=_G['amts']; fg._G['jinji']=_G['jinji']

def worker(task):
    w,vr_a,vr_b,pos,atr,ret=task; G=fg._G; vr=G['vol_ratio']; po=G['pos_in_60d']; at=G['atr_pct']; r=G['ret60']; vb=G['verdict_buy']; bi=G['bi']; ex=G['exit']; j=G['jinji']
    m=(vr>=vr_a)&(vr<=vr_b)&(po<=pos)&np.isfinite(r)&(r<=ret)&vb&np.isfinite(j)&(j<=32.2214)
    if atr>0: m&=at<=atr
    idx=np.flatnonzero(m)
    if len(idx)==0: return []
    d=bi[idx]; first=idx[np.r_[True,d[1:]!=d[:-1]]]
    amt=G['amts'][w]; rows=[]; old=(G['si'],G['ei'])
    for a in AMTS:
        sel=first[np.isfinite(amt[first])&(amt[first]>=a)]
        if len(sel)<5: continue
        G['si']=old[0]; G['ei']=old[1]
        try: ev=fg._eval_sel(sel)
        finally: G['si'],G['ei']=old
        if ev is None: continue
        rows.append((w,a,vr_a,vr_b,pos,atr,ret,ev[0],ev[1],ev[2],ev[3],ev[4],ev[5],ev[6],ev[7],ev[8],ev[9],ev[10]))
    return rows

def main():
    init(PREP); tasks=[(w,vr[0],vr[1],pos,atr,ret) for w in WINDOWS for vr in fg.VRV for pos in fg.POSV for atr in fg.ATRV for ret in fg.RETV]
    print('[wgrid] tasks',len(tasks),'combos',len(tasks)*len(AMTS),flush=True); t0=time.time(); rows=[]
    with ProcessPoolExecutor(max_workers=18, initializer=init, initargs=(PREP,)) as ex:
        futs=[ex.submit(worker,t) for t in tasks]
        for k,f in enumerate(as_completed(futs)):
            try: rows.extend(f.result())
            except Exception as e: print('[wgrid] err',repr(e)[:100],flush=True)
            if (k+1)%500==0: print('[wgrid]',k+1,'/',len(tasks),'rows',len(rows),'%.1fs'%(time.time()-t0),flush=True)
    df=pd.DataFrame(rows,columns=['window','amt_min','vr_min','vr_max','pos60_max','atr_max','ret60_max','n','win','mean','pf','t','taken','final','cagr','mdd','sharpe','calmar'])
    df.to_pickle(os.path.join(DATA,'amt_window_joint_grid.pkl')); df.to_csv(os.path.join(DATA,'amt_window_joint_grid.csv.gz'),index=False,encoding='utf-8-sig',compression='gzip')
    print('[wgrid] saved',len(df),'elapsed %.1f'%(time.time()-t0),flush=True)
    for w in WINDOWS:
        q=df[(df.window==w)&(df.n>=100)].copy()
        print('\nWINDOW',w,'eligible',len(q))
        for col in ['cagr','sharpe','calmar']:
            r=q.sort_values(col,ascending=False).iloc[0]; print(' best',col,{k:round(float(r[k]),3) for k in ['amt_min','vr_min','vr_max','pos60_max','atr_max','ret60_max']},'n%d win%.1f cagr%.2f mdd%.2f sh%.2f cal%.2f'%(r.n,r.win,r.cagr,r.mdd,r.sharpe,r.calmar))
        # S3 params fixed at vr2-6 pos.92 atr4.5 ret26: best amt and at56
        s=df[(df.window==w)&(df.vr_min==2.0)&(df.vr_max==6.0)&(df.pos60_max==.92)&(df.atr_max==4.5)&(df.ret60_max==26)]
        if len(s):
            r=s.sort_values('cagr',ascending=False).iloc[0]; z=s[s.amt_min==56]
            print(' S3-params best amt',r.amt_min,'n%d cagr%.2f mdd%.2f sh%.2f cal%.2f'%(r.n,r.cagr,r.mdd,r.sharpe,r.calmar),'| at56:',('%.2f/%.1f/%.2f'%(z.iloc[0].cagr,z.iloc[0].mdd,z.iloc[0].sharpe) if len(z) else 'NA'))

if __name__=='__main__': main()

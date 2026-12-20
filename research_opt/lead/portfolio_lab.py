# -*- coding: utf-8 -*-
"""Lead: portfolio simulation lab (baseline replication)."""
import pandas as pd, numpy as np, sqlite3, math, sys
sys.stdout.reconfigure(encoding='utf-8')
BASE=r'C:\QuantDesk'
FEE=0.127
db=sqlite3.connect('file:C:/QuantDesk/data/quant.db?mode=ro', uri=True)
dates=[str(r[0])[:10] for r in db.execute("select distinct date from kline where (code like '60%' or code like '00%') and date>='2014-01-01' order by date")]
pos={d:i for i,d in enumerate(dates)}; ND=len(dates)

def portfolio(sub, h=3, wf=50, wl=50, slots=5, fee=FEE, start='2015-01-05', daily=False):
    tr=sub.dropna(subset=['r%d'%h,'bi']).sort_values(['bi','ord'] if 'ord' in sub.columns else ['bi']).copy()
    tr['bi']=tr.bi.astype(int)
    ev={}
    for row in tr.itertuples(index=False):
        isf=(row.level=='满仓猛干')
        ev.setdefault(int(row.bi),[]).append((isf,float(getattr(row,'r%d'%h))-fee))
    a=wf/100.0; b=wl/100.0
    cash=1.0; eqv=1.0; posl=[]; eqs=np.empty(ND+1); eqs[0]=1.0
    peak=1.0; mdd=0.0; taken=[]; exposures=[]
    for j in range(ND):
        for isf,ret in ev.get(j,()):
            if len(posl)>=slots: break
            alloc=min(eqv*(a if isf else b),cash)
            if alloc<=1e-9: continue
            posl.append((j+h,alloc,ret)); cash-=alloc; taken.append(ret)
        k=0
        while k<len(posl):
            if posl[k][0]<=j:
                cash+=posl[k][1]*(1+posl[k][2]/100.0); posl.pop(k)
            else: k+=1
        mv=sum(al*(1+ret/100.0*min(1.0,(j-(ex-h)+0.5)/h)) for ex,al,ret in posl)
        eqv=cash+mv; eqs[j+1]=eqv; exposures.append(1-cash/eqv if eqv>0 else 0)
        if eqv>peak: peak=eqv
        dd=eqv/peak-1
        if dd<mdd: mdd=dd
    si=pos[start]; eq_s=eqs[si:]; base=eq_s[0] if eq_s[0]>0 else 1.0; eq_s=eq_s/base
    rr=np.diff(eq_s)/eq_s[:-1]; n_days=len(eq_s)-1
    cagr=eq_s[-1]**(252.0/n_days)-1
    sd=rr.std(ddof=1); sharpe=rr.mean()/sd*math.sqrt(252) if sd>0 else float('nan')
    pk=1.0; mdd2=0.0
    for x in eq_s:
        pk=max(pk,x); mdd2=min(mdd2,x/pk-1)
    s=np.array(taken); w=s[s>0]; l=s[s<=0]
    out=dict(final=round(eq_s[-1]*100,1), cagr=round(cagr*100,2), mdd=round(mdd2*100,2), sharpe=round(sharpe,2),
             n=len(s), win=round((s>0).mean()*100,1) if len(s) else None,
             pl=round(w.mean()/abs(l.mean()),2) if len(l) and l.mean()!=0 else None,
             pf=round(w.sum()/abs(l.sum()),2) if len(l) and l.sum()!=0 else None,
             calmar=round(cagr/abs(mdd2),2) if mdd2<0 else None,
             avg_expo=round(float(np.mean(exposures[si:]))*100,1))
    if daily:
        return out, eq_s
    return out

if __name__=='__main__':
    t=pd.read_csv(BASE+r'\v3_long_filtered_trades.csv',dtype={'code':str}); t['ord']=range(len(t))
    r1=t[t.rk==1]
    for h in [1,2,3,4,5,6,7,10]:
        print('rank1 T+%d 50/50:'%h, portfolio(r1,h=h))
    print('all signals T+3:', portfolio(t,h=3))
    # compare equal weight 33%? generic wf/wl=33,slots=3
    for w in [33,34,25,20]:
        print('rank1 T+3 w=%d slots=5:'%w, portfolio(r1,h=3,wf=w,wl=w))
    # train/test split portfolios
    for lab,a,b in [('2015-2019','2015-01-05','2019-12-31'),('2020-2026','2020-01-01','2026-12-18')]:
        sub=r1[(r1.sig_date>=a)&(r1.sig_date<=b)]
        print(lab, portfolio(sub,h=3, daily=False))
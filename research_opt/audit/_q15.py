import pandas as pd
t=pd.read_csv(r"C:\QuantDesk\v3_trades_features.csv",dtype={"code":str})
m=(t.vr>=2)&(t.pos60<=0.9)&(t.amt_pct>=50)
f=t[m.fillna(False)]
for h in (1,3,5,10):
    s=(f["r%d"%h]-0.127).dropna(); w=s[s>0]; l=s[s<=0]
    print(h,len(s),round(100*(s>0).mean(),1),round(s.mean(),2),round(abs(w.mean()/l.mean()),2),round(w.sum()/abs(l.sum()),2))

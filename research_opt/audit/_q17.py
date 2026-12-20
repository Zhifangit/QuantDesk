import pandas as pd
t=pd.read_csv(r"C:\QuantDesk\v3_long_filtered_trades.csv",dtype={"code":str})
for h in (1,3,5):
    s=(t["r%d"%h]-0.127).dropna(); w=s[s>0]; l=s[s<=0]
    print("h",h,len(s),round(100*(s>0).mean(),1),round(s.mean(),2),round(abs(w.mean()/l.mean()),2),round(w.sum()/abs(l.sum()),2))
print("per buy_date", t.groupby("buy_date").size().describe().to_dict())
print("rank1 rows", (t.rk==1).sum())

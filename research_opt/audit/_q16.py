import pandas as pd
for f in ("v3_long_filtered_trades.csv","v3_long_all_trades_withfeat.csv"):
    d=pd.read_csv(r"C:\QuantDesk\\"+f,dtype={"code":str})
    print(f,len(d),d.sig_date.min(),d.sig_date.max(), d.keep.sum() if "keep" in d else "")
    print(d.level.value_counts().to_dict())

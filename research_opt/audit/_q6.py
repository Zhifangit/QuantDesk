# -*- coding: utf-8 -*-
import pandas as pd, os
R = r"C:\QuantDesk"
for f in ("v3_t1_t10_trades.csv", "v3_trades_features.csv", "v3_long_filtered_trades.csv", "v3_long_all_trades_withfeat.csv", "backtest_auction_2020_trades.csv", "backtest_auction_2020_trades_withbench.csv"):
    p = os.path.join(R, f)
    d = pd.read_csv(p, nrows=3)
    print("=====", f, os.path.getsize(p))
    print(list(d.columns))
    print(d.head(2).to_string()[:600])

t = pd.read_csv(os.path.join(R, "v3_t1_t10_trades.csv"), dtype={'code': str})
print("\nv3_t1_t10 rows", len(t), "dates", t.sig_date.nunique())
print(t.columns.tolist())
t['code'] = t['code'].str.zfill(6)
print(t.head(10).to_string())
print(t.describe(include='all').to_string()[:2500])

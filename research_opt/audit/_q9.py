# -*- coding: utf-8 -*-
import sys, sqlite3
sys.path.insert(0, r"C:\QuantDesk")
p = r"C:\QuantDesk\data\quant.db"
db = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
db.row_factory = sqlite3.Row
import market_temp, backtest_auction as ba, eypai
print("== live market_temp.compute ==")
mv = market_temp.compute(db)
print(mv)
print("== backtest temp history around last 10 dates ==")
bt = ba.market_temp_history(db)
for d in sorted(bt)[-8:]:
    print(d, bt[d])
print("== live mkt factor (postmarket) ==")
print(eypai.market_factor(db, mode='postmarket'))
mh = ba.mkt_history(db)
for d in sorted(mh)[-8:]:
    print('bt mkt', d, mh[d])
print("== live temp for 12-17 / 12-16 (cache key emo max only) ==")
print("cache key is emo max date, not explicit date; compute() always uses latest emo row.")
import pandas as pd
rows = db.execute("select date,red,green,zt,dt,zbr,lb,maxboard,amt from emo_daily order by date").fetchall()
df = pd.DataFrame([dict(r) for r in rows])
print(df.tail(5).to_string())

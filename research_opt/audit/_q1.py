# -*- coding: utf-8 -*-
import sqlite3
p = r"C:\QuantDesk\data\quant.db"
db = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
db.row_factory = sqlite3.Row
print("== meta ==")
for t in ("kline", "spot", "codes", "conclusions", "screen_picks", "ledger", "auction_hist",
          "sim_pos", "eps", "ext_quote", "emo_daily", "bench_daily", "eypai_daily", "task_runs"):
    try:
        n = db.execute(f"select count(*) from {t}").fetchone()[0]
        print(t, n)
    except Exception as e:
        print(t, "ERR", e)
print("kline max/min date:", db.execute("select min(date),max(date) from kline").fetchone()[:])
print("spot data_date:", [tuple(r) for r in db.execute("select data_date,count(*),max(ts) from spot group by 1")])
print("emo max:", db.execute("select max(date) from emo_daily").fetchone()[0],
      "eypai max:", db.execute("select max(date) from eypai_daily").fetchone()[0],
      "bench max:", db.execute("select max(date) from bench_daily").fetchone()[0])
print("== settings ==")
for r in db.execute("select key,value from settings order by key"):
    print(f"{r['key']}={r['value']}")

# -*- coding: utf-8 -*-
import sqlite3
p = r"C:\QuantDesk\data\quant.db"
db = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
db.row_factory = sqlite3.Row
for code in ('603868', '000088', '600888', '000063'):
    sp = db.execute("select price,pct,amount,ts from spot where code=?", (code,)).fetchone()
    kl = db.execute("select date,open,high,low,close,volume,amount,is_synthetic from kline where code=? order by date desc limit 2", (code,)).fetchall()
    print(code, 'spot', tuple(sp) if sp else None)
    for r in kl:
        print('   kline', tuple(r))
print("emo_daily tail")
for r in db.execute("select date,red,green,zt,dt,zbr,lb,maxboard,amt,if_basis from emo_daily order by date desc limit 3"):
    print(tuple(r))
print("eypai_daily tail")
for r in db.execute("select date,rate,total,veto,veto_reason from eypai_daily order by date desc limit 3"):
    print(tuple(r))
print("ext_json names/dates")
for r in db.execute("select name,max(date) d,count(*) n from ext_json group by 1"):
    print(tuple(r))

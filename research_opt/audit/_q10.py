# -*- coding: utf-8 -*-
import sqlite3
p = r"C:\QuantDesk\data\quant.db"
db = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
db.row_factory = sqlite3.Row
q = lambda s, a=(): [dict(r) for r in db.execute(s, a).fetchall()]
print("== conclusions created/updated 2026-12-20 ==")
for r in q("""select code,name,date,session,source,level,score_raw,created_at,updated_at from conclusions
              where created_at>='2026-12-20' or updated_at>='2026-12-20' order by COALESCE(updated_at,created_at),id"""):
    print(r['created_at'], r['updated_at'], r['date'], r['session'], r['source'], r['code'], r['name'], r['level'], r['score_raw'])
print("== screen_picks rowids/dates ==")
print(q("select rowid,date,count(*) n from screen_picks group by date,rowid order by rowid limit 5"))
print(q("select date,count(*) n from screen_picks group by date order by date"))

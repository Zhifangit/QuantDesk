# -*- coding: utf-8 -*-
import sqlite3
p = r"C:\QuantDesk\data\quant.db"
db = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
db.row_factory = sqlite3.Row
q = lambda s, a=(): [dict(r) for r in db.execute(s, a).fetchall()]

print("== codes ==")
for r in q("select * from codes"): print(r)

print("== conclusions by date/session/source/version ==")
for r in q("""select date,session,source,engine_version,count(*) n,
              sum(case when level in ('满仓猛干','轻仓尝试') then 1 else 0 end) buy_n,
              sum(lookahead) look_n, sum(is_synthetic) syn_n, sum(superseded) sup_n
              from conclusions group by 1,2,3,4 order by date desc,session,source"""):
    print(r)

print("== conclusions level counts (latest 3 dates) ==")
for r in q("""select date, level, count(*) n from conclusions where date>=(select max(date) from conclusions)-0
              group by 1,2 order by 1 desc,3 desc"""):
    print(r)

print("== screen_picks dates ==")
for r in q("select date,count(*) n, min(score_raw) mn, max(score_raw) mx from screen_picks group by date order by date desc"):
    print(r)

print("== latest screen_picks ==")
mx = q("select max(date) d from screen_picks")[0]['d']
for r in q("select * from screen_picks where date=? order by score_raw desc", (mx,)):
    print(r)

print("== sim_pos ==")
for r in q("select id,code,name,buy_date,buy_price,shares,cost,sell_date,sell_price,pnl,status,fee from sim_pos order by id"):
    print(r)

print("== latest conclusions for codes in watch/current ==")
for r in q("""select code,name,date,session,source,level,score_raw,score_adj,basalt_view,confidence,risk,fallback,lookahead,superseded,action
              from conclusions order by date desc, id desc limit 25"""):
    print(r)

# -*- coding: utf-8 -*-
import sqlite3
p = r"C:\QuantDesk\data\quant.db"
db = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
db.row_factory = sqlite3.Row
q = lambda s, a=(): [dict(r) for r in db.execute(s, a).fetchall()]

print("== 12-18 postmarket screen conclusions ==")
for r in q("""select code,name,date,session,source,level,score_raw,score_adj,action,superseded,created_at,updated_at,data_date
              from conclusions where date='2026-12-18' and source='screen' order by score_raw desc"""):
    print(r)

print("== screen_picks 12-17 codes ==")
print([r['code'] for r in q("select code from screen_picks where date='2026-12-17' order by score_raw desc")])

print("== 12-18 conclusions all, buy levels ==")
for r in q("""select code,name,session,source,level,score_raw,score_adj,basalt_view,confidence,risk,fallback,created_at,updated_at
              from conclusions where date='2026-12-18' and level in ('满仓猛干','轻仓尝试') order by source, score_raw desc"""):
    print(r)

print("== 12-17 conclusions screen/watchlist ==")
for r in q("""select code,name,date,session,source,level,score_raw,superseded,created_at from conclusions where date='2026-12-17' and source in ('screen','watchlist') order by source,score_raw desc"""):
    print(r)

print("== task_runs ==")
for r in q("select id,kind,started_at,finished_at,status,detail,substr(COALESCE(error,''),1,120) error from task_runs order by id desc limit 15"):
    print(r)

print("== latest conclusions per code for auction scope (codes + picks) ==")
codes = {r['code'] for r in q("select code from codes")}
codes |= {r['code'] for r in q("select code from screen_picks where date=(select max(date) from screen_picks)")}
for code in sorted(codes):
    r = q("""select code,name,date,session,source,level,score_raw,score_adj,buy_lo,buy_hi,sl,tp1,close_px,rr_now,rr_zone,lookahead,superseded
             from conclusions where code=? and COALESCE(engine_version,'v1')='v3.0'
             ORDER BY date DESC, CASE session WHEN 'postmarket' THEN 0 WHEN 'intraday' THEN 1 ELSE 2 END, COALESCE(updated_at,created_at) DESC, id DESC LIMIT 1""", (code,))
    print(code, r[0] if r else None)

print("== auction_hist / ledger ==")
print("auction_hist", q("select count(*) n from auction_hist"))
print("ledger", q("select count(*) n from ledger"))
try:
    print("auction_hist cols", [r[1] for r in db.execute("pragma table_info(auction_hist)")])
    print("ledger cols", [r[1] for r in db.execute("pragma table_info(ledger)")])
except Exception as e:
    print(e)

# -*- coding: utf-8 -*-
import sqlite3
p = r"C:\QuantDesk\data\quant.db"
db = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
db.row_factory = sqlite3.Row
q = lambda s, a=(): [dict(r) for r in db.execute(s, a).fetchall()]

print("== buy-level conclusions (all versions) by date/source ==")
for r in q("""select date,session,source,engine_version,count(*) n,
              group_concat(code||':'||level,' ') list
              from conclusions where level in ('满仓猛干','轻仓尝试')
              group by 1,2,3,4 order by date,session,source"""):
    print(r['date'], r['session'], r['source'], r['engine_version'], r['n'], r['list'][:280])

print()
print("== v3 postmarket buy-level conclusions: in picks? ==")
for r in q("""select c.date,c.code,c.name,c.source,c.level,c.score_raw,
              (select count(*) from screen_picks p where p.date=c.date and p.code=c.code) in_pick,
              (select count(*) from screen_picks p where p.code=c.code) ever_pick
              from conclusions c where c.engine_version='v3.0' and c.session='postmarket'
              and c.level in ('满仓猛干','轻仓尝试') order by c.date,c.source,c.code"""):
    print(r)

print()
print("== v3 postmarket all conclusions levels by source/date ==")
for r in q("""select date,source,level,count(*) n from conclusions where engine_version='v3.0' and session='postmarket'
              group by 1,2,3 order by date,source,level"""):
    print(r)

print()
print("== distinct screen_picks rows / any code also watchpool conclusion same date ==")
for r in q("""select p.date,p.code,p.score_raw,p.action, c.level as screen_level
              from screen_picks p left join conclusions c on c.code=p.code and c.date=p.date and c.session='postmarket' and c.source='screen' and c.engine_version='v3.0'
              order by p.date,p.score_raw desc"""):
    print(r['date'], r['code'], r['score_raw'], r['action'], 'concl_level=', r['screen_level'])

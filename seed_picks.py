# -*- coding: utf-8 -*-
import sqlite3
db = sqlite3.connect(r'C:\QuantDesk\data\quant.db'); db.row_factory = sqlite3.Row
wl = {r['code'] for r in db.execute('select code from codes')}
rows = db.execute("""
  select c.code, max(c.id) mid from conclusions c group by c.code""").fetchall()
n = 0
for r in rows:
    code = r['code']
    if code in wl: continue
    c = db.execute('select quant_score, date from conclusions where id=?', (r['mid'],)).fetchone()
    s = db.execute('select name from spot where code=?', (code,)).fetchone()
    nm = s['name'] if s else ''
    if nm:
        db.execute("INSERT OR REPLACE INTO screen_picks(date,code,name,score) VALUES(?,?,?,?)",
                   (c['date'], code, nm, c['quant_score']))
        n += 1
db.commit()
print('seeded picks:', n)
print([dict(x) for x in db.execute('select code,name from screen_picks')])
# -*- coding: utf-8 -*-
import sqlite3
db = sqlite3.connect("file:C:/QuantDesk/data/quant.db?mode=ro", uri=True); db.row_factory = sqlite3.Row
rows = [dict(r) for r in db.execute("""
  SELECT c.* FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY code ORDER BY date DESC,
     CASE session WHEN 'postmarket' THEN 0 WHEN 'intraday' THEN 1 ELSE 2 END,
     COALESCE(updated_at, created_at) DESC, id DESC) rn FROM conclusions) c
  WHERE c.rn=1 AND COALESCE(c.superseded,0)=0""")]
buy = [r for r in rows if r['level'] in ('满仓猛干', '轻仓尝试')]
print("latest_conclusions total", len(rows), "buy-level", len(buy))
for r in sorted(buy, key=lambda x: x['date']):
    print(r['date'], r['session'], r['source'], r['code'], r['name'], r['level'], r['engine_version'], 'sup', r['superseded'], 'updated', r['updated_at'])
print("buy-level with date < 2026-12-18:", sum(1 for r in buy if r['date'] < '2026-12-18'))
print("v3 buy-level latest:", [(r['date'], r['source'], r['code'], r['level']) for r in buy if r['engine_version'] == 'v3.0'])

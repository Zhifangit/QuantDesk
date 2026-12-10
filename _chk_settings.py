import sys
sys.path.insert(0, r'C:\QuantDesk')
import quantdb as qdb
db = qdb.get_conn()
r = db.execute("SELECT COUNT(*) n, SUM(CASE WHEN score_raw IS NOT NULL THEN 1 ELSE 0 END) s FROM conclusions").fetchone()
print('conclusions rows', r['n'], 'with score_raw', r['s'])
for row in db.execute("SELECT date, code, level, quant_score, score_raw, engine_version FROM conclusions ORDER BY date DESC LIMIT 8"):
    print(dict(row))
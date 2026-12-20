# -*- coding: utf-8 -*-
import pandas as pd, sqlite3
R = r"C:\QuantDesk"
t = pd.read_csv(R + r"\v3_trades_features.csv", dtype={'code': str})
# rounded threshold boundary cases (live rounds vol_ratio to 2dp; pos60 to 3dp)
vr = pd.to_numeric(t['vr'], errors='coerce'); p60 = pd.to_numeric(t['pos60'], errors='coerce')
print("vr raw in [1.995,2):", int(((vr >= 1.995) & (vr < 2)).sum()), " rounded>=2:", int((vr.round(2) >= 2).sum()), " raw>=2:", int((vr >= 2).sum()))
print("pos60 raw in (0.9,0.9005]:", int(((p60 > 0.9) & (p60 <= 0.9005)).sum()), " rounded<=0.9:", int((p60.round(3) <= 0.9).sum()), " raw<=0.9:", int((p60 <= 0.9).sum()))
# current DB: codes + latest v3 conclusions matching latest_conclusions SQL
db = sqlite3.connect("file:C:/QuantDesk/data/quant.db?mode=ro", uri=True); db.row_factory = sqlite3.Row
codes = {r[0] for r in db.execute("select code from codes")}
pk = db.execute("select max(date) from screen_picks").fetchone()[0]
picks = {r[0] for r in db.execute("select code from screen_picks where date=?", (pk,))}
print("codes", sorted(codes), "picks date", pk, sorted(picks))
latest = {r['code']: dict(r) for r in db.execute("""
  SELECT c.* FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY code ORDER BY date DESC,
     CASE session WHEN 'postmarket' THEN 0 WHEN 'intraday' THEN 1 ELSE 2 END,
     COALESCE(updated_at, created_at) DESC, id DESC) rn FROM conclusions) c
  WHERE c.rn=1 AND COALESCE(c.superseded,0)=0 AND COALESCE(c.engine_version,'v1')='v3.0'""")}
print("latest v3 by code:", {k: (v['date'], v['session'], v['source'], v['level']) for k, v in latest.items()})
hot = [c for c in sorted(codes | picks) if c in latest and (c in codes or latest[c]['level'] in ('满仓猛干', '轻仓尝试'))]
print("HOT (auction scope now):", [(c, latest[c]['date'], latest[c]['source'], latest[c]['level'], latest[c]['superseded']) for c in hot])
print("picks present in latest:", {c: (latest[c]['date'], latest[c]['level'], latest[c]['superseded']) if c in latest else None for c in sorted(picks)})
print("picks in latest with buy level:", [c for c in picks if c in latest and latest[c]['level'] in ('满仓猛干', '轻仓尝试')])

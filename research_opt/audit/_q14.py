# -*- coding: utf-8 -*-
import sys, sqlite3, json
sys.path.insert(0, r"C:\QuantDesk")
import pandas as pd
db = sqlite3.connect("file:C:/QuantDesk/data/quant.db?mode=ro", uri=True); db.row_factory = sqlite3.Row
for nm in ('sentiment', 'mainline'):
    rows = db.execute("select date, payload from ext_json where name=? order by date", (nm,)).fetchall()
    print(nm, [(r['date'], (json.loads(r['payload']).get('score100') if nm == 'sentiment' else list(json.loads(r['payload']).keys())[:6])) for r in rows])
emo = pd.read_sql_query("select date,red,green,zt,dt,zbr,lb,maxboard,amt from emo_daily order by date", db)
emo['date'] = emo['date'].astype(str).str[:10]
# replicate live compute for each date using last 260 rows up to that date, ext_json sentiment/mainline by date when available
def f(x):
    try:
        v = float(x); return v if v == v else None
    except Exception:
        return None
sent = {}
for r in db.execute("select date,payload from ext_json where name='sentiment'"):
    try: sent[r['date']] = json.loads(r['payload']).get('score100')
    except Exception: pass
main = {}
for r in db.execute("select date,payload from ext_json where name='mainline'"):
    try: main[r['date']] = (json.loads(r['payload']) or {}).get('market') or {}
    except Exception: pass
W_RED, W_ZTDT, W_MB, W_ZBR, W_AMT, W_LB, W_SENT = 20, 20, 20, 15, 15, 10, 10
def pct(vals, v):
    vs = [x for x in vals if x is not None]
    if not vs: return None
    return 100.0 * sum(1 for x in vs if x <= v) / len(vs)
for i in range(len(emo) - 8, len(emo)):
    r = emo.iloc[i]; d = r['date']; hist = emo.iloc[max(0, i - 259):i + 1].to_dict('records')  # desc? compute expects hist[0]=today but uses values only
    hd = {k: [f(h[k]) for h in hist] for k in ('red', 'green', 'zt', 'dt', 'zbr', 'lb', 'maxboard', 'amt')}
    raw = []
    red, green = f(r['red']), f(r['green'])
    if red is not None and green is not None and red + green > 0: raw.append(('red', W_RED, red / (red + green) * 100))
    zt = f(r['zt']); dt = f(r['dt'])
    if zt is not None:
        diffs = [f(h['zt']) - f(h['dt']) for h in hist if f(h['zt']) is not None and f(h['dt']) is not None]
        v = pct(diffs, zt - (dt or 0)); 
        if v is not None: raw.append(('ztdt', W_ZTDT, v))
    mb = f(r['maxboard'])
    if mb is not None:
        v = pct(hd['maxboard'], mb)
        if v is not None: raw.append(('mb', W_MB, v))
    zbr = f(r['zbr'])
    if zbr is not None:
        v = pct(hd['zbr'], zbr)
        if v is not None: raw.append(('zbr', W_ZBR, 100 - v))
    amt = f(r['amt'])
    if amt is not None:
        v = pct(hd['amt'], amt)
        if v is not None: raw.append(('amt', W_AMT, v))
    lb = f(r['lb'])
    if lb is not None:
        v = pct(hd['lb'], lb)
        if v is not None: raw.append(('lb', W_LB, v))
    s100 = f(sent.get(d))
    if s100 is not None: raw.append(('senti', W_SENT, (s100 + 100.0) / 2.0))
    tw = sum(w for _, w, _ in raw)
    score = sum(w * s for _, w, s in raw) / tw if tw else 0
    print(d, 'live-temp-replica', round(score, 1), [(n, round(s, 1)) for n, w, s in raw])

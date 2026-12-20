# -*- coding: utf-8 -*-
import sqlite3, json
p = r"C:\QuantDesk\data\quant.db"
db = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
db.row_factory = sqlite3.Row
q = lambda s, a=(): [dict(r) for r in db.execute(s, a).fetchall()]
for r in q("""select code,name,level,score_raw,score_adj,basalt_view,confidence,risk,fallback,rr_now,rr_zone,action,superseded,created_at,updated_at,features
              from conclusions where date='2026-12-18' and session='postmarket' and source='screen' order by score_raw desc"""):
    try:
        f = json.loads(r['features'] or '{}')
    except Exception:
        f = {}
    print(r['code'], r['name'], 'lvl=', r['level'], 'raw=', r['score_raw'], 'adj=', r['score_adj'],
          'view=', r['basalt_view'], 'conf=', r['confidence'], 'risk=', r['risk'], 'fb=', r['fallback'],
          'rrN=', r['rr_now'], 'rrZ=', r['rr_zone'], 'act=', r['action'], 'sup=', r['superseded'],
          'atr=', f.get('atr_pct'), 'pos60=', f.get('pos_in_60d'), 'vr=', f.get('vol_ratio'),
          'band=', f.get('conf_band'), 'over=', r['overheat'] if 'overheat' in r.keys() else None)
print()
print("cols", [x[1] for x in db.execute("pragma table_info(conclusions)")])

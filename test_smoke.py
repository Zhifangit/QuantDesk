# -*- coding: utf-8 -*-
import sys
sys.path.insert(0, r'C:\QuantDesk')
import quantdb as qdb, datalayer, engine, basalt_brain

db = qdb.conn()
n, last = datalayer.sync_code(db, '603893', 'stock')
print(f'603893 同步: +{n} 最新 {last}')
kl = qdb.get_kline(db, '603893', 150)
f = engine.compute_features(kl)
print(f"score={f['score']} detail={f['score_detail']}")
print(f"zones={f['zones']} close={f['close']}")
bj = basalt_brain.analyze('603893', '瑞芯微', f, kl)
print('basalt:', bj)
print('level:', engine.final_level(f['score'], bj['view'], bj['confidence'], bj['risk'], False))
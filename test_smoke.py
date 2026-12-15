# -*- coding: utf-8 -*-
"""最小冒烟：真实库同步一只票 → 特征/评分 → basalt 定性 → 终评档位。
注意：只读/写本地项目目录下的 data/quant.db，不触碰 C:\\QuantDesk。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import quantdb as qdb, datalayer, engine, basalt_brain, market_temp

db = qdb.conn()
n, last = datalayer.sync_code(db, '603893', 'stock')
print(f'603893 同步: +{n} 最新 {last}')
kl = qdb.get_kline(db, '603893', 150)
f = engine.compute_features(kl)
# v4.1：regime 必须在 basalt/公式兜底之前注入（与 app.score_and_level 同顺序）
mt = market_temp.compute(db)
f['market_temp'] = mt.get('score'); f['zbr'] = mt.get('zbr')
f['regime_temp_min'] = qdb.get_number(db, 'regime_temp_min', engine.REGIME_TEMP_MIN)
f['regime_zbr_min'] = qdb.get_number(db, 'regime_zbr_min', engine.REGIME_ZBR_MIN)
print(f"engine={engine.VERSION} score={f['score']} detail={f['score_detail']}")
print(f"resonance={engine.resonance(f)}")
print(f"zones={f['zones']} close={f['close']}")
bj = basalt_brain.analyze('603893', '瑞芯微', f, kl)
print('basalt:', bj)
print('level:', engine.final_level(f['score_raw'], bj['view'], bj['confidence'],
                                  bj['risk'], False,
                                  band_hi=(f.get('conf_band') or (0, 100))[1],
                                  temp=f['market_temp'], zbr=f['zbr'],
                                  regime_temp_min=f['regime_temp_min'],
                                  regime_zbr_min=f['regime_zbr_min']))

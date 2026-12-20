# -*- coding: utf-8 -*-
"""基准指标：现有三道过滤 + 只做每日 rank1 / 全部信号。输出 baseline_results.json。"""
import json
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eval_lib import *

t = load()
print(t.shape, int(t.base.sum()), int((t.base & (t.rk_base == 1)).sum()))
b1 = t[t.base & (t.rk_base == 1)]
ba = t[t.base]
out = {}
t0 = time.time()
for name, sub in [('base_rk1', b1), ('base_all', ba)]:
    rec = {'stats': {}, 'portfolio': {}, 'yoy': {}}
    print(name)
    for p in ['full', '2015_2019', '2020_2026', 'train_2015_2021', 'oos_2022_2026',
              'train_2015_2020', 'oos_2021_2026', '2024_2026']:
        m = in_period(sub, p)
        rec['stats'][p] = {'net_r3': trade_stats(sub.loc[m, 'net_r3']),
                           'net_r2': trade_stats(sub.loc[m, 'net_r2']),
                           'gross_r3': trade_stats(sub.loc[m, 'r3'])}
        print(' ', p, rec['stats'][p]['net_r3'])
    for p in ['full', 'train_2015_2021', 'oos_2022_2026', '2015_2019', '2020_2026', '2024_2026']:
        s, e = PERIODS[p]
        e = min(e, '2026-12-18')
        rec['portfolio'][p] = portfolio(sub, s, e)
        print('  port', p, rec['portfolio'][p])
    rec['yoy'] = yoy(sub).to_dict('records')
    out[name] = rec
with open(os.path.join(HERE, 'baseline_results.json'), 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print('time', time.time() - t0)

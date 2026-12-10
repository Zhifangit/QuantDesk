# -*- coding: utf-8 -*-
"""v2 离线自检：迁移 + 引擎重算 + 新旧策略对比（只跑暂存库）"""
import io
import json
import os
import sys

STAGE = r'C:\Users\NEO\Documents\deepseek-harness\default-workspace\QuantDesk_work'
sys.path.insert(0, STAGE)
os.chdir(STAGE)

import engine
import quantdb as qdb

print('=== 1) 迁移检查 ===')
db = qdb.get_conn()
for t in ('conclusions', 'ledger', 'kline', 'screen_picks', 'settings', 'task_runs', 'data_quality'):
    try:
        n = db.execute(f'SELECT COUNT(*) n FROM "{t}"').fetchone()['n']
        print(f'  {t:14s} {n:>8,}')
    except Exception as e:
        print(f'  {t:14s} ERR {e}')
print('  conclusions 列:', len([r for r in db.execute('PRAGMA table_info(conclusions)')]))
print('  ledger 列:', [r[1] for r in db.execute('PRAGMA table_info(ledger)')])
print('  journal_mode:', db.execute('PRAGMA journal_mode').fetchone()[0])
print('  ux_concl 存在:', bool(db.execute(
    "SELECT 1 FROM sqlite_master WHERE type='index' AND name='ux_concl'").fetchone()))
print('  前视样本(旧台账):', db.execute("SELECT COUNT(*) FROM ledger WHERE lookahead=1").fetchone()[0])
print('  结论重复残留:', db.execute(
    'SELECT COUNT(*) FROM (SELECT code,date,session,source,COUNT(*) c FROM conclusions '
    'GROUP BY 1,2,3,4 HAVING c>1)').fetchone()[0])
print('  设置项:', {k: qdb.get_setting(db, k) for k in ('thr_full_rr', 'thr_light_rr', 'ledger_fee_pct')})

print('\n=== 2) 引擎在新旧口径下的价位/赔率 ===')
codes = [r['code'] for r in db.execute('SELECT DISTINCT code FROM conclusions LIMIT 6')]
for code in codes:
    kl = qdb.get_kline(db, code, 400)
    f = engine.compute_features(kl)
    if not f:
        print(f'  {code}: 历史不足'); continue
    z = f['zones']
    print(f"  {code} close={f['close']:.2f} 原始分={f['score_raw']:.1f} "
          f"买{z['buy_lo']:.2f}~{z['buy_hi']:.2f} 盈{z['tp1']:.2f}(+{z['target_pct']:.1f}%) "
          f"损{z['sl']:.2f}(-{z['risk_pct']:.1f}%) 赔率现价{z['rr_now']:.2f}/回踩{z['rr_zone']:.2f} "
          f"→ {z['action']}")

print('\n=== 3) 全库重算：新旧四色分布对比（用旧结论的 LLM 观点/信心/风险做输入）===')
rows = [dict(r) for r in db.execute(
    'SELECT * FROM conclusions ORDER BY id DESC LIMIT 300')]
old_cnt, new_cnt = {}, {}
for r in rows:
    old_cnt[r['level']] = old_cnt.get(r['level'], 0) + 1
    kl = qdb.get_kline(db, r['code'], 400)
    f = engine.compute_features(kl)
    if not f:
        continue
    z = f['zones']
    lv = engine.final_level(f['score_raw'], r['basalt_view'], r['confidence'], r['risk'], False,
                            thr_full_score=80, thr_full_conf=70, thr_light_score=60,
                            rr_now=z['rr_now'], rr_zone=z['rr_zone'], mkt_adj=0)
    new_cnt[lv] = new_cnt.get(lv, 0) + 1
print('  v1 分布:', {k: v for k, v in sorted(old_cnt.items(), key=lambda x: -x[1])})
print('  v2 分布:', {k: v for k, v in sorted(new_cnt.items(), key=lambda x: -x[1])})

print('\n=== 4) 全库赔率/风险预算校验 ===')
rrs, risks, tgts = [], [], []
for r in db.execute('SELECT DISTINCT code FROM conclusions'):
    f = engine.compute_features(qdb.get_kline(db, r['code'], 400))
    if not f:
        continue
    z = f['zones']
    rrs.append(z['rr_now']); risks.append(z['risk_pct']); tgts.append(z['target_pct'])
import statistics as st
rrs.sort(); risks.sort(); tgts.sort()
med = lambda xs: round(st.median(xs), 2)
print(f'  赔率(现价) 中位={med(rrs)} 最小={rrs[0]} 最大={rrs[-1]}  <1 占比={100*sum(1 for x in rrs if x<1)//len(rrs)}%')
print(f'  风险预算 中位=-{med(risks)}% 最大=-{max(risks)}% 最小=-{min(risks)}%')
print(f'  止盈空间 中位=+{med(tgts)}% 最小=+{min(tgts)}% 最大=+{max(tgts)}%')
print(f'  样本 {len(rrs)} 只')
db.close()
print('\n自检完成')

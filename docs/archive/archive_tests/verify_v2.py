# -*- coding: utf-8 -*-
"""v2 首跑结果核对（暂存库）"""
import os
import sys

STAGE = r'C:\Users\NEO\Documents\deepseek-harness\default-workspace\QuantDesk_work'
sys.path.insert(0, STAGE)
os.chdir(STAGE)
import quantdb as qdb
import ledger

db = qdb.get_conn()
q = lambda s, p=(): [dict(x) for x in db.execute(s, p)]

print('=== 结论总览 ===')
print('  总行数:', q('SELECT COUNT(*) n FROM conclusions')[0]['n'])
print('  按 engine_version:', q('SELECT engine_version v, COUNT(*) n FROM conclusions GROUP BY v'))
print('  按 data_date:', q('SELECT data_date d, COUNT(*) n FROM conclusions GROUP BY d'))
print('\n  v2 本次跑批的四色:',
      q("SELECT level, COUNT(*) n FROM conclusions WHERE engine_version='v2.0' GROUP BY level"))
print('\n  v2 结论明细:')
for r in q("SELECT code,date,level,action,score_raw,score_adj,rr_now,rr_zone,buy_lo,buy_hi,tp1,sl,"
           "close_px,basalt_view,confidence,risk,lookahead FROM conclusions "
           "WHERE engine_version='v2.0' ORDER BY score_adj DESC"):
    print(f"  {r['code']} {r['level']:4s} {r['action']:10s} raw={r['score_raw']:5.1f} adj={r['score_adj']:5.1f} "
          f"rr={r['rr_now']:4.2f}/{r['rr_zone']:5.2f} 买{r['buy_lo']:.2f}~{r['buy_hi']:.2f} "
          f"盈{r['tp1']:.2f} 损{r['sl']:.2f} {r['basalt_view']}/{r['confidence']:.0f} risk{r['risk']:.2f} "
          f"look={r['lookahead']}")

print('\n=== 幂等性验证（同 key 连写两次）===')
before = q('SELECT COUNT(*) n FROM conclusions')[0]['n']
for _ in range(2):
    qdb.save_conclusion(db, code='603893', date='2026-12-08', session='postmarket',
                        source='watchlist', level='观望', quant_score=1.0, basalt_view='中性',
                        confidence=50, risk=0.5, buy_lo=1, buy_hi=2, tp1=3, tp2=4, sl=0.5,
                        close_px=1, rationale='幂等测试', features='{}', engine_version='v2.0')
after = q('SELECT COUNT(*) n FROM conclusions')[0]['n']
print(f'  写入前 {before} 行 → 写入后 {after} 行（应相等）')
print('  该 key 行数:', q("SELECT COUNT(*) n FROM conclusions WHERE code='603893' AND date='2026-12-08' "
                      "AND session='postmarket' AND source='watchlist'")[0]['n'])

print('\n=== 台账 ===')
print('  总行数:', q('SELECT COUNT(*) n FROM ledger')[0]['n'],
      ' 前视:', q('SELECT COUNT(*) n FROM ledger WHERE lookahead=1')[0]['n'],
      ' 干净:', q('SELECT COUNT(*) n FROM ledger WHERE lookahead=0')[0]['n'])
st = ledger.stats(db)
print('  stats.t1:', st['t1'])
print('  stats.t5:', st['t5'])
print('  clean 样本可核对性: check_day 返回', ledger.check_day(db))

print('\n=== 数据质量 ===')
print('  task_runs:', q('SELECT id,kind,status,started_at,finished_at,detail FROM task_runs')[-3:])
print('  data_quality 最近:', q("SELECT level,title FROM data_quality WHERE date=(SELECT MAX(date) FROM data_quality)"))
db.close()

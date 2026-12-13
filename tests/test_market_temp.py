# -*- coding: utf-8 -*-
"""市场温度计 + 满仓闸门回归测试

覆盖：market_temp.compute 分档（热/冷/缺数据/ext 补充顶替）、进程内缓存、
engine.full_gates temp 闸门、engine.apply_temp_cap。全部 sqlite 内存库 + fixture，不联网。
跑法：python -X utf8 tests/test_market_temp.py 或 pytest tests/test_market_temp.py -q
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import engine
import market_temp
import quantdb as qdb


def _mem_db():
    """内存库 + 完整 schema（不碰 data/quant.db）"""
    market_temp.invalidate()
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    c.executescript(qdb.SCHEMA)
    return c


def _emo_rows(n=30, hot=True):
    """构造 n 行 emo_daily fixture：hot=True 时数值逐日走高（最新最热）"""
    rows = []
    for i in range(n):
        k = i if hot else (n - 1 - i)          # 第 i 行的热度
        rows.append((f'2026-{1 + i // 28:02d}-{1 + i % 28:02d}',
                     1000 + k * 50, 2000 - k * 30,      # red, green
                     20 + k, 5,                          # zt, dt
                     50 - k,                            # zbr（热→低）
                     5 + k,                             # lb
                     3 + k // 10,                       # maxboard
                     5000.0 + k * 100))                 # amt
    return rows


def _insert_emo(db, rows):
    db.executemany(
        'INSERT OR REPLACE INTO emo_daily(date,red,green,zt,dt,zbr,lb,maxboard,amt) '
        'VALUES(?,?,?,?,?,?,?,?,?)', rows)
    db.commit()


def _insert_ext(db, name, payload, date='2026-12-10'):
    db.execute('INSERT OR REPLACE INTO ext_json(name,date,payload,updated) '
               'VALUES(?,?,?,?)', (name, date, json.dumps(payload, ensure_ascii=False), ''))
    db.commit()


# ---------- compute：热市 → 强 ----------
def test_compute_hot():
    db = _mem_db()
    try:
        _insert_emo(db, _emo_rows(30, hot=True))
        r = market_temp.compute(db)
        assert {'score', 'level', 'parts', 'advice'} <= set(r)
        assert 'data_date' in r and 'note' in r
        assert 0 <= r['score'] <= 100
        assert r['level'] == '强' and r['advice'] == '可正常/警惕追高'
        names = [p[0] for p in r['parts']]
        assert '涨跌家数比' in names and '成交额' in names and '连板高度' in names
        assert abs(sum(c for _, c in r['parts']) - r['score']) < 0.5   # 贡献和≈总分
    finally:
        db.close()


# ---------- compute：冷市 → 冰点/偏弱 ----------
def test_compute_cold():
    db = _mem_db()
    try:
        _insert_emo(db, _emo_rows(30, hot=False))
        r = market_temp.compute(db)
        assert r['score'] < 30 and r['level'] == '冰点'
        assert r['advice'] == '禁止新开仓'
    finally:
        db.close()


# ---------- compute：缺数据不抛异常 ----------
def test_compute_empty():
    db = _mem_db()
    try:
        r = market_temp.compute(db)
        assert r['score'] == 0.0 and r['level'] == '冰点'
        assert r['parts'] == [] and r['advice'] == '禁止新开仓'
    finally:
        db.close()


# ---------- compute：ext_json 补充顶替 + 归一 ----------
def test_compute_ext_supplement():
    db = _mem_db()
    try:
        rows = _emo_rows(30, hot=True)
        # 最新一行 maxboard/lb 置 NULL，由 mainline 顶替；红绿/zt/dt/amt 保留
        rows[-1] = (rows[-1][0], rows[-1][1], rows[-1][2], rows[-1][3], rows[-1][4],
                    rows[-1][5], None, None, rows[-1][8])
        _insert_emo(db, rows)
        _insert_ext(db, 'mainline', {'date': '2026-12-10',
                                     'market': {'zt_count': 99, 'lianban': 30, 'max_h': 9}})
        _insert_ext(db, 'sentiment', {'day': '2026-12-10', 'score100': 80})
        r = market_temp.compute(db)
        names = [p[0] for p in r['parts']]
        assert '连板高度' in names and '连板家数' in names   # mainline 顶替成功
        assert '散户情绪' in names                            # sentiment 补充项
        assert r['level'] == '强'
    finally:
        db.close()


# ---------- 进程内缓存：key=最后日期 ----------
def test_compute_cache():
    db = _mem_db()
    try:
        _insert_emo(db, _emo_rows(10, hot=True))
        r1 = market_temp.compute(db)
        assert market_temp._CACHE['key'] == '2026-01-10'      # 最后日期为 key
        # 同 key 再算 → 命中缓存（即使库里加了旧日期的行）
        _insert_emo(db, [('2026-01-01', 1, 9999, 0, 0, 99, 0, 0, 1.0)])
        r2 = market_temp.compute(db)
        assert r2 == r1
        # 新日期 → key 变化，重算
        _insert_emo(db, [('2026-02-01', 4000, 500, 90, 1, 5, 25, 8, 9000.0)])
        r3 = market_temp.compute(db)
        assert r3['score'] != r1['score'] or r3['level'] != r1['level']
    finally:
        db.close()


# ---------- full_gates temp 闸门 ----------
def _gate_f():
    return dict(score_raw=90.0, conf_band=[85, 100], mkt_adj=0.0,
                rsi6=50.0, pos_in_60d=0.5, chg20=5.0)


def test_full_gates_temp():
    f = _gate_f()
    assert engine.full_gates(f) is True            # temp=None 不拦（原行为）
    assert engine.full_gates(f, temp=50) is True   # 边界 50 放行
    assert engine.full_gates(f, temp=49.9) is False
    assert engine.full_gates(f, temp=30) is False
    assert engine.full_gates(f, temp=0) is False
    # temp 闸门优先级：分数不够时 temp=None 也 False（原逻辑不变）
    f2 = _gate_f(); f2['score_raw'] = 50.0
    assert engine.full_gates(f2) is False


# ---------- apply_temp_cap ----------
def test_apply_temp_cap():
    assert engine.apply_temp_cap('满仓猛干', 20) == '观望'
    assert engine.apply_temp_cap('轻仓尝试', 20) == '观望'
    assert engine.apply_temp_cap('满仓猛干', 40) == '轻仓尝试'
    assert engine.apply_temp_cap('轻仓尝试', 40) == '轻仓尝试'   # 轻仓不被降
    assert engine.apply_temp_cap('满仓猛干', 30) == '轻仓尝试'   # 边界 30
    assert engine.apply_temp_cap('满仓猛干', 50) == '满仓猛干'   # 边界 50
    assert engine.apply_temp_cap('满仓猛干', 80) == '满仓猛干'
    assert engine.apply_temp_cap('观望', 10) == '观望'
    assert engine.apply_temp_cap('立即止损', 10) == '立即止损'
    assert engine.apply_temp_cap('满仓猛干', None) == '满仓猛干'  # 无温度计不封顶




# ---------- 盘中口径：情绪数据只到收盘，昨日冰点不封禁买 ----------
def test_apply_temp_cap_intraday():
    # 盘中只做「不给满仓」，不拿昨日冰点禁今天新开仓
    assert engine.apply_temp_cap('满仓猛干', 20, intraday=True) == '轻仓尝试'
    assert engine.apply_temp_cap('轻仓尝试', 20, intraday=True) == '轻仓尝试'
    assert engine.apply_temp_cap('满仓猛干', 45, intraday=True) == '轻仓尝试'
    assert engine.apply_temp_cap('满仓猛干', 50, intraday=True) == '满仓猛干'
    assert engine.apply_temp_cap('满仓猛干', 20) == '观望'      # 收盘口径仍禁买


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_')]
    for fn in fns:
        fn()
        print('ok', fn.__name__)
    print(f'{len(fns)} cases passed')
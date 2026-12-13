# -*- coding: utf-8 -*-
"""analysis.py 单元测试（纯函数 + 内存 SQLite 集成，不联网、不碰生产库）

跑法：python C:\\QuantDesk\\tests\\test_analysis.py
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analysis as A


def approx(a, b, tol=1e-6):
    return abs(a - b) <= tol


def test_spearman_basic():
    xs = [1, 2, 3, 4, 5]
    assert approx(A.spearman(xs, xs), 1.0)
    assert approx(A.spearman(xs, xs[::-1]), -1.0)
    # 无方差 → None
    assert A.spearman([1, 1, 1, 1], [1, 2, 3, 4]) is None
    # 样本太少 → None
    assert A.spearman([1, 2], [2, 1]) is None


def test_spearman_ties():
    # 并列取平均秩：xs 与 ys 完全同步变化
    xs = [1, 1, 2, 2, 3]
    ys = [10, 10, 20, 20, 30]
    assert approx(A.spearman(xs, ys), 1.0, 1e-9)


def test_daily_ic_grouping():
    rows = []
    # day1：8 只，评分与收益完全正相关 → ic=1
    for i in range(8):
        rows.append(dict(chk_date='2026-12-01', score=i, ret=i * 0.5))
    # day2：完全负相关 → ic=-1
    for i in range(8):
        rows.append(dict(chk_date='2026-12-02', score=i, ret=-i * 0.5))
    # day3：只有 3 只，低于 min_n=5 → 跳过
    for i in range(3):
        rows.append(dict(chk_date='2026-12-03', score=i, ret=i))
    series = A.daily_ic(rows, 'score', ret='ret')
    assert len(series) == 2, series
    assert approx(series[0]['ic'], 1.0) and approx(series[1]['ic'], -1.0)
    s = A.summarize_ic(series)
    assert s['n_days'] == 2
    assert approx(s['mean'], 0.0, 1e-9)
    assert s['pos_ratio'] == 50.0


def test_summarize_empty():
    s = A.summarize_ic([])
    assert s['n_days'] == 0 and s['mean'] is None and s['icir'] is None


def test_equity_and_drawdown():
    # 3 天等权收益：+2%、-5%、+1% → 净值 100→102→96.9→97.869，最大回撤 -5%
    rows = [
        dict(chk_date='2026-12-01', ret_pct=2.0),
        dict(chk_date='2026-12-02', ret_pct=-5.0),
        dict(chk_date='2026-12-03', ret_pct=1.0),
    ]
    curve, mdd = A.equity_and_drawdown(rows)
    assert len(curve) == 3
    assert approx(curve[0]['equity'], 102.0, 0.01)
    assert approx(curve[1]['equity'], 96.9, 0.01)
    assert approx(curve[2]['equity'], 97.87, 0.01)
    assert approx(mdd, -5.0, 0.01)
    # 同一天多只 → 等权平均
    rows2 = [dict(chk_date='d1', ret_pct=10.0), dict(chk_date='d1', ret_pct=0.0)]
    assert approx(A.equity_and_drawdown(rows2)[0][0]['ret'], 5.0)


def _mem_db(n_days=12, n_codes=8):
    """内存库：12 天 × 8 只，评分与次日收益由弱到强正相关"""
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    c.executescript('''
    CREATE TABLE ledger(id INTEGER PRIMARY KEY, code TEXT, sig_date TEXT, chk_date TEXT,
      horizon TEXT, level TEXT, buy_hit INT, tp1_hit INT, sl_hit INT, ret_pct REAL,
      entry_px REAL, fee_pct REAL, note TEXT, gap_pct REAL, lookahead INT DEFAULT 0,
      score_raw REAL);
    CREATE TABLE conclusions(id INTEGER PRIMARY KEY, code TEXT, date TEXT, session TEXT,
      source TEXT,
      score_raw REAL, score_adj REAL, mkt_adj REAL, ind_adj REAL, rs_adj REAL,
      confidence REAL, risk REAL, features TEXT, engine_version TEXT);
    ''')
    import random
    random.seed(7)
    cid = 1
    level_cycle = ['满仓猛干', '轻仓尝试', '轻仓尝试', '观望', '满仓猛干',
                   '轻仓尝试', '观望', '轻仓尝试']
    for d in range(n_days):
        chk = f'2026-12-{d + 1:02d}'
        for i in range(n_codes):
            code = f'60000{i}'
            score = 40 + i * 6 + d * 0.5                       # 分数按标的递增
            ret = (score - 65) * 0.12 + (random.random() - 0.5)  # 弱正相关 + 噪声
            feats = json.dumps({'score_detail': {
                'trend': 8 if i < 4 else 18, 'momentum': 12 + i % 3 * 4,
                'volume': 4 + i * 2, 'position': 10 + i}})
            c.execute('INSERT INTO conclusions(id,code,date,session,score_raw,score_adj,'
                      'mkt_adj,ind_adj,rs_adj,confidence,risk,features,engine_version) '
                      'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      (cid, code, chk, 'postmarket', score, score + 2, 3.0, 0.0, 3.0,
                       70, 0.4, feats, __import__('engine').VERSION))
            c.execute('INSERT INTO ledger(code,sig_date,chk_date,horizon,level,buy_hit,'
                      'tp1_hit,sl_hit,ret_pct,fee_pct,lookahead) '
                      "VALUES(?,?,?,?,?,?,?,?,?,?,0)",
                      (code, chk, chk, 'T1', level_cycle[i], 1, 1 if ret > 1 else 0,
                       0, round(ret, 2), 0.12))
            cid += 1
    c.commit()
    return c


def test_build_report_ok():
    db = _mem_db()
    rep = A.build_report(db)
    assert rep['status'] == 'ok', rep
    assert rep['samples'] == 96 and rep['days'] == 12
    assert rep['score_ic']['n_days'] == 12
    assert rep['score_ic']['mean'] is not None
    assert rep['score_ic']['mean'] > 0.3, rep['score_ic']
    assert set(rep['dims'].keys()) == set(A.DIM_KEYS)
    assert len(rep['tiers']) >= 2
    assert rep['ev']['per_trade'] is not None
    assert rep['ev']['max_dd'] is not None
    assert len(rep['curve']) == 12
    assert rep['advice'], '应给出可读建议'


def test_build_report_insufficient():
    db = _mem_db(n_days=3, n_codes=4)      # 12 笔、3 天
    rep = A.build_report(db)
    assert rep['status'] == 'insufficient'
    assert rep['need']['samples'] == A.MIN_SAMPLES
    assert '还需要' in rep['note']


def test_build_report_empty():
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    c.executescript('''
    CREATE TABLE ledger(code TEXT, sig_date TEXT, chk_date TEXT, horizon TEXT, level TEXT,
      buy_hit INT, tp1_hit INT, sl_hit INT, ret_pct REAL, entry_px REAL, fee_pct REAL,
      note TEXT, gap_pct REAL, lookahead INT, score_raw REAL);
    CREATE TABLE conclusions(id INTEGER PRIMARY KEY, code TEXT, date TEXT, session TEXT,
      source TEXT,
      score_raw REAL, score_adj REAL, mkt_adj REAL, ind_adj REAL, rs_adj REAL,
      confidence REAL, risk REAL, features TEXT, engine_version TEXT);
    ''')
    rep = A.build_report(c)
    assert rep['status'] == 'insufficient'
    assert rep['samples'] == 0


if __name__ == '__main__':
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('PASS', name)
    print(f'\n{n} 个用例全部通过')

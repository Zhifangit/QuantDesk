# -*- coding: utf-8 -*-
"""任务 C 回归测试：ind_factor 主线加成 + risk_tags 各标签（内存库 + fixture，不联网）

跑法：python -X utf8 tests/test_risk_tags.py 或 pytest tests/test_risk_tags.py -q
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gelhon
import quantdb as qdb
import risk_tags


def _mem_db():
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    c.executescript(qdb.SCHEMA)
    return c


def _put_ext(db, name, payload, date='2026-12-10'):
    db.execute('INSERT OR REPLACE INTO ext_json(name,date,payload,updated) VALUES(?,?,?,?)',
               (name, date, json.dumps(payload, ensure_ascii=False), '2026-12-11T00:00:00'))


def _reset_ind_cache():
    gelhon._IND_CACHE.update({'key': None, 'rows': None, 'pcts': None})


# ---------- ind_factor 主线加成 ----------
def test_ind_factor_mainline_S_bonus():
    db = _mem_db()
    try:
        db.execute("INSERT INTO ind_member(code,name,board) VALUES('000001','平安银行','半导体')")
        # 20 个板块，半导体涨幅居中 → 分位逻辑给 0
        for i, b in enumerate([f'板块{i}' for i in range(20)]):
            db.execute('INSERT INTO sna_daily(date,board,pct) VALUES(?,?,?)',
                       ('2026-12-10', b, float(i)))
        db.execute('INSERT INTO sna_daily(date,board,pct) VALUES(?,?,?)',
                   ('2026-12-10', '半导体', 10.0))
        _put_ext(db, 'mainline', {'date': '2026-12-10',
                                  'sectors': [{'name': '半导体', 'tier': 'S',
                                               'tier_label': '主线核心'}]})
        db.commit()
        _reset_ind_cache()
        adj, why = gelhon.ind_factor(db, '000001')
        assert adj == 2, adj
        assert any('主线行业(S)' in w and '半导体' in w for w in why), why
    finally:
        db.close()


def test_ind_factor_mainline_A_and_weak():
    db = _mem_db()
    try:
        db.execute("INSERT INTO ind_member(code,name,board) VALUES('000002','测试A','光伏')")
        db.execute("INSERT INTO ind_member(code,name,board) VALUES('000003','测试B','煤炭')")
        _put_ext(db, 'mainline', {'sectors': [
            {'name': '光伏', 'tier': 'A'},
            {'name': '煤炭', 'tier': 'D', 'tier_label': '退潮'}]})
        db.commit()
        _reset_ind_cache()
        adj_a, why_a = gelhon.ind_factor(db, '000002')
        assert adj_a == 1 and any('主线行业(A)' in w for w in why_a), (adj_a, why_a)
        adj_b, why_b = gelhon.ind_factor(db, '000003')
        assert adj_b == -1 and any('主线行业' in w and '煤炭' in w for w in why_b), (adj_b, why_b)
    finally:
        db.close()


def test_ind_factor_mainline_missing_falls_back():
    """无 mainline 数据 → 退回原板块分位逻辑，不抛异常"""
    db = _mem_db()
    try:
        db.execute("INSERT INTO ind_member(code,name,board) VALUES('000004','测试C','券商')")
        for i in range(10):
            db.execute('INSERT INTO sna_daily(date,board,pct) VALUES(?,?,?)',
                       ('2026-12-10', f'板块{i}', float(i)))
        db.execute('INSERT INTO sna_daily(date,board,pct) VALUES(?,?,?)',
                   ('2026-12-10', '券商', 9.0))   # 最高 → rank>=0.90 → +4
        db.commit()
        _reset_ind_cache()
        adj, why = gelhon.ind_factor(db, '000004')
        assert adj == 4 and any('行业共振强' in w for w in why), (adj, why)
    finally:
        db.close()


def test_ind_factor_clamp_and_name_match():
    """总分限幅 ±4；名称互相包含（板块名更长）也命中"""
    db = _mem_db()
    try:
        db.execute("INSERT INTO ind_member(code,name,board) VALUES('000005','测试D','半导体设备')")
        for i in range(10):
            db.execute('INSERT INTO sna_daily(date,board,pct) VALUES(?,?,?)',
                       ('2026-12-10', f'板块{i}', float(i)))
        db.execute('INSERT INTO sna_daily(date,board,pct) VALUES(?,?,?)',
                   ('2026-12-10', '半导体设备', 9.0))   # +4
        _put_ext(db, 'mainline', {'sectors': [{'name': '半导体', 'tier': 'S'}]})
        db.commit()
        _reset_ind_cache()
        adj, why = gelhon.ind_factor(db, '000005')
        assert adj == 4, adj   # 4+2 限幅为 4
        assert any('主线行业(S)' in w for w in why), why
    finally:
        db.close()


# ---------- risk_tags ----------
FIX = {
    'score': {'date': '2026-12-10', '_lhb_warn': True},
    'sentiment': {'day': '2026-12-10', 'score100': -72},
    'basis_conv': {'date': '2026-12-10', 'sign': 1, 'improve_pt': -3},
    'event_cal': {'trade_date': '2026-12-10', 'today': [
        {'title': '普通会议', 'impact': '低'},
        {'title': 'CPI数据公布', 'impact': '高'}]},
}


def test_risk_tags_all():
    db = _mem_db()
    try:
        for name, payload in FIX.items():
            _put_ext(db, name, payload)
        db.commit()
        tags = risk_tags.build(db)
        names = [t['tag'] for t in tags]
        assert '龙虎榜预警' in names and '散户情绪恐慌' in names
        assert '期指贴水扩大' in names and '今日事件' in names
        ev = next(t for t in tags if t['tag'] == '今日事件')
        assert ev['text'] == 'CPI数据公布' and ev['level'] == 'info'
        assert all(set(t) == {'tag', 'level', 'text'} for t in tags)
    finally:
        db.close()


def test_risk_tags_empty_db():
    db = _mem_db()
    try:
        assert risk_tags.build(db) == []
    finally:
        db.close()


def test_risk_tags_sentiment_both_extremes_and_basis_ok():
    db = _mem_db()
    try:
        _put_ext(db, 'sentiment', {'score100': 80})
        _put_ext(db, 'basis_conv', {'sign': 1, 'improve_pt': 2})   # 收敛 → 不报
        db.commit()
        tags = risk_tags.build(db)
        names = [t['tag'] for t in tags]
        assert names == ['散户情绪亢奋']
        assert tags[0]['level'] == 'warn'
    finally:
        db.close()


def test_risk_tags_partial_missing():
    """只有部分数据 → 只出对应标签，不抛异常"""
    db = _mem_db()
    try:
        _put_ext(db, 'score', {'_lhb_warn': False})   # False → 不报
        _put_ext(db, 'sentiment', {'score100': -10})  # 中间值 → 不报
        db.commit()
        assert risk_tags.build(db) == []
    finally:
        db.close()


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_')]
    for fn in fns:
        fn()
        print('ok', fn.__name__)
    print(f'{len(fns)} cases passed')
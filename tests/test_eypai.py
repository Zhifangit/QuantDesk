# -*- coding: utf-8 -*-
"""eypai 数据层增强回归测试（任务 A，12-11）

覆盖：ext_json 存取 / get_ext 最新日 / leaders_full 全字段 /
sync_ext 离线 fixture（monkeypatch _get，不联网）/ eypai_daily 迁移幂等。
跑法：python -X utf8 tests/test_eypai.py 或 pytest tests/test_eypai.py -q
"""
import json
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import eypai
import quantdb as qdb


def _tmp_db():
    fd, path = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    return qdb.get_conn(path), path


# ---------- fixture（固定 dict，不联网） ----------
FIX = {
    'sentiment': {'day': '2026-12-10', 'score100': -72, 'level': '恐慌',
                  'bull_ratio': 0.1, 'bear_ratio': 0.6},
    'mainline': {'date': '2026-12-10', 'market': {'zt_count': 40},
                 'sectors': [{'name': '半导体', 'tier': 'S'}]},
    'basis_conv': {'date': '2026-12-10', 'main_sym': 'IF', 'sign': 1, 'improve_pt': -3},
    'event_cal': {'trade_date': '2026-12-10', 'today': [{'title': 'CPI'}]},
    'tech_linkage': {'latest': {'tli': 55, 'state': '联动'}},
    'etf_share': {'days': [{'date': '2026-12-10', 'inflow_yi': 12.3}]},
    'score': {'date': '2026-12-10', 'rate': 65, 'vix_mild': True, '_lhb_warn': False},
}


def _fake_get(fail_names=()):
    """返回替身 _get：按 URL 后缀匹配 fixture；fail_names 中的 name 抛异常"""
    calls = []

    def _g(url, timeout=15):
        calls.append(url)
        for name, path in eypai.EXT_ENDPOINTS:
            if url.endswith(path):
                if name in fail_names:
                    raise RuntimeError('boom ' + name)
                return FIX[name]
        raise KeyError(url)

    return _g, calls


# ---------- ext_json 存取 / get_ext ----------
def test_ext_json_roundtrip_and_latest():
    db, path = _tmp_db()
    try:
        now = '2026-12-11T00:00:00'
        db.execute("INSERT INTO ext_json(name,date,payload,updated) VALUES(?,?,?,?)",
                   ('sentiment', '2026-12-09', json.dumps({'score100': -10}), now))
        db.execute("INSERT OR REPLACE INTO ext_json(name,date,payload,updated) VALUES(?,?,?,?)",
                   ('sentiment', '2026-12-10', json.dumps(FIX['sentiment']), now))
        db.commit()
        v = eypai.get_ext(db, 'sentiment')
        assert isinstance(v, dict) and v['score100'] == -72   # 取最新 date
        assert eypai.get_ext(db, '不存在') is None
    finally:
        db.close()


# ---------- sync_ext（离线 fixture） ----------
def test_sync_ext_all_success():
    db, path = _tmp_db()
    g, calls = _fake_get()
    orig = eypai._get
    eypai._get = g
    try:
        n = eypai.sync_ext(db)
        assert n == 7
        assert len(calls) == 7
        for name in FIX:
            assert eypai.get_ext(db, name) == FIX[name]
    finally:
        eypai._get = orig
        db.close()


def test_sync_ext_skip_failure_and_reuse_sc():
    db, path = _tmp_db()
    g, calls = _fake_get(fail_names=('etf_share',))
    orig = eypai._get
    eypai._get = g
    try:
        n = eypai.sync_ext(db, sc=FIX['score'])   # score 复用，不请求
        assert n == 6                              # etf_share 失败跳过
        assert not any(u.endswith('eyupai_score_result_v8.json') for u in calls)
        assert eypai.get_ext(db, 'etf_share') is None
        assert eypai.get_ext(db, 'score') == FIX['score']
    finally:
        eypai._get = orig
        db.close()


# ---------- leaders_full ----------
def test_leaders_full_fields():
    db, path = _tmp_db()
    try:
        leaders = [dict(code='603893', name='瑞可达', ind='电子', lianban=3, board='gaobiao',
                        zt10=8, nh_days=2, score=77.5, alive=True)]
        db.execute("INSERT OR REPLACE INTO eypai_daily(date,leaders) VALUES(?,?)",
                   ('2026-12-10', json.dumps(leaders, ensure_ascii=False)))
        db.commit()
        v = eypai.leaders_full(db)
        assert isinstance(v, list) and len(v) == 1
        assert v[0]['zt10'] == 8 and v[0]['nh_days'] == 2
        assert v[0]['score'] == 77.5 and v[0]['alive'] is True
    finally:
        db.close()


def test_leaders_full_empty():
    db, path = _tmp_db()
    try:
        assert eypai.leaders_full(db) == []
    finally:
        db.close()


# ---------- 迁移幂等（旧库补列） ----------
def test_migration_idempotent():
    fd, path = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    c = sqlite3.connect(path)
    # 模拟旧库：eypai_daily 无 vix_mild/lhb_warn，且无 ext_json 表
    c.execute("CREATE TABLE eypai_daily(date TEXT PRIMARY KEY, rate REAL)")
    c.commit()
    qdb._migrate(c)
    cols = {r[1] for r in c.execute('PRAGMA table_info(eypai_daily)').fetchall()}
    assert 'vix_mild' in cols and 'lhb_warn' in cols
    qdb._migrate(c)   # 再跑一次不报错（幂等）
    cols2 = {r[1] for r in c.execute('PRAGMA table_info(eypai_daily)').fetchall()}
    assert cols == cols2
    c.close()


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_')]
    for fn in fns:
        fn()
        print('ok', fn.__name__)
    print(f'{len(fns)} cases passed')
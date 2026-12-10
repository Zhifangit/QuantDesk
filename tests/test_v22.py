# -*- coding: utf-8 -*-
"""v2.2 决策落地测试：组合仓费用口径、superseded 标记、latest_conclusions 过滤"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import quantdb as qdb
import screener


def test_clean_marks_conf_offband():
    """v2.2：LLM 信心偏离规则档 >10 分时打标记（不裁剪，保持透明）"""
    import basalt_brain
    base = dict(vol_ratio=1.01, pct_chg=0.68, ma_bull=True, hist_expand=True,
                macd_hist=0.906, pos_in_60d=0.60, chg20=12.0)
    j = dict(view='乐观', confidence=62, risk=0.5, rationale='x', note='')
    # 共振 2/3 但无过热项 → 只允许 70~84，62 属于偏离
    f_clean = dict(base, rsi6=60)
    out = basalt_brain._clean(j, 'x', f_clean)
    assert out['conf_band'] == [70, 84]
    assert out['conf_offband'] == 1
    # 有 1 条过热项（RSI6≥80）→ 提示词允许降到 40~69，不算偏离
    f_over = dict(base, rsi6=85.7)
    out2 = basalt_brain._clean(j, 'x', f_over)
    assert out2['conf_band'] == [70, 84]
    assert out2['conf_bands'] == [[70, 84], [40, 69]]
    assert out2['conf_offband'] == 0
    ok = basalt_brain._clean(dict(j, confidence=75), 'x', f_clean)
    assert ok['conf_offband'] == 0


def test_ytd_rule_default_off():
    """v2.2：默认 0 = 放行年内翻倍票（旧版硬剔除）；设置 >0 时才封顶"""
    assert screener.ytd_allowed(2.5, 0) is True
    assert screener.ytd_allowed(12.0, 0) is True
    assert screener.ytd_allowed(1.9, 2) is True
    assert screener.ytd_allowed(2.0, 2) is False
    assert screener.ytd_allowed(None, 2) is True


def test_industry_mapping():
    """v3：ind_member 板块名 → 申万一级近似（仅展示用）"""
    import sqlite3 as _s
    db = _s.connect(':memory:')
    db.row_factory = _s.Row
    db.executescript("CREATE TABLE ind_member(code TEXT, name TEXT, board TEXT);")
    db.executemany("INSERT INTO ind_member VALUES(?,?,?)", [
        ('600436', '片仔癀', '医药制造业'), ('600436', '片仔癀', '生物制药'),
        ('603345', '安井食品', '农副食品加工业'),
        ('000596', '古井贡酒', '酿酒行业'),
        ('601100', '恒立液压', '专用设备制造业'),
        ('600048', '保利发展', '房地产')])
    assert qdb.industry_of_code(db, '600436')['ind'] == '医药生物'
    assert qdb.industry_of_code(db, '603345')['ind'] == '食品饮料'
    assert qdb.industry_of_code(db, '000596')['ind'] == '食品饮料'
    assert qdb.industry_of_code(db, '601100')['ind'] == '机械设备'
    db.executescript("CREATE TABLE codes(code TEXT, name TEXT);")
    db.executemany("INSERT INTO codes VALUES(?,?)", [('603486', '科沃斯'),
                                                   ('300274', '阳光电源')])
    db.execute("INSERT INTO ind_member VALUES('603486','科沃斯','电气机械和器材制造业')")
    db.execute("INSERT INTO ind_member VALUES('300274','阳光电源','电气机械和器材制造业')")
    assert qdb.industry_of_code(db, '603486')['ind'] == '家用电器'   # C38 里的家电
    assert qdb.industry_of_code(db, '300274')['ind'] == '电力设备'   # C38 里的电力设备
    assert qdb.industry_of_code(db, '600048')['ind'] == '房地产'
    assert qdb.industry_of_code(db, '999999')['ind'] == '未分类'
    m = qdb.industry_map(db, ['600436', '000596'])
    assert m['600436']['ind'] == '医药生物' and m['000596']['ind'] == '食品饮料'


def test_fee_portfolio_caliber():
    """组合单仓 36,667 元的费率应与股价无关，约 0.13%（含最低 5 元佣金）"""
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.executescript("CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);")
    db.execute("INSERT INTO settings VALUES('comm_rate','0.0001'),('comm_min','5')")
    fees = [qdb.fee_pct_of(db, 36667) for _ in range(1)]
    f = fees[0]
    assert 0.10 <= f <= 0.18, f'组合仓费率应约 0.13%，实际 {f}'
    # 100 股口径在小金额上明显更贵
    small = qdb.fee_pct_of(db, 500)
    assert small > 1.0, small
    # 无最低佣金约束时与金额无关
    big = qdb.fee_pct_of(db, 100000)
    assert abs(big - 0.14) < 0.05, big


def _db_with_conclusions():
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE conclusions(id INTEGER PRIMARY KEY, code TEXT, date TEXT, session TEXT,
      source TEXT, level TEXT, created_at TEXT, updated_at TEXT, engine_version TEXT,
      superseded INTEGER DEFAULT 0);
    CREATE TABLE codes(code TEXT PRIMARY KEY, name TEXT, category TEXT);
    CREATE TABLE kline(code TEXT, date TEXT, close REAL, PRIMARY KEY(code, date));
    """)
    db.executemany(
        "INSERT INTO conclusions(code,date,session,source,level,created_at,updated_at,"
        "engine_version,superseded) VALUES(?,?,?,?,?,?,?,?,0)",
        [('600001', '2026-12-09', 'postmarket', 'screen', '轻仓尝试',
          '2026-12-09T20:00:00', '2026-12-09T20:00:00', 'v2.2'),
         ('600002', '2026-12-09', 'postmarket', 'screen', '观望',
          '2026-12-09T20:00:00', '2026-12-09T20:00:00', 'v2.2')])
    db.execute("INSERT INTO kline(code,date,close) VALUES('600001','2026-12-09',10)")
    return db


def test_mark_superseded():
    db = _db_with_conclusions()
    n = qdb.mark_superseded(db, '2026-12-09', ['600001'])
    assert n == 1, n
    rows = {r['code']: r['superseded'] for r in db.execute('SELECT code, superseded FROM conclusions')}
    assert rows['600001'] == 0 and rows['600002'] == 1, rows
    # 恢复榜单时能翻回来
    qdb.mark_superseded(db, '2026-12-09', ['600001', '600002'])
    rows = {r['code']: r['superseded'] for r in db.execute('SELECT code, superseded FROM conclusions')}
    assert rows['600002'] == 0, rows


def test_latest_conclusions_excludes_superseded():
    db = _db_with_conclusions()
    qdb.mark_superseded(db, '2026-12-09', ['600001'])
    got = {c['code'] for c in qdb.latest_conclusions(db)}
    assert got == {'600001'}, got


if __name__ == '__main__':
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('PASS', name)
    print(f'\n{n} 个用例全部通过')


def test_screen_big_day_default_restored():
    """12-11：主榜恢复 20日内≥5%大阳硬过滤；0 才关闭（蓄势池接未启动票）"""
    assert qdb.DEFAULT_SETTINGS['screen_big_day_min'] == '5'


def test_unstarted_pool_settings():
    """12-11：未启动池=蓄势池+趋势池，趋势池门槛默认 62 分 / 60日位置≥0.85"""
    assert qdb.DEFAULT_SETTINGS['tp_score_min'] == '62'
    assert qdb.DEFAULT_SETTINGS['tp_pos60_min'] == '0.85'


def test_industry_override_cases():
    """12-11：酒店≠酒、运输设备≠交通运输、中免/中车特例"""
    import sqlite3 as _s
    db = _s.connect(':memory:')
    db.row_factory = _s.Row
    db.executescript("CREATE TABLE ind_member(code TEXT, name TEXT, board TEXT);"
                     "CREATE TABLE codes(code TEXT, name TEXT);")
    db.executemany("INSERT INTO ind_member VALUES(?,?,?)", [
        ('601888', '中国中免', '商务服务业'), ('601888', '中国中免', '酒店旅游'),
        ('600482', '中国动力', '铁路、船舶、航空航天和其他运输设备制造业'),
        ('601766', '中国中车', '铁路、船舶、航空航天和其他运输设备制造业'),
        ('601989', '中国重工', '船舶制造'),
        ('600150', '中国船舶', '船舶制造')])
    db.executemany("INSERT INTO codes VALUES(?,?)", [
        ('601888', '中国中免'), ('600482', '中国动力'),
        ('601766', '中国中车'), ('601989', '中国重工'), ('600150', '中国船舶')])
    assert qdb.industry_of_code(db, '601888')['ind'] == '商贸零售'   # 不能是食品饮料
    assert qdb.industry_of_code(db, '600482')['ind'] == '国防军工'   # 不能是交通运输
    assert qdb.industry_of_code(db, '601989')['ind'] == '国防军工'
    assert qdb.industry_of_code(db, '600150')['ind'] == '国防军工'
    assert qdb.industry_of_code(db, '601766')['ind'] == '机械设备'

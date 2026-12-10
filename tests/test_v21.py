# -*- coding: utf-8 -*-
"""v2.1 回归测试：bar 完成度判定、时点修正量能、台账不得用未完成 bar 核对

跑法：python C:\\QuantDesk\\tests\\test_v21.py
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import quantdb as qdb
import reassess


def _mem_db_with_bars():
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    c.executescript('''
    CREATE TABLE kline(code TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL,
      volume REAL, amount REAL, is_synthetic INTEGER DEFAULT 0, synced_at TEXT,
      PRIMARY KEY(code, date));
    CREATE TABLE ledger(id INTEGER PRIMARY KEY, code TEXT, sig_date TEXT, chk_date TEXT,
      horizon TEXT, level TEXT, buy_hit INT, tp1_hit INT, sl_hit INT, ret_pct REAL,
      entry_px REAL, fee_pct REAL, note TEXT, gap_pct REAL, lookahead INT DEFAULT 0,
      score_raw REAL);
    CREATE TABLE conclusions(id INTEGER PRIMARY KEY, code TEXT, date TEXT, session TEXT,
      level TEXT, close_px REAL, buy_lo REAL, buy_hi REAL, tp1 REAL, sl REAL,
      lookahead INT DEFAULT 0, engine_version TEXT);
    ''')
    return c


def test_is_bar_final_historical():
    db = _mem_db_with_bars()
    db.execute("INSERT INTO kline(code,date,close,synced_at) VALUES('600000','2026-12-08',10,'2026-12-08T20:00:00')")
    assert qdb.is_bar_final(db, '600000', '2026-12-08') is True          # 历史日期恒完整


def test_is_bar_final_intraday_written():
    db = _mem_db_with_bars()
    db.execute("INSERT INTO kline(code,date,close,synced_at) VALUES('600000','2026-12-09',10,'2026-12-09T10:40:00')")
    now = datetime.datetime(2026, 12, 9, 15, 30)
    assert qdb.is_bar_final(db, '600000', '2026-12-09', now) is False     # 盘中写入 → 不完整


def test_is_bar_final_after_close():
    db = _mem_db_with_bars()
    db.execute("INSERT INTO kline(code,date,close,synced_at) VALUES('600000','2026-12-09',10,'2026-12-09T15:20:00')")
    now = datetime.datetime(2026, 12, 9, 15, 30)
    assert qdb.is_bar_final(db, '600000', '2026-12-09', now) is True      # 收盘后写入 → 完整


def test_is_bar_final_before_1505():
    db = _mem_db_with_bars()
    db.execute("INSERT INTO kline(code,date,close,synced_at) VALUES('600000','2026-12-09',10,'2026-12-09T15:20:00')")
    now = datetime.datetime(2026, 12, 9, 14, 0)
    assert qdb.is_bar_final(db, '600000', '2026-12-09', now) is False     # 还没收盘，时间不够


def test_is_bar_final_cross_midnight():
    """v2.2：凌晨补写的上一交易日 bar（synced_at 次日 00:5x）应视为已定稿"""
    db = _mem_db_with_bars()
    db.execute("INSERT INTO kline(code,date,close,synced_at) "
               "VALUES('600000','2026-12-09',10,'2026-12-10T00:52:00')")
    now = datetime.datetime(2026, 12, 10, 0, 55)
    assert qdb.is_bar_final(db, '600000', '2026-12-09', now) is True
    # 同一时间点、但 bar 是当天 10:40 写的 → 仍未定稿
    db.execute("UPDATE kline SET synced_at='2026-12-09T10:40:00' WHERE date='2026-12-09'")
    now2 = datetime.datetime(2026, 12, 9, 15, 30)
    assert qdb.is_bar_final(db, '600000', '2026-12-09', now2) is False


def test_is_bar_final_synthetic_never():
    db = _mem_db_with_bars()
    db.execute("INSERT INTO kline(code,date,close,synced_at,is_synthetic) "
               "VALUES('600000','2026-12-09',10,'2026-12-09T20:00:00',1)")
    now = datetime.datetime(2026, 12, 9, 20, 30)
    assert qdb.is_bar_final(db, '600000', '2026-12-09', now) is False     # 合成 bar 永不算完整


def test_latest_bar_target():
    """v2.2：跨零点/盘前的"应存在最近交易日"判定（避免无谓全量重拉）"""
    import datetime as _dt
    assert qdb.latest_bar_target(_dt.datetime(2026, 12, 10, 0, 59)) == '2026-12-09'
    assert qdb.latest_bar_target(_dt.datetime(2026, 12, 10, 9, 0)) == '2026-12-09'
    assert qdb.latest_bar_target(_dt.datetime(2026, 12, 10, 9, 30)) == '2026-12-10'
    assert qdb.latest_bar_target(_dt.datetime(2026, 12, 10, 15, 30)) == '2026-12-10'
    # 周末 → 周五
    assert qdb.latest_bar_target(_dt.datetime(2026, 12, 12, 10, 0)) == '2026-12-11'
    assert qdb.latest_bar_target(_dt.datetime(2026, 12, 13, 10, 0)) == '2026-12-11'


def test_elapsed_frac_shape():
    # 单调不减 + 午休停在 42% + 收盘 100%
    seq = [reassess._elapsed_frac(datetime.datetime(2026, 12, 9, h, m))
           for h, m in ((9, 30), (10, 0), (11, 0), (11, 30), (12, 30), (13, 30), (14, 30), (15, 0))]
    assert seq == sorted(seq)
    assert abs(seq[3] - 0.42) < 1e-9 and abs(seq[4] - 0.42) < 1e-9
    assert abs(seq[-1] - 1.0) < 1e-9


def test_time_adjusted_vr():
    t = datetime.datetime(2026, 12, 9, 14, 0)          # 进度 0.60
    assert reassess.time_adjusted_vr(1e8, 1e8, t) == round(1 / 0.6, 2)   # 同步放量≈1.67×
    assert reassess.time_adjusted_vr(0, 1e8, t) is None                  # 缺数据不臆测
    assert reassess.time_adjusted_vr(1e8, 0, t) is None
    # 9:32 进度太低 → 返回 None（噪声太大）
    assert reassess.time_adjusted_vr(1e7, 1e8, datetime.datetime(2026, 12, 9, 9, 32)) is None


def test_ledger_skips_unfinished_bar():
    """check_day 不得用未完成 bar 写 T1（这是今天 23 条脏样本的根因）"""
    import ledger
    db = _mem_db_with_bars()
    db.execute("INSERT INTO conclusions(code,date,session,level,close_px,buy_lo,buy_hi,tp1,sl,"
               "lookahead,engine_version) VALUES('600000','2026-12-08','postmarket','轻仓尝试',"
               "10,9.9,10.1,10.5,9.5,0,'v2.0')")
    # 12-09 的 bar 是 10:40 写的（未完成）
    db.execute("INSERT INTO kline(code,date,open,high,low,close,volume,amount,synced_at) "
               "VALUES('600000','2026-12-08',9.8,10.1,9.7,10.0,1e6,1e7,'2026-12-08T20:00:00')")
    db.execute("INSERT INTO kline(code,date,open,high,low,close,volume,amount,synced_at) "
               "VALUES('600000','2026-12-09',10.0,10.2,9.9,10.1,5e5,5e6,'2026-12-09T10:40:00')")
    n = ledger.check_day(db, '2026-12-09', datetime.datetime(2026, 12, 9, 15, 30))
    assert n == 0, f'未完成 bar 不应写台账，实际写了 {n} 行'
    # 次日定稿，但 T+1 必须持有到 D+2 收盘（A股当日买入不可卖）→ 仍不能写
    db.execute("UPDATE kline SET synced_at='2026-12-09T15:20:00' WHERE date='2026-12-09'")
    n2 = ledger.check_day(db, '2026-12-09', datetime.datetime(2026, 12, 9, 15, 30))
    assert n2 == 0, f'T+1 需等 D+2，实际写了 {n2}'
    # 补 D+2 的定稿 bar → 才写 1 行，且收益 = D+2 收盘 / D+1 开盘 − 1（不扣费）
    db.execute("INSERT INTO kline(code,date,open,high,low,close,volume,amount,synced_at) "
               "VALUES('600000','2026-12-10',10.15,10.4,10.1,10.3,5e5,5e6,'2026-12-10T15:20:00')")
    n3 = ledger.check_day(db, '2026-12-09', datetime.datetime(2026, 12, 10, 16, 0))
    assert n3 == 1, f'完整两日 bar 应写 1 行 T1，实际 {n3}'
    row = dict(db.execute("SELECT * FROM ledger WHERE horizon='T1'").fetchone())
    assert row['chk_date'] == '2026-12-10', row
    assert abs(row['ret_pct'] - round((10.3 / 10.0 - 1) * 100, 2)) < 0.01, row
    assert float(row['fee_pct'] or 0) == 0.0, row


def test_normalize_splits_board_aware():
    """v3：10送3 必须在主板被识别；20/30cm 板块的合法 ±20%/30% 波动不能被误判为拆分"""
    import datalayer

    def _mk(r):
        return [dict(date='2026-12-01', open=10, high=10, low=10, close=10, volume=1e6, amount=1e7),
                dict(date='2026-12-02', open=10 * r, high=10 * r, low=10 * r, close=10 * r,
                     volume=1.3e6, amount=1e7)]

    # 主板 10送3：r=0.769，应把历史 10 元缩放到 7.69
    out = datalayer.normalize_splits(_mk(0.769), '600000')
    assert abs(out[0]['close'] - 10 * 0.769) < 0.01, out[0]
    # 主板 10送2：r=0.833
    out2 = datalayer.normalize_splits(_mk(0.833), '000001')
    assert abs(out2[0]['close'] - 10 * 0.833) < 0.01, out2[0]
    # 北交所 30cm：-30% 是合法波动，不能当拆分
    out3 = datalayer.normalize_splits(_mk(0.70), '920023')
    assert out3[0]['close'] == 10, out3[0]
    # 创业板 20cm：-20% 是合法波动，不能当拆分
    out4 = datalayer.normalize_splits(_mk(0.80), '300001')
    assert out4[0]['close'] == 10, out4[0]


if __name__ == '__main__':
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('PASS', name)
    print(f'\n{n} 个用例全部通过')

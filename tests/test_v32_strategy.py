# -*- coding: utf-8 -*-
"""v3.2 策略优化回归测试（2026-12-20）

运行：
    C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 tests\\test_v32_strategy.py
不修改 quant.db（只读打开）；mark_superseded 用内存 SQLite 测试。
"""
import os
import sqlite3
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import engine  # noqa: E402
import ledger  # noqa: E402
import market_regime  # noqa: E402
import quantdb as qdb  # noqa: E402
import screener  # noqa: E402
import signals  # noqa: E402

DB = os.path.join(ROOT, 'data', 'quant.db')


def _ro():
    con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    return con


class TestV32Strategy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con = _ro() if os.path.exists(DB) else None

    @classmethod
    def tearDownClass(cls):
        if cls.con is not None:
            cls.con.close()

    def test_default_settings(self):
        ds = qdb.DEFAULT_SETTINGS
        # S3（2026-12-21 用户确认采用 filter-first F1_jinji）
        self.assertEqual(ds['screen_vr_min'], '2.0')
        self.assertEqual(ds['screen_vr_max'], '6.0')
        self.assertEqual(ds['screen_pos60_max'], '0.92')
        self.assertEqual(ds['screen_amt_pct_min'], '56')
        self.assertEqual(ds['screen_ret60_max'], '26')
        self.assertEqual(ds['screen_atr_pct_max'], '4.5')
        self.assertEqual(ds['screen_jinji_ma5_max'], '32.22')
        self.assertEqual(ds['screen_top_n'], '15')
        # 2026-12-20 晚用户口径：保留 fmv>=100亿（不炒小炒差），去掉换手限制
        self.assertEqual(ds['fmv_min'], '100')
        self.assertEqual(ds['turnover_min'], '0')
        self.assertEqual(ds['turnover_max'], '100')
        self.assertEqual(ds['pos_full_pct'], '50')
        self.assertEqual(ds['pos_light_pct'], '50')
        for k in ('screen_vr_max', 'screen_ret60_max', 'screen_atr_pct_max', 'screen_jinji_ma5_max'):
            self.assertIn(k, qdb.SETTING_SPEC)

    def test_ret60_and_preliminary_level(self):
        if self.con is None:
            self.skipTest('no DB')
        kl = [dict(r) for r in qdb.get_kline(self.con, '600776', 2000)
              if str(r['date'])[:10] <= '2026-12-17']
        f = engine.compute_features(kl)
        self.assertIsNotNone(f)
        self.assertAlmostEqual(f['ret60'], -10.11, places=2)
        self.assertEqual(f['score'], 79.6)
        temp, mkt = market_regime.proxy_for_date(self.con, '2026-12-17')
        self.assertEqual(engine.preliminary_level(f, temp=temp, mkt_adj=mkt), '轻仓尝试')

    def test_market_proxy_matches_research(self):
        if self.con is None:
            self.skipTest('no DB')
        t, m = market_regime.proxy_for_date(self.con, '2015-06-01')
        self.assertAlmostEqual(t, 94.6, places=1)
        self.assertEqual(m, 5.0)
        # 2026-12-18：与研究报告/部署审计的数字一致（共享 5 项代理）
        t2, m2 = market_regime.proxy_for_date(self.con, '2026-12-18')
        self.assertAlmostEqual(t2, 49.8, places=1)
        self.assertEqual(m2, -2.0)

    def test_amt_pct_matches_research(self):
        if self.con is None:
            self.skipTest('no DB')
        v = screener._mkt_amt_percentile(self.con, '2026-12-17')
        self.assertAlmostEqual(v, 1.6, places=1)
        v2 = screener._mkt_amt_percentile(self.con, '2024-09-26')
        self.assertAlmostEqual(v2, 99.2, places=1)

    def test_market_jinji_ma5(self):
        if self.con is None:
            self.skipTest('no DB')
        v = screener._market_jinji_ma5(self.con, '2026-12-18')
        self.assertIsNotNone(v)
        self.assertGreater(v, 0)
        self.assertLess(v, 100)

    def test_light_board_filters_and_score_order(self):
        """盘中重筛的轻仓候选榜：去掉量能限制，保留其余过滤，按 score 降序最多15只。"""
        if self.con is None:
            self.skipTest('no DB')
        screener.screen(self.con, live_features=True)
        rows = screener.LAST_LIGHT_TOP
        self.assertLessEqual(len(rows), 15)
        scores = [float(r['score']) for r in rows]
        self.assertEqual(scores, sorted(scores, reverse=True))
        for r in rows:
            self.assertLessEqual(float(r['pos_in_60d']), 0.92 + 1e-9)
            self.assertIsNotNone(r['ret60'])
            self.assertLessEqual(float(r['ret60']), 26 + 1e-9)
            self.assertLessEqual(float(r['atr_pct']), 4.5 + 1e-9)

    def test_screen_top_roundtrip(self):
        con = sqlite3.connect(':memory:')
        con.row_factory = sqlite3.Row
        rows = [dict(rank=1, code='600000', name='浦发银行', score=80.0, level='轻仓尝试',
                     quality_pass=0, price=10.0, pct=1.0, vol_ratio=2.5, pos_in_60d=0.5,
                     ret60=5.0, atr_pct=2.0)]
        qdb.replace_screen_top(con, '2026-12-18', rows)
        out = qdb.get_screen_top(con, '2026-12-18')
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['code'], '600000')
        self.assertEqual(out[0]['quality_pass'], 0)
        self.assertEqual(out[0]['rank'], 1)

    def test_mark_superseded_scoped_to_date(self):
        con = sqlite3.connect(':memory:')
        con.execute('CREATE TABLE conclusions(code TEXT, date TEXT, session TEXT, source TEXT, superseded INTEGER DEFAULT 0)')
        rows = [('A', '2026-12-17', 'postmarket', 'screen', 0),
                ('B', '2026-12-17', 'postmarket', 'screen', 0),
                ('A', '2026-12-18', 'postmarket', 'screen', 0),
                ('B', '2026-12-18', 'postmarket', 'screen', 0)]
        con.executemany('INSERT INTO conclusions(code,date,session,source,superseded) VALUES(?,?,?,?,?)', rows)
        n = qdb.mark_superseded(con, '2026-12-18', ['A'])
        self.assertEqual(n, 1)
        res = {(r[0], r[1]): r[2] for r in con.execute('SELECT code,date,superseded FROM conclusions')}
        self.assertEqual(res[('A', '2026-12-18')], 0)
        self.assertEqual(res[('B', '2026-12-18')], 1)
        # 旧日期绝不能被跨日改写
        self.assertEqual(res[('A', '2026-12-17')], 0)
        self.assertEqual(res[('B', '2026-12-17')], 0)

    def test_auction_rule_unchanged(self):
        # 现竞价规则：买区内、涨、位置≥0.5 → 轻仓（谨慎出手）；跌/低位 → 观望/不映射
        r = signals.price_verdict('轻仓尝试', 100.8, 100.0, 101.0, 95.0, 110.0,
                                  pct=0.8, vr=0.01, vr_ok=0.01, vr_strong=1.5,
                                  gates_ok=False)
        self.assertEqual(r['tag'], 'zone_light')
        r2 = signals.price_verdict('轻仓尝试', 100.3, 100.0, 101.0, 95.0, 110.0,
                                   pct=-0.2, vr=0.01, vr_ok=0.01, vr_strong=1.5,
                                   gates_ok=False)
        self.assertEqual(r2['tag'], 'zone_weak')
        r3 = signals.price_verdict('轻仓尝试', 102.0, 100.0, 101.0, 95.0, 110.0,
                                   pct=2.0, vr=0.01, vr_ok=0.01, vr_strong=1.5,
                                   gates_ok=False)
        self.assertEqual(r3['tag'], 'over_buy')

    def test_ledger_t3_aggregation(self):
        rows = [dict(ret_pct=1.0, tp1_hit=0, sl_hit=0), dict(ret_pct=-2.0, tp1_hit=0, sl_hit=1)]
        a = ledger._agg(rows)
        self.assertEqual(a['n'], 2)
        self.assertEqual(a['win_rate'], 50.0)
        self.assertEqual(a['avg_ret'], -0.5)


if __name__ == '__main__':
    unittest.main(verbosity=2)

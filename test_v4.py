# -*- coding: utf-8 -*-
"""QuantDesk v4.0 反转共振策略单元测试（纯函数 + 临时 SQLite，不触碰生产库）。

运行：python test_v4.py   （需 pandas/numpy；不依赖 fastapi）
"""
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import engine
import signals
import quantdb as qdb


def base_feat(**kw):
    """三共振全中的基准特征（v4.2：超卖+低位+放量，无风险项）。"""
    f = dict(rsi6=30.0, pos_in_60d=0.20, vol_ratio=1.5, pct_chg=-4.0, chg20=-10.0,
             close=10.0, ma60=10.2, ma20=10.5, atr_pct=4.0, atr20=0.40, hi20=10.6,
             ma5=10.1, ma10=10.2, prev_close=10.4,
             market_temp=60.0, zbr=30.0)
    f.update(kw)
    return f


class TestQuantScore(unittest.TestCase):
    def test_four_dims_sum_to_score_and_cap(self):
        for kw in ({}, dict(rsi6=40), dict(rsi6=5, pos_in_60d=0.0, vol_ratio=0.2, ma60=12.0)):
            f = base_feat(**kw)
            sc, d = engine.quant_score(f)
            self.assertEqual(set(d), {'trend', 'momentum', 'volume', 'position'})
            for v in d.values():
                self.assertTrue(0.0 <= v <= 25.0, (kw, d))
            self.assertAlmostEqual(sc, round(sum(d.values()), 1), places=1)
            self.assertTrue(0.0 <= sc <= 100.0)

    def test_more_oversold_scores_higher(self):
        a = engine.quant_score(base_feat(rsi6=38))[0]
        b = engine.quant_score(base_feat(rsi6=25))[0]
        c = engine.quant_score(base_feat(rsi6=12))[0]
        self.assertTrue(a < b < c)


class TestResonanceBands(unittest.TestCase):
    def test_three_hits(self):
        r = engine.resonance(base_feat())
        self.assertEqual((r['n_hit'], r['total']), (3, 3))
        self.assertEqual(r['hits'], ['超卖', '低位', '放量'])
        self.assertEqual(r['over'], [])
        ab = engine.allowed_bands(base_feat())
        self.assertEqual((ab['lo'], ab['hi']), (85, 100))
        self.assertEqual(engine.confidence_band(base_feat())[:2], (85, 100))

    def test_two_hits_and_one_hit(self):
        ab2 = engine.allowed_bands(base_feat(vol_ratio=1.0))     # 缺放量
        self.assertEqual((ab2['lo'], ab2['hi']), (70, 84))
        ab1 = engine.allowed_bands(base_feat(vol_ratio=1.0, pos_in_60d=0.55))
        self.assertEqual((ab1['lo'], ab1['hi']), (40, 69))

    def test_risk_and_regime(self):
        # v4.2.1：硬风险只剩「vr≥2.5 放量下跌」；20日跌>30%/MA60乖离/ATR/RSI6 改为软提示
        f = base_feat(vol_ratio=3.0, pct_chg=-5, chg20=-35, rsi6=20,
                      pos_in_60d=0.1, market_temp=70, zbr=40)
        over, rs = engine.is_overheat(f)
        self.assertTrue(over)
        self.assertTrue(all('放量下跌' in x for x in rs))
        self.assertEqual(engine.soft_risks(f), ['20日跌幅-35%'])
        # 只命中软提示项时不再 is_overheat；四项均可提示
        soft_only = base_feat(chg20=-35, rsi6=4.0, atr_pct=12.0, close=10.0, ma60=16.0)
        self.assertFalse(engine.is_overheat(soft_only)[0])
        self.assertEqual(len(engine.soft_risks(soft_only)), 4)
        # 命中硬风险(vr) 时 band 仍三共振 85~100，但 final_level 不给满仓（overheat）
        ab = engine.allowed_bands(f)
        self.assertEqual((ab['lo'], ab['hi']), (85, 100))
        # v4.2：regime 闸默认关闭（温度/炸板率不再否决档位，仅展示）
        self.assertFalse(engine.REGIME_GATE)
        ab = engine.allowed_bands(base_feat(market_temp=50.0))
        self.assertEqual((ab['lo'], ab['hi']), (85, 100))
        ab = engine.allowed_bands(base_feat(zbr=20.0))
        self.assertEqual((ab['lo'], ab['hi']), (85, 100))

    def test_is_overheat_reasons(self):
        over, rs = engine.is_overheat(base_feat())
        self.assertFalse(over)
        self.assertEqual(rs, [])
        over, rs = engine.is_overheat(base_feat(vol_ratio=3.0, pct_chg=-1))
        self.assertTrue(over)
        self.assertTrue(any('放量下跌' in x for x in rs))
        self.assertEqual(engine.regime_ok(55.0, 23.9), True)
        self.assertEqual(engine.regime_ok(54.9, 30.0), False)
        self.assertEqual(engine.regime_ok(None, 30.0), False)


class TestPriceZonesAndSkills(unittest.TestCase):
    def test_zones_geometry(self):
        f = base_feat()
        z = engine.price_zones(f)
        N = max(f['atr20'], f['close'] * 0.015)
        # v4.1 候选 B：止损 3.5N、止盈 close+6N（不封顶）
        self.assertAlmostEqual(z['sl'], round(f['close'] - 3.5 * N, 3), places=2)
        self.assertAlmostEqual(z['tp1'], round(f['close'] + 6.0 * N, 3), places=2)
        self.assertAlmostEqual(z['rr_now'], round((z['tp1'] - f['close']) / (f['close'] - z['sl']), 2), places=2)
        self.assertAlmostEqual(z['rr_now'], 1.71, places=2)
        self.assertGreater(z['buy_lo'], z['sl'])
        self.assertLessEqual(z['buy_lo'], z['buy_hi'])
        self.assertEqual(z['action'], '现价可买')

    def test_rr_stars_recalibrated(self):
        self.assertEqual(engine.rr_stars(3.0), 5)
        self.assertEqual(engine.rr_stars(2.2), 4)
        self.assertEqual(engine.rr_stars(1.7), 3)
        self.assertEqual(engine.rr_stars(1.2), 2)
        self.assertEqual(engine.rr_stars(0.5), 1)
        self.assertEqual(engine.rr_stars(None), 0)


class TestFinalLevel(unittest.TestCase):
    def _full(self, **kw):
        args = dict(quant_score_v=45.0, basalt_view='乐观', confidence=90.0, risk=0.20,
                    below_sl=False, rr_now=0.40, rr_zone=0.66, mkt_adj=0.0,
                    band_hi=100.0, temp=60.0, zbr=30.0, overheat=False)
        args.update(kw)
        return engine.final_level(**args)

    def test_full_light_watch(self):
        self.assertEqual(self._full(), '满仓猛干')
        self.assertEqual(self._full(band_hi=84.0), '轻仓尝试')       # 二共振档 → 轻仓
        self.assertEqual(self._full(band_hi=84.0, quant_score_v=10.0), '观望')
        self.assertEqual(self._full(band_hi=39.0), '观望')           # 0~39 档
        self.assertEqual(self._full(temp=50.0), '满仓猛干')          # v4.2：regime 闸关闭不影响档位
        self.assertEqual(self._full(zbr=20.0), '满仓猛干')
        self.assertEqual(self._full(overheat=True), '轻仓尝试')      # 风险项→不给满仓
        self.assertEqual(self._full(rr_now=0.25), '轻仓尝试')        # rr_now<0.30 → 降轻仓
        self.assertEqual(self._full(rr_now=0.20, rr_zone=0.2), '观望')
        self.assertEqual(self._full(mkt_adj=-7.0), '轻仓尝试')       # 大盘<-6 → 不给满仓
        self.assertEqual(self._full(below_sl=True), '立即止损')
        # v4.2：regime 闸关闭时 temp/zbr 缺失不否决；开关打开时恢复 fail-closed 与阈值覆盖
        self.assertEqual(self._full(temp=None), '满仓猛干')
        self.assertEqual(self._full(zbr=None), '满仓猛干')
        old_gate = engine.REGIME_GATE
        engine.REGIME_GATE = True
        try:
            self.assertEqual(self._full(temp=50.0), '观望')
            self.assertEqual(self._full(zbr=20.0), '观望')
            self.assertEqual(self._full(temp=None), '观望')
            self.assertEqual(self._full(zbr=None), '观望')
            self.assertEqual(self._full(temp=57.0, regime_temp_min=60.0), '观望')
            self.assertEqual(self._full(temp=57.0, zbr=30.0, regime_temp_min=55.0, regime_zbr_min=23.9), '满仓猛干')
        finally:
            engine.REGIME_GATE = old_gate

    def test_regime_thresholds_follow_settings(self):
        old = engine.REGIME_GATE
        engine.REGIME_GATE = True
        try:
            f = base_feat(market_temp=57.0, zbr=30.0, regime_temp_min=60.0, regime_zbr_min=23.9)
            self.assertEqual(engine.allowed_bands(f)['lo'], 0)
            self.assertTrue(engine.is_overheat(f)[0])
            self.assertFalse(engine.full_gates(f, 25.0, temp=57.0, zbr=30.0))
            self.assertFalse(engine.full_gates(f, 25.0, temp=57.0, zbr=30.0, temp_min=60.0))
            self.assertEqual(engine.apply_temp_cap('满仓猛干', 57.0, zbr=30.0, temp_min=60.0), '观望')
            self.assertEqual(engine.regime_ok(57.0, 30.0, temp_min=60.0), False)
            self.assertEqual(engine.regime_ok(57.0, 30.0), True)
            # regime 字段缺失 → fail-closed
            g = base_feat()
            g.pop('market_temp'); g.pop('zbr')
            self.assertEqual(engine.allowed_bands(g)['lo'], 0)
            self.assertEqual(engine.regime_ok(None, 30.0), False)
            self.assertEqual(engine.apply_temp_cap('满仓猛干', None), '观望')
        finally:
            engine.REGIME_GATE = old

    def test_regime_helpers(self):
        old = engine.REGIME_GATE
        engine.REGIME_GATE = True
        try:
            f = base_feat(conf_band=(85, 100, '三共振'), score_raw=45.0, mkt_adj=0.0)
            self.assertTrue(engine.full_gates(f, 25.0, temp=60.0, zbr=30.0))
            self.assertFalse(engine.full_gates(f, 25.0, temp=50.0, zbr=30.0))
            self.assertEqual(engine.apply_temp_cap('满仓猛干', 50.0), '观望')
            self.assertEqual(engine.apply_temp_cap('满仓猛干', 50.0, intraday=True), '轻仓尝试')
            self.assertEqual(engine.apply_temp_cap('轻仓尝试', 50.0, intraday=True), '轻仓尝试')
            self.assertEqual(engine.apply_temp_cap('满仓猛干', 60.0, zbr=20.0), '观望')
        finally:
            engine.REGIME_GATE = old
        lv, notes = engine.intraday_level_guard('满仓猛干', base_feat(), 60.0)
        self.assertEqual(lv, '满仓猛干')
        lv, notes = engine.intraday_level_guard('满仓猛干', base_feat(vol_ratio=3.0, pct_chg=-2), 60.0)
        self.assertEqual(lv, '观望')


class TestSignalsV4(unittest.TestCase):
    def test_tags_full_light_watch(self):
        # 买区 [9.6, 10.2)，现价 9.7 → zp≈0.17（下半部）
        r = signals.price_verdict('满仓猛干', 9.7, 9.6, 10.2, 8.0, 11.0,
                                  pct=-4.0, vr=1.0, rr=0.40, gates_ok=True)
        self.assertEqual((r['verdict'], r['tag']), ('满仓猛干', 'zone_full'))
        # 放量下跌不接 → 观望 zone_heavy_down
        r = signals.price_verdict('满仓猛干', 9.7, 9.6, 10.2, 8.0, 11.0,
                                  pct=-4.0, vr=2.0, rr=0.40, gates_ok=True)
        self.assertEqual((r['verdict'], r['tag']), ('观望', 'zone_heavy_down'))
        # 买区上半部 → 轻仓 zone_weak（档位是买入档）
        r = signals.price_verdict('轻仓尝试', 10.1, 9.6, 10.2, 8.0, 11.0,
                                  pct=-4.0, vr=1.0, rr=0.40, gates_ok=True)
        self.assertEqual((r['verdict'], r['tag']), ('轻仓尝试', 'zone_weak'))
        # 越买区上沿 → 不追（over_buy → 观望）
        r = signals.price_verdict('满仓猛干', 10.3, 9.6, 10.2, 8.0, 11.0,
                                  pct=3.0, vr=2.0, rr=0.40, gates_ok=True)
        self.assertEqual((r['verdict'], r['tag']), ('观望', 'over_buy'))
        # 跌破止损
        r = signals.price_verdict('满仓猛干', 7.9, 9.6, 10.2, 8.0, 11.0, pct=-4.0)
        self.assertEqual((r['verdict'], r['tag']), ('立即止损', 'stop'))
        # 到止盈
        r = signals.price_verdict('满仓猛干', 11.2, 9.6, 10.2, 8.0, 11.0, pct=9.0)
        self.assertEqual((r['verdict'], r['tag']), ('观望', 'tp1'))
        # 缺数据 → watch
        r = signals.price_verdict('满仓猛干', None)
        self.assertEqual((r['verdict'], r['tag']), ('观望', 'watch'))

    def test_tag_vocab_stable(self):
        for script in [
            ('满仓猛干', 9.7, 9.6, 10.2, 8.0, 11.0, dict(pct=-4, vr=1.0, gates_ok=True, rr=0.4)),
            ('轻仓尝试', 9.7, 9.6, 10.2, 8.0, 11.0, dict(pct=-4, vr=1.0, gates_ok=False, rr=0.4)),
            ('观望', 9.7, 9.6, 10.2, 8.0, 11.0, dict(pct=-4, vr=1.0)),
            ('满仓猛干', 9.0, 9.6, 10.2, 8.0, 11.0, dict(pct=-4, vr=1.0)),
        ]:
            r = signals.price_verdict(script[0], script[1], script[2], script[3],
                                      script[4], script[5], **script[6])
            self.assertIn(r['tag'], ('stop', 'tp1', 'chase_abort', 'over_buy',
                                     'zone_full', 'zone_light', 'zone_heavy_down',
                                     'zone_weak', 'below_zone', 'watch', 'overheat_block',
                                     'level_block'))
            self.assertIn(r['verdict'], ('满仓猛干', '轻仓尝试', '观望', '立即止损'))
            self.assertIsInstance(r['reasons'], list)


class TestTempDb(unittest.TestCase):
    """临时 SQLite：验证默认设置 / 迁移 / market_temp / screen 主榜过滤。"""

    def test_defaults_and_migrate(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'q.db')
            db = qdb.init_db(p) if hasattr(qdb, 'init_db') else None
            try:
                db = qdb.get_conn(p) if db is None else db
            except TypeError:
                db = qdb.get_conn()
            if db is None:
                self.skipTest('quantdb 连接接口不匹配')
            try:
                s = qdb.DEFAULT_SETTINGS
                self.assertEqual(s['thr_full_score'], '25')
                self.assertEqual(s['thr_light_score'], '15')
                self.assertEqual(s['thr_full_rr'], '0.30')
                self.assertEqual(s['thr_light_rr'], '0.25')
                self.assertEqual(s['screen_top_n'], '5')
                self.assertEqual(s['pos_full_pct'], '30')
                self.assertEqual(s['pos_light_pct'], '15')
                self.assertEqual(s['screen_big_day_min'], '0')
                self.assertEqual(s['trailing_stop'], '0')
                self.assertEqual(s['regime_temp_min'], '55')
                self.assertEqual(s['regime_zbr_min'], '23.9')
                # 新库：v41 一次性迁移标记已写入，重启不会把手调值改回去
                db.execute("UPDATE settings SET value='82' WHERE key='thr_full_score'")
                db.execute("UPDATE settings SET value='10' WHERE key='screen_top_n'")
                db.commit(); db.close()
                qdb._INITED.pop(p, None)
                db = qdb.get_conn(p)
                self.assertEqual(qdb.get_setting(db, 'thr_full_score'), '82')
                self.assertEqual(qdb.get_setting(db, 'screen_top_n'), '10')
            finally:
                try:
                    db.close()
                except Exception:
                    pass

    def test_v3_settings_migration(self):
        """回放线上 v3 的 11 个旧默认：v4.1 迁移必须全部改正，且只跑一次。"""
        import sqlite3
        old = {
            'thr_full_score': '82', 'thr_light_score': '60', 'thr_full_rr': '1.4',
            'thr_light_rr': '0.9', 'pos_full_pct': '100', 'pos_light_pct': '50',
            'screen_big_day_min': '5', 'screen_top_n': '10', 'trailing_stop': '1.0',
        }
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'v3.db')
            c = sqlite3.connect(p)
            c.execute('CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT)')
            c.executemany('INSERT INTO settings VALUES(?,?)', list(old.items()))
            c.commit(); c.close()
            db = qdb.get_conn(p)
            try:
                s = {r['key']: r['value'] for r in db.execute('SELECT key,value FROM settings')}
                self.assertEqual(s['thr_full_score'], '25')
                self.assertEqual(s['thr_light_score'], '15')
                self.assertEqual(s['thr_full_rr'], '0.30')
                self.assertEqual(s['thr_light_rr'], '0.25')
                self.assertEqual(s['pos_full_pct'], '30')
                self.assertEqual(s['pos_light_pct'], '15')
                self.assertEqual(s['screen_big_day_min'], '0')
                self.assertEqual(s['screen_top_n'], '5')
                self.assertEqual(s['trailing_stop'], '0')
                # 手工改成其它值后重连（新进程）应保留
                db.execute("UPDATE settings SET value='82' WHERE key='thr_full_score'")
                db.execute("UPDATE settings SET value='10' WHERE key='screen_top_n'")
                db.commit()
            finally:
                db.close()
            qdb._INITED.pop(p, None)
            db = qdb.get_conn(p)
            try:
                self.assertEqual(qdb.get_setting(db, 'thr_full_score'), '82')
                self.assertEqual(qdb.get_setting(db, 'screen_top_n'), '10')
            finally:
                db.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)

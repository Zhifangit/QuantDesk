# -*- coding: utf-8 -*-
"""auction 竞价判定测试（v3：薄封装 auction_verdict 内部走 signals.price_verdict）

覆盖：旧签名兼容、verdict 词表映射（出手/谨慎出手/观望）、量能未知不得给出手、
越沿追强、gap≥追高上限、盘后闸门 _gates_ok、映射函数 _map_signals。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import auction
import signals

THR_LO, THR_HI, THR_VOL = 2.0, 7.0, 1.0     # 高开2%~7%，竞价额/前日额≥1.0=达标


def test_in_zone_volume_ok_is_buy():
    v, tag = auction.auction_verdict(0.5, True, False, 1.2, THR_LO, THR_HI, THR_VOL)
    assert (v, tag) == ('出手', 'in_zone')


def test_in_zone_volume_weak_is_cautious():
    v, tag = auction.auction_verdict(0.5, True, False, 0.5, THR_LO, THR_HI, THR_VOL)
    assert (v, tag) == ('谨慎出手', 'in_zone')


def test_in_zone_volume_unknown_never_says_buy():
    """量能未知（vr=None）时 price_verdict 不给 zone_full → 不得给「出手」"""
    v, tag = auction.auction_verdict(0.5, True, False, None, THR_LO, THR_HI, THR_VOL)
    assert v == '谨慎出手' and tag == 'in_zone'


def test_over_buy_never_says_buy_without_volume():
    """越买区上沿：缩量/量能未知时不得给「出手/谨慎出手」"""
    v, tag = auction.auction_verdict(2.0, False, True, None, THR_LO, THR_HI, THR_VOL)
    assert v == '观望' and tag == 'over_buy_novol'
    v, tag = auction.auction_verdict(3.0, False, True, 0.8, THR_LO, THR_HI, THR_VOL)
    assert v == '观望' and tag == 'over_buy_novol'


def test_over_buy_with_volume_is_chase_light():
    v, tag = auction.auction_verdict(3.0, False, True, 1.5, THR_LO, THR_HI, THR_VOL)
    assert (v, tag) == ('谨慎出手', 'over_buy_vol')


def test_gap_over_upper_limit_is_watch():
    v, tag = auction.auction_verdict(7.5, False, True, 0.05, THR_LO, THR_HI, THR_VOL)
    assert (v, tag) == ('观望', 'gap_hi')


def test_flat_and_low_open():
    v, tag = auction.auction_verdict(0.5, False, False, None, THR_LO, THR_HI, THR_VOL)
    assert v == '观望' and tag == 'flat'
    v, tag = auction.auction_verdict(-3.0, False, False, None, THR_LO, THR_HI, THR_VOL)
    assert v == '观望' and tag == 'low'


def test_wrapper_delegates_to_signals():
    """薄封装确实走 signals.price_verdict：同场景直接调用结果一致"""
    r = signals.price_verdict('满仓猛干', 100.5, 100.0, 101.0, 90.0, 110.0,
                              pct=1.0, vr=1.2, vr_ok=THR_VOL, vr_strong=THR_VOL,
                              gates_ok=True)
    assert r['tag'] == 'zone_full' and r['verdict'] == '满仓猛干'
    v, tag = auction.auction_verdict(0.5, True, False, 1.2, THR_LO, THR_HI, THR_VOL)
    assert (v, tag) == ('出手', 'in_zone')


def test_gates_ok_from_features():
    """盘后闸门：score_raw>=thr 且 conf_band[1]>=85 且 mkt_adj>-6；取不到→False"""
    c = dict(features='{"conf_band": [85, 100]}', score_raw=90.0, mkt_adj=-2.0)
    assert auction._gates_ok(c, 85) is True
    assert auction._gates_ok(dict(c, features='{"conf_band": [70, 84]}'), 85) is False  # 成立两条最多轻仓
    assert auction._gates_ok(dict(c, score_raw=80.0), 85) is False      # 分数不够
    assert auction._gates_ok(dict(c, mkt_adj=-6.0), 85) is False        # 大盘极弱
    assert auction._gates_ok(dict(c, features='{"conf_band": [40, 69]}'), 85) is False
    assert auction._gates_ok(dict(c, features=None), 85) is False       # 取不到→False
    assert auction._gates_ok(dict(c, features='{bad json'), 85) is False
    assert auction._gates_ok(dict(c, score_raw=None), 85) is False


def test_map_signals_wording():
    """verdict 词表映射：zone_full→出手；zone_light/over_buy追强→谨慎出手；其余→观望"""
    m = auction._map_signals
    assert m({'tag': 'zone_full', 'verdict': '满仓猛干'}) == '出手'
    assert m({'tag': 'zone_light', 'verdict': '轻仓尝试'}) == '谨慎出手'
    assert m({'tag': 'over_buy', 'verdict': '轻仓尝试'}) == '谨慎出手'
    assert m({'tag': 'over_buy', 'verdict': '观望'}) == '观望'
    for tag in ('stop', 'tp1', 'zone_heavy_down', 'zone_weak', 'below_zone', 'watch'):
        assert m({'tag': tag, 'verdict': '观望'}) == '观望'


if __name__ == '__main__':
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('PASS', name)
    print(f'\n{n} 个用例全部通过')
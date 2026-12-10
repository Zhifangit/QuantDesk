# -*- coding: utf-8 -*-
"""auction.auction_verdict 纯函数测试（v2.2：越买区上沿不再给"出手"）"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import auction

THR_LO, THR_HI, THR_VOL = 2.0, 7.0, 0.01     # 高开2%~7%，竞价量≥前日1%


def test_back_into_zone_is_buy():
    v, tag = auction.auction_verdict(0.5, True, False, 0.02, *[THR_LO, THR_HI, THR_VOL])
    assert (v, tag) == ('出手', 'in_zone')
    v, tag = auction.auction_verdict(0.5, True, False, 0.002, *[THR_LO, THR_HI, THR_VOL])
    assert v == '谨慎出手' and tag == 'in_zone'


def test_over_buy_never_says_buy_without_volume():
    """高开2%必然越过 buy_hi(=昨收×1.005)：缩量/量能未知时不得给"出手/谨慎出手" """
    v, tag = auction.auction_verdict(2.0, False, True, None, *[THR_LO, THR_HI, THR_VOL])
    assert v == '观望' and tag == 'over_buy_novol'
    v, tag = auction.auction_verdict(3.0, False, True, 0.002, *[THR_LO, THR_HI, THR_VOL])
    assert v == '观望' and tag == 'over_buy_novol'


def test_over_buy_with_volume_is_light_only():
    v, tag = auction.auction_verdict(3.0, False, True, 0.05, *[THR_LO, THR_HI, THR_VOL])
    assert v == '谨慎出手' and tag == 'over_buy_vol'


def test_gap_over_upper_limit_is_watch():
    v, tag = auction.auction_verdict(7.5, False, True, 0.05, *[THR_LO, THR_HI, THR_VOL])
    assert v == '观望' and tag == 'gap_hi'


def test_flat_and_low_open():
    v, tag = auction.auction_verdict(0.5, False, False, None, *[THR_LO, THR_HI, THR_VOL])
    assert v == '观望' and tag == 'flat'
    v, tag = auction.auction_verdict(-3.0, False, False, None, *[THR_LO, THR_HI, THR_VOL])
    assert v == '观望' and tag == 'low'


if __name__ == '__main__':
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('PASS', name)
    print(f'\n{n} 个用例全部通过')

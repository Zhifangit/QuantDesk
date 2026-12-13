# -*- coding: utf-8 -*-
"""盘中实时大盘修正：engine.intraday_market_cap + live_market 解析（离线）"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import engine
import live_market


def test_intraday_market_cap():
    assert engine.intraday_market_cap('满仓猛干', -2.0) == '观望'
    assert engine.intraday_market_cap('轻仓尝试', -2.0) == '观望'
    assert engine.intraday_market_cap('满仓猛干', -1.0) == '轻仓尝试'
    assert engine.intraday_market_cap('轻仓尝试', -1.0) == '轻仓尝试'   # 轻仓不降
    assert engine.intraday_market_cap('满仓猛干', -0.3) == '满仓猛干'
    assert engine.intraday_market_cap('满仓猛干', +1.2) == '满仓猛干'
    assert engine.intraday_market_cap('观望', -2.0) == '观望'
    assert engine.intraday_market_cap('立即止损', -2.0) == '立即止损'
    assert engine.intraday_market_cap('满仓猛干', None) == '满仓猛干'


def test_index_now_returns_none_when_network_fails():
    import urllib.request
    old = urllib.request.urlopen
    try:
        def boom(*a, **k):
            raise OSError('offline')
        urllib.request.urlopen = boom
        assert live_market.index_now() is None
    finally:
        urllib.request.urlopen = old


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_')]
    for fn in fns:
        fn()
        print('ok', fn.__name__)
    print(f'{len(fns)} cases passed')

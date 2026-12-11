# -*- coding: utf-8 -*-
"""signals.price_verdict / zone_pos 纯函数测试（三模块重构：统一价格判定）"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import signals
from signals import BUY_LEVELS, price_verdict, zone_pos

VERDICTS = {'满仓猛干', '轻仓尝试', '观望', '立即止损'}
BL, BH = 10.0, 12.0   # 买区 [10, 12)
SL, TP = 9.0, 14.0    # 止损 / 第一止盈


def _check(r):
    assert set(r) == {'verdict', 'tag', 'action', 'reasons'}, r
    assert r['verdict'] in VERDICTS, r
    assert isinstance(r['reasons'], list) and r['reasons'], r
    return r


def test_zone_pos_basic_and_abnormal():
    assert zone_pos(11.0, 10.0, 12.0) == 0.5
    assert zone_pos(10.0, 10.0, 12.0) == 0.0
    assert zone_pos(12.0, 10.0, 12.0) == 1.0
    assert zone_pos(None, 10.0, 12.0) == 1.0      # 缺数据 → 1.0
    assert zone_pos(11.0, 12.0, 10.0) == 1.0      # 区间颠倒 → 1.0
    assert zone_pos(9.0, 10.0, 12.0) == 0.0       # 越下沿钳到 0


def test_stop_buy_level():
    r = _check(price_verdict('满仓猛干', 8.9, buy_lo=BL, buy_hi=BH, sl=SL))
    assert r['verdict'] == '立即止损' and r['tag'] == 'stop'


def test_stop_non_buy_level_and_holding():
    r = _check(price_verdict('观望档', 8.9, buy_lo=BL, buy_hi=BH, sl=SL))
    assert r['verdict'] == '观望' and r['tag'] == 'stop'
    r2 = _check(price_verdict('轻仓尝试', 8.9, buy_lo=BL, buy_hi=BH, sl=SL, is_holding=True))
    assert r2['verdict'] == '立即止损' and r2['tag'] == 'stop'


def test_tp1_is_watch():
    r = _check(price_verdict('满仓猛干', 14.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP))
    assert r['verdict'] == '观望' and r['tag'] == 'tp1' and '止盈' in r['action']


def test_over_buy_low_volume_is_watch():
    r = _check(price_verdict('满仓猛干', 12.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=2.0, vr=0.8))
    assert r['verdict'] == '观望' and r['tag'] == 'over_buy'


def test_over_buy_strong_full_level_is_light():
    r = _check(price_verdict('满仓猛干', 12.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=2.0, vr=2.0))
    assert r['verdict'] == '轻仓尝试' and r['tag'] == 'over_buy'


def test_zone_full_needs_gates():
    r = _check(price_verdict('满仓猛干', 11.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=3.0, vr=2.0, gates_ok=True))
    assert r['verdict'] == '满仓猛干' and r['tag'] == 'zone_full' and r['action'] == '现价可买'


def test_zone_light_when_gates_fail():
    r = _check(price_verdict('满仓猛干', 11.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=3.0, vr=2.0, gates_ok=False))
    assert r['verdict'] == '轻仓尝试' and r['tag'] == 'zone_light'


def test_zone_heavy_down_is_watch():
    r = _check(price_verdict('满仓猛干', 10.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=-2.0, vr=2.0))
    assert r['verdict'] == '观望' and r['tag'] == 'zone_heavy_down'


def test_below_zone_is_watch():
    r = _check(price_verdict('满仓猛干', 9.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP))
    assert r['verdict'] == '观望' and r['tag'] == 'below_zone' and '取消计划' in r['action']


def test_none_px_is_watch():
    r = _check(price_verdict('满仓猛干', None, buy_lo=BL, buy_hi=BH, sl=SL))
    assert r['verdict'] == '观望'


def test_zone_weak_buy_level_is_light():
    r = _check(price_verdict('轻仓尝试', 10.2, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=-0.5, vr=0.5))
    assert r['verdict'] == '轻仓尝试' and r['tag'] == 'zone_weak'


def test_chase_abort_over_max_chase():
    """超过最高容忍价 max_chase_px → 观望/chase_abort，放弃不追（即使满仓档+放量）"""
    r = _check(price_verdict('满仓猛干', 13.0, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=2.0, vr=2.0, max_chase_px=12.5))
    assert r['verdict'] == '观望' and r['tag'] == 'chase_abort'
    assert '放弃' in r['action'] and '最高容忍' in r['action']
    assert any('最高容忍价' in s for s in r['reasons'])
    # 恰好等于容忍价也放弃（px >= max_chase）
    r2 = _check(price_verdict('满仓猛干', 12.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                              pct=2.0, vr=2.0, max_chase_px=12.5))
    assert r2['verdict'] == '观望' and r2['tag'] == 'chase_abort'


def test_no_max_chase_keeps_original_behavior():
    """未超过（或不传）max_chase_px → 维持原 over_buy/区内行为"""
    # 越买区上沿但未超容忍价：满仓档+上涨+放量 → 轻仓尝试（谨慎追强），同旧行为
    r = _check(price_verdict('满仓猛干', 12.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=2.0, vr=2.0, max_chase_px=13.0))
    assert r['verdict'] == '轻仓尝试' and r['tag'] == 'over_buy'
    # 不传 max_chase_px → 完全旧行为
    r2 = _check(price_verdict('满仓猛干', 12.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                              pct=2.0, vr=2.0))
    assert r2['verdict'] == '轻仓尝试' and r2['tag'] == 'over_buy'
    # 区内不受影响
    r3 = _check(price_verdict('满仓猛干', 11.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                              pct=3.0, vr=2.0, gates_ok=True, max_chase_px=12.5))
    assert r3['verdict'] == '满仓猛干' and r3['tag'] == 'zone_full'


def test_overheat_blocks_zone_light():
    """过热时 zone_light 不给轻仓 → 观望/overheat_block（盘中不追高）"""
    r = _check(price_verdict('满仓猛干', 11.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=3.0, vr=2.0, gates_ok=False, overheat=True))
    assert r['verdict'] == '观望' and r['tag'] == 'overheat_block'
    assert '过热不追' in r['action']
    assert any('过热：盘中不追高' in s for s in r['reasons'])


def test_overheat_blocks_zone_weak():
    """过热时 zone_weak 也不给轻仓"""
    r = _check(price_verdict('轻仓尝试', 10.2, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=-0.5, vr=0.5, overheat=True))
    assert r['verdict'] == '观望' and r['tag'] == 'overheat_block'
    assert any('过热：盘中不追高' in s for s in r['reasons'])


def test_cur_level_block_zone_light():
    """盘后终档为观望 → 盘中 zone_light 不给轻仓 → level_block"""
    r = _check(price_verdict('满仓猛干', 11.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=3.0, vr=2.0, gates_ok=False, cur_level='观望'))
    assert r['verdict'] == '观望' and r['tag'] == 'level_block'
    assert '原档位不支持买入' in r['action']


def test_cur_level_block_zone_weak():
    """盘后终档为观望 → zone_weak 也不给轻仓"""
    r = _check(price_verdict('轻仓尝试', 10.2, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=-0.5, vr=0.5, cur_level='观望'))
    assert r['verdict'] == '观望' and r['tag'] == 'level_block'


def test_cur_level_buy_level_not_blocked():
    """原档位是买入档 → 不拦截，维持旧行为"""
    r = _check(price_verdict('满仓猛干', 11.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=3.0, vr=2.0, gates_ok=False, cur_level='满仓猛干'))
    assert r['verdict'] == '轻仓尝试' and r['tag'] == 'zone_light'


def test_new_params_default_keep_old_behavior():
    """不传 cur_level/overheat → 与旧行为完全一致"""
    r = _check(price_verdict('满仓猛干', 11.5, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                             pct=3.0, vr=2.0, gates_ok=False))
    assert r['verdict'] == '轻仓尝试' and r['tag'] == 'zone_light'
    r2 = _check(price_verdict('轻仓尝试', 10.2, buy_lo=BL, buy_hi=BH, sl=SL, tp1=TP,
                              pct=-0.5, vr=0.5))
    assert r2['verdict'] == '轻仓尝试' and r2['tag'] == 'zone_weak'


if __name__ == '__main__':
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('PASS', name)
    print(f'\n{n} 个用例全部通过')
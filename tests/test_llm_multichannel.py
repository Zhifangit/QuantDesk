# -*- coding: utf-8 -*-
"""v4 多通道/兜底/稳健JSON 回归测试（合并 WorkBuddy 云端 v3 架构）

跑法：python -m pytest tests/test_llm_multichannel.py -q
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import basalt_brain as bb
import engine


# ---------- _extract_json：贪婪正则陷阱 ----------

def test_extract_json_skips_broken_example():
    # 示例带尾逗号（非法 JSON）→ raw_decode 跳过，取到后面的真答案
    txt = '示例：{"view":"乐观",} 我的答案：{"view":"中性","confidence":55}'
    obj = bb._extract_json(txt)
    assert obj is not None and obj['view'] == '中性' and obj['confidence'] == 55


def test_extract_json_first_valid_wins():
    txt = '{"view":"乐观"} 然后 {"view":"中性"}'
    obj = bb._extract_json(txt)
    assert obj['view'] == '乐观'


def test_extract_json_trailing_text():
    txt = '{"view":"悲观","confidence":30} 以上。'
    obj = bb._extract_json(txt)
    assert obj is not None and obj['view'] == '悲观'


def test_extract_json_none():
    assert bb._extract_json('没有花括号') is None
    assert bb._extract_json('') is None


# ---------- 占位符 Key 识别 ----------

def test_api_key_placeholder():
    assert bb._api_key('在这里填你的Key') == ''
    assert bb._api_key('sk-xxx') == ''
    assert bb._api_key('sk-real123') == 'sk-real123'


# ---------- formula_view：档位与提示词同源 ----------

def _f(bull=True, vr=1.5, pct=2.0, rsi6=50, pos60=0.5):
    return dict(close=10.0, ma5=9.8, ma10=9.6, ma20=9.4, ma60=9.0,
                ma_bull=bull, vol_ratio=vr, pct_chg=pct, rsi6=rsi6,
                pos_in_60d=pos60, pos_in_250d=0.5, ma20_dev=6.0,
                macd_hist=0.5, hist_expand=True, dif=0.3, dea=0.1,
                chg20=10.0, hi20=10.5, hi60=11.0)


def test_formula_view_conf_in_band():
    f = _f()
    view, conf, why = bb.formula_view(f)
    ab = engine.allowed_bands(f)
    assert any(lo - 1 <= conf <= hi + 1 for lo, hi in ab['bands']), (conf, ab)
    assert view in ('乐观', '中性', '悲观')


def test_formula_view_overheat_pessimistic():
    f = _f(rsi6=85, pos60=0.96)
    view, conf, why = bb.formula_view(f)
    assert view == '悲观'


# ---------- fallback_result：保守兜底，绝不升级 ----------

def test_fallback_never_upgrades():
    f = _f()  # 三共振全中 → formula_view 会给乐观
    bj = bb.fallback_result(f, reason='测试')
    assert bj['view'] == '中性'
    assert bj['confidence'] <= 65
    assert bj['fallback'] == 1
    assert bj['model'] == bb.FORMULA_MODEL


def test_fallback_parse_error_flag():
    bj = bb.fallback_result(_f(), reason='坏JSON', parse_error=1, raw_text='[{坏}')
    assert bj['parse_error'] == 1


# ---------- describe / 通道摊平 ----------

def test_describe_shape():
    d = bb.describe()
    assert 'providers' in d and 'usage' in d and 'prompt_version' in d
    assert d['url']  # 默认通道存在


def test_endpoints_default_local():
    eps = bb._endpoints()
    assert eps[0]['url'].startswith('http')


# ---------- spot 时段标签 ----------

def test_snap_tag_format():
    import datalayer
    tag = datalayer._snap_tag()
    assert '|' in tag and len(tag.split('|')[1]) <= 6
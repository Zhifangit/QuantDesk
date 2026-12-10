# -*- coding: utf-8 -*-
"""风险标签（任务 C）：读 ext_json 扩展数据 → 预警标签列表。

build(db) → list[dict(tag, level, text)]，纯读库、不发网络请求、不抛异常；
数据缺失返回 []。标签来源：
- 龙虎榜预警：score._lhb_warn 为 True
- 散户情绪极端：sentiment.score100 <= -60（恐慌/反向）或 >= 60（亢奋/反向）
- 期指贴水扩大：basis_conv.sign > 0 且 improve_pt < 0
- 今日事件：event_cal.today 第一条高影响事件
"""
import eypai


def _num(v):
    try:
        return float(v)
    except Exception:
        return None


def _lhb(db, out):
    sc = eypai.get_ext(db, 'score')
    if isinstance(sc, dict) and sc.get('_lhb_warn'):
        out.append(dict(tag='龙虎榜预警', level='warn', text='有龙虎榜/资金异动预警'))


def _sentiment(db, out):
    s = eypai.get_ext(db, 'sentiment')
    if not isinstance(s, dict):
        return
    v = _num(s.get('score100'))
    if v is None:
        return
    if v <= -60:
        out.append(dict(tag='散户情绪恐慌', level='info', text='反向参考：恐慌至极可能是底部区'))
    elif v >= 60:
        out.append(dict(tag='散户情绪亢奋', level='warn', text='反向参考：亢奋区注意退潮'))


def _basis(db, out):
    b = eypai.get_ext(db, 'basis_conv')
    if not isinstance(b, dict):
        return
    sign = _num(b.get('sign'))
    imp = _num(b.get('improve_pt'))
    if sign is not None and imp is not None and sign > 0 and imp < 0:
        out.append(dict(tag='期指贴水扩大', level='warn',
                        text=f'期指贴水扩大(sign={sign:g}, improve_pt={imp:g})，注意对冲成本'))


def _is_high_impact(e):
    """event_cal 的 impact 是日期字符串，重要度在 imp(数字，5=最高)；兼容旧字段"""
    if not isinstance(e, dict):
        return False
    imp = e.get('imp')
    v = _num(imp)
    if v is not None:
        return v >= 3
    im = e.get('impact')
    if isinstance(im, bool):
        return im
    v = _num(im)
    if v is not None:
        return v >= 2
    s = str(im or '')
    return '高' in s or s.lower() == 'high'


def _events(db, out):
    ev = eypai.get_ext(db, 'event_cal')
    today = ev.get('today') if isinstance(ev, dict) else None
    if not isinstance(today, list):
        return
    for e in today:
        if _is_high_impact(e):
            title = str(e.get('title') or e.get('name') or '') if isinstance(e, dict) else str(e)
            out.append(dict(tag='今日事件', level='info', text=title or '今日有高影响事件'))
            return


def build(db):
    """→ list[dict(tag,level,text)]；数据缺失返回 []，任何一路失败跳过不抛异常"""
    out = []
    for fn in (_lhb, _sentiment, _basis, _events):
        try:
            fn(db, out)
        except Exception:
            pass
    return out
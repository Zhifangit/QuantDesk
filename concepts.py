# -*- coding: utf-8 -*-
"""概念标签：同花顺概念成分（concept_member 表，自动同步）+ data/concepts.json（手工补充）

labels_of(db, code) → ['机器人', '减速器', ...]（最多 4 个，热门概念优先）
"""
import io
import json
import os
import re

BASE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(BASE, 'data', 'concepts.json')

# 概念展示优先级（越靠前越先展示）
PRIORITY = (
    '机器人', '人形机器人', '减速器', '丝杠', '存储', 'CPO', '光模块', '算力租赁',
    '算力', '半导体', '芯片', '光刻机', '先进封装', '固态电池', '锂电池', '低空经济',
    '飞行汽车', '数据要素', '稳定币', '数字货币', '跨境支付', '创新药', 'AI',
    '大模型', '信创', '军工', '黄金', '稀土', '核电', '船舶', '光伏', '储能',
    '白酒', '消费电子', '智能驾驶', '汽车零部件', '商业航天', '卫星',
)
_CACHE = {'key': None, 'by_code': {}}


def _norm(s):
    return re.sub(r'\s+', '', str(s or '')).replace('\u3000', '')


def load():
    if not os.path.exists(PATH):
        return {'concepts': {}}
    try:
        with io.open(PATH, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {'concepts': {}}


def _build(db):
    mtime = os.path.getmtime(PATH) if os.path.exists(PATH) else 0
    try:
        row = db.execute('SELECT COUNT(*) n FROM concept_member').fetchone()
        n_mem = row['n'] if row else 0
    except Exception:
        n_mem = 0
    key = (mtime, n_mem)
    if _CACHE['key'] == key:
        return _CACHE['by_code']
    by_code = {}
    try:
        for r in db.execute('SELECT concept, code FROM concept_member'):
            by_code.setdefault(str(r['code']), []).append(str(r['concept']))
    except Exception:
        pass
    # 手工 JSON 补充（名称→代码；key 为 6 位数字时直接当代码用）
    data = load()
    name2code = {}
    for tb in ('codes', 'spot'):
        try:
            for r in db.execute(f'SELECT code, name FROM {tb}'):
                nm = _norm(r['name'])
                if nm:
                    name2code.setdefault(nm, str(r['code']))
        except Exception:
            pass
    for concept, members in (data.get('concepts') or {}).items():
        if not isinstance(members, dict):
            continue
        for raw_name in members:
            nm = _norm(raw_name)
            if re.fullmatch(r'\d{6}', nm):
                code = nm  # 6 位代码 key，跳过名称解析
            else:
                code = name2code.get(nm)
            if code:
                lst = by_code.setdefault(code, [])
                if concept not in lst:
                    lst.append(concept)
    _CACHE['key'] = key
    _CACHE['by_code'] = by_code
    return by_code


def _order(concepts):
    pri = {c: i for i, c in enumerate(PRIORITY)}
    return sorted(dict.fromkeys(concepts), key=lambda c: (pri.get(c, 999), c))


def labels_of(db, code, limit=4):
    """→ list[str]；最多 limit 个，热门优先"""
    try:
        lst = _build(db).get(str(code)) or []
    except Exception:
        return []
    return _order(lst)[:limit]


def tags_of(db, code):
    """→ list[dict(concept, note, name)]（兼容旧接口；note/name 留空）"""
    return [dict(concept=c, note='', name='') for c in labels_of(db, code, limit=8)]


def stats(db):
    try:
        s = db.execute('SELECT COUNT(DISTINCT concept) c, COUNT(*) n FROM concept_member').fetchone()
        concepts, rows = (s['c'], s['n']) if s else (0, 0)
    except Exception:
        concepts, rows = 0, 0
    return dict(concepts=concepts, rows=rows, manual_concepts=len(load().get('concepts') or {}))

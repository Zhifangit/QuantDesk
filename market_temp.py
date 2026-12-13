# -*- coding: utf-8 -*-
"""市场温度计（任务 B，12-11）：大盘情绪综合分 0~100 + 档位 + 建议

口径（规格 docs/eypai增强_规格.md 任务 B）：
- 基础六项全部来自 emo_daily 最近 260 日分位/比值：
  涨跌家数比 20 / 涨停-跌停差分位 20 / 连板高度(maxboard)分位 20 /
  炸板率(zbr)低分位反向 15 / 成交额(amt)分位 15 / 连板家数(lb)分位 10
- ext_json 补充（可用则用，缺数据跳过并归一）：
  mainline.market 的 zt_count/lianban/max_h 顶替 emo_daily 对应缺失值；
  sentiment.score100 作为额外一项（权重 10，线性映射到 0~100）。
- level：≥70 强 / 50~70 健康 / 30~50 偏弱 / <30 冰点
- advice：冰点=禁止新开仓、偏弱=只轻仓、健康=正常、强=可正常/警惕追高

进程内缓存 key=emo_daily 最后日期：候选池逐只调用时不重复算。
纯读库，不发网络请求。
"""
import eypai

# (名称, 权重)；情绪项为 ext_json 补充项
W_RED, W_ZTDT, W_MB, W_ZBR, W_AMT, W_LB, W_SENT = 20, 20, 20, 15, 15, 10, 10

_CACHE = {'key': None, 'val': None}


def _f(x):
    try:
        v = float(x)
        return v if v == v else None      # NaN → None
    except (TypeError, ValueError):
        return None


def _pct(vals, v):
    """v 在历史 vals 中的分位 0~100（≤v 占比）；无历史返回 None"""
    vs = [x for x in vals if x is not None]
    if not vs:
        return None
    return 100.0 * sum(1 for x in vs if x <= v) / len(vs)


def _clamp(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


def _coalesce(*xs):
    """依次取第一个非 None（emo_daily 缺失用 mainline 顶替的统一写法）。多处调用统一走这里。"""
    for x in xs:
        if x is not None:
            return x
    return None


def _hist_pct(hist, key, v):
    """hist[key] 序列中 v 的分位；取不到返回 None。多处调用统一走这里。"""
    return _pct([_f(h.get(key)) for h in hist], v)


def compute(db):
    """市场温度计 → dict(score, level, parts, advice, data_date, note)

    data_date 是情绪数据的交易日（eypai 情绪/主线/散户情绪都只在收盘后更新），
    盘中调用拿到的是上一交易日收盘数据——所以盘中只用于「不给满仓」，不用于「冰点禁买」。
    """
    try:
        last_date = db.execute('SELECT MAX(date) FROM emo_daily').fetchone()[0]
    except Exception:
        last_date = None
    key = last_date or ('empty',)
    if _CACHE['key'] == key and _CACHE['val'] is not None:
        return dict(_CACHE['val'])

    try:
        hist = [dict(x) for x in db.execute(
            'SELECT red,green,zt,dt,zbr,lb,maxboard,amt FROM emo_daily '
            'ORDER BY date DESC LIMIT 260').fetchall()]
    except Exception:
        hist = []
    last = hist[0] if hist else {}
    try:
        _extd = [r[0] for r in db.execute(
            'SELECT MAX(date) FROM ext_json GROUP BY name').fetchall()]
        _cand = [d for d in ([last_date] + _extd) if d]
        data_date = max(_cand) if _cand else None
    except Exception:
        data_date = last_date
    note = (f'基于 {data_date} 收盘情绪（盘中不更新）' if data_date else '暂无情绪数据')
    main = ((eypai.get_ext(db, 'mainline') or {}).get('market')) or {}
    senti = eypai.get_ext(db, 'sentiment') or {}

    raw = []   # (名称, 权重, 0~100 分)

    def add(name, w, s):
        if s is not None:
            raw.append((name, w, _clamp(s)))

    # ① 涨跌家数比 red/(red+green) ×100
    red, green = _f(last.get('red')), _f(last.get('green'))
    if red is not None and green is not None and (red + green) > 0:
        add('涨跌家数比', W_RED, red / (red + green) * 100.0)
    # ② 涨停-跌停差 分位（zt 缺失用 mainline.zt_count 顶替）
    zt = _coalesce(_f(last.get('zt')), _f(main.get('zt_count')))
    dt = _f(last.get('dt'))
    if zt is not None:
        diffs = [(_f(h.get('zt')) - _f(h.get('dt'))) for h in hist
                 if _f(h.get('zt')) is not None and _f(h.get('dt')) is not None]
        add('涨停-跌停差', W_ZTDT, _pct(diffs, zt - (dt or 0.0)))
    # ③ 连板高度 maxboard 分位（缺失用 mainline.max_h 顶替）
    mb = _coalesce(_f(last.get('maxboard')), _f(main.get('max_h')))
    if mb is not None:
        add('连板高度', W_MB, _hist_pct(hist, 'maxboard', mb))
    # ④ 炸板率 zbr 低分位（反向：分位越低越好）
    zbr = _f(last.get('zbr'))
    if zbr is not None:
        p = _hist_pct(hist, 'zbr', zbr)
        if p is not None:
            add('炸板率(反向)', W_ZBR, 100.0 - p)
    # ⑤ 成交额 amt 分位
    amt = _f(last.get('amt'))
    if amt is not None:
        add('成交额', W_AMT, _hist_pct(hist, 'amt', amt))
    # ⑥ 连板家数 lb 分位（缺失用 mainline.lianban 顶替）
    lb = _coalesce(_f(last.get('lb')), _f(main.get('lianban')))
    if lb is not None:
        add('连板家数', W_LB, _hist_pct(hist, 'lb', lb))
    # ⑦ 散户情绪 score100（−100~+100 → 0~100）
    s100 = _f(senti.get('score100'))
    if s100 is not None:
        add('散户情绪', W_SENT, (s100 + 100.0) / 2.0)

    tw = sum(w for _, w, _ in raw)
    if not raw or tw <= 0:
        val = dict(score=0.0, level='冰点', parts=[], advice='禁止新开仓',
                   data_date=data_date, note=note)
    else:
        score = sum(w * s for _, w, s in raw) / tw
        parts = [(name, round(w * s / tw, 2)) for name, w, s in raw]
        if score >= 70:
            level, advice = '强', '可正常/警惕追高'
        elif score >= 50:
            level, advice = '健康', '正常'
        elif score >= 30:
            level, advice = '偏弱', '只轻仓'
        else:
            level, advice = '冰点', '禁止新开仓'
        val = dict(score=round(score, 1), level=level, parts=parts, advice=advice,
                   data_date=data_date, note=note)
    _CACHE['key'] = key
    _CACHE['val'] = val
    return dict(val)


def invalidate():
    """清缓存（测试/数据重建后用）"""
    _CACHE['key'] = None
    _CACHE['val'] = None
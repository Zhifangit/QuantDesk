# -*- coding: utf-8 -*-
"""市场温度计 v4.0：大盘情绪综合分 0~100 + 档位 + 建议（regime 闸的环境输入）

口径（与研究回测 backtest_live.market_temp_history / qd_data.market_temp_history 完全一致）：
- 只用 emo_daily 全历史 expanding 分位（只用截至当日的历史，无前视），六项加权后按权重和归一：
  涨跌家数比 red/(red+green)*100  权重 0.20
  涨停-跌停差(z t-d t) 分位        权重 0.15
  连板高度 maxboard 分位          权重 0.12
  炸板率 zbr 低分位（反向）         权重 0.10
  成交额 amt 分位                 权重 0.13
  连板家数 lb 分位                权重 0.10
- 每一项历史样本 len>20 才计入；无数据回退 50.0
- 不再使用 ext_json 的 sentiment / mainline 顶替（v3 旧口径），避免与回测口径漂移
- 返回 dict(score, temp, zbr, level, parts, advice, data_date, note)：
  temp = score（同值，语义化别名）；zbr = 最后一日炸板率（regime 闸 zbr>=23.9 用）
- level：≥70 强 / 55~70 健康 / 40~55 偏弱 / <40 冰点
- advice 对齐 v4 regime 闸（temp>=55 且 zbr>=23.9 才可做反转）：
  强=可正常（反转可做，警惕追高） / 健康=正常（反转可做） /
  偏弱=观望（temp<55 不满足 regime，不开新仓） / 冰点=禁止新开仓

进程内缓存 key=emo_daily 最后日期：候选池逐只调用时不重复算。
纯读库，不发网络请求。
"""
import eypai  # noqa: F401  （保留导入，兼容外部对 market_temp.eypai 的引用）

# (名称, 权重)；v4 口径与研究回测一致，无 sentiment 项
W_RED, W_ZTDT, W_MB, W_ZBR, W_AMT, W_LB = 0.20, 0.15, 0.12, 0.10, 0.13, 0.10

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
    """依次取第一个非 None。保留以兼容旧调用。"""
    for x in xs:
        if x is not None:
            return x
    return None


def compute(db):
    """市场温度计 → dict(score, temp, zbr, level, parts, advice, data_date, note)

    data_date 是情绪数据的交易日（emo_daily 收盘后更新）；盘中调用拿到的是上一交易日收盘值。
    """
    try:
        last_date = db.execute('SELECT MAX(date) FROM emo_daily').fetchone()[0]
    except Exception:
        last_date = None
    key = last_date or ('empty',)
    if _CACHE['key'] == key and _CACHE['val'] is not None:
        return dict(_CACHE['val'])

    try:
        rows = db.execute(
            'SELECT date,red,green,zt,dt,zbr,lb,maxboard,amt FROM emo_daily '
            'ORDER BY date ASC').fetchall()
        hist = [dict(x) for x in rows]
    except Exception:
        hist = []
    last = hist[-1] if hist else {}
    try:
        _extd = [r[0] for r in db.execute(
            'SELECT MAX(date) FROM ext_json GROUP BY name').fetchall()]
        _cand = [d for d in ([last_date] + _extd) if d]
        data_date = max(_cand) if _cand else None
    except Exception:
        data_date = last_date
    note = (f'基于 {data_date} 收盘情绪（盘中不更新）' if data_date else '暂无情绪数据')

    # 预先转换各列为 float 列表（全历史，expanding 分位）
    def _col(k):
        return [_f(h.get(k)) for h in hist]

    c_red, c_green = _col('red'), _col('green')
    c_zt, c_dt = _col('zt'), _col('dt')
    c_zbr, c_lb, c_mb, c_amt = _col('zbr'), _col('lb'), _col('maxboard'), _col('amt')
    n = len(hist)
    raw = []   # (名称, 权重, 0~100 分)

    def add(name, w, s):
        if s is not None:
            raw.append((name, w, _clamp(s)))

    # ① 涨跌家数比 red/(red+green)*100（不依赖历史）
    red, green = c_red[-1] if n else None, c_green[-1] if n else None
    if red is not None and green is not None and (red + green) > 0:
        add('涨跌家数比', W_RED, red / (red + green) * 100.0)
    # ② 涨停-跌停差 expanding 分位
    if n and c_zt[-1] is not None:
        diffs = [a - b for a, b in zip(c_zt, c_dt) if a is not None and b is not None]
        if len(diffs) > 20:
            cur = c_zt[-1] - (c_dt[-1] or 0.0)
            add('涨停-跌停差', W_ZTDT, _pct(diffs, cur))
    # ③ 连板高度 maxboard 分位
    if n and c_mb[-1] is not None:
        vs = [x for x in c_mb if x is not None]
        if len(vs) > 20:
            add('连板高度', W_MB, _pct(vs, c_mb[-1]))
    # ④ 炸板率 zbr 低分位（反向：分位越低越好）
    if n and c_zbr[-1] is not None:
        vs = [x for x in c_zbr if x is not None]
        if len(vs) > 20:
            p = _pct(vs, c_zbr[-1])
            if p is not None:
                add('炸板率(反向)', W_ZBR, 100.0 - p)
    # ⑤ 成交额 amt 分位
    if n and c_amt[-1] is not None:
        vs = [x for x in c_amt if x is not None]
        if len(vs) > 20:
            add('成交额', W_AMT, _pct(vs, c_amt[-1]))
    # ⑥ 连板家数 lb 分位
    if n and c_lb[-1] is not None:
        vs = [x for x in c_lb if x is not None]
        if len(vs) > 20:
            add('连板家数', W_LB, _pct(vs, c_lb[-1]))

    zbr_last = c_zbr[-1] if n else None
    tw = sum(w for _, w, _ in raw)
    if not raw or tw <= 0:
        val = dict(score=50.0, temp=50.0, zbr=round(zbr_last, 2) if zbr_last is not None else None,
                   level='冰点', parts=[], advice='禁止新开仓',
                   data_date=data_date, note=note)
    else:
        # 缺项时按权重和归一（权重和为全量时即原始加权平均）
        score = sum(w * s for _, w, s in raw) / tw
        parts = [(name, round(w * s / tw, 2)) for name, w, s in raw]
        if score >= 70:
            level, advice = '强', '可正常（反转可做，警惕追高）'
        elif score >= 55:
            level, advice = '健康', '正常（反转可做）'
        elif score >= 40:
            level, advice = '偏弱', '观望（温度<55 不满足 regime，不开新仓）'
        else:
            level, advice = '冰点', '禁止新开仓'
        val = dict(score=round(score, 1), temp=round(score, 1),
                   zbr=round(zbr_last, 2) if zbr_last is not None else None,
                   level=level, parts=parts, advice=advice,
                   data_date=data_date, note=note)
    _CACHE['key'] = key
    _CACHE['val'] = val
    return dict(val)


def invalidate():
    """清缓存（测试/数据重建后用）"""
    _CACHE['key'] = None
    _CACHE['val'] = None


def compute_intraday(db):
    """盘中温度参考值（仅供展示，不参与 regime 开仓判定）。

    上游 emo_daily 收盘后才更新，盘中没有当日情绪。本函数用今日实时 spot 现算
    涨跌家数比/涨停跌停差/成交额分位，连板高度与炸板率暂用昨日值兜底，套用与
    compute() 相同的权重与分位口径给出一个参考温度。不写库、不改缓存、不影响判定。
    返回 dict(score, level, note, is_intraday=True, parts)。
    """
    try:
        rows = db.execute(
            'SELECT date,red,green,zt,dt,zbr,lb,maxboard,amt FROM emo_daily '
            'ORDER BY date ASC').fetchall()
        hist = [dict(x) for x in rows]
    except Exception:
        hist = []
    if not hist:
        return dict(score=None, level='无数据', note='无情绪历史', is_intraday=True)
    last = hist[-1]
    # 今日 spot 现算
    try:
        s = db.execute("""SELECT
              SUM(CASE WHEN pct>0 THEN 1 ELSE 0 END) red,
              SUM(CASE WHEN pct<0 THEN 1 ELSE 0 END) green,
              SUM(CASE WHEN pct>=9.8 THEN 1 ELSE 0 END) zt,
              SUM(CASE WHEN pct<=-9.8 THEN 1 ELSE 0 END) dt,
              SUM(amount) amt, MAX(ts) ts
              FROM spot WHERE data_date=date('now','localtime') AND pct IS NOT NULL""").fetchone()
    except Exception:
        s = None
    if not s or not s['red'] and not s['green']:
        return dict(score=None, level='无实时数据', note='今日无 spot 快照', is_intraday=True)

    raw = []
    parts = {}
    # ① 涨跌家数比（今日实时，权重 W_RED）
    red, green = s['red'] or 0, s['green'] or 0
    v_red = red / (red + green) * 100.0 if (red + green) > 0 else None
    if v_red is not None:
        raw.append((W_RED, _clamp(v_red))); parts['涨跌家数比'] = round(v_red, 1)
    # ② 涨停-跌停差（今日实时 vs 历史分位，权重 W_ZTDT）
    diffs = [_f(h.get('zt')) - _f(h['dt']) for h in hist
             if _f(h.get('zt')) is not None and _f(h.get('dt')) is not None]
    cur_zt = (s['zt'] or 0) - (s['dt'] or 0)
    if len(diffs) > 20:
        p = _pct(diffs, cur_zt)
        if p is not None:
            raw.append((W_ZTDT, p)); parts['涨停跌停差'] = round(p, 1)
    # ③④ 连板高度/炸板率：今日无数据，用昨日分位兜底
    for name, w, key, reverse in (('连板高度', W_MB, 'maxboard', False), ('炸板率', W_ZBR, 'zbr', True)):
        vs = [_f(h.get(key)) for h in hist if _f(h.get(key)) is not None]
        if len(vs) > 20 and _f(last.get(key)) is not None:
            p = _pct(vs, _f(last[key]))
            sc = (100.0 - p) if reverse else p
            raw.append((w, _clamp(sc))); parts[name + '(昨)'] = round(sc, 1)
    # ⑤ 成交额分位（今日 spot 总额 vs 历史 amt 分位，权重 W_AMT）
    amt_yi = (s['amt'] or 0) / 1e8
    amt_hist = [_f(h.get('amt')) for h in hist if _f(h.get('amt')) is not None]
    if len(amt_hist) > 20 and amt_yi > 0:
        p = _pct(amt_hist, amt_yi)
        if p is not None:
            raw.append((W_AMT, _clamp(p))); parts['成交额'] = round(p, 1)

    score = (sum(w * v for w, v in raw) / sum(w for w, _ in raw)) if raw else None
    if score is None:
        level = '无数据'
    elif score >= 75:
        level = '强'
    elif score >= 55:
        level = '健康'
    elif score >= 40:
        level = '偏弱'
    else:
        level = '冰点'
    return dict(score=round(score, 1) if score is not None else None,
                level=level, parts=parts, is_intraday=True,
                data_date=str(s['ts'])[:16] if s['ts'] else None,
                note='盘中实时估算（连板/炸板用昨日值），仅供参考；开仓判定仍用昨日收盘温度')

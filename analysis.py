# -*- coding: utf-8 -*-
"""有效性分析 v2：RankIC / 四维与因子贡献 / 分层收益 / 期望值 / 回撤

回答三个问题（对应 docs/V2改造说明.md 第十二节的 8.5 分路径）：
1. 评分到底有没有预测力？—— 逐日截面 RankIC，均值/标准差/ICIR/胜率
2. 四个维度里谁在贡献、谁在拖后腿？—— 分维度 RankIC
3. 这套东西能不能赚钱？—— 胜率、盈亏比、单笔期望值、累计净值与最大回撤

全部是纯函数 + 一个 DB 组装函数，便于单测（tests/test_analysis.py）。
样本门槛：≥40 笔且 ≥10 个交易日（低于此线任何 IC 都是噪声，前端显示"样本不足"）。
"""
import json
import math
import statistics

MIN_SAMPLES = 40
MIN_DAYS = 10
MIN_PER_DAY = 5          # 单日截面少于此数不计算当日 IC
DIM_KEYS = ('trend', 'momentum', 'volume', 'position')
DIM_CN = {'trend': '趋势', 'momentum': '动能', 'volume': '量能', 'position': '位置'}
FACTOR_KEYS = ('mkt_adj', 'ind_adj', 'rs_adj')
FACTOR_CN = {'mkt_adj': '大盘因子', 'ind_adj': '行业因子', 'rs_adj': 'RS因子'}


def _avg_ranks(vals):
    """平均秩（处理并列），返回与输入等长的秩列表"""
    n = len(vals)
    order = sorted(range(n), key=lambda i: vals[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 1e-12 or syy <= 1e-12:
        return None
    return sxy / math.sqrt(sxx * syy)


def spearman(xs, ys):
    """秩相关；任一侧无方差或样本 <3 返回 None"""
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    return _pearson(_avg_ranks(xs), _avg_ranks(ys))


def daily_ic(rows, key, ret='ret_pct', day='chk_date', min_n=MIN_PER_DAY):
    """逐日截面 IC：同一天（同一持有日）的标的之间，特征值与收益的秩相关"""
    groups = {}
    for r in rows:
        v, y = r.get(key), r.get(ret)
        if v is None or y is None:
            continue
        try:
            v, y = float(v), float(y)
        except Exception:
            continue
        groups.setdefault(r.get(day), []).append((v, y))
    out = []
    for d in sorted(groups):
        pairs = groups[d]
        if len(pairs) < min_n:
            continue
        ic = spearman([p[0] for p in pairs], [p[1] for p in pairs])
        if ic is not None:
            out.append(dict(day=d, ic=round(ic, 4), n=len(pairs)))
    return out


def summarize_ic(series):
    ics = [x['ic'] for x in series]
    n = len(ics)
    if n == 0:
        return dict(n_days=0, mean=None, std=None, icir=None, pos_ratio=None)
    mean = sum(ics) / n
    std = statistics.pstdev(ics) if n > 1 else None
    icir = (mean / std) if (std and std > 1e-9) else None
    return dict(n_days=n, mean=round(mean, 4),
                std=round(std, 4) if std is not None else None,
                icir=round(icir, 2) if icir is not None else None,
                pos_ratio=round(100.0 * sum(1 for x in ics if x > 0) / n, 1))


def _agg_tier(rows):
    rets = [r['ret_pct'] for r in rows if r.get('ret_pct') is not None]
    n = len(rets)
    if not n:
        return dict(n=0)
    wins = [x for x in rets if x > 0]
    losses = [x for x in rets if x <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    return dict(n=n,
                win_rate=round(100.0 * len(wins) / n, 1),
                avg_ret=round(sum(rets) / n, 2),
                avg_win=round(gross_win / len(wins), 2) if wins else None,
                avg_loss=round(sum(losses) / len(losses), 2) if losses else None,
                profit_factor=round(gross_win / gross_loss, 2) if gross_loss > 1e-9 else None)


def equity_and_drawdown(rows, fee_pct=0.0):
    """按核对日聚合成等权日收益序列 → 累计净值与最大回撤（百分比）"""
    by_day = {}
    for r in rows:
        if r.get('ret_pct') is None:
            continue
        by_day.setdefault(r['chk_date'], []).append(float(r['ret_pct']))
    curve, equity = [], 100.0
    peak, max_dd = equity, 0.0
    for d in sorted(by_day):
        day_ret = sum(by_day[d]) / len(by_day[d]) - fee_pct
        equity *= (1 + day_ret / 100.0)
        peak = max(peak, equity)
        dd = (equity / peak - 1) * 100
        max_dd = min(max_dd, dd)
        curve.append(dict(day=d, n=len(by_day[d]), ret=round(day_ret, 2),
                          equity=round(equity, 2), dd=round(dd, 2)))
    return curve, round(max_dd, 2)


# ---------------- DB 组装 ----------------
def load_rows(db, engine_version=None):
    """T+1 干净样本 + 对应结论的特征（四维分/因子分）

    v2.1：按引擎版本过滤——v1/v2 的 score_raw 分布不同，混算 IC 没有意义
    """
    sql = """
    SELECT l.code, l.sig_date, l.chk_date, l.level, l.ret_pct, l.tp1_hit, l.sl_hit,
           l.buy_hit, l.fee_pct,
           COALESCE(l.score_raw, c.score_raw) AS score_raw,
           c.score_adj, c.mkt_adj, c.ind_adj, c.rs_adj,
           c.confidence, c.risk, c.features
    FROM ledger l
    LEFT JOIN conclusions c ON c.id = (
        SELECT id FROM conclusions WHERE code=l.code AND date=l.sig_date
        AND session='postmarket' AND COALESCE(source,'')<>'watchpool' ORDER BY (source='sim'), id DESC LIMIT 1)
    WHERE l.horizon='T1' AND COALESCE(l.lookahead,0)=0
    -- 优先非 sim 来源、再取最新。
    ORDER BY l.chk_date, l.code"""
    args = ()
    if engine_version:
        sql = sql.replace('WHERE l.horizon=',
                          "WHERE COALESCE(c.engine_version,'v1')=? AND l.horizon=")
        args = (engine_version,)
    rows = [dict(r) for r in db.execute(sql, args).fetchall()]
    for r in rows:
        try:
            feats = json.loads(r.get('features') or '{}')
        except Exception:
            feats = {}
        sd = feats.get('score_detail') or {}
        for k in DIM_KEYS:
            r[k] = sd.get(k)
        if r.get('score_raw') is None:
            r['score_raw'] = feats.get('score_raw')
    return rows


def build_report(db):
    fee = 0.0
    try:
        import quantdb as qdb
        fee = qdb.get_number(db, 'ledger_fee_pct', 0.12)
    except Exception:
        pass
    import engine as _engine
    rows = load_rows(db, _engine.VERSION)
    _fees = [r['fee_pct'] for r in rows if r.get('fee_pct') is not None]
    if _fees:                      # 实际按笔计费（万一不免五），展示用样本均值而非固定 0.12
        fee = round(sum(_fees) / len(_fees), 3)
    samples = len(rows)
    days = len({r['chk_date'] for r in rows})
    outs = dict(samples=samples, days=days, fee_pct=fee,
                status='insufficient', need=dict(samples=MIN_SAMPLES, days=MIN_DAYS),
                note='')
    if samples < MIN_SAMPLES or days < MIN_DAYS:
        outs['note'] = (f'还需要 {max(0, MIN_SAMPLES - samples)} 笔 / '
                        f'{max(0, MIN_DAYS - days)} 个交易日；'
                        f'当前 {samples} 笔 / {days} 天（同日多只属同一截面，独立样本≈天数）')
        outs['score_ic'] = summarize_ic(daily_ic(rows, 'score_raw'))
        outs['tiers'] = _tiers(rows)
        return outs
    outs['status'] = 'ok'
    # 1) 评分 IC
    score_series = daily_ic(rows, 'score_raw')
    outs['score_ic'] = summarize_ic(score_series)
    outs['score_series'] = score_series[-20:]
    # 2) 四维 IC
    dims = {}
    for k in DIM_KEYS:
        dims[k] = summarize_ic(daily_ic(rows, k))
        dims[k]['cn'] = DIM_CN[k]
    outs['dims'] = dims
    # 3) 因子 IC
    facs = {}
    for k in FACTOR_KEYS:
        if all(r.get(k) is None for r in rows):
            continue
        facs[k] = summarize_ic(daily_ic(rows, k))
        facs[k]['cn'] = FACTOR_CN[k]
    outs['factors'] = facs
    # 4) 分层
    outs['tiers'] = _tiers(rows)
    # 5) 期望值 / 净值 / 回撤
    all_ret = [r['ret_pct'] for r in rows if r.get('ret_pct') is not None]
    wins = [x for x in all_ret if x > 0]
    losses = [x for x in all_ret if x <= 0]
    curve, max_dd = equity_and_drawdown(rows)
    outs['ev'] = dict(
        per_trade=round(sum(all_ret) / len(all_ret), 3) if all_ret else None,
        win_rate=round(100.0 * len(wins) / len(all_ret), 1) if all_ret else None,
        avg_win=round(sum(wins) / len(wins), 2) if wins else None,
        avg_loss=round(sum(losses) / len(losses), 2) if losses else None,
        profit_factor=round(sum(wins) / abs(sum(losses)), 2) if losses and abs(sum(losses)) > 1e-9 else None,
        cum=round(curve[-1]['equity'] - 100, 2) if curve else None,
        max_dd=max_dd)
    outs['curve'] = curve[-30:]
    outs['advice'] = _advice(outs)
    return outs


def _tiers(rows):
    out = []
    for lv in ('满仓猛干', '轻仓尝试', '观望', '立即止损'):
        sub = [r for r in rows if r.get('level') == lv]
        if sub:
            a = _agg_tier(sub)
            a['level'] = lv
            out.append(a)
    return out


def _advice(outs):
    adv = []
    ic = outs.get('score_ic') or {}
    mean = ic.get('mean')
    if mean is not None:
        if mean >= 0.08:
            adv.append(f'✅ 评分有较强预测力（RankIC {mean:+.3f}，ICIR {ic.get("icir")}），'
                       f'正 IC 占比 {ic.get("pos_ratio")}%')
        elif mean >= 0.03:
            adv.append(f'🟡 评分有微弱预测力（RankIC {mean:+.3f}，ICIR {ic.get("icir")}）——'
                       f'继续按 25×4 权重跑，别急着调')
        elif mean > -0.03:
            adv.append(f'⚠️ 评分接近无预测力（RankIC {mean:+.3f}）——先看下面四维 IC，找出拖后腿的维度')
        else:
            adv.append(f'⛔ 评分反向（RankIC {mean:+.3f}）——暂停依据四色下单，检查评分逻辑或市场环境')
    dims = outs.get('dims') or {}
    valid = [(k, v['mean']) for k, v in dims.items() if v.get('mean') is not None]
    if len(valid) >= 3:
        valid.sort(key=lambda x: x[1])
        weak, strong = valid[0], valid[-1]
        if strong[1] - weak[1] >= 0.05:
            adv.append(f"🔬 维度失衡：{DIM_CN[strong[0]]}({strong[1]:+.3f}) vs {DIM_CN[weak[0]]}({weak[1]:+.3f})"
                       f"——可把 {DIM_CN[weak[0]]} 权重从 25 降到 15、{DIM_CN[strong[0]]} 提到 35"
                       f"（改后重新累计 40 笔再评）")
        if weak[1] < -0.02:
            adv.append(f'⛔ {DIM_CN[weak[0]]}维度 IC 为负（{weak[1]:+.3f}）——该维度可能在追高，建议先降权观察')
    ev = outs.get('ev') or {}
    if ev.get('per_trade') is not None:
        if ev['per_trade'] > 0:
            adv.append(f"✅ 单笔期望 {ev['per_trade']:+.3f}%（v3 台账只记走势、未扣费），"
                       f"盈亏比 {ev.get('profit_factor')}，最大回撤 {ev.get('max_dd')}%")
        else:
            adv.append(f"⚠️ 单笔期望 {ev['per_trade']:+.3f}%（v3 台账只记走势、未扣费）为负——先别加仓，"
                       f"检查止损是否过宽/止盈是否过远")
    tiers = outs.get('tiers') or []
    lv = {t['level']: t for t in tiers}
    if '满仓猛干' in lv and '轻仓尝试' in lv and lv['满仓猛干']['n'] >= 8 and lv['轻仓尝试']['n'] >= 8:
        f_, l_ = lv['满仓猛干'], lv['轻仓尝试']
        if (f_.get('avg_ret') or 0) < (l_.get('avg_ret') or 0):
            adv.append('⛔ 满仓档跑输轻仓档——提高 thr_full_score 或 thr_full_rr，先停用满仓档')
        else:
            adv.append('✅ 档位分层有效：满仓 ≥ 轻仓')
    return adv

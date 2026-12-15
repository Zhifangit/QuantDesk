# -*- coding: utf-8 -*-
"""统一价格判定（纯函数）：竞价 / 盘中重估 / 盘中重筛三处共用。

约束：无网络、无写库；类型/空值安全（px/buy_lo 等可能为 None）。
verdict 词表仅限：满仓猛干 / 轻仓尝试 / 观望 / 立即止损（无数据时用 观望）。
返回结构恒为 dict(verdict, tag, action, reasons)。
"""

BUY_LEVELS = ('满仓猛干', '轻仓尝试')

from quantdb import DEFAULT_SETTINGS as _DS


def _thr_rr(x):
    """C1：门槛单一来源——未传值回退 quantdb.DEFAULT_SETTINGS。"""
    try:
        v = float(x)
        return v if v == v else float(_DS['thr_full_rr'])
    except (TypeError, ValueError):
        return float(_DS['thr_full_rr'])


def _f(x):
    """安全转 float；None/非法值返回 None。"""
    if x is None:
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _guard_blocked(overheat, cur_level):
    """盘中守卫：返回 (tag, action, extra_reasons) 或 None。两处分支统一走这里。"""
    if overheat:
        return ('overheat_block', '观望（过热不追）', ['过热：盘中不追高'])
    if cur_level is not None and cur_level not in BUY_LEVELS:
        return ('level_block', '观望（原档位不支持买入）',
                [f'原档位{cur_level}非买入档，盘中不给轻仓'])
    return None


def zone_pos(px, buy_lo, buy_hi):
    """现价在买区中的位置 0~1；买卖区异常（区间颠倒/缺数据）时返回 1.0。"""
    px, buy_lo, buy_hi = _f(px), _f(buy_lo), _f(buy_hi)
    if px is None or buy_lo is None or buy_hi is None:
        return 1.0
    if buy_hi <= buy_lo:
        return 1.0
    zp = (px - buy_lo) / (buy_hi - buy_lo)
    if zp < 0.0:
        return 0.0
    if zp > 1.0:
        return 1.0
    return zp


def price_verdict(level, px, buy_lo=None, buy_hi=None, sl=None, tp1=None, *,
                  pct=0.0, vr=None, vr_ok=1.0, vr_strong=1.5, rr=None,
                  thr_full_rr=None, gates_ok=False, is_holding=False,
                  max_chase_px=None, cur_level=None, overheat=False):
    """返回 {verdict, tag, action, reasons[]}；优先级从上到下（v4.0 反转口径）：

    反转策略的入场日本身就是「缩量下跌、处在低位」的票，因此「强弱」的方向与旧趋势策略相反：
      · 买区位置 zp 越低（越贴近 buy_lo / 回踩越深）→ 赔率越高 = 强；
      · 量能要求「缩量/未失控」（vr <= vr_strong），不是旧口径的「放量才追」；
      · 越买区上沿（涨过 close*1.02）不再追（回测 T+1 开盘跳空 >2% 直接跳过）。

    1) px<=sl       → tag=stop：买入档或持仓给'立即止损'，否则'观望'
    2) px>=tp1      → tag=tp1：'观望'，止盈/不追
    3) px>=max_chase_px（给了该参数时）→ tag=chase_abort：'观望'，放弃（已超过最高容忍买价，不追）
    4) px>=buy_hi   → tag=over_buy：'观望'，不追（反转不追高）
    5) 买区内       → zone_full / zone_heavy_down / zone_light / zone_weak
       zone_full：zp<=0.5（买区下半部）且 量能未失控(vr<=vr_strong) 且 rr>=thr_full_rr
                 且 gates_ok 且 level 是买入档 → '满仓猛干'
       zone_heavy_down：下跌且量比>=vr_strong（放量下跌未止）→ '观望'
       zone_light：zp<=0.5 但差一项（量能/rr/闸门/档位）→ '轻仓尝试'（受盘中守卫约束）
       zone_weak：zp>0.5（买区上半部，赔率已被吃掉）→ 档位支持时'轻仓尝试'，否则'观望'
    6) px<buy_lo    → tag=below_zone：'观望'，取消计划
    7) 其它         → tag=watch：'观望'
    reasons 为简短中文列表（含关键数字），供页面说明。

    盘中守卫（可选参数，默认关闭）：
    - overheat=True：zone_light/zone_weak 不给买入档 → '观望'/overheat_block（风险项不追）
    - cur_level 非 None 且不在买入档：zone_light/zone_weak 不给'轻仓尝试' → '观望'/level_block
      （盘中重筛/重估不得把盘后终档不是买入档的票覆写成轻仓）
    """
    thr_full_rr = _thr_rr(thr_full_rr)

    def out(verdict, tag, action, reasons):
        return {'verdict': verdict, 'tag': tag, 'action': action, 'reasons': reasons}

    px = _f(px)
    if px is None:
        return out('观望', 'watch', '观察', ['无价格数据，暂不判定'])
    pct = _f(pct) or 0.0
    vr = _f(vr)
    rr = _f(rr)
    sl, tp1 = _f(sl), _f(tp1)
    buy_lo, buy_hi = _f(buy_lo), _f(buy_hi)

    # 1) 跌破止损
    if sl is not None and px <= sl:
        verdict = '立即止损' if (level in BUY_LEVELS or is_holding) else '观望'
        action = '止损离场' if verdict == '立即止损' else '观察'
        return out(verdict, 'stop', action, [f'现价{px:.2f}≤止损{sl:.2f}'])

    # 2) 到/超第一止盈
    if tp1 is not None and px >= tp1:
        return out('观望', 'tp1', '止盈/不追（持仓按计划止盈）',
                   [f'现价{px:.2f}≥第一止盈{tp1:.2f}'])

    # 3) 超过最高容忍买价（给了 max_chase_px 时）：直接放弃，不追
    mc = _f(max_chase_px)
    if mc is not None and px >= mc:
        return out('观望', 'chase_abort', '放弃（已超过最高容忍买价）',
                   [f'现价{px:.2f}≥最高容忍价{mc:.2f}，不追'])

    # 4) 越买区上沿：v4 反转不追高（回测口径：T+1 高开 >2% 跳过该信号）
    if buy_hi is not None and px >= buy_hi:
        reasons = [f'现价{px:.2f}≥买区上沿{buy_hi:.2f}',
                   '反转策略不追高（已越上沿，赔率被吃掉）']
        return out('观望', 'over_buy', '不追（已越买区上沿）', reasons)

    # 5) 买区内
    if buy_lo is not None and buy_hi is not None and buy_lo <= px < buy_hi:
        zp = zone_pos(px, buy_lo, buy_hi)
        strong = zp <= 0.5                      # v4：越靠买区下沿(回踩越深)赔率越高
        vol_ok = vr is not None and vr <= vr_strong   # v4：缩量/量能未失控
        full_ok = (strong and vol_ok and (rr is None or rr >= thr_full_rr)
                   and gates_ok and level in BUY_LEVELS)
        base = [f'现价{px:.2f}在买区[{buy_lo:.2f},{buy_hi:.2f})内，位置{zp:.2f}']
        if full_ok:
            extra = [f'买区下半部({zp:.2f}≤0.5)、量比{vr:.2f}≤{vr_strong}未放量']
            if rr is not None:
                extra.append(f'盈亏比{rr:.2f}≥{thr_full_rr}')
            extra.append('盘后闸门通过')
            return out('满仓猛干', 'zone_full', '现价可买', base + extra)
        # 放量下跌不接（反转策略要求缩量止跌）
        if pct <= 0 and vr is not None and vr >= vr_strong:
            return out('观望', 'zone_heavy_down', '观察（放量下跌不接）',
                       base + [f'跌{pct:+.1f}%且量比{vr:.2f}≥{vr_strong}，放量下跌不接'])
        if strong:
            why = ['买区下半部(位置≤0.5)，赔率占优']
            if not vol_ok:
                why.append(f'量比{vr:.2f}>{vr_strong}（放量未止）' if vr is not None else '量能未知')
            if rr is not None and rr < thr_full_rr:
                why.append(f'盈亏比{rr:.2f}<{thr_full_rr}')
            if not gates_ok:
                why.append('盘后闸门未过')
            if level not in BUY_LEVELS:
                why.append(f'档位{level}非买入档')
            g = _guard_blocked(overheat, cur_level)
            if g:
                return out('观望', g[0], g[1], base + why + g[2])
            return out('轻仓尝试', 'zone_light', '现价可买（轻仓）', base + why)
        if level in BUY_LEVELS:
            g = _guard_blocked(overheat, cur_level)
            if g:
                return out('观望', g[0], g[1], base + ['买区上半部，仅轻仓试探'] + g[2])
            return out('轻仓尝试', 'zone_weak', '现价可买（轻仓）',
                       base + ['买区上半部(位置>0.5)，赔率偏低，仅轻仓试探'])
        return out('观望', 'zone_weak', '观察', base + ['买区上半部且非买入档'])

    # 6) 跌破买区下沿
    if buy_lo is not None and px < buy_lo:
        return out('观望', 'below_zone', '取消计划（跌破买区，等站回）',
                   [f'现价{px:.2f}<买区下沿{buy_lo:.2f}'])

    # 7) 其它（区间数据不全等）
    return out('观望', 'watch', '观察', ['买区/止损数据不全，暂不判定'])
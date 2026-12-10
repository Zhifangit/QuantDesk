# -*- coding: utf-8 -*-
"""盘中重估 v2.1（B 方案）：现价 + 时点修正量能 + 位置×强弱 三维确认

v1 的问题（评估报告 P0-6）
1. `_minute_today` 取「当日全部」30 分钟 bar，收盘后跑 = 8 根 = 全天 → 「半小时量/前日额 100%」，
   判定永远命中「强势确认」，缓存里 13/13 全是「出手」
2. prev 成交额取的是信号日当天，与 day_amt 同一天 → 比值≈100%
3. 没有时间窗：10:40 以后调用仍然给出 verdict
v2
- 只看 9:30–10:00 那 1 根 bar；bar 不足则明确说"半小时未走完"
- 量能基准改为信号日的成交额（v1 已是，但 v1 的 day_amt 是全天，v2 截断后才有意义）
- in_window()：9:30–11:30 / 13:00–15:00（盘中重估：全交易时段有效，老大 12-09）
- v2.1（老大 12-09 选 B）：不再取 30 分钟 bar，改为「今日累计成交额 / 前 5 日均额 / 时段进度」
  的时点修正量能倍率 vr；买区内 强势(pct>0且位置≥50%) + vr≥1.0 + 现价赔率≥1.4 → 可升满仓
"""
import datetime

import quantdb as qdb

WINDOW = ((9, 30), (11, 30)), ((13, 0), (15, 0))   # 盘中重估：现价实时评估，全交易时段有效（老大 12-09 改名同步）



def _f(x, d=0.0):
    try:
        return float(x)
    except Exception:
        return d

def in_window(now=None):
    now = now or datetime.datetime.now()
    if not qdb.is_trading_day(now.date()):      # v3：节假日不出结论
        return False
    if now.weekday() >= 5:
        return False
    hm = (now.hour, now.minute)
    # v3：上界开区间，15:00:00 起不再算盘中时段（原 <= 会把 15:00:30 也算进去）
    return any(a <= hm < b for a, b in WINDOW)


def window_msg(now=None):
    now = now or datetime.datetime.now()
    if in_window(now):
        return '盘中重估时段（9:30–11:30 / 13:00–15:00）：现价 + 时点修正量能 + 位置强弱三维确认'
    return (f'当前 {now.strftime("%H:%M")} 不在盘中时段（仅 9:30–11:30 / 13:00–15:00 有效）：'
            f'非交易时间现价快照不更新')


# A 股日内成交量进度（累计占全天比例，经验 U 型曲线；用于把"盘中累计额"折成全天口径）
_CURVE = ((9, 30, 0.00), (10, 0, 0.20), (10, 30, 0.28), (11, 0, 0.35), (11, 30, 0.42),
          (13, 0, 0.42), (13, 30, 0.50), (14, 0, 0.60), (14, 30, 0.75), (15, 0, 1.00))


def _elapsed_frac(now=None):
    """当前时点已完成的全天成交量比例（0~1）；非交易时段返回 1.0"""
    now = now or datetime.datetime.now()
    hm = now.hour * 60 + now.minute
    if now.weekday() >= 5:
        return 1.0
    if hm < 9 * 60 + 30 or hm >= 15 * 60:
        return 1.0
    if 11 * 60 + 30 < hm < 13 * 60:
        return 0.42
    prev = _CURVE[0]
    for cur in _CURVE[1:]:
        a, b = prev[0] * 60 + prev[1], cur[0] * 60 + cur[1]
        if hm <= b:
            span = max(b - a, 1)
            return round(prev[2] + (cur[2] - prev[2]) * (hm - a) / span, 4)
        prev = cur
    return 1.0


def time_adjusted_vr(amount_now, avg_amount_5d, now=None):
    """时点修正量能倍率：今日累计成交额 / (前5日均额 × 当前时点已完成比例)

    ≈1.0 = 与平日同步；≥1.5 = 明显放量；<0.8 = 缩量。数据缺失返回 None（不臆测）。
    """
    if not amount_now or not avg_amount_5d:
        return None
    frac = _elapsed_frac(now)
    if frac < 0.08:
        return None
    return round((amount_now / avg_amount_5d) / frac, 2)


def _spot_map():
    try:
        import akshare as ak
        import datalayer
        df = datalayer._call(ak.stock_zh_a_spot, 40)
    except Exception:
        return {}
    out = {}
    for r in df.rename(columns=str.lower).itertuples(index=False):
        raw = str(getattr(r, '代码', ''))
        c = raw[2:8] if raw[:2] in ('sh', 'sz', 'bj') else raw[:6]
        try:
            out[c] = {'price': float(getattr(r, '最新价', 0) or 0),
                      'pct': float(getattr(r, '涨跌幅', 0) or 0),
                      'amount': float(getattr(r, '成交额', 0) or 0)}   # 量能维度（B 方案）
        except Exception:
            continue
    return out


def reassess_all(db, progress=None):
    valid = in_window()
    import engine as _engine
    conclusions = qdb.latest_conclusions(db, engine_version=_engine.VERSION)
    # 老大 12-09：观望票也要进重估——重估看的是「现价确认结果」，不代表要买
    hot = list(conclusions)
    keep = {r['code'] for r in db.execute('SELECT code FROM codes')}
    pk = db.execute('SELECT MAX(date) d FROM screen_picks').fetchone()
    if pk and pk['d']:
        keep |= {r['code'] for r in db.execute(
            'SELECT code FROM screen_picks WHERE date=?', (pk['d'],))}
    hot = [c for c in hot if c['code'] in keep]
    # v2.2：reassess_vr30 语义改为「量能倍率达标线×8」的粗调（默认 8 → 1.0×，15 → 1.875×）
    _vr_setting = qdb.get_number(db, 'reassess_vr30', 8)
    vr_ok = max(0.6, min(2.5, _vr_setting / 8.0))
    vr_strong = round(vr_ok * 1.5, 2)
    thr_full_rr = qdb.get_number(db, 'thr_full_rr', 1.4)
    thr_full_score = qdb.get_number(db, 'thr_full_score', 85)
    now = datetime.datetime.now()
    _today = now.date().isoformat()
    prev = {}
    for c in hot:
        rows = db.execute('SELECT amount FROM kline WHERE code=? AND date<? '
                          'ORDER BY date DESC LIMIT 5', (c['code'], _today)).fetchall()
        vals = [float(x['amount']) for x in rows if x['amount']]
        prev[c['code']] = (sum(vals) / len(vals)) if vals else None
    # 名字解析链：conclusions 无 name 列（老大 12-09 名字丢失案）→ codes → spot → 代码兑底
    def _nm(code):
        for sql in ('SELECT name FROM codes WHERE code=?', 'SELECT name FROM spot WHERE code=?'):
            try:
                r = db.execute(sql, (code,)).fetchone()
                if r and r['name'] and r['name'] != code:
                    return r['name']
            except Exception:
                pass
        return code
    names = {c['code']: (c.get('name') or _nm(c['code'])) for c in hot}
    spot = _spot_map() if hot else {}
    def judge(c):
        code = c['code']
        row = dict(code=code, name=names.get(code, code), level=c['level'],
                   action=c.get('action'), sig_date=c['date'],
                   prev_close=c.get('close_px'), buy_lo=c.get('buy_lo'),
                   buy_hi=c.get('buy_hi'), sl=c.get('sl'), tp1=c.get('tp1'),
                   open_px=None, cur_px=None, vr30=None, verdict='无数据', note='',
                   window_ok=valid)
        if not valid:
            row['verdict'] = '非评估时段'
            row['note'] = window_msg(now)
            return row
        # 纯现价判定（老大 12-09：能拉现价就不看30分钟K，直接按现价评估）：
        # spot 实时价为准，瞬间出结果，不再依赖 akshare 30分钟bar（免等待+免崩溃）
        sp = spot.get(code)   # _spot_map 返回 {code: {price, pct}}
        if not sp or not sp.get('price'):
            # 老大 12-09：ETF 拉不到快照直接去掉（spot 源只覆盖个股，留着只显灰行）
            nm_ = names.get(code, code)
            if code.startswith(('58', '56', '15', '18')) or 'ETF' in nm_:
                return None
            row['note'] = '无现价快照（先点盘中重筛/盘后跑一轮刷新快照）'
            return row
        cur = float(sp['price'])
        pct = float(sp.get('pct') or 0)
        amt_now = float(sp.get('amount') or 0)
        vr = time_adjusted_vr(amt_now, prev.get(code), now)     # 时点修正量能倍率
        row.update(cur_px=cur, pct_chg=round(pct, 2), vr30=vr)
        # 结论里的 close_px 盘中可能是未完成 bar 的价，涨幅一律用快照的 pct（vs 真实昨收）
        sl, tp1, blo, bhi = c['sl'], c['tp1'], c['buy_lo'], c['buy_hi']
        sl_gap = (cur / sl - 1) * 100 if sl else None            # >0 表示距止损还有缓冲
        tp_room = (tp1 / cur - 1) * 100 if tp1 else None
        rr_cur = ((tp1 - cur) / (cur - sl)) if (tp1 and sl and cur > sl) else None
        rr_txt = f'现价赔率{rr_cur:.1f}:1' if rr_cur else '赔率未知'
        if vr is None:
            vr_txt = '量能未知'
        else:
            vr_txt = (f'量能{vr:.1f}×' + ('放量' if vr >= vr_strong else ('正常' if vr >= vr_ok else '缩量'))
                      + f'（达标线{vr_ok:.1f}×）')
        head = f'现价{cur:.2f}({pct:+.2f}%)'
        lv = c['level']

        # ① 跌破止损：逻辑证伪
        if sl and cur <= sl:
            row['verdict'] = '立即止损' if lv in ('满仓猛干', '轻仓尝试') else '观望'
            brk = (sl / cur - 1) * 100
            row['note'] = (f'{head}跌破止损线{sl:.2f}（已击穿{abs(brk):.1f}%），'
                           + ('买入逻辑盘中证伪，按纪律离场不抱侥幸' if row['verdict'] == '立即止损'
                              else '形态已破损，观望票别碰') + f'；{vr_txt}')
        # ② 已到/超过止盈目标：持仓提示止盈，空仓不追（v3：原先仍判轻仓买入）
        elif tp1 and cur >= tp1:
            row['verdict'] = '观望'
            row['note'] = (f'{head}已到/超过止盈目标{tp1:.2f}，不追；'
                           f'{("持仓按计划止盈" if lv != "观望" else "观望票更不追")}；{vr_txt}')
        # ③ 越买区上沿：追高，封顶轻仓
        elif bhi and cur >= bhi:
            row['verdict'] = '轻仓尝试' if lv in ('满仓猛干', '轻仓尝试') else '观望'
            over = (cur / bhi - 1) * 100
            extra = (f'，已越过止盈目标{tp1:.2f}' if (tp1 and cur >= tp1)
                     else (f'，止盈空间仅剩{tp_room:.1f}%' if tp_room is not None else ''))
            row['note'] = (f'{head}走势强，但现价越过买区上沿{bhi:.2f}约{over:.1f}%——上沿是计划成本上限，'
                           + (f'追高买入赔率只剩{rr_txt}{extra}，封顶轻仓不追'
                              if row['verdict'] != '观望' else f'观望票越沿更不追高{extra}')
                           + f'；{vr_txt}')
        # ③ 买区内：位置 × 强弱 × 量能 三维确认
        elif blo and bhi and blo <= cur <= bhi:
            span = bhi - blo
            zone_pos = (cur - blo) / span if span > 0 else 1.0
            strong = pct > 0 and zone_pos >= 0.5
            vol_ok = vr is not None and vr >= vr_ok
            heavy_down = pct <= 0 and vr is not None and vr >= vr_strong
            # v3：轻仓→满仓的升级必须过盘后同一套闸门（分数/机器档位/大盘），
            # 否则盘中只要在买区上半部+正常量就能把过热/低分票升满仓（专家审计 P0）
            _feat = {}
            try:
                import json as _json
                _feat = _json.loads(c.get('features') or '{}')
            except Exception:
                _feat = {}
            _band = _feat.get('conf_band') or [None, None]
            _band_hi = _band[1] if isinstance(_band, (list, tuple)) and len(_band) > 1 else None
            _score = c.get('score_raw')
            _mkt = c.get('mkt_adj')
            _gates_ok = (lv == '满仓猛干') or (
                _score is not None and _f(_score) >= thr_full_score
                and (_band_hi is None or _f(_band_hi) >= 70)
                and _f(_mkt or 0) > -6)
            can_full = (strong and vol_ok and rr_cur is not None and rr_cur >= thr_full_rr
                        and lv in ('满仓猛干', '轻仓尝试') and _gates_ok)
            if can_full:
                row['verdict'] = '满仓猛干'
                row['note'] = (f'{head}买区确认：位置{zone_pos * 100:.0f}%（上半部）+ 上涨企稳 + {vr_txt}，'
                               f'三维同向；下方止损空间{abs(sl_gap):.1f}%、上方止盈空间'
                               f'{tp_room:.1f}%、{rr_txt}，赔率结构健康')
            elif strong:
                row['verdict'] = '轻仓尝试'
                # v3.2（12-10 老大挑出矛盾）：不升满仓的原因要反映真实 cause。
                # 旧版在此分支无条件写「量能未达放量标准」，量能充足时自相矛盾
                # （「量能10.2×放量（达标线1.0×）…量能未达放量标准」）。
                if vr is None:
                    why = '量能未知，不升满仓'
                elif not vol_ok:
                    why = f'{vr_txt}，量能未达放量标准，不升满仓'
                elif rr_cur is None:
                    why = f'{vr_txt}，赔率未知，不升满仓'
                elif rr_cur < thr_full_rr:
                    why = f'{vr_txt}，但{rr_txt}低于满仓门槛{thr_full_rr}:1，不升满仓'
                elif lv not in ('满仓猛干', '轻仓尝试'):
                    why = f'{vr_txt}，{lv}票升满仓需盘中确认+过盘后闸门，先轻仓试'
                elif not _gates_ok:
                    _sc = _score if _score is not None else '?'
                    why = f'{vr_txt}，但满仓闸门未过（分数{_sc}/机器档位/大盘），不升满仓'
                else:
                    why = f'{vr_txt}，三维同向'
                row['note'] = (f'{head}买区上半部({zone_pos * 100:.0f}%)且上涨企稳，但{why}；'
                               f'{rr_txt}，轻仓参与' +
                               ('（观望票盘中确认升级）' if lv == '观望' else ''))
            elif heavy_down:
                row['verdict'] = '观望'
                row['note'] = (f'{head}放量下跌（{vr_txt}），买区内但资金在出，先不接；'
                               f'等缩量企稳或重新站上{bhi:.2f}再看')
            else:
                row['verdict'] = '轻仓尝试' if lv in ('满仓猛干', '轻仓尝试') else '观望'
                why = ('今日下跌未企稳' if pct <= 0 else f'仍在买区下半部({zone_pos * 100:.0f}%)')
                row['note'] = (f'{head}处低吸区间{blo:.2f}~{bhi:.2f}内（位置{zone_pos * 100:.0f}%），'
                               f'但{why}；{vr_txt}，{rr_txt}，'
                               + ('轻仓参与待企稳确认' if row['verdict'] == '轻仓尝试'
                                  else '观望待企稳确认，先不动手'))
        # ④ 买区下方：观望
        else:
            row['verdict'] = '观望'
            gap = (cur / blo - 1) * 100 if blo else 0
            row['note'] = (f'{head}低于买区下沿{blo:.2f}约{abs(gap):.1f}%，走势不确认；'
                           f'需重新站上{blo:.2f}才回到买区，跌破止损线则转止损处理；{vr_txt}')
        # v3：action 与最终 verdict 同源，避免出现「立即止损」却仍建议「现价可买」
        if row['verdict'] == '立即止损':
            row['action'] = '止损离场'
        elif row['verdict'] == '观望':
            row['action'] = '观察（暂不参与）'
        elif row['verdict'] in ('满仓猛干', '轻仓尝试'):
            row['action'] = ('不追（已越买区上沿）'
                            if (bhi and cur >= bhi) else '现价可买')
        return row

    results = [r for r in (judge(c) for c in hot) if r]   # 纯本地快照查询，无需并发；None=剔除（无快照ETF）
    results.sort(key=lambda r: ({'立即止损': -1, '满仓猛干': 0, '轻仓尝试': 1, '无数据': 9}.get(r['verdict'], 2),
                                -(r['cur_px'] or 0)))
    return dict(rows=results, at=now.strftime('%H:%M'),
                vr_thr=round(vr_ok, 2), vr_strong=round(vr_strong, 2),
                window_ok=valid, window_msg=window_msg(now),
                vr_mode='时点修正量能（今日累计额/前5日均额/时段进度）')

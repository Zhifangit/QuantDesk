# -*- coding: utf-8 -*-
"""竞价策略 v2：9:25–9:30 时间窗守卫 + 买区必须上下沿同时满足

v1 的问题
- 没有时间窗：收盘后跑「竞价策略」，用的是全天成交额，却显示成「竞价量/前日额 117%」，
  结论照常输出"出手/观望"——看起来正确，含义完全错误
- `in_zone` 只判买区上沿（px<=buy_hi），603667 竞价 49.84 已跌破买区 50.48~50.93 仍判"回踩进买区→出手"
- 大盘情绪读的是 `spot` 表（可能是前一交易日的快照）
v2
- in_window()：9:25–9:30 才算有效；超窗时 verdict 统一标注「非竞价时段·仅供参考」，量能列置空
- in_zone：buy_lo ≤ px < buy_hi 且未跌破前收 97%（破位不算回踩）
- 大盘情绪用本次拉取的新鲜快照现算
"""
import datetime
import urllib.request

import quantdb as qdb

WINDOW = ((9, 25), (9, 30))   # v4：上界收紧到 9:30（审查报告口径；旧代码误为 9:35）


def in_window(now=None):
    now = now or datetime.datetime.now()
    if not qdb.is_trading_day(now.date()):      # v3：节假日不出结论
        return False
    if now.weekday() >= 5:
        return False
    # v4：上界开区间，9:30:00 起进入连续竞价，不再算竞价时段
    return WINDOW[0] <= (now.hour, now.minute) < WINDOW[1]


def window_msg(now=None):
    now = now or datetime.datetime.now()
    if in_window(now):
        return '竞价时段 9:25–9:30，数据有效'
    return (f'当前 {now.strftime("%H:%M")} 不在竞价时段（仅 9:25–9:30 有效）：'
            f'“竞价量/前日竞价额”为竞价口径，判定仅供参考')


def _spot_now(db):
    """全市场快照 → (map, 涨跌家数统计)。v4：读缓存快照（A4）；涨跌家数只统计主板 00/60（老大：不看 300/688/北交所）"""
    import datalayer
    out = datalayer.spot_map_cached(db)
    up, dn, dt = 0, 0, 0
    for code, v in out.items():
        if not (code.startswith('00') or code.startswith('60')):
            continue   # 情绪只统计主板（账户只买主板）
        pct = v.get('pct') or 0
        if pct > 0:
            up += 1
        elif pct < 0:
            dn += 1
        if pct <= -9.8:
            dt += 1
    return out, dict(up=up, down=dn, limit_down=dt, ts=datetime.datetime.now().strftime('%H:%M'))


def auction_verdict(gap, in_zone, over_buy, vr, thr_lo, thr_hi, thr_vol):
    """竞价判定（纯函数，便于测试）。返回 (verdict, tag)

    v2.2：与盘中重估口径对齐——现价越过买区上沿时不再给"出手"：
      越沿 + 放量 → 谨慎出手（追强，轻仓口径）；越沿 + 缩量/未知 → 观望（等回踩）。
    原因：buy_hi = 信号收盘 × 1.005，而"高开≥2%"必然已经越沿，旧逻辑等于在上沿之上追高。
    """
    if gap >= thr_hi:
        return '观望', 'gap_hi'
    if in_zone:
        return ('谨慎出手' if (vr is not None and vr < thr_vol) else '出手'), 'in_zone'
    if over_buy:
        if vr is not None and vr >= thr_vol:
            return '谨慎出手', 'over_buy_vol'
        return '观望', 'over_buy_novol'
    if gap >= thr_lo:
        return ('谨慎出手' if (vr is not None and vr < thr_vol) else '出手'), 'gap_ok'
    if gap > -thr_lo:
        return '观望', 'flat'
    return '观望', 'low'


def _tencent_open(codes):
    """腾讯行情批量拉今开价（f[5]）——9:25 后即为竞价成交价"""
    out = {}
    for i in range(0, len(codes), 60):
        batch = codes[i:i + 60]
        url = 'http://qt.gtimg.cn/q=' + ','.join(
            (__import__('datalayer').market_prefix(c)) + c for c in batch)
        try:
            raw = urllib.request.urlopen(url, timeout=10).read().decode('gbk', 'ignore')
        except Exception:
            continue
        for line in raw.split(';'):
            if '=' not in line:
                continue
            try:
                f = line.split('=', 1)[1].strip('"').split('~')
                if len(f) > 5 and f[5]:
                    out[f[2]] = float(f[5])
            except Exception:
                continue
    return out


def check_auction(db):
    """对 自选(全档位)+最新筛选的满仓/轻仓标的做竞价检查。返回 (rows, sentiment)

    v3（2026-12-10 老大钦定）：对象范围改为并集语义——自选池的票无论结论是
    满仓/轻仓还是观望/止损，都进竞价检查（结论列显示真实档位）；筛选榜标的
    仍只取满仓/轻仓。自选但无结论的票跳过（没有买区/止损可判）。
    """
    import engine as _engine
    conclusions = qdb.latest_conclusions(db, engine_version=_engine.VERSION)
    by_code = {c['code']: c for c in conclusions}
    watch = {r['code'] for r in db.execute('SELECT code FROM codes')}
    pk = db.execute('SELECT MAX(date) d FROM screen_picks').fetchone()
    picks = ({r['code'] for r in db.execute(
        'SELECT code FROM screen_picks WHERE date=?', (pk['d'],))}
        if pk and pk['d'] else set())
    hot = []
    for code in sorted(watch | picks):
        c = by_code.get(code)
        if c is None:
            continue
        if code in watch or c['level'] in ('满仓猛干', '轻仓尝试'):
            hot.append(c)
    spot, sentiment = _spot_now(db)
    opens = _tencent_open([c['code'] for c in hot])
    valid = in_window()
    today = datetime.date.today().isoformat()
    thr_lo = qdb.get_number(db, 'auction_open_lo', 2.0)
    thr_hi = qdb.get_number(db, 'auction_open_hi', 7.0)
    # v4 修（A2 残留）：vr 基准已改为「今日竞价额/前日竞价额」（≈1.0=持平），
    # 阈值应直接是倍数 1.0；旧版残留的 /100 是「占前日全天额百分比」时代的口径，
    # 会把达标线压到 0.01 → 量能闸形同虚设（任何竞价额都"达标"）。
    thr_vol = qdb.get_number(db, 'auction_vol_ratio', 1.0)
    results = []
    import ledger as _led
    for c in hot:
        code = c['code']
        s = spot.get(code)
        base = db.execute('SELECT date, close FROM kline WHERE code=? AND date<? '
                          'ORDER BY date DESC LIMIT 1', (code, today)).fetchone()
        base_px = float(base['close']) if base else float(c.get('close_px') or 0)
        base_date = base['date'] if base else c.get('date')
        row = dict(code=code, name=_led._name_of(db, code) or c.get('name') or code,
                   level=c['level'], prev_close=base_px, sig_date=base_date,
                   buy_lo=c['buy_lo'], buy_hi=c['buy_hi'], sl=c['sl'],
                   auction_px=None, gap_pct=None, vol_ratio=None,
                   verdict='无数据', note='', window_ok=valid)
        if not s or not s['price']:
            row['note'] = '快照无此标的（ETF/停牌？）'
            results.append(row)
            continue
        px = opens.get(code) or s['price']
        pct_conf = float(s.get('pct') or 0)      # 竞价时点涨跌幅（相对前收）
        gap = (px / base_px - 1) * 100 if base_px else 0
        # 竞价量能（v4/A2）：基准改为「前日竞价额」（旧口径是前日全天额，阈值无法标定）。
        # 只在有效时段内计算；同时把今日竞价额落库，供次日当基准。
        vr = None
        if valid:
            pa = db.execute('SELECT amount FROM auction_hist WHERE code=? AND date<? '
                            'ORDER BY date DESC LIMIT 1', (code, today)).fetchone()
            if pa and pa['amount']:
                vr = s['amount'] / float(pa['amount'])
            try:
                db.execute('INSERT OR REPLACE INTO auction_hist(code,date,amount) '
                           'VALUES(?,?,?)', (code, today, s['amount']))
            except Exception:
                pass
        vol_note = ''
        if vr is not None:
            vol_note = (f'竞价量/前日竞价额{vr * 100:.1f}%' +
                        ('✓' if vr >= thr_vol else '（缩量减分）'))
        elif valid:
            vol_note = '竞价量能未知'
        else:
            vol_note = '非竞价时段·量能不可用'
        # 买区：必须上下沿同时满足；破位（跌破前收 3%）不算回踩
        in_zone = bool(c['buy_lo'] and c['buy_hi'] and c['buy_lo'] <= px < c['buy_hi']
                       and px >= base_px * 0.97)
        # v3：平开/低开落在买区下半部只算「弱回踩」，不能给出手（与盘中重估口径对齐）
        _span = (c['buy_hi'] - c['buy_lo']) if (c['buy_hi'] and c['buy_lo']) else 0
        _zp = ((px - c['buy_lo']) / _span) if _span > 0 else 1.0
        weak_zone = bool(in_zone and (pct_conf <= 0 or _zp < 0.5))
        key = '⭐' if c['level'] == '满仓猛干' else ''
        over_buy = bool(c['buy_hi'] and px >= c['buy_hi'])
        if not valid:
            verdict, tag = '非竞价时段', 'no_window'
        else:
            verdict, tag = auction_verdict(gap, in_zone and not weak_zone, over_buy, vr,
                                           thr_lo, thr_hi, thr_vol)
            # v3 审计修（P2-3）：覆写加守卫——买区较宽时「高开≥7% 但仍在买区下半部」会先判
            # 观望(gap_hi)，旧版被 weak_zone 无条件覆写成「谨慎出手」，对 7%+ 高开给了买入档。
            if weak_zone and tag != 'gap_hi':
                verdict = '观望' if pct_conf <= 0 else '谨慎出手'
                tag = 'zone_weak'
        over_txt = (f'（已越买区上沿{c["buy_hi"]:.2f} {(px / c["buy_hi"] - 1) * 100:+.1f}%）'
                    if over_buy else '')
        if tag == 'no_window':
            note = (f'{key}非竞价时段（9:25–9:30）拉取，仅展示价格。'
                    f'高开{gap:+.1f}%，买区 {c["buy_lo"]}~{c["buy_hi"]}，止损 {c["sl"]}')
        elif tag == 'gap_hi':
            note = (f'{key}高开{gap:+.1f}%>{thr_hi:.0f}% 追高不追，'
                    f'等回踩 {c["buy_hi"]} 再考虑（结论:{c["level"]}） {vol_note}')
        elif tag == 'zone_weak':
            note = (f'{key}竞价{px:.2f}在买区但偏下半部/未上涨（位置{_zp * 100:.0f}%），'
                    f'弱回踩不追，等站上 {c["buy_hi"]} 或转强再看（结论:{c["level"]}） {vol_note}')
        elif tag == 'in_zone':
            note = (f'{key}竞价{px:.2f}回踩进买区 {c["buy_lo"]}~{c["buy_hi"]}，'
                    f'止损 {c["sl"]}（结论:{c["level"]}） {vol_note}')
        elif tag == 'over_buy_vol':
            note = (f'{key}高开{gap:+.1f}%且放量{over_txt}——买区上沿是计划成本上限，'
                    f'只能按「追强·轻仓」对待（与盘中重估同口径），止损 {c["sl"]} {vol_note}')
        elif tag == 'over_buy_novol':
            note = (f'{key}高开{gap:+.1f}%{over_txt}但竞价缩量/量能未知——不追，'
                    f'等回踩 {c["buy_hi"]} 或放量转强再看（结论:{c["level"]}） {vol_note}')
        elif tag == 'gap_ok':
            note = (f'{key}竞价达标：高开{gap:+.1f}%，买区 {c["buy_lo"]}~{c["buy_hi"]}，'
                    f'止损 {c["sl"]}（结论:{c["level"]}） {vol_note}')
        elif tag == 'flat':
            note = (f'{key}平开{gap:+.1f}%时机未到：回踩买区 {c["buy_lo"]}~{c["buy_hi"]} '
                    f'或放量转强(高开{thr_lo:.0f}%+) 再考虑（结论:{c["level"]}） {vol_note}')
        else:
            note = f'{key}低开{gap:+.1f}% 走弱不出手（结论:{c["level"]}，等企稳） {vol_note}'
        row['verdict'] = verdict
        row['note'] = note
        row.update(auction_px=px, gap_pct=round(gap, 2), over_buy=int(over_buy),
                   vol_ratio=round(vr * 100, 2) if vr is not None else None,
                   price_source='今开' if opens.get(code) else '最新价')
        results.append(row)
    results.sort(key=lambda r: ({'出手': 0, '谨慎出手': 1}.get(r['verdict'], 2),
                                -(r['gap_pct'] or -99)))
    return results, sentiment

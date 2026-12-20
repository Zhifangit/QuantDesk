# -*- coding: utf-8 -*-
"""台账：只记录「筛出来的票之后怎么走」，不做策略绩效核算

定位：
1. 每个筛选结论记一行：信号日 → 次日开盘参考价 → T+1~T+5 走势、最大回撤、最大上冲
2. **不扣费、不模拟成交、不给调参建议** —— 盈利/回撤事实由 AI 读日志判断
3. 周报/月报：`qt export week|month` 导出 Markdown+CSV 日志，AI 读日志写报告
"""
import datetime
import json

import quantdb as qdb

LEVELS = ('满仓猛干', '轻仓尝试', '观望', '立即止损')

# ledger ← conclusions 的公共 LEFT JOIN 子查询（优先非 sim 来源、再取最新）；两处调用统一走这里
_CONCL_JOIN = (
    "LEFT JOIN conclusions c ON c.id=("
    "  SELECT id FROM conclusions WHERE code=l.code AND date=l.sig_date "
    "  AND session='postmarket' AND COALESCE(source,'')<>'watchpool' "
    "  ORDER BY (source='sim'), id DESC LIMIT 1)")



def _name_of(db, code):
    for sql in ('SELECT name FROM codes WHERE code=?',
                'SELECT name FROM spot WHERE code=?',
                'SELECT name FROM screen_picks WHERE code=? LIMIT 1'):
        try:
            r = db.execute(sql, (code,)).fetchone()
            if r and r['name'] and str(r['name']).strip():
                return str(r['name'])
        except Exception:
            pass
    return ''


def _bars_after(db, code, sig_date, limit=6):
    return [dict(r) for r in db.execute(
        'SELECT date,open,high,low,close FROM kline WHERE code=? AND date>? '
        'ORDER BY date LIMIT ?', (code, sig_date, limit))]




def _judge_one(db, c, fee, now=None, entry_override=None):
    """返回已到期的走势行 list（T1 / T2 / T3 / T5；2026-12-20 网格确认主策略 T+2）。
    entry_override=竞价确认价时用它当入场价。"""
    code, sig_date = c['code'], c['date']
    bars = _bars_after(db, code, sig_date, 6)
    if not bars:
        return []
    sig_close = c.get('close_px')
    look = 1 if int(c.get('lookahead') or 0) else 0
    syn = 1 if int(c.get('is_synthetic') or 0) else 0
    if syn:
        look = 1
    buy_lo, buy_hi, tp1, sl = c.get('buy_lo'), c.get('buy_hi'), c.get('tp1'), c.get('sl')
    out = []
    bars = [b for b in bars if qdb.is_bar_final(db, code, b['date'], now)]
    if not bars:
        return []
    b0 = bars[0]
    # 停牌/长期无交易 → 不是「次日」样本，跳过（避免把跨多日收益当 T+1）
    try:
        d0 = datetime.date.fromisoformat(str(sig_date)[:10])
        d1 = datetime.date.fromisoformat(str(b0['date'])[:10])
        if (d1 - d0).days > 10:
            return []
    except Exception:
        pass
    entry = b0['open'] or sig_close or 0
    if entry_override is not None and float(entry_override) > 0:
        entry = float(entry_override)   # 竞价确认价优先（用户链路：竞价出手→竞价价买入）
    if entry <= 0:
        return []
    fee = 0.0
    gap = round((entry / sig_close - 1) * 100, 2) if sig_close else None
    win = bars[:6]

    def _row(hold, horizon):
        sub = win[:hold + 1]
        if len(sub) < hold + 1:
            return None
        buy_h = int(bool(buy_hi and min(x['low'] for x in sub) <= buy_hi
                         and max(x['high'] for x in sub) >= (buy_lo or 0)
                         and (sig_close or 0) >= (buy_lo or 0)))
        tph = int(bool(tp1 and max(x['high'] for x in sub) >= tp1))
        slh = int(bool(sl and min(x['low'] for x in sub) <= sl))
        r = round((sub[-1]['close'] / entry - 1) * 100, 2)
        note = f'持有{hold}个交易日（{sub[-1]["date"]} 收盘 vs 次日开盘）'
        note += ' · 触止盈' if tph else ''
        note += ' · 触止损' if slh else ''
        note += ' · 进入买区' if buy_h else ''
        return dict(code=code, sig_date=sig_date, chk_date=sub[-1]['date'], horizon=horizon,
                    level=c['level'], buy_hit=buy_h, tp1_hit=tph, sl_hit=slh,
                    ret_pct=r, entry_px=round(entry, 3), fee_pct=fee,
                    note=note, gap_pct=gap, lookahead=look,
                    score_raw=c.get('score_raw'))   # v4：信号当时的分数快照，结论改写不污染台账

    # T+1 = 次日开盘买 → 再下一个交易日收盘（A股当日买入不可卖）
    # T+3 = 主策略：买入后第 3 个交易日收盘卖（v3.2 新增，与研究/看板口径一致）
    # T+5 = 持有 5 个交易日（旧口径保留）
    for hold, horizon in ((1, 'T1'), (2, 'T2'), (3, 'T3'), (5, 'T5')):
        rr = _row(hold, horizon)
        if rr:
            out.append(rr)
    return out


def _auto_auction_entry(db, c):
    """v3.2：没有手动点“验真竞价”落 auction_hist 时，用次日开盘价按同一竞价规则复核入场。

    规则（与 signals.price_verdict / 主策略一致）：
      次日开盘价 open ∈ [buy_lo, buy_hi) 且 open > 信号日收盘（gap>0）且买区内位置 zp>=0.5。
    返回 open 或 None；只看已存在的次日 K 线，不修改 auction_hist。
    """
    try:
        bars = _bars_after(db, c['code'], c['date'], 2)
        if not bars:
            return None
        b0 = bars[0]
        sig_c = float(c.get('close_px') or 0)
        bo = float(b0.get('open') or 0)
        lo, hi = c.get('buy_lo'), c.get('buy_hi')
        if sig_c <= 0 or bo <= 0 or lo is None or hi is None or hi <= lo:
            return None
        if not (float(lo) <= bo < float(hi)):
            return None
        if bo <= sig_c:
            return None
        zp = (bo - float(lo)) / (float(hi) - float(lo))
        if zp < 0.5:
            return None
        return bo
    except Exception:
        return None


def check_day(db, check_date=None, now=None):
    """核对已到期的【买入档】结论（满仓猛干/轻仓尝试），写入 T1/T2/T3/T5 走势行。

    v3.2.3 用户口径（2026-12-21 起）：
    - **只记录我们出手**：必须存在 auction_hist 落库的【出手/谨慎出手】竞价确认（竞价页在
      9:25–9:30 校验后写入），入场价用该竞价 price；没有竞价确认（含未打开竞价页）→ 不入账；
      已移除“无手动竞价时用次日开盘价自动复核入场”的自动补记；
    - 只记主策略来源 `source='screen'`（盘后主榜 picks 的结论），避免 watchpool/自选/旧残留
      买入档混入策略绩效；
    - 2026-12-20 网格确认主策略 T+2（买入后第 2 个交易日收盘）；T1/T3/T5 保留对照。
    幂等：UNIQUE 挡住重复写入。返回本次新增条数。
    """
    fee = 0.0
    BUY_LEVELS = ('满仓猛干', '轻仓尝试')
    LEDGER_SOURCES = ('screen',)
    concls = db.execute(
        "SELECT * FROM conclusions WHERE session='postmarket' AND date < ? "
        "ORDER BY date ASC, id ASC", (check_date,)).fetchall() if check_date else \
        db.execute("SELECT * FROM conclusions WHERE session='postmarket' "
                   "ORDER BY date ASC, id ASC").fetchall()
    n = 0
    for c in concls:
        c = dict(c)
        if c.get('level') not in BUY_LEVELS:   # 只记买入档，观望/止损不入账
            continue
        if (c.get('source') or '') not in LEDGER_SOURCES:
            continue
        # v3.2.3：只认 auction_hist 的竞价确认（出手/谨慎出手）；没有记录直接跳过，
        # 不再用 _auto_auction_entry 按次日开盘价自动补记“我们没出手”的票。
        try:
            au = db.execute(
                "SELECT verdict,px FROM auction_hist WHERE code=? AND sig_date=? "
                "ORDER BY date DESC LIMIT 1", (c['code'], c['date'])).fetchone()
        except Exception:
            au = None
        entry_px = None
        if au and au['verdict'] in ('出手', '谨慎出手') and au['px'] and au['px'] > 0:
            entry_px = au['px']
        if entry_px is None:
            continue
        try:
            rows = _judge_one(db, c, fee, now, entry_override=entry_px)
        except Exception:
            continue
        for row in (rows or []):
            if not row:
                continue
            exists = db.execute(
                'SELECT id FROM ledger WHERE code=? AND sig_date=? AND chk_date=? AND horizon=?',
                (row['code'], row['sig_date'], row['chk_date'], row['horizon'])).fetchone()
            if exists:
                continue
            qdb.save_ledger(db, **row)
            n += 1
    return n


# ---------------- 统计 ----------------
def _agg(rows):
    rows = [r for r in rows if r.get('ret_pct') is not None]
    n = len(rows)
    if not n:
        return dict(n=0, tp=0, sl=0, win=0, win_rate=None, avg_ret=None, avg_win=None, avg_loss=None)
    rets = [r['ret_pct'] for r in rows]
    wins = [x for x in rets if x > 0]
    losses = [x for x in rets if x <= 0]
    return dict(n=n,
                tp=sum(int(r.get('tp1_hit') or 0) for r in rows),
                sl=sum(int(r.get('sl_hit') or 0) for r in rows),
                win=len(wins),
                win_rate=round(len(wins) * 100.0 / n, 1),
                avg_ret=round(sum(rets) / n, 2),
                avg_win=round(sum(wins) / len(wins), 2) if wins else None,
                avg_loss=round(sum(losses) / len(losses), 2) if losses else None)


def get_rows_named(db, horizon=None):
    rows = qdb.get_ledger(db, horizon)
    for r in rows:
        if not (r.get('name') or '').strip():
            r['name'] = _name_of(db, r['code'])
    return rows


def stats(db):
    """台账概览：只描述走势事实（不按引擎版本过滤，避免"有样本却显示 0 笔"）"""
    rows = [dict(r) for r in db.execute(
        f'SELECT l.*, c.engine_version FROM ledger l {_CONCL_JOIN}')]

    # 优先非 sim 来源、再取最新。
    cur_rows = [r for r in rows if not int(r.get('lookahead') or 0)]   # v3: 只记走势；前视样本留档不计入统计（与 docstring/前端文案一致）
    t1 = [r for r in cur_rows if (r.get('horizon') or 'T1') == 'T1']
    t2 = [r for r in cur_rows if (r.get('horizon') or 'T1') == 'T2']
    t3 = [r for r in cur_rows if (r.get('horizon') or 'T1') == 'T3']
    t5 = [r for r in cur_rows if (r.get('horizon') or 'T1') == 'T5']
    look = [r for r in rows if int(r.get('lookahead') or 0)]
    by_level = []
    for lv in LEVELS:
        sub = [r for r in t1 if r.get('level') == lv]
        if sub:
            a = _agg(sub)
            a['level'] = lv
            by_level.append(a)
    ver = {}
    for r in rows:
        k = r.get('engine_version') or 'v1'
        ver[k] = ver.get(k, 0) + 1
    return dict(t1=_agg(t1), t2=_agg(t2), t3=_agg(t3), t5=_agg(t5), by_level=by_level,
                dirty=len(look), total_rows=len(rows),
                version_breakdown=ver,
                version=_engine_version(),
                fee_pct=0.0)


def _engine_version():
    import engine as _e
    return _e.VERSION


# ---------------- 策略体检 ----------------
def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 2) if xs else None


def health_report(db):
    """台账概览（v3：只做事实描述，不给参数建议——周/月报表由 AI 读导出日志生成）"""
    rows = [dict(r) for r in db.execute(
        'SELECT l.*, COALESCE(l.score_raw, c.score_raw) AS score_raw, '
        'c.basalt_view, c.confidence, c.features, c.engine_version '
        f'FROM ledger l {_CONCL_JOIN} '
        "WHERE l.horizon='T1'")]
    cur = rows          # v3: 同上
    n = len(cur)
    days = sorted({r['sig_date'] for r in cur})
    out = dict(n=n, days=len(days), ok=(n >= 40 and len(days) >= 10),
               sections=[], advice=[], fee_pct=0.0,
               data_quality=qdb.latest_quality(db))
    if not n:
        out['sections'].append(dict(
            title='样本', body='暂无本版本台账行。跑几轮盘后批后会按「信号日→次日开盘→T+1/T+5 走势」落行。'))
        out['advice'].append('📤 周/月报请用 `qt export week|month`（或页面按钮）导出日志，由 AI 读日志生成')
        return out
    a = _agg(cur)
    out['sections'].append(dict(
        title=f'① 走势总览（T+1，{n} 笔 / {len(days)} 个交易日）',
        body=f'上涨 {a["win"]} 笔 · 下跌/走平 {n - a["win"]} 笔 · 均收益 {a["avg_ret"]}% · '
             f'均盈 {a["avg_win"]}% / 均亏 {a["avg_loss"]}% · '
             f'触止盈 {a["tp"]} 笔 / 触止损 {a["sl"]} 笔（未扣费，原始走势）'))
    lv_rows = []
    for lv in LEVELS:
        sub = [r for r in cur if r.get('level') == lv]
        if sub:
            aa = _agg(sub)
            lv_rows.append(f'{lv} n={aa["n"]} 均{aa["avg_ret"]}%')
    if lv_rows:
        out['sections'].append(dict(title='② 按档位走势', body=' · '.join(lv_rows)))
    worst = sorted([r for r in cur if r.get('ret_pct') is not None],
                   key=lambda x: x['ret_pct'])[:5]
    best = sorted([r for r in cur if r.get('ret_pct') is not None],
                  key=lambda x: -x['ret_pct'])[:5]
    if worst:
        out['sections'].append(dict(
            title='③ 最差 5 笔（回撤观察）',
            body=' · '.join(f'{r["code"]} {r["ret_pct"]:+.1f}%' for r in worst)))
        out['sections'].append(dict(
            title='④ 最佳 5 笔',
            body=' · '.join(f'{r["code"]} {r["ret_pct"]:+.1f}%' for r in best)))
    out['advice'].append('📤 周/月报：`qt export week` / `qt export month` 导出日志，'
                         '由 AI 读日志判断"回撤是否偏多偏大"，再决定是否优化选股')
    return out


# ---------------- 周/月走势日志导出（给 AI 写周报/月报用） ----------------
def export_report(db, period='week', asof=None, out_dir=None):
    """把一段时间内筛出的标的「之后怎么走」导出成 Markdown + CSV。

    - 只做事实记录：信号日/代码/名称/档位/分数/筛选时收盘/次日开盘跳空/
      T+1~T+5 收益（相对次日开盘）、区间最大回撤、最大上冲、止盈止损触达、走势天数
    - period: 'week'（最近 7 天）| 'month'（最近 30 天）
    """
    import csv
    import os
    asof = asof or qdb.latest_trade_date(db)
    try:
        d_asof = datetime.date.fromisoformat(str(asof)[:10])
    except Exception:
        d_asof = datetime.date.today()
    span = 7 if period == 'week' else 30
    start = (d_asof - datetime.timedelta(days=span)).isoformat()
    concls = [dict(r) for r in db.execute(
        "SELECT * FROM conclusions WHERE session='postmarket' AND date>=? AND date<=? "
        "ORDER BY date ASC, level, code", (start, asof))]
    picks = set()
    try:
        picks = {r['code'] for r in db.execute(
            "SELECT code FROM screen_picks WHERE date=(SELECT MAX(date) FROM screen_picks WHERE date<=(SELECT MAX(date) FROM kline))")}
    except Exception:
        pass
    rows = []
    for c in concls:
        bars = _bars_after(db, c['code'], c['date'], 8)
        # 未完成/合成 bar 不计入走势（与 _judge_one 同口径）。
        bars = [b for b in bars if qdb.is_bar_final(db, c['code'], b['date'])]
        if not bars:
            continue
        entry = bars[0]['open'] or c.get('close_px') or 0
        if entry <= 0:
            continue
        rets = [round((b['close'] / entry - 1) * 100, 2) for b in bars[:5]]
        dds = [(b['low'] / entry - 1) * 100 for b in bars[:5]]
        rus = [(b['high'] / entry - 1) * 100 for b in bars[:5]]
        # v3：同期基准（沪深300）收益 → 判断"是策略有效还是市场普涨"
        bench = None
        try:
            _b0 = db.execute('SELECT close FROM bench_daily WHERE date<=? ORDER BY date DESC LIMIT 1',
                             (bars[0]['date'],)).fetchone()
            _b1 = db.execute('SELECT close FROM bench_daily WHERE date<=? ORDER BY date DESC LIMIT 1',
                             (bars[min(len(bars), 5) - 1]['date'],)).fetchone()
            if _b0 and _b1 and _b0['close']:
                bench = round((_b1['close'] / _b0['close'] - 1) * 100, 2)
        except Exception:
            bench = None
        rows.append(dict(
            sig_date=c['date'], code=c['code'], name=_name_of(db, c['code']),
            level=c.get('level'), score_raw=c.get('score_raw'),
            sig_close=c.get('close_px'), entry=round(entry, 3),
            gap=round((entry / c['close_px'] - 1) * 100, 2) if c.get('close_px') else None,
            rets=rets,
            max_dd=round(min(dds), 2), max_ru=round(max(rus), 2),
            tp_hit=int(c.get('tp1') is not None and max(b['high'] for b in bars[:5]) >= c['tp1']),
            sl_hit=int(c.get('sl') is not None and min(b['low'] for b in bars[:5]) <= c['sl']),
            path_days=len(bars[:5]), in_pick=int(c['code'] in picks),
            superseded=int(c.get('superseded') or 0),
            bench=bench,
            alpha=(round(rets[-1] - bench, 2) if (rets and bench is not None) else None)))
    # 汇总
    done = [r for r in rows if len(r['rets']) >= 5]
    def _med(xs):
        xs = sorted(x for x in xs if x is not None)
        return round(xs[len(xs) // 2], 2) if xs else None
    t1s = [r['rets'][0] for r in rows if r['rets']]
    summary = dict(
        n=len(rows), range=f'{start} ~ {asof}', asof=asof,
        up=sum(1 for x in t1s if x > 0), down=sum(1 for x in t1s if x < 0),
        flat=sum(1 for x in t1s if x == 0),
        avg_t1=_mean(t1s), med_t1=_med(t1s),
        avg_t5=_mean([r['rets'][4] for r in done]) if done else None,
        avg_dd=_mean([r['max_dd'] for r in rows]),
        worst_dd=min((r['max_dd'] for r in rows), default=None),
        tp=sum(r['tp_hit'] for r in rows), sl=sum(r['sl_hit'] for r in rows),
        complete=len(done),
        bench_ret=_mean([r['bench'] for r in rows]),
        avg_alpha=_mean([r['alpha'] for r in rows]))
    out_dir = out_dir or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'exports')
    os.makedirs(out_dir, exist_ok=True)
    tag = '周报' if period == 'week' else '月报'
    fn = os.path.join(out_dir, f'{tag}走势日志_{start}_{asof}')
    lines = [f'# {tag}走势日志（{start} ~ {asof}）', '',
             f'- 信号数：{summary["n"]}（完整 5 日走势 {summary["complete"]} 笔）',
             f'- T+1 上涨 {summary["up"]} / 下跌 {summary["down"]} / 走平 {summary["flat"]}',
             f'- T+1 平均 {summary["avg_t1"]}% · 中位 {summary["med_t1"]}%'
             f' · T+5 平均 {summary["avg_t5"]}%',
             f'- 区间平均最大回撤 {summary["avg_dd"]}%（最深 {summary["worst_dd"]}%）'
             f' · 触止盈 {summary["tp"]} · 触止损 {summary["sl"]}',
             f'- 同期沪深300平均 {summary["bench_ret"]}% · 样本平均超额 {summary["avg_alpha"]}%'
             f'（超额>0 才算选股有效，否则可能只是市场普涨）',
             '- 口径：收益 = 各日收盘 / 信号次日开盘 − 1（原始，不扣费）；',
             '  最大回撤/上冲按次日开盘后的最低/最高价算；signal_close 为筛选时收盘。', '',
             '| 信号日 | 代码 | 名称 | 档位 | 原始分 | 筛选收盘 | 次日开盘 | 跳空% | T+1 | T+2 | T+3 | T+4 | T+5 | 最大回撤% | 最大上冲% | 同期基准% | 超额% | 止盈 | 止损 | 天数 | 入选 |',
             '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for r in rows:
        rt = r['rets'] + [''] * (5 - len(r['rets']))
        lines.append('| ' + ' | '.join([
            r['sig_date'], r['code'], r['name'], str(r['level'] or ''),
            str(r['score_raw'] if r['score_raw'] is not None else ''),
            str(r['sig_close'] or ''), str(r['entry']), str(r['gap'] if r['gap'] is not None else ''),
            *[str(x) if x != '' else '—' for x in rt],
            str(r['max_dd']), str(r['max_ru']),
            str(r['bench'] if r['bench'] is not None else '—'),
            str(r['alpha'] if r['alpha'] is not None else '—'),
            'Y' if r['tp_hit'] else '', 'Y' if r['sl_hit'] else '',
            str(r['path_days']), 'Y' if r['in_pick'] else '']))
    winners = sorted(rows, key=lambda x: -(x['rets'][-1] if x['rets'] else -999))[:5]
    losers = sorted(rows, key=lambda x: (x['rets'][-1] if x['rets'] else 0))[:5]
    lines += ['', '## 区间表现（按最新可得收益）', '',
              '- 最佳：' + ' · '.join(f'{r["code"]}{r["name"]} {r["rets"][-1]:+.1f}%'
                                     for r in winners if r['rets']),
              '- 最差：' + ' · '.join(f'{r["code"]}{r["name"]} {r["rets"][-1]:+.1f}%'
                                     for r in losers if r['rets']),
              '', '## 按档位', '']
    for lv in LEVELS:
        sub = [r for r in rows if r['level'] == lv]
        if sub:
            lines.append(f'- {lv}: n={len(sub)} · T+1 均 {_mean([r["rets"][0] for r in sub if r["rets"]])}%'
                         f' · 最大回撤均 {_mean([r["max_dd"] for r in sub])}%')
    lines += ['', '> 该日志由 QuantDesk 自动导出，供 AI 写周报/月报：重点看「回撤是否又多又大」决定是否优化选股。']
    md = '\n'.join(lines)
    with open(fn + '.md', 'w', encoding='utf-8', newline='\n') as _fp:
        _fp.write(md)
    with open(fn + '.csv', 'w', encoding='utf-8-sig', newline='') as fp:
        w = csv.writer(fp)
        w.writerow(['信号日', '代码', '名称', '档位', '原始分', '信号收盘', '次日开盘', '跳空%',
                    'T+1', 'T+2', 'T+3', 'T+4', 'T+5', '最大回撤%', '最大上冲%',
                    '同期基准%', '超额%', '触止盈', '触止损', '走势天数',
                    '在最新榜单', '已撤榜'])
        for r in rows:
            rt = r['rets'] + [''] * (5 - len(r['rets']))
            w.writerow([r['sig_date'], r['code'], r['name'], r['level'], r['score_raw'],
                        r['sig_close'], r['entry'], r['gap'], *rt, r['max_dd'], r['max_ru'],
                        r['bench'], r['alpha'],
                        r['tp_hit'], r['sl_hit'], r['path_days'], r['in_pick'], r['superseded']])
    return dict(period=period, range=summary['range'], asof=asof, rows=summary['n'],
                complete=summary['complete'], md=fn + '.md', csv=fn + '.csv', summary=summary)

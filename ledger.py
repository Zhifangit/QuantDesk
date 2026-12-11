# -*- coding: utf-8 -*-
"""台账 v3：只记录「筛出来的票之后怎么走」，不做策略绩效核算

定位（12-10 老大定调）：
1. 每个筛选结论记一行：信号日 → 次日开盘参考价 → T+1~T+5 走势、最大回撤、最大上冲
2. **不扣费、不模拟成交、不给调参建议** —— 盈利/回撤事实由 AI 读日志判断
3. 周报/月报：`qt export week|month` 导出 Markdown+CSV 日志，AI 读日志写报告

旧 v2 说明（保留供追溯）：固定周期 T+1 / T+5，扣费用滑点，剔除前视样本

v1 的问题（评估报告 P0-5）
1. 「每日核对所有历史结论」→ 同一结论随天数累积多行，胜率被重复计数；T+5 混在同一张表
2. 信号日取 K 线最后日期，`created_at` 晚于信号日时等于"事后诸葛"，收益已知
3. tp1 命中按盘中摸高算、且不扣费用
v2 做法
- 每个结论最多 2 行：T+1（信号后第 1 个交易日）、T+5（第 5 个交易日）
- 入场价 = 次日开盘价；收益 = 卖出收盘价/入场价 − 1 − 费用滑点（默认 0.12%）
- lookahead=1（结论生成晚于信号日）或合成 bar 的样本：留档但不计入统计
- stats() / health_report() 只认 T+1 且 lookahead=0；T+5 单列
"""
import datetime
import json

import quantdb as qdb

VERDICT_OK = '✅'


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


def _verdict(level, buy_hit, tp1_hit, sl_hit, ret):
    """按真实路径给评语（v2：同日双触时明确标注顺序未知）"""
    r = ret or 0
    if tp1_hit and sl_hit:
        return '↔ 同日均触及止盈/止损（日线无法判定先后，计入噪声样本）'
    if sl_hit:
        return '⛔触止损，符合悲观预期' if r <= 0 else '⛔触止损但收盘回升（止损被扫）'
    if tp1_hit:
        return '🎯触止盈，符合预期' if level != '观望' else '🎯触止盈，观望判断偏保守'
    if level == '立即止损':
        return '止损信号兑现' if r < 0 else '止损信号但反涨，判错方向'
    if level == '满仓猛干':
        return '满仓档兑现上涨' if r > 1 else ('满仓档滞涨，略低于预期' if r >= 0 else '满仓档反向，不符合预期')
    if level == '轻仓尝试':
        return '轻仓档上涨，符合预期' if r > 0.5 else ('方向对但幅度小' if r > 0 else '轻仓档反向，不符合预期')
    if level == '观望':
        return '观望判断合理（横盘）' if abs(r) <= 1.5 else \
            ('观望但上涨，错过%.1f%%' % abs(r) if r > 0 else '观望但下跌，避开了%.1f%%' % abs(r))
    return '-'


def _judge_one(db, c, fee, now=None):
    """返回 (t1_row or None, t5_row or None)"""
    code, sig_date = c['code'], c['date']
    bars = _bars_after(db, code, sig_date, 6)
    if not bars:
        return None, None
    sig_close = c.get('close_px')
    look = 1 if int(c.get('lookahead') or 0) else 0
    syn = 1 if int(c.get('is_synthetic') or 0) else 0
    if syn:
        look = 1
    buy_lo, buy_hi, tp1, sl = c.get('buy_lo'), c.get('buy_hi'), c.get('tp1'), c.get('sl')
    out = []
    bars = [b for b in bars if qdb.is_bar_final(db, code, b['date'], now)]
    if not bars:
        return None, None
    b0 = bars[0]
    # 停牌/长期无交易 → 不是「次日」样本，跳过（避免把跨多日收益当 T+1）
    try:
        d0 = datetime.date.fromisoformat(str(sig_date)[:10])
        d1 = datetime.date.fromisoformat(str(b0['date'])[:10])
        if (d1 - d0).days > 10:
            return None, None
    except Exception:
        pass
    entry = b0['open'] or sig_close or 0
    if entry <= 0:
        return None, None
    fee = 0.0                      # v3：只记原始走势，不扣费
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
    r1 = _row(1, 'T1')
    if r1:
        out.append(r1)
    # T+5 = 持有 5 个交易日
    r5 = _row(5, 'T5')
    if r5:
        out.append(r5)
    if not out:
        return None, None
    return out[0], (out[1] if len(out) > 1 else None)


def check_day(db, check_date=None, now=None):
    """核对所有已到期的结论（幂等：UNIQUE 挡住重复写入）。返回本次新增条数"""
    # v3：只记走势，不扣费（费用/仓位由 AI 读日志时自行判断）
    fee = 0.0
    concls = db.execute(
        "SELECT * FROM conclusions WHERE session='postmarket' AND date < ? "
        "ORDER BY date ASC, id ASC", (check_date,)).fetchall() if check_date else \
        db.execute("SELECT * FROM conclusions WHERE session='postmarket' "
                   "ORDER BY date ASC, id ASC").fetchall()
    n = 0
    for c in concls:
        c = dict(c)
        try:
            t1, t5 = _judge_one(db, c, fee, now)
        except Exception:
            continue
        for row in (t1, t5):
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
        "SELECT l.*, c.engine_version FROM ledger l LEFT JOIN conclusions c ON c.id=("
        "  SELECT id FROM conclusions WHERE code=l.code AND date=l.sig_date "
        "  AND session='postmarket' AND COALESCE(source,'')<>'watchpool' ORDER BY (source='sim'), id DESC LIMIT 1)")]
    # v3 审计修（P2-2）：同 code+sig_date 在 postmarket 下可能有 watchlist/screen/sim 多条，
    # 旧版 MAX(id) 会把台账行归到「最后插入那条」（可能是 sim）的 engine_version。
    # 改为优先非 sim 来源、再取最新。
    cur_rows = [r for r in rows if not int(r.get('lookahead') or 0)]   # v3: 只记走势；前视样本留档不计入统计（与 docstring/前端文案一致）
    t1 = [r for r in cur_rows if (r.get('horizon') or 'T1') == 'T1']
    t5 = [r for r in cur_rows if (r.get('horizon') or 'T1') == 'T5']
    look = [r for r in rows if int(r.get('lookahead') or 0)]
    by_level = []
    for lv in ('满仓猛干', '轻仓尝试', '观望', '立即止损'):
        sub = [r for r in t1 if r.get('level') == lv]
        if sub:
            a = _agg(sub)
            a['level'] = lv
            by_level.append(a)
    ver = {}
    for r in rows:
        k = r.get('engine_version') or 'v1'
        ver[k] = ver.get(k, 0) + 1
    return dict(t1=_agg(t1), t5=_agg(t5), by_level=by_level,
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
        "SELECT l.*, COALESCE(l.score_raw, c.score_raw) AS score_raw, "
        "c.basalt_view, c.confidence, c.features, c.engine_version "
        "FROM ledger l LEFT JOIN conclusions c ON c.id=("
        "  SELECT id FROM conclusions WHERE code=l.code AND date=l.sig_date "
        "  AND session='postmarket' AND COALESCE(source,'')<>'watchpool' ORDER BY (source='sim'), id DESC LIMIT 1) "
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
    for lv in ('满仓猛干', '轻仓尝试', '观望', '立即止损'):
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
    - 不扣费、不做策略绩效；"是否该优化选股"由 AI 读日志判断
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
            "SELECT code FROM screen_picks WHERE date=(SELECT MAX(date) FROM screen_picks)")}
    except Exception:
        pass
    rows = []
    for c in concls:
        bars = _bars_after(db, c['code'], c['date'], 8)
        # v3 审计修（P2-3）：与 _judge_one 同口径——未完成/合成 bar 不计入走势，
        # 否则周报会把盘中半截 bar 甚至 O=H=L=C 合成 bar 算进 T+1~T+5 收益与回撤。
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
    def _mean(xs):
        xs = [x for x in xs if x is not None]
        return round(sum(xs) / len(xs), 2) if xs else None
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
    for lv in ('满仓猛干', '轻仓尝试', '观望', '立即止损'):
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

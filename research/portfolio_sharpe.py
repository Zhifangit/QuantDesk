# -*- coding: utf-8 -*-
"""组合级资金曲线 / 夏普：固定 T+1、T+5（含旧 A / 收盘 B / B2 对照）。

口径（沿用 v3 `backtest_live.py` 的实盘模拟框架）：
- 初始资金 1,000,000；最多 5 个持仓位（TOPN=5）
- 单票目标金额（按初始资金）：满仓猛干 20%、轻仓尝试 10%；按整手（100 股）买入
- 买入价：竞价确认后的 T+1 开盘价（= 成交明细 entry）；同一日多只候选按原信号优先级（满仓优先、分数降序）
- 卖出价：固定 T+1 = 买入次日收盘；固定 T+5 = 买入后第 5 个交易日收盘
  （对照 A=盘中止损止盈+2ATR移动止损；B=收盘确认；B2=收盘确认+移动止损；路径来自 exit_rules_compare）
- 费用（用户实际费率）：佣金万 1，单笔最低 5 元（不免五，买卖各收）；卖出印花税千 1
- 同一天：先按开盘价买入（用昨日已释放的现金/仓位），收盘执行当日到期卖出，收盘按持仓市值盯市
- 未到期持仓（样本最后几日信号）按 2026-12-18 收盘价平仓（计卖出费用）
- 现金不计息；日收益 = equity_t/equity_{t-1}-1；夏普 = mean/std*sqrt(252)
  （主报 rf=0；另给 rf=1.5% 年化扣除后的夏普）
- 基准：沪深 300（emo_daily.hs300）与全 A 等权（每日所有 60/00 收盘涨跌均值），同一交易日历
"""
import math
import sqlite3

import numpy as np
import pandas as pd

DB = 'data/quant.db'
CAPITAL = 1_000_000.0
TOPN = 5
POS_FULL = 0.20
POS_LIGHT = 0.10
COMM = 0.0001
COMM_MIN = 5.0
STAMP = 0.001
RF = 0.015


def load_prices(db, codes, start='2019-12-01'):
    px = {}
    for c in codes:
        rows = db.execute(
            "select date,open,close from kline where code=? and date>=? order by date",
            (c, start)).fetchall()
        px[c] = {str(r['date'])[:10]: (float(r['open']), float(r['close'])) for r in rows}
    return px


def simulate(cands, dates, px):
    """cands: DataFrame 按行顺序（同日优先级已排好），需含 buy_date, code, level,
    exit_hold (int), ret (%), entry。返回 daily equity DataFrame。"""
    cash = CAPITAL
    n_taken = 0
    holdings = {}   # code -> dict(shares, exit_idx, exit_px, buy_date, level)
    by_buy = {}
    for r in cands.itertuples(index=False):
        by_buy.setdefault(r.buy_date, []).append(r)
    dpos = {d: i for i, d in enumerate(dates)}
    eq, invested, nhold = [], [], []

    def _close(code, d, last):
        b = px[code].get(d)
        if b:
            return b[1]
        return last.get(code, 0.0)

    last_price = {}
    for di, d in enumerate(dates):
        # 1) 开盘买入
        for r in by_buy.get(d, []):
            code = r.code
            if code in holdings or len(holdings) >= TOPN:
                continue
            bar = px[code].get(d)
            if not bar:
                continue
            entry = float(bar[0])
            if entry <= 0:
                continue
            w = POS_FULL if r.level == '满仓猛干' else POS_LIGHT
            spend = min(CAPITAL * w, cash)
            shares = int(spend / entry / 100) * 100
            if shares <= 0:
                continue
            gross = shares * entry
            fee = max(gross * COMM, COMM_MIN)
            if gross + fee > cash:
                continue
            cash -= gross + fee
            n_taken += 1
            holdings[code] = dict(shares=shares, exit_idx=di + int(r.exit_hold),
                                  exit_px=float(r.exit_px), buy_date=d, level=r.level,
                                  entry=entry)
        # 2) 收盘卖出到期持仓
        for code in [c for c, h in holdings.items() if h['exit_idx'] <= di]:
            h = holdings.pop(code)
            gross = h['shares'] * h['exit_px']
            fee = max(gross * COMM, COMM_MIN) + gross * STAMP
            cash += gross - fee
        # 3) 盯市
        for c, h in holdings.items():
            b = px[c].get(d)
            if b:
                last_price[c] = b[1]
        mv = sum(h['shares'] * last_price.get(c, h['entry']) for c, h in holdings.items())
        eq.append(cash + mv)
        invested.append(mv)
        nhold.append(len(holdings))

    out = pd.DataFrame({'date': dates, 'equity': eq, 'invested': invested, 'nhold': nhold})
    # 期末清仓（计卖出费用）
    if holdings:
        mv = out['equity'].iloc[-1] - cash
        fees = sum(max(h['shares'] * last_price.get(c, h['entry']) * COMM, COMM_MIN)
                   + h['shares'] * last_price.get(c, h['entry']) * STAMP
                   for c, h in holdings.items())
        out.loc[out.index[-1], 'equity'] = out['equity'].iloc[-1] - fees
    out['ret'] = out['equity'].pct_change().fillna(0.0)
    out['exposure'] = out['invested'] / out['equity']
    out.attrs['n_taken'] = n_taken
    return out


def metrics(eq, rf=RF):
    r = eq['ret'].iloc[1:]
    n = len(r)
    if n < 2:
        return {}
    mean = r.mean()
    sd = r.std(ddof=1)
    total = eq['equity'].iloc[-1] / CAPITAL - 1
    ann_r = (eq['equity'].iloc[-1] / CAPITAL) ** (252.0 / n) - 1 if eq['equity'].iloc[-1] > 0 else -1
    ann_v = sd * math.sqrt(252)
    sharpe0 = mean / sd * math.sqrt(252) if sd > 0 else None
    sharpe_rf = (mean - rf / 252.0) / sd * math.sqrt(252) if sd > 0 else None
    peak = eq['equity'].cummax()
    dd = (eq['equity'] / peak - 1).min()
    return dict(total=round(total * 100, 2), ann_ret=round(ann_r * 100, 2),
                ann_vol=round(ann_v * 100, 2), sharpe0=round(sharpe0, 2) if sharpe0 else None,
                sharpe_rf=round(sharpe_rf, 2) if sharpe_rf else None,
                mdd=round(dd * 100, 2), calmar=round(ann_r / abs(dd), 2) if dd < 0 else None,
                avg_exp=round(eq['exposure'].iloc[1:].mean() * 100, 1),
                days=n, t=round(mean / (sd / math.sqrt(n)), 2) if sd > 0 else None)


def main():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    gdates = [str(r[0])[:10] for r in db.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') "
        "and date>='2019-12-01' order by date")]
    base = pd.read_csv('backtest_auction_2020_trades.csv', dtype={'code': str})
    base['code'] = base['code'].str.zfill(6)
    base['order'] = range(len(base))
    ex = pd.read_csv('exit_rules_compare_trades.csv', dtype={'code': str})
    ex['code'] = ex['code'].str.zfill(6)
    m = base.merge(ex[['buy_date', 'code', 'entry', 'retA', 'holdA', 'retB', 'holdB',
                       'retB2', 'holdB2', 'retC', 'holdC']],
                   on=['buy_date', 'code'], how='left', validate='one_to_one')
    assert len(m) == len(base) and m.entry.notna().all(), (len(m), m.entry.isna().sum())
    codes = sorted(set(m.code))
    px = load_prices(db, codes)
    all_codes = [r[0] for r in db.execute(
        "select distinct code from kline where code like '60%' or code like '00%'")]
    px_all = load_prices(db, all_codes) if False else None  # 基准另算，避免双份内存

    for label, start in (('2024-09-26~2026-12-18', '2024-09-26'),
                         ('2020-01-02~2026-12-18', '2020-01-02')):
        dates = [d for d in gdates if start <= d <= '2026-12-18']
        dset = set(dates)
        sub = m[(m.buy_date >= start) & (m.buy_date <= '2026-12-18')].sort_values('order')
        print('\n========', label, '候选', len(sub), '交易日', len(dates))
        # 各规则的退出字段：retX % + holdX
        specs = [
            ('A', 'A 盘中触价(原)', 'retA', 'holdA'),
            ('T1', 'T+1 固定', 'r1', None),
            ('T5', 'T+5 固定(C)', 'retC', 'holdC'),
            ('B', 'B 收盘确认', 'retB', 'holdB'),
            ('B2', 'B2 收盘+移动', 'retB2', 'holdB2'),
        ]
        idx_of = {d: i for i, d in enumerate(dates)}
        results = {}
        for key, name, rcol, hcol in specs:
            ss = sub.copy()
            ss = ss[ss[rcol].notna() & ss.buy_date.isin(dset)].copy()
            if hcol is None:
                ss['exit_hold'] = 1
            else:
                ss['exit_hold'] = ss[hcol].astype(int)
            ss['exit_px'] = ss['entry'] * (1 + ss[rcol].astype(float) / 100.0)
            # 退出日超出样本的固定期（T+5）→ 按最后一日收盘（hold 截到样本末）
            res = simulate(ss, dates, px)
            mt = metrics(res)
            results[name] = res
            res.to_csv(f"sharpe_equity_{start[:4]}_{key}.csv", index=False)
            print(f"{name:14s} 成交{res.attrs.get('n_taken', 0):4d}/{len(ss):4d} 总收益{mt['total']:+7.2f}% 年化{mt['ann_ret']:+6.2f}% 年化波动{mt['ann_vol']:5.2f}% "
                  f"夏普(0){mt['sharpe0']:+5.2f} 夏普(rf1.5){mt['sharpe_rf']:+5.2f} 最大回撤{mt['mdd']:+7.2f}% "
                  f"Calmar{mt['calmar'] if mt['calmar'] is not None else float('nan'):5.2f} 平均仓位{mt['avg_exp']:4.1f}% t={mt['t']:+.2f}")
        # 基准
        hs = {str(r['date'])[:10]: float(r['hs300']) for r in db.execute(
            "select date,hs300 from emo_daily where hs300 is not null")}
        hs_s = pd.Series({d: hs.get(d) for d in dates}).ffill().bfill()
        r_hs = hs_s.pct_change().fillna(0)
        b_eq = pd.DataFrame({'ret': r_hs.values})
        # 全 A 等权日收益
        ew = []
        for i, d in enumerate(dates):
            if i == 0:
                ew.append(0.0); continue
            p0d = dates[i - 1]
            vals = []
            for c, m_ in px.items():
                a = m_.get(p0d); b = m_.get(d)
                if a and b and a[1] > 0 and b[1] > 0:
                    vals.append(b[1] / a[1] - 1)
            ew.append(float(np.mean(vals)) if len(vals) > 50 else 0.0)
        for bn, rr in (('沪深300', r_hs.values), ('全A等权', ew)):
            rr = np.asarray(rr, dtype=float)
            ser = pd.Series(rr[1:], dtype=float)
            eq_sim = pd.Series((1 + rr).cumprod() * CAPITAL)
            ann_r = (eq_sim.iloc[-1] / CAPITAL) ** (252.0 / max(len(rr) - 1, 1)) - 1
            peak = eq_sim.cummax(); dd = (eq_sim / peak - 1).min()
            print(f"[基准 {bn}] 年化{ann_r*100:+6.2f}% 年化波动{ser.std(ddof=1)*math.sqrt(252)*100:5.2f}% "
                  f"夏普(0){ser.mean()/ser.std(ddof=1)*math.sqrt(252):+5.2f} 最大回撤{dd*100:+7.2f}%")


if __name__ == '__main__':
    main()

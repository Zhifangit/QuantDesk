# -*- coding: utf-8 -*-
"""新方法长历史验证（2015-01 ~ 2026-12）：三道过滤 + 竞价确认成交 + T+3 + 50/50 + 每日只做第1只。
   三道过滤（与 2020 版完全同口径）：个股量比≥2、60日位置≤0.9、全市场成交额近250日分位≥50。"""
import sqlite3, math
import numpy as np, pandas as pd

DB = '/workspace/QuantDeskV3/data/quant.db'
db = sqlite3.connect(DB)
t = pd.read_csv('/workspace/QuantDeskV3/backtest_auction_2015_trades.csv', dtype={'code': str})
t['code'] = t['code'].str.zfill(6)
t['sig_date'] = t['sig_date'].astype(str).str[:10]
t['buy_date'] = t['buy_date'].astype(str).str[:10]

dates = [str(r[0])[:10] for r in db.execute(
    "select distinct date from kline where (code like '60%' or code like '00%') and date>='2014-01-01' order by date")]
pos = {d: i for i, d in enumerate(dates)}
ND = len(dates)
FEE = 0.127

# ---------- K线：收益率 + 个股特征 ----------
codes = sorted(t.code.unique())
q = ','.join('?' * len(codes))
raw = pd.read_sql_query(
    f"select code,date,open,high,low,close,volume,amount from kline where code in ({q}) and date>='2014-01-01' order by code,date",
    db, params=codes)
raw['date'] = raw['date'].astype(str).str[:10]
for c in ('open', 'high', 'low', 'close', 'volume', 'amount'):
    raw[c] = pd.to_numeric(raw[c], errors='coerce')

rec = []
for code, g in raw.groupby('code', sort=False):
    g = g.dropna(subset=['open', 'high', 'low', 'close']).reset_index(drop=True)
    c, h, l, v = g.close, g.high, g.low, g.volume
    hi60 = h.rolling(60).max(); lo60 = l.rolling(60).min()
    pos60 = ((c - lo60) / (hi60 - lo60).replace(0, 1e-9)).clip(0, 1)
    vr = (v / v.shift(1).rolling(5).mean()).replace([np.inf, -np.inf], np.nan)
    f = pd.DataFrame({'date': g.date, 'close': c, 'open': g.open,
                      'vr': vr, 'pos60': pos60})
    rec.append(f.assign(code=code))
feat = pd.concat(rec, ignore_index=True)

# 收益率 r1..r10：buy_date 开盘 → 第 h 个交易日收盘
pxmap = {}
for code, bd, op, cl in zip(raw.code.values, raw.date.values, raw.open.values, raw.close.values):
    pxmap.setdefault(code, {})[bd] = (op, cl)
t = t.drop(columns=['vr'], errors='ignore')
t = t.merge(feat, left_on=['code', 'sig_date'], right_on=['code', 'date'], how='left')
for h in range(1, 11):
    vals = []
    for code, bd in zip(t.code.values, t.buy_date.values):
        i = pos.get(bd); m = pxmap.get(code, {})
        if i is None or i + h >= ND or bd not in m:
            vals.append(np.nan); continue
        o = m[bd][0]; c2 = m.get(dates[i + h], (0, 0))[1]
        vals.append(round((c2 / o - 1) * 100, 2) if o > 0 and c2 > 0 else np.nan)
    t['r%d' % h] = vals

# 全市场成交额分位（emo_daily.amt）
emo = pd.read_sql_query("select date,amt from emo_daily where amt is not null order by date", db)
emo['date'] = emo['date'].astype(str).str[:10]
emo['amt'] = pd.to_numeric(emo.amt, errors='coerce')
emo['amt_pct'] = emo.amt.rolling(250, min_periods=60).apply(lambda x: 100 * (x <= x.iloc[-1]).mean(), raw=False)
t = t.merge(emo[['date', 'amt_pct']], left_on='sig_date', right_on='date', how='left')

t['bi'] = t.buy_date.map(pos)
t = t.dropna(subset=['bi']).copy(); t['bi'] = t['bi'].astype(int)
t['ord'] = range(len(t))

mask = (t.vr >= 2) & (t.pos60 <= 0.9) & (t.amt_pct >= 50)
t['keep'] = mask.fillna(False)
f = t[t.keep].copy()
f['rk'] = f.groupby('buy_date').cumcount() + 1
print('全样本竞价成交:', len(t), '  过滤后:', len(f), ' 信号日:', f.buy_date.nunique())
print('过滤后档位:', f.level.value_counts().to_dict(), ' 每日多票日:', (f.groupby('buy_date').size() >= 2).sum())

def trade_stats(g, h=3):
    s = (g['r%d' % h].dropna() - FEE)
    if len(s) == 0: return None
    w = s[s > 0]; l = s[s <= 0]
    return dict(n=len(s), win=round((s > 0).mean() * 100, 1), mean=round(s.mean(), 2),
                median=round(s.median(), 2), pl=round(w.mean() / abs(l.mean()), 2) if len(l) else None,
                pf=round(w.sum() / abs(l.sum()), 2) if len(l) and l.sum() != 0 else None)

def portfolio(sub, h=3, wf=50, wl=50, slots=5):
    tr = sub.dropna(subset=['r%d' % h]).sort_values(['bi', 'ord'])
    ev = {}
    for row in tr.itertuples(index=False):
        ev.setdefault(int(row.bi), []).append((row.level == '满仓猛干', float(getattr(row, 'r%d' % h)) - FEE))
    a = wf / 100.0; b = wl / 100.0
    cash = 1.0; eqv = 1.0; posl = []; eqs = np.empty(ND + 1); eqs[0] = 1.0
    peak = 1.0; mdd = 0.0; taken = []
    for j in range(ND):
        for isf, ret in ev.get(j, ()):
            if len(posl) >= slots: break
            alloc = min(eqv * (a if isf else b), cash)
            if alloc <= 1e-9: continue
            posl.append((j + h, alloc, ret)); cash -= alloc; taken.append(ret)
        k = 0
        while k < len(posl):
            if posl[k][0] <= j:
                cash += posl[k][1] * (1 + posl[k][2] / 100.0); posl.pop(k)
            else: k += 1
        mv = sum(al * (1 + ret / 100.0 * min(1.0, (j - (ex - h) + 0.5) / h)) for ex, al, ret in posl)
        eqv = cash + mv; eqs[j + 1] = eqv
        if eqv > peak: peak = eqv
        dd = eqv / peak - 1
        if dd < mdd: mdd = dd
    # 只用 2015-01-05 起算（dates 从 2014 起用于特征 warmup）
    start_i = pos['2015-01-05']; eq_s = eqs[start_i:]
    base = eq_s[0] if eq_s[0] > 0 else 1.0
    eq_s = eq_s / base
    rr = np.diff(eq_s) / eq_s[:-1]
    n_days = len(eq_s) - 1
    cagr = eq_s[-1] ** (252.0 / n_days) - 1
    sd = rr.std(ddof=1)
    sharpe = rr.mean() / sd * math.sqrt(252) if sd > 0 else np.nan
    # 重新算 MDD（起点归一后）
    pk = 1.0; mdd2 = 0.0
    for x in eq_s:
        pk = max(pk, x); mdd2 = min(mdd2, x / pk - 1)
    s = np.array(taken)
    w = s[s > 0]; l = s[s <= 0]
    yr_series = pd.Series(eq_s[1:], index=dates[start_i:])
    prev = 1.0; yearly = {}
    for yy in range(2015, 2027):
        sub_y = yr_series[yr_series.index.str[:4] == str(yy)]
        if len(sub_y):
            yearly[yy] = round((sub_y.iloc[-1] / prev - 1) * 100, 1); prev = sub_y.iloc[-1]
    return dict(final=round(eq_s[-1] * 100, 1), cagr=round(cagr * 100, 2), mdd=round(mdd2 * 100, 2),
                sharpe=round(sharpe, 2), n=len(s), win=round((s > 0).mean() * 100, 1),
                pl=round(w.mean() / abs(l.mean()), 2) if len(l) else None,
                pf=round(w.sum() / abs(l.sum()), 2) if len(l) and l.sum() != 0 else None,
                yearly=yearly)

print('\n===== 过滤后逐笔（T+3，净费）=====')
print('2015-2026:', trade_stats(f))
print('2015-2019:', trade_stats(f[f.sig_date < '2020-01-01']))
print('2020-2026:', trade_stats(f[f.sig_date >= '2020-01-01']))
print('\n===== 组合（T+3, 50/50, 5仓，费0.127%）=====')
print('过滤版·全部信号:', portfolio(f))
print('过滤版·只做每日第1只:', portfolio(f[f.rk == 1]))
print('过滤版·只做第1只 2015-2026 只看2015-2019:', portfolio(f[(f.rk == 1) & (f.sig_date < '2020-01-01')]))
print('过滤版·只做第1只 2020-2026:', portfolio(f[(f.rk == 1) & (f.sig_date >= '2020-01-01')]))
print('未过滤版·全部信号:', portfolio(t))
print('未过滤版·只做第1只:', portfolio(t[t.groupby('buy_date').cumcount() == 0]))

f.to_csv('/workspace/QuantDeskV3/v3_long_filtered_trades.csv', index=False)
t.to_csv('/workspace/QuantDeskV3/v3_long_all_trades_withfeat.csv', index=False)
print('\nsaved')

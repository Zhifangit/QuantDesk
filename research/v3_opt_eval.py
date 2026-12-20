# -*- coding: utf-8 -*-
"""候选过滤后的单笔超额/集中度/稳健性核查，并输出汇总 CSV。"""
import sqlite3, math
import numpy as np, pandas as pd

t = pd.read_csv('/workspace/QuantDeskV3/v3_trades_features.csv', dtype={'code': str})
t['code'] = t['code'].str.zfill(6); t['sig_date'] = t.sig_date.astype(str).str[:10]
t['buy_date'] = t.buy_date.astype(str).str[:10]
db = sqlite3.connect('/workspace/QuantDeskV3/data/quant.db')
dates = [str(r[0])[:10] for r in db.execute(
    "select distinct date from kline where (code like '60%' or code like '00%') and date>='2019-12-01' order by date")]
pos = {d: i for i, d in enumerate(dates)}; N = len(dates)
codes = [r[0] for r in db.execute("select distinct code from kline where code like '60%' or code like '00%'")]
cidx = {c: i for i, c in enumerate(codes)}
cl = np.full((len(codes), N), np.nan, dtype='float32')
for r in db.execute("select code,date,close from kline where date>='2019-12-01' and (code like '60%' or code like '00%')"):
    i = cidx.get(r[0]); j = pos.get(str(r[1])[:10])
    if i is not None and j is not None and r[2]: cl[i, j] = float(r[2])
bench = {}
for h in (1, 5, 10):
    a = cl[:, :N - h]; b = cl[:, h:]; m = (a > 0) & (b > 0) & np.isfinite(a) & np.isfinite(b)
    cnt = m.sum(0); s = np.where(m, b / a - 1, 0).sum(0)
    arr = np.full(N, np.nan, dtype='float32'); good = cnt > 50
    arr[:N - h][good] = (s[good] / cnt[good] * 100).astype('float32'); bench[h] = arr

# buy_date 对应 bench 索引（T+1 买入日）
t['bi'] = t.buy_date.map(pos)
for h in (1, 5, 10):
    t['b%d' % h] = [bench[h][int(bi)] if pd.notna(bi) and 0 <= int(bi) < N else np.nan for bi in t.bi]

# 成交额分位（用 250 日滚动）
# 已算好 amt_pct 在特征表

FILTERS = {
    'A 放量≥2 + 位置≤0.9': (t.vr >= 2) & (t.pos60 <= 0.9),
    'B 放量≥2 + 位置≤0.9 + 成交额前50%': (t.vr >= 2) & (t.pos60 <= 0.9) & (t.amt_pct >= 50),
    'D 放量≥2 + 成交额前50%': (t.vr >= 2) & (t.amt_pct >= 50),
    '原始全部': pd.Series(True, index=t.index),
}
rows = []
for nm, m in FILTERS.items():
    m = m.fillna(False).values
    for h in (5, 10):
        g = t[m].copy()
        s = g['r%d' % h].astype(float) - 0.127
        s = s.dropna()
        e = (g['r%d' % h] - g['b%d' % h]).dropna()
        w = s[s > 0]; l = s[s <= 0]
        sd = e.std(ddof=1)
        ex_t = e.mean() / (sd / math.sqrt(len(e))) if sd > 0 else np.nan
        # 集中度：最大5笔盈利 / 总盈利
        top5 = w.nlargest(5).sum() / w.sum() * 100 if len(w) and w.sum() > 0 else np.nan
        rows.append(dict(scheme=nm, h=h, n=len(s), win=round((s > 0).mean() * 100, 1),
                         mean=round(s.mean(), 2), median=round(s.median(), 2),
                         pl=round(w.mean() / abs(l.mean()), 2) if len(l) and l.mean() != 0 else None,
                         pf=round(w.sum() / abs(l.sum()), 2) if len(l) and l.sum() != 0 else None,
                         bench=round(g['b%d' % h].mean(), 2),
                         excess=round(e.mean(), 2), ex_t=round(ex_t, 2),
                         avgwin=round(w.mean(), 2), avgloss=round(l.mean(), 2),
                         top5_share=round(top5, 1),
                         win_2426=round(((s[g.loc[s.index, 'sig_date'].str[:4] >= '2024']) > 0).mean() * 100, 1),
                         mean_2426=round(s[g.loc[s.index, 'sig_date'].str[:4] >= '2024'].mean(), 2)))
out = pd.DataFrame(rows)
out.to_csv('/workspace/QuantDeskV3/v3_opt_candidates.csv', index=False)
print(out.to_string(index=False))

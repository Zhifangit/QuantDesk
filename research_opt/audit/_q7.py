# -*- coding: utf-8 -*-
import pandas as pd, numpy as np, os, sqlite3
R = r"C:\QuantDesk"
t = pd.read_csv(os.path.join(R, "v3_trades_features.csv"), dtype={'code': str})
t['code'] = t['code'].str.zfill(6)
t['sig_date'] = t['sig_date'].astype(str).str[:10]
print("rows", len(t), "dates", t.sig_date.nunique())
print("level dist", t.level.value_counts().to_dict())
for c in ('vr', 'pos60', 'amt_pct'):
    print(c, 'nonnull', t[c].notna().sum(), 'min', t[c].min(), 'max', t[c].max())
m_vr = t.vr >= 2
m_pos = t.pos60 <= 0.9
m_amt = t.amt_pct >= 50
for nm, m in [('vr>=2', m_vr), ('pos<=0.9', m_pos), ('amt_pct>=50', m_amt), ('triple', m_vr & m_pos & m_amt),
              ('vr&pos', m_vr & m_pos), ('all(True)', pd.Series(True, index=t.index))]:
    g = t[m.fillna(False)]
    for h in ('r3',):
        s = g[h].dropna() - 0.127
        w = s[s > 0]; l = s[s <= 0]
        print(f"{nm:12s} n={len(g):4d} dates={g.sig_date.nunique():4d} trades_with_r3={len(s):4d} win={100*(s>0).mean() if len(s) else float('nan'):.1f}% mean={s.mean() if len(s) else float('nan'):+.2f}% pf={(w.sum()/abs(l.sum())) if len(l) and l.sum()!=0 else float('nan'):.2f}")

# live amt_pct definition vs research: research includes current in window of 250; live uses previous 250 only
db = sqlite3.connect("file:" + r"C:/QuantDesk/data/quant.db".replace("\\", "/") + "?mode=ro", uri=True)
emo = pd.read_sql_query("select date,amt from emo_daily where amt is not null order by date", db)
emo['date'] = emo['date'].astype(str).str[:10]
emo['amt'] = pd.to_numeric(emo['amt'], errors='coerce')
emo['research'] = emo.amt.rolling(250, min_periods=60).apply(lambda x: 100 * (x <= x.iloc[-1]).mean(), raw=False)
def live_pct(i):
    win = emo.amt.iloc[max(0, i - 250):i + 1].dropna().values
    if len(win) < 30:
        return np.nan
    cur = win[-1]; hist = win[:-1]
    return 100.0 * sum(1 for a in hist if a <= cur) / len(hist)
emo['live'] = [live_pct(i) for i in range(len(emo))]
mm = emo.merge(t[['sig_date', 'amt_pct']].drop_duplicates(), left_on='date', right_on='sig_date', how='inner')
print("\namt_pct rows", len(mm), "max abs diff research-vs-live", (mm['research'] - mm['live']).abs().max())
print("crossing 50 threshold:", ((mm['research'] >= 50) != (mm['live'] >= 50)).sum())
print(mm.loc[((mm['research'] >= 50) != (mm['live'] >= 50)), ['date', 'research', 'live', 'amt_pct']].head(10).to_string())

# how many trades would pass with the 'amt' column already merged (same date) -> validate
print("\npass counts: research amt_pct>=50:", int((t.amt_pct >= 50).sum()), " live recomputed>=50:", int((mm.set_index('sig_date')['live'] >= 50).reindex(t.sig_date).fillna(False).sum()))

# breakdown of passing trades by level and tag, gap
f = t[(m_vr & m_pos & m_amt).fillna(False)]
print("\nfiltered levels", f.level.value_counts().to_dict(), "tags", f.tag.value_counts().to_dict())
print("filtered gap mean", f.gap.mean(), "min", f.gap.min(), "max", f.gap.max())
print("filtered by year:")
f2 = f.copy(); f2['yr'] = f2.sig_date.str[:4]
print(f2.groupby('yr').agg(n=('r3', 'count'), mean_r3=('r3', 'mean')).round(2).to_string())
print("\nfull trades r3 mean", t.r3.mean(), "n", t.r3.notna().sum())

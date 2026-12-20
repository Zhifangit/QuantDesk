# -*- coding: utf-8 -*-
import pandas as pd, os
R = r"C:\QuantDesk"
t = pd.read_csv(os.path.join(R, "v3_t1_t10_trades.csv"), dtype={'code': str})
print("tag counts", t.tag.value_counts().to_dict(), "verdict", t.verdict.value_counts().to_dict())
print("gap describe", t.gap.describe().to_dict())
print("gap>=2 count", int((t.gap >= 2).sum()), " gap<0 count", int((t.gap < 0).sum()), " gap>0.5", int((t.gap > 0.5).sum()))
print("vr unique", t.vr.unique()[:5])
print(t[t.gap > 0.49][['sig_date', 'code', 'level', 'tag', 'gap']].head(10).to_string())
# per-day count distribution and ordering: rows already sorted by date; check descending level? cannot see score.
cnt = t.groupby('sig_date').size()
print("per sig_date trades: mean", cnt.mean(), "max", cnt.max(), "dist", cnt.value_counts().sort_index().to_dict())
# first trade of day tag share
first = t.groupby('sig_date', sort=False).head(1)
print("first-of-day tag", first.tag.value_counts().to_dict(), "level", first.level.value_counts().to_dict())
# r3 stats unfiltered
s = t.r3.dropna() - 0.127
print("r3 unfiltered n", len(s), "win", round((s > 0).mean() * 100, 1), "mean", round(s.mean(), 2))

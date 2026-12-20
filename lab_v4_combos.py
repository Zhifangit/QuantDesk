# -*- coding: utf-8 -*-
"""把 47 策略扫描里最好的「急跌收阳 C」与 v4 反转入场条件做同口径对照：
   全部 T 日收盘信号 → T 日收盘买 → 固定 T+5 收盘卖，费用 0.127%，对比全A等权。"""
import sqlite3, numpy as np, pandas as pd, math, pickle

FEE = 0.127
db = sqlite3.connect('data/quant.db'); db.row_factory = sqlite3.Row
gdates = [str(r[0])[:10] for r in db.execute("select distinct date from kline where (code like '60%' or code like '00%') and date>='2019-12-01' order by date")]
gidx = {d: i for i, d in enumerate(gdates)}; N = len(gdates)
codes = [r[0] for r in db.execute("select distinct code from kline where code like '60%' or code like '00%'")]
cidx = {c: i for i, c in enumerate(codes)}
cl = np.full((len(codes), N), np.nan, dtype='float32')
for r in db.execute("select code,date,close from kline where date>='2019-12-01' and (code like '60%' or code like '00%')"):
    i = cidx.get(r[0]); j = gidx.get(str(r[1])[:10])
    if i is not None and j is not None and r[2]: cl[i, j] = float(r[2])
bench = {}
for h in (1, 5):
    a = cl[:, :N-h]; b = cl[:, h:]; m = (a > 0) & (b > 0) & np.isfinite(a) & np.isfinite(b)
    cnt = m.sum(0); s = np.where(m, b/a - 1, 0).sum(0); arr = np.full(N, np.nan, dtype='float32')
    good = cnt > 50; arr[:N-h][good] = (s[good]/cnt[good]*100).astype('float32'); bench[h] = arr

SIG = {}   # name -> list of (date,code,r5,b5,r1,b1)
for code in codes:
    rows = db.execute("select date,open,high,low,close,volume from kline where code=? and date>='2018-06-01' order by date", (code,)).fetchall()
    if len(rows) < 260: continue
    d = pd.DataFrame([dict(r) for r in rows]); d['date'] = d['date'].astype(str).str[:10]
    for k in ('open','high','low','close','volume'): d[k] = pd.to_numeric(d[k], errors='coerce')
    d = d.dropna(subset=['open','high','low','close']).reset_index(drop=True)
    c,o,h,l,v = d.close,d.open,d.high,d.low,d.volume
    r1 = (c/c.shift(1)-1)*100
    ma20 = c.rolling(20).mean()
    hi60 = h.rolling(60).max(); lo60 = l.rolling(60).min()
    pos60 = ((c-lo60)/(hi60-lo60).replace(0,1e-9)).clip(0,1)
    vr = (v/v.shift(1).rolling(5).mean()).replace([np.inf,-np.inf], np.nan).fillna(1)
    pc = c.shift(1); tr = pd.concat([h-l,(h-pc).abs(),(l-pc).abs()],axis=1).max(axis=1)
    atrp = tr.rolling(20).mean()/c*100
    diff = c.diff(); up = diff.clip(lower=0).ewm(alpha=1/6, adjust=False).mean(); dn = (-diff.clip(upper=0)).ewm(alpha=1/6, adjust=False).mean()
    rsi6 = 100-100/(1+up/dn.replace(0,1e-9))
    did = np.array([gidx.get(x,-1) for x in d.date], dtype=int)
    cmap = dict(zip(d.date, c.values))
    valid = (np.arange(len(d)) >= 60) & (c.values > 1) & (v.values > 0) & (r1.abs().values < 9.75) & (did >= gidx['2020-01-02']) & (did <= gidx['2026-12-18'])
    def add(name, mask):
        idx = np.where(valid & np.asarray(mask.fillna(False).values if hasattr(mask,'fillna') else mask, dtype=bool))[0]
        if len(idx) == 0: return
        lst = SIG.setdefault(name, [])
        for k in idx:
            gi = did[k]
            if gi < 0 or gi+5 >= N: continue
            t5 = cmap.get(gdates[gi+5]); t1 = cmap.get(gdates[gi+1])
            if t5 is None or t1 is None: continue
            lst.append((d.date.iloc[k], code, (t5/c.values[k]-1)*100, bench[5][gi], (t1/c.values[k]-1)*100, bench[1][gi]))
    v4 = (rsi6 <= 35) & (pos60 <= 0.30) & (r1 >= -7) & (r1 <= -3) & (atrp >= 2.5)
    yang = c > o
    add('V4 原版入场(rsi6≤35,pos≤.3,-7~-3,atr≥2.5)', v4)
    add('V4+收阳', v4 & yang)
    add('V4 放宽跌幅(≤-3,不限-7)+收阳', (rsi6 <= 35) & (pos60 <= 0.30) & (r1 <= -3) & (atrp >= 2.5) & yang)
    add('V4 换放量(vr≥1.2)', v4 & (vr >= 1.2))
    add('C 急跌≥6%+收阳', (r1 <= -6) & yang)
    add('C + V4四项全满足', (r1 <= -6) & yang & v4)
    add('C + rsi6≤35', (r1 <= -6) & yang & (rsi6 <= 35))
    add('C + pos≤0.30', (r1 <= -6) & yang & (pos60 <= 0.30))
    add('C + 缩量vr≤1.2', (r1 <= -6) & yang & (vr <= 1.2))
    add('C + 放量vr≥1.2', (r1 <= -6) & yang & (vr >= 1.2))
    add('急跌≥6%+收阳 + v4全部 + 放量', (r1 <= -6) & yang & v4 & (vr >= 1.2))
    add('C+rsi6≤35+pos≤.3', (r1 <= -6) & yang & (rsi6 <= 35) & (pos60 <= 0.30))
    add('C+rsi6≤35+放量', (r1 <= -6) & yang & (rsi6 <= 35) & (vr >= 1.2))
    add('C+pos≤.3+放量', (r1 <= -6) & yang & (pos60 <= 0.30) & (vr >= 1.2))
    add('C+rsi6≤35+pos≤.3+放量', (r1 <= -6) & yang & (rsi6 <= 35) & (pos60 <= 0.30) & (vr >= 1.2))
    add('C+vr>=2.5', (r1 <= -6) & yang & (vr >= 2.5))
    add('C+vr<2.5', (r1 <= -6) & yang & (vr < 2.5))
    add('C+rsi6≤35+vr<2.5', (r1 <= -6) & yang & (rsi6 <= 35) & (vr < 2.5))
    add('C+atr≥5', (r1 <= -6) & yang & (atrp >= 5))
    add('C+atr<5', (r1 <= -6) & yang & (atrp < 5))

def st(nm, lst):
    df = pd.DataFrame(lst, columns=['date','code','r5','b5','r1','b1'])
    if len(df) < 10: return None
    r = df.r5 - FEE; ex = df.r5 - df.b5; ex1 = df.r1 - df.b1
    sd = ex.std(ddof=1)
    return dict(name=nm, n=len(df), win5=round((r > 0).mean()*100,1), net5=round(r.mean(),2),
                med5=round(r.median(),2), ex5=round(ex.mean(),2),
                t5=round(ex.mean()/(sd/math.sqrt(len(ex))),2), win1=round((df.r1 > 0).mean()*100,1),
                ex1=round(ex1.mean(),2), win5_2426=round((r[df.date.str[:4].astype(int) >= 2024] > 0).mean()*100,1))
pickle.dump(SIG, open('lab_v4_vs_C_events.pkl','wb'))
rows = [x for x in (st(nm, l) for nm, l in SIG.items()) if x]
out = pd.DataFrame(rows).sort_values('win5', ascending=False)
print(out.to_string(index=False))
out.to_csv('lab_v4_vs_C2.csv', index=False)

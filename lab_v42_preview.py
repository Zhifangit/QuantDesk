# -*- coding: utf-8 -*-
"""v4.2 改造预演：入场=急跌≥6%+收阳+ATR≥2.5；共振=超卖(RSI6≤35)/低位(pos≤0.30)/放量(1.2≤vr<2.5)；
   T日收盘买→T+5收盘卖，费0.127%，对比全A等权；分 3/3、2/3、1/3、0 档与 regime 通过与否。"""
import sqlite3, numpy as np, pandas as pd, math
FEE=0.127
db=sqlite3.connect('data/quant.db'); db.row_factory=sqlite3.Row
gdates=[str(r[0])[:10] for r in db.execute("select distinct date from kline where (code like '60%' or code like '00%') and date>='2019-12-01' order by date")]
gidx={d:i for i,d in enumerate(gdates)}; N=len(gdates)
codes=[r[0] for r in db.execute("select distinct code from kline where code like '60%' or code like '00%'")]
cidx={c:i for i,c in enumerate(codes)}
cl=np.full((len(codes),N),np.nan,dtype='float32')
for r in db.execute("select code,date,close from kline where date>='2019-12-01' and (code like '60%' or code like '00%')"):
    i=cidx.get(r[0]); j=gidx.get(str(r[1])[:10])
    if i is not None and j is not None and r[2]: cl[i,j]=float(r[2])
bench={}
for h in (5,):
    a=cl[:,:N-h]; b=cl[:,h:]; m=(a>0)&(b>0)&np.isfinite(a)&np.isfinite(b)
    cnt=m.sum(0); s=np.where(m,b/a-1,0).sum(0); arr=np.full(N,np.nan,dtype='float32')
    good=cnt>50; arr[:N-h][good]=(s[good]/cnt[good]*100).astype('float32'); bench[h]=arr
# regime 历史（复刻 market_temp.compute 的 expanding 分位）
emo=db.execute("select date,red,green,zt,dt,zbr,lb,maxboard,amt from emo_daily order by date").fetchall()
def _f(x):
    try: v=float(x); return v if v==v else None
    except: return None
hist=[]; reg_temp={}; reg_zbr={}
for i,r in enumerate(emo):
    hist.append(r)
    d=str(r['date'])[:10]
    def col(k): return [_f(h[k]) for h in hist]
    red=_f(r['red']); green=_f(r['green']); raw=[]
    if red is not None and green is not None and red+green>0: raw.append((0.20, red/(red+green)*100))
    zt=_f(r['zt']); dt=_f(r['dt']); zbr=_f(r['zbr']); lb=_f(r['lb']); mb=_f(r['maxboard']); amt=_f(r['amt'])
    if zt is not None:
        diffs=[a-b for a,b in zip(col('zt'),col('dt')) if a is not None and b is not None]
        if len(diffs)>20:
            cur=zt-(dt or 0); raw.append((0.15, 100.0*sum(1 for x in diffs if x<=cur)/len(diffs)))
    if mb is not None:
        vs=[x for x in col('maxboard') if x is not None]
        if len(vs)>20: raw.append((0.12, 100.0*sum(1 for x in vs if x<=mb)/len(vs)))
    if zbr is not None:
        vs=[x for x in col('zbr') if x is not None]
        if len(vs)>20: raw.append((0.10, 100.0-100.0*sum(1 for x in vs if x<=zbr)/len(vs)))
    if amt is not None:
        vs=[x for x in col('amt') if x is not None]
        if len(vs)>20: raw.append((0.13, 100.0*sum(1 for x in vs if x<=amt)/len(vs)))
    if lb is not None:
        vs=[x for x in col('lb') if x is not None]
        if len(vs)>20: raw.append((0.10, 100.0*sum(1 for x in vs if x<=lb)/len(vs)))
    tw=sum(w for w,_ in raw)
    reg_temp[d]=sum(w*s for w,s in raw)/tw if tw>0 else 50.0
    reg_zbr[d]=zbr if zbr is not None else None

rows=[]
for code in codes:
    rr=db.execute("select date,open,high,low,close,volume from kline where code=? and date>='2018-06-01' order by date",(code,)).fetchall()
    if len(rr)<260: continue
    d=pd.DataFrame([dict(r) for r in rr]); d['date']=d['date'].astype(str).str[:10]
    for k in ('open','high','low','close','volume'): d[k]=pd.to_numeric(d[k],errors='coerce')
    d=d.dropna(subset=['open','high','low','close']).reset_index(drop=True)
    c,o,h,l,v=d.close,d.open,d.high,d.low,d.volume
    r1=(c/c.shift(1)-1)*100
    hi60=h.rolling(60).max(); lo60=l.rolling(60).min()
    pos60=((c-lo60)/(hi60-lo60).replace(0,1e-9)).clip(0,1)
    vr=(v/v.shift(1).rolling(5).mean()).replace([np.inf,-np.inf],np.nan).fillna(1)
    pc=c.shift(1); tr=pd.concat([h-l,(h-pc).abs(),(l-pc).abs()],axis=1).max(axis=1)
    atrp=tr.rolling(20).mean()/c*100
    diff=c.diff(); up=diff.clip(lower=0).ewm(alpha=1/6,adjust=False).mean(); dn=(-diff.clip(upper=0)).ewm(alpha=1/6,adjust=False).mean()
    rsi6=100-100/(1+up/dn.replace(0,1e-9))
    did=np.array([gidx.get(x,-1) for x in d.date],dtype=int)
    cmap=dict(zip(d.date,c.values))
    valid=(np.arange(len(d))>=60)&(c.values>1)&(v.values>0)&(r1.abs().values<9.75)&(did>=gidx['2020-01-02'])&(did<=gidx['2026-12-18'])
    gate=valid&(r1.values<=-6)&(c.values>o.values)&(atrp.values>=2.5)
    for k in np.where(gate)[0]:
        gi=did[k]
        if gi+5>=N: continue
        t5=cmap.get(gdates[gi+5])
        if t5 is None: continue
        sm=(rsi6.iloc[k]<=35); lw=(pos60.iloc[k]<=0.30); fl=(1.2<=vr.iloc[k]<2.5)
        rows.append((d.date.iloc[k], code, (t5/c.values[k]-1)*100, bench[5][gi],
                     int(sm)+int(lw)+int(fl), int(sm), int(lw), int(fl),
                     int(reg_temp.get(str(d.date.iloc[k])[:10],0)>=55 and (reg_zbr.get(str(d.date.iloc[k])[:10]) or 0)>=23.9)))
df=pd.DataFrame(rows,columns=['date','code','r5','b5','nhit','sm','lw','fl','reg'])
def st(g):
    if len(g)<5: return f'n={len(g)}'
    r=g.r5-FEE; ex=g.r5-g.b5; sd=ex.std(ddof=1)
    return (f"n={len(g)} 胜率{(r>0).mean()*100:.1f}% 净{r.mean():+.2f}% 中位{r.median():+.2f}% 超额{ex.mean():+.2f}%"
            f" t={ex.mean()/(sd/math.sqrt(len(ex))) if len(ex)>1 else 0:.2f} 2024+胜率{((r[g.date.str[:4].astype(int)>=2024])>0).mean()*100:.1f}%")
print('C+ATR≥2.5 全部:', st(df))
for k in (3,2,1,0): print(f'共振 {k}/3:', st(df[df.nhit==k]))
print('regime pass:', st(df[df.reg==1]), '| fail:', st(df[df.reg==0]))
print('regime pass & 3/3:', st(df[(df.reg==1)&(df.nhit==3)]))
print('regime pass & 2/3:', st(df[(df.reg==1)&(df.nhit==2)]))
print('regime pass & nhit>=2:', st(df[(df.reg==1)&(df.nhit>=2)]))
print('放量 1.2~2.5 undefined:', df.fl.value_counts().to_dict())
df.to_csv('lab_v42_preview.csv',index=False)

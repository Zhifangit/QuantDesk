# -*- coding: utf-8 -*-
"""对初筛里表现最好的“急跌收阳/超跌”类策略做稳健性、参数敏感性与止盈止损网格。"""
import math, os, pickle, sqlite3, numpy as np, pandas as pd

DB='data/quant.db'; FEE=0.127
START='2020-01-02'; END='2026-12-18'

def main():
    db=sqlite3.connect(DB); db.row_factory=sqlite3.Row
    gdates=[str(r[0])[:10] for r in db.execute("select distinct date from kline where (code like '60%' or code like '00%') and date>='2019-12-01' order by date")]
    gidx={d:i for i,d in enumerate(gdates)}
    codes=[r[0] for r in db.execute("select distinct code from kline where code like '60%' or code like '00%'")]
    # bench
    cidx={c:i for i,c in enumerate(codes)}
    N=len(gdates); cl=np.full((len(codes),N),np.nan,dtype='float32')
    for r in db.execute("select code,date,close from kline where date>='2019-12-01' and (code like '60%' or code like '00%')"):
        i=cidx.get(r[0]); j=gidx.get(str(r[1])[:10])
        if i is not None and j is not None and r[2]: cl[i,j]=float(r[2])
    bench={}
    for h in (1,5):
        a=cl[:,:N-h]; b=cl[:,h:]; m=(a>0)&(b>0)&np.isfinite(a)&np.isfinite(b)
        cnt=m.sum(0); s=np.where(m,b/a-1,0).sum(0); arr=np.full(N,np.nan,dtype='float32')
        good=cnt>50; arr[:N-h][good]=(s[good]/cnt[good]*100).astype('float32'); bench[h]=arr
    hs=pd.Series({str(r['date'])[:10]:float(r['hs300']) for r in db.execute("select date,hs300 from emo_daily where hs300 is not null")}).reindex(gdates).ffill().bfill()
    hs20=(hs>hs.rolling(20).mean()).values
    # events
    EV={}   # name -> list of dict(date, code, r1, r5, b1, b5, entry)
    def key(name): EV.setdefault(name,[])
    fc={'A_急跌5收阳': lambda d: (d.ret1<=-5)&(d.c>d.o),
        'B_急跌4收阳': lambda d: (d.ret1<=-4)&(d.c>d.o),
        'C_急跌6收阳': lambda d: (d.ret1<=-6)&(d.c>d.o),
        'D_急跌5收阳+MA60上': lambda d: (d.ret1<=-5)&(d.c>d.o)&(d.c>d.ma60),
        'E_急跌5收阳+低位': lambda d: (d.ret1<=-5)&(d.c>d.o)&(d.pos60<0.3),
        'F_急跌5收阳+非低位': lambda d: (d.ret1<=-5)&(d.c>d.o)&(d.pos60>=0.3),
        'G_急跌5收阳+缩量': lambda d: (d.ret1<=-5)&(d.c>d.o)&(d.volr<1.2),
        'H_急跌5收阳+放量': lambda d: (d.ret1<=-5)&(d.c>d.o)&(d.volr>=1.2),
        'I_急跌5收阳+收盘上半': lambda d: (d.ret1<=-5)&(d.c>d.o)&(((d.c-d.l)/(d.h-d.l+1e-9))>=0.6),
        'J_急跌5收阳+HS300>MA20': lambda d: (d.ret1<=-5)&(d.c>d.o)&d.tim,
        'K_急跌5收阳+站上MA20': lambda d: (d.ret1<=-5)&(d.c>d.o)&(d.c>d.ma20),
        'L_急跌3~8收阳': lambda d: (d.ret1<=-3)&(d.ret1>=-8)&(d.c>d.o),
        'M_5日跌12收阳': lambda d: (d.ret5<=-12)&(d.c>d.o),
        'N_BIAS20<-10%': lambda d: d.bias20<-10,
        'O_RSI6<20': lambda d: d.rsi6<20,
        'P_低波ATR<2+站上MA20': lambda d: (d.atrp<2)&(d.c>d.ma20)&(d.ma20>d.ma20.shift(1)),
        'Q_急跌5收阳+非ST价>2': lambda d: (d.ret1<=-5)&(d.c>d.o)&(d.c>2),
        'R_急跌5收阳+大盘>-2%': lambda d: (d.ret1<=-5)&(d.c>d.o)&(d.mkt>-2),
    }
    for code in codes:
        rows=db.execute("select date,open,high,low,close,volume from kline where code=? and date>='2018-06-01' order by date",(code,)).fetchall()
        if len(rows)<260: continue
        d=pd.DataFrame([dict(r) for r in rows]); d['date']=d['date'].astype(str).str[:10]
        for k in ('open','high','low','close','volume'): d[k]=pd.to_numeric(d[k],errors='coerce')
        d=d.dropna(subset=['open','high','low','close']).reset_index(drop=True)
        c,o,h,l,v=d.close,d.open,d.high,d.low,d.volume
        d['ret1']=(c/c.shift(1)-1)*100; d['ret5']=(c/c.shift(5)-1)*100
        d['ma20']=c.rolling(20).mean(); d['ma60']=c.rolling(60).mean()
        hi60=h.rolling(60).max(); lo60=l.rolling(60).min()
        d['pos60']=((c-lo60)/(hi60-lo60).replace(0,1e-9)).clip(0,1)
        d['volr']=(v/v.shift(1).rolling(5).mean()).replace([np.inf,-np.inf],np.nan).fillna(1)
        pc=c.shift(1); tr=pd.concat([h-l,(h-pc).abs(),(l-pc).abs()],axis=1).max(axis=1)
        d['atrp']=tr.rolling(20).mean()/c*100
        diff=c.diff(); up=diff.clip(lower=0).ewm(alpha=1/6,adjust=False).mean(); dn=(-diff.clip(upper=0)).ewm(alpha=1/6,adjust=False).mean()
        d['rsi6']=100-100/(1+up/dn.replace(0,1e-9))
        d['bias20']=(c/d.ma20-1)*100
        did=np.array([gidx.get(x,-1) for x in d.date],dtype=int)
        d['did']=did
        d['tim']=[hs20[g] if g>=0 else False for g in did]
        d['mkt']=[(hs.values[g]/hs.values[g-1]-1)*100 if g>0 else 0 for g in did]
        d['c']=c.values; d['o']=o.values; d['volr']=d['volr'].values; etc=None
        # forward returns dict
        cmap=dict(zip(d.date,c.values))
        r1=np.full(len(d),np.nan); r5=np.full(len(d),np.nan); b1=np.full(len(d),np.nan); b5=np.full(len(d),np.nan)
        for k,gi in enumerate(did):
            if gi<0: continue
            if gi+1<N:
                t=cmap.get(gdates[gi+1]);
                if t: r1[k]=(t/c.values[k]-1)*100; b1[k]=bench[1][gi]
            if gi+5<N:
                t=cmap.get(gdates[gi+5]);
                if t: r5[k]=(t/c.values[k]-1)*100; b5[k]=bench[5][gi]
        base=(np.arange(len(d))>=60)&(c.values>1)&(v.values>0)&(d.ret1.abs().values<9.75)&(did>=gidx[START])&(did<=gidx[END])
        for nm,f in fc.items():
            try: mk=f(d).fillna(False).values.astype(bool)
            except Exception: continue
            idx=np.where(base&mk)[0]
            if len(idx)==0: continue
            lst=EV.setdefault(nm,[])
            for k in idx:
                lst.append((d.date.iloc[k], code, r1[k], r5[k], b1[k], b5[k], float(c.values[k])))
    pickle.dump(EV, open('lab_events.pkl','wb'))
    # summarize variants by year
    print('variant'.ljust(24),'n','win5','net5','ex5','t5','ex1','t1','years+','year win range')
    rows=[]
    for nm,lst in EV.items():
        if len(lst)<30: continue
        df=pd.DataFrame(lst,columns=['date','code','r1','r5','b1','b5','entry'])
        df=df[np.isfinite(df.r5)]
        if len(df)<30: continue
        df['y']=df.date.str[:4]; df['g']= -np.isfinite(df.b5)
        ex=df.r5-df.b5; net=df.r5-FEE
        sd=ex.std(ddof=1); tex=ex.mean()/(sd/math.sqrt(len(ex))) if sd>0 else 0
        by=df.assign(ex=ex).groupby('y').agg(n=('r5','size'),win=('r5',lambda s:(s>0).mean()*100),avg=('r5','mean'),ex=('ex','mean'))
        wy=df.groupby('y').r5.mean()
        dfe=df.assign(ex=ex)[df.y.astype(int)<=2023]; dfl=df.assign(ex=ex)[df.y.astype(int)>=2024]
        rows.append(dict(name=nm,n=len(df),win5=round((df.r5>0).mean()*100,1),net5=round(net.mean(),2),
                         ex_early=round(dfe.ex.mean(),2), win_early=round((dfe.r5>0).mean()*100,1),
                         ex_late=round(dfl.ex.mean(),2), win_late=round((dfl.r5>0).mean()*100,1),
                         ex5=round(ex.mean(),2),t5=round(tex,2),
                         ex1=round((df.r1-df.b1).mean(),2),
                         t1=round((df.r1-df.b1).mean()/max((df.r1-df.b1).std(ddof=1)/math.sqrt(df.r1.notna().sum()),1e-9),2),
                         yrs_pos=int((by.ex>0).sum()), yrs=len(by), ywin_min=round(by.win.min(),1),ywin_max=round(by.win.max(),1)))
    out=pd.DataFrame(rows).sort_values('win5',ascending=False)
    print(out.to_string(index=False))
    out.to_csv('strategy_lab_deep_variants.csv',index=False)
    # 年度明细 for best variants
    for nm in ('C_急跌6收阳','E_急跌5收阳+低位','H_急跌5收阳+放量'):
        lst=EV.get(nm,[])
        if not lst: continue
        df=pd.DataFrame(lst,columns=['date','code','r1','r5','b1','b5','entry']); df['y']=df.date.str[:4]
        g=df.groupby('y').agg(n=('r5','size'),win=('r5',lambda s:(s>0).mean()*100),avg=('r5','mean'),ex=('r5',lambda s: np.nan))
        g['ex']=df.assign(ex=df.r5-df.b5).groupby('y').ex.mean()
        print('\n'+nm); print(g.round(2).to_string())
    if os.environ.get('SKIP_GRID'):
        return
    # ---------- 出场网格（急跌5收阳 A & 带条件 I/D/Q） ----------
    print('\n=== 出场网格（收盘确认止盈/止损/最长持有） ===')
    for nm in ('A_急跌5收阳','I_急跌5收阳+收盘上半','Q_急跌5收阳+非ST价>2','M_5日跌12收阳'):
        lst=EV.get(nm,[])
        if len(lst)<50: continue
        # 重新载入每个 code 的收盘字典用事件entry & date；为避免再查，简化用 r1/r5 only不行→需日线
        # 组装：重新查 db per event可能慢（852~26k），这里仅做 A/Q/I 及 M 的前 6000 个信号抽样以控时
        ev=lst[:6000]
        # 建 code close date map
        cmaps={}
        for d0,c,_r1,_r5,_b1,_b5,e0 in ev:
            if c not in cmaps:
                rr=db.execute("select date,close from kline where code=? and date>='2019-12-01' order by date",(c,)).fetchall()
                cmaps[c]={str(x['date'])[:10]:float(x['close']) for x in rr if x['close']}
        gridd=[]
        for tp in (1.5,2,3,4,5,6):
            for sl in (3,5,8):
                for mh in (5,10,20):
                    rets=[]
                    for d0,c,_r1,_r5,_b1,_b5,e0 in ev:
                        gi=gidx.get(d0); cm=cmaps.get(c,{})
                        if gi is None: continue
                        ex_px=e0*(1+tp/100); sl_px=e0*(1-sl/100); px=None
                        for k in range(1,mh+1):
                            if gi+k>=N: break
                            cc=cm.get(gdates[gi+k])
                            if cc is None: continue
                            if cc>=ex_px: px=cc; break
                            if cc<=sl_px: px=cc; break
                        if px is None:
                            if gi+mh<N: px=cm.get(gdates[gi+mh])
                        if px is None: continue
                        rets.append((px/e0-1)*100-FEE)
                    if len(rets)>50:
                        a=np.array(rets)
                        gridd.append(dict(tp=tp,sl=sl,mh=mh,n=len(a),win=round((a>0).mean()*100,1),net=round(a.mean(),2)))
        gd=pd.DataFrame(gridd)
        print('\n',nm,'出场网格 top8 by win(净):')
        print(gd.sort_values('win',ascending=False).head(8).to_string(index=False))
        print(nm,'出场网格 top8 by net:')
        print(gd.sort_values('net',ascending=False).head(8).to_string(index=False))
        gd.to_csv(f'exit_grid_{nm[:1]}.csv',index=False)

if __name__=='__main__':
    main()

# -*- coding: utf-8 -*-
import pandas as pd, sqlite3, numpy as np, sys, json, os
sys.stdout.reconfigure(encoding='utf-8'); pd.set_option('display.width',360); pd.set_option('display.max_columns',50)
ROOT=r'C:\QuantDesk'
cdf=pd.read_pickle(ROOT+r'\research_opt\fast_candidates.pkl'); cdf['code']=cdf.code.str.zfill(6)
con=sqlite3.connect('file:C:/QuantDesk/data/quant.db?mode=ro',uri=True); con.row_factory=sqlite3.Row
rows=con.execute("select s.code,s.name from spot s join ext_quote e on e.code=s.code where (s.code like '00%' or s.code like '60%') and e.float_mv>=100 and e.float_mv<=99999").fetchall()
fmv={r['code'] for r in rows if not any(k in (r['name'] or '') for k in ('ST','退'))}; name={r['code']:r['name'] for r in rows}
dates=[str(r[0])[:10] for r in con.execute("select distinct date from kline where (code like '60%' or code like '00%') order by date")]
pos={d:i for i,d in enumerate(dates)}
# December top10 from cache: sig dates 12-01..12-17
d=cdf[(cdf.code.isin(fmv))&(cdf.sig_date>='2026-12-01')&(cdf.sig_date<='2026-12-18')].copy()
d['_lv']=np.where(d.level=='满仓猛干',0,1); d=d.sort_values(['sig_date','_lv','score','code'],ascending=[True,True,False,True]); d['rk_all']=d.groupby('sig_date').cumcount()+1
top=d[d.rk_all<=10].copy()
top['quality']=(top.vol_ratio>=2)&(top.vol_ratio<=3)&(top.pos_in_60d<=0.9)&(top.amt_pct>=50)&(top.ret60<=20)
top['auction_buy']=top.verdict.isin(['出手','谨慎出手'])
top['name']=top.code.map(name).fillna(top.code)
top['board']='筛选榜(top10公式可买档)'; top['quality_pass']=top.quality.astype(int)
# 12-18 top10 from screen_top table (no next-day return yet)
s18=[dict(r) for r in con.execute("select * from screen_top where date='2026-12-18' order by \"rank\"")]
print('screen_top 12-18:',len(s18),[(r['rank'],r['code'],r['name'],r['score'],r['quality_pass']) for r in s18[:3]])
# normalize columns for 12-18
for r in s18:
    r['sig_date']='2026-12-18'; r['rk_all']=r['rank']; r['score']=r['score']; r['level']=r['level'];
    r['vol_ratio']=r['vol_ratio']; r['pos_in_60d']=r['pos_in_60d']; r['ret60']=r['ret60']; r['amt_pct']=1.6; r['verdict']='待12-21竞价'; r['quality']=False; r['quality_pass']=0; r['auction_buy']=False; r['buy_date']=None; r['name']=r.get('name') or name.get(r['code'],r['code']); r['board']='筛选榜(top10公式可买档)'
cols=['sig_date','code','name','rk_all','score','level','vol_ratio','pos_in_60d','ret60','amt_pct','quality_pass','verdict','auction_buy','buy_date']
t18=pd.DataFrame([{c:r.get(c) for c in cols} for r in s18])
top2=top[cols].copy(); top2['amt_pct']=top2['amt_pct'].replace({x:round(x,1) for x in top2['amt_pct']})
alltop=pd.concat([top2,t18],ignore_index=True); alltop['rank']=alltop['rk_all']; alltop['quality_pass']=alltop['quality_pass'].astype(int)
# compute forward returns from T+1 open to:
#  - buy_date close (T+1), +2 close (T+2), +3 close (T+3), and latest available close on/before 2026-12-18
def kline_map(code):
    rs=con.execute("select date,open,close from kline where code=? and date>='2026-11-20' and date<='2026-12-18' order by date",(code,)).fetchall()
    return {str(x['date'])[:10]:(float(x['open']) if x['open'] else None,float(x['close']) if x['close'] else None) for x in rs}
rets={}
for row in alltop.itertuples():
    sd=row.sig_date; bd=row.buy_date
    if not bd or bd not in pos: continue
    km=kline_map(row.code); i=pos[bd]; bo=km.get(bd,(None,None))[0]
    if not bo: continue
    o={}
    o['buy_open']=round(bo,3)
    for h,label in [(1,'d1'),(2,'d2'),(3,'d3'),(5,'d5')]:
        j=i+h-1
        if j<len(dates) and dates[j]<= '2026-12-18' and dates[j] in km:
            o[label]=round((km[dates[j]][1]/bo-1)*100,2)
    # latest close on/before 12-18
    lastd=max([x for x in km if x<='2026-12-18'] or [None])
    if lastd: o['latest']=round((km[lastd][1]/bo-1)*100,2); o['latest_date']=lastd
    o['buy_date']=bd
    rets[(sd,row.code)]=o
for lab in ['buy_open','d1','d2','d3','d5','latest']:
    alltop[lab]=[rets.get((r.sig_date,r.code),{}).get(lab,np.nan) for r in alltop.itertuples()]
alltop['latest_date']=[rets.get((r.sig_date,r.code),{}).get('latest_date','') for r in alltop.itertuples()]
# summary by sig date
def agg(x):
    x=pd.to_numeric(x,errors='coerce').dropna(); return len(x),round(float(x.mean()),2) if len(x) else None,round(float((x>0).mean()*100),1) if len(x) else None
print('\n=== daily top10 observation summary ===')
daily=[]
for sd,g in alltop.groupby('sig_date'):
    row=dict(date=sd,amt_pct=(round(float(g.amt_pct.iloc[0]),1) if 'amt_pct' in g else None), top10=len(g), quality_pass=int(g.quality_pass.sum()), auction_buy=int(g.auction_buy.sum()))
    for lab in ['d1','d2','d3','latest']:
        n,m,w=agg(g[lab]); row[lab+'_n']=n; row[lab+'_mean']=m; row[lab+'_win']=w
    daily.append(row)
dd=pd.DataFrame(daily); print(dd.to_string(index=False))
print('\noverall top10 observation:')
for lab in ['d1','d2','d3','d5','latest']:
    n,m,w=agg(alltop[lab]); print(lab,'n',n,'mean',m,'win',w)
print('unique codes in top10:',alltop.code.nunique(),'rows:',len(alltop),'quality_pass rows:',int(alltop.quality_pass.sum()),'auction_buy rows:',int(alltop.auction_buy.sum()))
# top1 per day observation
r1=alltop[alltop['rank']==1].copy()
print('\n=== daily rank1 observation ===')
for r in r1.itertuples(): print(r.sig_date,r.code,r.name,'score',r.score,'quality',r.quality_pass,'verdict',r.verdict,'latest',r.latest)
for lab in ['d1','d2','d3','latest']:
    n,m,w=agg(r1[lab]); print('rank1',lab,'n',n,'mean',m,'win',w)
# quality-pass ignoring amt_pct
q2=(alltop.vol_ratio>=2)&(alltop.vol_ratio<=3)&(alltop.pos_in_60d<=0.9)&(alltop.ret60<=20)
print('\nTop10 passing other quality filters (ignoring amt_pct):',int(q2.sum()),'of',len(alltop),'| with auction_buy:',int((q2 & alltop.auction_buy.astype(bool)).sum()))
print(alltop[q2][['sig_date','code','name','score','vol_ratio','pos_in_60d','ret60','auction_buy']].to_string(index=False))
# save CSV
out_csv=ROOT+r'\research_opt\dec2026_screen_review.csv'
alltop.to_csv(out_csv,index=False,encoding='utf-8-sig')
summary={'range':'2026-12-01..2026-12-18','signal_days':sorted(alltop.sig_date.unique().tolist()),'top10_rows':len(alltop),'unique_codes':int(alltop.code.nunique()),'quality_pass_rows':int(alltop.quality_pass.sum()),'auction_buy_rows':int(alltop.auction_buy.sum()),'rank1_n':len(r1),'top10_other_filters_ignore_amt':int(q2.sum()),'daily':dd.to_dict('records'),'overall':{lab:dict(zip(['n','mean','win'],agg(alltop[lab]))) for lab in ['d1','d2','d3','d5','latest']}}
json.dump(summary,open(ROOT+r'\research_opt\dec2026_screen_review.json','w',encoding='utf-8'),ensure_ascii=False,indent=1,default=str)
print('\nsaved',out_csv)
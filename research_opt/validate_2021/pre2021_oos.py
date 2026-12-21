# -*- coding: utf-8 -*-
"""时间外样本辅助验证：fmv100 票池、2015-01-05..2020-12-31（在 2021–2026 研究窗口之前）。
用 fast_candidates（当前 base 档位/竞价，不含前视标签）重放 baseline、vr 放宽、topN 等候选；
只做诊断，不改代码。注意 fmv 仍是 2026-12 当前快照，存在近似。
"""
import os, sys, json, sqlite3, time
import numpy as np
import pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'research_opt', 'validate_2021'); DB = os.path.join(ROOT, 'data', 'quant.db')
FEE = 0.127; SLOTS = 5; W = 50.0
START = sys.argv[1] if len(sys.argv) > 1 else '2015-01-05'
END = sys.argv[2] if len(sys.argv) > 2 else '2020-12-31'
TAG = sys.argv[3] if len(sys.argv) > 3 else 'pre2021'
fast = pd.read_pickle(os.path.join(ROOT, 'research_opt', 'fast_candidates.pkl'))
fast['code'] = fast.code.str.zfill(6)
con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True); con.row_factory = sqlite3.Row
rows = con.execute("select s.code,s.name,e.float_mv from spot s join ext_quote e on e.code=s.code where (s.code like '00%' or s.code like '60%') and e.float_mv>=100 and e.float_mv<=99999").fetchall()
uni = {r['code'] for r in rows if not any(k in (r['name'] or '') for k in ('ST', '退', 'S'))}
codes = sorted(uni)
dates = [str(r[0])[:10] for r in con.execute("select distinct date from kline where (code like '60%' or code like '00%') order by date")]
close_map, open_map = {}, {}
for code in codes:
    for d, o, c in con.execute('select date,open,close from kline where code=? and date>=? and date<=?', (code, '2015-01-01', END + ' 23:59:59')):
        d = str(d)[:10]
        if o and o > 0: open_map[(code, d)] = float(o)
        if c and c > 0: close_map[(code, d)] = float(c)
con.close()
dates = [d for d in dates if '2014-12-01' <= d <= END]; pos = {d: i for i, d in enumerate(dates)}
d = fast[(fast.code.isin(uni)) & (fast.sig_date >= START) & (fast.sig_date <= END)].copy()
d['_lv'] = np.where(d.level == '满仓猛干', 0, 1)
d = d.sort_values(['sig_date', '_lv', 'score', 'code'], ascending=[True, True, False, True])
d['rank_all'] = d.groupby('sig_date').cumcount() + 1
print('[pre2021] candidates=%d dates=%d' % (len(d), d.sig_date.nunique()), flush=True)
_cache = {}

def attach(df):
    if len(df) == 0:
        out = df.copy(); out['r2'] = []; out['path_obj'] = []; out['bi_idx'] = []; out['ei_idx'] = []; return out
    out = df.copy().reset_index(drop=True); rr = []
    for row in out.itertuples(index=False):
        key = (row.code, row.buy_date)
        if key not in _cache:
            bo = open_map.get(key); bi = pos.get(row.buy_date)
            if bo is None or bi is None or bi + 2 >= len(dates): _cache[key] = (np.nan, None, bi, None)
            else:
                cs = [close_map.get((row.code, dates[bi + k])) for k in (0, 1, 2)]
                if cs[2] is None: _cache[key] = (np.nan, None, bi, None)
                else:
                    last = bo; path = {bi: 1.0}
                    for k, c in enumerate(cs):
                        if c is not None: last = c
                        path[bi + k] = last / bo
                    _cache[key] = ((cs[2] / bo - 1) * 100, path, bi, bi + 2)
        rr.append(_cache[key])
    out['r2'] = [x[0] for x in rr]; out['path_obj'] = [x[1] for x in rr]; out['bi_idx'] = [x[2] for x in rr]; out['ei_idx'] = [x[3] for x in rr]
    return out

def stats(df):
    x = pd.to_numeric(df.r2, errors='coerce').dropna().values if len(df) else np.array([])
    if len(x) == 0: return dict(n=0, win=None, mean=None, pf=None, t=None)
    net = x - FEE; w = net[net > 0]; l = net[net <= 0]; sd = net.std(ddof=1) if len(net) > 1 else 0
    return dict(n=int(len(net)), win=round(float((net > 0).mean() * 100), 1), mean=round(float(net.mean()), 3),
                pf=round(float(w.sum() / abs(l.sum())), 2) if len(w) and len(l) and abs(l.sum()) > 1e-12 else None,
                t=round(float(net.mean() / (sd / len(net) ** 0.5)), 2) if sd > 0 else None)

def sim(df, lo=START, hi=END):
    if df is None or len(df) == 0: return dict(taken=0, final=100.0, cagr=0.0, mdd=0.0, sharpe=0.0, calmar=0.0)
    arr = np.asarray(dates); si = int(np.searchsorted(arr, lo, 'left')); ei = int(np.searchsorted(arr, hi, 'right') - 1)
    events = {}
    for row in df.itertuples(index=False):
        b = row.bi_idx; ex = row.ei_idx; path = row.path_obj
        if b is None or ex is None or path is None or not np.isfinite(row.r2): continue
        if b < si or ex > ei: continue
        events.setdefault(int(b), []).append((int(ex), path))
    eqv = cash = 1.0; posl = []; eqs = [1.0]; taken = 0
    for j in range(si, ei + 1):
        for ex, path in events.get(j, []):
            if len(posl) >= SLOTS: break
            al = min(eqv * W / 100.0, cash)
            if al <= 1e-12: continue
            posl.append([ex, al, path]); cash -= al; taken += 1
        mv = 0.0; k = 0
        while k < len(posl):
            ex, al, path = posl[k]
            if ex <= j: cash += al * (path[ex] - FEE / 100.0); posl.pop(k)
            else: mv += al * path.get(j, 1.0); k += 1
        eqv = cash + mv; eqs.append(eqv)
    eq = np.asarray(eqs, float); nd = len(eq) - 1
    cagr = (eq[-1] ** (252.0 / nd) - 1) * 100 if nd > 0 and eq[-1] > 0 else 0
    rr = np.diff(eq) / eq[:-1]; sd = rr.std(ddof=1) if len(rr) > 1 else 0
    sh = rr.mean() / sd * (252 ** 0.5) if sd > 0 else 0
    pk = 1.0; mdd = 0.0
    for v in eq: pk = max(pk, v); mdd = min(mdd, v / pk - 1)
    return dict(taken=int(taken), final=round(float(eq[-1] * 100), 1), cagr=round(float(cagr), 2), mdd=round(float(mdd * 100), 2),
                sharpe=round(float(sh), 2), calmar=round(float(cagr / abs(mdd * 100)), 2) if mdd < 0 else 0.0)

def pick(top_n=10, vr_min=2.0, vr_max=3.0, pos_max=.9, ret_max=20.0, atr_max=0.0, amt_min=50.0, gap_min=None, temp_min=None):
    top = d[d.rank_all <= top_n]
    m = ((top.vol_ratio >= vr_min) & (top.vol_ratio <= vr_max) & (top.pos_in_60d <= pos_max) &
         top.ret60.notna() & (top.ret60 <= ret_max) & top.amt_pct.notna() & (top.amt_pct >= amt_min) &
         top.verdict.isin(['出手', '谨慎出手']))
    if atr_max and atr_max > 0: m &= top.atr_pct <= atr_max
    if gap_min is not None: m &= top.gap >= gap_min
    if temp_min is not None: m &= top.temp >= temp_min
    p = top[m].sort_values(['buy_date', 'rank_all', 'sig_date']).copy()
    if len(p) == 0: return attach(p)
    p['rk'] = p.groupby('buy_date').cumcount() + 1
    return attach(p[p.rk == 1].copy())

variants = [('baseline', {}), ('vr_range_1.8_5.0', dict(vr_min=1.8, vr_max=5.0)), ('vr_max_99', dict(vr_max=99.0)),
            ('vr_min_1.8', dict(vr_min=1.8)), ('top_n_8', dict(top_n=8)), ('top_n_12', dict(top_n=12)),
            ('atr_max_5', dict(atr_max=5.0)), ('ret60_max_18', dict(ret_max=18.0)), ('ret60_max_20', dict(ret_max=20.0)),
            ('ret60_max_22', dict(ret_max=22.0)), ('ret60_max_24', dict(ret_max=24.0)), ('ret60_max_25', dict(ret_max=25.0)),
            ('ret60_max_26', dict(ret_max=26.0)), ('ret60_max_28', dict(ret_max=28.0)), ('ret60_max_30', dict(ret_max=30.0)),
            ('pos60_max_0.92', dict(pos_max=.92)), ('temp_min_40', dict(temp_min=40.0)), ('temp_min_50', dict(temp_min=50.0)),
            ('combined_amt46_top12_ret60_25', dict(amt_min=46.0, top_n=12, ret_max=25.0)),
            ('amt46_only', dict(amt_min=46.0)), ('amt46_top12', dict(amt_min=46.0, top_n=12)),
            ('amt46_ret25', dict(amt_min=46.0, ret_max=25.0)), ('top12_ret25', dict(top_n=12, ret_max=25.0))]
rows_out = []
for name, kw in variants:
    tr = pick(**kw); st = stats(tr); p = sim(tr)
    rows_out.append(dict(variant=name, **st, **{'p_' + k: v for k, v in p.items()}))
o = pd.DataFrame(rows_out); o.to_csv(os.path.join(OUT, TAG + '_oos_variants.csv'), index=False, encoding='utf-8-sig')
print(o.to_string(index=False), flush=True)

# gate sweep on pre-2021 (baseline others, no amt)
base_noamt = pick(amt_min=0)
grows = []
for th in range(0, 101):
    t = base_noamt[base_noamt.amt_pct.notna() & (base_noamt.amt_pct >= th)]
    st = stats(t); p = sim(t)
    grows.append(dict(threshold=th, **st, **{'p_' + k: v for k, v in p.items()}))
g = pd.DataFrame(grows); g.to_csv(os.path.join(OUT, TAG + '_gate_sweep.csv'), index=False, encoding='utf-8-sig')
print('\n[pre2021 gate] baseline50:', g[g.threshold == 50].to_dict('records'), flush=True)
print(g[(g.threshold.isin([0,20,30,40,45,50,55,60,70,80,90,100]))][['threshold','n','win','mean','pf','t','p_cagr','p_mdd','p_sharpe','p_calmar']].to_string(index=False), flush=True)
print(g.sort_values('p_cagr', ascending=False).head(5)[['threshold','n','win','mean','p_cagr','p_mdd','p_sharpe']].to_string(index=False), flush=True)

# -*- coding: utf-8 -*-
"""补充验证：过热规则 RSI6/pos60/chg20 阈值、ATR 降档阈值；以及候选因子 vr 1.8–5.0
在 2021–2026 的重叠/增量与分段；不改业务代码。"""
import os, sys, json, sqlite3, time
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path: sys.path.insert(0, ROOT)
import signals
OUT = os.path.join(ROOT, 'research_opt', 'validate_2021')
DB = os.path.join(ROOT, 'data', 'quant.db')
FEE = 0.127; SLOTS = 5; W = 50.0
START, END = '2021-01-01', '2026-12-18'
SUB = [('21_22', '2021-01-01', '2022-12-31'), ('23_24', '2023-01-01', '2024-12-31'), ('25_26', '2025-01-01', '2026-12-18')]

panel = pd.read_pickle(os.path.join(OUT, 'panel.pkl'))
con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
all_dates = [str(r[0])[:10] for r in con.execute(
    "select distinct date from kline where (code like '60%' or code like '00%') order by date")]
close_map, open_map = {}, {}
for code in sorted(panel.code.unique()):
    for d, o, c in con.execute('select date,open,close from kline where code=? and date>=? and date<=?', (code, '2020-12-01', END)):
        d = str(d)[:10]
        if o and o > 0: open_map[(code, d)] = float(o)
        if c and c > 0: close_map[(code, d)] = float(c)
con.close()
dates = [d for d in all_dates if '2020-12-01' <= d <= END]
pos = {d: i for i, d in enumerate(dates)}
_ret_cache = {}


def _ret_info(code, bd):
    key = (code, bd)
    if key in _ret_cache: return _ret_cache[key]
    bo = open_map.get(key); bi = pos.get(bd)
    if bo is None or bi is None or bi + 2 >= len(dates):
        v = (np.nan, None, bi, None)
    else:
        cs = [close_map.get((code, dates[bi + k])) for k in (0, 1, 2)]
        if cs[2] is None:
            v = (np.nan, None, bi, None)
        else:
            last = bo; path = {bi: 1.0}
            for k, c in enumerate(cs):
                if c is not None: last = c
                path[bi + k] = last / bo
            v = ((cs[2] / bo - 1) * 100, path, bi, bi + 2)
    _ret_cache[key] = v
    return v


def attach(df):
    out = df.copy().reset_index(drop=True)
    rows = [_ret_info(c, b) for c, b in zip(out.code, out.buy_date)]
    out['r2'] = [x[0] for x in rows]; out['path_obj'] = [x[1] for x in rows]
    out['bi_idx'] = [x[2] for x in rows]; out['ei_idx'] = [x[3] for x in rows]
    return out


def tstats(df):
    x = pd.to_numeric(df.get('r2', pd.Series(dtype=float)), errors='coerce').dropna().values
    if len(x) == 0: return dict(n=0, win=None, mean=None, median=None, pf=None, pl=None, t=None)
    net = x - FEE; w = net[net > 0]; l = net[net <= 0]
    sd = net.std(ddof=1) if len(net) > 1 else 0.0
    return dict(n=int(len(net)), win=round(float((net > 0).mean() * 100), 1),
                mean=round(float(net.mean()), 3), median=round(float(np.median(net)), 3),
                pf=round(float(w.sum() / abs(l.sum())), 2) if len(w) and len(l) and abs(l.sum()) > 1e-12 else None,
                pl=round(float(w.mean() / abs(l.mean())), 2) if len(w) and len(l) and abs(l.mean()) > 1e-12 else None,
                t=round(float(net.mean() / (sd / len(net) ** 0.5)), 2) if sd > 0 else None)


def sim(df, lo, hi):
    if df is None or len(df) == 0: return dict(taken=0, final=100.0, cagr=0.0, mdd=0.0, sharpe=0.0, calmar=0.0, exposure=0.0)
    arr = np.asarray(dates); si = int(np.searchsorted(arr, lo, 'left')); ei = int(np.searchsorted(arr, hi, 'right') - 1)
    events = {}
    for row in df.itertuples(index=False):
        b = getattr(row, 'bi_idx', None); ex = getattr(row, 'ei_idx', None); path = getattr(row, 'path_obj', None)
        if b is None or ex is None or path is None or not np.isfinite(getattr(row, 'r2', np.nan)): continue
        if b < si or ex > ei: continue
        events.setdefault(int(b), []).append((int(ex), path))
    eqv = cash = 1.0; posl = []; eqs = [1.0]; taken = 0; exp_acc = 0.0
    for j in range(si, ei + 1):
        for ex, path in events.get(j, []):
            if len(posl) >= SLOTS: break
            alloc = min(eqv * W / 100.0, cash)
            if alloc <= 1e-12: continue
            posl.append([ex, alloc, path]); cash -= alloc; taken += 1
        mv = 0.0; k = 0
        while k < len(posl):
            ex, al, path = posl[k]
            if ex <= j: cash += al * (path[ex] - FEE / 100.0); posl.pop(k)
            else: mv += al * path.get(j, 1.0); k += 1
        eqv = cash + mv; eqs.append(eqv); exp_acc += mv / eqv if eqv > 0 else 0.0
    eq = np.asarray(eqs, float); nd = len(eq) - 1
    cagr = (eq[-1] ** (252.0 / nd) - 1) * 100 if nd > 0 and eq[-1] > 0 else 0.0
    rr = np.diff(eq) / eq[:-1]; sd = rr.std(ddof=1) if len(rr) > 1 else 0.0
    sharpe = rr.mean() / sd * (252 ** 0.5) if sd > 0 else 0.0
    pk = 1.0; mdd = 0.0
    for v in eq: pk = max(pk, v); mdd = min(mdd, v / pk - 1)
    return dict(taken=int(taken), final=round(float(eq[-1] * 100), 1), cagr=round(float(cagr), 2),
                mdd=round(float(mdd * 100), 2), sharpe=round(float(sharpe), 2),
                calmar=round(float(cagr / abs(mdd * 100)), 2) if mdd < 0 else 0.0,
                exposure=round(float(exp_acc / max(nd, 1) * 100), 1))


def metrics(df, subs=True):
    tr = df[df.get('r2', pd.Series(index=df.index, dtype=float)).notna()].copy() if len(df) else df.copy()
    out = tstats(tr); out.update({'p_' + k: v for k, v in sim(tr, START, END).items()})
    if subs and len(tr):
        for lab, lo, hi in SUB:
            t = tr[(tr.buy_date >= lo) & (tr.buy_date <= hi) & (tr.ei_idx.notna())]
            m = np.array([(x is not None and dates[int(x)] <= hi) for x in t.ei_idx], dtype=bool)
            t = t.loc[m]
            out.update({lab + '_' + k: v for k, v in tstats(t).items()})
            out.update({lab + '_p_' + k: v for k, v in sim(t, lo, hi).items()})
    return out


def alt_levels(rsi_thr=80.0, pos_thr=0.95, chg_thr=25.0, atr_downgrade=6.0):
    """按当前规则重建档位 + 仅对变动行重算竞价 verdict。"""
    df = panel.copy()
    over = (df.rsi6 >= rsi_thr) | (df.pos_in_60d >= pos_thr) | (df.chg20 >= chg_thr)
    lvl = df.level_pre.copy()
    # 顺序与 engine/backtest 原逻辑一致：先 ATR>阈值 的满仓降为轻仓；此后轻仓遇过热→剔除；
    # 最后仍是满仓且过热→降为轻仓（不再被剔除），与原 if/elif 完全同口径。
    full = lvl == '满仓猛干'
    lvl[(full) & (df.atr_pct > atr_downgrade)] = '轻仓尝试'
    light_now = lvl == '轻仓尝试'
    lvl[light_now & over] = ''
    full_now = lvl == '满仓猛干'
    lvl[full_now & over] = '轻仓尝试'
    df['alt_level'] = lvl
    changed = (lvl != df.level) | (df.level == '')
    df['alt_verdict'] = df.verdict
    print(' [alt] rsi>=%.1f pos>=%.2f chg>=%.1f atr_dg=%.1f changed=%d levels=%s' % (
        rsi_thr, pos_thr, chg_thr, atr_downgrade, int(changed.sum()), lvl.value_counts().to_dict()), flush=True)
    for ix, row in df[changed & (lvl != '')].iterrows():
        lv = row.alt_level
        r = signals.price_verdict(lv, row.px_open, row.buy_lo, row.buy_hi, row.sl, row.tp1,
                                  pct=row.gap, vr=0.01, vr_ok=0.01, vr_strong=0.015, rr=row.rr_now,
                                  gates_ok=bool(row.gates_ok), is_holding=False,
                                  max_chase_px=row.max_chase, cur_level=lv, overheat=False)
        tag = r['tag']; v = ('出手' if tag == 'zone_full' else
                             '谨慎出手' if (tag == 'zone_light' or (tag == 'over_buy' and r['verdict'] == '轻仓尝试')) else
                             '观望')
        df.at[ix, 'alt_verdict'] = v
    df['alt_verdict'] = df['alt_verdict'].fillna('')
    return df


def eval_alt(df, amt=50.0, vr_min=2.0, vr_max=3.0):
    d = df[df.alt_level.isin(['满仓猛干', '轻仓尝试'])].copy()
    d['_lv'] = np.where(d.alt_level == '满仓猛干', 0, 1)
    d = d.sort_values(['sig_date', '_lv', 'score', 'code'], ascending=[True, True, False, True])
    d['rank_all'] = d.groupby('sig_date').cumcount() + 1
    top = d[d['rank_all'] <= 10]
    m = ((top.vol_ratio >= vr_min) & (top.vol_ratio <= vr_max) & (top.pos_in_60d <= .9) &
         top.ret60.notna() & (top.ret60 <= 20) & top.amt_pct.notna() & (top.amt_pct >= amt) &
         top.alt_verdict.isin(['出手', '谨慎出手']))
    p = top[m].sort_values(['buy_date', 'rank_all', 'sig_date'])
    p['rk'] = p.groupby('buy_date').cumcount() + 1
    r1 = attach(p[p.rk == 1].copy())
    return r1


rows = []
base_eval = eval_alt(alt_levels(), amt=50)
rows.append(dict(family='baseline', value='current', **metrics(attach(base_eval))))
t0 = time.time()
for rsi_thr in [70, 72.5, 75, 77.5, 80, 82.5, 85, 87.5, 90, 95, 999]:
    df = alt_levels(rsi_thr=rsi_thr)
    rows.append(dict(family='overheat_rsi6', value=rsi_thr, **metrics(attach(eval_alt(df)))))
for pos_thr in [0.90, 0.92, 0.95, 0.97, 1.0]:
    df = alt_levels(pos_thr=pos_thr)
    rows.append(dict(family='overheat_pos60', value=pos_thr, **metrics(attach(eval_alt(df)))))
for chg_thr in [15, 20, 22, 25, 28, 30, 35, 999]:
    df = alt_levels(chg_thr=chg_thr)
    rows.append(dict(family='overheat_chg20', value=chg_thr, **metrics(attach(eval_alt(df)))))
for atr in [4, 5, 6, 7, 8, 999]:
    df = alt_levels(atr_downgrade=atr)
    rows.append(dict(family='atr_downgrade', value=atr, **metrics(attach(eval_alt(df)))))
oh = pd.DataFrame(rows)
oh.to_csv(os.path.join(OUT, 'overheat_atrgate_sweep.csv'), index=False, encoding='utf-8-sig')
print('[overheat] rows', len(oh), 'elapsed %.1fs' % (time.time() - t0), flush=True)
print(oh[['family', 'value', 'n', 'win', 'mean', 'pf', 't', 'p_cagr', 'p_mdd', 'p_sharpe', 'p_calmar']].to_string(index=False), flush=True)

# candidate vr 1.8–5.0: overlap with baseline, extra-trade stats, gate sweep on candidate
base_tr = attach(eval_alt(alt_levels(), amt=50))
cand_tr = attach(eval_alt(alt_levels(), amt=50, vr_min=1.8, vr_max=5.0))
k_base = set(zip(base_tr.buy_date, base_tr.code)); k_cand = set(zip(cand_tr.buy_date, cand_tr.code))
extra = cand_tr[~cand_tr.set_index(['buy_date', 'code']).index.isin(k_base)].copy()
missing = base_tr[~base_tr.set_index(['buy_date', 'code']).index.isin(k_cand)].copy()
print('\n[cand] base=%d cand=%d common=%d extra=%d missing=%d' % (len(base_tr), len(cand_tr), len(k_base & k_cand), len(extra), len(missing)), flush=True)
print('[cand] extra stats', tstats(extra), 'extra years', extra.groupby(extra.buy_date.str[:4]).size().to_dict(), flush=True)
print('[cand] missing stats', tstats(missing), flush=True)
cand_tr.to_csv(os.path.join(OUT, 'candidate_vr18_50_trades.csv'), index=False, encoding='utf-8-sig')
# gate sweep on candidate (vr 1.8–5.0)
cr = attach(eval_alt(alt_levels(), amt=0, vr_min=1.8, vr_max=5.0))
grows = []
for th in range(0, 101):
    t = cr[cr.amt_pct.notna() & (cr.amt_pct >= th)]
    grows.append(dict(threshold=th, **metrics(t, subs=False)))
cg = pd.DataFrame(grows); cg.to_csv(os.path.join(OUT, 'gate_sweep_candidate_vr18_50.csv'), index=False, encoding='utf-8-sig')
print('[cand gate] top cagr:', cg.sort_values('p_cagr', ascending=False).head(5)[['threshold','n','win','mean','pf','t','p_cagr','p_mdd','p_sharpe','p_calmar']].to_dict('records'), flush=True)
print('[cand gate] at 50:', cg[cg.threshold == 50][['threshold','n','win','mean','pf','t','p_cagr','p_mdd','p_sharpe','p_calmar']].to_dict('records'), flush=True)

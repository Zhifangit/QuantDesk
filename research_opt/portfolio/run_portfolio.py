# -*- coding: utf-8 -*-
"""QuantDesk 组合层研究：跑全部仓位/资金管理/环境缩放方案，输出 CSV/JSON 到 research_opt/portfolio/。

用法：
  C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\portfolio\\run_portfolio.py

可复现：所有随机性均无（确定性模拟）；数据只读 candidates.csv.gz 与 quant.db（mode=ro）。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portfolio_lab import (OUT, H, FEE_DEFAULT, START, YEARS, PERIODS, build_signals, get_signal_set,
                           simulate, full_metrics, period_metrics, yearly_returns, trade_stats)

OUT.mkdir(parents=True, exist_ok=True)


# =========================================================================== scheme builders
def _reg(name, conds, base=50.0, note=''):
    return dict(kind='regime', p={'base': base, 'conds': conds}), name, note


def _rule_half(col, op, thr, scale=0.5):
    return {'col': col, 'op': op, 'thr': thr, 'scale': scale}


def _rule_inv(col, target, floor=0.3, cap=1.0):
    return {'col': col, 'mode': 'clip_inv', 'target': target, 'floor': floor, 'cap': cap}


def build_schemes():
    out = []

    def add(family, signal, slots, cash_mode, ws, wtag, fee=FEE_DEFAULT, cash_yield=0.0, note=''):
        sid = f"{family}|{signal}|s{slots}|{cash_mode}|{wtag}|f{fee:g}|y{round(cash_yield * 100, 3):g}"
        out.append(dict(sid=sid, family=family, signal=signal, slots=int(slots), cash_mode=cash_mode,
                        ws=ws, wtag=wtag, fee=float(fee), cash_yield=float(cash_yield), note=note))

    # ---------------- 1) 固定单笔仓位 × 槽位 × 现金不足处理 × 信号范围（全网格，费 0.127，无现金收益）
    for sig in ['R_rk1', 'R_rk12', 'R_all', 'F_rk1', 'F_rk12', 'F_all']:
        for slots in [2, 3, 5]:
            for cm in ['first', 'split']:
                for w in [30, 40, 50, 60, 70, 80, 100]:
                    add('fixed', sig, slots, cm, {'kind': 'fixed', 'p': {'w': w}}, f'w{w}')

    # ---------------- 2) 按 level 分档（满仓/轻仓不同权重）
    for sig in ['R_rk1', 'R_rk12', 'R_all', 'F_rk1']:
        for wf, wl in [(100, 50), (80, 40), (60, 30), (80, 50), (100, 60)]:
            for slots in [3, 5]:
                for cm in ['first', 'split']:
                    add('level', sig, slots, cm, {'kind': 'level', 'p': {'wf': wf, 'wl': wl}}, f'wf{wf}_wl{wl}')

    # ---------------- 3) 风险预算：目标单笔 ATR 风险 w=min(1,target/atr_pct)
    for sig in ['R_rk1', 'F_rk1']:
        for t in [1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0]:
            for slots in [3, 5]:
                for cm in ['first', 'split']:
                    add('atr_target', sig, slots, cm, {'kind': 'atr_target', 'p': {'target': t}}, f'atr{t:g}')

    # ---------------- 4) 风险预算：目标单笔止损距离风险 w=min(1,target/risk_pct)
    for sig in ['R_rk1', 'F_rk1']:
        for t in [2.0, 2.5, 3.0, 3.5, 4.0, 4.5]:
            for slots in [3, 5]:
                for cm in ['first', 'split']:
                    add('risk_target', sig, slots, cm, {'kind': 'risk_target', 'p': {'target': t}}, f'risk{t:g}')

    # ---------------- 5) ATR 倒数加权（归一化使平均目标仓位 = base）
    for sig in ['R_rk1', 'F_rk1']:
        for base in [40, 50, 60, 70, 80]:
            for slots in [3, 5]:
                for cm in ['first', 'split']:
                    add('atr_inverse', sig, slots, cm, {'kind': 'atr_inverse', 'p': {'base': base}}, f'inv{base}')

    # ---------------- 6) score 加权（z 线性倾斜 / 分档）
    for sig in ['R_rk1', 'F_rk1']:
        for base in [50, 60, 70]:
            for k in [0.2, 0.4, 0.6]:
                add('score_tilt', sig, 5, 'first', {'kind': 'score_tilt', 'p': {'base': base, 'k': k}}, f'tilt{base}_k{k:g}')
            for hm, lm, tag in [(1.3, 0.7, 'a'), (1.5, 0.5, 'b'), (1.2, 0.8, 'c')]:
                add('score_tier', sig, 5, 'first',
                    {'kind': 'score_tier', 'p': {'base': base, 'hi': 90, 'lo': 80, 'hi_mult': hm, 'lo_mult': lm}},
                    f'tier{base}_{hm}/{lm}_{tag}')

    # ---------------- 7) 波动率目标（策略自身 60 日已实现波动，逐日无前视；只用上一日及以前收益）
    for base in [50, 60, 80, 100]:
        for tv in [6, 8, 10, 12, 15, 20]:
            add('vol_control', 'R_rk1', 5, 'first',
                {'kind': 'vol_control', 'p': {'base': base, 'target': tv, 'lb': 60, 'floor': 0.25, 'cap': 1.0}},
                f'volctl{base}_tv{tv}')

    # ---------------- 8) 市场环境缩放（只用信号日 T 已知特征），base=50, slots=5, first
    reg_rules = []
    for col, tag in [('hs_up_ma20', 'upma20'), ('hs_up_ma60', 'upma60')]:
        for sc in [0.0, 0.5]:
            reg_rules.append((f'{tag}_x{sc:g}', [_rule_half(col, '<', 0.5, sc)]))
    for thr in [18, 20, 22, 25, 30, 35]:
        reg_rules.append((f'v20gt{thr}_half', [_rule_half('hs_vol20', '>', thr, 0.5)]))
    for thr in [20, 25, 30]:
        reg_rules.append((f'v20gt{thr}_off', [_rule_half('hs_vol20', '>', thr, 0.0)]))
    reg_rules.append(('v20gt20_x0.7', [_rule_half('hs_vol20', '>', 20, 0.7)]))
    for thr in [25, 28, 30, 32, 35, 38, 40]:
        reg_rules.append((f'zbrle{thr}_half', [_rule_half('zbr', '<=', thr, 0.5)]))
    reg_rules.append(('zbrle30_x0.25', [_rule_half('zbr', '<=', 30, 0.25)]))
    reg_rules.append(('zbrle30_x0.75', [_rule_half('zbr', '<=', 30, 0.75)]))
    reg_rules.append(('zbrgt30_half', [_rule_half('zbr', '>', 30, 0.5)]))
    reg_rules.append(('zbrgt40_half', [_rule_half('zbr', '>', 40, 0.5)]))
    for thr in [20, 30, 40, 50]:
        reg_rules.append((f'zbrpctle{thr}_half', [_rule_half('zbr_pct', '<=', thr, 0.5)]))
    for thr in [70, 80]:
        reg_rules.append((f'zbrpctgt{thr}_half', [_rule_half('zbr_pct', '>', thr, 0.5)]))
    for thr in [-2, -3, -5, -7]:
        reg_rules.append((f'ret5lt{abs(thr)}_half', [_rule_half('hs_ret5', '<', thr, 0.5)]))
    reg_rules.append(('ret5lt3_off', [_rule_half('hs_ret5', '<', -3, 0.0)]))
    reg_rules.append(('ret20lt0_half', [_rule_half('hs_ret20', '<', 0, 0.5)]))
    reg_rules.append(('ret20ge0_half', [_rule_half('hs_ret20', '>=', 0, 0.5)]))
    reg_rules.append(('ret20ge5_half', [_rule_half('hs_ret20', '>=', 5, 0.5)]))
    reg_rules.append(('ret20ge10_half', [_rule_half('hs_ret20', '>=', 10, 0.5)]))
    for tv, fl in [(15, 0.25), (18, 0.3), (20, 0.3), (20, 0.5), (22, 0.5), (25, 0.5)]:
        reg_rules.append((f'volcont{tv}_fl{fl:g}', [_rule_inv('hs_vol20', tv, fl)]))
    for tz in [25, 28, 30, 32]:
        for tv in [18, 20, 22, 25]:
            reg_rules.append((f'zbrle{tz}_AND_v20gt{tv}_half', [_rule_half('zbr', '<=', tz, 0.5), _rule_half('hs_vol20', '>', tv, 0.5)]))
    reg_rules.append(('zbrle30half_v20gt20x0.7', [_rule_half('zbr', '<=', 30, 0.5), _rule_half('hs_vol20', '>', 20, 0.7)]))
    reg_rules.append(('upma20half_v20gt20half', [_rule_half('hs_up_ma20', '<', 0.5, 0.5), _rule_half('hs_vol20', '>', 20, 0.5)]))
    reg_rules.append(('upma20half_zbrle30half', [_rule_half('hs_up_ma20', '<', 0.5, 0.5), _rule_half('zbr', '<=', 30, 0.5)]))
    reg_rules.append(('upma60half_v20gt20half', [_rule_half('hs_up_ma60', '<', 0.5, 0.5), _rule_half('hs_vol20', '>', 20, 0.5)]))
    reg_rules.append(('zbrle30half_ret5lt3half', [_rule_half('zbr', '<=', 30, 0.5), _rule_half('hs_ret5', '<', -3, 0.5)]))
    for tag, conds in reg_rules:
        ws, name, note = _reg(tag, conds)
        add('regime', 'R_rk1', 5, 'first', ws, name)

    # ---------------- 9) 现金管理：关键方案加 1.5% / 2.0% 年化闲置现金收益（另加 0% 便于对照）
    key_specs = []
    for w in [30, 40, 50, 60, 70, 80, 100]:
        key_specs.append(('fixed', 'R_rk1', 5, 'first', {'kind': 'fixed', 'p': {'w': w}}, f'w{w}', ''))
    key_specs += [
        ('level', 'R_rk1', 5, 'first', {'kind': 'level', 'p': {'wf': 100, 'wl': 50}}, 'wf100_wl50', ''),
        ('level', 'R_rk1', 5, 'first', {'kind': 'level', 'p': {'wf': 80, 'wl': 50}}, 'wf80_wl50', ''),
        ('level', 'R_rk1', 5, 'first', {'kind': 'level', 'p': {'wf': 80, 'wl': 40}}, 'wf80_wl40', ''),
        ('atr_target', 'R_rk1', 5, 'first', {'kind': 'atr_target', 'p': {'target': 1.0}}, 'atr1', ''),
        ('atr_target', 'R_rk1', 5, 'first', {'kind': 'atr_target', 'p': {'target': 1.5}}, 'atr1.5', ''),
        ('atr_target', 'R_rk1', 5, 'first', {'kind': 'atr_target', 'p': {'target': 2.0}}, 'atr2', ''),
        ('regime', 'R_rk1', 5, 'first', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_half('zbr', '<=', 28, 0.5)]}}, 'zbrle28_half', ''),
        ('regime', 'R_rk1', 5, 'first', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_half('zbr', '<=', 28, 0.5), _rule_half('hs_vol20', '>', 20, 0.5)]}}, 'zbrle28_AND_v20gt20_half', ''),
        ('regime', 'R_rk1', 5, 'first', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_half('zbr', '<=', 30, 0.5)]}}, 'zbrle30_half', ''),
        ('regime', 'R_rk1', 5, 'first', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_half('hs_vol20', '>', 20, 0.5)]}}, 'v20gt20_half', ''),
        ('regime', 'R_rk1', 5, 'first', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_half('zbr', '<=', 30, 0.5), _rule_half('hs_vol20', '>', 20, 0.5)]}}, 'zbrle30_AND_v20gt20_half', ''),
        ('regime', 'R_rk1', 5, 'first', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_half('hs_ret20', '>=', 0, 0.5)]}}, 'ret20ge0_half', ''),
        ('regime', 'R_rk1', 5, 'first', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_inv('hs_vol20', 20, 0.3)]}}, 'volcont20_fl0.3', ''),
        ('vol_control', 'R_rk1', 5, 'first', {'kind': 'vol_control', 'p': {'base': 50, 'target': 10, 'lb': 60, 'floor': 0.25, 'cap': 1.0}}, 'volctl50_tv10', ''),
        ('fixed', 'R_rk12', 5, 'first', {'kind': 'fixed', 'p': {'w': 50}}, 'w50', ''),
        ('fixed', 'R_all', 5, 'first', {'kind': 'fixed', 'p': {'w': 40}}, 'w40', ''),
        ('fixed', 'R_all', 5, 'first', {'kind': 'fixed', 'p': {'w': 50}}, 'w50', ''),
        ('fixed', 'F_rk1', 5, 'first', {'kind': 'fixed', 'p': {'w': 50}}, 'w50', ''),
    ]
    for fam, sig, slots, cm, ws, wtag, note in key_specs:
        for y in [0.015, 0.02]:
            add(fam, sig, slots, cm, ws, wtag, fee=0.127, cash_yield=y, note=note)

    # ---------------- 10) 费用/现金收益敏感性（fee 0.127 / 0.2 × yield 0 / 1.5% / 2%），单独 family 不进综合分
    sens_specs = [
        ('R_rk1_w50_baseline', 'R_rk1', {'kind': 'fixed', 'p': {'w': 50}}, 'w50'),
        ('R_rk1_w30', 'R_rk1', {'kind': 'fixed', 'p': {'w': 30}}, 'w30'),
        ('R_rk1_w40', 'R_rk1', {'kind': 'fixed', 'p': {'w': 40}}, 'w40'),
        ('R_rk1_w60', 'R_rk1', {'kind': 'fixed', 'p': {'w': 60}}, 'w60'),
        ('R_rk1_w70', 'R_rk1', {'kind': 'fixed', 'p': {'w': 70}}, 'w70'),
        ('R_rk1_w100', 'R_rk1', {'kind': 'fixed', 'p': {'w': 100}}, 'w100'),
        ('R_rk1_level100_50', 'R_rk1', {'kind': 'level', 'p': {'wf': 100, 'wl': 50}}, 'wf100_wl50'),
        ('R_rk1_atr1.5', 'R_rk1', {'kind': 'atr_target', 'p': {'target': 1.5}}, 'atr1.5'),
        ('R_rk1_zbr28vol20_main', 'R_rk1', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_half('zbr', '<=', 28, 0.5), _rule_half('hs_vol20', '>', 20, 0.5)]}}, 'zbrle28_AND_v20gt20_half'),
        ('R_rk1_zbr28half', 'R_rk1', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_half('zbr', '<=', 28, 0.5)]}}, 'zbrle28_half'),
        ('R_rk1_zbr30half', 'R_rk1', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_half('zbr', '<=', 30, 0.5)]}}, 'zbrle30_half'),
        ('R_rk1_defensive_combo', 'R_rk1', {'kind': 'regime', 'p': {'base': 50, 'conds': [_rule_half('zbr', '<=', 30, 0.5), _rule_half('hs_vol20', '>', 20, 0.5)]}}, 'zbrle30_AND_v20gt20_half'),
        ('R_rk1_level80_40', 'R_rk1', {'kind': 'level', 'p': {'wf': 80, 'wl': 40}}, 'wf80_wl40'),
        ('R_all_w50', 'R_all', {'kind': 'fixed', 'p': {'w': 50}}, 'w50'),
        ('R_all_w40', 'R_all', {'kind': 'fixed', 'p': {'w': 40}}, 'w40'),
        ('F_rk1_w50', 'F_rk1', {'kind': 'fixed', 'p': {'w': 50}}, 'w50'),
    ]
    for label, sig, ws, wtag in sens_specs:
        for fee in [0.127, 0.2]:
            for y in [0.0, 0.015, 0.02]:
                add('fee_sens', sig, 5, 'first', ws, wtag, fee=fee, cash_yield=y, note=label)

    return out


# =========================================================================== run
def run_all(schemes, sets, dates, ND):
    tr_cache = {}
    results = []
    t0 = time.time()
    for k, sc in enumerate(schemes):
        key = sc['signal']
        if key not in tr_cache:
            tr_cache[key] = get_signal_set(sets, key)
        tr = tr_cache[key]
        runs = {}
        for mtm in ('lin', 'cls'):
            runs[mtm] = simulate(tr, ND, sc['ws'], slots=sc['slots'], cash_mode=sc['cash_mode'],
                                 fee=sc['fee'], cash_yield=sc['cash_yield'], mtm=mtm)
        full = {m: full_metrics(runs[m], dates) for m in runs}
        per = {}
        for m in ('lin', 'cls'):
            for pn, a, b in PERIODS:
                per[(m, pn)] = period_metrics(runs[m], dates, a, b)
        yrs = {m: yearly_returns(runs[m], dates) for m in runs}
        results.append(dict(scheme=sc, runs=runs, full=full, periods=per, yearly=yrs))
        if (k + 1) % 100 == 0:
            print(f'  ... {k + 1}/{len(schemes)} schemes, {time.time() - t0:.1f}s', flush=True)
    print(f'  simulated {len(schemes)} schemes in {time.time() - t0:.1f}s', flush=True)
    return results, tr_cache


# =========================================================================== tables
FULL_KEYS = ['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'vol', 'avg_expo', 'max_expo', 'time_invested',
             'avg_npos', 'max_npos', 'avg_w_target', 'avg_w_actual', 'max_w_actual',
             'tk_n', 'tk_win', 'tk_mean', 'tk_median', 'tk_pl', 'tk_pf', 'tk_worst', 'tk_best', 'tk_tstat']
PER_KEYS = FULL_KEYS + ['n_days']
SIG_KEYS = ['n', 'win', 'mean', 'median', 'avg_win', 'avg_loss', 'pl', 'pf', 'std', 'tstat', 'worst', 'best']


_US_CACHE = {}


def universe_stats(tr, fee):
    ck = (tr['sig_date'].iloc[0], tr['buy_date'].iloc[0], len(tr), round(float(tr['ret'].sum()), 4), float(fee))
    if ck in _US_CACHE:
        return _US_CACHE[ck]
    net = tr['ret'].values.astype(float) - fee
    y = tr['sig_date'].str[:4].astype(int).values
    out = {}
    masks = {'all': np.ones(len(tr), bool), 'train_2015_2021': y <= 2021, 'oos_2022_2026': y >= 2022,
             'alt_2015_2019': y <= 2019, 'alt_2020_2026': y >= 2020, 'recent_2024_2026': y >= 2024}
    for k, m in masks.items():
        out[k] = trade_stats(net[m])
    yr = {yy: trade_stats(net[y == yy]) for yy in YEARS}
    _US_CACHE[ck] = (out, yr)
    return out, yr


def build_tables(results, sets):
    # per-trade signal-set stats
    pt_rows = []
    py_rows = []
    for nm in ['R_rk1', 'R_rk12', 'R_all', 'F_rk1', 'F_rk12', 'F_all']:
        tr = get_signal_set(sets, nm)
        for fee in [0.127, 0.2]:
            per, yr = universe_stats(tr, fee)
            for period, st in per.items():
                pt_rows.append(dict(signal_set=nm, fee=fee, period=period, **st))
            for yy, st in yr.items():
                py_rows.append(dict(signal_set=nm, fee=fee, year=yy, **st))
    pt = pd.DataFrame(pt_rows)
    py = pd.DataFrame(py_rows)
    pt.to_csv(OUT / 'per_trade_signalsets.csv', index=False, encoding='utf-8-sig')
    py.to_csv(OUT / 'per_trade_yearly.csv', index=False, encoding='utf-8-sig')

    grid_rows = []
    period_rows = []
    yearly_rows = []
    for r in results:
        sc = r['scheme']
        tr = get_signal_set(sets, sc['signal'])
        us, _ = universe_stats(tr, sc['fee'])
        us = us['all']
        row = dict(sid=sc['sid'], family=sc['family'], signal_set=sc['signal'], slots=sc['slots'],
                   cash_mode=sc['cash_mode'], wtag=sc['wtag'], weight_kind=sc['ws']['kind'],
                   weight_params=json.dumps(sc['ws'].get('p', {}), ensure_ascii=False, sort_keys=True),
                   fee=sc['fee'], cash_yield=sc['cash_yield'], note=sc['note'],
                   sig_n=us['n'], sig_win=us['win'], sig_mean=us['mean'], sig_median=us['median'],
                   sig_avg_win=us['avg_win'], sig_avg_loss=us['avg_loss'], sig_pl=us['pl'], sig_pf=us['pf'],
                   sig_std=us['std'], sig_tstat=us['tstat'], sig_worst=us['worst'], sig_best=us['best'])
        for m in ('lin', 'cls'):
            for k in FULL_KEYS:
                row[f'{k}_{m}'] = r['full'][m].get(k)
        grid_rows.append(row)
        for m in ('lin', 'cls'):
            for pn, _, _ in PERIODS:
                p = r['periods'][(m, pn)]
                pr = dict(sid=sc['sid'], family=sc['family'], signal_set=sc['signal'], slots=sc['slots'],
                          cash_mode=sc['cash_mode'], wtag=sc['wtag'], fee=sc['fee'], cash_yield=sc['cash_yield'],
                          mtm=m, period=pn)
                for k in PER_KEYS:
                    pr[k] = p.get(k)
                period_rows.append(pr)
            for yy in YEARS:
                yr = r['yearly'][m][yy]
                yearly_rows.append(dict(sid=sc['sid'], family=sc['family'], signal_set=sc['signal'], slots=sc['slots'],
                                        cash_mode=sc['cash_mode'], wtag=sc['wtag'], fee=sc['fee'], cash_yield=sc['cash_yield'],
                                        mtm=m, year=yy, ret_pct=yr))
    grid = pd.DataFrame(grid_rows)
    periods = pd.DataFrame(period_rows)
    yearly = pd.DataFrame(yearly_rows)
    grid.to_csv(OUT / 'schemes_grid.csv', index=False, encoding='utf-8-sig')
    periods.to_csv(OUT / 'schemes_periods.csv', index=False, encoding='utf-8-sig')
    yearly.to_csv(OUT / 'schemes_yearly.csv', index=False, encoding='utf-8-sig')
    return grid, periods, yearly, pt, py


# =========================================================================== composite
COMPOSITE_WEIGHTS = {
    'sharpe_full': 0.20,
    'calmar_full': 0.15,
    'cagr_full': 0.15,
    'mdd_full': 0.10,
    'sharpe_min': 0.10,
    'calmar_min': 0.10,
    'pf': 0.075,
    'expectancy': 0.075,
    'win': 0.05,
}


def composite(results):
    rows = []

    def make(pool_name, cond):
        recs = []
        for r in results:
            sc = r['scheme']
            if not cond(sc):
                continue
            f = r['full']['cls']; fl = r['full']['lin']
            tr = r['periods'][('cls', 'train_2015_2021')]; oo = r['periods'][('cls', 'oos_2022_2026')]
            if f['sharpe'] is None or f['calmar'] is None:
                continue
            tr_ = get_signal_set(sets_global, sc['signal'])
            us, _ = universe_stats(tr_, sc['fee'])
            us = us['all']
            recs.append(dict(
                pool=pool_name, sid=sc['sid'], family=sc['family'], signal_set=sc['signal'], slots=sc['slots'],
                cash_mode=sc['cash_mode'], wtag=sc['wtag'], fee=sc['fee'], cash_yield=sc['cash_yield'],
                sharpe_full=f['sharpe'], calmar_full=f['calmar'], cagr_full=f['cagr'], mdd_full=f['mdd'],
                sharpe_lin=fl['sharpe'], calmar_lin=fl['calmar'], cagr_lin=fl['cagr'], mdd_lin=fl['mdd'],
                sharpe_min=min(tr['sharpe'], oo['sharpe']), calmar_min=min(tr['calmar'], oo['calmar']),
                cagr_train=tr['cagr'], mdd_train=tr['mdd'], sharpe_train=tr['sharpe'], calmar_train=tr['calmar'],
                cagr_oos=oo['cagr'], mdd_oos=oo['mdd'], sharpe_oos=oo['sharpe'], calmar_oos=oo['calmar'],
                pf=us['pf'], expectancy=us['mean'], win=us['win'], tstat=us['tstat'],
                avg_expo=f['avg_expo'], avg_npos=f['avg_npos'], max_w_actual=f['max_w_actual'],
                max_expo=f['max_expo'], time_invested=f['time_invested'], tk_n=f['tk_n'],
            ))
        d = pd.DataFrame(recs)
        if len(d) == 0:
            return
        ok = (d['tk_n'] >= 180) & (d['avg_expo'] >= 5.0) & (d['avg_expo'] <= 25.0) & d['sharpe_min'].notna() & d['calmar_min'].notna()
        d = d[ok].copy()
        for dim in COMPOSITE_WEIGHTS:
            d['r_' + dim] = d[dim].rank(pct=True, ascending=True)
        d['composite'] = sum(d['r_' + dim] * w for dim, w in COMPOSITE_WEIGHTS.items())
        d['rank'] = d['composite'].rank(ascending=False, method='min').astype(int)
        rows.append(d.sort_values('composite', ascending=False))

    def prior_simple(sc):
        return (sc['signal'] == 'R_rk1' and sc['fee'] == 0.127 and sc['cash_yield'] == 0.0 and
                sc['family'] in ('fixed', 'level', 'atr_target', 'risk_target', 'atr_inverse', 'score_tilt', 'score_tier', 'vol_control'))

    make('P1_primary_simple', prior_simple)
    make('P2_primary_with_regime', lambda sc: sc['signal'] == 'R_rk1' and sc['fee'] == 0.127 and sc['cash_yield'] == 0.0 and
         sc['family'] in ('fixed', 'level', 'atr_target', 'risk_target', 'atr_inverse', 'score_tilt', 'score_tier', 'vol_control', 'regime'))
    make('P3_signal_scope', lambda sc: sc['signal'] in ('R_rk1', 'R_rk12', 'R_all') and sc['fee'] == 0.127 and sc['cash_yield'] == 0.0 and
         sc['family'] in ('fixed', 'level', 'atr_target', 'risk_target', 'atr_inverse', 'score_tilt', 'score_tier', 'vol_control', 'regime'))
    make('P4_with_cash_yield2', lambda sc: sc['signal'] in ('R_rk1', 'R_rk12', 'R_all') and sc['fee'] == 0.127 and sc['cash_yield'] == 0.02 and
         sc['family'] in ('fixed', 'level', 'atr_target', 'risk_target', 'atr_inverse', 'score_tilt', 'score_tier', 'vol_control', 'regime'))
    if rows:
        out = pd.concat(rows, ignore_index=True)
        out.to_csv(OUT / 'composite_scores.csv', index=False, encoding='utf-8-sig')
        return out
    return pd.DataFrame()


# =========================================================================== main
if __name__ == '__main__':
    t_start = time.time()
    sets, dates, ND = build_signals()
    sets_global = sets
    print('signals: F=%d(F rk1=%d)  R=%d(R rk1=%d)' % (len(sets['F']), (sets['F'].rk == 1).sum(),
                                                         len(sets['R']), (sets['R'].rk == 1).sum()), flush=True)
    schemes = build_schemes()
    print('schemes:', len(schemes), flush=True)
    # de-duplicate by sid (keep first)
    seen = set(); uniq = []
    for sc in schemes:
        if sc['sid'] not in seen:
            seen.add(sc['sid']); uniq.append(sc)
    print('unique schemes:', len(uniq), flush=True)
    results, tr_cache = run_all(uniq, sets, dates, ND)
    grid, periods, yearly, pt, py = build_tables(results, sets)
    print('tables written', grid.shape, periods.shape, yearly.shape, pt.shape, py.shape, flush=True)
    comp = composite(results)
    print('composite pools:', comp['pool'].value_counts().to_dict() if len(comp) else {}, flush=True)

    # ---------------- sensitivity_fee_yield.csv
    sens_rows = []
    for r in results:
        sc = r['scheme']
        if sc['family'] != 'fee_sens':
            continue
        row = dict(label=sc['note'], signal_set=sc['signal'], wtag=sc['wtag'], fee=sc['fee'], cash_yield=sc['cash_yield'])
        for m in ('lin', 'cls'):
            f = r['full'][m]
            tr = r['periods'][(m, 'train_2015_2021')]; oo = r['periods'][(m, 'oos_2022_2026')]
            row[f'cagr_full_{m}'] = f['cagr']; row[f'mdd_full_{m}'] = f['mdd']; row[f'sharpe_full_{m}'] = f['sharpe']
            row[f'calmar_full_{m}'] = f['calmar']; row[f'final_{m}'] = f['final']; row[f'avg_expo_{m}'] = f['avg_expo']
            row[f'cagr_train_{m}'] = tr['cagr']; row[f'mdd_train_{m}'] = tr['mdd']; row[f'sharpe_train_{m}'] = tr['sharpe']; row[f'calmar_train_{m}'] = tr['calmar']
            row[f'cagr_oos_{m}'] = oo['cagr']; row[f'mdd_oos_{m}'] = oo['mdd']; row[f'sharpe_oos_{m}'] = oo['sharpe']; row[f'calmar_oos_{m}'] = oo['calmar']
            row[f'tk_n_{m}'] = f['tk_n']; row[f'tk_win_{m}'] = f['tk_win']
        sens_rows.append(row)
    sens = pd.DataFrame(sens_rows).sort_values(['label', 'fee', 'cash_yield'])
    sens.to_csv(OUT / 'sensitivity_fee_yield.csv', index=False, encoding='utf-8-sig')
    print('sensitivity rows', len(sens), flush=True)

    # ---------------- 逐年明细（权益曲线切片，含年化/夏普/MDD/仓位/成交）对关键方案
    key_labels = {}
    def find_sid(**kw):
        for r in results:
            sc = r['scheme']
            if all(sc.get(k) == v for k, v in kw.items()):
                return sc['sid']
        return None

    key_defs = {
        'baseline_Rrk1_w50_y0': dict(family='fixed', signal='R_rk1', slots=5, cash_mode='first', wtag='w50', fee=0.127, cash_yield=0.0),
        'simple_Rrk1_w50_y2': dict(family='fixed', signal='R_rk1', slots=5, cash_mode='first', wtag='w50', fee=0.127, cash_yield=0.02),
        'simple_Rrk1_w50_y1.5': dict(family='fixed', signal='R_rk1', slots=5, cash_mode='first', wtag='w50', fee=0.127, cash_yield=0.015),
        'main_defensive_Rrk1_y2': dict(family='regime', signal='R_rk1', slots=5, cash_mode='first', wtag='zbrle28_AND_v20gt20_half', fee=0.127, cash_yield=0.02),
        'main_defensive_Rrk1_y1.5': dict(family='regime', signal='R_rk1', slots=5, cash_mode='first', wtag='zbrle28_AND_v20gt20_half', fee=0.127, cash_yield=0.015),
        'defensive30_Rrk1_combo_y2': dict(family='regime', signal='R_rk1', slots=5, cash_mode='first', wtag='zbrle30_AND_v20gt20_half', fee=0.127, cash_yield=0.02),
        'zbr28_Rrk1_y2': dict(family='regime', signal='R_rk1', slots=5, cash_mode='first', wtag='zbrle28_half', fee=0.127, cash_yield=0.02),
        'conservative_Rrk1_w30_y2': dict(family='fixed', signal='R_rk1', slots=5, cash_mode='first', wtag='w30', fee=0.127, cash_yield=0.02),
        'balanced_Rrk1_w40_y2': dict(family='fixed', signal='R_rk1', slots=5, cash_mode='first', wtag='w40', fee=0.127, cash_yield=0.02),
        'level80_40_Rrk1_y2': dict(family='level', signal='R_rk1', slots=5, cash_mode='first', wtag='wf80_wl40', fee=0.127, cash_yield=0.02),
        'aggressive_Rall_w50_y2': dict(family='fixed', signal='R_all', slots=5, cash_mode='first', wtag='w50', fee=0.127, cash_yield=0.02),
        'aggressive_Rall_w40_y2': dict(family='fixed', signal='R_all', slots=5, cash_mode='first', wtag='w40', fee=0.127, cash_yield=0.02),
        'aggressive2_Rrk1_w70_y2': dict(family='fixed', signal='R_rk1', slots=5, cash_mode='first', wtag='w70', fee=0.127, cash_yield=0.02),
        'baseline_Frk1_w50_y0': dict(family='fixed', signal='F_rk1', slots=5, cash_mode='first', wtag='w50', fee=0.127, cash_yield=0.0),
    }
    key_sids = {}
    for alias, kw in key_defs.items():
        sid = find_sid(**kw)
        key_sids[alias] = sid
        if sid is None:
            print('WARN missing key', alias, kw)
    # yearly detail CSV for key schemes
    ydet_rows = []
    eq_rows = []
    tr_rows = []
    for alias, sid in key_sids.items():
        if sid is None:
            continue
        r = next(x for x in results if x['scheme']['sid'] == sid)
        for m in ('lin', 'cls'):
            run = r['runs'][m]
            for yy in YEARS:
                a, b = f'{yy}-01-01', f'{yy}-12-31'
                pm = period_metrics(run, dates, a, b)
                ydet_rows.append(dict(alias=alias, sid=sid, mtm=m, year=yy, **{k: pm.get(k) for k in PER_KEYS}))
        run = r['runs']['cls']
        eq_rows.append(pd.DataFrame(dict(alias=alias, sid=sid, date=dates,
                                         eq_lin=r['runs']['lin']['eqs'][1:], eq_cls=run['eqs'][1:],
                                         expo_cls=run['expo'], npos_cls=run['npos'])))
        tk = run['taken'].copy()
        tk.insert(0, 'alias', alias)
        tr_rows.append(tk)
    pd.DataFrame(ydet_rows).to_csv(OUT / 'key_yearly_detail.csv', index=False, encoding='utf-8-sig')
    pd.concat(eq_rows, ignore_index=True).to_csv(OUT / 'key_equity_curves.csv', index=False, encoding='utf-8-sig')
    pd.concat(tr_rows, ignore_index=True).to_csv(OUT / 'key_taken_trades.csv', index=False, encoding='utf-8-sig')

    # ---------------- summary.json
    def full_row(sid, m='cls'):
        g = grid[grid['sid'] == sid]
        return {k: (None if pd.isna(g.iloc[0][f'{k}_{m}']) else (float(g.iloc[0][f'{k}_{m}']))) for k in FULL_KEYS}

    def period_row(sid, m, pn):
        p = periods[(periods['sid'] == sid) & (periods['mtm'] == m) & (periods['period'] == pn)].iloc[0]
        return {k: (None if pd.isna(p[k]) else float(p[k])) for k in PER_KEYS if k in p.index}

    summary = dict(n_signals=dict(F=int(len(sets['F'])), F_rk1=int((sets['F'].rk == 1).sum()), R=int(len(sets['R'])), R_rk1=int((sets['R'].rk == 1).sum())),
                   n_schemes=len(unique_schemes := uniq), key_sids=key_sids,
                   composite_weights=COMPOSITE_WEIGHTS,
                   key=dict())
    for alias, sid in key_sids.items():
        if sid is None:
            continue
        rr = next(x for x in results if x['scheme']['sid'] == sid)
        summary['key'][alias] = dict(
            sid=sid,
            full_lin=full_row(sid, 'lin'), full_cls=full_row(sid, 'cls'),
            periods={pn: dict(lin=period_row(sid, 'lin', pn), cls=period_row(sid, 'cls', pn)) for pn, _, _ in PERIODS},
            yearly_lin=rr['yearly']['lin'], yearly_cls=rr['yearly']['cls'],
        )
    # top composite
    if len(comp):
        for pool in comp['pool'].unique():
            sub = comp[comp['pool'] == pool].head(15)
            summary.setdefault('composite_top', {})[pool] = sub[['rank', 'sid', 'family', 'wtag', 'sharpe_full', 'calmar_full', 'cagr_full', 'mdd_full',
                                                                   'sharpe_min', 'calmar_min', 'cagr_train', 'cagr_oos', 'avg_expo', 'tk_n', 'composite']].round(4).to_dict('records')
    with open(OUT / 'summary.json', 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2, default=str)
    print('DONE in %.1fs' % (time.time() - t_start), flush=True)

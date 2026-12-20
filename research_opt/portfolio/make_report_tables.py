# -*- coding: utf-8 -*-
"""从 run_portfolio.py / sensitivity_regime.py 的输出 CSV 生成 REPORT.md 用的 Markdown 表格片段。

输出：research_opt/portfolio/tables_for_report.md（UTF-8，无 BOM；仅喂给报告作者，不是最终交付）
运行：C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\portfolio\\make_report_tables.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portfolio_lab import OUT, build_signals, get_signal_set

pd.set_option('display.width', 300)


def md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ['| ' + ' | '.join(str(c) for c in cols) + ' |', '|' + '|'.join(['---'] * len(cols)) + '|']
    for _, row in df.iterrows():
        vals = []
        for c in cols:
            v = row[c]
            if isinstance(v, (float, np.floating)):
                if np.isnan(v):
                    vals.append('—')
                elif abs(v) >= 100:
                    vals.append(f'{v:.1f}')
                elif abs(v) >= 1:
                    vals.append(f'{v:.2f}')
                else:
                    vals.append(f'{v:.2f}')
            else:
                vals.append('' if pd.isna(v) else str(v))
        lines.append('| ' + ' | '.join(vals) + ' |')
    return '\n'.join(lines)


def main():
    grid = pd.read_csv(OUT / 'schemes_grid.csv')
    per = pd.read_csv(OUT / 'schemes_periods.csv')
    comp = pd.read_csv(OUT / 'composite_scores.csv')
    pt = pd.read_csv(OUT / 'per_trade_signalsets.csv')
    py = pd.read_csv(OUT / 'per_trade_yearly.csv')
    sens = pd.read_csv(OUT / 'sensitivity_fee_yield.csv')
    regsens = pd.read_csv(OUT / 'regime_sensitivity.csv')
    kyd = pd.read_csv(OUT / 'key_yearly_detail.csv')
    summary = json.load(open(OUT / 'summary.json', encoding='utf-8'))
    sets, dates, ND = build_signals()

    out = []

    def sec(title, df):
        out.append(f'\n### {title}\n')
        out.append(md(df))
        out.append('')

    def g(sid):
        r = grid[grid['sid'] == sid]
        if len(r) == 0:
            raise KeyError(sid)
        return r.iloc[0]

    def prow(sid, mtm, period):
        r = per[(per['sid'] == sid) & (per['mtm'] == mtm) & (per['period'] == period)]
        return r.iloc[0]

    # ---------------------------------------------------------------- T0 对账
    rows = []
    for nm, label in [('F_rk1', 'F rk1（不筛 ret60，旧主基准）'), ('R_rk1', 'R rk1（推荐信号集）')]:
        sid = f'fixed|{nm}|s5|first|w50|f0.127|y0'
        for mtm in ['lin', 'cls']:
            r = g(sid)
            rows.append(dict(signal_set=label, mtm='线性' if mtm == 'lin' else '真实收盘', final=r[f'final_{mtm}'], cagr=r[f'cagr_{mtm}'],
                             mdd=r[f'mdd_{mtm}'], sharpe=r[f'sharpe_{mtm}'], calmar=r[f'calmar_{mtm}'],
                             avg_expo=r[f'avg_expo_{mtm}'], tk_n=int(r[f'tk_n_{mtm}'])))
    sec('T0 基准对账（50%/50%，5 槽，先到先得，费 0.127%，无现金收益）', pd.DataFrame(rows))

    # ---------------------------------------------------------------- T1 关键方案全景
    alias_order = ['baseline_Rrk1_w50_y0', 'main_defensive_Rrk1_y2', 'main_defensive_Rrk1_y1.5', 'simple_Rrk1_w50_y2',
                   'simple_Rrk1_w50_y1.5', 'conservative_Rrk1_w30_y2', 'balanced_Rrk1_w40_y2', 'level80_40_Rrk1_y2',
                   'aggressive_Rall_w50_y2', 'aggressive_Rall_w40_y2', 'aggressive2_Rrk1_w70_y2', 'baseline_Frk1_w50_y0']
    label_map = {
        'baseline_Rrk1_w50_y0': '基准：R rk1, 50%×5, 无现金收益',
        'main_defensive_Rrk1_y2': '主推：R rk1, 50%×环境减半, 现金2%',
        'main_defensive_Rrk1_y1.5': '主推（保守现金1.5%）',
        'simple_Rrk1_w50_y2': '简化版：R rk1, 50%×5, 现金2%',
        'simple_Rrk1_w50_y1.5': '简化版（现金1.5%）',
        'conservative_Rrk1_w30_y2': '保守档：R rk1, 30%×5, 现金2%',
        'balanced_Rrk1_w40_y2': '稳健档：R rk1, 40%×5, 现金2%',
        'level80_40_Rrk1_y2': '分档：满仓80%/轻仓40%, 现金2%',
        'aggressive_Rall_w50_y2': '进取档：R 全部信号, 50%×5, 现金2%',
        'aggressive_Rall_w40_y2': '进取低波：R 全部信号, 40%×5, 现金2%',
        'aggressive2_Rrk1_w70_y2': '加杠杆对照：R rk1, 70%×5, 现金2%',
        'baseline_Frk1_w50_y0': '旧基准：F rk1（无 ret60 过滤）',
    }
    rows = []
    for a in alias_order:
        v = summary['key'][a]; f = v['full_cls']; l = v['full_lin']
        rows.append(dict(方案=label_map[a], 期末净值=f['final'], CAGR=f['cagr'], MDD=f['mdd'], Sharpe=f['sharpe'], Calmar=f['calmar'],
                         年化波动=f['vol'], 平均仓位=f['avg_expo'], 平均持仓数=f['avg_npos'], 单笔最大实际权重=f['max_w_actual'],
                         成交=f['tk_n'], 成交胜率=f['tk_win'], 成交均值=f['tk_mean'], 成交PF=f['tk_pf'],
                         线性CAGR=l['cagr'], 线性MDD=l['mdd'], 线性Sharpe=l['sharpe'], 线性Calmar=l['calmar']))
    sec('T1 关键方案全景（全样本 2015-01-05~2026-12-18；组合指标=真实收盘盯市；线性列为旧口径）', pd.DataFrame(rows))

    # ---------------------------------------------------------------- T2 信号集逐笔
    rows = []
    for nm in ['R_rk1', 'R_rk12', 'R_all', 'F_rk1', 'F_rk12', 'F_all']:
        for period, pl in [('all', '全样本'), ('train_2015_2021', 'Train 2015–2021'), ('oos_2022_2026', 'OOS 2022–2026')]:
            r = pt[(pt['signal_set'] == nm) & (pt['fee'] == 0.127) & (pt['period'] == period)].iloc[0]
            rows.append(dict(信号集=nm, 区间=pl, n=int(r['n']), 胜率=r['win'], 均值=r['mean'], 中位=r['median'], 盈亏比=r['pl'], PF=r['pf'],
                             最差=r['worst'], 最好=r['best'], t值=r['tstat']))
    sec('T2 信号集层面逐笔净收益（%，费 0.127%，每笔按 1 单位名义、不再叠加仓位权重）', pd.DataFrame(rows))

    rows = []
    for nm in ['R_rk1', 'R_rk12', 'R_all', 'F_rk1', 'F_rk12', 'F_all']:
        for fee in [0.127, 0.2]:
            r = pt[(pt['signal_set'] == nm) & (pt['fee'] == fee) & (pt['period'] == 'all')].iloc[0]
            rows.append(dict(信号集=nm, 费用=fee, n=int(r['n']), 胜率=r['win'], 均值=r['mean'], 中位=r['median'], 盈亏比=r['pl'], PF=r['pf'], t值=r['tstat']))
    sec('T2b 费用敏感性（逐笔，全样本）', pd.DataFrame(rows))

    # 分年逐笔
    rows = []
    for nm in ['R_rk1', 'F_rk1']:
        rr = {int(r['year']): r for _, r in py[(py['signal_set'] == nm) & (py['fee'] == 0.127)].iterrows()}
        rows.append(dict(信号集=nm, 指标='n', **{str(y): int(rr[y]['n']) for y in range(2015, 2027)}))
        for k, lab in [('mean', '均值%'), ('win', '胜率%'), ('pf', 'PF')]:
            rows.append(dict(信号集=nm, 指标=lab, **{str(y): rr[y][k] for y in range(2015, 2027)}))
    sec('T2c 分年逐笔（R rk1 vs F rk1，费 0.127%）', pd.DataFrame(rows))

    # ---------------------------------------------------------------- T3 固定权重网格
    rows = []
    for slots in [2, 3, 5]:
        for w in [30, 40, 50, 60, 70, 80, 100]:
            r = g(f'fixed|R_rk1|s{slots}|first|w{w}|f0.127|y0')
            rows.append(dict(槽位=slots, w=f'{w}%', 成交=int(r['tk_n_cls']), 成交胜率=r['tk_win_cls'], 成交均值=r['tk_mean_cls'],
                             平均仓位=r['avg_expo_cls'], 平均持仓数=r['avg_npos_cls'], 单笔最大权重=r['max_w_actual_cls'],
                             收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'],
                             线性CAGR=r['cagr_lin'], 线性MDD=r['mdd_lin'], 线性Sharpe=r['sharpe_lin'], 线性Calmar=r['calmar_lin']))
    sec('T3 固定单笔仓位 × 槽位（R rk1，先到先得；r k1 每日≤1 笔，first/split 结果相同）', pd.DataFrame(rows))

    # 全网格另存透视：w×slots，取 first
    rows = []
    for sig in ['R_rk1', 'R_rk12', 'R_all', 'F_rk1', 'F_rk12', 'F_all']:
        for w in [30, 40, 50, 60, 70, 80, 100]:
            r = g(f'fixed|{sig}|s5|first|w{w}|f0.127|y0')
            rows.append(dict(信号集=sig, w=f'{w}%', 成交=int(r['tk_n_cls']), 平均仓位=r['avg_expo_cls'], 平均持仓数=r['avg_npos_cls'],
                             收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'],
                             线性Sharpe=r['sharpe_lin'], 线性MDD=r['mdd_lin']))
    sec('T3b 信号范围 × 权重（50%…；5 槽，先到先得；真实收盘口径除最后两列外）', pd.DataFrame(rows))

    rows = []
    for sig in ['R_rk1', 'R_rk12', 'R_all', 'F_rk1', 'F_rk12', 'F_all']:
        for cm, lab in [('first', '先到先得'), ('split', '均分剩余现金')]:
            r = g(f'fixed|{sig}|s5|{cm}|w50|f0.127|y0')
            rows.append(dict(信号集=sig, 现金不足=lab, 成交=int(r['tk_n_cls']), 平均仓位=r['avg_expo_cls'], CAGR=r['cagr_cls'], MDD=r['mdd_cls'],
                             Sharpe=r['sharpe_cls'], Calmar=r['calmar_cls'], 线性CAGR=r['cagr_lin'], 线性Sharpe=r['sharpe_lin']))
    sec('T3c 现金不足处理：先到先得 min(eqv·w,cash) vs 均分剩余现金（w=50%，5 槽）', pd.DataFrame(rows))

    rows = []
    for sig in ['R_rk12', 'R_all', 'F_all']:
        for w in [50, 70, 100]:
            a = g(f'fixed|{sig}|s5|first|w{w}|f0.127|y0'); b = g(f'fixed|{sig}|s5|split|w{w}|f0.127|y0')
            rows.append(dict(信号集=sig, w=f'{w}%', first成交=int(a['tk_n_cls']), split成交=int(b['tk_n_cls']),
                             first收盘CAGR=a['cagr_cls'], split收盘CAGR=b['cagr_cls'], CAGR差=round(a['cagr_cls'] - b['cagr_cls'], 2),
                             firstMDD=a['mdd_cls'], splitMDD=b['mdd_cls'], firstSharpe=a['sharpe_cls'], splitSharpe=b['sharpe_cls']))
    sec('T3d 多信号日：先到先得 vs 均分（差异更明显的档位）', pd.DataFrame(rows))

    rows = []
    for sig in ['R_rk1', 'R_rk12', 'R_all', 'F_rk1']:
        for slots in [2, 3, 5]:
            r = g(f'fixed|{sig}|s{slots}|first|w50|f0.127|y0')
            rows.append(dict(信号集=sig, 槽位=slots, 成交=int(r['tk_n_cls']), 平均持仓数=r['avg_npos_cls'], CAGR=r['cagr_cls'], MDD=r['mdd_cls'],
                             Sharpe=r['sharpe_cls'], Calmar=r['calmar_cls']))
    sec('T3e 槽位 2/3/5（w=50%，先到先得）', pd.DataFrame(rows))

    # level split
    rows = []
    for wf, wl in [(100, 50), (80, 40), (60, 30), (80, 50), (100, 60)]:
        for y in [0.0, 0.02]:
            sid = f'level|R_rk1|s5|first|wf{wf}_wl{wl}|f0.127|y{round(y * 100, 3):g}'
            if len(grid[grid['sid'] == sid]) == 0:
                continue
            r = g(sid)
            rows.append(dict(满仓权重=f'{wf}%', 轻仓权重=f'{wl}%', 现金收益=f'{y*100:g}%', 成交=int(r['tk_n_cls']), 平均目标权重=r['avg_w_target_cls'],
                             单笔最大权重=r['max_w_actual_cls'], 平均仓位=r['avg_expo_cls'], 收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'],
                             收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'], 线性Sharpe=r['sharpe_lin']))
    sec('T3f 按 level 分档（R rk1，5 槽，先到先得；满仓猛干仅 12/243 笔）', pd.DataFrame(rows))

    # ---------------------------------------------------------------- T4 风险预算
    rows = []
    for t in [1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0]:
        r = g(f'atr_target|R_rk1|s5|first|atr{t:g}|f0.127|y0')
        rows.append(dict(方案=f'目标ATR风险 {t:g}%: w=min(1,{t:g}/atr_pct)', 平均目标权重=r['avg_w_target_cls'], 平均仓位=r['avg_expo_cls'], 成交=int(r['tk_n_cls']),
                         收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'],
                         线性CAGR=r['cagr_lin'], 线性Sharpe=r['sharpe_lin']))
    for t in [2.0, 2.5, 3.0, 3.5, 4.0, 4.5]:
        r = g(f'risk_target|R_rk1|s5|first|risk{t:g}|f0.127|y0')
        rows.append(dict(方案=f'目标止损距离风险 {t:g}%: w=min(1,{t:g}/risk_pct)', 平均目标权重=r['avg_w_target_cls'], 平均仓位=r['avg_expo_cls'], 成交=int(r['tk_n_cls']),
                         收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'],
                         线性CAGR=r['cagr_lin'], 线性Sharpe=r['sharpe_lin']))
    for b in [40, 50, 60, 70, 80]:
        r = g(f'atr_inverse|R_rk1|s5|first|inv{b}|f0.127|y0')
        rows.append(dict(方案=f'ATR 倒数加权，归一化均值={b}%', 平均目标权重=r['avg_w_target_cls'], 平均仓位=r['avg_expo_cls'], 成交=int(r['tk_n_cls']),
                         收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'],
                         线性CAGR=r['cagr_lin'], 线性Sharpe=r['sharpe_lin']))
    r = g('fixed|R_rk1|s5|first|w50|f0.127|y0')
    rows.append(dict(方案='对照：固定 50%', 平均目标权重=r['avg_w_target_cls'], 平均仓位=r['avg_expo_cls'], 成交=int(r['tk_n_cls']),
                     收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'],
                     线性CAGR=r['cagr_lin'], 线性Sharpe=r['sharpe_lin']))
    sec('T4a 风险预算仓位（R rk1，5 槽，先到先得，费 0.127%，无现金收益）', pd.DataFrame(rows))

    rows = []
    for base in [50, 60, 70]:
        for k in [0.2, 0.4, 0.6]:
            r = g(f'score_tilt|R_rk1|s5|first|tilt{base}_k{k:g}|f0.127|y0')
            rows.append(dict(方案=f'score 线性倾斜 base{base}% k={k:g}', 平均目标权重=r['avg_w_target_cls'], 单笔最大权重=r['max_w_actual_cls'], 成交=int(r['tk_n_cls']),
                             收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'], 线性Sharpe=r['sharpe_lin']))
    for base in [50, 60, 70]:
        for hm, lm, tag in [(1.3, 0.7, 'a'), (1.5, 0.5, 'b'), (1.2, 0.8, 'c')]:
            r = g(f'score_tier|R_rk1|s5|first|tier{base}_{hm}/{lm}_{tag}|f0.127|y0')
            rows.append(dict(方案=f'score 分档 base{base}% 高≥90×{hm} 低<80×{lm}', 平均目标权重=r['avg_w_target_cls'], 单笔最大权重=r['max_w_actual_cls'], 成交=int(r['tk_n_cls']),
                             收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'], 线性Sharpe=r['sharpe_lin']))
    r = g('fixed|R_rk1|s5|first|w50|f0.127|y0')
    rows.append(dict(方案='对照：固定 50%', 平均目标权重=r['avg_w_target_cls'], 单笔最大权重=r['max_w_actual_cls'], 成交=int(r['tk_n_cls']),
                     收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'], 线性Sharpe=r['sharpe_lin']))
    sec('T4b 按 score 加权（R rk1，5 槽，先到先得，无现金收益；score 与收益非单调）', pd.DataFrame(rows))

    rows = []
    for base in [50, 60, 80, 100]:
        for tv in [6, 8, 10, 12, 15, 20]:
            r = g(f'vol_control|R_rk1|s5|first|volctl{base}_tv{tv}|f0.127|y0')
            rows.append(dict(base=f'{base}%', 目标年化波动=f'{tv}%', 平均目标权重=r['avg_w_target_cls'], 平均仓位=r['avg_expo_cls'], 成交=int(r['tk_n_cls']),
                             收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'],
                             线性CAGR=r['cagr_lin'], 线性Sharpe=r['sharpe_lin']))
    sec('T4c 策略自身波动率目标（60 日已实现波动，逐日无前视；R rk1，5 槽，无现金收益）', pd.DataFrame(rows))

    # 逐笔特征分档
    rows = []
    for nm in ['R_rk1', 'F_rk1']:
        tr = get_signal_set(sets, nm).copy(); tr['net'] = tr['ret'] - 0.127
        for col, lab in [('atr_pct', 'ATR%'), ('score', 'score'), ('ret60', 'ret60%')]:
            tr['b'] = pd.qcut(tr[col], 3, labels=['低', '中', '高'], duplicates='drop')
            for b, gg in tr.groupby('b', observed=True):
                rows.append(dict(信号集=nm, 特征=lab, 分档=str(b), n=len(gg), 均值=round(gg['net'].mean(), 2), 胜率=round((gg['net'] > 0).mean() * 100, 1),
                                 中位=round(gg['net'].median(), 2), PF=round(gg['net'][gg['net'] > 0].sum() / abs(gg['net'][gg['net'] < 0].sum()), 2),
                                 特征均值=round(gg[col].mean(), 2)))
    sec('T4d 逐笔风险特征分档（费后 r3，费 0.127%）：为什么反 ATR/score 加权无效', pd.DataFrame(rows))

    # ---------------------------------------------------------------- T5 环境条件逐笔
    rows = []
    for nm in ['R_rk1', 'F_rk1']:
        tr = get_signal_set(sets, nm).copy(); tr['net'] = tr['ret'] - 0.127
        conds = [
            ('全样本', pd.Series(True, index=tr.index)),
            ('hs_up_ma20=True（站上MA20）', tr['hs_up_ma20'] > 0.5),
            ('hs_up_ma20=False（跌破MA20）', ~(tr['hs_up_ma20'] > 0.5)),
            ('hs_vol20>20', tr['hs_vol20'] > 20), ('hs_vol20<=20', ~(tr['hs_vol20'] > 20)),
            ('hs_vol20>25', tr['hs_vol20'] > 25), ('hs_vol20>30', tr['hs_vol20'] > 30),
            ('zbr<=28', tr['zbr'] <= 28), ('zbr>28', tr['zbr'] > 28),
            ('zbr<=30', tr['zbr'] <= 30), ('zbr>30', tr['zbr'] > 30), ('zbr>40', tr['zbr'] > 40),
            ('hs_ret5<-3', tr['hs_ret5'] < -3), ('hs_ret5>=0', tr['hs_ret5'] >= 0),
            ('hs_ret20<0', tr['hs_ret20'] < 0), ('hs_ret20>=0', tr['hs_ret20'] >= 0),
            ('zbr>28 且 hs_vol20<=20', (tr['zbr'] > 28) & ~(tr['hs_vol20'] > 20)),
            ('zbr>28 且 hs_vol20>20', (tr['zbr'] > 28) & (tr['hs_vol20'] > 20)),
            ('zbr<=28 且 hs_vol20<=20', (tr['zbr'] <= 28) & ~(tr['hs_vol20'] > 20)),
            ('zbr<=28 且 hs_vol20>20', (tr['zbr'] <= 28) & (tr['hs_vol20'] > 20)),
        ]
        for lab, m in conds:
            gg = tr[m]
            if len(gg) == 0:
                continue
            w = gg['net'][gg['net'] > 0].sum(); l = abs(gg['net'][gg['net'] < 0].sum())
            rows.append(dict(信号集=nm, 条件=lab, n=len(gg), 占比=round(len(gg) / len(tr) * 100, 1), 净均值=round(gg['net'].mean(), 2),
                             胜率=round((gg['net'] > 0).mean() * 100, 1), 中位=round(gg['net'].median(), 2), PF=round(w / l, 2) if l > 0 else None))
    sec('T5a 信号日 T 已知环境条件下的逐笔表现（R rk1 / F rk1，费后 r3，%）', pd.DataFrame(rows))

    # 环境规则结果
    rows = []
    sel = ['base_fixed50', 'zbrle24_half', 'zbrle25_half', 'zbrle26_half', 'zbrle28_half', 'zbrle30_half', 'zbrle32_half', 'zbrle35_half', 'zbrle38_half', 'zbrle40_half',
           'v20gt16_half', 'v20gt18_half', 'v20gt20_half', 'v20gt22_half', 'v20gt25_half', 'v20gt30_half', 'v20gt35_half',
           'upma20_below_zero', 'upma20_below_half', 'upma60_below_half', 'ret5lt2_half', 'ret5lt3_half', 'ret5lt5_half', 'ret5lt7_half',
           'ret20lt0_half', 'ret20ge0_half', 'volcont15_fl0.25', 'volcont18_fl0.3', 'volcont20_fl0.3', 'volcont20_fl0.5', 'volcont25_fl0.5']
    for y in [0.0, 0.02]:
        for rule in sel:
            r = regsens[(regsens['rule'] == rule) & (regsens['cash_yield'] == y)].iloc[0]
            rows.append(dict(现金收益=f'{y*100:g}%', 规则=rule, 平均仓位=r['avg_expo'], 成交=int(r['tk_n']),
                             收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'], 收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'],
                             TrainSharpe=r['sharpe_train'], TrainCalmar=r['calmar_train'], OOSSharpe=r['sharpe_oos'], OOSCalmar=r['calmar_oos'],
                             线性Sharpe=r['sharpe_lin']))
    sec('T5b 单条件市场环境缩放（R rk1，base 50%，5 槽，先到先得；y=0 与 y=2%）', pd.DataFrame(rows))

    rows = []
    for tz in [25, 28, 30, 32]:
        for tv in [18, 20, 22, 25]:
            rule = f'zbrle{tz}_AND_v20gt{tv}_half'
            r = regsens[(regsens['rule'] == rule) & (regsens['cash_yield'] == 0.02)].iloc[0]
            rows.append(dict(zbr阈值=f'<={tz}', vol阈值=f'>{tv}', 平均仓位=r['avg_expo'], 成交=int(r['tk_n']), 收盘CAGR=r['cagr_cls'], 收盘MDD=r['mdd_cls'],
                             收盘Sharpe=r['sharpe_cls'], 收盘Calmar=r['calmar_cls'], TrainSharpe=r['sharpe_train'], TrainCalmar=r['calmar_train'],
                             OOSSharpe=r['sharpe_oos'], OOSCalmar=r['calmar_oos']))
    sec('T5c 双条件（乘法）阈值邻域：w=50%×[zbr<=tz?0.5:1]×[hs_vol20>tv?0.5:1]，现金收益 2%', pd.DataFrame(rows))

    # ---------------------------------------------------------------- T6 现金管理
    rows = []
    cash_defs = [('R rk1 固定 50%', 'fixed', 'R_rk1', 'w50'), ('R rk1 固定 30%', 'fixed', 'R_rk1', 'w30'), ('R rk1 固定 40%', 'fixed', 'R_rk1', 'w40'),
                 ('R rk1 固定 60%', 'fixed', 'R_rk1', 'w60'), ('R rk1 固定 70%', 'fixed', 'R_rk1', 'w70'), ('R rk1 固定 80%', 'fixed', 'R_rk1', 'w80'),
                 ('R rk1 环境减半（主推）', 'regime', 'R_rk1', 'zbrle28_AND_v20gt20_half'), ('R rk1 zbr<=28 减半', 'regime', 'R_rk1', 'zbrle28_half'),
                 ('R rk1 满仓80/轻仓40', 'level', 'R_rk1', 'wf80_wl40'), ('R 全部信号 固定 50%', 'fixed', 'R_all', 'w50'), ('R 全部信号 固定 40%', 'fixed', 'R_all', 'w40')]
    for lab, fam, sig, tag in cash_defs:
        d = dict(方案=lab)
        for y in [0.0, 0.015, 0.02]:
            sid = f'{fam}|{sig}|s5|first|{tag}|f0.127|y{round(y * 100, 3):g}'
            r = g(sid)
            ytag = {0.0: '0', 0.015: '1.5', 0.02: '2'}[y]
            d[f'CAGR_y{ytag}'] = r['cagr_cls']; d[f'MDD_y{ytag}'] = r['mdd_cls']; d[f'Sharpe_y{ytag}'] = r['sharpe_cls']; d[f'Calmar_y{ytag}'] = r['calmar_cls']
            if y == 0.0:
                d['平均仓位'] = r['avg_expo_cls']; d['成交'] = int(r['tk_n_cls']); d['线性Sharpe_y0'] = r['sharpe_lin']
            if y == 0.02:
                d['线性Sharpe_y2'] = r['sharpe_lin']; d['CAGR_y0_到_y2'] = round(d['CAGR_y2'] - d['CAGR_y0'], 2)
        rows.append(d)
    sec('T6 闲置现金收益（1.5% / 2% 年化，按日计提）：真实收盘口径；y0 为无现金收益', pd.DataFrame(rows))

    # ---------------------------------------------------------------- T7 综合分
    wdf = pd.DataFrame([dict(维度=k, 权重=v) for k, v in summary['composite_weights'].items()])
    sec('T7a 综合分维度与权重（各维度在候选池内取百分位 rank，0~1；越高越好）', wdf.mean().to_frame().T if False else wdf)

    c4 = comp[comp['pool'] == 'P4_with_cash_yield2'].sort_values('rank').head(15)
    sec('T7b 综合分 P4（现金收益 2% 的关键方案池，含环境/信号范围）前 15', c4[['rank', 'sid', 'sharpe_full', 'calmar_full', 'cagr_full', 'mdd_full', 'sharpe_min', 'calmar_min', 'cagr_train', 'sharpe_train', 'cagr_oos', 'sharpe_oos', 'avg_expo', 'tk_n', 'composite']])

    c2 = comp[comp['pool'] == 'P2_primary_with_regime'].sort_values('rank').head(15)
    sec('T7c 综合分 P2（仅 R rk1，纯策略无现金收益，含环境缩放）前 15', c2[['rank', 'sid', 'sharpe_full', 'calmar_full', 'cagr_full', 'mdd_full', 'sharpe_min', 'calmar_min', 'cagr_train', 'sharpe_train', 'cagr_oos', 'sharpe_oos', 'avg_expo', 'tk_n', 'composite']])

    c1 = comp[comp['pool'] == 'P1_primary_simple'].sort_values('rank').head(12)
    sec('T7d 综合分 P1（仅 R rk1，先验简单仓位规则，无环境缩放，无现金收益）前 12', c1[['rank', 'sid', 'sharpe_full', 'calmar_full', 'cagr_full', 'mdd_full', 'sharpe_min', 'calmar_min', 'cagr_train', 'cagr_oos', 'avg_expo', 'tk_n', 'composite']])

    # 不同权重下的综合分稳健性（top10 of P2）
    p2 = comp[comp['pool'] == 'P2_primary_with_regime'].copy()
    dims = ['sharpe_full', 'calmar_full', 'cagr_full', 'mdd_full', 'sharpe_min', 'calmar_min', 'pf', 'expectancy', 'win']
    rk = p2[dims].rank(pct=True)
    W = {'基准权重': dict(sharpe_full=.20, calmar_full=.15, cagr_full=.15, mdd_full=.10, sharpe_min=.10, calmar_min=.10, pf=.075, expectancy=.075, win=.05),
         '等权': {d: 1 / 9 for d in dims},
         '收益倾斜': dict(cagr_full=.25, sharpe_full=.20, calmar_full=.15, mdd_full=.10, sharpe_min=.10, calmar_min=.05, pf=.05, expectancy=.05, win=.05),
         '风险倾斜': dict(sharpe_full=.25, calmar_full=.20, mdd_full=.15, sharpe_min=.10, calmar_min=.10, cagr_full=.10, expectancy=.04, pf=.03, win=.03)}
    for nm, w in W.items():
        p2['score_' + nm] = sum(rk[d] * w.get(d, 0) for d in dims)
        p2['rank_' + nm] = p2['score_' + nm].rank(ascending=False, method='min').astype(int)
    top = p2.sort_values('rank_基准权重').head(10)
    sec('T7e 综合分权重敏感性（P2 前 10 在四套权重下的排名）',
        top[['sid', 'rank_基准权重', 'rank_等权', 'rank_收益倾斜', 'rank_风险倾斜']])

    c3 = comp[comp['pool'] == 'P3_signal_scope'].sort_values('rank').head(12)
    sec('T7f 综合分 P3（R rk1/rk12/r_all 全部信号范围，纯策略无现金收益）前 12', c3[['rank', 'sid', 'sharpe_full', 'calmar_full', 'cagr_full', 'mdd_full', 'sharpe_min', 'calmar_min', 'cagr_train', 'sharpe_train', 'cagr_oos', 'sharpe_oos', 'avg_expo', 'tk_n', 'composite']])

    # ---------------------------------------------------------------- T8 train/OOS/alt/recent
    periods_lab = [('train_2015_2021', 'Train 15–21'), ('oos_2022_2026', 'OOS 22–26'), ('alt_train_2015_2019', '15–19'), ('alt_oos_2020_2026', '20–26'), ('recent_2024_2026', '24–26')]
    for mtm, mlab in [('cls', '真实收盘'), ('lin', '线性')]:
        rows = []
        for a in ['baseline_Rrk1_w50_y0', 'simple_Rrk1_w50_y2', 'main_defensive_Rrk1_y2', 'main_defensive_Rrk1_y1.5', 'conservative_Rrk1_w30_y2', 'balanced_Rrk1_w40_y2', 'aggressive_Rall_w50_y2', 'aggressive_Rall_w40_y2', 'baseline_Frk1_w50_y0']:
            d = dict(方案=label_map[a])
            for pn, pl in periods_lab:
                m = summary['key'][a]['periods'][pn][mtm]
                d[pl] = f"{m['cagr']:.2f} / {m['mdd']:.2f} / {m['sharpe']:.2f} / {m['calmar']:.2f}"
            rows.append(d)
        sec(f'T8 子区间：CAGR% / MDD% / Sharpe / Calmar（{mlab}盯市；权益曲线按日期切片）', pd.DataFrame(rows))

    rows = []
    for a in ['baseline_Rrk1_w50_y0', 'simple_Rrk1_w50_y2', 'main_defensive_Rrk1_y2', 'conservative_Rrk1_w30_y2', 'balanced_Rrk1_w40_y2', 'aggressive_Rall_w50_y2', 'baseline_Frk1_w50_y0']:
        d = dict(方案=label_map[a])
        for y in range(2015, 2027):
            d[str(y)] = summary['key'][a]['yearly_cls'][str(y)]
        rows.append(d)
    sec('T9a 逐年收益（%，真实收盘盯市）', pd.DataFrame(rows))

    rows = []
    for a in ['baseline_Rrk1_w50_y0', 'simple_Rrk1_w50_y2', 'main_defensive_Rrk1_y2']:
        for mtm, mlab in [('cls', '真实收盘'), ('lin', '线性')]:
            d = dict(方案=label_map[a], 盯市=mlab)
            for y in range(2015, 2027):
                d[str(y)] = summary['key'][a][f'yearly_{mtm}'][str(y)]
            rows.append(d)
    sec('T9b 逐年收益对照：基准 / 简化版 / 主推（线性 vs 真实收盘）', pd.DataFrame(rows))

    # 关键方案逐年 Sharpe / MDD（真实收盘）
    rows = []
    for a in ['baseline_Rrk1_w50_y0', 'main_defensive_Rrk1_y2']:
        sub = kyd[(kyd['alias'] == a) & (kyd['mtm'] == 'cls')].set_index('year')
        for y in range(2015, 2027):
            rows.append(dict(方案=label_map[a], 年份=y, 收益=round(sub.loc[y, 'final'] - 100, 2), Sharpe=sub.loc[y, 'sharpe'], MDD=sub.loc[y, 'mdd'],
                             平均仓位=sub.loc[y, 'avg_expo'], 成交=int(sub.loc[y, 'tk_n']), 成交胜率=sub.loc[y, 'tk_win']))
    sec('T9c 基准 vs 主推：逐年 Sharpe/MDD/平均仓位/成交（真实收盘）', pd.DataFrame(rows))

    # ---------------------------------------------------------------- T10 费用敏感性
    rows = []
    for lab, lab2 in [('R_rk1_w50_baseline', 'R rk1 50%（基准）'), ('R_rk1_zbr28vol20_main', 'R rk1 主推（环境减半）'), ('R_rk1_w30', 'R rk1 30%'),
                      ('R_rk1_w70', 'R rk1 70%'), ('R_rk1_zbr28half', 'R rk1 zbr<=28 减半'), ('R_all_w50', 'R 全部 50%'), ('F_rk1_w50', 'F rk1 50%')]:
        for fee in [0.127, 0.2]:
            for y in [0.0, 0.02]:
                r = sens[(sens['label'] == lab) & (sens['fee'] == fee) & (sens['cash_yield'] == y)].iloc[0]
                rows.append(dict(方案=lab2, 费用=fee, 现金收益=f'{y*100:g}%', 收盘CAGR=r['cagr_full_cls'], 收盘MDD=r['mdd_full_cls'], 收盘Sharpe=r['sharpe_full_cls'],
                                 收盘Calmar=r['calmar_full_cls'], 线性Sharpe=r['sharpe_full_lin'], TrainCAGR=r['cagr_train_cls'], TrainSharpe=r['sharpe_train_cls'],
                                 OOSCAGR=r['cagr_oos_cls'], OOSSharpe=r['sharpe_oos_cls']))
    sec('T10 费用敏感性（0.127% vs 0.2%，无风险利率/现金收益 0 或 2%；R 信号集口径）', pd.DataFrame(rows))

    # 主推 vs 基准 增量拆解
    base = summary['key']['baseline_Rrk1_w50_y0']; main = summary['key']['main_defensive_Rrk1_y2']; simp = summary['key']['simple_Rrk1_w50_y2']
    rows = [
        dict(项目='基准 50/50（无现金收益）', CAGR=base['full_cls']['cagr'], MDD=base['full_cls']['mdd'], Sharpe=base['full_cls']['sharpe'], Calmar=base['full_cls']['calmar'], 平均仓位=base['full_cls']['avg_expo']),
        dict(项目='简化版：仅加 2% 闲置现金收益', CAGR=simp['full_cls']['cagr'], MDD=simp['full_cls']['mdd'], Sharpe=simp['full_cls']['sharpe'], Calmar=simp['full_cls']['calmar'], 平均仓位=simp['full_cls']['avg_expo']),
        dict(项目='主推：再加 环境减半（zbr<=28 / hs_vol20>20）', CAGR=main['full_cls']['cagr'], MDD=main['full_cls']['mdd'], Sharpe=main['full_cls']['sharpe'], Calmar=main['full_cls']['calmar'], 平均仓位=main['full_cls']['avg_expo']),
    ]
    sec('T11 主推收益来源拆解（真实收盘口径）', pd.DataFrame(rows))

    txt = '\n'.join(out)
    (OUT / 'tables_for_report.md').write_text(txt, encoding='utf-8')
    print('wrote tables_for_report.md', len(txt), 'chars')


if __name__ == '__main__':
    main()

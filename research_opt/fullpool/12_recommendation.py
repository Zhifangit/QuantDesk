# -*- coding: utf-8 -*-
"""12_recommendation.py — 机读版最终推荐 RECOMMENDATION.json + final_headline.csv。"""
import json
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT

sys.stdout.reconfigure(encoding='utf-8')

tr = pd.read_csv(os.path.join(OUT, 'final_trade_stats.csv'), encoding='utf-8-sig')
pf = pd.read_csv(os.path.join(OUT, 'final_portfolio.csv'), encoding='utf-8-sig')
ms = json.load(open(os.path.join(OUT, 'final_maxstat.json'), encoding='utf-8'))
bt = pd.read_csv(os.path.join(OUT, 'final_bootstrap.csv'), encoding='utf-8-sig')


def get_trade(u, s, scope='rk1'):
    t = tr[(tr.universe == u) & (tr.scope == scope) & (tr.strategy == s)]
    out = {}
    for p in ['full', 'train_2015_2021', 'oos_2022_2026', '2015_2019', '2020_2026', '2024_2026']:
        r = t[t.period == p].iloc[0]
        out[p] = {k: (None if pd.isna(r[k]) else (float(r[k]) if k not in ('n',) else int(r[k])))
                  for k in ['n', 'win', 'mean', 'median', 'avgwin', 'avgloss', 'pl', 'pf', 't']}
    return out


def get_pf(u, s, scope='rk1'):
    t = pf[(pf.universe == u) & (pf.scope == scope) & (pf.strategy == s)]
    out = {}
    for p in ['full', 'train_2015_2021', 'oos_2022_2026', '2015_2019', '2020_2026', '2024_2026']:
        r = t[t.period == p].iloc[0]
        out[p] = {k: (None if pd.isna(r[k]) else (int(r[k]) if k == 'n' else float(r[k])))
                  for k in ['final', 'cagr', 'mdd', 'sharpe', 'calmar', 'n']}
    return out


headline = []
for u in ['U0_research_full', 'U1_live_strict_current', 'U2_mv100_to0-100', 'U3_mv0_to0-100']:
    for s in ['BASE', 'S1_ret60<=20', 'S2_ret60<=20_vr<=3', 'S4_ret60<=20_atr<=5_vr<=4', 'S4c_ret60<=20_atr<=5_vr<=3',
              'S7_ret60<=20_pos250>=0.7']:
        t = get_trade(u, s); p = get_pf(u, s)
        headline.append(dict(universe=u, strategy=s,
                             n=t['full']['n'], win=t['full']['win'], mean=t['full']['mean'], pf=t['full']['pf'],
                             mean_train=t['train_2015_2021']['mean'], n_train=t['train_2015_2021']['n'],
                             mean_oos=t['oos_2022_2026']['mean'], n_oos=t['oos_2022_2026']['n'],
                             mean_1519=t['2015_2019']['mean'], mean_2426=t['2024_2026']['mean'],
                             cagr_full=p['full']['cagr'], mdd_full=p['full']['mdd'], sharpe_full=p['full']['sharpe'],
                             calmar_full=p['full']['calmar'], n_port=p['full']['n'],
                             cagr_train=p['train_2015_2021']['cagr'], mdd_train=p['train_2015_2021']['mdd'],
                             cagr_oos=p['oos_2022_2026']['cagr'], mdd_oos=p['oos_2022_2026']['mdd'], sharpe_oos=p['oos_2022_2026']['sharpe'],
                             cagr_1519=p['2015_2019']['cagr'], cagr_2426=p['2024_2026']['cagr']))
pd.DataFrame(headline).to_csv(os.path.join(OUT, 'final_headline.csv'), index=False, encoding='utf-8-sig')

rec = {
    'task': 'task-6 全候选池选股与实盘对齐研究',
    'generated': '2026-12-20',
    'data': r'C:\QuantDesk\research_opt\data\candidates.csv.gz',
    'scope_note': '数据库只读；未改生产代码；仅写 research_opt/fullpool。',
    'final_primary_strategy': {
        'name': 'top10-buyable → 竞价确认 → 原三道过滤 + ret60<=20 & 2<=vol_ratio<=3 → 每日 pick 顺序第一只（rank1）；T+3 收盘卖',
        'code_key': 'S2_ret60<=20_vr<=3',
        'steps_in_order': [
            '1) T 日收盘后：对最终档位为可买档（满仓猛干/轻仓尝试）的全部候选，按 (满仓优先, score 降序, code 升序) 排序，取前 K=10（即 candidates.pick_rank<=10 / in_top10）。',
            '2) T+1 竞价：仅当 auction_verdict ∈ {出手, 谨慎出手}（open 在买区上半部且 gap>0；沿用现状）才可买。',
            '3) 三道既有过滤保持：vol_ratio>=2 且 pos_in_60d<=0.9 且 amt_pct>=50（amt_pct = emo_daily.amt 近250日历史分位，含当日，min_periods=60）。',
            '4) 新增风险过滤：ret60<=20 且 vol_ratio<=3（ret60=(close_T/close_{T-60}-1)*100，仅用 T 日及以前；vol_ratio=volume_T/mean(volume_{T-5..T-1})，与 engine.compute_features 同口径）。',
            '5) 同日有多只通过时只取 pick 顺序最靠前的一只（每日最多 1 只；组合模拟 50/50、5 槽、T+3、净费 0.127%、先买后卖）。'
        ],
        'formula': {
            'ret60': '(close_T / close_{T-60} - 1) * 100 <= 20',
            'vol_ratio_band': '2 <= vol_T / mean(vol_{T-5..T-1}) <= 3',
            'pos_in_60d': '(close_T - lo60_T) / (hi60_T - lo60_T) <= 0.9（原三滤保持不变）',
            'amt_pct': 'emo_daily.amt 近250日（含T）历史分位 >= 50（原三滤保持不变）',
            'data_dependencies': 'engine.compute_features 已返回 ret60 / vol_ratio / pos_in_60d / atr_pct；amt_pct 来自 emo_daily.amt；无需新增数据源。',
        },
        'settings_recommended': {
            'screen_top_n': 10,
            'screen_vr_min': 2.0, 'screen_vr_max': 3.0,
            'screen_pos60_max': 0.9, 'screen_amt_pct_min': 50.0,
            'screen_ret60_max': 20.0, 'screen_atr_pct_max': 0.0,
            'fmv_min': 0.0, 'fmv_max': 99999.0,
            'turnover_min': 0.0, 'turnover_max': 100.0,
            'price_min': 0.0, 'price_max': 99999.0,
            'keep_abs_spot_pct_lt': 9.75, 'keep_name_ST_exclusions': True,
            'note': '2026-12-20 工作区 screener.py 已被其他代理/lead 更新为 v3.2（topN 可买档→过滤）；当时 quantdb.DEFAULT_SETTINGS 默认是 vr_max=4, atr_max=5, ret60=20, fmv_min=0, turnover 0–100。本报告建议将 screen_vr_max 4→3、screen_atr_pct_max 5→0（或保留5作为后备 S4c）；其余已对齐。本代理未修改任何生产文件。'
        },
        'metrics_research_full_rk1': {'trade': get_trade('U0_research_full', 'S2_ret60<=20_vr<=3'), 'portfolio': get_pf('U0_research_full', 'S2_ret60<=20_vr<=3')},
        'metrics_live_strict_rk1': {'trade': get_trade('U1_live_strict_current', 'S2_ret60<=20_vr<=3'), 'portfolio': get_pf('U1_live_strict_current', 'S2_ret60<=20_vr<=3')},
        'metrics_research_full_all_signals': {'trade_full': get_trade('U0_research_full', 'S2_ret60<=20_vr<=3', 'all')['full'], 'portfolio': get_pf('U0_research_full', 'S2_ret60<=20_vr<=3', 'all')},
        'metrics_live_strict_all_signals': {'trade_full': get_trade('U1_live_strict_current', 'S2_ret60<=20_vr<=3', 'all')['full'], 'portfolio': get_pf('U1_live_strict_current', 'S2_ret60<=20_vr<=3', 'all')},
        'benchmark_research_full_rk1': {'trade': get_trade('U0_research_full', 'BASE'), 'portfolio': get_pf('U0_research_full', 'BASE')},
        'benchmark_live_strict_rk1': {'trade': get_trade('U1_live_strict_current', 'BASE'), 'portfolio': get_pf('U1_live_strict_current', 'BASE')},
    },
    'backup_larger_sample_triple': {
        'code_key': 'S4_ret60<=20_atr<=5_vr<=4',
        'definition': 'top10-buyable → 竞价确认 → 原三滤 + ret60<=20 & atr_pct<=5 & vol_ratio<=4 → 每日 rank1；T+3',
        'note': 'lead 初筛/当前工作区 v3.2 默认；样本更大(216 vs184)，研究全池组合 CAGR/Sharpe 更高(15.33/2.16)，但 live 严格池均值/PF/Sharpe 低于 S2(1.267/1.81/1.49 vs 1.500/1.97/1.61)，且 atr<=5 阈值局部尖峰（见敏感性）。可接受的后备，不是首选。',
        'metrics_research_full_rk1': {'trade': get_trade('U0_research_full', 'S4_ret60<=20_atr<=5_vr<=4'), 'portfolio': get_pf('U0_research_full', 'S4_ret60<=20_atr<=5_vr<=4')},
        'metrics_live_strict_rk1': {'trade': get_trade('U1_live_strict_current', 'S4_ret60<=20_atr<=5_vr<=4'), 'portfolio': get_pf('U1_live_strict_current', 'S4_ret60<=20_atr<=5_vr<=4')},
    },
    'backup_if_keep_atr': {
        'code_key': 'S4c_ret60<=20_atr<=5_vr<=3',
        'note': '三条件版中最佳：n178/OOS80，研究均值1.941 PF2.63，live严格池1.534 PF2.04；但 atr 阈值仍尖峰，且样本小于 S2。'
    },
    'aggressive_observation_only': {
        'code_key': 'S7_ret60<=20_pos250>=0.7',
        'definition': '在 S1(ret60<=20) 基础上加 pos_in_250d>=0.7；其余同上。',
        'metrics_research_full_rk1': {'trade': get_trade('U0_research_full', 'S7_ret60<=20_pos250>=0.7')['full'], 'portfolio': get_pf('U0_research_full', 'S7_ret60<=20_pos250>=0.7')['full']},
        'metrics_live_strict_rk1': {'trade': get_trade('U1_live_strict_current', 'S7_ret60<=20_pos250>=0.7')['full'], 'portfolio': get_pf('U1_live_strict_current', 'S7_ret60<=20_pos250>=0.7')['full']},
        'warning': 'n=103 (OOS53, 2015–19仅20笔), live严格池 n=89；bootstrap全样本p≈0.034但OOS p≈0.057、train p≈0.31；2015–19均值仅+0.518、2015–19组合CAGR仅1.0%；仅观察，不默认启用。'
    },
    'multiple_testing_bootstrap': {
        'research_S2_vs_base_full': bt[(bt.universe == 'U0_research_full') & (bt.strategy == 'S2_ret60<=20_vr<=3') & (bt.period == 'full')].iloc[0][['delta_pp', 'boot_lo', 'boot_hi', 'perm_p_two']].to_dict(),
        'research_S2_vs_base_oos': bt[(bt.universe == 'U0_research_full') & (bt.strategy == 'S2_ret60<=20_vr<=3') & (bt.period == 'oos_2022_2026')].iloc[0][['delta_pp', 'boot_lo', 'boot_hi', 'perm_p_two']].to_dict(),
        'maxstat_research': ms['U0_research_full'],
        'maxstat_live_strict': ms['U1_live_strict_current'],
    },
    'universe_lookahead_warning': 'live 池用 2026-12 当前 spot/ext_quote 快照过滤 2015–2026 历史（当前 float_mv/turnover/price/pct/名称），是 lookahead 近似，不能作为干净回测；仅用于诊断 universe 规则会挡掉哪些历史信号。研究全池 U0 才是主回测口径。',
    'tests_count': {'risk_rules_total': 593, 'risk_rules_nonempty_research': 569, 'risk_rules_eligible_research': 400, 'risk_rules_nonempty_live_strict': 571, 'K_grid': 'K=1..30 (15 values) + all-signal; live strict K=5,6,8,10,12,15', 'alt_order_keys': 30, 'level_variants': 8, 'auction_relax_variants': 9},
    'expected_real_range': {
        'research_full_rk1_history': 'CAGR 13.6% / MDD -9.2% / Sharpe 2.01（历史回溯，净费0.127%，50/50、5槽、T+3，平均暴露仅约15%）',
        'live_strict_rk1_history': 'CAGR 10.5% / MDD -9.8% / Sharpe 1.61（若 universe 设置不放宽）',
        'after_universe_relax': 'U2/U3 口径下 CAGR 13.3–13.6%（=研究口径附近）',
        'forward_expectation': '不承诺 OOS(2022–2026) 的 19–20% 年化会重现；建议以 8–13% 年化、-15%~-20% 回撤作为保守预算，并把 6–12 个月前瞻观察/小仓试点作为上线前置条件。'
    }
}
json.dump(rec, open(os.path.join(OUT, 'RECOMMENDATION.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('RECOMMENDATION.json & final_headline.csv written')
print(pd.DataFrame(headline).round(3).to_string(index=False))

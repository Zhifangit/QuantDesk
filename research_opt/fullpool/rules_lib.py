# -*- coding: utf-8 -*-
"""风险过滤规则库：单条件网格 + 预指定组合。

所有规则都是 T 日收盘可得的过滤条件（hs_vol20/zbr 等为 T 日市场特征），
mask=True 表示保留。NaN 比较结果为 False（视为不通过）。
"""
import numpy as np
import pandas as pd


def build_rules():
    rules = []

    def add(family, name, fn, desc=''):
        rules.append(dict(family=family, name=name, fn=fn, desc=desc or name))

    def num(col):
        return lambda P: pd.to_numeric(P[col], errors='coerce')

    def cmp_le(col, th):
        return lambda P: num(col)(P) <= th

    def cmp_ge(col, th):
        return lambda P: num(col)(P) >= th

    def cmp_between(col, lo, hi):
        return lambda P: (num(col)(P) >= lo) & (num(col)(P) <= hi)

    def cmp_lt(col, th):
        return lambda P: num(col)(P) < th

    def cmp_gt(col, th):
        return lambda P: num(col)(P) > th

    # ---------------- 1. ret60 上限（任务指定重点）
    for th in [0, 5, 10, 12, 15, 18, 20, 22, 25, 28, 30, 35, 40]:
        add('ret60', 'ret60<=%g' % th, cmp_le('ret60', th))
    for th in [20, 25, 30]:
        add('ret60', 'ret60>=%g' % th, cmp_ge('ret60', th))

    # ---------------- 2. atr_pct
    for th in [3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0]:
        add('atr_pct', 'atr_pct<=%.1f' % th, cmp_le('atr_pct', th))
    for lo, hi in [(2.5, 4.5), (3, 4), (3, 4.5), (3.5, 4.5), (3.5, 5), (3.5, 5.5), (4, 5),
                   (4, 5.5), (4, 6), (4.5, 5.5), (5, 6), (2.5, 5)]:
        add('atr_pct', 'atr_pct in [%g,%g]' % (lo, hi), cmp_between('atr_pct', lo, hi))
    for th in [5.0, 6.0]:
        add('atr_pct', 'atr_pct>=%.1f' % th, cmp_ge('atr_pct', th))

    # ---------------- 3. vol_ratio
    for th in [2.2, 2.5, 2.8, 3.0, 3.5, 4.0, 4.5, 5.0, 6.0, 7.0, 8.0]:
        add('vol_ratio', 'vol_ratio<=%.1f' % th, cmp_le('vol_ratio', th))
    for th in [3.0, 4.0, 5.0]:
        add('vol_ratio', 'vol_ratio>=%.1f' % th, cmp_ge('vol_ratio', th))
    for lo, hi in [(2, 3), (2, 4), (2, 5), (2.5, 4), (2.5, 5), (3, 5), (3, 6), (4, 8), (2, 4.5), (2, 6)]:
        add('vol_ratio', 'vol_ratio in [%g,%g]' % (lo, hi), cmp_between('vol_ratio', lo, hi))

    # ---------------- 4. pos_in_250d
    for th in [0.3, 0.4, 0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95]:
        add('pos250', 'pos250<=%.2f' % th, cmp_le('pos_in_250d', th))
    for th in [0.2, 0.3, 0.4, 0.5, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95]:
        add('pos250', 'pos250>=%.2f' % th, cmp_ge('pos_in_250d', th))
    for lo, hi in [(0.4, 0.8), (0.5, 0.8), (0.5, 0.9), (0.6, 0.8), (0.6, 0.85), (0.6, 0.9),
                   (0.65, 0.85), (0.65, 0.9), (0.7, 0.85), (0.7, 0.9), (0.7, 0.95),
                   (0.75, 0.95), (0.8, 0.95), (0.6, 0.95)]:
        add('pos250', 'pos250 in [%.2f,%.2f]' % (lo, hi), cmp_between('pos_in_250d', lo, hi))

    # ---------------- 5. score / 分项
    for th in [65, 70, 75, 78, 80, 82, 84, 85, 86, 88, 90]:
        add('score', 'score>=%g' % th, cmp_ge('score', th))
    for th in [70, 75, 80, 85, 90]:
        add('score', 'score<=%g' % th, cmp_le('score', th))
    for col in ['score_trend', 'score_mom', 'score_vol', 'score_pos']:
        for th in [15, 20, 22]:
            add('score', '%s>=%g' % (col, th), cmp_ge(col, th))

    # ---------------- 6. level / tag / verdict
    add('level', 'level==满仓猛干', lambda P: P['level'].eq('满仓猛干'))
    add('level', 'level==轻仓尝试', lambda P: P['level'].eq('轻仓尝试'))
    add('level', 'level_raw==满仓猛干(含降档)', lambda P: P['level_raw'].eq('满仓猛干'))
    add('level', 'downgrade非空', lambda P: P['downgrade'].fillna('').ne(''))
    add('auction', 'verdict==出手', lambda P: P['auction_verdict'].eq('出手'))
    add('auction', 'verdict==谨慎出手', lambda P: P['auction_verdict'].eq('谨慎出手'))

    # ---------------- 7. rsi6 / rsi12 / rsi24
    for th in [50, 55, 60, 65, 70, 72, 75, 78, 80, 82, 85, 90, 95]:
        add('rsi', 'rsi6<=%g' % th, cmp_le('rsi6', th))
    for th in [60, 65, 70, 75, 80]:
        add('rsi', 'rsi6>=%g' % th, cmp_ge('rsi6', th))
    for lo, hi in [(40, 65), (40, 70), (45, 75), (50, 80), (50, 85), (55, 80), (60, 85), (60, 80), (65, 80)]:
        add('rsi', 'rsi6 in [%g,%g]' % (lo, hi), cmp_between('rsi6', lo, hi))
    for col in ['rsi12', 'rsi24']:
        for th in [50, 55, 60, 65, 70, 75]:
            add('rsi', '%s<=%g' % (col, th), cmp_le(col, th))

    # ---------------- 8. day_close_pos
    for th in [0.3, 0.4, 0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0]:
        add('day_close_pos', 'day_close_pos>=%.2f' % th, cmp_ge('day_close_pos', th))
    for th in [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]:
        add('day_close_pos', 'day_close_pos<=%.2f' % th, cmp_le('day_close_pos', th))
    for lo, hi in [(0.3, 0.9), (0.5, 0.9), (0.5, 1.0), (0.6, 1.0), (0.7, 1.0)]:
        add('day_close_pos', 'day_close_pos in [%g,%g]' % (lo, hi), cmp_between('day_close_pos', lo, hi))

    # ---------------- 9. amount（亿元）
    a = lambda P: pd.to_numeric(P['amount'], errors='coerce') / 1e8
    for th in [1, 2, 3, 5, 8, 10, 15, 20]:
        add('amount', 'amount>=%g亿' % th, lambda P, t=th: a(P) >= t)
    for th in [1, 2, 3, 5, 8, 10, 15, 20, 30]:
        add('amount', 'amount<=%g亿' % th, lambda P, t=th: a(P) <= t)
    for lo, hi in [(2, 10), (2, 20), (3, 20), (5, 30), (3, 15), (1, 10)]:
        add('amount', 'amount in [%g,%g]亿' % (lo, hi), lambda P, l=lo, h=hi: (a(P) >= l) & (a(P) <= h))

    # ---------------- 10. 市场特征
    for th in [8, 10, 12, 14, 15, 16, 18, 20, 22, 25, 28, 30, 35]:
        add('hs_vol20', 'hs_vol20<=%g' % th, cmp_le('hs_vol20', th))
    for th in [12, 15, 18, 20, 22, 25]:
        add('hs_vol20', 'hs_vol20>=%g' % th, cmp_ge('hs_vol20', th))
    for lo, hi in [(10, 20), (12, 20), (12, 25), (15, 25), (15, 30), (10, 25)]:
        add('hs_vol20', 'hs_vol20 in [%g,%g]' % (lo, hi), cmp_between('hs_vol20', lo, hi))
    for th in [20, 25, 28, 30, 32, 35, 38, 40, 45]:
        add('zbr', 'zbr>=%g' % th, cmp_ge('zbr', th))
    for th in [20, 25, 28, 30, 32, 35, 40]:
        add('zbr', 'zbr<=%g' % th, cmp_le('zbr', th))
    for lo, hi in [(25, 35), (28, 35), (28, 40), (30, 40), (25, 45)]:
        add('zbr', 'zbr in [%g,%g]' % (lo, hi), cmp_between('zbr', lo, hi))
    for th in [20, 30, 40, 50, 60, 70, 80, 90]:
        add('zbr_pct', 'zbr_pct<=%g' % th, cmp_le('zbr_pct', th))
    for th in [10, 20, 30, 40, 50, 60, 70, 80]:
        add('zbr_pct', 'zbr_pct>=%g' % th, cmp_ge('zbr_pct', th))
    add('market', 'hs_up_ma20==True', lambda P: P['hs_up_ma20'].astype(bool))
    add('market', 'hs_up_ma20==False', lambda P: ~P['hs_up_ma20'].astype(bool))
    add('market', 'hs_up_ma60==True', lambda P: P['hs_up_ma60'].astype(bool))
    add('market', 'hs_up_ma60==False', lambda P: ~P['hs_up_ma60'].astype(bool))
    for th in [35, 40, 45, 50, 55, 60, 65, 70, 75]:
        add('market', 'temp>=%g' % th, cmp_ge('temp', th))
    for th in [40, 50, 60, 70]:
        add('market', 'temp<=%g' % th, cmp_le('temp', th))
    for th in [-2, 0, 1, 2, 3, 4, 5]:
        add('market', 'mkt_adj>=%g' % th, cmp_ge('mkt_adj', th))
    for th in [-2, 0, 1, 2]:
        add('market', 'mkt_adj<=%g' % th, cmp_le('mkt_adj', th))
    for col, ths in [('hs_ret5', [-3, -1, 0, 1, 2, 3]),
                     ('hs_ret20', [-8, -5, -3, 0, 2, 4]),
                     ('hs_dret', [-1.5, -1, -0.5, 0, 0.5, 1])]:
        for th in ths:
            add('market', '%s>=%g' % (col, th), cmp_ge(col, th))
            add('market', '%s<=%g' % (col, th), cmp_le(col, th))
    for th in [30, 40, 50, 55, 60]:
        add('market', 'amt_pct>=%g' % th, cmp_ge('amt_pct', th))
        add('market', 'amt_pct<=%g' % th, cmp_le('amt_pct', th))

    # ---------------- 11. 其他 T 日个股特征（探索）
    for th in [-15, -10, -5, 0, 5, 10, 15, 20]:
        add('ret20', 'ret20<=%g' % th, cmp_le('ret20', th))
    for th in [5, 10, 15, 20, 25]:
        add('ret20', 'ret20>=%g' % th, cmp_ge('ret20', th))
    for th in [0, 2, 4, 5, 6, 8, 10, 12]:
        add('ret5', 'ret5<=%g' % th, cmp_le('ret5', th))
    for th in [3, 5, 7, 8, 10, 12]:
        add('ret5', 'ret5>=%g' % th, cmp_ge('ret5', th))
    for th in [0, 2, 4, 8, 10, 12, 15, 20]:
        add('dist_ma20', 'dist_ma20<=%g' % th, cmp_le('dist_ma20', th))
    for th in [4, 6, 8, 10, 12, 15]:
        add('dist_ma20', 'dist_ma20>=%g' % th, cmp_ge('dist_ma20', th))
    for th in [-1, -2, -3, -5, -8, -10]:
        add('dist_hi20', 'dist_hi20>=%g' % th, cmp_ge('dist_hi20', th))
    for th in [-2, -4, -6, -10]:
        add('dist_hi20', 'dist_hi20<=%g' % th, cmp_le('dist_hi20', th))
    for th in [0.6, 0.8, 0.9, 1.0, 1.05, 1.1, 1.15, 1.2]:
        add('boll_pos', 'boll_pos<=%.2f' % th, cmp_le('boll_pos', th))
    for th in [0.9, 1.0, 1.05, 1.1]:
        add('boll_pos', 'boll_pos>=%.2f' % th, cmp_ge('boll_pos', th))
    for th in [0, 20, 40, 60, 80, 100, 110]:
        add('kdj', 'kdj_j<=%g' % th, cmp_le('kdj_j', th))
    for th in [60, 80, 100, 120]:
        add('kdj', 'kdj_j>=%g' % th, cmp_ge('kdj_j', th))
    for th in [0, 0.5, 1, 2, 3, 5]:
        add('ma20_slope5', 'ma20_slope5<=%g' % th, cmp_le('ma20_slope5', th))
    for th in [0, 0.5, 1, 2, 3]:
        add('ma20_slope5', 'ma20_slope5>=%g' % th, cmp_ge('ma20_slope5', th))
    for col in ['ma_bull', 'macd_golden', 'hist_expand', 'near_hi20']:
        add(col, '%s==True' % col, lambda P, c=col: P[c].astype(bool))
        add(col, '%s==False' % col, lambda P, c=col: ~P[c].astype(bool))
    for th in [1, 2, 3, 4, 5, 6, 8, 10, 12]:
        add('pct_chg', 'pct_chg<=%g' % th, cmp_le('pct_chg', th))
    for th in [2, 3, 4, 5, 6, 7, 8, 9]:
        add('pct_chg', 'pct_chg>=%g' % th, cmp_ge('pct_chg', th))
    for th in [0, 1, 2, 3, 5, 7, 10]:
        add('up_days_5', 'up_days_5<=%g' % th, cmp_le('up_days_5', th))
    for th in [2, 3, 4, 5]:
        add('up_days_5', 'up_days_5>=%g' % th, cmp_ge('up_days_5', th))
    add('limit_up_20', 'limit_up_20==0', lambda P: P['limit_up_20'].eq(0))
    add('limit_up_20', 'limit_up_20>=1', lambda P: P['limit_up_20'].ge(1))
    add('limit_up_20', 'limit_up_20>=2', lambda P: P['limit_up_20'].ge(2))
    for th in [0, 1, 2, 3, 5, 7, 10, 15]:
        add('big_day_age', 'big_day_age<=%g' % th, cmp_le('big_day_age', th))
    for th in [2, 3, 5, 7, 10, 15]:
        add('big_day_age', 'big_day_age>=%g' % th, cmp_ge('big_day_age', th))
    for th in [0.8, 1.0, 1.2, 1.3, 1.5, 1.8, 2.0, 2.5]:
        add('vol_ratio_prev', 'vol_ratio_prev<=%.1f' % th, cmp_le('vol_ratio_prev', th))
    for th in [1.0, 1.5, 2.0, 2.5, 3.0]:
        add('vol_ratio_prev', 'vol_ratio_prev>=%.1f' % th, cmp_ge('vol_ratio_prev', th))
    for th in [0.5, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85]:
        add('pos_in_60d', 'pos60<=%.2f' % th, cmp_le('pos_in_60d', th))
    for th in [0.4, 0.5, 0.6, 0.7, 0.8]:
        add('pos_in_60d', 'pos60>=%.2f' % th, cmp_ge('pos_in_60d', th))
    for col, ths in [('rr_now', [1.5, 1.55, 1.6, 1.7, 1.8, 2.0]),
                     ('rr_zone', [2.9, 3.0, 3.01, 3.2, 3.5, 4.0])]:
        for th in ths:
            add(col, '%s>=%g' % (col, th), cmp_ge(col, th))
            add(col, '%s<=%g' % (col, th), cmp_le(col, th))
    for th in [0, 1, 2, 3]:
        add('n_hit', 'n_hit>=%g' % th, cmp_ge('n_hit', th))
        add('n_hit', 'n_hit<=%g' % th, cmp_le('n_hit', th))
    for th in [80, 100, 120, 150, 200, 300]:
        add('amount', 'amount_raw<=%g' % th, cmp_le('amount', th * 1e0))
    # 涨跌停/一字板等执行约束（T+1 可得，但只作为执行稳健性，不参与选股）
    for th in [2, 4, 6, 8]:
        add('execution_after', 'gap_pct<=%g' % th, cmp_le('gap_pct', th))
        add('execution_after', 'gap_pct>=%g' % th, cmp_ge('gap_pct', th))
    add('execution_after', 'not susp_after_buy', lambda P: ~P['susp_after_buy'].astype(bool))
    add('execution_after', 'n_missing_next3==0', lambda P: P['n_missing_next3'].eq(0))

    # ---------------- 组合（任务预指定 + 少量直接组合）
    combos = [
        ('ret60<=20 & atr<=5', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5)),
        ('ret60<=20 & atr<=5.5', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5.5)),
        ('ret60<=20 & atr<=4.5', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 4.5)),
        ('ret60<=20 & vr<=4', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 4)),
        ('ret60<=20 & vr<=5', lambda P: (P.ret60 <= 20) & (P.vol_ratio <= 5)),
        ('ret60<=20 & hs_vol20<=20', lambda P: (P.ret60 <= 20) & (P.hs_vol20 <= 20)),
        ('ret60<=20 & hs_vol20<=25', lambda P: (P.ret60 <= 20) & (P.hs_vol20 <= 25)),
        ('atr<=5 & pos250>=0.7', lambda P: (P.atr_pct <= 5) & (P.pos_in_250d >= 0.7)),
        ('atr<=5 & pos250 in [0.6,0.9]', lambda P: (P.atr_pct <= 5) & P.pos_in_250d.between(0.6, 0.9)),
        ('ret60<=20 & pos250>=0.7', lambda P: (P.ret60 <= 20) & (P.pos_in_250d >= 0.7)),
        ('ret60<=20 & pos250 in [0.7,0.9]', lambda P: (P.ret60 <= 20) & P.pos_in_250d.between(0.7, 0.9)),
        ('ret60<=20 & pos250 in [0.6,0.9]', lambda P: (P.ret60 <= 20) & P.pos_in_250d.between(0.6, 0.9)),
        ('ret60<=20 & atr<=5 & vr<=4', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 4)),
        ('ret60<=20 & atr<=5 & vr<=5', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 5)),
        ('ret60<=20 & atr<=5 & pos250>=0.7', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.pos_in_250d >= 0.7)),
        ('ret60<=20 & atr<=5 & pos250 in [0.6,0.9]', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & P.pos_in_250d.between(0.6, 0.9)),
        ('ret60<=20 & atr<=5 & hs_vol20<=20', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.hs_vol20 <= 20)),
        ('atr<=5 & vr<=4', lambda P: (P.atr_pct <= 5) & (P.vol_ratio <= 4)),
        ('atr<=5 & vr<=4 & pos250>=0.7', lambda P: (P.atr_pct <= 5) & (P.vol_ratio <= 4) & (P.pos_in_250d >= 0.7)),
        ('atr<=5 & hs_up_ma20', lambda P: (P.atr_pct <= 5) & P.hs_up_ma20.astype(bool)),
        ('ret60<=20 & atr<=5 & hs_up_ma20', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & P.hs_up_ma20.astype(bool)),
        ('ret60<=20 & atr<=5 & zbr>=30', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.zbr >= 30)),
        ('ret60<=20 & atr<=5 & score>=80', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.score >= 80)),
        ('ret60<=20 & atr<=5 & day_close_pos>=0.5', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.day_close_pos >= 0.5)),
        ('ret60<=20 & atr<=5 & rsi6<=80', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.rsi6 <= 80)),
        ('ret60<=20 & atr<=5 & vr<=4 & pos250>=0.7', lambda P: (P.ret60 <= 20) & (P.atr_pct <= 5) & (P.vol_ratio <= 4) & (P.pos_in_250d >= 0.7)),
        ('ret60<=22 & atr<=5.5 & vr<=4', lambda P: (P.ret60 <= 22) & (P.atr_pct <= 5.5) & (P.vol_ratio <= 4)),
        ('ret60<=25 & atr<=5.5 & vr<=4.5', lambda P: (P.ret60 <= 25) & (P.atr_pct <= 5.5) & (P.vol_ratio <= 4.5)),
    ]
    for name, fn in combos:
        add('combo', name, fn)
    return rules

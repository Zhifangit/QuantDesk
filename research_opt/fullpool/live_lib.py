# -*- coding: utf-8 -*-
"""live_lib.py — 用当前 spot JOIN ext_quote 快照近似 live screener 的 SQL 前置股票池。

【重要】这是 lookahead 近似：用 2026-12-18 前后的当前市值/换手/价格/涨跌幅/名称去过滤历史信号。
它不能作为干净回测，只能回答“如果 live 的 universe 规则不变，历史上会被它挡掉哪些交易”。

live SQL（screener.py:63-72）：
  spot s JOIN ext_quote e ON s.code=e.code
  WHERE (s.code LIKE '00%' OR s.code LIKE '60%')
    AND s.name NOT LIKE '%ST%' AND s.name NOT LIKE '%退%' AND s.name NOT LIKE 'S%'
    AND e.float_mv BETWEEN fmv_min AND fmv_max
    AND e.turnover BETWEEN turnover_min AND turnover_max
    AND s.price BETWEEN price_min AND price_max
    AND abs(s.pct) < 9.75
  然后 python 侧再按 EXCLUDE_KEYWORDS=('ST','st','退','*ST','S') 剔除名字包含这些子串的票。

live 内重新计算 pick_rank：只在 live 池内的候选里按 (满仓猛干优先, score 降序, code 升序) 排名。
"""
import sqlite3

import pandas as pd

from common import DB

# 当前 settings 快照（2026-12-20 读取 quant.db settings 表）
CURRENT = dict(fmv_min=100.0, fmv_max=99999.0, turnover_min=0.5, turnover_max=20.0,
               price_min=0.0, price_max=99999.0, abs_pct_max=9.75)
EXCLUDE_KEYWORDS = ('ST', 'st', '退', '*ST', 'S')

_cache = {}


def snapshot():
    if 'sx' not in _cache:
        db = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
        db.execute('PRAGMA query_only=ON')
        spot = pd.read_sql_query('select code,name,price,pct,amount from spot', db)
        ext = pd.read_sql_query('select code,float_mv,turnover from ext_quote', db)
        db.close()
        spot['code'] = spot['code'].astype(str).str.zfill(6)
        ext['code'] = ext['code'].astype(str).str.zfill(6)
        sx = spot.merge(ext, on='code', how='inner')
        sx['board_ok'] = sx['code'].str.startswith('00') | sx['code'].str.startswith('60')
        sx['name_ok'] = ~sx['name'].fillna('').apply(
            lambda n: any(k in n for k in EXCLUDE_KEYWORDS))
        _cache['sx'] = sx
    return _cache['sx']


def pool_codes(fmv_min=100.0, fmv_max=99999.0, turnover_min=0.5, turnover_max=20.0,
               price_min=0.0, price_max=99999.0, abs_pct_max=9.75,
               use_name=True, use_price_pct=True):
    sx = snapshot()
    m = sx['board_ok'] & sx['float_mv'].between(fmv_min, fmv_max) & sx['turnover'].between(turnover_min, turnover_max)
    if use_price_pct:
        m &= sx['price'].between(price_min, price_max) & (sx['pct'].abs() < abs_pct_max)
    if use_name:
        m &= sx['name_ok']
    return set(sx.loc[m, 'code'])


def live_rank(df, codes, K_universe=None):
    """在 codes 限定的 universe 内重算 live 排名（sig_date × (满仓优先,score降序,code升序)）。

    返回带 pr_live 的候选子集（保持原 df 其他列）。"""
    sub = df[df['code'].isin(codes)].copy()
    sub['is_full_flag'] = sub['level'].eq('满仓猛干').astype(int)
    sub = sub.sort_values(['sig_date', 'is_full_flag', 'score', 'code'],
                          ascending=[True, False, False, True], kind='mergesort')
    sub['pr_live'] = sub.groupby('sig_date', sort=False).cumcount() + 1
    sub['in_top10_live'] = sub['pr_live'] <= 10
    return sub


def base_flow(sub, K=10):
    """Flow A：live 池内 topK among all buyable → A & F → 按 pick 顺序每日第一只（协议 A）。"""
    base = sub[(sub['pr_live'] <= K) & sub['A'] & sub['F']].sort_values(
        ['buy_date', 'sig_date', 'pr_live'], kind='mergesort')
    return base


def rk1_after(sub_all):
    """对已按 buy_date/pick 顺序排好的候选，取每日第一只（协议 A）。"""
    if len(sub_all) == 0:
        return sub_all
    return sub_all.groupby('buy_date', sort=False).head(1)


def universe_specs():
    """返回 (label, kwargs) 列表。"""
    return [
        ('U0_research_full', None),  # 不做 live 过滤（研究全池）
        ('U1_live_strict_current', dict(fmv_min=100, turnover_min=0.5, turnover_max=20)),
        ('U2a_fmv100_to0-20', dict(fmv_min=100, turnover_min=0, turnover_max=20)),
        ('U2b_fmv100_to0.5-100', dict(fmv_min=100, turnover_min=0.5, turnover_max=100)),
        ('U2_mv100_to0-100', dict(fmv_min=100, turnover_min=0, turnover_max=100)),
        ('U2c_mv100_to0-50', dict(fmv_min=100, turnover_min=0, turnover_max=50)),
        ('U2d_mv100_to0.2-50', dict(fmv_min=100, turnover_min=0.2, turnover_max=50)),
        ('U2e_mv50_to0-100', dict(fmv_min=50, turnover_min=0, turnover_max=100)),
        ('U2f_mv50_to0-50', dict(fmv_min=50, turnover_min=0, turnover_max=50)),
        ('U2g_fmv0_to0.5-20', dict(fmv_min=0, turnover_min=0.5, turnover_max=20)),
        ('U3_mv0_to0-100', dict(fmv_min=0, turnover_min=0, turnover_max=100)),
        ('U3b_mv0_to0-50', dict(fmv_min=0, turnover_min=0, turnover_max=50)),
        ('U4_mv0_to0-100_keepname_noprice', dict(fmv_min=0, turnover_min=0, turnover_max=100,
                                                 use_price_pct=False)),
        ('U5_join_only', dict(fmv_min=0, fmv_max=99999, turnover_min=-1, turnover_max=1e9,
                              use_price_pct=False, use_name=False)),
    ]

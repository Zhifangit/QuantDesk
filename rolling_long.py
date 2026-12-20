# -*- coding: utf-8 -*-
"""2015-2026 多段 rolling 验证。
候选参数族：4 套入场 × 4 套出场 = 16 个配置（都是之前找到的同一族）。
每折：用该年之前所有年份做训练（累计），按 bal=win*avg 选参（train n>=40, avg>0），
然后用它跑下一年（样本外）。
"""
import sqlite3
from types import SimpleNamespace

import numpy as np
import pandas as pd

from optimize_win import simulate2, build_sig

LONG = 'sigtable_long.pkl'


def load_price():
    db = sqlite3.connect('data/quant.db')
    db.row_factory = sqlite3.Row
    dates = [r[0] for r in db.execute(
        "select distinct date from kline where date>='2015-01-01' and date<='2026-12-15' order by date")]
    price = {}
    for r in db.execute(
            "select distinct code from kline where code like '60%' or code like '00%'"):
        code = r[0]
        rows = db.execute(
            "select date,open,high,low,close from kline where code=? and date>='2014-06-01' order by date",
            (code,)).fetchall()
        if not rows:
            continue
        df = pd.DataFrame([dict(x) for x in rows])
        df['date'] = df['date'].astype(str).str[:10]
        price[code] = df.set_index('date')[['open', 'high', 'low', 'close']].astype(float)
    return SimpleNamespace(dates=dates, price=price, date_pos={d: i for i, d in enumerate(dates)})


ENTRIES = {
    'E1_union_r25_p30': dict(rule='union', rsi_max=25, pos_max=0.30, use_pct_chg=-3, temp_min=50),
    'E2_union_r30_p30': dict(rule='union', rsi_max=30, pos_max=0.30, use_pct_chg=-3, temp_min=50),
    'E3_b3_r35_p30': dict(rule='b3', rsi_max=35, pos_max=0.30, use_pct_chg=-3, temp_min=50),
    'E4_b3_r30_p30': dict(rule='b3', rsi_max=30, pos_max=0.30, use_pct_chg=-3, temp_min=50),
}
EXITS = {
    'X1_tp08_sl25_close_gap2': dict(tp_mult=0.8, sl_mult=2.5, sl_mode='close', tp_mode='close', max_open_gap_up=2.0),
    'X2_tp10_sl25_close': dict(tp_mult=1.0, sl_mult=2.5, sl_mode='close', tp_mode='close'),
    'X3_tp10_sl25_low': dict(tp_mult=1.0, sl_mult=2.5, sl_mode='low', tp_mode='close'),
    'X4_tp16_sl25_close': dict(tp_mult=1.6, sl_mult=2.5, sl_mode='close', tp_mode='close'),
}


def cfg_name(e, x):
    return f'{e}__{x}'


def main():
    t = pd.read_pickle(LONG)
    print("长信号表:", t.shape, t['date'].min(), t['date'].max())
    bt = load_price()
    print("价格数据:", len(bt.price), "dates:", len(bt.dates))

    # 把所有 16 个配置全段跑一遍，缓存交易与净值
    cache = {}
    for en, ep in ENTRIES.items():
        sig = build_sig(t, **ep)
        for xn, xp in EXITS.items():
            plan = dict(buy_mode='open', trail_on=False, **xp)
            m, td, eq = simulate2(bt, sig, plan)
            cache[cfg_name(en, xn)] = dict(m=m, td=td, eq=eq, entry=en, exit=xn)
            print(f"  {cfg_name(en, xn):46s} 全段 总{m['total']:+7.1f}% 胜{m['win']:5.1f}% "
                  f"期{m['avg']:+5.2f}% n{m['n']}")

    years = sorted(set(pd.to_datetime(t['date']).dt.year.astype(int)))
    test_years = [y for y in years if y >= 2018]   # 至少3年训练数据
    print("\n测试年份:", test_years)

    fold_rows = []
    for y in test_years:
        train_end = f'{y-1}-12-31'
        # 训练：买入日期 <= 上一年末
        tr_stats = {}
        for cname, c in cache.items():
            td = c['td']
            if td.empty:
                continue
            tr = td[pd.to_datetime(td['buy_date']).dt.year < y]
            if len(tr) < 40:
                continue
            win = (tr['ret'] > 0).mean() * 100
            avg = tr['ret'].mean()
            tr_stats[cname] = dict(n=len(tr), win=win, avg=avg, bal=win * avg if avg > 0 else -1e9)
        elig = [k for k, v in tr_stats.items() if v['avg'] > 0]
        if not elig:
            print(f"\n{y}: 训练集无正期望配置，空仓")
            fold_rows.append(dict(test_year=y, selected='NONE', train=True))
            continue
        sel = max(elig, key=lambda k: tr_stats[k]['bal'])
        c = cache[sel]
        # 测试年单独模拟（起始空仓，100万）
        sig = build_sig(t, **ENTRIES[c['entry']])
        plan = dict(buy_mode='open', trail_on=False, **EXITS[c['exit']])
        tm, ttd, teq = simulate2(bt, sig, plan, start_date=f'{y}-01-01', end_date=f'{y}-12-31')
        fold_rows.append(dict(
            test_year=y, selected=sel, train_n=tr_stats[sel]['n'], train_win=round(tr_stats[sel]['win'], 1),
            train_avg=round(tr_stats[sel]['avg'], 2),
            test_total=tm['total'], test_win=tm['win'], test_avg=tm['avg'],
            test_mdd=tm['mdd'], test_n=tm['n']))
        print(f"\n{y} 选出: {sel} | 训练 n={tr_stats[sel]['n']} 胜{tr_stats[sel]['win']:.1f}% "
              f"期望{tr_stats[sel]['avg']:.2f}% -> 测试: 总{tm['total']:+.1f}% 胜{tm['win']:.1f}% "
              f"期望{tm['avg']:+.2f}% n={tm['n']} 回撤{tm['mdd']:.1f}%")

    fd = pd.DataFrame(fold_rows)
    fd.to_csv('rolling_results.csv', index=False)

    # 汇总样本外（各测试年合并）
    valid = fd[fd['selected'] != 'NONE']
    if len(valid):
        tot_n = int(valid['test_n'].sum())
        # 按笔数加权胜率
        win_w = (valid['test_win'] * valid['test_n']).sum() / tot_n if tot_n else 0
        avg_w = (valid['test_avg'] * valid['test_n']).sum() / tot_n if tot_n else 0
        cum = 1.0
        for r in valid.itertuples():
            cum *= (1 + r.test_total / 100)
        print(f"\n=== 滚动样本外汇总 ===")
        print(f"测试年数 {len(valid)}/{len(test_years)}, 总笔数 {tot_n}, "
              f"加权胜率 {win_w:.1f}%, 加权期望 {avg_w:+.2f}%, 累乘总收益 {(cum-1)*100:+.1f}%")

    # 静态基准：把之前推荐的配置直接跑 2015-2026，拆年看
    print("\n=== 静态配置 2015-2026 年度表现 ===")
    statics = {
        '旧终稿 E1(b3 r35 p30)+tp1.0/sl2.5 close + gap1.5': (
            dict(rule='b3', rsi_max=35, pos_max=0.30, use_pct_chg=-3, temp_min=50),
            dict(tp_mult=1.0, sl_mult=2.5, sl_mode='close', tp_mode='close', max_open_gap_up=1.5)),
        'B union r25 p30 + tp1.0/sl2.5 low/close': (
            dict(rule='union', rsi_max=25, pos_max=0.30, use_pct_chg=-3, temp_min=50),
            dict(tp_mult=1.0, sl_mult=2.5, sl_mode='low', tp_mode='close')),
        'C union r25 p30 + tp0.8/sl2.5 close + gap2': (
            dict(rule='union', rsi_max=25, pos_max=0.30, use_pct_chg=-3, temp_min=50),
            dict(tp_mult=0.8, sl_mult=2.5, sl_mode='close', tp_mode='close', max_open_gap_up=2.0)),
    }
    rows_s = []
    for name, (ep, xp) in statics.items():
        sig = build_sig(t, **ep)
        plan = dict(buy_mode='open', trail_on=False, **xp)
        m, td, eq = simulate2(bt, sig, plan)
        # 按年统计
        eq2 = eq.copy()
        eq2['date'] = pd.to_datetime(eq2['date'])
        eq2 = eq2.set_index('date')['equity']
        yr = eq2.resample('YE').last()
        yr_ret = yr.pct_change() * 100
        yr_ret.iloc[0] = (yr.iloc[0] / 1000000 - 1) * 100
        td_y = td.copy()
        td_y['year'] = pd.to_datetime(td_y['buy_date']).dt.year
        print(f"\n-- {name}  全段 总{m['total']:+.1f}% 胜{m['win']:.1f}% 期{m['avg']:+.2f}% n{m['n']} mdd{m['mdd']:.1f}%")
        for y in sorted(yr_ret.index.year.unique()):
            r = yr_ret.get(pd.Timestamp(f'{y}-12-31'), np.nan)
            if pd.isna(r):
                r = yr_ret[yr_ret.index.year == y].iloc[-1] if (yr_ret.index.year == y).any() else np.nan
            ty = td_y[td_y['year'] == y]
            w = (ty['ret'] > 0).mean() * 100 if len(ty) else np.nan
            a = ty['ret'].mean() if len(ty) else np.nan
            print(f"   {y}: 收益{r:+.1f}%  胜{w if not pd.isna(w) else 0:.1f}% 期{(a if not pd.isna(a) else 0):+.2f}% n={len(ty)}")
            rows_s.append(dict(static=name, year=y, ret=r, win=w, avg=a, n=len(ty)))
    pd.DataFrame(rows_s).to_csv('rolling_static_yearly.csv', index=False)

    # 沪深300 年度收益
    db = sqlite3.connect('data/quant.db')
    hs = pd.Series({r[0]: float(r[1]) for r in db.execute(
        "select date,hs300 from emo_daily where hs300 is not null order by date")})
    hs.index = pd.to_datetime(hs.index)
    hs = hs.sort_index()
    yh = hs.resample('YE').last().pct_change() * 100
    print("\n沪深300年度:", {int(i.year): round(v, 1) for i, v in yh.items() if i.year >= 2015})
    db.close()


if __name__ == '__main__':
    main()

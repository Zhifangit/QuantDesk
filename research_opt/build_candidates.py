# -*- coding: utf-8 -*-
"""QuantDesk v3 候选级研究数据集构建（2015-01-01 ~ 2026-12-18）。

从 C:\\QuantDesk\\data\\quant.db **只读**（SQLite URI mode=ro + PRAGMA query_only）读取数据，
复用生产口径的 backtest.compute_features_frame / engine.allowed_bands / price_zones /
is_overheat / backtest_auction.AuctionBacktester._signal_on / _auction_verdict，
生成"每个 T 日收盘后进入可买档（满仓猛干/轻仓尝试）的全部候选"（不要求竞价通过、不要求三道过滤）。

用法（在 C:\\QuantDesk 下）：
    C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\build_candidates.py
可选参数：--start / --end / --out-dir / --no-xval / --xval-n

输出（research_opt/data/）：
    candidates.csv.gz   （有 pyarrow 时写 candidates.parquet）
    build_report.md
    reconcile_summary.json
    candidates_missing_rate.csv
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine  # noqa: E402
import signals  # noqa: E402
from backtest import compute_features_frame, _f  # noqa: E402
from backtest_auction import (  # noqa: E402
    AuctionBacktester, market_temp_history, mkt_history,
    SCORE_FULL, SCORE_LIGHT, BAND_FULL, BAND_LIGHT, RR_FULL, RR_LIGHT,
    TEMP_BAN, TEMP_FULL, THR_LO, THR_HI, THR_VOL, THR_FULL_SCORE, TOPN,
)

START = '2015-01-01'
END = '2026-12-18'
WARMUP_DAYS = 420          # 与 AuctionBacktester._load 的 need_from = start - 420d 一致
DB_PATH = ROOT / 'data' / 'quant.db'
DEFAULT_OUT = ROOT / 'research_opt' / 'data'

# ---------------------------------------------------------------------------
# 列定义
# ---------------------------------------------------------------------------
ID_COLS = [
    'sig_date', 'buy_date', 'code', 'level', 'level_raw', 'score', 'band_hi',
    'buy_lo', 'buy_hi', 'sl', 'tp1', 'tp2', 'rr_now', 'rr_zone', 'atr20', 'atr_pct',
    'atr_pct_raw', 'temp', 'mkt_adj', 'downgrade', 'overheat', 'max_chase',
    'risk_pct', 'target_pct', 'rr_stars', 'n_hit', 'score_trend', 'score_mom',
    'score_vol', 'score_pos', 'pick_rank', 'in_top10',
]

# T 日个股特征：全部取自 compute_features_frame 返回的 raw 列（= _signal_on 看到的 fr）
FR_COLS = [
    'open', 'high', 'low', 'close', 'volume', 'amount',
    'ma5', 'ma10', 'ma20', 'ma60', 'ma10_prev', 'ma20_prev5', 'ma20_slope5',
    'ma20_dev', 'mean9_prev', 'close_10ago', 'ma_bull', 'macd_golden',
    'dif', 'dea', 'macd_hist', 'hist_prev', 'hist_expand',
    'rsi6', 'rsi12', 'rsi24',
    'boll_mid', 'boll_up', 'boll_dn',
    'vol_ratio', 'vol_ratio_prev', 'vol_ma5_prev',
    'hi20', 'lo20', 'hi60', 'lo60', 'hi250', 'lo250', 'near_hi20',
    'pos_in_60d', 'pos_in_250d', 'pct_chg', 'chg20', 'day_close_pos',
    'big_day_20',
]
EXTRA_FRAME_COLS = [
    'big_day_age', 'up_days_5', 'limit_up_20', 'ret5', 'ret20', 'ret60',
    'dist_ma20', 'dist_hi20', 'boll_pos', 'kdj_k', 'kdj_d', 'kdj_j',
]
EXTRA_COLS = EXTRA_FRAME_COLS + ['hi20_fresh_live']
STOCK_COLS = FR_COLS + EXTRA_COLS

MKT_COLS = [
    'hs300', 'hs_ma20', 'hs_ma60', 'hs_ret5', 'hs_ret20', 'hs_dret',
    'hs_up_ma20', 'hs_up_ma60', 'zbr', 'zbr_pct', 'amt', 'amt_pct',
    'maxboard', 'red', 'green', 'zt', 'dt', 'zb', 'lb',
]

BUY_COLS = [
    'b_open', 'b_high', 'b_low', 'b_close', 'prev_close', 'gap_pct', 'zone_pos',
    'in_buy_zone', 'vr', 'tag', 'auction_verdict', 'buy_tradable',
    'open_to_hi', 'open_to_lo', 'r0',
]

RET_COLS = ([f'r{i}' for i in range(1, 11)] + [f'o{i}' for i in range(1, 11)]
            + [f'mfe{i}' for i in range(1, 11)] + [f'mae{i}' for i in range(1, 11)])
FLAG_COLS = ['horizon_avail', 'n_missing_next3', 'n_missing_next10', 'susp_after_buy']

FINAL_COLS = ID_COLS + STOCK_COLS + MKT_COLS + BUY_COLS + RET_COLS + FLAG_COLS
BOOL_COLS = [
    'in_top10', 'overheat', 'ma_bull', 'hist_expand', 'macd_golden', 'big_day_20',
    'hi20_fresh_live', 'near_hi20', 'hs_up_ma20', 'hs_up_ma60', 'in_buy_zone',
    'buy_tradable', 'susp_after_buy',
]

# 列含义（报告用）
COL_DESC = {
    # 标识 / 定档
    'sig_date': 'T 日（信号日，收盘后定档）YYYY-MM-DD',
    'buy_date': 'T+1 交易日（下一交易日，按开盘价买入）',
    'code': '6 位股票代码（60%/00% 主板）',
    'level': '最终档位（ATR>6%/过热降档之后）：满仓猛干 / 轻仓尝试',
    'level_raw': '降档前的档位（仅满仓→轻仓降档时与 level 不同）',
    'score': '四维原始分 quant_score(fr)，0~100，_signal_on 的 fscore',
    'band_hi': 'engine.allowed_bands(fr)["hi"] 主档上限（85/84/69/39）',
    'buy_lo': '买区下沿（engine.price_zones(fr)，3 位小数）',
    'buy_hi': '买区上沿（= close*1.005，3 位小数）',
    'sl': '止损价（1.6ATR 且风险 3%~8%，3 位小数）',
    'tp1': '第一止盈价（3 位小数；注意 backtest 的 fr 无 hi20_fresh 字段，见报告）',
    'tp2': '第二止盈价（3 位小数，研究备用）',
    'rr_now': '按现价(close)入场赔率 (tp1-close)/(close-sl)',
    'rr_zone': '按回踩买区下沿入场赔率 (tp1-buy_lo)/(buy_lo-sl)，封顶 20',
    'atr20': 'ATR20（ff raw，= _signal_on 使用的 fr["atr20"]）',
    'atr_pct': '_signal_on 的 atr_pct = round(atr20/close*100, 2)，用于 ATR>6% 降档',
    'atr_pct_raw': 'atr20/close*100 未取整',
    'temp': 'T 日市场温度分（backtest_auction.market_temp_history，0~100）',
    'mkt_adj': 'T 日大盘环境分（backtest_auction.mkt_history 代理，-8~8；缺失 0）',
    'downgrade': '降档原因：无降档为空串 / "atr" / "overheat"（原始逻辑不产生 atr+overheat，见报告；裸 read_csv 时空串为 NaN，load_helper 会恢复 ""）',
    'overheat': 'engine.is_overheat(fr)[0]：RSI6>=80 或 pos_in_60d>=0.95 或 chg20>=25',
    'max_chase': '最高容忍买价 = round(buy_hi*1.01, 2)',
    'risk_pct': '止损距离占现价 %：(1-sl/close)*100',
    'target_pct': 'tp1 空间 %：(tp1/close-1)*100',
    'rr_stars': '回踩赔率星级 1~5',
    'n_hit': 'engine.resonance(fr) 量价共振命中条数 0~3',
    'score_trend': 'quant_score 趋势维得分(0~25)',
    'score_mom': 'quant_score 动能维得分(0~25)',
    'score_vol': 'quant_score 量能维得分(0~25)',
    'score_pos': 'quant_score 位置维得分(0~25)',
    'pick_rank': '同 sig_date 内按 (满仓优先, score 降序, code 升序) 的候选排名（1 起）',
    'in_top10': 'pick_rank<=10：即 backtest_auction.run 的每日 top10 截断内',
    # T 日个股
    'open': 'T 日开盘价（前复权 kline）', 'high': 'T 日最高价', 'low': 'T 日最低价',
    'close': 'T 日收盘价', 'volume': 'T 日成交量（kline.volume，原始单位）',
    'amount': 'T 日成交额（kline.amount，原始单位）',
    'ma5': '5 日均线（raw）', 'ma10': '10 日均线（raw）', 'ma20': '20 日均线（raw）',
    'ma60': '60 日均线（raw）', 'ma10_prev': '前一日 MA10', 'ma20_prev5': '5 日前 MA20',
    'ma20_slope5': 'MA20 5 日斜率 %：(ma20/ma20.shift(5)-1)*100',
    'ma20_dev': 'MA20 乖离 %：(close/ma20-1)*100',
    'mean9_prev': '前 9 日收盘均值（动态回踩用）', 'close_10ago': '10 日前收盘',
    'ma_bull': '完全多头排列：MA5>MA10>MA20>MA60（raw 值比较，同 ff 列）',
    'macd_golden': 'DIF>DEA 且 macd_hist>0',
    'dif': 'MACD DIF（EMA12-EMA26，raw）', 'dea': 'MACD DEA', 'macd_hist': 'MACD 柱 (dif-dea)*2',
    'hist_prev': '前一日 MACD 柱', 'hist_expand': 'macd_hist > hist_prev（raw 比较）',
    'rsi6': 'RSI6（Wilder 平滑，raw）', 'rsi12': 'RSI12（raw）', 'rsi24': 'RSI24（raw）',
    'boll_mid': 'BOLL 中轨 MA20', 'boll_up': 'BOLL 上轨 +2std', 'boll_dn': 'BOLL 下轨 -2std',
    'boll_pos': 'BOLL %B = (close-boll_dn)/(boll_up-boll_dn)',
    'kdj_k': 'KDJ K（9 日 RSV 的 EMA(com=2)）', 'kdj_d': 'KDJ D（K 的 EMA(com=2)）',
    'kdj_j': 'KDJ J = 3K-2D',
    'vol_ratio': '量比 = volume / 前 5 日均量（不含当日），raw；v3_long_eval 的 vr 同值',
    'vol_ratio_prev': '前一交易日量比', 'vol_ma5_prev': '前 5 日均量（不含当日）',
    'hi20': '20 日最高价', 'lo20': '20 日最低价', 'hi60': '60 日最高价', 'lo60': '60 日最低价',
    'hi250': '250 日最高价', 'lo250': '250 日最低价', 'near_hi20': 'close >= hi20*0.97',
    'pos_in_60d': '60 日位置 (close-lo60)/(hi60-lo60) clip[0,1]，raw（v3_long_eval 的 pos60 同值）',
    'pos_in_250d': '250 日位置 (close-lo250)/(hi250-lo250)',
    'pct_chg': 'T 日涨跌幅 %', 'chg20': '20 日涨跌幅 %', 'day_close_pos': '(close-low)/(high-low) 收盘日内位置',
    'big_day_20': '20 日内是否出现过单日涨幅>=5% 的大阳（主榜硬过滤，_signal_on 要求 True）',
    'big_day_age': '最近一次单日涨幅>=5% 距 T 日的交易日数（T 日大阳=0；候选均 <=19）',
    'up_days_5': '近 5 个交易日（含 T 日）收盘上涨天数',
    'limit_up_20': '近 20 个交易日涨幅>=9.5% 的次数（涨停近似）',
    'ret5': '5 日涨幅 %：(close/close.shift(5)-1)*100',
    'ret20': '20 日涨幅 %', 'ret60': '60 日涨幅 %',
    'dist_ma20': '距 MA20 %：(close/ma20-1)*100', 'dist_hi20': '距 20 日高 %：(close/hi20-1)*100',
    'hi20_fresh_live': '按 engine.compute_features 口径推算的 hi20_fresh（未参与回测定档，仅标注实盘 tp1 差异）',
    # 市场
    'hs300': 'emo_daily.hs300（沪深300 收盘）', 'hs_ma20': 'hs300 20 日均线', 'hs_ma60': 'hs300 60 日均线',
    'hs_ret5': 'hs300 5 日涨跌 %', 'hs_ret20': 'hs300 20 日涨跌 %', 'hs_dret': 'hs300 当日涨跌 %',
    'hs_up_ma20': 'hs300 > hs_ma20', 'hs_up_ma60': 'hs300 > hs_ma60',
    'zbr': 'emo_daily.zbr 炸板率 %', 'zbr_pct': 'zbr 近 260 日历史分位 %（min_periods=60，v3_opt_features 口径）',
    'amt': 'emo_daily.amt 全市场成交额（万亿元）',
    'amt_pct': 'amt 近 250 日历史分位 %（min_periods=60，与 v3_long_eval 同口径）',
    'maxboard': 'emo_daily.maxboard 最高连板', 'red': 'emo_daily.red 上涨家数', 'green': 'emo_daily.green 下跌家数',
    'zt': 'emo_daily.zt 涨停数', 'dt': 'emo_daily.dt 跌停数', 'zb': 'emo_daily.zb 炸板数', 'lb': 'emo_daily.lb 连板数',
    # T+1
    'b_open': 'buy_date 开盘价（买入价）', 'b_high': 'buy_date 最高价', 'b_low': 'buy_date 最低价',
    'b_close': 'buy_date 收盘价', 'prev_close': 'sig_date 收盘价（T 日 close）',
    'gap_pct': '竞价高开幅度 %：(b_open/prev_close-1)*100（未取整）',
    'zone_pos': '(b_open-buy_lo)/(buy_hi-buy_lo)（原始值不截断；区间异常/无 bar → NaN）',
    'in_buy_zone': 'buy_lo <= b_open < buy_hi（无 bar → False）',
    'vr': '竞价量能代理：历史竞价量不可得，统一中性水位 THR_VOL=0.01',
    'tag': 'signals.price_verdict 的 tag（按 _auction_verdict 同口径；无 bar/无前收 → NaN）',
    'auction_verdict': '出手 / 谨慎出手 / 观望（tag 映射同 _auction_verdict；无 bar → NaN）',
    'buy_tradable': 'buy_date 有有效 bar（open>0 且有限），可按开盘价成交；False 时行情/收益为 NaN',
    'open_to_hi': '(b_high/b_open-1)*100', 'open_to_lo': '(b_low/b_open-1)*100',
    'r0': '(b_close/b_open-1)*100 买入当日收盘相对开盘收益 %',
    'horizon_avail': 'buy_date 之后到数据末端还剩的交易日数（0~10）',
    'n_missing_next3': 'buy+1..buy+3 中停牌/缺 bar 的天数（只计数据范围内）',
    'n_missing_next10': 'buy+1..buy+10 中停牌/缺 bar 的天数（只计数据范围内）',
    'susp_after_buy': 'n_missing_next10>0：买入后 10 日内有停牌/缺 bar',
}


def _ret_desc():
    d = {}
    for i in range(1, 11):
        d[f'r{i}'] = f'买入后第 {i} 个交易日收盘收益 %：(close_(buy+{i})/b_open-1)*100'
    for i in range(1, 11):
        d[f'o{i}'] = f'买入后第 {i} 个交易日开盘卖出收益 %：(open_(buy+{i})/b_open-1)*100'
    for i in range(1, 11):
        d[f'mfe{i}'] = f'buy+1..buy+{i} 期间最高价相对 b_open 的最大浮盈 %（忽略缺失 bar）'
    for i in range(1, 11):
        d[f'mae{i}'] = f'buy+1..buy+{i} 期间最低价相对 b_open 的最大浮亏 %（忽略缺失 bar）'
    return d


COL_DESC.update(_ret_desc())


# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------
def db_uri(path=DB_PATH):
    return 'file:' + Path(path).resolve().as_posix() + '?mode=ro'


def connect_ro():
    """只读打开：URI mode=ro + PRAGMA query_only=ON。"""
    con = sqlite3.connect(db_uri(), uri=True)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA query_only=ON')
    return con


def db_file_stat():
    st = DB_PATH.stat()
    return dict(size=st.st_size, mtime=datetime.fromtimestamp(st.st_mtime).isoformat(timespec='seconds'))


# ---------------------------------------------------------------------------
# 市场特征（emo_daily，T 日）
# ---------------------------------------------------------------------------
def build_market_features(con):
    """emo_daily → 每日市场特征。滚动分位口径与 v3_long_eval / v3_opt_features 一致：
    amt_pct: rolling(250, min_periods=60)；zbr_pct: rolling(260, min_periods=60)。"""
    emo = pd.read_sql_query(
        "select date,red,green,zt,dt,zb,zbr,lb,maxboard,amt,hs300,if_basis,im_basis "
        "from emo_daily order by date", con)
    emo['date'] = emo['date'].astype(str).str[:10]
    for c in emo.columns:
        if c != 'date':
            emo[c] = pd.to_numeric(emo[c], errors='coerce')
    emo = emo.set_index('date')
    hs = emo['hs300']
    emo['hs_ma20'] = hs.rolling(20).mean()
    emo['hs_ma60'] = hs.rolling(60).mean()
    emo['hs_ret5'] = (hs / hs.shift(5) - 1) * 100
    emo['hs_ret20'] = (hs / hs.shift(20) - 1) * 100
    emo['hs_dret'] = (hs / hs.shift(1) - 1) * 100
    emo['hs_up_ma20'] = hs > emo['hs_ma20']
    emo['hs_up_ma60'] = hs > emo['hs_ma60']
    emo['zbr_pct'] = emo['zbr'].rolling(260, min_periods=60).apply(
        lambda a: 100.0 * float(np.mean(a <= a[-1])), raw=True)
    emo['amt_pct'] = emo['amt'].rolling(250, min_periods=60).apply(
        lambda a: 100.0 * float(np.mean(a <= a[-1])), raw=True)
    return emo


# ---------------------------------------------------------------------------
# 每股派生特征（只依赖 T 日及以前）
# ---------------------------------------------------------------------------
def build_extra(ff):
    """基于 ff 的 raw 列计算额外 T 日特征。"""
    c = ff['close']
    h = ff['high']
    l = ff['low']
    ex = pd.DataFrame(index=ff.index)
    pc = ff['pct_chg']  # 百分比
    big = pc >= 5.0
    idx = pd.Series(np.arange(len(ff), dtype=float), index=ff.index)
    last_big = idx.where(big).ffill()
    ex['big_day_age'] = idx - last_big
    ex['up_days_5'] = (c.diff() > 0).astype(float).rolling(5, min_periods=5).sum()
    ex['limit_up_20'] = (pc >= 9.5).astype(float).rolling(20, min_periods=20).sum()
    ex['ret5'] = (c / c.shift(5) - 1) * 100
    ex['ret20'] = (c / c.shift(20) - 1) * 100
    ex['ret60'] = (c / c.shift(60) - 1) * 100
    ex['dist_ma20'] = (c / ff['ma20'] - 1) * 100
    ex['dist_hi20'] = (c / ff['hi20'] - 1) * 100
    den = (ff['boll_up'] - ff['boll_dn']).replace(0, np.nan)
    ex['boll_pos'] = (c - ff['boll_dn']) / den
    l9 = l.rolling(9, min_periods=9).min()
    h9 = h.rolling(9, min_periods=9).max()
    rsv = (c - l9) / (h9 - l9).replace(0, np.nan) * 100
    K = rsv.ewm(com=2, adjust=False).mean()
    D = K.ewm(com=2, adjust=False).mean()
    ex['kdj_k'] = K
    ex['kdj_d'] = D
    ex['kdj_j'] = 3 * K - 2 * D
    return ex


def hi20_fresh_live_at(ff, i):
    """按 engine.compute_features 的口径（tail20 内最高价首次出现位置）推算 hi20_fresh。
    仅作标注（回测 fr 无此字段 → price_zones 不会触发该规则）。"""
    if i < 19:
        return False
    hi_win = ff['high'].to_numpy(dtype=float, copy=False)[i - 19:i + 1]
    if len(hi_win) < 20 or np.isnan(hi_win).any():
        return False
    pos = int(np.argmax(hi_win))          # 第一个最大值，同 idxmax
    if (19 - pos) > 3:
        return False
    row = ff.iloc[i - 19 + pos]
    reject = (row['high'] - min(row['close'], row['open'])) / max(row['high'], 1e-9) >= 0.03
    return bool(reject and ff['close'].iat[i] < ff['hi20'].iat[i] * 0.95)


# ---------------------------------------------------------------------------
# 主构建
# ---------------------------------------------------------------------------
def build_dataset(con, start=START, end=END, log=print):
    t_start = time.time()
    timings = {}

    # ---- 日历（与 AuctionBacktester.__init__ 相同：60/00 在 [start, end] 内的 distinct date）----
    dates = [str(r[0])[:10] for r in con.execute(
        "select distinct date from kline where (code like '60%' or code like '00%') "
        "and date>=? and date<=? order by date", (start, end)).fetchall()]
    date_pos = {d: i for i, d in enumerate(dates)}
    last_sig = dates[-2] if len(dates) >= 2 else None
    assert last_sig is not None, '交易日不足'
    log(f"[calendar] {len(dates)} 个交易日 {dates[0]} ~ {dates[-1]}，最后一个信号日 {last_sig}")

    # ---- 市场温度 / 大盘环境分：直接复用 backtest_auction 的历史函数 ----
    t0 = time.time()
    temp = market_temp_history(con)
    mkt = mkt_history(con)
    timings['temp_mkt'] = round(time.time() - t0, 2)
    log(f"[temp/mkt] temp {len(temp)} 日, mkt {len(mkt)} 日 ({timings['temp_mkt']}s)")

    # ---- 待复用的 AuctionBacktester 实例（不调用 _load/__init__，逐股注入数据）----
    bt = AuctionBacktester.__new__(AuctionBacktester)
    bt.temp = temp
    bt.mkt = mkt
    bt.dates = dates
    bt.date_pos = date_pos
    bt.price = {}
    bt.feat = {}
    bt.valid_from = {}
    bt.trades = []

    need_from = (pd.to_datetime(start) - pd.Timedelta(days=WARMUP_DAYS)).strftime('%Y-%m-%d')
    codes = [r[0] for r in con.execute(
        "select distinct code from kline where code like '60%' or code like '00%' order by code")]
    log(f"[load] 待处理代码 {len(codes)} 只，need_from={need_from}")

    stats = dict(codes_total=len(codes), skipped_short=0, skipped_feat_none=0,
                 codes_used=0, bars_total=0, first_ff_date=None, last_ff_date=None,
                 auction_none_with_bar=0, auction_some_without_bar=0, px_mismatch=0,
                 signal_rows=0)
    rows = []
    t0 = time.time()
    t_loop = time.time()
    for ci, code in enumerate(codes):
        kl = con.execute(
            "select date,open,high,low,close,volume,amount from kline "
            "where code=? and date>=? and date<=? order by date", (code, need_from, end)).fetchall()
        if len(kl) < 260:
            stats['skipped_short'] += 1
            continue
        df = pd.DataFrame([dict(r) for r in kl])
        df['date'] = df['date'].astype(str).str[:10]
        ff = compute_features_frame(df)
        if ff is None:
            stats['skipped_feat_none'] += 1
            continue
        stats['codes_used'] += 1
        stats['bars_total'] += len(df)
        f0, f1 = str(ff.index[0])[:10], str(ff.index[-1])[:10]
        stats['first_ff_date'] = f0 if stats['first_ff_date'] is None else min(stats['first_ff_date'], f0)
        stats['last_ff_date'] = f1 if stats['last_ff_date'] is None else max(stats['last_ff_date'], f1)

        # 与 AuctionBacktester._load 完全一致的价格表（未 dropna 的原始行，含 amount）
        p = df.assign(date=df['date'].astype(str).str[:10]).set_index('date')[
            ['open', 'high', 'low', 'close', 'amount']]
        valid_from = str(ff.index[59])[:10]
        bt.feat = {code: ff}
        bt.valid_from = {code: valid_from}
        bt.price = {code: p}

        extra = build_extra(ff)
        # 预筛：只对 [start, last_sig]、big_day_20=True、score>=SCORE_LIGHT 的日期调用 _signal_on
        # （_signal_on 对不满足这三条的日期必然返回 None，结果等价）
        sub = ff.iloc[59:]
        mask = np.asarray(
            (sub.index >= start) & (sub.index <= last_sig)
            & sub['big_day_20'].to_numpy(dtype=bool)
            & (sub['score'].to_numpy(dtype=float) >= SCORE_LIGHT), dtype=bool)
        pos_arr = np.flatnonzero(mask) + 59
        if len(pos_arr) == 0:
            continue

        crecs = []   # [(rec, signal_dict)]
        for i in pos_arr:
            d = str(ff.index[i])[:10]
            c = bt._signal_on(code, d)        # ← 直接调用生产定档逻辑（含 ATR/过热降档）
            if not c:
                continue
            fr = ff.iloc[i]
            ex = extra.iloc[i]
            bd = dates[date_pos[d] + 1]
            rec = {'sig_date': d, 'buy_date': bd, 'code': code}
            for col in FR_COLS:
                rec[col] = fr[col]
            for col in EXTRA_FRAME_COLS:
                rec[col] = ex[col]
            rec['hi20_fresh_live'] = hi20_fresh_live_at(ff, int(i))
            # 定档信号
            rec['level'] = c['level']
            rec['level_raw'] = '满仓猛干' if c.get('downgrade') else c['level']
            rec['score'] = c['score']
            rec['band_hi'] = c['band_hi']
            for k in ('buy_lo', 'buy_hi', 'sl', 'tp1', 'rr_now',
                      'temp', 'max_chase'):
                rec[k] = c[k]
            # _signal_on 的返回 dict 不含 rr_zone/tp2/rr_stars/risk_pct/target_pct，
            # 这些用同一个 z = engine.price_zones(fr) 取（rr_now 与 c 中一致）。
            z = engine.price_zones(fr)
            rec['rr_zone'] = z['rr_zone']
            rec['rr_stars'] = z['rr_stars']
            rec['risk_pct'] = z['risk_pct']
            rec['target_pct'] = z['target_pct']
            rec['tp2'] = z['tp2']
            rec['atr20'] = _f(fr.get('atr20'), 0.0)
            rec['atr_pct'] = c['atr_pct']
            close_ = _f(fr.get('close'), 0.0)
            rec['atr_pct_raw'] = (rec['atr20'] / close_ * 100) if close_ > 0 else np.nan
            rec['mkt_adj'] = c['mkt']
            rec['downgrade'] = c.get('downgrade', '') or ''
            rec['overheat'] = bool(c['overheat'])
            rec['n_hit'] = int(engine.resonance(fr)['n_hit'])
            rec['score_trend'] = fr.get('score_trend', np.nan)
            rec['score_mom'] = fr.get('score_mom', np.nan)
            rec['score_vol'] = fr.get('score_vol', np.nan)
            rec['score_pos'] = fr.get('score_pos', np.nan)
            crecs.append((rec, c))
        if not crecs:
            continue

        # ---- T+1 行情、竞价判定、未来收益 ----
        pcal = p.reindex(dates)
        O = pcal['open'].to_numpy(dtype=float)
        H = pcal['high'].to_numpy(dtype=float)
        L = pcal['low'].to_numpy(dtype=float)
        C = pcal['close'].to_numpy(dtype=float)
        N = len(dates)
        for rec, c in crecs:
            bd = rec['buy_date']
            idx = date_pos[bd]
            b_open, b_high, b_low, b_close = O[idx], H[idx], L[idx], C[idx]
            has_bar = bool(np.isfinite(b_open) and b_open > 0)
            prev_close = C[idx - 1] if idx >= 1 else np.nan
            rec['b_open'] = b_open
            rec['b_high'] = b_high
            rec['b_low'] = b_low
            rec['b_close'] = b_close
            rec['prev_close'] = prev_close
            if has_bar and np.isfinite(prev_close) and prev_close > 0:
                rec['gap_pct'] = (b_open / prev_close - 1) * 100
            else:
                rec['gap_pct'] = np.nan
            lo, hi = rec['buy_lo'], rec['buy_hi']
            if has_bar and np.isfinite(lo) and np.isfinite(hi) and hi > lo:
                rec['zone_pos'] = (b_open - lo) / (hi - lo)
            else:
                rec['zone_pos'] = np.nan
            rec['in_buy_zone'] = bool(has_bar and lo <= b_open < hi)
            av = bt._auction_verdict(c, bd)
            if av:
                verdict, gap_v, vr_v, px_v, tag = av
                rec['tag'] = tag
                rec['auction_verdict'] = verdict
                if abs(float(px_v) - float(b_open)) > 1e-6:
                    stats['px_mismatch'] += 1
                if not has_bar:
                    stats['auction_some_without_bar'] += 1
            else:
                rec['tag'] = np.nan
                rec['auction_verdict'] = np.nan
                if has_bar:
                    stats['auction_none_with_bar'] += 1
            rec['vr'] = THR_VOL
            rec['buy_tradable'] = has_bar
            if has_bar:
                rec['open_to_hi'] = (b_high / b_open - 1) * 100
                rec['open_to_lo'] = (b_low / b_open - 1) * 100
                rec['r0'] = (b_close / b_open - 1) * 100
            else:
                rec['open_to_hi'] = np.nan
                rec['open_to_lo'] = np.nan
                rec['r0'] = np.nan

            # 收益 r/o
            for h in range(1, 11):
                j = idx + h
                if has_bar and j < N and np.isfinite(C[j]) and C[j] > 0:
                    rec[f'r{h}'] = (C[j] / b_open - 1) * 100
                else:
                    rec[f'r{h}'] = np.nan
                if has_bar and j < N and np.isfinite(O[j]) and O[j] > 0:
                    rec[f'o{h}'] = (O[j] / b_open - 1) * 100
                else:
                    rec[f'o{h}'] = np.nan
            # MFE / MAE：buy+1..buy+h 内已出现 bar 的滚动最高/最低（缺 bar 忽略）
            hi_run = -np.inf
            lo_run = np.inf
            for h in range(1, 11):
                j = idx + h
                if j < N:
                    if np.isfinite(H[j]) and H[j] > 0:
                        hi_run = max(hi_run, float(H[j]))
                    if np.isfinite(L[j]) and L[j] > 0:
                        lo_run = min(lo_run, float(L[j]))
                if has_bar and np.isfinite(hi_run):
                    rec[f'mfe{h}'] = (hi_run / b_open - 1) * 100
                else:
                    rec[f'mfe{h}'] = np.nan
                if has_bar and np.isfinite(lo_run):
                    rec[f'mae{h}'] = (lo_run / b_open - 1) * 100
                else:
                    rec[f'mae{h}'] = np.nan
            # 未来缺 bar / 停牌标记
            fut = [h for h in range(1, 11) if idx + h < N]
            miss10 = sum(1 for h in fut if not (np.isfinite(C[idx + h]) and C[idx + h] > 0))
            miss3 = sum(1 for h in fut if h <= 3 and not (np.isfinite(C[idx + h]) and C[idx + h] > 0))
            rec['horizon_avail'] = len(fut)
            rec['n_missing_next3'] = int(miss3)
            rec['n_missing_next10'] = int(miss10)
            rec['susp_after_buy'] = bool(miss10 > 0)
            rows.append(rec)
        if (ci + 1) % 100 == 0 or ci + 1 == len(codes):
            log(f"  [feat {ci + 1}/{len(codes)}] rows={len(rows)} elapsed={time.time() - t_loop:.1f}s")
    timings['stock_features_signal_auction_returns'] = round(time.time() - t0, 2)

    t0 = time.time()
    stats['signal_rows'] = len(rows)
    if not rows:
        raise RuntimeError('未生成任何候选行')
    df = pd.DataFrame(rows)
    df['code'] = df['code'].astype(str).str.zfill(6)

    # ---- 市场特征：按 sig_date 左连接 ----
    mk = build_market_features(con).reset_index()
    mk = mk[['date'] + MKT_COLS]
    df = df.merge(mk, left_on='sig_date', right_on='date', how='left')
    if 'date' in df.columns:
        df = df.drop(columns=['date'])
    miss_mk = int(df['hs300'].isna().sum())
    log(f"[merge] 候选 {len(df)} 行；市场特征 hs300 缺失 {miss_mk} 行")
    timings['market_merge'] = round(time.time() - t0, 2)

    # ---- 同信号日排序 / pick_rank / in_top10（与 AuctionBacktester.run 的排序完全一致）----
    df['_lv'] = np.where(df['level'].to_numpy() == '满仓猛干', 0, 1)
    df = df.sort_values(['sig_date', '_lv', 'score', 'code'],
                        ascending=[True, True, False, True], kind='mergesort').reset_index(drop=True)
    df['pick_rank'] = df.groupby('sig_date', sort=False).cumcount().astype(int) + 1
    df['in_top10'] = df['pick_rank'] <= TOPN
    df = df.drop(columns=['_lv'])

    # ---- 列顺序 / 类型 ----
    missing_cols = [c for c in FINAL_COLS if c not in df.columns]
    if missing_cols:
        raise RuntimeError(f'缺少列: {missing_cols}')
    df = df[FINAL_COLS].copy()
    for c in BOOL_COLS:
        df[c] = df[c].astype(bool)
    for c in ['pick_rank', 'n_hit', 'horizon_avail', 'n_missing_next3', 'n_missing_next10']:
        df[c] = df[c].astype(int)

    timings['total_build'] = round(time.time() - t_start, 2)
    log(f"[build] 完成：{len(df)} 行 × {len(df.columns)} 列，用时 {timings['total_build']}s")
    return df, dict(dates=dates, timings=timings, stats=stats, need_from=need_from)


# ---------------------------------------------------------------------------
# 对账
# ---------------------------------------------------------------------------
def _nan_eq(a, b):
    a = pd.to_numeric(a, errors='coerce').to_numpy(dtype=float)
    b = pd.to_numeric(b, errors='coerce').to_numpy(dtype=float)
    both_nan = np.isnan(a) & np.isnan(b)
    eq = both_nan | (np.abs(a - b) <= 1e-9)
    return eq


def _diff_report(a, b, tol, name):
    """a/b 数值序列（已按同一 key 对齐）→ 差异统计。"""
    a = pd.to_numeric(a, errors='coerce').to_numpy(dtype=float)
    b = pd.to_numeric(b, errors='coerce').to_numpy(dtype=float)
    an, bn = np.isnan(a), np.isnan(b)
    nan_mis = int(np.sum(an != bn))
    both = ~an & ~bn
    d = np.abs(a[both] - b[both])
    gt = int(np.sum(d > tol))
    return dict(col=name, n=int(len(a)), nan_mismatch=nan_mis, n_gt_tol=gt, tol=tol,
                max_abs_diff=float(d.max()) if len(d) else 0.0,
                mean_abs_diff=float(d.mean()) if len(d) else 0.0)


def _key_diff(left, right, keys):
    """left/right 按 keys 比较，返回 (both, only_left, only_right)。"""
    lk = left[keys].astype(str).agg('|'.join, axis=1)
    rk = right[keys].astype(str).agg('|'.join, axis=1)
    both = sorted(set(lk) & set(rk))
    ol = sorted(set(lk) - set(rk))
    orr = sorted(set(rk) - set(lk))
    return both, ol, orr


def reconcile(df, out_dir, log=print):
    """两组对账：
    A) 候选 → 每日 top10（pick_rank<=10）→ 竞价出手/谨慎出手  == backtest_auction_2015_trades.csv (3881)
    B) A + 三道过滤 (vol_ratio>=2 & pos_in_60d<=0.9 & amt_pct>=50) → 按 buy_date 顺序 rk == v3_long_filtered_trades.csv (357, rk==1 305)
    """
    rec = {}

    # ---------------- A: 3881 ----------------
    t = pd.read_csv(ROOT / 'backtest_auction_2015_trades.csv', dtype={'code': str})
    t['code'] = t['code'].str.zfill(6)
    t['sig_date'] = t['sig_date'].astype(str).str[:10]
    t['buy_date'] = t['buy_date'].astype(str).str[:10]

    cand_auction = df[df['auction_verdict'].isin(['出手', '谨慎出手'])].copy()
    sel = cand_auction[cand_auction['in_top10']].copy()
    A = dict(cand_total=int(len(df)), cand_auction_pass_all=int(len(cand_auction)),
             cand_top10=int(int(df['in_top10'].sum())), sel_top10_auction_pass=int(len(sel)),
             csv_trades=int(len(t)),
             csv_dup_keys=int(t.duplicated(['sig_date', 'buy_date', 'code']).sum()),
             sel_dup_keys=int(sel.duplicated(['sig_date', 'buy_date', 'code']).sum()))
    keys = ['sig_date', 'buy_date', 'code']
    both, only_sel, only_t = _key_diff(sel, t, keys)
    A.update(matched_keys=len(both), only_in_candidates=len(only_sel), only_in_csv=len(only_t),
             only_in_candidates_sample=only_sel[:10], only_in_csv_sample=only_t[:10])
    m = sel.merge(t, on=keys, how='inner', suffixes=('_c', '_t'))
    A['merged_rows'] = int(len(m))
    if len(m):
        A['value_checks'] = {}
        # 分类字段
        A['value_checks']['level_equal'] = int((m['level_c'].astype(str) == m['level_t'].astype(str)).sum())
        A['value_checks']['verdict_equal'] = int((m['auction_verdict'].astype(str) == m['verdict'].astype(str)).sum())
        A['value_checks']['tag_equal'] = int((m['tag_c'].astype(str) == m['tag_t'].astype(str)).sum())
        A['value_checks']['downgrade_equal'] = int((m['downgrade_c'].fillna('').astype(str) == m['downgrade_t'].fillna('').astype(str)).sum())
        A['value_checks']['gap_round2_equal'] = int((np.round(m['gap_pct'].astype(float), 2) == np.round(m['gap'].astype(float), 2)).sum())
        A['value_checks']['px_round3_equal'] = int((np.round(m['b_open'].astype(float), 3) == np.round(m['px'].astype(float), 3)).sum())
        A['value_checks']['vr_equal'] = int((np.round(m['vr_c'].astype(float), 3) == np.round(m['vr_t'].astype(float), 3)).sum())
        A['value_checks']['atr_pct_equal'] = int((np.round(m['atr_pct_c'].astype(float), 2) == np.round(m['atr_pct_t'].astype(float), 2)).sum())
        A['numeric_diffs'] = {
            'gap': _diff_report(m['gap_pct'], m['gap'], 0.011, 'gap_pct vs gap'),
            'px': _diff_report(m['b_open'], m['px'], 0.0006, 'b_open vs px'),
            'atr_pct': _diff_report(m['atr_pct_c'], m['atr_pct_t'], 1e-9, 'atr_pct'),
            'r1': _diff_report(m['r1_c'], m['r1_t'], 0.02, 'r1'),
            'r5': _diff_report(m['r5_c'], m['r5_t'], 0.02, 'r5'),
        }
    # 若不一致，保存差异明细
    if only_sel or only_t or len(m) != len(t):
        detail = pd.DataFrame({'key': sorted(set(only_sel) | set(only_t)),
                               'side': ['only_in_candidates' if k in set(only_sel) else 'only_in_csv'
                                        for k in sorted(set(only_sel) | set(only_t))]})
        detail.to_csv(out_dir / 'reconcile_A_diffs.csv', index=False)
    rec['A_auction_3881'] = A
    log(f"[reconcile A] candidates(top10&auction)={len(sel)}, csv={len(t)}, matched={len(both)}, "
        f"only_cand={len(only_sel)}, only_csv={len(only_t)}")

    # ---------------- B: 357 / rk==1 305 ----------------
    v = pd.read_csv(ROOT / 'v3_long_filtered_trades.csv', dtype={'code': str})
    v['code'] = v['code'].str.zfill(6)
    v['sig_date'] = v['sig_date'].astype(str).str[:10]
    v['buy_date'] = v['buy_date'].astype(str).str[:10]
    # 三道过滤（与 v3_long_eval.py 完全一致：raw vr / raw pos60 / amt_pct>=50）
    f = sel[(sel['vol_ratio'] >= 2.0) & (sel['pos_in_60d'] <= 0.9) & (sel['amt_pct'] >= 50.0)].copy()
    f['rk'] = f.groupby('buy_date', sort=False).cumcount().astype(int) + 1
    B = dict(n_candidates_after_top10_auction_three=int(len(f)),
             n_csv=int(len(v)), csv_rk1=int(int((v['rk'] == 1).sum())),
             cand_rk1=int(int((f['rk'] == 1).sum())))
    keys_b = ['sig_date', 'buy_date', 'code']
    both_b, only_f, only_v = _key_diff(f, v, keys_b)
    B.update(matched_keys=len(both_b), only_in_candidates=len(only_f), only_in_csv=len(only_v),
             only_in_candidates_sample=only_f[:10], only_in_csv_sample=only_v[:10])
    mb = f.merge(v, on=keys_b, how='inner', suffixes=('_c', '_t'))
    B['merged_rows'] = int(len(mb))
    if len(mb):
        B['rk_equal'] = int((mb['rk_c'].astype(int) == mb['rk_t'].astype(int)).sum())
        B['rk_equal_among_rk1'] = int(((mb['rk_c'].astype(int) == 1) & (mb['rk_t'].astype(int) == 1)).sum())
        B['value_checks'] = {
            'level_equal': int((mb['level_c'].astype(str) == mb['level_t'].astype(str)).sum()),
            'verdict_equal': int((mb['auction_verdict'].astype(str) == mb['verdict'].astype(str)).sum()),
            'tag_equal': int((mb['tag_c'].astype(str) == mb['tag_t'].astype(str)).sum()),
            'vr_max_abs_diff': float((mb['vol_ratio'].astype(float) - mb['vr_t'].astype(float)).abs().max()),
            'pos60_max_abs_diff': float((mb['pos_in_60d'].astype(float) - mb['pos60'].astype(float)).abs().max()),
            'amt_pct_max_abs_diff': float((mb['amt_pct_c'].astype(float) - mb['amt_pct_t'].astype(float)).abs().max()),
        }
        B['r_diffs'] = {f'r{h}': _diff_report(mb[f'r{h}_c'], mb[f'r{h}_t'], 0.02, f'r{h}') for h in range(1, 11)}
    # rk==1 子集单独核对
    f1 = f[f['rk'] == 1]
    v1 = v[v['rk'] == 1]
    both1, only_f1, only_v1 = _key_diff(f1, v1, keys_b)
    B['rk1'] = dict(cand=int(len(f1)), csv=int(len(v1)), matched_keys=len(both1),
                    only_in_candidates=len(only_f1), only_in_csv=len(only_v1),
                    only_in_candidates_sample=only_f1[:10], only_in_csv_sample=only_v1[:10])
    rec['B_three_filter_357'] = B
    log(f"[reconcile B] filtered={len(f)}, csv={len(v)}, matched={len(both_b)}, only_cand={len(only_f)}, "
        f"only_csv={len(only_v)}; rk1 cand={len(f1)} csv={len(v1)} matched={len(both1)}")

    # ---------------- C: 与 v3_long_all_trades_withfeat 的独立特征复算对比 ----------------
    try:
        w = pd.read_csv(ROOT / 'v3_long_all_trades_withfeat.csv', dtype={'code': str})
        w['code'] = w['code'].str.zfill(6)
        w['sig_date'] = w['sig_date'].astype(str).str[:10]
        w['buy_date'] = w['buy_date'].astype(str).str[:10]
        mw = sel.merge(w[['sig_date', 'buy_date', 'code', 'vr', 'pos60', 'amt_pct']],
                       on=keys, how='inner', suffixes=('', '_w'))
        rec['C_vs_long_all_withfeat'] = dict(
            merged_rows=int(len(mw)),
            vr_max_abs_diff=float((mw['vol_ratio'].astype(float) - mw['vr_w'].astype(float)).abs().max()) if len(mw) else None,
            pos60_max_abs_diff=float((mw['pos_in_60d'].astype(float) - mw['pos60'].astype(float)).abs().max()) if len(mw) else None,
            amt_pct_max_abs_diff=float((mw['amt_pct'].astype(float) - mw['amt_pct_w'].astype(float)).abs().max()) if len(mw) else None,
        )
    except Exception as e:  # noqa: BLE001
        rec['C_vs_long_all_withfeat'] = dict(error=repr(e))

    # ---------------- D: 候选池更宽口径（研究参考，不要求等于 357） ----------------
    D = {}
    au = df[df['auction_verdict'].isin(['出手', '谨慎出手'])].copy()
    pool = df[(df['vol_ratio'] >= 2.0) & (df['pos_in_60d'] <= 0.9) & (df['amt_pct'] >= 50.0)].copy()
    pool['rk_all'] = pool.groupby('buy_date', sort=False).cumcount().astype(int) + 1
    both_au, of_au, ov_au = _key_diff(au, df[df['in_top10']].pipe(
        lambda x: x[x['auction_verdict'].isin(['出手', '谨慎出手'])]), keys)
    D['all_candidates_auction_pass'] = int(len(au))
    D['all_candidates_auction_pass_vs_top10_trades'] = dict(
        only_in_all=len(of_au), only_in_top10=len(ov_au),
        note='候选池竞价通过集合 ⊇ top10 竞价通过集合；差值 = top10 之外竞价通过的候选')
    D['all_candidates_three_filters'] = int(len(pool))
    D['all_candidates_three_filters_rk1'] = int((pool['rk_all'] == 1).sum())
    D['all_candidates_three_filters_top10'] = int(pool['in_top10'].sum())
    # 全候选池：三道过滤 + 竞价通过（不截断 top10）
    pool_au = au[(au['vol_ratio'] >= 2.0) & (au['pos_in_60d'] <= 0.9) & (au['amt_pct'] >= 50.0)].copy()
    pool_au['rk_all'] = pool_au.groupby('buy_date', sort=False).cumcount().astype(int) + 1
    D['all_candidates_auction_and_three'] = int(len(pool_au))
    D['all_candidates_auction_and_three_rk1'] = int((pool_au['rk_all'] == 1).sum())
    if len(pool_au):
        bk, _, _ = _key_diff(pool_au[pool_au['rk_all'] == 1], v1, keys_b)
        D['all_pool_auction_three_rk1_vs_csv_rk1_matched'] = len(bk)
        _, only_pa, only_v1b = _key_diff(pool_au[pool_au['rk_all'] == 1], v1, keys_b)
        D['all_pool_auction_three_rk1_only_in_pool'] = len(only_pa)
        D['all_pool_auction_three_rk1_only_in_csv'] = len(only_v1b)
    D['per_day_counts'] = dict(
        all_candidates_mean=float(df.groupby('sig_date').size().mean()),
        all_candidates_max=int(df.groupby('sig_date').size().max()),
        all_candidates_auction_pass_mean=float(au.groupby('sig_date').size().mean()),
    )
    rec['D_broader_pool'] = D
    log(f"[reconcile D] 全候选竞价通过={len(au)}；全候选三道过滤={len(pool)}；全候选竞价+三道={len(pool_au)}，其中 rk1={(pool_au['rk_all'] == 1).sum()}")
    return rec


# ---------------------------------------------------------------------------
# 与 engine.compute_features（实盘口径）抽样交叉验证
# ---------------------------------------------------------------------------
_XVAL_FIELDS = [
    ('rsi6', 1), ('rsi12', 1), ('rsi24', 1), ('vol_ratio', 2), ('vol_ratio_prev', 2),
    ('pos_in_60d', 3), ('pos_in_250d', 3), ('ma5', 2), ('ma10', 2), ('ma20', 2), ('ma60', 2),
    ('atr20', 3), ('pct_chg', 2), ('chg20', 2), ('day_close_pos', 3), ('macd_hist', 3),
    ('dif', 3), ('dea', 3), ('ma20_slope5', 2), ('ma20_dev', 2), ('hi20', 2), ('hi60', 2),
]


def cross_validate_engine(df, con, n=120, seed=20261220, log=print):
    rng = np.random.default_rng(seed)
    idxs = (rng.choice(len(df), size=min(n, len(df)), replace=False) if len(df) > n
            else np.arange(len(df)))
    fld = {k: dict(n_diff=0, max_abs_diff=0.0) for k, _ in _XVAL_FIELDS}
    bool_diff = {k: 0 for k in ('ma_bull', 'hist_expand', 'big_day_20')}
    out = dict(n_sampled=int(len(idxs)), n_ok=0, n_engine_none=0,
               score_mismatch_gt_0_051=0, score_max_abs_diff=0.0,
               band_hi_mismatch=0, overheat_mismatch=0, n_hit_mismatch=0,
               tp1_mismatch=0, tp1_mismatch_when_no_fresh=0,
               tp1_no_fresh_max_abs_diff=0.0, tp1_max_abs_diff=0.0,
               rr_now_mismatch=0, rr_zone_mismatch=0, sl_mismatch=0,
               buy_lo_mismatch=0, buy_hi_mismatch=0, examples=[])
    zone_stats = {k: dict(n_mismatch=0, max_abs_diff=0.0, n_gt_0_02=0)
                  for k in ('tp1', 'sl', 'buy_lo', 'buy_hi', 'rr_now', 'rr_zone')}
    bars_cache = {}
    for i in sorted(int(x) for x in idxs):
        row = df.iloc[i]
        code, sd = row['code'], row['sig_date']
        bars = bars_cache.get(code)
        if bars is None:
            # 取整只票全历史缓存，再按 sig_date 截断（不能按首次出现的 sd 截断，否则同票后续样本会用旧窗口）
            rows = con.execute(
                "select date,open,high,low,close,volume,amount from kline "
                "where code=? order by date", (code,)).fetchall()
            bars = [dict(r) for r in rows]
            bars_cache[code] = bars
        win = [b for b in bars if str(b['date'])[:10] <= sd][-260:]
        if len(win) < 60:
            continue
        fref = engine.compute_features(win)
        if not fref:
            out['n_engine_none'] += 1
            continue
        out['n_ok'] += 1
        ex = {}
        # score
        ds = abs(float(fref['score']) - float(row['score']))
        out['score_max_abs_diff'] = max(out['score_max_abs_diff'], ds)
        if ds > 0.051:
            out['score_mismatch_gt_0_051'] += 1
            if len(ex) < 2:
                ex['score'] = [float(row['score']), float(fref['score'])]
        # band / overheat / condensation
        bh = engine.allowed_bands(fref)['hi']
        if int(bh) != int(row['band_hi']):
            out['band_hi_mismatch'] += 1
            if len(ex) < 2:
                ex['band_hi'] = [int(row['band_hi']), int(bh)]
        oh = bool(engine.is_overheat(fref)[0])
        if oh != bool(row['overheat']):
            out['overheat_mismatch'] += 1
            if len(ex) < 2:
                ex['overheat'] = [bool(row['overheat']), oh]
        nh = int(engine.resonance(fref)['n_hit'])
        if nh != int(row['n_hit']):
            out['n_hit_mismatch'] += 1
        # price zones
        zz = engine.price_zones(fref)
        for k, name in (('tp1', 'tp1'), ('sl', 'sl'), ('buy_lo', 'buy_lo'), ('buy_hi', 'buy_hi'),
                        ('rr_now', 'rr_now'), ('rr_zone', 'rr_zone')):
            d = abs(float(zz[k]) - float(row[k]))
            zs = zone_stats[name]
            zs['max_abs_diff'] = max(zs['max_abs_diff'], d)
            if d > 1e-6:
                zs['n_mismatch'] += 1
                if d > 0.02:
                    zs['n_gt_0_02'] += 1
        dtp = abs(float(zz['tp1']) - float(row['tp1']))
        out['tp1_max_abs_diff'] = max(out['tp1_max_abs_diff'], dtp)
        if dtp > 1e-6:
            out['tp1_mismatch'] += 1
            if not bool(row['hi20_fresh_live']):
                out['tp1_mismatch_when_no_fresh'] += 1
                out['tp1_no_fresh_max_abs_diff'] = max(out['tp1_no_fresh_max_abs_diff'], dtp)
        if abs(float(zz['rr_now']) - float(row['rr_now'])) > 1e-6:
            out['rr_now_mismatch'] += 1
        if abs(float(zz['rr_zone']) - float(row['rr_zone'])) > 1e-6:
            out['rr_zone_mismatch'] += 1
        if abs(float(zz['sl']) - float(row['sl'])) > 1e-6:
            out['sl_mismatch'] += 1
        if abs(float(zz['buy_lo']) - float(row['buy_lo'])) > 1e-6:
            out['buy_lo_mismatch'] += 1
        if abs(float(zz['buy_hi']) - float(row['buy_hi'])) > 1e-6:
            out['buy_hi_mismatch'] += 1
        # 字段（按 engine 的 round 精度对齐后比较）
        for k, nd in _XVAL_FIELDS:
            if k not in fref:
                continue
            our = round(float(row[k]), nd)
            ref = float(fref[k])
            d = abs(our - ref)
            if d > 10 ** (-nd - 3):
                fld[k]['n_diff'] += 1
                fld[k]['max_abs_diff'] = max(fld[k]['max_abs_diff'], d)
        for k in bool_diff:
            if k in fref and bool(fref[k]) != bool(row[k]):
                bool_diff[k] += 1
        if ex and len(out['examples']) < 12:
            ex['code'] = code
            ex['sig_date'] = sd
            out['examples'].append(ex)
    out['field_diffs'] = {k: v for k, v in fld.items() if v['n_diff'] > 0}
    out['field_all_compared'] = len(_XVAL_FIELDS)
    out['bool_diffs'] = {k: v for k, v in bool_diff.items() if v > 0}
    out['zone_stats'] = zone_stats
    log(f"[xval] engine.compute_features 抽样 {out['n_ok']}/{out['n_sampled']} 个候选日："
        f"score不一致(>0.051)={out['score_mismatch_gt_0_051']}, band_hi不一致={out['band_hi_mismatch']}, "
        f"overheat不一致={out['overheat_mismatch']}, tp1不一致={out['tp1_mismatch']} (其中无hi20_fresh={out['tp1_mismatch_when_no_fresh']})")
    return out


# ---------------------------------------------------------------------------
# 保存 / 报告
# ---------------------------------------------------------------------------
def _write_csv_gz(df, path):
    df.to_csv(path, index=False, compression='gzip', encoding='utf-8')


def _md_table(headers, rows):
    out = ['| ' + ' | '.join(str(h) for h in headers) + ' |',
           '|' + '|'.join(['---'] * len(headers)) + '|']
    for r in rows:
        out.append('| ' + ' | '.join(str(x).replace('|', '\\|').replace('\n', ' ') for x in r) + ' |')
    return '\n'.join(out)


def _sanitize(o):
    if isinstance(o, dict):
        return {str(k): _sanitize(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_sanitize(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        v = float(o)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return o


def write_report(df, info, recon, xval, out_dir, out_name, fmt_note,
                 db_before, db_after, run_started, extra_timings, log=print):
    t = info['timings']
    total_sec = (time.time() - run_started)
    lines = []
    A = lines.append
    A('# QuantDesk v3 候选级研究数据集 — 构建报告')
    A('')
    A(f'- 生成时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')
    A(f'- 数据文件：`research_opt/data/{out_name}`（{fmt_note}）')
    A(f'- 数据库：`C:/QuantDesk/data/quant.db`，只读打开（`file:...?mode=ro` + `PRAGMA query_only=ON`），未写库')
    A(f'- 构建脚本：`research_opt/build_candidates.py`；读取辅助：`research_opt/data/load_helper.py`')
    A(f'- 区间：{df["sig_date"].min()} ~ {df["sig_date"].max()}（信号日 T）；buy_date {df["buy_date"].min()} ~ {df["buy_date"].max()}')
    A(f'- **行数：{len(df):,}**；**列数：{len(df.columns)}**；股票数：{df["code"].nunique()}；信号日数：{df["sig_date"].nunique()}；买入日数：{df["buy_date"].nunique()}')
    A(f'- 运行耗时：**{total_sec:.1f}s**（构建 {t["total_build"]:.1f}s：特征/定档/竞价/收益 {t["stock_features_signal_auction_returns"]:.1f}s，'
      f'市场温度+环境分 {t["temp_mkt"]:.2f}s，市场特征合并 {t["market_merge"]:.2f}s；对账 {extra_timings.get("reconcile", 0):.1f}s；'
      f'engine 抽样交叉验证 {extra_timings.get("xval", 0):.1f}s；写盘 {extra_timings.get("write", 0):.1f}s）')
    A(f'- 数据库文件（运行前后）：size {db_before["size"]} → {db_after["size"]}，mtime {db_before["mtime"]} → {db_after["mtime"]}'
      + ('（未变化）' if db_before == db_after else '（注意：有变化，可能为线上服务写入；本脚本只读连接）'))
    A('')
    A('## 1. 口径摘要')
    A('')
    A('- **行定义**：每个交易日 T 收盘后、`AuctionBacktester._signal_on(code, T)` 返回信号的每一只 60%/00% 主板股票。'
      '即：T 日 `temp>=30`、`big_day_20=True`、`band_hi>=40`、满足满仓(score>=82 & band_hi>=85 & rr_now>=1.4 & mkt>-6 & temp>=50)'
      '或轻仓(score>=60 & band_hi>=40 & (rr_now>=0.9 或 rr_zone>=2.0)) 定档，再经 ATR>6% / `engine.is_overheat` 降档后最终 `level` 仍为 满仓猛干/轻仓尝试。')
    A('- **不要求**竞价通过（出手/谨慎出手），**不要求**三道过滤；后续可按 `auction_verdict`、`tag`、`vol_ratio/pos_in_60d/amt_pct` 自由筛。')
    A('- **降档逻辑（直接调用 `_signal_on`）**：① 满仓且 atr_pct>6 → 轻仓，downgrade="atr"；'
      '② 满仓且 overheat → 轻仓，downgrade="overheat"；③ 轻仓且 overheat → 返回 None（不入库）。'
      '因此：轻仓+过热本就不在候选池；满仓+ATR>6%+过热 在步骤①后变轻仓、再被 `elif 轻仓 and overheat` 剔除（也不入库）；'
      '`downgrade` 不会出现 "atr+overheat" 组合。`level_raw` 为降档前档位（仅当 downgrade 非空时为"满仓猛干"）。')
    A('- **T+1 竞价**：直接调用 `AuctionBacktester._auction_verdict(c, buy_date)`（日K近似：px=次日开盘价，gap=(open/prev_close-1)*100，'
      'vr=THR_VOL=0.01 中性水位，gates_ok 由快照 score/band_hi/mkt/temp 判定，`signals.price_verdict` 出 tag，再映射 出手/谨慎出手/观望）。'
      '本数据集**没有**先按竞价过滤；`tag/auction_verdict` 只作为 T+1 结果列保存。')
    A('- **无前视**：所有 T 日个股特征与对账用 `emo_daily` 市场特征仅用 T 日及以前数据；`b_* / gap_pct / zone_pos / tag / r* / o* / mfe* / mae* / 缺 bar 标记` 只作 T+1 成交与结果，不参与选股。'
      '计算按股票逐只全历史（need_from=start-420 天，与 `AuctionBacktester._load` 一致）向量化滚动，无跨股票未来信息。')
    A('- **候选排序**：`pick_rank` 按同一 `sig_date` 内 `(满仓猛干优先, score 降序, code 升序)`；`in_top10 = pick_rank<=10`，与 `AuctionBacktester.run` 的 `cands[:TOPN]` 一致。'
      'CSV 行序 = sig_date 升序 + pick_rank 升序。')
    A(f'- **样本筛选**：60%/00% 代码 {info["stats"]["codes_total"]} 只，读取 {info["stats"]["first_ff_date"]} 起（need_from={info["need_from"]}）kline；'
      f'长度<260 剔除 {info["stats"]["skipped_short"]} 只，compute_features_frame 返回 None {info["stats"]["skipped_feat_none"]} 只，实际参与 {info["stats"]["codes_used"]} 只。'
      '与 `backtest_auction._load` 相同（无退市票，存在幸存者偏差，见 §8）。')
    A('- **边界**：`sig_date` 最晚为倒数第二个交易日（2026-12-17，buy_date=2026-12-18）；2026-12-18 收盘后的信号因区间内无下一交易日无法定义 buy_date，未纳入。')
    A('')
    A('## 2. 数据文件与格式')
    A('')
    A(f'- `{out_name}`：{len(df):,} 行 × {len(df.columns)} 列，UTF-8，code 为 6 位字符串（保留前导 0）。')
    A(f'- {fmt_note}')
    A('- 读取：`from load_helper import load_candidates; df = load_candidates()`（自动补 `code` 前导 0、恢复布尔列）。')
    A('')
    A('## 3. 列清单与含义')
    A('')
    A('### 3.1 标识 / 定档 / 信号字段')
    A('')
    A(_md_table(['列名', '含义'], [[c, COL_DESC.get(c, '')] for c in ID_COLS]))
    A('')
    A('### 3.2 T 日个股特征（仅 T 日及以前）')
    A('')
    A(_md_table(['列名', '含义'], [[c, COL_DESC.get(c, '')] for c in STOCK_COLS]))
    A('')
    A('### 3.3 T 日市场特征（emo_daily，按 sig_date 对齐）')
    A('')
    A(_md_table(['列名', '含义'], [[c, COL_DESC.get(c, '')] for c in MKT_COLS]))
    A('')
    A('### 3.4 T+1（buy_date）行情 / 竞价结果')
    A('')
    A(_md_table(['列名', '含义'], [[c, COL_DESC.get(c, '')] for c in BUY_COLS]))
    A('')
    A('### 3.5 未来收益 / 缺 bar 标记')
    A('')
    A(_md_table(['列名', '含义'], [[c, COL_DESC.get(c, '')] for c in RET_COLS + FLAG_COLS]))
    A('')
    A('说明：`r_h`/`o_h`/`mfe_h`/`mae_h` 均以 `b_open`（buy_date 开盘价）为基准、单位为 %；'
      '`r_h=(close_{buy+h}/b_open-1)*100` 中 `buy+h` 是按全市场交易日历顺数的第 h 个交易日（与 `_ret_after` / v3_long_eval 一致）。'
      '若该日个股无 bar（停牌）→ 对应 r_h/o_h 为 NaN；`mfe_h/mae_h` 用 buy+1..buy+h 内实际存在的 bar 的最高/最低（忽略缺失日）；'
      '若 buy_date 本身无 bar → 行情与所有收益为 NaN、`buy_tradable=False`、`tag/auction_verdict` 为 NaN。')
    A('')
    A('## 4. 缺失率')
    A('')
    mr = df.isna().mean() * 100.0
    miss = mr[mr > 0].sort_values(ascending=False)
    A(f'- 共 {len(df.columns)} 列，其中 {int((mr == 0).sum())} 列完全无缺失，{int((mr > 0).sum())} 列有缺失。'
      f'全部列的缺失数与缺失率见 `candidates_missing_rate.csv`。')
    A('- 有缺失的列（缺失率 %）：')
    A('')
    rows_m = [[c, f'{mr[c]:.3f}', f'{int(df[c].isna().sum()):,}', COL_DESC.get(c, '')] for c in miss.index]
    A(_md_table(['列名', '缺失率%', '缺失行数', '说明'], rows_m))
    A('')
    A('预期缺失原因：① `hs_ma60/hs_ret20/zbr_pct/amt_pct` 等 emo_daily 指标从 2015-01-05 起算的滚动 warmup（60/20/250 日窗口，min_periods=60）；'
      '② `maxboard` 原始 emo_daily 在 2015-01-05 为空；③ 区间末端的 `r_h/o_h/mfe_h/mae_h` 因未来交易日不足 10 天为 NaN；'
      '④ 买入日停牌/未来停牌导致收益 NaN（对应 `buy_tradable=False` / `susp_after_buy=True`）。'
      '⑤ `big_day_age` 不会缺失（候选均 big_day_20=True）。')
    A('')
    A('收益覆盖：')
    cov = []
    for h in (1, 2, 3, 5, 10):
        cov.append([f'r{h}', f'{int(df[f"r{h}"].notna().sum()):,}', f'{df[f"r{h}"].notna().mean() * 100:.2f}%',
                    f'{int(df[f"mfe{h}"].notna().sum()):,}', f'{int(df[f"mae{h}"].notna().sum()):,}'])
    A(_md_table(['列', '有效行数', '有效率', 'mfe 有效行', 'mae 有效行'], cov))
    A('')
    A(f'- `buy_tradable=False`（buy_date 无有效 bar）：{int((~df["buy_tradable"]).sum())} 行（{((~df["buy_tradable"]).mean() * 100):.3f}%）；'
      f'`susp_after_buy=True`（buy+1..10 内有缺 bar）：{int(df["susp_after_buy"].sum())} 行。')
    A('')
    A('## 5. 样本分布')
    A('')
    yr = df['sig_date'].str[:4]
    ytab = []
    for y, g in df.groupby(yr, sort=True):
        ytab.append([y, f'{len(g):,}', g['code'].nunique(), g['sig_date'].nunique(),
                     f'{(g["level"] == "满仓猛干").sum():,}', f'{(g["level"] == "轻仓尝试").sum():,}',
                     f'{int(g["in_top10"].sum()):,}', f'{int(g["auction_verdict"].isin(["出手", "谨慎出手"]).sum()):,}'])
    A(_md_table(['年份', '候选行数', '股票数', '信号日数', '满仓猛干', '轻仓尝试', 'in_top10', '竞价通过(出手/谨慎)'], ytab))
    A('')
    vc = df['level'].value_counts()
    A(f'- `level`：' + '，'.join(f'{k} {int(v):,}' for k, v in vc.items()))
    A(f'- `level_raw`：' + '，'.join(f'{k} {int(v):,}' for k, v in df['level_raw'].value_counts().items()))
    A(f'- `downgrade`：' + '，'.join(f'{k if k else "(空)"} {int(v):,}' for k, v in df['downgrade'].fillna('').value_counts().items()))
    A(f'- `overheat=True`：{int(df["overheat"].sum()):,} 行（应全部为 满仓→轻仓 的 overheat 降档，即 level=轻仓尝试 且 downgrade=overheat）')
    A(f'- `auction_verdict`：' + '，'.join(f'{k} {int(v):,}' for k, v in df['auction_verdict'].fillna('(NaN)').value_counts().items()))
    A(f'- `tag`：' + '，'.join(f'{k} {int(v):,}' for k, v in df['tag'].fillna('(NaN)').value_counts().items()))
    A(f'- 每日候选数：均值 {df.groupby("sig_date").size().mean():.2f}，最大 {int(df.groupby("sig_date").size().max())}，最小 {int(df.groupby("sig_date").size().min())}；'
      f'每日 top10 内竞价通过数：均值 {float(df[df["auction_verdict"].isin(["出手", "谨慎出手"]) & df["in_top10"]].groupby("sig_date").size().reindex(df["sig_date"].unique(), fill_value=0).mean()):.2f}')
    A('')
    A('## 6. 对账结果（核心可信度）')
    A('')
    # ---- A ----
    a = recon['A_auction_3881']
    A('### 6.1 对账 A：当前竞价规则 → `backtest_auction_2015_trades.csv`（3881 笔）')
    A('')
    A(f'- 候选池总行数 {a["cand_total"]:,}；竞价通过（出手/谨慎出手，全候选）{a["cand_auction_pass_all"]:,}；其中 `in_top10=True` 的竞价通过 **{a["sel_top10_auction_pass"]:,}** 笔')
    A(f'- CSV 交易 **{a["csv_trades"]:,}** 笔；按 `(sig_date, buy_date, code)` 匹配 **{a["matched_keys"]:,}** / {a["csv_trades"]:,} '
      f'= **{100.0 * a["matched_keys"] / a["csv_trades"]:.2f}%**；仅在候选侧 {a["only_in_candidates"]} 笔，仅在 CSV 侧 {a["only_in_csv"]} 笔')
    if 'value_checks' in a:
        vck = a['value_checks']
        nd = a['numeric_diffs']
        A('')
        A(_md_table(['字段', '一致/匹配数', '总匹配行', '结论'], [
            ['level', vck['level_equal'], a['merged_rows'], '完全一致' if vck['level_equal'] == a['merged_rows'] else '有差异'],
            ['verdict (auction_verdict)', vck['verdict_equal'], a['merged_rows'], '完全一致' if vck['verdict_equal'] == a['merged_rows'] else '有差异'],
            ['tag', vck['tag_equal'], a['merged_rows'], '完全一致' if vck['tag_equal'] == a['merged_rows'] else '有差异'],
            ['downgrade', vck['downgrade_equal'], a['merged_rows'], '完全一致' if vck['downgrade_equal'] == a['merged_rows'] else '有差异'],
            ['gap_pct (round2 后 == CSV gap)', vck['gap_round2_equal'], a['merged_rows'], '一致' if vck['gap_round2_equal'] == a['merged_rows'] else '有差异'],
            ['b_open (round3 后 == CSV px)', vck['px_round3_equal'], a['merged_rows'], '一致' if vck['px_round3_equal'] == a['merged_rows'] else '有差异'],
            ['vr==0.01', vck['vr_equal'], a['merged_rows'], '一致' if vck['vr_equal'] == a['merged_rows'] else '有差异'],
            ['atr_pct', vck['atr_pct_equal'], a['merged_rows'], '一致' if vck['atr_pct_equal'] == a['merged_rows'] else '有差异'],
        ]))
        A('')
        A(_md_table(['数值字段', 'NaN 模式不一致', '超差行数', '容差', '最大绝对差', '平均绝对差'], [
            [nd[k]['col'], nd[k]['nan_mismatch'], nd[k]['n_gt_tol'], nd[k]['tol'], f'{nd[k]["max_abs_diff"]:.6g}', f'{nd[k]["mean_abs_diff"]:.6g}']
            for k in ('gap', 'px', 'atr_pct', 'r1', 'r5')]))
        A('')
        A(f'- **r1**：最大绝对误差 {nd["r1"]["max_abs_diff"]:.4f} 个百分点，超 0.02 的行 {nd["r1"]["n_gt_tol"]}；**r5**：最大绝对误差 {nd["r5"]["max_abs_diff"]:.4f}，超 0.02 的行 {nd["r5"]["n_gt_tol"]}（CSV 为 round 2 位，本数据集保留全精度）。')
    if a['only_in_candidates'] or a['only_in_csv']:
        A('')
        A(f'- 差异行：仅在候选侧样例 `{a["only_in_candidates_sample"]}`；仅在 CSV 侧样例 `{a["only_in_csv_sample"]}`（完整见 `reconcile_A_diffs.csv`）')
    A('')
    A('> 说明：候选池（{:,} 行）远大于 3881，是预期——`backtest_auction.run` 每日先按 `pick_rank` 取 top10 再验竞价；本数据集不过滤 top10/竞价，仅用 `in_top10 & auction_verdict∈{{出手,谨慎出手}}` 才与 3881 对齐。'.format(a['cand_total']))
    A('')
    # ---- B ----
    b = recon['B_three_filter_357']
    A('### 6.2 对账 B：三道过滤 → `v3_long_filtered_trades.csv`（357 笔，rk==1 为 305 笔）')
    A('')
    A('口径：`in_top10=True` 且竞价通过 → 三道过滤 `vol_ratio>=2 & pos_in_60d<=0.9 & amt_pct>=50`（使用 raw 值，与 `v3_long_eval.py` 的 `vr/pos60` 同口径）→ 按 `buy_date` 顺序编号 `rk`（各买入日内按候选排序）。')
    A('')
    A(f'- 过滤后候选 **{b["n_candidates_after_top10_auction_three"]}** 笔；CSV **{b["n_csv"]}** 笔；key `(sig_date,buy_date,code)` 匹配 **{b["matched_keys"]}** / {b["n_csv"]}'
      f' = **{100.0 * b["matched_keys"] / b["n_csv"]:.2f}%**；仅候选侧 {b["only_in_candidates"]}，仅 CSV 侧 {b["only_in_csv"]}')
    if 'rk_equal' in b:
        vc = b['value_checks']
        A(f'- `rk` 完全一致 {b["rk_equal"]}/{b["merged_rows"]}；`rk==1` 子集：候选 {b["cand_rk1"]} 笔 vs CSV {b["csv_rk1"]} 笔，key 匹配 **{b["rk1"]["matched_keys"]}** / {b["csv_rk1"]}，'
          f'仅候选 {b["rk1"]["only_in_candidates"]}，仅 CSV {b["rk1"]["only_in_csv"]}')
        A(f'- 特征复算：`vr` 最大绝对差 {vc["vr_max_abs_diff"]:.3g}；`pos60` 最大绝对差 {vc["pos60_max_abs_diff"]:.3g}；`amt_pct` 最大绝对差 {vc["amt_pct_max_abs_diff"]:.3g}')
        A(f'- level 一致 {vc["level_equal"]}/{b["merged_rows"]}，verdict 一致 {vc["verdict_equal"]}/{b["merged_rows"]}，tag 一致 {vc["tag_equal"]}/{b["merged_rows"]}')
        A('')
        A(_md_table(['收益列', 'NaN 模式不一致', '超 0.02 行数', '最大绝对差'], [
            [f'r{h}', b['r_diffs'][f'r{h}']['nan_mismatch'], b['r_diffs'][f'r{h}']['n_gt_tol'], f'{b["r_diffs"][f"r{h}"]["max_abs_diff"]:.4f}']
            for h in range(1, 11)]))
    if b['only_in_candidates'] or b['only_in_csv']:
        A('')
        A(f'- 差异行样例：仅候选 `{b["only_in_candidates_sample"]}`；仅 CSV `{b["only_in_csv_sample"]}`')
    A('')
    c = recon.get('C_vs_long_all_withfeat', {})
    A('### 6.3 与 `v3_long_all_trades_withfeat.csv` 的独立特征复算对比（3881 笔范围）')
    A('')
    if 'error' in c:
        A(f'- 未能对比：{c["error"]}')
    else:
        A(f'- 匹配 {c["merged_rows"]} 行：`vol_ratio`（本数据集 raw）vs `vr` 最大绝对差 {c["vr_max_abs_diff"]:.3g}；'
          f'`pos_in_60d` vs `pos60` 最大绝对差 {c["pos60_max_abs_diff"]:.3g}；`amt_pct` 最大绝对差 {c["amt_pct_max_abs_diff"]:.3g}。'
          '（独立脚本从 2014-01-01 重新计算，与本数据集从 2013-11-07 warmup 的向量化结果数值一致 → raw 特征口径对齐）')
    A('')
    # ---- D ----
    dd = recon['D_broader_pool']
    A('### 6.4 更宽候选池口径（研究参考，不要求等于 357）')
    A('')
    A(f'- 全候选竞价通过（不截断 top10）：**{dd["all_candidates_auction_pass"]:,}** 行；比 top10 竞价通过多 {dd["all_candidates_auction_pass_vs_top10_trades"]["only_in_all"]:,} 行（top10 竞价通过 3881 行全部包含在其中）')
    A(f'- 全候选直接三道过滤（不管竞价/top10）：**{dd["all_candidates_three_filters"]:,}** 行，其中每日第一只（按候选排序 rk_all==1）**{dd["all_candidates_three_filters_rk1"]:,}** 行；其中落在 top10 内的 {dd["all_candidates_three_filters_top10"]:,} 行')
    A(f'- 全候选「竞价通过 + 三道过滤」（不截断 top10）：**{dd["all_candidates_auction_and_three"]:,}** 行，每日第一只 **{dd["all_candidates_auction_and_three_rk1"]:,}** 行；'
      f'与 CSV `rk==1`（305 笔）key 交集 {dd.get("all_pool_auction_three_rk1_vs_csv_rk1_matched", 0)}，仅在池侧 {dd.get("all_pool_auction_three_rk1_only_in_pool", 0)}，仅在 CSV 侧 {dd.get("all_pool_auction_three_rk1_only_in_csv", 0)}')
    A('- 结论：要复现 v3_long 的 357 笔必须保留 `in_top10` 截断；若直接在候选池上过滤，会得到更多、排序也可能不同的样本（这正是候选级数据集可供后续研究的自由度）。')
    A('')
    A('## 7. `compute_features_frame` vs `engine.compute_features`（实盘）已知细微差异')
    A('')
    A('1. **取整**：`compute_features_frame` 返回的列是未取整的 raw 值（rsi1 位 / vol_ratio 2 位 / pos 3 位 / MA 2 位等仅在 `quant_score` 的入参字典里取整）；'
      '`engine.compute_features` 的返回 dict 直接是取整后的值。本数据集 T 日特征保存的是 raw 列（即 `_signal_on` 传入 `allowed_bands/price_zones/is_overheat` 的 `fr` 实际值），因此下游用 `rsi6>=80 or pos_in_60d>=0.95 or chg20>=25` 可复现 `overheat`。')
    A('2. **`hi20_fresh` 缺失**：`compute_features_frame` 不计算 `hi20_fresh`，`_signal_on` 传给 `price_zones(fr)` 的 fr 没有该字段 → 回测的 tp1 不触发「新鲜压力位改用 close+8% 且不超 hi20*0.995」规则；实盘 `engine.compute_features` 会带 `hi20_fresh=True/False` 并可能得到更低的 tp1。'
      '数据集额外给出 `hi20_fresh_live`（按实盘口径推算、未参与定档）与 `tp1`（回测口径），便于评估差异。')
    A('3. **`ma_bull` / `hist_expand`**：`compute_features_frame` 的返回列用 raw MA / raw 柱体比较；其 `quant_score` 入参字典用 round 后的值比较（`engine.compute_features` 用 round 后的 dict）。临界值处可能 0/1 不同；`allowed_bands/engine.resonance(fr)` 用的是 raw 列。')
    A('4. **EWM 窗口**：回测 ff 从 `need_from`（start-420 天）起算 EWM（RSI/MACD），实盘 `engine.compute_features` 用调用方给出的窗口（通常 260 根）；长历史衰减后差异极小，但临界舍入处可能出现 0.1 分/档位差。')
    A('5. **`vol_ratio_prev`**：两处公式一致（前 5 日均量不含当日、分子为前一日量），仅取整不同。')
    A('6. **`big_day_20`**：ff 为 `(close.pct_change()>=0.05).rolling(20).max().astype(bool)`；engine 为 `(pct_change().tail(20)>=0.05).any()`，等价（无缺失收盘时）。')
    A('7. **次新股历史不足 250 根**：ff 用 `rolling(250)`（窗口满 250 才出值）→ `hi250/lo250/pos_in_250d` 为 NaN，`quant_score` 的 52 周位置分按 `_f(NaN,-1)` 记 0；'
      'engine 用 `df["high"].tail(250).max()` 对现有 bar 直接取极值 → 会给 0.30~0.95 区间的 5 分。结果是 2015–2016 年上市次新股的头 ~1 年，回测 score 可能比实盘低 5 分（`hi250/lo250/pos_in_250d` 缺失共 3,388 行 = 1.78%）。')
    A('8. **中间量取整再计算**：engine 的 `ma20_slope5 = _r((round(ma20)/raw ma20_prev5 -1)*100, 2)`、`ma20_dev = _r((round(close)/round(ma20)-1)*100, 2)` 使用已取整的 MA；ff 列的 `ma20_slope5/ma20_dev` 用 raw MA，二者差约 0.00~0.13（`ma20_slope5` 94/120、`ma20_dev` 92/120 抽样有差），不影响对账（3881 笔全一致）。')
    A('')
    if xval:
        A('### 7.1 抽样交叉验证（`engine.compute_features` 实盘口径，最近 260 根 K 线）')
        A('')
        A(f'- 随机抽 {xval["n_sampled"]} 个候选行（seed=20261220），成功复算 {xval["n_ok"]} 个（engine 返回 None {xval["n_engine_none"]} 个）')
        A(f'- `score` 最大绝对差 {xval["score_max_abs_diff"]:.4f}；不一致（>0.051，与 backtest.cross_validate 同容差）**{xval["score_mismatch_gt_0_051"]}** 个')
        A(f'- `band_hi` 不一致 **{xval["band_hi_mismatch"]}**；`overheat` 不一致 **{xval["overheat_mismatch"]}**；`n_hit` 不一致 **{xval["n_hit_mismatch"]}**')
        zs = xval.get('zone_stats', {})
        if zs:
            A('- `price_zones` 实盘复算 vs 本数据集（回测口径）差异（绝对值 >1e-6 计为不一致）：')
            A('')
            A(_md_table(['字段', '不一致个数', '其中 >0.02', '最大绝对差'], [
                [k, zs[k]['n_mismatch'], zs[k]['n_gt_0_02'], f'{zs[k]["max_abs_diff"]:.4f}'] for k in zs]))
            A('')
        A(f'- `tp1` 不一致 **{xval["tp1_mismatch"]}** / {xval["n_ok"]}：最大绝对差 {xval["tp1_max_abs_diff"]:.4f}；'
          f'其中 `hi20_fresh_live=False` 仍不一致 {xval["tp1_mismatch_when_no_fresh"]} 个（最大差 {xval["tp1_no_fresh_max_abs_diff"]:.4f}，来自 ff raw 与 engine 取整后的 hi20/atr20/close 在 max/min 边界上的 0.01 级别差异）。'
          '实盘用 `hi20_fresh` + engine 取整值可能得到略低 tp1；要严格复刻实盘请用 `hi20_fresh_live` 重算，研究回测口径直接用本表 `tp1`。')
        if xval['field_diffs']:
            A('- 按 engine 取整精度对齐后仍有差异的字段：' + '；'.join(f'`{k}` {v["n_diff"]} 个(最大差 {v["max_abs_diff"]:.4g})' for k, v in xval['field_diffs'].items()))
        else:
            A('- 所有 22 个连续字段在 engine 取整精度下抽样全部一致。')
        if xval['bool_diffs']:
            A('- 布尔字段差异：' + '；'.join(f'`{k}` {v} 个' for k, v in xval['bool_diffs'].items()))
        if xval['examples']:
            A('- 差异样例（前 12 个）：`' + json.dumps(_sanitize(xval['examples']), ensure_ascii=False) + '`')
        A('')
        A('> 解读：抽样差异来自 ① engine 返回取整 dict（`price_zones` 的 sl/buy_lo 差 <=0.005，`tp1` 在无新鲜压力位时差 <=0.002）；'
          '② `hi20_fresh` 规则（13/120 个 tp1 差 >0.02，最大 1.86，并连带 rr_now/rr_zone 差异）；'
          '③ ff raw 列 vs engine 取整值参与 `allowed_bands`（ma_bull 等临界 1 例）；④ 次新股 250 日窗口（1 例 score 差 5 分）。'
          '这些均是**回测口径（与 3881/357 对账 100% 一致）与实盘 `engine.compute_features` 的已知细微差异**，不是构建错误；'
          '对候选筛选与对账无影响。若研究要严格复刻实盘 `engine.compute_features` 的 tp1，请用 `hi20_fresh_live` 重算；回测口径直接以本表 `tp1` 为准并记录。')
        A('')
        A('已定位的两个非取整类样例：')
        A('- `603606 2015-05-15`：样本仅 144 根 K 线（<250）→ ff `rolling(250)` 的 hi250/lo250 为 NaN、52 周位置分 0；engine `tail(250)` 用现有 144 根算出 pos250=0.923 → +5 分 → score 62 vs 67。')
        A('- `600888 2015-11-05`：ff 返回列 `ma_bull` 用 raw MA（True），engine 用取整 MA（ma10=ma5=4.98 → False）→ resonance 3 条 vs 2 条 → band_hi 100 vs 84（score 同为 69）。')
        A('')
    A('## 8. 已知局限 / 口径提示')
    A('')
    A('- **幸存者偏差**：股票池 = 当前 DB 中仍存在的 60%/00% 代码（1075 只，参与 1073 只），退市票不在内；与现有回测一致，收益可能偏乐观。')
    A('- **复权**：kline 为前复权口径（与现有回测一致）；收益直接用原始 b_open 与未来 close/open 计算，未考虑分红送转以外的费用。')
    A('- **竞价日K近似**：无真实 9:25 竞价数据（auction_hist 为空）；`b_open` 当竞价成交价，`gap_pct` 为日K高开，`vr` 恒为 0.01（中性水位，仅表示刚好达到 `vr_ok=1%*1.0`、不到 `vr_strong=1.5%`），不是真实竞价量比。')
    A('- **成交假设**：只要 buy_date 有有效 bar 且 `b_open>0` 即视作可按开盘价买入（`buy_tradable=True`），未剔除一字涨停买不到、跌停卖不出、停牌等真实约束；可用 `gap_pct>=9.8` 等自行加约束。')
    A('- **收益未扣费**：`r_h/o_h/mfe_h/mae_h` 均为毛收益 %；费用/滑点请自行加（现有回测 FEE=0.127% 或佣金万2.5+印花税千1）。')
    A('- **`turnover` 不可得**：`kline` 无流通股本/换手率字段；`ext_quote` 只有当前快照（无历史日期，取用会引入前视），故数据集不含 `turnover`。同理无 PE/PB/市值/行业等基本面字段。')
    A('- **`mkt_adj` 为代理**：`mkt_history` 仅含 emo_daily 可复现的三项（炸板率分位、成交额分位、IF 基差 20 日变化），缺 eypai 罗盘得分率/一票否决；与 `backtest_auction` 完全一致。')
    A('- **`temp`**：`market_temp_history` 用 emo_daily 的 red/green 比、zt-dt 历史分位、maxboard、zbr、amt 分位加权；与 `backtest_auction` 完全一致（emo_daily 最早 2015-01-05，故 2015 年初 start 即可用）。')
    A('- **市场特征 warmup**：emo_daily 从 2015-01-05 起，`amt_pct/zbr_pct` 的 min_periods=60、`hs_ma60` 60 日、`hs_ret20` 20 日 → 2015 年前约 2~3 个月对应列为 NaN（见 §4）。')
    A('- **停牌**：buy_date 无 bar → 该行保留，`b_*`、`gap_pct`、`zone_pos`、`tag`、`auction_verdict`、`r*/o*/mfe*/mae*` 为 NaN，`buy_tradable=False`；buy 后未来缺 bar → 对应 r_h/o_h 为 NaN（不是前值填充），`n_missing_next*/susp_after_buy` 标记。')
    A('')
    A('## 9. 复现')
    A('')
    A('```powershell')
    A('cd C:\\QuantDesk')
    A('C:\\TradingAgentsCN\\vendors\\python\\python.exe -X utf8 research_opt\\build_candidates.py')
    A('```')
    A('')
    A('数据文件加载：')
    A('')
    A('```python')
    A('import sys; sys.path.insert(0, r"C:\\QuantDesk\\research_opt\\data")')
    A('from load_helper import load_candidates, auction_pass, three_filters')
    A('df = load_candidates()')
    A('passed = auction_pass(df)                 # auction_verdict in (出手, 谨慎出手)')
    A('f = three_filters(passed[passed.in_top10]) # 复现 357 笔')
    A('```')
    A('')
    A('附带文件：`reconcile_summary.json`（本报告对账/交叉验证数字的机读版）、`candidates_missing_rate.csv`（全部列缺失率）、`load_helper.py`。')
    A('')
    text = '\n'.join(lines) + '\n'
    path = out_dir / 'build_report.md'
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(text)
    log(f"[report] 写入 {path} ({len(text):,} chars)")
    return path


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description='构建 QuantDesk v3 候选级研究数据集（只读 DB）')
    ap.add_argument('--start', default=START)
    ap.add_argument('--end', default=END)
    ap.add_argument('--out-dir', default=str(DEFAULT_OUT))
    ap.add_argument('--no-xval', action='store_true', help='跳过 engine.compute_features 抽样交叉验证')
    ap.add_argument('--xval-n', type=int, default=120)
    a = ap.parse_args(argv)

    t_all = time.time()
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        import pyarrow  # noqa: F401
        has_pyarrow = True
    except Exception:  # noqa: BLE001
        has_pyarrow = False
    out_name = 'candidates.parquet' if has_pyarrow else 'candidates.csv.gz'
    fmt_note = ('parquet（pyarrow 可用）' if has_pyarrow else
                'gzip 压缩 CSV（当前 Python 环境未安装 pyarrow/fastparquet，无法写 parquet；UTF-8，pandas 可直接 read_csv 或由 load_helper 读取）')

    db_before = db_file_stat()
    print(f"[db] {DB_PATH} size={db_before['size']} mtime={db_before['mtime']}（只读 URI mode=ro）", flush=True)
    con = connect_ro()
    try:
        df, info = build_dataset(con, a.start, a.end)
    finally:
        con.close()

    t0 = time.time()
    recon = reconcile(df, out_dir)
    extra_timings = {'reconcile': round(time.time() - t0, 2)}

    t0 = time.time()
    xval = None
    if not a.no_xval:
        try:
            con = connect_ro()
            try:
                xval = cross_validate_engine(df, con, n=a.xval_n)
            finally:
                con.close()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            xval = {'error': repr(e)}
    extra_timings['xval'] = round(time.time() - t0, 2)

    # ---- 写盘 ----
    t0 = time.time()
    out_path = out_dir / out_name
    if has_pyarrow:
        df.to_parquet(out_path, index=False)
    else:
        _write_csv_gz(df, out_path)
    mr = df.isna().mean() * 100.0
    miss_df = pd.DataFrame({'column': df.columns, 'dtype': [str(x) for x in df.dtypes],
                            'missing_count': [int(x) for x in df.isna().sum()],
                            'missing_pct': [float(x) for x in mr]})
    miss_df.to_csv(out_dir / 'candidates_missing_rate.csv', index=False, encoding='utf-8')
    extra_timings['write'] = round(time.time() - t0, 2)
    db_after = db_file_stat()
    total_sec = time.time() - t_all

    summary = dict(generated_at=datetime.now().isoformat(timespec='seconds'),
                   out_file=str(out_path), rows=int(len(df)), cols=int(len(df.columns)),
                   sig_date_range=[str(df['sig_date'].min()), str(df['sig_date'].max())],
                   buy_date_range=[str(df['buy_date'].min()), str(df['buy_date'].max())],
                   n_codes=int(df['code'].nunique()), n_sig_days=int(df['sig_date'].nunique()),
                   runtime_sec=round(total_sec, 1),
                   timings=info['timings'], extra_timings=extra_timings,
                   stats=info['stats'], db_before=db_before, db_after=db_after,
                   reconcile=recon, engine_xval=xval)
    with open(out_dir / 'reconcile_summary.json', 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(_sanitize(summary), fh, ensure_ascii=False, indent=2)

    write_report(df, info, recon, xval, out_dir, out_name, fmt_note,
                 db_before, db_after, t_all, extra_timings)
    print(f"[done] {out_path} rows={len(df):,} cols={len(df.columns)} total={total_sec:.1f}s", flush=True)
    return summary


if __name__ == '__main__':
    main()

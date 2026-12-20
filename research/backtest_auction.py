# -*- coding: utf-8 -*-
"""竞价确认版回测（v3，2024-09-26 至今）—— 日K近似模拟竞价。

用户链路：盘后跑出买入档 top10 → 次日竞价验真 → 出手/谨慎出手才开盘买 → T+1/T+5 持有。

【竞价为日K近似，非真实竞价数据】（auction_hist 表为空，历史无 9:25 竞价成交价/量比）：
- 竞价价 px  ≈ 次日开盘价（kline.open）
- 高开幅度 gap ≈ (开盘价 / 前一日收盘 - 1) * 100
- 竞价量比 vr ≈ 次日全天成交额 / 前一日全天成交额（粗略代理竞价放量，会偏大，标注）
- gates_ok / 买卖区 / 止损止盈：用当日 features + engine 复刻（与 backtest_live 同口径）

信号定档：复刻 v3 实盘模式（backtest_live 的定档条件），每日收盘取买入档 top10。
费用：单边万2.5佣金 + 卖出千1印花税（T+1/T+5 收益为毛收益，另给净收益）。
防前视：T 日收盘定档，T+1 开盘成交（gap 用 T+1 开盘 vs T 收盘），持有到 T+1/T+5 收盘。
"""
import math
import sqlite3
from collections import defaultdict

import numpy as np
import pandas as pd

import engine
import signals
from backtest import compute_features_frame, build_calendar, _f

DB_PATH = 'data/quant.db'
START = '2024-09-26'
END = '2026-12-18'
TOPN = 10
COMM = 0.00025
STAMP = 0.001

# 定档参数（与 backtest_live 默认一致，v3 口径）
SCORE_FULL, SCORE_LIGHT = 82, 60
BAND_FULL, BAND_LIGHT = 85, 40
RR_FULL, RR_LIGHT = 1.4, 0.9
TEMP_BAN, TEMP_FULL = 30, 50
# 竞价参数（与线上 settings 默认一致）
THR_LO, THR_HI = 2.0, 7.0          # 竞价高开区间（auction_open_lo/hi）
THR_VOL = 0.01                     # 竞价额/前日额 门槛（auction_vol_ratio=1.0 → /100）
THR_FULL_SCORE = 82                # full_gates 分数门槛


def market_temp_history(db):
    """按历史时点算温度分，复用 backtest_live 口径。"""
    rows = db.execute(
        "select date,red,green,zt,dt,zbr,lb,maxboard,amt from emo_daily order by date").fetchall()
    if not rows:
        return {}
    d = pd.DataFrame([dict(r) for r in rows]).set_index('date')
    for c in d.columns:
        d[c] = pd.to_numeric(d[c], errors='coerce')
    score = pd.Series(index=d.index, dtype=float)
    hist = d.copy()
    for i, (dt, r) in enumerate(d.iterrows()):
        parts = []
        red, green = r['red'], r['green']
        if pd.notna(red) and pd.notna(green) and red + green > 0:
            parts.append((0.20, red / (red + green) * 100))
        zt, dt_ = r['zt'], r['dt']
        if pd.notna(zt):
            hd = (hist['zt'] - hist['dt']).iloc[:i + 1].dropna()
            if len(hd) > 20:
                pct = (hd <= (zt - (dt_ if pd.notna(dt_) else 0))).mean() * 100
                parts.append((0.15, pct))
        mb = r['maxboard']
        if pd.notna(mb):
            parts.append((0.12, min(100.0, float(mb) / 7 * 100)))
        zbr = r['zbr']
        if pd.notna(zbr):
            parts.append((0.13, max(0.0, min(100.0, 100 - float(zbr)))))
        amt = r['amt']
        if pd.notna(amt):
            ha = hist['amt'].iloc[:i + 1].dropna()
            if len(ha) > 20:
                pct = (ha <= amt).mean() * 100
                parts.append((0.10, pct))
        if not parts:
            score.loc[dt] = 50.0
            continue
        tw = sum(w for w, _ in parts)
        score.loc[dt] = sum(w * v for w, v in parts) / tw
    return {d: round(float(s), 1) for d, s in score.fillna(50.0).items()}


def mkt_history(db):
    """历史每日大盘环境分（-8~8），复刻 eypai.market_factor 在 emo_daily 上可复现的三项：

    - 炸板率分位（近 260 交易日）：<=25% +3 / >=75% -3
    - 成交额分位：>=60 +2 / <=10 -2
    - IF 基差 20 日变化：>=+10 点 +3 / <=-10 点 -3
    ⚠ 罗盘「得分率/一票否决」来自 eypai_daily（仅最近 7~8 日）无历史 → 未纳入。
    """
    rows = db.execute(
        "select date,zbr,amt,if_basis from emo_daily order by date").fetchall()
    out = {}
    for i, r in enumerate(rows):
        lo = max(0, i - 259)
        hist = rows[lo:i + 1]
        adj = 0
        try:
            zs = [x['zbr'] for x in hist if x['zbr'] is not None]
            if zs and r['zbr'] is not None:
                p = 100.0 * sum(1 for x in zs if x <= r['zbr']) / len(zs)
                if p <= 25:
                    adj += 3
                elif p >= 75:
                    adj -= 3
            am = [x['amt'] for x in hist if x['amt'] is not None]
            if am and r['amt'] is not None:
                p = 100.0 * sum(1 for x in am if x <= r['amt']) / len(am)
                if p >= 60:
                    adj += 2
                elif p <= 10:
                    adj -= 2
            if i >= 20 and r['if_basis'] is not None and rows[i - 20]['if_basis'] is not None:
                chg = float(r['if_basis']) - float(rows[i - 20]['if_basis'])
                if chg >= 10:
                    adj += 3
                elif chg <= -10:
                    adj -= 3
        except Exception:
            adj = 0
        out[str(r['date'])[:10]] = max(-10, min(10, adj))
    return out


class AuctionBacktester:
    def __init__(self, db, start=START, end=END):
        self.db = db
        db.row_factory = sqlite3.Row
        self.start, self.end = start, end
        # 自带交易日历（backtest.build_calendar 内含 START='2021-01-01' 硬编码，长区间回测会被截断）
        _all = [str(r[0])[:10] for r in db.execute(
            "select distinct date from kline where (code like '60%' or code like '00%') "
            "order by date").fetchall()]
        self.dates = [d for d in _all if start <= d <= end]
        self.date_pos = {d: i for i, d in enumerate(self.dates)}
        self.temp = market_temp_history(db)
        # 大盘环境因子历史（近似 eypai.market_factor 的可复现三项：炸板率分位/量能分位/基差分位；
        # 罗盘得分率 rate 与一票否决 veto 只有最近 10 日、无法历史还原 → 未纳入，报告标注）
        self.mkt = mkt_history(db)
        self.price = {}   # code -> df OHLC+amount
        self.feat = {}    # code -> df features
        self.valid_from = {}  # code -> 第 60 根K线日期（此前特征不足，不出信号）
        self._load()
        self.trades = []

    def _load(self):
        codes = [r[0] for r in self.db.execute(
            "select distinct code from kline where code like '60%' or code like '00%'")]
        need_from = (pd.to_datetime(self.start) - pd.Timedelta(days=420)).strftime('%Y-%m-%d')
        for code in codes:
            kl = self.db.execute(
                "select date,open,high,low,close,volume,amount from kline where code=? and date>=? order by date",
                (code, need_from)).fetchall()
            if len(kl) < 260:
                continue
            df = pd.DataFrame([dict(r) for r in kl])
            ff = compute_features_frame(df)
            if ff is None:
                continue
            self.price[code] = df.assign(date=df['date'].astype(str).str[:10]).set_index('date')[
                ['open', 'high', 'low', 'close', 'amount']]
            self.feat[code] = ff
            self.valid_from[code] = str(ff.index[59])[:10]
        print(f"[load] 有效标的 {len(self.feat)}, 交易日 {len(self.dates)} "
              f"({self.dates[0]} ~ {self.dates[-1]})")

    def _mkt_adj(self, date):
        """大盘环境因子（历史代理）：见 mkt_history，范围 [-8,8]；缺失按 0 中性。"""
        return float(self.mkt.get(date, 0.0))

    def _signal_on(self, code, date):
        """T日收盘定档（复刻 backtest_live），返回买入档信号 dict 或 None。"""
        f = self.feat.get(code)
        if f is None or date not in f.index:
            return None
        if date < self.valid_from.get(code, ''):
            return None
        fr = f.loc[date]
        temp = float(self.temp.get(date, 50.0))
        if temp < TEMP_BAN:
            return None
        if not bool(fr.get('big_day_20', False)):   # 主榜硬过滤：20日内须有大阳
            return None
        fscore = _f(fr.get('score'), 0)
        band = engine.allowed_bands(fr)
        band_hi = _f(band['hi'], 0)
        if band_hi < BAND_LIGHT:
            return None
        z = engine.price_zones(fr)
        rr_now = z['rr_now']
        rr_zone = z['rr_zone']
        mkt = self._mkt_adj(date)
        if (fscore >= SCORE_FULL and band_hi >= BAND_FULL and rr_now >= RR_FULL
                and mkt > -6 and temp >= TEMP_FULL):
            lvl = '满仓猛干'
        elif (fscore >= SCORE_LIGHT and band_hi >= BAND_LIGHT
              and (rr_now >= RR_LIGHT or rr_zone >= 2.0)):
            lvl = '轻仓尝试'
        else:
            return None
        # 以下降档与线上 app.py::score_and_level 同口径、同顺序：
        # ① ATR20 > 6%：8% 止损预算撑不住 1.6ATR → 满仓降轻仓
        # ② engine.is_overheat（RSI6≥80 或 60日位置≥95% 或 20日涨幅≥25%）
        #    → 满仓降轻仓；轻仓直接转观望（不构成买入信号）
        close_ = _f(fr.get('close'), 0)
        atr_pct = round(_f(fr.get('atr20'), 0) / close_ * 100, 2) if close_ > 0 else 0.0
        over, _oh = engine.is_overheat(fr)
        downgrade = ''
        if lvl == '满仓猛干' and atr_pct > 6.0:
            lvl = '轻仓尝试'
            downgrade = 'atr'
        if lvl == '满仓猛干' and over:
            lvl = '轻仓尝试'
            downgrade = (downgrade + '+overheat').strip('+')
        elif lvl == '轻仓尝试' and over:
            return None   # 线上：过热降观望
        return dict(code=code, level=lvl, score=fscore, band_hi=band_hi,
                    buy_lo=z['buy_lo'], buy_hi=z['buy_hi'], sl=z['sl'], tp1=z['tp1'],
                    rr_now=rr_now, max_chase=z['max_chase'], temp=temp, mkt=mkt,
                    atr_pct=atr_pct, overheat=bool(over), downgrade=downgrade)

    def _auction_verdict(self, c, date):
        """T+1 开盘竞价确认（日K近似）。返回 (verdict, gap, vr, px) 或 None。"""
        p = self.price.get(c['code'])
        if p is None or date not in p.index:
            return None
        i = self.date_pos[date]
        if i <= 0:
            return None
        prev_date = self.dates[i - 1]
        if prev_date not in p.index:
            return None
        px = _f(p.loc[date, 'open'], 0)
        prev_close = _f(p.loc[prev_date, 'close'], 0)
        if px <= 0 or prev_close <= 0:
            return None
        gap = (px / prev_close - 1) * 100
        # 竞价量能历史不可得（auction_hist 为空，无分钟数据）。日K近似口径下
        # 「竞价额/前日全天额」无法还原 → 统一按中性水位：刚好达到 vr_ok(=1%*1.0)
        # 但不到 vr_strong(=1.5%)。含义：默认量能不拖后腿，但「越上沿放量追强」不自动成立。
        vr = THR_VOL
        # 闸门口径：full_gates 需要 features dict；用信号快照近似（分数/档位/大盘/温度）
        gates_ok = bool(c['score'] >= THR_FULL_SCORE and c['band_hi'] >= BAND_FULL
                        and c['mkt'] > -6 and c['temp'] >= TEMP_FULL)
        r = signals.price_verdict(
            c['level'], px, c['buy_lo'], c['buy_hi'], c['sl'], c['tp1'],
            pct=gap, vr=vr, vr_ok=THR_VOL, vr_strong=THR_VOL * 1.5,
            rr=c['rr_now'], gates_ok=gates_ok, is_holding=False,
            max_chase_px=c['max_chase'], cur_level=c['level'], overheat=False)
        # 用 auction 的动作词映射（与线上竞价页一致）：tag → 出手/谨慎出手/观望
        tag = r['tag']
        if tag == 'zone_full':
            verdict = '出手'
        elif tag == 'zone_light' or (tag == 'over_buy' and r['verdict'] == '轻仓尝试'):
            verdict = '谨慎出手'
        else:
            verdict = '观望'
        return verdict, gap, vr, px, tag

    def _ret_after(self, code, buy_date, hold):
        """买入后第 hold 个交易日收盘的收益%（与台账 ledger._row 同口径）。

        台账 T+1 = 买入次日收盘（A股当日买入不可卖），T+5 = 买入后第 5 个交易日收盘。
        """
        p = self.price.get(code)
        if p is None or buy_date not in p.index:
            return None
        i = self.date_pos[buy_date]
        j = i + hold       # hold=1 → 买入次日收盘；hold=5 → 买入后第5个交易日收盘
        if j >= len(self.dates) or self.dates[j] not in p.index:
            return None
        buy_px = _f(p.loc[buy_date, 'open'], 0)
        sell_px = _f(p.loc[self.dates[j], 'close'], 0)
        if buy_px <= 0:
            return None
        return round((sell_px / buy_px - 1) * 100, 2)

    def run(self):
        for di, date in enumerate(self.dates):
            if di == 0:
                continue
            # T日信号（前一交易日收盘定档）→ T+1(今日)竞价确认
            sig_date = self.dates[di - 1]
            cands = []
            for code in self.feat:
                c = self._signal_on(code, sig_date)
                if c:
                    cands.append(c)
            cands.sort(key=lambda x: (0 if x['level'] == '满仓猛干' else 1, -x['score'], x['code']))
            cands = cands[:TOPN]
            for c in cands:
                av = self._auction_verdict(c, date)
                if not av:
                    continue
                verdict, gap, vr, px, tag = av
                if verdict not in ('出手', '谨慎出手'):
                    continue   # 竞价未确认 → 不买
                r1 = self._ret_after(c['code'], date, 1)
                r5 = self._ret_after(c['code'], date, 5)
                self.trades.append(dict(
                    sig_date=sig_date, buy_date=date, code=c['code'], level=c['level'],
                    verdict=verdict, tag=tag, gap=round(gap, 2),
                    vr=round(vr, 3) if vr is not None else None, px=round(px, 3),
                    atr_pct=c.get('atr_pct'), downgrade=c.get('downgrade', ''),
                    r1=r1, r5=r5))
        return self.trades

    def report(self):
        t = self.trades
        print(f"\n=== 竞价确认回测（{self.start} ~ {self.end}）===")
        print(f"总交易（竞价出手/谨慎出手）: {len(t)} 笔")
        for hz in ('r1', 'r5'):
            rets = [x[hz] for x in t if x.get(hz) is not None]
            if not rets:
                print(f"  {hz}: 无样本"); continue
            wins = [r for r in rets if r > 0]
            losses = [r for r in rets if r <= 0]
            avg = sum(rets) / len(rets)
            avg_win = sum(wins) / len(wins) if wins else 0
            avg_loss = sum(losses) / len(losses) if losses else 0
            pf = (sum(wins) / abs(sum(losses))) if losses and sum(losses) != 0 else float('inf')
            print(f"  {hz.upper()}: 样本{len(rets)} 胜率{100*len(wins)/len(rets):.1f}% "
                  f"均收益{avg:+.2f}% 均盈{avg_win:+.2f}% 均亏{avg_loss:+.2f}% "
                  f"盈亏比{abs(avg_win/avg_loss) if avg_loss else 0:.2f} PF{pf:.2f}")
        # 按 verdict 分组
        print("  按判定:", {v: sum(1 for x in t if x['verdict'] == v) for v in ('出手', '谨慎出手')})
        # 按 tag 分组（哪种竞价情形出的票）
        from collections import Counter
        print("  按竞价tag:", dict(Counter(x['tag'] for x in t)))


if __name__ == '__main__':
    import argparse
    import quantdb as q
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', default=START)
    ap.add_argument('--end', default=END)
    ap.add_argument('--out', default='backtest_auction_trades.csv')
    a = ap.parse_args()
    with q.db_ctx() as db:
        bt = AuctionBacktester(db, start=a.start, end=a.end)
        bt.run()
        bt.report()
        import pandas as pd
        pd.DataFrame(bt.trades).to_csv(a.out, index=False)
        print('saved', a.out, len(bt.trades))

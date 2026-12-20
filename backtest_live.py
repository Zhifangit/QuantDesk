# -*- coding: utf-8 -*-
"""实盘模式回测（事件驱动：到止盈止损就跑 + 按档位控仓）

与 backtest.py（周频轮动基线）完全不同，本引擎复现线上实际策略：
1) 每日收盘扫描全市场 → 主榜过滤（大阳/涨跌停/价格区间）→ 机器档位定级
2) 档位（对齐 engine.final_level 四道闸，LLM 观点用机器共振档 band_hi 代理）：
   - 满仓猛干：score>=82 且 band_hi>=85（三共振全中+位置<70%+RSI6<80）且 rr_now>=1.4
               且大盘 mkt_adj>-6 且未过热 且温度>=50
   - 轻仓尝试：score>=60 且 (rr_now>=0.9 或 rr_zone>=2) 且 band_hi>=40 且温度>=30
   - 观望：其余（含过热封顶 band_hi<40、温度<30 禁开仓）
3) 仓位：满仓档→单票 20% 总资金（5票满仓）；轻仓档→单票 10%（5票半仓）
4) 开仓价：信号日 T 收盘定级 → T+1 开盘价买入；涨停/一字跳过
5) 持仓盯盘（事件驱动，每日）：
   - 有效止损 = max(系统sl, 移动止损: 持仓最高价 - ATR倍×ATR)，只上移不下移
   - 最低价 <= 有效止损 → 止损卖出（成交价取 min(开盘, 止损价)，防跳空）
   - 最高价 >= tp1 → 止盈卖出（成交价取 max(开盘, tp1)）
   - 同日既破止损又到止盈：保守按先触止损处理
6) 费用：佣金单边万1(最低5元) + 卖出印花税千1
7) 基准：沪深300指数（akshare）

无法历史还原、已用代理的项（报告需标注）：
- LLM 观点(basalt_view/confidence/risk) → 用机器共振档 band_hi 代理满仓闸
- 市值/换手/EPS/RS 因子快照 → 用价格区间 + 大阳 + 涨跌停过滤近似
- 盘中实时 vol_ratio 归一 → 收盘口径
"""
import ast
import math
import sqlite3
from collections import defaultdict

import numpy as np
import pandas as pd

import engine
from backtest import (compute_features_frame, build_calendar, DB_PATH, _f)

START = '2024-09-01'
END = '2026-12-15'
TOPN = 5
POS_FULL = 0.20      # 满仓档单票仓位（5票=100%）
POS_LIGHT = 0.10     # 轻仓档单票仓位
COMM = 0.0001
STAMP = 0.001
MIN_FEE = 5.0
LIMIT_UP = 0.098

CAPITAL = 1_000_000.0


# ---------- 市场温度（纯 emo_daily，历史时点分位）----------
def market_temp_history(db):
    """按历史时点算温度分（0~100），只用 emo_daily 字段，复刻 market_temp 主权重。"""
    rows = db.execute(
        "select date,red,green,zt,dt,zbr,lb,maxboard,amt from emo_daily order by date").fetchall()
    d = pd.DataFrame([dict(r) for r in rows]).set_index('date')
    for c in d.columns:
        d[c] = pd.to_numeric(d[c], errors='coerce')
    score = pd.Series(index=d.index, dtype=float)
    hist = d.copy()
    for i, (dt, r) in enumerate(d.iterrows()):
        parts = []
        # 涨跌家数比
        red, green = r['red'], r['green']
        if pd.notna(red) and pd.notna(green) and red + green > 0:
            parts.append((0.20, red / (red + green) * 100))
        # 涨停-跌停差分位（用截至当日历史）
        zt, dt_ = r['zt'], r['dt']
        if pd.notna(zt):
            hd = (hist['zt'] - hist['dt']).iloc[:i + 1].dropna()
            if len(hd) > 20:
                pct = (hd <= (zt - (dt_ if pd.notna(dt_) else 0))).mean() * 100
                parts.append((0.15, pct))
        # 连板高度
        mb = r['maxboard']
        if pd.notna(mb):
            hm = hist['maxboard'].iloc[:i + 1].dropna()
            if len(hm) > 20:
                parts.append((0.12, (hm <= mb).mean() * 100))
        # 炸板率（反向）
        z = r['zbr']
        if pd.notna(z):
            hz = hist['zbr'].iloc[:i + 1].dropna()
            if len(hz) > 20:
                parts.append((0.10, 100 - (hz <= z).mean() * 100))
        # 成交额
        amt = r['amt']
        if pd.notna(amt):
            ha = hist['amt'].iloc[:i + 1].dropna()
            if len(ha) > 20:
                parts.append((0.13, (ha <= amt).mean() * 100))
        # 连板家数
        lb = r['lb']
        if pd.notna(lb):
            hl = hist['lb'].iloc[:i + 1].dropna()
            if len(hl) > 20:
                parts.append((0.10, (hl <= lb).mean() * 100))
        if parts:
            tw = sum(w for w, _ in parts)
            score.loc[dt] = sum(w * s for w, s in parts) / tw
    return score.fillna(50.0)


class LiveBacktester:
    def __init__(self, db, start=START, end=END, params=None):
        self.db = db
        db.row_factory = sqlite3.Row
        self.start, self.end = start, end
        # 可调参数（用于归因后的方案对比），默认值=实盘口径
        P = dict(
            score_full=82, score_light=60,       # 满仓/轻仓分数门槛
            band_full=85, band_light=40,         # 机器共振档门槛
            rr_full=1.4, rr_light=0.9,           # 满仓/轻仓赔率门槛
            temp_ban=30, temp_full=50,           # 温度禁开仓/满仓门槛
            pos60_max=None,                      # 入场60日位置上限（None=不限制）
            rsi6_max=None,                       # 入场RSI6上限
            atr_mult=2.0,                        # ATR移动止损倍数
            trail_on=True,                       # 是否启用移动止损
            buy_mode='open',                     # open=次日开盘买 / pullback=等回踩买区下沿
            sell_mode='sl_tp',                   # sl_tp=止盈止损就跑 / hold5=持有5日
        )
        if params:
            P.update(params)
        self.P = P
        self.dates, _ = build_calendar(db)
        self.dates = [d for d in self.dates if start <= d <= end]
        self.date_pos = {d: i for i, d in enumerate(self.dates)}
        self.temp = market_temp_history(db)
        # 大盘 hs300（用于 mkt_adj 否决 + 温度外的市场环境）
        self.hs300 = {}
        for r in db.execute("select date,hs300 from emo_daily where hs300 is not null"):
            self.hs300[r[0]] = float(r['hs300'])
        self.names = {}
        for r in db.execute("select code,name from concept_member union select code,name from ind_member"):
            self.names[r[0]] = r[1]
        self.price = {}     # code -> df(date->OHLC)
        self.feat = {}      # code -> df(全部特征, index=date)
        self._load()
        self.trades = []
        self.daily = []
        self.signals = defaultdict(list)   # date -> [(code, level, score, ...)]

    def _load(self):
        codes = [r[0] for r in self.db.execute(
            "select distinct code from kline where code like '60%' or code like '00%'")]
        need_from = (pd.to_datetime(self.start) - pd.Timedelta(days=400)).strftime('%Y-%m-%d')
        for code in codes:
            kl = self.db.execute(
                "select date,open,high,low,close,volume from kline where code=? and date>=? order by date",
                (code, need_from)).fetchall()
            if len(kl) < 260:
                continue
            df = pd.DataFrame([dict(r) for r in kl])
            ff = compute_features_frame(df)
            if ff is None:
                continue
            self.price[code] = df.assign(date=df['date'].astype(str).str[:10]).set_index('date')[
                ['open', 'high', 'low', 'close']]
            self.feat[code] = ff
        print(f"[load] 实盘模式: 有效标的 {len(self.feat)}, 交易日 {len(self.dates)} "
              f"({self.dates[0]} ~ {self.dates[-1]})")

    def _row(self, code, date):
        f = self.feat.get(code)
        p = self.price.get(code)
        if f is None or p is None or date not in f.index or date not in p.index:
            return None
        fr = f.loc[date]
        pr = p.loc[date]
        return fr, pr

    def _mkt_adj(self, date):
        """大盘否决用：沪深300近20日涨跌幅%作为代理（>-6 允许满仓）"""
        hs = self.hs300
        dates = sorted(d for d in hs if d <= date)
        if len(dates) < 21:
            return 0.0
        cur = hs[dates[-1]]
        base = hs[dates[-21]]
        return (cur / base - 1) * 100 if base else 0.0

    def _level(self, code, date):
        """对齐 engine.final_level 四道闸；LLM 观点用机器 band_hi 代理。"""
        rp = self._row(code, date)
        if not rp:
            return None
        fr, pr = rp
        f = fr.to_dict()
        close = float(pr['close'])
        if close <= 0:
            return None
        # 主榜过滤：大阳（近20日已有≥5% 视为已启动，符合主榜）、涨跌停、价格区间
        price_min, price_max = 2.0, 200.0
        if not (price_min <= close <= price_max):
            return None
        pct = _f(f.get('pct_chg'), 0)
        if abs(pct) >= 9.75:
            return None
        if not bool(f.get('big_day_20', False)):
            return None
        # 机器共振档位 band_hi
        band = engine.allowed_bands(f)
        band_hi = band['hi']
        over, _ = engine.is_overheat(f)
        z = engine.price_zones(f)
        mkt = self._mkt_adj(date)
        temp = float(self.temp.get(date, 50.0))
        P = self.P
        # 温度封顶
        if temp < P['temp_ban']:
            return None                      # 冰点禁开仓
        if band_hi < P['band_light']:
            return None                      # 过热封顶
        # 自定义过滤（归因后方案）
        if P['pos60_max'] is not None and _f(f.get('pos_in_60d'), 0) > P['pos60_max']:
            return None
        if P['rsi6_max'] is not None and _f(f.get('rsi6'), 0) > P['rsi6_max']:
            return None
        rr_now, rr_zone = z['rr_now'], z['rr_zone']
        # 满仓闸（LLM 乐观用机器 band_hi 代理）
        if (f['score'] >= P['score_full'] and band_hi >= P['band_full'] and rr_now >= P['rr_full']
                and mkt > -6 and not over and temp >= P['temp_full']):
            lvl = '满仓猛干'
        elif (f['score'] >= P['score_light'] and band_hi >= P['band_light']
              and (rr_now >= P['rr_light'] or rr_zone >= 2.0)):
            lvl = '轻仓尝试'
        else:
            return None
        return dict(level=lvl, score=f['score'], band_hi=band_hi,
                    sl=z['sl'], tp1=z['tp1'], atr=z['atr_N'],
                    buy_lo=z['buy_lo'], max_chase=z['max_chase'],
                    rr_now=rr_now, rr_zone=rr_zone, temp=round(temp, 1),
                    # ==== 归因特征快照 ====
                    trend=f.get('score_trend', 0), mom=f.get('score_mom', 0),
                    vol=f.get('score_vol', 0), pos=f.get('score_pos', 0),
                    pos60=round(_f(f.get('pos_in_60d'), 0), 3),
                    pos250=round(_f(f.get('pos_in_250d'), 0), 3),
                    rsi6=_f(f.get('rsi6'), 0), rsi12=_f(f.get('rsi12'), 0),
                    vol_ratio=_f(f.get('vol_ratio'), 1),
                    pct_chg=_f(f.get('pct_chg'), 0), chg20=_f(f.get('chg20'), 0),
                    ma_bull=bool(f.get('ma_bull')), over=bool(over),
                    mkt=round(mkt, 2), close=close)

    def run(self):
        cash = CAPITAL
        holdings = {}   # code -> dict(shares, buy_px, buy_date, sl0, tp1, atr, high, level, cost)
        pending = {}    # pullback 模式：code -> dict(c, expire_di)
        for di, date in enumerate(self.dates):
            # ===== 1) 持仓盯盘：止盈止损（用当日 high/low 判断触发）=====
            to_sell = []
            for code, h in holdings.items():
                rp = self._row(code, date)
                if not rp:
                    continue
                fr, pr = rp
                hi, lo, op = float(pr['high']), float(pr['low']), float(pr['open'])
                # 更新持仓最高价 + ATR 移动止损（只上移）
                h['high'] = max(h['high'], hi)
                if self.P['trail_on']:
                    trail = h['high'] - self.P['atr_mult'] * h['atr']
                    eff_sl = max(h['sl0'], trail)
                else:
                    eff_sl = h['sl0']
                h['eff_sl'] = eff_sl
                # 持有5日模式：到期收盘卖出（优先级低于止损）
                if self.P['sell_mode'] == 'hold5':
                    held = self.date_pos[date] - self.date_pos[h['buy_date']]
                    if held >= 5:
                        to_sell.append((code, float(pr['close']), '到期', eff_sl))
                        continue
                # 先判止损（保守：同日双触按止损）
                if lo <= eff_sl > 0:
                    px = min(op, eff_sl) if op > 0 else eff_sl
                    to_sell.append((code, px, '止损', eff_sl))
                    continue
                if hi >= h['tp1'] > 0:
                    px = max(op, h['tp1'])
                    to_sell.append((code, px, '止盈', h['tp1']))
            for code, px, reason, ref in to_sell:
                h = holdings.pop(code)
                gross = h['shares'] * px
                fee = max(gross * (COMM + STAMP), MIN_FEE)
                cash += gross - fee
                pnl = gross - fee - h['cost']
                rec = dict(
                    code=code, name=self.names.get(code, ''),
                    buy_date=h['buy_date'], buy_px=round(h['buy_px'], 3),
                    sell_date=date, sell_px=round(px, 3), reason=reason,
                    hold_days=self.date_pos[date] - self.date_pos[h['buy_date']],
                    pnl=round(pnl, 2),
                    ret=round((px / h['buy_px'] - 1) * 100, 2))
                # 写入入场特征快照（归因用）
                for k in ('score', 'band_hi', 'trend', 'mom', 'vol', 'pos',
                          'pos60', 'pos250', 'rsi6', 'rsi12', 'vol_ratio',
                          'pct_chg', 'chg20', 'rr_now', 'rr_zone', 'temp',
                          'mkt', 'level', 'ma_bull', 'over', 'close'):
                    rec['f_' + k] = h.get('feat', {}).get(k)
                self.trades.append(rec)
            # ===== 2) 开仓：用当日收盘信号，T+1 成交（防前视）=====
            def try_buy(c, fill_px):
                """尝试按 fill_px 买入 c，返回是否成功（消耗一个 slot）"""
                nonlocal cash
                code = c['code']
                if code in holdings or fill_px <= 0:
                    return False
                w = POS_FULL if c['level'] == '满仓猛干' else POS_LIGHT
                target = CAPITAL * w
                spend = min(target, cash)
                shares = math.floor(spend / fill_px / 100) * 100
                if shares <= 0:
                    return False
                gross = shares * fill_px
                fee = max(gross * COMM, MIN_FEE)
                if gross + fee > cash:
                    return False
                cash -= gross + fee
                holdings[code] = dict(
                    shares=shares, buy_px=fill_px, buy_date=date,
                    sl0=c['sl'], tp1=c['tp1'], atr=c['atr'],
                    high=fill_px, eff_sl=c['sl'], level=c['level'], cost=gross + fee,
                    feat=dict(c))
                return True

            # 2a) pullback 模式：先检查挂单是否回踩触发（用当日 low）
            if self.P['buy_mode'] == 'pullback':
                for code in list(pending.keys()):
                    c = pending[code]
                    rp = self._row(code, date)
                    if not rp:
                        continue
                    lo = float(rp[1]['low'])
                    op = float(rp[1]['open'])
                    limit = c['buy_lo']
                    # 低开直接低于买区下沿 → 以开盘价成交；盘中回踩 → 以买区下沿成交
                    if lo <= limit:
                        fill = min(op, limit)
                        if try_buy(c, fill):
                            self.signals[date].append(dict(c, fill=round(fill, 3)))
                            del pending[code]
                    elif di >= c['expire_di']:
                        del pending[code]           # 超时未回踩，放弃

            # 2b) 昨日信号 → 今日成交
            if di > 0:
                sig_date = self.dates[di - 1]
                cands = self.signals.get(sig_date, [])
                cands = sorted(cands, key=lambda x: (0 if x['level'] == '满仓猛干' else 1,
                                                     -x['score'], x['code']))
                slots = TOPN - len(holdings) - len(pending)
                if slots > 0 and cash > MIN_FEE:
                    for c in cands:
                        if slots <= 0:
                            break
                        code = c['code']
                        if code in holdings or code in pending:
                            continue
                        rp = self._row(code, date)
                        if not rp:
                            continue
                        fr, pr = rp
                        op = float(pr['open'])
                        prev_close = None
                        plist = self.price[code]
                        pos = plist.index.get_loc(date)
                        if pos > 0:
                            prev_close = float(plist['close'].iloc[pos - 1])
                        if prev_close and op / prev_close - 1 >= LIMIT_UP:
                            continue              # 涨停开盘买不到
                        if self.P['buy_mode'] == 'pullback':
                            # 挂回踩单：等未来 5 日回踩买区下沿
                            pending[code] = dict(c, expire_di=di + 5)
                            slots -= 1
                        else:
                            if try_buy(c, op):
                                self.signals[date].append(c)
                                slots -= 1
            # ===== 3) 收盘生成明日信号（当日收盘定级）=====
            # 只对 Top 分候选扫描（全市场逐票判定，成本可控因已向量化）
            today_cands = []
            for code, ff in self.feat.items():
                if date not in ff.index:
                    continue
                lv = self._level(code, date)
                if lv:
                    lv['code'] = code
                    today_cands.append(lv)
            today_cands.sort(key=lambda x: (0 if x['level'] == '满仓猛干' else 1,
                                            -x['score'], x['code']))
            self.signals[date] = today_cands[:TOPN]
            # ===== 4) 结算净值 =====
            mv = cash
            for code, h in holdings.items():
                rp = self._row(code, date)
                if rp:
                    mv += h['shares'] * float(rp[1]['close'])
            self.daily.append(dict(date=date, equity=mv, cash=cash,
                                   n_hold=len(holdings)))
            if di % 40 == 0:
                print(f"  [{di+1}/{len(self.dates)}] {date} 净值 {mv:,.0f} "
                      f"持仓{len(holdings)} 现金{cash:,.0f}")

        self._bench()
        return self

    def _bench(self):
        try:
            import akshare as ak
            df = ak.stock_zh_index_daily(symbol='sh000300')
            bd = {str(r.date)[:10]: float(r.close) for r in df.itertuples(index=False)}
        except Exception:
            bd = {d: v for d, v in self.hs300.items()}
        self.bench = pd.DataFrame([
            dict(date=x['date'], bench=bd.get(x['date'])) for x in self.daily])

    def metrics(self):
        eq = pd.DataFrame(self.daily)
        if eq.empty:
            return {}
        eq['date'] = pd.to_datetime(eq['date'])
        eq['ret'] = eq['equity'].pct_change().fillna(0)
        eq['cum'] = eq['equity'] / eq['equity'].iloc[0]
        eq['peak'] = eq['equity'].cummax()
        eq['dd'] = eq['equity'] / eq['peak'] - 1
        years = (eq['date'].iloc[-1] - eq['date'].iloc[0]).days / 365.25
        total = eq['cum'].iloc[-1] - 1
        cagr = eq['cum'].iloc[-1] ** (1 / years) - 1 if years > 0 else 0
        mdd = eq['dd'].min()
        std = eq['ret'].std()
        sharpe = eq['ret'].mean() / std * math.sqrt(252) if std and std > 0 else 0
        td = pd.DataFrame(self.trades)
        win = (td['ret'] > 0).mean() * 100 if len(td) else 0
        avg_hold = (td['hold_days'].mean() if len(td) else 0)
        eq['year'] = eq['date'].dt.year
        yearly = eq.groupby('year').apply(lambda g: g['equity'].iloc[-1] / g['equity'].iloc[0] - 1)
        b = self.bench.dropna(subset=['bench']).copy()
        b['date'] = pd.to_datetime(b['date'])
        b2 = b.set_index('date')['bench'].resample('YE').last()
        prev = b['bench'].iloc[0]
        yb = {}
        for y, v in b2.items():
            yb[int(y.year)] = round((v / prev - 1) * 100, 2)
            prev = v
        bench_total = (b['bench'].iloc[-1] / b['bench'].iloc[0] - 1) * 100 if len(b) > 1 else None
        m = dict(start=str(eq['date'].iloc[0].date()), end=str(eq['date'].iloc[-1].date()),
                 years=round(years, 2), total=round(total * 100, 2),
                 cagr=round(cagr * 100, 2), mdd=round(mdd * 100, 2),
                 sharpe=round(sharpe, 2), final=round(eq['equity'].iloc[-1], 2),
                 trades=len(td), win=round(win, 2), avg_hold=round(avg_hold, 1),
                 bench_total=round(bench_total, 2) if bench_total is not None else None,
                 yearly={int(k): round(v * 100, 2) for k, v in yearly.items()},
                 yearly_bench=yb,
                 by_reason={k: round(v, 1) for k, v in td.groupby('reason')['ret'].mean().items()} if len(td) else {})
        self.eq = eq
        return m

    def export(self, out='live_out'):
        import os
        os.makedirs(out, exist_ok=True)
        self.eq.to_csv(f'{out}/equity.csv', index=False)
        self.bench.to_csv(f'{out}/bench.csv', index=False)
        pd.DataFrame(self.trades).to_csv(f'{out}/trades.csv', index=False)
        with open(f'{out}/metrics.txt', 'w') as f:
            for k, v in self.metrics().items():
                f.write(f'{k}={v}\n')
        print(f"[export] {out}/")


def main():
    db = sqlite3.connect(DB_PATH)
    bt = LiveBacktester(db, START, END).run()
    m = bt.metrics()
    print("\n=== 实盘模式回测指标 ===")
    for k, v in m.items():
        print(f"  {k}: {v}")
    bt.export('live_out')
    db.close()


if __name__ == '__main__':
    main()

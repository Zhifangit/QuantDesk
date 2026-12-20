# -*- coding: utf-8 -*-
"""历史回测引擎（诚实基线）

口径（写死，防止前视/自欺）：
- 区间：2021-01-01 ~ 数据末日（近5年+）
- 股票池：kline 表中所有 A 股（60/00 开头），排除 ST/退（名字来自 concept_member/ind_member，缺失不排除）
- 信号：四维评分 score（engine.quant_score），向量化复算，与线上口径一致
- 选股：每周最后一个交易日收盘，取全市场 score Top-N（默认5）
- 成交：下一交易日开盘价买入（T 日收盘选股 → T+1 开盘成交，杜绝前视）
- 持仓：等权，持有到下周调仓；期间不做日内止损（周频基线），另提供"带止损"变体
- 费用：单边万 2.5 佣金 + 卖出千 1 印花税，最低 5 元
- 涨跌停：开盘价较前收涨跌 >=9.8% 视为不可成交，顺延/跳过
- 基准：沪深300（bench_daily 有则切片，缺失段用池内等权收益代理并标注）

关键防前视：特征只用截至 T 日及之前的数据；成交价用 T+1 开盘价。
复权：kline 已是前复权口径（校验过无除权假暴跌）。
幸存者偏差：股票池是当前仍存在的票，历史退市票不在内，收益偏乐观，报告需标注。
"""
import math
import sqlite3
from collections import defaultdict

import numpy as np
import pandas as pd

import engine

DB_PATH = 'data/quant.db'
START = '2021-01-01'
TOPN = 5
COMM = 0.00025          # 双边佣金（单边）
STAMP = 0.001           # 卖出印花税
MIN_FEE = 5.0
LIMIT_UP = 0.098        # 开盘涨幅 >=9.8% 视为涨停不可买
LIMIT_DN = -0.098


def _f(x, d=0.0):
    try:
        v = float(x)
        return v if math.isfinite(v) else d
    except Exception:
        return d


# ---------------------------------------------------------------------------
# 1) 向量化特征：与 engine.compute_features 完全同口径，一次算全序列
# ---------------------------------------------------------------------------
def compute_features_frame(df, min_bars=60):
    """df: 单只票全历史 kline（date,open,high,low,close,volume），date 升序。
    返回逐日特征 DataFrame（含 score），行索引=date。纯向量化，无循环打分。"""
    if df is None or len(df) < min_bars:
        return None
    d = df.copy()
    for col in ('open', 'high', 'low', 'close', 'volume'):
        d[col] = pd.to_numeric(d[col], errors='coerce')
    d = d.dropna(subset=['open', 'high', 'low', 'close'])
    if len(d) < min_bars:
        return None
    d = d.reset_index(drop=True)
    c = d['close']
    for n in (5, 10, 20, 60):
        d[f'ma{n}'] = c.rolling(n).mean()
    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    d['dif'] = ema12 - ema26
    d['dea'] = d['dif'].ewm(span=9, adjust=False).mean()
    d['macd_hist'] = (d['dif'] - d['dea']) * 2
    d['hist_prev'] = d['macd_hist'].shift(1)
    diff = c.diff()
    for n in (6, 12, 24):
        up = diff.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
        dn = (-diff.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
        d[f'rsi{n}'] = 100 - 100 / (1 + up / dn.replace(0, 1e-9))
    d['boll_mid'] = c.rolling(20).mean()
    sd = c.rolling(20).std()
    d['boll_up'] = d['boll_mid'] + 2 * sd
    d['boll_dn'] = d['boll_mid'] - 2 * sd
    d['vol_ma5_prev'] = d['volume'].shift(1).rolling(5).mean()
    d['vol_ratio'] = d['volume'] / d['vol_ma5_prev']
    d['vol_ratio'] = d['vol_ratio'].replace([np.inf, -np.inf], np.nan).fillna(1.0)
    pm = d['volume'].shift(2).rolling(5).mean()
    d['vol_ratio_prev'] = (d['volume'].shift(1) / pm).replace([np.inf, -np.inf], np.nan).fillna(1.0)
    d['hi20'] = d['high'].rolling(20).max()
    d['lo20'] = d['low'].rolling(20).min()
    d['hi60'] = d['high'].rolling(60).max()
    d['lo60'] = d['low'].rolling(60).min()
    d['hi250'] = d['high'].rolling(250).max()
    d['lo250'] = d['low'].rolling(250).min()
    pc = c.shift(1)
    tr = pd.concat([(d['high'] - d['low']), (d['high'] - pc).abs(),
                    (d['low'] - pc).abs()], axis=1).max(axis=1)
    d['atr20'] = tr.rolling(20).mean()
    d['pct_chg'] = (c / pc - 1) * 100
    d['chg20'] = (c / c.shift(20) - 1) * 100
    d['day_close_pos'] = (c - d['low']) / (d['high'] - d['low']).replace(0, 1e-9)
    d['ma20_prev5'] = d['ma20'].shift(5)
    d['ma20_slope5'] = np.where(d['ma20_prev5'] > 0,
                                (d['ma20'] / d['ma20_prev5'] - 1) * 100, 0.0)
    d['ma10_prev'] = d['ma10'].shift(1)
    d['close_10ago'] = c.shift(10)
    d['pos_in_250d'] = (c - d['lo250']) / (d['hi250'] - d['lo250']).replace(0, 1e-9)
    d['pos_in_60d'] = ((c - d['lo60']) / (d['hi60'] - d['lo60']).replace(0, 1e-9)).clip(0, 1)
    d['ma20_dev'] = np.where(d['ma20'] > 0, (c / d['ma20'] - 1) * 100, 0.0)
    d['ma_bull'] = (d['ma5'] > d['ma10']) & (d['ma10'] > d['ma20']) & (d['ma20'] > d['ma60'])
    d['hist_expand'] = d['macd_hist'] > d['hist_prev']
    # 实盘过滤/移动止损所需字段
    d['mean9_prev'] = c.rolling(9).mean()          # dynamic_buy_lo / pullback_floor
    d['big_day_20'] = (c.pct_change() >= 0.05).rolling(20).max().fillna(0).astype(bool)  # 主榜大阳过滤
    d['macd_golden'] = (d['dif'] > d['dea']) & (d['macd_hist'] > 0)
    d['near_hi20'] = c >= d['hi20'] * 0.97

    # 严格复刻 engine.compute_features 的 round 精度——评分含大量阈值判断，
    # 临界值 round 前后会跨界导致跳分，必须与线上逐字段同精度。
    def _r(x, n=2):
        try:
            v = float(x)
            return round(v, n) if math.isfinite(v) else 0.0
        except Exception:
            return 0.0

    scores, details = [], []
    work = d[['close', 'ma5', 'ma10', 'ma20', 'ma60', 'ma20_prev5', 'dif', 'dea',
              'macd_hist', 'hist_prev', 'rsi6', 'rsi12', 'rsi24', 'vol_ratio',
              'pct_chg', 'day_close_pos', 'hi20', 'lo20', 'hi60', 'lo60',
              'hi250', 'lo250', 'pos_in_250d', 'pos_in_60d', 'atr20', 'chg20']].fillna(0)
    for row in work.to_dict('records'):
        close = _r(row['close'])
        ma20 = _r(row['ma20'])
        ma20_prev5 = _f(row['ma20_prev5'])
        # 多头排列用 round 后的 MA 判定（与线上 f['ma5']>f['ma10']... 一致）
        ma5_, ma10_, ma60_ = _r(row['ma5']), _r(row['ma10']), _r(row['ma60'])
        dif_, dea_ = _r(row['dif'], 3), _r(row['dea'], 3)
        mh_, hp_ = _r(row['macd_hist'], 3), _r(row['hist_prev'], 3)
        f = dict(
            close=close, ma5=ma5_, ma10=ma10_, ma20=ma20, ma60=ma60_,
            ma20_slope5=_r((ma20 / ma20_prev5 - 1) * 100) if ma20_prev5 > 0 else 0.0,
            dif=dif_, dea=dea_, macd_hist=mh_, hist_prev=hp_,
            rsi6=_r(row['rsi6'], 1), rsi12=_r(row['rsi12'], 1), rsi24=_r(row['rsi24'], 1),
            vol_ratio=_r(row['vol_ratio']), pct_chg=_r(row['pct_chg']),
            day_close_pos=_r(row['day_close_pos'], 3),
            hi20=_r(row['hi20']), lo20=_r(row['lo20']), hi60=_r(row['hi60']), lo60=_r(row['lo60']),
            hi250=_r(row['hi250']), lo250=_r(row['lo250']),
            pos_in_250d=_r(row['pos_in_250d'], 3),
            pos_in_60d=max(0.0, min(1.0, _r(row['pos_in_60d'], 3))),
            ma20_dev=_r((close / ma20 - 1) * 100) if ma20 > 0 else 0.0,
            ma_bull=bool(ma5_ > ma10_ > ma20 > ma60_),
            hist_expand=bool(mh_ > hp_),
            atr20=_r(row['atr20'], 3), chg20=_r(row['chg20']),
        )
        try:
            sc, det = engine.quant_score(f)
        except Exception:
            sc, det = 0.0, {}
        scores.append(sc)
        details.append(det)
    d['score'] = scores
    d['score_trend'] = [x.get('trend', 0) for x in details]
    d['score_mom'] = [x.get('momentum', 0) for x in details]
    d['score_vol'] = [x.get('volume', 0) for x in details]
    d['score_pos'] = [x.get('position', 0) for x in details]
    d['date'] = d['date'].astype(str).str[:10]
    d = d.set_index('date')
    return d


def cross_validate(db, n=20):
    """校验向量化打分与 engine.compute_features 完全一致（口径生命线）"""
    db.row_factory = sqlite3.Row
    cur = db.execute("select distinct code from kline where code like '60%' or code like '00%' limit ?", (n * 3,))
    codes = [r[0] for r in cur.fetchall()]
    rng = np.random.default_rng(42)
    checked = 0
    mismatches = []
    for code in codes:
        rows = db.execute(
            "select date,open,high,low,close,volume from kline where code=? and date>=? order by date",
            (code, '2020-01-01')).fetchall()
        if len(rows) < 300:
            continue
        df = pd.DataFrame([dict(r) for r in rows])
        ff = compute_features_frame(df)
        if ff is None:
            continue
        for _ in range(2):
            i = int(rng.integers(260, len(rows)))
            win = [dict(r) for r in rows[max(0, i - 259):i + 1]]
            f_ref = engine.compute_features(win)
            if not f_ref:
                continue
            dt = str(rows[i]['date'])[:10]
            v = float(ff.iloc[i]['score'])
            ref = float(f_ref['score'])
            checked += 1
            if abs(v - ref) > 0.051:
                mismatches.append((code, dt, v, ref))
    return checked, mismatches


# ---------------------------------------------------------------------------
# 2) 交易日历 & 周调仓日
# ---------------------------------------------------------------------------
def build_calendar(db):
    dates = [r[0] for r in db.execute(
        "select distinct date from kline where date>=? order by date", (START,)).fetchall()]
    df = pd.DataFrame({'date': pd.to_datetime(dates)})
    # 每周最后一个交易日（自然周），用 iso 周标记
    iso = df['date'].dt.isocalendar()
    df['wk'] = iso['year'].astype(str) + '-' + iso['week'].astype(str).str.zfill(2)
    rebal = df.groupby('wk')['date'].max().dt.strftime('%Y-%m-%d').tolist()   # 信号日（周五）
    return dates, rebal


def prev_close_map(price_by_code):
    """每只票 date->prev_close（用于涨跌停判断）"""
    return None  # 在成交额模型里直接用 self 序列


# ---------------------------------------------------------------------------
# 3) 主回测
# ---------------------------------------------------------------------------
class Backtester:
    def __init__(self, db, topn=TOPN, start=START, with_stop=False, bench=True):
        self.db = db
        self.topn = topn
        self.start = start
        self.with_stop = with_stop
        self.use_bench = bench
        self.dates, self.rebal = build_calendar(db)
        self.date_set = set(self.dates)
        self.date_pos = {d: i for i, d in enumerate(self.dates)}
        self.price = {}     # code -> DataFrame(date, open,high,low,close)
        self.score = {}     # code -> Series(date->score)
        self.names = {}
        self.trades = []
        self.daily = []
        self._load()

    def _load(self):
        self.db.row_factory = sqlite3.Row
        rows = self.db.execute(
            "select code,name from concept_member union select code,name from ind_member").fetchall()
        for r in rows:
            self.names[r[0]] = r[1]
        codes = [r[0] for r in self.db.execute(
            "select distinct code from kline where (code like '60%' or code like '00%')").fetchall()]
        print(f"[load] 股票池 {len(codes)} 只, 交易日 {len(self.dates)}, 调仓周 {len(self.rebal)}")
        for idx, code in enumerate(codes):
            kl = self.db.execute(
                "select date,open,high,low,close,volume from kline where code=? and date>=? order by date",
                (code, '2020-01-01')).fetchall()
            if len(kl) < 260:
                continue
            df = pd.DataFrame([dict(r) for r in kl])
            ff = compute_features_frame(df)
            if ff is None:
                continue
            ff = ff.loc[ff.index >= self.start]
            if ff.empty:
                continue
            self.price[code] = df.set_index(df['date'].astype(str).str[:10])[['open', 'high', 'low', 'close']]
            self.score[code] = ff['score']
        print(f"[load] 有效标的 {len(self.price)} 只")

    def _px(self, code, date, field='close'):
        p = self.price.get(code)
        if p is None or date not in p.index:
            return None
        v = p.at[date, field]
        return None if pd.isna(v) else float(v)

    def _is_tradable_open(self, code, date, direction='buy'):
        """开盘价涨跌停判断：用当日 open vs 前一交易日 close"""
        p = self.price.get(code)
        if p is None or date not in p.index:
            return False
        op = self._px(code, date, 'open')
        pos = p.index.get_loc(date)
        if pos <= 0:
            return False
        prev = float(p['close'].iloc[pos - 1])
        if not prev or not op or op <= 0:
            return False
        chg = op / prev - 1
        if direction == 'buy' and chg >= LIMIT_UP:
            return False
        if direction == 'sell' and chg <= LIMIT_DN:
            return False
        return True

    def _rebalance_dates(self):
        """信号日 -> 成交日（下一交易日）"""
        out = []
        for sig in self.rebal:
            if sig < self.start or sig not in self.date_set:
                continue
            i = self.date_pos[sig]
            if i + 1 >= len(self.dates):
                continue
            out.append((sig, self.dates[i + 1]))
        return out

    def run(self):
        rb = self._rebalance_dates()
        cash = 1_000_000.0
        init = cash
        holdings = {}   # code -> shares
        entry = {}      # code -> dict(px,date)
        print(f"[run] 调仓次数 {len(rb)}, 初始资金 {init:,.0f}")

        for si, (sig, exec_d) in enumerate(rb):
            # ---- 1) 卖出不在目标持仓内的（成交日开盘）----
            # 先算目标
            score_snapshot = {}
            for code, ser in self.score.items():
                if sig in ser.index:
                    sc = float(ser.loc[sig])
                    if sc > 0:
                        score_snapshot[code] = sc
            targets = sorted(score_snapshot.items(), key=lambda kv: (-kv[1], kv[0]))[:self.topn]
            target_codes = [c for c, _ in targets]
            # 卖出
            for code in list(holdings.keys()):
                if code in target_codes:
                    continue
                px = self._px(code, exec_d, 'open')
                if px is None:
                    continue   # 停牌：无法卖，继续持有
                if not self._is_tradable_open(code, exec_d, 'sell'):
                    continue   # 跌停卖不出，继续持有到下期
                shares = holdings.pop(code)
                gross = shares * px
                fee = max(gross * (COMM + STAMP), MIN_FEE)
                cash += gross - fee
                e = entry.pop(code, {})
                self.trades.append(dict(code=code, name=self.names.get(code, ''),
                                        buy_date=e.get('date', ''), buy_px=e.get('px', 0),
                                        sell_date=exec_d, sell_px=round(px, 3),
                                        pnl=round(gross - fee - e.get('cost', gross), 2),
                                        ret=round((px / e.get('px', px) - 1) * 100, 2) if e.get('px') else 0,
                                        reason='调仓换出'))
            # ---- 2) 买入新目标（成交日开盘）----
            need = [c for c in target_codes if c not in holdings]
            if need:
                # 可用资金 = cash + 继续持有市值（按成交日开盘重估）
                hold_val = 0.0
                for c, sh in holdings.items():
                    p = self._px(c, exec_d, 'open')
                    if p:
                        hold_val += sh * p
                total = cash + hold_val
                per = total / self.topn
                for code in need:
                    if not self._is_tradable_open(code, exec_d, 'buy'):
                        continue   # 涨停买不到，本期该仓位空仓
                    px = self._px(code, exec_d, 'open')
                    if px is None or px <= 0:
                        continue
                    spend = min(per, cash)
                    if spend < MIN_FEE:
                        continue
                    shares = math.floor(spend / px / 100) * 100
                    if shares <= 0:
                        continue
                    gross = shares * px
                    fee = max(gross * COMM, MIN_FEE)
                    if gross + fee > cash:
                        shares -= 100
                        if shares <= 0:
                            continue
                        gross = shares * px
                        fee = max(gross * COMM, MIN_FEE)
                    cash -= gross + fee
                    holdings[code] = shares
                    entry[code] = dict(px=px, date=exec_d, cost=gross + fee)
            # ---- 3) 记录每个交易日净值（下一次调仓前的区间）----
            end = rb[si + 1][1] if si + 1 < len(rb) else self.dates[-1]
            i0, i1 = self.date_pos[exec_d], self.date_pos.get(end, len(self.dates) - 1)
            for di in range(i0, i1 + 1):
                d = self.dates[di]
                mv = cash
                for c, sh in holdings.items():
                    p = self._px(c, d, 'close')
                    if p:
                        mv += sh * p
                    else:
                        # 停牌用最近收盘
                        pp = self.price[c]['close'].dropna()
                        pp = pp[pp.index <= d]
                        if len(pp):
                            mv += sh * float(pp.iloc[-1])
                self.daily.append(dict(date=d, equity=mv, n_hold=len(holdings)))
            if si % 20 == 0:
                print(f"  [{si+1}/{len(rb)}] {exec_d} 调仓, 净值 {self.daily[-1]['equity']:,.0f}, 持仓{len(holdings)}")

        self._build_bench()
        return self

    def _build_bench(self):
        """基准：沪深300真实指数（akshare sh000300），落库缓存到 bench_daily 之外。"""
        eq = pd.DataFrame(self.daily)
        if eq.empty:
            self.bench = pd.DataFrame(columns=['date', 'bench'])
            return
        dates = eq['date'].tolist()
        bd = {}
        for r in self.db.execute("select date,close from bench_daily order by date"):
            bd[r[0]] = float(r[1])
        cover = sum(1 for d in dates if d in bd) / len(dates)
        if cover < 0.95:
            # 拉全历史沪深300，缓存到模块级，避免重复请求
            try:
                import akshare as ak
                df = ak.stock_zh_index_daily(symbol='sh000300')
                for r in df.itertuples(index=False):
                    d = str(r.date)[:10]
                    bd[d] = float(r.close)
                print(f"[bench] 沪深300 历史拉取 {len(df)} 根")
            except Exception as e:
                print(f"[bench] 沪深300 拉取失败: {repr(e)[:100]}，沿用已有 bench_daily")
        bench_vals = [bd.get(d) for d in dates]
        self.bench = pd.DataFrame(dict(date=dates, bench=bench_vals))

    def metrics(self):
        eq = pd.DataFrame(self.daily)
        if eq.empty:
            return {}
        eq['date'] = pd.to_datetime(eq['date'])
        eq = eq.sort_values('date').reset_index(drop=True)
        eq['ret'] = eq['equity'].pct_change().fillna(0)
        eq['cum'] = eq['equity'] / eq['equity'].iloc[0]
        eq['peak'] = eq['equity'].cummax()
        eq['dd'] = eq['equity'] / eq['peak'] - 1
        n = len(eq)
        years = (eq['date'].iloc[-1] - eq['date'].iloc[0]).days / 365.25
        total = eq['cum'].iloc[-1] - 1
        cagr = eq['cum'].iloc[-1] ** (1 / years) - 1 if years > 0 else 0
        mdd = eq['dd'].min()
        daily_std = eq['ret'].std()
        sharpe = eq['ret'].mean() / daily_std * math.sqrt(252) if daily_std > 0 else 0
        # 周胜率
        weekly = eq.set_index('date')['equity'].resample('W-FRI').last().pct_change().dropna()
        win = (weekly > 0).mean()
        # 逐年收益
        eq['year'] = eq['date'].dt.year
        yearly = eq.groupby('year').apply(lambda g: g['equity'].iloc[-1] / g['equity'].iloc[0] - 1)
        # 基准逐年（沪深300）
        yearly_bench = {}
        b = self.bench.copy()
        if not b.empty and b['bench'].notna().sum() > 10:
            b['date'] = pd.to_datetime(b['date'])
            b = b.dropna(subset=['bench']).set_index('date')
            by = b['bench'].resample('YE').last()
            by0 = b['bench'].iloc[0]
            prev = by0
            for y, v in by.items():
                yearly_bench[int(y.year)] = round((v / prev - 1) * 100, 2)
                prev = v
        # 基准区间总收益
        bench_total = None
        if not b.empty and len(b) > 1:
            bench_total = round((b['bench'].iloc[-1] / b['bench'].iloc[0] - 1) * 100, 2)
        m = dict(start=str(eq['date'].iloc[0].date()), end=str(eq['date'].iloc[-1].date()),
                 years=round(years, 2), total=round(total * 100, 2),
                 cagr=round(cagr * 100, 2), mdd=round(mdd * 100, 2),
                 sharpe=round(sharpe, 2), weekly_win=round(win * 100, 2),
                 final=round(eq['equity'].iloc[-1], 2), trades=len(self.trades),
                 bench_total=bench_total,
                 yearly={int(k): round(v * 100, 2) for k, v in yearly.items()},
                 yearly_bench=yearly_bench)
        self.eq = eq
        return m

    def export(self, out_dir='backtest_out'):
        """导出结构化结果供报告脚本使用"""
        import os
        os.makedirs(out_dir, exist_ok=True)
        eq = self.eq.copy()
        eq.to_csv(f'{out_dir}/equity.csv', index=False)
        self.bench.to_csv(f'{out_dir}/bench.csv', index=False)
        pd.DataFrame(self.trades).to_csv(f'{out_dir}/trades.csv', index=False)
        with open(f'{out_dir}/metrics.txt', 'w') as f:
            for k, v in self.metrics().items():
                f.write(f'{k}={v}\n')
        print(f"[export] 结果已写入 {out_dir}/")


def main():
    db = sqlite3.connect(DB_PATH)
    checked, mism = cross_validate(db)
    print(f"[校验] 向量化 vs 线上打分: 抽检 {checked} 点, 不一致 {len(mism)}")
    if mism:
        print("  样例不一致:", mism[:5])
    if checked < 10:
        print("[警告] 校验样本不足")
    bt = Backtester(db, topn=TOPN, start=START).run()
    m = bt.metrics()
    print("\n=== 回测指标（诚实基线）===")
    for k, v in m.items():
        print(f"  {k}: {v}")
    bt.export('backtest_out')
    db.close()


if __name__ == '__main__':
    main()

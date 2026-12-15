# -*- coding: utf-8 -*-
"""价量背离 7 因子（只读诊断，不进评分/不改档位/不创设买点）

来源：华泰多因子系列之十一「海量技术因子」蒸馏的 Alpha3/13/15/16/44/50/55。
口径严格对齐研报与分享技能：
  - rank  = 横截面分位（在给定标的集内排序，不是全市场分位）
  - corr/cov/ts_* = 对单只股票过去 d 日的时序运算
  - 综合分 = 7 因子当日横截面分位等权平均 ×100
  - 档位  = ≥70 强背离 / 40–70 中等 / <40 弱背离
  - 公式含 -1：价格与成交量不同步（背离）的股票得分更高

VWAP 用真实值 = amount / volume（本库 volume 单位=股、amount 单位=元），
优于分享评估中用 close 代理的做法。

纪律：本模块只输出背离诊断事实，绝不参与 quant_score / 四色档位 / 买点判定。
"""
import bisect
import json
import math

import pandas as pd

import quantdb as qdb

VERSION = 'v1'
FACTOR_KEYS = ['Alpha3', 'Alpha13', 'Alpha15', 'Alpha16', 'Alpha44', 'Alpha50', 'Alpha55']
FACTOR_DESC = {
    'Alpha3':  '-1×corr(rank(OPEN),rank(VOLUME),10)',
    'Alpha13': '-1×rank(cov(rank(CLOSE),rank(VOLUME),5))',
    'Alpha15': '-1×sum(rank(corr(rank(HIGH),rank(VOLUME),3)),3)',
    'Alpha16': '-1×rank(cov(rank(HIGH),rank(VOLUME),5))',
    'Alpha44': '-1×corr(HIGH,rank(VOLUME),5)',
    'Alpha50': '-1×ts_max(rank(corr(rank(VOLUME),rank(VWAP),5)),5)',
    'Alpha55': '-1×corr(rank(%K12),rank(VOLUME),6)',
}
NEED_BARS = 45   # 充足预热，保证 10 日窗口 + 3~5 日嵌套滚动都有值


def _f(x, default=0.0):
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except Exception:
        return default


def _log(msg, cb=None):
    if cb:
        try:
            cb(str(msg))
        except Exception:
            pass


def default_universe(db):
    """默认标的集：自选池 ∪ 最新筛选榜（与用户决策相关）；不足 8 只回退全市场流动性前 120。"""
    codes = set(r[0] for r in db.execute('SELECT code FROM codes'))
    pk = db.execute('SELECT MAX(date) d FROM screen_picks').fetchone()
    pk_date = pk[0] if pk else None   # 兼容 Row 与 tuple 两种连接
    if pk_date:
        codes |= set(r[0] for r in db.execute(
            'SELECT code FROM screen_picks WHERE date=?', (pk_date,)))
    if len(codes) >= 8:
        return sorted(codes)
    rows = db.execute("""
        SELECT code, SUM(amount) amt FROM kline
        WHERE date >= (SELECT MAX(date) FROM kline) AND amount > 0
        GROUP BY code ORDER BY amt DESC LIMIT 120""").fetchall()
    return [r[0] for r in rows] if rows else sorted(codes)


def _load_panel(db, codes, date, days):
    """面板：每个 code 最近 days 根真实日K（截至 date），含真实 VWAP 与 %K12。"""
    if not codes:
        return pd.DataFrame()
    ph = ','.join('?' * len(codes))
    rows = db.execute(f"""
      SELECT code, date, open, high, low, close, volume, amount
      FROM kline WHERE code IN ({ph}) AND date <= ? AND is_synthetic=0
      ORDER BY date""", tuple(codes) + (date,)).fetchall()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=['code', 'date', 'open', 'high', 'low', 'close', 'volume', 'amount'])
    df = df.groupby('code', group_keys=False).tail(days).reset_index(drop=True)
    for c in ('open', 'high', 'low', 'close', 'volume', 'amount'):
        df[c] = pd.to_numeric(df[c], errors='coerce')
    # 真实 VWAP = amount/volume；无效用 close 兜底
    df['vwap'] = [
        (a / v) if (_f(v) > 0 and _f(a) > 0) else c
        for a, v, c in zip(df['amount'], df['volume'], df['close'])]
    g = df.groupby('code', sort=False)
    df['lo12'] = g['low'].transform(lambda s: s.rolling(12, min_periods=1).min())
    df['hi12'] = g['high'].transform(lambda s: s.rolling(12, min_periods=1).max())
    df['k12'] = ((df['close'] - df['lo12']) / (df['hi12'] - df['lo12']).replace(0, float('nan')) * 100).fillna(50.0)
    return df


def _tcorr(df, a, b, d):
    """分组时序 corr，保持 df 原索引（用 df.loc[s.index,b] 对齐同组行）"""
    return df.groupby('code', sort=False)[a].transform(
        lambda s: s.rolling(d, min_periods=d).corr(df.loc[s.index, b]))


def _tcov(df, a, b, d):
    return df.groupby('code', sort=False)[a].transform(
        lambda s: s.rolling(d, min_periods=d).cov(df.loc[s.index, b]))


def compute(db, codes=None, date=None, progress=None):
    """返回 {date, universe, rows:[{code,name,score,level,factors,ranks}],version}。
    factors=原始值，ranks=当日横截面分位(0~100)。score=7因子分位等权平均×100。"""
    codes = list(codes) if codes else default_universe(db)
    if date is None:
        date = db.execute("SELECT MAX(date) d FROM kline WHERE is_synthetic=0").fetchone()['d']
    log = lambda m: _log(m, progress)

    df = _load_panel(db, codes, date, NEED_BARS)
    if df.empty:
        return dict(date=date, universe=len(codes), rows=[], version=VERSION)

    # 横截面 rank（当日标的集内分位 0~1）
    for src in ('open', 'high', 'close', 'volume', 'vwap', 'k12'):
        df['r_' + src] = df.groupby('date')[src].rank(pct=True)

    f = {}
    f['Alpha3'] = -_tcorr(df, 'r_open', 'r_volume', 10)
    f['Alpha44'] = -_tcorr(df, 'high', 'r_volume', 5)
    f['Alpha55'] = -_tcorr(df, 'r_k12', 'r_volume', 6)
    cov13 = _tcov(df, 'r_close', 'r_volume', 5)
    cov16 = _tcov(df, 'r_high', 'r_volume', 5)
    # Alpha13/16：内层时序 cov → 当日横截面 rank → ×-1
    df['cov13'], df['cov16'] = cov13, cov16
    f['Alpha13'] = -df.groupby('date')['cov13'].rank(pct=True)
    f['Alpha16'] = -df.groupby('date')['cov16'].rank(pct=True)
    # Alpha15：corr(rank(HIGH),rank(VOLUME),3) → 当日横截面 rank → 3日求和 → ×-1
    c15 = _tcorr(df, 'r_high', 'r_volume', 3)
    df['c15'] = c15
    df['rc15'] = df.groupby('date')['c15'].rank(pct=True)
    f['Alpha15'] = -df.groupby('code', sort=False)['rc15'].transform(
        lambda s: s.rolling(3, min_periods=3).sum())
    # Alpha50：corr(rank(VOLUME),rank(VWAP),5) → 当日横截面 rank → 5日内 ts_max → ×-1
    c50 = _tcorr(df, 'r_volume', 'r_vwap', 5)
    df['c50'] = c50
    df['rc50'] = df.groupby('date')['c50'].rank(pct=True)
    f['Alpha50'] = -df.groupby('code', sort=False)['rc50'].transform(
        lambda s: s.rolling(5, min_periods=5).max())

    last = df['date'].max()
    idx = df['date'] == last
    names = {}
    try:
        names = {r['code']: r['name'] for r in db.execute(
            f"SELECT code,name FROM spot WHERE code IN ({','.join('?' * len(codes))})", tuple(codes))}
    except Exception:
        pass

    # 当日每个因子的全票原始值序列，用于综合分位的 bisect
    dist = {k: sorted(f[k][idx].dropna().values) for k in FACTOR_KEYS}
    out = []
    for code in codes:
        sub = df[idx & (df['code'] == code)]
        if sub.empty:
            continue
        i = sub.index[0]
        rv, rf = {}, {}
        for k in FACTOR_KEYS:
            val = f[k].loc[i]
            v = None if pd.isna(val) else round(float(val), 4)
            rv[k] = v
            s = dist[k]
            rf[k] = round(bisect.bisect_left(s, v) / len(s) * 100, 1) if (v is not None and s) else None
        valid = [x for x in rf.values() if x is not None]
        score = round(sum(valid) / len(valid), 1) if valid else None
        level = '强背离' if (score or 0) >= 70 else ('中等背离' if (score or 0) >= 40 else '弱背离')
        out.append(dict(code=code, name=names.get(code, code), score=score, level=level,
                        factors=rv, ranks=rf))

    out.sort(key=lambda r: -(r['score'] or 0))
    log(f'背离因子完成 {len(out)} 只 / 基准日 {last}')
    return dict(date=last, universe=len(codes), rows=out, version=VERSION,
                factor_desc=FACTOR_DESC)


if __name__ == '__main__':
    with qdb.db_ctx() as db:
        import sys
        res = compute(db, codes=sys.argv[1:] or None)
    print(json.dumps({k: res[k] for k in ('date', 'universe', 'version')}, ensure_ascii=False))
    for r in res['rows'][:20]:
        print(f"  {r['code']} {r['name']}: {r['score']} {r['level']} ranks={r['ranks']}")

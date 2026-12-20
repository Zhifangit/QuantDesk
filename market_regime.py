# -*- coding: utf-8 -*-
"""市场环境代理（历史可复现 / 实盘与回测共用）

把原先只存在于 backtest_auction.py 的两个历史函数抽出来，供实盘 screener /
score_and_level / auction 与回测引用同一份代码，避免“温度/大盘实盘一套、回测另一套”。

- market_temp_history(db)：5 项情绪温度（red、zt-dt、maxboard、zbr 反向、amt），
  逐日只用截至当日的历史（expanding 分位）；缺失日期在 proxy_for_date 中按 50 处理。
- mkt_history(db)：大盘环境分 -8~8（炸板率/成交额分位、IF 基差 20 日变化）。
- proxy_for_date(db, date)：取某一交易日（YYYY-MM-DD）的 (temp, mkt)，带按 emo 最新日期缓存。

注意：这是**研究/回测已验证的口径**，与 market_temp.compute（7 项 260 日滚动、含
ext_json 散户情绪）不同。买点/档位闸门统一使用本模块的代理值，保证回测与实盘一致；
market_temp.compute 仍保留用于展示。历史 ext_json 情绪数据缺失，无法逐日还原 7 项口径。
"""
import pandas as pd


def market_temp_history(db):
    """按历史时点算温度分（5 项，逐日输入截至当日历史）。返回 {date: score}。"""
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
    return {str(d)[:10]: round(float(s), 1) for d, s in score.fillna(50.0).items()}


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


_CACHE = {'key': None, 'temp': None, 'mkt': None}


def _ensure_cache(db):
    try:
        row = db.execute('SELECT MAX(date) AS d, COUNT(*) AS n FROM emo_daily').fetchone()
        key = (str(row['d']), int(row['n']))
    except Exception:
        key = None
    if key is not None and _CACHE['key'] == key:
        return
    try:
        t = market_temp_history(db)
        m = mkt_history(db)
    except Exception:
        t, m = {}, {}
    _CACHE.update(key=key, temp=t, mkt=m)


def invalidate():
    """清缓存（测试/重建数据后调用）"""
    _CACHE.update(key=None, temp=None, mkt=None)


def proxy_for_date(db, date):
    """某交易日的历史可复现环境代理 → (temp, mkt)。

    date 取不到 emo_daily 对应行时与回测 _signal_on 的默认一致：temp=50.0、mkt=0.0。
    """
    _ensure_cache(db)
    d = str(date or '')[:10]
    temp = float((_CACHE['temp'] or {}).get(d, 50.0))
    mkt = float((_CACHE['mkt'] or {}).get(d, 0.0))
    return temp, mkt

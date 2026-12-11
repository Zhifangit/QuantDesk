# -*- coding: utf-8 -*-
"""数据层 v2：新浪日K + 东财/腾讯补当日 bar + 复权口径统一 + 超时保护 + 拆分检测

v1 的问题（评估报告 P0-7 / 工程 P0）
1. 每次同步都先拉全量历史（000001 = 8490 行/1.4s）再本地过滤；重复跑批全部重拉
2. 东财兜底用 adjust=''（不复权）塞进前复权历史，且成交量单位「手」当「股」；
3. patch_today_from_spot 只看 hour>=15、不判交易日、不看快照新鲜度 → 周末/节假日会写假 bar，
   而 sync_code 只插 date>last，假 bar 永不修正
4. ETF 用不复权源 → 588710 三合一拆分后 hi250/pos/atr 全错
5. 所有 akshare 调用无超时，任一挂死会让 /api/run 永久 "已在跑"

v2 做法
- sync_code：`last == 今日` 直接返回（省掉绝大多数重复请求）；抓取后统一归一化拆分跳变；
  当日 bar 用 `INSERT OR REPLACE` 覆盖最近 10 个交易日，使合成/兜底 bar 次日必被真实 bar 覆盖
- 补 bar：交易日 + 快照时间 ≥15:00 双校验，写入 is_synthetic=1
- 归一化：检测单日 |涨跌|>30% 且比例接近 1/2、1/3、2/3… 的拆分日，向前缩放价格、反向缩放成交量
- 超时：_call(fn, timeout) 包一层，超时抛异常而不是无限等
"""
import datetime
import threading

import quantdb as qdb

ETF_PREFIX = ('51', '56', '58', '50', '15', '16', '52')
SPLIT_RATIOS = (1 / 2, 1 / 3, 2 / 3, 1 / 4, 3 / 4, 1 / 5, 2 / 5, 3 / 5, 4 / 5, 1 / 10,
                # v3：10送3(0.769)/10送2(0.833) 原先落在"正常波动"窗口里，漏检
                0.769, 0.833, 1.25, 1.2)

_SPLIT_BADGE = {}


def market_prefix(code):
    """代码 → 交易所前缀（sh/sz/bj），三处调用统一走这里

    v3 修：原实现把 920/8xx/4xx 归到 sz 或 sh，导致北交所标的拉到错误行情；
    同时 5xx（沪市 ETF/LOF）在 sync_ext 里被当成 sz。
    """
    c = str(code or '')
    if c.startswith('920'):
        return 'bj'
    if c.startswith(('6', '5', '11', '13', '900')):
        return 'sh'
    if c.startswith(('8', '4', '92')):
        return 'bj'
    return 'sz'


def _market_prefix(code):
    return market_prefix(code)


def _call(fn, timeout=25, *a, **kw):
    """给没有 timeout 参数的 akshare 调用加超时（超时抛 TimeoutError，线程泄漏可接受）"""
    box = {}

    def run():
        try:
            box['v'] = fn(*a, **kw)
        except Exception as e:
            box['e'] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise TimeoutError(f'{getattr(fn, "__name__", "call")} 超时 {timeout}s')
    if 'e' in box:
        raise box['e']
    return box.get('v')


def is_trading_day(d):
    """交易日判断：统一委托 quantdb.is_trading_day（含 2026 农历/调休休市日）。

    v3 审计修（P2-5）：旧版本自带一套只含固定公历假日的日历，与 quantdb 版对同一天
    给出相反答案（农历假日这里算交易日、那边算休市）→ backfill/patch/东财兜底空跑。
    """
    if isinstance(d, str):
        try:
            d = datetime.date.fromisoformat(d[:10])
        except Exception:
            return False
    return qdb.is_trading_day(d)


# ---------------- 复权/拆分归一化 ----------------
def normalize_splits(rows, code=None):
    """检测拆分型跳变（|r-1|>30% 且 r 接近简单比例），把跳变日之前的行按累计因子缩放。

    ETF 份额折算（如 588710 在 2026-08-17 3.16→1.114）用不复权源时表现为 -65% 假暴跌，
    会把 MA/ATR/52周位置全部拉歪。这里用"向前缩放"把历史段改成同口径。
    rows: list[dict] 按日期升序，原地返回新列表
    """
    if not rows or len(rows) < 2:
        return rows
    # v3：按板块区分「正常波动窗口」，否则 10送3(0.769) 会被 0.70~1.30 当成正常波动漏检；
    # 同时 20cm/30cm 板块的 ±20%/±30% 是合法波动，不能被误判成拆分。
    _c = str(code or '')
    if _c[:2] in ('30', '68'):
        _lim = 0.20
    elif _c[:3] == '920' or _c[:1] in ('4', '8'):
        _lim = 0.30
    else:
        _lim = 0.10
    out = [dict(r) for r in rows]
    factors = [1.0] * len(out)
    for i in range(1, len(out)):
        a, b = out[i - 1]['close'], out[i]['close']
        if not a or not b or a <= 0 or b <= 0:
            continue
        r = b / a
        if (1 - _lim) <= r <= (1 + _lim):   # 板块涨跌停范围内的正常波动，不是拆分
            continue
        best = min(SPLIT_RATIOS, key=lambda x: abs(r - x))
        if abs(r - best) > 0.03:      # 只接受贴近标准拆分比例（10送X/10转X）的跳变
            continue
        for j in range(i):
            factors[j] *= r
    changed = any(abs(f - 1.0) > 1e-9 for f in factors)
    if not changed:
        return out
    for i, (row, fac) in enumerate(zip(out, factors)):
        if abs(fac - 1.0) < 1e-9:
            continue
        for k in ('open', 'high', 'low', 'close'):
            if row.get(k):
                row[k] = round(row[k] * fac, 4)
        if row.get('volume'):
            row['volume'] = row['volume'] / fac
        # v3 审计修（P2-4）：成交额是换手金额、拆分下为不变量，不应随 fac 缩放；
        # 旧版连 amount 一起除会虚高历史成交额，污染 screen_amount_min 过滤与量能口径。
    return out


def check_split_anomalies(db, limit=250):
    """数据体检：关注池内近 limit 根仍存在的 >30% 未复权跳变

    v2.2：
    - 只查关注池（自选 ∪ 最新筛选 ∪ 近 10 日结论 ∪ ETF）——RS 全域扩到 5000+ 只后，
      全库扫描会把新股上市首日、长期停牌复牌、退市整理都误报成"未复权"
    - 跳过上市前 4 根与相邻间隔 >10 天（停牌复牌）的跳变
    """
    out = []
    today = datetime.date.today().isoformat()
    universe = {r['code'] for r in db.execute('SELECT code FROM codes')}
    try:
        universe |= {r['code'] for r in db.execute(
            'SELECT code FROM screen_picks WHERE date=(SELECT MAX(date) FROM screen_picks)')}
        universe |= {r['code'] for r in db.execute(
            "SELECT DISTINCT code FROM conclusions WHERE date>=date(?, '-10 day')", (today,))}
    except Exception:
        pass
    if not universe:
        universe = {r['code'] for r in db.execute('SELECT code FROM kline GROUP BY code')}
    for code in sorted(universe):
        rows = db.execute('SELECT date,close,is_synthetic FROM kline WHERE code=? '
                          'AND close>0 ORDER BY date DESC LIMIT ?', (code, limit)).fetchall()
        rows = list(reversed([dict(x) for x in rows]))
        for i in range(4, len(rows)):      # 跳过上市初期 4 根
            a, b = rows[i - 1]['close'], rows[i]['close']
            if not (a and b):
                continue
            try:                            # 长停牌复牌不算复权错误
                d0 = datetime.date.fromisoformat(str(rows[i - 1]['date'])[:10])
                d1 = datetime.date.fromisoformat(str(rows[i]['date'])[:10])
                if (d1 - d0).days > 10:
                    continue
            except Exception:
                pass
            if b / a > 1.30 or b / a < 0.70:
                out.append((code, rows[i]['date'], round((b / a - 1) * 100, 1)))
    return out


# ---------------- 抓取 ----------------
def fetch_kline_sina(code, category='stock', timeout=30):
    """返回 list[dict]，按日期升序"""
    import akshare as ak
    sym = _market_prefix(code) + code
    if category == 'etf':
        df = _call(ak.fund_etf_hist_sina, timeout, symbol=sym)
    else:
        df = _call(ak.stock_zh_a_daily, timeout, symbol=sym, adjust='qfq')
    if df is None or len(df) == 0:
        return []
    df = df.rename(columns=str.lower)
    rows = []
    for r in df.itertuples(index=False):
        d = str(r.date)[:10]
        try:
            rows.append(dict(date=d, open=float(r.open), high=float(r.high),
                             low=float(r.low), close=float(r.close),
                             volume=float(r.volume or 0),
                             amount=float(getattr(r, 'amount', 0) or 0)))
        except Exception:
            continue
    return rows


TENCENT_KLINE = ('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'
                  '?param={sym},day,,,{n},qfq')


def fetch_kline_tencent(code, count=400, timeout=15):
    """腾讯轻量日K：一次只取 count 根前复权日线（约 27KB / 0.3s）

    用于 RS 全市场百分位这类"只要收盘序列、不需要全历史"的场景；
    量单位是手，这里 ×100 转股；该接口不返回成交额，amount 记 0
    （RS 只用收盘价；这些标的若日后进入自选，sync_code 会用新浪全量覆盖）。
    """
    import json as _json
    import urllib.request as _ur
    sym = market_prefix(code) + code
    req = _ur.Request(TENCENT_KLINE.format(sym=sym, n=int(count)),
                      headers={'User-Agent': 'Mozilla/5.0'})
    raw = _ur.urlopen(req, timeout=timeout).read().decode('utf-8', 'ignore')
    d = _json.loads(raw)
    blk = (d.get('data') or {}).get(sym) or {}
    arr = blk.get('qfqday') or blk.get('day') or []
    rows = []
    for r in arr:
        try:
            rows.append(dict(date=str(r[0])[:10], open=float(r[1]), close=float(r[2]),
                             high=float(r[3]), low=float(r[4]),
                             volume=float(r[5]) * 100 if len(r) > 5 else 0.0, amount=0.0))
        except Exception:
            continue
    rows.sort(key=lambda x: x['date'])
    return rows


def fetch_kline_fast(code, category='stock', count=400, timeout=15):
    """优先腾讯（轻量），失败回退新浪全历史尾部"""
    try:
        rows = fetch_kline_tencent(code, count=count, timeout=timeout)
        if rows:
            return rows[-count:]
    except Exception:
        pass
    return fetch_kline_sina(code, category, timeout=timeout)[-count:]


def sync_code(db, code, category='stock', full=False, timeout=30):
    """增量同步一只标的的日K。返回 (新增/覆盖条数, 最新日期)

    v2：
    - 若本地今日 bar 已是「15:05 后写入的完整 bar」→ 直接返回；否则重新拉取覆盖
      （v2.1：盘中写入的部分 bar 不得冻结，否则盘后批也拿它当收盘）
    - 覆盖最近 10 个交易日（修正合成 bar / 兜底 bar），不再只追加 date>last
    - ETF 与个股统一做拆分归一化
    """
    now = datetime.datetime.now()
    today = now.date().isoformat()
    last = None if full else qdb.last_kline_date(db, code)
    # v2.3 自愈：库里已有 last 时走增量，只会补「date>last + 最近 10 个交易日」。
    # 一旦库里先落了 1 根（如筛选阶段写入的当日 bar），last 即非空，增量就永远只补到 10 根，
    # 历史再也补不回来——2026-12-10 实测 600036 招商银行等 8 只全是 10 根，
    # 跑批一律报「K线不足 60 根，跳过」。这里对残缺数据强制转全量。
    if last and not full:
        try:
            have = db.execute('SELECT COUNT(*) FROM kline WHERE code=?', (code,)).fetchone()[0]
        except Exception:
            have = 60
        if have < 60:
            last = None
    # v2.2 早退条件（修跨零点/盘前对 300 只全量重拉 90s 的浪费）：
    # ① last 已达到「当前应存在的最近交易日」且是完整 bar → 跳过
    # ② 或 last 就是今天、且该 bar 是 15 分钟内的增量（盘中重复调用不重复拉）
    target = qdb.latest_bar_target(now)
    if last and last >= target:
        if qdb.is_bar_final(db, code, last):
            return 0, last
        ts = qdb.bar_synced_at(db, code, last)
        if ts:
            try:
                age_s = (now - datetime.datetime.fromisoformat(ts)).total_seconds()
            except Exception:
                age_s = 1e9
            if age_s < 900:      # 15 分钟内刚拉过 → 够新
                return 0, last
    raw = fetch_kline_sina(code, category, timeout=timeout)
    rows = normalize_splits(raw, code)
    # v3 修：若复权归一化改变了历史段（拆分/除权），必须全量重写，否则历史基准与当日不一致
    _hist_changed = False
    try:
        if raw and rows and len(raw) == len(rows):
            _hist_changed = any(
                abs((a.get('close') or 0) - (b.get('close') or 0)) > 1e-6
                for a, b in zip(raw, rows))
    except Exception:
        _hist_changed = False
    n = 0
    if rows:
        if _hist_changed:
            n = qdb.save_kline(db, code, rows, synthetic=0)   # 复权基准变了 → 全量重写
            last = rows[-1]['date']
        else:
            # 只 upsert 最近 10 个交易日 + 新增日期（v1 只插 date>last，合成 bar 永不被覆盖）
            tail = rows[-10:]
            tail_dates = {r['date'] for r in tail}
            adds = [r for r in rows if (not last or r['date'] > last) or r['date'] in tail_dates]
            if adds:
                n = qdb.save_kline(db, code, adds, synthetic=0)
                last = adds[-1]['date']
    # 东财兜底补当日（仅当新浪没有今日 bar 时）
    if category != 'etf' and (not last or last < today) and is_trading_day(today):
        try:
            import akshare as ak
            # v3 审计修（P2-18）：旧版硬编码 '20260101'，跨年时新票漏历史。改为动态取两年前。
            start = (last or (datetime.date.today() - datetime.timedelta(days=730)).strftime('%Y%m%d'))
            df = _call(ak.stock_zh_a_hist, timeout, symbol=code, period='daily',
                       start_date=start.replace('-', ''), end_date=today.replace('-', ''), adjust='qfq')
            adds = []
            if df is not None and len(df):
                for r in df.rename(columns=str.lower).itertuples(index=False):
                    d = str(getattr(r, '日期'))[:10]
                    if last and d <= last:
                        continue
                    adds.append(dict(date=d, open=float(r.开盘), high=float(r.最高),
                                     low=float(r.最低), close=float(r.收盘),
                                     volume=float(r.成交量) * 100,      # 东财是「手」→「股」
                                     amount=float(r.成交额)))
            if adds:
                qdb.save_kline(db, code, adds, synthetic=0)
                last = adds[-1]['date']
                n += len(adds)
        except Exception:
            pass
    return n, last


def sync_watchlist(db, codes=None):
    """批量同步；单只失败不阻塞。返回 {code: (新增条数, 最新日期)}"""
    wl = [dict(c) for c in qdb.watchlist(db)]
    if codes is not None:
        wl = [c for c in wl if c['code'] in set(codes)]
    out = {}
    for c in wl:
        code = c['code']
        cat = c['category'] or ('etf' if code.startswith(ETF_PREFIX) else 'stock')
        try:
            out[code] = sync_code(db, code, cat, timeout=20)
        except Exception as e:
            out[code] = (-1, str(e)[:80])
    return out


def sync_rs_universe(db, timeout=20, workers=8):
    """批量补 RS 固定清单（rs_universe.txt）的日K，保证 rs_rating 全域完整、跨实例可复现。
    增量：sync_code 对已同步且够新的票早退，故首跑后近乎零成本。单只失败不阻塞。"""
    import factors
    from concurrent.futures import ThreadPoolExecutor
    uni = factors.rs_universe_codes()
    if not uni:
        return 0

    def _one(cd):
        try:
            return sync_code(db, cd, 'stock', timeout=timeout)
        except Exception:
            return (-1, None)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(_one, uni))
    return len(uni)


def backfill_watch(db, timeout=20):
    """关注池当日K线回填（老大 12-09 体检红灯案）：
    关注池 = codes ∪ 最新筛选 ∪ 近10日结论；缺当日 bar 的标的先拉新浪真实部分bar
    （ETF 走 fund_etf_hist_sina），失败则盘中用快照合成。返回回填只数。"""
    import quantdb as qdb
    now = datetime.datetime.now()
    today = now.date().isoformat()
    if not is_trading_day(today):
        return 0
    # v2.2：目标交易日不是今天（凌晨/盘前/周末）→ 没有可回填的当日数据，直接退出
    if qdb.latest_bar_target(now) != today:
        return 0
    watch = {r['code'] for r in db.execute('SELECT code FROM codes')}
    watch |= {r['code'] for r in db.execute(
        'SELECT code FROM screen_picks WHERE date=(SELECT MAX(date) FROM screen_picks)')}
    watch |= {r['code'] for r in db.execute(
        "SELECT DISTINCT code FROM conclusions WHERE date>=date(?, '-10 day')", (today,))}
    n = 0
    lt = qdb.latest_trade_date(db)
    for c in sorted(watch):
        if lt and qdb.is_bar_final(db, c, lt):
            continue
        # v3 审计修（P2-6）：旧前缀集 ('58','56','15','18') 与模块顶 ETF_PREFIX 不一致，
        # 50/51/52/16 开头的 ETF 被当个股拉失败；'18' 根本不是 ETF 前缀。
        cat = 'etf' if c.startswith(ETF_PREFIX) else 'stock'
        try:
            rows = fetch_kline_sina(c, category=cat, timeout=timeout)
            if rows and rows[-1]['date'] == today:
                qdb.save_kline(db, c, rows[-1:])
                n += 1
                continue
        except Exception:
            pass
        # v4：腾讯兜底——新浪失败或返回不含当日 bar（如 ETF 588710 新浪侧缺当日）时，
        # 用 fetch_kline_tencent 取最近 10 根前复权日线；若有当日 bar 则写入并计数。
        try:
            trows = fetch_kline_tencent(c, count=10)
            if trows and trows[-1]['date'] == today:
                qdb.save_kline(db, c, trows[-1:])
                n += 1
                continue
        except Exception:
            pass
        # v2.1：已有当日 bar（哪怕未完成）就不要用 O=H=L=C 的快照合成去覆盖它——
        # 收盘后由 finalize_today_from_tencent 定稿；只有完全缺失才合成。
        if db.execute('SELECT 1 FROM kline WHERE code=? AND date=?', (c, today)).fetchone():
            continue
        try:   # 盘中兑底：快照合成
            now = datetime.datetime.now()
            if (now.hour, now.minute) >= (9, 30):
                row = db.execute('SELECT * FROM spot WHERE code=? AND price>0', (c,)).fetchone()
                if row:
                    qdb.save_kline(db, c, [dict(
                        date=today, open=float(row['price']), high=float(row['price']),
                        low=float(row['price']), close=float(row['price']),
                        volume=float(row['amount'] or 0) / float(row['price']) if row['price'] else 0.0,
                        amount=float(row['amount'] or 0))], synthetic=1)
                    n += 1
        except Exception:
            pass
    return n


def patch_today_from_spot(db, codes=None):
    """日K缺当日时用快照收盘价补一根合成 bar（仅"参考口径"，标记 is_synthetic=1）

    v2 门禁：交易日 + 快照时间 ≥15:05 + 快照是当日；不再出现"周末点一次跑批就永久多一根假 bar"
    """
    now = datetime.datetime.now()
    today = now.date().isoformat()
    if not is_trading_day(today):
        return 0
    if (now.hour, now.minute) < (15, 5):
        return 0
    s = db.execute('SELECT MAX(ts) FROM spot').fetchone()
    ts = s[0] if s else None
    if not ts:
        return 0
    try:
        ts_dt = datetime.datetime.fromisoformat(ts)
    except Exception:
        return 0
    if ts_dt.date().isoformat() != today or (ts_dt.hour, ts_dt.minute) < (14, 55):
        return 0
    if codes is None:
        codes = [c['code'] for c in qdb.watchlist(db)]
        codes += [r['code'] for r in db.execute(
            'SELECT code FROM screen_picks WHERE date=(SELECT MAX(date) FROM screen_picks)')]
        codes = sorted(set(codes))
    n = 0
    for code in codes:
        last = qdb.last_kline_date(db, code)
        if last and last >= today:
            continue
        row = db.execute('SELECT * FROM spot WHERE code=? AND price>0', (code,)).fetchone()
        if not row:
            continue
        qdb.save_kline(db, code, [dict(
            date=today, open=float(row['price']), high=float(row['price']),
            low=float(row['price']), close=float(row['price']),
            volume=float(row['amount'] or 0) / float(row['price']) if row['price'] else 0.0,
            amount=float(row['amount'] or 0))], synthetic=1)
        n += 1
    return n


def sync_eps(db):
    """东财业绩报表批量拉 EPS；报告期从今天倒推，不再硬编码 20260930"""
    total, seen = 0, set()
    today = datetime.date.today()
    periods = []
    for y in (today.year, today.year - 1):
        for md in ('1231', '0930', '0630', '0331'):
            periods.append(f'{y}{md}')
    periods = [p for p in periods if p <= today.strftime('%Y%m%d')][:4]
    for period in periods:
        try:
            import akshare as ak
            df = _call(ak.stock_yjbb_em, 40, date=period)
        except Exception:
            continue
        rows = []
        for r in df.rename(columns=str.lower).itertuples(index=False):
            code = str(getattr(r, '股票代码', '')).zfill(6)
            if not code.isdigit() or code in seen:
                continue
            try:
                e = float(getattr(r, '每股收益', 0) or 0)
            except Exception:
                continue
            seen.add(code)
            rows.append(dict(code=code, eps=e, period=period))
        if rows:
            qdb.save_eps(db, rows)
            total += len(rows)
            if period == periods[0]:
                break
    return total


def sync_ext(db):
    """腾讯行情批量拉 流通市值/换手率/PE（qt.gtimg.cn）"""
    import requests as _rq
    codes = [r['code'] for r in db.execute(
        "SELECT code FROM spot WHERE code LIKE '00%' OR code LIKE '60%' "
        "OR code LIKE '30%' OR code LIKE '68%'").fetchall()]
    if not codes:
        return 0

    def sym(c):
        return market_prefix(c) + c
    rows = []
    B = 60
    for i in range(0, len(codes), B):
        batch = codes[i:i + B]
        try:
            r = _rq.get('https://qt.gtimg.cn/q=' + ','.join(sym(c) for c in batch), timeout=8)
            r.encoding = 'gbk'
        except Exception:
            continue
        for line in r.text.split(';'):
            if '=' not in line:
                continue
            try:
                f = line.split('=')[1].strip('"').split('~')
                if len(f) < 46:
                    continue
                rows.append(dict(code=f[2], float_mv=float(f[44] or 0),
                                 turnover=float(f[38] or 0), pe=float(f[39] or 0)))
            except Exception:
                continue
    if rows:
        db.executemany('INSERT OR REPLACE INTO ext_quote(code,float_mv,turnover,pe) '
                       'VALUES(:code,:float_mv,:turnover,:pe)', rows)
        db.commit()
    return len(rows)


def finalize_today_from_tencent(db, force=False):
    """收盘后把当日 bar 定稿（v2.1）

    背景：新浪日 K 收盘后 17~19 点才更新、东财时好时坏，15:05 跑盘后批时当日 bar 可能仍是
    盘中快照。腾讯 qt.gtimg.cn 在收盘后即给出真实 OHLC+量额，用它把当日 bar 写成完整 bar
    （is_synthetic=0，synced_at=now），保证结论与台账用的是真收盘价。

    返回定稿只数。仅在 15:05 之后执行（force=True 供测试）。
    """
    import requests as _rq
    now = datetime.datetime.now()
    today = now.date().isoformat()
    if not force:
        if not is_trading_day(today) or (now.hour, now.minute) < (15, 5):
            return 0
    # v3 修 P0-9：原 codes 取自「今天已有 bar 的代码」，15:05 时新浪尚未更新当日行 → 空集，
    # 定稿永远空转、最终落到快照合成 bar。改为关注池 ∪ 最新榜单 ∪ 模拟持仓 ∪ 真实持仓。
    codes = set()
    for _sql in ('SELECT code FROM codes', 'SELECT code FROM sim_pos',
                 'SELECT code FROM screen_picks WHERE date=(SELECT MAX(date) FROM screen_picks)'):
        try:
            codes |= {r['code'] for r in db.execute(_sql)}
        except Exception:
            pass
    try:
        _raw = qdb.get_setting(db, 'holdings') or ''
        codes |= {x.strip() for x in str(_raw).replace('，', ',').split(',') if x.strip()}
    except Exception:
        pass
    # v3 审计修（P1-1）：旧过滤只留 00/60/30/68，把 ETF（588710 等 5xx）与北交所排除在
    # 定稿之外 → ETF 当日 bar 每次盘后批必然走不到腾讯定稿。改为全量 6 位码 + market_prefix。
    codes = sorted(c for c in codes if c and len(c) == 6 and c.isdigit())
    if not codes:
        return 0
    ts = now.isoformat(timespec='seconds')
    n = 0
    B = 60
    for i in range(0, len(codes), B):
        batch = codes[i:i + B]
        url = 'http://qt.gtimg.cn/q=' + ','.join(market_prefix(c) + c for c in batch)
        try:
            raw = _rq.get(url, timeout=10).text
        except Exception:
            continue
        for line in raw.split(';'):
            if '=' not in line:
                continue
            try:
                f = line.split('=', 1)[1].strip('"').split('~')
                if len(f) < 40:
                    continue
                code = f[2]
                o, hi, lo, cl = float(f[5]), float(f[33]), float(f[34]), float(f[3])
                if not (o > 0 and cl > 0 and hi >= max(o, cl) and lo <= min(o, cl)):
                    continue
                vol = float(f[36]) * 100 if f[36] else None
                amt = float(f[37]) * 1e4 if f[37] else None
                sets = 'open=?,high=?,low=?,close=?,is_synthetic=0,synced_at=?'
                args = [o, hi, lo, cl, ts]
                if vol:
                    sets += ',volume=?'
                    args.append(vol)
                if amt:
                    sets += ',amount=?'
                    args.append(amt)
                # v3 审计修（P1-1）：旧实现只 UPDATE——当日行缺失（回填失败/spot 为空）时命中 0 行
                # 静默跳过，定稿空转。改为 INSERT ON CONFLICT，缺失行直接插入。
                # 注意 INSERT 列序与 UPDATE SET 序不同：插入值按 (code,date,OHLC,syn,ts[,vol][,amt]) 排。
                ins_cols = 'code,date,open,high,low,close,is_synthetic,synced_at'
                ins_ph = '?,?,?,?,?,?,0,?'
                ins_args = [code, today, o, hi, lo, cl, ts]
                if vol:
                    ins_cols += ',volume'
                    ins_ph += ',?'
                    ins_args.append(vol)
                if amt:
                    ins_cols += ',amount'
                    ins_ph += ',?'
                    ins_args.append(amt)
                cur = db.execute(
                    f'INSERT INTO kline({ins_cols}) VALUES({ins_ph}) '
                    f'ON CONFLICT(code,date) DO UPDATE SET {sets}',
                    ins_args + args)
                n += cur.rowcount
            except Exception:
                continue
    db.commit()
    return n


_LAST_SNAP = {'ts': 0.0, 'tag': ''}
_SNAP_MAP_CACHE = {'ts': 0.0, 'map': None}


def spot_map_cached(db, ttl=60):
    """全市场快照的进程内缓存读取（v4/A4）：竞价/再评估/重筛共用，避免一次页面加载拉两遍全市场。

    读 spot 表（刚被 spot_snapshot 刷过）；表内无数据或过期则现拉一次。返回 {code:{price,pct,amount}}。
    """
    import time as _t
    c = _SNAP_MAP_CACHE
    if c['map'] and (_t.time() - c['ts']) < ttl:
        return c['map']
    # v3 审计修（P2-7）：读表前校验 spot 新鲜度——表非空但陈旧（隔夜数据）时不能当新鲜返回。
    # 数据日须等于「当前应存在的最近交易日」，且写入时钟须在今日。
    rows = []
    try:
        _fr = db.execute('SELECT MAX(ts) ts, MAX(data_date) dd FROM spot').fetchone()
        _want = qdb.latest_bar_target()
        if _fr and _fr['ts'] and _fr['dd'] == _want \
                and str(_fr['ts'])[:10] == datetime.date.today().isoformat():
            rows = db.execute('SELECT code,price,pct,amount FROM spot WHERE price>0').fetchall()
    except Exception:
        rows = []
    m = {r['code']: dict(price=float(r['price'] or 0), pct=float(r['pct'] or 0),
                         amount=float(r['amount'] or 0)) for r in rows}
    if m:
        c.update({'ts': _t.time(), 'map': m})
        return m
    # 表空/异常 → 现拉一次并回填缓存
    try:
        import akshare as ak
        df = _call(ak.stock_zh_a_spot, 40).rename(columns=str.lower)
        m = {}
        for r in df.itertuples(index=False):
            raw = str(getattr(r, '代码', '') or '')
            code = raw[2:8] if raw[:2] in ('sh', 'sz', 'bj') else raw[:6]
            if not (len(code) == 6 and code.isdigit()):
                continue
            try:
                m[code] = dict(price=float(getattr(r, '最新价', 0) or 0),
                               pct=float(getattr(r, '涨跌幅', 0) or 0),
                               amount=float(getattr(r, '成交额', 0) or 0))
            except Exception:
                continue
        c.update({'ts': _t.time(), 'map': m})
        return m
    except Exception:
        return c['map'] or {}


def _snap_tag():
    """快照时段标签：同一交易日 + 同一时段才可复用（v4/P2-5：凌晨隔夜快照
    不能在开盘后被当作新鲜数据；跨时段必须强制刷新）"""
    now = datetime.datetime.now()
    h = now.hour
    sess = 'pre' if h < 9 else 'am' if h < 11 else 'noon' if h < 13 else 'pm' if h < 15 else 'night'
    return f'{now.date().isoformat()}|{sess}'


def spot_cleanup_stale(db):
    """清掉 spot 中 data_date 落后于最新 data_date 的过期行（如前一日残留、未被当日覆盖）。

    在 spot_snapshot 成功写入后调用；异常吞掉，不影响快照刷新。
    """
    try:
        db.execute('DELETE FROM spot WHERE data_date < (SELECT MAX(data_date) FROM spot)')
        db.commit()
    except Exception:
        pass


def spot_snapshot(db, timeout=45, min_interval=0):
    """全市场实时快照（新浪），入库 spot 表

    min_interval>0 时：距上次成功快照不足该秒数**且同时段同交易日**则直接复用，返回 0（v2.1 去重）
    """
    import time as _time
    tag = _snap_tag()
    if min_interval and _LAST_SNAP['tag'] == tag and (_time.time() - _LAST_SNAP['ts'] < min_interval):
        return 0
    import akshare as ak
    df = _call(ak.stock_zh_a_spot, timeout)
    df = df.rename(columns=str.lower)
    ts = datetime.datetime.now().isoformat(timespec='seconds')
    data_date = None
    try:
        data_date = qdb.latest_bar_target(datetime.datetime.now())
    except Exception:
        pass
    rows = []
    for r in df.itertuples(index=False):
        raw = str(getattr(r, '代码', '') or getattr(r, 'code', '')).strip()
        code = raw[2:8] if raw[:2] in ('sh', 'sz', 'bj') else raw[:6]
        # v2.2：只接受 6 位数字代码（历史版本把 'sh601899' 截成 'sh6018' 留下 102 行幽灵码）
        if not (len(code) == 6 and code.isdigit()):
            continue
        try:
            rows.append(dict(code=code, name=str(getattr(r, '名称', '')),
                             price=float(getattr(r, '最新价', 0) or 0),
                             pct=float(getattr(r, '涨跌幅', 0) or 0),
                             amount=float(getattr(r, '成交额', 0) or 0), ts=ts,
                             data_date=data_date))
        except Exception:
            continue
    db.executemany('INSERT OR REPLACE INTO spot(code,name,price,pct,amount,ts,data_date) '
                   'VALUES(:code,:name,:price,:pct,:amount,:ts,:data_date)', rows)
    try:   # 清掉非 6 位数字的历史幽灵码，避免污染候选池/统计
        db.execute("DELETE FROM spot WHERE code NOT GLOB '[0-9][0-9][0-9][0-9][0-9][0-9]'")
    except Exception:
        pass
    db.commit()
    try:   # v4：清掉 data_date 过期的残留行（异常吞掉，不影响刷新）
        spot_cleanup_stale(db)
    except Exception:
        pass
    _LAST_SNAP['ts'] = _time.time()
    _LAST_SNAP['tag'] = tag
    return len(rows)

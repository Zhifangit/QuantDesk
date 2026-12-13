# -*- coding: utf-8 -*-
"""格隆汇·暗盘魔方 + A股行业板块"""
import datetime
import json
import re
import threading
import urllib.request

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                    'Chrome/131 Safari/537.36'}
COL_URL = 'https://m.guruhk.com/column/3265049'
BASALT_URL = 'http://127.0.0.1:8080/v1/chat/completions'
MODEL = 'qwen4-35b-a3b'

_IND_CACHE = {'key': None, 'pcts': None, 'rows': None, 'lock': threading.Lock()}


def _get(url, timeout=15):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA),
                                  timeout=timeout).read().decode('utf-8', 'ignore')


def _list_articles(col_html):
    out = []
    for m in re.finditer(
            r'<a href="/p/(\d+)"[^>]*jump.*?title"><span[^>]*>(.*?)</span></p>'
            r'<p class="[^"]*tag-nick-time"><span[^>]*>(.*?)</span>',
            col_html, re.S):
        out.append((m.group(1), re.sub(r'<[^>]+>', '', m.group(2)).strip(), m.group(3).strip()))
    return out


def _unescape(s):
    """只对真正的 \\uXXXX 转义做解码，避免中文正文被 latin-1 洗成乱码"""
    if not s or '\\u' not in s:
        return s
    try:
        return s.encode('utf-8').decode('unicode_escape')
    except Exception:
        try:
            return json.loads('"' + s.replace('"', '\\"') + '"')
        except Exception:
            return s


def _article_text(aid):
    html = _get(f'https://m.guruhk.com/p/{aid}')
    title = ''
    m = re.search(r'<title[^>]*>(.*?)</title>', html, re.S)
    if m:
        title = re.sub(r'<[^>]+>', '', m.group(1)).strip()
    desc = ''
    m = re.search(r'<meta name="description" content="(.*?)"', html, re.S)
    if m:
        desc = m.group(1)
    body = ''
    m = re.search(r'"articleBody"\s*:\s*"(.*?)"\s*[,}]', html, re.S)
    if m:
        body = _unescape(m.group(1))
    if len(body) < 200:
        txt = re.sub(r'<script.*?</script>', ' ', html, flags=re.S)
        txt = re.sub(r'<style.*?</style>', ' ', txt, flags=re.S)
        txt = re.sub(r'<[^>]+>', ' ', txt)
        txt = re.sub(r'\s+', ' ', txt)
        i = txt.find(title[:12]) if title else -1
        body = txt[i:i + 4000] if i >= 0 else txt[:4000]
    return title, desc, body[:4000]


def _basalt_digest(title, desc, body):
    prompt = (
        f'你是盘前情报员。从下面这篇「暗盘魔方」文章中提取JSON（不要输出其他文字）：\n'
        f'{{"overnight": "外盘/暗盘一句话","sectors_up": ["领涨板块或个股+涨幅"],'
        f'"sectors_down": ["领跌+跌幅"],"events": ["宏观/政策事件"],'
        f'"ashare": "对A股当日启示一句话(含A股板块涨跌细节)","sentiment": 0到100的整数,'
        f'"us_boards": [{{"name":"存储","pct":3.19}}]}}\n\n'
        f'us_boards要求：美股主要板块/赛道涨跌榜8~16条(领跌pct为负,只填文中出现的)\n\n'
        f'标题：{title}\n摘要：{desc}\n正文：{body[:2800]}')
    # URL/模型走 basalt_brain 多通道配置（llm_config.json > 环境变量 > 默认）。
    try:
        from basalt_brain import BASALT_URL as _BURL, MODEL as _BMODEL, _extract_json as _xj
    except Exception:
        _BURL, _BMODEL, _xj = BASALT_URL, MODEL, None
    payload = json.dumps({'model': _BMODEL, 'temperature': 0.2, 'max_tokens': 900,
                          'messages': [{'role': 'user', 'content': prompt}]}).encode()
    req = urllib.request.Request(_BURL, data=payload,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        resp = json.loads(r.read())
    txt = resp['choices'][0]['message']['content']
    # 复用 basalt_brain 稳健 JSON 提取（raw_decode 逐个 { 尝试）。
    d = _xj(txt) if _xj else None
    if d is None:
        m = re.search(r'\{.*\}', txt, re.S)
        if not m:
            raise ValueError('basalt 未返回 JSON')
        d = json.loads(m.group(0))
    if not isinstance(d, dict):
        raise ValueError('digest 不是对象')
    return json.dumps(d, ensure_ascii=False)


def _stage_article(aid, title):
    """抓文章 + basalt 提炼 → (aid, date, title, desc, digest)；提炼失败降级为摘要。两处调用统一走这里。"""
    try:
        atitle, desc, body = _article_text(aid)
    except Exception:
        atitle, desc, body = title, '', ''
    try:
        digest = _basalt_digest(atitle or title, desc, body)
    except Exception:
        digest = json.dumps({'overnight': desc}, ensure_ascii=False)
    return (aid, datetime.date.today().isoformat(), atitle or title, desc, digest)


def sync(db, max_new=2):
    """拉专栏 → 新文章入库 + basalt 提炼。返回处理条数（失败不影响已入库数据）"""
    col = _get(COL_URL)
    arts = _list_articles(col)
    n = 0
    for aid, title, tlabel in arts:
        if db.execute('SELECT 1 FROM gelhon_daily WHERE aid=?', (aid,)).fetchone():
            continue
        aid2, d, atitle, desc, digest = _stage_article(aid, title)
        db.execute(
            'INSERT OR REPLACE INTO gelhon_daily(aid,date,title,time_label,summary,digest,synced_at) '
            'VALUES(?,?,?,?,?,?,?)',
            (aid2, d, atitle, tlabel, desc, digest,
             datetime.datetime.now().isoformat(timespec='seconds')))
        n += 1
        if n >= max_new:
            break
    db.commit()
    return n


def refetch(db, n=8):
    """重拉最近 n 篇：先抓齐再替换（v1 先删后抓，一次网络抖动就清空历史）"""
    try:
        col = _get(COL_URL)
        arts = _list_articles(col)[:n]
    except Exception:
        return 0
    staged = []
    for aid, title, tlabel in arts:
        aid2, d, atitle, desc, digest = _stage_article(aid, title)
        staged.append((aid2, d, atitle, tlabel, desc,
                       digest, datetime.datetime.now().isoformat(timespec='seconds')))
    if not staged:
        return 0
    db.execute('DELETE FROM gelhon_daily')
    db.executemany('INSERT OR REPLACE INTO gelhon_daily(aid,date,title,time_label,summary,'
                   'digest,synced_at) VALUES(?,?,?,?,?,?,?)', staged)
    db.commit()
    return len(staged)


def _latest_kline_date(db):
    """K 线最新数据日（板块数据打标签的统一口径），无则 None。两处调用统一走这里。"""
    try:
        _lt = db.execute('SELECT MAX(date) FROM kline').fetchone()[0]
        if _lt:
            return str(_lt)[:10]
    except Exception:
        pass
    return None


def _write_ind_daily(db, today, rows, mapper):
    """ind_daily 批量写入（两个数据源共用）；mapper: row → (name,pct,net_in,up,dn,leader)。两处调用统一走这里。"""
    n = 0
    for _, r in rows.iterrows():
        name, pct, net, up, dn, lead = mapper(r)
        db.execute(
            'INSERT OR REPLACE INTO ind_daily(date,name,pct,net_in,up_cnt,dn_cnt,leader) '
            'VALUES(?,?,?,?,?,?,?)',
            (today, name, pct, net, up, dn, lead))
        n += 1
    return n


def sync_industry(db):
    """A股行业板块涨跌（同花顺90板块，新浪49板块兜底）→ ind_daily"""
    # 板块数据用 K 线最新数据日打标签（不用日历今天）。
    today = _latest_kline_date(db) or datetime.date.today().isoformat()
    try:
        import akshare as ak
        import datalayer
        df = datalayer._call(ak.stock_board_industry_summary_ths, 30)
        n = _write_ind_daily(db, today, df, lambda r: (
            str(r.get('板块', '')), _f(r.get('涨跌幅')), _f(r.get('净流入')),
            _i(r.get('上涨家数')), _i(r.get('下跌家数')), str(r.get('领涨股', '') or '')))
        db.commit()
        _IND_CACHE['key'] = None
        return n
    except Exception:
        pass
    try:
        import akshare as ak
        df = ak.stock_sector_spot(indicator='新浪行业')
        n = _write_ind_daily(db, today, df, lambda r: (
            str(r.get('板块', '')), _f(r.get('涨跌幅')), _f(r.get('总成交额')),
            None, None, str(r.get('股票名称', '') or '')))
        db.commit()
        _IND_CACHE['key'] = None
        return n
    except Exception:
        return 0


def _f(v):
    try:
        return float(v)
    except Exception:
        return None


def _i(v):
    try:
        return int(float(v))
    except Exception:
        return None


def sync_industry_members(db):
    """新浪行业成分股 → ind_member 映射 + 当日板块涨跌 → sna_daily"""
    import akshare as ak
    today = datetime.date.today().isoformat()
    today = datetime.date.today().isoformat()
    n = 0
    # have 存 board 名并按 bname 查询（跨调用去重）。
    have = {r['board'] for r in db.execute('SELECT DISTINCT board FROM ind_member').fetchall()} \
        if db.execute('SELECT COUNT(*) FROM ind_member').fetchone()[0] else set()
    # v3：板块数据是「最近收盘」的，凌晨/盘前跑批时不能打 today 标签；且旧门禁会让
    # 当日已有行永远不更新（133/133 板块 pct 与昨日完全相同）。
    today = _latest_kline_date(db) or datetime.date.today().isoformat()
    for ind_key in ('新浪行业', '行业'):
        try:
            sp = ak.stock_sector_spot(indicator=ind_key)
        except Exception:
            continue
        labels_seen = set()
        for _, r in sp.iterrows():
            label, bname = str(r.get('label', '')), str(r.get('板块', ''))
            db.execute('INSERT OR REPLACE INTO sna_daily(date,board,pct,leader) '
                       'VALUES(?,?,?,?)',
                       (today, bname, _f(r.get('涨跌幅')), str(r.get('股票名称', '') or '')))
            if label in labels_seen or bname in have:
                continue
            labels_seen.add(label)
            try:
                df = ak.stock_sector_detail(sector=label)
                for _, c in df.iterrows():
                    db.execute('INSERT OR REPLACE INTO ind_member(code,name,board) VALUES(?,?,?)',
                               (str(c['code']), str(c['name']), bname))
                    n += 1
                have.add(bname)
            except Exception:
                pass
    db.commit()
    _IND_CACHE['key'] = None
    return n


def _ind_snapshot(db):
    """当日板块涨跌快照（带缓存，screener 会每只调用一次）"""
    row = db.execute('SELECT MAX(date) d FROM sna_daily').fetchone()
    key = row['d'] if row else None
    with _IND_CACHE['lock']:
        if _IND_CACHE['key'] != key or _IND_CACHE['rows'] is None:
            rows = [dict(r) for r in db.execute(
                'SELECT board,pct FROM sna_daily WHERE date=?', (key,)).fetchall()]
            pcts = sorted([r['pct'] for r in rows if r['pct'] is not None])
            _IND_CACHE.update({'key': key, 'rows': rows, 'pcts': pcts})
        return _IND_CACHE['rows'], _IND_CACHE['pcts']


def _mainline_hit(db, boards):
    """主线行业命中（任务 C）：读 ext_json('mainline') 的 sectors，
    board 与 sector.name 互相包含（大小写/空值安全）即命中。
    tier=='S' 或 tier_label 含"主线核心" → +2；tier=='A' → +1；
    tier in ('D','E') 或 tier_label 含"退潮/弱" → -1；其余命中 0。
    返回最优 (delta, tag, name) 或 None；get_ext 失败/数据缺失返回 None 不抛异常。"""
    try:
        import eypai as eypai_mod
        ml = eypai_mod.get_ext(db, 'mainline')
    except Exception:
        return None
    if not isinstance(ml, dict):
        return None
    sectors = ml.get('sectors')
    if not isinstance(sectors, list):
        return None
    best = None
    for sec in sectors:
        if not isinstance(sec, dict):
            continue
        sname = str(sec.get('name') or '').strip()
        if not sname:
            continue
        tier = str(sec.get('tier') or '').strip().upper()
        tlabel = str(sec.get('tier_label') or '')
        sl = sname.lower()
        hit = any(b and (b.lower() in sl or sl in b.lower()) for b in boards)
        if not hit:
            continue
        if tier == 'S' or '主线核心' in tlabel:
            delta, tag = 2, 'S'
        elif tier == 'A':
            delta, tag = 1, 'A'
        elif tier in ('D', 'E') or '退潮' in tlabel or '弱' in tlabel:
            delta, tag = -1, (tier if tier in ('D', 'E') else '弱')
        else:
            delta, tag = 0, (tier or '?')
        if best is None or delta > best[0]:
            best = (delta, tag, sname)
    return best


def ind_factor(db, code):
    """行业共振因子 ±4：板块涨幅分位（原逻辑）+ 主线行业叠加，总分限幅 ±4"""
    boards = [r['board'] for r in db.execute(
        'SELECT board FROM ind_member WHERE code=?', (str(code),)).fetchall()]
    adj, why = 0, []
    if boards:
        rows, pcts = _ind_snapshot(db)
        if pcts and rows:
            best = None
            for b in boards:
                m = next((r for r in rows if r['board'] == b), None)
                if m and m['pct'] is not None and (best is None or m['pct'] > best[1]):
                    best = (b, m['pct'])
            if best:
                bname, bpct = best
                rank = sum(1 for x in pcts if x <= bpct) / len(pcts)
                if rank >= 0.90:
                    adj, why = 4, [f'行业共振强:{bname}+{bpct:.1f}%居前10% +4']
                elif rank >= 0.75:
                    adj, why = 2, [f'板块走强:{bname}+{bpct:.1f}%居前25% +2']
                elif rank <= 0.25:
                    adj, why = -2, [f'板块拖累:{bname}{bpct:+.1f}%居后25% -2']
        hit = _mainline_hit(db, boards)
        if hit and hit[0]:
            delta, tag, sname = hit
            adj += delta
            why.append(f'主线行业({tag}): {sname}{delta:+d}')
    return max(-4, min(4, adj)), why


# ---- 美股实时行情（新浪 gb_ 一家全拉，含盘前盘后扩展时段）----
_US_CACHE = {'ts': 0.0, 'data': None}
US_IDX = [('gb_$inx', '标普500'), ('gb_ixic', '纳指'), ('gb_dji', '道指')]
US_HOT = [('gb_nvda', '英伟达'), ('gb_mu', '美光'), ('gb_sndk', '闪迪'),
          ('gb_snps', '新思科技'), ('gb_ibm', 'IBM')]
US_SECT = [('gb_xlk', '科技'), ('gb_xlf', '金融'), ('gb_xle', '能源'), ('gb_xlv', '医疗保健'),
           ('gb_xli', '工业'), ('gb_xly', '可选消费'), ('gb_xlp', '必选消费'), ('gb_xlu', '公用事业'),
           ('gb_xlb', '材料'), ('gb_xlc', '通信服务'), ('gb_xlre', '房地产'),
           ('gb_smh', '半导体'), ('gb_igv', '软件'), ('gb_xbi', '生物科技'), ('gb_kre', '银行'),
           ('gb_kweb', '中概'), ('gb_jets', '航空'), ('gb_oih', '油服')]
# 板块领涨股（与大A页「领涨股」同口径：板块cell里带实时涨幅）
US_LEADERS = {
    '科技': ['gb_nvda', 'gb_aapl', 'gb_msft'], '金融': ['gb_jpm', 'gb_gs'],
    '能源': ['gb_xom', 'gb_cvx'], '医疗保健': ['gb_lly', 'gb_unh'],
    '工业': ['gb_hon', 'gb_cat'], '可选消费': ['gb_tsla', 'gb_amzn'],
    '必选消费': ['gb_pg', 'gb_wmt'], '公用事业': ['gb_nee'], '材料': ['gb_lin'],
    '通信服务': ['gb_googl', 'gb_meta'], '房地产': ['gb_pld'],
    '半导体': ['gb_tsm', 'gb_amd'], '软件': ['gb_crm', 'gb_orcl'],
    '生物科技': ['gb_mrna', 'gb_regn'], '银行': ['gb_bac', 'gb_wfc'],
    '中概': ['gb_baba', 'gb_pdd'], '航空': ['gb_dal', 'gb_ual'], '油服': ['gb_slb'],
}


# ---- 大A指数总览条（沪/创/科创综指/科创50/沪深300/中证1000）----
_CN_IDX = [('s_sh000001', '上证指数'), ('s_sz399006', '创业板指'), ('s_sh000680', '科创综指'),
           ('s_sh000300', '沪深300'), ('s_sh000852', '中证1000'), ('s_sz399001', '深证成指')]
_CN_CACHE = {'ts': 0.0, 'data': None}

# ---- 全球指数实时（美股六项+纳指期货）----
_US_GLOBAL = [('gb_$inx', '标普500'), ('gb_ixic', '纳斯达克'), ('gb_nvda', '英伟达'),
              ('gb_mu', '美光'), ('gb_sox', '费城半导体指数'), ('hf_NQ', '纳指期货指数')]
_UG_CACHE = {'ts': 0.0, 'data': None}


def global_idx_realtime():
    """新浪 gb_ + hf_ 批量拉美股指数/个股/纳指期货实时；失败返回 None"""
    import time
    now = time.time()
    if _UG_CACHE['data'] and now - _UG_CACHE['ts'] < 300:
        return _UG_CACHE['data']
    out = []
    try:
        req = urllib.request.Request('https://hq.sinajs.cn/list=' + ','.join(s for s, _ in _US_GLOBAL),
                                     headers={**UA, 'Referer': 'https://finance.sina.com.cn'})
        txt = urllib.request.urlopen(req, timeout=8).read().decode('gbk', 'ignore')
    except Exception:
        return None
    for s, label in _US_GLOBAL:
        seg = _sina_seg(txt, s)
        if seg is None:
            continue
        f = seg.split(',')
        try:
            if s.startswith('hf_'):
                out.append(dict(name=label, val=float(f[0]), pct=None))
            else:
                out.append(dict(name=label, val=float(f[1]), pct=float(f[2])))
        except Exception:
            continue
    if out:
        _UG_CACHE.update({'ts': now, 'data': out})
        return out
    return None


def cn_index_realtime():
    """新浪 s_ 批量报价拉A股六大指数实时；失败返回 None"""
    import time
    now = time.time()
    if _CN_CACHE['data'] and now - _CN_CACHE['ts'] < 300:
        return _CN_CACHE['data']
    try:
        req = urllib.request.Request('https://hq.sinajs.cn/list=' + ','.join(s for s, _ in _CN_IDX),
                                     headers={**UA, 'Referer': 'https://finance.sina.com.cn'})
        txt = urllib.request.urlopen(req, timeout=8).read().decode('gbk', 'ignore')
        out = []
        for s, label in _CN_IDX:
            seg = _sina_seg(txt, s)
            if seg is None:
                continue
            f = seg.split(',')
            if len(f) < 4:
                continue
            try:
                out.append(dict(name=label, val=float(f[1]), pct=float(f[3])))
            except Exception:
                continue
        if out:
            _CN_CACHE.update({'ts': now, 'data': out})
            return out
    except Exception:
        pass
    return None


def _est_to_bj(s):
    """新浪美东时间串(Dec 09 08:37AM EST)转北京时间串(12-09 21:37)；含夏令时判断"""
    import datetime as _dt
    m = re.match(r'([A-Z][a-z]{2}) (\d+) (\d+):(\d+)(AM|PM)', s or '')
    if not m:
        return ''
    mons = {'Jan': 1, 'Feb': 2, 'Mar': 3, 'Apr': 4, 'May': 5, 'Jun': 6,
            'Jul': 7, 'Aug': 8, 'Sep': 9, 'Oct': 10, 'Nov': 11, 'Dec': 12}
    mon = mons.get(m.group(1))
    if not mon:
        return ''
    yr = _dt.date.today().year
    h = int(m.group(3)) % 12
    if m.group(5) == 'PM':
        h += 12
    try:
        dt = _dt.datetime(yr, mon, int(m.group(2)), h, int(m.group(4)))
    except Exception:
        return ''
    # 美东时间不晚于「现在」；换算结果早于当前 1 天以上则年份回退一年。
    # fix: dt 是 naive，_now_et 必须同为 naive，否则比较抛 TypeError 被 _gb_parse 吞掉→美股全 None
    _now_et = (_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None)
               - _dt.timedelta(hours=13))
    if dt > _now_et + _dt.timedelta(days=1):
        yr -= 1
        dt = dt.replace(year=yr)
    # 夏令时：3月第二个周日~11月第一个周日
    def nth_sun(y, mo, n):
        d = _dt.date(y, mo, 1)
        cnt = 0
        while True:
            if d.weekday() == 6:
                cnt += 1
                if cnt == n:
                    return d
            d += _dt.timedelta(days=1)
    dst = nth_sun(yr, 3, 2) <= dt.date() < nth_sun(yr, 11, 1)
    bj = dt + _dt.timedelta(hours=12 if dst else 13)
    return bj.strftime('%m-%d %H:%M')


def _sina_seg(txt, s):
    """新浪 hq_str 单只行情段提取；缺失返回 None。两处调用统一走这里。"""
    i = txt.find('hq_str_' + s + '="')
    if i < 0:
        return None
    return txt[i + len(s) + 9: txt.find('"', i + len(s) + 9)]


def _gb_parse(txt, s, kind, sect=None):
    seg = _sina_seg(txt, s)
    if seg is None:
        return None
    f = seg.split(',')
    if len(f) < 26:
        return None
    try:
        ext_p = float(f[21])
        if ext_p <= 0:
            ext_p = None
    except Exception:
        ext_p = None
    try:
        return dict(sym=s, name=f[0] or s, kind=kind, sect=sect,
                    price=float(f[1]), pct=float(f[2]), ts=f[25] or f[3],
                    ts_bj=_est_to_bj(f[25] or f[3]),
                    ext_price=ext_p, ext_pct=float(f[22]) if ext_p is not None else None,
                    ext_ts=f[24], ext_ts_bj=_est_to_bj(f[24]))
    except Exception:
        return None


def us_realtime(force=False):
    """新浪批量报价：指数+热门个股+板块ETF+板块领涨股；含常规收盘与扩展时段两套口径；失败返回 None。
    force=True：跳过 5 分钟缓存直接拉（美股23小时交易，每次点击要新鲜数据）。"""
    import time
    now = time.time()
    if not force and _US_CACHE['data'] and now - _US_CACHE['ts'] < 300:
        return _US_CACHE['data']
    try:
        syms = [s for s, _ in US_IDX] + [s for s, _ in US_HOT] + [s for s, _ in US_SECT]
        req = urllib.request.Request('https://hq.sinajs.cn/list=' + ','.join(syms),
                                     headers={**UA, 'Referer': 'https://finance.sina.com.cn'})
        txt = urllib.request.urlopen(req, timeout=8).read().decode('gbk', 'ignore')
        out = []
        for s, label, kind in [(x, y, 'idx') for x, y in US_IDX] + \
                [(x, y, 'hot') for x, y in US_HOT] + [(x, y, 'sect') for x, y in US_SECT]:
            d = _gb_parse(txt, s, kind)
            if d:
                d['name'] = label
                out.append(d)
        lead_syms = []
        for sec, syms2 in US_LEADERS.items():
            for s in syms2:
                if s not in lead_syms:
                    lead_syms.append(s)
        # 领涨股请求单独包 try，失败不影响主数据。
        if lead_syms:
            try:
                req2 = urllib.request.Request('https://hq.sinajs.cn/list=' + ','.join(lead_syms),
                                              headers={**UA, 'Referer': 'https://finance.sina.com.cn'})
                txt2 = urllib.request.urlopen(req2, timeout=8).read().decode('gbk', 'ignore')
                for sec, syms2 in US_LEADERS.items():
                    for s in syms2:
                        d = _gb_parse(txt2, s, 'lead', sect=sec)
                        if d:
                            out.append(d)
            except Exception:
                pass
        if out:
            _US_CACHE.update({'ts': now, 'data': out})
            return out
    except Exception:
        pass
    return None


def latest(db, limit=2):
    rows = db.execute(
        'SELECT aid,title,time_label,digest,synced_at FROM gelhon_daily '
        'ORDER BY CAST(aid AS INTEGER) DESC LIMIT ?', (limit,)).fetchall()
    return [dict(r) for r in rows]


# ---- 新闻快报：新浪财经滚动（免费、无签名）----
_NEWS_CACHE = {'ts': 0.0, 'data': None}


def news_flash(days=3, limit=80):
    import time as _t
    now = _t.time()
    if _NEWS_CACHE['data'] and now - _NEWS_CACHE['ts'] < 1800:
        return _NEWS_CACHE['data']
    cut = now - days * 86400
    out = []
    for page in range(1, 5):
        try:
            req = urllib.request.Request(
                'https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2516&k=&num=50&page=%d' % page,
                headers={'User-Agent': 'Mozilla/5.0'})
            d = json.loads(urllib.request.urlopen(req, timeout=8).read().decode('utf-8', 'ignore'))['result']
        except Exception:
            break
        for it in d.get('data') or []:
            ts = int(it.get('intime') or 0)
            if ts and ts < cut:
                continue
            out.append(dict(t=_t.strftime('%m-%d %H:%M', _t.localtime(ts)),
                            title=it.get('title') or '', url=it.get('url') or '',
                            media=it.get('media_name') or ''))
        if len(out) >= limit:
            break
    out = out[:limit]
    _NEWS_CACHE.update({'ts': now, 'data': out})
    return out


_MD_CACHE = {}


def master_daily(news):
    """LLM 把近几日新闻标题压成日报：主线/风险/机会各一段。按日缓存。"""
    import time as _t
    day = _t.strftime('%Y-%m-%d')
    if day in _MD_CACHE:
        return _MD_CACHE[day]
    titles = '\n'.join(x['title'] for x in (news or [])[:60])
    txt, model, err = '', None, 'no-news'
    try:
        from basalt_brain import chat_text as _ct
        txt, model, err = _ct([
            {'role': 'system', 'content': '你是市场日报编辑。只输出纯文本，不要 markdown、不要标题符号。'},
            {'role': 'user', 'content': '以下是近3日财经新闻标题。请输出：①今日主线（1-2句）②风险点（1-2句）③机会点（1-2句）。每段一句话，直接给结论。\n' + titles}
        ])
    except Exception as e:
        err = str(e)
    _MD_CACHE[day] = dict(text=txt or '', err=err or None, model=model)
    return _MD_CACHE[day]

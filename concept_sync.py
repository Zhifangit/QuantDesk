# -*- coding: utf-8 -*-
"""同花顺概念板块 → concept_member 表（自动同步，手工 concepts.json 作为补充）

数据源：同花顺概念板块
  https://q.10jqka.com.cn/gn/detail/code/{概念代码}/page/{N}/
概念代码表：akshare stock_board_concept_name_ths()（无需登录）
只同步「热门/主流」概念（白名单关键词），避免 375 个概念全量抓取。
"""
import datetime
import json
import re
import time
import urllib.request

import akshare as ak

import quantdb as qdb

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                    '(KHTML, like Gecko) Chrome/131.0 Safari/537.36'}

# 热门/主流概念关键词（命中概念名才同步）
HOT_KEYWORDS = (
    '机器人', '人形机器人', '减速器', '丝杠', '存储', 'CPO', '光模块', '光通信',
    '算力', '算力租赁', '数据中心', '液冷', '服务器', '半导体', '芯片', '光刻机',
    '先进封装', '固态电池', '锂电池', '钠离子', '低空经济', '飞行汽车', '无人机',
    '数据要素', '稳定币', '数字货币', '跨境支付', '创新药', 'AI', '大模型',
    '信创', '国产软件', '军工', '黄金', '稀土', '核电', '船舶', '光伏', '储能',
    '白酒', '消费电子', '智能驾驶', '汽车零部件', '商业航天', '卫星', '6G',
    '氢能', '智能家居', '免税店', '水泥', '无人零售', '旅游',
)

MAX_PAGES = 40


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout).read().decode('gbk', 'ignore')


def _rows_of(html):
    i = html.find('成分股')
    seg = html[i:] if i > 0 else html
    out = []
    for r in re.findall(r'<tr[^>]*>(.*?)</tr>', seg, re.S):
        cells = [re.sub(r'<[^>]+>', '', c).strip()
                 for c in re.findall(r'<td[^>]*>(.*?)</td>', r, re.S)]
        if len(cells) >= 3 and re.fullmatch(r'\d{6}', cells[1] or ''):
            out.append((cells[1], re.sub(r'\s+', '', cells[2])))
    return out


def concept_codes(full=False):
    """→ [(概念名, 同花顺概念代码)]；full=True 返回全部概念，否则取名称命中白名单的"""
    df = ak.stock_board_concept_name_ths()
    cols = list(df.columns)
    name_col = 'name' if 'name' in cols else cols[0]
    code_col = 'code' if 'code' in cols else cols[1]
    out = []
    for _, r in df.iterrows():
        name = str(r[name_col]).strip()
        if full or any(k in name for k in HOT_KEYWORDS):
            out.append((name, str(r[code_col]).strip()))
    return out


def sync(db, progress=None, max_concepts=60, full=False):
    """抓取概念成分 → concept_member；返回 (概念数, 成分行数)

    full=False：只抓 HOT_KEYWORDS 白名单（约 47 个，日常增量用）；
    full=True：抓同花顺全部概念（约 375 个，一次性全量铺底用，耗时约 20~40 分钟）。
    """
    today = datetime.date.today().isoformat()
    try:
        pairs = concept_codes(True) if full else concept_codes()[:max_concepts]
    except Exception as e:
        if progress:
            progress(f'概念列表获取失败: {str(e)[:80]}')
        return 0, 0
    n_c, n_r = 0, 0
    db.execute('DELETE FROM concept_member')
    db.commit()
    for ci, (cname, ccode) in enumerate(pairs):
        got = 0
        for page in range(1, MAX_PAGES + 1):
            url = f'https://q.10jqka.com.cn/gn/detail/code/{ccode}/page/{page}/'
            try:
                rows = _rows_of(_get(url))
            except Exception:
                break
            if not rows:
                break
            for code, name in rows:
                try:
                    db.execute('INSERT OR REPLACE INTO concept_member'
                               '(concept, code, name, updated) VALUES(?,?,?,?)',
                               (cname, code, name, today))
                    got += 1
                except Exception:
                    pass
            if len(rows) < 10:
                break
        if got:
            n_c += 1
            n_r += got
        db.commit()  # 逐概念提交：同步中途页面也有标签，崩溃不丢已抓部分
        if progress and (ci + 1) % 10 == 0:
            progress(f'概念 {ci+1}/{len(pairs)}: {n_r} 行')
        time.sleep(0.15)
    db.commit()
    try:
        db.execute("INSERT OR REPLACE INTO ext_json(name,date,payload,updated) VALUES(?,?,?,?)",
                   ('concepts', today, json.dumps({'concepts': n_c, 'rows': n_r}),
                    datetime.datetime.now().isoformat(timespec='seconds')))
        db.commit()
    except Exception:
        pass
    return n_c, n_r


def stats(db):
    r = db.execute('SELECT COUNT(DISTINCT concept) c, COUNT(*) n FROM concept_member').fetchone()
    return dict(concepts=r['c'] if r else 0, rows=r['n'] if r else 0)

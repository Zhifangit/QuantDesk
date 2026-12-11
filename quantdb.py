# -*- coding: utf-8 -*-
"""QuantDesk 数据层 v2：SQLite(WAL) + 幂等结论 + 台账拆周期 + 设置校验

v2 变更
- 连接：WAL / synchronous=NORMAL / busy_timeout，读写不再互相阻塞；``get_conn`` 配合 ``db_ctx`` 保证 close
- ``init_db()`` 只在进程内第一次建立连接时执行 schema+迁移+默认设置（v1 是每个 GET 都写库）
- conclusions 增加 (code,date,session,source) 唯一索引 → 跑批幂等，重复点不再堆行
- conclusions 增加 rr_now/rr_zone/action/score_raw/score_adj/因子/engine_version/lookahead 等审计列
- ledger 重建：horizon(T1/T5) + entry_px + fee_pct + lookahead，唯一键含 horizon
- 设置项白名单 + 类型/范围校验（v1 任意 key/value 直写）
"""
import datetime
import os
import sqlite3
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'data', 'quant.db')

SCHEMA = """
CREATE TABLE IF NOT EXISTS codes(
  code TEXT PRIMARY KEY, name TEXT, category TEXT DEFAULT 'stock', added_at TEXT);
CREATE TABLE IF NOT EXISTS kline(
  code TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL,
  volume REAL, amount REAL, is_synthetic INTEGER DEFAULT 0, synced_at TEXT,
  PRIMARY KEY(code, date));
CREATE TABLE IF NOT EXISTS spot(
  code TEXT PRIMARY KEY, name TEXT, price REAL, pct REAL, amount REAL, ts TEXT,
  data_date TEXT);
CREATE TABLE IF NOT EXISTS conclusions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT, date TEXT, session TEXT, source TEXT DEFAULT 'watchlist',
  level TEXT, quant_score REAL, basalt_view TEXT, confidence REAL, risk REAL,
  buy_lo REAL, buy_hi REAL, tp1 REAL, tp2 REAL, sl REAL,
  close_px REAL, rationale TEXT, features TEXT, created_at TEXT,
  updated_at TEXT,
  rr_now REAL, rr_zone REAL, action TEXT,
  score_raw REAL, score_adj REAL, mkt_adj REAL, ind_adj REAL, rs_adj REAL,
  engine_version TEXT, data_date TEXT, is_synthetic INTEGER DEFAULT 0, lookahead INTEGER DEFAULT 0,
  superseded INTEGER DEFAULT 0,
  model TEXT, prompt_version TEXT, fallback INTEGER DEFAULT 0, parse_error INTEGER DEFAULT 0,
  risk_llm REAL, score_prev REAL, revised INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS screen_picks(
  date TEXT, code TEXT, name TEXT, score REAL, score_raw REAL, action TEXT,
  UNIQUE(date, code));
CREATE TABLE IF NOT EXISTS eps(
  code TEXT PRIMARY KEY, eps REAL, period TEXT);
CREATE TABLE IF NOT EXISTS ext_quote(
  code TEXT PRIMARY KEY, float_mv REAL, turnover REAL, pe REAL);
CREATE TABLE IF NOT EXISTS eypai_daily(
  date TEXT PRIMARY KEY, rate REAL, total REAL, full_avail REAL,
  state TEXT, style TEXT, style_note TEXT,
  veto INTEGER, veto_reason TEXT, warns TEXT,
  leader_inds TEXT, leaders TEXT,
  vix_mild INTEGER, lhb_warn INTEGER);
CREATE TABLE IF NOT EXISTS ext_json(
  name TEXT, date TEXT, payload TEXT, updated TEXT DEFAULT '',
  PRIMARY KEY(name, date));
CREATE TABLE IF NOT EXISTS concept_member(
  concept TEXT, code TEXT, name TEXT, updated TEXT DEFAULT '',
  PRIMARY KEY(concept, code));
CREATE INDEX IF NOT EXISTS idx_concept_member_code ON concept_member(code);
CREATE TABLE IF NOT EXISTS emo_daily(
  date TEXT PRIMARY KEY, red INT, green INT, zt INT, dt INT, zb INT,
  zbr REAL, lb INT, lb4 INT, maxboard INT, yizi INT,
  amt REAL, jinji REAL, med REAL, hs300 REAL,
  if_basis REAL, im_basis REAL);
CREATE TABLE IF NOT EXISTS gelhon_daily(
  aid TEXT PRIMARY KEY, date TEXT, title TEXT, time_label TEXT,
  summary TEXT, digest TEXT, synced_at TEXT);
CREATE TABLE IF NOT EXISTS ind_daily(
  date TEXT, name TEXT, pct REAL, net_in REAL,
  up_cnt INT, dn_cnt INT, leader TEXT,
  PRIMARY KEY(date, name));
CREATE TABLE IF NOT EXISTS ind_member(
  code TEXT, name TEXT, board TEXT, PRIMARY KEY(code, board));
CREATE TABLE IF NOT EXISTS sna_daily(
  date TEXT, board TEXT, pct REAL, leader TEXT, PRIMARY KEY(date, board));
CREATE TABLE IF NOT EXISTS bench_daily(date TEXT PRIMARY KEY, close REAL);
CREATE TABLE IF NOT EXISTS auction_hist(code TEXT, date TEXT, amount REAL,
  PRIMARY KEY(code, date));
CREATE TABLE IF NOT EXISTS sim_pos(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT, name TEXT, buy_date TEXT, buy_price REAL, shares INT, cost REAL,
  sell_date TEXT, sell_price REAL, pnl REAL, status TEXT DEFAULT 'holding',
  fee REAL DEFAULT 0, cash_left REAL, cash_after REAL);
CREATE TABLE IF NOT EXISTS task_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT, started_at TEXT, finished_at TEXT, status TEXT,
  detail TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS data_quality(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT, level TEXT, title TEXT, body TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS idx_concl_code ON conclusions(code, date);
"""

LEDGER_SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT, sig_date TEXT, chk_date TEXT, horizon TEXT DEFAULT 'T1',
  level TEXT, buy_hit INTEGER, tp1_hit INTEGER, sl_hit INTEGER,
  ret_pct REAL, entry_px REAL, fee_pct REAL, note TEXT,
  gap_pct REAL, lookahead INTEGER DEFAULT 0, score_raw REAL,
  UNIQUE(code, sig_date, chk_date, horizon)
);
"""

DEFAULT_SETTINGS = {
    'thr_full_score': '82',   # v2.2：量能维补满 25、满分回到 100 后同步重校（≈旧 80/93 分位）
    'thr_full_conf': '70',
    'thr_light_score': '60',  # 旧 60/93≈64.5% → 65/100
    'thr_full_rr': '1.4',        # 满仓：现价赔率线（v2 新增）
    'thr_light_rr': '0.9',       # 轻仓：现价赔率线（v2 新增）
    'screen_amount_min': '5',
    'screen_top_n': '10',
    'screen_ytd_max': '0',      # v2.2：现价/年内低点 上限（0=不限制；2=旧版"翻倍即剔除"）
    'screen_big_day_min': '5',  # 主榜：20日内须有单日≥5%大阳（12-11 恢复；未启动的票归蓄势池）
    'tp_score_min': '62',       # 未启动池·趋势池：技术面分数门槛
    'tp_pos60_min': '0.85',     # 未启动池·趋势池：60日位置下限（高位慢牛）
    'pos_full_pct': '100',      # 满仓档 = 单票全仓（只买这一支，12-11 老大确认）
    'pos_light_pct': '50',      # 轻仓档 = 单票半仓
                                # 与 RS/趋势因子方向冲突，默认放行，交给 overheat 与 LLM 软降级
    'holdings': '603893,603236,603667',
    'auction_open_lo': '2.0',
    'auction_open_hi': '7.0',
    'auction_vol_ratio': '1.0',
    'turnover_min': '0.5',
    'turnover_max': '20',
    'reassess_vr_thr': '1.0',
    'price_min': '0',
    'price_max': '99999',
    'fmv_min': '100',
    'fmv_max': '99999',
    'sim_init_cash': '110000',
    'ledger_fee_pct': '0.12',    # 旧口径固定费（仅作展示兜底，实际按下面金额算）
    'ledger_pos_amount': '36667',  # v2.2：台账费用按「组合单仓金额」计（11万/3仓），与真实仓位一致
    'sim_fee_pct': '0.12',       # 模拟盘成交扣费（v2 新增；旧平费兑底）
    'comm_rate': '0.0001',       # 佣金万一（老大 12-09：万一·不免5）
    'comm_min': '5',             # 单笔最低佣金 5 元（不免5）
    'data_stale_days': '1',      # 结论日落后最新交易日超过 N 天视为过期（v2）
}

# 设置项白名单：key -> (类型, 最小, 最大)
SETTING_SPEC = {
    'thr_full_score': ('float', 50, 100),
    'thr_full_conf': ('float', 50, 100),
    'thr_light_score': ('float', 30, 95),
    'thr_full_rr': ('float', 0.5, 5),
    'thr_light_rr': ('float', 0, 5),
    'screen_amount_min': ('float', 0.5, 2000),
    'screen_top_n': ('int', 1, 50),
    'screen_ytd_max': ('float', 0, 100),
    'screen_big_day_min': ('float', 0, 20),
    'tp_score_min': ('float', 0, 100),
    'tp_pos60_min': ('float', 0.5, 1.0),
    'pos_full_pct': ('float', 0, 100),
    'pos_light_pct': ('float', 0, 100),
    'holdings': ('codes', None, None),
    'auction_open_lo': ('float', -5, 9),
    'auction_open_hi': ('float', 1, 20),
    'auction_vol_ratio': ('float', 0.1, 20),
    'turnover_min': ('float', 0, 50),
    'turnover_max': ('float', 0.1, 100),
    'reassess_vr_thr': ('float', 0.3, 3.0),
    'price_min': ('float', 0, 100000),
    'price_max': ('float', 0, 100000),
    'fmv_min': ('float', 0, 100000),
    'fmv_max': ('float', 0, 200000),
    'sim_init_cash': ('float', 1000, 100000000),
    'ledger_fee_pct': ('float', 0, 2),
    'ledger_pos_amount': ('float', 1000, 10000000),
    'sim_fee_pct': ('float', 0, 2),
    'comm_rate': ('float', 0, 0.01),
    'comm_min': ('float', 0, 50),
    'data_stale_days': ('int', 0, 30),
    # 移动止损（老大 12-10 钦定）
    'trailing_stop': ('float', 0, 1),          # 0=关 1=开
    'trailing_mode': ('str', None, None),      # breakeven=保本 / atr=跟踪
    'trailing_trigger_pct': ('float', 0.5, 50),  # 保本模式触发涨幅%
    'trailing_atr_mult': ('float', 0.5, 5),    # 跟踪模式 ATR 倍数
}

_INIT_LOCK = threading.Lock()
_INITED = {}

HOLIDAY_MD = ('0101', '0102', '0103', '0501', '0502', '0503', '1001', '1002', '1003',
              '1004', '1005', '1006', '1007',
              # v3：按 K 线反推补上 2026 年农历/调休休市日（原先被当成交易日）
              '0216', '0217', '0218', '0219', '0220', '0221', '0222', '0223',
              '0406', '0504', '0505', '0619', '0925')


def is_trading_day(d):
    """粗粒度交易日判断（周末 + 固定节假日）；精确日历留待后续接交易日历接口"""
    if isinstance(d, str):
        try:
            d = datetime.date.fromisoformat(d[:10])
        except Exception:
            return False
    return d.weekday() < 5 and d.strftime('%m%d') not in HOLIDAY_MD


def next_trading_day(d):
    if isinstance(d, str):
        d = datetime.date.fromisoformat(d[:10])
    for _ in range(20):
        d = d + datetime.timedelta(days=1)
        if is_trading_day(d):
            return d
    return d


def is_lookahead(data_date, created_at):
    """判断结论是否属于"事后诸葛"样本

    规则：结论的数据日 = data_date；若生成时间已经**晚于 data_date 之后第一个交易日的 09:30**
    （即它声称要预测的那个交易日已经开盘/收盘），则 T+1 收益在生成时部分或全部已知 → 前视。

    - 盘后 15:05 跑批、当晚 23:00 生成 → 次日 09:30 之前 → 正常样本（lookahead=0）
    - 次日 00:06 补跑（跨零点）→ 仍早于 09:30 → 正常样本
    - 次日晚 20:00 才跑 → 已晚于 09:30 → 前视（lookahead=1）
    """
    try:
        dd = datetime.date.fromisoformat(str(data_date)[:10])
        ct = datetime.datetime.fromisoformat(str(created_at))
    except Exception:
        return 0
    if ct.date() <= dd:
        return 0
    nd = next_trading_day(dd)
    return 1 if ct > datetime.datetime.combine(nd, datetime.time(9, 30)) else 0



# ---------------- 连接 ----------------
def get_conn(db_path=None, init=True):
    """新建连接（调用方负责 close；推荐用 db_ctx）"""
    path = db_path or DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    c = sqlite3.connect(path, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    try:
        c.execute('PRAGMA busy_timeout=8000')
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('PRAGMA synchronous=NORMAL')
        c.execute('PRAGMA foreign_keys=ON')
    except Exception:
        pass
    if init and not _INITED.get(path):
        _init_db(c, path)
    return c


def conn():
    """兼容 v1 的 conn()：返回已初始化的连接（不自动关闭，建议改用 db_ctx）"""
    return get_conn()


class db_ctx(object):
    """with db_ctx() as db: ... 自动关闭连接"""

    def __init__(self, path=None):
        self.c = None
        self.path = path

    def __enter__(self):
        self.c = get_conn(self.path)
        return self.c

    def __exit__(self, *a):
        try:
            self.c.close()
        except Exception:
            pass
        return False


def _init_db(c, path):
    with _INIT_LOCK:
        if _INITED.get(path):
            return
        c.executescript(SCHEMA)
        _migrate(c)
        c.executescript(LEDGER_SCHEMA)
        for k, v in DEFAULT_SETTINGS.items():
            c.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)', (k, v))
        # v2.3 专家团：旧键 reassess_vr30(×8粗调) 迁移到 reassess_vr_thr(直接倍率)
        c.execute("DELETE FROM settings WHERE key='reassess_vr30'")
        c.commit()
        _INITED[path] = True


def _cols(c, table):
    try:
        return {r[1] for r in c.execute(f'PRAGMA table_info({table})').fetchall()}
    except Exception:
        return set()


def _migrate(c):
    """旧库迁移：列补齐 + 结论去重 + 台账重建 + 索引"""
    # 1) conclusions 新列
    add = [('updated_at', 'TEXT'), ('rr_now', 'REAL'), ('rr_zone', 'REAL'), ('action', 'TEXT'),
           ('score_raw', 'REAL'), ('score_adj', 'REAL'), ('mkt_adj', 'REAL'),
           ('ind_adj', 'REAL'), ('rs_adj', 'REAL'), ('engine_version', 'TEXT'),
           ('data_date', 'TEXT'), ('is_synthetic', 'INTEGER DEFAULT 0'),
           ('lookahead', 'INTEGER DEFAULT 0'), ('superseded', 'INTEGER DEFAULT 0')]
    have = _cols(c, 'conclusions')
    for name, typ in add:
        if name not in have:
            try:
                c.execute(f'ALTER TABLE conclusions ADD COLUMN {name} {typ}')
            except Exception:
                pass
    # conclusions 审计/溯源列（v3：模型名/提示词版本/兜底标记/改写前的分数）
    try:
        ccols = _cols(c, 'conclusions')
        for _nm, _ty in (('model', 'TEXT'), ('prompt_version', 'TEXT'),
                         ('fallback', 'INTEGER DEFAULT 0'), ('parse_error', 'INTEGER DEFAULT 0'),
                         ('risk_llm', 'REAL'), ('score_prev', 'REAL'), ('revised', 'INTEGER DEFAULT 0')):
            if _nm not in ccols:
                c.execute(f'ALTER TABLE conclusions ADD COLUMN {_nm} {_ty}')
    except Exception:
        pass
    # kline 合成 bar 标记
    kcols = _cols(c, 'kline')
    for _name, _typ in (('is_synthetic', 'INTEGER DEFAULT 0'), ('synced_at', 'TEXT')):
        if _name not in kcols:
            try:
                c.execute(f'ALTER TABLE kline ADD COLUMN {_name} {_typ}')
            except Exception:
                pass
    # spot 数据日（v3：区分「写入时钟」与「行情数据日」）
    try:
        if 'data_date' not in _cols(c, 'spot'):
            c.execute('ALTER TABLE spot ADD COLUMN data_date TEXT')
    except Exception:
        pass
    # screen_picks 新列
    sp = _cols(c, 'screen_picks')
    for name, typ in (('score_raw', 'REAL'), ('action', 'TEXT')):
        if name not in sp:
            try:
                c.execute(f'ALTER TABLE screen_picks ADD COLUMN {name} {typ}')
            except Exception:
                pass
    # eypai_daily 罗盘预警列（幂等 ALTER：旧库补列，新库建表已含）
    try:
        ecols = _cols(c, 'eypai_daily')
        for _nm, _ty in (('vix_mild', 'INTEGER'), ('lhb_warn', 'INTEGER')):
            if _nm not in ecols:
                c.execute(f'ALTER TABLE eypai_daily ADD COLUMN {_nm} {_ty}')
    except Exception:
        pass
    # auction_hist 竞价额历史（v4/A2：竞价量能基准=前日竞价额）——建表即可，无旧数据迁移
    try:
        c.execute('CREATE TABLE IF NOT EXISTS auction_hist(code TEXT, date TEXT, amount REAL, '
                  'PRIMARY KEY(code, date))')
    except Exception:
        pass
    # ledger 分数快照列（v4：结论 upsert 改写分数时，台账样本不被污染）
    try:
        if 'score_raw' not in _cols(c, 'ledger'):
            c.execute('ALTER TABLE ledger ADD COLUMN score_raw REAL')
    except Exception:
        pass
    # sim_pos 费用列
    sim = _cols(c, 'sim_pos')
    for name, typ in (('fee', 'REAL DEFAULT 0'),):
        if name not in sim:
            try:
                c.execute(f'ALTER TABLE sim_pos ADD COLUMN {name} {typ}')
            except Exception:
                pass
    # 2) 结论去重（保留每个 (code,date,session,source) 的最后一版）+ 回填 updated_at/lookahead
    try:
        c.execute("UPDATE conclusions SET session=COALESCE(session,'postmarket'), "
                  "source=COALESCE(source,'watchlist') "
                  "WHERE session IS NULL OR source IS NULL")
        c.execute('''DELETE FROM conclusions WHERE id NOT IN (
                       SELECT MAX(id) FROM conclusions
                       GROUP BY code, date, session, source)''')
        c.execute("UPDATE conclusions SET updated_at=COALESCE(created_at, datetime('now','localtime')) "
                  "WHERE updated_at IS NULL")
        # 前视：结论生成时间晚于"数据日之后第一个交易日 09:30" → 事后补的结论，不能当回测样本
        # v3 审计修（P2-1）：只重算当前 lookahead=0 的行——合成 bar 结论在 score_and_level
        # 已显式置 lookahead=1，旧版全表重算会把它冲回 0（违反「审计字段只落一次」）。
        try:
            rows = c.execute(
                'SELECT id, date, created_at FROM conclusions '
                'WHERE COALESCE(lookahead,0)=0').fetchall()
            for r in rows:
                c.execute('UPDATE conclusions SET lookahead=? WHERE id=?',
                          (is_lookahead(r['date'], r['created_at'] or ''), r['id']))
        except Exception:
            pass
        c.execute('UPDATE conclusions SET data_date=date WHERE data_date IS NULL')
        # 旧结论补 score_raw/engine_version（v1 只有 quant_score）
        c.execute("UPDATE conclusions SET score_raw=COALESCE(score_raw, quant_score), "
                  "engine_version=COALESCE(engine_version,'v1') WHERE score_raw IS NULL")
    except Exception:
        pass
    try:
        c.execute('CREATE UNIQUE INDEX IF NOT EXISTS ux_concl '
                  'ON conclusions(code, date, session, source)')
    except Exception:
        pass
    # v2.1：赔率阈值统一到 1.4（engine/SPEC/设置三处对齐）
    try:
        c.execute("UPDATE settings SET value='1.4' WHERE key='thr_full_rr' AND value='1.5'")
    except Exception:
        pass
    # v2.2：满分回到 100 后同步重校分线（仅当仍是旧默认值 80/60 时改，尊重手工调整）
    try:
        c.execute("UPDATE settings SET value='85' WHERE key='thr_full_score' AND value='80'")
        c.execute("UPDATE settings SET value='65' WHERE key='thr_light_score' AND value='60'")
        # v3.0：评分口径重构（四维去重）后按候选池分布重校：满仓≈P97、轻仓≈P75
        c.execute("UPDATE settings SET value='82' WHERE key='thr_full_score' AND value='85'")
        # 12-11：主榜恢复 big_day 硬过滤（0→5）；蓄势池接“尚未启动”的票，两池互斥
        c.execute("UPDATE settings SET value='5' WHERE key='screen_big_day_min' AND value='0'")
        c.execute("UPDATE settings SET value='60' WHERE key='thr_light_score' AND value='65'")
    except Exception:
        pass
    # 迁移完成后才能建 updated_at 索引（旧表没有该列）
    try:
        c.execute('CREATE INDEX IF NOT EXISTS idx_concl_upd ON conclusions(updated_at)')
    except Exception:
        pass
    # 3) 台账重建（旧表有 UNIQUE(code,sig_date,chk_date)，容纳不了 T1/T5 双周期）
    if 'horizon' not in _cols(c, 'ledger'):
        try:
            c.execute('ALTER TABLE ledger RENAME TO ledger_v1_backup')
            c.executescript(LEDGER_SCHEMA)
            old_rows = c.execute('SELECT * FROM ledger_v1_backup').fetchall()
            for r in old_rows:
                d = dict(r)
                try:
                    # 旧台账样本全部是"12-08 生成、12-07 信号"，统一标记前视，仅作历史留档
                    c.execute('INSERT OR IGNORE INTO ledger(code,sig_date,chk_date,horizon,level,'
                              'buy_hit,tp1_hit,sl_hit,ret_pct,note,gap_pct,lookahead) '
                              'VALUES(?,?,?,?,?,?,?,?,?,?,?,1)',
                              (d.get('code'), d.get('sig_date'), d.get('chk_date'), 'T1',
                               d.get('level'), d.get('buy_hit'), d.get('tp1_hit'), d.get('sl_hit'),
                               d.get('ret_pct'), d.get('note'), d.get('gap_pct')))
                except Exception:
                    pass
        except Exception:
            pass
    c.commit()


# ---------------- 设置 ----------------
def get_setting(db, key):
    r = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    return r['value'] if r else DEFAULT_SETTINGS.get(key)


def get_number(db, key, default=0.0):
    try:
        return float(get_setting(db, key))
    except Exception:
        try:
            return float(DEFAULT_SETTINGS.get(key, default))
        except Exception:
            return default


def comm_fee(db, amount):
    """单边佣金：万一，不免5（单笔最低 5 元）。老大 12-09 实盘口径"""
    return max(amount * get_number(db, 'comm_rate', 0.0001), get_number(db, 'comm_min', 5.0))


def fee_pct_of(db, amount):
    """一买一卖总费用%（按单边金额 amount 计）：
    买佣 max(a*rate,5) + 卖佣 max(a*rate,5) + 印花 0.05% + 滑点 0.05%
    amount=5万 时恰为旧口径 0.12%；小仓位因最低5元自动变贵"""
    a = max(amount, 1.0)
    total = comm_fee(db, a) * 2 + a * 0.0005 + a * 0.0005
    return round(total / a * 100, 4)


def set_setting(db, key, value):
    db.execute('INSERT INTO settings(key,value) VALUES(?,?) '
               'ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, str(value)))
    db.commit()


def validate_setting(key, value):
    """返回 (ok, 规范化后的字符串/错误信息)"""
    if key not in SETTING_SPEC:
        return False, f'不认识的设置项: {key}'
    typ, lo, hi = SETTING_SPEC[key]
    if typ == 'codes':
        parts = [p.strip() for p in str(value).replace('，', ',').split(',') if p.strip()]
        for p in parts:
            if not (p.isdigit() and len(p) == 6):
                return False, f'持仓代码格式错误: {p}（应为 6 位数字）'
        return True, ','.join(parts)
    if typ == 'str':
        return True, str(value).strip()
    try:
        v = float(value) if typ == 'float' else int(float(value))
    except Exception:
        return False, f'{key} 需要数字，收到 {value!r}'
    if lo is not None and v < lo:
        return False, f'{key} 不能小于 {lo}'
    if hi is not None and v > hi:
        return False, f'{key} 不能大于 {hi}'
    return True, v


def set_setting_checked(db, key, value):
    ok, norm = validate_setting(key, value)
    if not ok:
        raise ValueError(norm)
    set_setting(db, key, norm)
    return norm


# ---------------- K 线 ----------------
def save_kline(db, code, rows, synthetic=0):
    if not rows:
        return 0
    now = datetime.datetime.now().isoformat(timespec='seconds')
    db.executemany(
        'INSERT OR REPLACE INTO kline(code,date,open,high,low,close,volume,amount,is_synthetic,synced_at) '
        'VALUES(:code,:date,:open,:high,:low,:close,:volume,:amount,:syn,:ts)',
        [dict(r, code=code, syn=int(synthetic), ts=now) for r in rows])
    db.commit()
    return len(rows)


def bar_synced_at(db, code, date):
    r = db.execute('SELECT synced_at FROM kline WHERE code=? AND date=?',
                   (code, str(date)[:10])).fetchone()
    return r['synced_at'] if r else None


def latest_bar_target(now=None):
    """当前"应该已经有数据"的最近交易日（用于避免无谓的全量重拉）

    - 交易日 9:30 之后 → 目标就是今天（盘中要今日 bar，收盘后要定稿）
    - 其余时间（含凌晨、周末、盘前）→ 目标为今天之前最近的交易日
    例：12-10 00:59 → 12-09；12-10 10:00 → 12-10；周六 → 周五
    """
    now = now or datetime.datetime.now()
    today = now.date()
    if is_trading_day(today) and (now.hour, now.minute) >= (9, 30):
        return today.isoformat()
    d = today - datetime.timedelta(days=1)
    for _ in range(30):
        if is_trading_day(d):
            return d.isoformat()
        d -= datetime.timedelta(days=1)
    return (today - datetime.timedelta(days=1)).isoformat()


def is_bar_final(db, code, date, now=None):
    """当日 bar 是否已是"收盘后写入"的完整 bar（v2.1：修盘中 bar 被冻结的根因）

    规则：历史日期恒为完整；当天必须已过 15:05 且该 bar 的 synced_at 也在 15:05 之后。
    未完成 → 调用方必须重新拉取（sync_code）或跳过回测（ledger）。
    """
    now = now or datetime.datetime.now()
    d = str(date)[:10]
    today = now.date().isoformat()
    # v3：合成 bar 任何日期都不算定稿（原先历史日期直接 return True，合成/半截 bar 会污染回测）
    r0 = db.execute('SELECT is_synthetic FROM kline WHERE code=? AND date=?',
                    (code, d)).fetchone()
    if not r0 or int(r0['is_synthetic'] or 0):
        return False
    if d < today:
        return True
    if d > today:
        return False
    if (now.hour, now.minute) < (15, 5):     # 当天还没收盘，任何 bar 都不算定稿
        return False
    r = db.execute('SELECT synced_at, is_synthetic FROM kline WHERE code=? AND date=?',
                   (code, d)).fetchone()
    if not r or int(r['is_synthetic'] or 0):    # 快照合成的 bar 永远不算完整
        return False
    ts = r['synced_at']
    if not ts:
        return False
    # v2.2 修：用「日期时间」比较，而不是时分。凌晨(00:5x)补写的上一交易日 bar
    # 时间上晚于该日 15:05，应视为已定稿；旧实现按 time-of-day 比较会误判成未完成，
    # 导致 sync_code 反复全量重拉、盘中重筛卡住。
    try:
        synced = datetime.datetime.fromisoformat(ts)
        close_deadline = datetime.datetime.combine(
            datetime.date.fromisoformat(d), datetime.time(15, 5))
    except Exception:
        return False
    return synced >= close_deadline


def last_kline_date(db, code):
    r = db.execute('SELECT MAX(date) d FROM kline WHERE code=?', (code,)).fetchone()
    return r['d'] if r else None


def get_kline(db, code, limit=250):
    rows = db.execute('SELECT * FROM kline WHERE code=? ORDER BY date DESC LIMIT ?',
                      (code, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def latest_trade_date(db):
    r = db.execute('SELECT MAX(date) d FROM kline').fetchone()
    return r['d'] if r else None


def watchlist(db):
    return [dict(r) for r in db.execute('SELECT * FROM codes ORDER BY rowid')]


# ---------------- 筛选榜 ----------------
def save_pick(db, date, code, name, score, score_raw=None, action=None):
    db.execute('INSERT OR REPLACE INTO screen_picks(date,code,name,score,score_raw,action) '
               'VALUES(?,?,?,?,?,?)', (date, code, name, score, score_raw, action))
    db.commit()


def clear_picks(db, date):
    db.execute('DELETE FROM screen_picks WHERE date=?', (date,))
    db.commit()


def get_picks(db, date=None):
    if date is None:
        r = db.execute('SELECT MAX(date) d FROM screen_picks').fetchone()
        date = r['d'] if r else None
    if not date:
        return []
    return [dict(x) for x in db.execute(
        'SELECT * FROM screen_picks WHERE date=? ORDER BY COALESCE(score_raw, score) DESC', (date,))]


# ---------------- EPS ----------------
def save_eps(db, rows):
    if rows:
        db.executemany('INSERT OR REPLACE INTO eps(code,eps,period) '
                       'VALUES(:code,:eps,:period)', rows)
        db.commit()


def get_eps(db, code):
    r = db.execute('SELECT eps FROM eps WHERE code=?', (code,)).fetchone()
    return r['eps'] if r else None



def resolve_code(db, text):
    """把用户输入（6 位代码 / 带 sh、sz、bj 前缀 / 股票名称）解析成 6 位代码。

    返回 (code, name, candidates)：
    - 成功：candidates=[]；
    - 模糊名称命中多个：code=''，candidates=[(code,name),...] 供前端提示；
    - 找不到：全空。
    """
    t = str(text or '').strip().replace(' ', '').replace('\u3000', '')
    t = t.replace('，', ',').strip(',')
    if len(t) == 8 and t[:2].lower() in ('sh', 'sz', 'bj') and t[2:].isdigit():
        return t[2:], '', []
    if t.isdigit() and len(t) == 6:
        return t, '', []
    if not t:
        return '', '', []
    for sql in ("SELECT code,name FROM codes WHERE name=?",
                "SELECT code,name FROM spot WHERE name=?"):
        try:
            r = db.execute(sql, (t,)).fetchone()
            if r:
                return r['code'], (r['name'] or ''), []
        except Exception:
            pass
    cands = {}
    for tb in ('codes', 'spot'):
        try:
            for r in db.execute(f"SELECT code,name FROM {tb} WHERE name LIKE ? LIMIT 20",
                                (f'%{t}%',)):
                cands[r['code']] = r['name'] or ''
        except Exception:
            pass
    if len(cands) == 1:
        c, n = next(iter(cands.items()))
        return c, n, []
    if len(cands) > 1:
        return '', '', sorted(cands.items())[:8]
    return '', '', []


_INDUSTRY_RULES = (
    # 顺序=优先级：先特例，再大行业（避免“酒店旅游”命中“酒”、“运输设备”命中“运输”）
    (('家用', '家电'), '家用电器'),
    (('酒店', '旅游', '餐饮', '教育', '社会服务', '免税'), '社会服务'),
    (('船舶', '航空航天'), '国防军工'),
    (('银行',), '银行'),
    (('证券', '保险', '多元金融', '非银'), '非银金融'),
    (('房地产', '地产'), '房地产'),
    (('商贸', '零售', '贸易', '商业'), '商贸零售'),
    (('酿酒', '白酒', '啤酒', '黄酒', '酒类', '酒、饮料', '饮料',
      '食品', '农副食品', '乳'), '食品饮料'),
    (('医药', '生物', '中药', '医疗'), '医药生物'),
    (('电气机械', '电力设备', '电源设备', '电池', '光伏', '风电'), '电力设备'),
    (('专用设备', '通用设备', '机械', '仪器仪表', '自动化'), '机械设备'),
    (('计算机', '软件', '信息技术'), '计算机'),
    (('通信', '电信'), '通信'),
    (('电子', '半导体', '元器件'), '电子'),
    (('汽车', '摩托车'), '汽车'),
    (('化工', '化学', '化纤', '橡胶', '塑料'), '基础化工'),
    (('有色', '金属', '黄金', '稀土'), '有色金属'),
    (('钢铁',), '钢铁'),
    (('煤炭',), '煤炭'),
    (('石油', '油气'), '石油石化'),
    (('建筑', '建材', '水泥'), '建筑装饰'),
    (('纺织', '服装', '服饰'), '纺织服饰'),
    (('轻工', '造纸', '包装', '家居'), '轻工制造'),
    (('农牧', '养殖', '种植', '林业', '渔业', '农业'), '农林牧渔'),
    (('交通', '运输', '航空', '航运', '港口', '物流', '铁路'), '交通运输'),
    (('传媒', '文化', '游戏', '广告', '影视'), '传媒'),
    (('电力', '热力', '水务', '燃气', '公用事业'), '公用事业'),
    (('环保',), '环保'),
    (('美容', '化妆品'), '美容护理'),
)

# 名称级特例（板块名本身有歧义时用）
_NAME_OVERRIDES = {
    '中国中免': '商贸零售',
    '中国中车': '机械设备',
    '中国通号': '机械设备',
    '时代电气': '机械设备',
}


def _name_override(name):
    nm = str(name or '')
    for k, v in _NAME_OVERRIDES.items():
        if k in nm:
            return v
    return ''


_HOME_APP_NAMES = ('科沃斯', '美的', '格力', '海尔', '海信家电', '石头科技', '九阳', '苏泊尔',
                   '小熊电器', '老板电器', '万和电气', '华帝', 'TCL智家', '澳柯玛',
                   '长虹美菱', '新宝股份', '莱克电气', '飞科电器')


def _ind_of_boards(boards, name=''):
    # 名称级特例优先（板块名有歧义：中免/中车等）
    ov = _name_override(name)
    if ov:
        return ov
    # 证监会 C38「电气机械和器材制造业」同时涵盖家电与电力设备；
    # 先用股票名把家电龙头归到申万一级「家用电器」，否则按电气机械→电力设备
    if name and any(k in str(name) for k in _HOME_APP_NAMES):
        return '家用电器'
    boards = [b for b in (boards or []) if b]
    for kws, name in _INDUSTRY_RULES:
        if any(k in b for b in boards for k in kws):
            return name
    return '其他' if boards else '未分类'


def industry_of_code(db, code):
    """单只标的的行业信息：dict(ind=申万一级近似, boards=[原始板块])"""
    name = ''
    for sql in ('SELECT name FROM codes WHERE code=?', 'SELECT name FROM spot WHERE code=?'):
        try:
            r = db.execute(sql, (str(code),)).fetchone()
            if r and r['name']:
                name = str(r['name'])
                break
        except Exception:
            pass
    try:
        boards = [r['board'] for r in db.execute(
            'SELECT board FROM ind_member WHERE code=?', (str(code),))]
    except Exception:
        boards = []
    return dict(ind=_ind_of_boards(boards, name), boards=boards)


def industry_map(db, codes):
    """批量：{code: dict(ind=..., boards=[...])}"""
    codes = [str(c) for c in codes if c]
    if not codes:
        return {}
    board_map, name_map = {}, {}
    ph = ','.join('?' * len(codes))
    try:
        for r in db.execute(f'SELECT code, board FROM ind_member WHERE code IN ({ph})', codes):
            board_map.setdefault(r['code'], []).append(r['board'])
    except Exception:
        pass
    for tb in ('codes', 'spot'):
        try:
            for r in db.execute(f'SELECT code, name FROM {tb} WHERE code IN ({ph})', codes):
                if r['name']:
                    name_map.setdefault(r['code'], str(r['name']))
        except Exception:
            pass
    return {c: dict(ind=_ind_of_boards(board_map.get(c), name_map.get(c, '')),
                    boards=board_map.get(c, []))
            for c in codes}


def add_code(db, code, name='', category='stock'):
    # 名字兼容修复（老大 12-09 "又看不到名字了"）：name 缺失或==代码时从 spot 快照取真名
    if (not name or name == code) and code[:1] != '_':
        try:
            s = db.execute('SELECT name FROM spot WHERE code=?', (code,)).fetchone()
            if s and s['name'] and s['name'] != code:
                name = s['name']
        except Exception:
            pass
    db.execute('INSERT OR IGNORE INTO codes(code,name,category,added_at) VALUES(?,?,?,?)',
               (code, name, category, datetime.datetime.now().isoformat(timespec='seconds')))
    if name:
        db.execute('UPDATE codes SET name=? WHERE code=? AND (name IS NULL OR name="" OR name=code)',
                   (name, code))
    db.commit()


def remove_code(db, code):
    db.execute('DELETE FROM codes WHERE code=?', (code,))
    db.commit()


# ---------------- 结论（幂等） ----------------
def save_conclusion(db, **kw):
    """upsert：同一 (code,date,session,source) 只保留一行，重复跑批覆盖而不是堆行"""
    # v3：同键重跑会覆盖分数 → 记录改写前的值，避免"回测样本与结论脱钩"无法发现
    try:
        _old = db.execute(
            'SELECT score_raw FROM conclusions WHERE code=? AND date=? AND session=? AND source=?',
            (kw.get('code'), kw.get('date'), kw.get('session'), kw.get('source'))).fetchone()
        if _old is not None and _old['score_raw'] is not None and kw.get('score_raw') is not None:
            if abs(float(_old['score_raw']) - float(kw['score_raw'])) > 0.5:
                kw['score_prev'] = float(_old['score_raw'])
                kw['revised'] = 1
    except Exception:
        pass
    kw['created_at'] = kw.get('created_at') or datetime.datetime.now().isoformat(timespec='seconds')
    kw['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')
    kw.setdefault('data_date', kw.get('date'))
    kw.setdefault('lookahead', 0)
    kw.setdefault('is_synthetic', 0)
    cols = list(kw.keys())
    ph = ','.join('?' * len(cols))
    # created_at / lookahead 是审计字段：只落一次，重复跑批不得改写（v2.1）
    upd = ', '.join(f'{c}=excluded.{c}' for c in cols
                    if c not in ('code', 'date', 'session', 'source',
                                'created_at', 'lookahead'))
    sql = (f'INSERT INTO conclusions({",".join(cols)}) VALUES({ph}) '
           f'ON CONFLICT(code, date, session, source) DO UPDATE SET {upd}')
    try:
        cur = db.execute(sql, list(kw.values()))
    except sqlite3.OperationalError:
        # 兜底：没有唯一索引时退化为"先删后插"
        db.execute('DELETE FROM conclusions WHERE code=? AND date=? AND session=? AND source=?',
                   (kw.get('code'), kw.get('date'), kw.get('session'), kw.get('source')))
        cur = db.execute(f'INSERT INTO conclusions({",".join(cols)}) VALUES({ph})', list(kw.values()))
    db.commit()
    return cur.lastrowid


def latest_conclusions(db, only_current=True, engine_version=None):
    """每只代码的最新一条结论。

    only_current=True 时仍只取每只代码自己 rn=1 的最新结论，但不再加全局日期门槛。
    老大 12-09 盘中案两阶段教训：
      ① 用 latest_trade_date（K线日，含合成bar）做门槛 → 盘中滤掉昨日盘后结论；
      ② 改用结论表全局 MAX(date) 做门槛 → 盘中重筛给部分标的写了今日结论后，
         全局日期跳升，其余标的的昨日结论被整体滤掉（再评估只剩8只案）。
    正解：门槛只认「每只代码自己的最新结论」，新鲜度靠 data_stale/DQ 横幅提示。
    """
    sql = """
        SELECT c.*, COALESCE(w.name,'') name, COALESCE(w.category,'stock') category
        FROM (SELECT *, ROW_NUMBER() OVER (
                  PARTITION BY code ORDER BY date DESC,
                      CASE session WHEN 'postmarket' THEN 0 WHEN 'intraday' THEN 1 ELSE 2 END,
                      COALESCE(updated_at, created_at) DESC, id DESC) rn
              FROM conclusions) c
        LEFT JOIN codes w ON w.code = c.code
        WHERE c.rn = 1 AND COALESCE(c.superseded, 0) = 0"""
    args = []
    if engine_version:
        sql += ' AND COALESCE(c.engine_version, \'v1\') = ?'
        args.append(engine_version)
    return [dict(r) for r in db.execute(sql, tuple(args)).fetchall()]


def mark_superseded(db, date, keep_codes, session='postmarket', source='screen'):
    """把已不在榜单里的 screen 结论标记 superseded（不删数据，看板/决策不再引用）

    v3 审计修（P2-14）：旧版只标 date=data_date 的结论——同步滞后的标的（结论 date 早于
    data_date）掉榜后不会被标记，看板仍显示。改为按代码维度标记（不限定 date）。
    date 参数保留仅为签名兼容。
    """
    keep = [str(c) for c in (keep_codes or [])]
    ph = ','.join('?' * len(keep)) if keep else None
    if ph:
        cur = db.execute(
            f"UPDATE conclusions SET superseded=1 WHERE session=? AND source=? "
            f"AND COALESCE(superseded,0)=0 AND code NOT IN ({ph})",
            [session, source] + keep)
        db.execute(
            f"UPDATE conclusions SET superseded=0 WHERE session=? AND source=? "
            f"AND code IN ({ph})", [session, source] + keep)
    else:
        cur = db.execute(
            "UPDATE conclusions SET superseded=1 WHERE session=? AND source=? "
            "AND COALESCE(superseded,0)=0", (session, source))
    db.commit()
    return cur.rowcount


def conclusion_on(db, code, date, source='watchlist'):
    r = db.execute('SELECT * FROM conclusions WHERE code=? AND date=? AND source=? '
                   'ORDER BY id DESC LIMIT 1', (code, date, source)).fetchone()
    return dict(r) if r else None


# ---------------- 台账 ----------------
def save_ledger(db, **kw):
    kw.setdefault('horizon', 'T1')
    kw.setdefault('lookahead', 0)
    kw.setdefault('entry_px', None)
    kw.setdefault('fee_pct', None)
    kw.setdefault('gap_pct', None)
    kw.setdefault('score_raw', None)
    db.execute('INSERT OR REPLACE INTO ledger(code,sig_date,chk_date,horizon,level,buy_hit,'
               'tp1_hit,sl_hit,ret_pct,entry_px,fee_pct,note,gap_pct,lookahead,score_raw) '
               'VALUES(:code,:sig_date,:chk_date,:horizon,:level,:buy_hit,:tp1_hit,:sl_hit,'
               ':ret_pct,:entry_px,:fee_pct,:note,:gap_pct,:lookahead,:score_raw)', kw)
    db.commit()


def get_ledger(db, horizon=None):
    sql = ('SELECT l.*, COALESCE(w.name,"") name FROM ledger l '
           'LEFT JOIN codes w ON w.code=l.code')
    args = ()
    if horizon:
        sql += ' WHERE l.horizon=?'
        args = (horizon,)
    sql += ' ORDER BY l.chk_date DESC, l.code'
    return [dict(r) for r in db.execute(sql, args)]


# ---------------- 模拟盘 ----------------
def sim_all(db):
    return [dict(r) for r in db.execute('SELECT * FROM sim_pos ORDER BY id')]


def sim_holding(db):
    return [dict(r) for r in db.execute("SELECT * FROM sim_pos WHERE status='holding' ORDER BY id")]


def sim_conclusion(db, code):
    r = db.execute("SELECT * FROM conclusions WHERE code=? AND source='sim' "
                   "ORDER BY updated_at DESC, id DESC LIMIT 1", (code,)).fetchone()
    return dict(r) if r else None


def sim_name(db, code):
    r = db.execute('SELECT name FROM codes WHERE code=?', (code,)).fetchone()
    return (r['name'] or '').strip() if r else ''


# ---------------- 任务/质量记录 ----------------
def task_start(db, kind, detail=''):
    cur = db.execute("INSERT INTO task_runs(kind,started_at,status,detail) "
                     "VALUES(?,?, 'running', ?)",
                     (kind, datetime.datetime.now().isoformat(timespec='seconds'), detail))
    db.commit()
    return cur.lastrowid


def task_finish(db, tid, status='done', error='', detail=None):
    now = datetime.datetime.now().isoformat(timespec='seconds')
    if detail is None:
        db.execute('UPDATE task_runs SET finished_at=?, status=?, error=? WHERE id=?',
                   (now, status, (error or '')[:1000], tid))
    else:
        db.execute('UPDATE task_runs SET finished_at=?, status=?, error=?, detail=? WHERE id=?',
                   (now, status, (error or '')[:1000], str(detail)[:500], tid))
    db.commit()


def save_quality(db, date, items):
    db.execute('DELETE FROM data_quality WHERE date=?', (date,))
    for it in items:
        db.execute('INSERT INTO data_quality(date,level,title,body,created_at) VALUES(?,?,?,?,?)',
                   (date, it.get('level', 'info'), it.get('title', ''), it.get('body', ''),
                    datetime.datetime.now().isoformat(timespec='seconds')))
    db.commit()


def latest_quality(db):
    r = db.execute('SELECT MAX(date) d FROM data_quality').fetchone()
    if not r or not r['d']:
        return []
    return [dict(x) for x in db.execute(
        'SELECT level,title,body FROM data_quality WHERE date=? ORDER BY id', (r['d'],))]
